# ADR-0033：消息中心合并未读消息与待办，通用任务单（可自定义步骤）

- 状态：**已接受**（2026-12-31，用户确认）
- 实现状态：**已实现**（2026-12-31）
- 领域：inbox / task_order / identity / 前端消息中心
- 关联：ADR-0031、ADR-0032

## 背景

- 站内信框架（ADR-0031）与飞书加急（ADR-0032）已落地，但只有消息、没有待办；铃铛未读数只算未读消息，无法提醒「需要我处理的事」。
- 业务（例如写脚本 → 拍摄 → 剪辑）需要任务单：发起人建单，每一步有执行人和审核人；流程并不固定，不能把步骤写死成固定枚举。
- 用户确认（2026-12-31）的三条口径：
  1. 铃铛未读数 = 未读消息 + 待处理待办，一起算。
  2. 任务单用「任务单 + 可自定义步骤（每步有执行人、审核人）」这个通用模型；看板/详情页与镜头级、业务事件触发留到后续。
  3. 建单/指派权限按现有角色体系加权限点：管理员全权，其他用户按授予。

## 决策

1. **inbox 新增待办表 `inbox_todos`**（`user_id / title / body / link_url / source / task_order_id / step_id / status / done_at`，带 user_id + status 等索引）。状态 `pending / done / cancelled`：`done` 可由用户手动完成或重新打开；`cancelled` 仅由关联业务关闭，重新打开只接受自己的 pending/done 记录。迁移 `b7177b2a307d` 接 `9bf9eef41b90`。
2. **未读口径合并**：`GET /inbox/unread-count` 返回 `{count, messages, todos}`，`count = messages + todos`；新增 `GET /inbox/summary`（铃铛汇总：`count / unreadMessages / pendingTodos / recent`，recent 为未读消息 + 待处理待办按时间倒序最多 3 条）。待办接口：`GET /inbox/todos`（分页，`status=pending|done`，不传=全部不含已取消）、`POST /inbox/todos/{id}/complete`、`POST /inbox/todos/{id}/reopen`（只能操作自己的待办，别人的返回 404）。完成/重开限流 60/分。
3. **新增注入点 `core.ports.todos`**：`TodoWriter`（`open_todo` / `close_step_todos` / `close_order_todos`），由 inbox 的 `LocalTodoWriter` 注册实现；裸函数在端口未注册时返回中性值（None / 0），业务模块不 import inbox。登记到 `PORT_CATALOG`（`api/src/api/ports.py`）。
4. **新增工作台产品模块 `task_order`**（`apps/workbench/api/src/modules/task_order`）：表 `task_orders`（title / description / status / priority / creator_id / assignee_id / reviewer_id / due_at）与 `task_order_steps`（task_order_id / seq / name / assignee_id / reviewer_id / status / review_note / submitted_at / completed_at；唯一约束 `uq_task_order_steps_order_seq`）。迁移中 `inbox_todos` 与 `task_orders` 按 `module_available` 门控，创意服不建表。
5. **状态机**：
   - 任务单：`open / completed / cancelled`；步骤：`pending / in_progress / waiting_review / done / cancelled`。
   - 建单时第一个步骤有执行人 → 步骤进入 `in_progress` 并给执行人开待办（`link_url=/task-orders/{id}`）；无执行人则步骤保持 `pending`，等待有 `task_order:manage` 的人指派后激活。
   - 提交（仅当前步骤执行人）：有审核人 → `waiting_review`，关闭执行人该步骤待办并给审核人开「审核：…」待办；无审核人 → 步骤直接 `done` 并推进下一步。
   - 审核（仅该步骤审核人）：通过 → 步骤 `done`、关闭审核待办、推进下一步（下一步无执行人则停在该步骤 `pending`）；驳回 → 回到 `in_progress`，记录 `review_note`，关闭审核待办并给执行人开「退回修改：…」待办。
   - 最后一步完成 → 任务单 `completed`，通过 `notify_users` 给发起人发「任务单已完成：标题」站内信（`link_url=/task-orders/{id}`）。
   - 取消（发起人或持有 `task_order:manage`）：任务单 `cancelled`，未完成步骤置 `cancelled`，关闭全部未完成待办。已完成的任务单不能再改/不能取消。
