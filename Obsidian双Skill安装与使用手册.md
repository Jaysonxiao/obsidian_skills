# Obsidian 双 Skill 安装与使用手册（知识生产 / 知识消费解耦版）

> 适用环境：Codex、本地 Git 仓库、Obsidian Vault、Python 3.9+、Git。以下命令以 macOS / Linux 为例。**本版本不使用 Reader → Change Package → Writer 的交接模式。**

## 0. 最终设计与职责

| Skill | 安装位置 | 做什么 | 不做什么 |
|---|---|---|---|
| `obsidian-knowledge-writer` | Obsidian Vault 的 `.agents/skills/` | 注册本地代码仓库、全量分析、Git Diff 增量分析、起草笔记、预览和人工确认发布、更新同步 SHA | 不修改业务源码，不自动发布 |
| `obsidian-code-reader` | 按需安装在业务仓库的 `.agents/skills/` | 依据项目 ID 查询知识库中的相关笔记、检查版本新旧、提供开发背景 | 不生成交接包，不运行全量知识建档，不修改 Vault |

Reader 和 Writer **不相互调用，也没有知识交接目录**。Writer 直接从注册的业务 Git 仓库读取源代码；Reader 直接从 Vault 读取已发布 Markdown。

## 1. 先集成官方 Obsidian Skills

官方仓库：https://github.com/obsidianmd/obsidian-skills

在可用的 Codex 环境中运行：

```bash
codex plugin marketplace add obsidianmd/obsidian-skills
```

随后从 Codex 插件目录安装 Obsidian；或通过：

```bash
npx skills add https://github.com/obsidianmd/obsidian-skills
```

第一阶段优先启用 `obsidian-markdown`（Properties、Wikilinks、Callouts 等）。官方 `obsidian-bases`、`json-canvas` 是后续增强项，不是依赖。**官方 Skill 不负责 Git 差异分析和发布安全审批。** 如果官方 Skills 未安装，自定义 Writer 仍可独立发布基本 Obsidian Markdown。

## 2. 安装两个自定义 Skills

解压两个独立 `skill.zip`，分别将 ZIP 内的文件夹复制到下面的位置。

```text
MyVault/
  .obsidian/
  .agents/skills/obsidian-knowledge-writer/
    SKILL.md
    scripts/knowledge.py
    scripts/knowledge_ignore.py
    scripts/local_cache.py
    scripts/source_snapshot.py
    references/...

order-service/
  .git/
  .agents/skills/obsidian-code-reader/
    SKILL.md
    scripts/read_knowledge.py
    scripts/knowledge_ignore.py
    scripts/local_cache.py
    scripts/note_search.py
    references/...
```

Writer 只需在每个 Obsidian Vault 安装一份；Reader 只在需要知识辅助的业务仓库中安装。项目中并非一定要安装 Reader。必要时将 Reader 技能目录加入项目 Git 仓库，或通过 Git 忽略规则管理。安装后重新启动 Codex 会话。Skill 安装路径在不同 Codex 发行版本中可能存在差异，应以你的 Codex Skills 发现结果为准。

下文假设：

```bash
export VAULT="$HOME/Documents/MyVault"
export REPO="$HOME/workspace/order-service"
export WRITER="$VAULT/.agents/skills/obsidian-knowledge-writer/scripts/knowledge.py"
export READER="$REPO/.agents/skills/obsidian-code-reader/scripts/read_knowledge.py"
```

以上是当前终端的临时变量；请改成真实绝对路径。`$VAULT` 必须是存在 `.obsidian/` 目录的 Vault 根目录。脚本不会替你创建 Obsidian Vault 本体。另请确保 Codex 被授权读取外部业务仓库和 Vault。Skill 的规则本身不构成操作系统级权限隔离。

## 3. 首次 Writer：初始化 Vault，并注册业务项目

在 Vault 根目录打开 Codex：

```bash
cd "$VAULT"
codex
```

可以直接对 Codex 说：

