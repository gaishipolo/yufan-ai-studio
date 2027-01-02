# ADR-0040：成片按 V9.2 06 落地 P0（多成片回填、文件上传与 F→W→P→Q→S·v→对标谱系）

- 状态：**已接受**（2027-01-02，用户确认第五批「成片」复述口径）
- 实现状态：**已实现（第 5 批：成片 P0）**（2027-01-02；编导自检 / 成片复检 / 并排播放 / 主推备选 / 优兔回抓 / 提词排期 / M 素材编号 / 运营台 / 消息待办待后续）
- 领域：creative · teardown
- 关联：ADR-0039（制作单 P0：锁版本与段位派发）、ADR-0038（审稿台 P0）、ADR-0037（卡审台 P0：送审单 Q）、ADR-0036（创意脚本版本快照）

## 背景

- 第四批制作单完成后，W 已经锁定脚本版本并完成按段派发，但制作结果（成片）无处回填：成片链接 / 上传文件、实际做法、时长与交付说明只能散落在聊天和网盘里，也没法与制作单对账。
- 成片做出来后经常有多个版本同时存在（不同做法、不同交付批次），需要记录成片归属的 W、对应脚本与锁定版本，并能回溯到审稿单 P、送审单 Q、脚本版本 S·v 与对标拆解引用。
- V9.2「06 成片」设计还包含编导自检（人审 + ASR/人物名机审）、成片复检、卡审成片复检、并排播放与差异高亮、主推/备选、优兔编号/发布/投放回抓、提词排期、M 素材编号、运营台、复盘扩展与消息待办；按已确认 P0 口径与单页批次，本批只做**成片回填（链接/上传文件）+ 多成片 + 谱系展示**。

## 决策

1. **本批范围**：成片页面 `/teardown/deliverables`（列表 + `/teardown/deliverables/:deliverableId` 详情）；回填成片（挂未取消的制作单 W，自动带出锁定脚本/版本，可填成片链接、上传成片文件、实际做法、时长、备注）；同一张 W 可回填多条成片；第一条成片回填时自动把未取消的 W 置为 `delivered` 已交片；详情页展示 F → W → P → Q → S·v → 对标拆解引用谱系，可修改回填内容与更换文件。不做编导自检（人审和 ASR/人物名机审）、成片复检、卡审成片复检、并排播放/差异高亮、主推/备选标记、优兔编号/发布/投放回抓、提词排期、M 素材编号、运营台、复盘扩展、消息待办/飞书通知。
2. **数据模型（迁移 `b8d4f2a6c1e9`，1 张新表，不动既有表、不删数据）**：
   - `teardown_deliverables`（成片 F）：`code`（`F0001` 起，复用 `teardown_object_sequences` kind=`F`）、`work_order_id`、`script_id`、`version_id`（建单时从 W 复制锁定版本）、`link_url`、`storage_key`、`file_name`、`actual_method`（`mixcut/live/aigc/other`）、`duration_sec`（空=未填，0~36000）、`delivered_by`、`delivered_at`、`note`、`recheck_status`（P1 成片复检预留，本批始终为空）、时间戳；`code` 唯一，按 `created_at / script_id / work_order_id` 建索引。
   - 成片与 W 为一对多：同一张 W 允许多条成片；不设 W 唯一约束。
3. **回填校验（后端强制，不信任前端）**：
   - 目标制作单存在且 `status != cancelled`；已取消 W 回填 409；不存在 404；
   - `actual_method` 必须是 `mixcut/live/aigc/other` 之一（必填）；`duration_sec` 为空或 0~36000；`note` 不超过 500 字；
   - `link_url` 与 `storage_key` 至少填一个；`storage_key` 非空时必须以 `teardown/deliverables/` 开头，否则 400；有文件时 `file_name` 为空则回落为「成片文件」；无文件时清空 `file_name`；
   - 回填人记当前登录用户，`delivered_at` 记服务端当前时间；写入成功后若 W 尚未 `delivered` 则置为 `delivered` 并刷新 `updated_at`（已取消被前面拒绝）；重复回填不改变已交片状态；
   - `PATCH /deliverables/{id}` 修改链接/文件/实际做法/时长/备注后，按最终值重新做「链接与文件至少一个」及前缀校验；不允许通过 PATCH 改 `work_order_id`、`script_id`、`version_id`、编号与回填人。
4. **文件上传与读取**：复用现有对象存储，不复制进资产库、不新建素材存储。`POST /deliverables/upload` 接收原始字节流与 `X-File-Name`（URL 解码、去路径与非法字符），空文件 400，最大 512MB；对象键为 `teardown/deliverables/<uuid><ext>`，扩展名只保留 `.[a-z0-9]{1,11}`；`GET /deliverables/{id}/file` 按 `teardown:read` 读取，本地存在用 `FileResponse`，否则流式返回并带 `Content-Disposition`；成片没有上传文件时 404。
5. **谱系口径**：详情返回 `lineage`：
   - `workOrder`：W 编号、状态、下单人、交期、备注与全部段位（段位键/标题/做法/执行人/状态/引用素材/备注）；
   - `reviewOrder`：W 关联的 P（编号、轮次、状态、审稿人、完成时间、总结与全部段+字段批注）；
   - `submission`：W 关联的 Q（编号、状态、平台/账号、提交/结果时间、驳回原因）；W 缺失 Q 时回落到 P 关联的 Q；
   - `script` / `version`：脚本标题、分类、负责人与锁定版本号/框架码/全部段位快照（口播/画面/字幕 + 各段 benchmark）；
   - `references`：锁定版本各段 `benchmark` 与版本级 `references` 按 `(report_id, item_id, segment_index, shot_id, start_sec, end_sec, excerpt)` 去重合并，展示对标段落/镜头、时间码与摘录。
   - 不补 S/R/N 业务编号：脚本用标题 + 版本号、报告用已有标题、条目用已有标题/标签展示。
