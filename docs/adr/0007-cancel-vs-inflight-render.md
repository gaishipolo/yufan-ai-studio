# ADR-0007：取消与在飞渲染的终态栅栏

- 状态：**已接受**（2026-12-09，用户批准「取消晚到返回 409」）
- 领域：混剪工作台
- 关联：ADR-0001～0006（渲染链路）；`20261209-mixcut-cancel-fix-plan.md`

## 背景

渲染是后台 job，可能跑数十秒。用户在产品为 `rendering` 时点「取消」，cancel
会把 order/render/cut 置为 `discarded` 并删除当时可见的临时文件。但 worker 在渲染
完成后**无条件**把终态写回（`succeeded` / `pending_review` / `failed`），既没有重新
检查订单是否已被取消，cancel 也没有行锁阻止这一写入。结果：取消后订单「复活」成
待审，7.5MB 临时文件无人删除（edge smoke §2 实测）。

## 决策

1. **取消与在飞渲染串行化**：cancel 开头 `SELECT ... FOR UPDATE` 锁 order；
   worker 的终态写入（成功/失败统一 `finalize`）也在新事务里锁同一行 order + render。
2. **取消先到 → 丢弃结果**：finalize 重读后若 `order.status == discarded` 或
   `render.status != rendering`，回滚、**立即删除本次已上传的 temp_key**、不写任何终态。
3. **渲染先完成 → 取消 409**：cancel 拿到锁后若状态已是 `pending_review` /
   `completed` / `failed` / `discarded`，返回 409（`MixcutOrderState`），不改状态、
   不删成片。
4. **状态不回退**：一旦进入终态（cancelled / pending_review / failed），后续晚到
   的写入一律被栅栏拒绝；失败终态同样受保护（取消后不得写 failed）。
5. **早检查**：worker 抢到 job 后若 order/render 已不是 rendering，直接 return，
   不跑 ffmpeg。
6. **临时文件规则**：成功上传后只有 finalize 成功才保留 `temp_key`；被取消丢弃时
   立即删除；删除失败不阻断（24h GC 兜底）。

## 备选与不采纳

| 备选 | 不采纳的理由 |
|---|---|
| 方案 B：条件 UPDATE（WHERE status='rendering' AND order!=discarded） | render/cut/order 多表更新仍需同一事务，cancel 读后 worker 先 commit 的反向竞态仍可能；无锁版本更难证明 |
| 方案 C：state_version 乐观锁 | 多处更新要各自条件化，代码面更大；现有 state_version 只增不校验 |
| 取消时直接杀进程/中断 ffmpeg | worker 可能不在本机/不可达；且会丢日志与失败原因 |
| 取消晚到也成功（覆盖 pending_review） | 会删掉已完成成片，用户更难理解；用户已裁定返回 409 |

## 后果

- 取消后不会再产生待审/失败终态，也不会遗留本次临时文件；取消晚到返回 409，
  前端已有错误提示路径（`describeMixcutError`/toast）。
- 正常渲染、失败、retry、驳回重做路径行为不变（finalize 能拿到锁并看到 rendering）。
- SQLite 测试里 `FOR UPDATE` 退化，但状态栅栏仍生效；PostgreSQL 生产由行锁串行。
- 与媒体 M1/M2/M3 共享 `worker.py`/`orders.py`，必须同批发布；无契约/迁移变化。
- 启动恢复（`recover_interrupted_renders`）仍是独立兜底：进程中断时把 rendering
  置 failed，与取消栅栏不冲突。

## 回滚

- 代码回滚：移除 finalize 栅栏与 cancel 的 `FOR UPDATE` 会恢复旧竞态，不建议；
  如需回滚，应与媒体后端一起回退。
- 数据：无迁移；已产生的 discarded/pending 状态不回退。
- 前端：取消晚到的 409 已有统一错误提示，无需改动。