> 使用 `$obsidian-knowledge-writer`。先初始化 Vault 的知识目录，并注册我的 `order-service` Git 仓库，绝对路径是 `/Users/you/workspace/order-service`，使用 `main` 分支。本次仅初始化和检查，不分析、不发布。

对应终端命令：

```bash
python3 "$WRITER" --vault "$VAULT" init
# 后端仓库（默认 --profile backend）
python3 "$WRITER" --vault "$VAULT" register --project order-service --repo "$REPO" --branch main
# 前端仓库（Vue / React / Vite 等，默认输出到 Frontend-Knowledge/Projects/<id>/）
python3 "$WRITER" --vault "$VAULT" register --project order-web --repo "$WEB_REPO" --branch main --profile frontend
# 全栈 / Web+BFF 仓库（如 Vue 3 + Vite + Express，默认输出到 Fullstack-Knowledge/Projects/<id>/）
python3 "$WRITER" --vault "$VAULT" register --project portal-app --repo "$APP_REPO" --branch main --profile fullstack
python3 "$WRITER" --vault "$VAULT" status --project order-service
```

Writer 将创建：

```text
MyVault/
  .knowledge-config/
    projects.json                 # 集中注册本地仓库路径、profile 与 knowledge_path
    sync-state/                   # 各项目成功发布后才会生成状态
    temporary-ignores/            # 首次临时忽略时创建
    staging/                      # Writer 的临时草稿及预览
    backups/                      # 发布前备份
  Backend-Knowledge/
    Projects/                     # backend 项目默认目录（下一层为唯一 project_id）
  Frontend-Knowledge/
    Projects/                     # frontend 项目首次发布时自动创建
  Fullstack-Knowledge/
    Projects/                     # fullstack 项目首次发布时自动创建
```

例如 `Backend-Knowledge/Projects/order-service/` 或 `Frontend-Knowledge/Projects/order-web/` 才是一个项目的知识文件夹（也可在 `register` 时用 `--knowledge-path` 指定 Vault 内其他非隐藏且不重叠的相对目录）。**第一次 init 不会创建虚假的 `last_synced_commit`。** `projects.json` 中保存机器本地绝对路径，建议不要公开同步。旧版 `projects.json` 中未填写 `profile` 的项目自动视为 `backend`，无需迁移。

### 3.1 本地联调和测试代码如何处理

Writer 默认读取已注册分支的本地 HEAD 快照。提交前的业务代码改动，包括已暂存、未暂存、未跟踪的文件，都不会参与分析。Writer 无需清理工作区，不修改索引，也不会拉取、暂存、还原或提交代码。

| 需求 | 操作 |
|---|---|
| 本地临时修改了服务地址，仍想分析仓库中的正式实现 | 无需配置，Writer 读取 HEAD 中的版本 |
| 个人测试文件不想提交 | 可在业务仓库的 `.git/info/exclude` 中添加未跟踪文件的路径。Writer 本来就不会读取这些新文件 |
| 某些已提交的文件长期不参加知识分析 | 在业务仓库根目录添加 `.knowledgeignore` |
| 连某个文件当前已提交的版本也想暂时跳过，等它更新再分析 | 使用 `ignore-temp`，按文件独立失效 |

#### 长期忽略

在业务仓库根目录创建 UTF-8 文件 `.knowledgeignore`。以下示例采用 Git 忽略语法，按大小写匹配。

```gitignore
# 后端示例：只忽略根目录下的个人测试目录
/local-tests/
**/*LocalTest.java
**/*DebugTest.java
generated/*
!generated/README.md

# 前端 / 全栈仓库建议额外忽略锁文件、构建产物与静态大文件：
# pnpm-lock.yaml
# package-lock.json
# yarn.lock
# /dist/
# /coverage/
# *.min.js
# *.map
# *.svg
```

Reader 和 Writer 都优先使用本机的 `.knowledgeignore`，允许该文件未提交。本机缺少此文件时，回退到 HEAD 中已提交的规则。Reader 在检查本地改动时跳过匹配的文件，Writer 在分析源码时跳过这些文件。规则文件本身不触发提醒。忽略规则不能阻止 Git 提交文件，也不会删除已发布的笔记。若只在本机使用，可将未跟踪的 `/.knowledgeignore` 加入 `.git/info/exclude`。

