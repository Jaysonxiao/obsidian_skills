# Reader project configuration

Place a `.obsidian-knowledge.json` file at the business repository root:

```json
{
  "project_id": "order-service",
  "vault_path": "/Users/you/Documents/MyVault"
}
```

This file is machine-local configuration: absolute paths will differ between colleagues and OSes. If committed to Git, avoid user-specific paths; prefer excluding it via `.git/info/exclude` or project `.gitignore`, or generate per-developer configuration. Never store credentials in it.

The project identity must match Writer's `.knowledge-config/projects.json`. Reader resolves the project notes directory in order: optional `"knowledge_path"` in `.obsidian-knowledge.json`, then `projects.<project_id>.knowledge_path` (or `profile`) from `<vault>/.knowledge-config/projects.json` (e.g. `Backend-Knowledge/Projects/<project_id>`, `Frontend-Knowledge/Projects/<project_id>`, or `Fullstack-Knowledge/Projects/<project_id>`), falling back to `<vault>/Backend-Knowledge/Projects/<project_id>/` when no registry entry exists. Reader reads the sync version from `<vault>/.knowledge-config/sync-state/<project_id>.json` and keeps the repository and Vault read-only. Install the complete `scripts/` directory, including `note_search.py`, `knowledge_ignore.py` and `local_cache.py`.

Search uses a private local candidate index in `$XDG_CACHE_HOME/obsidian-knowledge` or `~/.cache/obsidian-knowledge`. It stores file stamps, hashed paths and links, and character-pair bitmaps. Each search checks metadata for changes and reads matching candidates and returned neighbours from disk. A single-character query may require a full read. Set `"search_cache": false` to disable indexing. An unavailable cache falls back to a full search.

## Searching across modules

`search` expands common backend, frontend and fullstack terms in Chinese and English. To add project vocabulary, optionally include a `synonyms` property in the local configuration.

```json
{
  "project_id": "order-service",
  "vault_path": "/Users/you/Documents/MyVault",
  "synonyms": [
    ["履约中台", "拣配中心", "fulfillment hub"],
    ["撤单", "终止订购"]
  ]
}
```

Each group requires two or more distinct nonempty strings. Terms are equivalent in both directions. Overlapping groups merge with each other and the built-in vocabulary. Use groups only for equivalent terms. Use links for distinct operations such as cancellation and releasing inventory.

The search ranks phrase and term coverage, giving extra weight to file stems, Markdown headings, titles, aliases and tags. Known Chinese phrases can be joined without spaces. Each concept contributes once per match type, so repeating a keyword does not raise its weight. The first three full matches can bring in one-hop neighbours through incoming and outgoing Obsidian wikilinks. Use unique short names or project-relative paths such as `[[Modules/库存#解锁|释放库存]]`. Ambiguous short names are skipped. `--direct-only` disables this step while retaining synonym expansion.

After the status line each result keeps `path`, `score` and `snippets` and adds `matched_terms`. A result promoted through a link also includes `related_via.path` (the matching note) and `related_via.direction` (`outgoing` if the matching note links to this result, `backlink` if the result links back). Scores rank results within this query. Search still skips symlinks and notes over 500,000 bytes.

## Reading the status header

`status`, `search` and `show` all print the same JSON fields on the first line. Check both `freshness` and `working_tree_dirty`.

| `freshness` | Meaning |
|---|---|
| `current` | The published SHA matches HEAD and no changes remain after filtering. |
| `scope-changed` | The SHA matches but the effective set of excluded committed paths changed. Review the scope in Writer. |
| `working-tree-dirty` | The SHA matches and at least one local change remains after filtering. |
| `stale-or-diverged` | The published SHA differs from HEAD, regardless of local changes. |
| `unknown` | The SHA comparison is unavailable, or the SHAs match but the working tree check failed. |

`knowledge_scope_changed` compares effective exclusions at the same commit. It is null for a different or unavailable commit, states predating exclusion hashes or failed verification. Legacy states retain SHA and working tree checks. Scope changes take precedence over dirty status, and `working_tree_dirty` still reports edits. Unverifiable scope cannot produce `current` when a recorded scope exists.

`working_tree_dirty` covers staged changes, unstaged changes and untracked files after exclusions. It is `null` if the check was unavailable. Git-ignored untracked files and the active untracked Reader configuration are excluded. Once staged or tracked, changes to that configuration count unless explicitly ignored. Reader disables Git's optional index writes. Search and note display remain available when Git is unavailable.

## Local debugging exclusions

Reader uses the repository root's UTF-8 `.knowledgeignore`, falling back to its committed copy if absent. Use Git ignore patterns including `**`, root anchors and `!` exceptions. The rule file itself does not trigger a warning. A rename counts if either path remains visible.

Reader also reads `<vault>/.knowledge-config/temporary-ignores/<project_id>.json` when present. Writer owns these records. Reader never invokes Writer or modifies the records. A rule applies to the recorded committed file version until its path changes in committed history or the user removes the rule via Writer. Unrelated commits keep it active. Permanent rules remain independent. No setup is needed when the project has no temporary records.

`ignored_change_count` counts distinct changed paths filtered by these rules, excluding control files already omitted. The count is informational. If the rules cannot be verified, `ignore_warning` explains that local changes were counted without these exclusions. Ignoring edits never overrides a mismatch between HEAD and the published SHA.
