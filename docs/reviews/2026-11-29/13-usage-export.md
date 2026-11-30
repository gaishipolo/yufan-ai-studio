# 用量与导出深审（usage + export）

## 1. 范围与边界

- 审查单元 A：`api/src/modules/usage` 全部 5 个文件（726 行：`service.py` 398、`schema.py` 164、`router.py` 93、`permissions.py` 41、`__init__.py` 30）。
- 审查单元 B：`api/src/modules/export` 全部 11 个文件（1254 行：`service.py` 339、`sources.py` 258、`worker.py` 155、`router.py` 114、`schema.py` 89、`models.py` 70、`errors.py` 59、`maintenance.py` 52、`enums.py` 45、`dependencies.py` 38、`__init__.py` 35）。
- 只读核对（只按这两处消费方式判断，不重审其内部）：`core/ports/usage_metrics.py`（契约与共享纯函数）、`core/ports/export_sources.py`、`core/response.py`（`Page/PageParams`）、`core/serving.py`、`core/config.py`（导出上限）、`infra/storage/base.py`（`put/put_file/iter_chunks/local_path`）、`db/repository.py`、`db/base.py`。
- 被聚合表的正确性只核对过滤口径：`modules/task/models.py`（`derived_from_task_id` / `variant` / 无软删列）、`modules/image/models.py`（无软删列）、`modules/task/repository.py`（列表的派生过滤）、`modules/task/service.py:560-600`（派生任务如何落库）。两个 provider 实现（`modules/task/usage_provider.py`、`modules/image/usage_provider.py`）与 `modules/task/export_source.py` 是这两处唯一的真实 SQL，必须一并读。
- 测试阅读：`tests/test_usage_api.py`(468)、`tests/test_export.py`(546)。只作覆盖度参照。
- 未覆盖：前端日期选择器实际时区、队列驱动（memory/db）对 `idempotency_key` 的去重语义、生产库是否为 PostgreSQL（结论按默认 sqlite 写，PG 下差异已标注）。

## 2. 结论摘要

- 结构是干净的：`usage` 不认识任何业务表、`export` 只认注入口（`usage/service.py:132`、`export/service.py:53`），单向依赖成立；SQL 全部参数化；CSV 公式前缀与 BOM 处理有实现也有测试（`sources.py:74-91`、`test_export.py:444-477`）；导出 worker 的用户文案不泄原始异常（`worker.py:48-65`）。
- 但**口径**有两处真错：派生任务（去字幕）在用量与导出里被当成第二条生成，且派生行的 `duration_sec` 原样复制父任务（`task/service.py:579`），所以"已产出时长"是**精确翻倍**而不是近似重复（H1）；`avgDurationSec` 的分母混进了生图成功数，有任何生图成功这个数就无意义（M1）。
- 两个读接口都没有分页上界与聚合上界：`page` 只校验 `ge=1`（`core/response.py:57-60`），而明细实现是"每来源取 `offset+limit` 行再合并"（`usage/service.py:311-330`），深翻页是单请求内存放大器（H2）；总览把最长 366 天的全部任务行拉进 Python 聚合且无限流（H3）。
- 导出侧的时区是跨库不一致的真 bug：`since/until` 保留客户端偏移量直传数据库，sqlite 绑定会**静默丢掉 tzinfo**（已用 `sqlalchemy.dialects.sqlite.DATETIME().bind_processor` 实测），东八区用户的窗口整体偏 8 小时（M2）。
- 计数：**3 High / 7 Medium / 8 Low**。

## 3. 发现

### H1 派生任务（去字幕）被二次计入用量与导出：时长精确翻倍、模型榜多一个不存在的"模型"

- 证据：`api/src/modules/task/usage_provider.py:39-49`（`_conditions` 只有区间 + 作者）、`:58-75`（全列全行 select，无派生过滤）；`api/src/modules/task/export_source.py:60`（只有 `author_id`）；派生行的写入口 `api/src/modules/task/service.py:568-586`（`duration_sec=parent.duration_sec`、`reference_library_ids=[]`、模型名 `LibTV · 智能去字幕`）；列表侧的既有约定 `api/src/modules/task/repository.py:37`；模型注释明确要求"列表/统计必须显式排除派生任务"（`api/src/modules/task/models.py:72-79`）。
- 触发与后果：用户生成一条 5 秒视频后点"去字幕"→ `usage/overview` 的 `total +1`、`succeeded +1`、`quantity +1`、`durationSec +5`（原片 5 秒被算两次），`kind` 维度落进"文生视频"（派生行没有参考图），`model` 维度多出 `LibTV · 智能去字幕` 一行；`breakdown.share` 分母随之膨胀，`/usage/records` 与导出 CSV 里出现第二条 `subtitle_erased` 任务，与任务中心显示的条数不一致。这不是"近似重复"：`duration_sec` 是父任务的拷贝，重复量等于原片时长。
- 最小修复属主：`modules/task`（`usage_provider._conditions`、`export_source.fetch`）补 `VideoTask.derived_from_task_id.is_(None)`；若要统计去字幕，另立维度而不是混进主口径。与 09-task 的 M2 是同一处，本条补充"时长精确翻倍"的量化后果。
- 验证：造一条 `completed` 父任务 + 一条 `subtitle_erased` 派生行，断言 `aggregate_usage` 的 `total/quantity/duration_sec` 各只增 1/1/5，`model` 维度不含 `LibTV · 智能去字幕`，`fetch()` 只返回 1 行。
- **状态（2026-11-29）**：已修复。usage `_conditions` 与 export `fetch` 都补 `derived_from_task_id IS NULL`；回归用例覆盖总览、明细与导出。

