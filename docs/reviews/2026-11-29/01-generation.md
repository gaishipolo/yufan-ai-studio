# 生成编排深审（api/src/generation）

## 1. 范围与边界

- 审查单元：`api/src/generation` 全部 8 个文件（`__init__.py` / `events.py` / `pipeline.py` / `recovery.py` / `runner.py` / `spec.py` / `store.py` / `worker.py`，共 2418 行）。
- 生成面向的邻近实现：`db/outbox.py`、`db/jobs.py`、`db/guarded_update.py`、`core/events.py`、`infra/queue/{base,memory,db}.py`、`infra/delivery.py`、`infra/driver_config.py`、`workers.py`。
- 只读核对用到的模块侧实现（不改动）：`modules/task/pipeline.py`、`modules/image/pipeline.py`、`modules/task/maintenance.py`、`modules/image/maintenance.py`、`modules/model_driver/drivers/{agnes,libtv}.py`。
- 测试阅读：`tests/test_generation.py`(1619)、`test_generation_deadline.py`(313)、`test_generation_ingest.py`(276)、`test_generation_recovery.py`(326)、`test_generation_state_machine.py`(242)、`test_outbox.py`(247)。测试只作覆盖度参照，不当正确性证明。
- 未覆盖：模板替换链 `ReplacementPipeline` 自带 startup 恢复；提交台账 `modules/model_driver/kit/submission_guard.py` 的写入时序只按接口语义推断（见 §7）。

## 2. 结论摘要

- 状态机主干扎实：提交幂等（`external_id` 短路 + `submit_unknown` 三态）与终态条件更新（`db/guarded_update.py:20-37` 一条 SQL 谓词）成立，重复计费的主防线没有漏。
- 但「终态之后」没有收口：runner 有 10 处终态写入，全部是「commit 后 `publish`」；只有 recovery 一处走 outbox（`recovery.py:127-135`）。一次崩溃/连接中断 = 事件永久消失，且终态记录不再被任何扫描重放（H1）。
- 更急的一处：恢复器与巡检无法区分「进程崩了」与「提交还在飞」，`submit_attempts>0 且无 external_id` 一律判死。libtv 提交预算 1650 秒 > 任务巡检阈值 900 秒，长提交会被自己人杀掉并诱导用户二次付费（H2）。
- 成功收尾（归档/封面/成功事件）在 commit 之后执行，且没有耐久工作项；`_archive` 注释宣称的「等库上线后由重试补齐」在代码里不存在（H3）。
- B1 成立，而且比报告写的更大：不是 9 条路径而是 11 条；收口时若不同时解决 H2 的「在途提交」判据，outbox 只能补事件、补不回被误杀的那笔钱。

## 3. 发现

### H1 终态事件在事务外发布：一次崩溃即永久丢事件，恢复路径却用 outbox

- 证据：`runner.py:842-863`（`mark_succeeded` commit → `_finish_success` 里才 `_emit`）、`runner.py:1088-1106`；同类「commit 后 publish」还有 `runner.py:586-594`、`624-632`、`672-680`、`734-750`、`813-821`、`1184-1194`、`1288-1297`、`1316-1327`；对照 `recovery.py:127-135` 用 `db.outbox.record()` 同事务写。事件总线语义见 `core/events.py:5-15`，outbox 语义见 `db/outbox.py:5-17`。
- 触发与后果：在 commit 与 `publish` 之间进程被 kill / 连接中断 / `_emit` 前抛错。业务行已是终态，`recovery.py:247` 与各 store 的 `list_unfinished`（`modules/task/pipeline.py:210-213`、`image/pipeline.py:161-175`）都只捞 queued/running，**没有任何重放**：订阅方永远收不到 `generation.succeeded/failed`。今天仓库内没有订阅方（全仓 grep 无 subscriber），所以爆炸半径是「框架承诺」级别；一旦按 `core/events.py` 的示例接入计费/通知即成立。
- 最小修复属主：`generation.runner`——终态写入与 `db.outbox.record(session, EVT_..., ...)` 合并到同一次 commit，投递交给 `dispatch_pending()`（已在 `db/outbox.py:195-277` 实现）。这是 B1 的核心内容。
- 验证：故障注入——在 `runner.py:842` 之后抛 `SystemExit`，断言 outbox 存在 pending 行且 `dispatch_pending` 后订阅方恰好收到一次；并断言 runner 与 recovery 写出的 payload 字段完全一致。
- **状态（2026-11-29）**：已修复（此前批次）。终态写入与 `db.outbox.record` 同事务，`generation.finalize` 由 outbox 消费者重放；恢复路径同口径。

