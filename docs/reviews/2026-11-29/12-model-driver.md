# 模型驱动深审（api/src/modules/model_driver）

## 1. 范围与边界

- 审查对象：`api/src/modules/model_driver/**`（含 `drivers/`、`kit/`、`libtv/`、`ledger.py`、`registry.py`、`spec.py`、`receipts.py`、`service.py`、`store.py`、`generic_inputs.py`、`maintenance.py`、`runtime_config.py`），以及被它消费的 `api/src/infra/ai/base.py`、`api/src/infra/ai/router.py`。
- 只读审查，不改代码、不跑构建；git 只读。
- 关联测试：`tests/test_model_driver*.py`、`test_submission_guard.py`、`test_submission_receipts.py`、`test_submission_ledger_recovery.py`、`test_libtv*.py`、`test_bailian_provider.py`、`test_desubtitle*.py`、`test_driver_*.py`、`test_workspace_gc.py`、`test_user_retry_exits.py`。
- 不深审：`llm_config`、`generation/*` 内部实现（只按**被消费的接口语义**引用：`possibly_delivered`、`handle_submit` 的三态分流、`recovery.submit_budget_sec`）、`modules/task` 与 `modules/image` 的实现（只在台账/重试语义有耦合处引用）。
- 本模块三条不变量作为判据：①平台 id 带前缀；②提交台账是防双计费唯一防线；③凭据只落服务端且脱敏。

## 2. 结论摘要

- 台账本身（`kit/submission_guard.py`）状态机与轮次键设计扎实，`guarded_submit` 的「precheck → 抢占 → POST → 结算」顺序、以及「三态判定与框架共用 `infra/delivery.py` 一份实现」是全模块最好的部分。
- 但**台账在两条对外出口上被绕过**：人工重试（`service.retry`）的闸门只认 `external_id`，`submit_unknown` 可以无确认重提并抹掉证据（H1，与 09-task H2 同族而这里未修）；抢占冲突 `ReceiptConflict` 继承 `UpstreamError(502)`，重复提交时会被框架判成「可能已计费」并把赢家的 `task_id` 丢弃（H2）。
- 台账的**覆盖面**也不完整：LibTV 提交完全不入台账（零行），grsai 的「快成功」快照被 `task_id is None` 判成不可回填（M2）；这让恢复端口对最重的两条视频链路失效。
- 运维侧：工作区 GC 实际**永不回收**（`.locks/*.lock` 残留 → 全局跳过；libtv 无回执、百炼 `run.json` 永不终态），与 01-generation 的「磁盘只增不减」修复目标相反（M3）。取消能力 6 个真实驱动里 5 个恒抛且无审计（M4）；驱动热刷新在运行期 import 任意 `.py` 且无审计、无锁（M5）；模型 id 命名空间无前缀校验（M6）。
- 计数：**2 High / 7 Medium / 8 Low**。

## 3. 发现

### H1 人工重试只认 `external_id`：`submit_unknown` 可无确认重提，并把台账与错误证据一起抹掉

- 证据：`api/src/modules/model_driver/service.py:220`（闸门 `if job.external_id and not confirm_charged`）、`:234-241`（清 `external_id` / `submit_attempts=0` / `error_message=None`）、`:247`（`await abandon_receipt(task_id)`）；台账侧 `api/src/modules/model_driver/kit/submission_guard.py:632-674` 会把 `submission_unknown` 行一并改成 `superseded` 并换走 `run_id`（测试把这条行为写死了：`tests/test_submission_guard.py:109-133`）。
- 触发与后果：任一次提交在 5xx/超时/连接中断后被判「提交结果未知」（`external_id` 为空、`submit_attempts=1`）→ 用户在任务页点「重试」，**不带** `confirmCharged` 也放行 → `abandon_receipt` 把上一轮 unknown 行挪走 → 下一跳 `guarded_submit` 用同一个键（百炼 `run_id = request_id`）重新抢占并发起**第二次付费 POST**，而上游第一次可能已扣费。同时 `error_message`/`submit_attempts` 被清零，`audit` 的 detail 只记 `previousExternalId=None`（`:249-258`），事后无法从库里看出「这条曾经可能已计费」。同一缺陷在 09-task H2 已被认定并修复（闸门改成 `external_id or submit_attempts > 0`），本模块未同步。
- 最小修复属主：`modules/model_driver/service.py::retry`——闸门判据扩成 `job.external_id or job.submit_attempts > 0`（同一 `confirm_charged_required` 文案），确认时把 `previousError`/`previousSubmitAttempts` 写进审计，且只在明确确认后才调 `abandon_receipt`。
- 验证：构造 `status=failed, external_id=None, submit_attempts=1, error_message="…提交结果未知…"` 的 `DriverJob`，断言不带 `confirmCharged` 时 409 且 `submit_attempts`/`error_message`/台账行都未变；带确认时 200，台账出现一次 `superseded`，审计 detail 含 `previousSubmitAttempts`。
- **状态（2026-11-29）**：已修复。闸门与 task 同判据；审计保留 attempts/error；拒绝时记录不变。

### H2 抢占冲突被当成上游 5xx：把「本次一个请求都没发」判成「可能已计费」，并把赢家的 task_id 丢掉