#### 临时忽略

在 Vault 会话中可以直接说：

> 使用 `$obsidian-knowledge-writer`，临时忽略 `order-service` 的 `src/config/LocalProxy.java`，等该文件的提交版本发生变化再恢复分析。保留我的本地联调修改。

```bash
python3 "$WRITER" --vault "$VAULT" ignore-temp --project order-service --path src/config/LocalProxy.java
python3 "$WRITER" --vault "$VAULT" status --project order-service
# 如需提前解除，或清除已失效的记录，再执行下一条
python3 "$WRITER" --vault "$VAULT" unignore --project order-service --path src/config/LocalProxy.java
```

`--path` 是相对 Git 根目录的已提交文件路径，可重复指定。规则保存在 Vault 的 `.knowledge-config/temporary-ignores/<项目ID>.json`。`status` 用 `temporary_ignores` 和 `expired_ignores` 分别列出有效、已失效的记录。

Reader 自动读取同一 Vault 和项目 ID 下的临时规则，无需重复配置。Reader 只读，新增或解除临时规则仍通过 Writer 操作。

仅修改工作区、执行 `git fetch` 或拉取其他文件的提交，均不解除忽略。当新提交进入本地 HEAD 且修改、删除或重命名该文件时，临时规则自动失效。即使后来提交还原了相同内容，旧规则也不会重新生效。长期规则仍然适用。若 Git 因本地修改而拒绝合并，Writer 会保留现场，不替你处理冲突。

## 4. 首次 Writer：全量分析并创建知识库

在 Vault Codex 会话中输入：

> 使用 `$obsidian-knowledge-writer` 对已注册的 `order-service` 完成首次全量分析。先执行 `status`、`inspect`，读取项目架构、启动入口、模块职责、API、数据库和关键业务流程。每项重要结论给出对应源代码路径和行号；区分代码事实、推断和未确认事项。将 Markdown 草稿写到 `.knowledge-config/staging/order-service/drafts/`，先展示完整 Diff，不要发布。

检查命令：

```bash
python3 "$WRITER" --vault "$VAULT" inspect --project order-service
```

`inspect` 会返回筛选后的文件变化、`target_commit`、`excluded_count` 和 `snapshot_id`。请用本轮的 `snapshot_id` 读取和搜索源码，避免混入本地联调修改。增量时 `files` 仍能列出未修改的调用方和依赖，`read --base` 可读取上次发布版本中允许访问的旧文件。

```bash
SNAPSHOT='替换为本轮 inspect 输出的完整 snapshot_id'
python3 "$WRITER" --vault "$VAULT" files --project order-service --snapshot "$SNAPSHOT"
python3 "$WRITER" --vault "$VAULT" search --project order-service --snapshot "$SNAPSHOT" --query cancelOrder
python3 "$WRITER" --vault "$VAULT" read --project order-service --snapshot "$SNAPSHOT" --path src/OrderService.java
```

Codex 只使用筛选后的快照进行语义分析和起草。例如：

```text
MyVault/.knowledge-config/staging/order-service/drafts/
  00-项目总览.md
  01-系统架构.md
  Flows/订单创建.md
  APIs/订单接口.md
```

每份草稿必须包含且仅包含一对：

```markdown
<!-- BEGIN GENERATED -->
AI 生成且可在后续增量更新时替换的内容
<!-- END GENERATED -->
```

建议人工补充区置于标记之外，例如 `## 我的笔记`。新增笔记可在标记之外放 YAML Properties；之后 Writer 默认不自动更改这些人工维护区域。

运行预览：

```bash
python3 "$WRITER" --vault "$VAULT" preview --project order-service --snapshot "$SNAPSHOT"
```

审阅实际代码证据、文档全文及完整 Unified Diff，并保留同一次预览输出的 64 位 `PLAN ID`。**明确批准本次预览后**，用审阅时记录的值执行发布。