### H2 在途提交被恢复器/巡检判成「提交结果未知」：钱照花、任务判死、用户重试再付一次

- 证据：`recovery.py:271-276`（`submit_unknown` → `_fail_record`）、`recovery.py:322-323`（启动恢复 `limit=None` 扫全部）；提交窗口内没有任何库写入：`runner.py:295-301`（`mark_submitting` 提交后才发请求），`modules/task/pipeline.py:225-232` 只写 `started_at`；巡检判据是 `updated_at < cutoff` 且阈值固定 900 秒（`modules/task/pipeline.py:216`、`core/config.py:289-291`），**不查驱动提交预算**；而 libtv 声明 `submit_timeout_sec = 1650.0`（`models/model_driver/drivers/libtv.py:293`），`dispatch()` 会把 job 硬超时算成预算+30（`runner.py:194-217`）；取消是假的：`libtv.py:563-564`、`agnes_video.py:420-425` 直接抛，`runner.py:475-476` 用 `suppress` 吞掉。
- 触发与后果：(a) 视频任务路由到 libtv，上传+提交超过 900 秒——`task.reconcile` 每 300 秒一轮把它判失败；(b) 多实例/滚动重启时 startup 恢复对**另一实例正在提交**的记录立刻判死。后果链条：记录 failed → 提交返回后 `mark_submitted` 拒绝（`runner.py:457-477`）→ 审计留痕但上游继续跑并计费 → 用户看到「提交结果未知，请核对后手动重试」→ 重试 = 第二次提交 = 双份账单。`modules/task/maintenance.py:20-27` 声称「误判最坏多一条 poll job，三态守卫会拦住重提」，对这条路径不成立。
- 最小修复属主：`generation.recovery`——`submit_unknown` 判死前加年龄判据：`now - timeout_started_at <= 驱动 submit 预算 + 余量` 时跳过（记录已有的 `GenerationRecord.timeout_started_at` 就是 `started_at`，无需新列），并把 `task_reconcile_stale_sec` 的校验改成「≥ 已登记 VIDEO 提交预算」（image 侧的 `modules/image/maintenance.py:73-99` 已有正确范式）。
- 验证：单测 record(`submit_attempts=1`,`timeout_started_at=now`) → `recover_kind` 不动它；`=now-2000s` → 判死并写 outbox；再加一条配置守卫测试（900 vs 1650）。
- **状态（2026-11-29）**：已修复（此前批次）。恢复器按 `timeout_started_at` + 驱动提交预算跳过在途提交；巡检阈值不得低于已登记预算，目录解析失败时回退驱动配置。

### H3 成功收尾没有耐久工作项：任务页「已完成」，草稿箱却永远缺这一条

- 证据：`runner.py:828-863`（`mark_succeeded` 已 commit，归档/封面留到之后的 `_finish_success`）、`runner.py:1088-1106`；`runner.py:1000-1003` 宣称「等库上线后由重试补齐」；但终态记录不再被扫（`recovery.py:247`、`modules/task/pipeline.py:210-213`），全仓也没有第二处调用 `ingest_generated`；硬超时预算零余量：`_poll_job_timeout = 48 + 300 + 120`（`runner.py:1245-1257`）恰好等于三段之和（`runner.py:90-94`）。
- 触发与后果：`mark_succeeded` 提交后，进程在 `_archive`（含 ffmpeg 抽帧、入库）或 `_emit` 期间被 kill，或 `workers.py:243-252` 的 `wait_for(job.timeout_sec)` 到点取消 handler（大视频 + 慢盘 + 入库超 120 秒余量）。结果是「已完成 + 草稿箱空 + 封面缺 + 订阅方没收到」四件事同时成立且没有补偿：用户拿得到任务页，却拿不到资产；`test_generation.py:916-930` 自己也写明「没有任何重试路径」。
- 最小修复属主：`generation.runner` 与归档消费方——把「归档/封面」变成可在终态后重放的工作项（同事务写 outbox 或一条专用 job，按 `record_id` 幂等），而不是 handler 内的内联调用。
- 验证：在 `runner.py:842` 与 `1088` 之间注入进程退出，重启后断言恰好产生一条草稿（`source_key` 幂等）；再压测 `_archive` 耗时逼近 120 秒时的取消行为。
- **状态（2026-11-29）**：已修复（此前批次）。成功收尾写 `generation.finalize` 持久工作项，归档/封面可重放（`runner.finalize`）。

