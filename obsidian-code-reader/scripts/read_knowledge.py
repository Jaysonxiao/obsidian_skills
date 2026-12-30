#!/usr/bin/env python3
"""Read-only knowledge discovery for Codex in a source repository."""
import argparse, json, os, subprocess, sys
from pathlib import Path

if __name__ == '__main__':
    sys.dont_write_bytecode = True
from knowledge_ignore import (RULES, active_ignores, exclusions, ignore_rules, ignored_paths,
                              scope_inputs, temporary_config, tree)

PROFILES = {
    'backend': 'Backend-Knowledge/Projects',
    'frontend': 'Frontend-Knowledge/Projects',
    'fullstack': 'Fullstack-Knowledge/Projects',
}

def resolve_note_root(vault, project, data):
    if (not isinstance(project, str) or not project or '/' in project or '\\' in project
            or '\x00' in project or '..' in Path(project).parts):
        raise ValueError('Invalid project_id')
    raw = data.get('knowledge_path')
    if raw is None:
        reg = vault / '.knowledge-config' / 'projects.json'
        if reg.exists():
            if reg.resolve() != reg or not reg.is_file():
                raise ValueError('Invalid Vault projects registry')
            item = json.loads(reg.read_text(encoding='utf-8')).get('projects', {}).get(project)
            if isinstance(item, dict):
                raw = item.get('knowledge_path')
                if raw is None:
                    profile = item.get('profile', 'backend')
                    if profile not in PROFILES:
                        raise ValueError('Invalid project profile in registry')
                    raw = f'{PROFILES[profile]}/{project}'
    if raw is None:
        raw = f'Backend-Knowledge/Projects/{project}'
    if not isinstance(raw, str) or not raw or '\\' in raw or '\x00' in raw:
        raise ValueError('Invalid knowledge_path')
    rel = Path(raw)
    if (rel.is_absolute() or rel.as_posix() != raw or '..' in rel.parts
            or len(rel.parts) < 2 or any(part.startswith('.') for part in rel.parts)):
        raise ValueError('Invalid knowledge_path')
    root = (vault / rel).resolve()
    if (not (vault / '.obsidian').is_dir() or root != vault / rel
            or not root.is_dir() or not root.is_relative_to(vault)):
        raise ValueError('Invalid Vault or project notes directory')
    return root

def git(repo, *args):
    # Prevent git status from refreshing the index on disk.
    try:
        p = subprocess.run(['git', '--no-optional-locks', '-C', str(repo), *args],
                           capture_output=True)
    except OSError:
        return None
    return os.fsdecode(p.stdout).rstrip('\n') if p.returncode == 0 else None

def filtered_changes(config, vault, project, head, status):
    # --no-renames represents a move as deletion + addition. Either path may
    # still be relevant. -z preserves tabs, spaces and newlines in filenames.
    changes = {row[3:] for row in status.split('\0')
               if row and row != f'?? {config.name}' and row[3:] != RULES}
    if not changes:
        return False, 0, None

    repo = config.parent
    try:
        records = temporary_config(vault, project)
        relevant = changes.intersection(records)
        # Avoid enumerating the entire committed tree on every Reader command.
        lookup = relevant.copy()
        if not (repo / RULES).exists():
            lookup.add(RULES)
        files = tree(repo, head, lookup) if head else {}
        permanent = ignored_paths(ignore_rules(repo, files), changes)
        temporary = active_ignores(repo, head, files, {p: records[p] for p in relevant})
        ignored = changes & (permanent | temporary)
        return bool(changes - ignored), len(ignored), None
    except (OSError, ValueError, RuntimeError):
        # Keep knowledge readable without incorrectly reporting a clean tree.
        return True, 0, 'Could not verify ignore rules; counting all local changes'

