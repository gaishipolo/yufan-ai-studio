# ADR-0038：审稿台按 V9.2 11 落地 P0（Q 通过自动建审稿单、三关/检查单与段字段批注）

- 状态：**已接受**（2027-01-02，用户确认第三批「审稿台」复述口径）
- 实现状态：**已实现（第 3 批：审稿台 P0）**（2027-01-02；差异复审 / 转交 / 统计 / SLA / 消息待办待后续）
- 领域：creative · teardown
- 关联：ADR-0037（卡审台 P0：规则库 K、文案预检与送审单 Q）、ADR-0036（创意脚本按段脚本与只增版本快照）

## 背景

- 卡审台已把「脚本 → 规则预检 → 送审单 Q → 通过/驳回」这一段闭环：Q 通过只代表合规过关，不能证明内容与框架成立（案例引用是否成立、有没有照搬原片、框架与段位是否完整、人群卖点是否匹配、钩子是否在前 3 秒、CTA 是否落到商品）。
- 旧「脚本库」链路的下线与第一批、第二批重做后，尚无审稿队列、逐项勾选记录、按段+字段批注、通过冻结与轮次留痕；编导被退回时也不知道具体改哪一段、哪句话怎么改。
- V9.2「11 审稿台」设计含队列/逐条审稿/三关/检查单/批注/修改与轮次/审稿记录/转交/超时升级/统计等；按已确认的 P0 口径，本批只做**逐条队列 + 三关 + 6 项检查单 + 段/字段批注 + 通过冻结/退回 + 轮次**闭环，并按「单页一个批次」推进。

## 决策

1. **本批范围**：审稿台页面 `/teardown/reviews`（队列 + 逐条详情，`/teardown/reviews/:reviewId` 可深链）＋ 卡审 Q 通过后自动建审稿单 P ＋ 写作台右侧「审稿状态与批注」联动。不做差异复审（只看改动段）、审稿人转交、按账号/品类分工、自审拦截、SLA 24h 超时升级、快捷退回模板、审稿统计、编导回复批注、消息中心待办/站内信/飞书通知；不做制作单 W 与成片 F（后续批次）。
2. **数据模型（迁移 `f4d2b8c6a1e3`，3 张新表，不动旧表、不删数据）**：
   - `teardown_review_orders`（审稿单 P）：`code`（`P0001` 起，复用 `teardown_object_sequences` kind=`P`）、`script_id`、`version_id`（**唯一约束，每个版本只建一张 P**）、`q_id`、`round_no`、`status`、`assignee_id`、`gates` JSON、`checklist` JSON、`submitted_by/at`、`first_opened_at`、`finished_at`、`summary_note`、时间戳。
   - `teardown_review_comments`（批注）：`review_id`、`version_id`、`segment_key`、`field`（voiceover/visual/subtitle/case/framework）、`issue`、`suggestion`、`author_id`、时间戳。
   - `teardown_review_events`（状态流水）：`review_id`、`action`（created/claimed/approved/returned）、`round_no`、`from_status`、`to_status`、`actor_id`、`note`、时间戳。
   - 状态取值：`pending` 待审 / `in_review` 审阅中 / `returned` 退回修改 / `recheck` 复审中 / `approved` 已通过。
3. **Q 通过自动建 P（第二道硬闸门入口）**：在 `record_submission_result` 把送审单 Q 录入 `approved` 的同一事务里调用 `create_review_order_from_q`：同一 `version_id` 已有 P 则跳过（重复通过同一版本的 Q 不重复建单）；轮次 `round_no = 该脚本已有 P 的最大轮次 + 1`；第 1 轮 `pending`、后续轮次 `recheck`；`submitted_by/at` 取送审单提交人/时间（缺省取结果录入时点）；初始化三关与 6 项检查单全 `false`；写一条 `created` 事件。Q 驳回/不通过不生成 P。**不提供手动新建 P 接口**，避免绕过卡审。
4. **三关与 6 项检查单（固定 key，单一写点 `review_order_service`）**：
   - 三关：`case_video`（过案例视频）、`framework`（过框架）、`script`（过脚本）。
   - 检查单：`case_valid` 案例引用成立、`original_ok` 未照搬原片、`framework_match` 框架一致且结构完整、`audience_match` 人群与卖点匹配、`hook_3s` 钩子在前 3s、`cta_product` CTA 落到商品。
   - `PATCH /review-orders/{id}/gates` 支持只传要改的 key（部分更新并持久化）；**通过（`decision=approved`）后端强制校验三关与 6 项检查单全部为真**，否则 409 `InvalidState`。
5. **批注规则**：批注必须挂 `segment_key` + `field`：口播/画面/字幕必须选 `A/B/C/D` 段位，否则 400；案例/框架关强制 `segment_key=""`。`issue` 必填（≤1000 字），`suggestion` 选填（≤1000 字）。**退回（`decision=returned`）后端强制要求至少一条段+字段批注**（`field ∈ voiceover/visual/subtitle` 且 `segment_key ∈ A/B/C/D`），仅案例/框架关批注不算，否则 409 `InvalidState`。批注可在审稿单未结束时删除，仅批注作者或超管可删。
6. **认领与写权限**：查看队列/详情用 `teardown:read`；认领、勾选、批注、删批注、结论用新权限 `teardown:review`。`POST /review-orders/{id}/claim` 认领；未认领时，有权限者首次勾选/批注/结论会自动认领。认领时记录 `assignee_id`、首次操作时间 `first_opened_at`，`pending` 推进为 `in_review`（`recheck` 保持复审中）。**一旦被某人认领，其他非超管审稿人只读**（写接口 403），P0 不做转交，超管（含 `*`）可接管；已结束（`approved/returned`）的审稿单任何写操作 409。
7. **通过冻结与退回轮次**：
   - `approved`：写 `finished_at`、`summary_note`，写 `approved` 事件；该 `version_id` 冻结为「审稿通过版」（版本表本身只增不改，后续制作单 W 必须同时校验该版本有 Q 通过与 P 通过）。
   - `returned`：写 `finished_at`、`summary_note`，写 `returned` 事件；编导回到写作台看批注改稿，保存新版本 → 重新正式预检 + 新 Q 通过 → 自动生成下一轮 P（`recheck`，整份复审；P1 再做差异复审）；旧 P 结论保留在旧版本上，不可改。
