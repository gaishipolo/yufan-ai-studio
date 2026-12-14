# ADR-0013：AI 分类单任务多 job 自动分批（单次选择 50 / 每批 10）

- 状态：**已接受**（2026-12-14，用户批准「方案 2：单任务多 job 自动分批；单次上限 50；apply 同步 50；不做 30 灰度」）
- 领域：混剪工作台 · AI 分类
- 关联：功能规格 `docs/superpowers/specs/2026-12-04-mixcut-ai-classification.md`；
  实现报告 `.scratch/agent-reports/20261214-mixcut-ai-batch-impl.md`（T0–T6）

## 背景

AI 分类首版把「一次选择」硬编码为最多 10 条（`MAX_CLASSIFY_BATCH_SIZE`），一次选择
= 一条任务 = 一个 `mixcut.classify` job，逐条串行调用付费视频模型。10 不是供应商
限制，也不是数据库限制，而是产品为「一次能确认多少付费调用」定的成本闸门。运营
需要一次整理 11–50 条素材；前端只是提前挡住，API 超限返回 422，没有自动分批。

数据模型与执行方本来就支持更大批量：任务 `total_count` 与逐条 suggestions 都是普通
字段；`_claim_task` 接受 `queued/running`，`_claim_suggestion` 是原子的
`pending→running`，`_has_active_suggestion` 等最后一个执行者收尾。缺的只是发起侧的
拆批、worker 的区间处理与任务级超时口径。

## 决策

1. **两个上限分离**：
   - `CLASSIFY_BATCH_SIZE = 10`：单个 job（单批）内的条数，固定不可配置；
   - `MAX_CLASSIFY_SELECTION_SIZE = 50`：一次选择 / 一次应用建议的上限。
2. **一条任务、多个 job**：发起仍只建一条 `MixcutClassificationTask` + N 条
   suggestions（position 0..N-1），commit 后按 `ceil(N/10)` 入队
   `mixcut.classify` job；payload `{taskId, batchIndex}`，幂等键
   `mixcut.classify:{taskId}:{batchIndex}`，`max_attempts=1`（失败不自动重跑整批）。
3. **严格 position 区间**：worker 读 `batchIndex` 后只处理
   `[batchIndex×10, min(batchIndex×10+10, total_count))` 的 pending 建议；
   **没有 `batchIndex` 的旧 job 走 legacy 全任务逻辑**（兼容部署窗口）。
4. **两级超时**：
   - 单批 job 超时 = `budget_sec × 10 + 60`（`classify_job_timeout_sec`）；
   - 任务级巡检阈值 = `批数 × 单批超时`（`classify_task_timeout_sec`），50 条即
     `5 × (budget×10+60)`。**不能**再用「总条数 × 预算 + 60」：那会少算每批的
     收尾余量，最后一个 job 可能在正常收尾前被判 stale。
   - 单条建议的 `_fail_stale_running` 阈值仍是「单条预算 + 60 秒」。
5. **失败隔离**：
   - 单条失败（429/5xx/解析/素材问题）：只影响该条，其他条继续，任务最终
     `completed + failedCount`，不自动重试；
   - 批次级普通异常：只把本区间 pending/running 判失败；其他区间结果保留，仍有
     active 建议时不收口，最后一个 job 以 `completed + failedCount` 收尾；
   - 任务级配置错误（`_TaskAborted`：模型快照不可用/失去视频能力/词表异常）：
     仍整任务 `failed`（所有批次都无效）；
   - 取消/单条重试/启动恢复语义不变；`_finalize` 只改写活动态任务，不覆盖 cancelled。
6. **apply 同步提高到 50**：应用建议不调用模型、只有数据库校验与写入；`全选可应用`
   一次提交 50，冲突逐条 `skipped`，不整批失败。前端不做分批应用。
7. **无数据库迁移**：现有 task/suggestion 表支持 N 条；`total_count` 无 DB 约束。
   无新权限/端点/错误码；契约仅描述文案变化（四份生成物统一重生成）。

## 备选与不采纳

| 备选 | 不采纳的理由 |
|---|---|
| 前端串行提交多个 ≤10 任务 | 历史里会出现多条任务、没有单一总进度；部分批次失败/占用时用户要自己理解多任务；后端已有原子创建与逐条失败隔离，改后端更一致 |
| 直接把单批上限抬到 50（一个长 job） | 一个 job 串行 50 条，job 超时只能按总量算（约 2.5 小时），长时间占用 worker 槽位；也无法按批隔离异常 |
| 新建批量组/父任务表 | 迁移 + 契约 + UI 过重；现有任务模型已能承载 50 条建议 |
| batch size 放进运行时设置 | 这是花钱闸门，运维误设高值会放大成本；当前没有多环境差异需求 |

## 后果

- 50 条选择 → 一条任务 + 5 个 job；每个 job 只处理自己的 10 条，调用总数恰好 50、
  不重复（`_claim_suggestion` 原子认领兜底）。
- worker 并发/槽位不变（`worker_concurrency=2`，与渲染共用）；大任务可能占槽位更久，
  运营避开渲染高峰。
- 前端确认弹窗显示 50 次调用并说明「后台按每批 10 条自动分批，仍是一条任务」。
- 任务历史仍是一条记录；进度/部分失败/全选应用沿用既有 UI。
- **最坏时长**：5 个 10 条 job 串行时约 5 ×（预算×10+60）；默认预算 180s 时约 **2.5 小时**。
  这是 job 超时的护栏上限，不是预期耗时（单条实测约 3–4 秒）。
- **单个批次 job 丢失**（队列丢 job/进程崩溃）：该区间的 pending 会保留到任务级巡检
  （批数 × 单批超时）才收口；**绝不自动重发**可能已计费的请求，只留可手动重试的失败记录。

## 回滚

- 纯代码/常量回滚：恢复上限 10/单 job 全任务即可（无迁移、无数据改写）。
- 已入队的多批次 job：若回滚到旧 worker，旧 worker 会忽略 `batchIndex` 处理整个任务，
  依靠原子认领避免重复调用；部署窗口内的旧 job 同样兼容。
- 四份生成契约随代码回滚重新生成；无生产数据回填。
