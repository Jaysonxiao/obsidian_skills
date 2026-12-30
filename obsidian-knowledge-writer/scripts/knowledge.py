#!/usr/bin/env python3
"""Vault-side project registry, source inspection and guarded publication. Python 3.9+."""
import argparse, ctypes, datetime, difflib, fcntl, hashlib, json, os, re, subprocess, sys, tempfile
from contextlib import contextmanager
from pathlib import Path

if __name__ == '__main__':
    sys.dont_write_bytecode = True
from knowledge_ignore import RULES, active_ignores, temporary_config, temporary_path, tree
from source_snapshot import Snapshot
import local_cache

BEGIN = '<!-- BEGIN GENERATED -->'
END = '<!-- END GENERATED -->'
ID_RE = re.compile(r'^[a-z0-9][a-z0-9_-]{1,63}$')
DOC_RE = re.compile(r'^[^\\\x00]+\.md$')
PROFILES = {
    'backend': 'Backend-Knowledge/Projects',
    'frontend': 'Frontend-Knowledge/Projects',
    'fullstack': 'Fullstack-Knowledge/Projects',
}

class Error(Exception): pass

def canonical(p): return Path(p).expanduser().resolve()
def digest(b): return hashlib.sha256(b).hexdigest()
def dump(v): return json.dumps(v, indent=2, ensure_ascii=False, sort_keys=True) + '\n'
def now(): return datetime.datetime.now(datetime.timezone.utc).isoformat()
def die(msg): raise Error(msg)
def git(repo,*args):
    p=subprocess.run(['git','-C',str(repo),*args],capture_output=True,text=True)
    if p.returncode: die('git '+ ' '.join(args) + ': ' + p.stderr.strip())
    return p.stdout.strip()
def root(vault):
    v=canonical(vault)
    if not v.is_dir() or not (v/'.obsidian').is_dir(): die('Vault must exist and contain .obsidian: '+str(v))
    return v

def cfg(vault): return vault/'.knowledge-config'
def registry(vault): return cfg(vault)/'projects.json'
def load_json(p,default=None):
    if not p.exists(): return default
    return json.loads(p.read_text(encoding='utf-8'))


class Conflict(Error):
    """An external editor changed a file while Writer was publishing."""

def verify_content(path, expected):
    if path.resolve() != path or (path.exists() and not path.is_file()):
        raise Conflict(f'unsafe or redirected path during publication: {path}')
    try:
        current = path.read_bytes()
    except FileNotFoundError:
        current = None
    if current != expected:
        raise Conflict(f'file changed during publication: {path}')

UNGUARDED = object()

def exchange(left, right):
    """Atomically swap two names so the displaced file remains available for verification."""
    libc = ctypes.CDLL(None, use_errno=True)
    a, b = os.fsencode(left), os.fsencode(right)
    if sys.platform == 'darwin' and hasattr(libc, 'renamex_np'):
        result = libc.renamex_np(a, b, 2)  # RENAME_SWAP
    elif sys.platform.startswith('linux') and hasattr(libc, 'renameat2'):
        result = libc.renameat2(-100, a, -100, b, 2)  # AT_FDCWD, RENAME_EXCHANGE
    else:
        die('atomic file exchange unavailable; no unconditional overwrite allowed')
    if result != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), str(right))

def discard_temp(path):
    # The commit has already taken effect. A cleanup error must never trigger
    # rollback of a successful state write.
    try:
        path.unlink(missing_ok=True)
    except OSError as exc:
        print(f'WARNING: temporary file retained at {path}: {exc}', file=sys.stderr)

def replace_checked(temp, target, expected, data):
    """Own the temp name after exchange. Never discard unverified displaced data."""
    try:
        exchange(temp, target)
    except Exception:
        discard_temp(temp)
        raise
    try:
        verify_content(temp, expected)
    except (Error, OSError, RuntimeError) as exc:
        try:
            # The editor saved between the last read and the swap. Restore
            # that save unless a further change needs manual reconciliation.
            verify_content(target, data)
            exchange(temp, target)
            verify_content(temp, data)
        except (Error, OSError, RuntimeError) as recovery:
            raise Conflict(f'conflicting saves: inspect both {target} and {temp}') from recovery
        discard_temp(temp)
        raise Conflict(f'concurrent save restored: {target}') from exc
    discard_temp(temp)