def scope_changed(repo, head, state, vault, project):
    published = state['excluded_path_hashes']
    if not isinstance(published, list) or not all(isinstance(p, str) for p in published):
        raise ValueError('invalid published scope')
    records = temporary_config(vault, project)
    controls = {} if (repo / RULES).exists() else tree(repo, head, [RULES])
    rules = ignore_rules(repo, controls)
    if state.get('scope_inputs') == scope_inputs(rules, records):
        return False
    # Compare actual coverage, so edits to comments and overlapping rules
    # do not invalidate a release.
    _, current = exclusions(repo, head, tree(repo, head), rules, records)
    return current != sorted(published)


def repository_status(config, state, vault, project):
    repo = config.parent
    base = state.get('last_synced_commit')
    gitroot = git(repo, 'rev-parse', '--show-toplevel')
    head = dirty = ignored_count = warning = None
    if gitroot and Path(gitroot).resolve() == repo:
        head = git(repo, 'rev-parse', '--verify', 'HEAD')
        status = git(repo, 'status', '--porcelain=v1', '-z', '--no-renames', '--untracked-files=all')
        if status is not None:
            dirty, ignored_count, warning = filtered_changes(config, vault, project, head, status)

    freshness = 'unknown'
    changed = None
    if head and base:
        if head != base:
            freshness = 'stale-or-diverged'
        else:
            if 'excluded_path_hashes' in state:
                try:
                    changed = scope_changed(repo, head, state, vault, project)
                except (ValueError, OSError, RuntimeError):
                    warning = warning or 'Could not verify published knowledge scope'
            if changed:
                freshness = 'scope-changed'
            elif dirty:
                freshness = 'working-tree-dirty'
            elif dirty is False and not warning:
                freshness = 'current'
    return {'repository_head': head, 'knowledge_commit': base,
            'freshness': freshness, 'working_tree_dirty': dirty,
            'knowledge_scope_changed': changed,
            'ignored_change_count': ignored_count, 'ignore_warning': warning}

def main():
    p=argparse.ArgumentParser(description='Find Obsidian notes without modifying the repository or Vault')
    p.add_argument('action',choices=['status','search','show'])
    p.add_argument('--config',default='.obsidian-knowledge.json')
    p.add_argument('--query',help='Keywords for search')
    p.add_argument('--note',help='Relative .md path for show')
    p.add_argument('--limit',type=int,default=8)
    p.add_argument('--direct-only', action='store_true', help='Skip related notes from Obsidian links')
    args=p.parse_args()
    f=Path(args.config).expanduser().resolve()
    data=json.loads(f.read_text(encoding='utf-8'))
    project=data['project_id'];vault=Path(data['vault_path']).expanduser().resolve()
    root=resolve_note_root(vault, project, data)
    statefile=vault/'.knowledge-config'/'sync-state'/(project+'.json')
    state=json.loads(statefile.read_text(encoding='utf-8')) if statefile.exists() else {}
    status = repository_status(f, state, vault, project)
    print(json.dumps({'project_id':project,'knowledge_path':str(root), **status},ensure_ascii=False))
    if args.action=='status':return
    if args.action=='show':
        if not args.note:raise ValueError('--note is required')
        rel=Path(args.note)
        if rel.is_absolute() or '..' in rel.parts or rel.suffix!='.md':raise ValueError('invalid note path')
        note=(root/rel).resolve()
        if not note.is_relative_to(root):raise ValueError('note path escapes root')
        print(note.read_text(encoding='utf-8'));return
    if not args.query or not args.query.strip():raise ValueError('--query is required')
    from note_search import search
    import local_cache
    cache = local_cache.location('notes-v2', root, f.parent, vault) if data.get('search_cache', True) else None
    for result in search(root, args.query, data.get('synonyms', []), args.limit, args.direct_only, cache, vault=vault):
        print(json.dumps(result, ensure_ascii=False))

if __name__=='__main__':
    try:main()
    except (ValueError,KeyError,OSError,json.JSONDecodeError) as e:print('ERROR: '+str(e),file=sys.stderr);sys.exit(2)
