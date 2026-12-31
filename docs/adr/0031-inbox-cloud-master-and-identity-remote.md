# ADR-0031：站内信以云端为主库，创意服远端接入账号与消息

- 状态：**提议**（待用户确认）
- 实现状态：**已实现**（2026-12-31）
- 领域：inbox / identity / api 装配
- 关联：—

## 背景

- 同一仓库两个产品：AI 工作台跑在云端 ECS（`APP_PRODUCTS=workbench`，阿里云 RDS PostgreSQL 18 库 `yufan_aistudio`）；混剪 + 拆解（创意服）跑在局域网 `192.168.77.47`（`APP_PRODUCTS=creative`），连 `192.168.77.64` 的旧生产库 `yufan_studio`。两边各自部署、各自一份数据库。
- 需求：做「站内信 / 消息中心」，要求 AI 工作台与混剪工作台**同一账号、同一收件箱**；创意服**继续留在局域网、数据库不动**（用户 2026-12-31 确认）。
- 只读核对（2026-12-31）：
  - 两边 `users` 同源（RDS 是从旧生产库恢复的副本）：同一 username 的 `id` 完全一致；云端 41 个用户、创意服 38 个，云端多 3 个（`yfdongke123`、`yflaoban123`、`yfrunxia123`）。
  - 两边 `JWT_SECRET` 不同（sha256 前 12 位不同）。
  - 云端 `role_permissions` 93 条、**不含** mixcut/teardown 权限码；创意服库 96 条，含 `mixcut:*` / `teardown:*` 13 条。
  - 仓库此前没有任何邮件 / SMTP / 站内消息模块。

## 决策

1. **消息数据唯一主库放云端 RDS**：新增工作台产品模块 `apps/workbench/api/src/modules/inbox`（表 `inbox_messages` + `inbox_receipts`，只在工作台产品组合下加载）。创意服配置 `INBOX_REMOTE_BASE_URL` 后，`/api/v1/inbox/*` 由 `RemoteProxyMiddleware` 整体转发到云端（透传用户 `Authorization` 令牌），创意服本地不落消息数据。**迁移在创意服产品组合下为 no-op**（检查 `module_available("inbox")` 为假则跳过建表），创意服旧库不新增任何表（共用迁移链只推进 `alembic_version` 一行版本号）。
2. **账号以云端 identity 为唯一权威源**：创意服配置 `IDENTITY_REMOTE_BASE_URL` 后，`/api/v1/identity/*`（登录、刷新、登出、改密、会话、用户与角色管理）经 `RemoteProxyMiddleware` 整体转发到云端。请求主体解析改用 `RemoteIdentityPrincipalResolver`：用原始令牌调云端 `GET /identity/me`（创意服**不本地验签、不需要与云端共用 `JWT_SECRET`**），账号停用 / 改密 / 会话吊销即时生效。切换后创意服原有本地签发的令牌不被云端接受，用户需重新登录一次。
3. **创意权限保留本地叠加**：云端 `/identity/me` 返回的权限里没有 `mixcut:*` / `teardown:*`，远程解析器再合并创意服本地库解析出的这两个前缀的权限码（其余权限以云端为准；云端返回 `*` 时不合并）。本地用户不存在的账号（如云端新增的 3 个）只拿云端权限，需要同步用户到旧库并授权后才拥有创意权限。
4. **服务间通知通道**：云端 `POST /inbox/notifications` 用 `X-Inbox-Service-Token` 请求头校验（配置 `INBOX_SERVICE_TOKEN`；未配置即一律拒绝）。新增注入点 `core.ports.notifications`（`notify_users()`，业务模块不 import inbox 模块）；云端 `inbox` 模块注册本地发送器直接落库，未注册时返回 0（中性值）。创意服侧的「事件触发通知」留待下一期（届时注册远程发送器调云端接口）。
5. **本期明确不做**：用户间私信、业务事件触发接入（任务 / 拆解完成等通知）、前端铃铛与消息页。本 ADR 只落框架与通道，后续在此之上迭代。

## 否决的替代方案

