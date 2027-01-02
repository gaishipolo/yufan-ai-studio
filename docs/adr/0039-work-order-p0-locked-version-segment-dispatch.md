# ADR-0039：制作单按 V9.2 05 落地 P0（锁版本、段位派发与已有素材引用）

- 状态：**已接受**（2027-01-02，用户确认第四批「制作单」复述口径）
- 实现状态：**已实现（第 4 批：制作单 P0）**（2027-01-02；AIGC 工单 A / 实拍派工 / 缺漏待办 / 提词 / 自建分镜库自动匹配 / 成片 F 回填待后续）
- 领域：creative · teardown
- 关联：ADR-0038（审稿台 P0：通过冻结版本）、ADR-0037（卡审台：送审单 Q）、ADR-0036（创意脚本版本快照）

## 背景

- 第三批审稿台把「Q 通过 + P 通过」后的版本冻结为「审稿通过版」，但还没有地方把它交给制作：谁来做、每段用什么做法（AIGC / 实拍 / 剪辑混剪 / 已有素材）、做到哪一步，只能靠口头和表格；也缺少锁版本依据，脚本再改容易拿错版本。
- 使用已有素材时只能翻网盘/资产库手动找文件，没有把「资产库里的哪条素材被这段引用」记下来。
- V9.2「05 制作单」设计含 AIGC 工单 A、实拍派工、提词排期、自建分镜库按框架+段位自动匹配、段齐才开剪硬闸门、成片回填/复检/回抓等能力；按已确认 P0 口径与单页批次，本批只做**锁版本 + 按段派发 + 已有素材手动引用 + 段进度**，成片回填放下一批。

## 决策

1. **本批范围**：制作单页面 `/teardown/work-orders`（列表 + `/teardown/work-orders/:workOrderId` 详情）；建单只绑 Q/P 双通过的最新版本并锁定；建单时从版本快照复制实际使用的段（A/B/C/D）成段位清单；段位可设做法、执行人、交期、状态、备注，做法为「已有素材」时从现有资产库手动选素材并记录 `library_asset_id`。不做 AIGC 工单 A、实拍派工单、缺漏待办、提词排期、自建分镜库按框架+段位自动匹配/匹配度/授权状态、M-ID 素材编号、上传新素材、「段齐才开剪」硬闸门、成片 F 回填/谱系/复检、消息待办与飞书通知、统计。
2. **数据模型（迁移 `a7c3e9f1d4b6`，2 张新表，不动旧表、不删数据）**：
   - `teardown_work_orders`（制作单 W）：`code`（`W0001` 起，复用 `teardown_object_sequences` kind=`W`）、`script_id`、`version_id`、`q_id`、`p_id`、`owner_id`（下单人）、`due_at`（整单交期 YYYY-MM-DD，空=未定）、`note`、`status`、时间戳。
   - `teardown_work_order_segments`（段位派发）：`work_order_id`、`segment_key`、`seq`、`title`、`method`（`aigc/live/edit/existing`，空=未选）、`assignee_id`（P0 自由文本执行人名称）、`due_at`（段交期，空=沿用整单）、`status`（`pending/in_progress/delivered/accepted`）、`library_asset_id`（引用现有资产库素材）、`material_id`（P1 M-ID，本批空）、`note`、时间戳。
   - 制作单状态：`pending_dispatch` 待派发 / `preparing` 备料中 / `waiting_material` 待补素材 / `rework` 需返工 / `delivered` 已交片 / `cancelled` 已取消。
3. **下单校验（后端强制，不信任前端）**：
   - 目标版本存在且是脚本 `current_version_id`（只能为当前最新版本下单）；
   - 该版本有 `P.status=approved` 审稿单，且该 P 关联的送审单 Q 同样 `status=approved`；
   - 同一 `version_id` 只能有一张有效制作单（`status != cancelled`），重复下单 409；已取消的旧单不阻止重新建新 W；
   - 版本没有任何可派发段时 400。