6. **权限与页面**：不新增权限点，写操作沿用 `teardown:produce`，读操作沿用 `teardown:read`；新增页面码 `page:teardown-deliverables`（路由 `/teardown/deliverables` 与 `/teardown/deliverables/:deliverableId`），并把该页面码加入 `teardown:read`、`teardown:produce` 的 pages 归属；内置 `editor` 默认加入该页面码，`viewer` 只读并加入该页面码。
7. **接口清单**（前缀 `/api/v1/teardown`）：`GET /deliverables?workOrderId=&scriptId=&page=&pageSize=`（列表，按 `delivered_at/created_at/id` 倒序，按制作单/脚本筛选）、`POST /deliverables/upload`、`POST /deliverables`（201）、`GET /deliverables/{id}`（详情含谱系）、`PATCH /deliverables/{id}`、`GET /deliverables/{id}/file`；写接口带 `rate_limit`（上传 60、创建 60、修改 120）。
8. **前端**：
   - 侧栏创意拆解产品下新增「成片」入口（Film 图标，权限 `page:teardown-deliverables`）；
   - 成片列表页：分页展示成片（编号、实际做法、脚本标题 + 版本、W 编号、时长、已填链接/已传文件、回填人/时间、备注），点击进详情；「回填成片」弹窗选择制作单（过滤已取消；从 W 详情进入时固定当前 W），填成片链接、上传成片文件、实际做法、时长、备注；有文件时先上传再创建，成功提示新成片编号并跳转详情；
   - 成片详情页：成片信息可改并保存（可更换文件先上传再更新）、打开成片链接、下载成片文件（取 Blob 触发下载）、跳转所属制作单；来源谱系列出 W 段位、P 批注、Q 送审、S·v 锁定版本段内容与对标拆解引用；
   - 制作单详情页新增「本单成片」分区与「回填成片」入口；
   - 无 `teardown:produce` 时只读提示、输入与文件选择禁用、不显示保存按钮。

## 否决的替代方案

- **一张 W 只允许一条成片（唯一约束）**：否决。实际交付常有主推版、备选版、不同做法的多条成片；用一对多保留多条，W 进度与「已交片」状态按第一条自动置位。
- **回填成片必须同时提供链接和文件**：否决。现有交付有只给飞书/网盘链接的，也有只传成片文件的；至少一个即可，前端与后端同校验。
- **把上传文件复制进资产库或新建素材存储**：否决。资产库是全站唯一素材入口，复制会产生双份与漂移；成片文件只走现有对象存储的 `teardown/deliverables/` 前缀，不写资产库。
- **新增 `teardown:deliverable_write` 权限点 / 另建独立页面权限**：否决。制作与回填同属交付链路，写沿用 `teardown:produce` 即可；只新增页面码控制导航可见性，减少角色配置负担。
- **给谱系补 S/R/N 业务编号**：否决。脚本、报告、拆解条目已有标题/版本可辨认，本批不扩编号序列表，避免改动上游模块。
- **本批一起做编导自检 / 成片复检 / 并排播放 / 主推备选 / 优兔回抓 / 提词排期 / M 素材编号 / 运营台**：否决。超出成片 P0 闭环，且涉及人审/ASR 机审口径、复检状态机与外部回抓，留后续批次与 P1；表里只预留 `recheck_status` 字段。
- **上传文件由前端直传对象存储**：否决。现有存储抽象只在服务端，复用现有上传形态（原始字节流 + 文件名头）可避免暴露存储凭证与新签名接口。

## 后果

- 正面：成片交付可回填到具体制作单与锁定版本，链接/文件/做法/时长/备注全程留痕；同一 W 支持多条成片并自动推进 W 为已交片；详情用一条谱系串起 F → W → P → Q → S·v → 对标引用，回查成本低；文件复用现有对象存储不产生双份。
- 代价与运营前提：
  - 迁移 `b8d4f2a6c1e9` 新建 1 张表（无种子、无删改旧数据），F 编号复用已有编号序列表。
  - 新增页面码 `page:teardown-deliverables`：内置 editor / viewer 由启动时权限同步获得；自定义角色需管理员在云端「用户与权限」授予或收回，否则侧栏看不到「成片」。
  - 成片文件最大 512MB，走服务端中转上传；`recheck_status` 本批不写入，仅作 P1 预留。
  - P0 不做编导自检、成片复检/卡审复检、并排播放、主推/备选、优兔回抓、提词排期、M 素材编号与消息通知。
- 验证：后端 `api/tests/test_teardown_deliverables.py`（上传/多条回填/自动已交片/谱系/文件读取/修改与校验/权限/已取消 W 拒绝）、`api/tests/test_migrations.py`（新 head 与模型一致）。前端 `apps/creative/studio/src/features/teardown/deliverables/DeliverablesPage.test.tsx`、`DeliverableDetail.test.tsx`、`apps/creative/studio/src/features/teardown/work-orders/WorkOrderDetail.test.tsx`、`apps/creative/studio/src/registry.test.ts`；契约/路由/mock 覆盖生成与 `scripts/check_agents.py`。