- **把创意服数据库迁到云端（或让创意服直连云 RDS）**：否决。创意服要留在局域网、库不动是前提；跨公网连 RDS 需开公网地址 + 白名单（出口 IP 变动即断），拆解任务高频读写延迟不可控；云端库没有 mixcut/teardown 业务表，公共表合并还要处理重复与引用。
- **两库各自存消息再同步（双写 / 事件同步）**：否决。「同一收件箱」要跨库一致，双写冲突与补偿的复杂度远高于一个主库，还会出现两端未读数对不上的窗口。
- **同步一份 identity 表（账号表双向同步）**：否决。停用 / 改密 / 权限调整有延迟且会分叉；每请求远程 `/me` 没有这份数据副本，也就没有同步问题。
- **要求两边共用 `JWT_SECRET`、创意服本地验签**：否决。多一个必须人工同步的密钥，改密泄露影响面更大；让创意服直接把令牌交给云端验更干净，也不用改创意服既有密钥配置。
- **创意服另建一套用户与登录**：否决。与「同一账号」矛盾。
- **创意服直连云端 API（浏览器跨域）而不过中间件**：否决。需要放宽云端 CORS、暴露云端地址给局域网浏览器，且创意服前端要多配一套 base URL；代理到本地同源更稳。
- **把 `inbox` 做成公共模块、两端共用迁移链建表**：否决。会让创意服旧库多出两张用不到的表，与「数据库不动」不符。

## 后果

- 正面：创意服业务库与对象存储完全不动（不新增表）；消息与账号一处权威；两端仍是同源 `/api/v1/inbox/*` 与 `/api/v1/identity/*` 路径，前端不用改请求习惯；未启用远程配置时（本地开发 / 全量测试）行为与改造前完全一致。
- 代价与前提：
  - 创意服 `.env` 需配置 `IDENTITY_REMOTE_BASE_URL`、`INBOX_REMOTE_BASE_URL`（云端 API 根，如 `http://8.148.228.101:8080/api/v1`）；云端配 `INBOX_SERVICE_TOKEN`（创意服侧接入通知发送时配同一个值）。切换后创意服用户需重新登录一次（本地旧令牌云端不认）。
  - 创意服每个带令牌的请求多一次云端 `/identity/me` 调用（公网 HTTP）；云端不可达时返回 503（不放行）。
  - 创意服本地 identity 端口（`account_status`、`org_directory`、`reviewer_directory` 等）仍读 77.64 旧库：云端新增/停用账号与本地不同步，worker 的账号状态判断仍看旧库；后续可把这些端口也远程化。
  - 创意服侧「事件触发通知」与远端发送器本期未做（`notify_users` 在创意服上无实现 → 返回 0）。
  - 云端当前是 IP + HTTP（无证书），服务间流量未加密；接域名/HTTPS 时再收口（与现状一致）。
- 验证：
  - 新增测试：`api/tests/test_inbox.py`（服务令牌 403 / 投递 / 收件箱 / 未读数 / 已读 / 全部已读 / unreadOnly / 权限 / `notify_users` 端口）、`api/tests/test_remote_channel.py`（代理转发与 502 信封 / 前缀边界 / 远程解析器 200 / 401 / 5xx / 网络错误 / 本地创意权限合并 / 无解析器回退 JWT）；
  - 守卫：`tests/test_architecture.py`、`tests/test_route_policy.py`（`POST /inbox/notifications` 豁免）、`tests/test_permission_coverage.py`、`tests/test_migrations.py`（head `a9c9ad86496d` 与模型零差异）、`tests/test_openapi_contract.py`、`scripts/check_agents.py`；
  - 静态：`ruff check src tests migrations ../apps/workbench/api/src` 通过；`mypy --platform win32 src` 298 文件通过（`apps/workbench/api/src` 仅剩 2 处既有报错：`task/feed_schema.py:24`、`template_pack/rewrite_debug.py:118`）；
  - 产品组合验证：`APP_PRODUCTS=creative` 发现模块不含 `inbox`、内置角色不含 `inbox:read`（不会往创意服旧库同步该权限）；`APP_PRODUCTS=workbench` 含；
  - 未验证：真实云端 ↔ 创意服跨机联调（本机没有两端同时配远程模式的环境）；前端铃铛与消息页（本期不做）。
