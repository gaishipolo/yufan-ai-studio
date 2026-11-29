# 生图链路深审（api/src/modules/image）

## 1. 范围与边界

- 审查单元：`api/src/modules/image` 全部 14 个 py 文件（`__init__` / `dependencies` / `feed_provider` / `health` / `library_references` / `maintenance` / `models` / `permissions` / `pipeline` / `router` / `schema` / `seed` / `service` / `usage_provider`，共约 2000 行）。
- 只读核对的消费面：`generation/{pipeline,recovery,runner,spec,store}.py`、`db/guarded_update.py`、`core/{idempotency,param_schema,library_refs,library_text,ports/submission_ledger}.py`、`infra/ai/{base,router}.py`、`infra/reference_inline.py`，不做 generation 内部复审。
- 测试阅读：`test_image_{retry,delete,in_flight_cap,scope,persist,references,params,policy,name,param_passthrough}.py`、`test_generation{,_recovery,_ingest,_state_machine}.py`（只作覆盖度参照）。
- 对照基线：`docs/reviews/2026-11-29/01-generation.md`、`FIX_PLAN.md`（尤其 §8 的 P0-3 / P0-4 与 §8.2 任务 M1）。
- 未覆盖：`modules/model_driver/kit/submission_guard.py` 的台账写入时序（按 `core/ports/submission_ledger.py` 的接口语义推断）；前端 ImagePage 的完整交互只读到数据契约与深链消费点。

## 2. 结论摘要

- **昨天在 task 链上修掉的三条资金闸门，image 一条都没跟上**：`submit_unknown` 重试免确认（H1）、删除在途记录不取消不留证（H2）、台账作废晚于 commit（M1）。FIX_PLAN 把前两条定为 P0、第三条定为「已修」的 M，但只有 `task/service.py` 改了。
- 状态机主干本身正确：终态全部走条件更新（`db/guarded_update.py:32-36`），提交幂等键 + 唯一索引 + 指纹三重防线成立（`models.py:101-106`、`service.py:212-229, 316-326`）。
- 生图特有的两处「静默降级」最伤用户：参考图快照一旦解析失败就退化成纯文生图（M3），`count>1` 只落回一张却按张计用量（M5）。两者都不会报错。
- 周期巡检是自研的一套，和框架 `recover_kind` 有三处口径分叉（判陈旧用 `started_at`、每轮无条件 `resume`、对同步孤儿只打日志），代价是重复轮询链与永久占额度（M2/M4）。

## 3. 发现

### H1 「提交结果未知」的失败记录一键即重投：绕过确认闸门，直接产生第二份账单

- 证据：`modules/image/service.py:419-430` 只在 `job.external_id` 非空时要求 `confirm_charged`；`submit_attempts>0`（无任务号）直接放行，并在 `service.py:443` 把 `submit_attempts` 清成 0。对照 `modules/task/service.py:620-643`：`possibly_charged = bool(external) or attempts>0`，两条证据都要求确认。
- 「attempts>0 且无 external_id」的语义在框架里就是「供应商可能已受理」：`generation/spec.py:77-84`、`runner.py:253-271` 会用 `SUBMIT_UNKNOWN_MESSAGE`（文案写明「可能已产生费用，请核对后手动重试」）判死。image 的 docstring（`service.py:400-402`）把它解释成「没确认受理，重试安全」，与框架定义相反。
- 触发与后果：Agnes 提交超时/连接中断 → runner 判 failed 且保留 attempts → 用户在任务中心点「重试」。前端只在收到 `409 + confirmChargedRequired` 时才弹二次确认（`studio/src/shared/api/types.ts:77-84`、`task-preview/ImagePreviewModal.tsx:45-56`），而 image 永远不返回这个 409，于是**一次点击 = 第二次 `provider.submit()` = 双份账单**，且这次连「可能已扣费」的提示都没有。
- 附带证据丢失：`service.py:441` 先清 `error_message`，`service.py:457-468` 的审计也没有 `previousSubmitAttempts` / `previousError`；task 侧两者都留（`task/service.py:686-692`）。清完之后，"这一轮到底可能花了多少钱" 只剩一条 attempts 被归零的记录。
- 最小修复属主：`modules/image/service.py::retry`——`possibly_charged` 判据与 task 对齐（含 attempts），确认前不动现场，确认后把 attempts/error 写进审计。
- 验证：把 `tests/test_image_retry.py:476-496` 的用例改成「attempts=1 无 external_id + 无 confirm → 409 且状态不变」；再加一条「带 confirm 才清 attempts，审计含 previousSubmitAttempts」。
- 备注：现有用例 `test_image_retry.py:476` 正是把不安全行为固化成了预期（`submit_attempts=1` 直接重试成功），修复时须同步改写。
- **状态（2026-11-29）**：已修复。闸门与 task 同判据；确认后审计保留 `previousSubmitAttempts` / `previousError`；旧用例已改写为「先 409、确认后 200」。

