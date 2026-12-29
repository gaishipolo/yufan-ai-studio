# ADR-0028：柚柚兔成片日明细每日落库与复盘分析

- 状态：**已接受并实现**（2026-12-29）
- 领域：柚柚兔数据 · 投放分析
- 关联：ADR-0023（柚柚兔素材明细批量拆解并同步投放快照）

## 背景

「柚柚兔数据 · 投放报表」原先每次查看都实时调用本机 `yyt-cli`（`modules/yyt/service.py`）：
素材明细走 `qcProduce/getProduceVideo` 只按日期区间聚合、区间上限 90 天、只有 5 分钟内存缓存，
无法支撑长时间跨度查看、按多维度透视和下钻，也受上游查询耗时与登录态波动影响。
需要改为每天定时把成片日明细采集落库，面板基于本地数据做复盘分析。

实测确认（2026-12-29）：`getProduceVideo` 传单日窗口 `startStatDate=endStatDate`、`authorIds=[]`
可拉取当天全量成片（2026-12-20 共 634 条，pageSize=100 翻页每页 100 条），字段含消耗、成交订单数、
成交金额、ROI、展示/点击/转化、播放/互动、团队/小组/成员、分类/标签、投放状态与详情链接；
2026-11-01 有 1107 条、2025-12-01 有 217 条（可回溯至少一年）。
单日窗口是该日口径（12-18~12-20 三天窗口同片消耗 3135.37 vs 单日 1179.33）。
`/home/advert/advertVideoReport` 需视频+广告账户且实测 HTTP 500；`qcProduce/getProduceDate` 只到团队/小组/成员粒度。

## 决策

1. **粒度只做「成片×日」**（用户确认），不做账户/计划维度；首次回补近 30 天，之后每天滚动重拉最近 7 天吸收归因/退款重算。
2. **新表不复用拆解快照**：`yyt_video_daily`（主键 `stat_date`+`video_id`，核心指标用 `numeric` 列 + 原始整行 `raw` JSON，随当天保存团队/小组/成员/分类/标签/状态快照，历史不被后续调整改写）、`yyt_video_dims`（成片当前档案）、`yyt_sync_runs`（每日运行记录）。迁移 `e9a3c5d7f2b1`。
3. **采集**：`modules/yyt/collector.py` 的 `yyt.daily.sync` 周期任务（每 600 秒、`leader_only=True`）在北京时间 07:30 后且当天未成功过时入队后台作业 `yyt.sync`；作业逐日调用 `getProduceVideo`（`responseMode: full`、`pageSize=100`、`authorIds: []`），校验抓取条数等于 `total` 后，一个事务内「删除该日切片 + 写入新行 + 更新档案 + 记运行结果」；任何一天失败整轮不推进周期状态（`AppMeta` 键 `yyt.sync.state`），由下一轮重跑。首次无数据自动回补近 30 天。
4. **查询全读库**：`modules/yyt/analytics.py` 提供透视（行列维度交叉聚合，维度：日期/团队/小组/成员/三级分类/投放状态/成片）、明细下钻（最底粒度 = 成片×日，支持按格子行列值过滤、分页、按派生指标排序）、筛选项（读 `yyt_video_dims`）。可加指标直接 SUM；派生指标（ROI、点击率、转化率、转化成本、完播率）用聚合后的分子/分母重算，禁止累加各成片 ROI；公共标签为多值，只做筛选不做行列维度，避免重复计入。明细额外返回结算/退款、ROI2、2s/3s/5s/10s 播放率与全域协助（`add_delivery_*`）字段。
5. **权限沿用 `yyt:read`**（用户确认）：页面 `page:yyt-analytics`、透视/明细/筛选项/同步状态/手动补采接口都挂在 `YytReadDep`，不新增权限点；`POST /yyt/analytics/sync` 限流 6 次、单次最多 31 天、只入队后台作业。
6. **前端**：独立页面 `/yyt/analytics`（`pages/yyt/AnalyticsPage.tsx`），行列维度/指标多选/筛选集合；下钻原地把当前表格换成明细表并带「返回」回到上一级；明细行打开与表现分析同款的右侧抽屉（`AnalyticsDetailDrawer.tsx`），按投放与成交/结算与退款/播放与互动/全域协助分组展示并跳转柚柚兔详情；现有投放大盘与素材明细保持原样。
7. **成片视频/封面按需缓存**（迁移 `f2b7d4a9c1e3`，表 `yyt_video_assets`）：抽屉播放器默认不请求视频，点「拉取视频」才调用 `GET /yyt/analytics/videos/{videoId}/video|cover`；后端首次从柚柚兔下载后把字节写入本系统对象存储（S3/MinIO 或本地盘）并记 key/大小/源路径，后续请求直接读缓存（源路径变化视为未命中重拉）；本地盘用 `FileResponse` 支持 Range，对象存储按 Range 流式转发或整段返回。拉取顺序：本系统缓存命中 → 拆解库已存的原片/播放副本（按 `teardown_items.yyt_video_id` 匹配，优先 `playback_key` 再 `storage_key`）→ 都没有才从柚柚兔下载并缓存。**命中拆解库时直接复用拆解库对象 key（视频与封面都不复制进本系统缓存、不写 `yyt_video_assets`）**，避免同一成片存两份；拆解库有视频的成片在明细里同样视为已缓存（`videoCached=true`）。

