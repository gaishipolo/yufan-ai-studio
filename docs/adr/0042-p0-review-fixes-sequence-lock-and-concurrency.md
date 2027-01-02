# ADR-0042：P0 审查修复：K 序列回填、锁版本字段派生、并发不变量与输入边界

- 状态：**已接受**（2027-01-02，用户确认对 P0 审查发现的问题直接修复补测）
- 实现状态：**已实现**（2027-01-02，第 1–6 批 P0 收尾修复）
- 领域：creative · teardown
- 关联：ADR-0036（按段脚本与版本快照）、ADR-0037（规则 K / 送审单 Q）、ADR-0038（审稿单 P）、ADR-0039（制作单 W）、ADR-0040（成片 F）、ADR-0041（跨端消息/待办）

## 背景

- 第 1–6 批 P0 落地后做了一次整体审查，发现迁移种子、锁版本口径、并发写与前端边界上有一组会在真实使用中暴露的问题：
  - `e3b9a1c7d5f2` 插入了 K-0001..K-0012 种子规则但没初始化 `teardown_object_sequences` 的 K 行，之后新建/导入规则取号从 K-0001 起直接撞唯一约束。
  - 审稿单 P、制作单 W、成片 F 与谱系里的 `frameworkCode` 取自脚本主表最新值，脚本改结构后已锁版本的单据展示漂移。
  - Q 结果、P 关/批注/决定、W 建单在并发或旧页面快照下会互相覆盖：同一 Q 可以既被驳回又存在已建 P；同版本可建出两张在途 W；两人同时认领审稿单或同时改检查单会静默覆盖。
  - 前端拆解页引用到脚本/按报告生成骨架会把整份报告的对标塞进每一段、也不截断字段长度，超过后端上限整次 422；同段位 key 可重复导致批注错挂。
  - 列表处理完当前页后页码越界且 Pager 被 `totalPages > 1` 条件卸载无法回退；Q/P/W 写操作后跨单据查询 30s 内仍是旧数据；预检脚本下拉与成片回填制作单下拉只取前 100 条无搜索、失败显示为空。

## 决策

1. **K 序列**：`e3b9a1c7d5f2` 种子后直接写入 `teardown_object_sequences(kind='K', next_value=13)`；新增 append-only 修复迁移 `d2a6c9e4f1b7`（revises `c9e4f1a7d2b6`）对已升级库补 `max(现有 K 编号)+1`，已有行只增不减，`downgrade` 不删序列行。新库与旧库都从 K-0013 起。同一修复迁移还负责兼容已经标记到 `c9e4f1a7d2b6` 的旧库：检测 `teardown_review_orders` 缺 `version` 列则 `ADD COLUMN`（NOT NULL、`server_default '0'`），检测 `teardown_work_orders` 缺 `uq_teardown_work_orders_active_version` 则建同一部分唯一索引；新库由原地修正后的 `f4d2` / `a7c3` 直接建好，修复迁移检测到已存在即跳过。
2. **锁定版本单据一律从绑定版本派生字段**：`content_script_service.framework_code_of(raw)` 为公共算法，由 `version.segments` 派生（≤40 字符）；P、W（可派清单/摘要）、F（列表与谱系）、审稿单不再读脚本主表 `framework_code`。
3. **并发不变量**：
   - Q 结果：`record_submission_result` 改为条件 UPDATE（`WHERE id=? AND status='submitted'`），影响行数不为 1 即回滚并抛 `InvalidState`，杜绝同一 Q 既有驳回又有 P。
   - W：`create_work_order` 先 `SELECT ... FOR UPDATE` 锁脚本行；迁移 `a7c3e9f1d4b6` 加部分唯一索引 `uq_teardown_work_orders_active_version`（`version_id`，`WHERE status != 'cancelled'`，SQLite 与 PostgreSQL 同建），同版本只能有一张非取消制作单。
   - P：迁移 `f4d2b8c6a1e3` 给 `teardown_review_orders` 加 `version` 乐观锁列（`server_default '0'`）；认领用条件 UPDATE（`assignee_id` / `version`）原子抢占，检查单、批注、决定全部走 `_update_review_row` 乐观版本更新，版本不符回滚抛 `StateChanged`。不依赖 SQLite 会忽略的 `FOR UPDATE`。