### M1 轮询的永久性上游错误被当瞬时故障，烧满 30 分钟预算并覆盖真实原因

- 证据：`runner.py:696-704` 对 `provider.poll` 的**所有**异常一律 `_backoff` 重试；只有 `ModelUnavailable` 有专门分支（`643-681`）。对比提交路径的 `_retryable`（`runner.py:1329-1340`）明确区分永久错误。
- 触发与后果：供应商回 4xx（任务号失效、账号权限变更、参数已不被接受）抛 `BadRequest`。轮询一直退避到 `generation_timeout_sec=1800`（`core/config.py:447`），用户等满 30 分钟收到「生成超时，请重试」，真正原因只在日志里；重试大概率再次失败。
- 最小修复属主：`generation.runner`——poll 异常复用 `AppError.retryable` 分类，不可重试者直接走终态收口并写 `str(exc)`。
- 验证：`_SlowChainProvider` 式桩（`test_generation.py:1532`）让 `poll` 抛 `BadRequest`，断言一跳内终态失败且事件 error 含原始文案。
- **状态（2026-11-29）**：已修复。`provider.poll` 抛 `AppError` 且 `retryable=False` 时一跳内 `_settle_failed`，error 写原始文案；可重试错误仍退避。回归用 `BadRequest("供应商任务号已失效")` 断言终态与文案。

### M2 把「轮询调度失败」写成「生成失败」，诱导用户对仍在跑的任务重试

- 证据：`runner.py:1259-1279`（入队连续两次失败）→ `_fail_orphan` `1280-1299`：不区分记录是否已有 `external_id`，直接 `mark_failed("轮询调度失败，请重试")`。
- 触发与后果：队列/DB 抖动导致两次 `enqueue` 失败。上游任务仍在跑（可能有已付费的 external id），记录被判失败；用户按文案「请重试」→ 重新提交 → 第二份账单，而正确的处置是保留 running 等巡检（`recover_kind` 已有分支）。
- 最小修复属主：`generation.runner`——`_fail_orphan` 仅在无 `external_id` 时判失败；有则只记日志与指标，交由恢复/巡检续接。
- 验证：桩队列第二次 `enqueue` 抛错 + 记录带 `external_id`，断言状态仍 running 且留下了可检索日志。
- **状态（2026-11-29）**：已修复。`_fail_orphan` 遇到 `record.submitted` 只记 error 日志并保留 running，交由巡检按 `updated_at` 续接；无任务号的仍判失败。回归断言 `mark_failed` 未被调用。

### M3 资产指针写回失败被静默吞掉：派生链路会出现两份资产且无线索

- 证据：`runner.py:1027-1033`：`with contextlib.suppress(Exception): if await attach_asset(...): await session.commit()`——commit 失败无日志、无指标；症状说明见 `generation/pipeline.py:59-70`。
- 触发与后果：入库成功（草稿已 commit）但写回 `asset_id` 的那次 commit 失败/异常。业务行缺指针，去字幕等派生任务下次派生时无法原地替换 → 资产库躺两份，日志里一句都没有。这也违反「commit 后副作用需补偿」。
- 最小修复属主：`generation.runner`——至少 `logger.exception` + 计数；更好是把 ingest 与 attach 收成一次提交或一个补偿工作项。
- 验证：monkeypatch `attach_asset` 抛错，断言 ERROR 日志出现且生成仍成功。
- **状态（2026-11-29）**：已修复。`attach_asset` 失败改为 `logger.exception` + rollback，不再静默吞掉；生成结果仍保持成功。

### M4 image 链路没有 DeadlineExtendable：排队顺延对它是死代码，且降级无任何痕迹

- 证据：`runner.py:755-761` 用 `isinstance(store, DeadlineExtendable)` 决定是否顺延；全仓实现只有 `modules/task/pipeline.py:341` 与 `modules/model_driver/store.py:159`，`modules/image/pipeline.py` 的 `ImageJobStore` 没有；`tests/test_generation_deadline.py:71-76` 把「没有能力就不调用」固化成预期行为。
- 触发与后果：上游回 `queued=True` 时排队照算墙钟，1800 秒到点判「生成超时」。今天只有 libtv 置 `queued`（`libtv.py:446`、`libtv.py:517`），它属于 video/model_driver（两者都实现了顺延），因此当前是**潜伏**缺口；一旦某图片供应商开始回排队，行为会静默退化为误判超时，用户重试 → 双份排队/双份计费，而日志里只有「生成超时」。
- 最小修复属主：`generation.pipeline` + `modules/image`——把「排队是否顺延」做成显式声明并进 CI 矩阵（与 `recovery_kinds` 同一套守卫），或让 image store 实现该能力。
- 验证：新增矩阵测试：每个注册 kind 的 store 必须对 `queued=True` 给出明确处置（顺延 / 声明不支持并 warn）。
- **状态（2026-11-29）**：已修复。`ImageJobStore` 实现 `extend_deadline`（与 task / model_driver 同口径）；结构性回归断言其满足 `DeadlineExtendable`。

