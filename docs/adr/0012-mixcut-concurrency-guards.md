# ADR-0012：混剪并发守卫（提交容量 / 重复审片 / 批量通过）

- 状态：**已接受**（2026-12-14，用户批准「修明确缺陷 + 最小防护」：允许必要的锁与迁移，不做完整乐观锁协议）
- 领域：混剪工作台
- 关联：ADR-0007（取消与终态栅栏）、`mixcut_submit_locks` 迁移 `f4a1c8d70b29`；
  实现与测试报告 `.scratch/agent-reports/20261214-mixcut-fullchain-impl.md` §8

## 背景

三处并发缺陷在 2026-12-14 的全链路测试里被证据确认：

1. **提交容量先 count 再插入**：`_assert_render_capacity` 只查「当前 rendering 工单数」，
   50 个并发提交在同一窗口里都看到 0，一起通过单人在途上限（实测上限 2 时 50/50 成功）。
2. **同一剪辑可被重复审片**：`review_cut` 读后检查 `cut.status` 就入库，无行锁。
   两个审片人并发通过同一 cut 时，后到方在素材库 `uq_library_assets_source_key`
   上撞唯一约束；错误处理的日志又访问 flush 失败后过期的 ORM 属性，抛
   `PendingRollbackError`，把本应受控的 502 变成未处理异常。
3. **「审核全部」不检查工单状态**：非 `pending_review` 工单上调用批量通过返回 200
   空结果（上一批已按授权修为 409，本 ADR 一并记录语义）。

## 决策

### 1. 提交容量：每 owner 一行锁 + PG `SELECT ... FOR UPDATE`

- 新表 `mixcut_submit_locks(owner_id VARCHAR(32) PRIMARY KEY)`，无时间戳、无业务字段；
  锁行在 owner 首次提交时创建（upsert），长期保留、无需清理。
- `_assert_render_capacity` 在 `limit > 0` 时依次：
  1. `INSERT ... ON CONFLICT DO NOTHING`（PG/SQLite 方言分叉，复用
     `db/app_meta.py` 的 upsert 模式）确保锁行存在；
  2. `SELECT owner_id ... FOR UPDATE` 串行化同一 owner；
  3. 再执行原有 count 与上限比较。
- 锁在事务提交时释放：第二个事务拿到锁后能看到第一个已提交的 rendering 单，
  超过上限即 409（`MixcutRenderBusy`）。`exclude_order_id`（重试 / 驳回重做）语义不变。
- **SQLite 口径**：SQLite 忽略 `FOR UPDATE`（与 `service.py::_lock_projection_rows`
  一致），并发语义只在 PostgreSQL 上成立；SQLite 测试只保留顺序回归，并发证明必须
  用真实 PG 跑（`tests/test_mixcut_concurrency.py`，模块级 skipif）。

### 2. 重复审片：cut 行锁 + 状态复核

- `review_cut` 先用 `SELECT ... FOR UPDATE + populate_existing` 锁 cut 并重读状态；
  第二个事务等第一个提交后看到 `approved/discarded`，返回 409（`MixcutOrderState`），
  不再入库、不写第二条 `mixcut_reviews`。
- `approve_all` 的待审 cuts 查询按 `id` 升序 `FOR UPDATE`：与单条审片互斥，且多行
  锁顺序固定，避免死锁。
- `_approve_cut` 入口复核 `cut.status == pending_review`，作为两条路径（单条/批量）
  的最终防线；批量路径把它记为 `ok=false`，不 500。
- **错误路径加固**：`_approve_cut` 在入库前把 `order_id/cut_id` 预取为字符串。
  入库 flush 失败后 session 处于「必须 rollback」状态，再访问 ORM 属性会触发惰性
  刷新并抛 `PendingRollbackError`，把 502 语义盖成未处理异常。

### 3. 批量通过要求整单 `pending_review`

`approve_all` 在加载工单与权限检查后，若 `order.status != pending_review` 直接 409
（详情 `只有待审工单可以批量通过`）。单条审片仍按 cut 状态判断——渲染失败的工单里
残留的待审成片可以单条处理，这是刻意保留的差异。

### 4. 不引入的协议（及理由）

| 备选 | 不采纳的理由 |
|---|---|
| 审片 `expectedVersion` 乐观锁 | 需要改请求契约、前端与历史调用点；用户只批准最小防护 |
| `mixcut_reviews(cut_id, render_id)` 唯一约束 | reject→remake 后同一 cut 允许多次审片历史；唯一约束要处理历史空 `render_id`、迁移与 IntegrityError→409 翻译，改动面大于行锁 |
| `mixcut_orders.status` DB CHECK | CHECK 只能限定「值属于枚举」，无法表达状态转移；order/cut/render 共用状态字符串而合法子集不同；直接改库不在 API 威胁模型内 |
| PG advisory lock / 每单 slot 唯一约束 | advisory lock 仓库无先例、方言分叉大；slot 需要在所有终态清理，漏删会永久占位 |
| 帧级打点相关并发协议 | 功能不存在且与 `CONTEXT.md` 决策冲突，不在本轮范围 |

## 锁顺序与死锁

- `review_cut`（驳回重做）：cut → owner（容量校验）；`submit/retry/create`：owner →
  自家 draft cut 的 UPDATE。同一工单不可能同时是 draft 与 pending_review，锁集合不相交，
  不形成环。
- `approve_all` 只锁 cuts（按 id 升序），不取 owner 锁；`cancel` 锁 order；
  `worker.finalize` 锁 order+render；与上述路径无反向组合。
- 并发两个 `approve_all`：后到者在锁后可能看到 0 条待审，返回 200 + 空结果；
  不会重复审片。这是锁语义的自然结果，未额外加 409。

## 迁移与回滚

- 迁移 `f4a1c8d70b29_mixcut_submit_locks`：`down_revision = e7b3c9d41a52`，只建/删
  `mixcut_submit_locks`，无回填；可 `alembic downgrade -1`。锁行无业务数据，删除无影响。
- 代码回滚：移除 `_assert_render_capacity` 的锁段 → 恢复超卖竞态；移除 `review_cut`
  的 `FOR UPDATE` 与 `_approve_cut` 复核 → 恢复重复审片竞态（回归测试会红）。
- 旧代码不引用新表，迁移只加表，不影响已有进程启动。

## 后果

- 50 并发提交在上限 2 下恰好 2 成功 / 48 个 409；`limit=0` 时锁直接跳过，不误杀。
- 同一 cut 双人并发审片只成功一次，`mixcut_reviews` 恰好 1 条。
- 单条审片、批量通过、重做、取消、失败重试的现有行为不变；无契约/权限/前端改动。
- 每个 owner 一行锁记录，长期保留；运维无需清理。