### H2 删除在途生图记录＝行与账单凭证一起消失：上游继续生成计费，本地无从对账

- 证据：`modules/image/service.py:372-378` 只按可见性过滤，不看 status，直接 `session.delete(row)`；全过程没有 `provider.cancel`、没有 `audit`、没有 `abandon_submission`。对照 `modules/task/service.py:769-801`（P0-4 已修）：在途记录先写审计（含 externalId/submitAttempts）、尽力取消上游、作废台账，再删行。
- 触发与后果：一条 `running` + `external_id` 的作业被删 → 下一次轮询 `store.load()` 返回 None（`runner.py:545-558`）静默返回，**没有任何人再去 cancel 或记录结果**；供应商侧照常出图计费，而我们既没有行、也没有审计，值班只能从供应商账单反推。用户 2026-11-15 接受的是「失败记录删了不能重试」，不是「在途任务删了就当没花过钱」。
- 第二条后果：`queued` 记录被删时，队列里那条 `submit:image:<id>` 作业仍在（幂等键按 id 生成，`runner.py:183-189`），`handle_submit` 走「记录不存在」分支返回（`runner.py:243-246`）；订单消失但队列动作留下，与「删除即放弃」的语义不一致，也无法从队列侧解释。
- 最小修复属主：`modules/image/service.py::delete_jobs`——对 `queued/running` 复用 task 的三步（审计 → `provider.cancel` → `abandon_submission`），或干脆拒绝删除在途记录并提示先等/先取消。
- 验证：单测插入 `running` + `external_id`，monkeypatch provider 记录 cancel 调用，断言 `cancel(external)` 被调用一次、审计含 externalId、台账 abandon 被调用；再断言 `queued` 记录删除时提交作业不会去提交供应商。
- **状态（2026-11-29）**：已修复。删除 `queued/running` 前写 `image.delete` 审计、尽力 `provider.cancel`、作废台账；回归用例已补。

### M1 重试先 commit 再作废台账，作废失败直接 500：记录停在「已复位、未入队、旧凭证仍有效」

- 证据：`modules/image/service.py:451` commit → `service.py:455` `await abandon_submission(job_id)`（无 try）→ `service.py:469` 才 dispatch。对照 task 侧（`task/service.py:671-679`）：先 abandon，失败则 rollback + 502，任务保持 failed 可重试。
- 触发与后果：(a) 台账/下游异常 → 业务行已 `queued`、`abandon` 未执行、dispatch 未发生，接口抛 500；用户再点重试得到 409「仅失败的任务可以重试」，只能等巡检 90 秒后重投。(b) 若 IMAGE 模型走的是按记录 id 存键的台账（`core/ports/submission_ledger.py:24-31` 描述的百炼形态），下一轮 submit 的只读恢复会把**上一轮的任务号**捡回来（`recovery.py:227-276`），用户付了重试的钱却拿回上一轮那条失败任务，且日志里一切正常。
- 最小修复属主：`modules/image/service.py::retry`——把 abandon 提到 commit 前，失败回滚并返回 502；至少给 abandon 加 try + 明确错误文案。
- 验证：mock `abandon_submission` 抛错，断言响应 502、记录仍 `failed`、`external_id` 未清；再断言成功路径的调用顺序是 abandon → commit → dispatch。
- **状态（2026-11-29）**：已修复。`abandon_submission` 提前到 commit 前；失败 rollback + 502，记录保持 failed 可再次重试。回归用例已补。

### M2 「有任务号但续查不了」的记录没有终态出口：永久 running、永久占在途额度

