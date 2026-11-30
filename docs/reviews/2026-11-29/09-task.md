# 任务链路深审（api/src/modules/task）

## 1. 范围与边界

- 审查单元：`api/src/modules/task` 全部 19 个文件（3776 行，含 `pipeline.py` / `service.py` / `models.py` / `repository.py` / `maintenance.py` / `usage_provider.py` / `export_source.py` / `feed_service.py` / `library_references.py` / `external_ids.py` / `params.py` / `schema.py` / `router.py` / `enums.py` / `permissions.py` / `dependencies.py` / `seed.py` / `feed_schema.py` / `__init__.py`）。
- 只读核对的框架接口：`generation/{pipeline,recovery,runner,spec,store}.py`、`db/guarded_update.py`、`infra/queue/{memory,db}.py`、`core/ports/{submission_ledger,template_usage}.py`、`infra/artifacts.py`、`core/config.py`。只按 task 模块消费它们的方式判断，不重审 generation 内部。
- 测试阅读：`tests/test_task_api.py`(1042)、`test_task_billing_mode.py`(401)、`test_task_feed.py`(331)、`test_task_in_flight_cap.py`(142)、`test_task_library_references.py`(87)、`test_desubtitle.py`、`test_task_params*.py`、`test_generation_recovery.py`、`test_submission_ledger_recovery.py`。测试只作覆盖度参照，不当正确性证明。
- 未覆盖：`core/library_refs.resolve_reference_images` 与 `core/library_text.freeze_text_refs` 的内部实现（按"已做存在性+可读性校验"的调用约定接受）；供应商驱动的 `submit()/cancel()` 真实行为（引用 01 审查结论）。

## 2. 结论摘要

- 主干是对的：一次 service 方法 = 一次提交（`service.py:502`、`:657`、`:753`），创建幂等（`ux_video_tasks_author_idempotency`，`models.py:141-147`）与终态条件更新（`pipeline.py` 全部走 `update_unless_terminal`，`db/guarded_update.py:20-37`）都成立，副作用（入队、台账作废、审计）确实排在 commit 之后。
- 但三处**资金/状态**缺口是真的：`VideoTaskStore.load` 有一条未定义的局部变量路径，会让提交/轮询永久卡住（H1）；`retry_task` 的"可能已计费"闸门只认 `external_id`，正好漏掉 `submit_unknown` 这一态，并在重试时把证据一并抹掉（H2）；删除是唯一的"取消"，在途任务既不取消上游也不留可对账的行（H3）。
- 读侧一致性好于预期：列表/统计/feed 都用同一份 `base_query`（`repository.py:21-64`），派生任务在列表里被显式排除；但**用量看板与导出没有这份过滤**（M2），同一段素材会被算两次。
- 需要留意的第二梯队：台账作废无补偿（M1）、去字幕重复点击的失败死胡同（M3）、`extend_deadline` 没有上限导致排队任务可无限轮询（M4）、模板使用次数可被客户端伪造（M5）、在途上限的计数口径可绕过（M6）、`task:update` 可改他人标题（M7）。
- 计数：**3 High / 7 Medium / 8 Low**。

## 3. 发现

### H1 `VideoTaskStore.load` 的 `found` 在分支外被引用：模型目录一漂移，任务就永久卡在 queued/running

- 证据：`api/src/modules/task/pipeline.py:124`（`if task.reference_library_ids and spec and spec.max_references > 0:` 内才 `found = await ...`，`:125`）、`:151-155`（`reference_urls=tuple(found[...] ... if asset_id in found)` 在分支**外**）；`spec` 为 `None` 的合法来源见 `service.py:774-777`（历史行 `model_id` 为空时目录反查可能失败）。
- 触发与后果：任务行 `reference_library_ids` 非空，而 `get_model_router().spec_for(task.model_id or task.model)` 返回 `None`（模型被下线/改名）或 `max_references` 被驱动改成 0（纯文生模型）时，第 151 行求值 `found` 抛 `UnboundLocalError`。该异常发生在 `store.load()` 里，而调用方**在终态/超时判据之前**：提交路径 `runner.py:241-243`（`load` 不在 try 内 → job 反复 nack 重试，状态一直 queued），轮询路径 `runner.py:545-546` 先 `load` 再判 `:570` 墙钟与 `:606` 次数 → 每跳都在判据之前抛，被 `:845-853` 兜住并排下一跳：**墙钟与次数上限永远不生效，任务无限轮询，永不进终态**。巡检每轮（`maintenance.py:72-99`）重新 dispatch 也走同一条路。
- 最小修复属主：`modules/task/pipeline.py`——把 `found` 在分支前初始化为 `{}`（或把 `reference_urls` 计算挪进分支），并把"模型已不再接受参考素材"显式判成终态失败（`BadRequest` 文案而不是 NameError）。
- 验证：单测构造 `reference_library_ids=["a"]` + 模型 `spec_for → None`（或 `max_references=0`）的行，断言 `load()` 不抛非域异常；再跑 `handle_poll` 一跳，断言记录能进入 failed 而不是继续排 poll。
- **状态（2026-11-29）**：已修复。`found` 在分支外有安全初值；模型不收参考素材时 `reference_urls` 为空，不再 `NameError`。

