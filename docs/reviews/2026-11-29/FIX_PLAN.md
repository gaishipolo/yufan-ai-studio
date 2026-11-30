# 架构深化修复计划 · 2026-11-29

> 来源：2026-11-29 架构扫描（8 个 candidate）+ 2026-11-29 Better Harness 体检。
> 配套：`docs/reviews/2026-11-29/README.md` 是模块深审索引。
> 约束：[`docs/ARCHITECTURE.md`](../../ARCHITECTURE.md) §1 的三条不可违反约束、
> [`docs/CODE_STYLE.md`](../../CODE_STYLE.md) §0 五条底线。

## 0. 执行边界

- 本文只排修复顺序与验收口径，不在本阶段改代码。
- 每个修复项必须先有对应的模块深审文档，再决定接口形状。
- 不得改动：后端单向依赖、注入点登记、四份契约生成物、前端 FSD 骨架。
- 每个阶段结束跑：`api` 定向选测 + `ruff check src tests migrations scripts` + 相关守卫；
  前端 `npm run verify`。接口变动重导 `app export-openapi`。

## 1. 修复项与优先级

| ID | 优先级 | 归属 module | 改什么 | 完成口径 | 验证 | 主要风险 |
|---|---|---|---|---|---|---|
| B1 | P0 | `api/src/generation` | 终态收尾收成一个 deep module：条件置终态 + 同事务 outbox + 收尾副作用 | runner/recovery 的 9 条终态路径共用同一 seam；失败事件不再有「即时发 vs outbox」两套语义 | `test_generation_state_machine`、outbox 投递测试、故障恢复用例 | 事件时序断言；outbox 至少一次要求订阅方幂等 |
| F3 | P1 | `studio/src/features/template-specs` | 发布闸门改为消费同一份提交视图 | 预检与提交使用同一 payload；`optionalSlotRefCountError` 接入闸门 | 组件测试覆盖「预检命中即阻断保存/发布」 | 后端 422 仍是权威；保存允许半成品 |
| B2 | P1 | `api/src/modules/template_pack` | 随机改写生效配置收成一个 module | 默认/覆盖/预算/上游参数/回执只算一次 | `randomness`、`random_settings`、`rewrite_debug` 相关测试 | `RandomRewriteSettingsOut` 已进契约；`app_meta` 写入需审计 |
| F1 | P2 | `studio/src/features/template-library` | 模板库填写计划收成纯 module | 页面不再重算 fill/required/payload/confirm；`authorText` 真实透传 | 模板库现有 DOM 断言 + 新增计划单测 | 1200 行 DOM 断言锁行为；published/draft 不可混用 |
| F2 | P2 | `studio/src/features/template-specs` | 草稿结构编辑收成 `(draft, op) -> (draft', notices)` | 六处 slice→renumber→setDraft 消失；异步回调不再闭包旧草稿 | 草稿/拖拽现有测试 + 新操作单测 | 拖动落点与高亮断言精确 |
| B3 | P3 | `api/src/core/template_spec` | 槽位语法（形状/顺序/插入点/参数写入）收进 core | 引用形状、顺序、兜底文案判据只留一处 | `test_template_spec_*`、契约测试、前端 `specDraft` 对齐 | 前端还有第三份引用形状；compile 需继续支持多值 |
| B4 | P3 | `api/src/modules/llm_config` + `api/src/infra/llm` | 模型链语法只留 `source.py` 一个 owner | 读/写/迁移共用同一校验；`/models` 走 client adapter | `test_llm_config_*`、拉取模型测试 | `llm/*` 只允许迁移路径；env 字段守卫 |
| F4 | P3 | `studio/src/shared/ui` + `template-specs` | 提示词输入框以纯文档模型为中心 | 序列化/选区/锚点逻辑离开两个编辑器 | 文档模型单测 + 现有框选/IME 整页测试 | 锚点形状必须与后端规则一致 |

排序理由：B1 关系事件丢失与重复计费；F3 是「校验 A、提交 B」的真实健壮性缺口；
B2 在最热文件上且口径已分叉；F1/F2 是前端最热的两条链路；B3/B4/F4 改动面更大，放在结构与契约稳定后。

## 2. 阶段与退出条件

### Phase 0 · 基线（当前）

- [x] Better Harness 3 条发现已验证。
- [x] 架构扫描 8 个 candidate 已归档。
- [ ] 模块深审 batch 1 完成（本文 §3）。
- 退出：6 份模块审查文档落盘，且每条 High/Medium finding 有 `file:line` 证据。

### Phase 1 · P0 + P1

- B1 终态 module。
- F3 提交视图。
- B2 生效配置 module。
- 退出：定向测试 + 架构守卫 + 相关契约测试全绿；B1 有 outbox 故障注入用例。

### Phase 2 · P2

- F1 填写计划。
- F2 草稿操作 module。
- 退出：`npm run verify` 全绿；两条链路的现有 DOM 断言不改语义。

### Phase 3 · P3

- B3 槽位语法、B4 模型链 owner、F4 文档模型。
- 退出：契约四份同步；跨端引用形状只有一处定义（前端生成/派生，不手抄）。

## 3. 模块深审矩阵

### Batch 1（本阶段启动）

| # | 审查单元 | 代码范围 | 文档 | 状态 |
|---|---|---|---|---|
| 01 | 生成编排 | `api/src/generation` | `01-generation.md` | running |
| 02 | 模板包 | `api/src/modules/template_pack` | `02-template-pack.md` | running |
| 03 | 模板规格基座 | `api/src/core/template_spec` | `03-template-spec-core.md` | running |
| 04 | LLM 配置与基础设施 | `api/src/modules/llm_config` + `api/src/infra/llm` | `04-llm-config.md` | running |
| 05 | 模板规格前端 | `studio/src/features/template-specs` | `05-template-specs-fe.md` | running |
| 06 | 模板库前端 | `studio/src/features/template-library` | `06-template-library-fe.md` | running |

### Batch 2（待 Batch 1 结论后排序）

- 后端：`identity`、`task`、`library`、`image`、`shot`、`storyboard`、`usage`、`catalog`、`export`、`model_driver`、`health`、`api` 装配层、`core`（除 template_spec）、`db`、`infra`（除 llm）。
- 前端：`shared/api` + `shared/access`（会话/续期/登出）、`shared/registry`、`entities/*`、`features/auth`、`generation-form`、`group-editor`、`library`、`permission-*`、`role-editor`、`tag-manager`、`task-*`、`user-*`。

## 4. 单模块审查文档模板

每份 `NN-<module>.md` 固定包含：