def atomic(p, data, *, expected=UNGUARDED, before_commit=None):
    p.parent.mkdir(parents=True,exist_ok=True)
    f=None
    try:
        with tempfile.NamedTemporaryFile(mode='wb',dir=p.parent,prefix='.writer-',delete=False) as h:
            f=Path(h.name);h.write(data);h.flush();os.fsync(h.fileno())
        if before_commit:
            before_commit()
        # Do the comparison after the temporary file has been flushed. In
        # particular, do not overwrite edits made while backing up other notes.
        if expected is not UNGUARDED:
            verify_content(p, expected)
        if expected is None:
            # Install a new file exclusively, even if an editor just created it.
            try:
                os.link(f, p)
            except FileExistsError as exc:
                raise Conflict(f'file appeared during publication: {p}') from exc
        elif expected is UNGUARDED:
            os.replace(f,p)
            f = None
        else:
            temp, f = f, None
            replace_checked(temp, p, expected, data)
    finally:
        if f is not None:
            discard_temp(f)

def remove_created(path, written):
    """Move first, then check what was actually removed before discarding it."""
    verify_content(path, written)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.writer-', delete=False) as handle:
        temp = Path(handle.name)
    try:
        os.replace(path, temp)
    except OSError:
        discard_temp(temp)
        raise
    try:
        verify_content(temp, written)
    except (Error, OSError, RuntimeError) as exc:
        try:
            os.link(temp, path, follow_symlinks=False)
        except OSError as recovery:
            raise Conflict(f'conflicting saves: inspect both {path} and {temp}') from recovery
        discard_temp(temp)
        raise Conflict(f'concurrent save retained: {path}') from exc
    discard_temp(temp)

def safe_under(base,relative):
    rel=Path(relative)
    if rel.is_absolute() or '..' in rel.parts or len(rel.parts)==0: die('invalid relative path '+str(relative))
    target=(base/rel).resolve()
    if not target.is_relative_to(base.resolve()): die('path escapes designated root')
    return target

def source(vault,project):
    r=load_json(registry(vault),{'projects':{}})['projects']
    if project not in r: die('project not registered: '+project)
    item=r[project]; repo=canonical(item['repo_path'])
    if not repo.is_dir() or canonical(git(repo,'rev-parse','--show-toplevel'))!=repo: die('registered repo is not a Git root')
    return item,repo

def sync_source(vault,project):
    item,repo=source(vault,project)
    branch=git(repo,'branch','--show-current')
    if not branch or branch!=item['branch']:
        die(f"expected registered branch '{item['branch']}', found {branch or 'detached HEAD'}")
    return item,repo

def state_path(vault,project): return cfg(vault)/'sync-state'/(project+'.json')
def normalize_knowledge_path(raw):
    if not isinstance(raw, str) or not raw or '\\' in raw or '\x00' in raw:
        die('invalid knowledge path')
    path = Path(raw)
    if (path.is_absolute() or path.as_posix() != raw or '..' in path.parts
            or len(path.parts) < 2 or any(part.startswith('.') for part in path.parts)):
        die('invalid knowledge path: ' + raw)
    return raw

def project_profile(item):
    profile = (item or {}).get('profile', 'backend')
    if profile not in PROFILES:
        die('invalid project profile: ' + str(profile))
    return profile

def project_knowledge_path(project, item=None):
    if not ID_RE.fullmatch(project):
        die('invalid project ID')
    if item and item.get('knowledge_path') is not None:
        return normalize_knowledge_path(item['knowledge_path'])
    return f'{PROFILES[project_profile(item)]}/{project}'

def note_root(vault,project,item=None):
    base = canonical(vault)
    if item is None:
        item = load_json(registry(base), {'projects': {}})['projects'].get(project)
    rel = project_knowledge_path(project, item)
    target = safe_under(base, rel)
    if target != base / Path(rel):
        die('unsafe project notes directory')
    return target

def stage_root(vault,project):return cfg(vault)/'staging'/project

