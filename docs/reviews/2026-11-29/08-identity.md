# 身份与权限深审（api/src/modules/identity）

## 1. 范围与边界

- 审查单元：`api/src/modules/identity` 全部 18 个 py 文件（共 6685 行）：`service.py`(2629)、`repository.py`(743)、`schema.py`(600)、`router.py`(513)、`purge.py`(352)、`permissions.py`(325)、`cli.py`(296)、`models.py`(259)、`errors.py`(242)、`throttle.py`(189)、`policy.py`(103)、`principal.py`(83)、`__init__.py`(72)、`health.py`(68)、`seed.py`(67)、`dependencies.py`(62)、`org_directory.py`(56)、`account_status.py`(26)。
- 面向的核心件：`core/security.py`(349)、`core/authz.py`(117)、`core/permissions.py`(157)、`core/pages.py` 的 `gate()`、`core/context.py` 的 `CurrentUser`、`core/audit.py`、`api/authn.py`(90)、`api/deps.py`(221)、`core/ports/accounts.py`(83)、`core/ports/org_directory.py`(129)、`db/app_meta.py`、`db/session.py`、`api/errors.py`。任务书里的 `api/src/api/accounts.py` 不存在，账号面以 `core/ports/accounts.py` + `identity/account_status.py` 代偿。
- 测试阅读：`test_identity_api.py`、`test_sessions.py`、`test_login_gate.py`、`test_password_offload.py`、`test_identity_{audit,guardrails,layers,layers_api,purge}.py`、`test_authz.py`、`test_permissions.py`、`test_permission_{coverage,exceptions,tree}.py`。测试只作覆盖度参照，不当正确性证明。
- 边界：不评审任何业务模块；其它模块对账号状态的消费只按端口契约（`AccountStatusChecker` / `OrgDirectory`）看待。只读源码与只读 git，未运行构建或测试（见 §7）。
- 依赖方向核对：`identity → core / db / api.deps`，`api.deps` 不反向 import 身份模块，`core/security.py` 不认识 identity——单向依赖成立。

## 2. 结论摘要

主干是可信的：JWT 显式校验 `typ`/`exp`/`iat`（`core/security.py:284-311`），令牌解析每请求回库（`principal.py:42-83`），会话表承担「登出即失效、踢下线、我的设备」（`service.py:567-781`），refresh 轮换用条件更新而非读-比较-写（`service.py:692-708`），口令只有一个写入点 `set_password`（`service.py:2358-2371`），提权面四个入口共用 `_guard_target_not_above` / `_guard_permission_grant`（`service.py:2427-2597`），四层授权与页面门控只有一个求值实现（`core/authz.py:73-117`）。

仍有 **1 High / 7 Medium / 6 Low**。High 不在鉴权主链，而在启动引导：`prune_stale_permissions` 每次启动都按「当前目录」删除授权行，却既没有兄弟函数那句「目录为空就什么都别做」的护栏（`service.py:2035-2042` vs `2103-2122`），又让权限快照的「只增不减」保护（`service.py:2056`）无法把它删掉的东西补回来。同一份引导里「加」有护栏、「减」没有，是本轮最值得先修的一条。

其次是口令闸门的一条漏网路径（`update_me` 先查库、后排队，`service.py:877`/`884`），以及三处「敏感动作没留痕 / 换条路径就少一道校验」的不对称：自助改邮箱（`M3`）、敏感写路径审计（`M4`）、最后一个超管检查的 TOCTOU（`M5`）。

## 3. 发现

### H1 权限码清理没有「目录为空」护栏：一次漏调发现流程就能删空所有人的权限，且不会自愈