### H2 重试闸门只认 `external_id`：`submit_unknown`（可能已计费）可直接重提，并把唯一证据一起抹掉

- 证据：`api/src/modules/task/service.py:620-633`（闸门条件是 `previous_external_id and not confirm_charged`）、`:638-656`（清 `error_message` / `external_id` / `submit_attempts=0`）、`:663`（`abandon_submission(task.id)`）；`submit_unknown` 的定义见 `generation/spec.py:77-84`（`submit_attempts>0 and not external_id`），该状态的产生与文案见 `runner.py:253-271`、`recovery.py:334-346`。
- 触发与后果：一条因"提交结果未知"失败的视频（超时/5xx/连接断开后 `_possibly_delivered` 命中，`runner.py:417-429`），`external_id` 为空 → 前端 `POST /retry` 不带 `confirmCharged` 也放行 → 同一供应商立刻收到**第二次**提交（第一次可能已扣费）。同时：`error_message` 被清空、`submit_attempts` 归零（正是 `spec.py:84` 用来判"可能已计费"的唯一字段）、台账 `abandon()` 把上一轮凭证作废（`core/ports/submission_ledger.py:85-93` 只保留历史行，不再可回填）。页面与数据库里都再也看不到"可能已产生费用"的痕迹，客服无从对账。
- 最小修复属主：`modules/task/service.py::retry_task`——闸门判据从 `external_id` 扩成 `external_id or submit_attempts > 0`（后者文案走同一 `confirm_charged_required`），确认时把 `submit_attempts`/`error_message` 写进 `external_id_history` 或审计 detail；`abandon_submission` 只在用户明确确认后调用。
- 验证：构造 `status=failed, external_id=None, submit_attempts=1, error_message="...提交结果未知..."` 的行，断言不带 `confirmCharged` 时 409 且 `submit_attempts` 未被清零、`error_message` 未丢；带确认时才 200 且台账出现一次 `abandon`。
- **状态（2026-11-29）**：已修复。闸门改为 `external_id || submit_attempts>0`；确认后审计保留 `previousSubmitAttempts` / `previousError`，拒绝时记录保持不变。

### H3 删除是唯一的"取消"：删在途任务既不取消上游、也不留可对账的行，还顺手释放幂等键

- 证据：`api/src/modules/task/service.py:726-758`（无状态判断，`session.delete(task)` 直接 commit）；`enums.py:29-33`（没有 `cancelled`，`_TERMINAL` 只有 completed/failed，`pipeline.py:84`）；全模块 grep 无 `cancel(` 调用（`MODEL_DRIVER_STANDARD.md:464` 的取消能力未被任务链使用）；幂等键行随行删除（`models.py:142-147`），`list_claimed_external_ids` 也只从存活行取（`pipeline.py:354-360`）。
- 触发与后果：用户勾选一条 `running`（libtv 提交窗口 1650s，`drivers/libtv.py:293`）的任务点删除 → 行与 `external_id` 一起消失，提交 job 返回时 `mark_submitted` 落空（`runner.py:459-479` 只写一条审计并 `suppress` 掉 `provider.cancel`）→ **上游继续跑、钱照花，但产品里没有任何一行能对应这笔钱**；`external_id` 从认领集合消失，LibTV 的 `auto_reconcile` 还可能把这单接到别的同提示词记录上（`modules/model_driver/libtv/account.py:544-554`）。另外同键重放不再被唯一索引拦住：客户端读超时重发 `POST /tasks`（同一 `idempotencyKey`）会**新建任务并再提交一次**。
- 最小修复属主：`modules/task/service.py::delete_tasks`（+ 产品侧）——对 `queued/running` 拒绝或改成"取消"：先 `abandon_submission`，再尽力 `provider.cancel(external_id)`（经 `generation` 暴露的能力），最后才删；至少要把 `external_id` 与台账凭证留在审计/墓碑表里，并让幂等键失效而不是消失。
- 验证：构造 running 行（带 `external_id`），调用 DELETE，断言：不直接删行或删除前发生一次 `abandon`+`cancel`（用替身断言），审计里能查到 `external_id`；再用同一幂等键重放 `POST /tasks`，断言不会创建第二条付费任务（或明确允许并留痕）。
- **状态（2026-11-29）**：部分修复。删除在途任务前已写 `task.delete` 审计（含 externalId/submitAttempts/error）、尽力 `provider.cancel`、并 `abandon_submission`；**幂等键随行删除后的同键重放仍未设墓碑**，留作后续（需一张墓碑表或软删字段）。

