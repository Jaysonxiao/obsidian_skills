# Backend Profile (`--profile backend`)

Default published path: `Backend-Knowledge/Projects/<project_id>/`
Default domain tag: `backend-knowledge`

## Recommended note layout

```text
Backend-Knowledge/Projects/<project-id>/
  00-项目总览.md
  01-系统架构.md
  Modules/...
  APIs/...
  Database/...
  Flows/...
```

Prefer topic-specific notes over a 1:1 mirror of source directories.

## Initial analysis checklist

Inspect and verify against the pinned HEAD snapshot:

1. **Project structure & build**: multi-module layout (`pom.xml`, `build.gradle`, `pyproject.toml`, `package.json`, `go.mod`), runtime versions, profiles/environments, Dockerfiles and deployment topology.
2. **Entrypoints & architecture**: boot entrypoints, service/module boundaries, internal RPC/HTTP calls, service discovery, scheduled jobs, queues, serverless/stream workers.
3. **Authentication & authorization**: JWT/OAuth2/Cookie/SSO flows, RBAC guards, public/anonymous whitelists, tenant/workspace isolation.
4. **APIs & contracts**: controllers/routers, base prefixes, request/response schemas, status codes, streaming (SSE/WebSocket), webhooks, external integrations.
5. **Persistence & migrations**: relational/NoSQL/vector schemas, ORM mappers, Flyway/Liquibase/Alembic/Prisma migrations, read-write splitting, caches and locks.
6. **Core business flows**: end-to-end call chains from entrypoint through services, async workers, external calls and storage.
7. **Tests & engineering risks**: existing test coverage, hardcoded secrets/credentials (never copy secret values into notes—only note the risk and file/line location), misconfigured environment targets, exposed actuator/debug endpoints, port or migration conflicts.

## Incremental analysis checklist

- Compare changed/renamed/deleted files (`read --base` vs `read`) and trace downstream callers, API contracts, schemas, migrations and tests.
- Update only affected notes using full replacement AI-managed sections.
- If changes have no knowledge impact, use `acknowledge` after explicit approval.

## Note template

```markdown
---
title: 订单创建流程
tags:
  - backend-knowledge
  - order-service
project_id: order-service
layer: backend
---

# 订单创建流程

<!-- BEGIN GENERATED -->
## 概述

依据代码验证的流程，关联 [[01-系统架构]] 和 [[Modules/订单模块|订单模块]]。

## 关键路径

- 请求入口：`src/.../OrderController.java:L20-L45`（在目标 commit 验证）
- 数据持久化：`src/.../OrderRepository.java:L30-L65`（在目标 commit 验证）

## 未确认项

- ...
<!-- END GENERATED -->

## 我的笔记

此区域由人工维护，Writer 不覆盖。
```
