# ADR-0041：跨端消息/待办接入（P0 收尾）：云端待办服务接口、创意服事件与云端取人

- 状态：**已接受**（2027-01-02，用户确认第六批「消息/待办接入」复述与口径：云端按权限解析收件人、段执行人按名字匹配启用用户、暂缓的 N/R 编号不并入）
- 实现状态：**已实现（第 6 批：跨端消息/待办接入）**
- 领域：creative · workbench(inbox) · api 装配
- 关联：ADR-0031（inbox 云端主库与远端通道）、ADR-0035（创意权限只在云端配置）、ADR-0037（送审单 Q）、ADR-0038（审稿单 P）、ADR-0039（制作单 W）、ADR-0040（成片 F）

## 背景

- 前五批已完成创意脚本 → 卡审 Q → 审稿 P → 制作单 W → 成片 F 的主链路，但创意服没有注册站内信/待办实现（`notify_users()` 返回 0、`open_todo()` 返回 None），Q 提交/驳回、P 退回/通过、W 建单/派发都没有提醒。
- 云端 inbox 只有本地 `LocalTodoWriter`（任务单用）与服务间通知接口 `POST /inbox/notifications`；没有服务间开/关待办接口，`inbox_todos` 也没有按业务事件幂等/关闭的 `ref_key`。
- ADR-0035 后创意权限只以云端为准，创意服旧库 identity 表已不再参与鉴权（可能过期），因此不能在创意服本地用 `reviewer_directory` 取人。
- 共享消息中心页面此前只展示消息/待办正文，不消费 `linkUrl`；铃铛最近未读点条目只跳到消息页签，无法直达业务页面。

## 决策

1. **云端 inbox（`apps/workbench/api/src/modules/inbox`）**：
   - `inbox_todos` 增加可空 `ref_key`（String(80)）与 `(source, ref_key)` 索引；迁移 `c9e4f1a7d2b6`（down_revision `b8d4f2a6c1e9`）只在 `module_available("inbox")` 的工作台组合执行，创意服 no-op；现有任务单待办 `ref_key` 为 NULL，`task_order_id / step_id` 语义不变。
   - `InboxService.open_todo` 支持 `ref_key`：同 `source + ref_key + user_id` 视为同一条待办，存在则更新标题/正文/链接并重新置为 `pending`（done_at 清空），不存在才新建；无 `ref_key` 时保持原「每次新建」语义。
   - 新增关闭能力：`close_ref_todos(source, ref_key, user_id=None, cancelled=False)` 将匹配的 pending 待办置为 `done`（或 `cancelled`）并记 `done_at`；`close_todo(todo_id, cancelled=False)` 按单条关闭；非 pending 返回 0。
   - 新增服务间接口（均校验 `X-Inbox-Service-Token`，未配置 token 一律 403 fail-closed）：
     - `POST /inbox/service/todos`：`{userId, title, body?, linkUrl?, source, refKey}` → `{id}`；
     - `POST /inbox/service/todos/close`：`{todoId}` 或 `{source, refKey}`（可带 `userId` 限定用户、`cancelled`）→ `{closed}`；两者都缺 400；
     - `POST /inbox/service/recipients`：`{permissionCodes?, names?, excludeUserIds?}` → `{items: [{id, name, username?}]}`，按权限码（任一命中，走云端 `core.ports.reviewer_directory`，沿用其口径把 `*` 超管算作持有权限）与姓名/账号精确匹配启用用户（走 `core.ports.user_directory`，大小写不敏感）合并去重并排除指定用户。
     - 三条服务间写路由均无登录主体、不能按用户计数限流，已按 `POST /inbox/notifications` 同样口径登记在 `api/src/api/ratelimit_policy.py` 的 `EXEMPT_WRITE_ROUTES`，理由写明依赖 `require_inbox_service_token` 的 fail-closed 校验。
   - `core.ports.todos.TodoWriter` 协议与端口函数新增 `ref_key`、`close_ref_todos`、`close_todo`；`LocalTodoWriter` 同步实现。通知端口 `NotificationSender` 不变。