- 证据：`kit/submission_guard.py:115`（`class ReceiptConflict(UpstreamError)`）、`:486-497`（`decide_before_submit` 冲突与「已有提交记录」都抛它）；`core/exceptions.py:255-257`（`UpstreamError.http_status = 502`）；`infra/delivery.py:63-72`（`AppError` 5xx → 「可能已受理」）；`generation/runner.py:414-431`（判为可能送达 → `_fail(SUBMIT_UNKNOWN_MESSAGE)`）、`:459-479`（赢家 `mark_submitted` 落空时只写一条审计 + `suppress` 掉 `provider.cancel`）。
- 触发与后果：队列至少一次投递 / 提交 job 到点被取消后重投 / 多实例同时启动恢复，都会对同一条记录产生两次 `handle_submit`。先到者抢占成功并发出付费 POST；后到者在 `guarded_submit` 里拿到 `ReceiptConflict`——**它自己一个请求都没发**，却因为异常是 502 被框架判成「可能已计费」，把记录置 `failed` 且禁止自动重提。若赢家随后提交成功，`mark_submitted` 因记录已终态被拒（`:459`），上游那笔已付费任务只剩审计行、无 `external_id` 可续查，`provider.cancel` 对真实驱动又是抛错（被 `suppress`），形成付费孤儿。
- 最小修复属主：`modules/model_driver/kit/submission_guard.py`——让 `ReceiptConflict` 表达「本次未发出请求」（4xx/409，例如继承 `Conflict`）；同时 `generation/runner` 在 `_possibly_delivered` 之前识别该类型并**不判死**记录（保留 `submit_attempts`、按退避重投）。
- 验证：两个并发 `handle_submit` 打同一条记录（桩 provider 第一次阻塞、第二次快速返回），断言记录最终 `running + external_id`，且没有第二条 `SUBMIT_UNKNOWN` 文案；再单测 `possibly_delivered(ReceiptConflict(...)) is False`。
- **状态（2026-11-29）**：已修复。`ReceiptConflict` 改为 `Conflict(409)` 并带 `no_submission_sent`；runner 识别后保留意图标记并退避重试，不再判「提交结果未知」。单测覆盖 409 语义与 runner 分支。

### M1 重试的台账作废排在 commit 之后、无补偿：一次 DB 抖动就变成「已 queued 但永不派发」

- 证据：`service.py:243`（commit）→ `:247`（`await abandon_receipt(task_id)`，无 try）→ `:259`（`dispatch`）。
- 触发与后果：`abandon_receipt` 抛错（DB 抖动、连接池耗尽）时，任务行已经是 `queued` 且 `submit_attempts=0`、`error_message=None`，但接口 500、`dispatch` 没执行；用户再点重试得到 `InvalidState("仅失败的生成任务可以重试")`（`:218-219`），只能等服务重启由恢复器捞 `queued`。若 `abandon` 静默失效（端口未装配返回 0，`ledger.py:36-38`），下一跳百炼的只读恢复会拿回上一轮任务号，用户「重新生成」看到的还是上一条的片子。09-task M1 已把 `abandon` 提前到 commit 前，本模块沿用旧顺序。
- 最小修复属主：`service.py::retry`——把 `abandon_receipt` 移到 commit 之前（失败则 rollback、保持 `failed` 可再试），或在失败分支显式置 `failed` + 审计。
- 验证：monkeypatch `abandon_receipt` 抛 `RuntimeError`，断言任务不是「queued 且无 job」的半死状态。
- **状态（2026-11-29）**：已修复。`abandon_receipt` 提前到 commit 前；失败 rollback + 502，任务保持 failed 可再次重试。回归用例已补。

### M2 可回填凭证的判定按 `task_id` 猜：libtv 一行台账都没有，grsai 的快成功写了却不可回填

- 证据：`ledger.py:29-34` → `kit/submission_guard.py:576-629`（只查 `SubmissionReceipt`，且 `:627-629` 要求 `task_id and external_id`）；`drivers/libtv.py:320-386`（`submit` 全程不调 `guarded_submit`/`claim_receipt`，幂等只靠工作区 `run.json` 的 `submitting`/`submission_unknown`）；`drivers/grsai.py:529-541`（上游 200 即成功时返回 `GenerationProgress`）经 `kit/submission_guard.py:404-416` 被记成 `task_id=None`。
- 触发与后果：(a) libtv：进程在「桥接层写下 `task_id`」与「框架 `mark_submitted`」之间崩掉时，恢复器问台账得 `None` → 记录被判「提交结果未知」并禁止自动重提，而凭证其实就躺在本机 `run.json` 里；`abandon_receipt(libtv_id)` 恒返回 0，「人工重提作废旧凭证」对该驱动无效。(b) grsai：`poll()` 能用同一个 id 正常续查（`drivers/grsai.py:545-560`），但台账把它当同步形态（`task_id` 空）拒绝回填，崩溃后同样只能人工核对。
- 最小修复属主：`kit/submission_guard.py` 与 `drivers/libtv.py`——回填判据改为「驱动声明可轮询」（`PollCapable`）而非 `task_id` 是否为空；libtv 的 `submit` 至少 `claim_receipt(provider="libtv", run_id=f"{run_id}#{n}", record_id=run_id)` 并在拿到 `task_id` 时结算，让恢复端口与 GC（见 M3）有行可查。
- 验证：桩 provider 在 `settle_submission` 前抛 `SystemExit`，重启后断言 `find_recoverable_external_id(record_id)` 返回该 `task_id`；grsai 快成功形态各加一条用例。
- **状态（2026-11-29）**：已修复。回填判据改为「有 external_id 且（有 task_id 或供应商可轮询）」；libtv 的 `submit` 也走 `guarded_submit`，崩溃恢复可凭 record_id 找回凭证。