### M5 框架恢复的异常不隔离：一个 kind 出错会让整个进程起不来

- 证据：`recovery.py:318-323`（`for kind in kinds: result[kind] = await recover_kind(...)` 无 try）；`recover_kind` 在流水线缺 `list_unfinished` 时抛 `RuntimeError`（`230-234`）、kind 未注册时 `get_pipeline` 抛 `RegistryError`；调用点在 lifespan 里直接 await（`app.py:199-202`）。对照同文件对模块自带 startup 的隔离（`recovery.py:364-377`）与注释「恢复是尽力而为…不该让整个进程起不来」（`370-373`）。
- 触发与后果：某模块声明了 `recovery_kinds` 但 pipeline 未注册（可选驱动 import 失败、灰度关模块），或 `list_unfinished` 遇到 DB 抖动。启动直接失败；即便启动成功，前面模块已做的恢复也不会被记入结果。
- 最小修复属主：`generation.recovery`——按 kind `try/except` + 计数 + 日志；`RuntimeError` 只在非 prod 抛。
- 验证：桩 spec 声明一个未注册 kind，断言 `run_startup_recovery` 不抛且其余 kind 仍被执行。
- **状态（2026-11-29）**：已修复。`recover_declared` 按 kind try/except + `logger.exception`，未注册/DB 抖动只跳过该 kind；回归用「未注册 kind + 正常空恢复 kind」断言后者仍执行。

### M6 同步结算与轮询收尾是两套写法：`persist_required` 在同步路径被丢弃

- 证据：`runner.py:1156-1181`（`_settle`）对比 `runner.py:793-863` / `1069-1106`：`_settle` 调 `_persist` 时**没传** `persist_required`（`1159`），也没有 `artifact_urls` 兜底与 `_finish_success` 复用；`_persist` 的契约是「`persist_required` 必须重试并在耗尽后判失败」（`910-916`）。
- 触发与后果：同步供应商返回 `persist_required=True` 的临时 CDN 地址时，`durable` 被算成 True（`runner.py:925`）→ 只试一次 → 失败即把会过期的临时直链写进库并标「已完成」，几小时后裂图/404。今天唯一置该标志的是 libtv（异步，走轮询路径），因此是潜伏的不一致；`_settle` 自己的 docstring 也要求「两条路径必须一致」。
- 最小修复属主：`generation.runner`——`_settle` 传 `persist_required=result.persist_required` 并复用 `_finish_success`。
- 验证：同步桩返回 `persist_required=True` + 落盘抛错，断言终态为 failed 而非 succeeded。
- **状态（2026-11-29）**：已修复。`_settle` 传 `persist_required` 并捕获 `OutputNotPersisted` 走 `_settle_failed`，与轮询路径同口径；回归用临时直链 + 落盘抛错断言终态 failed。顺带修正 `test_generation_ingest`：终态归档走 outbox，测试需投递一轮。

### L1 失败文案把内部记录 id 称作「上游任务号」，用户拿着它核对必然找不到

- 证据：`runner.py:964-970`（`OutputNotPersisted` 文案里的 `{record_id}` 是本地记录 id）；同路径的 error 日志也只打 `record_id`（`806-812`），不打 `external_id`。
- 触发与后果：成片搬运失败时，用户/值班按提示去供应商控制台查「任务号」，查到的是我们的 UUID。
- 最小修复属主：`generation.runner`——文案与日志改用 `record.external_id`（为空时说明「未取得任务号」）。
- 验证：断言异常文案包含 external id 而不含 record id。
- **状态（2026-11-29）**：已修复。`_persist` 接收 `external_id`，文案写上游任务号（缺失时明确说明）；两处调用都传 `record.external_id`。

### L2 恢复途中「记录已终态」被静默跳过，统计与日志对不上