1. **范围与边界**：读了哪些文件、哪些没读、测试覆盖入口。
2. **结论摘要**：3–5 条，按严重度。
3. **发现**：每条含
   - 严重度 `High / Medium / Low`
   - 标题（说后果，不说缺什么机制）
   - 证据 `path:line`
   - 触发条件与后果
   - 修复建议（最小属主）
   - 验证方式
4. **健壮性检查表**：输入校验、错误处理、事务边界、异步阻塞、并发/竞态、超时/重试、幂等、资源清理、权限、日志/观测。
5. **测试缺口**：当前测试没覆盖到的失败路径。
6. **与架构报告的对应**：B1–B4 / F1–F4 是否被证实、证伪或需要换方向。
7. **未验证与开放问题**：明确写出证据不足的地方，不把猜测写成结论。

## 5. 严重度口径

- **High**：可导致数据丢失、越权、重复计费、任务永久卡死，或高概率线上 5xx。
- **Medium**：特定输入/时序下错误，或让失败难以诊断、难以恢复。
- **Low**：局部可维护性/测试性问题，有明确属主且不改变外部行为。

## 6. 状态

- 2026-11-29：修复计划落盘；Batch 1 六份模块深审完成，共 89 条发现（10 H / 43 M / 36 L）。

## 7. 深审回填（2026-11-29）

### 7.1 新增执行顺序

#### Wave 1 · 资金与可见性（先做）

| 项 | 来源 | 处理 |
|---|---|---|
| W1-1 | 生成 H1 | 终态写入与 `db.outbox.record` 合并到同一 commit；B1a |
| W1-2 | 生成 H2 | `submit_unknown` 判死前加驱动提交预算年龄判据；B1b |
| W1-3 | 生成 H3 | 归档/封面改成终态后可重放的耐久工作项；B1c |
| W1-4 | 模板包 H1 | `/published` 与公开详情只回快照，不回作者正在编辑的 `draft` |
| W1-5 | LLM H1 | 改名按解析后的供应商名匹配，不用 env 键前缀 |
| W1-6 | LLM H2 | 删除覆盖全部供应商键；同名重建不继承旧 MODEL/TIMEOUT |

#### Wave 2 · 数据损坏与不可用

| 项 | 来源 | 处理 |
|---|---|---|
| W2-1 | 模板规格基座 H1 | `_validate_prompt_text` 增加「引用位置 × 槽位类型」判据 |
| W2-2 | 模板规格前端 H1 | mention 统一到 value 坐标系；补锚点前后用例 |
| W2-3 | 模板规格前端 H2 | 响应回来先比指纹，变了只更新 revision 不覆盖正文 |
| W2-4 | 模板库前端 H1 | 翻页失败停止自动重发，暴露重试入口与失败态 |

#### Wave 3 · 架构候选与 Medium

- B2 随机改写生效配置：新增 `random_config` 作为唯一 owner（**done 2026-11-29**）。
- F3 提交视图（与 `/validate` 同口径，接入 `optionalSlotRefCountError`）。
- F1 模板库填写计划（证实规模更大：14 个 state / 5 个 effect / 7+ 处重算）。**done（2026-11-30）**：派生值收进 `fillPlan.ts`（可见槽位/最低数量/文案格/缺料/提交值/确认行/编译 payload/包分发），页面只消费 plan；新增 15 条计划单测，既有 62 条 DOM 断言不改语义。
- F2 草稿结构编辑统一收尾（stale-closure 证伪，收益改为 normalize/groups 收口）。**done（2026-11-30）**：新增 `draftOps.ts`，六类结构操作统一为 `(draft, op) -> (draft', notices)`；重编号/改名/锚点/文案清理/`groups` 规范化各只留一处，页面 `setDraft` 只剩 applyOp 一个写点；新增 10 条操作单测，既有 75 条编辑/DOM 断言不改语义。
- B3 槽位语法扩大为「判据 module」：引用形状、顺序、插入点、容量、作者参数校验。**done（2026-11-30，形状/顺序/兜底判据）**：`rules.py` 成为唯一 owner（`SLOT_REF` / `MIXED_REF` / `ordered_slots` / `is_visual_slot` / `is_optional_slot` / `is_rewritable_slot` / `has_single_ref` / `optional_slots_missing_fallback`），compile / 发布闸 / 随机档 / 文案改写 / Mixed 翻译全部复用；新增跨端字母表守卫，前端与后端漂移会当场变红。容量与作者参数校验仍按原入口。
- B4 拆成语法层（`source.py`）与 runtime adapter（`openai_compatible.py`），补 migration 的 `MAX_CHAIN`。**done（2026-11-30）**：`MAX_CHAIN` / `parse_model_chain` / `normalize_model_chain` / `encode_model_chain` 全部下沉 `source.py`，adapter 只 re-export；store / 迁移复用同一语法；`/models` 改走 `OpenAICompatibleClient.list_models()`；新增 owner 守卫与 adapter 拉取测试。HTTP/模型表私有名清理仍属后续小项。
- F4 改为「值坐标系 + 锚点清单」纯 module，不合并两个编辑器。**done（2026-11-30）**：新增 `promptCoordinates.ts`，DOM↔值偏移的序列化/长度/选区/设光标/公共前缀只此一份；锚点拼写从 `defaultText` 导出；补 8 条坐标单测，编辑器只消费函数。

### 7.2 候选判定修正

| 候选 | 深审结论 | 调整 |
|---|---|---|
| B1 | 证实且更大：11 条终态路径，三件独立缺陷 | 拆为 B1a/B1b/B1c，升为 P0 |
| F3 | 证实：预检对象与提交对象不同；后端 `/publish` 非绕过，但两入口口径不一致 | 保留 P1 |
| B2 | 证实：4 处预算/默认值 + 2 处 schema 默认 + 2 种回执缺省 | owner 为 `random_config`（避免 `random_settings` 反向依赖 `randomness`） |
| F1 | 证实且更大：14 state / 5 effect / 7+ 处重算；`authorText` 未透传 | 升为 P1 |
| F2 | 部分证实：重复编排成立；异步闭包旧草稿证伪 | 收益改为统一收尾，留 P2 |
| B3 | 证实且需扩大：形状 3 份、顺序 6 处、判据 4 处 | 收「判据」而非只搬正则 |
| B4 | 证实：链语法 3–5 份；`/models` 无 transport seam；私有名跨文件 | 拆语法层 / runtime adapter |
| F4 | 部分证实：mention 逻辑两份；根因是坐标系缺 owner | 改为值坐标 module，不合并编辑器 |

### 7.3 深审新增的 P0/P1

- P0：生成 H1/H2/H3、模板包 H1、LLM H1/H2。
- P1：模板规格基座 H1、模板规格前端 H1/H2、模板库前端 H1。
- 其余 Medium 按各文档 §3 的顺序处理，Low 与候选重构一起排。
### 7.4 Wave 2 执行状态（2026-11-29）