### M3 工作区 GC 实际永远回收不了：一个残留锁文件就全局停摆，另两条判据也与链路事实相反

- 证据：`maintenance.py:73-75`（`any((runs_root()/".locks").glob("*.lock"))` 即判「有锁」）；锁文件由 `infra/archive/runs.py:110-114` 落在同一目录，`infra/archive/base.py:51-56` 的 `release()` 只解锁**从不删除文件**，全仓无 `.locks/*.lock` 清理点（`grep` 仅 4 处引用，均为读）。另两条：`maintenance.py:127-135` 要求存在 `SubmissionReceipt(run_id=…)`，而 libtv 从不写台账（M2）；`maintenance.py:105-108` 要求 `run.json.status` 在终态集合，而 `generic_inputs.py:303-319` 写死 `status="uploaded"`，百炼侧之后从不更新 `run.json`。
- 触发与后果：只要有过一次 libtv 上传/提交（`process.py:292-297` 建账号锁），`.locks/account-executor-<host>-<port>.lock` 就永久留盘 → `workspace_is_locked()` 对**每一个**工作区返回 True → GC 每轮全量跳过，日志里只多一行 `跳过（锁）N`，无告警、无指标。即使清掉锁，libtv 工作区仍因「无回执」、百炼工作区因「非终态」而永不被删。`maintenance.py` 的模块 docstring 正是为解决「磁盘只增不减」而写，现状又把这个问题原样还回来了。
- 最小修复属主：`maintenance.py`——锁判定只对**本工作区**的 `RUN_LOCK`/`worker.lock` 做「是否被持有」（`acquire` 试锁而非 `exists`）；账号级锁目录不再当作全局开关；并对「无回执但已终态」的工作区单独计数告警，而不是混进 `skipped_no_receipt` 静默。
- 验证：造一个过期终态工作区 + 一个**未被持有**的 `.locks/*.lock` 文件，断言仍被删除；再断言 `skipped_locked/skipped_no_receipt` 各自进指标或日志。
- **状态（2026-11-29）**：已修复锁与终态判定。`executor.lock`/账号锁改为「试抢」判活（残留文件不再全局停摆）；`uploaded` 视为终态；无回执的工作区仍保留但单独 WARN 计数。libtv 写台账留待 M2。

### M4 取消能力：6 个真实驱动里 5 个恒抛，服务层把它包成 400、不落本地状态、且无审计

- 证据：`drivers/agnes_video.py:420-425`、`drivers/bailian.py:684-685`、`drivers/grsai.py:590`、`drivers/grsai_video.py:297`、`drivers/libtv.py:563-564` 全部 `raise BadRequest(...)`；`service.py:186-191` 把任何异常包成 `BadRequest("供应商取消失败：…")` 并**在置本地状态之前**抛出（`:193-197` 只在其后执行）；`service.py` 全文件只有 `retry` 一处 `audit`（`:249`）。
- 触发与后果：用户/前端调用 `POST /model-driver/tasks/{id}/cancel` 得到 400「供应商取消失败：当前适配器不自动取消上游任务…」，记录仍是 `running`、轮询继续；前端无法区分「这个供应商根本不支持取消」（永久）与「这一次失败」（可重试）。因为不落本地状态、也不写审计，事后无法回答「谁在什么时候尝试取消过哪条在跑的任务」——而取消直接影响别人正在花的钱（`:166-167` 的注释自己也承认这一点）。
- 最小修复属主：`service.py::cancel`——按驱动能力分流：不支持时返回 501/带 `cancel_unavailable` 语义的 409 并**照旧落本地 `cancelled`（或明确不落）**；无论成功失败都写 `model_driver.cancel` 审计（含 `external_id`、`provider`、结果）。
- 验证：桩 provider 的 `cancel` 抛 `BadRequest`，断言响应码能区分「不支持」、审计有一条记录、本地状态按约定处理；对照 `echo`（`:148`，成功路径）各一条。
- **状态（2026-11-29）**：已修复。5 个不支持的驱动改为抛 `NotImplementedFeature`（501），服务层识别后保持本地 `running` 并审计 `outcome=unsupported`；成功与失败路径也各写一条 `model_driver.cancel` 审计（含 model / externalId / error）。回归覆盖 501 语义与成功审计。

### M5 驱动热刷新：运行期 import 任意 `.py` 却不审计，且并发刷新无锁