### M1 台账作废排在 commit 之后且无补偿：失败时用户看到 500，而"重新生成"可能一次 POST 都不发

- 证据：`api/src/modules/task/service.py:657`（commit）与 `:663`（`await abandon_submission(task.id)`，无 try/except）、`:676`（`_dispatch` 在其后）；台账语义见 `core/ports/submission_ledger.py:44-52`（不作废 → 下一轮 submit 的只读恢复会把上一轮凭证捡回来）。
- 触发与后果：(a) `abandon` 抛错（DB 抖动）→ 任务已 queued 但接口 500，且**没有任何任务被派发**（`_dispatch` 未执行），用户重试只会拿到 `InvalidState("仅失败的任务可以重试")`；(b) `abandon` 静默失败/未注册（`core/ports/submission_ledger.py` 未装配时返回 0，`retry_task` 无从判断）→ 下一跳提交被恢复逻辑用旧凭证短路，用户"重新生成"拿回的仍是上一轮失败任务。
- 最小修复属主：`modules/task/service.py`——把 `abandon_submission` 移进/贴近提交前的可重试位置（或失败时把任务显式置 failed 并保留 `error_message`），并在 `abandon` 失败时记录审计而不是让请求 500。
- 验证：monkeypatch `abandon_submission` 抛 `RuntimeError`，断言任务不是"queued 且无 job"的半死状态（要么 failed 可重试，要么已派发）。
- **状态（2026-11-29）**：已修复。`abandon_submission` 提前到 commit 前；失败则 rollback 并返回 502，任务保持 failed 可再次重试。

### M2 用量看板与导出没有排除派生任务：同一段素材被算两次、导出多两行

- 证据：列表/统计/feed 都有 `derived_from_task_id IS NULL`（`repository.py:37`），而 `usage_provider.py:39-49`（`_conditions` 只有时间区间 + 作者）与 `export_source.py:60`（只有 `author_id`）都没有这条过滤；`pipeline.py:556-571` 会把派生任务当成正常入库记录写入 `source_task_id`。
- 触发与后果：对一条成片做去字幕 → 用量看板"视频生成数"多 1、`kind` 被判成"文生视频"（`usage_provider.py:52-53`，派生行没有 `reference_library_ids`），模型榜多出一个 `LibTV · 智能去字幕`；导出 CSV 里出现两条 `subtitle_erased` 行，与任务中心看到的条数不一致。`read_template_counts`（`:177-192`）不受影响（模板 key 为空）。
- 最小修复属主：`modules/task/usage_provider.py` 与 `modules/task/export_source.py`——补 `VideoTask.derived_from_task_id.is_(None)`；若产品想统计去字幕，另立维度而不是混进主口径。
- **状态（2026-11-29）**：已修复（补记）。用量与导出都加了 `derived_from_task_id IS NULL`，去字幕行不再重复计数。
- 验证：建一条父任务 + 一条派生任务，断言 `aggregate_usage` 的 `quantity` 合计为 1、导出 `fetch()` 只返回 1 行。

### M3 去字幕重复点击返回历史失败行，接口文案仍是"已提交去字幕"

