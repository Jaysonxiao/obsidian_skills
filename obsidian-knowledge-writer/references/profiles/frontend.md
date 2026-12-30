# Frontend Profile (`--profile frontend`)

Default published path: `Frontend-Knowledge/Projects/<project_id>/`
Default domain tag: `frontend-knowledge`

## Recommended note layout

```text
Frontend-Knowledge/Projects/<project-id>/
  00-项目总览.md
  01-前端架构与工程化.md
  Pages/...
  Components/...
  State/...
  Integrations/...
  Flows/...
```

Prefer business-domain notes (e.g. `Pages/工作台与项目管理.md`, `Integrations/00-后端接口映射与鉴权契约.md`) rather than mirroring every component file.

## Recommended `.knowledgeignore` for frontend repositories

Frontend repositories often commit large lockfiles, static assets or multi-locale JSON bundles that crowd `files`, `search` (capped at 200 hits / 500 chars per line) and incremental diffs. Before first full analysis, suggest checking or adding a repository-root `.knowledgeignore`:

```gitignore
# Dependency lockfiles and build/test artifacts
pnpm-lock.yaml
package-lock.json
yarn.lock
/dist/
/build/
/.output/
/coverage/
*.min.js
*.min.css
*.map
*.snap

# Heavy static media, fonts and icon bundles
*.svg
*.woff
*.woff2
*.ttf
*.eot

# Optional: if many i18n locale files exist, exclude non-baseline languages
# src/locales/*.json
# !src/locales/en.json
# !src/locales/zh-CN.json
```

If lockfiles or locale files are excluded, note the exclusion in `00-项目总览.md` without guessing their contents.

## Initial analysis checklist

Inspect and verify against the pinned HEAD snapshot (tailored for **Vue 3 + TypeScript + Ant Design Vue + Vite + pnpm + Pinia + Axios**, and adaptable to React/Next/Webpack projects):

1. **Workspace, runtime & build system**:
   - `package.json`, `pnpm-workspace.yaml` (Monorepo apps/packages), Node/pnpm engine constraints, scripts (`dev`/`build`/`type-check`/`lint`/`test`).
   - `vite.config.*`, `tsconfig*.json` (path aliases such as `@/*`, strictness, auto-import plugins like `unplugin-auto-import` / `unplugin-vue-components`), `.env` / `.env.*` environment files, `Dockerfile` and `nginx.conf` (SPA fallback, reverse-proxy prefixes).
2. **Application bootstrap & UI foundation**:
   - `index.html`, `src/main.ts`, root `App.vue`, global plugins, **Ant Design Vue** registration (full vs on-demand), custom theme tokens / ConfigProvider, CSS/Less/Tailwind conventions, i18n initialization.
3. **Routing, layouts & access control**:
   - `src/router/**` route tree, lazy-loaded views, nested layouts, route `meta` fields (`requiresAuth`, `roles`, `permissions`, `keepAlive`, menu visibility).
   - Navigation guards (`beforeEach` / `afterEach`), dynamic route injection, menu/button-level permission directives (`v-permission` / composables), login/SSO redirect & 401/403 handling.
4. **State management & composables**:
   - **Pinia** stores (`src/stores/**`, `defineStore` options vs setup syntax): state shape, persisted fields (`localStorage` / `sessionStorage` / cookies), user/token/workspace context, cross-store dependencies and reset-on-logout behavior.
   - Shared composables (`src/composables/**` / `src/hooks/**`): polling, pagination, upload progress, WebSocket/SSE lifecycle and cleanup (`onUnmounted`).
5. **API client layer & backend contract mapping (`Integrations/`)**:
   - **Axios** instances (`src/utils/request.*`, `src/api/**`): `baseURL`, Vite dev proxy vs production Nginx/Ingress prefixes (e.g. `/portal-api`, `/mm-api`, `/auth-api`, `/chat-api`), timeout, request interceptors (token/cookie/workspace/trace headers), response interceptors (business code unwrapping, 401 token refresh/re-login queue, global error toast), request cancellation (`AbortController`).
   - Streaming/binary endpoints: `fetch` / `EventSource` SSE streams, S3/OSS presigned upload/download, Blob file exports.
   - **Cross-repo contract verification**: When related backend notes already exist in the Vault (e.g. `Backend-Knowledge/Projects/<service>/`), cross-check API prefixes, key endpoints, auth mechanism and environment URLs. Link them explicitly with full-path wikilinks (e.g. `[[Backend-Knowledge/Projects/flow-service/APIs/00-服务接口全景与鉴权契约|flow-service 接口全景]]`) and flag any mismatched routes, deprecated endpoints or env misconfigurations.
6. **Core pages, complex components & user flows**:
   - Key pages (`Pages/`) and high-complexity reusable/business components (`Components/`): props/emits/slots, form validation rules (`a-form` / `a-table` patterns), media/editor/chat/task workspaces.
   - End-to-end user journeys (`Flows/`): authentication & SSO, workspace switching, file upload & async task polling, streaming AI chat, error recovery.
7. **Tests & frontend engineering/security risks**:
   - Unit/component/E2E tests (Vitest/Jest/Playwright/Cypress).
   - Risks: secrets accidentally exposed via `VITE_*` client env vars, prod `.env` pointing to QA/dev backends, unsafe `v-html` / unsanitized rich text (XSS), leaked timers/SSE/listeners on route change, frontend-only permission hiding, unguarded token storage. Never copy secret values into notes.

## Incremental analysis checklist

- Inspect changed/renamed/deleted files (`read --base` vs `read`) and trace affected routes, Pinia stores, Axios API modules, shared composables, Ant Design Vue forms/tables and downstream pages.
- Distinguish pure styling/copy tweaks from architectural, route/permission, state or API-contract changes.
- Verify whether API request/response changes affect cross-linked backend notes in the Vault and note contract changes explicitly.

## Note template

```markdown
---
title: 工作台与任务提交链路
tags:
  - frontend-knowledge
  - flow-web
project_id: flow-web
layer: frontend
---

# 工作台与任务提交链路

<!-- BEGIN GENERATED -->
## 概述

依据代码验证的前端交互与接口编排链路，关联 [[01-前端架构与工程化]]、[[State/工作空间与认证状态]] 及后端 [[Backend-Knowledge/Projects/flow-service/APIs/00-服务接口全景与鉴权契约|flow-service 接口全景]]。

## 关键路径

- 路由与权限守卫：`src/router/index.ts:L25-L68`（在目标 commit 验证）
- 状态管理（Pinia）：`src/stores/task.ts:L18-L74`（在目标 commit 验证）
- 接口调用（Axios）：`src/api/task.ts:L12-L46` -> `POST /portal-api/...`（在目标 commit 验证）

## 后端契约与风险提示

- ...

## 未确认项

- ...
<!-- END GENERATED -->

## 我的笔记

此区域由人工维护，Writer 不覆盖。
```