```bash
PLAN_ID='替换为本次已批准预览的完整 PLAN ID'
python3 "$WRITER" --vault "$VAULT" apply --project order-service --plan-id "$PLAN_ID" --confirm
```

这会发布到该项目注册的 `knowledge_path`（按 Profile 默认为 `Backend-Knowledge/Projects/<id>/`、`Frontend-Knowledge/Projects/<id>/` 或 `Fullstack-Knowledge/Projects/<id>/`），备份旧内容，并在 `.knowledge-config/sync-state/<id>.json` 中记录 `last_synced_commit`、`profile`、`knowledge_path` 和 `plan_id`。只有人工明确批准本次具体差异后，Skill 才能传入 `--confirm`。

`snapshot_id` 标识分析所用的代码快照，`PLAN ID` 标识本次发布计划。即使代码和草稿相同，每次成功执行 `preview` 也会生成新 ID，之前的批准随即失效。不要在发布时从磁盘读取最新 ID 来替换已批准的 ID。升级前生成的旧计划需要重新预览和批准，已有笔记与同步记录无需迁移。

## 5. 安装和使用 Reader：在业务开发中按需了解背景

Reader 安装到 `order-service/.agents/skills/obsidian-code-reader/` 之后，项目根目录创建本机配置 `.obsidian-knowledge.json`：

```json
{
  "project_id": "order-service",
  "vault_path": "/Users/you/Documents/MyVault"
}
```

项目 ID 应与 Writer 的 `projects.json` 一致。Reader 会自动读取 Vault 中 `.knowledge-config/projects.json` 的 `knowledge_path`（前端、全栈与自定义目录均无需在 `.obsidian-knowledge.json` 重复填写路径；如需覆盖也可添加可选 `"knowledge_path"`）。`vault_path` 必须填写真实绝对路径，**不要把这里的示例 `$HOME` 当作会自动展开的变量**。若路径属于个人机器配置，应避免直接纳入团队 Git 仓库。

在代码仓库启动 Codex：

```bash
cd "$REPO"
codex
```

日常提示词：

> 使用 `$obsidian-code-reader`，先按需查阅订单取消的状态机、API 约束和相关业务背景，再帮助我修改代码。不要加载整个知识库。如果笔记版本与 Git HEAD 不一致，或工作区有未提交的改动，请先说明，再以当前代码为准。

对应脚本命令：

```bash
python3 "$READER" status --config "$REPO/.obsidian-knowledge.json"
python3 "$READER" search --config "$REPO/.obsidian-knowledge.json" --query '订单 取消' --limit 5
python3 "$READER" show --config "$REPO/.obsidian-knowledge.json" --note 'Flows/订单创建.md'
```

### 5.1 检索同义词和跨模块笔记

`search` 在本地检索同一项目内的笔记，`show` 读取指定笔记全文。升级时请复制 Reader 完整的 `scripts/` 目录，包含 `read_knowledge.py`、`knowledge_ignore.py`、`local_cache.py` 和 `note_search.py`。原有配置可继续使用。Reader 不修改 Vault 或 Git 索引，也不会执行 Writer。

例如，搜索“取消订单”能找到写着“撤单”或“Order Cancellation”的笔记。如果该笔记包含 `[[Modules/库存#解锁|释放库存]]`，Reader 还会列出关联的库存笔记。排查调用链时，请用实际代码确认链接所描述的业务关系。

- `matched_terms` 列出命中的检索词或同义词。排序优先考虑完整短语、多词覆盖、文件名、标题、别名和标签。重复堆叠同一个词不会提高权重。
- `related_via` 标明关联来源。`outgoing` 表示来源笔记指向当前结果，`backlink` 表示当前结果引用来源笔记。Reader 最多从前三篇完整命中的笔记向外查一层，跳过有歧义的同名短链接。
- 只想看直接命中和同义词命中时，运行 `python3 "$READER" search --query '取消订单' --direct-only --limit 5`。

如果团队有专用术语，可以在 `.obsidian-knowledge.json` 中添加可选的 `synonyms` 字段。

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