### H2 `/usage/records` 的 `page` 无上界：一个查询参数就能把上百万行拉进进程

- 证据：`api/src/core/response.py:57-60`（`page: Query(ge=1)`，没有 `le`；`pageSize` 才有 `le=MAX_PAGE_SIZE`）、`api/src/modules/usage/service.py:308-330`（`limit=page_params.limit, offset=page_params.offset` 直接透传，`collected.extend(page.items)` 后本地排序切片）、`api/src/modules/task/usage_provider.py:115-116,142-143`（`fetch = offset + limit` 作为 SQL `LIMIT`）、`api/src/modules/image/usage_provider.py:116-117,143-144`（同）。
- 触发与后果：`GET /usage/records?page=100000&pageSize=100&start=2025-12-01` → offset≈10^7，每个来源执行 `LIMIT 10^7` 并把结果全部 ORM 化、再 `extend` 进同一个 list、再 `sort`。单请求内存可达数 GB，进程被 OOM；即便不 OOM，响应时间也与页深线性增长。`usage:read` 是"看自己用量"的普通权限，不是管理权限，普通账号即可触发（跨来源时两倍放大）。设计上"每来源取前 offset+limit 再合并"本身是正确算法（保证跨来源页不重叠），缺的是 offset 上限。
- 最小修复属主：`core/response.py`（给 `page` 一个上界，或 `usage` 单独用带 `le` 的参数）+ `usage/service.py`（超过阈值改用游标：`before_created_at` 而非 offset）。
- 验证：`page=100000` 应返回 400 或走游标分支；现有 `test_records_merge_sources_and_paginate`（`test_usage_api.py:417-454`）只翻到第 2 页，覆盖不到这条边界。
- **状态（2026-11-29）**：已修复。usage 明细对 `offset > 10_000` 直接 400，要求缩小时间范围；回归用例已补。

### H3 总览把 366 天全部任务行拉进 Python 聚合，且接口无限流

- 证据：`api/src/modules/usage/service.py:70-87`（区间上限 366 天）、`:128-144`（`for ... await provider.aggregate(query)` 串行，无缓存）；`api/src/modules/task/usage_provider.py:58-75`（`select(11 列).where(...)` 无 `LIMIT`、无 `GROUP BY`，全量 `.all()`）；`api/src/modules/image/usage_provider.py:59-77`（同，且额外把全部 `owner_id` 传给 `user_names`）；`api/src/modules/usage/router.py:67-77`（没有任何 `rate_limit`）。
- 触发与后果：一个高产用户（或持有 `usage:read:all` 的管理员）把区间拉到一年 → 一年内全部任务行被 Python 逐行 `classify_status`/分桶；按 11 列 × 10^5~10^6 行估算，单次请求数百 MB 到 GB 级对象分配，耗时秒级到十秒级。`share` 的分母、趋势、模板矩阵都在这一次请求里算完，刷新一次就重算一次，没有缓存也没有并发保护；多个用户同时打开看板即可拖垮 API 进程（与导出 worker 同类风险，见 M5）。
- 最小修复属主：`provider` 侧把 `total/succeeded/quantity/duration_sec` 下推成 SQL `GROUP BY`（`created_at` 桶 + 状态 + 模型 + 模板），Python 只做合并；在完成下推前，至少给 `usage/overview` 挂 `rate_limit` 并对 `scope=all + 区间>90 天` 做限制。
- 验证：构造 5 万行数据，测量 `overview` 的峰值内存与耗时；断言改造后 provider 发出的 SQL 含 `GROUP BY` 或返回行数不随总行数线性增长。
- **状态（2026-11-29）**：已修复。两个 provider 的 `aggregate_usage` 改为 SQL `GROUP BY`（日桶 × 状态 × 模型 × 生成方式 × 作者 × 模板），Python 只合并分组行；`UsageRow.attempts` 承载组内条数。overview/records 仍保留限流与 5 万组上限。

