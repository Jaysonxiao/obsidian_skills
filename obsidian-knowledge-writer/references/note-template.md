# Obsidian note authoring template

Use the domain-specific template for **new** notes:

- `backend`: `references/profiles/backend.md`
- `frontend`: `references/profiles/frontend.md`
- `fullstack`: `references/profiles/fullstack.md`

Preserve all bytes outside the generated markers for existing notes.

```markdown
---
title: 示例主题笔记
tags:
  - backend-knowledge # or frontend-knowledge / fullstack-knowledge
  - order-service
project_id: order-service
layer: backend # or frontend / fullstack
---

# 示例主题笔记

<!-- BEGIN GENERATED -->
## 概述

依据代码验证的说明，关联 [[01-系统架构]]。

## 关键路径

- 入口：`src/...:L20-L45`（在目标 commit 验证）

## 未确认项

- ...
<!-- END GENERATED -->

## 我的笔记

此区域由人工维护，Writer 不覆盖。
```

Use relative note names that do not collide across projects; prefer full path-qualified wikilinks when linking across repositories (for example `[[Backend-Knowledge/Projects/order-service/APIs/订单接口|订单接口]]` or `[[Frontend-Knowledge/Projects/order-web/Pages/工作台|工作台]]`). In tables escape wikilink alias pipes: `[[note\|alias]]`. Do not claim generated source code references are clickable unless the user configures a matching link handler. YAML properties outside markers are treated as human-owned on future updates. Creating a new note is allowed; modifying an unmarked note automatically is forbidden.
