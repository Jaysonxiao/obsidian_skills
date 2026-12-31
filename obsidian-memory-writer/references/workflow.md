# 操作流程

在 Vault 根目录执行。以下示例假设安装在当前 Vault 的 `.agents/skills` 下。

```bash
M=.agents/skills/obsidian-memory-writer/scripts/memory.py
python3 "$M" status
python3 "$M" discover
```

## 来源和进度

- `discover` 从当前用户的 `~/.codex/sessions` 和 `~/.claude/projects` 读取 JSONL 中的元数据，按来源和 cwd 分组。仅返回组 ID、路径、会话代号和未知数量。发现过程需要解析部分 JSON 行。不要打印原始消息。没有可靠元数据时跳过。另支持下述 Antigravity 来源。
- 用户选定逻辑项目和组后执行 `register order <组ID> [其他组ID...]`。同一个仓库的 Codex 和 Claude Code 分组可一起注册；不要靠显示名自动合并。已有项目加组时带上所有原组。项目 ID 用小写英文、数字、下划线或连字符。可沿用 `.knowledge-config/projects.json` 中的 ID 和 knowledge_path，未注册的学习主题也可独立使用。
- **在 scan 前**按[项目地图流程](project-map.md)执行 map-show、map-sample、map-propose。首次或变更后暂停等待用户确认，明确批准后执行 map-confirm。
- `scan order --writer <实际模型标识> --limit 20 --chars 30000` 只在允许当前 Agent 读取这些脱敏片段时运行。可按来源记录的会话开始日期传 `--since 2026-01-01 --until 2026-01-31`（含首尾，排除无日期项，不按单条消息时间过滤）。可重复传 `--session <会话代号>`。不指定会话时只取已授权分组中未标为子 Agent 的会话。discover 会列出 subagents。需要补证时显式指定子会话代号，不把重复上下文当用户决策。预算按文本字符，不等于 Token。查看 errors、remaining 和 pending。长消息标记 truncated，超大单条事件需增加预算。部分尾行下次续读，损坏行需核实来源。内容被重写时从头重评。每次发布后再 scan 直到无待办。
- 一次只保留一个批次。`show` 在 Writer 本地恢复进度，含草稿和证据，勿直接给第三方。`evidence <事件ID>` 校验快照并重读批内事件的清洗片段，不提供任意文件读取。`discard` 在明确放弃后清空待办并使预览失效，未发布消息可重扫。`exclude --session <代号>` 在无待办时排除后续扫描，不能删除已发布知识。
- 使用本机私有临时目录存放以下 UTF-8 JSON 文件，限制文件权限，完成后清理自己生成的临时文件。不要在 Vault 里存来源、审查包或凭据。SQLite、待办和备份在 `~/.local/share/obsidian-memory/<当前Vault路径摘要>/`。不跨设备同步。路径变化会产生新状态，重新核对排除清单和已有笔记。

### Antigravity 桌面端与 CLI

- 自动发现 `~/.gemini/antigravity` 和 `~/.gemini/antigravity-cli`。只读查询各自的 `conversation_summaries.db` 中的会话 ID、工作区 URI 和项目 ID。按项目代号与工作区分组，两个客户端同一会话只取一份，优先桌面端。多个项目共用一个目录时仍分组显示。
- 从 `brain/<会话ID>/.system_generated/logs/` 选择 `transcript_full.jsonl`，不存在或为空时回退到 `transcript.jsonl`。不重复读取 chunks 副本，也不解析二进制会话。仅保留 USER_EXPLICIT 的 USER_INPUT 和 MODEL 的 PLANNER_RESPONSE 正文，提取 USER_REQUEST 标签内的用户请求。忽略 thinking、工具调用、系统消息及通用日志。
- 索引不可用、无明确本地工作区或多个工作区时不自动导入。查看 discover 的 unrecognized。仅统计有日志目录的候选，不能用该数字推算所有会话总量。截断片段标为 truncated，不能单独支持当前有效结论。若完整日志后来补齐，重新核对证据和已有结论。

## 先分类，再生成

先读[功能笔记写法](features.md)。脚本只过滤整条均为机械进度的短助手消息。检查统计 filtered_progress 和 signal=review 的消息，特别留意根因、修复、失败、撤回及验证结果。未标记的消息仍须按语义评估。source-sample 不使用该进度过滤器，可反查漏提。