### M1 `avgDurationSec` 的分母含生图成功数：有生图时"平均视频时长"被稀释

- 证据：`api/src/modules/usage/service.py:154-189`（`duration_sec` 只由视频贡献，`:187` 却是 `duration_sec / succeeded`，而 `succeeded` 是两来源相加，`:159`）；字段语义 `api/src/modules/usage/schema.py:84`（"平均单条视频时长"）；生图成功也计入 `succeeded`（`core/ports/usage_metrics.py:314-317`）。
- 触发与后果：区间内 1 条 10 秒视频成功 + 9 张图成功 → `avgDurationSec = 10/10 = 1.0`，而真实平均是 10 秒。用户据此判断"视频变短了"，运营据此做容量估算都会错；生图占比越高偏差越大，全是生图时该字段恒为 0 却仍有 `succeeded>0`。
- 最小修复属主：`usage/service.py`——按来源分别算平均（`sources[]` 里已有视频侧的 `durationSec`/`succeeded`），顶层 `avgDurationSec` 只用视频来源的 `duration_sec / succeeded`，或改名为"每成功产出平均时长"并在 schema 写明。
- 验证：单测 1 视频 + N 生图（N=1,9），断言 `avgDurationSec == 10`；现有 `test_failed_records_do_not_count_toward_output`（`test_usage_api.py:276-294`）只覆盖全失败，覆盖不到混合来源。
- **状态（2026-11-29）**：已修复。`avgDurationSec` 的分母只用视频来源的 `succeeded`，生图成功不再稀释；回归用例已补。

### M2 导出时间参数保留客户端偏移量：sqlite 丢 tzinfo，窗口整体偏移

- 证据：`api/src/modules/export/schema.py:17-31`（`since`/`until` 是 `datetime`，接受带偏移量的 ISO 串）、`api/src/modules/export/sources.py:50-67`（`normalize_params` 只做 `isoformat()`，不归一 UTC）、`:202-210`（`_as_datetime` 返回带偏移的 datetime 原样进 where）；`api/src/modules/task/export_source.py:70-76`、`api/src/modules/export/sources.py:174-181` 直接用它比较 `created_at`；列类型 `DateTime(timezone=True)`（`db/base.py:54-59`），默认库是 sqlite（`core/config.py:100`）。
- 触发与后果：前端传 `since=2026-11-01T00:00:00+08:00` 时，SQLAlchemy 的 sqlite `DATETIME` 绑定把值格式化成 `'2026-11-01 00:00:00.000000'`（**已实测**：`sqlalchemy.dialects.sqlite.DATETIME().bind_processor(None)` 对 `+08:00` 与 `UTC` 输出同一串），而库里的 `created_at` 是 UTC 墙钟 → 实际过滤窗口比用户选的早 8 小时开始、早 8 小时结束，边界当天的任务被少导/多导。同一份 params 在 PostgreSQL(`timestamptz`) 下结果正确，于是"开发环境对、生产环境错"或反之，且没有任何报错。
- 最小修复属主：`modules/export/sources.py::normalize_params`——把 `datetime` 一律 `astimezone(UTC)` 后再 `isoformat()`（非法/无 tz 的按 UTC 解释并在 schema 里写明），与 `core/ports/usage_metrics.as_utc` 同一口径。
- 验证：单测传 `since=...+08:00`，断言落库 params 为 `...+00:00`，且 `fetch()` 的 where 参数是 UTC；再断言同一参数下 sqlite 与 PG 的导出首行一致（PG 用例可标记 skip）。
- **状态（2026-11-29）**：已修复。`normalize_params` 把 datetime 一律归一 UTC（naive 按 UTC）再落库；两个源的 `_as_datetime` 对旧行/偏移串同样归一到 UTC。回归覆盖落库值、同刻不同偏移去重、两源比较参数。

### M3 worker 成功路径不复核状态：被判定超时/被删除的导出会"死而复生"或把异常抛给队列