- 证据：`api/src/modules/identity/service.py:2103-2121`（`known = catalog.codes()` → `stale()` → `drop_codes` / `drop_permission_codes` → `commit()`）；对照同一文件 `2035-2042` 的兄弟函数在目录为空时**明确跳过**并 `logger.error`；引导顺序 `2612`（`ensure_team_permissions`）→ `2620`（`migrate_roles_to_pages`）→ `2621`（`prune_stale_permissions`）；快照写入是单调并集 `2056`（`declared | previous`），新增判定是 `fresh = declared - set(previous)` `2051-2052`。
- 触发与后果：任一进程调用 `bootstrap()` 时 `catalog` 为空或偏小——正是 `2037-2040` 自己点名的场景（脚本直接实例化服务、CLI 忘了先 `discover_modules()`、测试清过目录缓存后重跑引导）。`_known_permission` 只对 `*` 放行（`service.py:303-307`），于是**所有具体码**都在 `stale` 里：`role_permissions` 与 `permission_grants` 三层被整批删除并提交；`ensure_team_permissions` 因为 `app_meta` 标记还在（`1907-1909`）不会重播，团队基础权限一起消失。全站非超管的下一个请求就只剩 `*` 那一类人还能用，而库里看起来「配置合法」。第二种触发是**版本回滚**：旧版本声明更少，`prune` 会把新版本模块的码当成「已下线」删掉；再升回新版本时 `fresh` 为空（快照单调保留着这些码），`sync_builtin_role_permissions` 不会被调用，`prune` 也不会恢复——权限永久缺失，只能人工重勾。
- 最小修复属主：`modules/identity/service.py::prune_stale_permissions`——入口处加与 `sync_new_permissions` 同形的 `if not known: logger.error(...); return {"layers": [], "roles": []}`；删除范围改为「快照曾见过 **且** 当前目录没有」的码，而不是「当前目录没有」。
- 验证：目录清空后跑 `bootstrap()`，断言 `permission_grants` / `role_permissions` 行数不变；构造「大目录快照 + 小目录进程」断言只删旧码、且升级回来后 `sync` 能把角色权限补回（该用例现在会红）。
- **状态（2026-11-29）**：已修复最小护栏——`prune_stale_permissions` 在目录为空时直接返回，不删任何授权；回归用例锁定。

### M1 第五条 scrypt 路径把口令闸门装在了「已经借到连接」之后：邮箱改绑的并发请求可以顶满连接池

- 证据：`service.py:877`（`user = await self._require_user(actor.id)` 先查库）→ `879-883`（判 `email_changed`）→ `884`（`async with password_slot()`）→ `885`（验密）。同一文件的自助改密把闸门放在 `_require_user` **之前**（`909-911`），并写明理由（`901-903`：放后面「旧口令传错时只花一次哈希…可以无限重放」）；管理员重置同样前置（`1168-1169`）。`tests/test_login_gate.py:14-16` 自己声明「覆盖全部会算 scrypt 的路径」。
- 触发与后果：同一账号（或大量账号各带一个只读令牌）并发 `PATCH /identity/me` 且 `email` 变化，口令错误即可无限重放：每个请求先取走一条数据库连接，再在闸门里排队等 2~4 个 scrypt 名额；40 并发即把连接池（默认 5+10）占满，所有要查库的接口一起变慢。这正是 `R7-01 / R8-01 / R9-01` 反复踩过的形状，只是换了一个入口；而失败计数键是 `pw:{user.id}`（`887-889`），`reject` 要到第 6 次才 429，前 5 轮足以打出峰值。
- 最小修复属主：`service.py::update_me`——把 `_require_user` 一并挪进 `password_slot()`（与 `change_password` 同构），失败分支在闸门内 `rollback()` 后再计惩罚（对齐 `913-916`）。
- 验证：把 `test_login_gate.py` 的 `_connection_peak()` 套到「40 并发改邮箱（口令错）」，断言峰值 ≤ `_HASH_WORKERS`；现在应为 `40` 附近。
- **状态（2026-11-29）**：已修复。`update_me` 在带 email 时先进入 `password_slot` 再取用户；失败分支 rollback 后计惩罚。并发峰值用例已补。

### M2 令牌已过期时点「退出登录」返回 200，但会话没被吊销，refresh 仍可换票最长 7 天

- 证据：`service.py:719-728`——`decode_access_token(token)` 抛 `Unauthorized`（含 `ExpiredSignatureError`，见 `core/security.py:299-302`）后 `except Unauthorized: return`；`713-718` 的文档把「幂等」定义为「令牌过期也算成功」。吊销只走 `sessions.revoke(sid, ...)`（`729-733`），而 `sid` 只能从**未过期**的令牌里读。refresh 侧只看会话与 `refresh_jti`（`641-642`）和改密时间（`669-675`），不关心 access 是否过期；refresh 默认 TTL 7 天并滑动续期（`core/security.py:269-280`、`service.py:683-687`）。
- 触发与后果：用户离开超过 `access_token_ttl_seconds`（默认 7200s）后回到旧标签页点退出，或前端在 access 过期后用「旧 access + 仍有效的 refresh」调登出：服务端 200「已退出」，会话行 `revoked_at` 仍是 NULL。共用电脑/被盗设备上，攻击者手里的 refresh 仍能续出新的 access，直到 7 天窗口结束或被管理员踢下线——与「登出 = 立刻切断」的承诺相反。
- 最小修复属主：`service.py::logout_by_token`——签名/`typ`/`sub` 校验通过但**仅 `exp` 过期**时仍按 `sid` 吊销（解析时对 `exp` 单独失败关闭）；或允许请求体带 refresh 令牌，按 `sid` 吊销。
- 验证：签一张 `expires_in=-1` 的 access（或用 `create_access_token(..., expires_in=1)` 后 sleep），登出，断言 `user_sessions.revoked_at` 非空、`POST /refresh` 返回 40122。
- **状态（2026-11-29）**：已修复。新增 `decode_access_token_allow_expired`，登出在 access 过期时仍读 `sid` 并吊销；签名/typ/sub 仍严格校验。回归用过期票登出后 refresh 返回 401。

