# Obsidian Skills

用 Codex Skill 将本地 Git 仓库的业务知识和 Agent 会话中的长期经验整理成 Obsidian 笔记，供开发、学习和复盘时查阅。

例如，排查「撤单后库存为什么没有释放」时，Reader 可以从「取消订单」找到「撤单」笔记，再沿 Obsidian 双链定位库存模块。修复代码并提交后，Writer 会从上次同步的提交开始分析变更，给出待更新笔记的完整差异。

[安装](#安装) · [首次发布](#首次发布) · [日常查阅](#日常查阅) · [增量维护](#增量维护) · [完整中文手册](./Obsidian双Skill安装与使用手册.md)

[Memory Writer 试用](#memory-writer-试用) · [从 Agent 会话沉淀长期记忆的设计、MVP 范围与迭代计划](./docs/memory-system.md) · [独立 AI 抽检与时效复核方案](./docs/memory-validation.md)

| Skill | 在哪里使用 | 主要功能 |
| --- | --- | --- |
| [Memory Writer](./obsidian-memory-writer/SKILL.md)（试用） | Vault 根目录 | 按项目整理会话，AI 预分类、独立抽检、预览发布和查询 |
| [Writer](./obsidian-knowledge-writer/SKILL.md) | Obsidian 仓库（Vault）根目录 | 按领域 Profile（`backend` / `frontend` / `fullstack`）从 Git HEAD 分析架构、页面/组件/状态、接口、数据表和业务流程，生成带源码引用的草稿，审批后发布并备份 |
| [Reader](./obsidian-code-reader/SKILL.md) | 业务代码仓库根目录 | 只读检索已发布笔记（自动按 Vault 注册表定位前后端项目目录），支持中英文同义词、双链和反向链接，提示知识版本、分析范围及本地改动 |

项目代码知识可单独使用 Writer，需要在编码时查阅的项目再安装 Reader。Memory Writer 可以独立安装。

## Memory Writer 试用

在本仓库根目录执行。需要 macOS 或 Linux、Python 3.9+ 和已用 Obsidian 打开过的 Vault。替换示例路径。

```bash
export VAULT="$HOME/Documents/MyVault"
mkdir -p "$VAULT/.agents/skills"
cp -R obsidian-memory-writer "$VAULT/.agents/skills/"
```

在该 Vault 根目录重新打开 Codex，按需发起请求。

- 「使用 $obsidian-memory-writer 发现本地 Codex、Antigravity 和 Claude Code 的项目分组，先不要提炼正文。」
- 「根据项目说明和订单项目的会话样本，先给我确认功能地图，不要生成笔记。」
- 「整理纯聊天中的英语学习内容，先让我确认主题分类。」
- 「使用 $obsidian-memory-writer 查询库存扣减的当前结论和历史变化，列出证据。」
- 「给我一份已发布结论的随机抽检清单，检查过时信息。」

代码项目先依据项目资料和会话抽样拟定功能地图，纯聊天沿用话题聚类。两种模式首次使用或调整分类时都需要人工确认。地图确认仅保存在本机，正式发布后可通过 `index 项目名` 查看项目级 `_index.md`。

新增笔记按 `Memory/项目名/功能点/具体内容.md` 归档，例如 `Memory/Obsidian/obsidian-memory-writer/日志非空但提取为零.md`。每个功能自动维护 `_index.md`，按场景分组，突出风险并链接来源笔记。用 `index Obsidian/obsidian-memory-writer` 只读查阅已发布索引。扫描默认跳过已识别的子 Agent 会话，保留含实质发现的进度消息。分类时按当前项目注册信息查找已发布的代码笔记，供 Agent 判断重复内容。

从会话场景的来源脚注可打开 Knowledge Writer 代码笔记。从代码页可通过 Obsidian 反向链接或 Memory Writer 的 `backlinks 项目ID "代码页相对路径.md"` 回查。命令只返回同项目的有效记忆，跳过有争议的场景，不改写代码页。

[地图确认流程](./obsidian-memory-writer/references/project-map.md) · [功能笔记示例](./obsidian-memory-writer/references/features.md) · [工作流程](./obsidian-memory-writer/references/workflow.md) · [独立复核文件协议](./obsidian-memory-writer/references/review.md)

**当前为手动试用版。** Agent 执行分类、提炼与判断，Python 脚本处理本地扫描、索引、抽样和审批。独立复核需另一个获准使用的模型，通过 JSON 交接，脚本不联网、不验证真实模型身份。未复核时可保留草稿，不能发布。正式笔记位于当前 Vault 的 `Memory/`。SQLite 和备份在用户主目录下，首次使用可能需要文件访问授权。

目前支持 Codex、Claude Code 和 Antigravity 桌面端及 CLI 的部分本地 JSONL 格式。Antigravity 需要可读的项目索引和单一本地工作区。支持清洗后的批次抽检、独立来源抽样和已发布结论抽查。自动脱敏和跨格式去重有局限。撤回只覆盖本机托管结论，无法清除所有备份。尚未实现定时调度。完整设计文档包含后续目标。

```bash
python3 -m unittest discover -s obsidian-memory-writer/tests
```

## 安装

以下步骤用于原有的代码知识 Writer 和 Reader。仅使用会话记忆时，可跳过本节。

准备好 Codex、Git、Python 3.9+ 和一个已用 Obsidian 打开过的 Vault（根目录含 `.obsidian/`）。脚本只用 Python 标准库。以下命令适用于 macOS / Linux，Writer 发布需要本地文件系统支持目录锁、硬链接和原子文件交换。

### 1. 复制两个 Skill

在业务仓库和 Vault 之外克隆本项目。以下示例使用项目 ID `order-service`，请先替换两个本机路径和分支名。业务仓库应至少有一次提交，并已切到要同步的本地分支。

```bash
git clone https://github.com/Jaysonxiao/obsidian_skills.git
cd obsidian_skills

export VAULT="$HOME/Documents/MyVault"
export REPO="$HOME/workspace/order-service"
export BRANCH="main"

mkdir -p "$VAULT/.agents/skills" "$REPO/.agents/skills"
cp -R obsidian-knowledge-writer "$VAULT/.agents/skills/"
cp -R obsidian-code-reader "$REPO/.agents/skills/"

export WRITER="$VAULT/.agents/skills/obsidian-knowledge-writer/scripts/knowledge.py"
export READER="$REPO/.agents/skills/obsidian-code-reader/scripts/read_knowledge.py"
```

后续命令沿用同一终端的变量。安装后重新打开 Codex 会话，确保 Vault 会话能读取业务仓库，业务仓库会话能读取 Vault。

### 2. 注册业务仓库

```bash
python3 "$WRITER" --vault "$VAULT" init
# 后端仓库（默认 --profile backend，发布到 Backend-Knowledge/Projects/<id>/）
python3 "$WRITER" --vault "$VAULT" register --project order-service --repo "$REPO" --branch "$BRANCH"
# 前端仓库（发布到 Frontend-Knowledge/Projects/<id>/）
python3 "$WRITER" --vault "$VAULT" register --project order-web --repo "$WEB_REPO" --branch "$BRANCH" --profile frontend
# 全栈 / Web+BFF 仓库（如 Vue 3 + Express，发布到 Fullstack-Knowledge/Projects/<id>/）
python3 "$WRITER" --vault "$VAULT" register --project portal-app --repo "$APP_REPO" --branch "$BRANCH" --profile fullstack

python3 "$WRITER" --vault "$VAULT" inspect --project order-service
```

首次检查应返回 `mode: initial`、项目 `profile` / `knowledge_path`、目标提交 `target_commit` 和快照标识 `snapshot_id`。此时还没有发布笔记。后续添加项目时，换一个项目 ID 并按项目类型选择 `--profile` 注册即可（也支持可选 `--knowledge-path` 自定义 Vault 内相对目录）。前端或全栈仓库建议先参考 [前端 Profile](./obsidian-knowledge-writer/references/profiles/frontend.md) 配置 `.knowledgeignore` 排除锁文件与大体积静态资源。

### 3. 配置 Reader

在业务仓库根目录创建 `.obsidian-knowledge.json`。项目 ID 要与注册时一致，`vault_path` 填写本机绝对路径，JSON 中的 `$HOME` 不会自动展开。

```json
{
  "project_id": "order-service",
  "vault_path": "/Users/you/Documents/MyVault"
}
```

如果 Reader 只在本机使用，可将以下两行加入业务仓库的 `.git/info/exclude`，避免误提交个人配置或把新安装的 Skill 计为未跟踪改动。

```gitignore
/.obsidian-knowledge.json
/.agents/skills/obsidian-code-reader/
```

## 首次发布

在 **Vault 根目录**打开 Codex，发送下面的请求。Codex 负责理解代码和起草 Markdown，Python 脚本负责读取快照、校验差异和写入文件。

> 使用 `$obsidian-knowledge-writer` 为 `order-service` 做首次全量分析。梳理项目入口、模块职责、API、数据库和订单取消流程。重要结论标注源码路径和行号，区分已验证事实和推断。先生成草稿，展示完整 Diff 和 PLAN ID，等我确认后再发布。

审阅代码证据和笔记差异，检查是否含有密钥或敏感配置。确认后可在同一会话明确批准该计划，或在终端用审阅时记录的完整 ID 执行发布。

```bash
PLAN_ID='替换为已批准预览中的完整 PLAN ID'
python3 "$WRITER" --vault "$VAULT" apply --project order-service --plan-id "$PLAN_ID" --confirm
```

**每次重新预览都会使旧批准失效。** `snapshot_id` 用于固定分析输入，`PLAN ID` 用于确认本次发布内容。两者不能混用。

| 在 Vault 中查看 | 相对路径 |
| --- | --- |
| 发布前的草稿 | `.knowledge-config/staging/<project-id>/drafts/` |
| 发布后的正式笔记 | 按 Profile 对应 `Backend-Knowledge/Projects/<id>/`、`Frontend-Knowledge/Projects/<id>/` 或 `Fullstack-Knowledge/Projects/<id>/` |
| 上次同步的提交和分析范围 | `.knowledge-config/sync-state/<project-id>.json` |
| 发布前的备份及本轮归档草稿 | `.knowledge-config/backups/<project-id>/` |

已发布笔记中，Writer 只更新 `<!-- BEGIN GENERATED -->` 和 `<!-- END GENERATED -->` 之间的内容。个人备注和需要保留的 YAML 属性请放在标记外。可参考[笔记模板](./obsidian-knowledge-writer/references/note-template.md)。

## 日常查阅

首次发布成功后，在**业务仓库根目录**打开 Codex。

> 使用 `$obsidian-code-reader` 查阅订单取消的状态限制和库存释放逻辑。先说明知识版本是否与当前代码一致，再结合源码核对调用链，列出相关笔记和代码位置。

也可以直接检索。将最后一行的笔记路径换成搜索结果中的 `path`。

```bash
cd "$REPO"
python3 "$READER" status
python3 "$READER" search --query '取消订单' --limit 5
python3 "$READER" show --note 'Flows/订单取消.md'
```

三个命令的首行都会输出状态。搜索结果中的 `matched_terms` 表示命中的词，`related_via` 表示通过哪篇笔记的链接找到关联内容。可用 `--direct-only` 关闭关联扩展，也可以[配置团队同义词](./obsidian-code-reader/references/configuration.md)。

| `freshness` | 如何处理 |
| --- | --- |
| `current` | 提交一致，未发现需要提醒的范围变化或本地改动 |
| `working-tree-dirty` | 检查未提交的代码，它可能与已发布笔记不同 |
| `scope-changed` | 已提交文件的忽略范围有变化，用 Writer 复核受影响的文件 |
| `stale-or-diverged` | 同步提交与 HEAD 不同，先核对分支和代码版本 |
| `unknown` | 无法确认新旧，检查 Git、同步记录和忽略规则 |

## 增量维护

代码提交到注册分支后，回到 **Vault 的 Codex 会话**。

> 使用 `$obsidian-knowledge-writer` 增量更新 `order-service`。从上次同步提交开始，检查变更文件、调用方和测试，只更新受影响的笔记。展示完整 Diff 和 PLAN ID。如果知识无需变化，请说明理由，等我确认。

| 常见场景 | 操作 |
| --- | --- |
| 本地改了服务地址，想保留联调代码 | Writer 直接读取 HEAD 中的正式版本，工作区改动不会进入分析。Reader 会单独提示未提交改动。 |
| 长期排除测试目录 | 在业务仓库根目录的 `.knowledgeignore` 中加入 `/local-tests/`。两个 Skill 共用规则，规则不会阻止 Git 提交。 |
| 暂时跳过某个已提交文件 | 用 Writer 的 `ignore-temp` 指定文件。该文件在提交历史中发生变化时，规则自动失效，也可用 `unignore` 提前解除。 |
| 只改了注释，无需更新笔记 | 已有发布记录且复核后确认没有知识影响时，用 `acknowledge` 记录原因、更新同步基线。普通发布会拒绝空变更。 |
| 希望撤销一次发布 | 用 `restore` 预览要恢复的笔记和同步记录，尤其注意将移除的新增笔记。遇到人工编辑冲突时先停下核对。 |

`acknowledge` 和 `restore` 都需要单独预览并明确批准，完整命令见[安装与使用手册](./Obsidian双Skill安装与使用手册.md)。发布使用项目锁、逐文件校验和失败回滚，跨设备同步或断电仍可能造成冲突。请为 Vault 保留独立备份。

## 测试与维护

在本项目根目录运行。测试和默认性能基准使用临时 Git 仓库和 Vault。

```bash
python3 -B -m unittest discover -s obsidian-knowledge-writer/tests
python3 -B -m unittest discover -s obsidian-code-reader/tests
python3 -B tools/sync_shared.py --check
python3 -B tools/benchmark.py
```

升级时更新完整的 Skill 目录并重新打开 Codex 会话。共享忽略规则和缓存模块以 Writer 目录为准，修改后运行 `python3 -B tools/sync_shared.py` 同步 Reader 副本。
