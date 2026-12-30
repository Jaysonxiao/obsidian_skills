# Code analysis checklist

## Common rules (all profiles)

Use the snapshot ID returned by `inspect` for every source query and preview. Use `files` to locate visible files, `search` for literal symbols, and `read` to verify exact lines. For modifications compare `read --base` with `read`. For renames use the old path with `--base`. Treat an addition as a full read, including files that have re-entered scope. Do not cite, search or follow references outside this filtered inventory. If a local file differs from HEAD, only its committed contents can serve as evidence.

For incremental updates inspect Git changed paths AND affected usages; do not confuse code edits with knowledge changes. Verify references against current HEAD and write code evidence `relative/path:Lx-Ly`. Never invent endpoints, routes, store fields, database columns or workflows. Mention uncertainty explicitly. Exclude secrets and customer data. Prefer a concise project overview plus topic-specific notes, not a mirror of source folders.

## Domain profiles (load based on project `profile`)

Check `profile` returned by `status` / `inspect` and load the matching checklist before analyzing:

- `backend` (default): read `references/profiles/backend.md` (modules, APIs, databases/migrations, backend flows, runtime/deployment).
- `frontend`: read `references/profiles/frontend.md` (pages/routes/permissions, components, Pinia/state, Axios/API client mapping, Vite/pnpm/env/proxy, cross-repo backend contract verification, frontend `.knowledgeignore` preset).
- `fullstack`: read `references/profiles/fullstack.md` (frontend + Node.js/Express BFF/server middleware, shared contracts, env boundary isolation, end-to-end Browser -> Express -> upstream flows).