- 证据：`maintenance.py:157-173` 对 `submit_mode != "async"`（含快照为 NULL 的迁移前老行）只 `logger.warning` 后什么都不做；能把它置 failed 的只有启动恢复（`recovery.py:322-333`，每次进程启动一次）。而 `service.py:198-205` 的额度判据是「queued + running 计数」，没有时间窗。
- 触发与后果：提交成功（写入 external_id / submit_mode）后进程在 `_settle` 前退出，若供应商是同步形态，重启恢复会判 failed；但只要进程不再重启（长跑部署常见），这条记录就以 `running` 永久存在：页面一直转圈，且每次新建/重试都少一个名额。上限默认 5（`core/config.py:277`），攒够 5 条这样的记录后该账号**完全无法再生图**，报错却是「你已有 5 条在排队或生成中」——指向完全错误的原因。
- 最小修复属主：`modules/image/maintenance.py`——对 `needs_human` 增加第二阈值（如 2× 提交预算）后调用 `store.mark_failed(SYNC_PROVIDER_ORPHAN_MESSAGE)`，保留 external_id 作凭证（判失败不等于丢凭证，retry 已有 confirm 闸门）。
- 验证：插入 `running` + `external_id` + `submit_mode="sync"` + `started_at=now-1h`，跑一轮巡检，断言状态变 failed、external_id 仍在、日志含任务号。
- **状态（2026-11-29）**：已修复。巡检对「有任务号但续查不了」的记录保留第一阈值交人工，超过 2× 阈值仍无人处理则置 failed 并保留 `external_id`；失败事件与业务行同事务。回归覆盖「第二阈值前不动 / 之后判死且留凭证」。

### M3 参考图快照脏一行就静默变成纯文生图：用户付费拿到一张与素材无关的图

- 证据：`models.py:177-198` `parse_references_json` 对非数组/缺 `assetId` 的元素整条丢弃且不抛；`pipeline.py:142-144` 只把「有 storageKey 的项」交给 `build_request`；而同一文件 `pipeline.py:403-405` 的注释明确要求「读失败就抛，静默退化成纯文生图会让用户拿到一张完全不相关的图，而记录里写着用过参考图」。
- 触发与后果：`reference_json` 被手改、迁移截断、或某个元素只有 assetId 没有 storageKey（早期写入/半截数据）→ `job.references` 为空 → 提交变成文生图。受理期的四道判据（`core/library_refs.py:72-110`）全部不再生效，记录页仍显示「用过参考图」（`ImageJobOut.reference_library_ids` 也会随之变空，反而更难发现），账单照付。
- 最小修复属主：`modules/image/pipeline.py::_to_record`——`reference_json` 非空但解析出 0 条时报错（走 `handle_submit` 的「请求无法构造」，不产生费用）；读路径（列表出参）可以继续宽容。
- 验证：`reference_json='{"broken"'` 的记录 `load()` 或 `build_request` 抛错，断言 `provider.submit` 未被调用、记录 failed 且错误文案含「参考图」。
- **状态（2026-11-29）**：已修复。`_to_record` 在快照声明了参考图但缺存储键时设置 `input_error`；`build_request` 见到即报错，runner 走「请求构造失败」分支，一个请求都不发。列表读路径仍宽容。回归覆盖全坏与部分坏两种快照。

### M4 巡检判陈旧用 `started_at` 且每轮无条件 `resume`：同一条 running 记录会被挂上多条并行轮询链

- 证据：`maintenance.py:108-110` 的 `_clock` 取 `started_at or created_at`；`maintenance.py:141-151` 用它对比 cutoff；`started_at` 只在 `mark_submitting` / `mark_submitted` 写（`pipeline.py:193-201, 244`），轮询推进不会更新它（`mark_progress` 只写 progress，`pipeline.py:291-305`）。`maintenance.py:216-221` 对每条命中记录直接 `runner.resume()`，而 `resume` 不去重（`runner.py:221-233`）。
- 触发与后果：一条异步作业只要活得比阈值久（阈值 = 最长 IMAGE 提交预算 × 1.5，`maintenance.py:100`），此后**每 5 分钟**都会被再续一条轮询链，原有链并未断。链数随存活时间线性增长（2 条、3 条…），每条都按供应商节奏打查询接口——这正是 `poll_interval_sec` 想防的上游限流；终态写入有条件更新保护，所以不会写坏状态，但会把「查询过于频繁」变成周期性故障。
- 口径分叉（同一份文件自己就不一致）：`pipeline.py:175-180` 的 `list_unfinished(stale_after_sec=...)` 用的是 `updated_at`，docstring 也写「只捞超过该秒数没有写入的记录」；而 `maintenance.py:113-151` 自己另写了一套 `started_at` 判据。框架恢复器用的正是 `updated_at` 那套。
- 最小修复属主：`modules/image/maintenance.py`——异步续查分支改用 `ImageJobStore.list_unfinished(stale_after_sec=...)`（或 `recover_kind`），并给 `resume` 一个在途标记（如 `updated_at` 触碰或队列幂等键）防重复。
- 验证：连续跑两轮巡检（记录 `started_at` 不变），断言只入队一条 poll；把 `updated_at` 刷新后再跑，断言不追加。
- **状态（2026-11-29）**：已修复。已受理记录的陈旧判据改用 `updated_at`（轮询推进即刷新），续接前先把 `updated_at` 推到当前，下一轮不会再叠第二条链。回归连续两轮断言只 resume 一次。