- 证据：`api/src/modules/task/service.py:542-549`（存在 `subtitle_erased` 行就直接返回，不看状态）、`router.py:165-175`（无论返回什么状态都 `message="已提交去字幕"`）；失败后唯一的出路是对派生任务本身 `POST /retry`，而派生任务在列表里被隐藏（`repository.py:37`）。
- 触发与后果：派生任务失败 → 用户再点一次"去字幕" → 200 + "已提交去字幕" + 卡片显示一条 `failed` 的派生记录；用户不会知道要回任务中心找这条隐藏卡再重试，功能表现为"点了没反应"。数据库方向正确（唯一索引 `models.py:150-157` 保证不下第二单），但状态语义与文案矛盾。
- 最小修复属主：`modules/task/{service,router}.py`——`existing` 为终态失败时按 `retry_task` 的语义复用它重新入队（或返回 409 + `reason`），文案按状态区分。
- **状态（2026-11-29）**：已修复（选择 409）。重复点去字幕且上次失败时返回 409，`details` 带 `reason=desubtitle_previous_failed`、`variantId`、`externalId`，调用方可走派生任务的 retry（确认计费）。回归用例覆盖。
- 验证：断言 failed 派生行再次 POST 后 `status` 回到 queued 且只存在一条派生行；断言响应 message 与实际状态一致。

### M4 `extend_deadline` 没有上限，且排队期间 `polls` 不增长：上游一直回 "queued" 时任务可无限轮询

- 证据：`api/src/modules/task/pipeline.py:341-352`（每次排队把 `started_at` 挪到 now；docstring 声称"真正的硬上限按建单时间算"但代码里没有任何地方读 `created_at` 做上限）；`runner.py:742-751`（`queued_wait` 时每跳顺延）、`:855-856`（`next_polls = polls if queued_wait else polls + 1`）；超时判据 `runner.py:1234-1244` 只看 `timeout_started_at`。
- 触发与后果：供应商（LibTV 免费队列名额耗尽、账号被限）持续返回排队态时，墙钟被每跳刷新、`polls` 也永远不涨 → `_timed_out` 与 `max_polls` 两条判据都失效。后果不是"多跑一跳"：该任务永久占用用户的一个在途名额（`repository.py:104-116`），累计到 `task_max_in_flight_per_user=5`（`core/config.py:253`）后用户**再也建不了新任务**，而页面上永远显示"排队中"。
- 最小修复属主：`modules/task/pipeline.py::extend_deadline`——顺延要带硬上限（`started_at = min(now, created_at + N)`），或把累计排队时长写回记录让 runner 判上限；`generation` 侧需要能读到这个上限（现有 `DeadlineExtendable` 协议返回 bool，可改为由 store 自己拒绝超限的顺延）。
- 验证：单测连续 10 次 `queued` 结果 + `extend_deadline`，断言超过硬上限后 `_timed_out` 为真；并断言 `polls` 在排队态也能被计入上限折算。
- **状态（2026-11-29）**：已修复（补记）。`runner._extend_deadline` 按建单时间卡 `generation_max_wall_clock_sec`，超过即不再顺延。

### M5 `template_key` 由客户端任意填写，模板使用次数可被刷、可伪造来源

- 证据：`api/src/modules/task/schema.py:210-223`（三个字段只做长度校验）、`service.py:462-467`（原样落库）、`usage_provider.py:177-192` + `core/ports/template_usage.py:45-59`（按前缀汇总所有来源的计数，消费方 `modules/template_pack/spec_service.py:681`）。
- 触发与后果：任何有 `task:create` 的人可以提交 `template_key` 为任意已发布模板的 key（甚至不存在的 key），把别人的模板"使用次数"刷高或造出一条幽灵模板的计数；由于任务与模板之间没有外键/校验，"使用次数"这个展示位不是可信数据。附带后果：`template_version` 也可写成任意值，`template_name` 快照可冒充。
- 最小修复属主：`modules/task/service.py` 或 `modules/template_pack`（经 `core/ports` 提供的只读校验）——受理期校验 `template_key` 存在且 `template_version` ≤ 当前发布版本；不合法就不落模板三列（宁可不计数）。
- 验证：用一个不存在的 key 提交任务，断言三列落空或 400；再断言 `template_usage_counts` 不出现该 key。
- **状态（2026-11-29）**：已修复。新增 `template-catalog` 只读端口（`template_pack` 注册）；任务受理时按 key/版本解析真实模板，版本越界或 key 不存在则整组丢弃，名称用服务端值。回归：真模板名称覆盖客户端伪造值、假 key 落库为 NULL。

### M6 在途上限的计数口径可绕过：并发非原子 + 去字幕按操作者计数