### M3 自助改邮箱有两条路：`/me` 要当前口令，`/users/{自己}` 不要——同一个人、同一个动作、两档校验

- 证据：`service.py:140-142` 写明「找回入口（邮箱）…自助路径还要求再验一次当前口令（update_me）」；`update_me` 在 `879-891` 校验 `current_password` 并计失败；而管理员入口的守卫整体在「目标是自己」时被跳过：`1063-1069`（`if user.id != actor.id:` 才走 `_guard_target_not_above` / `_guard_display_target`），`1096-1098` 随后无条件下写 `_PROFILE_FIELDS`（含 `email`）。`UserUpdateIn` 根本没有 `current_password` 字段（`schema.py:129-147`）。`tests/test_identity_api.py:1015-1027` 把「改自己的邮箱不需要口令」固化成期望。
- 触发与后果：持有一张被盗 access（账号恰好有 `identity:update`）的攻击者，走 `PATCH /identity/users/{自己的 id}` 直接改绑邮箱，无需知道口令；这正是 R7-03 想拦的「拿到令牌 → 账号接管的第一步」。等邮箱找回上线后，这条路径就是永久接管（改绑邮箱 → 找回 → 改密），而被绕过的恰恰是文档声称存在的那道再认证。
- 最小修复属主：`service.py::update_user`——`user.id == actor.id` 且写 `_RECOVERY_FIELDS` 时，复用 `update_me` 的「当前口令再认证」分支（或在服务层拒绝自助经管理入口改邮箱，强制走 `/me`）。
- 验证：对本人 `PATCH /users/{self}` 传 `{"email": ...}` 不带口令，断言 400/401（现在 200）；带正确口令才 200；并补一条「委派角色仍不能改他人邮箱」的回归（已有）。
- **状态（2026-11-29）**：已修复。本人经 `/users/{self}` 写邮箱直接 400，提示走 `/identity/me` 并输入当前密码；旧测试已改写。

### M4 敏感写路径的审计覆盖是「按接口挑的」，不是「按动作定的」：邮箱改绑、管理员踢下线、小组改名、登出都只写日志

- 证据：审计只出现在 `change_password`(`934-940`)、`create_user`(`1031-1041`)、`update_user` 的**启停分支**(`1104-1113`)、`set_user_roles`(`1141-1150`)、`reset_password`(`1180-1186`)、`deactivate_user`(`1205-1211`)、角色/小组/团队的增删改（`1299-1309`、`1336-1349`、`1371-1377`、`1398-1404`、`1510-1516`、`1545-1551`、`1588-1598`、`1615-1621`、`1654-1660`、`1688-1694`、`1739-1745`）；缺失处：`update_me` 全函数无审计（`865-896`，含改邮箱）；`update_user` 的邮箱/昵称分支只走到 `1096-1103` 与 `1114` 返回，无审计；`revoke_user_sessions` 只有 `logger.info`（`771-781`）；`update_group` 只有 `logger.info`（`1520-1536`）；`logout_by_token` 无审计（`712-733`）。
- 触发与后果：攻击者先改绑邮箱（M3）再被管理员踢下线时，`app audit` 里能看到的只有「管理员重置密码」这类强动作；邮箱何时被谁改成什么、哪台设备被踢，全在滚动日志里，一轮日志轮转即不可追溯。`purge.py:320-341` 的注释正是这条纪律的原文（「批量清理最容易变成查不出来的事」），说明缺口是实现漂移而非取舍。
- 最小修复属主：`service.py::update_me` / `update_user` / `revoke_user_sessions` / `update_group` / `logout_by_token`——统一走已有的 `_audit_change`，`detail` 只放字段名与新旧值的非敏感部分（邮箱可只记 `email` 变更标记，不记完整地址）。
- 验证：`test_identity_audit.py` 增四条：自助改邮箱、管理员改他人邮箱、管理员踢下线、小组改名，分别断言对应 `action` 落库且 `detail` 不含口令/令牌。
- **状态（2026-11-29）**：已修复。`update_me`（`identity.me.update`，只记字段名与 `emailChanged`）、`update_user` 非启停分支（`identity.user.update`）、`revoke_user_sessions`、`update_group`、`logout_by_token` 都接上 `_audit_change`；启停审计补 `fields`。四条回归已加。