8. **与拆解报告关联**：拆解侧 `teardown_items.yyt_video_id` 已存柚柚兔素材/视频 ID；通过新注入口 `core.ports.teardown_reports`（拆解模块 `yyt_links.py` 注册，按 video_id 找最新条目优先取最近一次 succeeded 报告，未装配返回空映射）在复盘明细出参附带 `teardownItemId/teardownReportId/teardownReportStatus`，前端侧栏给出「查看拆解报告 / 查看拆解素材」链接跳 `/teardown/items/{itemId}?report={reportId}`。

9. **单成片逐日趋势图**：`GET /yyt/analytics/videos/{videoId}/trend?startDate=&endDate=` 读 `yyt_video_daily` 返回该成片区间内逐日指标（与明细同口径）；复盘明细抽屉只放一张 SVG 折线趋势图（时间 x 轴、指标 y 轴），指标用下拉列表切换 16 个透视指标（默认消耗），图表上方可单独调整趋势日期范围（默认取页面当前统计日期），鼠标悬停数据点显示具体日期与数值；缺失指标不补零、折线断开。

## 否决的替代方案

- **继续查看时实时调 yyt-cli 加长缓存**：每次透视需要按单日多次调用，慢且受登录态/冷却影响，无法做长区间透视。
- **用 Excel 导入日明细**：依赖人工导出，不可持续，也无法保证每日一致性。
- **复用 `teardown_metric_snapshots` 存日明细**：该表按区间+拆解维度存展示层字典、无 `stat_date` 粒度，混用会拖累拆解查询且口径漂移。
- **按成片×广告账户采集**：`advertVideoReport` 需逐对调用且实测 500，首批不做。
- **新增 `yyt:manage` 权限**：用户明确沿用 `yyt:read`；手动补采按只读权限 + 限流 + 后台队列约束。
- **标签做透视行/列维度**：一个成片多标签会重复计入多行，合计失真，故只做筛选。

## 后果

- 新增迁移 `e9a3c5d7f2b1`、`f2b7d4a9c1e3`（新 head）；部署需执行 `alembic upgrade head`。
- 每日采集约 2–12 次接口调用（约 10–40 秒/天）；30 天回补约 20–30 分钟，由后台作业执行，超时 7200 秒。
- 上游接口字段变更由 `raw` JSON 兜底；`getProduceVideo` 未返回的字段不推断补值。
- 验证：`api/tests/test_yyt_analytics.py`（13 用例：解析、翻页/不完整拦截、切片替换、失败记录、回补/滚动计划、手动补采校验、透视比率重算、筛选、明细字段与排序、facets/sync 状态、路由）；`api/tests/test_yyt_assets.py`（4 用例：首次拉取落存储与档案、命中缓存不重复下载、源路径变化重拉、Range/封面路由）；前端 `AnalyticsPage.test.tsx`、`AnalyticsDetailDrawer.test.tsx`（透视渲染、下钻替换与返回、侧栏打开、按需拉取视频后显示封面再播放、失败重试、ESC 关闭）。
