# ADR-0034：消息发布入口（inbox:send）与用户目录注入口

- 状态：**已接受**（2026-12-31，用户确认）
- 实现状态：**已实现**（2026-12-31）
- 领域：inbox / identity / 前端消息中心
- 关联：ADR-0033、ADR-0031

## 背景

- 站内信目前只有业务模块通过服务间接口或端口发通知（`POST /inbox/notifications` 需服务令牌，不能给前端）。管理员需要一个面向系统内用户的发布入口：在消息与待办页选择人员并发布消息通知。
- 用户确认（2026-12-31）口径：
  1. 入口放在「消息与待办」页（`/messages`）右上角；
  2. 接收人从系统内启用用户里搜索并多选（可配合角色筛选）；
  3. 权限新增权限点 `inbox:send`（管理员自动拥有，其他角色/个人按现有授权体系授予）；
  4. 发布时可勾选同时发飞书应用内加急。

## 决策

1. **权限点 `inbox:send`**：声明在 inbox 模块（分组「消息中心」，`pages=("page:inbox",)`）。超级管理员持 `*` 自动可用；其他角色/个人按现有授权体系显式授予。沿用既有页面门控语义：接口码只有在至少一个声明它的页面被授予时才生效，因此角色编辑时需同时授予 `page:inbox`（内置角色 editor/viewer 已带页面码；权限目录里 `page:inbox` 自动列出关联接口 `inbox:read, inbox:send`，`effective-permissions` 的 `gatedOff` 可解释 403）。**不改为授权时自动补页面码**：那会破坏 `tests/test_pages.py` 保护的「关掉页面 ⇒ 其接口失效」语义。
2. **发布接口 `POST /inbox/messages`**（需登录 + `inbox:send`，限流 30/分）：入参 `{recipientIds, title, body?, feishuUrgent?}`；校验收件人去重后非空且全部为启用用户（不存在/已停用返回 400）；按既有 `deliver` 落站内信（`kind=direct`、`sender_id/sender_name` 为当前用户、`source=workbench`），勾选 `feishuUrgent` 时走既有「发飞书应用消息 + 应用内加急」通道（未绑定飞书者跳过，失败不影响站内信）；返回 `InboxNotificationOut`（`messageId / delivered / feishuUrgent`）。
3. **选人接口**（均需 `inbox:send`）：`GET /inbox/recipients`（分页；`keyword` 匹配姓名或账号；`roleId` 按角色筛选；只返回启用用户，含 `displayName / username / jobRoles / roleNames`）；`GET /inbox/recipient-roles`（角色筛选下拉）。`/identity/users` 需要 `identity:read`，只被授予 `inbox:send` 的人不能依赖它。
4. **新增注入口 `core.ports.user_directory`**：`UserDirectory`（`search_active_users` / `list_roles` / `active_user_ids`），由 identity 的 `IdentityUserDirectory` 实现并注册（只读查询 users / roles / user_roles，不暴露邮箱、手机号、密码等字段）；已登记 `PORT_CATALOG`。未注册时返回中性值（空页、空角色列表、`active_user_ids` 返回 None 跳过收件人存在性校验）。inbox 只依赖端口，不 import identity。
5. **前端**：`/messages` 页右上角新增「发布消息」按钮（`useCan('inbox:send')` 才显示，无权限不渲染也不请求选人数据）；`SendMessageModal` 弹窗包含接收人多选（搜索 250ms 防抖 + 角色筛选 + 分页，已选跨搜索/翻页保留，可移除）、标题（必填）、正文（可选）、飞书加急开关；提交调用 `POST /inbox/messages`，成功后 toast 汇总发送人数与飞书加急成功/跳过/失败统计并关闭弹窗。新增 shared 实体 hooks：`useInboxRecipients` / `useInboxRecipientRoles` / `useSendInboxMessage`（成功后失效 inbox 命名空间）。
6. **不做**：不接受飞书通讯录里尚未建系统账号的人作为接收人；不做全体成员/按角色整体群发（本期为选人）；不做富文本/附件；无数据库迁移。

## 否决的替代方案

- **复用 `GET /identity/users` 选人**：该接口要 `identity:read` 且受 `page:user-access` 门控，只授 `inbox:send` 的人打不开选人列表 → 新增窄权限的选人接口 + 用户目录端口。
- **inbox 直接查 `users` 表或 import identity**：违反模块边界（`test_architecture` 禁止业务模块互相 import）→ 走 `core.ports.user_directory`。
- **发布复用 `POST /inbox/notifications`（服务令牌）**：前端不能持有服务间令牌 → 面向用户的 `POST /inbox/messages` + 用户权限。
- **权限仅超级管理员**：用户确认用权限点 `inbox:send`，便于后续授予其他角色。
- **只授 `inbox:send` 时自动补 `page:inbox`**：会让页面门控出现「关掉页面但接口仍可用」的例外，破坏既有语义 → 保持显式授予并在权限目录展示关联关系。

## 后果

- 正面：有权限的管理员可在消息页直接向选定人员发通知（可选飞书加急），选人不需要额外的身份管理权限；权限目录能看到 `page:inbox` 与两个接口码的关联。
- 代价与前提：
  - 新建自定义角色若要发布消息，需同时勾选页面码 `page:inbox` 与接口码 `inbox:send`（与现有页面门控规则一致）。
  - 飞书加急仍依赖运维页飞书配置与用户绑定的 `feishu_open_id`；未绑定者记 skipped。
  - 发布的消息为 `kind=direct`、来源 `workbench`，收件箱列表不单独显示发件人姓名（正文已含所需信息，弹窗不填链接）。
- 验证：`api/tests/test_inbox_send.py`（6 条：权限/真实角色授权门控/投递/校验/飞书加急/选人与角色筛选）；`api/tests/test_pages.py`、`test_permission_coverage.py`、`test_ports.py`、`test_openapi_contract.py`；前端 `studio/src/pages/inbox/InboxPage.test.tsx`（发布弹窗流程与无权限隐藏）、`endpoints.test.ts`；`ruff`、`mypy`、契约重导出、前端 typecheck/lint/test/build。