### M5 「至少保留一个启用超管」是 flush 后数一遍，没有锁也没有串行化：两个管理员互相停用可以同时通过

- 证据：`service.py:2590-2597`（`count_active_superusers() == 0` 才抛 `LastSuperuser`）；统计实现 `repository.py:160-231`（三次 `SELECT`，无 `FOR UPDATE`，全模块 grep 无行锁/咨询锁）；判定点与提交点分离：`update_user` `1100-1103`、`set_user_roles` `1137-1139`、`deactivate_user` `1202-1204`、`deactivate_many` `1230`、`update_role` `1333-1335`、`delete_role` `1395-1397`。
- 触发与后果：A、B 都是唯一两个启用超管，任一超管并发发起「停用对方」（或一个停用、另一个撤超管角色）。T1 flush 后数到「B 还启用」=1 通过；T2 flush 后数到「A 还启用」=1 通过；两者在 READ COMMITTED 下互不可见彼此的未提交行，双双提交 → 启用超管归零。之后所有管理面写操作恒报 `LastSuperuser`，恢复只能 `app create-admin` 或改库——这正是模块文档第 2 条红线（`service.py:5`）承诺要挡住的结果。
- 最小修复属主：`service.py::_guard_has_superuser`——把「数超管」改成在同一事务里对超管集合加锁（PG 用 `SELECT … FOR UPDATE` 锁定 `user_roles`/`users` 相关行，或一张固定的 `app_meta` 行做互斥），或改为「更新 + 一次条件计数」的原子 SQL。
- 验证：两个连接各自 BEGIN、停用对方、flush、计数都过 1，然后各自 COMMIT，断言最终至少一个仍启用（现在会双双成功）；sqlite 下可用单连接顺序复现「双通过」再切 PG 验锁。
- **状态（2026-11-29）**：已修复。`_guard_has_superuser` 先取事务级 advisory lock 再计数（PG），sqlite 依赖写锁串行；锁覆盖「改超管 + 数超管 + 提交」整段。锁接线有单测，跨库并发验证仍需 PG 环境。

### M6 `purge-users` 的超管口径与鉴权侧不同源：个人 `*` 账号既不打 `[超管]` 标记，也不要求 `--include-admins`

- 证据：`purge.py:174-187` 与 `190-207` 只认 `Role.is_superuser`；对照鉴权侧同源定义 `repository.py:160-221`（角色 `is_superuser`、角色权限里的 `*`、个人 `*`、小组 `*` 四路并集）与 `service.py:254-255`（`*` ∈ permissions 即超管）。个人 `*` 是合法状态：`set_user_permissions` 允许超管授出（`1683-1686`），`resolve_identity` 对此短路为全集（`542-545`、`core/authz.py:89-94`），并有专门用例 `test_identity_layers.py:175`。
- 触发与后果：只有个人 `*`（或角色权限里字面量 `*`、小组 `*`）的超管等价账号会被 `--delete` 当成普通账号：预演清单不标 `[超管]`、不加 `--include-admins` 也放行。若同时命中「其余超管也在这批里」的另一半条件未触发（例如另一名超管是 `*` 等价而非角色超管），清理后启用超管可能归零；而 `_active_superusers_outside` 的计数同样只看角色超管，无法发现这件事。至少「谁被当成超管删了」在报告里看不见。
- 最小修复属主：`purge.py`——`_superuser_ids` / `_active_superusers_outside` 改为复用 `UserRepository.active_superuser_ids()`（口径单一来源），报告增加 `isSuperuserEquivalent`。
- 验证：给普通账号授个人 `*`，`--pattern '<name>' --delete`（不带 `--include-admins`）断言被 blocker 拒绝；预演 JSON 里该账号标记为超管。
- **状态（2026-11-29）**：已修复。`purge` 的「超管」与「剩余启用超管」都复用 `UserRepository.superuser_equivalent_ids`（新增 `active_only` 参数）；个人 `*` / 小组 `*` / 角色 `*` 与鉴权侧同源。回归覆盖个人 `*` 被标记且被 blocker 拦下。

### M7 内置角色按 `code` 认领，却不校验 `is_builtin`：一个同名的用户自建角色会被灌入整份内置权限