- 证据：`api/src/modules/export/worker.py:94-103`（只在**入口**判一次 `ACTIVE_STATUSES`，之后无条件 `status=RUNNING` 并提交）、`:120-130`（写盘成功后无条件 `status=SUCCEEDED`，没有 `WHERE status='running'`）；`api/src/modules/export/service.py:283-301`（`fail_stale` 用一条 UPDATE 把 `running` 改成 `failed`）；`api/src/modules/export/service.py:185-198`（`delete` 只拦 `RUNNING`，`QUEUED` 可删）。
- 触发与后果：(a) 导出跑了 900 秒以上（`export_stale_after_sec=900`，`core/config.py:409`；`BUILD_TIMEOUT_SEC=600` 只在队列实现真的执行 timeout 时生效）→ 巡检置 `failed` 并给用户"超时"文案，worker 随后提交 `succeeded`：用户看到"失败→成功"的翻转，而这正是 `fail_stale` 注释（`service.py:274-277`）声称已修掉的那类矛盾，只是把"读后写"挪到了 worker 侧。(b) 用户在 worker `repo.get()` 之后、`commit(RUNNING)` 之前删除记录 → worker 的 ORM UPDATE 命中 0 行抛 `StaleDataError`，该异常发生在 try 块之外（`:105` 才开始 try），直接抛给队列；对象存储里可能已留下无主产物（若删除发生在 `put` 之后）。
- 最小修复属主：`modules/export/worker.py`——成功落库用条件更新（`UPDATE exports SET status='succeeded' ... WHERE id=:id AND status='running'`，rowcount=0 则清理已写对象并退出），并把 `RUNNING` 的提交也纳入同一条守卫；`delete` 对 `QUEUED` 也走"取消 + 留证"。
- 验证：构造 `started_at` 早于 cutoff 的 running 行，先跑 `fail_stale` 再跑 `build_export`，断言最终状态是 `failed` 且没有产物 key；另用并发用例在 `get` 与 `commit` 之间删行，断言不抛 `StaleDataError`。
- **状态（2026-11-29）**：已修复。领取改为 `WHERE status='queued'` 条件 UPDATE；成功与失败写回都带 `status='running'` 谓词。写回落败时清掉已写产物并记 `abandoned`，记录被删也不再向队列抛 `StaleDataError`。回归覆盖「巡检中途判死」与「构建中被删」。

### M4 导出判重是 TOCTOU，且注释宣称的"入队幂等去重"并不成立

- 证据：`api/src/modules/export/service.py:140`（先 `_reject_duplicate`）、`:319-336`（先 `select` 活跃行再在 Python 比 `params`，无唯一约束）、`api/src/modules/export/models.py:65-70`（只有 `owner_created` / `status_expires` 两个索引，没有 `(requested_by, data_source, params)` 唯一约束）；`service.py:158`（`idempotency_key=f"export:{record.id}"`，`record.id` 每条都不同，因此只保证"同一条记录被重投一次"，不保证"同参数不建第二条"）。
- 触发与后果：连点两次（或前端重试）并发到达：两个请求都在对方 commit 前读到"无活跃行" → 两条 `queued` + 两个 build job → 同一用户对同一份 100k 行数据跑两遍，worker 是共享进程，直接放大 M5 的内存压力；`test_same_params_twice_is_409`（`test_export.py:79-83`）是串行用例，覆盖不到这个窗口。另外 `idempotency_key` 含 record.id 使 "真正的去重靠入队" 这句注释（`errors.py` `ExportBusy` docstring）成为错误承诺。
- 最小修复属主：`modules/export`——加"活跃导出"唯一索引（如 `(requested_by, data_source, params_digest)` 上的部分唯一索引，`status IN ('queued','running')`），或改为事务内 `SELECT ... FOR UPDATE` + 应用级互斥；把 `idempotency_key` 改成 `export:{user}:{source}:{digest}`。
- 验证：并发两个相同参数的 `POST /exports`，断言恰好一个 202 一个 409；断言队列里只有一个 `export.build`。
- **状态（2026-11-29）**：已修复。`exports.params_digest` + 活跃状态部分唯一索引；建记录撞索引返回 `ExportBusy`（409）。回归覆盖「绕过应用层判重仍只有一条」。

### M5 导出仍是"整份进内存"：rows 全量 + 全量 bytes，Storage 已提供流式能力却未用

- 证据：`api/src/modules/export/worker.py:107-121`（`rows = await source.fetch(...)` 全部物化 → `render_csv` 返回整个 `bytes` → `storage.put(key, payload, "text/csv")`）；`api/src/modules/export/sources.py:111-137`（`BytesIO` 累积整份输出，`max_bytes` 只在超限时才熔断）；`api/src/infra/storage/base.py:91-100`（`put_file` 从本地文件写入，避免整块读入）、`:118-121`（`iter_chunks` 按块读）。
- 触发与后果：`export_max_rows=100_000`、`export_max_bytes=64MiB`（`core/config.py:398-402`）。峰值内存 ≈ rows（10 列 × 10 万，含 `error_message`/`title` 长文本）+ 最多 64MiB 的 `BytesIO` + 编码中间量。同时跑 3 个导出即可吃掉数百 MB；worker 与其它模块共享进程，OOM 时被带走的不是导出而是整批 job。`test_render_csv_keeps_peak_memory_close_to_the_output_size`（`test_export.py:141`）只测了 `render_csv` 内部不再多一份 str 副本，没测 `rows` 这一侧。
- 最小修复属主：`modules/export`——把 `render_csv` 改成写入临时文件（或 `put_file`），数据源提供 `fetch_iter`（分页/游标）逐块渲染；字节上限在写入过程中累计。
- 验证：以 10 万行造数据，`tracemalloc` 峰值应随 `chunk` 而非总行数增长；断言最终 CSV 行数与 `row_count` 一致。
- **状态（2026-11-30）**：已修复。内置数据源提供 `iter_rows`（SQLAlchemy `stream`），worker 逐行写临时文件后 `put_file`；rows 与 bytes 都不再整份常驻。无 `iter_rows` 的第三方源仍回退到列表协议。

