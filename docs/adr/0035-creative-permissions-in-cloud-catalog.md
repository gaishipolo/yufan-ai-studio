# ADR-0035：创意权限目录上云统一配置，创意服只信任云端 /identity/me

- 状态：**已接受**（2027-01-01，用户确认云端统一配置与「按角色整体并入」存量迁移方案）
- 实现状态：**已实现**（2027-01-01）
- 领域：identity / creative（mixcut / teardown / yyt） / api 装配
- 关联：ADR-0031（其决策 3 被本文取代）

## 背景

- 统一云端账号鉴权（ADR-0031）后，创意服 `RemoteIdentityPrincipalResolver` 在云端 `/identity/me` 之上只合并了本地旧库的 `mixcut:*` / `teardown:*` 接口码，把 `page:mixcut-*` / `page:teardown-*` / `page:yyt-*` 页面码和 `yyt:read` 全部丢掉。结果是除超管（`*`）外普通账号看不到创意菜单、进不了创意页面。
- 云端工作台是 `APP_PRODUCTS=workbench` 装配，权限目录里没有任何创意权限码；云端「用户与权限」页（`/system/user-access`）虽然存在，但只能看到工作台权限，无法配置创意权限。
- 云端多出的账号（如 `yfdongke123`、`yfrunxia123`）在创意服旧库没有用户行，即使修好合并逻辑也拿不到创意权限。
- 用户确认（2026-12-31）：把创意权限纳入云端「用户与权限」统一配置，不再依赖创意服旧库叠加。

## 决策

1. **创意权限与页面目录单一来源**：新增 `core/creative_catalog.py`，集中声明 `mixcut:*` / `teardown:*` / `yyt:*` 的 PermissionSpec、`page:mixcut-*` / `page:teardown-*` / `page:yyt-*` 的 PageSpec，以及内置角色默认创意权限（`CREATIVE_EDITOR_DEFAULTS` 只含旧创意模块代码原声明过的 teardown 3 接口 + yyt 1 接口与页面；`CREATIVE_VIEWER_DEFAULTS` 为只读的 teardown + yyt）。混剪接口/页面**不**写成代码默认值（避免新环境默认授予付费分类/审片权）。
2. **公共模块 `modules/creative_access`（catalog_only）**：作为公共模块在云端与创意服都会加载，用 `ModuleSpec.catalog_permissions` 与 `pages` 把 16 个创意接口码 + 17 个页面码并入权限目录/页面目录，并 `register_role_permissions` 注册 editor/viewer 默认创意权限。云端工作台因此能在「用户与权限」页展示并配置创意权限，云端 `/identity/me` 也按云端目录做页面门控。
   - 创意三个模块（`mixcut` / `teardown` / `yyt`）改为从 `core.creative_catalog` 取各自的 PermissionSpec/PageSpec 常量组装 ModuleSpec（判定点 `require(...)` 留在原处），保证两端声明逐字一致、目录去重不冲突。
   - `ModuleSpec` 新增 `catalog_permissions` 与 `catalog_only`：`discover_modules` 会声明 `catalog_permissions`；架构守卫允许 `catalog_only` 模块没有路由，且 `catalog_permissions` 不受「权限前缀=模块名」约束（只允许 catalog_only 模块使用）。`permission_codes()`（自有权限）与页面码声明语义不变。
3. **创意服权限完全信任云端**：`RemoteIdentityPrincipalResolver` 删除本地旧库权限合并（`_creative_permissions`），`/identity/me` 返回什么权限就用什么（含创意接口码与页面码）。云端撤销权限后下一个请求立即生效；不再存在「云端关了但旧库又补回来」。未配 `IDENTITY_REMOTE_BASE_URL` 的本地开发/测试仍走本地解析。
4. **存量授权一次性迁移到云端（用户确认：按角色整体并入）**：部署时先备份云端 `role_permissions` / `permission_grants` 到 `/tmp/pre-creative-perms-<时间>-auth-backup.json`（备份失败中止），再执行生产授权数据迁移：
   - 把创意旧库 `role_permissions` 的创意权限按同名内置角色（editor / viewer）并入云端角色权限；现有 editor 用户（含云端独有账号 `yfdongke123` / `yfrunxia123`）与新任 editor 都会获得完整创意权限（含 `mixcut:asset:classify` / `mixcut:review` 等付费与审片权）；
   - 把创意旧库 `permission_grants` 中创意权限的个人授权（allow；部署时以现库为准，约 20+ 条，涉及 `yflingjing123` / `yfluyuanxin123` / `yfwanjing123` / `yfzhuyi123`）按用户名映射并入云端用户授权；遇到非 user 作用域或非 allow 的创意授权直接中止迁移，不静默丢弃；
   - 之后创意权限只在云端「用户与权限」页配置；旧库 identity 表不再参与请求鉴权（worker 用的 `org_directory` / `reviewer_directory` 等端口本期仍读旧库，后续再远程化）。
5. **不改前端**：`studio/src/shared/api/permissions.ts` 此前全量导出已包含全部创意权限码与页面码，云端用户与权限页的权限树直接来自后端 `GET /identity/permissions`，后端目录补齐即可勾选保存。

## 否决的替代方案

- **只在远端解析器里补页面码与 yyt 前缀**：能恢复现有账号，但云端「用户与权限」仍配不了创意权限，云端新增账号仍要手工写旧库用户/角色 → 用户明确选择云端统一配置。
- **保留本地叠加 + 在创意服另做本地配置页**：两套权限源，云端撤销会被旧库补回；创意服后端路径都被代理到云端，账号管理割裂。
- **云端直接加载创意模块（mixcut/teardown/yyt）**：它们依赖创意服本地库表与任务队列，云上没有这些表，且产品拆分要求云端只跑工作台 → 用 catalog_only 公共目录声明即可。
- **把混剪等付费/审片权限写成内置角色代码默认值**：旧库里 editor 有混剪权限属于历史角色配置而非代码声明；写成默认会让新环境/新角色默认拿到付费模型调用与审片权 → 用一次性数据迁移保留现状，代码默认只保留原本声明的 teardown/yyt 项。
- **只给旧库已有用户补个人创意授权（不并入内置角色）**：会造成几十个用户各写几十条个人授权、角色与个人权限混杂且新 editor 仍无创意权限 → 用户确认按角色整体并入（已在部署前明确告知云端独有 editor 账号会随角色获得创意权限）。

## 后果

- 正面：云端「用户与权限」页统一配置全部权限（工作台 + 创意）；云端新增账号只要有 editor/viewer 等角色即自带对应创意权限，无需写创意服旧库；创意服请求权限与云端实时一致；云端目录从 88 个权限码增至 121 个（+16 创意接口 +17 页面码）。
- 代价与前提：
  - 部署顺序：先云端（声明创意目录并同步内置角色权限 + 迁移存量授权），再创意服（切到只信任云端）；反之创意服会短暂 403。
  - 创意服本地库仍保留用户/角色/授权表供 worker 端口与历史数据使用，但不再是请求权限来源；后续若将这些端口远程化可彻底解耦。
  - 每个云端管理操作仍只改云端库；创意服本地角色配置界面无入口（云端页面即配置页）。
- 验证：`api/tests/test_creative_access_catalog.py`（catalog_only 声明、页面反查、工作台单产品组合下可见创意权限与页面、默认权限不含混剪）、`api/tests/test_remote_channel.py`（云端权限原样保留、不查本地库）、`test_architecture.py`/`test_permission_coverage.py`/`test_pages.py`/`test_product_split.py`、`test_openapi_contract.py`（契约无变化）。