4. **段位 key 唯一**：`_segments_json` 拒绝重复 key（400「段位不能重复」）；前端禁止重复添加并把已占用 key 从选项里过滤。
5. **对标上限与字段截断前后端对齐**：每段最多 10 条对标（`MAX_BENCHMARKS_PER_SEGMENT`），`label` ≤80、`itemTitle` ≤160；前端骨架/引用/选对标到上限截断或禁用并提示，后端原有校验保持兜底。
6. **分页越界**：列表页不再用 `totalPages > 1` 条件卸载 `Pager`；Pager 自身在 `safeTotal <= 1` 时返回 null，并在页码越界时回退到有效页，队列处理完最后一页也能自动回到上一页。
7. **跨单据查询失效**：Q 结果补失效 `['teardown','review-orders']`；P 决定补失效 `['teardown','work-orders']`；W 更新补失效 `workOrderKeys.eligible()`。
8. **长列表可搜索 + 失败态可见**：后端 `GET /api/v1/teardown/work-orders` 新增 `q`（编号或脚本标题，`escape_like` + `ilike escape='\\'`）；预检脚本下拉按标题 `q` 搜索、制作单回填按 `q` 搜索；加载失败显示 `ErrorState` 与重试入口（预检脚本、制作单下拉、制作单本单成片区），不再渲染成空数据。
9. **明确不做**：不改前六批 ADR 的结论与 P0 范围；已部署到生产前的迁移（e3b9/a7c3/f4d2）原地补齐，另用 `d2a6c9e4f1b7` 兼容已经升级过的开发/测试库。

## 否决的替代方案

- **在 `create_rule` 里查当前最大 K 编号再 +1 插入**：否决。并发导入仍会撞号，且删除/淘汰的编号会被复用；应与 S/P/W/F 一样走 `teardown_object_sequences` 统一序列。
- **给 P/W/F 增加 `framework_code` 快照列**：否决。需要额外迁移与回填，且上游字段本身可再由 `version.segments` 稳定派生，多存一份反而会出现新的漂移源。
- **只靠 `SELECT ... FOR UPDATE` 防并发**：否决。SQLite（开发、测试与队列场景）不支持行锁且会静默忽略，必须用条件 UPDATE / 部分唯一索引 / 乐观版本这类能在 SQLite 判别的约束兜底。
- **建单/认领前先查询再写（检查再赋值）**：否决。两步之间仍有竞态窗口，且无法覆盖旧页面快照回写；条件 UPDATE 与版本列把判定放进同一条 SQL。
- **前端只在前端截断、后端放宽上限**：否决。会改变 Q/W/F 接口契约并让旧数据/其他客户端绕过约束；保持后端校验，前端在构造载荷时主动对齐。
- **把 Pager 改成外部受控分页**：否决。Pager 已有越界回退逻辑，问题源于父页面条件卸载；去掉外层条件即可，改动面最小。

## 后果

- 正面：新库/旧库的 K 编号连续不撞号；P/W/F 展示与锁定版本一致；并发与旧快照写入被明确拒绝（`InvalidState` / `StateChanged` / Forbidden / 唯一约束），前端拿到失效缓存与错误态而不是空数据。
- 代价：审稿单写接口多一次版本比对，冲突时前端需要重新加载再操作；创建同版本在途 W 在并发下会得到唯一约束错误（由乐观版本/行锁提前挡住大多数情况）。
- 兼容：`d2a6c9e4f1b7` 按表/列/索引存在性逐项幂等补齐，对无表环境 no-op（创意服以外产品组合不建 teardown 表），`downgrade` 不回退（无法区分补齐结构是修复迁移还是新库原生建的）；`work-orders` 的 `q` 参数为可选，旧调用不受影响；迁移仅改未上生产的 e3b9/a7c3/f4d2 并新增修复迁移，生产当前仍在 `b7177b2a307d`。
- 验证：后端 `api/tests/test_migrations.py`（head `d2a6c9e4f1b7`、种子 K 序列=13、旧 `c9e4` 库删掉 K 序列/`version` 列/在途唯一索引后升 head 全部补齐并取出 K-0013）、`test_teardown_compliance.py`（并发旧快照驳回/通过均被拒）、`test_teardown_work_orders.py`（同版本在途唯一索引、`q` 搜索）、`test_teardown_review_orders.py`（并发认领仅一人成功、检查单乐观锁回滚）、`test_teardown_content_scripts.py`（重复段位 key）、`test_teardown_deliverables.py`（锁定版本 frameworkCode）；前端 `SegmentCard.test.tsx`、`ItemDetailPage.test.tsx`、`CompliancePage.test.tsx`、`ReviewsPage.test.tsx`、`teardown.queries.invalidation.test.tsx`；本机验证（2027-01-02）：后端 `ruff`、`mypy --platform win32 src`、`scripts/check_agents.py` 通过；迁移测试 24 项通过；全量 `pytest -q -n 4` 为 4707 passed / 19 skipped（`-n auto` 在负载高时出现 `test_db_queue` 的 `database is locked`、`test_password_offload` / `test_scheduler` 事件循环停顿、`test_teardown` 并发峰值等时序类偶发失败，这些用例单跑均通过、与本次改动无关）；前端 `apps/creative/studio` 跑 typecheck / lint / test（98 文件 912 项）/ build 全通过，`studio` 与 `apps/workbench/studio` 本轮无文件改动，仅跑 typecheck 与 lint 通过。