2. **创意服远端适配（`apps/creative/api/src/modules/teardown/remote_inbox.py`）**：
   - 配置了 `INBOX_REMOTE_BASE_URL`（云端 API 根）时，teardown 模块 import 期在端口尚未注册的情况下注册 `RemoteNotificationSender`（`POST /inbox/notifications`）与 `RemoteTodoWriter`（`POST /inbox/service/todos`、`/close`）；云端本地实现已存在时不覆盖。
   - `remote_recipients` 调云端 `POST /inbox/service/recipients` 按权限码/名字取人（按名字匹配分页扫描全部模糊命中后再精确过滤，不受前 50 条限制）；未配置远端 base 返回 `None`（调用方回退本地端口，供本地开发与全量测试）；失败返回空列表。
   - 配置了 `INBOX_REMOTE_BASE_URL` 时，事件通知通过进程内单队列后台串行执行（后一事件等待前一事件完成，保持「先开后关」的顺序），业务接口提交后立即返回、不等待远端 HTTP；未配置远端时当场 `await` 执行本地端口。快照在调度前从 ORM 提取，后台任务不持有请求会话；本地目录回退自行开新会话。
   - 所有远端调用带 `INBOX_SERVICE_TOKEN` 对应的 `X-Inbox-Service-Token` 头；缺 token、网络异常、非 200、响应非 JSON 只记 warning 并返回中性值（消息 0 / 待办 None / 关闭 0 / 取人空），不抛异常、不回滚业务事务。
   - 事件辅助（`apps/creative/api/src/modules/teardown/notifications.py`）只通过 `core.ports` 与目录端口取人，不 import inbox / identity；每个事件函数兜底吞异常记日志，调用点都在业务 `commit()` 之后。
3. **收件人与事件口径**（`source = "teardown"`，`ref_key` 用业务 ID：`q:{Q id}` / `p:{P id}` / `rework:{script id}` / `w:{W id}:dispatch`）：
   - **提交 Q**（`create_submission`）：关闭该脚本的 `rework:{script id}` 待办；给持有 `teardown:compliance_manage` 的启用用户（排除操作人）开 `q:{Q id}` 待办并发站内信，链接 `/teardown/compliance`；Q 录入通过或驳回时关闭该 Q 待办。
   - **Q 通过**（`record_submission_result` + 自动建 P）：关闭 Q 待办；给持有 `teardown:review` 的启用用户（排除操作人）开 `p:{P id}` 待办并发站内信，链接 `/teardown/reviews/{P id}`；P 通过或退回时关闭该 P 待办。
   - **Q 驳回 / P 退回**：给脚本 `owner_id`（不排除操作人）开 `rework:{script id}` 待办并发站内信，链接 `/teardown/scripts/{script id}`；该脚本下次提交 Q 时关闭。
   - **P 通过**：关闭 P 待办；只给脚本 owner 发站内信（不发待办），链接 `/teardown/work-orders`。
   - **建 W**（`create_work_order`）：脚本 owner 非操作人时发站内信（链接 `/teardown/work-orders/{W id}`）；整理 W 段位预填执行人名字（去重），按名字匹配云端启用用户（**不排除操作人**：建单人把自己填为执行人也能收到），匹配到的用户开 `w:{W id}:dispatch` 待办并发站内信。
   - **段位派发更新**（`update_segments`）：仅当 W 状态不是 `delivered` / `cancelled` 时处理——把提交前后的执行人名字分别解析为启用用户 id 后再求净差集（同一用户改用户名/显示名等别名不会先开后关），净新增用户开同一 `w:{W id}:dispatch` 待办并发站内信（仍不排除操作人），净移除用户按 `source + ref_key + user_id` 关闭其待办。已交片或已取消的 W 修改段位不再新建派发待办/站内信，并关闭该 W 残留的派发待办。
   - **W 取消 / 已交片**：`update_work_order` 把状态置为 `cancelled` 或 `delivered`，以及 `create_deliverable` 第一条成片把 W 自动置为 `delivered` 时，关闭该 W 的全部 `w:{W id}:dispatch` 待办（不限定 user_id）。
   - 备注：由于沿用现有 `reviewer_directory` 口径，持有 `*` 的超管会在 Q 提交与 Q 通过（P 待审）时进入对应收件人集合（若为操作人则被排除）；站内信来源统一为 `teardown`，渠道仅站内信 `inbox`。