- 证据：`router.py:178-204`（端点直接调 `refresh()`，无 `audit`；`__init__.py:48-50` 的注释还写着「审计…留待下一步」）；`registry.py:250`（`importlib.import_module(module_path)`）、`:536-609`（`refresh()` 直接读写模块级 `_state`/`_imported_paths`，无锁）、`:294-307`（`_mount_extra_routes` 先 `any(...)` 后 `append`，非原子）。
- 触发与后果：往 `drivers/` 写一个文件即等于在 API 进程里执行任意代码（端点权限 `model_driver:refresh`），事后审计表里没有任何痕迹。两个管理员同时点刷新、或周期任务（`maintenance.py:153-180`，`leader_only=False`，每实例每 5 分钟）与端点撞上时：两边都会 `_load_module` 同一新文件并 `router.register`，后者得到 `RegistryError("供应商已注册")`，而 `_register_loaded` 会把**已经注册成功**的驱动在清单里改成 `loaded=False`（`:395-404`）；`_mount_extra_routes` 的检查-追加窗口还会让同一个 `APIRouter` 被 `include_router` 两次（同一批端点出现两遍）。
- 最小修复属主：`registry.refresh` 加进程内互斥（`threading.Lock`）+ 幂等登记（注册前再查一次 `_registered`/路由现状）；`router.refresh_drivers` 补 `audit("model_driver.drivers.refresh", detail={added, errors, operator})`。
- 验证：两个线程并发 `refresh()`（新文件已就位），断言只注册一次、无 `RegistryError`、`module_router.routes` 无重复 `path+method`；端点调用后审计表有一条含 `added` 的记录。
- **状态（2026-11-29）**：已修复。`refresh` 加进程内 `threading.Lock` 串行化；端点写 `model_driver.drivers.refresh` 审计（added / changedFiles / errors / operator）。回归覆盖双线程只新增一次与端点审计。

### M6 模型 id 没有前缀契约：任何驱动文件都能按文件名字典序抢占别的厂商的模型 id

- 证据：`spec.py:144-180`（`validate_driver` 只校验 `name` 是 ASCII 标识符、`models` 非空、`spec.provider == name`）；`infra/ai/router.py:67-77`（只按「id 已属于另一 provider」报错，先到先得）；装载顺序是 `registry.py:112-119` 的文件名字典序。
- 触发与后果：不变量「平台 id 带前缀」在 env 侧由 `infra/driver_config.driver_config` 强制，但**模型 id / 驱动名**没有校验。第三方（或误命名的内部）驱动只要命名成 `aaa.py` 并声明 `ModelSpec(id="seedance-2.5", provider="aaa")`，就会先于 `echo.py` 注册成功，之后 `echo` 的同名模型被判「id 被多个供应商声明」而整驱动加载失败——同一个模型 id 指向哪家上游、钱付给谁，由文件名的字典序决定。
- 最小修复属主：`modules/model_driver/spec.py::validate_driver`——要求 `name`/`ModelSpec.id` 带驱动名前缀（`{name}-` 或 `{name}_`），并在 `tests/test_driver_loader.py` 补拒绝用例。
- 验证：写一个声明 `id="seedance-2.5"` 的新驱动文件，断言加载失败且错误指向前缀规则；现有 `MODELS` 全部通过（grep 可核：`bailian-`、`libtv-`、`agnes-`、`grsai-` 均已带前缀）。
- **状态（2026-11-29）**：已修复。`validate_driver` 要求非 internal/placeholder 模型 id 以驱动名（或下划线前缀基）开头；回归构造抢占 `seedance-2.5` 的驱动断言报错。

### M7 台账 `channel_used` 在本 kind 上恒为空：`build_request` 不传这个字段

- 证据：`modules/model_driver/pipeline.py:51-61`（`GenerationRequest(...)` 没有 `channel_used`），而台账写入点都读它：`drivers/bailian.py:606`、`agnes.py:220`、`agnes_video.py:307`、`grsai.py:475`；承诺见 `models.py:97-98`（「重试必须复用原通道，否则同一素材两次重试走不同通道，行为不可预期」）。对照 `modules/image/pipeline.py:472-480`、`modules/task/pipeline.py:454`（`summarize_channels(plans)`）——这两条链是传的。
- 触发与后果：经 `/model-driver/tasks` 或注入口提交的所有任务，台账 `channel_used` 一律 NULL。运维想回答「同一份素材这次为什么走了 OSS/Base64」时，这条链没有答案；测试 `tests/test_driver_submission_ledger.py:121-145` 用手工构造的 `channel_used=` 覆盖了该列，因此红灯不会亮。
- 最小修复属主：`modules/model_driver/pipeline.py::build_request`——按 `record.reference_urls` 的实际形态汇总（当前本链只收 `data:` URI，恒为 `base64`），或在文档里明确该列对本 kind 不适用并删掉驱动侧的传参。
- 验证：经注入口提交一条带参考素材的任务，断言回执 `channel_used` 非空；测试改为走 pipeline 而不是直接构造 `GenerationRequest`。
- **状态（2026-11-29）**：已修复。`build_request` 有参考素材时传 `channel_used="base64"`（本链路只收 data URI），否则空串；回归直接走 pipeline 断言两种情形。

### L1 `account._fetch_headers` 超时后不杀 node 子进程，泄漏进程并拖住同账号的令牌锁