- 证据：`api/src/modules/task/service.py:340-363`（先 `count_in_flight` 再后续 insert，中间无锁/无约束）、`repository.py:104-116`、`service.py:551`（去字幕用 `actor.id` 计数，而新任务 `author_id=parent.author_id`，`:577`）。
- 触发与后果：(a) 同一用户并发 N 个 `POST /tasks` 都能读到 `limit-1` → 一次性建 2N 条，闸门形同虚设（`task.create` 限流只按分钟粒度，`router.py:125`）；(b) 有 `task:retry:any` 的客服替别人的成片建去字幕任务时，占的是客服自己的名额，原作者的 5 条上限完全不受约束，被服务的账号可以无限堆积上游任务。
- 最小修复属主：`modules/task/service.py`——去字幕按 `parent.author_id` 计数；并发问题改用「插入后回查计数、超限则删并 429」或把闸门放进同一条 `INSERT ... SELECT ... WHERE count < limit`。
- 验证：并发 10 个同用户请求断言最终在途 ≤ limit；客服为他人连续建去字幕任务，断言按原作者计数被拦。
- **状态（2026-11-29）**：部分修复。去字幕的额度改为按成片作者计数（替人操作不再占客服名额）；「count 后 insert」的并发穿透仍需原子化方案。

### M7 `task:update` + `task:read:all` 能改他人任务的标题，与权限点文案"自己的任务"不符

- 证据：`api/src/modules/task/permissions.py:31-36`（"编辑/重试**自己的**任务"）、`service.py:706-709`（`update_task` 用 `get_task(task_id, actor)` 授权，`:324-337` 允许 `task:read:all`）、`router.py:131-138`。
- 触发与后果：同时具备 `task:read:all` 与 `task:update` 的运营账号（内置 editor 就是 `task:*`）可以 `PATCH /tasks/{id}` 改任何人的标题。这是"只读他人"被静默扩成"可写他人展示字段"的授权漂移；`toggle_favorite`（`:679-704`）同样走 `get_task`，但收藏是按账号的，危害小。
- 最小修复属主：`modules/task/service.py`——`update_task` 只允许 `task.author_id == actor.id`（或新增 `task:update:any` 权限点并写进文档/页面）。
- **状态（2026-11-29）**：已修复。`title` 非空时要求操作者就是作者；收藏仍按当前账号可操作。回归用例：read:all+update 的运营改他人标题 403、改自己收藏 200。
- 验证：reader 角色（`task:read:all` + `task:update`，无 `task:retry:any`）PATCH 他人任务，断言 403。

### L1 重试不复位 `submit_mode`：恢复期快照可能与新一轮提交不同源

- 证据：`models.py:127-129`、`pipeline.py:265-288`（`mark_submitted` 才写快照）、`service.py:638-656`（重试清 `external_id`/`submit_attempts`，清 `submit_mode` 缺位）；`recovery.py:156-157` 优先读快照。
- 触发与后果：当前模型不变时旧快照恰好等于新形态，所以日常无感；一旦期间供应商形态切换（驱动改成同步）或台账回填（`pipeline.py:305-322` 只在 NULL 时补 "async"），恢复分类会用上一轮的形态决定"能否续轮询"。**推测部分**：真正翻转分类需要"提交成功后崩在 mark_submitted 前"这一窄窗口，因此按 Low 记。
- 最小修复属主：`modules/task/service.py::retry_task` 顺带 `task.submit_mode = None`。
- 验证：重试后断言 `submit_mode is None`。
- **状态（2026-11-29）**：已修复。`retry_task` 清 `submit_mode`；回归用例造一条 `submit_mode=sync` 的失败任务，确认重试后为 NULL。

### L2 去字幕尺寸只认三档画幅，4:3 等被当竖屏

- 证据：`service.py:83-93`（`16:9` / `1:1` 显式，其余一律 `720x1280`）、使用点 `:553`。
- 触发与后果：`aspect_ratio` 为 `4:3`/`21:9` 的任务（`AspectRatio` 枚举允许）派生去字幕时给上游 `720x1280`，上游按错误画幅估算排队与切片；不影响成片正确性（擦除不改分辨率），但会误导上游的时长/尺寸校验。**推测部分**：上游是否因此拒单未验证。
- 最小修复属主：`service.py::_desubtitle_size` 用父任务记录的宽高（若有）或按比例算出近似值。
- 验证：对 4:3 父任务断言上游参数宽高比与 `aspect_ratio` 一致。
- **状态（2026-11-29）**：已修复（暂无可达入口）。`_desubtitle_size` 改为按 `W:H` 计算：短边 720、长边按比例取 8 的倍数；当前 `AspectRatio` 仅三档，行为不变，未来加画幅时不再默认竖屏。