| 项 | 状态 | 结果 |
|---|---|---|
| W2-1 模板规格基座 H1 | done | `validate_spec` 拒绝引用附加输入槽位；主提示词与槽位文案同一判据 |
| W2-2 模板规格前端 H1 | withdrawn | 未复现：`serialize` 与 `caretOffset` 同口径；PromptBox 回归用例通过 |
| W2-3 模板规格前端 H2 | done | 响应回来先比 `authoredFingerprint`，本地已变则只推进 revision |
| W2-4 模板库前端 H1 | done | `isError` 时停止自动翻页，错误条 + 手动重试 |

### 7.5 F3 提交视图状态（2026-11-29）

- done：`promptDocument.buildSubmissionView` 产出唯一提交 payload；预检、保存草稿、发布、预检按钮都消费它。
- done：阻断项新增「可选槽位缺未选时文案」与「可选槽位单引用超过一次」，并接入 `optionalSlotRefCountError`。
- 未含：按能力区的提示词长度上限（仍归 M2，需要契约按能力返回或前端按模型 capability 取 min）。

### 7.6 B2 状态（2026-11-29）

- done：新增 `random_config`，统一默认预算、`total >= call` 归一、`effective_settings` 与回执 `settings_payload`。
- done：`randomness` 删除 `_rewrite_budgets`；`random_settings` 的解析/保存、`rewrite_debug` 的两个回执、两个 schema 的 default_factory 都消费同一 owner。
- done：显式 `max_tokens: null` 经 app_meta 往返后保留为动态预算，不再被 `DEFAULT_MAX_TOKENS` 覆盖。
- 测试：`api/tests/test_random_config.py` + 现有 randomness/debug 用例。

## 8. Batch 2 回填（2026-11-29）

Batch 2 三个单元共 43 条发现：**6 High / 17 Medium / 20 Low**。
新增修复顺序：

| 优先级 | 项 | 来源 | 完成口径 | 验证 |
|---|---|---|---|---|
| P0-1 | 权限目录为空时不得 prune | 身份 H1 | `prune_stale_permissions` 在 `catalog.codes()` 为空时直接返回，不删任何授权 | 空目录用例断言四层授权不变 |
| P0-2 | 参考素材的 `found` 作用域 | 任务 H1 | `found` 在分支外有安全初值；模型下线 / max_references=0 不再 `UnboundLocalError` | 单测：带参考素材 + 空 spec 的 `load` 正常返回 |
| P0-3 | `submit_unknown` 重试要确认 | 任务 H2 | `attempts>0 && !external_id` 与 `external_id` 一样要求 `confirmCharged`，且不抹台账证据 | 单测：无确认拒绝；有确认才清标记 |
| P0-4 | 删除 running 任务先取消 | 任务 H3 | 保留记录/任务号或先取消上游；不允许「行与凭证一起消失」 | 单测：删除调用 cancel 且审计留 externalId |
| P1-1 | 续期失败区分网络与认证 | 共享 H1 | 502/超时/断网不清会话，只有 401/403 才 endSession | token-refresh/http 单测覆盖 502 与 401 |
| P1-2 | 跨标签页续期竞态 | 共享 H2 | 失败侧先重新读共享 refresh，确认被轮换后再决定清场 | 两标签页并发续期用例只剩一个有效 refresh |

P2 起按各文档 §3 的 Medium/Low 顺序处理。Batch 3（library/image/shot/storyboard/usage 等）在 P0/P1 完成后启动。

### 8.1 Batch 2 P0 状态（2026-11-29）

- P0-1 身份 H1：**done**。空权限目录时 `prune_stale_permissions` 直接返回；回归用例锁定授权不被删。
- P0-2 任务 H1：**done**。`VideoTaskStore.load` 的 `found` 补安全初值；模型 `max_references=0` 时不再 `UnboundLocalError`。
- P0-3/P0-4、P1-1/P1-2：已由后续批次完成（见 8.1 下方与 8.15+）。
- P0-3 任务 H2：**done**。`submit_unknown` 与带任务号一样要求 `confirmCharged`；审计保留 attempts/error。
- P0-4 任务 H3：**done（后续收尾）**。删除在途任务前审计/cancel/abandon；幂等墓碑见 8.87。
- P1-1 共享 H1：**done**。续期只有 401 清场；502/超时/断网保留会话，watch 30 秒后重试。
- P1-2 共享 H2：**done（竞态窗口）**。401 失败后轮询跟票 600ms；对方始终不写回仍按 401 清场。

### 8.2 Batch 2 Medium 状态（2026-11-29）

- 身份 M1：**done**。改邮箱的 `password_slot` 覆盖 `_require_user` 与验密；并发峰值用例已补。
- 共享 M1：**done**。`SessionBootstrap` 在 anonymous 时清 `refreshError`，恢复页不再挡住登录页。
- 任务 M1：**done**。`abandon_submission` 提前到 commit 前；失败返回 502 且任务保持 failed 可重试。

## 9. Batch 3 回填（2026-11-29）

4 个单元共 70 条发现：**10 High / 29 Medium / 31 Low**。新增执行顺序：

| 优先级 | 项 | 来源 | 完成口径 | 验证 |
|---|---|---|---|---|
| P0-1 | 私有封装读权限 | 素材库 H1 | `get_pack` 与列表使用同一可见性判据，非所有者/非共享读 404 | 双用户：他人 pack id 读不到 |
| P0-2 | 封装成员看 `state` | 素材库 H2 | 继承读权限与 `/file` 同口径，草稿不因进包获得下载权 | 草稿入包 + 共享 → 成员 403/404 |
| P0-3 | 建包校验成员归属 | 素材库 H3 | 只能把「自己有写权限」的素材装包；原主人的列表/角标不被包隐藏 | 双用户建包用例 |
| P0-4 | 生图 submit_unknown 重试 | 生图 H1 | 与任务 H2 同判据：`attempts>0` 也要求 `confirmCharged` | image 重试拒绝/确认用例 |
| P0-5 | 生图删除在途 | 生图 H2 | 与任务 H3 同三步：审计 + cancel + abandon | running job 删除用例 |
| P0-6 | 模型驱动 retry 闸门 | 驱动 H1 | 与任务 H2 同判据，证据写审计 | 台账证据保留用例 |
| P0-7 | 并发提交冲突语义 | 驱动 H2 | `ReceiptConflict` 不再按 502「可能已计费」处理；后到者不得把赢家记录判死 | 并发 handle_submit 用例 |
| P1-1 | 派生任务过滤 | 用量 H1 | usage/export 都加 `derived_from_task_id IS NULL` | 去字幕一次后时长不翻倍 |
| P1-2 | 明细翻页上界 | 用量 H2 | 对 `page`/`offset` 设上限或改 keyset | 超大 page 400 |
| P1-3 | 总览聚合限流/分段 | 用量 H3 | 区间聚合加限流与上限，或改 SQL 聚合 | 高产区压测不 OOM |