### M6 100k 行上限是静默截断：用户拿到"看起来完整"的半个文件

- 证据：`api/src/modules/task/export_source.py:80-82`（`order_by(...).limit(limit)`）、`:97-111`（`row_count = len(rows)`）；`worker.py:111`（`limit=settings.export_max_rows`）、`:126`（`row_count=len(rows)`）；`ExportOut` 没有任何 `truncated`/`totalRows` 字段（`export/schema.py:41-55`）。
- 触发与后果：有一年 30 万条任务的用户导出"全部"，得到按时间倒序的**最新** 10 万行，文件中没有任何标记；`rowCount=100000` 与"刚好 10 万"无法区分。用户据此做对账/结算会静默丢数据。契约文档里 `params` 的语义是"筛选条件"，用户合理认为结果是全量。
- 最小修复属主：`modules/export`——`ExportSource.fetch` 返回 `(rows, truncated, total)`，或至少 `fetch(limit+1)` 多取一行来判断是否截断，把 `truncated=true` 透出到 `ExportOut` 并在前端提示"请缩小筛选范围"。
- 验证：造 `limit+1` 行，断言 `truncated` 为真；造 `limit` 行时断言为假。
- **状态（2026-11-29）**：已修复（选择「明确失败」而非透出 truncated）。worker 取 `export_max_rows + 1` 行识别截断，超限抛 `ExportTooLarge`，用户收到「导出内容过大」的失败提示，拿不到少了尾巴却看似完整的 CSV。回归用假源锁定 `limit+1` 下推与失败落库。

### M7 构建期不复核数据源权限：撤销授权后仍会导出审计全量

- 证据：`api/src/modules/export/sources.py:240-250`（`lookup_source` 明确"不判权限（worker 用：权限在受理时已经判过）"）；`worker.py:106` 只调 `lookup_source`；受理侧才有 `resolve_source`（`service.py:137`）；`audit_events` 源要求 `export:read:audit`（`sources.py:157`）。
- 触发与后果：有 `export:read:audit` 的用户创建一份 `audit_events` 导出（排队 10 分钟）→ 期间被撤销该权限（离职流程、误授权回收）→ worker 仍按 `requested_by` 导出全量审计（含他人行为、`target_id`、`detail`）并落盘到该用户可下载的位置，窗口内权限回收不生效。同理 `tasks` 源在"账号被禁用"后仍出文件。
- 最小修复属主：`modules/export/worker.py`——构建前用 `resolve_source(source_name, actor)` 复核（需要按 `requested_by` 重新取 actor 的权限快照），失败即 `failed` + 用户文案"没有导出该数据的权限"。
- 验证：建审计导出 → 删除该用户的 `export:read:audit` → 跑 worker，断言 `status=failed` 且 `object_key` 为空。
- **状态（2026-11-29）**：已修复。新增 `permission-directory` 注入口；导出 worker 构建前按 `requested_by` 复核权限/停用，失败即 `failed` 且不写产物。回归覆盖「撤权后失败」。

### L1 生图明细的 `ownerName` 恒为空，与总览不一致

- 证据：`api/src/modules/image/usage_provider.py:147-159`（`records()` 里 `owner_name=""`，且没查目录）、对照 `:76-88`（`aggregate()` 调 `user_names` 补齐）。
- 触发与后果：`scope=all` 下"全部成员"明细表里生图行的使用人列永远空白（前端只能退化成显示 id 或缺列），而同页顶部的"按使用人"构成却有名字；用户会以为是数据缺失。
- 最小修复属主：`modules/image/usage_provider.py`——`records()` 内对当页 `owner_id` 调一次 `user_names`。
- 验证：断言 `scope=all` 下生图明细 `ownerName` 非空。
- **状态（2026-11-29）**：已修复。`read_usage_records` 对当页 owner 调 `user_names` 补名字；回归断言生图行 `ownerName` 非空。

