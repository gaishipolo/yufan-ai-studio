# ADR-0024：拆解中断恢复按队列在途记录与宽限期判断

- 状态：**已接受**（2026-12-28，审查 P1-1 修复）
- 实现状态：**已实现**（2026-12-28）
- 领域：创意拆解 · 后台任务恢复
- 关联：`docs/REVIEW_2026-12-27.md` P1-1

## 背景

旧实现 `recover_interrupted` 作为模块 startup，任一 worker 实例启动就把全集群
`running` 的拆解报告 / 对比 / 脚本 / 洞察对话 / 转码播放状态一律置 failed。
`QUEUE_DRIVER=db` 支持多实例：别的实例正在跑的任务会被误杀，收费结果被丢弃，
批次条目却仍被置 completed。

另外对比与洞察对话是「先以 `running` 落库，提交后再入队」，所以「只看有没有
活跃 job」也会误杀刚创建、尚未入队的行。

## 决策

1. 内存队列（`QUEUE_DRIVER=memory`，单实例）维持原行为：进程重启队列即丢，`queued` / `running` 全部判失败。
2. 持久队列只回收同时满足两条的行：`queued_jobs` 里没有对应 pending / running 记录，且 `updated_at` 早于宽限期（`RECOVER_GRACE_SEC = 180` 秒）。对应关系按幂等键前缀 `<job>:<row_id>` 匹配（含 `:resume:` / `:repair:` / `:resplit:` / `:retry:` 后缀）。
3. 新增周期补扫 `teardown.recover`（每 60 秒、非 leader_only、幂等；内存队列下不运行）：队列把崩溃任务的 job 转死信后，由它把对应行收尾。
4. 还在途（pending / running）的交给队列引擎按租约接管或转死信；本函数不碰。

## 否决的替代方案

- **给任务表加 worker/心跳字段**：需要迁移，且每个 handler 都要改心跳；现有队列记录已有租约，先复用它。
- **删掉启动恢复**：崩溃任务的 running 行会永远卡住。
- **只按 updated_at、不查队列**：长任务只要 3 分钟没写进度，就会被别的实例启动或补扫判死。
- **不做宽限期**：对比 / 洞察对话先落 running 再入队，刚创建的行会被补扫误杀。

## 后果

- 正面：多实例互不误杀；崩溃任务在队列租约判定后约 1 个补扫周期内收尾。
- 代价：队列 job 长期停在 running 且租约未过期的场景要等队列引擎处理（本轮未改队列引擎）。
- 验证：`tests/test_teardown_recover_multi_instance.py`（活跃 job 保留、无活跃 job 回收、宽限期、内存队列不跑补扫）、`tests/test_assembly.py`（周期任务声明对账）。