Batch 4（shot/storyboard/catalog/health/api/core/db/infra）在 Batch 3 P0 完成后启动。

### 9.1 Batch 3 P0 状态（2026-11-29）

- 素材库 H1：**done**。`get_pack` 走 `access.load_visible`；私有包按 id 打开 404。
- 素材库 H2：**done**。包继承读只放行 `state=active` 成员；草稿/回收站不能借包下载。
- 素材库 H3：**done**。建包/改成员只收本人素材；跨所有者包不再隐藏原主人的素材。
- P0-4 生图 H1：**done**。`submit_unknown` 与带任务号一样要求 `confirmCharged`；审计留 attempts/error。
- P0-5 生图 H2：**done**。删除在途生图前审计 + `provider.cancel` + `abandon_submission`。
- P0-6 驱动 H1：**done**。`model_driver.retry` 闸门覆盖 `submit_attempts>0`；审计留证据。
- 生图/驱动的 M1（abandon 顺序）仍未修，沿用 Batch 3 计划。
- P0-7 驱动 H2：**done**。`ReceiptConflict` 改为 409 + `no_submission_sent`；runner 保留意图标记并退避，不再判「提交结果未知」。
- P1-1 用量 H1：**done**。usage/export 都过滤派生任务；总览、明细、导出回归已补。
- P1-2 用量 H2：**done**。明细 `offset > 10_000` 直接 400，避免大页深拉全量。
- P1-3 用量 H3：**done（后续收尾）**。overview/records 限流 + 5 万行上限；SQL `GROUP BY` 下推见下方 done 行。
- 生图 M1：**done**。`abandon_submission` 提前到 commit 前；失败 502 且记录保持 failed 可重试。
- 驱动 M1：**done**。`abandon_receipt` 提前到 commit 前；失败 502 且任务保持 failed 可重试。
- 用量 H3 SQL 下推：**done**。task/image provider 用 `GROUP BY` 聚合日桶与维度；`UsageRow.attempts` 承载组内条数；限流与 5 万组上限保留。
- 素材库 M1：**done**。恢复前检测同 owner/sha/kind 的活跃重复行，命中 409 而不是撞唯一索引 500。

### 8.3 认证/会话批次状态（2026-11-29）

- 共享 M2：**done**。续期响应带 `user` 时刷新 subject，换号不覆盖。
- 共享 M3：**done**。expired/unauthorized 带 token 也调用 logout；external 仍不调。
- 身份 M2：**done**。access 过期时登出仍按 sid 吊销会话，refresh 随后 401。

### 8.4 第二批 Medium 状态（2026-11-29）

- 身份 M3：**done**。本人经管理入口改邮箱直接 400，强制走 `/me` 再认证。
- 素材库 M2：**done（元数据）**。秒传命中提升 purpose/origin；文本秒传合并标签；名称保持旧行。
- 用量 M1：**done**。`avgDurationSec` 分母只算视频成功数。

### 8.5 第三批 Medium 状态（2026-11-29）

- 生图 M2：**done**。续查不了的 running 记录超过 2× 巡检阈值后置 failed，保留 `external_id`，不再永久占用在途额度。
- 素材库 M3：**done**。草稿采纳/驳回改用条件 UPDATE 抢占，并发审批只有一方生效，不会写两条轨迹。
- 用量 M2：**done**。导出时间参数统一归一 UTC 后落库与比较，sqlite 不再整体偏移。

### 8.6 第四批 Medium 状态（2026-11-29）

- 生图 M3：**done**。参考图快照缺存储键时 `input_error` 拦在 `build_request`，不再静默退化成纯文生图。
- 用量 M3：**done**。导出领取/成功/失败写回都带状态谓词；被巡检判死或删除后不再复活，也不再把 `StaleDataError` 抛给队列。
- 素材库 M5：**done**。彻底删除遇到并发恢复返回 409，不再 200 静默跳过。

### 8.7 第五批 Medium 状态（2026-11-29）

- 生图 M6：**done**。记录落库后入队失败不再裸 500；保持 queued 由巡检补投，避免用户误判重提。
- 素材库 M6：**done**。回收站 GC 逐条隔离异常，报告/审计/CLI 都带失败条数与原因。
- 用量 M6：**done**。导出取 `max_rows+1` 识别截断，超限明确失败（413），不再交付静默截断的半个文件。

### 8.8 第六批 Medium 状态（2026-11-29）

- 生图 M4：**done**。已受理记录按 `updated_at` 判陈旧，续接前刷新它；一条死链只会被续一次，活链不会被叠加轮询。
- 素材库 M8：**done**。文本读入口复用 `load_readable`，`/text`、`/text/raw`、`/file` 对包继承同口径。
- 素材库 M9：**done（并发部分）**。改包支持 `expectedVersion` 条件抢占并回传 `stateVersion`；改写他人包的权限口径保持现状，待产品确认。

### 8.9 第七批 Medium 状态（2026-11-29）

- 身份 M5：**done**。「最后一个超管」守卫在 PG 上先拿事务级 advisory lock 再计数，两个超管互相停用不再双双通过；sqlite 依赖写锁串行。
- 身份 M6：**done**。`purge-users` 的超管口径复用仓储层 `superuser_equivalent_ids`，个人 / 小组 `*` 与鉴权侧同源。
- 生图 M5：**done**。`count` 上限收紧为 1；schema 与 `params.count` 两条入口都在受理期拒绝多张，避免按 n 计费却只落一张。

### 8.10 第八批 Medium 状态（2026-11-29）

- 身份 M7：**done**。同名非内置角色会让内置引导拒绝启动；权限补齐只作用于 `is_builtin=True`。
- 模型驱动 M4：**done**。不支持的取消返回 501 且本地保持 running；成功/失败/不支持都写 `model_driver.cancel` 审计。

### 8.11 第九批 Medium 状态（2026-11-29）

- 身份 M4：**done**。自助改资料、管理员改资料/踢下线、小组改名、登出都接上审计；邮箱只记字段名与变更标记。
- 模型驱动 M5：**done**。热刷新加进程内互斥，端点写 `model_driver.drivers.refresh` 审计。
- 模型驱动 M7：**done**。本链路 `build_request` 传 `channel_used=base64`（有参考素材时），台账不再恒为空。

### 8.12 第十批 Medium 状态（2026-11-29，回到 Batch 1）

- 生成 M1：**done**。轮询遇不可重试 `AppError` 一跳内判失败并写原始文案，不再烧满墙钟预算。
- 生成 M2：**done**。轮询调度失败时，已有 `external_id` 的记录保留 running 等巡检续接，不再诱导重试。
- 模板包 M1：**done**。`set_tags` 补作者校验，拥有 create 不再能改他人模板分类标签。