- 证据：`libtv/account.py:224-241`（`await asyncio.wait_for(process.communicate(), timeout=_TIMEOUT_SEC)` 之后直接 `raise UpstreamError`，没有 `process.kill()`）；对照同一模块里写对的写法 `libtv/executor.py:203-212`（超时先 `kill` 再回收）。
- 触发与后果：CDP 卡住（浏览器半死）时，每次取登录态泄漏一个 `node -e` 进程，且该账号的 `_token_locks[account]` 要等 `wait_for` 结束才释放，期间同一账号的所有进度/账单查询排队。
- 最小修复属主：`libtv/account.py::_fetch_headers`——超时分支 `kill()` + `await process.communicate()`（照抄 executor 的写法）。
- 验证：桩 node 永不退出，断言超时后 `process.returncode is not None`，且连续两次调用不会累积子进程。
- **状态（2026-11-29）**：已修复。超时分支 `kill()` + 回收子进程。

### L2 登录态/HTTP 响应不是 JSON 时抛 `ValueError` → 500，而不是 `UpstreamError`

- 证据：`libtv/account.py:242`（`json.loads(stdout...)`）、`:279`（`response.json()`）；两处都不在 `try` 内，`json.JSONDecodeError` 是 `ValueError`。
- 触发与后果：上游/网关返回 HTML 错误页（风控页、代理 502 页面）或 node 打印了非 JSON 的调试输出时，本该是「LibTV 接口暂不可用」的 502 变成 500「服务端错误」，前端提示与排查方向都错；`poll` 链路会把非域异常一路冒到 `runner` 的兜底。
- 最小修复属主：`libtv/account.py`——两处解析包 `try/except ValueError` 统一转 `UpstreamError`。
- 验证：桩 transport 返回 `text/html`，断言抛出 `UpstreamError` 且消息带端点。
- **状态（2026-11-29）**：已修复。登录态 stdout 与接口响应解析都包 `ValueError` → `UpstreamError`。

### L3 `migrate_legacy_receipts` 冲突时 `rollback()` 抹掉本批已 flush 的行，统计仍然谎报「已写入」

- 证据：`receipts.py:163-171`（`session.add` → `flush` → `except IntegrityError: await session.rollback()`，`stats["inserted"] += 1` 在之前已完成的行上仍然累加）。
- 触发与后果：`rollback()` 回滚的是**整个事务**，不只是冲突那一行；因此冲突之前已 flush 的 N 条回执会一起消失，而 CLI 打印「写入 N，拒绝 0，冲突 1」（`cli.py:229-236`）。CLI 对 `conflicts>0` 非零退出（`:237-243`），重跑能补齐，所以不是永久丢数据——但运维据第一份报告判断「迁移已完成」时会被误导，而回执正是解冻提交通道的前置。
- 最小修复属主：`receipts.migrate_legacy_receipts`——改成逐行 `begin_nested()`（SAVEPOINT）或「先查存在性再插」，让统计与实际落库一致。
- 验证：三条行里第二条冲突，断言最终 DB 有 2 行且 `inserted==2`、`conflicts==1`。
- **状态（2026-11-29）**：已修复。每行在 `begin_nested()`（SAVEPOINT）内 add+flush，冲突只撤销自己；回归用例「成功-冲突-成功」断言两行落库、统计 `inserted=2/conflicts=1`。

### L4 百炼的 4xx 丢弃上游正文；素材元数据里的 `int()/float()` 未包 try → 500

- 证据：`drivers/bailian.py:393-401`（`if 400 <= status < 500 …: raise BadRequest(f"百炼拒绝请求（HTTP {status}）…")`，不读响应体，也不区分 401/403/429）；`:288-296`（`float(seconds)`、`int(meta.get(dimension) or 0)` 直接作用于归档里的任意值，`ValueError` 无人捕获）。
- 触发与后果：(a) 上游拒绝的具体原因（参数名、素材不合规、配额）全部丢失，台账 `error` 列只剩「HTTP 400」，对账时要登控制台；429 被归 4xx 也丢掉了「可退避重试」的语义。(b) `records/media-inputs.json` 里若出现 `"duration": "5s"`（历史档案/人工修复），`prepare_inputs` 抛 `ValueError`，`guarded_submit` 的 `precheck` 不在 try 内，异常直接冒成 500 而不是「素材档案无效」的 400。
- 最小修复属主：`drivers/bailian.py`——错误映射改用 `kit/errors.classify_http_error`（已支持正文/`CODE_OVERRIDES`）；`_validated_inputs` 的数值转换包 `(TypeError, ValueError)` → `BadRequest`。
- 验证：桩上游返回 400 + 正文，断言 `error` 含上游片段；`media-inputs.json` 写 `duration="5s"`，断言 400 且文案指向档案。
- **状态（2026-11-29）**：已修复。4xx 只取上游 `code`/`message`（截断 200 字）拼进 `BadRequest`，429 单独给「请求过于频繁，请稍后重试」；`_validated_inputs` 的时长/宽高/帧率转换走 `_as_number`/`_as_int`，`TypeError`/`ValueError`/`OverflowError` 一律转成用户可读的 400。各驱动已有自己的中文文案，没有强行改走 `classify_http_error`。验证：`media-inputs.json` 写 `"duration": "8s"`、`"width": "bad"`、`"fps": "fast"` 均 400；4xx 桩响应断言错误里带上游原因。

### L5 密钥掩码暴露首尾各 4 字符，任何持 `model_driver:config:read` 的人都能看到