- 证据：`service.py:1941-1944`（`get_by_code(spec.code) is not None` 就 `continue`，不看 `is_builtin` / `is_superuser`）；`1984-1999`（`sync_builtin_role_permissions` 同样只按 `code` 匹配，然后 `set_permissions(role.id, current ∪ spec.permissions)`）；`create_role` 只挡 code 重复（`1276-1278`），`RoleCreateIn.code` 允许 `editor` / `viewer` / `asset_specialist`（`schema.py:258-263`）；`delete_role` 的 `BuiltinRoleLocked` 只看 `is_builtin`（`1382-1383`）。
- 触发与后果：库里先存在一个用户自建的 `editor`（旧库恢复、早期手工建号、或首次引导前就调过 API），启动时 `ensure_builtin_roles` 跳过它，随后 `sync_new_permissions` 首次全量补齐（`2047-2049`）把 `task:*`、`library:*`、`page:*` 一整套灌进这个「普通角色」；同时它 `is_builtin=False` 可以被删除。管理员以为自己在用一个自建的精简角色，实际持有了编辑的全部权限，且界面上的「内置」标记缺失。
- 最小修复属主：`service.py::ensure_builtin_roles`——命中 code 时校验 `is_builtin`（不一致则报错并拒绝启动，或原地标记为内置并在审计里留一条），`sync_builtin_role_permissions` 只对 `is_builtin=True` 的角色补齐。
- 验证：手工插入 `code='editor'`, `is_builtin=False` 的角色，跑 `bootstrap()`，断言启动失败（或该角色权限不变）且审计有记录；现有 `test_identity_api.py:533` 的幂等用例保持绿。
- **状态（2026-11-29）**：已修复。`ensure_builtin_roles` 命中同名非内置角色直接报错拒绝启动（提示先改名/删除）；`sync_builtin_role_permissions` 只对 `is_builtin=True` 的角色补齐。回归把 `editor` 标记为非内置后断言引导拒绝，并在 finally 还原。

### L1 `displayName: null` 没被 schema 拒绝，直落库约束后变成 409「数据冲突」

- 证据：`schema.py:130`（`display_name: str | None = None`，无 `_reject_null_active` 那样的 validator，对比 `149-161`）；`service.py:892-895`（`update_me`）与 `1096-1098`（`update_user`）直接 `setattr`；`models.py:40`（`nullable=False`）；`api/errors.py:64-69`（`IntegrityError` → 409 通用文案）。
- 触发与后果：前端「昵称没填」发 `null` 是常见形状，用户收到 409「数据冲突，请检查唯一性或关联引用」——与真实原因（字段不能为空）无关，排障会被引向唯一性/外键。`is_active` 已经专门加过 `mode="before"` 的 null 守卫，这里漏了同一条纪律。
- **状态（2026-11-29）**：已修复。`UserUpdateIn` / `ProfileUpdateIn` 的 `display_name` 显式 null → 422；回归覆盖管理入口与 `/me`。
- 最小修复属主：`schema.py`——`display_name` 加 before-validator（`null` → 422，或显式语义化为空串）。
- 验证：`PATCH /identity/me` 与 `/users/{id}` 传 `{"displayName": null}` 断言 422 且响应 `code` 是校验类而非 409。

### L2 `create_access_token(extra=...)` 用 `payload.update(extra)` 合并，可以覆盖 `sub`/`exp`/`typ`/`sid`

- 证据：`core/security.py:225-253`，覆盖发生在 `250-252`（`if extra: payload.update(extra)`），其后没有任何保留键保护；`_decode` 只校验 `typ` 等于调用方期望值、`sub` 非空（`307-311`）。
- 触发与后果：今天无调用方使用 `extra`（全仓 grep 只有定义），属于潜伏面：下一个想塞 `tenant`/`device` 的调用方，若 `extra` 来自请求或配置，就能覆盖 `sub` 造出他人的身份，且签名依然有效。既有测试覆盖不到。
- 最小修复属主：`core/security.py::create_access_token`——保留键白名单（`sub/exp/iat/iat_ms/typ/sid` 在 `update` 之后重设或命中即 `ValueError`）。
- 验证：`create_access_token("a", extra={"sub": "b"})` 断言抛错或解码后 `sub == "a"`。
- **状态（2026-11-29）**：已修复（此前批次）。`create_access_token` 只合并不与保留键冲突的 extra，`sub/exp/typ/sid` 不能被覆盖。

### L3 `verify_password` 信任哈希串里的 `n/r/p`：一条被写坏的哈希就能长时间占住一个 scrypt worker