### L3 空白提示词与全空格标题的收敛缺口

- 证据：`schema.py:138-142`（`min_length=1` 只算原始长度）、`service.py:461`（`(payload.title or payload.prompt).strip()[:200]`）、`:470`（`prompt=payload.prompt.strip()`）。
- 触发与后果：`{"prompt": "   "}` 通过校验后落成空 `prompt`（空格被剥掉）并照常提交，供应商侧得到空提示词——运气好 400 失败，运气差按空提示词生成一单计费；`{"prompt":"x","title":"   "}` 则丢掉"截取 prompt"的兜底，显示「未命名任务」。
- 最小修复属主：`modules/task/schema.py`（`constr(strip_whitespace=True)` 或 `field_validator`）+ `service.py:461` 用 `(payload.title or "").strip() or payload.prompt`。
- 验证：空白 prompt 断言 422；全空格 title 断言标题取 prompt 前缀。
- **状态（2026-11-29）**：已修复。`CreateTaskIn` 的 prompt 校验先 strip 再判空（422）；标题改 `(title.strip() or prompt)`，全空格标题会回落到提示词前缀。回归用例覆盖两者。

### L4 reconcile 阈值的告警每轮重复，且预算解析失败静默回落

- 证据：`maintenance.py:47-69`（`configured < minimum` 时每次调用都 `logger.warning`）、`:57-59`（`max_submit_budget_sec` 返回 `None` 时直接用配置值）、`core/config.py:290`（默认 900）。
- 触发与后果：配置写成 900（默认值）时每个巡检周期（默认 300s）打一条同样的 warning，真正的异常被淹没；若模型目录/驱动在巡检时刻解析不出来（`generation/recovery.py:87-98` 的 `except` 分支），阈值静默退回 900 < libtv 1650，01 审查的 H2 场景复活且无任何提示。
- 最小修复属主：`modules/task/maintenance.py`——告警只在启动时打一次（或降级为 debug）；预算解析失败时按"已知最长预算"兜底并留 warning。
- 验证：同一进程内多次调用只产生一条告警；monkeypatch `models()` 抛错，断言阈值不降到低于 1650+30。
- **状态（2026-11-29）**：已修复。低于预算的告警按生效值去重（每进程一次）；目录解析失败时 `max_submit_budget_sec` 回退到 `registered_submit_budgets`，仍能给出 1680 秒下限；两边都失败才返回 None。两条回归用例覆盖。

### L5 批量删除没有审计，重试有

- 证据：`service.py:726-758`（无 `audit(...)`）对比 `:665-675`（重试写 `task.retry` 审计）。
- 触发与后果：删除是"销毁证据"的动作（含在途任务，见 H3），事后无法从审计回答"谁在什么时候删掉了哪条任务"。**推测部分**：产品可能认为列表本身就不是审计对象，但同模块对重试有审计，口径不一致。
- 最小修复属主：`modules/task/service.py`——删除前 `audit("task.delete", detail={ids, skipped, externalIds})`。
- 验证：断言删除后审计表出现一条含被删 id 与 `external_id` 的记录。
- **状态（2026-11-29）**：已修复。已终态任务的批量删除在 commit 后写一条 `task.delete` 审计（ids / skipped / externalIds）；在途任务维持逐条审计。回归用例把任务置 completed 后删除，断言审计含该 id。

### L6 `subtitle_variants` 未兜 `artifact_urls` 的初始化异常，与 `present`/`present_many` 不一致

- 证据：`service.py:811-814`（直接 `await artifact_urls(...)`，无 try）、对比 `:790-794` 与 `:836-840`（均捕获并留 key）。`artifact_urls` 内部只吞 `StorageError`（`infra/artifacts.py:72-78`），`_storage()` 装配失败不在其中。
- 触发与后果：存储驱动初始化异常时，任务列表与详情会因为"去字幕版地址签不出来"整页 500，而封面地址同样算不出来时却只是显示占位图——同一份数据两种可用性。
- 最小修复属主：`modules/task/service.py::subtitle_variants` 包一层 try，失败时 `output_url=None`。
- 验证：monkeypatch `_storage` 抛错，断言列表/详情仍 200 且 `subtitleErase.outputUrl` 为 null。
- **状态（2026-11-29）**：已修复。`subtitle_variants` 的地址转换失败按空地址处理并 `logger.exception`；回归用例 monkeypatch `artifact_urls` 抛错后调用 `present`，断言不抛且 `outputUrl` 为 None。