- 证据：`runtime_config.py:305-314`（`f"{value[:4]}***{value[-4:]}"`）、`:325-340`（`masked` 直出给 `GET /model-driver/config`，权限见 `router.py:207-211`）。
- 触发与后果：32 字符的 key 一次性暴露 8 个字符（25%），配合 `fingerprint`（SHA-256 前 8 位，另可离线穷举短 key）足以在截图/工单/日志里累积泄露。这是**有意的可运维性取舍**，但与本模块「凭据只落服务端」的口径相比，掩码宽度值得收窄。
- 最小修复属主：`runtime_config.py`——掩码改为「前 2 + `***` + 后 2」或只给 `configured` + 指纹。
- 验证：断言 `masked` 长度不随原文增长（或仅 4 个可见字符），并更新 `tests/test_runtime_config.py`。
- **状态（2026-11-29）**：已修复。掩码改为前 2 + `***` + 后 2，短于 8 全遮；LLM 配置页同口径；测试已更新。

### L6 `decide_before_submit` 删除 `rejected` 行，与「每轮一行、历史可查」的承诺相反

- 证据：`kit/submission_guard.py:309-313`（`old.status in (STATUS_REJECTED, STATUS_SUPERSEDED)` → `session.delete(old)`）；同一文件 `:386-390` 的 docstring 声明「每一轮都留一行（包括被明确拒绝的那几轮）」。
- 触发与后果：只影响显式传 `run_id` 的驱动（百炼）：一次被上游 4xx 拒绝后重提，上一轮 `rejected` 行（含 `error` 正文、`channel_used`）被物理删除，账单对不上时查不到「那次为什么被拒」。轮次键驱动不受影响（`_next_attempt` 计数会保留旧行，见 `tests/test_submission_guard.py:386-414`）。
- 最小修复属主：`kit/submission_guard.py`——与 `abandon_receipt` 一致改成 `superseded` + 换走 `run_id`，不删行。
- 验证：百炼拒绝后重提，断言 DB 有 2 行（一条 `rejected` 历史、一条新 `submitting/submitted`）。
- **状态（2026-11-29）**：已修复。旧行改为 `superseded` 并把 `run_id` 换成历史键，不再物理删除；回归断言两行且旧错误保留。

### L7 `run_node` 无条件写 `call-authorization.json{"authorized": true}`；去字幕的 external_id 解析未设防

- 证据：`libtv/process.py:146-152`（submit 阶段无条件 `storage.write(..., {"authorized": True})`，无主体、无请求 id、无审计）、`:157-164`（授权校验已迁到业务层，这里只剩「凭据」）；`drivers/libtv.py:440-441`（`external_id.split("|", 2)` 对畸形串抛 `ValueError`）。
- 触发与后果：(a) 这份「授权凭据」无法回答「谁批准的」，任何能触发执行器的人都能写出一份 `authorized: true`，事后作为证据价值接近于零（与「敏感动作要审计」的口径不符）。(b) `poll` 收到 `desub|a` 这类截断串（历史行、手工改库）时抛 `ValueError` 而非 `BadRequest`，`runner` 只能兜底重试到墙钟。
- 最小修复属主：`libtv/process.py`（写入实际租约/调用方 `run_id`+时间戳，或删掉这份伪凭据）、`drivers/libtv.py::_poll_desubtitle`（先校验段数，非法抛 `BadRequest`）。
- 验证：畸形 external_id 断言 `BadRequest`；授权文件断言至少含 `run_id` 与时间戳。
- **状态（2026-11-29）**：已修复。授权文件写入 `runId` / `stage` / `writtenAt`；去字幕 external_id 段数/前缀校验，畸形抛 `BadRequest`；回归覆盖。

### L8（潜伏）注入口会静默丢弃驱动依赖的框架参数

- 证据：`service.py:81`（`resolve_params(spec.id, spec.param_schema or {}, request.params)` 会丢弃未声明键，见 `:77-80` 的注释）、`service.py:265-267`（注释仍宣称「替换链可以从这里提交，它自己带 `archiveRunId`」）；驱动侧读的键：`drivers/libtv.py:325`（`archiveRunId`）、`generic_inputs.py:328`（`referenceKeys`），二者都不在任何 `param_schema` 里。
- 触发与后果：目前仓库内注入口只被 `modules/template_pack` 用来取 `models()`（`grep get_model_generation()` 可核），所以**尚未触发**。一旦有调用方经 `ModelGeneration.submit` 传 `archiveRunId`/`referenceKeys`，这些键会被静默丢掉 → libtv 走 `materialize` 新建一份空素材工作区（`_request_ready` 为假 → 重新 upload）→ 用户素材被静默忽略，提交照常计费。
- 最小修复属主：`service.py`——保留一份「框架键」白名单（`archiveRunId`、`referenceKeys`、`sourceUrl`、`width`…）不参与 `resolve_params` 过滤，或在端口契约里显式声明这些键。
- 验证：经注入口提交 `params={"referenceKeys":[...]}`，断言落库的 `params_json` 里仍在；再加一条 `archiveRunId` 用例断言不调 `materialize`。
- **状态（2026-11-29）**：已修复框架键保留。统一门面对 `archiveRunId` / `referenceKeys` / `sourceUrl` / `width` / `height` 白名单透传；回归断言 `params_json.params` 中保留。

