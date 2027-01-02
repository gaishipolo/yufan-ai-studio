<!-- 由 `npm run gen:routes` 生成，请勿手工编辑。来源：各产品应用的 src/modules/*/module.ts -->

# 前端路由清单

共 33 条路由，来自 8 个模块。

> 路由由产品应用的 `src/registry.ts` 自动发现；
> 新增模块只需写 `module.ts`，本文件由 `npm run gen:routes` 重新生成。

| 路径 | 模块 | 外壳 | 权限 | 侧栏 |
| --- | --- | --- | --- | --- |
| `/asr` | asr | shell | `page:asr` | 运维 / 语音识别配置 |
| `/llm` | llm | shell | `page:llm` | 运维 / LLM 配置 |
| `/login` | auth | bare | — | — |
| `/messages` | inbox | shell | `page:inbox` | — |
| `/mixcut/assets` | mixcut | shell | `page:mixcut-assets` | 混剪 / 镜头库 |
| `/mixcut/create` | mixcut | shell | `page:mixcut-create` | 混剪 / 创建工单 |
| `/mixcut/library` | mixcut | shell | `page:mixcut-tasks` | 混剪 / 成片库 |
| `/mixcut/review` | mixcut | shell | `page:mixcut-review` | 混剪 / 审片 |
| `/mixcut/tasks` | mixcut | shell | `page:mixcut-tasks` | 混剪 / 任务中心 |
| `/ops` | ops | shell | `page:ops` | 运维 / 运维面板 |
| `/teardown/ai-insight` | teardown | shell | `page:teardown-ai-insight` | 创意拆解 / AI 洞察 |
| `/teardown/compare` | teardown | shell | `page:teardown-compare` | 创意拆解 / 拆片对比 |
| `/teardown/competitors` | teardown | shell | `page:teardown-competitors` | 创意拆解 / 竞品 |
| `/teardown/compliance` | teardown | shell | `page:teardown-compliance` | 创意拆解 / 卡审台 |
| `/teardown/deliverables` | teardown | shell | `page:teardown-deliverables` | 创意拆解 / 成片 |
| `/teardown/deliverables/:deliverableId` | teardown | shell | `page:teardown-deliverables` | — |
| `/teardown/items/:itemId` | teardown | shell | `page:teardown-library` | — |
| `/teardown/jobs` | teardown | shell | `page:teardown-library` | 创意拆解 / 任务进度 |
| `/teardown/library` | teardown | shell | `page:teardown-library` | 创意拆解 / 创意库 |
| `/teardown/performance` | yyt | shell | `page:teardown-performance` | 数据复盘 / 表现分析 |
| `/teardown/products` | teardown | shell | `page:teardown-products` | 创意拆解 / 产品 |
| `/teardown/remake` | teardown | shell | `page:teardown-remake` | — |
| `/teardown/reviews` | teardown | shell | `page:teardown-reviews` | 创意拆解 / 审稿台 |
| `/teardown/reviews/:reviewId` | teardown | shell | `page:teardown-reviews` | — |
| `/teardown/scripts` | teardown | shell | `page:teardown-scripts` | 创意拆解 / 创意脚本 |
| `/teardown/scripts/:scriptId` | teardown | shell | `page:teardown-scripts` | — |
| `/teardown/templates` | teardown | shell | `page:teardown-templates` | — |
| `/teardown/work-orders` | teardown | shell | `page:teardown-work-orders` | 创意拆解 / 制作单 |
| `/teardown/work-orders/:workOrderId` | teardown | shell | `page:teardown-work-orders` | — |
| `/yyt/analytics` | yyt | shell | `page:yyt-analytics` | 数据复盘 / 复盘分析 |
| `/yyt/reports` | yyt | shell | `page:yyt-reports` | 数据复盘 / 投放报表 |
| `/yyt/review` | yyt | shell | `page:yyt-review` | 数据复盘 / 内容复盘 |
| `/yyt/tasks` | yyt | shell | `page:yyt-tasks` | 数据复盘 / 任务与审核 |

## 导航分组

- **运维**（order 10）
  - 运维面板 → `/ops`
  - LLM 配置 → `/llm`
  - 语音识别配置 → `/asr`
- **混剪**（order 10）
  - 镜头库 → `/mixcut/assets`
  - 成片库 → `/mixcut/library`
  - 创建工单 → `/mixcut/create`
  - 任务中心 → `/mixcut/tasks`
  - 审片 → `/mixcut/review`
- **创意拆解**（order 10）
  - 创意库 → `/teardown/library`
  - 产品 → `/teardown/products`
  - 竞品 → `/teardown/competitors`
  - 拆片对比 → `/teardown/compare`
  - AI 洞察 → `/teardown/ai-insight`
  - 创意脚本 → `/teardown/scripts`
  - 卡审台 → `/teardown/compliance`
  - 审稿台 → `/teardown/reviews`
  - 制作单 → `/teardown/work-orders`
  - 成片 → `/teardown/deliverables`
  - 任务进度 → `/teardown/jobs`
- **数据复盘**（order 20）
  - 复盘分析 → `/yyt/analytics`
  - 投放报表 → `/yyt/reports`
  - 任务与审核 → `/yyt/tasks`
  - 表现分析 → `/teardown/performance`
  - 内容复盘 → `/yyt/review`

## 模块清单

| 模块 | 路由 | 导航 | 插槽 |
| --- | --- | --- | --- |
| asr | 1 | 1 | 0 |
| auth | 1 | 0 | 1 |
| inbox | 1 | 0 | 0 |
| llm | 1 | 1 | 0 |
| mixcut | 5 | 5 | 1 |
| ops | 1 | 1 | 0 |
| teardown | 18 | 11 | 1 |
| yyt | 5 | 5 | 0 |