6. **权限**：新增 `task_order:read` / `task_order:create` / `task_order:manage`（管理员 `*` 全权，其他角色按授予）。读接口要 read，建单要 create，改单/改步骤要 manage；提交/审核/取消为参与人自助（仅需登录，服务层校验执行人/审核人/发起人或 manage）。写路由挂 `rate_limit`（create/update 用默认每分钟限额，submit/review 60/分，cancel 30/分）。
   - inbox 新增页面码 `page:inbox`（`PageSpec`，路由 `/messages`，名称「消息与待办」），`inbox:read` 通过 `pages=("page:inbox",)` 归该页门控；内置角色 editor / viewer 在加载 inbox 模块时同时带 `inbox:read` 与 `page:inbox`（创意服产品组合下都不进模板）；老库已有授权由启动引导 `migrate_roles_to_pages` 按「新受门控的码」自动补 `page:inbox`。
7. **identity 新增 `users.job_roles`**（String(128) default ''，存 JSON 数组；取值 `supervisor 主管 / director 编导 / shooter 拍摄 / editor 剪辑 / aigc`；`UserOut / UserCreateIn / UserUpdateIn` 用 `jobRoles`，patch 传 null 清空）。为后续按岗位派单/待办提供数据，本期不参与任务单自动指派。
8. **前端**：
   - 共享实体 `studio/src/entities/inbox`（api + queries，铃铛汇总 30 秒轮询）。
   - 顶栏新增 `NotificationBell`（`studio/src/widgets/notification-bell`）：红点数字（超过 9 显示 9+），下拉展示最近 3 条未读 +「查看全部」；点消息条目标记已读并进入 `/messages`，点待办条目进入 `/messages?tab=todos`；没有 `inbox:read` 权限时不渲染也不请求。
   - 新增 `studio/src/pages/inbox/InboxPage` 与共享模块 `studio/src/modules/inbox`（路由 `/messages`，入口权限 `page:inbox`，不占侧栏导航），两个应用注册表都注册；页面分「消息 / 待办」两页签（Tabs 展示未读数与待处理待办数），消息支持展开正文、点未读标记已读、全部已读；待办按待处理/已完成筛选，可完成/重新打开。

## 否决的替代方案

- **未读只算消息、待办另做红点**：两个入口两套数字，用户要分别理解；用户明确要求合并计数 → 铃铛一个总数 + 下拉混排最近未读。
- **任务单步骤写死成固定流程（写脚本/拍摄/剪辑）**：业务方实际流程不固定，写死会导致每换流程就改表/改代码 → 通用「步骤列表 + 每步执行人/审核人」，界面层将来按模板预填。
- **任务单作为通用模块放 `api/src/modules`**：目前只有工作台使用；放 `apps/workbench/api/src/modules` 并让创意服不建表（module_available 门控），符合产品模块边界。
- **把待办做成任务单的一个视图、不单独落表**：需要跨业务（任务单以外的通知/事件）复用待办，且要能手动完成并保留完成时间 → inbox 独立表 + 端口注入，业务方只调 `open_todo` 等。
- **按固定角色名判断能否建单/指派**：权限点可授予任意自定义角色，硬编码角色名无法支持 → 用权限点 `task_order:*` + 服务层参与人校验。

## 后果

- 正面：铃铛与消息页统一呈现「未读消息 + 待处理待办」；任务单后端可直接被后续看板/详情/镜头级页面与业务事件复用；待办与站内信同库同收件箱，创意服经现有远端代理直接可用。
- 代价与前提：
  - 待办由 `open_todo` 等端口函数调用，依赖 inbox 的 `LocalTodoWriter` 已注册（测试里 reset 后需重新注册）。
  - `task_order` 目前只有后端接口与权限；前端任务单列表/看板/详情页未做（下期），消息和待办里的 `link_url=/task-orders/{id}` 暂时无对应前端页，消息页当前只展示正文、不跳转该链接。
  - 创意服不建 `inbox_todos` / `task_orders` 表，但 `users.job_roles` 列随共用迁移链同步新增（已确认可接受）。
  - 岗位 `job_roles` 本期仅存储与回显，不参与自动派单。
- 验证：`api/tests/test_task_order.py`、`api/tests/test_inbox_todos.py`、`api/tests/test_user_job_roles.py`、`api/tests/test_migrations.py`、`api/tests/test_permission_coverage.py`、`api/tests/test_openapi_contract.py`；前端 `studio/src/widgets/notification-bell/NotificationBell.test.tsx`、`studio/src/pages/inbox/InboxPage.test.tsx`；`ruff`、`mypy --platform win32 src`、契约重导出、`scripts/check_agents.py`、前端 typecheck/lint/test/build。