- 证据：`recovery.py:259-262`：`_mark_running` 返回 False 时既不计数也不打日志；而 `_fail_record` 的同类分支有 info（`124-126`）。
- 触发与后果：运维看 `恢复 kind=...：{resume_poll: 0}` 无法区分「没有记录」与「全部被别人处理」。
- 最小修复属主：`generation.recovery`——补一条 info + `skipped` 计数。
- 验证：并发两次 `recover_kind`，断言第二次有 `skipped` 计数。
- **状态（2026-11-29）**：已修复。`_mark_running` 落败计入 `skipped` 并记 info；回归覆盖。

### L3 资金链路零指标，且每跳轮询打三条 info

- 证据：`generation` 全部文件未 import `METRICS`（`workers.py:55-90` 与 `infra/queue/db.py:113-117` 都有，对比明显）；日志点 `runner.py:686-694`、`708-716`、`878-886`。
- 触发与后果：单任务最多 ~900 跳 × 3 行 ≈ 2700 行日志；而「提交失败率 / 结果未知数 / 终态分布」只能靠日志统计，无法告警。
- 最小修复属主：`generation.runner`——加 `generation_settled_total{kind,status,reason}` 等计数器，轮询诊断日志降到 debug 或按 10 跳采样。
- 验证：`/metrics` 出现新序列；压测日志行数下降。
- **状态（2026-11-29）**：已修复。新增 `generation_settled_total{kind,outcome}`；每跳的「发起/结果/写库/排下一跳」诊断日志降为 debug。

### L4 时间字段缺失时永不超时，完全依赖 store 自觉

- 证据：`runner.py:1206-1216`：`timeout_started_at` 与 `created_at` 都为空则 `_timed_out` 恒 False，只剩 `max_polls` 兜底。
- 触发与后果：新 store 忘记映射时间字段时，任务会一直轮询到次数上限（默认 900×2 秒）才失败，且日志里没有任何「预算缺失」的提示。
- 最小修复属主：`generation.spec` / `runner`——`GenerationRecord` 缺时间时记一次 warning 并回退到 `max_polls` 口径。
- 验证：桩 record 两字段为 None，断言出现 warning 且仍在 max_polls 处失败。
- **状态（2026-11-29）**：已修复。两字段都为空时记一次 warning（按 id 去重，上限 512），仍按 max_polls 口径失败；新增回归断言只告警一次。

### L5 恢复期 dispatch 失败只留日志：没有巡检的 kind 会永久停在 queued

- 证据：`recovery.py:277-284`（`except` 只 `logger.exception`）；巡检目前只有 video（`modules/task/maintenance.py:47-58`）与 image（`modules/image/maintenance.py:113-114`）。
- 触发与后果：新增 kind 若只依赖启动恢复，一次入队失败即静默停留到下次重启。
- 最小修复属主：`generation.recovery`——把失败的 id 落进 outbox/重试表，或给所有 kind 提供统一巡检入口。
- 验证：桩 `dispatch` 抛错，断言存在可被下一轮拾取的补偿记录。
- **状态（2026-11-29）**：已修复。恢复期 `dispatch` 失败写 `generation.redispatch` outbox 事件（同事务落库），周期投递器调用 `runner.dispatch` 重投；subscriber 失败继续按 outbox 退避。回归用例断言 `resubmit_deferred=1` 且 outbox 有对应 payload。

## 4. 健壮性检查表

- 输入校验：job payload 只校验 kind/record_id 非空（`runner.py:1449-1455`）；`record.kind` 与 job kind 不一致时不报错，会去错的 store 里查记录并静默 ack。可接受但不显式。
- 错误处理：提交路径分类完整（送达三态 + `_retryable`）；轮询路径缺分类（M1）；收尾路径「吞异常但不留全痕」（M3）。
- 事务边界：单方法多次 commit（`handle_poll` 最多 5 次：progress / extend / succeeded / attach_asset / attach_cover），每次失败都靠「下一跳看到终态就退出」，因此中间态可见但不再回滚；`mark_*` 全部带终态谓词，方向正确。
- 异步阻塞：generation 自身没有阻塞调用；`_emit`/`artifact_urls` 为 async；落盘的线程化由模块负责（`artifact_urls` 失败不抛，`infra/artifacts.py:42-78`）。
- 并发/竞态：提交幂等键 + `submit_unknown` 守卫是好设计；但读快照后再动作的窗口在两处未闭合——恢复对在途提交（H2）、`_fail_orphan` 对在跑任务（M2）。
- 超时/重试：`_poll_job_timeout` 与三段预算**恰好相等**，零余量（H3）；`_persist` 自带预算并把重试 sleeps 算在内（`runner.py:931-950`），正确。
- 幂等：事件走 outbox 时至少一次（`db/outbox.py:27-32`），订阅方幂等键尚未定义（§7）；`source_key` 让归档可重放，但当前无重放入口。
- 资源清理：会话由 `async with factory()` 管理；`_settle` 额外开一个会话读终态（`runner.py:1146-1147`），池 10+20（`core/config.py:102-103`）下并发安全。
- 权限：`account_is_active` 三态判定只在未提交分支生效（`runner.py:270-290`），已提交任务不受停用影响——与注释一致。
- 日志/观测：诊断日志密度过高、指标为零（L3）；关键 id（external_id）在失败日志里缺位（L1）。