@contextmanager
def project_lock(vault, project):
    """Lock the stable project directory, not the plan file replaced by preview."""
    if not ID_RE.fullmatch(project):
        die('invalid project ID')
    stage = stage_root(vault, project)
    if stage.resolve() != stage:
        die('unsafe staging path')
    if not stage.is_dir():
        die('No staging drafts or missing/invalid preview plan')
    fd = os.open(stage, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            die(f'Writer busy for project {project}; retry after the current operation')
        yield
    finally:
        os.close(fd)

def change_temporary(vault, project, paths, remove):
    _, repo = sync_source(vault, project)
    stage_root(vault, project).mkdir(parents=True, exist_ok=True)
    with project_lock(vault, project):
        _change_temporary(vault, project, paths, remove, repo)

def _change_temporary(vault, project, paths, remove, repo):
    head = git(repo, 'rev-parse', 'HEAD')
    records = temporary_config(vault, project)
    files = tree(repo, head)
    for path in set(paths):
        if remove:
            if path not in records:
                die('no temporary ignore for ' + path)
            del records[path]
        else:
            if path not in files or path == RULES:
                die('temporary ignore requires a regular HEAD file: ' + path)
            records[path] = {'commit': head, 'blob': files[path]}
    atomic(temporary_path(vault, project), dump(records).encode())
    print(dump({'project_id': project, 'head': head, 'paths': paths,
                'action': 'unignore' if remove else 'ignore-temp'}))

def snapshot_for(vault, project, repo, head, state, **options):
    return Snapshot(repo, head, state.get('last_synced_commit'),
                    temporary_config(vault, project), state.get('excluded_path_hashes', []), **options)

def check_document(s):
    if s.count(BEGIN)!=1 or s.count(END)!=1 or s.index(BEGIN)>=s.index(END):die('draft or note must contain exactly one generated marker pair')

def generated(s):
    check_document(s)
    return s.split(BEGIN,1)[1].split(END,1)[0]

def merge(current,draft):
    check_document(draft)
    if current is None:return draft
    check_document(current)
    return current.split(BEGIN,1)[0]+BEGIN+generated(draft)+END+current.split(END,1)[1]

def check_doc_name(name):
    path = Path(name)
    if (path.is_absolute() or path.as_posix() != name or not DOC_RE.fullmatch(name)
            or any(part.startswith('.') for part in path.parts)):
        die('invalid document path')

def manifest(vault,project,check_stage=True, *, query=False, expected=None):
    item,repo=sync_source(vault,project)
    head=git(repo,'rev-parse','HEAD'); state=load_json(state_path(vault,project),{})
    base=state.get('last_synced_commit')
    if base:
        try:git(repo,'merge-base','--is-ancestor',base,head)
        except Error:die('previous published SHA is not ancestor of current HEAD')
    docs=stage_root(vault,project)/'drafts'
    if not docs.is_dir() and check_stage: die('No staging drafts; generate drafts first')
    cache = local_cache.location("snapshot", stage_root(vault, project), vault, repo) if query else None
    return item, snapshot_for(vault, project, repo, head, state, cache=cache, expected=expected), docs

def analyze(vault, args):
    project = args.project
    item, snapshot, _ = manifest(vault, project, False, query=True, expected=getattr(args, 'snapshot', None))
    if args.action == 'inspect':
        print(dump({'project_id': project, 'repo_path': str(snapshot.repo), 'branch': item['branch'],
                    'profile': project_profile(item),
                    'knowledge_path': project_knowledge_path(project, item),
                    'base_commit': snapshot.base, 'target_commit': snapshot.head,
                    'source': 'git-head', 'snapshot_id': snapshot.id,
                    'excluded_count': len(snapshot.excluded), 'files': snapshot.changes(),
                    'mode': 'incremental' if snapshot.base else 'initial',
                    'stage_path': str(stage_root(vault, project))}))
        return
    snapshot.check(args.snapshot)
    if args.action == 'files':
        print(dump(sorted(snapshot.visible)))
    elif args.action == 'read':
        sys.stdout.buffer.write(snapshot.read(args.path, args.base))
    elif args.action == 'search':
        print(dump(list(snapshot.search(args.query, max(1, min(args.limit, 200))))))

def preview(vault,project,expected=None):
    with project_lock(vault, project):
        return _preview(vault, project, expected)

def _preview(vault, project, expected):
    item,snapshot,docs=manifest(vault,project)
    if expected is not None:
        snapshot.check(expected)
    repo, head, base = snapshot.repo, snapshot.head, snapshot.base
    allfiles=sorted(p for p in docs.rglob('*') if p.is_file())
    if not allfiles:die('At least one draft is required; for reviewed no-impact changes use acknowledge')
    entries=[]; diffs=[]; profile=project_profile(item); kpath=project_knowledge_path(project,item); targetroot=note_root(vault,project,item)
    for draft_path in allfiles:
        rel=draft_path.relative_to(docs).as_posix();check_doc_name(rel)
        target=safe_under(targetroot,rel)
        draft_bytes=draft_path.read_bytes();draft=draft_bytes.decode('utf-8');check_document(draft)
        oldbytes=target.read_bytes() if target.exists() else None
        old=oldbytes.decode('utf-8') if oldbytes is not None else None
        merged=merge(old,draft)
        entries.append({'relative_path':rel,'draft_sha256':digest(draft_bytes),'target_sha256':digest(oldbytes) if oldbytes is not None else None,'new_sha256':digest(merged.encode('utf-8'))})
        diff=''.join(difflib.unified_diff((old or '').splitlines(keepends=True),merged.splitlines(keepends=True),fromfile='before/'+rel,tofile='after/'+rel))
        diffs.append(diff or '(unchanged: '+rel+')\n')
    if not any(e['target_sha256']!=e['new_sha256'] for e in entries):
        die('No document changes after merge; sync state unchanged')
    statefile = state_path(vault, project)
    plan = {'schema_version': 3, 'project_id': project, 'repo_path': str(repo),
            'branch': item['branch'], 'profile': profile, 'knowledge_path': kpath,
            'base_commit': base, 'target_commit': head,
            'state_sha256': digest(statefile.read_bytes()) if statefile.exists() else None,
            'entries': entries, 'created_at': now(), 'snapshot_id': snapshot.id,
            'nonce': os.urandom(16).hex()}
    # Include all metadata and ordered entries. Even identical re-previews get a new ID.
    location = write_plan(vault, project, plan)
    print('PREVIEW PLAN: '+str(location)+'\nBASE: '+str(base)+'\nTARGET: '+head)
    print('PLAN ID: ' + plan['plan_id'])
    print(f'PROFILE: {profile}  PATH: {kpath}')
    print(f'SNAPSHOT: {snapshot.id}\nVISIBLE: {len(snapshot.visible)}  EXCLUDED: {len(snapshot.excluded)}\n')
    print(''.join(diffs))
    print('\nReview every diff and explicitly approve this exact plan before apply.')

def write_plan(vault, project, plan):
    plan['plan_id'] = digest(dump(plan).encode())
    location = stage_root(vault, project) / 'preview-plan.json'
    atomic(location, dump(plan).encode())
    return location


def archive_staging(planfile,plan_sha,entries,backup):
    """Move only reviewed files after commit. Cleanup failures cannot undo a publish."""
    warnings=[]
    cleaned=0
    files=[(Path('drafts')/e['relative_path'],e['draft_sha256']) for e in entries]
    files.append((Path(planfile.name),plan_sha))
    for rel,expected in files:
        src=planfile.parent/rel
        dst=backup/'.staging'/rel
        try:
            if src.resolve()!=src or dst.resolve()!=dst or not src.is_file():
                warnings.append(f'{rel}: missing or unsafe path, skipped')
                continue
            dst.parent.mkdir(parents=True,exist_ok=True)
            if digest(src.read_bytes())!=expected:
                warnings.append(f'{rel}: changed during publication, kept in staging')
                continue
            src.rename(dst)
            if src!=planfile:
                cleaned+=1
        except (OSError,RuntimeError) as exc:
            warnings.append(f'{rel}: {exc}')
    return cleaned,warnings

def create_backup_dir(vault, project, commit):
    parent = cfg(vault) / 'backups' / project
    if parent.resolve() != parent: die('unsafe backup directory')
    parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    name = f'{stamp}-{commit[:12]}'
    suffix = 0
    while True:
        backup = parent / (name if suffix == 0 else f'{name}-{suffix}')
        try:
            # Claim the directory atomically, including when another attempt races us.
            backup.mkdir()
            return backup
        except FileExistsError:
            suffix += 1

def apply(vault, project, confirm, plan_id):
    if not confirm:die('apply requires --confirm after explicit human approval')
    if not plan_id or not re.fullmatch(r'[0-9a-f]{64}', plan_id):
        die('apply requires the full --plan-id from the approved preview')
    with project_lock(vault, project):
        return _apply(vault, project, plan_id)

def rollback(updated):
    """Only undo bytes this attempt still owns. Continue past individual conflicts."""
    issues = []
    for path, old, written in reversed(updated):
        try:
            if old is None:
                remove_created(path, written)
            else:
                atomic(path, old, expected=written)
        except (Error, OSError, RuntimeError) as exc:
            issues.append(f'{path} ({exc})')
    return issues

def release_state(project, item, snapshot, plan_id, documents):
    return {'schema_version': 2, 'project_id': project, 'repo_path': str(snapshot.repo),
            'branch': item['branch'], 'profile': project_profile(item),
            'knowledge_path': project_knowledge_path(project, item),
            'last_synced_commit': snapshot.head,
            'synced_at': now(), 'documents': documents, 'plan_id': plan_id,
            'excluded_path_hashes': snapshot.excluded, 'scope_inputs': snapshot.scope_id}


def checksum(data):
    return digest(data) if data is not None else None


def commit_batch(vault, project, head, changes, statebytes, newstate, planfile, planbytes, validate):
    """One guarded write path for publication, acknowledgement and restoration."""
    statefile = state_path(vault, project)
    root = note_root(vault, project)
    backup = create_backup_dir(vault, project, head)
    entries = {}
    for target, old, new in changes:
        rel = target.relative_to(root).as_posix()
        entries[rel] = [checksum(old), checksum(new)]
        if old is not None:
            atomic(safe_under(backup, rel), old)
    if statebytes is not None:
        atomic(backup / 'previous-state.json', statebytes)
    recovery = {'project_id': project, 'entries': entries,
                'state': [checksum(statebytes), checksum(newstate)]}
    recovery['id'] = digest(dump(recovery).encode())
    atomic(backup / '.recovery.json', dump(recovery).encode())

    def validate_commit():
        validate()
        verify_content(planfile, planbytes)
        for target, _, new in changes:
            verify_content(target, new)

    updated = []
    try:
        verify_content(planfile, planbytes)
        verify_content(statefile, statebytes)
        for target, old, new in changes:
            if old == new:
                verify_content(target, old)
                continue
            if new is None:
                remove_created(target, old)
            else:
                atomic(target, new, expected=old)
            updated.append((target, old, new))
        if newstate is None:
            validate_commit()
            remove_created(statefile, statebytes)
        else:
            atomic(statefile, newstate, expected=statebytes, before_commit=validate_commit)
    except Exception as exc:
        issues = rollback(updated)
        if issues:
            raise Conflict(f'{exc}; rollback incomplete, inspect {", ".join(issues)}; backup: {backup}') from exc
        if isinstance(exc, Conflict):
            raise Conflict(f'{exc}; backup: {backup}; review and run preview again') from exc
        raise
    return backup


def read_plan(vault, project, plan_id, operation):
    planfile=stage_root(vault,project)/'preview-plan.json'
    planbytes=planfile.read_bytes() if planfile.is_file() else None
    plan=json.loads(planbytes) if planbytes else None
    if not isinstance(plan, dict) or plan.get('project_id') != project or plan.get('schema_version') != 3:
        die('missing/invalid preview plan; run preview again')
    if plan.pop('plan_id', None) != plan_id or digest(dump(plan).encode()) != plan_id:
        die('approved plan ID mismatch; review the new preview and obtain fresh approval')
    if plan.get('operation', 'apply') != operation:
        die('wrong operation for approved plan')
    return planfile, planbytes, plan


def _apply(vault, project, plan_id):
    planfile, planbytes, plan = read_plan(vault, project, plan_id, 'apply')
    item,repo=sync_source(vault,project)
    if plan.get('branch')!=item['branch']:die('registered branch changed since preview or missing from plan; run preview again')
    kpath = project_knowledge_path(project, item)
    if plan.get('knowledge_path') is not None and plan.get('knowledge_path') != kpath:
        die('registered knowledge path changed since preview; run preview again')
    if plan.get('profile') is not None and plan.get('profile') != project_profile(item):
        die('registered profile changed since preview; run preview again')
    if str(repo)!=plan['repo_path'] or git(repo,'rev-parse','HEAD')!=plan['target_commit']:die('repository or HEAD changed since preview')
    statefile=state_path(vault,project); statebytes=statefile.read_bytes() if statefile.exists() else None
    if (digest(statebytes) if statebytes is not None else None)!=plan['state_sha256']:die('sync state changed since preview')
    state = json.loads(statebytes) if statebytes is not None else {}
    if state.get('last_synced_commit')!=plan['base_commit']:die('baseline changed since preview')
    snapshot = snapshot_for(vault, project, repo, plan['target_commit'], state)
    snapshot.check(plan.get('snapshot_id'))
    dstroot=note_root(vault,project,item); srcroot=stage_root(vault,project)/'drafts';changes=[]
    for e in plan['entries']:
        rel=e['relative_path'];check_doc_name(rel)
        draft=safe_under(srcroot,rel);target=safe_under(dstroot,rel)
        db=draft.read_bytes(); tb=target.read_bytes() if target.exists() else None
        if digest(db)!=e['draft_sha256'] or (digest(tb) if tb is not None else None)!=e['target_sha256']:die('draft or Vault document changed since preview: '+rel)
        new=merge(tb.decode('utf-8') if tb is not None else None,db.decode('utf-8')).encode('utf-8')
        if digest(new)!=e['new_sha256']:die('merged content changed')
        changes.append((target,tb,new))
    if not any(old!=new for _,old,new in changes):
        die('No document changes after merge; sync state unchanged')
    def validate_commit():
        # The sync state is the commit point. Validate the entire batch again,
        # including unchanged targets and notes already written by this writer.
        verify_content(planfile, planbytes)
        current, current_repo = sync_source(vault, project)
        if (current != item or current_repo != repo or
                git(repo, 'rev-parse', 'HEAD') != plan['target_commit']):
            raise Conflict('repository or HEAD changed during publication')
        snapshot_for(vault, project, repo, plan['target_commit'], state).check(plan['snapshot_id'])
        for entry in plan['entries']:
            draft = safe_under(srcroot, entry['relative_path'])
            if not draft.is_file() or digest(draft.read_bytes()) != entry['draft_sha256']:
                raise Conflict(f'draft changed during publication: {draft}')

    newstate = release_state(project, item, snapshot, plan_id, len(changes))
    backup = commit_batch(vault, project, snapshot.head, changes, statebytes, dump(newstate).encode(),
                          planfile, planbytes, validate_commit)
    updated = [target for target, old, new in changes if old != new]
    cleaned,warnings=archive_staging(planfile,digest(planbytes),plan['entries'],backup)
    print(dump({'published':len(updated),'project_id':project,'commit':plan['target_commit'],'plan_id':plan_id,
                'backup':str(backup),'state':str(statefile),
                'cleaned_drafts':cleaned,'cleanup_warnings':warnings}))


def optional_bytes(path):
    if path.resolve() != path:
        die('unsafe or redirected path: ' + str(path))
    return path.read_bytes() if path.exists() else None


def acknowledge_inputs(vault, project, snapshot_id, reason):
    if not reason or not reason.strip():
        die('acknowledge requires a non-empty --reason')
    statebytes = optional_bytes(state_path(vault, project))
    state = json.loads(statebytes) if statebytes else {}
    if not state.get('last_synced_commit'):
        die('acknowledge requires a previous publication')
    item, snapshot, drafts = manifest(vault, project, False)
    snapshot.check(snapshot_id)
    if snapshot.head == snapshot.base and snapshot.excluded == state.get('excluded_path_hashes', []):
        die('commit and scope already synchronized')
    if drafts.is_symlink():
        die('unsafe drafts directory')
    for draft in drafts.rglob('*'):
        if draft.is_symlink():
            die('unsafe draft path')
        if draft.is_file():
            rel = draft.relative_to(drafts).as_posix()
            check_doc_name(rel)
            old = optional_bytes(note_root(vault, project, item) / rel)
            if old is None or merge(old.decode(), draft.read_bytes().decode()).encode() != old:
                die('pending draft changes require a regular preview: ' + rel)
    fields = {'snapshot_id': snapshot.id, 'target_commit': snapshot.head,
              'base_commit': snapshot.base, 'state_sha256': checksum(statebytes),
              'branch': item['branch'], 'repo_path': str(snapshot.repo), 'reason': reason.strip(),
              'excluded_count': len(snapshot.excluded)}
    return fields, item, snapshot, statebytes


def recovery_manifest(backup, project, current_state):
    raw = optional_bytes(backup / '.recovery.json')
    if raw is not None:
        data = json.loads(raw)
        if (not isinstance(data, dict) or data.get('project_id') != project
                or data.pop('id', None) != digest(dump(data).encode())):
            die('invalid recovery manifest')
        return data
    # Previously released schema-3 plans were archived with successful backups.
    raw = optional_bytes(backup / '.staging' / 'preview-plan.json')
    if not raw or not current_state:
        die('no verifiable recovery manifest or archived plan')
    plan, state = json.loads(raw), json.loads(current_state)
    if (plan.get('schema_version') != 3 or plan.get('project_id') != project
            or plan.pop('plan_id', None) != state.get('plan_id')
            or digest(dump(plan).encode()) != state.get('plan_id')
            or plan.get('target_commit') != state.get('last_synced_commit')
            or plan.get('operation', 'apply') != 'apply'):
        die('archived plan does not match current publication')
    return {'state': [plan['state_sha256'], checksum(current_state)],
            'entries': {e['relative_path']: [e['target_sha256'], e['new_sha256']]
                        for e in plan['entries']}}


def restore_inputs(vault, project, name, item=None):
    parent = cfg(vault) / 'backups' / project
    backup = parent / name
    if (backup.parent != parent or backup.resolve() != backup or not backup.is_dir()
            or not re.fullmatch(r'[0-9]{8}T[0-9]{6}Z-[0-9a-f]{12}(-[0-9]+)?', backup.name)):
        die('invalid project backup path')
    current = optional_bytes(state_path(vault, project))
    data = recovery_manifest(backup, project, current)
    previous = optional_bytes(backup / 'previous-state.json')
    if data['state'] != [checksum(previous), checksum(current)]:
        die('backup or current sync state changed, restore in reverse order')
    if item is None:
        item = load_json(registry(vault), {'projects': {}})['projects'].get(project)
    kpath = project_knowledge_path(project, item)
    for raw in (previous, current):
        if raw is not None:
            parsed = json.loads(raw)
            if parsed.get('project_id') != project:
                die('backup state belongs to another project')
            if parsed.get('knowledge_path') is not None and parsed.get('knowledge_path') != kpath:
                die('project knowledge path changed, manual recovery required')
    root = note_root(vault, project, item)
    changes = []
    for rel, hashes in data['entries'].items():
        check_doc_name(rel)
        target = root / rel
        old, new = optional_bytes(target), optional_bytes(backup / rel)
        if hashes != [checksum(new), checksum(old)]:
            die('backup or live note changed: ' + rel)
        if old != new:
            changes.append((target, old, new))
    return {'backup': backup.name, 'recovery': data}, changes, current, previous


def review_maintenance(vault, args):
    """Preview by default. Confirmation must reference exactly that operation."""
    project, operation = args.project, args.action
    if args.confirm != bool(args.plan_id):
        die('execution requires both --plan-id and --confirm')
    if args.confirm and (args.reason is not None or args.snapshot is not None or args.backup is not None):
        die('use only the approved --plan-id and --confirm for execution')
    item, repo = sync_source(vault, project)
    stage = stage_root(vault, project)
    if not ID_RE.fullmatch(project) or stage.resolve() != stage:
        die('unsafe staging path')
    stage.mkdir(parents=True, exist_ok=True)
    with project_lock(vault, project):
        if args.confirm:
            planfile, planbytes, plan = read_plan(vault, project, args.plan_id, operation)
        else:
            plan = {'schema_version': 3, 'project_id': project, 'operation': operation,
                    'created_at': now(), 'nonce': os.urandom(16).hex()}
        head = git(repo, 'rev-parse', 'HEAD')
        if operation == 'acknowledge':
            snapshot_id = plan.get('snapshot_id', args.snapshot)
            reason = plan.get('reason', args.reason)
            fields, item, snapshot, current = acknowledge_inputs(vault, project, snapshot_id, reason)
            changes = []
        else:
            name = plan.get('backup', args.backup)
            if not name:
                die('restore requires --backup for preview')
            fields, changes, current, newstate = restore_inputs(vault, project, name, item)
            fields.update(head=head, registry=item)

        if not args.confirm:
            plan.update(fields)
            write_plan(vault, project, plan)
            print('PLAN ID: ' + plan['plan_id'])
            print(dump({'operation': operation, 'project_id': project, **fields}))
            if operation == 'acknowledge':
                print('NO NOTE CHANGES. Review the reason, scope and committed changes:')
                print(dump(snapshot.changes()))
            else:
                for target, old, new in changes + [(state_path(vault, project), current, newstate)]:
                    label = str(target.relative_to(vault))
                    print(('DELETE ' if new is None else 'RESTORE ') + label)
                    print(''.join(difflib.unified_diff((old or b'').decode().splitlines(True),
                                                       (new or b'').decode().splitlines(True),
                                                       'before/' + label, 'after/' + label)))
            return

        if any(plan.get(k) != v for k, v in fields.items()):
            die('approved inputs changed, preview again')
        if operation == 'acknowledge':
            state = release_state(project, item, snapshot, args.plan_id, 0)
            state.update(operation=operation, reason=fields['reason'], snapshot_id=snapshot.id,
                         base_commit=snapshot.base)
            newstate = dump(state).encode()

        def validate():
            if sync_source(vault, project) != (item, repo) or git(repo, 'rev-parse', 'HEAD') != head:
                raise Conflict('repository changed during ' + operation)
            if operation == 'acknowledge':
                if acknowledge_inputs(vault, project, snapshot_id, reason)[0] != fields:
                    raise Conflict('acknowledgement inputs changed')

        backup = commit_batch(vault, project, head, changes, current, newstate,
                              planfile, planbytes, validate)
        _, warnings = archive_staging(planfile, digest(planbytes), [], backup)
        print(dump({'operation': operation, 'project_id': project, 'plan_id': args.plan_id,
                    'changed_notes': len(changes), 'backup': str(backup),
                    'commit': json.loads(newstate)['last_synced_commit'] if newstate else None,
                    'cleanup_warnings': warnings}))


def main():
    p=argparse.ArgumentParser(description='Obsidian knowledge writer, Vault-side only')
    p.add_argument('--vault',default='.')
    sub=p.add_subparsers(dest='action',required=True)
    sub.add_parser('init')
    q=sub.add_parser('register');q.add_argument('--project',required=True);q.add_argument('--repo',required=True);q.add_argument('--branch',default='main')
    q.add_argument('--profile',choices=sorted(PROFILES),default='backend',help='knowledge domain profile')
    q.add_argument('--knowledge-path',help='optional Vault-relative notes directory')
    for a in ('status','inspect','files','read','search','ignore-temp','unignore','preview','apply'):
        q=sub.add_parser(a);q.add_argument('--project',required=True)
        if a in ('files','read','search','preview'):
            q.add_argument('--snapshot', required=a!='preview', help='snapshot_id from inspect')
        if a in ('ignore-temp','unignore'):
            q.add_argument('--path', action='append', required=True, help='exact path relative to Git root')
        if a=='read':
            q.add_argument('--path', required=True)
            q.add_argument('--base', action='store_true', help='read the previous published version')
        if a=='search':
            q.add_argument('--query',required=True)
            q.add_argument('--limit',type=int,default=30)
        if a=='apply':
            q.add_argument('--plan-id', required=True, help='full PLAN ID from the approved preview')
            q.add_argument('--confirm',action='store_true')
    for action in ('acknowledge', 'restore'):
        q = sub.add_parser(action, help='preview by default, execute with --plan-id and --confirm')
        q.add_argument('--project', required=True)
        q.add_argument('--plan-id')
        q.add_argument('--confirm', action='store_true')
        q.set_defaults(reason=None, snapshot=None, backup=None)
        if action == 'acknowledge':
            q.add_argument('--snapshot')
            q.add_argument('--reason')
        else:
            q.add_argument('--backup')
    a=p.parse_args();v=root(a.vault)
    if a.action in ('acknowledge', 'restore'):
        review_maintenance(v, a)
        return
    if a.action=='init':
        for d in (cfg(v)/'sync-state',cfg(v)/'staging',cfg(v)/'backups',v/'Backend-Knowledge'/'Projects'):d.mkdir(parents=True,exist_ok=True)
        if not registry(v).exists():atomic(registry(v),dump({'schema_version':2,'projects':{}}).encode())
        print('Initialized '+str(v)+' (no project sync state created)');return
    if a.action=='register':
        if not ID_RE.fullmatch(a.project):die('project ID must match lowercase slug')
        repo=canonical(a.repo)
        if not repo.is_dir() or canonical(git(repo,'rev-parse','--show-toplevel'))!=repo:die('repo must be Git root')
        git(repo,'rev-parse','--verify','refs/heads/'+a.branch)
        kpath = normalize_knowledge_path(a.knowledge_path) if a.knowledge_path else f'{PROFILES[a.profile]}/{a.project}'
        if safe_under(v, kpath) != v / Path(kpath):
            die('unsafe project notes directory')
        data=load_json(registry(v),{'schema_version':2,'projects':{}})
        kpath_obj = Path(kpath)
        for other_id, other_item in data['projects'].items():
            if other_id != a.project:
                other_obj = Path(project_knowledge_path(other_id, other_item))
                if kpath_obj == other_obj or kpath_obj.is_relative_to(other_obj) or other_obj.is_relative_to(kpath_obj):
                    die('knowledge path overlaps with project: ' + other_id)
        old=data['projects'].get(a.project)
        new={'repo_path':str(repo),'branch':a.branch,'profile':a.profile,'knowledge_path':kpath}
        if old:
            normalized_old = {**old, 'profile': project_profile(old),
                              'knowledge_path': project_knowledge_path(a.project, old)}
            if normalized_old != new:
                die('project exists with different details; manual migration required')
        data['projects'][a.project]=new;atomic(registry(v),dump(data).encode())
        print(dump({'registered':a.project,'repo_path':str(repo),'profile':a.profile,'knowledge_path':kpath}));return
    if a.action=='status':
        item,repo=source(v,a.project)
        head = git(repo, 'rev-parse', 'HEAD')
        records = temporary_config(v, a.project)
        active = active_ignores(repo, head, tree(repo, head), records) if records else set()
        state = load_json(state_path(v, a.project), {})
        print(dump({'registry':item, 'profile': project_profile(item),
                    'knowledge_path': project_knowledge_path(a.project, item),
                    'state':state, 'head':head, 'source':'git-head',
                    'temporary_ignores': sorted(active), 'expired_ignores':sorted(records.keys()-active)}))
        return
    if a.action in ('ignore-temp', 'unignore'):
        change_temporary(v, a.project, a.path, a.action=='unignore')
    elif a.action in ('inspect','files','read','search'): analyze(v,a)
    elif a.action=='preview':preview(v,a.project,a.snapshot)
    elif a.action=='apply':apply(v,a.project,a.confirm,a.plan_id)

if __name__=='__main__':
    try:main()
    except (Error,ValueError,OSError) as e:print('ERROR: '+str(e),file=sys.stderr);sys.exit(2)