- 证据：`core/security.py:173-188`（`n=int(n), r=int(r), p=int(p)` 全部取自被校验的串，只捕获 `ValueError/TypeError`）；线程池容量 2~4（`70`），闸门容量与之一致（`128`）。
- 触发与后果：能写 `users.password_hash` 的路径（迁移脚本、手工 SQL、导入）写入超大 `n` 后，该账号每次登录都会让一个 worker 跑上分钟级；登录闸门容量被吃掉 1/4~1/2，且 `MemoryError`（不在捕获列表）会变成 500。需要写库权限，属纵深防御缺口。
- 最小修复属主：`core/security.py::verify_password`——对 `n/r/p` 设上界（例如 `n ≤ 2**16`、`r,p ≤ 16`）并捕获 `MemoryError` 后返回 `False`。
- 验证：构造 `scrypt$2147483648$8$1$...` 断言返回 `False` 且耗时 < 1s。
- **状态（2026-11-29）**：已修复。`n ≤ 2**15`、`r ≤ 16`、`p ≤ 8`、digest ≤ 64 字节，越界直接 False；`MemoryError` 也归为校验失败。

### L4 doctor 只看三层授权，不看角色权限里的失效码，会报 PASS

- 证据：`health.py:32-42`——`stored_codes = await layers.all_grant_codes()`（只读 `permission_grants`），`stale` 由它算出；角色侧失效码则由 `list_roles` 的 `orphaned_permissions` 呈现（`service.py:1259-1263`）。而 `prune_stale_permissions` 是两侧一起删（`2113-2121`）。
- 触发与后果：只有角色权限里残留旧码时，`app doctor` 输出 PASS「无孤儿绑定与失效码」，而角色编辑页保存会 400（`_validate_permissions`，`service.py:2400-2408`）。运维按 doctor 判断「都干净了」，实际仍被卡住。
- 最小修复属主：`health.py`——把 `roles.permission_codes()` 一并纳入 `stale` 统计，文案区分「三层授权」与「角色权限」。
- 验证：只在某角色里插入 `asset:read`，断言 doctor 报 WARN 且文案含该码。
- **状态（2026-11-29）**：已修复。doctor 同时统计角色权限里的失效码并单独命名；回归插入 `asset:read` 断言 WARN。

### L5 「我的登录设备」硬上限 50 且无翻页，多设备账号看不到也踢不掉较早那台

- 证据：`service.py:147`（`SESSION_LIST_LIMIT = 50`）、`735-749`（`list_sessions` 直接用该常量）；`repository.py:655-667`（`limit` 直接进 SQL，返回结构没有总数/游标）。吊销全部仍可用（`revoke_other_sessions`，`service.py:759-769`）。
- 触发与后果：自动化客户端或长期多设备用户超过 50 条有效会话时，列表静默截断（按 `created_at` 倒序），早于第 50 条的历史设备既不可见也不可单点吊销——「我在哪些设备上登录过」的承诺对被截断的那部分不成立。
- 最小修复属主：`service.py::list_sessions` + `schema.SessionOut` 所在分页形状——返回 `total` 并支持游标/分页，或在响应里带 `truncated` 标记。
- 验证：造 60 条会话，断言响应含 `total=60`（或 `truncated=true`），且第 51 条可通过 id 单独吊销。
- **状态（2026-11-29）**：已修复。`GET /me/sessions` 接受 `limit`(1–200) 与 `offset` 并下推到查询；默认仍为最近 50 台。回归用例断言两页不重叠、旧设备可翻到。

### L6 `update_role` 既没有「角色不高于自己」的守卫，也允许改内置角色的名字

- 证据：`service.py:1312-1350`——只有 `is_superuser` 变更要求超管（`1323-1327`），`name`/`description` 无守卫；对照 `set_role_permissions`（`1360`）与 `delete_role`（`1386`）都有 `_guard_role_not_above`。`is_builtin` 名称锁定只在 `delete_role`（`1382-1383`）。
- 触发与后果：只有 `identity:role:manage` 的委派管理员可以把「超级管理员」这个内置角色改名成「临时账号 / 只读成员」，或在角色列表里改掉强于自己的角色描述；不改变权限，但会让审批、审计与交接时对「谁是管理员」的判断失真（社会工程面），且这些改动不进审计之外的地方（`1336-1349` 会审计 `role.update`，可追溯但不可阻止）。
- 最小修复属主：`service.py::update_role`——`role.is_builtin` 时拒改 `name`（或仅允许超管改）；对强于自己的角色至少要求 `_guard_role_not_above`。
- 验证：`identity:role:manage` 账号 `PATCH /roles/{admin}` `{"name": "x"}` 断言 403/409。
- **状态（2026-11-29）**：已修复。`update_role` 先过 `_guard_role_not_above`；内置角色改名仅超管可做；回归覆盖两种 403。

## 4. 健壮性检查表

