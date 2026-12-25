# Obsidian note authoring template

Use this shape for **new** notes. Preserve all bytes outside the generated markers for existing notes.

```markdown
---
title: 订单创建流程
tags:
  - backend-knowledge
  - order-service
project_id: order-service
---

# 订单创建流程

<!-- BEGIN GENERATED -->
## 概述

依据代码验证的流程，关联 [[01-系统架构]] 和 [[订单模块]]。

## 关键路径

- 请求入口：`src/.../OrderController.java:L20-L45`（在目标 commit 验证）
- 数据持久化：`src/.../OrderRepository.java:L30-L65`（在目标 commit 验证）

## 未确认项

- ...
<!-- END GENERATED -->

## 我的笔记

此区域由人工维护，Writer 不覆盖。
```

Use relative note names that do not collide across projects; prefer full path-qualified wikilinks if necessary. In tables escape wikilink alias pipes: `[[note\|alias]]`. Do not claim generated source code references are clickable unless the user configures a matching link handler. YAML properties outside markers are treated as human-owned on future updates. Creating a new note is allowed; modifying an unmarked note automatically is forbidden.