## 5. 测试缺口

- 终态事件耐久性：只有 recovery 有 outbox 断言（`test_generation_recovery.py:167-186`），runner 的成功/失败/超时/模型下线/落盘失败五条终态路径都没有「崩溃后事件仍在」的用例（H1）。
- 在途提交：没有任何用例覆盖「`submit_attempts=1` 且 `started_at` 很新时恢复器不该判死」（H2）；也没有 `task_reconcile_stale_sec` 与驱动提交预算的配置守卫。
- 收尾补偿：`test_generation_ingest.py:242-276` 只证明「归档失败不改状态」，没有证明「之后会被补上」；`test_generation.py:916` 只把收尾移出轮询预算，未覆盖 `workers.py:243-252` 的 handler 硬超时取消。
- 轮询错误分类：`test_generation.py:1219` 只覆盖 `ModelUnavailable`，没有 `BadRequest`/4xx 的 poll 用例（M1）。
- `_fail_orphan`（M2）、`attach_asset` 写回失败（M3）、`_settle` 的 `persist_required`（M6）均零覆盖。
- 并发恢复：没有「两个 `recover_kind` 同时跑同一批记录」的用例（L2 只能靠这种用例暴露）。
- 部署形态：`test_generation_deadline.py:71` 把「store 没有顺延能力」固化为预期，但没有守卫「新 kind 必须明确声明排队处置」（M4）。

## 6. 与架构报告的对应

- B1「终态 settle module」：**证实**，且规模被低估。runner 实有 10 处终态写入（`586`/`624`/`672`/`734`/`813`/`1184`/`1288`/`1316` 八处 `mark_failed`，`828`/`1161` 两处 `mark_succeeded`），加 `recovery.py:124` 共 11 条路径；报告记 9 条。真正的问题不只是重复，而是**语义分叉**：recovery 走 outbox、runner 走进程内 publish；成功路径还多出「归档/封面」这一层 commit 后副作用。
- 建议把 B1 拆成三件事，否则只收口「写终态 + 发事件」会漏掉另两处：B1a 终态条件写 + 同事务 outbox（修 H1/M1/M2/M6）；B1b 提交在途判据（修 H2，属主 `recovery` 与 `runner.dispatch` 预算）；B1c 收尾副作用工作项（修 H3/M3）。
- B2/B3/B4、F1-F4：与本模块无重叠（模板包、template_spec、llm 配置、前端），不改判。
- 报告未列但本次新增的方向：`GenerationStore` 可选能力（`DeadlineExtendable`/`ResettableForResubmit`）缺 CI 矩阵守卫（M4），性质与已解决过的「可选能力别用 getattr 探测」同族，但「探测不到」现在等于静默降级。

## 7. 未验证与开放问题

- 生产部署是否多实例、滚动重启频率如何：H2 的 startup 分支权重取决于此；`infra/driver_config.py:239-247` 已承认「另一个实例的启动恢复会把 running 判死」这一类问题存在。
- 大视频入库（ffmpeg 抽帧 + 对象存储）P95 是否逼近 120 秒余量：无实测数据，H3 的取消触发概率未量化。
- 提交台账 `submission_guard` 是否在请求发出**前**写 intent 行：若有，`_recover_external_id` 可能把在途轮次误认成可回填；本次只读接口语义，未读实现。
- B1 落地后 `generation.succeeded` 走 outbox 至少一次，订阅方幂等键（建议 `record_id + 终态 + 版本`）尚未定义；这决定「重复归档/重复计费」是否会被引入。
- 未验证「供应商真的会用 `queued=True` 覆盖图片链路」：当前只有 libtv 置位，M4 按潜伏缺口定级。
- `_poll_job_timeout` 中 48/300/120 三个常量的取值依据只来自注释，没有与供应商实测延迟的对照数据。