### L7 参考素材的引用检查是全表 LIKE 粗筛，随表增长线性劣化

- 证据：`modules/task/library_references.py:57-71`（`cast(JSON, String).like("%id%")` 全表扫 + Python 精确比对，单个 id 一条 SQL）。
- 触发与后果：资产库"彻底删除"前要跑这条检查；`video_tasks` 到十万级后每次删除都会全表扫一遍，删除接口变成慢查询（不涉及正确性，`_MAX_IDS` 已改为 fail-closed）。
- 最小修复属主：`modules/task/library_references.py`——迁到 `json_each`/GIN 或维护一张 `(asset_id, task_id)` 引用索引表。
- 验证：EXPLAIN 断言走索引；或用行数 × 单 id 的基准测试设阈值。
- **状态（2026-11-30）**：已修复。新增 `task_asset_references(task_id, asset_id)` 反向索引（迁移 `g2e5c3f24b86` 回填存量），ORM 事件在创建/改引用/删除时维护；删除接口显式清一遍兜底。引用检查改为按 `asset_id` 点查 + join 任务，不再全表 LIKE。

### L8 受理期解析供应商失败会静默跳过**全部**参考素材限制校验

- 证据：`service.py:444-450`（`except Exception` → `provider = None` → `_check_reference_limits/Durations` 早退，`:153-155`、`:222-225`）。
- 触发与后果：装配异常（驱动未加载、目录半初始化）时，超张数/超体积/超时长的素材会被放行到上游，用户拿到一句英文 400 或一段被静默截断的成片；日志只有一条 warning。
- 最小修复属主：`modules/task/service.py`——区分"供应商没声明限制"与"解析失败"：后者对参考素材类请求直接 503/400，不要 fail-open。
- 验证：monkeypatch `provider_for` 抛错，带参考素材的请求断言被拒（或至少不落库）。
- **状态（2026-11-29）**：已修复。解析供应商失败且有参考素材时抛 502「无法校验参考素材」并打 `logger.exception`；无素材的请求仍可继续（没有需要校验的限制）。回归用例断言 502。

## 4. 健壮性检查表

| 维度 | 结论 | 证据 |
|---|---|---|
| 创建幂等（同键同内容重放） | 成立 | `service.py:393-399`、`models.py:141-147`、唯一索引 catch `:504-511` |
| 创建幂等（同键并发） | 成立（回读后按指纹判 409） | `service.py:504-511`、`core/idempotency.py:47-49` |
| 提交幂等 / 双计费 | 主防线成立（`external_id` 短路 + `submit_unknown` 不自动重提） | `runner.py:250-271`、`db/guarded_update.py:20-37` |
| 重试的资金闸门 | **不成立**（只认 `external_id`，漏 `submit_unknown`） | H2 |
| 终态条件更新 | 成立（全部 store 写操作走 `update_unless_terminal`） | `pipeline.py:223-395` |
| commit 点与副作用顺序 | 基本成立；台账作废无补偿 | M1 |
| 派生任务唯一性 | 成立（部分唯一索引 + 冲突回读） | `models.py:150-157`、`service.py:582-596` |
| 列表/统计/feed 数据范围 | 成立（单一 `task:read:all`，无权限时降级不报错） | `repository.py:39-51`、`service.py:331-337` |
| 写权限的归属校验 | 部分（`update_task` 可写他人标题） | M7 |
| 在途上限 | 部分（非原子、去字幕按操作者计数） | M6 |
| 删除在途任务 | **不成立**（无取消、无墓碑、幂等键被释放） | H3 |
| 卡死任务的巡检兜底 | 部分（阈值覆盖提交预算；但排队顺延无上限） | `maintenance.py:47-69`、M4 |
| 读路径的派生过滤 | 部分（列表有、用量/导出没有） | M2 |
| 参考素材重建 | **不成立**（`found` 未定义） | H1 |
| 契约/出参最小化 | 成立（retry 只回 `id/status/updatedAt`） | `service.py:846-855`、`schema.py:245-257` |

## 5. 测试缺口