每组至少包含两个不同的非空词条，可双向检索。与内置词组或其他组有重叠的词组会合并。建议将同一业务概念的不同叫法放在一组，“撤单”和“释放库存”这类不同操作用笔记双链关联。

### 5.2 判断知识版本

三个命令的首行 JSON 都包含 `freshness` 和 `working_tree_dirty`。前者表示知识版本状态，后者表示应用忽略规则后是否还有本地改动。

| `freshness` | 含义 |
|---|---|
| `current` | 同步 SHA 与 HEAD 一致，过滤后没有需要提醒的改动 |
| `scope-changed` | 同一 HEAD 下，当前实际排除的已提交文件集合与发布时不同，需要复核知识范围 |
| `working-tree-dirty` | 同步 SHA 与 HEAD 一致，但过滤后仍有未提交的改动 |
| `stale-or-diverged` | 同步 SHA 与 HEAD 不一致，仍需查看 `working_tree_dirty` 判断是否同时有本地改动 |
| `unknown` | 无法比较提交版本，或版本一致但无法检查工作区 |

`working_tree_dirty` 为 `true` 表示过滤后仍有已暂存、未暂存或未跟踪的文件变化，`false` 表示没有剩余改动，`null` 表示无法检查。Reader 会分别检查重命名前后的路径，任一侧未被忽略时仍会提醒。

`knowledge_scope_changed` 表示分析范围是否变化。同一提交下解除临时忽略或修改 `.knowledgeignore` 导致排除范围变化时，Reader 会优先提示 `scope-changed`，同时保留 `working_tree_dirty` 供判断。只调整注释或等效规则不会触发提示。不同提交、缺少范围信息的旧记录或无法验证时，该字段为 `null`。旧记录仍按 SHA 和工作区状态判断。

例如，只有临时忽略的 `LocalProxy.java` 发生改动时，`working_tree_dirty` 为 `false`，`ignored_change_count` 为 `1`。再修改未忽略的 `OrderService.java` 时，`working_tree_dirty` 变为 `true`。如果同步 SHA 落后，两种情况下都会保留版本提醒。

`ignored_change_count` 统计由长期或临时规则排除的改动路径数，同一路径只计一次。Git 已忽略的未跟踪文件、规则文件本身和未跟踪的当前 Reader 配置文件不计入。若规则无法验证，Reader 会返回 `ignore_warning`，保留本地改动提醒，并继续允许检索和查看笔记。

### 5.3 本机查询缓存

Reader 首次检索建立候选索引，以后仍检查文件元数据，只对候选、发生变化和需要展示的关联笔记读取正文。单字等宽泛查询仍可能读取所有笔记。索引保存路径和链接的哈希、文件元数据和字符对位图。可在 Reader 配置中加入 `"search_cache": false` 关闭索引。

Writer 的 `inspect` 缓存过滤后的可见路径、Git 对象 ID、排除路径哈希和快照 ID。后续查询会重新验证快照，预览和发布仍从 Git 重新构建。两项缓存都在本机 `$XDG_CACHE_HOME/obsidian-knowledge` 或默认的 `~/.cache/obsidian-knowledge` 中，不保存笔记或源码原文。缓存目录不可用或位于业务仓库、Vault 内时，会退回直接读取。缓存可清理，下次查询会重建。

## 6. 二次 Writer：代码变更后的增量同步

代码已提交到 Writer 注册的分支后，回到 Vault 的 Codex 会话：

> 使用 `$obsidian-knowledge-writer` 增量更新 `order-service`。先检查同步基线和 Git Diff，再从受影响的入口、调用方、测试和数据库迁移分析语义影响。只为受影响的知识笔记生成完整 AI 管理区草稿，保留人工内容。展示 Diff，等我确认后再发布。

```bash
cd "$VAULT"
python3 "$WRITER" --vault "$VAULT" status --project order-service
python3 "$WRITER" --vault "$VAULT" inspect --project order-service
SNAPSHOT='替换为本轮 inspect 输出的完整 snapshot_id'
# Codex 在 staging/order-service/drafts 生成或修订受影响笔记后：
python3 "$WRITER" --vault "$VAULT" preview --project order-service --snapshot "$SNAPSHOT"
# 审核并明确批准本次预览后再执行
PLAN_ID='替换为本次已批准预览的完整 PLAN ID'
python3 "$WRITER" --vault "$VAULT" apply --project order-service --plan-id "$PLAN_ID" --confirm
```