4. **建单快照与预填**：建单按版本快照 `segments` 顺序复制段位行（`seq` 从 1 起，`title` 取段位名：开头钩子/开头补充/卖点口播/活动 CTA），做法与执行人从脚本段 `assign.mode / assign.assigneeId` 预填（不在合法值内则留空）；段位行的展示内容（口播/画面/字幕）读取锁定版本的快照，之后脚本改新版本不影响 W；`material_id` 留空。
5. **生效交期与段位更新**：整单与每段都可填交期（YYYY-MM-DD，非法 400）；`effective_due_at` 在详情接口返回「段交期为空时沿用整单交期」；`PATCH /work-orders/{id}/segments` 支持批量更新提供的段字段（做法/执行人/交期/状态/素材/备注）；只有 `method=existing` 的段允许非空 `library_asset_id`，否则 400；段做法从 `existing` 改为其它时自动清空 `library_asset_id`；`material_id` 本批不接受修改。整单或段位在 `cancelled` 状态下任何修改 409。
6. **已有素材口径**：复用现有资产库（`api/src/modules/library` 的 `library_assets`，全站唯一素材入口），前端复用共享 `LibraryPicker` 手动搜索选择；后端只记录 `library_asset_id`，不复制文件、不新建素材存储；按框架+段位自动匹配/匹配度/授权状态留 P1。
7. **权限与页面**：新增页面码 `page:teardown-work-orders`（制作单，路由 `/teardown/work-orders` 与 `/teardown/work-orders/:workOrderId`）与权限点 `teardown:produce`（新建制作单、维护段位派发、后续成片回填也用）；`teardown:read` 页面归属补上 `page:teardown-work-orders`；内置 `editor` 默认加入 `teardown:produce` 与页面码，`viewer` 只读并加入页面码。
8. **接口清单**（前缀 `/api/v1/teardown`）：`GET /work-orders/eligible-versions`（当前最新、Q/P 双通过、无有效 W 的可下单版本）、`GET /work-orders?status=all|...`（列表 + 状态计数 + 分页）、`POST /work-orders`（建单）、`GET /work-orders/{id}`（详情 + 段位内容快照 + 进度 + effectiveDueAt）、`PATCH /work-orders/{id}`（整单状态/交期/备注）、`PATCH /work-orders/{id}/segments`（批量段位派发）；写接口带 `rate_limit`。
9. **前端**：制作单列表页（状态筛选、分页、进度「已验收 X/Y 段」、Q/P 通过标记、下单人/交期；「新建制作单」弹窗只列可下单版本，选版本 + 填整单交期/备注后建单跳详情）；详情页（锁定版本信息、整单状态/交期/备注可改保存、段位派发表：只读口播/画面/字幕 + 做法/执行人/段交期/状态/备注 + 已有素材时打开共享资产库选择器引用 + 「沿用整单 YYYY-MM-DD」提示 + 批量保存派发）；无 `teardown:produce` 时只读，已取消时锁定提示。

## 否决的替代方案

- **允许对旧版本或未审稿通过的版本下单 / 前端校验即可**：否决。制作用错版本成本高；下单校验必须落在后端唯一写点（最新版本 + Q 通过 + P 通过 + 无有效 W）。
- **同一版本允许多张有效制作单**：否决。重复派发会造成物料与交期混乱；只允许一张有效单，取消后可重开。
- **把资产库文件复制进制作单或新建素材存储**：否决。资产库是全站唯一素材入口，复制会产生双份与漂移；只引用 `library_asset_id`。
- **本批做按框架+段位自动匹配已有素材**：否决。依赖自建分镜库标签、匹配度与授权口径，属 P1；P0 用手动选择并记引用。
- **把段内容/标记写回脚本版本**：否决。脚本版本只增不改且为审稿通过冻结版；制作单只读版本快照并维护自己的段位派发行。
- **本批一起做 AIGC 工单 / 实拍派工 / 提词 / 成片回填**：否决。超出单页批次闭环，且成片回填属下一批「成片」页面，与本批分开交付与验收。
- **执行人绑定系统账号目录**：否决。V9.2 实操里执行人常为外部/称呼名，P0 用自由文本降低接入成本；后续需要按账号派工时再扩。

## 后果

- 正面：审稿通过版本有明确下单入口与锁版本制作单；按段派发做法/执行人/交期/状态/备注全程留痕；引用现有资产库素材不复制文件；为下一批「成片 F 回填与谱系」提供 W 归属与锁定版本依据。
- 代价与运营前提：
  - 迁移 `a7c3e9f1d4b6` 新建 2 张表（无种子、无删改旧数据），W 编号复用已有编号序列表。
  - 新权限 `teardown:produce` 与页面码 `page:teardown-work-orders`：内置 editor 由启动时权限同步获得；自定义角色需管理员在云端「用户与权限」授予或收回；viewer 只读。
  - 执行人 P0 为自由文本，不绑定账号/不做权限派工；P0 不做段齐才开剪硬闸门、自动匹配素材、M-ID 与成片回填。
- 验证：后端 `api/tests/test_teardown_work_orders.py`（可下单版本、双通过与最新版本校验、建单预填/锁版本、重复下单拒绝、改版后旧单快照不变、整单/段位更新、已有素材校验与清空、取消后锁定与重开、权限）；`api/tests/test_migrations.py`（新 head 与模型一致）。前端 `apps/creative/studio/src/features/teardown/work-orders/WorkOrdersPage.test.tsx`、`WorkOrderDetail.test.tsx`、`registry.test.ts`；契约/路由/mock 覆盖生成与 `scripts/check_agents.py`。