| 维度 | 结论 | 证据 / 备注 |
|---|---|---|
| 令牌签发与校验 | 良 | `typ`/`exp`/`iat` 强制（`core/security.py:284-311`）；`iat_ms` 亚秒精度防同秒误判（`245`、`principal.py:57-59`） |
| 会话生命周期 | 有缺口 | 登出/踢下线/改密/停用四路吊销齐全（`712-781`、`928`、`2353-2355`）；过期 access 登出不吊销（M2） |
| refresh 轮换与重放 | 良 | 条件更新抢占（`692-708`）；重用只拒不留痕到会话（`641-661`，决策有据） |
| 口令写入点 | 良 | 唯一入口 `set_password` 同时写 `password_changed_at`（`2358-2371`）；seed/CLI 均复用（`seed.py:59`、`service.py:2324-2329`） |
| 口令闸门顺序 | 一条漏网 | `authenticate:365`、`change_password:909`、`reset_password:1168`、`create_user:986` 正确；`update_me:877/884` 反序（M1） |
| 口令策略 | 良 | 单一来源 `policy.py`，API 与 CLI 同用（`schema.py:118-126`、`cli.py:41-46`）；`forbid_same_as_username` 如实返回 false（`policy.py:30-33`） |
| 权限求值 | 良 | 摊开→减否决→门控，顺序有理由且唯一实现（`core/authz.py:12-33`、`73-117`）；`*` 短路不参与否决（`89-94`） |
| 提权守卫 | 良（细节见 M5/M7） | 授/撤/停/重置四方向对等（`2496-2597`）；团队层地板收归超管（`1640-1646`） |
| 内置角色/种子幂等 | 基本良 | 只补缺失、管理员编辑不被覆盖（`1932-1959`）；快照 CAS + 重试（`2044-2081`）；同 code 不校验 `is_builtin`（M7） |
| 组织目录/账号状态端口 | 良 | 只回答纯数据问题、不触发副作用（`org_directory.py:1-19`）；账号不存在返回 `None` 由调用方放行（`account_status.py:23-26`） |
| 事务边界 | 良 | service 显式 commit，依赖负责回滚（`db/session.py:102-112`）；审计在 commit 之后、闸门之内（`930-940`、`1179-1186`） |
| 并发/幂等 | 一处硬伤 | refresh CAS 正确；`ensure_*` 走 `app_meta` CAS；超管计数无锁（M5）；`prune` 非幂等地删数据（H1） |
| 登录限流 | 良（进程内） | 双桶 + 渐进延迟 + 有界 LRU（`throttle.py:1-36`、`68-164`）；多副本部署时阈值×副本数、重启清零，属已知取舍 |
| 错误路径 | 良 | 业务错误统一 `AppError` 子类，槽位号段受 `ModuleErrors` 校验（`errors.py:11`）；`displayName:null` 落到 409（L1） |
| 审计覆盖 | 有缺口 | 授予/角色/停用/重置/批量清理齐全；邮箱、踢下线、小组改名、登出缺（M4） |
| 敏感信息 | 良 | 出参白名单不含 `password_hash`（`schema.py:1-8`）；审计 `detail` 无口令/令牌（`service.py:507`、`1180-1186`）；日志不含密钥 |
| 依赖方向 | 良 | `identity → core/db/api.deps`，核心不认识身份模块（`api/authn.py:1-25`） |

## 5. 测试缺口

- **M1**：`test_login_gate.py` 声称覆盖「全部会算 scrypt 的路径」（`14-16`），实际只覆盖 `authenticate` / `change_password` / `reset_password` + `create_user`（功能级）。`update_me` 的邮箱改绑没有任何连接峰值断言，所以反序闸门一直绿。
- **M2**：`test_sessions.py:167-192` 只测「有效 access 登出」与「无令牌登出」，没有「access 已过期、refresh 仍有效」这条；这正是登出最常发生的时刻。
- **M3**：`test_identity_api.py:1015-1027` 把「本人经 `/users/{id}` 改邮箱不需要口令」写成期望，但没有任何用例把它与 `/me` 的再认证语义放在一起看，所以不对称被当成正常。
- **M4**：`test_identity_audit.py` 六个用例覆盖权限/角色/重置/停用/refresh 重用，缺邮箱改绑、管理员踢下线、小组改名、登出；缺「审计 detail 不含口令/令牌」的负向断言。
- **M5**：没有任何并发用例覆盖「两个管理员同时降权/停用」；现有 `test_cannot_remove_the_last_superuser`（`test_identity_api.py:283`）与 `test_cannot_demote_the_only_superuser_user`（`317`）都是单线程顺序执行，对 TOCTOU 无感。
- **M6**：`test_identity_purge.py:309-345` 只覆盖角色超管；个人 `*` 账号的标记与 `--include-admins` 门槛无用例。
- **M7**：没有「用户自建角色占用内置 code」的用例；`test_identity_api.py:533` 的幂等用例是在内置角色已存在的前提下跑的。
- **H1**：`test_identity_guardrails.py:222-275` 反向验证了「失效码会卡住保存」，但没有一条用例断言「目录为空/变小 时 `bootstrap()` 不得删授权」；也没有回滚后再升级的自愈用例。
- **L1/L5/L6**：`displayName:null`、会话列表截断、内置角色改名均无用例（`isActive:null` 有，见 `test_identity_api.py:908`）。
- 结构性缺口：`core/authz.py` 的纯函数性质有 `test_authz.py` 六条守住（否决×通配×页面），这是本模块测试里质量最高的一块；相比之下会话/审计/引导三块的断言密度明显更低。