## 4. 健壮性检查表

| 维度 | 结论 |
| --- | --- |
| 注册 / 路由 | 校验先全量后落库（`infra/ai/router.py:59-91`）、别名冲突有 warning、`provider_for` 严格模式有专用异常——好。缺口：id 前缀契约未校验（M6）、热刷新无锁（M5）。 |
| 凭据 | 缺 key 统一 4xx（`kit/credentials.py:38` → `infra/credentials`）、`trust_env=False`、请求头只读配置；脱敏有一处过宽（L5）。 |
| 抢占 / 结算 | `(provider, run_id)` 唯一约束 + 三态 + 「先恢复再抢占」设计正确；`settle_failure` 与框架同一份判定（`infra/delivery.py`）。缺口：冲突类型归 5xx（H2）。 |
| 作废 / 重提 | `abandon` 语义正确（换键不删行），但被 H1（无确认即作废 unknown）、M1（顺序错）、L6（rejected 行被删）削弱。 |
| 账户对账（libtv） | 「只正向接回、未命中不猜测」的判据严谨；`_validated_account` 只认配置里的 CDP 地址（防 SSRF）；多账号合并用 `_item_rank` 丢弃假失败——好。缺口：进程泄漏（L1）、非 JSON 500（L2）。 |
| 替换链 / 物化 | `materialize` 幂等（`run.json` 存在即返回）、先校验后落盘、`storage_key`+`sha256` 双证据；`run_node` 每次覆盖 bridge/models——好。缺口：`archiveRunId` 分支已是死代码（L8 的语境）。 |
| 取消 | 见 M4：能力缺失被表达成 400，且不落状态、不审计。 |
| 预算 | provider 侧 `submit_timeout_sec` 声明齐全（agnes 180 / grsai 30 / bailian 600 / libtv 1650），`_declared_submit_budget` 能读到；libtv 1650 = upload 1500 + submit 100 + 50 余量，框架再加 30 → 余量偏薄（约 80s 覆盖两次解释器启动 + CDP 探测），见 §7。 |
| 并发 / 竞态 | 台账抢占与轮次键能挡住「双 POST」；但 `refresh`（M5）、`materialize` 双写（同 run 并发两个 submit 会各自写文件，最终由执行器锁兜住）没有互斥。 |
| 幂等 | 台账唯一键 + `run.json` 状态 + `executor.lock`/`account-executor-*` 三把锁叠加，路径清晰；`libtv.download` 用 `idempotency_key` 去重——好。 |
| 错误映射 | `kit/status.py`、`kit/errors.py` 收口了「词表 vs 判定」，是本次审查里最干净的抽象；百炼自写一份（L4）、`ReceiptConflict` 归 5xx（H2）是例外。 |
| 资源清理 | `httpx.AsyncClient` 全部 `async with`；libtv 监督进程「取消等待不杀」是有意设计（`executor.py:454-456`）并有注释；`account._fetch_headers` 是唯一漏点（L1）。 |
| 审计 | `retry` 与 `config.update` 有（`service.py:249`、`router.py:259-265`）；`cancel`、`drivers.refresh`、`call-authorization` 无（M4/M5/L7）。 |
| 契约 / 开放 API | `EXTRA_*` 三个常量的类型校验 + 「挂载失败必须启动失败」很扎实；缺口：运行期挂载不进 OpenAPI（M5 附注）、`channel_used` 恒空（M7）。 |

## 5. 测试缺口

- **提交闸门**：`tests/test_model_driver.py:299-322` 只覆盖「有 `external_id` → 要求确认」，没有 `external_id is None + submit_attempts=1` 的用例（H1）；`test_user_retry_exits.py:80-106` 的 model_driver 出口也只造了带 `external_id` 的行。
- **冲突分类**：`tests/test_submission_guard.py` 只断言「冲突会抛」，没有任何用例检查 `ReceiptConflict` 的 HTTP 语义（`possibly_delivered` 为 False）或「并发 handle_submit 后记录仍能拿到 external_id」（H2）。
- **台账覆盖面**：`tests/test_driver_submission_ledger.py` 的 `DRIVERS` 列表只含 agnes/agnes_video/bailian/grsai/grsai_video——**libtv 不在里面**（M2 因此不会被 CI 拦下）；也没有「grsai 快成功形态崩溃后能回填」的用例。
- **恢复**：`tests/test_submission_ledger_recovery.py` 全部用 `SubmissionReceipt` 手工造行，没有一条「驱动真的提交过、进程在 mark_submitted 前崩掉」的端到端用例。
- **重试顺序**：没有 `abandon` 抛错时的补偿断言（M1）。
- **GC**：`tests/test_workspace_gc.py:134-144` 把「`.locks/*.lock` 存在就跳过」固化成正向预期，却没有「该锁文件未被持有 → 应删除」的用例（M3）；也没有 libtv/百炼 两条真实链路的工作区样本。
- **取消**：只有 `md-sync-image`（无 `external_id`，根本不进 provider.cancel）的用例（`test_model_driver.py:187-210`）；5 个恒抛驱动零覆盖（M4）。
- **热刷新**：`tests/test_driver_refresh.py` 覆盖了新增/幂等/坏文件/缺 handler，但没有并发刷新、重复挂载、以及「刷新是否留审计」（M5）。
- **前缀契约**：`tests/test_driver_loader.py:24-79` 只测 name 的标识符规则，没有 id 前缀（M6）。
- **参数保留**：`test_desubtitle_storage.py` 绕开注入口直接构造 `GenerationRequest`，`archiveRunId`/`referenceKeys` 经 `resolve_params` 的丢失路径零覆盖（L8）。

