# ADR-0023：柚柚兔素材明细批量拆解并同步投放快照

- 状态：**已接受并实现**（2026-12-27）
- 领域：创意拆解 · 柚柚兔数据
- 关联：—

## 背景

「柚柚兔数据 · 素材明细」页原本只能查看消耗/成交/ROI 等投放指标，要做拆解需手工建档再上传原片；拆解报告与投放数据彼此脱节。需求：在素材明细页批量勾选素材，一键生成拆解报告，并把选中行当期的消耗、成交金额、ROI 等投放数据自动同步到对应的拆解任务（拆解详情「投放数据」与创意库的 消耗/ROI 列直接可见）。

## 决策

1. 前端只允许勾选**当前页**（20 条/页），翻页、筛选或日期变化清空选择；工具条「拆解选中（N）」按 `teardown:manage` 权限显隐，一次提交选中行。
2. 新端点 `POST /v1/creative/yyt-batch`（权限 `teardown:manage`，限流 `teardown.yyt.batch` 20 次），请求携带当前筛选日期区间、当前下钻维度（`authorType` / `authorId` / `authorName`）、`templateId` 与选中行（1–50 条）。
3. 同 `videoId` 去重：有 queued/running 报告 → skipped「拆解进行中」；有 succeeded 报告 → skipped「已拆解」；仅失败报告且视频 ready → 复用视频重新 `create_report` → retried；视频未就绪 → 重置 `import_status=pending`、补 `source_meta.yytVideoPath` 并重新入队下载 → retried；缺少合法视频路径 → failed。
4. 新建条目默认归属「我方」（`ownership_kind=self`），`origin=youyou`、`source_label=柚柚兔素材`、`platform=douyoyo`、`match_status=manual`、`import_status=pending`；入队 `teardown.yyt.download`（幂等键 `teardown.yyt.download:{item_id}`、`max_attempts=1`、`timeout_sec=1800`）。
5. 下载 worker 通过核心端口 `iter_material_video` 流式取原片（上限 `youyou_max_bytes`），失败置 `import_status=failed` 与 `import_error`；成功后调 `backfill_item_source` 入库并自动发起拆解。单条失败不拖垮整批，响应返回 created/retried/skipped/failed 计数与逐条结果。
6. 投放数据：无论条目新建、重跑还是跳过，都先按 `(source="yyt", batch_id="", video_id, period_start, period_end, author_type, author_id, source_sheet="", row_no=0)` upsert `teardown_metric_snapshots`；`fields=row.model_dump(mode="json", by_alias=True)`、`metrics=yyt_metrics(fields)`、`contract_digest=snapshot_contract_digest("yyt", fields, metrics)`。条目用 `yyt_video_id` + `match_status=manual` 绑定，详情「投放数据」与创意库 消耗/ROI 复用既有匹配逻辑。

## 否决的替代方案

- **前端逐条调用单条建档接口**：并发不可控、部分失败难汇总，日期与维度上下文要重复传。
- **另建独立的柚柚兔投放数据表并在拆解页直读**：与现有快照/匹配逻辑形成双份真相，创意库 消耗/ROI 列看不到。
- **只下载原片不写快照**：拆解报告与投放数据脱节，违背本次需求核心。
- **选中即无条件新建条目**：同一 videoId 会重复建条目与重复拆解费用。
- **跨页勾选**：选择态与筛选/翻页联动复杂，当前页多选已满足批量需求。

## 后果

- 一次请求最多 50 条；单条异常 rollback 后记 failed，其余继续处理。
- 前端开发期 mock 只返回汇总不落地真实状态，真实下载与拆解由后端队列完成。
- 验证：`api/tests/test_teardown_yyt_batch.py`（5 用例）；前端 `apps/creative/studio/src/pages/yyt/ReportsPage.test.tsx`（批量拆解 2 用例）及 typecheck/lint/build。