### 8.13 第十一批 Medium 状态（2026-11-29）

- 生成 M5：**done**。框架恢复按 kind 隔离异常，一个未注册/失败 kind 不再阻止启动或连累其余 kind。
- LLM M2：**done**。非法模型 id 的 `ValueError` 转 `BadRequest`（400），不再穿成 500。
- 模板包 M6：**done**。随机改写配置保存带 `expected_version`，CAS 落败返回 409。

### 8.14 第十二批 Medium 状态（2026-11-29）

- 生成 M3：**done**。资产指针写回失败改为 `logger.exception` + rollback，不再静默。
- 生成 M6：**done**。同步结算传 `persist_required`，落盘失败走 failed；顺带修正 `test_generation_ingest` 的 outbox 投递。
- 模板包 M2：**done**。软删 key 再保存返回点名回收站的 409。

### 8.15 第十三批 Medium 状态（2026-11-29）

- 模板包 M3：**done**。未知 `slotValues` key 直接 400 并点名，不再静默丢弃。
- 模板包 M5：**done**。新增发布内容指纹（排除展示字段），只改展示图不再虚增版本。
- 模板规格基座 M7：**done**。int 参数拒绝小数截断；未声明 `min` 不再默认 1。

### 8.16 第十四批 Medium 状态（2026-11-29）

- 模板包 M7：**done**。发布/下架共享状态 CAS，并发下架不会被发布覆盖。
- LLM M3：**done**。迁移超长链直接报错，不写出运行时不接受的配置。
- LLM M4：**done**。畸形 usage 归零，已计费的 200 响应不再变 500。

### 8.17 第十五批 Medium 状态（2026-11-29）

- LLM M1：**done**。链内某家配置缺失/坏模型表被标 provider-scoped，降级继续。
- 模板规格基座 M4：**done**。作者写死的参数值在保存/发布前按同一套规则校验。

### 8.18 第十六批前端 Medium 状态（2026-11-29）

- 模板规格前端 M5：**done**。素材选择器改为无限翻页，第 25 张之后可选。
- 模板库前端 M1：**done（主缺陷）**。包 404 判定改用 `ApiError` + `errorHttpStatus`，多包订阅留作后续。
- 模板库前端 M5：**done（素材/封装包）**。查询失败显示错误态，不再写成「库里没有」。

### 8.19 第十七批 Medium 状态（2026-11-29）

- 生成 M4：**done**。图片链路实现 `extend_deadline`，排队可顺延墙钟。
- LLM M5：**done**。改名的校验与写入同处锁内，落盘前复核并发漂移。

### 8.20 第十八批 Medium 状态（2026-11-29）

- 模板包 M9：**done**。发布支持 `expectedRevision`，预检/保存与发布之间建立修订号握手。

### 8.21 第十九批前端 Medium 状态（2026-11-29）

- 模板规格前端 M3：**done**。删槽位同时清 `filledText` / `emptyText` 的引用。
- 模板规格前端 M4：**done**。建容器前先规范化，`nextGroupKey` 避开残留声明。
- 模板规格前端 M6：**done**。选中时文案引用可选槽位时实时红字提示。

### 8.22 第二十批前端 Medium 状态（2026-11-29）

- 模板库前端 M2：**done**。筛选不再静默改选模板，右栏记住当前模板并提示被隐藏。
- 模板库前端 M6：**done**。提交前复核缺项与版本，`submitting` 串起 compile→task。

### 8.23 第二十一批前端 Medium 状态（2026-11-29）

- 模板规格前端 M7：**done**。保存遇 409 自动拉最新 revision 并用本地内容重发一次。

### 8.24 第二十二批前端 Medium 状态（2026-11-29）

- 模板库前端 M3：**done**。模型目录缺条目时禁用生成并提示，不再按视频提交 image 模型。
- 模板库前端 M4：**done**。改写文本框显式透传作者原文，引用允许集合不再依赖挂载时序。
- 模板库前端 M7：**done**。历史修饰符引用计入必传/均衡 pinned，不再藏掉要填的槽位。

### 8.25 共享运行时 Low 状态（2026-11-29）

- 共享 L1：**done**。登录入口路径改为精确比对。
- 共享 L2：**done**。认证旁路透传已有 `ApiError`。
- 共享 L3：**done**。mock 适配器加载失败不再永久缓存。
- 共享 L4：**done**。已过期的 refresh 不被采纳。

### 8.26 用量 Low 状态（2026-11-29）

- 用量 L1：**done**。生图明细补 `ownerName`，与视频行一致。

### 8.27 第二十三批 Low 状态（2026-11-29）

- 驱动 L1：**done**。取登录态超时会 kill 子进程并回收。
- 驱动 L2：**done**。非 JSON 响应转 `UpstreamError`，不再 500。
- 身份 L1：**done**。`displayName: null` 由 schema 拒成 422。
- 身份 L2：**done**。`create_access_token` 的 `extra` 不能覆盖保留 claim。

### 8.28 第二十四批 Medium 状态（2026-11-29）

- LLM M6：**done**。`/models` 拉取收进客户端适配层（可注入 transport），错误分类与 `/test` 同口径。

### 8.29 第二十五批 Low 状态（2026-11-29）

- 生成 L1：**done**。产物未落库文案改写上游任务号。
- 驱动 L5：**done**。密钥掩码收窄为前 2 后 2。
- 身份 L3：**done**。scrypt 参数设上界并捕获 `MemoryError`。

### 8.30 第二十六批 Low 状态（2026-11-29）

- 用量 L2：**done**。`summary.clamped` 明确标注区间被截断。
- 身份 L4：**done**。doctor 把角色权限里的失效码也计入 WARN。

### 8.31 第二十七批 Low 状态（2026-11-29）

- 驱动 L6：**done**。被拒轮次保留为 `superseded` 历史行，不再物理删除。
- 生成 L2：**done**。恢复跳过计入 `skipped`，与「没有记录」可区分。

### 8.32 第二十八批前端 Medium 状态（2026-11-29）

- 模板规格前端 M1：**done**。提交前按模型能力检查提示词长度。
- 模板规格前端 M2：**done**。契约新增图片能力上限，编辑页按能力取数。

### 8.33 第二十九批 Medium 状态（2026-11-29）

- LLM M7：**done（链语法）**。`normalize_model_chain` 统一保存/运行时/迁移的链校验。

### 8.34 第三十批 Medium 状态（2026-11-29）

- 模板规格基座 M5：**done（后续收尾）**。兜底要求同口径；文本单引用约束见 8.90。

### 8.35 第三十一批 Low 状态（2026-11-29）