### L2 区间超 366 天被静默裁剪，没有"已截断"信号

- 证据：`api/src/modules/usage/service.py:81-87`（只把 `start` 抬到 `end-365`）；响应只回显 `summary.start/end`（`schema.py:73-74`）。
- 触发与后果：用户选"近两年"，折线只画一年；响应里的 `start` 确实变了，但前端按自己选的区间画坐标轴时会显示"后半段没数据"，而没有任何提示字段说明是服务端裁剪。
- 最小修复属主：`modules/usage/schema.py` + `service.py`——`summary` 增加 `clamped: bool`（或返回 400 并给出上限）。
- 验证：`start=2024-01-01&end=2026-01-01` 断言 `clamped=true`。
- **状态（2026-11-29）**：已修复。`summary` 新增 `clamped`，前端据此提示区间被截断；回归覆盖超限与正常两档。

### L3 导出筛选参数不校验：`status` 是自由字符串、`since>until` 返回空文件

- 证据：`api/src/modules/export/schema.py:18-19`（`status: str | None`，无枚举）；`task/export_source.py:62-64`（直接等值比较）；`since/until` 无先后校验（`:70-76`）；测试自己就用了任务表里不存在的 `"succeeded"`（`test_export.py:89`，`TaskStatus` 只有 queued/running/completed/failed，见 `task/enums.py:31-35`）。
- 触发与后果：传 `status=succeeded`（前端更自然的写法）→ 0 行、`succeeded` 状态导出成功、文件只有表头；`since>until` 同样 0 行。用户无法区分"确实没有数据"和"筛错了"。
- 最小修复属主：`modules/export`——`status` 收成枚举（或按源校验取值），`since>until` 在 `create` 时 400；响应里回显 `appliedParams`（schema docstring 承诺过但当前 `ExportOut` 没有该字段）。
- 验证：`status=succeeded` 返回 422/400；`since>until` 返回 400。
- **状态（2026-11-29）**：已修复。`since >= until` 在 schema 层 422（含 naive/aware 归一）；`status` 在入口收成任务词表（queued/running/completed/failed），拼错直接 422，不再生成只有表头的「成功」文件。`appliedParams` 回显仍未加。

### L4 远端驱动下载丢文件名

- 证据：`api/src/modules/export/service.py:116`（`filename=f"{data_source}-{record.id}.csv"`）、`:126-127`（远端分支 `Served(url=...)` 不传 `filename`）；`core/serving.py:120-127`（`url` 分支只用 `self.url`，注释承认远端由存储自带 disposition）。
- 触发与后果：S3/MinIO 部署下浏览器保存的文件名是对象 key 的尾段（`<uuid>.csv`），用户几个导出分不清哪个是哪个。
- 最小修复属主：`modules/export/service.py`——远端分支签发时带 `response-content-disposition`（`presigned_download_url` 加参数）或统一走 `Served.stream()`。
- 验证：远端驱动下断言 307 的 URL 含期望文件名。
- **状态（2026-11-29）**：已修复。`presigned_download_url` 增加 `filename`，S3 写入 `response-content-disposition`；本地/远端两条下载都带业务文件名。

### L5 CSV 公式前缀仍有边角（**部分为推测**）

- 证据：`api/src/modules/export/sources.py:74-91`（只判首字符 `= + @ \t \r`，`-` 按数字判别）。
- 触发与后果：以 `\n` 开头的值未被加前缀（OWASP 列表只到 tab/CR，实际 Excel 对 LF 是否触发未验证——**推测**）；审计源的 `detail` 是整段 JSON 文本，原样落一格（`sources.py:186-196`），虽以 `{` 开头不构成公式，但下游按 CSV 解析时是一段 Python/JSON 混合文本，与契约"嵌套结构自己压平"（`core/ports/export_sources.py:27-28`）不符。
- 最小修复属主：`modules/export/sources.py`（补 `\n`；`detail` 明确 `json.dumps` 后再入格）。
- 验证：单测覆盖 `\n` 开头与 `detail` 列内容。
- **状态（2026-11-29）**：已修复。`_cell` 前缀集合补 `
`；审计 `detail` 本就是 JSON 文本入格；单测钉住。

### L6 回收任务单轮 200 条、无审计

- 证据：`api/src/modules/export/service.py:228-260`（`limit=200`、`logger.warning`，无 `audit.record`）。
- 触发与后果：产物到期集中在同一小时（批量创建）时，每小时只能回收 200 条，超出部分继续可下载——与 `export_ttl_hours=168` 的承诺不一致；字节被删这件事只进日志，事后无法回答"谁的文件什么时候被删了"。
- 最小修复属主：`modules/export/service.py`——循环直到扫空或加 `export.reclaim` 频率；删除动作写一条系统审计。
- 验证：造 250 条到期行，断言两轮内全部 `expired`。
- **状态（2026-11-29）**：已修复。周期任务单次调用内按 200/页翻页（上限 50 页），扫到不足一页或整页都删不掉才停；`export.reclaim` 审计与日志早已存在，统计改为累计值。