4. **共享前端（`studio`）**：
   - 消息中心 `InboxPage`：消息行展开后、待办行若 `linkUrl` 命中当前应用注册表里的真实前端路由（`isKnownRoutePath`，支持 `:param` 与查询串/锚点）才显示「查看详情」/「去处理」并跳转；`linkUrl` 为空或未命中路由（例如任务单尚未做页面时的 `/task-orders/{id}` 旧数据）按无链接处理，不显示入口。
   - 顶栏铃铛 `NotificationBell`：最近未读条目点击时，消息先标记已读；`linkUrl` 命中已注册路由才直达该链接，未命中或为空回落到原逻辑（消息进 `/messages`，待办进 `/messages?tab=todos`）。
   - 注册表路由匹配复用 `studio/src/shared/registry/products.ts` 的 `isKnownRoutePath`。
   - 链接为站内相对路径（创意端路径 `/teardown/...`）；工作台与创意端共用同一消息中心组件。

## 否决的替代方案

- **按计划原文让创意服本地 `reviewer_directory` / `user_directory` 取收件人**：否决。ADR-0035 后创意权限只在云端配置，创意服旧库 identity 表可能过期（缺云端新账号或权限调整不生效）；改为云端服务接口按权限/名字解析，本地实现只在未配置远端时兜底。
- **段执行人自由文本不做名字匹配 / 或匹配时排除操作人**：否决。用户明确选择按名字匹配启用用户；且段执行人匹配不属于「排除操作人」的三处口径，操作人把自己填为执行人同样应收到派发待办与站内信。
- **给所有事件统一排除操作人**：否决。只有提交 Q、Q 通过给审稿人、建 W 给脚本 owner 的站内信排除操作人；驳回/退回给 owner 的返工待办与 owner 通知不做排除（否则操作人兼 owner 时待办会静默丢失）。
- **站内信/待办全部失败时抛错回滚业务**：否决。通知是旁路能力，端口契约本来就是中性值；远端失败只记日志，业务状态必须照常提交。
- **待办去重靠任务单字段 `task_order_id/step_id` 或新建业务专用表**：否决。`ref_key` 一个可空列 + `(source, ref_key)` 索引即可覆盖创意事件幂等/关闭，且不改变任务单旧语义。
- **前端只把链接做成整行跳转或新增页面**：否决。消息行展开+待办行按钮跳转即可满足验收，复用现有 `shared/ui`；铃铛直接从最近未读跳业务链接减少一次中转。
- **本批顺手补暂缓的拆解报告 N / 条目 R 编号、SLA 超时升级、飞书加急**：否决。用户确认不并入本批；SLA 与飞书加急属 P1 且飞书应用权限仍未开通。

## 后果

- 正面：创意临界事件全部接入站内信/待办，未读数与跳转可直达对应新页面；云端待办具备 `ref_key` 幂等与关闭能力；收件人来自云端权威权限，创意服旧库不再影响通知对象；端口契约支持远端降级，业务不被通知失败拖垮。
- 代价与运营前提：
  - 迁移 `c9e4f1a7d2b6` 仅在工作台组合为 `inbox_todos` 加列与索引（创意服 no-op），无数据删除。
  - **部署顺序**：先部署云端（新列 + `/inbox/service/*` 接口 + 新 `INBOX_SERVICE_TOKEN` 值），再部署创意服并在创意服 `.env` 配置相同的 `INBOX_SERVICE_TOKEN`（勿打印到日志）；创意服 `INBOX_REMOTE_BASE_URL` 原本用于前端代理，现在也被远端写入器复用。
  - 收件人含 `*` 超管（沿用 `reviewer_directory` 口径）；如后续觉得超管被打扰，可在云端取人实现里显式排除，需另改口径并补测试。
  - 段执行人按名字与账号/显示名精确匹配（大小写不敏感），同名多人会全部命中；自由文本与账号不一致时匹配不到就跳过，不猜测。
  - 前端链接为站内相对路径，跨产品（在工作台前端打开创意待办）不保证路由存在。
- 验证：后端 `api/tests/test_inbox_todos.py`（服务间开/更新/关闭/取消/按用户关闭/取人 token 与排除、按名字分页扫描全部命中）、`api/tests/test_teardown_notifications.py`（远端适配器载荷/缺 token/失败降级 + Q→P→W→成片事件全链路，含操作人自派执行人、移除关闭、已交片改执行人不建待办、同人别名不误关、远端模式事件立即返回且串行保持先后顺序）、`api/tests/test_migrations.py`（新 head `c9e4f1a7d2b6`）；前端 `studio/src/shared/registry/products.test.ts`、`studio/src/pages/inbox/InboxPage.test.tsx`、`studio/src/widgets/notification-bell/NotificationBell.test.tsx`（已注册路由直达、未注册/任务单旧链接回落或无入口）；契约/路由/mock 覆盖生成与 `scripts/check_agents.py`。