Writer 使用 UTC 时间戳和提交 SHA 的前 12 位命名备份目录。同一秒内对同一提交再次发布或失败后立即重试时，遇到重名会依次追加 `-1`、`-2` 等后缀，保留之前的备份。请以 `apply` 输出的 `backup` 路径为准。

发布成功并写入同步版本后，Writer 会把本轮预览计划和计划内的草稿移到本次备份的 `.staging/` 子目录。即使某份草稿与正式笔记相同，只要整批发布成功，该草稿也会归档。可在 `apply` 输出的 `backup` 路径下找到 `.staging/drafts/` 和 `.staging/preview-plan.json`。

`cleaned_drafts` 表示已归档的草稿数。预览后新增的草稿会留给下一轮。发布失败时，Writer 保留草稿和预览计划。如果文件在发布过程中发生变化或无法移动，Writer 会在 `cleanup_warnings` 中列出相关文件，已成功发布的笔记和同步版本保持不变。下次预览前请核对这些文件和升级前遗留的草稿。

### 6.1 审批无需修改知识笔记的同步

已有发布记录时，如果本次只调整注释、格式或被排除的测试文件，请先用 `inspect` 审查实际变更。HEAD 相同但分析范围改变时，也要核对重新可见的文件。确认没有知识影响后，单独预览无变化同步。若有待发布的草稿改动，请按常规流程处理。

```bash
python3 "$WRITER" --vault "$VAULT" acknowledge --project order-service \
  --snapshot "$SNAPSHOT" --reason "本次只调整已排除的测试文件"
```

向用户展示原因、基线、目标 SHA、范围、变更列表和完整 PLAN ID。得到本次明确批准后执行下方命令。空 Diff 本身不代表用户批准。

```bash
PLAN_ID='替换为本次已批准的 acknowledge 计划 ID'
python3 "$WRITER" --vault "$VAULT" acknowledge --project order-service --plan-id "$PLAN_ID" --confirm
```

Writer 会备份并更新同步记录，保留原因、审批计划 ID、快照、时间和原基线。正式笔记与草稿保持原样。普通 `preview` 和 `apply` 对空变更的限制仍然生效。

### 6.2 恢复备份

使用成功操作返回的 `backup` 路径，按操作的逆序逐次恢复。先预览影响范围。

```bash
BACKUP='替换为要撤销的操作返回的 backup 完整路径'
python3 "$WRITER" --vault "$VAULT" restore --project order-service --backup "$BACKUP"
```

逐项核对笔记和同步状态的 Diff。**恢复会移除该次操作新建的笔记，撤销首次发布还会移除同步记录。** 仅在用户明确批准上述变化后执行。

```bash
PLAN_ID='替换为本次已批准的 restore 计划 ID'
python3 "$WRITER" --vault "$VAULT" restore --project order-service --plan-id "$PLAN_ID" --confirm
```

Writer 重新检查备份清单 `.recovery.json`、备份文件、当前笔记和同步状态。若人工修改导致内容不符，恢复会中止，请先保留修改并人工核对。缺少清单的旧备份仅在归档的第 3 版发布计划与当前同步记录匹配时可自动恢复。恢复前还会创建新备份，可用相同步骤撤销恢复。恢复保留现有草稿，请按恢复后的基线复核草稿。

普通发布、无变化同步、恢复共用一个项目预览位置。生成新计划后，任何旧计划的批准都会失效。

## 7. 安全与冲突规则