- 用量/导出 L3：**done**。`since >= until` 422；`status` 入口收成任务词表（8.53）。
- 素材库 L2：**已修复通配符**。关键词搜索按字面量转义 `%`/`_`。

### 8.36 第三十二批 Medium 状态（2026-11-29）

- 模型驱动 M6：**done**。非占位模型 id 必须以驱动名为前缀，第三方不能按文件名字典序抢占。

### 8.37 第三十三批 Low 状态（2026-11-29）

- 身份 L6：**done**。改角色名/描述也要过「不高于自己」守卫；内置角色改名仅超管可做。

### 8.38 第三十四批 Medium 状态（2026-11-29）

- 模板规格基座 M6：**done（后端）**。引用字母表由 `rules` 单点导出，`compile` 派生；前端对齐留待契约生成。

### 8.39 第三十五批 Low 状态（2026-11-29）

- 生成 L3：**done**。终态计数进 `/metrics`，轮询每跳诊断日志降为 debug。

### 8.40 第三十六批 Low 状态（2026-11-29）

- 用量 L8：**done**。`usage:read:all` 可直接进看板。
- 导出 L6：**done（审计）**。回收任务写 `export.reclaim` 计数审计。

### 8.41 第三十七批 Low 状态（2026-11-29）

- 素材库 L6：**done**。移入回收站无条件清组行。
- 用量 L7：**done**。各来源并发聚合，首屏延迟不再相加。

### 8.42 第三十八批 Low 状态（2026-11-29）

- 驱动 L7：**done**。授权凭据带 runId/时间；畸形去字幕 id 抛 `BadRequest`。
- 驱动 L8：**done**。统一门面保留框架参数键。

### 8.43 第三十九批 Low 状态（2026-11-29）

- 导出 L4：**done**。远端下载签名带 `response-content-disposition` 文件名。

### 8.44 第四十批 Low 状态（2026-11-29）

- 素材库 L5：**done（后续收尾）**。彻底删除清 `LibraryDraftReview`；`assetDeleted` 见 8.88。
- 素材库 L10：**done**。入库归属只认原片 key，排除封面键与回收站行。

### 8.45 第四十一批 Medium 状态（2026-11-29）

- 素材库 M4：**done**。包成员 `asset_id` 唯一索引 + 冲突 409；迁移含历史去重。

### 8.46 第四十二批 Medium 状态（2026-11-29）

- 模型驱动 M3：**done（后续收尾）**。锁判定/终态/告警完成；libtv 台账见下方 M2 done。

### 8.47 第四十三批 Medium 状态（2026-11-29）

- 模型驱动 M2：**done（后续收尾）**。可轮询无 task_id 回填；libtv 台账见 8.51。

### 8.48 第四十四批 Medium 状态（2026-11-29）

- 素材库 M7：**done**。成员标签/状态变化后重算包封面与共同标签；回归覆盖删除封面成员与撤标签。

### 8.49 第四十五批 Medium 状态（2026-11-29）

- 用量 M7：**done**。新增 `permission-directory` 注入口；导出 worker 构建前复核权限与停用状态。

### 8.50 第四十六批 Medium 状态（2026-11-29）

- 用量/导出 M4：**done**。活跃导出的同参数唯一索引（迁移含历史行占位摘要），并发建单只放行一条。

### 8.51 第四十七批 Medium 状态（2026-11-29）

- 模型驱动 M2：**done**。grsai 快成功可回填；libtv 提交纳入台账，崩溃恢复可找回凭证。
- 附带：`_download_to_file` 先过安全校验再建 HTTP client（被拦地址不触发代理初始化）。

### 8.52 第四十八批 Low 状态（2026-11-29）

- 生图 L4：**定稿接受**。两条联合索引已加；`coalesce` 表达式索引当前规模不做。
- 模型驱动 L4：**done**。4xx 保留上游 code/message（429 单独文案）；素材元数据的时长/宽高/帧率转换失败转 400 而不是 500。
- 附带：百炼「未知回执禁止重提」的测试期望从 `UpstreamError` 校正为台账的 `ReceiptConflict`（行为早已收口到 guard）。

### 8.53 第四十九批 Low 状态（2026-11-29）

- 生图 L3：**done**。通用入口拒绝 `internal`/`placeholder` 模型；占位模型不再能产出 example.com 假图。
- 生图 L5：**done**。同键重放失败记录改 409 并要求换新键；成功记录仍按幂等返回。
- 素材库 L2：**done**（补记）。搜索词 `%`/`_` 已转义。
- 素材库 L7：**done**。标签深度注释统一为两级；`state_version` 不再把 0 说成哨兵。
- 素材库 L9：**done**。按「新建随上传开放」定稿，`library:create` 与 `library:tag:manage` 文案写清边界。
- 素材库 L10：**done**（补记）。`_assert_own_key` 只认原片键且排除回收站。
- 导出 L3：**done**。`status` 入口收成任务词表；`since>=until` 保持 422；`appliedParams` 仍未加。

### 8.54 第五十批 Low 状态（2026-11-29）

- 模型驱动 L3：**done**。存量回执迁移逐行 SAVEPOINT，冲突不再抹掉此前已写入的行。
- 导出 L5：**done**。CSV 公式前缀补上 LF；审计 `detail` 已按 JSON 文本入格。
- 导出 L6：**done**。回收任务单次调用翻页扫完，不再每小时卡 200 条。
- 模板封装 L1：**done**。随机改写失败写 warning（模板 key / 槽位 / 异常），有 caplog 回归。

### 8.55 第五十一批 Low 状态（2026-11-29）

- 任务 L1：**done**。人工重试复位 `submit_mode`，不再沿用上一轮供应商形态。
- 任务 L8：**done**。解析供应商失败且带参考素材时 fail-closed（502），不跳过限制校验。
- 生成 L5：**done**。恢复期入队失败写 `generation.redispatch` outbox，投递器重投；新增回归。

### 8.56 第五十二批 Low 状态（2026-11-29）

- 任务 L2：**done**。去字幕尺寸按画幅通用计算（短边 720、长边取 8 倍数）。
- 任务 L3：**done**。空白 prompt 422、全空格 title 回落到 prompt 前缀。
- 任务 L4：**done**。阈值告警按生效值去重；目录解析失败时用驱动配置兜底预算。

### 8.57 第五十三批 Low 状态（2026-11-29）

- 素材库 L8：**done**。标签树不再截断历史三级链，路径与深度取真实值。
- 任务 L5：**done**。已终态任务的批量删除补 `task.delete` 审计（含 ids/skipped/externalIds）。

### 8.58 第五十四批 Low 状态（2026-11-29）