1. `search` 列出现有目录。对 scan 输出的每个事件分配分类和理由。执行 `classify topics.json`。路径相对 Memory，固定为项目/功能点/场景.md，跳过用 null。跨话题事件可重复引用。以下 ID 需替换为实际值。

```json
[{"path":"订单系统/库存扣减/下单锁定库存.md","feature":"库存扣减","scene_type":"正常流程","keywords":["锁库存","预扣"],"reason":"订单库存的设计约束","refs":["r.0.0"]},
 {"path":null,"reason":"重复进度","refs":["r.1.0"]}]
```

2. 执行 `search 库存 --history`，并对照 classify 的 related_code 结果。必要时在当前项目发布目录内读取匹配笔记。若某个分类实际应跳过或改路径，重新 classify。重分类会失效旧报告和计划。无可靠日期时暂缓该项，不伪造日期。
3. `stage changes.json` 只提交本批新增结论。脚本自动生成项目与受影响功能的 _index.md，不要手写索引条目。使用 `show` 检查草稿和索引，`index 订单系统/库存扣减` 只读取已发布版本。非空路径与分类清单一致。全部跳过用空对象。旧结论和手工区域自动保留。将原有效或提议条目移入已取代时，在新条目的 retire 列表逐字给出原 Markdown 整行（包含脚注标记，旧版含日期和引用）。不要把已发生的历史决策改写为当前事实。状态可选 active、proposed、disputed、superseded、deprecated、archived。

```json
{"订单系统/库存扣减/下单锁定库存.md":[{"text":"支付时才扣减可能导致支付后无货，因此选择下单锁定库存。","section":"设计取舍","state":"active","as_of":"2026-01-10","refs":["r.0.0"],"risk":true,"retire":[]}]}
```

风险默认全检。只对新建笔记中普通、无争议、无高影响断言的结论显式设置 risk 为 false。已有笔记更新、非 active 条目始终全检。不要写入密钥、绝对私有路径、外嵌或原始日志。

## 复核、发布、恢复

1. stage 输出第一轮复核包。执行 [独立复核协议](review.md)。没有获准的独立模型时保留待办，说明缺口。任何复核不通过都应暂停，修订或扩大复核后重新执行分类和验证。
2. `preview` 返回完整差异、复核结果和计划 ID。展示全部差异、抽检范围、跳过和不确定项。只有明确批准后执行 `apply --plan-id <刚批准的完整ID> --confirm`。无变更批次也要确认推进游标。重新 preview 会使旧计划失效。报告 backup 和 changed。不要擅自重试冲突。
3. `restore <backup>` 预览恢复变更和进度。仅支持最近一次发布或恢复。展示差异和进度影响，再按新批准 ID 执行 apply。发生中断时 status 显示 interrupted，核对备份与现场并获得批准后用 `recover --plan-id <中断ID> --confirm` 回滚。手改冲突停止处理，保留独立备份。单机锁无法阻止其他编辑器和同步服务并发改写。

## 存量知识抽查

- `stock` 从已发布的当前结论中抽取至多 10 条，返回总量、随机种子、文件指纹和引用。`stock --seed <种子>` 可在笔记不变时重放。此操作不读取会话。
- 获准后使用 `locate order <事件ID>` 回读已发布条目的本机来源，查同项目较晚证据。被排除、重写或不可访问的记录标为无法验证。先给独立复核者提供脱敏证据，再给结论，报告矛盾、过时、遗漏和未知。存量抽检不直接修改笔记。若发现后续纠正，用新的 scan 批次处理。
- `status` 列出已保存的报告批次。`report <批次ID>` 查看复核和分类记录。`report --failed <失败记录ID>` 可查最近被拒的报告。仍在准备时可用 `packet` 重新输出同一批盲审包。

## 排除和撤回

- `exclude --session <会话代号>` 只影响以后的扫描。需要撤回已发布内容时，先执行 `forget <会话代号>`。检查完整差异和来源代号，说明引用该会话的整条托管结论都会被移除，即使该条还引用了其他会话。若仅需移除部分引用，不执行此计划。
- 用户明确批准后运行 `apply --plan-id <批准ID> --confirm`。此操作保留笔记文件、标题和手工区域，阻止本机再次导入同一会话代号及通过 restore 重新引入已撤回的内容。历史备份、报告原始存储、同步历史、其他设备和原平台仍可能保有数据。本机排除记录丢失、来源变更代号后需要重新确认。不要宣称已彻底删除。