### L7 总览串行取多来源，跨来源不是同一快照

- 证据：`api/src/modules/usage/service.py:131-133`（`for ... await` 顺序执行，各自开 session）；`:121-126` 的 docstring 声称"避免三份数据来自三个不同时刻"。
- 触发与后果：视频来源先查、生图后查，两者之间有新任务落库时，`summary.total` 与 `sources[]` 的分项仍然自洽（同一份 aggregate 内），但**跨来源**的总数会包含"视频查完之后才出现"的生图；频率低、影响小，但注释的承诺大于实现。串行也把首屏延迟相加（可 `asyncio.gather`）。
- 最小修复属主：`modules/usage/service.py`——`gather` 并收敛注释口径（或给文档加"每来源一个快照"）。
- 验证：在 provider 里插桩延迟，断言并发执行；注释按实际语义修正。
- **状态（2026-11-30）**：已修复。各来源 `asyncio.gather` 并发取数；「跨来源非同一快照」是只读聚合的固有事实，注释已写明。

### L8 `usage:read:all` 不蕴含 `usage:read`：只授 all 的角色整页 403

- 证据：`api/src/modules/usage/router.py:35-44`（依赖固定 `require("usage:read")`）、`permissions.py:31-38`（两个码并列，未声明蕴含关系）。
- 触发与后果：按 `usage/permissions.py:8-10` 的设计意图"管理视角"给运维只勾 `usage:read:all` 时，`/usage/overview` 仍 403——权限点文案说的能力拿不到，且报错是"缺少 usage:read"，配置界面看不出该勾两个。
- 最小修复属主：`modules/usage/permissions.py` + `router.py`——声明 `READ_ALL` 蕴含 `READ`（或依赖改 `require_any`）。
- 验证：造只有 `usage:read:all` 的用户，断言 200 且 `scope=all` 生效。
- **状态（2026-11-29）**：已修复。看板依赖改为 `require(usage:read, usage:read:all, mode=any)`；回归覆盖只授 all 的账号。

## 4. 健壮性检查表

| 项 | 结论 | 证据 |
|---|---|---|
| SQL 注入 | 通过：全部参数化，无字符串拼 SQL；排序字段是硬编码 | `task/usage_provider.py:59-75`、`export_source.py:60-82`、`export/sources.py:167-183` |
| 权限/范围 | `mine` 强制按 actor 过滤，`all` 需 `usage:read:all` 且越权降级不 403；导出只看自己的行，他人记录 404 而非 403 | `usage/service.py:58-68`、`task/usage_provider.py:47-49`、`export/service.py:312-317` |
| 统计口径 | `total`=尝试、`quantity/duration` 只计成功；**派生任务未排除（H1）**、**平均时长分母错（M1）** | `core/ports/usage_metrics.py:284-390`、`usage/service.py:184-187` |
| 时间语义 | 看板按 UTC 自然日闭区间，文档一致；**导出偏移量直传（M2）**；看板无"裁剪"标志（L2） | `usage/service.py:70-87`、`export/sources.py:50-67` |
| 分页/total 一致性 | 合并后重排再切页，算法正确（跨来源取前 offset+limit）；total 来自各源 `count(*)`；**page 无上界（H2）** | `usage/service.py:329-348`、`core/response.py:57-71` |
| 并发/事务 | 导出"先 commit 后 enqueue"正确，失败有补偿；**成功写入无条件（M3）**、**判重 TOCTOU（M4）** | `export/service.py:148-169`、`export/worker.py:120-130` |
| CSV 安全 | BOM、CRLF、`= + @ \t \r` 与 `-` 判别均实现且有测试；`\n` 与前导空白未覆盖（L5，推测） | `export/sources.py:74-137`、`test_export.py:444-486` |
| 内存/流式 | `render_csv` 内部已避免双份 str；**rows 与最终 bytes 仍全量常驻（M5）**、**深翻页放大（H2）**；Storage 已有 `put_file`/`iter_chunks` 未用 | `export/worker.py:107-121`、`infra/storage/base.py:91-121` |
| 错误路径 | worker 吞异常置 failed 并发指标；对外只给用户文案，traceback 只进日志；下载区分 409/410/404 | `export/worker.py:48-65,134-145`、`export/service.py:100-127` |
| 无原始密钥 | 导出列不含 prompt/凭据；`error_message` 可能带上游文本（用户自己的数据，非平台密钥）；异常不直出 | `task/export_source.py:37-48`、`export/worker.py:60-65` |
| 审计 | create/download/delete 均记录且旁路容错；回收无审计（L6） | `export/service.py:209-223` |
| 依赖方向 | 成立：usage 只认 port，export 只认 `export_sources` | `usage/service.py:132`、`export/sources.py:240-250` |