### M5 `count` 允许 16 张，产物模型只有单 URL：多出的张数照扣费、不落库、不计历史

- 证据：`schema.py:147-152` `count` 上界 16；`infra/ai/base.py:56-73` 的 `GenerationProgress` 只有一个 `output_url`；`pipeline.py:595` 落盘 key 是 `images/{record_id}{suffix}`（单文件）；`pipeline.py:508-534` 每次归档只发一条 `IngestRequest`；而 `usage_provider.py:86` 的用量却按 `count` 计。
- 触发与后果：模型声明 `count.max>1`（今天只有 echo 占位模型声明 4：`drivers/echo.py:57`）时，上游按 n 出图、按 n 计费，我们只搬回/入草稿一张；历史页 `count=4`、草稿箱 1 张、用量看板 4 张，三个数字互相矛盾且无人看得见。真实供应商目前都声明 `max=1`（`agnes.py:119`、`grsai.py:340, 364`），因此这是**潜伏缺口**：换一家支持批量出图的供应商即成立。
- 最小修复属主：`modules/image` + `infra/ai`——要么在受理期把 `count` 限成 1（与本链路的产物能力对齐），要么把 `GenerationProgress` 扩成多产物并让 `persist_output`/`archive_request` 按序号落 key。
- 验证：用 echo 模型提交 `count=2`，断言要么 400，要么产生两条草稿与两个对象 key；用量与产物条数一致。
- **状态（2026-11-29）**：已修复（选择「受理期限成 1 张」）。`GenerateImageIn.count` 上限改为 1；经 `params.count` 绕过 schema 时 `generate` 也会 400。多张请求在提交供应商前被拒，不产生费用。

### M6 `generate` 在 commit 之后 dispatch，失败即裸 500：任务照样会被巡检投出去，用户已被告知「失败」

- 证据：`modules/image/service.py:316-326` 建行并 commit → `service.py:349` 直接 `await get_runner().dispatch(...)`，无 try；对照同文件 `retry` 的 `_dispatch_after_reset`（`service.py:472-487`）已经知道「复位后投递失败不能只抛 500」。巡检会把 `attempts=0` 的 queued 记录重新投出去（`maintenance.py:176-199`）。
- 触发与后果：队列后端抖动 → 用户收到 500（没有任何 job id），但记录已经落库；一两分钟后巡检把它提交给供应商，**钱照花**。用户按 500 的直觉改一下提示词再提交（新 key）→ 两条都已计费，其中一条用户从未见过。前端 `useGenerationSubmit` 只在成功后换键（`studio/src/features/generation-form/useGenerationSubmit.ts:30-40`），所以「原样重试」还能被幂等接住，改参数就不行。
- 最小修复属主：`modules/image/service.py::generate`——dispatch 失败时返回 202 + 记录（文案说明「已受理，稍后自动投递」），或把记录按可重投形态落库后再抛结构化错误；不能裸 500。
- 验证：mock dispatch 抛错，断言响应带 job id（或明确 5xx 文案）、记录仍 queued、巡检投递后只产生一次 `provider.submit`。
- **状态（2026-11-29）**：已修复。记录落库后 dispatch 失败只记日志，接口仍返回 201 + 记录；记录保持 `queued` / `submit_attempts=0`，巡检可补投，不会被用户误当成失败而改参数重提。

### L1 用量明细里生图行的归属人恒为空，与视频行不一致

