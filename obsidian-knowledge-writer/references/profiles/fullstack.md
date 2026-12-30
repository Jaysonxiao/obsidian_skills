# Fullstack / Web + BFF Profile (`--profile fullstack`)

Default published path: `Fullstack-Knowledge/Projects/<project_id>/`
Default domain tag: `fullstack-knowledge`

Use this profile when a single Git repository owns both the web frontend (e.g. **Vue 3 + TypeScript + Ant Design Vue + Vite + pnpm + Pinia + Axios**) and a **Node.js + Express** backend/BFF/SSR/API layer.

## Recommended note layout

```text
Fullstack-Knowledge/Projects/<project-id>/
  00-项目总览.md
  01-全栈架构与工程化.md
  Pages/...            # Frontend routes, layouts, permissions and views
  Components/...       # Key UI and business components
  State/...            # Pinia stores, composables, session/workspace state
  Server/...           # Express app, middleware chain, BFF controllers/services
  APIs/...             # Express HTTP/SSE endpoints & upstream backend integrations
  Database/...         # Only if this repo directly owns schemas/migrations/Redis
  Flows/...            # End-to-end Browser -> Pinia/Axios -> Express -> Upstream/DB flows
```

## Recommended `.knowledgeignore`

Start from the frontend ignore list in `profiles/frontend.md` (`pnpm-lock.yaml`, `/dist/`, `/build/`, `/coverage/`, `*.min.*`, `*.map`, `*.snap`, heavy `*.svg`/fonts/extra locales) and also exclude compiled server output if committed (e.g. `/server/dist/`).

## Initial analysis checklist

Apply the **Frontend checklist** (`profiles/frontend.md`) plus the **Node.js + Express backend/BFF checklist** below:

1. **Monorepo / dual-runtime build & deployment**:
   - `package.json` / `pnpm-workspace.yaml` layout: frontend workspace, Express server workspace, shared types/contracts package (`shared/` / `packages/types`).
   - Dev vs prod topology: Vite dev proxy to Express vs Express serving Vite static `dist/` + SPA history fallback, process manager / Docker / K8s ports and health checks.
2. **Express server architecture & middleware pipeline (`Server/`)**:
   - Server entrypoint (`server/index.ts` / `app.ts`), port/env loading, graceful shutdown.
   - Ordered middleware chain: CORS, helmet/security headers, cookie/session parser, auth/JWT verification or token forwarding, body size limits, multipart/file upload (`multer`/stream), rate limiting, logging/trace-id, centralized error handler.
3. **BFF API routes & upstream integrations (`APIs/`)**:
   - Express routers (`express.Router()`), validation schemas, request/response shaping.
   - Upstream HTTP/Axios/proxy forwarding (`http-proxy-middleware` or Axios clients to Java/Python microservices), SSE/WebSocket proxying, credential/cookie/header passthrough, timeout and retry behavior.
   - Direct persistence (if any): DB clients, ORM/migrations, Redis session/cache keys.
4. **Frontend ↔ Express ↔ Upstream end-to-end flows (`Flows/`)**:
   - Trace the complete path: Vue page/component -> Pinia action -> Axios call -> Vite proxy / Express route -> Express middleware/service -> upstream backend or DB -> UI state update.
   - Cross-link upstream backend notes in the Vault (`[[Backend-Knowledge/Projects/<service>/00-项目总览|<service>]]`) whenever the Express BFF or frontend calls another registered repository.
5. **Fullstack-specific risks**:
   - **Env boundary leakage**: server-only secrets (`process.env.*`) accidentally prefixed with `VITE_*` or bundled into client code.
   - **Auth/CSRF/CORS gaps**: cookie `HttpOnly`/`Secure`/`SameSite` flags, overly permissive CORS (`origin: '*'`, `credentials: true`), missing auth middleware on BFF routes, SPA fallback swallowing `/api/*` 404s.
   - **Shared type drift**: frontend Axios types diverging from Express handler responses or upstream service contracts.

## Incremental analysis checklist

- Identify whether changes touch client-only code, Express BFF/server code, shared types, or both sides of a contract.
- Whenever Express routes, middleware or shared DTOs change, verify both frontend Axios callers and upstream backend assumptions.

## Note template

```markdown
---
title: 全栈任务创建与代理链路
tags:
  - fullstack-knowledge
  - demo-web
project_id: demo-web
layer: fullstack
---

# 全栈任务创建与代理链路

<!-- BEGIN GENERATED -->
## 概述

依据代码验证的端到端链路（Vue 3 页面 -> Pinia/Axios -> Express BFF -> 上游服务），关联 [[01-全栈架构与工程化]] 与 [[APIs/00-BFF接口与上游映射]]。

## 关键路径

- 前端入口与状态：`web/src/views/TaskCreate.vue:L15-L70`、`web/src/stores/task.ts:L20-L55`
- 前端接口封装：`web/src/api/task.ts:L10-L32`
- Express 路由与中间件：`server/src/routes/task.ts:L12-L48`、`server/src/middlewares/auth.ts:L8-L35`
- 上游调用：`server/src/services/upstream.ts:L22-L60` -> 关联 [[Backend-Knowledge/Projects/flow-service/00-项目总览|flow-service]]

## 风险与未确认项

- ...
<!-- END GENERATED -->

## 我的笔记

此区域由人工维护，Writer 不覆盖。
```