## 5. 测试缺口

- 无派生任务用例：`test_usage_api.py` 全部 11 个用例都没有 `derived_from_task_id`（H1 的直接原因）；`test_export.py` 也没有"父任务 + 去字幕"的导出断言。
- 无 `granularity=week` 用例：周桶跨区间起点（`_bucket_keys` 回退到周一，`usage/service.py:376-382`）与跨年周（ISO 周）都未覆盖。
- 无混合来源的 `avgDurationSec` 断言（M1）；现有只测全失败的分母为 0。
- 分页只翻 2 页、共 4 条（`test_usage_api.py:417-454`）：`total` 与跨页不重复成立，但深页、`pageSize` 上限、`page` 上限（H2）都没有边界用例。
- 导出时间参数全用默认（无 `since/until`）：偏移量、naive 输入、`since>until`（M2/L3）无覆盖；也没有 sqlite/PG 双驱动的同一断言。
- 判重只有串行用例（`test_export.py:79-83`），无并发窗口（M4）。
- 无"超 100k 行截断"用例（M6）；无"撤权后 worker"用例（M7）。
- worker 状态翻转（`fail_stale` → 成功提交，M3）只测了 `fail_stale` 本身（`test_export.py:489-546`），没测 worker 之后的行为。
- `image` 明细 `ownerName`、远端下载文件名（L1/L4）无断言。

## 6. 与架构报告的对应

- `docs/ARCHITECTURE.md:137` 只登记了 `core/ports/template_usage.py`，没有登记 `core/ports/usage_metrics.py` 与 `core/ports/export_sources.py` 这两个注入口；而本单元的能力完全建立在这两个 port 上，架构文档与代码已有漂移（建议补两条）。
- `docs/ARCHITECTURE.md:490-491`、`:508` 仍把 `modules/usage` / `pages/usage` 描述为"骨架占位"，而本单元后端已是完整实现（总览/明细/模板矩阵），文档落后于代码。
- 09-task 报告 M2 已记录"用量与导出没有派生过滤"，本单元 H1 是同一处的量化确认（时长精确翻倍、`kind`/`model` 维度污染），修复属主在 `modules/task`，两处不要各改一半。
- 09-task H3 提到"删除是唯一的取消"，对用量有连带影响：硬删除（`task/service.py:790-810`）会让历史区间的 `total` 在删除后变小，看板数字不再可复现；这是"只读聚合 + 硬删除"的结构性后果，不在本单元修，但应在文档里写明"看板是当前行快照，不是账单"。

## 7. 未验证与开放问题

- 生产是否使用 PostgreSQL：M2 的"整体偏移 8 小时"只在 sqlite 成立（已实测绑定行为）；PG `timestamptz` 下该问题消失，但"naive 输入按 UTC 解释"仍需明确（`export/sources.py:_as_datetime` 对无 tz 的串直接 `fromisoformat`）。
- 队列驱动对 `idempotency_key` 的实现（memory 队列是否真的去重、db 队列的抢占语义）未读；M4 的"队列里只有一个 build job"依赖这一点。
- 前端日期选择器的时区：看板把 `start/end` 当 UTC 自然日（`usage/service.py:75-87`），东八区用户在本地 00:00-08:00 看到"今天"的数据缺失。若产品期望"本地日"，这是口径问题而非实现问题，需产品确认后统一（并写进 OpenAPI 描述）。
- 派生任务是否应当作为"一次生成"计入成本：如果未来按用量计费，H1 的翻倍会直接变成账单翻倍，建议在修复前先明确"去字幕是否计费"。
- `usage:read:all` 与 `usage:read` 的蕴含关系是否由角色系统自动补齐（L8）：未读 `core/permissions.py` 的角色展开逻辑，按"未声明"记录。
- `render_csv` 的 `max_bytes` 在单行超大时只会在写完该行后熔断，峰值略超上限；是否可接受取决于部署内存预算，未量化。
- 导出 CSV 的列集合（`task/export_source.py:37-48`）不含 `prompt`、`model_id`、`template_key`，是否满足业务对账需求未确认；`image` 模块**没有注册导出源**（`grep register_export_source` 只有 task），而 `core/ports/export_sources.py` 文档举例"生图历史"可导出——能力缺口，需产品确认是遗漏还是有意。