- 证据：`usage_provider.py:152-160` 明细 `owner_name=""`（聚合路径 `usage_provider.py:77-88` 是查过 `user_names` 的）；任务侧明细带 `author_name`（`modules/task/usage_provider.py:152-162`）。
- 后果：看板「用量明细」里视频行有名字、生图行空白，按人核对用量时无从下手。修复属主 `modules/image/usage_provider.py::read_usage_records`（补一次 `user_names`）。验证：断言明细里 owner_name 等于登录名。
- **状态（2026-11-29）**：已修复。明细路径补 `user_names`，`owner_name` 与总览同一口径；文档补记。

### L2 `detail_url=/image?job={id}` 没有任何消费方：从任务中心/看板点「查看」落回未过滤列表

- 证据：`feed_provider.py:139` 与 `usage_provider.py:159` 都产出该链接，前端 `task-preview/ImagePreviewModal.tsx:147-149` 直接 `Link to={detailUrl}`；而 `studio/src/pages/image/ImagePage.tsx` 不读任何 query 参数（全仓 `useSearchParams` 只出现在 `TaskCenterPage` / `UsagePage` / `LibraryWorkspace`）。
- 后果：用户点「查看原任务」后看到的是生图历史第一页，还得自己翻找；「按 id 定位一条记录」这件事在生图模块里没有任何接口（也没有 `GET /images/{id}`），只能靠列表。修复属主：image 路由/页面二选一——加 `GET /images/{job_id}`，或让页面消费 `job` 参数。验证：深链后首屏即高亮/过滤到该记录。
- **状态（2026-11-29）**：已修复。`GET /images` 新增 `?job=` 只返回该条；生图页读 `job` 参数并显示「查看全部」入口，深链不再落回未过滤列表。

### L3 任何 `model` id 都能从生图入口调起：`internal` / `placeholder` 模型的「不对外」只靠选择器过滤

- 证据：`service.py:250-263` 只做 `router.resolve()` + `capability is IMAGE` 校验，未过滤 `spec.internal/placeholder`；过滤逻辑只存在于 `infra/ai/router.py:224-250` 的 `public_models()`（`modules/model_driver/service.py:286` 用了它）。错误文案（`service.py:254-259`）只列公开模型，说明作者知道这层区别，但没有拒绝。
- 后果：生产环境里 echo 占位供应商仍会被扫入（`drivers/echo.py` 文件名不带下划线），用户猜中 `seedream-3` 就会得到一张 `https://example.com/mock/...` 的假图：状态 succeeded、图片裂开、无任何报错（落盘失败退回原链，`pipeline.py:536-553`）。修复属主：`service.py::generate` 对非公开模型直接 400（测试环境可显式放行）。
- 验证：以 `seedream-3` 提交，断言 400 且未落库；公开模型仍 201。
- **状态（2026-11-29）**：已修复。`generate` 在能力校验后拒绝 `internal`/`placeholder` 模型；`seedream-3` 提交返回 400，公开模型不受影响。替换链与离线联调仍可经 `resolve()` 按 id 取到实现。

### L4 巡检查询用不上索引：`status IN (...) ORDER BY coalesce(started_at, created_at)`

- 证据：`maintenance.py:128-151` 的 where/order 形如 `status in (...) and coalesce(started_at, created_at) < ?`；`models.py:58-60` 只声明了 `status` 单列索引，`started_at`/`created_at` 无联合索引。
- 后果：生图是高频表（每条生成历史一行），每 300 秒两次全表/大范围扫描 + 排序，随历史增长线性变差；`BATCH` 限的是返回条数，不减少扫描量。修复属主：image 迁移加 `(status, created_at)`（或落一列 `stale_clock`）并让 SQL 用可索引表达式。验证：`EXPLAIN` 出现索引范围扫描。
- **状态（2026-11-29）**：已修复（部分）。巡检的两条扫描各加一条联合索引：`(status, created_at)` 服务排队未提交分支（此时 `coalesce` 等于 `created_at`），`(status, updated_at)` 服务已受理分支的过滤与排序；`coalesce(started_at, created_at)` 本身仍是表达式，`started_at` 非空的行仍需回表过滤，但没有它时「取最近 BATCH 条」要先排序全表。跨库表达式索引（PG `coalesce` / sqlite 表达式）留作后续；当前行数量级下收益足够。

### L5 幂等重放把「已失败的旧记录」当成成功返回