- 模板封装 L5：**done**。`randomPrompt` 非空写入改 422（已下线），读取保留老值。
- 模板核 L3：**done**。`has_bad_placeholder` 复用 `strip_valid_refs`，摘引用只剩一份实现。
- 模板核 L4：**done**。槽位 key 报错带 repr 与规则；allowed_models 按 id 形状 fullmatch。

### 8.59 第五十五批 Low 状态（2026-11-29）

- LLM L2：**done**。保存回执按 `effective()` 报生效密钥与 source（env 优先生效）。
- LLM L4：**done**。`/test` 新增 `ProviderTestOut` 并重导契约；前端改用生成类型。
- LLM L6：**done**。timeout 上限 600s；`/test` 加 30s 总预算。

### 8.60 第五十六批 Low 状态（2026-11-29）

- 模板核 L1：**done**。补多值槽位连续编号用例（hero 2 张占 2/3，detail 从 4 起）。
- 模板核 L2：**done**。`ordered_slots` 统一导出，五处内联排序与 DB 排序全部收口。
- 模板核 L5：**done**。翻译空串回退原文、缺失引用报错带编号、边长声明反转抛 ValueError。
- 任务 L6：**done**。去字幕地址签名失败只留空地址，不再 500。

### 8.61 第五十七批 Low 状态（2026-11-29）

- 模板封装 L2：**done**。`slotValues` 总量契约层限 10；填表素材查询合并为 2 次端口调用。
- 模板封装 L3：**done**。未被提示词引用的可选槽位填了素材直接 400，不再静默占号计费。
- 共享运行时 L6：**done**。全局 409 处置改挂 `mutationCache.onError`，hook 级 onError 不会顶掉。

### 8.62 第五十八批 Low 状态（2026-11-29）

- LLM L5：**done**。降级日志带类型、upstream_status 与脱敏 message。
- LLM L7：**done**。`source.env_path()` 收口 `.env` 路径，store 写入走同一处。

### 8.63 第五十九批 Low 状态（2026-11-29）

- 模板库前端 L2：**done**。`missing` 判定按 `binding ?? 'user'` 归一。
- 模板库前端 L5：**done**。包分发匹配的 `group` 先 trim，与容器绘制一致。
- 生图 L1：**done**（补记）。用量明细补 `ownerName`，与总览同口径。

### 8.64 第六十批 Low 状态（2026-11-29）

- LLM L3：**done**。原子写抽到 `infra/atomic_file`：保留权限、POSIX fsync 目录；两处调用点共用。

### 8.65 第六十一批 Low 状态（2026-11-29）

- 模板库前端 L1：**done**。`customAvailable` 按 custom 可见集判断，只有固定可选槽位时置灰。
- 模板库前端 L4：**done**。容器成员行与按钮共用 `requiredCounts`，「可留空」不再与禁用矛盾。

### 8.66 第六十二批 Low 状态（2026-11-29）

- 模板规格前端 L1：**done**。`rekeySlot` 按 `referencedKeys` 认 Mixed 引用，改类型不再可能的悬空改名。
- 模板规格前端 L2：**done**。字数预检/红字/计数条统一按 `stripAnchors` 后长度。
- 模板库前端 L8：**done**。多选满额再点有明确提示，不再静默丢弃。

### 8.67 第六十三批 Medium 状态（2026-11-29）

- 任务 M3：**done**。去字幕上次失败再点改 409，details 带 variantId/externalId，指向派生任务 retry。
- 任务 M7：**done**。`task:update` 只能改自己的标题；read:all 的运营不再能改他人展示字段。
- 任务 M2/M4：**done**（补记，代码已含派生过滤与墙钟硬上限）。

## 9. 残留项已全部关闭（2026-11-30）

原先列在「待处理」的条目都已落地或定稿接受，逐条见对应模块文档的「状态」行：

- 任务 M5/M6、模板核 M5、共享 L5、导出 M5、素材库 L1/L3/L4、图像 L2：均已修复。
- 导出 L5/L6、模板封装 L1/L4、素材库 L5、身份 L5 等：均已修复。
- 不再存在「部分修复 / 留待产品决定」的审查项；后续产品口径变化时按新条目开新批次。

### 8.68 第六十四批 Low 状态（2026-11-29）

- 模板规格前端 L5：**done**。新建容器名把回退名纳入占用，空名容器不再与新建重名。

### 8.69 第六十五批 Low 状态（2026-11-29）

- 模板库前端 L3：**done**。引用形状与 `isOptionalSlot` 收口到 `specDraft`，`slotIndexRefs` 只做委托。
- 模板库前端 L6：**done**。aside 主按钮只在桌面渲染，窄屏仅固定底栏，消除双主 CTA。

### 8.70 第六十六批 Low 状态（2026-11-29）

- 素材库 L3：**done**（角标部分）。列表默认不算分面，侧栏走独立 `/library/facets`；`includeFacets=true` 保留旧行为。

### 8.71 第六十七批 Low 状态（2026-11-29）

- 模板规格前端 L3：**done（后续收尾）**。layout effect 复位，旧筛选首帧请求已消除。
- 模板规格前端 L6：**done**。userSelectableKeys 并入已知 billingMode，目录未就绪也能清洗老草稿。

### 8.72 第六十八批 Low 状态（2026-11-29）

- 模板规格前端 L4：**done**。打标面板打开时跟随服务端 `tagIds`，刷新不再用旧勾选覆盖。

### 8.73 第六十九批状态回填（2026-11-29）

- 回填此前批次已修复但缺状态行：生成 H1/H2/H3、LLM H1/H2/M5/M6/L1、身份 L2、图像 L1、导出 L5/L6、任务 M4、模板封装 H1/M2/M4、模板核 M1/M2/M3、模板规格前端 H1/L5/L6。
- 剩余未处理集中在第 9 节：任务 M5/M6/L7、用量/导出 M5、素材库 L1/L4、图像 L2、共享运行时 L5、身份 L5、模板库 L7、模板封装 L4、生成 L4 等。

### 8.74 第七十批 Low 状态（2026-11-29）

- 生成 L4：**done**。记录缺时间字段时 warning 一次（按 id 去重），预算失效可见，仍由 max_polls 兜底。

### 8.75 第七十一批 Low 状态（2026-11-29）

- 身份 L5：**done**。`/me/sessions` 支持 limit/offset 翻页，旧设备可找出来踢掉；默认仍限 50。

### 8.76 第七十二批 Medium 状态（2026-11-29）

- 用量/导出 M5：**done（后续收尾）**。内置源 `iter_rows` 流式，rows/bytes 都不常驻；列表协议仅兜底。

### 8.77 第七十三批 Low 状态（2026-11-29）

- 共享运行时 L5：**done（后续收尾）**。手写封套也改 `T | null`，`auth.unwrap` 拒绝空数据。

### 8.78 第七十四批 Low 状态（2026-11-29）