## 6. 与架构报告的对应

- 架构扫描报告的分批计划（`docs/reviews/2026-11-29/README.md:51`）把后端 `identity` 列为 **Batch 2 未启动**，本文件即该单元的第一轮深审，结论可直接并入 `FIX_PLAN.md` 的 Wave 列表；优先级建议：H1 与 M1/M2 进 Wave 2（数据损坏与不可用），M3–M7 进 Wave 3。
- 代码注释里引用的历史评审条目在本轮逐条复核，大多仍成立：R4-11（四条提权路径共用守卫，`service.py:2427-2597`）、R4-13/R5-02（改密让旧票失效，`principal.py:51-59`）、R7-01/R8-01/R9-01（闸门前置，`security.py:73-91`，仅 `update_me` 漏）、R10-02（停用 = 切断，`service.py:2340-2356`）、R10-03（改密吊销会话，`928`）、R10-06（审计折叠，`throttle.py:149-164`）、R13-01（bootstrap 与 startup 门控分离，`generation/recovery.py:397-423`）。
- 本轮新增、历史条目未覆盖的三类：**引导期删除动作的护栏缺失**（H1）、**同一动作多条入口的校验不对称**（M3/M6）、**不变量检查缺乏并发语义**（M5）。
- 与已完成的 Wave 1 文档口径一致：以「后果优先的标题 + `path:line` 证据 + 触发与后果 + 最小修复属主 + 验证方式」五段式书写，便于横向汇总。

## 7. 未验证与开放问题

- **未运行**：只读源码与 git，未跑 `pytest`、未起服务。M1/M5 的并发结论来自代码路径与 SQLAlchemy 默认隔离级别（READ COMMITTED）推断，未实测峰值与竞态；L3 的耗时量级按 scrypt 成本公式估算。
- **方言差异**：M5 的加锁修复需 PostgreSQL；测试库是 sqlite（`db/session.py:33-42`），行锁在 sqlite 上不生效，修复后必须补一条 PG-only 用例，否则「测试全绿但线上仍可锁死」。`purge.py:159-163` 的 `text(ref.where)` 与 `db/app_meta.py:238-249` 的 upsert 分方言，已按注释视为已知处理，未在 PG 上验证。
- **生产是否会版本回滚**：H1 的第二触发（回滚删码）取决于部署流程是否允许「旧镜像配新库」。若流程保证只前滚，H1 的爆炸半径缩小到第一条触发；这一点仓库内无文档可查（`docs/OPS.md` 未包含回滚步骤），属开放问题。
- **邮箱找回是否已在别处实现**：全仓未见「按邮箱重置口令」的入口，因此 M3 目前是「接管的第一步」，而非已完成接管；一旦该功能上线，M3 应升为 High。
- **多副本限流**：`throttle` 是进程内状态（`throttle.py:54`、`65`），多副本部署时账号桶阈值实际为 `5 × 副本数`，重启即清零。是否有集中式限流（如 `core/ratelimit.py` 的 Redis 实现）接管登录桶，仓库内未体现，属开放问题。
- **`purge --delete` 的引用完备性**：`CLEARED` / `KEPT` 是手写清单（`purge.py:72-96`），只有 `test_identity_purge.py:166-177` 对着 `Base.metadata` 校验表/列名存在，没有「新增模块的用户外键是否该进 CLEARED」的守卫——新模块上线后可能留下未被计数的悬空引用。
- **演示账号**：`seed.py:25-31` 的口令是固定字面量，靠 `test_identity_api.py:964` 的 prod 拒绝护栏兜底；是否还有其它环境（如 staging 复制生产库）会带上这些账号，仓库内无法判定。