- 证据：`service.py:243-246` 命中同键同指纹即 `return existing`，不看状态；路由层对这条路径与新建同样返回 201 +「已提交」（`router.py:41-58`）。
- 后果：受理成功但响应在网络中丢失 → 前端保留同一 intent 键（`useGenerationSubmit.ts:30-40` 只在成功后换键）→ 该任务随后失败 → 用户再点提交，拿到的是那条 failed 记录和一句「已提交」，既没有新图也不会再提交供应商。修复属主：`service.py::generate` 对 `existing.status` 为终态时返回 409（或 200 + 明确的 `replayedFailed` 标记），让前端换新 intent。验证：failed 记录 + 同键请求，断言 409。
- **状态（2026-11-29）**：已修复。`_idempotent_job` 命中 `failed` 时抛 409「上一次生图已失败，请换用新的幂等键」；`succeeded` 仍按幂等语义返回原记录。回归用例把记录置 failed 后用同键重放，断言 409 且提示含「已失败」。

## 4. 健壮性检查表

- 输入校验：`size`/`count`/额外参数走模型 `param_schema`（`core/param_schema.py:160-190`，未声明键 400），正确；但 schema 为空时原样透传（`param_schema.py:171-175`），此时 `size/count` 无模型上限校验（M5 的入口）。`model` 未做可见性过滤（L3）。
- 所有权与权限：参考图/文本走 `readable_ids` / `read_text_many`（`core/library_refs.py:72-110`、`core/library_text.py:164-183`）；列表按 `image:read:all` 开范围并分页（`service.py:155-159`）；重试与删除用「本人或专用权限码」（`service.py:409-410, 371-375`）。`permissions.py:66` 的 `pages=` 缩进错位（纯格式）。
- 终态保护：`mark_*` 全部是 `UPDATE ... WHERE status NOT IN (终态)`（`db/guarded_update.py:32-36`；`pipeline.py:193-340`），方向正确；`mark_submitted` 用 `case` 在同一 SQL 里做进度取大（`pipeline.py:245-252`）。
- 提交幂等：唯一索引 `(owner_id, idempotency_key)`（`models.py:101-106`）+ 指纹含全部 payload（`core/idempotency.py:31-44`）+ 撞索引后回读判重放/409（`service.py:317-326`），三重防线成立；缺口只在「重放终态记录」（L5）。
- 事务边界：`generate` 是 commit → audit → dispatch，副作用无补偿（M6）；`retry` 是 commit → abandon → audit → dispatch，顺序反了（M1）。`delete_jobs` 单事务（`service.py:376-378`），但语义副作用（取消/留证）缺失（H2）。
- 并发/竞态：额度检查是「count 后 insert」，并发请求可以各进一条超出上限（`service.py:198-210` 与 `316`）——队列幂等键会拦住重复**提交**，但拦不住额度被穿透；属软配额，L 级残留。删除与在途提交的竞态由 runner 的「终态丢弃 + 尽力 cancel」兜住一半（`runner.py:459-479`），删除方仍需先取消（H2）。
- 超时/预算：提交预算取驱动声明（`maintenance.py:73-100`，正确范式，01-generation H2 点名表扬）；落盘有独立预算与三次重试（`runner.py:899-951`）；缺 `DeadlineExtendable`（01-generation M4 已记，本模块未新增）。
- 归档/封面：`archive_request` 的 `source_key` 带 external_id，重试会生成新草稿而不是被幂等吞掉（`pipeline.py:511-516`）；`persist_output` 的 key 不含 external_id（`pipeline.py:595`），见 §7 开放问题。落盘安全链完整：协议/host/逐跳重定向/大小/content-type/魔数（`pipeline.py:347-388, 560-602`）。
- 参考图：受理期张数按 `max_references`、MIME 白名单、体积上限（`service.py:91-117`）；提交期再按 6MB 复检并转 Data URI（`pipeline.py:391-426`）；坏快照的降级是反例（M3）。
- 日志/观测：关键判定都有 warning（`maintenance.py:164-173, 183-197`）；但重复 `resume` 每轮都打一行（`maintenance.py:210-215`）且无指标，「同一条记录被续了几条链」只能数日志。

## 5. 测试缺口