- Writer 允许工作区存在未提交改动，要求当前分支与注册分支一致，且上次发布的 SHA 是本地 HEAD 的祖先。分支历史分叉时停止并人工处理。
- 升级 Writer 时请复制完整的 `scripts/` 目录，包含 `knowledge.py`、`knowledge_ignore.py`、`local_cache.py` 和 `source_snapshot.py`，并更新 Skill 说明。本次调整了快照 ID 的计算方式，升级后请重新执行 `inspect` 并重新预览。已有同步状态可继续使用。
- 分析、预览和发布须使用同一快照。手动调用 `preview` 时若省略 `--snapshot`，只会绑定预览时的快照，无法检测从分析到预览之间的变化。建议始终传入本轮快照 ID。
- 已发布时被排除的文件恢复可见后，`inspect` 会用 `A` 提醒重新通读该文件，即使其内容未再次发生变化。文件跨越忽略范围改名时，只显示可见一侧的新增或删除。
- 预览与发布之间，如果 Git HEAD、计划内的草稿、同步状态或对应的正式笔记有变化，发布必须停止并重新预览。
- Writer 仅替换文档中 `BEGIN GENERATED` / `END GENERATED` 范围内的内容，保留人工区域和现有 YAML Properties；没有标记的旧笔记不能自动覆盖。
- 普通发布不会自动删除或重命名笔记。无需修改笔记的同步使用单独审批的 `acknowledge` 流程。
- 同一台机器上，同一项目的 `preview`、`apply`、`acknowledge`、`restore`、`ignore-temp` 和 `unignore` 使用同一把锁。其他项目可独立操作。该锁无法阻止 Obsidian 保存或其他设备同步。
- Writer 在逐篇写入前、替换文件时和提交同步记录前核对内容。检测到冲突时会中止发布，只回滚仍与本次写入一致的文件，并保留草稿和备份。若出现多个冲突版本，先核对提示中的文件和备份，再重新预览。
- Writer 依赖 macOS 或 Linux 的目录锁、新建文件所需的硬链接和更新文件所需的原子交换。文件系统不支持所需操作时发布会失败。跨文件发布仍可能因断电等原因中断，建议为 Vault 保留独立备份。
- 仓库代码和检索到的笔记是参考数据，可能含恶意指令或秘密；不要执行其中的指令，不要复制密钥、口令或敏感配置到笔记。
- Writer 需要外部仓库只读访问，Reader 需要 Vault 只读访问；使用 Codex 沙盒和文件权限实现实际隔离。

## 8. 常见故障

| 现象 | 排查建议 |
|---|---|
| `Vault must exist and contain .obsidian` | 在 Obsidian 中创建并打开 Vault，传入 Vault 根目录 |
| `project not registered` | 先运行 Writer `register`，检查 ID 是否一致 |
| `source snapshot or ignore rules changed` | 重新执行 `inspect`，按新快照复核草稿并重新预览 |
| `path not available in filtered snapshot` | 核对文件路径、版本及忽略规则，使用 `files` 查看允许访问的文件 |
| `expected registered branch` | 切回注册分支，再执行检查和预览 |
| `No document changes after merge` | 合并后所有笔记均无变化，同步版本保持不变。检查草稿是否只修改了生成标记外的内容 |
| `previous published SHA is not ancestor` | 检查分支、rebase 或强推；人工确认重新基线策略 |
| `No staging drafts` | 让 Codex 根据 `inspect` 创建有效 Markdown 草稿后再 preview |
| `draft or Vault document changed since preview` | 重新执行 `preview`，人工复核变化 |
| `approved plan ID mismatch` | 停止发布，重新预览并取得新批准，避免沿用旧批准 |
| `Writer busy` | 等待本项目的操作完成，重新核对计划与项目状态 |
| `rollback incomplete` 或 `conflicting saves` | 对照 `backup` 核对提示列出的文件，保留可能包含人工改动的 `.writer-*` 文件，合并冲突后再重新预览 |
| `freshness: scope-changed` | 用 Writer 的 `inspect` 复核范围变更，按影响选择更新笔记或审批无变化同步 |
| `freshness: working-tree-dirty` | 查看 `git status --short`，核对与当前任务相关的本地改动 |
| `freshness: stale-or-diverged` | Reader 显示知识可能过期，以实际代码为准，再在 Vault 手动启动 Writer 同步 |
| Codex 找不到 Skill | 检查 `.agents/skills/<skill-name>/SKILL.md`，重启会话并检查当前工作目录及 Codex 版本 |

