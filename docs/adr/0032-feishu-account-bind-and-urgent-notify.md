# ADR-0032：用户绑定飞书账号（通讯录选人）与应用内加急通知通道

- 状态：**提议**（待用户确认）
- 实现状态：**已实现**（2026-12-31）
- 领域：identity / inbox / infra
- 关联：ADR-0031

## 背景

- 站内信框架已落地（ADR-0031）。需要：①用户管理在新建/编辑用户时从飞书通讯录选择并绑定该用户的飞书账号；②通知除站内信外，可选择再发「飞书应用内加急」。
- 仓库已有飞书自建应用通知：运维页「飞书通知」组的 `FEISHU_APP_ID` / `FEISHU_APP_SECRET`，目前只被 `modules/model_driver/libtv/feishu.py` 用于给运维单接收人发 LibTV 登录通知。复用同一个应用。
- 用户确认（2026-12-31）：本期做「飞书账号绑定（含用户表单通讯录选人）+ 加急后端接口」，不做通知发送的前端入口；选人支持搜索 + 部门树；加急类型选应用内加急（urgent_app）；接受 `users` 表新增两列（77.64 旧库随共用迁移链同步加两列）。
- 飞书开放平台接口（2026-12-31 检索官方文档核对）：
  - 应用内加急：`PATCH /open-apis/im/v1/messages/{message_id}/urgent_app?user_id_type=open_id`，请求体 `{"user_id_list": [open_id]}`；应用需开启机器人能力与「应用内加急」权限；只能对当前机器人发出的消息加急。
  - 子部门：`GET /open-apis/contact/v3/departments/{department_id}/children`（`department_id_type=open_department_id`、`page_size`、`page_token`；根部门 ID 为 0），响应 `items[].open_department_id / name`。
  - 部门成员：`GET /open-apis/contact/v3/users/find_by_department`（`department_id`、`department_id_type`、`user_id_type`、`page_size`、`page_token`），响应 `items[].open_id / name / email / mobile`。
  - 发消息：`POST /open-apis/im/v1/messages?receive_id_type=open_id`。

## 决策

1. **infra 层新增 `infra/feishu` 客户端**：tenant_access_token 缓存、通讯录快照（部门树 + 成员，进程内 TTL 300 秒）、发文本消息、应用内加急；配置读运维页现有 `FEISHU_APP_ID` / `FEISHU_APP_SECRET`（运行时配置，热生效，不新增配置项）。业务模块（identity / inbox）直接用它，不反向依赖 model_driver 模块。
2. **`users` 表新增两列**：`feishu_open_id`（String(64) nullable，唯一约束 `uq_users_feishu_open_id`）与 `feishu_name`（String(64) not null default ''）。一个飞书账号只能绑一个系统用户（冲突报 40929 `FeishuAccountTaken`）。迁移 `9bf9eef41b90`（接 a9c9ad86496d）；已有用户两列为空；可逆。共用迁移链，创意服旧库同样加这两列。
3. **用户接口**：`UserCreateIn` / `UserUpdateIn` 接受 `feishuOpenId` / `feishuName`（patch 传 null 清空绑定，名字快照一并清空）；`UserOut` 回显。飞书绑定归入「展示字段」档守卫（防冒充；不能改权限高于自己的账号；改别人飞书绑定等于把加急通知改发给另一个人）。
4. **飞书通讯录接口**（identity 模块）：`GET /identity/feishu/departments`（平铺部门，根部门 id="0"）、`GET /identity/feishu/users`（`keyword` 匹配姓名/邮箱/手机号/open_id；`departmentId` 含子部门；分页 `Page`）；需要 `identity:read`（受 page:user-access 门控）。飞书未配置或接口失败 → 502（UpstreamError，带飞书错误码）。
5. **通知渠道**：`POST /inbox/notifications` 新增 `channels`（`inbox` / `feishu_urgent`，默认 `["inbox"]`）。站内信**始终落库**（权威记录）；选 `feishu_urgent` 时对每个收件人：经注入点查绑定的 open_id（未绑定跳过）→ 发一条「【站内信】标题 + 正文」应用消息 → 对该 message_id 调 `urgent_app`。响应新增 `feishuUrgent: {requested, delivered, skipped, failed, errors}`；单人失败不影响站内信与 HTTP 200。
6. **新增注入点 `core.ports.user_feishu`**：`UserFeishuDirectory.open_ids_for(user_ids)`，由 identity 实现（读 `users.feishu_open_id`）；未注册返回空映射（加急全部按「未绑定」跳过）。

## 否决的替代方案

- **复用 `modules/model_driver/libtv/feishu.py`**：业务模块之间禁止互相 import；且它只面向运维单接收人发登录通知 → 在 infra 层写窄客户端，不迁移旧代码（旧登录通知不动）。
- **前端传 open_id 但不做唯一约束**：两个系统用户可绑同一个飞书号，加急会发给错的人 → 唯一约束 + 409。
- **搜索用飞书「搜索用户」接口**：需要 user_access_token（员工登录态），应用身份不可用 → 用应用身份的通讯录快照（部门遍历 + TTL 缓存）本地过滤。
- **加急做成独立接口**：站内信与加急需要同一收件人集合与同一内容，拆开会让调用方重复传参并自行处理一致性 → 同一接口的 `channels` 可选渠道。
- **飞书配置放 `.env` / 新开关**：复用运维页已有的 FEISHU_APP_ID / SECRET（热生效），不增加部署配置。

## 后果

- 正面：用户管理可直接从飞书通讯录选人绑定；站内信接口支持可选飞书应用内加急，失败不影响站内信；不新增运维配置项。
- 代价与前提：
  - 飞书自建应用需在开发者后台补权限：通讯录读取（任一通讯录读取权限如 contact:contact.base:readonly / contact:department.base:readonly / 以应用身份访问通讯录）、机器人能力、「应用内加急」权限（Send Buzz in app）；通讯录权限范围 / 应用可用范围要覆盖被选与被通知的成员。缺权限时接口返回 502（带飞书 code/msg）。
  - **真实飞书环境未联调**：本机没有运维页飞书配置与真实凭据。`infra.feishu` 的 HTTP 交互由 `api/tests/test_feishu_directory.py` 用 httpx MockTransport 验证（路径/参数/解析），加急链路由 `api/tests/test_inbox.py` monkeypatch `infra.feishu` 验证；官方文档的参数名已逐项核对，上线前需在测试租户实测通讯录拉取与加急。
  - 通讯录快照缓存在进程内（TTL 300 秒，多实例不共享）；通讯录变动最多迟 5 分钟，接口支持 `refresh=true` 强制刷新。
  - 加急按收件人串行（每人 2 次飞书调用），收件人多时耗时会线性增长。
  - 创意服不加载 inbox 模块，不跑加急逻辑；`/identity/feishu/*` 属 identity 公共模块路由，创意服启用远端身份时经 `RemoteProxyMiddleware` 转发到云端。
- 验证：`api/tests/test_feishu_binding.py`（绑定/唯一冲突/清空）、`api/tests/test_feishu_directory.py`（MockTransport 下的部门/成员/筛选/分页/未配置 502）、`api/tests/test_inbox.py`（加急渠道成功/未绑定跳过/失败不拖垮站内信/默认不触发）；`ruff`、`mypy --platform win32 src`、契约重导出、全量后端测试与前端 typecheck/lint/test。