## 6. 与架构报告的对应

- 「提交台账 = 防双计费唯一防线」：**部分成立**。台账自身的状态机成立（`kit/submission_guard.py` 的 docstring 与实现一致），但它只对 5 个驱动生效，且两条人工出口（retry 闸门、abandon 顺序）各自留了一个口子——因此这条不变量目前应表述为「台账 + 框架 `submit_attempts` + 驱动本地档案三道防线」，三者缺一即失效（H1/H2/M2/M3）。
- 01-generation H2（在途提交被恢复器/巡检判死，libtv 1650s > 900s）与 01-generation M1（轮询永久错误当瞬时）：修复落在 `generation.recovery`/`runner`，本模块只需保证「预算声明可被读到」——`generation/recovery.py:104-118` 读的是 provider 的 `submit_timeout_sec`，本模块的声明是齐的；但 `infra/driver_config.submit_budget_for` 目前全仓只有 agnes 声明了 IMAGE（`grep` 可核），VIDEO 侧完全依赖 provider 属性，属于**两条并行的预算口径**，建议在架构报告里合并成一条。
- 01-generation H2 的注释里提到「取消是假的：libtv/agnes_video 直接抛，runner 用 suppress 吞掉」：本模块侧确认为设计选择（M4 只说「表述与审计」不对，不主张假装取消成功），与 09-task H3 的「删除是唯一取消」是同一件事的三个视角。
- 09-task H2（`retry_task` 闸门只认 `external_id`）：**同类缺陷在本模块原样存在且未修**（H1），修复口径应完全对齐（`external_id or submit_attempts > 0`）。
- 09-task M1（`abandon` 排在 commit 之后）：**同类缺陷在本模块原样存在**（M1），且本模块还多一处「`abandon` 之后才 dispatch」。
- 09-task L5（批量删除无审计）：与本模块 M4/L7 同族——模块内审计口径不齐（retry 有、cancel/refresh 无）。
- 09-task H3 提到 `account._claimed_upstream_task_ids` 会因 `external_id` 行消失而把别人的单接回：本模块侧已确认 `libtv/account.py:541-556` 的正确性依赖「业务表 external_id 覆盖全部已认领任务」，这使 09-task H3 的墓碑问题对本模块也有直接后果（删除即从认领集合消失）。
- 架构报告未单列、本次新增的方向：驱动热刷新是一条**运行期代码执行通道**（M5），其权限模型（`model_driver:refresh`）与审计现状与 `config:write` 不对等，建议在架构层统一「可执行代码变更」的审计要求。

## 7. 未验证与开放问题

- **推测**：H2 的实际发生概率取决于队列的「至少一次」行为与部署实例数。本次只读代码，未跑多 worker 压测；`tests/test_coordination.py` 覆盖的是锁协调，不是同记录重复 `handle_submit`。
- **推测**：M3 的第一条（`.locks/*.lock` 永久残留）在真实部署里是否立刻生效，取决于 `REPLACEMENT_RUNS_ROOT` 是否每次发布重建、以及是否有运维脚本清 `.locks`。仓库内没有任何清理点；若部署侧手工清理，影响会退化为「偶发停摆」。
- **未验证**：`libtv/process.py` 的 `vendor_problem` 缓存以 `(mtime,size)` 为签名（`:258-266`），在 SMB/共享盘上 mtime 精度可能不足 1 秒——同一秒内替换 vendor 文件可能命中旧结论。未实测。
- **未验证**：grsai 在 200 响应里回 `status=failed/violation` 时上游是否已建单计费（`drivers/grsai.py:520-527` 断言「没受理、不会计费」并抛 4xx → 台账记 `rejected` → 允许自动重试）。若上游其实建了单，这条路径就是一处未被台账覆盖的重复计费口子，需要供应商账单实测。
- **未验证**：libtv 的 `submit_timeout_sec=1650` 与「upload 1500 + submit 100 + 50 余量」的算术在慢盘上是否够（两次解释器启动、`browser_online` 每账号 2s 探测、DB 抢占往返）。若不够，取消发生在 submit 阶段 ⇒ `run.json` 可能停在 `submitting`（比中途打断 POST 更危险）。建议按实测 P95 重算并留 ≥10% 余量。
- **开放**：`drivers/libtv.py:325-331` 的 `archiveRunId` 分支在替换链下线（P3）后已无生产方（`grep archiveRunId` 只有注释），是否保留历史数据兼容路径、还是直接删掉，需要产品/迁移侧确认。
- **开放**：`service.submit` 允许提交 `internal=True` 的模型（如 `libtv-subtitle-eraser`），但 `resolve_params` 会丢掉它需要的 `sourceUrl` ⇒ 经注入口提交必然 400「缺少源视频地址」。是否要在门面层直接拒绝 internal 模型，需要与 `core/ports/model_generation` 的契约一起定。