8. **权限与页面**：新增页面码 `page:teardown-reviews`（审稿台，路由 `/teardown/reviews` 与 `/teardown/reviews/:reviewId`）与权限点 `teardown:review`（认领/勾选/批注/通过/退回）；`teardown:read` 页面归属补上 `page:teardown-reviews`；内置 `editor` 默认加入 `teardown:review` 与页面码，`viewer` 只读并加入页面码。页面码与权限目录集中在 `core/creative_catalog.py`，契约由 `app export-openapi` 生成。
9. **接口清单**（前缀 `/api/v1/teardown`）：`GET /review-orders?only=all|pending|recheck&scriptId=&versionId=`、`GET /review-orders/{id}`、`POST /review-orders/{id}/claim`、`PATCH /review-orders/{id}/gates`、`POST /review-orders/{id}/comments`、`DELETE /review-orders/{id}/comments/{comment_id}`、`POST /review-orders/{id}/decision`；所有写接口带 `rate_limit`。详情返回版本快照、三关/检查单、批注、同脚本历史轮次；列表返回状态计数（`total/pending/recheck/returned/approved`，`pending` 含 `pending+in_review`）。
10. **前端**：审稿台左侧队列（全部/待审/复审，显示编号、状态、版本、框架、提交人、Q 通过、轮次、审稿人/未认领、等待时间），右侧逐条详情：三关头/6 项检查单勾选、按段只读脚本（口播/画面/字幕）与对标原片（含拆解报告链接）、按段展示批注、添加/删除批注（字段切换为案例/框架时段位禁用并挂整条）、审稿结论区（三关+检查单全绿才可点「通过并冻结 vN」，有段+字段批注才可点「退回修改」，各自确认弹窗填审稿备注）与同脚本审稿记录。写作台右侧新增「审稿状态与批注」：显示当前版本审稿单状态、轮次、驳回备注与批注列表，可跳转审稿单；审稿通过显示「审稿通过版」。不展示统计/转交/SLA。

## 否决的替代方案

- **提供手动新建审稿单 P 入口 / 任意版本可建 P**：否决。会绕过「只审卡审已通过版本」的硬闸门；P 只能由 Q 通过自动生成。
- **通过不强制检查单全绿 / 提供批量通过**：否决。逐条审、三关+6 项检查单全绿是第二道闸门的核心不变量，批量通过会绕过逐条判断。
- **退回不要求批注 / 仅案例或框架关批注也能退回**：否决。编导必须拿到「段 + 字段 + 问题 + 建议」的具体修改依据；仅关卡级批注无法定位改哪里。
- **允许多人同时编辑同一张审稿单 / 不做认领锁定**：否决。会并发覆盖三关/检查单与批注；认领后独占（超管兜底）简单可验证，转交放 P1。
- **通过后允许重开或修改结论**：否决。审稿通过版要冻结为后续制作单唯一依据，改稿必须升新版本、重走卡审与新 Q、进入下一轮 P。
- **退回后直接复用旧 Q 或旧预检**：否决。新版本必须重新正式预检与新的 Q 通过，旧结论只留在旧版本上。
- **本批一起做差异复审、转交、SLA 升级、统计、消息待办**：否决。属于 P1/跨端能力，超出单页批次闭环范围，后续按需另排。

## 后果

- 正面：卡审通过后自动进入审稿队列，逐条完成三关 + 6 项检查单 + 段字段批注，通过冻结与退回轮次全程留痕；写作台能直接看到审稿状态与批注；制作单批次已有「Q 通过 + P 通过的目标版本」可用。
- 代价与运营前提：
  - 迁移 `f4d2b8c6a1e3` 新建 3 张表（无种子、无删改旧数据），P 编号复用已有 `teardown_object_sequences`。
  - 新权限 `teardown:review` 与页面码 `page:teardown-reviews`：内置 editor 由启动时权限同步获得；自定义角色需管理员在云端「用户与权限」授予或收回；viewer 只读。
  - 同一版本重复通过 Q 不会重复建 P；认领后其他审稿人只读且 P0 无转交；已认领但审稿人休假时只有超管可接管。
  - 本批不提供审稿统计、SLA 超时提醒、转交、差异复审与消息通知；低风险等卡审能力边界不变。
- 验证：后端 `api/tests/test_teardown_review_orders.py`（Q 通过自动建 P/轮次/同版本不重复、权限与认领锁定、三关检查单部分更新、段+字段批注与删除、退回/通过校验与冻结、复审轮次）；`api/tests/test_migrations.py`（新 head 与模型一致）；`api/tests/test_teardown_compliance.py` 回归。前端 `apps/creative/studio/src/features/teardown/reviews/ReviewsPage.test.tsx`、`content-scripts/ContentScriptDeskPage.test.tsx`、`registry.test.ts`；契约/路由/mock 覆盖生成与 `scripts/check_agents.py`。