- 图像 L2：**done**。`GET /images?job=` 定位单条；生图页消费 `job` 深链并提供「查看全部」。

### 8.79 第七十五批 Medium 状态（2026-11-29）

- 任务 M5：**done**。新增 `template-catalog` 端口；task 受理按真实模板解析版本/名称，假 key 或越界版本整组丢弃。回归覆盖伪造名称与幽灵 key。

### 8.80 第七十六批 Medium 状态（2026-11-29）

- 任务 M6：**done（后续收尾）**。提交后按确定顺序复核名额，后到者自撤 + 429。

### 8.81 第七十七批 Low 状态（2026-11-29）

- 模板规格前端 L3：**done**。重置改 layout effect，切换/重开不再用旧筛选发首帧请求。

### 8.82 第七十八批 Low 状态（2026-11-29）

- 模板库前端 L7：**done**。展示案例冻结进版本快照（迁移 + 发布写入 + 出参），模板库读 latest；草稿换图不再改已发布封面。

### 8.83 第七十九批决策落地（2026-11-30）

- 模板封装 L4：**done**（按产品选择「偶尔白付一次调用」）。当前提示词已确定超限时调模型前就 400；不确定的情况仍先调用、编译后按真实长度判。

### 8.84 第八十批 Low 状态（2026-11-30）

- 素材库 L1：**done（远端）**。封面改走 `presigned_download_url`（6h），S3 私有桶可用；本地开发仍 `/static`。

### 8.85 第八十一批 Low 状态（2026-11-30）

- 任务 L7：**done**。新增 `task_asset_references` 反向索引（迁移含存量回填），ORM 事件维护，引用检查走 `asset_id` 点查。

### 8.86 第八十二批 Low 状态（2026-11-30）

- 素材库 L4：**done**。`/library/packs/page` 返回 items/total；标签过滤下推后分页，只加载当前页成员；选择器取前 100 并在超出时提示收窄。

### 8.87 第八十三批 High 收尾（2026-11-30）

- 任务 H3：**done**。新增幂等键墓碑表（迁移 `h3f6d4a35c97`）；删除带键任务后再用同键提交返回 409，不再可能重复付费。

### 8.88 第八十四批状态收尾（2026-11-30）

- 素材库 L5：**done**。`ShareRequestOut.assetDeleted` 标记资产已彻底删除的历史申请单。
- 模板规格前端 L3：**补记 done**。layout effect 复位已消除旧筛选首帧请求。

### 8.89 第八十五批 Medium 收尾（2026-11-30）

- 任务 M6：**done**。去字幕按成片作者计数；提交后按确定顺序复核名额，并发穿透的后到者自撤 + 429。

### 8.90 第八十六批收尾（2026-11-30）

- 模板核 M5：**done**。文本槽位纳入单引用约束，重复引用直接 400；兜底要求按类型收窄。
- 素材库 M4 权限口径：**定稿维持现状**（delete:any 可改包，权限文案已写明）。

### 8.91 第八十七批残项定稿（2026-11-30）

- 共享 L5：后续已修复（手写封套 `T | null` + 解包拒绝空数据，见 8.93）。
- 导出 M5：后续已修复（内置源 `iter_rows` 流式，见 8.94）。
- 图像 L4：定稿接受现有联合索引，不做 `coalesce` 表达式索引（当前规模收益不足）。
- LLM 模型表语法：定稿接受保存侧校验、运行侧只读。
- 素材库 L3：列表不返回 facets 已落地；`_tags_of` 词表复用收益有限，定稿接受现状。

### 8.92 第八十八批收尾（2026-11-30）

- 模板库 M5：**done**。模板标签栏补错误态，三处查询失败都不再伪装空库。
- 模型驱动 L3：补记 libtv 台账已在 M2 落地。
- 导出 L7、素材库 L1、图像 L1、模板规格前端 F3：状态改为定稿表述。

### 8.93 第八十九批收尾（2026-11-30）

- 共享 L5：**done**。手写封套同步为 `T | null`；`auth.unwrap` 显式拒绝成功但无数据；mock 类型同步。

### 8.94 第九十批 Medium 收尾（2026-11-30）

- 用量/导出 M5：**done**。任务/审计源实现 `iter_rows`（`session.stream`），worker 逐行写 CSV；rows 与 bytes 均不再全量常驻，列表协议仅作第三方源兜底。


## 10. 最终审计（2026-11-30）

- 审查文档：13 份模块文档共 202 条 `### H/M/L`，全部有状态行；除 1 条「撤回（未复现）」外均为「已修复」或「定稿接受（性能/契约取舍）」。
- 后端：`python -m pytest -q` → **2540 passed / 15 skipped / 2 failed**；两条失败仅因本机 `HTTP_PROXY`/`NO_PROXY` 格式让 httpx 解析报错，`unset` 代理变量后 `test_http_client` 29 项全过。
- 前端：`npx vitest run` → **1490 passed**；`npm run typecheck` 通过。
- 迁移：整套测试含 `test_migrations`，新增 `task_asset_references`、幂等墓碑、模板版本展示案例三次迁移均通过升降级。
- 未 push（用户未要求）。

### 8.95 第九十一批 Low 收尾（2026-11-30）

- 素材库 L1：**done（含本地）**。本地 `/static` 改为签名 token 受控路由；S3 走预签名。未签名/过期/篡改 401，`<img>` 无需额外请求头。

### 8.96 第九十二批修正（2026-11-30）

- 模板封装 L5：写路径改在 `save`/`validate` 入口 400 拒绝 `randomPrompt`；读取保留老值，修复老草稿列表 500。

## 11. 架构候选收尾（2026-11-30）

- B1 / B2 / F3：前序批次已完成。
- F1：`fillPlan.ts` 收口模板库填写计划；15 条计划单测。
- F2：`draftOps.ts` 收口六类草稿结构操作；10 条操作单测。
- B3：`rules.py` 成为引用形状与判据唯一 owner；跨端字母表守卫。
- B4：链语法/编码下沉 `source.py`，`/models` 走 client adapter；store 私有名转公开。
- F4：`promptCoordinates.ts` 收口 DOM ↔ 值坐标换算；8 条坐标单测。
- 产品口径（2026-11-30）：`LLM_<N>_MODEL` **废弃**（运行时字段已删，迁移不再落盘，改名/删除清理遗留键）；
  429 **按链换供应商**（`RateLimited` 可降级，已有跨供应商用例钉住）。
- 验证：后端 **2556 passed / 15 skipped**；`ruff check src tests migrations` 通过；`mypy --platform win32 src` 324 文件通过；前端 `npm run verify` **1524 passed**（typecheck / lint / 视觉令牌 / build 全绿）。
- 未 push（用户未要求）。