- H1 反转后的用例不存在，现存 `test_image_retry.py:476-496` 断言的是不安全行为（attempts=1 免确认可重试）。缺「attempts>0 + 无 confirm → 409」「确认后审计含 previousSubmitAttempts」。
- H2：`test_image_delete.py` 全是静态行（含 `status` 默认 queued），没有在途删除、没有 cancel/审计/abandon 断言。
- M1：无 abandon 顺序与失败路径用例（task 侧有 `test_task_api.py` 对应项，image 侧为空）。
- M2：`test_image_retry.py:423-466` 明确断言同步孤儿「不动」，但没有「第二条阈值后应置 failed」的用例，也没有额度被卡死的回归。
- M4：`test_image_retry.py:214-255` 只断言 SQL 下推与分支日志，没有「连续两轮不重复 resume」的用例。
- M5：没有任何 `count>1` 的落盘/归档/用量一致性用例；`test_image_params.py:65` 只测「超过模型上限 400」。
- M6：只测了 retry 的 dispatch 失败（`test_image_retry.py:472-496`），`generate` 的同类路径零覆盖。
- L2：深链没有任何契约测试（后端产出 `detail_url`，前端无消费点）。

## 6. 与架构报告的对应

- **P0-3（任务 H2「submit_unknown 重试要确认」）在 image 未实施**：FIX_PLAN §8 记为 done，但只改了 `task/service.py`；image 的 `service.py:419` 仍是单判据 → 本报告 H1。
- **P0-4（任务 H3「删除 running 先取消」）在 image 未实施**：`task/service.py:769-801` 有完整三步，`image/service.py:376-378` 一行 `delete` → H2。
- **§8.2 任务 M1（abandon 提前到 commit 前）在 image 未实施**，且 image 连异常处理都没有 → M1。
- 01-generation **M4（image 无 `DeadlineExtendable`）证实且仍成立**：`ImageJobStore`（`pipeline.py:118-340`）没有该能力，`runner.py:747-751` 的排队顺延对生图是死代码。本报告不重复定级，仅确认尚未修复；一旦图片供应商开始回 `queued=True`，超时误判会连带 H1（用户重试 → 双份账单）。
- 01-generation **H2（在途提交被判死）在 image 侧的处置是「部分正确」**：巡检阈值按驱动预算 ×1.5 推导（`maintenance.py:73-100`），确实避免了误杀在途提交；但 image 的巡检没有复用 `recover_kind` 的 `_submit_window_open`（`recovery.py:116-129`），启动恢复与周期巡检两套判据并存（M4 同源）。另外 image 巡检直接 `dispatch` 让 runner 判死，事件走的是 runner 的「commit 后 publish」而非 outbox——B1 收口时需要把这条路径一并纳入。
- **B1/B2/B3/B4/F1-F4 与 image 无重叠**；image 自身不写终态事件，终态语义全部委托 generation，本次不改判。

## 7. 未验证与开放问题

- 台账实现（`kit/submission_guard.py`）是否对 IMAGE 模型生效：决定 M1(b) 的爆炸半径。本报告只按 `core/ports/submission_ledger.py:24-31` 的语义推断（百炼按业务记录 id 存键），**未读实现**，属推测。
- `persist_output` 的 key `images/{record_id}` 不含 external_id（`pipeline.py:595`）：若出现「同一记录两次成功落盘」（并发双提交 + 两条链都出图），后写会覆盖前一张字节，而已入库草稿按 storageKey 零拷贝引用同一个 key，草稿内容会被悄悄替换。当前状态机（成功即终态、重试只允许 failed）挡在前面，未构造出可达路径，故**不单独定级**，作为开放问题记录；修复方向是 key 带 external_id 或序号。
- 真实供应商是否会支持 `count>1`：今天只有 echo（`placeholder=True`）声明 4，故 M5 按潜伏缺口定级；若产品明确只做单图，最小修复就是受理期限 1。
- 生产是否多实例/滚动重启：M2 的「永久 running」在频繁重启的部署里会被启动恢复消化，权重下降；M4 的重复 `resume` 在多实例下会按实例数倍增。
- `image_jobs` 的实际行数量级未知，L4 的扫描成本未量化（只从索引定义判断「用不上索引」）。
- `delete` 的语义边界：用户在 2026-11-15 接受的是「删除即放弃重试」，H2 的修复是否需要产品再确认「在途记录也允许删（先取消）」还是「直接拒绝删除在途」，属产品决策，本报告只指出当前行为会留下计费黑洞。
- 幂等键的保留策略：`(owner_id, idempotency_key)` 永久唯一，删除记录后键可复用，但**没有墓碑**（FIX_PLAN §8.1 P0-4 也提到「幂等键同键重放的墓碑仍未实现」）；删后客户端重放旧键会新建任务并再计费一次，是否可接受未定。