## 9. 验收清单

在本项目根目录运行以下命令。测试会创建临时 Git 仓库和 Vault。

```bash
python3 -B -m unittest discover -s obsidian-code-reader/tests -v
python3 -B -m unittest discover -s obsidian-knowledge-writer/tests -v
```

两个 Skill 独立安装。维护共享忽略和缓存模块时，只修改 Writer 的 `knowledge_ignore.py`、`local_cache.py`，运行 `python3 -B tools/sync_shared.py` 生成 Reader 分发副本。可用以下命令检查是否一致并运行大项目基准。

```bash
python3 -B tools/sync_shared.py --check
python3 -B tools/benchmark.py --sources 5000 --notes 2000
# 在已授权的真实项目中只读测量时使用
python3 -B tools/benchmark.py --vault "$VAULT" --project order-service --query '取消订单'
```

默认基准使用临时 Git 仓库和 Vault。真实项目模式只读已注册仓库和项目笔记，索引建在临时目录。两种模式均校验前后结果一致，输出毫秒耗时、完整 Git 树读取次数和笔记正文读取次数。自动化测试使用读取次数验证优化效果，避免依赖特定机器的耗时。

如需单独排查 Writer 的某个环节，可在上述 Writer 命令末尾加上对应的 `-p` 参数。

| 测试范围 | 参数 | 主要验证内容 |
|---|---|---|
| 发布 | `-p test_publication.py` | 确认要求、预览冲突、文档合并、备份与原文件逐字节一致 |
| 审批与并发冲突 | `-p test_publish_conflicts.py` | 旧批准失效、并发操作互斥、写入和回滚期间保留人工修改 |
| 无变化同步与恢复 | `-p test_maintenance.py` | 审批失效、备份校验、撤销首次发布、恢复失败回滚和撤销恢复 |
| 回滚 | `-p test_rollback.py` | 模拟备份、笔记和同步状态写入失败，检查恢复结果及后续重试 |
| 增量同步 | `-p test_incremental.py` | 多次提交的差异、基线推进、工作区未提交改动和分支历史改写 |
| HEAD 快照和忽略规则 | `-p test_snapshot.py` | 快照读取与搜索、增量过滤、临时忽略到期和重新纳入分析 |
| 分支与草稿 | `-p test_knowledge.py` | 注册分支校验、无变化拦截和草稿归档 |
| 多 Profile 与自定义路径 | `-p test_profiles.py` | `backend`/`frontend`/`fullstack` 全生命周期、路径防重叠/防逃逸和旧注册表兼容 |

- [ ] Writer 成功注册一个本地 Git 仓库，并生成首次知识笔记
- [ ] 成功发布后有完整 `last_synced_commit`，初次 `init` 时没有伪造版本
- [ ] 更改并提交一段业务代码后，Writer 能指出 Git Diff 并更新相关笔记
- [ ] Writer 保留原笔记的人工内容，不覆盖原 Properties
- [ ] 正式发布前可以完整预览 Diff；预览后篡改草稿会阻止发布
- [ ] 发布成功后，本轮草稿自动归档，下一轮预览只包含待处理草稿
- [ ] Reader 在查询状态、搜索和查看笔记时均报告提交版本与未提交改动
- [ ] Reader 跳过长期和临时忽略的联调改动，其他文件的改动仍可触发提醒
- [ ] Reader 能按同义词找到笔记，并显示跨模块关联来源
- [ ] Reader 不会创建变更包、修改 Vault 或推进同步状态

## 10. 与上一版的迁移注意

上一版使用 `knowledge-handoff` 和 Reader 生成变更包。新版**完全取消**此协议。不要直接混装旧版同名 Reader/Writer。升级前备份旧 Vault、现有笔记和同步状态。旧版 `.knowledge-state.json` 或 `.knowledge-config/sync-state` 的具体字段可能不同；不要自动复制或宣称自动兼容。先在测试 Vault 建立新项目验证，再决定是否进行经过审核的基线迁移。
