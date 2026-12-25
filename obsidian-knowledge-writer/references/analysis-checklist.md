# Code analysis checklist

Use the snapshot ID returned by `inspect` for every source query and preview. Use `files` to locate visible files, `search` for literal symbols, and `read` to verify exact lines. For modifications compare `read --base` with `read`. For renames use the old path with `--base`. Treat an addition as a full read, including files that have re-entered scope. Do not cite, search or follow references outside this filtered inventory. If a local file differs from HEAD, only its committed contents can serve as evidence.

For initial documentation inspect: project structure, runtime and build system, boot entrypoints, architecture, service/component responsibilities, API endpoints/contracts, core business paths, persistence schema/migrations, external integrations, config/deployment, tests and known risks.

For incremental updates inspect Git changed paths AND affected usages; do not confuse code edits with knowledge changes. Verify references against current HEAD and write code evidence `relative/path:Lx-Ly`. Never invent endpoints, database fields or workflows. Mention uncertainty explicitly. Exclude secrets and customer data. Prefer a concise project overview plus topic-specific notes, not a mirror of source folders.