1. `VideoTaskStore.load` 在 `spec is None` / `max_references == 0` 且带参考素材时的行为（H1 无任何用例；现有只管"素材被删"的 `BadRequest`，见 `tests/test_video_archive.py:40-60`）。
2. `retry_task` 对 `submit_unknown`（`external_id` 空、`submit_attempts>0`）的确认闸门（`test_task_api.py:651-717` 只覆盖有 `external_id` 的分支；`test_task_api.py:481-540` 反而断言"复位 attempts"是正确行为，缺一条边界用例把两者区分开）。
3. 删除在途任务：无用例断言不调用 `cancel`/不留 `external_id`、以及删除后同幂等键重放（H3）。
4. `abandon_submission` 抛错时的重试收尾（M1 的 `queued 且无 job` 半死状态无守卫）。
5. 派生任务对用量/导出的口径（M2）：`test_usage_api.py`、`test_template_case_api.py` 只造普通任务。
6. 去字幕失败后再次 POST 的状态与文案（M3；`test_desubtitle.py` 只有 create 幂等与权限用例）。
7. 排队无限顺延：`test_generation_deadline.py` 覆盖了顺延生效，没有覆盖"顺延必须封顶"（M4）。
8. 并发在途上限、去字幕按原作者计数（M6；`test_task_in_flight_cap.py` 是顺序单请求）。
9. `template_key` 伪造（M5）：`test_task_api.py:116-146` 只覆盖"合法三列落库"。
10. `update_task` 的跨用户写权限（M7；`test_task_api.py:863-921` 只测收藏按账号存）。

## 6. 与架构报告的对应

- 与本轮 01 生成编排报告的 H2 对应：该报告要求"巡检阈值 ≥ 视频提交预算"，`modules/task/maintenance.py:47-69` 已落地这道校验（本轮复核成立），但 L4 指出预算解析失败时仍会静默回落到 900，等于留了一个复位开关；报告里"取消是假的"（libtv/agnes `cancel` 未实现）在本模块表现为 H3。
- 与本轮 01 的 H1/H3 对应：报告描述的"终态事件在事务外发布""归档无耐久工作项"在当前 `runner.py` 已改为 `db.outbox.record(...)`（`runner.py:1084-1107`、`:1133-1142`），task 侧 `archive_request`（`pipeline.py:521-571`）已经吃到可重放的 finalize；本模块**无需**再修，但 01 报告的 `file:line` 已与代码漂移，引用时需重新取证。
- 与 `FIX_PLAN.md` 的对应：H1 属于"模块自身缺陷"，不进 B1（B1 是 generation 终态收口）；H2/H3 与 B1 同源（钱与终态语义），建议与 B1 同批修，否则 B1 收口后仍会从 task 的 retry/delete 两个入口漏钱。
- 与 `docs/ARCHITECTURE.md` 单向依赖：本模块对 generation/model_driver 的引用全部经 `generation.*` 与 `core/ports`（`__init__.py:16-45`、`external_ids.py`、`library_references.py`），未发现反向 import；M5 的修复若要校验模板 key，必须走 `core/ports`（模板模块是下游），不能直接 import `modules/template_pack`。

## 7. 未验证与开放问题

- H1 的实际发生率取决于模型目录变动频率。本轮只看代码：`spec_for` 允许返回 `None`（`service.py:774-777` 自己就在兜这个分支），但没有统计线上有多少 `reference_library_ids` 非空的行落在"模型已下线"上。**建议**上线前先跑一条只读 SQL 对账。
- H2 是否已在别处兜住：`previous_external_id` 只在有 `external_id` 时写（`models.py:248-258`），`submit_unknown` 的"可能已计费"事实目前只存在于 `error_message` 文本里——本次未能确认前端是否有按文案解析的额外提示，若没有则确认门槛完全缺失。
- H3/`cancel`：01 报告称 libtv/agnes 的 `cancel` 当前是空实现，因此即使调用也救不回已提交的任务。修复优先级应排在"墓碑 + 幂等键不可复用"之后。
- M4 的上限取值（`created_at + N`）需要产品定 N；当前 `generation_timeout_sec` 与"排队不计入墙钟"的设计意图冲突，属于产品口径问题，不是纯代码 bug。
- 未验证 `resolve_reference_images` 的 `kinds` 过滤与 `max_references` 计数是否与 `_check_reference_limits` 的按类型计数重复（两处都判张数，可能是双保险，也可能口径不同）；未读到 `core/library_refs.py` 内部，标为开放。
- 未验证 `queue_driver=db` 部署下 `submit:video:{id}` 的键释放时机（`infra/queue/db.py:523-561`）在"重试 + 巡检 dispatch 同拍"时是否仍能去重；本轮的并发结论基于 memory 驱动（`infra/queue/memory.py:92-95`）与 db 驱动的部分唯一索引读码，没有压测。