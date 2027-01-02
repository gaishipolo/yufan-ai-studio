# 雨范 AI 短视频工作台 API — 接口文档

> 此文件由 `app export-openapi` 自动生成，请勿手工编辑。
>
> 版本 `0.2.0`｜共 **506** 个接口 / **18** 个模块
>
> 重新生成：`cd api && .venv/Scripts/python -m cli export-openapi`

在线调试（仅非生产环境开放）：<http://127.0.0.1:8080/docs>

**怎么查**：某个接口怎么调 → 第 4 节（按模块分）｜某个字段什么意思 → 第 5 节｜报错了是什么原因 → 第 3 节｜这个按钮要不要显示 → 第 2 节的权限码。

前端拿类型不用手抄：

```ts
import type { TaskOut, EndpointData } from '@/shared/api/schema';
```

`EndpointData` 的键是 `"METHOD 路径"`，值已经去掉 `{code,message,data}` 封套。
这份 `schema.ts` 与本文档由同一个命令生成，不会对不上。

---

## 1. 三条约定

**① 所有响应都是同一个封套**，前端统一按 `data` 取业务数据：

```json
{ "code": 0, "message": "OK", "data": { } }
```

- `code = 0` 成功；非 0 是业务错误码，**HTTP 状态同时也非 2xx**
- 出错的 `data` 为 `null`，错误详情看 `message`（可直接展示给用户）
- 响应头带 `X-Request-Id`，报错时把它给后端能直接定位日志

**② 字段一律 camelCase**，与 TypeScript 完全一致，不需要任何转换层。

**③ 时间一律 ISO 8601 UTC**，带 `Z` 后缀（如 `2026-11-05T06:24:11Z`），
前端用 `new Date(value)` 即可，展示时再转本地时区。

### 鉴权

```http
Authorization: Bearer <accessToken>
```

`accessToken` 从 `POST /api/v1/identity/login` 拿，默认有效期 2 小时。
标注 🔒 的接口必须带令牌；标「公开」的不需要。

令牌只携带身份，**权限以数据库为准**：账号被停用或角色被改，
下一个请求立刻生效（这是后端行为，前端不必轮询）。

拿不到业务数据时按状态码分流：

| 状态码 | 含义 | 前端应对 |
|---|---|---|
| 401 | 未登录 / 令牌过期 / 账号已停用 | 清本地令牌，跳登录页 |
| 403 | 已登录但缺权限 | 提示无权限，别跳登录页 |
| 404 | 资源不存在或无权访问 | 空态 |
| 409 | 状态冲突（如重复操作） | 提示后刷新列表 |
| 422 | 参数校验失败 | 按 `message` 定位到字段 |
| 5xx | 服务端问题 | 可重试，带 `X-Request-Id` 反馈 |

### 分页

列表接口统一收 `page`（从 1 开始）/ `pageSize`（默认 20，上限 100），
返回 `{ items, total, page, pageSize }`。

---

## 2. 权限点（前端控制菜单 / 按钮显隐用）

`GET /api/v1/identity/me` 返回的 `permissions` 就是这个列表的子集。
持有 `*` 表示超级管理员，所有权限点都成立。

**任务单**

| 权限码 | 名称 | 说明 |
|---|---|---|
| `task_order:create` | 创建任务单 | 新建任务单及其步骤 |
| `task_order:manage` | 管理任务单 | 修改任务单、调整步骤指派与取消；提交/审核由对应执行人、审核人自助完成 |
| `task_order:read` | 查看任务单 | 查看任务单列表与详情 |

**内容生产**

| 权限码 | 名称 | 说明 |
|---|---|---|
| `catalog:read` | 查看模型目录 |  |
| `export:create` | 创建导出 |  |
| `export:delete` | 删除导出 |  |
| `export:read` | 查看导出 |  |
| `image:create` | 提交生图任务 |  |
| `image:delete` | 删除生图记录 | 删除生成历史，删除后不可再重试；不含删除他人记录（那需要 image:read:all 的数据范围） |
| `image:read` | 查看生图历史 |  |
| `image:read:all` | 查看他人生图历史 | 列表的数据范围开关；与 task:read:all 同义，不含提交他人的生图任务 |
| `image:retry:any` | 重试他人生图任务 | 只开关「替别人点重试」，不蕴含 image:read:all |
| `model_driver:cancel` | 取消生成任务 |  |
| `model_driver:cancel:any` | 取消他人生成任务 | 会真的调供应商取消，影响别人正在跑的任务；不认 read:all |
| `model_driver:create` | 提交统一生成任务并重试失败记录 |  |
| `model_driver:read` | 查看模型驱动、模型目录与生成任务 |  |
| `model_driver:read:all` | 查看他人生成任务 | 跨用户可见：详情查询的归属判定依据；不含重试/取消他人任务 |
| `model_driver:retry:any` | 重试他人生成任务 | 会消耗额度：重试他人任务前额外校验此权限 |
| `storyboard:read` | 查看分镜模板 |  |
| `task:cancel` | 取消自己的生成任务 | 只能取消未开始的排队任务；已提交供应商的仅在上游仍排队时可取消 |
| `task:cancel:any` | 取消他人的生成任务 | 影响别人正在或即将执行的生成；不认 task:read:all |
| `task:create` | 创建生成任务 |  |
| `task:delete` | 删除任务 |  |
| `task:read` | 查看任务 |  |
| `task:read:all` | 查看并管理他人任务 | 列表 scope=all / 详情 / 删除的跨用户判定依据；不含重试 |
| `task:retry:any` | 重试他人任务 | 会消耗额度：重试他人任务前额外校验此权限 |
| `task:update` | 编辑/重试自己的任务 |  |
| `template_pack:case:read` | 查看模板案例库并复用案例 |  |
| `template_pack:case:write` | 发布或管理模板案例（编辑 / 下架 / 删除） |  |
| `template_pack:create` | 创建或保存模板封装草稿 |  |
| `template_pack:publish` | 发布或停用模板封装 |  |
| `template_pack:read` | 查看模板封装 |  |

**创意拆解**

| 权限码 | 名称 | 说明 |
|---|---|---|
| `teardown:analyze` | 发起 AI 拆解、拆片对比与同款脚本（会调用付费模型） |  |
| `teardown:compliance_manage` | 维护卡审规则、录入送审结果 |  |
| `teardown:manage` | 上传/删除创意视频、编辑归类与报告标签 |  |
| `teardown:produce` | 新建制作单、维护段位派发与成片回填 |  |
| `teardown:read` | 查看创意拆解库、词表、模板与拆解报告 |  |
| `teardown:review` | 认领审稿，勾选三关与检查单、批注、通过或退回 |  |
| `teardown:script_write` | 新建/编辑创意脚本并保存版本 |  |

**数据复盘**

| 权限码 | 名称 | 说明 |
|---|---|---|
| `yyt:read` | 查看柚柚兔投放报表、任务进度与复盘分析 |  |

**数据统计**

| 权限码 | 名称 | 说明 |
|---|---|---|
| `usage:read` | 查看用量看板 | 查看自己在指定区间内的生成用量（次数 / 时长 / 张数） |
| `usage:read:all` | 查看全部用量 | 用量看板的数据范围可以切到「全部成员」，并按使用人查看构成 |

**消息中心**

| 权限码 | 名称 | 说明 |
|---|---|---|
| `inbox:read` | 查看个人消息 | 查看自己的站内信与待办、未读数与待办汇总、标记已读、完成/重新打开待办 |
| `inbox:send` | 发布消息通知 | 向所选系统用户发布站内信通知（可选同时发飞书应用内加急） |

**混剪**

| 权限码 | 名称 | 说明 |
|---|---|---|
| `mixcut:asset:classify` | 发起、取消 AI 分类任务并应用分类建议 | AI 分类会逐条调用付费视频模型（单次最多 50 条，后台每批 10 条自动分批），因此与「管理镜头」分开：能改素材标签不等于能花钱调用模型。 |
| `mixcut:asset:manage` | 管理镜头（加入 / 移出 / 改类别标签） |  |
| `mixcut:asset:read` | 查看镜头库 | 含 AI 分类任务历史与逐条结果（与 `mixcut:asset:classify` 任一即可读）。 |
| `mixcut:framework:manage:any` | 管理所有人的混剪框架 |  |
| `mixcut:framework:read` | 查看自己的混剪框架 |  |
| `mixcut:framework:write` | 新建、编辑、删除自己的混剪框架 |  |
| `mixcut:order:create` | 创建混剪工单 |  |
| `mixcut:order:read` | 查看自己或被指派的混剪工单 |  |
| `mixcut:order:read:any` | 查看所有混剪工单 |  |
| `mixcut:order:update` | 提交、重试、取消自己的混剪工单 |  |
| `mixcut:review` | 审核混剪成片 |  |
| `mixcut:taxonomy:manage` | 管理镜头库的类别与标签 |  |

**系统**

| 权限码 | 名称 | 说明 |
|---|---|---|
| `export:read:audit` | 导出操作留痕 |  |

**组织管理**

| 权限码 | 名称 | 说明 |
|---|---|---|
| `identity:create` | 创建用户 |  |
| `identity:delete` | 停用用户 |  |
| `identity:group:create` | 新建小组 |  |
| `identity:group:delete` | 删除小组 |  |
| `identity:group:member:manage` | 分配小组成员 | 整组替换成员；一人可属多组 |
| `identity:group:permission:manage` | 设置小组整体权限 | 该组所有成员自动获得；个人权限只增不减 |
| `identity:group:read` | 查看小组与成员 |  |
| `identity:group:update` | 编辑小组资料 |  |
| `identity:read` | 查看用户与角色 |  |
| `identity:role:manage` | 管理角色与权限点 | 新建/删除角色、调整角色权限、给用户分配角色 |
| `identity:team:manage` | 设置团队基础权限 | 团队 = 所有启用账号；禁止把 identity:* 或 * 放进这一层 |
| `identity:update` | 编辑用户（含停用、重置密码） | 不含分配角色。改他人昵称/头像：目标不能是超管；重置密码、改他人邮箱、启停账号：目标权限不得高于自己（超管仍需超管） |
| `identity:user:permission:manage` | 设置个人权限 | 单独授予，与团队/小组/角色取并集；不能授出自己没有的权限 |

**资产库**

| 权限码 | 名称 | 说明 |
|---|---|---|
| `library:case:read` | 浏览案例池（不等于读取某条案例素材：模板展示对所有登录用户公开） |  |
| `library:case:write` | 上传案例 / 把素材移入案例池 |  |
| `library:create` | 上传资产（含新建标签词条；改名 / 移动 / 删除需要 library:tag:manage） |  |
| `library:delete` | 删除本人资产（移入回收站） |  |
| `library:delete:any` | 删除 / 恢复任何人的资产 |  |
| `library:draft:review` | 审核他人草稿 |  |
| `library:generation:ingest` | 生成结果入库（草稿箱） |  |
| `library:pack:member:any` | 往可见封装加入任意可读素材 | 允许把自己可读、但不归自己所有的素材加入封装；封装须对本人可见，移出他人成员需 library:pack:member:remove:any |
| `library:pack:member:remove:any` | 从可见封装移出他人素材 | 允许把别人加入封装的素材移出；封装须对本人可见，不改变谁能编辑包，也不因此获得删除素材的能力 |
| `library:pack:update:any` | 修改任何人的封装（名字 / 成员） |  |
| `library:read` | 查看资产库 |  |
| `library:share` | 发起共享与撤销共享申请 |  |
| `library:share:approve` | 全站审批共享与撤销申请（兼容码，等同同时勾选下面两项） |  |
| `library:share:approve:group` | 审批所在小组的共享与撤销申请 |  |
| `library:share:approve:team` | 审批团队级共享与撤销申请 |  |
| `library:share:direct` | 共享无需审批（撤销仍需审批） |  |
| `library:tag:manage` | 管理标签词表（改名 / 移动 / 删除） |  |
| `library:update` | 修改本人资产的名称与标签 |  |

**运维**

| 权限码 | 名称 | 说明 |
|---|---|---|
| `asr_config:read` | 查看语音识别供应商配置与降级链 |  |
| `asr_config:write` | 修改语音识别供应商、密钥、降级链并发起真实转写（写权限可用已存密钥出网，只授予运维） |  |
| `llm_config:read` | 查看 LLM 供应商与模型配置 |  |
| `llm_config:write` | 修改 LLM 供应商、网关、模型映射并发起连通测试（写权限可用已存密钥出网，只授予运维） |  |
| `model_driver:config:read` | 查看运行时配置 | 查看域名白名单与供应商接入状态；密钥只显示脱敏掩码与指纹，不显示明文 |
| `model_driver:config:write` | 修改运行时配置 | 修改域名白名单与供应商密钥/地址，写回服务实际读取的 .env；下一次请求即生效。高危：白名单是 SSRF 防线，写错会让外部链接被当成可信来源 |
| `model_driver:refresh` | 刷新模型驱动目录 | 重新扫描驱动目录，把新增的驱动文件热接上（进程级：只影响本实例，多实例各自收敛）。改已加载的文件不热替换，要重启才生效 |

**页面**

| 权限码 | 名称 | 说明 |
|---|---|---|
| `page:asr` | 语音识别配置 | 关联接口：asr_config:read, asr_config:write |
| `page:image` | 生图 | 关联接口：catalog:read, image:create, image:delete, image:read, image:read:all, image:retry:any |
| `page:inbox` | 消息与待办 | 关联接口：inbox:read, inbox:send |
| `page:library` | 资产库 | 关联接口：library:case:read, library:create, library:delete, library:delete:any, library:draft:review, library:generation:ingest, library:pack:member:any, library:pack:member:remove:any, library:pack:update:any, library:read, library:share, library:share:approve, library:share:approve:group, library:share:approve:team, library:share:direct, library:tag:manage, library:update |
| `page:llm` | LLM 配置 | 关联接口：llm_config:read, llm_config:write |
| `page:mixcut-assets` | 镜头库 | 混剪镜头素材的分类、标签与引用 |
| `page:mixcut-create` | 创建工单 | 用框架或自定义配置创建混剪工单 |
| `page:mixcut-review` | 混剪审片 | 审核混剪成片并通过入库 |
| `page:mixcut-tasks` | 混剪任务中心 | 查看混剪工单与生成进度 |
| `page:ops` | 运维 | 关联接口：model_driver:config:read, model_driver:config:write, model_driver:refresh |
| `page:storyboards` | 分镜模板库 | 关联接口：storyboard:read |
| `page:studio` | 生成工作台 | 关联接口：catalog:read, image:create, task:create |
| `page:task-center` | 任务中心 | 关联接口：image:read, model_driver:read, task:cancel, task:cancel:any, task:create, task:delete, task:read, task:read:all, task:retry:any, task:update |
| `page:teardown-ai-insight` | AI 洞察 | 关联接口：teardown:read |
| `page:teardown-compare` | 拆片对比 | 关联接口：teardown:analyze, teardown:read |
| `page:teardown-competitors` | 竞品 | 关联接口：teardown:read |
| `page:teardown-compliance` | 卡审台 | 关联接口：teardown:compliance_manage, teardown:read, teardown:script_write |
| `page:teardown-deliverables` | 成片 | 关联接口：teardown:produce, teardown:read |
| `page:teardown-library` | 创意库 | 创意库列表与视频拆解详情 |
| `page:teardown-performance` | 表现分析 | 表现分析看板：达标口径、排行、元素透视、阈值复盘与素材明细 |
| `page:teardown-products` | 产品 | 关联接口：teardown:read |
| `page:teardown-remake` | 翻拍片单 | 关联接口：teardown:read |
| `page:teardown-reviews` | 审稿台 | 关联接口：teardown:read, teardown:review |
| `page:teardown-scripts` | 创意脚本 | 关联接口：teardown:read, teardown:script_write |
| `page:teardown-templates` | 拆解模板 | 关联接口：teardown:read |
| `page:teardown-work-orders` | 制作单 | 关联接口：teardown:produce, teardown:read |
| `page:template-specs` | 模板封装 | 关联接口：library:case:read, library:case:write, library:read, template_pack:case:read, template_pack:case:write, template_pack:create, template_pack:publish, template_pack:read |
| `page:templates` | 模板库 | 关联接口：template_pack:read |
| `page:usage` | 用量看板 | 按区间查看生成次数、已产出时长 / 张数、趋势与构成 |
| `page:user-access` | 用户与权限 | 关联接口：identity:create, identity:delete, identity:group:create, identity:group:delete, identity:group:member:manage, identity:group:permission:manage, identity:group:read, identity:group:update, identity:read, identity:role:manage, identity:team:manage, identity:update, identity:user:permission:manage |
| `page:yyt-analytics` | 复盘分析 | 成片×日投放复盘分析（透视与下钻，读本地落库数据） |
| `page:yyt-reports` | 投放报表 | 柚柚兔投放报表只读视图（平台/账户筛选 + 大盘与趋势） |
| `page:yyt-review` | 内容复盘 | 内容复盘决策工作台：显著结论、维度提升度与置信区间、单片诊断 |
| `page:yyt-tasks` | 任务与审核 | 柚柚兔任务与审核进度只读视图 |

> 判定规则：`*` 恒真；`task:*` 这类通配可覆盖 `task:read`；否则按字符串精确匹配。

---

## 3. 业务错误码总表

规则：`code = HTTP状态 × 100 + 模块段 × 10 + 序号`，所以
`40926` = HTTP 409 + `identity` 段 + 第 6 个错误。
**前端只需判断 `code !== 0`**，具体文案用 `message`（可直接展示）。

| code | HTTP | 来源 | 异常类 | 默认文案 |
|---|---|---|---|---|
| `40000` | 400 | 框架 | `BadRequest` | 请求参数有误 |
| `40001` | 400 | 框架 | `ModelUnavailable` | 模型已下线 |
| `40021` | 400 | identity | `OldPasswordMismatch` | 原密码不正确 |
| `40022` | 400 | identity | `UnknownPermission` | 存在无法识别的权限点 |
| `40023` | 400 | identity | `TeamGrantForbidden` | 团队基础权限不能包含管理类权限、页面权限或通配符 |
| `40024` | 400 | identity | `ExceptionWildcardForbidden` | 例外只能是具体的权限码，不能写通配 |
| `40025` | 400 | identity | `ExceptionLockedPermission` | 例外不能作用于组织管理类权限（identity:*），否则会把管理员锁在门外 |
| `40081` | 400 | library | `RevokeReasonRequired` | 撤销共享必须填写理由 |
| `40082` | 400 | library | `LibraryFileTypeNotAllowed` | 支持 MP4、PNG、JPG、WebP、MP3、WAV、TXT 和 MD |
| `40085` | 400 | library | `GenerationSourceInvalid` | 生成结果必须提供可读取的 storageKey 或 sourceUrl |
| `40086` | 400 | library | `DownloadEmpty` | 选中的条目都不在可下载范围内 |
| `40088` | 400 | library | `AssetNotEditable` | 回收站里的素材不能修改，请先恢复 |
| `40089` | 400 | library | `LibraryTextInvalid` | 文本资产只支持 UTF-8 纯文本（.txt / .md），且不能为空 |
| `40091` | 400 | mixcut | `MixcutManualConflict` | 同一素材不能同时补充和取消，请去掉其中一个 |
| `40092` | 400 | mixcut | `MixcutManualOutOfScope` | 补充的素材必须属于当前产品与类别，并且仍然可用 |
| `40093` | 400 | mixcut | `MixcutProductArchived` | 产品已归档，请从历史工单用「同款再下单」复用 |
| `40094` | 400 | mixcut | `MixcutReuseMismatch` | 复用来源与所选产品不一致，请改用「同款再下单」重新预填 |
| `40095` | 400 | mixcut | `MixcutAssetUnreadable` | 有素材已经不可读，请刷新素材库后重新选择 |
| `40096` | 400 | mixcut | `MixcutInvalidFramework` | 框架配置不合法，请检查段、类别、标签和手动素材 |
| `40097` | 400 | mixcut | `MixcutClassifyRejected` | 素材不符合视频分类测试的条件，请换一条素材或模型后重试 |
| `40098` | 400 | mixcut | `MixcutReviewInvalid` | 审片操作不合法：驳回必须填原因并选择重做或废弃 |
| `40099` | 400 | mixcut | `MixcutReviewerInvalid` | 所选审片人没有审片权限，请重新选择 |
| `40100` | 401 | 框架 | `Unauthorized` | 请先登录 |
| `40121` | 401 | identity | `CredentialInvalid` | 用户名或密码错误 |
| `40122` | 401 | identity | `RefreshTokenInvalid` | 刷新令牌已失效，请重新登录 |
| `40300` | 403 | 框架 | `Forbidden` | 没有操作权限 |
| `40321` | 403 | identity | `AccountDisabled` | 账号已停用，请联系管理员 |
| `40322` | 403 | identity | `SuperuserRequired` | 该操作需要超级管理员权限 |
| `40323` | 403 | identity | `PermissionEscalation` | 不能授予自己不具备的权限 |
| `40324` | 403 | identity | `AccessSwitchForbidden` | 停用或启用账号需要「停用用户」权限 |
| `40381` | 403 | library | `DraftReviewForbidden` | 没有审核他人草稿的权限 |
| `40382` | 403 | library | `ShareNotOwned` | 撤销共享只能由资产所有者发起 |
| `40383` | 403 | library | `IngestKeyNotOwned` | 该存储键不属于你，无法入库 |
| `40393` | 403 | mixcut | `MixcutFrameworkForbidden` | 只能管理自己创建的框架 |
| `40394` | 403 | mixcut | `MixcutOrderForbidden` | 没有权限操作这张工单 |
| `40400` | 404 | 框架 | `NotFound` | 资源不存在 |
| `40421` | 404 | identity | `UserNotFound` | 用户不存在 |
| `40422` | 404 | identity | `RoleNotFound` | 角色不存在 |
| `40423` | 404 | identity | `SessionNotFound` | 会话不存在或已失效 |
| `40424` | 404 | identity | `GroupNotFound` | 小组不存在 |
| `40491` | 404 | mixcut | `MixcutProductNotFound` | 产品不存在或已删除 |
| `40492` | 404 | mixcut | `MixcutFolderNotFound` | 文件夹不存在或已删除 |
| `40493` | 404 | mixcut | `MixcutAssetNotFound` | 剪辑素材不存在 |
| `40494` | 404 | mixcut | `MixcutFrameworkNotFound` | 框架不存在或已删除 |
| `40495` | 404 | mixcut | `MixcutCategoryNotFound` | 素材类别不存在，请刷新后重试 |
| `40496` | 404 | mixcut | `MixcutOrderNotFound` | 混剪工单不存在 |
| `40497` | 404 | mixcut | `MixcutRenderNotFound` | 渲染记录不存在 |
| `40498` | 404 | mixcut | `MixcutTagNotFound` | 素材标签不存在，请刷新后重试 |
| `40499` | 404 | mixcut | `MixcutClassifyTaskNotFound` | 分类任务不存在，请刷新分类历史后重试 |
| `40900` | 409 | 框架 | `Conflict` | 资源冲突 |
| `40902` | 409 | 框架 | `InvalidState` | 当前状态不允许该操作 |
| `40921` | 409 | identity | `UsernameTaken` | 用户名已被占用 |
| `40922` | 409 | identity | `RoleCodeTaken` | 角色标识已存在 |
| `40923` | 409 | identity | `BuiltinRoleLocked` | 内置角色不可删除，标识也不可修改 |
| `40924` | 409 | identity | `RoleInUse` | 该角色仍被用户使用，请先解除绑定 |
| `40925` | 409 | identity | `CannotTargetSelf` | 不能停用或删除自己的账号 |
| `40926` | 409 | identity | `LastSuperuser` | 系统必须保留至少一个启用的超级管理员 |
| `40927` | 409 | identity | `GroupNameTaken` | 小组名称已被占用 |
| `40928` | 409 | identity | `SuperuserGrantForbidden` | 超级管理员的权限恒为全部，不能在角色或个人层配置 |
| `40929` | 409 | identity | `FeishuAccountTaken` | 该飞书账号已绑定其他用户 |
| `40981` | 409 | library | `SharedAssetNotDeletable` | 该资产仍处于共享状态，请先撤销共享后再删除 |
| `40982` | 409 | library | `TeamDeleteForbidden` | 团队库资产不能直接删除，请先撤销团队共享 |
| `40983` | 409 | library | `ShareRevokePending` | 撤销共享正在审批中，通过后再删除 |
| `40984` | 409 | library | `DraftNotReviewable` | 该草稿已被处理，请刷新后重试 |
| `40985` | 409 | library | `AssetNotInTrash` | 该资产不在回收站 |
| `40986` | 409 | library | `TrashEntryReferenced` | 资产仍被引用，不能彻底删除 |
| `40987` | 409 | library | `ShareTargetInvalid` | 共享目标与该资产的当前状态不符 |
| `40988` | 409 | library | `RequestNotPending` | 该申请已被处理，请刷新列表 |
| `40989` | 409 | library | `DownloadNotReady` | 打包任务尚未完成或已失效 |
| `40991` | 409 | export | `ExportBusy` | 同一份数据正在导出中，请等待它完成 |
| `40992` | 409 | export | `ExportNotReady` | 导出尚未生成完成，请稍后再试 |
| `40993` | 409 | mixcut | `MixcutTaxonomyInUse` | 仍有内容在使用，不能删除；请先清空，或对产品或文件夹改用归档 |
| `40994` | 409 | mixcut | `MixcutTaxonomyExists` | 同名类别或标签已存在 |
| `40995` | 409 | mixcut | `MixcutInsufficientAssets` | 可用素材不够，请减少条数或补充素材 |
| `40996` | 409 | mixcut | `MixcutOrderState` | 工单当前状态不允许这个操作 |
| `40997` | 409 | mixcut | `MixcutRenderNotReady` | 这条成片还没有渲染成功，不能通过 |
| `40998` | 409 | mixcut | `MixcutRenderBusy` | 同时渲染的工单太多，请等待当前工单完成或先取消 |
| `40999` | 409 | mixcut | `MixcutNameExists` | 同名产品或文件夹已存在，请换一个名称 |
| `41091` | 410 | export | `ExportGone` | 导出文件已过保留期被回收，请重新导出 |
| `41381` | 413 | library | `LibraryFileTooLarge` | 文件不能超过 300MB |
| `41382` | 413 | library | `DownloadTooLarge` | 单次打包超出上限 |
| `41383` | 413 | library | `LibraryTextTooLarge` | 文本资产不能超过 1MB |
| `41391` | 413 | export | `ExportTooLarge` | 导出内容过大，请缩小筛选范围后重试 |
| `41392` | 413 | mixcut | `MixcutScopeTooLarge` | 这一段可用的素材太多，请收窄范围（文件夹或标签）后再试 |
| `42291` | 422 | mixcut | `MixcutLocationInvalid` | 产品与文件夹不匹配，请重新选择存放位置 |
| `42292` | 422 | mixcut | `MixcutFolderDepthExceeded` | 文件夹层级超过运维配置的上限，请调整目录结构 |
| `42293` | 422 | mixcut | `MixcutFolderMoveInvalid` | 不能把文件夹移到自己的子目录下 |
| `42294` | 422 | mixcut | `MixcutManualLimitExceeded` | 手动补充或取消的素材条数超过上限，请减少后再试 |
| `42295` | 422 | mixcut | `MixcutTagCategoryMismatch` | 标签不属于所选类别，请重新选择 |
| `42296` | 422 | mixcut | `MixcutClassifyTaskInvalid` | 选中的素材不能这样发起分类，请按提示调整选择后重试 |
| `42297` | 422 | mixcut | `MixcutClassifyTaskState` | 分类任务当前状态不允许这个操作，请刷新后重试 |
| `42298` | 422 | mixcut | `MixcutCategoryRequired` | 请选择素材类别 |
| `42299` | 422 | mixcut | `MixcutAssetNotVideo` | 只能加入视频素材，请从素材库选择视频 |
| `42900` | 429 | 框架 | `RateLimited` | 请求过于频繁，请稍后再试 |
| `50100` | 501 | 框架 | `NotImplementedFeature` | 该功能尚未实现 |
| `50200` | 502 | 框架 | `UpstreamError` | 上游服务异常 |
| `50271` | 502 | yyt | `YytQueryFailed` | 柚柚兔查询失败 |
| `50293` | 502 | mixcut | `MixcutIngestFailed` | 成片入库失败，请稍后重试 |
| `50300` | 503 | 框架 | `Unavailable` | 服务暂不可用，请稍后再试 |
| `50371` | 503 | yyt | `YytCliUnavailable` | 未找到 yyt-cli，或本机尚未完成柚柚兔授权 |
| `50372` | 503 | yyt | `YytAuthExpired` | 柚柚兔授权已失效，请在运行工作台的电脑上重新执行 yyt-cli login |
| `50471` | 504 | yyt | `YytQueryTimeout` | 柚柚兔查询超时，请稍后重试 |

---

## 4. 接口清单

| 模块 | 接口数 | 说明 |
|---|---|---|
| 身份 | 44 | 见下方 `4.1` |
| 任务 | 12 | 见下方 `4.2` |
| 模型 | 1 | 见下方 `4.3` |
| 生图 | 4 | 见下方 `4.4` |
| 分镜模板 | 1 | 见下方 `4.5` |
| 系统 | 2 | 见下方 `4.6` |
| 混剪 | 70 | 见下方 `4.7` |
| 创意拆解 | 207 | 见下方 `4.8` |
| 数据复盘 | 18 | 见下方 `4.9` |
| 语音识别配置 | 4 | 见下方 `4.10` |
| 导出 | 6 | 见下方 `4.11` |
| 消息中心 | 15 | 见下方 `4.12` |
| 资产库 | 49 | 见下方 `4.13` |
| LLM 配置 | 7 | 见下方 `4.14` |
| 模型驱动 | 14 | 见下方 `4.15` |
| 任务单 | 8 | 见下方 `4.16` |
| 模板封装 | 40 | 见下方 `4.17` |
| 用量看板 | 4 | 见下方 `4.18` |

### 4.1 身份（44 个）

| 方法 | 路径 | 说明 | 鉴权 |
|---|---|---|---|
| `GET` | `/api/v1/identity/feishu/departments` | 飞书通讯录部门列表 | 🔒 |
| `GET` | `/api/v1/identity/feishu/users` | 飞书通讯录成员搜索（分页） | 🔒 |
| `GET` | `/api/v1/identity/groups` | 小组列表（含成员与权限） | 🔒 |
| `POST` | `/api/v1/identity/groups` | 新建小组 | 🔒 |
| `GET` | `/api/v1/identity/groups/{group_id}` | 小组详情 | 🔒 |
| `PATCH` | `/api/v1/identity/groups/{group_id}` | 编辑小组资料 | 🔒 |
| `DELETE` | `/api/v1/identity/groups/{group_id}` | 删除小组（同时清成员与授权） | 🔒 |
| `GET` | `/api/v1/identity/groups/{group_id}/members` | 小组成员列表 | 🔒 |
| `PUT` | `/api/v1/identity/groups/{group_id}/members` | 设置小组成员（整组替换） | 🔒 |
| `PUT` | `/api/v1/identity/groups/{group_id}/permissions` | 设置小组整体权限（整组替换） | 🔒 |
| `POST` | `/api/v1/identity/login` | 登录换取令牌 | 公开 |
| `POST` | `/api/v1/identity/logout` | 退出登录（作废当前会话，幂等） | 公开 |
| `GET` | `/api/v1/identity/me` | 当前用户（含角色与权限码） | 🔒 |
| `PATCH` | `/api/v1/identity/me` | 修改自己的资料 | 🔒 |
| `GET` | `/api/v1/identity/me/logins` | 我的登录记录 | 🔒 |
| `POST` | `/api/v1/identity/me/password` | 修改自己的密码 | 🔒 |
| `GET` | `/api/v1/identity/me/sessions` | 我的登录会话 | 🔒 |
| `DELETE` | `/api/v1/identity/me/sessions` | 退出所有其他设备（保留当前） | 🔒 |
| `DELETE` | `/api/v1/identity/me/sessions/{session_id}` | 踢掉我的一条会话 | 🔒 |
| `GET` | `/api/v1/identity/password-policy` | 口令策略（匿名） | 公开 |
| `GET` | `/api/v1/identity/permission-tree` | 「分组 → 用户」的完整树（权限总览的左栏） | 🔒 |
| `GET` | `/api/v1/identity/permissions` | 全部权限点（按分组，供角色编辑界面） | 🔒 |
| `POST` | `/api/v1/identity/refresh` | 用刷新令牌换取新令牌 | 公开 |
| `GET` | `/api/v1/identity/roles` | 角色列表（含权限与人数） | 🔒 |
| `POST` | `/api/v1/identity/roles` | 创建角色 | 🔒 |
| `PATCH` | `/api/v1/identity/roles/{role_id}` | 编辑角色 | 🔒 |
| `DELETE` | `/api/v1/identity/roles/{role_id}` | 删除角色 | 🔒 |
| `PUT` | `/api/v1/identity/roles/{role_id}/permissions` | 设置角色权限（整组替换） | 🔒 |
| `GET` | `/api/v1/identity/team/permissions` | 团队基础权限（全体启用账号） | 🔒 |
| `PUT` | `/api/v1/identity/team/permissions` | 设置团队基础权限（整组替换） | 🔒 |
| `GET` | `/api/v1/identity/users` | 用户列表 | 🔒 |
| `POST` | `/api/v1/identity/users` | 创建用户 | 🔒 |
| `GET` | `/api/v1/identity/users/{user_id}` | 用户详情 | 🔒 |
| `PATCH` | `/api/v1/identity/users/{user_id}` | 编辑用户（含停用） | 🔒 |
| `DELETE` | `/api/v1/identity/users/{user_id}` | 停用用户（保留历史归属） | 🔒 |
| `GET` | `/api/v1/identity/users/{user_id}/effective-permissions` | 用户有效权限与四层来源 | 🔒 |
| `GET` | `/api/v1/identity/users/{user_id}/logins` | 某账号的登录记录 | 🔒 |
| `GET` | `/api/v1/identity/users/{user_id}/permission-exceptions` | 用户的个人例外（只对他关掉的权限码） | 🔒 |
| `PUT` | `/api/v1/identity/users/{user_id}/permission-exceptions` | 设置个人例外（整组替换；不动他的授予） | 🔒 |
| `GET` | `/api/v1/identity/users/{user_id}/permissions` | 用户单独授予的权限 | 🔒 |
| `PUT` | `/api/v1/identity/users/{user_id}/permissions` | 设置个人权限（整组替换） | 🔒 |
| `POST` | `/api/v1/identity/users/{user_id}/reset-password` | 管理员重置密码 | 🔒 |
| `POST` | `/api/v1/identity/users/{user_id}/revoke-sessions` | 踢下线（吊销该用户全部会话） | 🔒 |
| `PUT` | `/api/v1/identity/users/{user_id}/roles` | 设置用户角色（整组替换） | 🔒 |

#### `GET /api/v1/identity/feishu/departments`

**飞书通讯录部门列表**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `refresh` | query | `boolean` | 否 | 忽略进程内缓存重新拉取通讯录 |

**响应** `ApiResponse<FeishuDepartmentsOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `FeishuDepartmentOut[]` | 否 | 部门平铺列表（根部门在前，逐层展开） |

#### `GET /api/v1/identity/feishu/users`

**飞书通讯录成员搜索（分页）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `keyword` | query | `string` | 否 | 匹配姓名 / 邮箱 / 手机号 / open_id |
| `departmentId` | query | `string | null` | 否 | 按部门筛选（含子部门） |
| `refresh` | query | `boolean` | 否 | 忽略进程内缓存重新拉取通讯录 |
| `page` | query | `number` | 否 | 页码，从 1 开始 |
| `pageSize` | query | `number` | 否 | 每页条数 |

**响应** `ApiResponse<Page<FeishuUserOut>>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `FeishuUserOut[]` | 是 | 当前页数据 |
| `total` | `number` | 是 | 总条数（用于分页器） |
| `page` | `number` | 是 | 当前页码，从 1 开始 |
| `pageSize` | `number` | 是 | 每页条数 |

#### `GET /api/v1/identity/groups`

**小组列表（含成员与权限）**

**响应** `ApiResponse<GroupOut[]>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `[].id` | `string` | 是 | 小组 ID |
| `[].name` | `string` | 是 | 小组名称，唯一 |
| `[].description` | `string` | 否 | 小组说明 |
| `[].createdAt` | `string` | 是 | 创建时间（UTC） |
| `[].permissions` | `string[]` | 否 | 小组整体权限；成员自动获得 |
| `[].memberIds` | `string[]` | 否 | 成员用户 id；编辑成员时整组替换 |
| `[].memberCount` | `number` | 否 | 成员数 |

#### `POST /api/v1/identity/groups`

**新建小组**

**请求体** `GroupCreateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 是 | 小组名称，唯一 |
| `description` | `string` | 否 | 小组说明 |

**响应** `ApiResponse<GroupOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 小组 ID |
| `name` | `string` | 是 | 小组名称，唯一 |
| `description` | `string` | 否 | 小组说明 |
| `createdAt` | `string` | 是 | 创建时间（UTC） |
| `permissions` | `string[]` | 否 | 小组整体权限；成员自动获得 |
| `memberIds` | `string[]` | 否 | 成员用户 id；编辑成员时整组替换 |
| `memberCount` | `number` | 否 | 成员数 |

#### `GET /api/v1/identity/groups/{group_id}`

**小组详情**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `group_id` | path | `string` | 是 |  |

**响应** `ApiResponse<GroupOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 小组 ID |
| `name` | `string` | 是 | 小组名称，唯一 |
| `description` | `string` | 否 | 小组说明 |
| `createdAt` | `string` | 是 | 创建时间（UTC） |
| `permissions` | `string[]` | 否 | 小组整体权限；成员自动获得 |
| `memberIds` | `string[]` | 否 | 成员用户 id；编辑成员时整组替换 |
| `memberCount` | `number` | 否 | 成员数 |

#### `PATCH /api/v1/identity/groups/{group_id}`

**编辑小组资料**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `group_id` | path | `string` | 是 |  |

**请求体** `GroupUpdateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string \| null` | 否 | 小组名称 |
| `description` | `string \| null` | 否 | 小组说明 |

**响应** `ApiResponse<GroupOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 小组 ID |
| `name` | `string` | 是 | 小组名称，唯一 |
| `description` | `string` | 否 | 小组说明 |
| `createdAt` | `string` | 是 | 创建时间（UTC） |
| `permissions` | `string[]` | 否 | 小组整体权限；成员自动获得 |
| `memberIds` | `string[]` | 否 | 成员用户 id；编辑成员时整组替换 |
| `memberCount` | `number` | 否 | 成员数 |

#### `DELETE /api/v1/identity/groups/{group_id}`

**删除小组（同时清成员与授权）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `group_id` | path | `string` | 是 |  |

**响应** `ApiResponse<null>`（前端取 `res.data`）

#### `GET /api/v1/identity/groups/{group_id}/members`

**小组成员列表**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `group_id` | path | `string` | 是 |  |

**响应** `ApiResponse<UserOut[]>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `[].id` | `string` | 是 | 用户 ID |
| `[].username` | `string` | 是 | 登录名，入库前已转小写 |
| `[].displayName` | `string` | 否 | 昵称（顶栏展示用） |
| `[].email` | `string \| null` | 否 | 邮箱，未填为 null |
| `[].avatarUrl` | `string \| null` | 否 | 头像 URL，未设置为 null |
| `[].phone` | `string \| null` | 否 | 手机号，仅展示，未填为 null |
| `[].position` | `string \| null` | 否 | 职务，仅展示，未填为 null |
| `[].feishuOpenId` | `string \| null` | 否 | 绑定的飞书账号 open_id（通讯录选择）；未绑定为 null |
| `[].feishuName` | `string` | 否 | 绑定的飞书账号显示名 |
| `[].jobRoles` | `("supervisor" \| "director" \| "shooter" \| "editor" \| "aigc")[]` | 否 | 岗位（多选）：supervisor 主管 / director 编导 / shooter 拍摄 / editor 剪辑 / aigc |
| `[].isActive` | `boolean` | 否 | 是否启用；停用后无法登录且令牌立即失效 |
| `[].lastLoginAt` | `string \| null` | 否 | 最后登录时间，从未登录为 null |
| `[].createdAt` | `string` | 是 | 创建时间（UTC） |
| `[].roles` | `RoleBriefOut[]` | 否 | 拥有的角色 |

#### `PUT /api/v1/identity/groups/{group_id}/members`

**设置小组成员（整组替换）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `group_id` | path | `string` | 是 |  |

**请求体** `GroupMembersIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `userIds` | `string[]` | 否 | 成员用户 id，整组替换；传空数组即清空 |

**响应** `ApiResponse<GroupOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 小组 ID |
| `name` | `string` | 是 | 小组名称，唯一 |
| `description` | `string` | 否 | 小组说明 |
| `createdAt` | `string` | 是 | 创建时间（UTC） |
| `permissions` | `string[]` | 否 | 小组整体权限；成员自动获得 |
| `memberIds` | `string[]` | 否 | 成员用户 id；编辑成员时整组替换 |
| `memberCount` | `number` | 否 | 成员数 |

#### `PUT /api/v1/identity/groups/{group_id}/permissions`

**设置小组整体权限（整组替换）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `group_id` | path | `string` | 是 |  |

**请求体** `PermissionsIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `permissions` | `string[]` | 否 | 整组替换；传空数组即清空。出现未登记的权限码会被拒绝 |

**响应** `ApiResponse<GroupOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 小组 ID |
| `name` | `string` | 是 | 小组名称，唯一 |
| `description` | `string` | 否 | 小组说明 |
| `createdAt` | `string` | 是 | 创建时间（UTC） |
| `permissions` | `string[]` | 否 | 小组整体权限；成员自动获得 |
| `memberIds` | `string[]` | 否 | 成员用户 id；编辑成员时整组替换 |
| `memberCount` | `number` | 否 | 成员数 |

#### `POST /api/v1/identity/login`

**登录换取令牌**

**请求体** `LoginIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `username` | `string` | 是 | 用户名 |
| `password` | `string` | 是 | 密码 |

**响应** `ApiResponse<TokenOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `accessToken` | `string` | 是 | 访问令牌，放进 `Authorization: Bearer <token>` |
| `tokenType` | `string` | 否 | 令牌类型，固定 Bearer |
| `expiresIn` | `number` | 否 | 有效期（秒），过期后请求返回 401 |
| `refreshToken` | `string` | 否 | 刷新令牌，只用来换新的 accessToken，不能访问业务接口 |
| `refreshExpiresIn` | `number` | 否 | 刷新令牌有效期（秒）；续期时滑动延长 |
| `user` | `MeOut` | 是 | 登录用户，可省一次 `/me` 请求 |

#### `POST /api/v1/identity/logout`

**退出登录（作废当前会话，幂等）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `authorization` | header | `string | null` | 否 |  |

**响应** `ApiResponse<null>`（前端取 `res.data`）

#### `GET /api/v1/identity/me`

**当前用户（含角色与权限码）**

**响应** `ApiResponse<MeOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 用户 ID |
| `username` | `string` | 是 | 登录名，入库前已转小写 |
| `displayName` | `string` | 否 | 昵称（顶栏展示用） |
| `email` | `string \| null` | 否 | 邮箱，未填为 null |
| `avatarUrl` | `string \| null` | 否 | 头像 URL，未设置为 null |
| `phone` | `string \| null` | 否 | 手机号，仅展示，未填为 null |
| `position` | `string \| null` | 否 | 职务，仅展示，未填为 null |
| `feishuOpenId` | `string \| null` | 否 | 绑定的飞书账号 open_id（通讯录选择）；未绑定为 null |
| `feishuName` | `string` | 否 | 绑定的飞书账号显示名 |
| `jobRoles` | `("supervisor" \| "director" \| "shooter" \| "editor" \| "aigc")[]` | 否 | 岗位（多选）：supervisor 主管 / director 编导 / shooter 拍摄 / editor 剪辑 / aigc |
| `isActive` | `boolean` | 否 | 是否启用；停用后无法登录且令牌立即失效 |
| `lastLoginAt` | `string \| null` | 否 | 最后登录时间，从未登录为 null |
| `createdAt` | `string` | 是 | 创建时间（UTC） |
| `roles` | `RoleBriefOut[]` | 否 | 拥有的角色 |
| `permissions` | `string[]` | 否 | 展开后的权限码；含 `*` 表示超级管理员 |
| `workbenchUsername` | `string` | 否 | 个人配置的 AI 工作台账号 |
| `workbenchPasswordSet` | `boolean` | 否 | 是否已保存 AI 工作台密码 |

#### `PATCH /api/v1/identity/me`

**修改自己的资料**

**请求体** `ProfileUpdateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `displayName` | `string \| null` | 否 | 昵称 |
| `email` | `string \| null` | 否 | 邮箱；传 null 清空 |
| `currentPassword` | `string \| null` | 否 | 当前密码；仅当本次要修改邮箱时必填 |
| `avatarUrl` | `string \| null` | 否 | 头像 URL；传 null 清空 |
| `phone` | `string \| null` | 否 | 手机号；传 null 清空 |
| `position` | `string \| null` | 否 | 职务；传 null 清空 |
| `workbenchUsername` | `string \| null` | 否 | AI 工作台账号；传空串清空 |
| `workbenchPassword` | `string \| null` | 否 | AI 工作台密码；不传=不改，传空串清空 |

**响应** `ApiResponse<MeOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 用户 ID |
| `username` | `string` | 是 | 登录名，入库前已转小写 |
| `displayName` | `string` | 否 | 昵称（顶栏展示用） |
| `email` | `string \| null` | 否 | 邮箱，未填为 null |
| `avatarUrl` | `string \| null` | 否 | 头像 URL，未设置为 null |
| `phone` | `string \| null` | 否 | 手机号，仅展示，未填为 null |
| `position` | `string \| null` | 否 | 职务，仅展示，未填为 null |
| `feishuOpenId` | `string \| null` | 否 | 绑定的飞书账号 open_id（通讯录选择）；未绑定为 null |
| `feishuName` | `string` | 否 | 绑定的飞书账号显示名 |
| `jobRoles` | `("supervisor" \| "director" \| "shooter" \| "editor" \| "aigc")[]` | 否 | 岗位（多选）：supervisor 主管 / director 编导 / shooter 拍摄 / editor 剪辑 / aigc |
| `isActive` | `boolean` | 否 | 是否启用；停用后无法登录且令牌立即失效 |
| `lastLoginAt` | `string \| null` | 否 | 最后登录时间，从未登录为 null |
| `createdAt` | `string` | 是 | 创建时间（UTC） |
| `roles` | `RoleBriefOut[]` | 否 | 拥有的角色 |
| `permissions` | `string[]` | 否 | 展开后的权限码；含 `*` 表示超级管理员 |
| `workbenchUsername` | `string` | 否 | 个人配置的 AI 工作台账号 |
| `workbenchPasswordSet` | `boolean` | 否 | 是否已保存 AI 工作台密码 |

#### `GET /api/v1/identity/me/logins`

**我的登录记录**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `limit` | query | `number` | 否 | 返回条数 |

**响应** `ApiResponse<LoginEventListOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `LoginEventOut[]` | 否 | 按时间倒序 |

#### `POST /api/v1/identity/me/password`

**修改自己的密码**

**请求体** `PasswordChangeIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `oldPassword` | `string` | 是 | 当前密码 |
| `newPassword` | `string` | 是 | 新密码；至少 10 位，不能是纯数字，且不能与当前密码相同 |

**响应** `ApiResponse<null>`（前端取 `res.data`）

#### `GET /api/v1/identity/me/sessions`

**我的登录会话**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `limit` | query | `number` | 否 | 本页最多几条 |
| `offset` | query | `number` | 否 | 跳过几条（翻页用） |

**响应** `ApiResponse<SessionOut[]>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `[].id` | `string` | 是 | 会话 ID，踢下线时用它 |
| `[].userAgent` | `string` | 否 | 登录时的 UA，未记录为空串 |
| `[].ip` | `string` | 否 | 登录时的来源 IP |
| `[].lastSeenAt` | `string \| null` | 否 | 最近一次续期时间，从未续期为 null |
| `[].expiresAt` | `string` | 是 | 刷新令牌到期时间（UTC） |
| `[].createdAt` | `string` | 是 | 登录时间（UTC） |
| `[].current` | `boolean` | 否 | 是否是发起本次请求的会话；前端据此标「本机」 |

#### `DELETE /api/v1/identity/me/sessions`

**退出所有其他设备（保留当前）**

**响应** `ApiResponse<RevokedSessionsOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `revoked` | `number` | 是 | 本次吊销的会话数；已经失效的会话不计入 |

#### `DELETE /api/v1/identity/me/sessions/{session_id}`

**踢掉我的一条会话**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `session_id` | path | `string` | 是 |  |

**响应** `ApiResponse<null>`（前端取 `res.data`）

#### `GET /api/v1/identity/password-policy`

**口令策略（匿名）**

登录页与「重置密码」表单要在未登录状态下拿到策略，所以不挂鉴权依赖。

只暴露规则，不暴露任何账号信息。

**响应** `ApiResponse<PasswordPolicyOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `minLength` | `number` | 是 | 最短长度 |
| `maxLength` | `number` | 是 | 最长长度 |
| `forbidAllNumeric` | `boolean` | 是 | 是否禁止纯数字 |
| `forbidSameAsUsername` | `boolean` | 是 | 是否禁止与用户名相同；当前未启用，前端按 false 处理 |
| `message` | `string` | 是 | 可直接展示的一句话，前端不要自己拼 |

#### `GET /api/v1/identity/permission-tree`

**「分组 → 用户」的完整树（权限总览的左栏）**

**响应** `ApiResponse<PermissionTreeOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `groups` | `PermissionTreeGroupOut[]` | 否 |  |
| `ungrouped` | `PermissionTreeUserOut[]` | 否 | 不属于任何分组的账号 |

#### `GET /api/v1/identity/permissions`

**全部权限点（按分组，供角色编辑界面）**

**响应** `ApiResponse<PermissionCatalogOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `groups` | `PermissionGroupOut[]` | 否 | 按分组组织的全部权限点，角色编辑界面直接渲染 |
| `total` | `number` | 否 | 权限点总数 |

#### `POST /api/v1/identity/refresh`

**用刷新令牌换取新令牌**

**请求体** `RefreshIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `refreshToken` | `string` | 是 | 登录时拿到的刷新令牌 |

**响应** `ApiResponse<TokenOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `accessToken` | `string` | 是 | 访问令牌，放进 `Authorization: Bearer <token>` |
| `tokenType` | `string` | 否 | 令牌类型，固定 Bearer |
| `expiresIn` | `number` | 否 | 有效期（秒），过期后请求返回 401 |
| `refreshToken` | `string` | 否 | 刷新令牌，只用来换新的 accessToken，不能访问业务接口 |
| `refreshExpiresIn` | `number` | 否 | 刷新令牌有效期（秒）；续期时滑动延长 |
| `user` | `MeOut` | 是 | 登录用户，可省一次 `/me` 请求 |

#### `GET /api/v1/identity/roles`

**角色列表（含权限与人数）**

**响应** `ApiResponse<RoleOut[]>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `[].id` | `string` | 是 | 角色 ID |
| `[].code` | `string` | 是 | 角色标识，唯一；内置角色不可改 |
| `[].name` | `string` | 是 | 角色名称 |
| `[].description` | `string` | 否 | 角色说明 |
| `[].isSuperuser` | `boolean` | 否 | 持有即展开为 `*`，拥有全部权限 |
| `[].isBuiltin` | `boolean` | 否 | 内置角色：不可删除 |
| `[].sortOrder` | `number` | 否 | 排序值，小的在前 |
| `[].createdAt` | `string` | 是 | 创建时间（UTC） |
| `[].permissions` | `string[]` | 否 | 角色拥有的权限码 |
| `[].userCount` | `number` | 否 | 使用该角色的用户数 |
| `[].orphanedPermissions` | `string[]` | 否 | 已失效的权限码（权限点被删或改名后残留） |

#### `POST /api/v1/identity/roles`

**创建角色**

**请求体** `RoleCreateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `code` | `string` | 是 | 角色标识，唯一且不可改 |
| `name` | `string` | 是 | 角色名称 |
| `description` | `string` | 否 | 角色说明 |
| `permissions` | `string[]` | 否 | 权限码列表 |
| `isSuperuser` | `boolean` | 否 | 仅超级管理员可设置 |

**响应** `ApiResponse<RoleOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 角色 ID |
| `code` | `string` | 是 | 角色标识，唯一；内置角色不可改 |
| `name` | `string` | 是 | 角色名称 |
| `description` | `string` | 否 | 角色说明 |
| `isSuperuser` | `boolean` | 否 | 持有即展开为 `*`，拥有全部权限 |
| `isBuiltin` | `boolean` | 否 | 内置角色：不可删除 |
| `sortOrder` | `number` | 否 | 排序值，小的在前 |
| `createdAt` | `string` | 是 | 创建时间（UTC） |
| `permissions` | `string[]` | 否 | 角色拥有的权限码 |
| `userCount` | `number` | 否 | 使用该角色的用户数 |
| `orphanedPermissions` | `string[]` | 否 | 已失效的权限码（权限点被删或改名后残留） |

#### `PATCH /api/v1/identity/roles/{role_id}`

**编辑角色**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `role_id` | path | `string` | 是 |  |

**请求体** `RoleUpdateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string \| null` | 否 | 角色名称 |
| `description` | `string \| null` | 否 | 角色说明 |
| `isSuperuser` | `boolean \| null` | 否 | 仅超级管理员可设置 |

**响应** `ApiResponse<RoleOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 角色 ID |
| `code` | `string` | 是 | 角色标识，唯一；内置角色不可改 |
| `name` | `string` | 是 | 角色名称 |
| `description` | `string` | 否 | 角色说明 |
| `isSuperuser` | `boolean` | 否 | 持有即展开为 `*`，拥有全部权限 |
| `isBuiltin` | `boolean` | 否 | 内置角色：不可删除 |
| `sortOrder` | `number` | 否 | 排序值，小的在前 |
| `createdAt` | `string` | 是 | 创建时间（UTC） |
| `permissions` | `string[]` | 否 | 角色拥有的权限码 |
| `userCount` | `number` | 否 | 使用该角色的用户数 |
| `orphanedPermissions` | `string[]` | 否 | 已失效的权限码（权限点被删或改名后残留） |

#### `DELETE /api/v1/identity/roles/{role_id}`

**删除角色**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `role_id` | path | `string` | 是 |  |

**响应** `ApiResponse<null>`（前端取 `res.data`）

#### `PUT /api/v1/identity/roles/{role_id}/permissions`

**设置角色权限（整组替换）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `role_id` | path | `string` | 是 |  |

**请求体** `RolePermissionsIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `permissions` | `string[]` | 否 | 整组替换；出现未登记的权限码会被拒绝 |

**响应** `ApiResponse<RoleOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 角色 ID |
| `code` | `string` | 是 | 角色标识，唯一；内置角色不可改 |
| `name` | `string` | 是 | 角色名称 |
| `description` | `string` | 否 | 角色说明 |
| `isSuperuser` | `boolean` | 否 | 持有即展开为 `*`，拥有全部权限 |
| `isBuiltin` | `boolean` | 否 | 内置角色：不可删除 |
| `sortOrder` | `number` | 否 | 排序值，小的在前 |
| `createdAt` | `string` | 是 | 创建时间（UTC） |
| `permissions` | `string[]` | 否 | 角色拥有的权限码 |
| `userCount` | `number` | 否 | 使用该角色的用户数 |
| `orphanedPermissions` | `string[]` | 否 | 已失效的权限码（权限点被删或改名后残留） |

#### `GET /api/v1/identity/team/permissions`

**团队基础权限（全体启用账号）**

**响应** `ApiResponse<string[]>`（前端取 `res.data`）

#### `PUT /api/v1/identity/team/permissions`

**设置团队基础权限（整组替换）**

**请求体** `PermissionsIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `permissions` | `string[]` | 否 | 整组替换；传空数组即清空。出现未登记的权限码会被拒绝 |

**响应** `ApiResponse<string[]>`（前端取 `res.data`）

#### `GET /api/v1/identity/users`

**用户列表**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `keyword` | query | `string` | 否 | 匹配用户名/昵称/邮箱/手机号/职务 |
| `name` | query | `string` | 否 | 按姓名（昵称）模糊筛选 |
| `username` | query | `string` | 否 | 按账号模糊筛选 |
| `phone` | query | `string` | 否 | 按手机号模糊筛选 |
| `isActive` | query | `boolean | null` | 否 |  |
| `roleId` | query | `string | null` | 否 |  |
| `groupId` | query | `string | null` | 否 | 只看该小组成员 |
| `page` | query | `number` | 否 | 页码，从 1 开始 |
| `pageSize` | query | `number` | 否 | 每页条数 |

**响应** `ApiResponse<Page<UserOut>>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `UserOut[]` | 是 | 当前页数据 |
| `total` | `number` | 是 | 总条数（用于分页器） |
| `page` | `number` | 是 | 当前页码，从 1 开始 |
| `pageSize` | `number` | 是 | 每页条数 |

#### `POST /api/v1/identity/users`

**创建用户**

**请求体** `UserCreateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `username` | `string` | 是 | 登录名，3-64 位字母数字或 `. _ -`，会被转成小写 |
| `password` | `string` | 是 | 初始密码，管理员指定；至少 10 位，不能是纯数字 |
| `displayName` | `string` | 否 | 昵称，留空则与用户名相同 |
| `email` | `string \| null` | 否 | 邮箱 |
| `avatarUrl` | `string \| null` | 否 | 头像 URL |
| `phone` | `string \| null` | 否 | 手机号，仅展示 |
| `position` | `string \| null` | 否 | 职务，仅展示 |
| `feishuOpenId` | `string \| null` | 否 | 飞书账号 open_id（通讯录选择，可留空） |
| `feishuName` | `string` | 否 | 飞书账号显示名 |
| `jobRoles` | `("supervisor" \| "director" \| "shooter" \| "editor" \| "aigc")[]` | 否 | 岗位（多选），可留空 |
| `roleIds` | `string[]` | 否 | 角色 id 列表，可留空 |
| `groupIds` | `string[]` | 否 | 建号时加入的小组 id 列表，可留空；小组不存在会报 404 |

**响应** `ApiResponse<UserOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 用户 ID |
| `username` | `string` | 是 | 登录名，入库前已转小写 |
| `displayName` | `string` | 否 | 昵称（顶栏展示用） |
| `email` | `string \| null` | 否 | 邮箱，未填为 null |
| `avatarUrl` | `string \| null` | 否 | 头像 URL，未设置为 null |
| `phone` | `string \| null` | 否 | 手机号，仅展示，未填为 null |
| `position` | `string \| null` | 否 | 职务，仅展示，未填为 null |
| `feishuOpenId` | `string \| null` | 否 | 绑定的飞书账号 open_id（通讯录选择）；未绑定为 null |
| `feishuName` | `string` | 否 | 绑定的飞书账号显示名 |
| `jobRoles` | `("supervisor" \| "director" \| "shooter" \| "editor" \| "aigc")[]` | 否 | 岗位（多选）：supervisor 主管 / director 编导 / shooter 拍摄 / editor 剪辑 / aigc |
| `isActive` | `boolean` | 否 | 是否启用；停用后无法登录且令牌立即失效 |
| `lastLoginAt` | `string \| null` | 否 | 最后登录时间，从未登录为 null |
| `createdAt` | `string` | 是 | 创建时间（UTC） |
| `roles` | `RoleBriefOut[]` | 否 | 拥有的角色 |

#### `GET /api/v1/identity/users/{user_id}`

**用户详情**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `user_id` | path | `string` | 是 |  |

**响应** `ApiResponse<UserOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 用户 ID |
| `username` | `string` | 是 | 登录名，入库前已转小写 |
| `displayName` | `string` | 否 | 昵称（顶栏展示用） |
| `email` | `string \| null` | 否 | 邮箱，未填为 null |
| `avatarUrl` | `string \| null` | 否 | 头像 URL，未设置为 null |
| `phone` | `string \| null` | 否 | 手机号，仅展示，未填为 null |
| `position` | `string \| null` | 否 | 职务，仅展示，未填为 null |
| `feishuOpenId` | `string \| null` | 否 | 绑定的飞书账号 open_id（通讯录选择）；未绑定为 null |
| `feishuName` | `string` | 否 | 绑定的飞书账号显示名 |
| `jobRoles` | `("supervisor" \| "director" \| "shooter" \| "editor" \| "aigc")[]` | 否 | 岗位（多选）：supervisor 主管 / director 编导 / shooter 拍摄 / editor 剪辑 / aigc |
| `isActive` | `boolean` | 否 | 是否启用；停用后无法登录且令牌立即失效 |
| `lastLoginAt` | `string \| null` | 否 | 最后登录时间，从未登录为 null |
| `createdAt` | `string` | 是 | 创建时间（UTC） |
| `roles` | `RoleBriefOut[]` | 否 | 拥有的角色 |

#### `PATCH /api/v1/identity/users/{user_id}`

**编辑用户（含停用）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `user_id` | path | `string` | 是 |  |

**请求体** `UserUpdateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `displayName` | `string \| null` | 否 | 昵称 |
| `email` | `string \| null` | 否 | 邮箱；传 null 清空 |
| `avatarUrl` | `string \| null` | 否 | 头像 URL；传 null 清空 |
| `phone` | `string \| null` | 否 | 手机号；传 null 清空 |
| `position` | `string \| null` | 否 | 职务；传 null 清空 |
| `feishuOpenId` | `string \| null` | 否 | 飞书账号 open_id；传 null 清空绑定 |
| `feishuName` | `string \| null` | 否 | 飞书账号显示名（随 feishuOpenId 一起传；清空绑定时忽略） |
| `jobRoles` | `("supervisor" \| "director" \| "shooter" \| "editor" \| "aigc")[] \| null` | 否 | 岗位（多选，整组替换）；传 null 或空数组清空 |
| `isActive` | `boolean \| null` | 否 | 启用/停用；不能停用自己，且必须保留一个启用的超管。不接受 null：停用请传 false，不想改就不要传这个字段 |

**响应** `ApiResponse<UserOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 用户 ID |
| `username` | `string` | 是 | 登录名，入库前已转小写 |
| `displayName` | `string` | 否 | 昵称（顶栏展示用） |
| `email` | `string \| null` | 否 | 邮箱，未填为 null |
| `avatarUrl` | `string \| null` | 否 | 头像 URL，未设置为 null |
| `phone` | `string \| null` | 否 | 手机号，仅展示，未填为 null |
| `position` | `string \| null` | 否 | 职务，仅展示，未填为 null |
| `feishuOpenId` | `string \| null` | 否 | 绑定的飞书账号 open_id（通讯录选择）；未绑定为 null |
| `feishuName` | `string` | 否 | 绑定的飞书账号显示名 |
| `jobRoles` | `("supervisor" \| "director" \| "shooter" \| "editor" \| "aigc")[]` | 否 | 岗位（多选）：supervisor 主管 / director 编导 / shooter 拍摄 / editor 剪辑 / aigc |
| `isActive` | `boolean` | 否 | 是否启用；停用后无法登录且令牌立即失效 |
| `lastLoginAt` | `string \| null` | 否 | 最后登录时间，从未登录为 null |
| `createdAt` | `string` | 是 | 创建时间（UTC） |
| `roles` | `RoleBriefOut[]` | 否 | 拥有的角色 |

#### `DELETE /api/v1/identity/users/{user_id}`

**停用用户（保留历史归属）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `user_id` | path | `string` | 是 |  |

**响应** `ApiResponse<UserOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 用户 ID |
| `username` | `string` | 是 | 登录名，入库前已转小写 |
| `displayName` | `string` | 否 | 昵称（顶栏展示用） |
| `email` | `string \| null` | 否 | 邮箱，未填为 null |
| `avatarUrl` | `string \| null` | 否 | 头像 URL，未设置为 null |
| `phone` | `string \| null` | 否 | 手机号，仅展示，未填为 null |
| `position` | `string \| null` | 否 | 职务，仅展示，未填为 null |
| `feishuOpenId` | `string \| null` | 否 | 绑定的飞书账号 open_id（通讯录选择）；未绑定为 null |
| `feishuName` | `string` | 否 | 绑定的飞书账号显示名 |
| `jobRoles` | `("supervisor" \| "director" \| "shooter" \| "editor" \| "aigc")[]` | 否 | 岗位（多选）：supervisor 主管 / director 编导 / shooter 拍摄 / editor 剪辑 / aigc |
| `isActive` | `boolean` | 否 | 是否启用；停用后无法登录且令牌立即失效 |
| `lastLoginAt` | `string \| null` | 否 | 最后登录时间，从未登录为 null |
| `createdAt` | `string` | 是 | 创建时间（UTC） |
| `roles` | `RoleBriefOut[]` | 否 | 拥有的角色 |

#### `GET /api/v1/identity/users/{user_id}/effective-permissions`

**用户有效权限与四层来源**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `user_id` | path | `string` | 是 |  |

**响应** `ApiResponse<EffectivePermissionsOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `team` | `string[]` | 否 | 团队基础权限（全体启用账号） |
| `groups` | `GroupLayerOut[]` | 否 | 各所属小组授予的权限 |
| `personal` | `string[]` | 否 | 单独授予的权限 |
| `roles` | `string[]` | 否 | 现有角色授予的权限 |
| `pages` | `string[]` | 否 | 授予的页面权限（page:*）；决定侧栏与路由能进哪一页 |
| `gatedOff` | `string[]` | 否 | 被页面门控关掉的接口权限：四层并集里有、但它所属的页面一页都没授予。`资源:*` 会先摊成具体码再判定，所以这里列的是被关掉的**具体码**。界面拿它解释「为什么我有 task:read 却仍然 403」 |
| `effective` | `string[]` | 否 | 四层并集过完页面门控的结果；`*` 表示超级管理员。require() 唯一判据 |
| `roleDetails` | `RoleLayerOut[]` | 否 | 按角色拆开的授予明细（`roles` 是合并后的） |
| `sources` | `PermissionSourceOut[]` | 否 | 每个权限码的来源层。界面据此在每一行上标「来自 角色·内容编辑」。键是**摊开通配之后**的码，所以 `task:*` 也逐条列出具体动作 |
| `denied` | `string[]` | 否 | 个人例外：对这个账号单独关闭的码。**包含当前不生效的那些** ——角色撤了但那条例外还在，它必须仍然可见、可撤销，否则就是一个谁也看不见的隐藏状态 |
| `deniedOff` | `string[]` | 否 | 因为本人例外而不生效的码（授予了、但被关掉）。与 `gatedOff` 互斥：一个码不生效只有「你自己关的」和「页面没开」两种原因，界面按它分流 |

#### `GET /api/v1/identity/users/{user_id}/logins`

**某账号的登录记录**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `user_id` | path | `string` | 是 |  |
| `limit` | query | `number` | 否 | 返回条数 |

**响应** `ApiResponse<LoginEventListOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `LoginEventOut[]` | 否 | 按时间倒序 |

#### `GET /api/v1/identity/users/{user_id}/permission-exceptions`

**用户的个人例外（只对他关掉的权限码）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `user_id` | path | `string` | 是 |  |

**响应** `ApiResponse<string[]>`（前端取 `res.data`）

#### `PUT /api/v1/identity/users/{user_id}/permission-exceptions`

**设置个人例外（整组替换；不动他的授予）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `user_id` | path | `string` | 是 |  |

**请求体** `PermissionExceptionsIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `exceptions` | `string[]` | 否 | 对这个账号单独关闭的权限码（整组替换）。只接受目录里的具体码：不接受通配（`task:*` 的「关掉」没有唯一解释），也不接受 `identity:*` |

**响应** `ApiResponse<string[]>`（前端取 `res.data`）

#### `GET /api/v1/identity/users/{user_id}/permissions`

**用户单独授予的权限**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `user_id` | path | `string` | 是 |  |

**响应** `ApiResponse<string[]>`（前端取 `res.data`）

#### `PUT /api/v1/identity/users/{user_id}/permissions`

**设置个人权限（整组替换）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `user_id` | path | `string` | 是 |  |

**请求体** `PermissionsIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `permissions` | `string[]` | 否 | 整组替换；传空数组即清空。出现未登记的权限码会被拒绝 |

**响应** `ApiResponse<string[]>`（前端取 `res.data`）

#### `POST /api/v1/identity/users/{user_id}/reset-password`

**管理员重置密码**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `user_id` | path | `string` | 是 |  |

**请求体** `ResetPasswordIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `newPassword` | `string` | 是 | 管理员设置的新密码；至少 10 位，不能是纯数字 |

**响应** `ApiResponse<null>`（前端取 `res.data`）

#### `POST /api/v1/identity/users/{user_id}/revoke-sessions`

**踢下线（吊销该用户全部会话）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `user_id` | path | `string` | 是 |  |

**响应** `ApiResponse<RevokedSessionsOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `revoked` | `number` | 是 | 本次吊销的会话数；已经失效的会话不计入 |

#### `PUT /api/v1/identity/users/{user_id}/roles`

**设置用户角色（整组替换）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `user_id` | path | `string` | 是 |  |

**请求体** `UserRolesIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `roleIds` | `string[]` | 否 | 整组替换，传空数组即清空 |

**响应** `ApiResponse<UserOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 用户 ID |
| `username` | `string` | 是 | 登录名，入库前已转小写 |
| `displayName` | `string` | 否 | 昵称（顶栏展示用） |
| `email` | `string \| null` | 否 | 邮箱，未填为 null |
| `avatarUrl` | `string \| null` | 否 | 头像 URL，未设置为 null |
| `phone` | `string \| null` | 否 | 手机号，仅展示，未填为 null |
| `position` | `string \| null` | 否 | 职务，仅展示，未填为 null |
| `feishuOpenId` | `string \| null` | 否 | 绑定的飞书账号 open_id（通讯录选择）；未绑定为 null |
| `feishuName` | `string` | 否 | 绑定的飞书账号显示名 |
| `jobRoles` | `("supervisor" \| "director" \| "shooter" \| "editor" \| "aigc")[]` | 否 | 岗位（多选）：supervisor 主管 / director 编导 / shooter 拍摄 / editor 剪辑 / aigc |
| `isActive` | `boolean` | 否 | 是否启用；停用后无法登录且令牌立即失效 |
| `lastLoginAt` | `string \| null` | 否 | 最后登录时间，从未登录为 null |
| `createdAt` | `string` | 是 | 创建时间（UTC） |
| `roles` | `RoleBriefOut[]` | 否 | 拥有的角色 |

### 4.2 任务（12 个）

| 方法 | 路径 | 说明 | 鉴权 |
|---|---|---|---|
| `GET` | `/api/v1/tasks` | 任务列表 | 🔒 |
| `POST` | `/api/v1/tasks` | 创建任务 | 🔒 |
| `DELETE` | `/api/v1/tasks` | 批量删除任务 | 🔒 |
| `GET` | `/api/v1/tasks/feed` | 统一任务中心：视频生成、生图与本人可见的替换档案 | 🔒 |
| `GET` | `/api/v1/tasks/feed/tag-options` | 任务中心标签筛选选项（只覆盖视频任务实际用到的标签） | 🔒 |
| `GET` | `/api/v1/tasks/stats` | 任务统计（侧边栏角标） | 🔒 |
| `GET` | `/api/v1/tasks/{task_id}` | 任务详情 | 🔒 |
| `PATCH` | `/api/v1/tasks/{task_id}` | 更新任务（标题 / 收藏） | 🔒 |
| `POST` | `/api/v1/tasks/{task_id}/cancel` | 取消生成任务 | 🔒 |
| `POST` | `/api/v1/tasks/{task_id}/desubtitle` | 给成片派生去字幕版 | 🔒 |
| `POST` | `/api/v1/tasks/{task_id}/favorite` | 收藏 / 取消收藏 | 🔒 |
| `POST` | `/api/v1/tasks/{task_id}/retry` | 重试任务 | 🔒 |

#### `GET /api/v1/tasks`

**任务列表**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `status` | query | `TaskStatusFilter` | 否 | 状态筛选 |
| `keyword` | query | `string` | 否 | 标题 / 模型 / ID / 归属人 模糊搜索 |
| `sort` | query | `TaskSort` | 否 | 排序 |
| `scope` | query | `TaskScope` | 否 | 数据范围 |
| `onlyAuthorized` | query | `boolean` | 否 | 仅显示可下载任务 |
| `tagId` | query | `string | null` | 否 | 按引用素材标签筛选视频任务 |
| `page` | query | `number` | 否 | 页码，从 1 开始 |
| `pageSize` | query | `number` | 否 | 每页条数 |

**响应** `ApiResponse<TaskListOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `modules__task__schema__TaskOut[]` | 否 |  |
| `total` | `number` | 否 |  |
| `page` | `number` | 否 |  |
| `pageSize` | `number` | 否 |  |
| `stats` | `TaskStats` | 否 | 侧边栏角标用的分组计数 |
| `canReadAll` | `boolean` | 否 | 当前账号能否查看他人任务；false 时前端应收起「全部」选项 |

#### `POST /api/v1/tasks`

**创建任务**

**请求体** `CreateTaskIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `prompt` | `string` | 是 | 画面描述 |
| `title` | `string \| null` | 否 | 不传则截取 prompt |
| `idempotencyKey` | `string \| null` | 否 | 客户端为**一次提交意图**生成的幂等键（8~64 位字母/数字/下划线/连字符）。同键同内容重试返回原任务、不重复提交供应商；同键不同内容 409。不同键可以并发提交，不受“等上一条完成”限制 |
| `model` | `string \| null` | 否 | 模型 id 或名称，缺省取默认模型 |
| `durationSec` | `number \| null` | 否 | 视频时长（秒），缺省取模型的默认档位 |
| `aspectRatio` | `AspectRatio` | 否 | 画幅比例，缺省 9:16 竖屏 |
| `referenceLibraryIds` | `string[]` | 否 | 参考素材的资产库 v2 资产 id，最多 20 个，**顺序即提交顺序**。受理时校验：必须存在、当前账号能读、不在回收站 / 草稿里，且是 `image` / `video` / `audio` 之一（能否收图、收几张由模型的 `maxReferences` 决定）。传 id 而不是 URL：取件链接是私签的，供应商取不到 |
| `frameReferenceIds` | `string[]` | 否 | 模板帧替换选中的候选帧 id（`template_frame_candidates.id`），按帧槽顺序最多 3 个。受理时校验：候选属于当前账号与请求的模板版本、生成成功、批次未过期未丢弃；候选字节会复制到任务自有快照，批次过期/清理不影响已受理任务。不传时行为与旧请求完全一致 |
| `textLibraryIds` | `string[]` | 否 | 要拼进提示词的文本资产 id，按顺序对应 `{{Text 1}}` / `{{Text 2}}`…；提交时按当时版本冻结正文，之后编辑资产不影响本次生成与重试。只接受当前账号可读、在库的 text 类型资产，最多 8 份 |
| `stylePreset` | `string \| null` | 否 | 风格预设标识，留空为不套风格。**只在模型声明了 `stylePreset` 参数时可用**，取值须在它的 options 内；未声明的模型传非空值直接 400 |
| `billingMode` | `string \| null` | 否 | 计费模式：`free` 免费队列 / `credits` 积分加速。**只在模型声明了 `billingMode` 参数时可用**（当前只有 LibTV 两条队列），取值须在它的 options 内；未声明的模型传非空值直接 400 |
| `params` | `Record<string, unknown>` | 否 | 模型声明的**其余**参数，键与 `GET /models` 返回的 `paramSchema` 一致（如 `quality` / `seed`）。未声明的键会被 400 拒绝 —— 打错字被静默忽略的话，用户改的那个值从来没生效过，页面看起来却一切正常。顶层那几个键（`durationSec` / `aspectRatio` / `stylePreset` / `billingMode`）走各自的字段，不进这里 |
| `templateKey` | `string \| null` | 否 | 模板库提交时带上的模板身份（`TemplateSpec.spec_key`），用于使用次数统计。直接建任务不传。只做计数，不改变生成内容。 |
| `templateVersion` | `number \| null` | 否 | 本次使用的模板发布版本号（仅统计） |
| `templateName` | `string \| null` | 否 | 提交时的模板名快照（仅展示） |

**响应** `ApiResponse<core__response__ApiResponse_TaskOut___2>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `code` | `number` | 否 | 0 表示成功，其余为业务错误码 |
| `message` | `string` | 否 |  |
| `data` | `modules__task__schema__TaskOut \| null` | 否 |  |

#### `DELETE /api/v1/tasks`

**批量删除任务**

**请求体** `DeleteTasksIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `ids` | `string[]` | 是 | 要删除的任务 ID 列表 |

**响应** `ApiResponse<DeleteTasksOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `deleted` | `number` | 是 | 实际删除的条数 |
| `skipped` | `string[]` | 否 | 被跳过的任务 ID：不存在，或属于他人且没有 `task:read:all` |

#### `GET /api/v1/tasks/feed`

**统一任务中心：视频生成、生图与本人可见的替换档案**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `source` | query | `"all" | "video" | "image"` | 否 |  |
| `status` | query | `"all" | "queued" | "running" | "completed" | "failed" | "attention" | "cancelled"` | 否 |  |
| `keyword` | query | `string` | 否 |  |
| `sort` | query | `TaskSort` | 否 |  |
| `scope` | query | `TaskScope` | 否 |  |
| `onlyAuthorized` | query | `boolean` | 否 |  |
| `statsOnly` | query | `boolean` | 否 | 只返回统计，不组装条目；角标等轮询场景用 |
| `tagId` | query | `string | null` | 否 |  |
| `page` | query | `number` | 否 | 页码，从 1 开始 |
| `pageSize` | query | `number` | 否 | 每页条数 |

**响应** `ApiResponse<TaskFeedOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `TaskFeedItem[]` | 否 |  |
| `total` | `number` | 否 |  |
| `page` | `number` | 否 |  |
| `pageSize` | `number` | 否 |  |
| `stats` | `TaskFeedStats` | 否 | 状态页签统计；传 tagId 时只统计匹配标签的视频任务 |
| `canReadAll` | `boolean` | 否 | 可否查看他人的通用任务 |
| `warnings` | `string[]` | 否 | 部分来源不可用时的提示 |

#### `GET /api/v1/tasks/feed/tag-options`

**任务中心标签筛选选项（只覆盖视频任务实际用到的标签）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `scope` | query | `TaskScope` | 否 | 数据范围，与列表 scope 一致 |

**响应** `ApiResponse<TaskTagOptionsOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `dimensions` | `TaskTagDimensionOut[]` | 否 |  |

#### `GET /api/v1/tasks/stats`

**任务统计（侧边栏角标）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `scope` | query | `TaskScope` | 否 | 统计口径，与列表 scope 一致 |

**响应** `ApiResponse<TaskStats>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `all` | `number` | 否 | 总数 |
| `queued` | `number` | 否 | 排队中 |
| `running` | `number` | 否 | 生成中 |
| `completed` | `number` | 否 | 已完成 |
| `failed` | `number` | 否 | 失败 |
| `cancelled` | `number` | 否 | 已取消 |

#### `GET /api/v1/tasks/{task_id}`

**任务详情**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `task_id` | path | `string` | 是 | 任务 ID |

**响应** `ApiResponse<core__response__ApiResponse_TaskOut___2>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `code` | `number` | 否 | 0 表示成功，其余为业务错误码 |
| `message` | `string` | 否 |  |
| `data` | `modules__task__schema__TaskOut \| null` | 否 |  |

#### `PATCH /api/v1/tasks/{task_id}`

**更新任务（标题 / 收藏）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `task_id` | path | `string` | 是 | 任务 ID |

**请求体** `UpdateTaskIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `title` | `string \| null` | 否 | 新标题 |
| `favorited` | `boolean \| null` | 否 | 收藏状态 |

**响应** `ApiResponse<core__response__ApiResponse_TaskOut___2>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `code` | `number` | 否 | 0 表示成功，其余为业务错误码 |
| `message` | `string` | 否 |  |
| `data` | `modules__task__schema__TaskOut \| null` | 否 |  |

#### `POST /api/v1/tasks/{task_id}/cancel`

**取消生成任务**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `task_id` | path | `string` | 是 | 任务 ID |

**响应** `ApiResponse<core__response__ApiResponse_TaskOut___2>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `code` | `number` | 否 | 0 表示成功，其余为业务错误码 |
| `message` | `string` | 否 |  |
| `data` | `modules__task__schema__TaskOut \| null` | 否 |  |

#### `POST /api/v1/tasks/{task_id}/desubtitle`

**给成片派生去字幕版**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `task_id` | path | `string` | 是 | 任务 ID |

**响应** `ApiResponse<core__response__ApiResponse_TaskOut___2>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `code` | `number` | 否 | 0 表示成功，其余为业务错误码 |
| `message` | `string` | 否 |  |
| `data` | `modules__task__schema__TaskOut \| null` | 否 |  |

#### `POST /api/v1/tasks/{task_id}/favorite`

**收藏 / 取消收藏**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `task_id` | path | `string` | 是 | 任务 ID |

**响应** `ApiResponse<core__response__ApiResponse_TaskOut___2>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `code` | `number` | 否 | 0 表示成功，其余为业务错误码 |
| `message` | `string` | 否 |  |
| `data` | `modules__task__schema__TaskOut \| null` | 否 |  |

#### `POST /api/v1/tasks/{task_id}/retry`

**重试任务**

重试的结果只回 `id` / `status` / `updatedAt`。

不返回整份任务详情：`task:retry:any` 允许「帮别人重跑」，但没允许
「读别人的 prompt」——那是 `task:read:all` 的事（R6-05）。

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `task_id` | path | `string` | 是 | 任务 ID |
| `confirmCharged` | query | `boolean` | 否 | 任务带供应商任务号时（可能已计费）必须显式确认才重新生成 |

**响应** `ApiResponse<TaskRetryOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 任务 ID |
| `status` | `TaskStatus` | 是 | 重试后的状态，正常为 queued |
| `updatedAt` | `string` | 是 | 状态变更时间（UTC），即重新排队的时间 |

### 4.3 模型（1 个）

| 方法 | 路径 | 说明 | 鉴权 |
|---|---|---|---|
| `GET` | `/api/v1/models` | 可用模型目录（含参数 schema） | 🔒 |

#### `GET /api/v1/models`

**可用模型目录（含参数 schema）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `capability` | query | `Capability | null` | 否 | 能力筛选：video / image / audio |

**响应** `ApiResponse<core__response__ApiResponse_ModelListOut___1>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `code` | `number` | 否 | 0 表示成功，其余为业务错误码 |
| `message` | `string` | 否 |  |
| `data` | `modules__catalog__schema__ModelListOut \| null` | 否 |  |

### 4.4 生图（4 个）

| 方法 | 路径 | 说明 | 鉴权 |
|---|---|---|---|
| `POST` | `/api/v1/generations/image` | 提交生图 | 🔒 |
| `GET` | `/api/v1/images` | 生图历史（分页） | 🔒 |
| `DELETE` | `/api/v1/images` | 批量删除生图记录 | 🔒 |
| `POST` | `/api/v1/images/{job_id}/retry` | 重试失败的生图 | 🔒 |

#### `POST /api/v1/generations/image`

**提交生图**

受理即返回 `queued`，实际生成由后台队列完成；客户端轮询 `GET /images` 或明细接口取 `status` / `outputUrl`。

**请求体** `GenerateImageIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `prompt` | `string` | 是 | 画面描述 |
| `idempotencyKey` | `string \| null` | 否 | 客户端为**一次提交意图**生成的幂等键（8~64 位字母/数字/下划线/连字符）。同键同内容重试返回原记录、不重复提交供应商；同键不同内容 409。不同键可以并发提交，不受“等上一条完成”限制 |
| `name` | `string` | 否 | 任务名（生图历史 / 任务中心卡片上显示的名字）。留空时仍从提示词派生。模板库提交时传模板名 —— 否则一长段提示词会把卡片挤满，同名模板的多条任务也看不出是同一个模板出的。上限 200 与视频任务标题（`CreateTaskIn.title`）一致：模板名允许 160 字，模板库把模板名原样当任务名传，上限比它小就会在提交阶段被 422 打回。 |
| `templateKey` | `string \| null` | 否 | 模板库提交时带上的模板身份（`TemplateSpec.spec_key`），用于使用次数统计。直接生图不传。只做计数，不改变生成内容。 |
| `templateVersion` | `number \| null` | 否 | 本次使用的模板发布版本号（仅统计） |
| `templateName` | `string \| null` | 否 | 提交时的模板名快照（仅展示） |
| `size` | `string` | 否 | 宽x高，如 `1024x1536`；留空取模型 `paramSchema.size.default` |
| `count` | `number` | 否 | 张数；`0` 表示取模型默认。当前产物链路只保存单张结果，超过 1 张会被拒绝（供应商按 n 计费而我们只能落一张） |
| `params` | `Record<string, unknown>` | 否 | 模型声明的其他参数，键与 `GET /models` 返回的 `paramSchema` 一致（如 `quality` / `seed`）。未声明的键会被 400 拒绝，避免打错字被静默忽略；与顶层 `size` / `count` 重复时以顶层为准 |
| `model` | `string` | 否 | 模型 id，留空取默认 |
| `referenceLibraryIds` | `string[]` | 否 | 参考图（图生图 / 多图合成）的素材库资产 id，**按顺序生效**：多图合成时提示词里的「第一张 / 第二张」指的就是这个顺序，重排会让提示词与图片错位。只接受 `image` 类型且当前账号能读的资产，张数上限由模型 `maxReferences` 决定（`0` = 该模型不支持参考图）。传 id 而不是 URL：我们的取件链接是私签的、供应商访问不到，服务端读字节后以 `data:image/...;base64,...` 交给供应商 |
| `textLibraryIds` | `string[]` | 否 | 要拼进提示词的文本资产 id，**按顺序生效**：`{{Text 1}}` 指第 1 份、`{{Text 2}}` 指第 2 份。提交时把正文按当时版本冻结进任务，之后编辑资产不会改变这次生成与它的重试。只接受当前账号可读、在库的 `text` 类型资产；一次最多 8 份 |

**响应** `ApiResponse<ImageJobOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 生图记录 ID |
| `name` | `string` | 是 | 名称 |
| `prompt` | `string` | 是 | 画面描述 |
| `size` | `string` | 是 | 尺寸，如 `1024x1024` |
| `count` | `number` | 否 | 一次生成的张数 |
| `params` | `Record<string, unknown>` | 否 | 模型额外参数（不含 size / count），键按提交时的模型 `paramSchema` |
| `status` | `string` | 否 | 状态：`queued` / `running` / `succeeded` / `failed` |
| `progress` | `number` | 否 | 进度 0-100 |
| `model` | `string` | 否 | 模型可读名 |
| `modelId` | `string \| null` | 否 | 模型目录 id |
| `coverUrl` | `string` | 否 | 封面图地址（落库存对象 key，出参按当前存储驱动现签，可直接用于 <img>） |
| `outputUrl` | `string \| null` | 否 | 成图地址（成功后才有）：同样是按当前驱动现签的可访问地址，不要把它当「永久链接」持久化到别处 |
| `errorMessage` | `string \| null` | 否 | 失败原因 |
| `externalId` | `string \| null` | 否 | 供应商侧任务号；提交成功后有值，可用于对账 |
| `previousExternalId` | `string \| null` | 否 | 上一次提交的供应商任务号；带 confirmCharged 重试后保留的对账凭证 |
| `previousExternalIds` | `string[]` | 否 | 被替换掉的全部供应商任务号（旧的在前）。连续多次确认已扣费重试时，previousExternalId 只保留最近一个，全量凭证看这里 |
| `referenceLibraryIds` | `string[]` | 否 | 提交时带的参考图资产 id（顺序即提交顺序）；纯文生图为空 |
| `textLibraryIds` | `string[]` | 否 | 绑定的文本资产 id（顺序即提示词里 `{{Text N}}` 的编号顺序） |
| `textBindings` | `Record<string, unknown>[]` | 否 | 绑定的文案与版本快照（不含正文）：assetId / name / version / sha256 |
| `createdAt` | `string` | 是 | 创建时间（UTC） |

#### `GET /api/v1/images`

**生图历史（分页）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `job` | query | `string | null` | 否 | 只看这一条（深链定位） |
| `page` | query | `number` | 否 | 页码，从 1 开始 |
| `pageSize` | query | `number` | 否 | 每页条数 |

**响应** `ApiResponse<Page<ImageJobOut>>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `ImageJobOut[]` | 是 | 当前页数据 |
| `total` | `number` | 是 | 总条数（用于分页器） |
| `page` | `number` | 是 | 当前页码，从 1 开始 |
| `pageSize` | `number` | 是 | 每页条数 |

#### `DELETE /api/v1/images`

**批量删除生图记录**

删除生成历史（含进行中的记录）。

与 `DELETE /tasks` 同一套语义：能删本人的，有 `image:read:all` 才能删别人的；
不存在或无权限的 id 回在 `skipped` 里，不整批 403。

**删了就不能再重试**：失败记录上的 `externalId` 是核对"是否已扣费"的凭证。
用户 2026-11-15 明确接受这个取舍，所以这里不拦进行中的任务、也不要求二次确认。

**请求体** `DeleteImagesIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `ids` | `string[]` | 是 | 要删除的生图记录 ID 列表 |

**响应** `ApiResponse<DeleteImagesOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `deleted` | `number` | 是 | 实际删除的条数 |
| `skipped` | `string[]` | 否 | 被跳过的记录 ID：不存在，或属于他人且没有 `image:read:all` |

#### `POST /api/v1/images/{job_id}/retry`

**重试失败的生图**

`SUBMIT_UNKNOWN_MESSAGE` 承诺的「手动重试」出口（R11-02 / 手册 §5.6②）。

重试会再向供应商提交一次，因此要 `image:create`；替别人点还要 `image:retry:any`。
没有这个出口时，`failed` 记录会被 `handle_submit` 的终态早退永久锁死：
文案说「请核对后手动重试」，而用户根本无处可点。

记录带 `externalId`（供应商任务号）时说明**上一次可能已经扣费**，默认返回
409 要求先核对；只有带 `confirmCharged=true` 才允许重新提交。不带参数的
旧调用行为不变（R12-01）。

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `job_id` | path | `string` | 是 |  |
| `confirmCharged` | query | `boolean` | 否 | 确认上一次可能已扣费，仍要重新提交 |

**响应** `ApiResponse<ImageRetryOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 生图记录 ID |
| `status` | `string` | 是 | 重试后的状态，固定为 `queued` |

### 4.5 分镜模板（1 个）

| 方法 | 路径 | 说明 | 鉴权 |
|---|---|---|---|
| `GET` | `/api/v1/storyboards` | 分镜模板列表 | 🔒 |

#### `GET /api/v1/storyboards`

**分镜模板列表**

**响应** `ApiResponse<StoryboardListOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `StoryboardOut[]` | 否 |  |
| `total` | `number` | 否 |  |

### 4.6 系统（2 个）

| 方法 | 路径 | 说明 | 鉴权 |
|---|---|---|---|
| `GET` | `/api/v1/health` | 存活探针 | 公开 |
| `GET` | `/api/v1/health/ready` | 就绪探针（检查依赖） | 公开 |

#### `GET /api/v1/health`

**存活探针**

**响应** `ApiResponse<HealthOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `status` | `string` | 否 |  |
| `app` | `string` | 是 |  |
| `env` | `string` | 是 |  |
| `version` | `string` | 否 |  |

#### `GET /api/v1/health/ready`

**就绪探针（检查依赖）**

`status=down` 时返回 **503**，不是 200。

编排系统只看状态码：返回 200 时，无论响应体里写的是 `degraded` 还是 `down`，
k8s 都会把这台实例继续留在 Service 后面——判定了却没人执行，等于没判。
这是探针和普通接口的关键区别：普通接口用响应体表达业务结果，探针必须用状态码。

`degraded` 仍然返回 200：outbox 积压、缓存不可用这些「能服务但在漏」的情况，
摘掉实例只会让剩下的实例扛更多，反而更容易雪崩。它该触发的是告警，不是摘除。

**响应** `ApiResponse<ReadyOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `status` | `string` | 是 |  |
| `database` | `string` | 是 |  |
| `queueSize` | `number` | 是 |  |
| `checks` | `RuntimeCheckOut[]` | 否 |  |

### 4.7 混剪（70 个）

| 方法 | 路径 | 说明 | 鉴权 |
|---|---|---|---|
| `GET` | `/api/v1/mixcut/assets` | 剪辑素材列表 | 🔒 |
| `POST` | `/api/v1/mixcut/assets` | 从素材库加入镜头库 | 🔒 |
| `POST` | `/api/v1/mixcut/assets/bulk` | 批量整理素材 | 🔒 |
| `POST` | `/api/v1/mixcut/assets/copy` | 复制素材为新的引用（按引用 id） | 🔒 |
| `POST` | `/api/v1/mixcut/assets/move` | 移动素材到产品/文件夹（按引用 id） | 🔒 |
| `GET` | `/api/v1/mixcut/assets/summary` | 素材特殊范围计数 | 🔒 |
| `GET` | `/api/v1/mixcut/assets/{reference_id}` | 剪辑素材详情（按引用 id） | 🔒 |
| `PATCH` | `/api/v1/mixcut/assets/{reference_id}` | 改类别或标签（按引用 id） | 🔒 |
| `DELETE` | `/api/v1/mixcut/assets/{reference_id}` | 移出镜头库（按引用 id） | 🔒 |
| `GET` | `/api/v1/mixcut/assets/{reference_id}/stream` | 混剪引用素材的浏览器兼容视频预览 | 🔒 |
| `GET` | `/api/v1/mixcut/assets/{reference_id}/thumbnail` | 混剪引用素材的缩略图 | 🔒 |
| `POST` | `/api/v1/mixcut/categories` | 新增类别 | 🔒 |
| `PATCH` | `/api/v1/mixcut/categories/{category_id}` | 改类别 | 🔒 |
| `DELETE` | `/api/v1/mixcut/categories/{category_id}` | 删除类别 | 🔒 |
| `GET` | `/api/v1/mixcut/classification/model` | 读取当前生产分类模型 id（轻量只读，不含提示词/参数） | 🔒 |
| `GET` | `/api/v1/mixcut/classification/settings` | 读取素材分类生产配置（未保存过返回代码默认值） | 🔒 |
| `PUT` | `/api/v1/mixcut/classification/settings` | 保存素材分类生产配置（只有显式保存才写） | 🔒 |
| `POST` | `/api/v1/mixcut/classification/tasks` | 从未分类素材发起 AI 分类任务（排队，逐条产出建议） | 🔒 |
| `GET` | `/api/v1/mixcut/classification/tasks` | 分类任务历史（按发起时间倒序分页，只回汇总） | 🔒 |
| `GET` | `/api/v1/mixcut/classification/tasks/{task_id}` | 分类任务状态、汇总与逐条建议 | 🔒 |
| `POST` | `/api/v1/mixcut/classification/tasks/{task_id}/apply` | 应用人工编辑后的分类建议（冲突条目跳过，不覆盖人工结果） | 🔒 |
| `POST` | `/api/v1/mixcut/classification/tasks/{task_id}/cancel` | 取消分类任务（未开始的素材不再发送） | 🔒 |
| `POST` | `/api/v1/mixcut/classification/tasks/{task_id}/suggestions/{suggestion_id}/retry` | 手动重试一条失败的分类建议（只重发这一条） | 🔒 |
| `POST` | `/api/v1/mixcut/classification/test` | 用一条现有素材测试视频分类（只读，不写素材/建议/生产配置） | 🔒 |
| `POST` | `/api/v1/mixcut/cuts/{cut_id}/retry` | 重试失败的片子 | 🔒 |
| `POST` | `/api/v1/mixcut/cuts/{cut_id}/review` | 审核一条成片 | 🔒 |
| `GET` | `/api/v1/mixcut/cuts/{cut_id}/subtitle` | 审片字幕文本（自动字幕识别结果） | 🔒 |
| `PATCH` | `/api/v1/mixcut/cuts/{cut_id}/subtitle` | 保存审片字幕文本（只改文字，不改时间点） | 🔒 |
| `GET` | `/api/v1/mixcut/cuts/{cut_id}/thumbnail` | 一条成片的缩略图 | 🔒 |
| `GET` | `/api/v1/mixcut/cuts/{cut_id}/video` | 播放一条成片 | 🔒 |
| `GET` | `/api/v1/mixcut/folders` | 文件夹列表（只读，前端自己拼树） | 🔒 |
| `POST` | `/api/v1/mixcut/folders` | 新建文件夹（受深度上限约束） | 🔒 |
| `PATCH` | `/api/v1/mixcut/folders/{folder_id}` | 改名 / 排序 / 移动文件夹 | 🔒 |
| `DELETE` | `/api/v1/mixcut/folders/{folder_id}` | 删除空文件夹 | 🔒 |
| `POST` | `/api/v1/mixcut/folders/{folder_id}/copy` | 复制文件夹（目录结构 + 其中的引用） | 🔒 |
| `GET` | `/api/v1/mixcut/frameworks` | 我的框架 | 🔒 |
| `POST` | `/api/v1/mixcut/frameworks` | 新建框架 | 🔒 |
| `GET` | `/api/v1/mixcut/frameworks/{framework_id}` | 框架详情 | 🔒 |
| `PATCH` | `/api/v1/mixcut/frameworks/{framework_id}` | 编辑框架 | 🔒 |
| `DELETE` | `/api/v1/mixcut/frameworks/{framework_id}` | 删除框架 | 🔒 |
| `GET` | `/api/v1/mixcut/library/cuts` | 混剪成片库：已通过并入库的成片 | 🔒 |
| `GET` | `/api/v1/mixcut/limits` | 混剪范围限制（只读） | 🔒 |
| `POST` | `/api/v1/mixcut/orders` | 创建混剪工单 | 🔒 |
| `GET` | `/api/v1/mixcut/orders` | 我的混剪工单 | 🔒 |
| `POST` | `/api/v1/mixcut/orders/estimate` | 预估能出几条 | 🔒 |
| `POST` | `/api/v1/mixcut/orders/pool-preview` | 某段的候选池明细（补充/取消用） | 🔒 |
| `GET` | `/api/v1/mixcut/orders/summary` | 任务中心：工单轻量摘要 | 🔒 |
| `POST` | `/api/v1/mixcut/orders/voiceover-prepare` | 准备语音转写候选池（口播去重/自动字幕共用；只入队，不等待） | 🔒 |
| `GET` | `/api/v1/mixcut/orders/{order_id}` | 混剪工单详情 | 🔒 |
| `PATCH` | `/api/v1/mixcut/orders/{order_id}` | 编辑草稿 | 🔒 |
| `POST` | `/api/v1/mixcut/orders/{order_id}/cancel` | 取消工单 | 🔒 |
| `GET` | `/api/v1/mixcut/orders/{order_id}/reuse` | 同款再下单预填 | 🔒 |
| `GET` | `/api/v1/mixcut/orders/{order_id}/review` | 审片数据 | 🔒 |
| `POST` | `/api/v1/mixcut/orders/{order_id}/review/approve-all` | 批量通过 | 🔒 |
| `POST` | `/api/v1/mixcut/orders/{order_id}/submit` | 提交工单开始渲染 | 🔒 |
| `GET` | `/api/v1/mixcut/products` | 产品列表（只读，可选是否包含归档） | 🔒 |
| `POST` | `/api/v1/mixcut/products` | 新建产品（需 taxonomy 管理权限） | 🔒 |
| `PATCH` | `/api/v1/mixcut/products/{product_id}` | 改名 / 排序 / 归档产品 | 🔒 |
| `DELETE` | `/api/v1/mixcut/products/{product_id}` | 删除未使用的产品 | 🔒 |
| `GET` | `/api/v1/mixcut/referenced-library-ids` | 某目标位置已引用的素材库原片 id（选择器排除已添加项） | 🔒 |
| `GET` | `/api/v1/mixcut/renders/{render_id}/error` | 渲染失败的受控错误详情 | 🔒 |
| `GET` | `/api/v1/mixcut/renders/{render_id}/video` | 播放临时成片 | 🔒 |
| `GET` | `/api/v1/mixcut/review/orders` | 待审工单 | 🔒 |
| `GET` | `/api/v1/mixcut/review/orders/summary` | 审片：队列轻量摘要 | 🔒 |
| `GET` | `/api/v1/mixcut/reviewers` | 可选审片人 | 🔒 |
| `POST` | `/api/v1/mixcut/tags` | 新增标签 | 🔒 |
| `PATCH` | `/api/v1/mixcut/tags/{tag_id}` | 改标签 | 🔒 |
| `DELETE` | `/api/v1/mixcut/tags/{tag_id}` | 删除标签 | 🔒 |
| `GET` | `/api/v1/mixcut/taxonomy` | 类别与标签（计数跟随当前范围） | 🔒 |
| `GET` | `/api/v1/mixcut/voiceover-terms` | 口播词表（只读，展示用） | 🔒 |

#### `GET /api/v1/mixcut/assets`

**剪辑素材列表**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `productId` | query | `string | null` | 否 |  |
| `folderId` | query | `string | null` | 否 |  |
| `unassignedProduct` | query | `boolean` | 否 |  |
| `unfiled` | query | `boolean` | 否 |  |
| `libraryAssetId` | query | `string | null` | 否 |  |
| `categoryId` | query | `string | null` | 否 |  |
| `tagIds` | query | `string[] | null` | 否 |  |
| `q` | query | `string | null` | 否 |  |
| `invalid` | query | `boolean | null` | 否 |  |
| `unclassified` | query | `boolean` | 否 |  |
| `sort` | query | `"-createdAt" | "createdAt" | "name" | "duration"` | 否 |  |
| `page` | query | `number` | 否 | 页码，从 1 开始 |
| `pageSize` | query | `number` | 否 | 每页条数 |

**响应** `ApiResponse<Page<MixcutAssetOut>>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `MixcutAssetOut[]` | 是 | 当前页数据 |
| `total` | `number` | 是 | 总条数（用于分页器） |
| `page` | `number` | 是 | 当前页码，从 1 开始 |
| `pageSize` | `number` | 是 | 每页条数 |

#### `POST /api/v1/mixcut/assets`

**从素材库加入镜头库**

**请求体** `MixcutAssetsIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `libraryAssetIds` | `string[]` | 是 |  |
| `categoryId` | `string \| null` | 否 |  |
| `tagIds` | `string[]` | 否 |  |
| `productId` | `string` | 否 |  |
| `folderId` | `string` | 否 |  |

**响应** `ApiResponse<MixcutAssetsAddedOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `added` | `number` | 是 |  |
| `skipped` | `number` | 是 |  |

#### `POST /api/v1/mixcut/assets/bulk`

**批量整理素材**

**请求体** `MixcutBulkIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `assetIds` | `string[]` | 是 |  |
| `action` | `"setCategory" \| "addTags" \| "removeTags" \| "remove" \| "setProduct" \| "moveFolder"` | 是 |  |
| `categoryId` | `string \| null` | 否 |  |
| `tagIds` | `string[]` | 否 |  |
| `productId` | `string \| null` | 否 |  |
| `folderId` | `string \| null` | 否 |  |

**响应** `ApiResponse<MixcutBulkOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `affected` | `number` | 是 |  |
| `skipped` | `number` | 是 |  |

#### `POST /api/v1/mixcut/assets/copy`

**复制素材为新的引用（按引用 id）**

**请求体** `MixcutAssetCopyIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `assetIds` | `string[]` | 是 |  |
| `productId` | `string` | 否 |  |
| `folderId` | `string` | 否 |  |

**响应** `ApiResponse<MixcutAssetsCopiedOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `copied` | `number` | 是 |  |
| `skipped` | `number` | 是 |  |

#### `POST /api/v1/mixcut/assets/move`

**移动素材到产品/文件夹（按引用 id）**

**请求体** `MixcutAssetMoveIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `assetIds` | `string[]` | 是 |  |
| `productId` | `string` | 否 |  |
| `folderId` | `string` | 否 |  |

**响应** `ApiResponse<MixcutAssetsMovedOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `moved` | `number` | 是 |  |
| `skipped` | `number` | 是 |  |

#### `GET /api/v1/mixcut/assets/summary`

**素材特殊范围计数**

**响应** `ApiResponse<MixcutAssetSummaryOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `allReferences` | `number` | 否 |  |
| `unassigned` | `number` | 否 |  |
| `unfiled` | `number` | 否 |  |
| `unclassified` | `number` | 否 |  |
| `invalid` | `number` | 否 |  |

#### `GET /api/v1/mixcut/assets/{reference_id}`

**剪辑素材详情（按引用 id）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `reference_id` | path | `string` | 是 |  |

**响应** `ApiResponse<MixcutAssetOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `libraryAssetId` | `string` | 是 |  |
| `productId` | `string` | 否 |  |
| `folderId` | `string` | 否 |  |
| `name` | `string` | 是 |  |
| `kind` | `string` | 是 |  |
| `durationSec` | `number \| null` | 否 |  |
| `width` | `number \| null` | 否 |  |
| `height` | `number \| null` | 否 |  |
| `hasAudio` | `boolean` | 否 |  |
| `coverUrl` | `string \| null` | 否 |  |
| `streamUrl` | `string \| null` | 否 |  |
| `categoryId` | `string \| null` | 是 |  |
| `tagIds` | `string[]` | 否 |  |
| `valid` | `boolean` | 是 |  |
| `createdAt` | `string` | 是 |  |

#### `PATCH /api/v1/mixcut/assets/{reference_id}`

**改类别或标签（按引用 id）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `reference_id` | path | `string` | 是 |  |

**请求体** `MixcutAssetPatchIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `categoryId` | `string \| null` | 否 |  |
| `tagIds` | `string[] \| null` | 否 |  |

**响应** `ApiResponse<MixcutAssetOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `libraryAssetId` | `string` | 是 |  |
| `productId` | `string` | 否 |  |
| `folderId` | `string` | 否 |  |
| `name` | `string` | 是 |  |
| `kind` | `string` | 是 |  |
| `durationSec` | `number \| null` | 否 |  |
| `width` | `number \| null` | 否 |  |
| `height` | `number \| null` | 否 |  |
| `hasAudio` | `boolean` | 否 |  |
| `coverUrl` | `string \| null` | 否 |  |
| `streamUrl` | `string \| null` | 否 |  |
| `categoryId` | `string \| null` | 是 |  |
| `tagIds` | `string[]` | 否 |  |
| `valid` | `boolean` | 是 |  |
| `createdAt` | `string` | 是 |  |

#### `DELETE /api/v1/mixcut/assets/{reference_id}`

**移出镜头库（按引用 id）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `reference_id` | path | `string` | 是 |  |

**响应** `ApiResponse<MixcutAssetRemovedOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `removed` | `boolean` | 是 |  |

#### `GET /api/v1/mixcut/assets/{reference_id}/stream`

**混剪引用素材的浏览器兼容视频预览**

混剪域读取通道：只要求 `mixcut:asset:read` 且该引用存在，不再查资产库逐资产 ACL。

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `reference_id` | path | `string` | 是 |  |

**响应** `ApiResponse<unknown>`（前端取 `res.data`）

#### `GET /api/v1/mixcut/assets/{reference_id}/thumbnail`

**混剪引用素材的缩略图**

任务中心 / 审片卡片也会用封面：任意混剪读入口（素材读 / 工单读 / 审片）都可取缩略图。

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `reference_id` | path | `string` | 是 |  |

**响应** `ApiResponse<unknown>`（前端取 `res.data`）

#### `POST /api/v1/mixcut/categories`

**新增类别**

**请求体** `MixcutTaxonomyNameIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 是 |  |
| `sortOrder` | `number` | 否 |  |

**响应** `ApiResponse<MixcutCategoryOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `sortOrder` | `number` | 是 |  |
| `assetCount` | `number` | 是 |  |
| `frameworkCount` | `number` | 否 |  |

#### `PATCH /api/v1/mixcut/categories/{category_id}`

**改类别**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `category_id` | path | `string` | 是 |  |

**请求体** `MixcutTaxonomyPatchIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string \| null` | 否 |  |
| `sortOrder` | `number \| null` | 否 |  |

**响应** `ApiResponse<MixcutCategoryOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `sortOrder` | `number` | 是 |  |
| `assetCount` | `number` | 是 |  |
| `frameworkCount` | `number` | 否 |  |

#### `DELETE /api/v1/mixcut/categories/{category_id}`

**删除类别**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `category_id` | path | `string` | 是 |  |

**响应** `ApiResponse<MixcutRemovedOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `removed` | `boolean` | 是 |  |

#### `GET /api/v1/mixcut/classification/model`

**读取当前生产分类模型 id（轻量只读，不含提示词/参数）**

素材库发起确认用：只回答「会调用哪个付费模型」。

- 权限：`mixcut:asset:classify`，与发起任务同一口径；发起的人不必额外持有
  `llm_config:read` 才能看到模型；
- 只回模型 id：system prompt、采样参数与预算仍由
  `GET /classification/settings`（`llm_config:read`）管理；
- `model` 为空串表示还没保存视频模型，此时发起任务会被后端拒绝。

**响应** `ApiResponse<MixcutClassifyModelOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `model` | `string` | 否 | 当前生产分类模型 id；空串表示还没保存 |

#### `GET /api/v1/mixcut/classification/settings`

**读取素材分类生产配置（未保存过返回代码默认值）**

LLM 配置页「素材分类测试」读取生产配置。

- 权限：`llm_config:read`（测试页受 LLM 配置管理权限控制）；
- `customized=false` 表示库里没有保存过，各字段是代码默认值；
- `model` 为空串说明还没有选择视频模型，需要显式保存后才能用于生产任务。

**响应** `ApiResponse<MixcutClassificationSettingsOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `model` | `string` | 否 | 平台模型 id；空串表示还没保存 |
| `fallbackModel` | `string` | 否 | 备用模型 id（可选）；空串表示未配置 |
| `systemPrompt` | `string` | 是 | 生产分类的 system prompt |
| `userPromptTemplate` | `string` | 是 | 生产分类的用户指令模板 |
| `temperature` | `number` | 是 | 采样温度 0–2 |
| `maxTokens` | `number` | 是 | 最大输出 token |
| `timeoutSec` | `number` | 是 | 单次请求超时（秒） |
| `budgetSec` | `number` | 是 | 单条调用的总预算（秒）；保证不小于单次超时 |
| `extraParams` | `Record<string, unknown>` | 否 | 额外供应商参数（必须是 JSON 对象） |
| `customized` | `boolean` | 否 | 是否保存过覆盖配置；false 表示代码默认值 |

#### `PUT /api/v1/mixcut/classification/settings`

**保存素材分类生产配置（只有显式保存才写）**

LLM 配置页「覆盖生产配置」：模型、提示词、temperature、token 与预算。

- 权限：`llm_config:write`；
- 校验：模型必须已标记「视频」能力、prompt 不能为空或只有空白、
  总预算不小于单次超时、额外参数必须是 JSON 对象且不能覆盖结构字段；
- 写入 `app_meta.mixcut.classification.settings`，带版本 CAS；并发保存 409；
- 测试页的临时运行不经过这里，只有显式保存才会写。

**请求体** `MixcutClassificationSettingsIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `model` | `string` | 是 | 平台模型 id；必须已在 LLM 配置里标记 video 能力 |
| `fallbackModel` | `string` | 否 | 备用模型 id（可选）；必须已在 LLM 配置里标记 video 能力 |
| `systemPrompt` | `string` | 是 | 生产分类的 system prompt；不能为空或只有空白 |
| `userPromptTemplate` | `string` | 否 | 生产分类的用户指令模板；留空用内置默认；可用占位符 {{taxonomy}}/{{asset_name}}/{{duration_sec}} |
| `temperature` | `number` | 否 | 采样温度 0–2 |
| `maxTokens` | `number` | 否 | 最大输出 token |
| `timeoutSec` | `number` | 否 | 单次请求超时（秒） |
| `budgetSec` | `number` | 否 | 整次任务总预算（秒），不能小于单次超时 |
| `extraParams` | `Record<string, unknown>` | 否 | 额外供应商参数（必须是 JSON 对象）；不能包含 model/messages/stream/temperature/max_tokens |

**响应** `ApiResponse<MixcutClassificationSettingsOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `model` | `string` | 否 | 平台模型 id；空串表示还没保存 |
| `fallbackModel` | `string` | 否 | 备用模型 id（可选）；空串表示未配置 |
| `systemPrompt` | `string` | 是 | 生产分类的 system prompt |
| `userPromptTemplate` | `string` | 是 | 生产分类的用户指令模板 |
| `temperature` | `number` | 是 | 采样温度 0–2 |
| `maxTokens` | `number` | 是 | 最大输出 token |
| `timeoutSec` | `number` | 是 | 单次请求超时（秒） |
| `budgetSec` | `number` | 是 | 单条调用的总预算（秒）；保证不小于单次超时 |
| `extraParams` | `Record<string, unknown>` | 否 | 额外供应商参数（必须是 JSON 对象） |
| `customized` | `boolean` | 否 | 是否保存过覆盖配置；false 表示代码默认值 |

#### `POST /api/v1/mixcut/classification/tasks`

**从未分类素材发起 AI 分类任务（排队，逐条产出建议）**

校验通过后建任务与逐条建议占位，状态 `queued`；本接口不调用模型。

- 权限：`mixcut:asset:classify`（会花钱，与「管理素材」分开）；
- 素材：1–50 条（后台按每批 10 条自动分批）、不能重复、全部未分类、全部视频、
  原片 ≤50MB 且 ≤30 秒；
- 模型：取 LLM 配置页保存的生产配置，必须已标记「视频」能力，发起时冻结成快照；
- 同一素材同时只能有一条待处理/运行中的建议（不重复计费）。

**请求体** `MixcutClassifyTaskIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `assetIds` | `string[]` | 否 | 剪辑素材引用 id 列表；50 条以内、重复直接拒绝（不去重）、且必须都是未分类视频 |

**响应** `ApiResponse<MixcutClassifyTaskOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `status` | `string` | 是 |  |
| `createdBy` | `string` | 是 |  |
| `createdByName` | `string` | 否 |  |
| `model` | `string` | 是 |  |
| `promptVersion` | `string` | 是 |  |
| `settings` | `MixcutClassifyTaskSettingsOut` | 是 |  |
| `totalCount` | `number` | 否 |  |
| `succeededCount` | `number` | 否 |  |
| `failedCount` | `number` | 否 |  |
| `skippedCount` | `number` | 否 |  |
| `error` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `startedAt` | `string \| null` | 否 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `suggestions` | `MixcutClassifySuggestionOut[]` | 否 |  |

#### `GET /api/v1/mixcut/classification/tasks`

**分类任务历史（按发起时间倒序分页，只回汇总）**

历史任务列表：重新打开一条旧任务之前的那一屏。

- 权限：`mixcut:asset:read` 或 `mixcut:asset:classify` **任一**即可读——
  只读审计的人不必拿到花钱的开关，刚发起完任务的人也不必额外有素材读权限；
- 入口：素材库页头「分类任务历史」在有两者任一时出现；
- 可见范围：**全部任务**（与详情/取消同一共享口径），不按发起人过滤；
- 排序：发起时间倒序（同一微秒用 id 兜底），分页参数 `page`/`pageSize`
  （不传时后端默认一页 24 条，历史弹窗显式要 10 条）；
- 只回汇总（谁、何时、模型、提示词版本、总数/成功/失败/跳过、状态、起止时间），
  不逐条回建议——要看逐条结果点进详情。

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `page` | query | `number` | 否 | 页码，从 1 开始 |
| `pageSize` | query | `number` | 否 | 每页条数 |

**响应** `ApiResponse<Page<MixcutClassifyTaskSummaryOut>>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `MixcutClassifyTaskSummaryOut[]` | 是 | 当前页数据 |
| `total` | `number` | 是 | 总条数（用于分页器） |
| `page` | `number` | 是 | 当前页码，从 1 开始 |
| `pageSize` | `number` | 是 | 每页条数 |

#### `GET /api/v1/mixcut/classification/tasks/{task_id}`

**分类任务状态、汇总与逐条建议**

重新打开历史任务的结果。

- 权限：`mixcut:asset:read` 或 `mixcut:asset:classify` **任一**（查看结果不
  额外收钱；发起/取消/重试/应用仍只认 classify）；
- 默认不返回 `rawResponse`（每条约几 KB），定位解析问题时带 `includeRaw=true`。

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `task_id` | path | `string` | 是 |  |
| `includeRaw` | query | `boolean` | 否 | 是否返回模型原始回复；默认不返回（可能几 KB/条） |

**响应** `ApiResponse<MixcutClassifyTaskOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `status` | `string` | 是 |  |
| `createdBy` | `string` | 是 |  |
| `createdByName` | `string` | 否 |  |
| `model` | `string` | 是 |  |
| `promptVersion` | `string` | 是 |  |
| `settings` | `MixcutClassifyTaskSettingsOut` | 是 |  |
| `totalCount` | `number` | 否 |  |
| `succeededCount` | `number` | 否 |  |
| `failedCount` | `number` | 否 |  |
| `skippedCount` | `number` | 否 |  |
| `error` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `startedAt` | `string \| null` | 否 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `suggestions` | `MixcutClassifySuggestionOut[]` | 否 |  |

#### `POST /api/v1/mixcut/classification/tasks/{task_id}/apply`

**应用人工编辑后的分类建议（冲突条目跳过，不覆盖人工结果）**

把审核弹窗里勾选/编辑后的建议写进素材。

- 权限：`mixcut:asset:classify`（与发起/取消/重试同一口径）；
- 只有任务进入终态（完成/取消/失败）才能应用；排队/运行中返回 422，不写任何东西；
- 入参：建议 id + 人工确认后的类别/标签；可只提交勾选中的部分；
- `categoryId` 为空 = 明确跳过这条，素材保持未分类；只写类别、标签留空也允许；
- 服务端重新校验：建议属于该任务且已完成、类别存在、标签属于类别、素材仍为
  未分类且版本与发起快照一致；
- 素材已被人工分类/删除、明确不采纳 → 建议置「已跳过」；类别/标签写错等待修正
  的校验失败只报原因，建议保持可应用；
- 冲突/已处理逐条跳过并返回原因，不让整批失败，也不覆盖人工结果；
- 应用成功的条目在同一事务里写素材类别+标签并递增 `classification_version`；
  任务汇总按建议真实状态重算（`applied` 计入成功，另给 `skippedCount`），
  返回刷新后的任务。

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `task_id` | path | `string` | 是 |  |

**请求体** `MixcutClassifyApplyIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `MixcutClassifyApplyItemIn[]` | 否 | 要应用的建议及人工编辑后的类别/标签；50 条以内 |

**响应** `ApiResponse<MixcutClassifyApplyOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `applied` | `number` | 否 |  |
| `skipped` | `number` | 否 |  |
| `results` | `MixcutClassifyApplyResultOut[]` | 否 |  |
| `task` | `MixcutClassifyTaskOut` | 是 |  |

#### `POST /api/v1/mixcut/classification/tasks/{task_id}/cancel`

**取消分类任务（未开始的素材不再发送）**

把任务标记为取消，未开始的建议置为「已跳过」。

本接口不打断在途请求（它跑完但不会被自动应用）；已结束的任务返回 422。

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `task_id` | path | `string` | 是 |  |

**响应** `ApiResponse<MixcutClassifyTaskOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `status` | `string` | 是 |  |
| `createdBy` | `string` | 是 |  |
| `createdByName` | `string` | 否 |  |
| `model` | `string` | 是 |  |
| `promptVersion` | `string` | 是 |  |
| `settings` | `MixcutClassifyTaskSettingsOut` | 是 |  |
| `totalCount` | `number` | 否 |  |
| `succeededCount` | `number` | 否 |  |
| `failedCount` | `number` | 否 |  |
| `skippedCount` | `number` | 否 |  |
| `error` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `startedAt` | `string \| null` | 否 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `suggestions` | `MixcutClassifySuggestionOut[]` | 否 |  |

#### `POST /api/v1/mixcut/classification/tasks/{task_id}/suggestions/{suggestion_id}/retry`

**手动重试一条失败的分类建议（只重发这一条）**

把一条失败建议退回待处理并投一条单条 job；任务退回 `running`。

- 权限：`mixcut:asset:classify`（重试会再花一次钱）；
- 只有「失败」的建议能重试；任务还在排队/运行中返回 422（同一任务不并发付费）；
- 已发出的付费请求不会被自动重发（见 `classification_worker` 的重试口径）；
- 素材已被人工分类或引用已删除时 422 / 404，不发出注定无用的调用。

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `task_id` | path | `string` | 是 |  |
| `suggestion_id` | path | `string` | 是 |  |

**响应** `ApiResponse<MixcutClassifyTaskOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `status` | `string` | 是 |  |
| `createdBy` | `string` | 是 |  |
| `createdByName` | `string` | 否 |  |
| `model` | `string` | 是 |  |
| `promptVersion` | `string` | 是 |  |
| `settings` | `MixcutClassifyTaskSettingsOut` | 是 |  |
| `totalCount` | `number` | 否 |  |
| `succeededCount` | `number` | 否 |  |
| `failedCount` | `number` | 否 |  |
| `skippedCount` | `number` | 否 |  |
| `error` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `startedAt` | `string \| null` | 否 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `suggestions` | `MixcutClassifySuggestionOut[]` | 否 |  |

#### `POST /api/v1/mixcut/classification/test`

**用一条现有素材测试视频分类（只读，不写素材/建议/生产配置）**

LLM 配置页的「素材分类测试」。

- 权限：现有 `llm_config:write`（测试不是生产分类，不占用 `mixcut:asset:classify`）；
- 只读：不写素材、不写建议、不改模型/提示词配置；
- 限制：原片 ≤50MB、时长 ≤30 秒，超限在发送前 400，不抽帧/压缩；
- 模型必须已标记「视频」能力；
- 解析失败返回 HTTP 200 + `ok=false` + 原始响应与原因（调用已计费，不是传输错误）。

**请求体** `MixcutClassifyTestIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `assetId` | `string` | 是 | 剪辑素材引用 id（不是素材库原片 id） |
| `modelId` | `string` | 是 | 平台模型 id；必须已在 LLM 配置里标记 video 能力 |
| `fallbackModel` | `string` | 否 | 备用模型 id（可选）；必须已在 LLM 配置里标记 video 能力 |
| `systemPrompt` | `string` | 否 | 临时 system prompt；留空用内置默认（任务说明与 JSON schema 始终内置） |
| `userPromptTemplate` | `string` | 否 | 临时用户指令模板；留空用内置默认（可用占位符 {{taxonomy}}/{{asset_name}}/{{duration_sec}}） |
| `temperature` | `number` | 否 | 采样温度 0–2 |
| `maxTokens` | `number` | 否 | 最大输出 token |
| `timeoutSec` | `number` | 否 | 单次请求超时（秒），上限 600 |
| `budgetSec` | `number` | 否 | 整次测试总预算（秒），上限 600 |
| `extraParams` | `Record<string, unknown>` | 否 | 额外供应商参数（如 top_p）；不能包含 model/messages/stream/temperature/max_tokens |

**响应** `ApiResponse<MixcutClassifyTestOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `ok` | `boolean` | 是 | 模型回复是否解析成功；false 时看 error 与 rawResponse |
| `model` | `string` | 否 | 实际使用的平台模型 id |
| `result` | `MixcutClassifyParsedOut \| null` | 否 | 解析后的建议；ok=false 时为 null |
| `rawResponse` | `string` | 否 | 模型原始回复 |
| `finishReason` | `string` | 否 | 上游 finish_reason |
| `usage` | `MixcutClassifyUsageOut` | 否 | token 用量 |
| `elapsedMs` | `number` | 否 | 模型调用耗时（毫秒） |
| `error` | `string` | 否 | 解析失败原因；ok=true 时为空 |

#### `POST /api/v1/mixcut/cuts/{cut_id}/retry`

**重试失败的片子**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `cut_id` | path | `string` | 是 |  |

**响应** `ApiResponse<MixcutOrderOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `title` | `string` | 是 |  |
| `ownerId` | `string` | 是 |  |
| `ownerName` | `string \| null` | 否 |  |
| `reviewerId` | `string` | 是 |  |
| `frameworkId` | `string` | 是 |  |
| `productId` | `string` | 是 |  |
| `status` | `string` | 是 |  |
| `cutCount` | `number` | 是 |  |
| `stateVersion` | `number` | 否 |  |
| `error` | `string` | 否 |  |
| `config` | `MixcutOrderConfig` | 是 |  |
| `segmentCounts` | `MixcutSegmentCountOut[]` | 否 |  |
| `cuts` | `MixcutCutOut[]` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `submittedAt` | `string \| null` | 否 |  |
| `finishedAt` | `string \| null` | 否 |  |

#### `POST /api/v1/mixcut/cuts/{cut_id}/review`

**审核一条成片**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `cut_id` | path | `string` | 是 |  |

**请求体** `MixcutReviewIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `decision` | `"approve" \| "reject"` | 是 |  |
| `reason` | `string` | 否 |  |
| `onReject` | `"remake" \| "discard" \| null` | 否 |  |

**响应** `ApiResponse<MixcutOrderOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `title` | `string` | 是 |  |
| `ownerId` | `string` | 是 |  |
| `ownerName` | `string \| null` | 否 |  |
| `reviewerId` | `string` | 是 |  |
| `frameworkId` | `string` | 是 |  |
| `productId` | `string` | 是 |  |
| `status` | `string` | 是 |  |
| `cutCount` | `number` | 是 |  |
| `stateVersion` | `number` | 否 |  |
| `error` | `string` | 否 |  |
| `config` | `MixcutOrderConfig` | 是 |  |
| `segmentCounts` | `MixcutSegmentCountOut[]` | 否 |  |
| `cuts` | `MixcutCutOut[]` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `submittedAt` | `string \| null` | 否 |  |
| `finishedAt` | `string \| null` | 否 |  |

#### `GET /api/v1/mixcut/cuts/{cut_id}/subtitle`

**审片字幕文本（自动字幕识别结果）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `cut_id` | path | `string` | 是 |  |

**响应** `ApiResponse<MixcutCutSubtitleOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `cutId` | `string` | 是 |  |
| `orderId` | `string` | 是 |  |
| `mode` | `"auto" \| "manual" \| "none"` | 是 |  |
| `editable` | `boolean` | 是 |  |
| `version` | `number` | 是 |  |
| `editedBy` | `string` | 否 |  |
| `editedAt` | `string \| null` | 否 |  |
| `cues` | `MixcutCutSubtitleCueOut[]` | 否 |  |

#### `PATCH /api/v1/mixcut/cuts/{cut_id}/subtitle`

**保存审片字幕文本（只改文字，不改时间点）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `cut_id` | path | `string` | 是 |  |

**请求体** `MixcutCutSubtitleUpdateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `expectedVersion` | `number` | 是 |  |
| `texts` | `string[]` | 是 |  |

**响应** `ApiResponse<MixcutCutSubtitleOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `cutId` | `string` | 是 |  |
| `orderId` | `string` | 是 |  |
| `mode` | `"auto" \| "manual" \| "none"` | 是 |  |
| `editable` | `boolean` | 是 |  |
| `version` | `number` | 是 |  |
| `editedBy` | `string` | 否 |  |
| `editedAt` | `string \| null` | 否 |  |
| `cues` | `MixcutCutSubtitleCueOut[]` | 否 |  |

#### `GET /api/v1/mixcut/cuts/{cut_id}/thumbnail`

**一条成片的缩略图**

审片页左侧成片列表等处的封面；权限与成片视频同一读边界。

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `cut_id` | path | `string` | 是 |  |

**响应** `ApiResponse<unknown>`（前端取 `res.data`）

#### `GET /api/v1/mixcut/cuts/{cut_id}/video`

**播放一条成片**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `cut_id` | path | `string` | 是 |  |

**响应** `ApiResponse<unknown>`（前端取 `res.data`）

#### `GET /api/v1/mixcut/folders`

**文件夹列表（只读，前端自己拼树）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `productId` | query | `string | null` | 否 |  |

**响应** `ApiResponse<MixcutFolderOut[]>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `[].id` | `string` | 是 |  |
| `[].productId` | `string` | 是 |  |
| `[].parentId` | `string` | 否 |  |
| `[].name` | `string` | 是 |  |
| `[].sortOrder` | `number` | 是 |  |
| `[].assetCount` | `number` | 否 |  |

#### `POST /api/v1/mixcut/folders`

**新建文件夹（受深度上限约束）**

**请求体** `MixcutFolderIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `productId` | `string` | 是 |  |
| `parentId` | `string` | 否 |  |
| `name` | `string` | 是 |  |
| `sortOrder` | `number` | 否 |  |

**响应** `ApiResponse<MixcutFolderOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `productId` | `string` | 是 |  |
| `parentId` | `string` | 否 |  |
| `name` | `string` | 是 |  |
| `sortOrder` | `number` | 是 |  |
| `assetCount` | `number` | 否 |  |

#### `PATCH /api/v1/mixcut/folders/{folder_id}`

**改名 / 排序 / 移动文件夹**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `folder_id` | path | `string` | 是 |  |

**请求体** `MixcutFolderPatchIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string \| null` | 否 |  |
| `parentId` | `string \| null` | 否 |  |
| `sortOrder` | `number \| null` | 否 |  |

**响应** `ApiResponse<MixcutFolderOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `productId` | `string` | 是 |  |
| `parentId` | `string` | 否 |  |
| `name` | `string` | 是 |  |
| `sortOrder` | `number` | 是 |  |
| `assetCount` | `number` | 否 |  |

#### `DELETE /api/v1/mixcut/folders/{folder_id}`

**删除空文件夹**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `folder_id` | path | `string` | 是 |  |

**响应** `ApiResponse<MixcutRemovedOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `removed` | `boolean` | 是 |  |

#### `POST /api/v1/mixcut/folders/{folder_id}/copy`

**复制文件夹（目录结构 + 其中的引用）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `folder_id` | path | `string` | 是 |  |

**请求体** `MixcutFolderCopyIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `productId` | `string` | 否 |  |
| `parentId` | `string` | 否 |  |
| `name` | `string \| null` | 否 |  |

**响应** `ApiResponse<MixcutFolderCopyOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `folder` | `MixcutFolderOut` | 是 |  |
| `copiedFolders` | `number` | 是 |  |
| `copiedAssets` | `number` | 是 |  |
| `skipped` | `number` | 是 |  |

#### `GET /api/v1/mixcut/frameworks`

**我的框架**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `mine` | query | `boolean` | 否 |  |

**响应** `ApiResponse<MixcutFrameworkOut[]>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `[].id` | `string` | 是 |  |
| `[].name` | `string` | 是 |  |
| `[].ownerId` | `string` | 是 |  |
| `[].config` | `MixcutFrameworkConfig` | 是 |  |
| `[].createdAt` | `string` | 是 |  |
| `[].updatedAt` | `string` | 是 |  |
| `[].lastUsedAt` | `string \| null` | 否 |  |

#### `POST /api/v1/mixcut/frameworks`

**新建框架**

**请求体** `MixcutFrameworkIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 是 |  |
| `config` | `MixcutFrameworkConfig` | 是 |  |

**响应** `ApiResponse<MixcutFrameworkOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `ownerId` | `string` | 是 |  |
| `config` | `MixcutFrameworkConfig` | 是 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |
| `lastUsedAt` | `string \| null` | 否 |  |

#### `GET /api/v1/mixcut/frameworks/{framework_id}`

**框架详情**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `framework_id` | path | `string` | 是 |  |

**响应** `ApiResponse<MixcutFrameworkOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `ownerId` | `string` | 是 |  |
| `config` | `MixcutFrameworkConfig` | 是 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |
| `lastUsedAt` | `string \| null` | 否 |  |

#### `PATCH /api/v1/mixcut/frameworks/{framework_id}`

**编辑框架**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `framework_id` | path | `string` | 是 |  |

**请求体** `MixcutFrameworkPatchIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string \| null` | 否 |  |
| `config` | `MixcutFrameworkConfig \| null` | 否 |  |

**响应** `ApiResponse<MixcutFrameworkOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `ownerId` | `string` | 是 |  |
| `config` | `MixcutFrameworkConfig` | 是 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |
| `lastUsedAt` | `string \| null` | 否 |  |

#### `DELETE /api/v1/mixcut/frameworks/{framework_id}`

**删除框架**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `framework_id` | path | `string` | 是 |  |

**响应** `ApiResponse<MixcutRemovedOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `removed` | `boolean` | 是 |  |

#### `GET /api/v1/mixcut/library/cuts`

**混剪成片库：已通过并入库的成片**

只列能播放的成片：可见性与 `/cuts/{id}/video` 同一口径。

支持按工单产品、生成时间范围、工单名筛选；按生成时间 / 时长 / 大小排序。

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `keyword` | query | `string` | 否 |  |
| `productId` | query | `string | null` | 否 |  |
| `dateFrom` | query | `string | null` | 否 | 起始时间（含），ISO 8601；本地自然日零点转 UTC |
| `dateTo` | query | `string | null` | 否 | 结束时间（不含），ISO 8601；结束日次日零点转 UTC |
| `sort` | query | `"generatedAt_desc" | "generatedAt_asc" | "duration_desc" | "duration_asc" | "size_desc"` | 否 |  |
| `page` | query | `number` | 否 | 页码，从 1 开始 |
| `pageSize` | query | `number` | 否 | 每页条数 |

**响应** `ApiResponse<MixcutLibraryPageOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `MixcutLibraryCutOut[]` | 否 |  |
| `total` | `number` | 否 |  |
| `page` | `number` | 否 |  |
| `pageSize` | `number` | 否 |  |
| `products` | `MixcutLibraryProductOut[]` | 否 |  |

#### `GET /api/v1/mixcut/limits`

**混剪范围限制（只读）**

**响应** `ApiResponse<MixcutLimitsOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `cutMaxDurationSec` | `number` | 是 |  |

#### `POST /api/v1/mixcut/orders`

**创建混剪工单**

**请求体** `MixcutOrderIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `title` | `string \| null` | 否 |  |
| `productId` | `string` | 是 |  |
| `frameworkId` | `string \| null` | 否 |  |
| `config` | `MixcutOrderConfig \| null` | 否 |  |
| `cutCount` | `number` | 否 |  |
| `previewSeed` | `string \| null` | 否 |  |
| `reviewerId` | `string \| null` | 否 |  |
| `submit` | `boolean` | 否 |  |
| `reuseOrderId` | `string \| null` | 否 |  |

**响应** `ApiResponse<MixcutOrderOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `title` | `string` | 是 |  |
| `ownerId` | `string` | 是 |  |
| `ownerName` | `string \| null` | 否 |  |
| `reviewerId` | `string` | 是 |  |
| `frameworkId` | `string` | 是 |  |
| `productId` | `string` | 是 |  |
| `status` | `string` | 是 |  |
| `cutCount` | `number` | 是 |  |
| `stateVersion` | `number` | 否 |  |
| `error` | `string` | 否 |  |
| `config` | `MixcutOrderConfig` | 是 |  |
| `segmentCounts` | `MixcutSegmentCountOut[]` | 否 |  |
| `cuts` | `MixcutCutOut[]` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `submittedAt` | `string \| null` | 否 |  |
| `finishedAt` | `string \| null` | 否 |  |

#### `GET /api/v1/mixcut/orders`

**我的混剪工单**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `status` | query | `string | null` | 否 |  |
| `mine` | query | `boolean` | 否 |  |
| `page` | query | `number` | 否 | 页码，从 1 开始 |
| `pageSize` | query | `number` | 否 | 每页条数 |

**响应** `ApiResponse<Page<MixcutOrderOut>>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `MixcutOrderOut[]` | 是 | 当前页数据 |
| `total` | `number` | 是 | 总条数（用于分页器） |
| `page` | `number` | 是 | 当前页码，从 1 开始 |
| `pageSize` | `number` | 是 | 每页条数 |

#### `POST /api/v1/mixcut/orders/estimate`

**预估能出几条**

**请求体** `MixcutEstimateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `productId` | `string` | 是 |  |
| `frameworkId` | `string \| null` | 否 |  |
| `config` | `MixcutOrderConfig \| null` | 否 |  |
| `cutCount` | `number` | 否 |  |
| `previewSeed` | `string \| null` | 否 |  |

**响应** `ApiResponse<MixcutEstimateOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `maxCuts` | `number` | 是 |  |
| `previewSeed` | `string` | 是 |  |
| `segments` | `MixcutSegmentEstimateOut[]` | 否 |  |
| `shortages` | `MixcutShortageOut[]` | 否 |  |
| `minDurationSec` | `number \| null` | 否 |  |
| `maxDurationSec` | `number \| null` | 否 |  |
| `cutMaxDurationSec` | `number \| null` | 否 |  |
| `voiceover` | `MixcutVoiceoverStatusOut \| null` | 否 |  |
| `globalCutMaxDurationSec` | `number \| null` | 否 |  |

#### `POST /api/v1/mixcut/orders/pool-preview`

**某段的候选池明细（补充/取消用）**

**请求体** `MixcutPoolPreviewIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `productId` | `string` | 是 |  |
| `segment` | `MixcutOrderSegment` | 是 |  |
| `limit` | `number` | 否 |  |

**响应** `ApiResponse<MixcutPoolPreviewOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `segmentKey` | `string` | 是 |  |
| `categoryId` | `string` | 是 |  |
| `candidateCount` | `number` | 是 |  |
| `eligibleCount` | `number` | 是 |  |
| `scopeCount` | `number` | 否 |  |
| `scopeTruncated` | `boolean` | 否 |  |
| `scopeAssets` | `MixcutPoolAssetOut[]` | 否 |  |
| `outsideCount` | `number` | 否 |  |
| `outsideTruncated` | `boolean` | 否 |  |
| `outsideAssets` | `MixcutPoolAssetOut[]` | 否 |  |
| `maxManual` | `number \| null` | 否 |  |

#### `GET /api/v1/mixcut/orders/summary`

**任务中心：工单轻量摘要**

列表只给状态与计数，不带 cuts/config；旧 `/orders` 保留。

`phase` 与 `status` 互斥（同时传 400）；`phaseCounts` 只跟随权限与 `mine`，
忽略当前 `phase` 过滤，供 tab/侧栏显示。

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `status` | query | `string | null` | 否 |  |
| `phase` | query | `"draft" | "queued" | "rendering" | "pending_review" | "rejected" | "cancelled" | "completed" | "failed" | null` | 否 |  |
| `mine` | query | `boolean` | 否 |  |
| `sort` | query | `"createdAt_desc" | "createdAt_asc"` | 否 |  |
| `page` | query | `number` | 否 | 页码，从 1 开始 |
| `pageSize` | query | `number` | 否 | 每页条数 |

**响应** `ApiResponse<MixcutTaskCenterPageOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `MixcutOrderSummaryOut[]` | 否 |  |
| `total` | `number` | 否 |  |
| `page` | `number` | 否 |  |
| `pageSize` | `number` | 否 |  |
| `phaseCounts` | `Record<string, number>` | 否 |  |

#### `POST /api/v1/mixcut/orders/voiceover-prepare`

**准备语音转写候选池（口播去重/自动字幕共用；只入队，不等待）**

**请求体** `MixcutVoiceoverPrepareIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `productId` | `string` | 是 |  |
| `frameworkId` | `string \| null` | 否 |  |
| `config` | `MixcutOrderConfig \| null` | 否 |  |
| `retryFailed` | `boolean` | 否 |  |

**响应** `ApiResponse<MixcutVoiceoverStatusOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `enabled` | `boolean` | 是 |  |
| `model` | `string` | 是 |  |
| `modelVersion` | `string` | 是 |  |
| `language` | `string` | 是 |  |
| `total` | `number` | 否 |  |
| `succeeded` | `number` | 否 |  |
| `pending` | `number` | 否 |  |
| `running` | `number` | 否 |  |
| `failed` | `number` | 否 |  |
| `noAudio` | `number` | 否 |  |
| `ready` | `boolean` | 否 |  |
| `enqueued` | `number` | 否 |  |
| `failedAssetIds` | `string[]` | 否 |  |
| `failedTruncated` | `boolean` | 否 |  |

#### `GET /api/v1/mixcut/orders/{order_id}`

**混剪工单详情**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `order_id` | path | `string` | 是 |  |

**响应** `ApiResponse<MixcutOrderOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `title` | `string` | 是 |  |
| `ownerId` | `string` | 是 |  |
| `ownerName` | `string \| null` | 否 |  |
| `reviewerId` | `string` | 是 |  |
| `frameworkId` | `string` | 是 |  |
| `productId` | `string` | 是 |  |
| `status` | `string` | 是 |  |
| `cutCount` | `number` | 是 |  |
| `stateVersion` | `number` | 否 |  |
| `error` | `string` | 否 |  |
| `config` | `MixcutOrderConfig` | 是 |  |
| `segmentCounts` | `MixcutSegmentCountOut[]` | 否 |  |
| `cuts` | `MixcutCutOut[]` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `submittedAt` | `string \| null` | 否 |  |
| `finishedAt` | `string \| null` | 否 |  |

#### `PATCH /api/v1/mixcut/orders/{order_id}`

**编辑草稿**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `order_id` | path | `string` | 是 |  |

**请求体** `MixcutOrderPatchIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `title` | `string \| null` | 否 |  |
| `config` | `MixcutOrderConfig \| null` | 否 |  |
| `cutCount` | `number \| null` | 否 |  |
| `reviewerId` | `string \| null` | 否 |  |

**响应** `ApiResponse<MixcutOrderOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `title` | `string` | 是 |  |
| `ownerId` | `string` | 是 |  |
| `ownerName` | `string \| null` | 否 |  |
| `reviewerId` | `string` | 是 |  |
| `frameworkId` | `string` | 是 |  |
| `productId` | `string` | 是 |  |
| `status` | `string` | 是 |  |
| `cutCount` | `number` | 是 |  |
| `stateVersion` | `number` | 否 |  |
| `error` | `string` | 否 |  |
| `config` | `MixcutOrderConfig` | 是 |  |
| `segmentCounts` | `MixcutSegmentCountOut[]` | 否 |  |
| `cuts` | `MixcutCutOut[]` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `submittedAt` | `string \| null` | 否 |  |
| `finishedAt` | `string \| null` | 否 |  |

#### `POST /api/v1/mixcut/orders/{order_id}/cancel`

**取消工单**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `order_id` | path | `string` | 是 |  |

**响应** `ApiResponse<MixcutOrderOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `title` | `string` | 是 |  |
| `ownerId` | `string` | 是 |  |
| `ownerName` | `string \| null` | 否 |  |
| `reviewerId` | `string` | 是 |  |
| `frameworkId` | `string` | 是 |  |
| `productId` | `string` | 是 |  |
| `status` | `string` | 是 |  |
| `cutCount` | `number` | 是 |  |
| `stateVersion` | `number` | 否 |  |
| `error` | `string` | 否 |  |
| `config` | `MixcutOrderConfig` | 是 |  |
| `segmentCounts` | `MixcutSegmentCountOut[]` | 否 |  |
| `cuts` | `MixcutCutOut[]` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `submittedAt` | `string \| null` | 否 |  |
| `finishedAt` | `string \| null` | 否 |  |

#### `GET /api/v1/mixcut/orders/{order_id}/reuse`

**同款再下单预填**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `order_id` | path | `string` | 是 |  |

**响应** `ApiResponse<MixcutOrderReuseOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `title` | `string` | 是 |  |
| `reviewerId` | `string` | 是 |  |
| `productId` | `string` | 是 |  |
| `config` | `MixcutOrderConfig` | 是 |  |
| `cutCount` | `number` | 是 |  |

#### `GET /api/v1/mixcut/orders/{order_id}/review`

**审片数据**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `order_id` | path | `string` | 是 |  |

**响应** `ApiResponse<MixcutOrderReviewOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `order` | `MixcutOrderOut` | 是 |  |
| `reviews` | `MixcutReviewOut[]` | 否 |  |
| `approvedCount` | `number` | 否 |  |
| `rejectedCount` | `number` | 否 |  |
| `pendingCount` | `number` | 否 |  |

#### `POST /api/v1/mixcut/orders/{order_id}/review/approve-all`

**批量通过**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `order_id` | path | `string` | 是 |  |

**响应** `ApiResponse<MixcutReviewBatchOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `results` | `MixcutReviewResultOut[]` | 否 |  |

#### `POST /api/v1/mixcut/orders/{order_id}/submit`

**提交工单开始渲染**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `order_id` | path | `string` | 是 |  |

**响应** `ApiResponse<MixcutOrderOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `title` | `string` | 是 |  |
| `ownerId` | `string` | 是 |  |
| `ownerName` | `string \| null` | 否 |  |
| `reviewerId` | `string` | 是 |  |
| `frameworkId` | `string` | 是 |  |
| `productId` | `string` | 是 |  |
| `status` | `string` | 是 |  |
| `cutCount` | `number` | 是 |  |
| `stateVersion` | `number` | 否 |  |
| `error` | `string` | 否 |  |
| `config` | `MixcutOrderConfig` | 是 |  |
| `segmentCounts` | `MixcutSegmentCountOut[]` | 否 |  |
| `cuts` | `MixcutCutOut[]` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `submittedAt` | `string \| null` | 否 |  |
| `finishedAt` | `string \| null` | 否 |  |

#### `GET /api/v1/mixcut/products`

**产品列表（只读，可选是否包含归档）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `includeArchived` | query | `boolean` | 否 |  |

**响应** `ApiResponse<MixcutProductOut[]>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `[].id` | `string` | 是 |  |
| `[].name` | `string` | 是 |  |
| `[].sortOrder` | `number` | 是 |  |
| `[].archived` | `boolean` | 否 |  |
| `[].assetCount` | `number` | 否 |  |
| `[].folderCount` | `number` | 否 |  |
| `[].videoCount` | `number` | 否 |  |
| `[].imageCount` | `number` | 否 |  |
| `[].totalDurationSec` | `number` | 否 |  |
| `[].createdAt` | `string \| null` | 否 |  |
| `[].updatedAt` | `string \| null` | 否 |  |
| `[].previewAssets` | `MixcutProductPreviewOut[]` | 否 |  |

#### `POST /api/v1/mixcut/products`

**新建产品（需 taxonomy 管理权限）**

**请求体** `MixcutProductIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 是 |  |
| `sortOrder` | `number` | 否 |  |

**响应** `ApiResponse<MixcutProductOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `sortOrder` | `number` | 是 |  |
| `archived` | `boolean` | 否 |  |
| `assetCount` | `number` | 否 |  |
| `folderCount` | `number` | 否 |  |
| `videoCount` | `number` | 否 |  |
| `imageCount` | `number` | 否 |  |
| `totalDurationSec` | `number` | 否 |  |
| `createdAt` | `string \| null` | 否 |  |
| `updatedAt` | `string \| null` | 否 |  |
| `previewAssets` | `MixcutProductPreviewOut[]` | 否 |  |

#### `PATCH /api/v1/mixcut/products/{product_id}`

**改名 / 排序 / 归档产品**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `product_id` | path | `string` | 是 |  |

**请求体** `MixcutProductPatchIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string \| null` | 否 |  |
| `sortOrder` | `number \| null` | 否 |  |
| `archived` | `boolean \| null` | 否 |  |

**响应** `ApiResponse<MixcutProductOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `sortOrder` | `number` | 是 |  |
| `archived` | `boolean` | 否 |  |
| `assetCount` | `number` | 否 |  |
| `folderCount` | `number` | 否 |  |
| `videoCount` | `number` | 否 |  |
| `imageCount` | `number` | 否 |  |
| `totalDurationSec` | `number` | 否 |  |
| `createdAt` | `string \| null` | 否 |  |
| `updatedAt` | `string \| null` | 否 |  |
| `previewAssets` | `MixcutProductPreviewOut[]` | 否 |  |

#### `DELETE /api/v1/mixcut/products/{product_id}`

**删除未使用的产品**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `product_id` | path | `string` | 是 |  |

**响应** `ApiResponse<MixcutRemovedOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `removed` | `boolean` | 是 |  |

#### `GET /api/v1/mixcut/referenced-library-ids`

**某目标位置已引用的素材库原片 id（选择器排除已添加项）**

按**精确** product+folder 返回该位置已经引用过的原片 id。

- 权限与 `POST /mixcut/assets` 相同：能加入的人才需要知道「哪些已经在里面」；
- 空串分别表示「未归属产品 / 未归档」，与引用的存法一致；
- 去重、按 id 升序、不分页：调用方只需要一个可比较的集合；
- 只读，不校验位置是否存在（不存在的目录就是空集）。

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `productId` | query | `string` | 否 |  |
| `folderId` | query | `string` | 否 |  |

**响应** `ApiResponse<MixcutReferencedIdsOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `libraryAssetIds` | `string[]` | 是 |  |
| `total` | `number` | 是 |  |

#### `GET /api/v1/mixcut/renders/{render_id}/error`

**渲染失败的受控错误详情**

code/message/stage/exitCode/stderrTail/createdAt（stderr 已脱敏且 ≤4KB）。

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `render_id` | path | `string` | 是 |  |

**响应** `ApiResponse<MixcutRenderErrorOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `renderId` | `string` | 是 |  |
| `cutId` | `string` | 是 |  |
| `orderId` | `string` | 是 |  |
| `attempt` | `number` | 是 |  |
| `code` | `string` | 否 |  |
| `message` | `string` | 否 |  |
| `stage` | `string` | 否 |  |
| `exitCode` | `number \| null` | 否 |  |
| `stderrTail` | `string \| null` | 否 |  |
| `createdAt` | `string \| null` | 否 |  |

#### `GET /api/v1/mixcut/renders/{render_id}/video`

**播放临时成片**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `render_id` | path | `string` | 是 |  |

**响应** `ApiResponse<unknown>`（前端取 `res.data`）

#### `GET /api/v1/mixcut/review/orders`

**待审工单**

**响应** `ApiResponse<MixcutOrderOut[]>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `[].id` | `string` | 是 |  |
| `[].title` | `string` | 是 |  |
| `[].ownerId` | `string` | 是 |  |
| `[].ownerName` | `string \| null` | 否 |  |
| `[].reviewerId` | `string` | 是 |  |
| `[].frameworkId` | `string` | 是 |  |
| `[].productId` | `string` | 是 |  |
| `[].status` | `string` | 是 |  |
| `[].cutCount` | `number` | 是 |  |
| `[].stateVersion` | `number` | 否 |  |
| `[].error` | `string` | 否 |  |
| `[].config` | `MixcutOrderConfig` | 是 |  |
| `[].segmentCounts` | `MixcutSegmentCountOut[]` | 否 |  |
| `[].cuts` | `MixcutCutOut[]` | 否 |  |
| `[].createdAt` | `string` | 是 |  |
| `[].submittedAt` | `string \| null` | 否 |  |
| `[].finishedAt` | `string \| null` | 否 |  |

#### `GET /api/v1/mixcut/review/orders/summary`

**审片：队列轻量摘要**

受派且处于 queued/rendering/pending_review 的工单摘要。

比旧 `/review/orders`（只给 pending_review 的完整工单）多覆盖「渲染中」：
重做后能自动看到重新排队/渲染的进度，且不装载 cuts/renders 全量。

**响应** `ApiResponse<MixcutOrderSummaryOut[]>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `[].id` | `string` | 是 |  |
| `[].title` | `string` | 是 |  |
| `[].ownerId` | `string` | 是 |  |
| `[].ownerName` | `string \| null` | 否 |  |
| `[].reviewerId` | `string` | 是 |  |
| `[].reviewerName` | `string \| null` | 否 |  |
| `[].status` | `string` | 是 |  |
| `[].phase` | `"draft" \| "queued" \| "rendering" \| "pending_review" \| "rejected" \| "cancelled" \| "completed" \| "failed"` | 是 |  |
| `[].cutCount` | `number` | 是 |  |
| `[].approvedCount` | `number` | 否 |  |
| `[].rejectedCount` | `number` | 否 |  |
| `[].pendingCount` | `number` | 否 |  |
| `[].queuedCount` | `number` | 否 |  |
| `[].renderingCount` | `number` | 否 |  |
| `[].failedCount` | `number` | 否 |  |
| `[].firstApprovedLibraryAssetId` | `string \| null` | 否 |  |
| `[].coverUrls` | `string[]` | 否 |  |
| `[].error` | `string` | 否 |  |
| `[].latestErrorCode` | `string \| null` | 否 |  |
| `[].createdAt` | `string` | 是 |  |
| `[].submittedAt` | `string \| null` | 否 |  |
| `[].finishedAt` | `string \| null` | 否 |  |

#### `GET /api/v1/mixcut/reviewers`

**可选审片人**

**响应** `ApiResponse<MixcutReviewerOut[]>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `[].id` | `string` | 是 |  |
| `[].name` | `string` | 是 |  |

#### `POST /api/v1/mixcut/tags`

**新增标签**

**请求体** `MixcutTagCreateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 是 |  |
| `sortOrder` | `number` | 否 |  |
| `categoryId` | `string` | 是 |  |

**响应** `ApiResponse<MixcutTagOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `categoryId` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `sortOrder` | `number` | 是 |  |
| `assetCount` | `number` | 是 |  |
| `frameworkCount` | `number` | 否 |  |

#### `PATCH /api/v1/mixcut/tags/{tag_id}`

**改标签**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `tag_id` | path | `string` | 是 |  |

**请求体** `MixcutTaxonomyPatchIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string \| null` | 否 |  |
| `sortOrder` | `number \| null` | 否 |  |

**响应** `ApiResponse<MixcutTagOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `categoryId` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `sortOrder` | `number` | 是 |  |
| `assetCount` | `number` | 是 |  |
| `frameworkCount` | `number` | 否 |  |

#### `DELETE /api/v1/mixcut/tags/{tag_id}`

**删除标签**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `tag_id` | path | `string` | 是 |  |

**响应** `ApiResponse<MixcutRemovedOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `removed` | `boolean` | 是 |  |

#### `GET /api/v1/mixcut/taxonomy`

**类别与标签（计数跟随当前范围）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `productId` | query | `string | null` | 否 |  |
| `folderId` | query | `string | null` | 否 |  |
| `unassignedProduct` | query | `boolean` | 否 |  |
| `unfiled` | query | `boolean` | 否 |  |
| `invalid` | query | `boolean | null` | 否 |  |

**响应** `ApiResponse<MixcutTaxonomyOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `categories` | `MixcutCategoryOut[]` | 否 |  |
| `tags` | `MixcutTagOut[]` | 否 |  |
| `unclassified` | `number` | 否 |  |

#### `GET /api/v1/mixcut/voiceover-terms`

**口播词表（只读，展示用）**

ASR 校对中反复出现的错误形式 → 正确形式（ADR-0010 决策 5）。

- 只读、静态：无 DB、无编辑/CRUD/版本化，重复调用返回同一份内容；
- 权限：`mixcut:framework:read` / `mixcut:order:create` /
  `model_driver:config:read` **任一**；不新增权限点，`page:ops` 不作接口码；
- 歧义项备注「待确认」，不写成已定论；该表不参与判重，也不写入 ASR prompt；
- 沿用模块 `mixcut.api` 限流（120/min）。

**响应** `ApiResponse<MixcutVoiceoverTermOut[]>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `[].wrong` | `string` | 是 |  |
| `[].correct` | `string` | 是 |  |
| `[].note` | `string` | 否 |  |

### 4.8 创意拆解（207 个）

| 方法 | 路径 | 说明 | 鉴权 |
|---|---|---|---|
| `GET` | `/api/v1/teardown/adapters` | 适配器列表与就绪状态（Phase 6.2） | 🔒 |
| `POST` | `/api/v1/teardown/adapters/samples` | 安装自带示例适配器（structure / vision，默认不启用） | 🔒 |
| `PUT` | `/api/v1/teardown/adapters/{name}/enabled` | 启用 / 停用适配器（仅管理员） | 🔒 |
| `POST` | `/api/v1/teardown/adapters/{name}/run` | 运行适配器（校验摘要 / 超时 / 输出结构） | 🔒 |
| `GET` | `/api/v1/teardown/batches` | 拆解批次列表（含进度汇总，支持名称/编号搜索） | 🔒 |
| `GET` | `/api/v1/teardown/batches/{batch_id}` | 拆解批次详情（概要 + 逐条进度，支持筛选/搜索） | 🔒 |
| `POST` | `/api/v1/teardown/batches/{batch_id}/claim` | 领取一条待取址条目（租约 95 秒） | 🔒 |
| `GET` | `/api/v1/teardown/batches/{batch_id}/export.jsonl` | 导出批次 JSONL 台账 | 🔒 |
| `POST` | `/api/v1/teardown/batches/{batch_id}/items/{video_id}/fail` | 回报条目失败（每轮最多 3 次，失败退避） | 🔒 |
| `POST` | `/api/v1/teardown/batches/{batch_id}/items/{video_id}/transfer` | 条目转插件中转（租约延长 600 秒） | 🔒 |
| `POST` | `/api/v1/teardown/batches/{batch_id}/pause` | 暂停批次（停止领取新条目） | 🔒 |
| `GET` | `/api/v1/teardown/batches/{batch_id}/report.xlsx` | 导出批次四表 Excel（xlsx） | 🔒 |
| `POST` | `/api/v1/teardown/batches/{batch_id}/rerun` | 换规则重拆（新建批次，引用统计区间 / 原表 / 原片 / 归类） | 🔒 |
| `POST` | `/api/v1/teardown/batches/{batch_id}/retry` | 重试失败项（清零失败次数并重新处理） | 🔒 |
| `POST` | `/api/v1/teardown/batches/{batch_id}/start` | 开始 / 继续批次 | 🔒 |
| `GET` | `/api/v1/teardown/capture/batches` | 扩展：批次列表 | 🔒 |
| `POST` | `/api/v1/teardown/capture/batches/import-excel` | 扩展：导入柚柚兔报表 Excel（原始 xlsx 字节流） | 🔒 |
| `GET` | `/api/v1/teardown/capture/batches/{batch_id}` | 扩展：批次详情（含条目与事件） | 🔒 |
| `POST` | `/api/v1/teardown/capture/batches/{batch_id}/claim` | 扩展：领取一条待取址条目 | 🔒 |
| `POST` | `/api/v1/teardown/capture/batches/{batch_id}/items/{video_id}/fail` | 扩展：回报条目失败 | 🔒 |
| `POST` | `/api/v1/teardown/capture/batches/{batch_id}/items/{video_id}/transfer` | 扩展：条目转插件中转 | 🔒 |
| `POST` | `/api/v1/teardown/capture/batches/{batch_id}/pause` | 扩展：暂停批次 | 🔒 |
| `POST` | `/api/v1/teardown/capture/batches/{batch_id}/rerun` | 扩展：换规则重拆 | 🔒 |
| `POST` | `/api/v1/teardown/capture/batches/{batch_id}/retry` | 扩展：重试失败项 | 🔒 |
| `POST` | `/api/v1/teardown/capture/batches/{batch_id}/start` | 扩展：开始 / 继续批次 | 🔒 |
| `GET` | `/api/v1/teardown/capture/devices` | 已配对的采集设备列表 | 🔒 |
| `POST` | `/api/v1/teardown/capture/devices/requests` | 发起采集设备配对申请（扩展未登录可调） | 公开 |
| `GET` | `/api/v1/teardown/capture/devices/requests/{request_id}` | 查看采集设备配对申请 | 🔒 |
| `POST` | `/api/v1/teardown/capture/devices/requests/{request_id}/approve` | 批准采集设备配对申请 | 🔒 |
| `POST` | `/api/v1/teardown/capture/devices/requests/{request_id}/reject` | 拒绝采集设备配对申请 | 🔒 |
| `DELETE` | `/api/v1/teardown/capture/devices/{device_id}` | 撤销采集设备（立即失效） | 🔒 |
| `POST` | `/api/v1/teardown/capture/items` | 登记一条浏览器采集的视频元数据（已授权设备） | 🔒 |
| `POST` | `/api/v1/teardown/capture/items/{item_id}/source` | 上传浏览器采集到的视频文件（已授权设备） | 🔒 |
| `GET` | `/api/v1/teardown/capture/me` | 采集设备自检/配对状态轮询 | 🔒 |
| `GET` | `/api/v1/teardown/capture/options` | 采集时可选的归一化产品与竞品 | 🔒 |
| `GET` | `/api/v1/teardown/capture/templates` | 采集扩展可用的拆解模板列表 | 🔒 |
| `GET` | `/api/v1/teardown/card-submissions` | 送审单 Q 列表 | 🔒 |
| `POST` | `/api/v1/teardown/card-submissions` | 提交送审单 Q（正式预检高/中风险清零才可提交） | 🔒 |
| `GET` | `/api/v1/teardown/card-submissions/{submission_id}` | 送审单 Q 详情 | 🔒 |
| `POST` | `/api/v1/teardown/card-submissions/{submission_id}/result` | 录入送审单结果（通过 / 驳回） | 🔒 |
| `GET` | `/api/v1/teardown/compare` | 拆片对比历史（可按报告对筛选） | 🔒 |
| `POST` | `/api/v1/teardown/compare` | 创建拆片对比（异步生成结论） | 🔒 |
| `GET` | `/api/v1/teardown/compare/latest` | 两条报告的最新一次对比 | 🔒 |
| `GET` | `/api/v1/teardown/compare/{comparison_id}` | 拆片对比状态与结论 | 🔒 |
| `POST` | `/api/v1/teardown/compare/{comparison_id}/refresh` | 重新生成拆片对比 | 🔒 |
| `GET` | `/api/v1/teardown/competitors` | 竞品列表（含创意/报告数） | 🔒 |
| `POST` | `/api/v1/teardown/competitors` | 新建竞品 | 🔒 |
| `PUT` | `/api/v1/teardown/competitors/{competitor_id}` | 编辑竞品 | 🔒 |
| `DELETE` | `/api/v1/teardown/competitors/{competitor_id}` | 归档/恢复竞品 | 🔒 |
| `POST` | `/api/v1/teardown/competitors/{competitor_id}/collect` | 收录创意到竞品 | 🔒 |
| `POST` | `/api/v1/teardown/compliance/checks` | 文案预检（persist=false 实时提示；persist=true 正式预检落库） | 🔒 |
| `GET` | `/api/v1/teardown/compliance/checks` | 预检记录列表（按版本 / 脚本） | 🔒 |
| `GET` | `/api/v1/teardown/compliance/checks/{check_id}` | 预检详情（含命中明细） | 🔒 |
| `GET` | `/api/v1/teardown/compliance/rules` | 卡审规则库 K 列表（搜索/筛选/分页） | 🔒 |
| `POST` | `/api/v1/teardown/compliance/rules` | 新建卡审规则（K 编号自动生成） | 🔒 |
| `POST` | `/api/v1/teardown/compliance/rules/import` | 批量导入卡审规则表（xlsx / csv 原始字节流） | 🔒 |
| `PATCH` | `/api/v1/teardown/compliance/rules/{rule_id}` | 编辑 / 上下架卡审规则 | 🔒 |
| `GET` | `/api/v1/teardown/content-scripts` | 创意脚本列表（全部 / 我的、标题搜索） | 🔒 |
| `POST` | `/api/v1/teardown/content-scripts` | 新建创意脚本（生成 v1 版本） | 🔒 |
| `GET` | `/api/v1/teardown/content-scripts/{script_id}` | 创意脚本详情（当前版本 + 版本历史） | 🔒 |
| `POST` | `/api/v1/teardown/content-scripts/{script_id}/versions` | 保存新版本（旧版本只读） | 🔒 |
| `GET` | `/api/v1/teardown/content-scripts/{script_id}/versions/{version_id}` | 创意脚本版本快照 | 🔒 |
| `GET` | `/api/v1/teardown/creative/items` | 创意库列表 | 🔒 |
| `PUT` | `/api/v1/teardown/creative/items/classification/batch` | 批量更新创意视频归类（1–200 条，乐观锁） | 🔒 |
| `GET` | `/api/v1/teardown/creative/items/{item_id}` | 创意视频详情 | 🔒 |
| `DELETE` | `/api/v1/teardown/creative/items/{item_id}` | 删除创意视频 | 🔒 |
| `PUT` | `/api/v1/teardown/creative/items/{item_id}/classification` | 更新创意视频归类 | 🔒 |
| `POST` | `/api/v1/teardown/creative/items/{item_id}/metric-link` | 手动关联创意条目与投放视频编号 | 🔒 |
| `DELETE` | `/api/v1/teardown/creative/items/{item_id}/metric-link` | 取消手动关联并重新自动匹配 | 🔒 |
| `GET` | `/api/v1/teardown/creative/items/{item_id}/metrics` | 某个创意条目的投放匹配与指标快照 | 🔒 |
| `GET` | `/api/v1/teardown/creative/items/{item_id}/shot-clips` | 下载单个镜头或连续多个镜头合并后的视频（mp4） | 🔒 |
| `POST` | `/api/v1/teardown/creative/items/{item_id}/source` | 上传视频补片（链接条目转可拆解） | 🔒 |
| `GET` | `/api/v1/teardown/creative/library` | 创意库分页列表（服务端筛选/分面/对比统计） | 🔒 |
| `POST` | `/api/v1/teardown/creative/links` | 粘贴抖音分享文本/链接：登记并自动下载原片补片（失败保持待补片可手动上传） | 🔒 |
| `POST` | `/api/v1/teardown/creative/upload` | 上传创意视频（原始字节流） | 🔒 |
| `POST` | `/api/v1/teardown/creative/youmi/import` | 有米云导入（下载所选素材到创意库） | 🔒 |
| `POST` | `/api/v1/teardown/creative/youmi/preview` | 有米云素材视频预览（缓存并返回可播放地址） | 🔒 |
| `POST` | `/api/v1/teardown/creative/youmi/search` | 有米云搜索（按曝光量取前 10 条） | 🔒 |
| `GET` | `/api/v1/teardown/creative/youmi/status` | 有米云采集状态 | 🔒 |
| `PUT` | `/api/v1/teardown/creative/youmi/status` | 设置有米云采集状态 | 🔒 |
| `POST` | `/api/v1/teardown/creative/yyt-batch` | 从柚柚兔素材明细批量发起拆解（同步投放数据快照） | 🔒 |
| `GET` | `/api/v1/teardown/deliverables` | 成片列表（可按制作单/脚本筛选 + 分页） | 🔒 |
| `POST` | `/api/v1/teardown/deliverables` | 回填成片（挂制作单，链接与上传文件至少填一个） | 🔒 |
| `POST` | `/api/v1/teardown/deliverables/upload` | 上传成片文件到现有存储（原始字节流 + X-File-Name） | 🔒 |
| `GET` | `/api/v1/teardown/deliverables/{deliverable_id}` | 成片详情（含谱系） | 🔒 |
| `PATCH` | `/api/v1/teardown/deliverables/{deliverable_id}` | 修改成片回填内容 | 🔒 |
| `GET` | `/api/v1/teardown/deliverables/{deliverable_id}/file` | 读取成片上传文件 | 🔒 |
| `POST` | `/api/v1/teardown/entry-tickets` | 创建一次性入口票据（60 秒有效） | 🔒 |
| `POST` | `/api/v1/teardown/entry-tickets/exchange` | 兑换一次性入口票据（票据放请求体，仅创建账号或其已配对设备，二次使用失败） | 🔒 |
| `GET` | `/api/v1/teardown/feedback` | 运维：拆解结果反馈队列（点踩，按处理状态筛选） | 🔒 |
| `PUT` | `/api/v1/teardown/feedback/{feedback_id}/handle` | 运维：标记/撤销点踩反馈的处理状态（可带处理备注） | 🔒 |
| `GET` | `/api/v1/teardown/insights` | AI 洞察统计与已缓存结论 | 🔒 |
| `GET` | `/api/v1/teardown/insights/saved` | 已存成洞察的 AI 洞察 Agent 结论 | 🔒 |
| `POST` | `/api/v1/teardown/insights/summary` | 生成 AI 洞察归纳（按筛选范围与数据指纹缓存） | 🔒 |
| `GET` | `/api/v1/teardown/insights/threads` | AI 洞察 Agent 对话列表 | 🔒 |
| `POST` | `/api/v1/teardown/insights/threads` | 新建 AI 洞察 Agent 对话（可选带第一句问题） | 🔒 |
| `GET` | `/api/v1/teardown/insights/threads/{thread_id}` | AI 洞察 Agent 对话详情 | 🔒 |
| `DELETE` | `/api/v1/teardown/insights/threads/{thread_id}` | 删除 AI 洞察 Agent 对话（同时删消息与已存洞察） | 🔒 |
| `POST` | `/api/v1/teardown/insights/threads/{thread_id}/messages` | 继续追问（入队生成回答） | 🔒 |
| `POST` | `/api/v1/teardown/items/{item_id}/reports` | 发起拆解 | 🔒 |
| `GET` | `/api/v1/teardown/items/{item_id}/reports` | 某条创意视频的报告列表 | 🔒 |
| `GET` | `/api/v1/teardown/jobs` | 拆解任务进度列表（排队 / 拆解中 / 失败） | 🔒 |
| `GET` | `/api/v1/teardown/jobs/{report_id}` | 单个拆解任务进度 | 🔒 |
| `GET` | `/api/v1/teardown/lan-address` | 手机看片局域网地址 | 🔒 |
| `GET` | `/api/v1/teardown/limits` | 拆解上传 / 时长 / 柚柚兔原片上限配置 | 🔒 |
| `PUT` | `/api/v1/teardown/llm-debug/features/{feature}` | LLM 配置页：保存创意拆解某项功能的生产配置 | 🔒 |
| `GET` | `/api/v1/teardown/llm-debug/options` | LLM 配置页：创意拆解各功能的 LLM 配置与可调试样例 | 🔒 |
| `POST` | `/api/v1/teardown/llm-debug/run` | LLM 配置页：用样例运行一次创意拆解某项功能（不创建任务、不改生产配置） | 🔒 |
| `GET` | `/api/v1/teardown/performance/data` | 表现分析数据集（口径聚合、排行、素材明细） | 🔒 |
| `GET` | `/api/v1/teardown/performance/group` | 表现排行：某个分组的素材明细 | 🔒 |
| `GET` | `/api/v1/teardown/performance/item` | 表现分析：单条素材的完整复盘数据 | 🔒 |
| `GET` | `/api/v1/teardown/performance/methodology` | 表现分析口径与免责声明 | 🔒 |
| `GET` | `/api/v1/teardown/performance/metrics` | 投放素材表现快照列表 | 🔒 |
| `POST` | `/api/v1/teardown/performance/metrics/import-excel` | 导入柚柚兔报表 Excel（原始 xlsx 字节流） | 🔒 |
| `POST` | `/api/v1/teardown/performance/metrics/match` | 重新匹配创意条目与投放快照 | 🔒 |
| `GET` | `/api/v1/teardown/performance/metrics/methodology` | 投放数据口径与暂缓项说明 | 🔒 |
| `POST` | `/api/v1/teardown/performance/metrics/pull-yyt` | 从柚柚兔素材接口拉取投放表现快照 | 🔒 |
| `GET` | `/api/v1/teardown/performance/metrics/template.xlsx` | 下载柚柚兔投放数据导入模板（xlsx） | 🔒 |
| `GET` | `/api/v1/teardown/performance/pivot` | 元素透视矩阵 | 🔒 |
| `GET` | `/api/v1/teardown/performance/pivot/cell` | 元素透视：某个格子的命中素材与镜头 | 🔒 |
| `GET` | `/api/v1/teardown/performance/reuse` | 疑似复用：相似片段对（两段原片对照） | 🔒 |
| `POST` | `/api/v1/teardown/performance/review` | 元素复核（追加版本，rev 乐观锁；需管理权限） | 🔒 |
| `GET` | `/api/v1/teardown/performance/reviews` | 元素复核历史 | 🔒 |
| `POST` | `/api/v1/teardown/performance/similarity/scan` | 发起相似片段近似扫描（关键帧 + 口播，后台任务；需管理权限） | 🔒 |
| `GET` | `/api/v1/teardown/performance/vocab` | 九维元素词表（选项与关键词） | 🔒 |
| `PUT` | `/api/v1/teardown/performance/vocab` | 保存九维元素词表（选项 / 关键词，需管理权限） | 🔒 |
| `GET` | `/api/v1/teardown/products` | 产品列表（含创意数） | 🔒 |
| `POST` | `/api/v1/teardown/products` | 新建产品 | 🔒 |
| `PUT` | `/api/v1/teardown/products/{product_id}` | 编辑产品 | 🔒 |
| `DELETE` | `/api/v1/teardown/products/{product_id}` | 删除产品 | 🔒 |
| `POST` | `/api/v1/teardown/products/{product_id}/collect` | 收录创意到产品 | 🔒 |
| `GET` | `/api/v1/teardown/remake-items` | 翻拍片单列表 | 🔒 |
| `POST` | `/api/v1/teardown/remake-items` | 加入翻拍片单 | 🔒 |
| `DELETE` | `/api/v1/teardown/remake-items/{creative_item_id}` | 移出翻拍片单 | 🔒 |
| `POST` | `/api/v1/teardown/reports/batch` | 批量开始拆解（跳过不可用视频） | 🔒 |
| `GET` | `/api/v1/teardown/reports/{report_id}` | 拆解报告状态与结果 | 🔒 |
| `GET` | `/api/v1/teardown/reports/{report_id}/evidence` | 拆解报告证据包（逐镜头多帧拼图、词级时间、语速与停顿） | 🔒 |
| `GET` | `/api/v1/teardown/reports/{report_id}/export.xlsx` | 导出单报告四表 Excel（xlsx） | 🔒 |
| `GET` | `/api/v1/teardown/reports/{report_id}/feedback` | 拆解报告反馈：点赞/点踩与评价列表 | 🔒 |
| `PUT` | `/api/v1/teardown/reports/{report_id}/feedback` | 点踩这份拆解结果并写评价（选填，可修改） | 🔒 |
| `DELETE` | `/api/v1/teardown/reports/{report_id}/feedback` | 取消本人对这份拆解结果的点踩与评价 | 🔒 |
| `GET` | `/api/v1/teardown/reports/{report_id}/mixcut-draft` | 从拆解报告生成混剪框架草稿（只读，不落库） | 🔒 |
| `GET` | `/api/v1/teardown/reports/{report_id}/originals` | 报告的 AI 原值（人工修订前） | 🔒 |
| `GET` | `/api/v1/teardown/reports/{report_id}/raw` | 拆解报告原始档案（脱敏只读） | 🔒 |
| `POST` | `/api/v1/teardown/reports/{report_id}/resplit` | 重新拆解单个镜头（按 1–4 个断点拆成 2–5 个镜头，只重跑新镜头与综合） | 🔒 |
| `POST` | `/api/v1/teardown/reports/{report_id}/restore` | 恢复 AI 原值（字段 / 镜头 / 标签 / 段落） | 🔒 |
| `POST` | `/api/v1/teardown/reports/{report_id}/resume` | 继续拆解（复用已完成阶段与镜头，仅失败报告可用） | 🔒 |
| `POST` | `/api/v1/teardown/reports/{report_id}/retry-failed-shots` | 补跑失败镜头（只重跑 vision_failed 镜头并重算综合，原地更新已完成报告） | 🔒 |
| `PUT` | `/api/v1/teardown/reports/{report_id}/revision` | 人工修订报告（整条字段 / 逐镜头字段 / 卖点举证 / 画面文字） | 🔒 |
| `GET` | `/api/v1/teardown/reports/{report_id}/scripts` | 该报告的脚本草稿列表（最新在前） | 🔒 |
| `POST` | `/api/v1/teardown/reports/{report_id}/scripts` | 生成同款脚本草稿 | 🔒 |
| `PUT` | `/api/v1/teardown/reports/{report_id}/tags` | 修改报告标签（整条 / 逐镜头 / 结构段落） | 🔒 |
| `GET` | `/api/v1/teardown/review-orders` | 审稿队列（只收卡审已通过版本） | 🔒 |
| `GET` | `/api/v1/teardown/review-orders/{review_id}` | 审稿单详情 | 🔒 |
| `POST` | `/api/v1/teardown/review-orders/{review_id}/claim` | 认领审稿单（未认领时也可在首次勾选/批注时自动认领） | 🔒 |
| `POST` | `/api/v1/teardown/review-orders/{review_id}/comments` | 新增审稿批注（段+字段或案例/框架） | 🔒 |
| `DELETE` | `/api/v1/teardown/review-orders/{review_id}/comments/{comment_id}` | 删除审稿批注（本人或超管，审稿单未结束时） | 🔒 |
| `POST` | `/api/v1/teardown/review-orders/{review_id}/decision` | 审稿结论（通过并冻结 / 退回修改） | 🔒 |
| `PATCH` | `/api/v1/teardown/review-orders/{review_id}/gates` | 勾选三关 / 6 项检查单 | 🔒 |
| `GET` | `/api/v1/teardown/review/dimension` | 内容复盘：维度 × 指标的提升度与置信区间 | 🔒 |
| `GET` | `/api/v1/teardown/review/experiments` | 内容实验台账：建议 → 采纳 → 结果 | 🔒 |
| `POST` | `/api/v1/teardown/review/experiments` | 新建内容实验建议 | 🔒 |
| `PATCH` | `/api/v1/teardown/review/experiments/{experiment_id}` | 更新内容实验（状态 / 结果备注 / 关联成片） | 🔒 |
| `DELETE` | `/api/v1/teardown/review/experiments/{experiment_id}` | 删除内容实验 | 🔒 |
| `GET` | `/api/v1/teardown/review/item/{item_id}` | 内容复盘：单片诊断 | 🔒 |
| `GET` | `/api/v1/teardown/review/overview` | 内容复盘概览：池基线与显著结论 | 🔒 |
| `GET` | `/api/v1/teardown/rule-bindings` | 拆解规则绑定（公司默认 / 按商品默认） | 🔒 |
| `PUT` | `/api/v1/teardown/rule-bindings` | 设置规则绑定（productId 为空串 = 公司默认） | 🔒 |
| `DELETE` | `/api/v1/teardown/rule-bindings` | 取消规则绑定（productId 为空串 = 公司默认） | 🔒 |
| `GET` | `/api/v1/teardown/scripts` | 复刻任务列表（翻拍清单，最新在前） | 🔒 |
| `GET` | `/api/v1/teardown/scripts/{script_id}` | 同款脚本草稿详情 | 🔒 |
| `PUT` | `/api/v1/teardown/scripts/{script_id}` | 保存同款脚本草稿 | 🔒 |
| `POST` | `/api/v1/teardown/scripts/{script_id}/package-template` | 把复刻脚本的提示词封装为模板草稿（不发布、不生成） | 🔒 |
| `POST` | `/api/v1/teardown/scripts/{script_id}/retry` | 重试失败的复刻任务 | 🔒 |
| `GET` | `/api/v1/teardown/share-links` | 分享链接列表 | 🔒 |
| `POST` | `/api/v1/teardown/share-links` | 创建分享链接（指定素材 1–30 条或全部已拆解；只读/可写） | 🔒 |
| `GET` | `/api/v1/teardown/share-links/{link_id}` | 分享链接详情与审计流水 | 🔒 |
| `POST` | `/api/v1/teardown/share-links/{link_id}/revoke` | 撤销分享链接 | 🔒 |
| `GET` | `/api/v1/teardown/shared` | 分享链接公开访问：按查询参数 token 解析范围返回素材列表 | 公开 |
| `GET` | `/api/v1/teardown/shared/items/{item_id}` | 分享链接公开访问：范围内的素材详情（token 走查询参数） | 公开 |
| `PUT` | `/api/v1/teardown/shared/items/{item_id}/classification` | 分享链接公开访问：可写链接范围内修改素材归类（token 走查询参数） | 公开 |
| `GET` | `/api/v1/teardown/tag-groups` | 拆解标签词表（按组） | 🔒 |
| `POST` | `/api/v1/teardown/tag-groups/{group_id}/tags` | 新增标签 | 🔒 |
| `PUT` | `/api/v1/teardown/tags/{tag_id}` | 编辑标签 | 🔒 |
| `DELETE` | `/api/v1/teardown/tags/{tag_id}` | 停用标签 | 🔒 |
| `GET` | `/api/v1/teardown/templates` | 拆解模板列表 | 🔒 |
| `POST` | `/api/v1/teardown/templates` | 新建拆解模板 | 🔒 |
| `GET` | `/api/v1/teardown/templates/{template_id}` | 拆解模板详情 | 🔒 |
| `PUT` | `/api/v1/teardown/templates/{template_id}` | 编辑拆解模板（内置模板只读） | 🔒 |
| `DELETE` | `/api/v1/teardown/templates/{template_id}` | 删除拆解模板（内置模板不可删） | 🔒 |
| `POST` | `/api/v1/teardown/templates/{template_id}/duplicate` | 复制拆解模板 | 🔒 |
| `POST` | `/api/v1/teardown/uploads/multipart/start` | 开始或续传分块上传 | 🔒 |
| `GET` | `/api/v1/teardown/uploads/multipart/{session_id}` | 查看分块上传会话 | 🔒 |
| `POST` | `/api/v1/teardown/uploads/multipart/{session_id}/abort` | 取消分块上传 | 🔒 |
| `POST` | `/api/v1/teardown/uploads/multipart/{session_id}/complete` | 完成分块上传并校验 | 🔒 |
| `POST` | `/api/v1/teardown/uploads/multipart/{session_id}/fallback` | 直传不可用时切换服务器中转 | 🔒 |
| `POST` | `/api/v1/teardown/uploads/multipart/{session_id}/part-urls` | 取分块预签名地址 / 已传分块 | 🔒 |
| `PUT` | `/api/v1/teardown/uploads/multipart/{session_id}/parts/{part_number}` | 服务器中转：上传一块 | 🔒 |
| `GET` | `/api/v1/teardown/work-orders` | 制作单列表（状态筛选 + 分页） | 🔒 |
| `POST` | `/api/v1/teardown/work-orders` | 建制作单（只绑 Q/P 双通过的最新版本） | 🔒 |
| `GET` | `/api/v1/teardown/work-orders/eligible-versions` | 可下单版本（Q+P 双通过且未建有效制作单） | 🔒 |
| `GET` | `/api/v1/teardown/work-orders/{work_order_id}` | 制作单详情 | 🔒 |
| `PATCH` | `/api/v1/teardown/work-orders/{work_order_id}` | 修改制作单状态 / 交期 / 备注 | 🔒 |
| `PATCH` | `/api/v1/teardown/work-orders/{work_order_id}/segments` | 批量更新段位派发（做法/执行人/交期/状态/素材/备注） | 🔒 |
| `POST` | `/api/v1/teardown/youyou/items` | 提交柚柚兔详情解析结果（服务端下载或返回需中转） | 🔒 |
| `POST` | `/api/v1/teardown/youyou/items/{item_id}/source` | 扩展中转上传柚柚兔原片 | 🔒 |
| `POST` | `/api/v1/teardown/youyou/links` | 粘贴柚柚兔详情链接建单条批次 | 🔒 |

#### `GET /api/v1/teardown/adapters`

**适配器列表与就绪状态（Phase 6.2）**

**响应** `ApiResponse<TeardownAdapterOut[]>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `[].name` | `string` | 是 |  |
| `[].version` | `string` | 否 |  |
| `[].kind` | `string` | 否 |  |
| `[].description` | `string` | 否 |  |
| `[].enabled` | `boolean` | 否 |  |
| `[].ready` | `boolean` | 否 |  |
| `[].reason` | `string` | 否 |  |
| `[].sha256` | `string` | 否 |  |
| `[].adminOnly` | `boolean` | 否 |  |
| `[].timeoutSec` | `number` | 否 |  |
| `[].memoryMb` | `number` | 否 |  |
| `[].maxOutputBytes` | `number` | 否 |  |

#### `POST /api/v1/teardown/adapters/samples`

**安装自带示例适配器（structure / vision，默认不启用）**

**响应** `ApiResponse<Record<string, string[]>>`（前端取 `res.data`）

#### `PUT /api/v1/teardown/adapters/{name}/enabled`

**启用 / 停用适配器（仅管理员）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `name` | path | `string` | 是 |  |

**请求体** `TeardownAdapterToggleIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `enabled` | `boolean` | 否 |  |

**响应** `ApiResponse<TeardownAdapterOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 是 |  |
| `version` | `string` | 否 |  |
| `kind` | `string` | 否 |  |
| `description` | `string` | 否 |  |
| `enabled` | `boolean` | 否 |  |
| `ready` | `boolean` | 否 |  |
| `reason` | `string` | 否 |  |
| `sha256` | `string` | 否 |  |
| `adminOnly` | `boolean` | 否 |  |
| `timeoutSec` | `number` | 否 |  |
| `memoryMb` | `number` | 否 |  |
| `maxOutputBytes` | `number` | 否 |  |

#### `POST /api/v1/teardown/adapters/{name}/run`

**运行适配器（校验摘要 / 超时 / 输出结构）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `name` | path | `string` | 是 |  |

**请求体** `TeardownAdapterRunIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `base` | `Record<string, unknown>` | 否 |  |
| `input` | `Record<string, unknown>` | 否 |  |
| `expectedDigest` | `string` | 否 |  |

**响应** `ApiResponse<TeardownAdapterRunOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 是 |  |
| `kind` | `string` | 是 |  |
| `sha256` | `string` | 是 |  |
| `output` | `unknown` | 是 |  |

#### `GET /api/v1/teardown/batches`

**拆解批次列表（含进度汇总，支持名称/编号搜索）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `q` | query | `string` | 否 |  |
| `limit` | query | `number` | 否 |  |

**响应** `ApiResponse<TeardownBatchOut[]>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `[].id` | `string` | 是 |  |
| `[].name` | `string` | 否 |  |
| `[].source` | `string` | 否 |  |
| `[].status` | `string` | 否 |  |
| `[].parentBatchId` | `string` | 否 |  |
| `[].plan` | `Record<string, unknown>` | 否 |  |
| `[].sourceRows` | `number` | 否 |  |
| `[].excludedCount` | `number` | 否 |  |
| `[].invalidCount` | `number` | 否 |  |
| `[].itemCount` | `number` | 否 |  |
| `[].fileName` | `string` | 否 |  |
| `[].rawKey` | `string` | 否 |  |
| `[].sourceSha256` | `string` | 否 |  |
| `[].contractDigest` | `string` | 否 |  |
| `[].createdBy` | `string` | 否 |  |
| `[].createdAt` | `string` | 是 |  |
| `[].updatedAt` | `string \| null` | 否 |  |
| `[].summary` | `Record<string, number>` | 否 |  |

#### `GET /api/v1/teardown/batches/{batch_id}`

**拆解批次详情（概要 + 逐条进度，支持筛选/搜索）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `batch_id` | path | `string` | 是 |  |
| `state` | query | `string` | 否 |  |
| `q` | query | `string` | 否 |  |

**响应** `ApiResponse<TeardownBatchDetailOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 否 |  |
| `source` | `string` | 否 |  |
| `status` | `string` | 否 |  |
| `parentBatchId` | `string` | 否 |  |
| `plan` | `Record<string, unknown>` | 否 |  |
| `sourceRows` | `number` | 否 |  |
| `excludedCount` | `number` | 否 |  |
| `invalidCount` | `number` | 否 |  |
| `itemCount` | `number` | 否 |  |
| `fileName` | `string` | 否 |  |
| `rawKey` | `string` | 否 |  |
| `sourceSha256` | `string` | 否 |  |
| `contractDigest` | `string` | 否 |  |
| `createdBy` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string \| null` | 否 |  |
| `summary` | `Record<string, number>` | 否 |  |
| `items` | `TeardownMetricBatchItemOut[]` | 否 |  |
| `excludedRows` | `TeardownMetricSnapshotOut[]` | 否 |  |
| `excludedTotal` | `number` | 否 |  |
| `events` | `TeardownBatchEventOut[]` | 否 |  |

#### `POST /api/v1/teardown/batches/{batch_id}/claim`

**领取一条待取址条目（租约 95 秒）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `batch_id` | path | `string` | 是 |  |

**响应** `ApiResponse<TeardownBatchClaimOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `batchId` | `string` | 是 |  |
| `videoId` | `string` | 是 |  |
| `title` | `string` | 否 |  |
| `lease` | `string` | 是 |  |
| `attempts` | `number` | 否 |  |
| `expiresIn` | `number` | 否 |  |
| `detailUrl` | `string` | 否 |  |
| `record` | `Record<string, unknown>` | 否 |  |

#### `GET /api/v1/teardown/batches/{batch_id}/export.jsonl`

**导出批次 JSONL 台账**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `batch_id` | path | `string` | 是 |  |

**响应** `ApiResponse<unknown>`（前端取 `res.data`）

#### `POST /api/v1/teardown/batches/{batch_id}/items/{video_id}/fail`

**回报条目失败（每轮最多 3 次，失败退避）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `batch_id` | path | `string` | 是 |  |
| `video_id` | path | `string` | 是 |  |

**请求体** `TeardownBatchFailIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `lease` | `string` | 是 |  |
| `error` | `string` | 否 |  |

**响应** `ApiResponse<TeardownBatchItemStateOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `videoId` | `string` | 是 |  |
| `state` | `string` | 否 |  |
| `attempts` | `number` | 否 |  |
| `totalAttempts` | `number` | 否 |  |
| `error` | `string` | 否 |  |
| `lease` | `string` | 否 |  |
| `after` | `number` | 否 |  |
| `reportId` | `string` | 否 |  |

#### `POST /api/v1/teardown/batches/{batch_id}/items/{video_id}/transfer`

**条目转插件中转（租约延长 600 秒）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `batch_id` | path | `string` | 是 |  |
| `video_id` | path | `string` | 是 |  |

**请求体** `TeardownBatchTransferIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `lease` | `string` | 是 |  |

**响应** `ApiResponse<TeardownBatchItemStateOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `videoId` | `string` | 是 |  |
| `state` | `string` | 否 |  |
| `attempts` | `number` | 否 |  |
| `totalAttempts` | `number` | 否 |  |
| `error` | `string` | 否 |  |
| `lease` | `string` | 否 |  |
| `after` | `number` | 否 |  |
| `reportId` | `string` | 否 |  |

#### `POST /api/v1/teardown/batches/{batch_id}/pause`

**暂停批次（停止领取新条目）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `batch_id` | path | `string` | 是 |  |

**响应** `ApiResponse<TeardownBatchDetailOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 否 |  |
| `source` | `string` | 否 |  |
| `status` | `string` | 否 |  |
| `parentBatchId` | `string` | 否 |  |
| `plan` | `Record<string, unknown>` | 否 |  |
| `sourceRows` | `number` | 否 |  |
| `excludedCount` | `number` | 否 |  |
| `invalidCount` | `number` | 否 |  |
| `itemCount` | `number` | 否 |  |
| `fileName` | `string` | 否 |  |
| `rawKey` | `string` | 否 |  |
| `sourceSha256` | `string` | 否 |  |
| `contractDigest` | `string` | 否 |  |
| `createdBy` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string \| null` | 否 |  |
| `summary` | `Record<string, number>` | 否 |  |
| `items` | `TeardownMetricBatchItemOut[]` | 否 |  |
| `excludedRows` | `TeardownMetricSnapshotOut[]` | 否 |  |
| `excludedTotal` | `number` | 否 |  |
| `events` | `TeardownBatchEventOut[]` | 否 |  |

#### `GET /api/v1/teardown/batches/{batch_id}/report.xlsx`

**导出批次四表 Excel（xlsx）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `batch_id` | path | `string` | 是 |  |

**响应** `ApiResponse<unknown>`（前端取 `res.data`）

#### `POST /api/v1/teardown/batches/{batch_id}/rerun`

**换规则重拆（新建批次，引用统计区间 / 原表 / 原片 / 归类）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `batch_id` | path | `string` | 是 |  |

**请求体**（内联结构）

**响应** `ApiResponse<TeardownBatchDetailOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 否 |  |
| `source` | `string` | 否 |  |
| `status` | `string` | 否 |  |
| `parentBatchId` | `string` | 否 |  |
| `plan` | `Record<string, unknown>` | 否 |  |
| `sourceRows` | `number` | 否 |  |
| `excludedCount` | `number` | 否 |  |
| `invalidCount` | `number` | 否 |  |
| `itemCount` | `number` | 否 |  |
| `fileName` | `string` | 否 |  |
| `rawKey` | `string` | 否 |  |
| `sourceSha256` | `string` | 否 |  |
| `contractDigest` | `string` | 否 |  |
| `createdBy` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string \| null` | 否 |  |
| `summary` | `Record<string, number>` | 否 |  |
| `items` | `TeardownMetricBatchItemOut[]` | 否 |  |
| `excludedRows` | `TeardownMetricSnapshotOut[]` | 否 |  |
| `excludedTotal` | `number` | 否 |  |
| `events` | `TeardownBatchEventOut[]` | 否 |  |

#### `POST /api/v1/teardown/batches/{batch_id}/retry`

**重试失败项（清零失败次数并重新处理）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `batch_id` | path | `string` | 是 |  |

**响应** `ApiResponse<TeardownBatchDetailOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 否 |  |
| `source` | `string` | 否 |  |
| `status` | `string` | 否 |  |
| `parentBatchId` | `string` | 否 |  |
| `plan` | `Record<string, unknown>` | 否 |  |
| `sourceRows` | `number` | 否 |  |
| `excludedCount` | `number` | 否 |  |
| `invalidCount` | `number` | 否 |  |
| `itemCount` | `number` | 否 |  |
| `fileName` | `string` | 否 |  |
| `rawKey` | `string` | 否 |  |
| `sourceSha256` | `string` | 否 |  |
| `contractDigest` | `string` | 否 |  |
| `createdBy` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string \| null` | 否 |  |
| `summary` | `Record<string, number>` | 否 |  |
| `items` | `TeardownMetricBatchItemOut[]` | 否 |  |
| `excludedRows` | `TeardownMetricSnapshotOut[]` | 否 |  |
| `excludedTotal` | `number` | 否 |  |
| `events` | `TeardownBatchEventOut[]` | 否 |  |

#### `POST /api/v1/teardown/batches/{batch_id}/start`

**开始 / 继续批次**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `batch_id` | path | `string` | 是 |  |

**响应** `ApiResponse<TeardownBatchDetailOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 否 |  |
| `source` | `string` | 否 |  |
| `status` | `string` | 否 |  |
| `parentBatchId` | `string` | 否 |  |
| `plan` | `Record<string, unknown>` | 否 |  |
| `sourceRows` | `number` | 否 |  |
| `excludedCount` | `number` | 否 |  |
| `invalidCount` | `number` | 否 |  |
| `itemCount` | `number` | 否 |  |
| `fileName` | `string` | 否 |  |
| `rawKey` | `string` | 否 |  |
| `sourceSha256` | `string` | 否 |  |
| `contractDigest` | `string` | 否 |  |
| `createdBy` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string \| null` | 否 |  |
| `summary` | `Record<string, number>` | 否 |  |
| `items` | `TeardownMetricBatchItemOut[]` | 否 |  |
| `excludedRows` | `TeardownMetricSnapshotOut[]` | 否 |  |
| `excludedTotal` | `number` | 否 |  |
| `events` | `TeardownBatchEventOut[]` | 否 |  |

#### `GET /api/v1/teardown/capture/batches`

**扩展：批次列表**

**响应** `ApiResponse<TeardownBatchOut[]>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `[].id` | `string` | 是 |  |
| `[].name` | `string` | 否 |  |
| `[].source` | `string` | 否 |  |
| `[].status` | `string` | 否 |  |
| `[].parentBatchId` | `string` | 否 |  |
| `[].plan` | `Record<string, unknown>` | 否 |  |
| `[].sourceRows` | `number` | 否 |  |
| `[].excludedCount` | `number` | 否 |  |
| `[].invalidCount` | `number` | 否 |  |
| `[].itemCount` | `number` | 否 |  |
| `[].fileName` | `string` | 否 |  |
| `[].rawKey` | `string` | 否 |  |
| `[].sourceSha256` | `string` | 否 |  |
| `[].contractDigest` | `string` | 否 |  |
| `[].createdBy` | `string` | 否 |  |
| `[].createdAt` | `string` | 是 |  |
| `[].updatedAt` | `string \| null` | 否 |  |
| `[].summary` | `Record<string, number>` | 否 |  |

#### `POST /api/v1/teardown/capture/batches/import-excel`

**扩展：导入柚柚兔报表 Excel（原始 xlsx 字节流）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `X-File-Name` | header | `string` | 否 |  |
| `X-Period-Start` | header | `string` | 否 |  |
| `X-Period-End` | header | `string` | 否 |  |
| `X-Period` | header | `string` | 否 |  |
| `X-Include-Unspent` | header | `string` | 否 |  |

**响应** `ApiResponse<TeardownBatchDetailOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 否 |  |
| `source` | `string` | 否 |  |
| `status` | `string` | 否 |  |
| `parentBatchId` | `string` | 否 |  |
| `plan` | `Record<string, unknown>` | 否 |  |
| `sourceRows` | `number` | 否 |  |
| `excludedCount` | `number` | 否 |  |
| `invalidCount` | `number` | 否 |  |
| `itemCount` | `number` | 否 |  |
| `fileName` | `string` | 否 |  |
| `rawKey` | `string` | 否 |  |
| `sourceSha256` | `string` | 否 |  |
| `contractDigest` | `string` | 否 |  |
| `createdBy` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string \| null` | 否 |  |
| `summary` | `Record<string, number>` | 否 |  |
| `items` | `TeardownMetricBatchItemOut[]` | 否 |  |
| `excludedRows` | `TeardownMetricSnapshotOut[]` | 否 |  |
| `excludedTotal` | `number` | 否 |  |
| `events` | `TeardownBatchEventOut[]` | 否 |  |

#### `GET /api/v1/teardown/capture/batches/{batch_id}`

**扩展：批次详情（含条目与事件）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `batch_id` | path | `string` | 是 |  |

**响应** `ApiResponse<TeardownBatchDetailOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 否 |  |
| `source` | `string` | 否 |  |
| `status` | `string` | 否 |  |
| `parentBatchId` | `string` | 否 |  |
| `plan` | `Record<string, unknown>` | 否 |  |
| `sourceRows` | `number` | 否 |  |
| `excludedCount` | `number` | 否 |  |
| `invalidCount` | `number` | 否 |  |
| `itemCount` | `number` | 否 |  |
| `fileName` | `string` | 否 |  |
| `rawKey` | `string` | 否 |  |
| `sourceSha256` | `string` | 否 |  |
| `contractDigest` | `string` | 否 |  |
| `createdBy` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string \| null` | 否 |  |
| `summary` | `Record<string, number>` | 否 |  |
| `items` | `TeardownMetricBatchItemOut[]` | 否 |  |
| `excludedRows` | `TeardownMetricSnapshotOut[]` | 否 |  |
| `excludedTotal` | `number` | 否 |  |
| `events` | `TeardownBatchEventOut[]` | 否 |  |

#### `POST /api/v1/teardown/capture/batches/{batch_id}/claim`

**扩展：领取一条待取址条目**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `batch_id` | path | `string` | 是 |  |

**响应** `ApiResponse<TeardownBatchClaimOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `batchId` | `string` | 是 |  |
| `videoId` | `string` | 是 |  |
| `title` | `string` | 否 |  |
| `lease` | `string` | 是 |  |
| `attempts` | `number` | 否 |  |
| `expiresIn` | `number` | 否 |  |
| `detailUrl` | `string` | 否 |  |
| `record` | `Record<string, unknown>` | 否 |  |

#### `POST /api/v1/teardown/capture/batches/{batch_id}/items/{video_id}/fail`

**扩展：回报条目失败**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `batch_id` | path | `string` | 是 |  |
| `video_id` | path | `string` | 是 |  |

**请求体** `TeardownBatchFailIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `lease` | `string` | 是 |  |
| `error` | `string` | 否 |  |

**响应** `ApiResponse<TeardownBatchItemStateOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `videoId` | `string` | 是 |  |
| `state` | `string` | 否 |  |
| `attempts` | `number` | 否 |  |
| `totalAttempts` | `number` | 否 |  |
| `error` | `string` | 否 |  |
| `lease` | `string` | 否 |  |
| `after` | `number` | 否 |  |
| `reportId` | `string` | 否 |  |

#### `POST /api/v1/teardown/capture/batches/{batch_id}/items/{video_id}/transfer`

**扩展：条目转插件中转**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `batch_id` | path | `string` | 是 |  |
| `video_id` | path | `string` | 是 |  |

**请求体** `TeardownBatchTransferIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `lease` | `string` | 是 |  |

**响应** `ApiResponse<TeardownBatchItemStateOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `videoId` | `string` | 是 |  |
| `state` | `string` | 否 |  |
| `attempts` | `number` | 否 |  |
| `totalAttempts` | `number` | 否 |  |
| `error` | `string` | 否 |  |
| `lease` | `string` | 否 |  |
| `after` | `number` | 否 |  |
| `reportId` | `string` | 否 |  |

#### `POST /api/v1/teardown/capture/batches/{batch_id}/pause`

**扩展：暂停批次**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `batch_id` | path | `string` | 是 |  |

**响应** `ApiResponse<TeardownBatchDetailOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 否 |  |
| `source` | `string` | 否 |  |
| `status` | `string` | 否 |  |
| `parentBatchId` | `string` | 否 |  |
| `plan` | `Record<string, unknown>` | 否 |  |
| `sourceRows` | `number` | 否 |  |
| `excludedCount` | `number` | 否 |  |
| `invalidCount` | `number` | 否 |  |
| `itemCount` | `number` | 否 |  |
| `fileName` | `string` | 否 |  |
| `rawKey` | `string` | 否 |  |
| `sourceSha256` | `string` | 否 |  |
| `contractDigest` | `string` | 否 |  |
| `createdBy` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string \| null` | 否 |  |
| `summary` | `Record<string, number>` | 否 |  |
| `items` | `TeardownMetricBatchItemOut[]` | 否 |  |
| `excludedRows` | `TeardownMetricSnapshotOut[]` | 否 |  |
| `excludedTotal` | `number` | 否 |  |
| `events` | `TeardownBatchEventOut[]` | 否 |  |

#### `POST /api/v1/teardown/capture/batches/{batch_id}/rerun`

**扩展：换规则重拆**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `batch_id` | path | `string` | 是 |  |

**请求体**（内联结构）

**响应** `ApiResponse<TeardownBatchDetailOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 否 |  |
| `source` | `string` | 否 |  |
| `status` | `string` | 否 |  |
| `parentBatchId` | `string` | 否 |  |
| `plan` | `Record<string, unknown>` | 否 |  |
| `sourceRows` | `number` | 否 |  |
| `excludedCount` | `number` | 否 |  |
| `invalidCount` | `number` | 否 |  |
| `itemCount` | `number` | 否 |  |
| `fileName` | `string` | 否 |  |
| `rawKey` | `string` | 否 |  |
| `sourceSha256` | `string` | 否 |  |
| `contractDigest` | `string` | 否 |  |
| `createdBy` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string \| null` | 否 |  |
| `summary` | `Record<string, number>` | 否 |  |
| `items` | `TeardownMetricBatchItemOut[]` | 否 |  |
| `excludedRows` | `TeardownMetricSnapshotOut[]` | 否 |  |
| `excludedTotal` | `number` | 否 |  |
| `events` | `TeardownBatchEventOut[]` | 否 |  |

#### `POST /api/v1/teardown/capture/batches/{batch_id}/retry`

**扩展：重试失败项**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `batch_id` | path | `string` | 是 |  |

**响应** `ApiResponse<TeardownBatchDetailOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 否 |  |
| `source` | `string` | 否 |  |
| `status` | `string` | 否 |  |
| `parentBatchId` | `string` | 否 |  |
| `plan` | `Record<string, unknown>` | 否 |  |
| `sourceRows` | `number` | 否 |  |
| `excludedCount` | `number` | 否 |  |
| `invalidCount` | `number` | 否 |  |
| `itemCount` | `number` | 否 |  |
| `fileName` | `string` | 否 |  |
| `rawKey` | `string` | 否 |  |
| `sourceSha256` | `string` | 否 |  |
| `contractDigest` | `string` | 否 |  |
| `createdBy` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string \| null` | 否 |  |
| `summary` | `Record<string, number>` | 否 |  |
| `items` | `TeardownMetricBatchItemOut[]` | 否 |  |
| `excludedRows` | `TeardownMetricSnapshotOut[]` | 否 |  |
| `excludedTotal` | `number` | 否 |  |
| `events` | `TeardownBatchEventOut[]` | 否 |  |

#### `POST /api/v1/teardown/capture/batches/{batch_id}/start`

**扩展：开始 / 继续批次**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `batch_id` | path | `string` | 是 |  |

**响应** `ApiResponse<TeardownBatchDetailOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 否 |  |
| `source` | `string` | 否 |  |
| `status` | `string` | 否 |  |
| `parentBatchId` | `string` | 否 |  |
| `plan` | `Record<string, unknown>` | 否 |  |
| `sourceRows` | `number` | 否 |  |
| `excludedCount` | `number` | 否 |  |
| `invalidCount` | `number` | 否 |  |
| `itemCount` | `number` | 否 |  |
| `fileName` | `string` | 否 |  |
| `rawKey` | `string` | 否 |  |
| `sourceSha256` | `string` | 否 |  |
| `contractDigest` | `string` | 否 |  |
| `createdBy` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string \| null` | 否 |  |
| `summary` | `Record<string, number>` | 否 |  |
| `items` | `TeardownMetricBatchItemOut[]` | 否 |  |
| `excludedRows` | `TeardownMetricSnapshotOut[]` | 否 |  |
| `excludedTotal` | `number` | 否 |  |
| `events` | `TeardownBatchEventOut[]` | 否 |  |

#### `GET /api/v1/teardown/capture/devices`

**已配对的采集设备列表**

**响应** `ApiResponse<TeardownCaptureDeviceOut[]>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `[].id` | `string` | 是 |  |
| `[].name` | `string` | 否 |  |
| `[].browser` | `string` | 否 |  |
| `[].fingerprint` | `string` | 否 |  |
| `[].status` | `string` | 否 |  |
| `[].approvedAt` | `string \| null` | 否 |  |
| `[].lastUsedAt` | `string \| null` | 否 |  |
| `[].createdAt` | `string \| null` | 否 |  |

#### `POST /api/v1/teardown/capture/devices/requests`

**发起采集设备配对申请（扩展未登录可调）**

**请求体** `TeardownCaptureRequestIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `fingerprint` | `string` | 是 |  |
| `name` | `string` | 否 |  |
| `browser` | `string` | 否 |  |

**响应** `ApiResponse<TeardownCaptureRequestCreatedOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `requestId` | `string` | 是 |  |
| `status` | `string` | 是 |  |
| `expiresAt` | `string` | 是 |  |

#### `GET /api/v1/teardown/capture/devices/requests/{request_id}`

**查看采集设备配对申请**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `request_id` | path | `string` | 是 |  |

**响应** `ApiResponse<TeardownCaptureRequestOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `requestId` | `string` | 是 |  |
| `name` | `string` | 否 |  |
| `browser` | `string` | 否 |  |
| `fingerprint` | `string` | 否 |  |
| `status` | `string` | 否 |  |
| `expiresAt` | `string \| null` | 否 |  |
| `createdAt` | `string \| null` | 否 |  |

#### `POST /api/v1/teardown/capture/devices/requests/{request_id}/approve`

**批准采集设备配对申请**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `request_id` | path | `string` | 是 |  |

**响应** `ApiResponse<TeardownCaptureDeviceOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 否 |  |
| `browser` | `string` | 否 |  |
| `fingerprint` | `string` | 否 |  |
| `status` | `string` | 否 |  |
| `approvedAt` | `string \| null` | 否 |  |
| `lastUsedAt` | `string \| null` | 否 |  |
| `createdAt` | `string \| null` | 否 |  |

#### `POST /api/v1/teardown/capture/devices/requests/{request_id}/reject`

**拒绝采集设备配对申请**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `request_id` | path | `string` | 是 |  |

**响应** `ApiResponse<OkOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `ok` | `boolean` | 否 |  |

#### `DELETE /api/v1/teardown/capture/devices/{device_id}`

**撤销采集设备（立即失效）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `device_id` | path | `string` | 是 |  |

**响应** `ApiResponse<TeardownCaptureDeviceOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 否 |  |
| `browser` | `string` | 否 |  |
| `fingerprint` | `string` | 否 |  |
| `status` | `string` | 否 |  |
| `approvedAt` | `string \| null` | 否 |  |
| `lastUsedAt` | `string \| null` | 否 |  |
| `createdAt` | `string \| null` | 否 |  |

#### `POST /api/v1/teardown/capture/items`

**登记一条浏览器采集的视频元数据（已授权设备）**

**请求体** `TeardownCaptureItemIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `platform` | `string` | 是 |  |
| `videoId` | `string` | 是 |  |
| `awemeId` | `string \| null` | 否 |  |
| `pageUrl` | `string` | 是 |  |
| `title` | `string` | 否 |  |
| `author` | `string` | 否 |  |
| `metrics` | `Record<string, string>` | 否 |  |
| `productId` | `string \| null` | 否 |  |
| `ownershipKind` | `string` | 否 |  |
| `competitorId` | `string \| null` | 否 |  |

**响应** `ApiResponse<CreativeItemOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `title` | `string` | 是 |  |
| `origin` | `string` | 否 |  |
| `sourceLabel` | `string` | 否 |  |
| `sourceUrl` | `string` | 否 |  |
| `keyword` | `string` | 否 |  |
| `platform` | `string` | 否 |  |
| `authorName` | `string` | 否 |  |
| `sourceMeta` | `Record<string, string>` | 否 |  |
| `durationSec` | `number` | 否 |  |
| `shotCount` | `number` | 否 |  |
| `wordCount` | `number` | 否 |  |
| `rhythmAvgSec` | `number` | 否 |  |
| `rhythmLabel` | `string` | 否 |  |
| `coverSeed` | `string` | 否 |  |
| `productId` | `string \| null` | 否 |  |
| `ownershipKind` | `string` | 否 |  |
| `competitorId` | `string \| null` | 否 |  |
| `competitorName` | `string` | 否 |  |
| `status` | `string` | 否 |  |
| `importStatus` | `string` | 否 |  |
| `importError` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `ownerId` | `string` | 否 |  |
| `ownerName` | `string` | 否 |  |
| `videoUrl` | `string` | 否 |  |
| `playbackStatus` | `string` | 否 |  |
| `coverUrl` | `string` | 否 |  |
| `language` | `string` | 否 |  |
| `translated` | `boolean` | 否 |  |
| `latestReportId` | `string \| null` | 否 |  |
| `reportCount` | `number` | 否 |  |
| `latestReportStatus` | `"queued" \| "running" \| "succeeded" \| "failed" \| null` | 否 |  |
| `tags` | `CreativeTagSummaryOut` | 否 |  |
| `structureFormula` | `string` | 否 |  |
| `period` | `string` | 否 |  |
| `yytVideoId` | `string` | 否 |  |
| `matchStatus` | `string` | 否 |  |
| `revision` | `number` | 否 |  |
| `openingPattern` | `string` | 否 |  |
| `manualEdited` | `boolean` | 否 |  |
| `cost` | `number \| null` | 否 |  |
| `roi` | `number \| null` | 否 |  |

#### `POST /api/v1/teardown/capture/items/{item_id}/source`

**上传浏览器采集到的视频文件（已授权设备）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `item_id` | path | `string` | 是 |  |
| `uploadId` | query | `string` | 否 |  |
| `X-File-Name` | header | `string` | 否 |  |

**响应** `ApiResponse<CreativeItemOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `title` | `string` | 是 |  |
| `origin` | `string` | 否 |  |
| `sourceLabel` | `string` | 否 |  |
| `sourceUrl` | `string` | 否 |  |
| `keyword` | `string` | 否 |  |
| `platform` | `string` | 否 |  |
| `authorName` | `string` | 否 |  |
| `sourceMeta` | `Record<string, string>` | 否 |  |
| `durationSec` | `number` | 否 |  |
| `shotCount` | `number` | 否 |  |
| `wordCount` | `number` | 否 |  |
| `rhythmAvgSec` | `number` | 否 |  |
| `rhythmLabel` | `string` | 否 |  |
| `coverSeed` | `string` | 否 |  |
| `productId` | `string \| null` | 否 |  |
| `ownershipKind` | `string` | 否 |  |
| `competitorId` | `string \| null` | 否 |  |
| `competitorName` | `string` | 否 |  |
| `status` | `string` | 否 |  |
| `importStatus` | `string` | 否 |  |
| `importError` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `ownerId` | `string` | 否 |  |
| `ownerName` | `string` | 否 |  |
| `videoUrl` | `string` | 否 |  |
| `playbackStatus` | `string` | 否 |  |
| `coverUrl` | `string` | 否 |  |
| `language` | `string` | 否 |  |
| `translated` | `boolean` | 否 |  |
| `latestReportId` | `string \| null` | 否 |  |
| `reportCount` | `number` | 否 |  |
| `latestReportStatus` | `"queued" \| "running" \| "succeeded" \| "failed" \| null` | 否 |  |
| `tags` | `CreativeTagSummaryOut` | 否 |  |
| `structureFormula` | `string` | 否 |  |
| `period` | `string` | 否 |  |
| `yytVideoId` | `string` | 否 |  |
| `matchStatus` | `string` | 否 |  |
| `revision` | `number` | 否 |  |
| `openingPattern` | `string` | 否 |  |
| `manualEdited` | `boolean` | 否 |  |
| `cost` | `number \| null` | 否 |  |
| `roi` | `number \| null` | 否 |  |

#### `GET /api/v1/teardown/capture/me`

**采集设备自检/配对状态轮询**

**响应** `ApiResponse<TeardownCaptureMeOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `status` | `string` | 是 |  |
| `deviceId` | `string` | 否 |  |
| `name` | `string` | 否 |  |
| `browser` | `string` | 否 |  |
| `fingerprint` | `string` | 否 |  |
| `ownerName` | `string` | 否 |  |

#### `GET /api/v1/teardown/capture/options`

**采集时可选的归一化产品与竞品**

**响应** `ApiResponse<TeardownCaptureOptionsOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `products` | `TeardownCaptureOptionOut[]` | 否 |  |
| `competitors` | `TeardownCaptureOptionOut[]` | 否 |  |
| `limits` | `TeardownLimitsOut` | 否 |  |

#### `GET /api/v1/teardown/capture/templates`

**采集扩展可用的拆解模板列表**

**响应** `ApiResponse<TeardownCaptureTemplatesOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `TeardownCaptureTemplateOut[]` | 否 |  |

#### `GET /api/v1/teardown/card-submissions`

**送审单 Q 列表**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `status` | query | `"all" | "pending_submit" | "submitted" | "approved" | "rejected"` | 否 | 状态筛选 |
| `scriptId` | query | `string` | 否 |  |
| `versionId` | query | `string` | 否 |  |
| `page` | query | `number` | 否 |  |
| `pageSize` | query | `number` | 否 |  |

**响应** `ApiResponse<CardSubmissionListOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `CardSubmissionOut[]` | 否 |  |
| `total` | `number` | 否 |  |
| `page` | `number` | 否 |  |
| `pageSize` | `number` | 否 |  |
| `counts` | `CardSubmissionCountsOut` | 否 |  |

#### `POST /api/v1/teardown/card-submissions`

**提交送审单 Q（正式预检高/中风险清零才可提交）**

**请求体** `CardSubmissionCreateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `versionId` | `string` | 是 |  |
| `platform` | `string` | 是 |  |
| `account` | `string` | 否 |  |

**响应** `ApiResponse<CardSubmissionOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `code` | `string` | 是 |  |
| `scriptId` | `string` | 是 |  |
| `scriptTitle` | `string` | 否 |  |
| `versionId` | `string` | 是 |  |
| `versionNo` | `number` | 否 |  |
| `platform` | `string` | 否 |  |
| `account` | `string` | 否 |  |
| `precheckId` | `string` | 否 |  |
| `status` | `string` | 否 |  |
| `submittedBy` | `string` | 否 |  |
| `submittedByName` | `string` | 否 |  |
| `submittedAt` | `string \| null` | 否 |  |
| `resultBy` | `string` | 否 |  |
| `resultByName` | `string` | 否 |  |
| `resultAt` | `string \| null` | 否 |  |
| `rejectText` | `string` | 否 |  |
| `rejectAttachments` | `string[]` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |

#### `GET /api/v1/teardown/card-submissions/{submission_id}`

**送审单 Q 详情**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `submission_id` | path | `string` | 是 |  |

**响应** `ApiResponse<CardSubmissionOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `code` | `string` | 是 |  |
| `scriptId` | `string` | 是 |  |
| `scriptTitle` | `string` | 否 |  |
| `versionId` | `string` | 是 |  |
| `versionNo` | `number` | 否 |  |
| `platform` | `string` | 否 |  |
| `account` | `string` | 否 |  |
| `precheckId` | `string` | 否 |  |
| `status` | `string` | 否 |  |
| `submittedBy` | `string` | 否 |  |
| `submittedByName` | `string` | 否 |  |
| `submittedAt` | `string \| null` | 否 |  |
| `resultBy` | `string` | 否 |  |
| `resultByName` | `string` | 否 |  |
| `resultAt` | `string \| null` | 否 |  |
| `rejectText` | `string` | 否 |  |
| `rejectAttachments` | `string[]` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |

#### `POST /api/v1/teardown/card-submissions/{submission_id}/result`

**录入送审单结果（通过 / 驳回）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `submission_id` | path | `string` | 是 |  |

**请求体** `CardSubmissionResultIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `result` | `"approved" \| "rejected"` | 是 |  |
| `rejectText` | `string` | 否 |  |
| `rejectAttachments` | `string[]` | 否 |  |

**响应** `ApiResponse<CardSubmissionOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `code` | `string` | 是 |  |
| `scriptId` | `string` | 是 |  |
| `scriptTitle` | `string` | 否 |  |
| `versionId` | `string` | 是 |  |
| `versionNo` | `number` | 否 |  |
| `platform` | `string` | 否 |  |
| `account` | `string` | 否 |  |
| `precheckId` | `string` | 否 |  |
| `status` | `string` | 否 |  |
| `submittedBy` | `string` | 否 |  |
| `submittedByName` | `string` | 否 |  |
| `submittedAt` | `string \| null` | 否 |  |
| `resultBy` | `string` | 否 |  |
| `resultByName` | `string` | 否 |  |
| `resultAt` | `string \| null` | 否 |  |
| `rejectText` | `string` | 否 |  |
| `rejectAttachments` | `string[]` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |

#### `GET /api/v1/teardown/compare`

**拆片对比历史（可按报告对筛选）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `leftReportId` | query | `string` | 否 |  |
| `rightReportId` | query | `string` | 否 |  |
| `limit` | query | `number` | 否 |  |

**响应** `ApiResponse<TeardownComparisonHistoryOut[]>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `[].id` | `string` | 是 |  |
| `[].leftReportId` | `string` | 是 |  |
| `[].rightReportId` | `string` | 是 |  |
| `[].leftTitle` | `string` | 否 |  |
| `[].rightTitle` | `string` | 否 |  |
| `[].status` | `"running" \| "succeeded" \| "failed"` | 是 |  |
| `[].model` | `string` | 否 |  |
| `[].errorMessage` | `string` | 否 |  |
| `[].createdAt` | `string` | 是 |  |
| `[].finishedAt` | `string \| null` | 否 |  |

#### `POST /api/v1/teardown/compare`

**创建拆片对比（异步生成结论）**

**请求体** `TeardownCompareCreateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `leftReportId` | `string` | 是 |  |
| `rightReportId` | `string` | 是 |  |

**响应** `ApiResponse<TeardownComparisonOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `leftReportId` | `string` | 是 |  |
| `rightReportId` | `string` | 是 |  |
| `status` | `"running" \| "succeeded" \| "failed"` | 是 |  |
| `conclusion` | `ComparisonConclusionOut \| null` | 否 |  |
| `model` | `string` | 否 |  |
| `sourceUpdated` | `boolean` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `finishedAt` | `string \| null` | 否 |  |

#### `GET /api/v1/teardown/compare/latest`

**两条报告的最新一次对比**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `leftReportId` | query | `string` | 否 |  |
| `rightReportId` | query | `string` | 否 |  |

**响应** `ApiResponse<TeardownComparisonOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `leftReportId` | `string` | 是 |  |
| `rightReportId` | `string` | 是 |  |
| `status` | `"running" \| "succeeded" \| "failed"` | 是 |  |
| `conclusion` | `ComparisonConclusionOut \| null` | 否 |  |
| `model` | `string` | 否 |  |
| `sourceUpdated` | `boolean` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `finishedAt` | `string \| null` | 否 |  |

#### `GET /api/v1/teardown/compare/{comparison_id}`

**拆片对比状态与结论**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `comparison_id` | path | `string` | 是 |  |

**响应** `ApiResponse<TeardownComparisonOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `leftReportId` | `string` | 是 |  |
| `rightReportId` | `string` | 是 |  |
| `status` | `"running" \| "succeeded" \| "failed"` | 是 |  |
| `conclusion` | `ComparisonConclusionOut \| null` | 否 |  |
| `model` | `string` | 否 |  |
| `sourceUpdated` | `boolean` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `finishedAt` | `string \| null` | 否 |  |

#### `POST /api/v1/teardown/compare/{comparison_id}/refresh`

**重新生成拆片对比**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `comparison_id` | path | `string` | 是 |  |

**响应** `ApiResponse<TeardownComparisonOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `leftReportId` | `string` | 是 |  |
| `rightReportId` | `string` | 是 |  |
| `status` | `"running" \| "succeeded" \| "failed"` | 是 |  |
| `conclusion` | `ComparisonConclusionOut \| null` | 否 |  |
| `model` | `string` | 否 |  |
| `sourceUpdated` | `boolean` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `finishedAt` | `string \| null` | 否 |  |

#### `GET /api/v1/teardown/competitors`

**竞品列表（含创意/报告数）**

**响应** `ApiResponse<TeardownCompetitorWithCountOut[]>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `[].id` | `string` | 是 |  |
| `[].name` | `string` | 是 |  |
| `[].status` | `"active" \| "archived"` | 否 |  |
| `[].shopAccount` | `string` | 否 |  |
| `[].douyinUrl` | `string` | 否 |  |
| `[].note` | `string` | 否 |  |
| `[].creativeCount` | `number` | 否 |  |
| `[].reportCount` | `number` | 否 |  |

#### `POST /api/v1/teardown/competitors`

**新建竞品**

**请求体** `TeardownCompetitorIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 否 |  |
| `shopAccount` | `string` | 否 |  |
| `douyinUrl` | `string` | 否 |  |
| `note` | `string` | 否 |  |

**响应** `ApiResponse<TeardownCompetitorOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `status` | `"active" \| "archived"` | 否 |  |
| `shopAccount` | `string` | 否 |  |
| `douyinUrl` | `string` | 否 |  |
| `note` | `string` | 否 |  |

#### `PUT /api/v1/teardown/competitors/{competitor_id}`

**编辑竞品**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `competitor_id` | path | `string` | 是 |  |

**请求体** `TeardownCompetitorUpdateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string \| null` | 否 |  |
| `shopAccount` | `string \| null` | 否 |  |
| `douyinUrl` | `string \| null` | 否 |  |
| `note` | `string \| null` | 否 |  |

**响应** `ApiResponse<TeardownCompetitorOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `status` | `"active" \| "archived"` | 否 |  |
| `shopAccount` | `string` | 否 |  |
| `douyinUrl` | `string` | 否 |  |
| `note` | `string` | 否 |  |

#### `DELETE /api/v1/teardown/competitors/{competitor_id}`

**归档/恢复竞品**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `competitor_id` | path | `string` | 是 |  |

**响应** `ApiResponse<TeardownCompetitorOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `status` | `"active" \| "archived"` | 否 |  |
| `shopAccount` | `string` | 否 |  |
| `douyinUrl` | `string` | 否 |  |
| `note` | `string` | 否 |  |

#### `POST /api/v1/teardown/competitors/{competitor_id}/collect`

**收录创意到竞品**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `competitor_id` | path | `string` | 是 |  |

**请求体** `TeardownCollectIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `creativeIds` | `string[]` | 否 |  |

**响应** `ApiResponse<TeardownUpdatedOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `updated` | `number` | 否 |  |

#### `POST /api/v1/teardown/compliance/checks`

**文案预检（persist=false 实时提示；persist=true 正式预检落库）**

**请求体** `ComplianceCheckIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `versionId` | `string` | 否 |  |
| `title` | `string` | 否 |  |
| `segments` | `PrecheckSegmentIn[] \| null` | 否 |  |
| `text` | `string` | 否 |  |
| `persist` | `boolean` | 否 |  |

**响应** `ApiResponse<ComplianceCheckOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 否 |  |
| `scriptId` | `string` | 否 |  |
| `versionId` | `string` | 否 |  |
| `trigger` | `string` | 否 |  |
| `passed` | `boolean` | 否 |  |
| `high` | `number` | 否 |  |
| `medium` | `number` | 否 |  |
| `low` | `number` | 否 |  |
| `ruleCount` | `number` | 否 |  |
| `hits` | `ComplianceHitOut[]` | 否 |  |
| `createdBy` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |

#### `GET /api/v1/teardown/compliance/checks`

**预检记录列表（按版本 / 脚本）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `versionId` | query | `string` | 否 |  |
| `scriptId` | query | `string` | 否 |  |
| `limit` | query | `number` | 否 |  |

**响应** `ApiResponse<ComplianceCheckListOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `ComplianceCheckSummaryOut[]` | 否 |  |
| `total` | `number` | 否 |  |

#### `GET /api/v1/teardown/compliance/checks/{check_id}`

**预检详情（含命中明细）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `check_id` | path | `string` | 是 |  |

**响应** `ApiResponse<ComplianceCheckOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 否 |  |
| `scriptId` | `string` | 否 |  |
| `versionId` | `string` | 否 |  |
| `trigger` | `string` | 否 |  |
| `passed` | `boolean` | 否 |  |
| `high` | `number` | 否 |  |
| `medium` | `number` | 否 |  |
| `low` | `number` | 否 |  |
| `ruleCount` | `number` | 否 |  |
| `hits` | `ComplianceHitOut[]` | 否 |  |
| `createdBy` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |

#### `GET /api/v1/teardown/compliance/rules`

**卡审规则库 K 列表（搜索/筛选/分页）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `q` | query | `string` | 否 | 搜编号/违规类型/词条/依据 |
| `riskLevel` | query | `"" | "high" | "medium" | "low"` | 否 | 风险等级筛选 |
| `status` | query | `"" | "active" | "inactive"` | 否 | 生效状态筛选 |
| `visual` | query | `boolean` | 否 | 只看画面类规则 |
| `page` | query | `number` | 否 |  |
| `pageSize` | query | `number` | 否 |  |

**响应** `ApiResponse<ComplianceRuleListOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `ComplianceRuleOut[]` | 否 |  |
| `total` | `number` | 否 |  |
| `page` | `number` | 否 |  |
| `pageSize` | `number` | 否 |  |
| `summary` | `ComplianceRuleSummaryOut` | 否 |  |

#### `POST /api/v1/teardown/compliance/rules`

**新建卡审规则（K 编号自动生成）**

**请求体** `ComplianceRuleIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `violationType` | `string` | 是 |  |
| `riskLevel` | `"high" \| "medium" \| "low"` | 否 |  |
| `matchType` | `"literal" \| "variant" \| "regex"` | 否 |  |
| `terms` | `string[]` | 是 |  |
| `fieldScope` | `("voiceover" \| "subtitle" \| "title" \| "visual_prompt")[]` | 否 |  |
| `platforms` | `string[]` | 否 |  |
| `industries` | `string[]` | 否 |  |
| `basisCase` | `string` | 否 |  |
| `safeReplacement` | `string` | 否 |  |
| `effectiveFrom` | `string \| null` | 否 |  |
| `effectiveTo` | `string \| null` | 否 |  |
| `status` | `"active" \| "inactive"` | 否 |  |
| `sourceChannel` | `string` | 否 |  |
| `sourceRef` | `string` | 否 |  |

**响应** `ApiResponse<ComplianceRuleOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `code` | `string` | 是 |  |
| `violationType` | `string` | 否 |  |
| `riskLevel` | `string` | 否 |  |
| `matchType` | `string` | 否 |  |
| `terms` | `string[]` | 否 |  |
| `fieldScope` | `string[]` | 否 |  |
| `platforms` | `string[]` | 否 |  |
| `industries` | `string[]` | 否 |  |
| `basisCase` | `string` | 否 |  |
| `safeReplacement` | `string` | 否 |  |
| `effectiveFrom` | `string \| null` | 否 |  |
| `effectiveTo` | `string \| null` | 否 |  |
| `status` | `string` | 否 |  |
| `sourceChannel` | `string` | 否 |  |
| `sourceRef` | `string` | 否 |  |
| `historyHits` | `number` | 否 |  |
| `maintainerId` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |

#### `POST /api/v1/teardown/compliance/rules/import`

**批量导入卡审规则表（xlsx / csv 原始字节流）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `X-File-Name` | header | `string` | 否 |  |

**响应** `ApiResponse<ComplianceRuleImportOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `created` | `number` | 否 |  |
| `codes` | `string[]` | 否 |  |

#### `PATCH /api/v1/teardown/compliance/rules/{rule_id}`

**编辑 / 上下架卡审规则**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `rule_id` | path | `string` | 是 |  |

**请求体** `ComplianceRuleUpdateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `violationType` | `string \| null` | 否 |  |
| `riskLevel` | `"high" \| "medium" \| "low" \| null` | 否 |  |
| `matchType` | `"literal" \| "variant" \| "regex" \| null` | 否 |  |
| `terms` | `string[] \| null` | 否 |  |
| `fieldScope` | `("voiceover" \| "subtitle" \| "title" \| "visual_prompt")[] \| null` | 否 |  |
| `platforms` | `string[] \| null` | 否 |  |
| `industries` | `string[] \| null` | 否 |  |
| `basisCase` | `string \| null` | 否 |  |
| `safeReplacement` | `string \| null` | 否 |  |
| `effectiveFrom` | `string \| null` | 否 |  |
| `effectiveTo` | `string \| null` | 否 |  |
| `status` | `"active" \| "inactive" \| null` | 否 |  |

**响应** `ApiResponse<ComplianceRuleOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `code` | `string` | 是 |  |
| `violationType` | `string` | 否 |  |
| `riskLevel` | `string` | 否 |  |
| `matchType` | `string` | 否 |  |
| `terms` | `string[]` | 否 |  |
| `fieldScope` | `string[]` | 否 |  |
| `platforms` | `string[]` | 否 |  |
| `industries` | `string[]` | 否 |  |
| `basisCase` | `string` | 否 |  |
| `safeReplacement` | `string` | 否 |  |
| `effectiveFrom` | `string \| null` | 否 |  |
| `effectiveTo` | `string \| null` | 否 |  |
| `status` | `string` | 否 |  |
| `sourceChannel` | `string` | 否 |  |
| `sourceRef` | `string` | 否 |  |
| `historyHits` | `number` | 否 |  |
| `maintainerId` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |

#### `GET /api/v1/teardown/content-scripts`

**创意脚本列表（全部 / 我的、标题搜索）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `scope` | query | `"all" | "mine"` | 否 | 全部 / 我的 |
| `q` | query | `string` | 否 | 搜标题 |
| `page` | query | `number` | 否 |  |
| `pageSize` | query | `number` | 否 |  |

**响应** `ApiResponse<ContentScriptListOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `ContentScriptOut[]` | 否 |  |
| `total` | `number` | 否 |  |
| `page` | `number` | 否 |  |
| `pageSize` | `number` | 否 |  |

#### `POST /api/v1/teardown/content-scripts`

**新建创意脚本（生成 v1 版本）**

**请求体** `ContentScriptCreateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `title` | `string` | 是 |  |
| `category` | `string` | 否 |  |
| `segments` | `ContentScriptSegmentIn[]` | 否 |  |
| `references` | `ContentScriptBenchmarkIn[]` | 否 |  |
| `sourceRefs` | `ContentScriptSourceRefIn[]` | 否 |  |

**响应** `ApiResponse<ContentScriptDetailOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `title` | `string` | 是 |  |
| `category` | `string` | 否 |  |
| `ownerId` | `string` | 否 |  |
| `ownerName` | `string` | 否 |  |
| `frameworkCode` | `string` | 否 |  |
| `currentVersionId` | `string` | 否 |  |
| `currentVersionNo` | `number` | 否 |  |
| `status` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |
| `versions` | `ContentScriptVersionMetaOut[]` | 否 |  |
| `currentVersion` | `ContentScriptVersionOut \| null` | 否 |  |

#### `GET /api/v1/teardown/content-scripts/{script_id}`

**创意脚本详情（当前版本 + 版本历史）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `script_id` | path | `string` | 是 |  |

**响应** `ApiResponse<ContentScriptDetailOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `title` | `string` | 是 |  |
| `category` | `string` | 否 |  |
| `ownerId` | `string` | 否 |  |
| `ownerName` | `string` | 否 |  |
| `frameworkCode` | `string` | 否 |  |
| `currentVersionId` | `string` | 否 |  |
| `currentVersionNo` | `number` | 否 |  |
| `status` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |
| `versions` | `ContentScriptVersionMetaOut[]` | 否 |  |
| `currentVersion` | `ContentScriptVersionOut \| null` | 否 |  |

#### `POST /api/v1/teardown/content-scripts/{script_id}/versions`

**保存新版本（旧版本只读）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `script_id` | path | `string` | 是 |  |

**请求体** `ContentScriptVersionCreateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `segments` | `ContentScriptSegmentIn[]` | 否 |  |
| `references` | `ContentScriptBenchmarkIn[]` | 否 |  |
| `sourceRefs` | `ContentScriptSourceRefIn[]` | 否 |  |

**响应** `ApiResponse<ContentScriptDetailOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `title` | `string` | 是 |  |
| `category` | `string` | 否 |  |
| `ownerId` | `string` | 否 |  |
| `ownerName` | `string` | 否 |  |
| `frameworkCode` | `string` | 否 |  |
| `currentVersionId` | `string` | 否 |  |
| `currentVersionNo` | `number` | 否 |  |
| `status` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |
| `versions` | `ContentScriptVersionMetaOut[]` | 否 |  |
| `currentVersion` | `ContentScriptVersionOut \| null` | 否 |  |

#### `GET /api/v1/teardown/content-scripts/{script_id}/versions/{version_id}`

**创意脚本版本快照**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `script_id` | path | `string` | 是 |  |
| `version_id` | path | `string` | 是 |  |

**响应** `ApiResponse<ContentScriptVersionOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `scriptId` | `string` | 是 |  |
| `versionNo` | `number` | 是 |  |
| `segments` | `ContentScriptSegmentOut[]` | 否 |  |
| `references` | `ContentScriptBenchmarkOut[]` | 否 |  |
| `sourceRefs` | `ContentScriptSourceRefOut[]` | 否 |  |
| `createdBy` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |

#### `GET /api/v1/teardown/creative/items`

**创意库列表**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `q` | query | `string` | 否 |  |

**响应** `ApiResponse<CreativeItemOut[]>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `[].id` | `string` | 是 |  |
| `[].title` | `string` | 是 |  |
| `[].origin` | `string` | 否 |  |
| `[].sourceLabel` | `string` | 否 |  |
| `[].sourceUrl` | `string` | 否 |  |
| `[].keyword` | `string` | 否 |  |
| `[].platform` | `string` | 否 |  |
| `[].authorName` | `string` | 否 |  |
| `[].sourceMeta` | `Record<string, string>` | 否 |  |
| `[].durationSec` | `number` | 否 |  |
| `[].shotCount` | `number` | 否 |  |
| `[].wordCount` | `number` | 否 |  |
| `[].rhythmAvgSec` | `number` | 否 |  |
| `[].rhythmLabel` | `string` | 否 |  |
| `[].coverSeed` | `string` | 否 |  |
| `[].productId` | `string \| null` | 否 |  |
| `[].ownershipKind` | `string` | 否 |  |
| `[].competitorId` | `string \| null` | 否 |  |
| `[].competitorName` | `string` | 否 |  |
| `[].status` | `string` | 否 |  |
| `[].importStatus` | `string` | 否 |  |
| `[].importError` | `string` | 否 |  |
| `[].createdAt` | `string` | 是 |  |
| `[].ownerId` | `string` | 否 |  |
| `[].ownerName` | `string` | 否 |  |
| `[].videoUrl` | `string` | 否 |  |
| `[].playbackStatus` | `string` | 否 |  |
| `[].coverUrl` | `string` | 否 |  |
| `[].language` | `string` | 否 |  |
| `[].translated` | `boolean` | 否 |  |
| `[].latestReportId` | `string \| null` | 否 |  |
| `[].reportCount` | `number` | 否 |  |
| `[].latestReportStatus` | `"queued" \| "running" \| "succeeded" \| "failed" \| null` | 否 |  |
| `[].tags` | `CreativeTagSummaryOut` | 否 |  |
| `[].structureFormula` | `string` | 否 |  |
| `[].period` | `string` | 否 |  |
| `[].yytVideoId` | `string` | 否 |  |
| `[].matchStatus` | `string` | 否 |  |
| `[].revision` | `number` | 否 |  |
| `[].openingPattern` | `string` | 否 |  |
| `[].manualEdited` | `boolean` | 否 |  |
| `[].cost` | `number \| null` | 否 |  |
| `[].roi` | `number \| null` | 否 |  |

#### `PUT /api/v1/teardown/creative/items/classification/batch`

**批量更新创意视频归类（1–200 条，乐观锁）**

**请求体** `BatchClassificationIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `BatchClassificationItemIn[]` | 是 |  |
| `productId` | `string \| null` | 否 |  |
| `ownershipKind` | `string` | 否 |  |
| `competitorId` | `string \| null` | 否 |  |

**响应** `ApiResponse<BatchClassificationOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `updated` | `number` | 否 |  |

#### `GET /api/v1/teardown/creative/items/{item_id}`

**创意视频详情**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `item_id` | path | `string` | 是 |  |

**响应** `ApiResponse<CreativeItemOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `title` | `string` | 是 |  |
| `origin` | `string` | 否 |  |
| `sourceLabel` | `string` | 否 |  |
| `sourceUrl` | `string` | 否 |  |
| `keyword` | `string` | 否 |  |
| `platform` | `string` | 否 |  |
| `authorName` | `string` | 否 |  |
| `sourceMeta` | `Record<string, string>` | 否 |  |
| `durationSec` | `number` | 否 |  |
| `shotCount` | `number` | 否 |  |
| `wordCount` | `number` | 否 |  |
| `rhythmAvgSec` | `number` | 否 |  |
| `rhythmLabel` | `string` | 否 |  |
| `coverSeed` | `string` | 否 |  |
| `productId` | `string \| null` | 否 |  |
| `ownershipKind` | `string` | 否 |  |
| `competitorId` | `string \| null` | 否 |  |
| `competitorName` | `string` | 否 |  |
| `status` | `string` | 否 |  |
| `importStatus` | `string` | 否 |  |
| `importError` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `ownerId` | `string` | 否 |  |
| `ownerName` | `string` | 否 |  |
| `videoUrl` | `string` | 否 |  |
| `playbackStatus` | `string` | 否 |  |
| `coverUrl` | `string` | 否 |  |
| `language` | `string` | 否 |  |
| `translated` | `boolean` | 否 |  |
| `latestReportId` | `string \| null` | 否 |  |
| `reportCount` | `number` | 否 |  |
| `latestReportStatus` | `"queued" \| "running" \| "succeeded" \| "failed" \| null` | 否 |  |
| `tags` | `CreativeTagSummaryOut` | 否 |  |
| `structureFormula` | `string` | 否 |  |
| `period` | `string` | 否 |  |
| `yytVideoId` | `string` | 否 |  |
| `matchStatus` | `string` | 否 |  |
| `revision` | `number` | 否 |  |
| `openingPattern` | `string` | 否 |  |
| `manualEdited` | `boolean` | 否 |  |
| `cost` | `number \| null` | 否 |  |
| `roi` | `number \| null` | 否 |  |

#### `DELETE /api/v1/teardown/creative/items/{item_id}`

**删除创意视频**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `item_id` | path | `string` | 是 |  |

**响应** `ApiResponse<OkOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `ok` | `boolean` | 否 |  |

#### `PUT /api/v1/teardown/creative/items/{item_id}/classification`

**更新创意视频归类**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `item_id` | path | `string` | 是 |  |

**请求体** `ClassificationIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `productId` | `string \| null` | 否 |  |
| `ownershipKind` | `string` | 否 |  |
| `competitorId` | `string \| null` | 否 |  |
| `revision` | `number \| null` | 否 |  |

**响应** `ApiResponse<CreativeItemOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `title` | `string` | 是 |  |
| `origin` | `string` | 否 |  |
| `sourceLabel` | `string` | 否 |  |
| `sourceUrl` | `string` | 否 |  |
| `keyword` | `string` | 否 |  |
| `platform` | `string` | 否 |  |
| `authorName` | `string` | 否 |  |
| `sourceMeta` | `Record<string, string>` | 否 |  |
| `durationSec` | `number` | 否 |  |
| `shotCount` | `number` | 否 |  |
| `wordCount` | `number` | 否 |  |
| `rhythmAvgSec` | `number` | 否 |  |
| `rhythmLabel` | `string` | 否 |  |
| `coverSeed` | `string` | 否 |  |
| `productId` | `string \| null` | 否 |  |
| `ownershipKind` | `string` | 否 |  |
| `competitorId` | `string \| null` | 否 |  |
| `competitorName` | `string` | 否 |  |
| `status` | `string` | 否 |  |
| `importStatus` | `string` | 否 |  |
| `importError` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `ownerId` | `string` | 否 |  |
| `ownerName` | `string` | 否 |  |
| `videoUrl` | `string` | 否 |  |
| `playbackStatus` | `string` | 否 |  |
| `coverUrl` | `string` | 否 |  |
| `language` | `string` | 否 |  |
| `translated` | `boolean` | 否 |  |
| `latestReportId` | `string \| null` | 否 |  |
| `reportCount` | `number` | 否 |  |
| `latestReportStatus` | `"queued" \| "running" \| "succeeded" \| "failed" \| null` | 否 |  |
| `tags` | `CreativeTagSummaryOut` | 否 |  |
| `structureFormula` | `string` | 否 |  |
| `period` | `string` | 否 |  |
| `yytVideoId` | `string` | 否 |  |
| `matchStatus` | `string` | 否 |  |
| `revision` | `number` | 否 |  |
| `openingPattern` | `string` | 否 |  |
| `manualEdited` | `boolean` | 否 |  |
| `cost` | `number \| null` | 否 |  |
| `roi` | `number \| null` | 否 |  |

#### `POST /api/v1/teardown/creative/items/{item_id}/metric-link`

**手动关联创意条目与投放视频编号**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `item_id` | path | `string` | 是 |  |

**请求体** `TeardownMetricLinkIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `videoId` | `string` | 是 |  |

**响应** `ApiResponse<TeardownItemMetricOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `itemId` | `string` | 是 |  |
| `matchStatus` | `string` | 否 |  |
| `yytVideoId` | `string` | 否 |  |
| `period` | `string` | 否 |  |
| `snapshots` | `TeardownMetricSnapshotOut[]` | 否 |  |

#### `DELETE /api/v1/teardown/creative/items/{item_id}/metric-link`

**取消手动关联并重新自动匹配**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `item_id` | path | `string` | 是 |  |

**响应** `ApiResponse<TeardownItemMetricOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `itemId` | `string` | 是 |  |
| `matchStatus` | `string` | 否 |  |
| `yytVideoId` | `string` | 否 |  |
| `period` | `string` | 否 |  |
| `snapshots` | `TeardownMetricSnapshotOut[]` | 否 |  |

#### `GET /api/v1/teardown/creative/items/{item_id}/metrics`

**某个创意条目的投放匹配与指标快照**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `item_id` | path | `string` | 是 |  |

**响应** `ApiResponse<TeardownItemMetricOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `itemId` | `string` | 是 |  |
| `matchStatus` | `string` | 否 |  |
| `yytVideoId` | `string` | 否 |  |
| `period` | `string` | 否 |  |
| `snapshots` | `TeardownMetricSnapshotOut[]` | 否 |  |

#### `GET /api/v1/teardown/creative/items/{item_id}/shot-clips`

**下载单个镜头或连续多个镜头合并后的视频（mp4）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `item_id` | path | `string` | 是 |  |
| `shots` | query | `string` | 是 | 镜头编号，逗号分隔；多个必须是连续镜头 |
| `reportId` | query | `string` | 否 |  |

**响应** `ApiResponse<unknown>`（前端取 `res.data`）

#### `POST /api/v1/teardown/creative/items/{item_id}/source`

**上传视频补片（链接条目转可拆解）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `item_id` | path | `string` | 是 |  |
| `title` | query | `string` | 否 |  |
| `uploadId` | query | `string` | 否 |  |
| `X-File-Name` | header | `string` | 否 |  |

**响应** `ApiResponse<CreativeItemOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `title` | `string` | 是 |  |
| `origin` | `string` | 否 |  |
| `sourceLabel` | `string` | 否 |  |
| `sourceUrl` | `string` | 否 |  |
| `keyword` | `string` | 否 |  |
| `platform` | `string` | 否 |  |
| `authorName` | `string` | 否 |  |
| `sourceMeta` | `Record<string, string>` | 否 |  |
| `durationSec` | `number` | 否 |  |
| `shotCount` | `number` | 否 |  |
| `wordCount` | `number` | 否 |  |
| `rhythmAvgSec` | `number` | 否 |  |
| `rhythmLabel` | `string` | 否 |  |
| `coverSeed` | `string` | 否 |  |
| `productId` | `string \| null` | 否 |  |
| `ownershipKind` | `string` | 否 |  |
| `competitorId` | `string \| null` | 否 |  |
| `competitorName` | `string` | 否 |  |
| `status` | `string` | 否 |  |
| `importStatus` | `string` | 否 |  |
| `importError` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `ownerId` | `string` | 否 |  |
| `ownerName` | `string` | 否 |  |
| `videoUrl` | `string` | 否 |  |
| `playbackStatus` | `string` | 否 |  |
| `coverUrl` | `string` | 否 |  |
| `language` | `string` | 否 |  |
| `translated` | `boolean` | 否 |  |
| `latestReportId` | `string \| null` | 否 |  |
| `reportCount` | `number` | 否 |  |
| `latestReportStatus` | `"queued" \| "running" \| "succeeded" \| "failed" \| null` | 否 |  |
| `tags` | `CreativeTagSummaryOut` | 否 |  |
| `structureFormula` | `string` | 否 |  |
| `period` | `string` | 否 |  |
| `yytVideoId` | `string` | 否 |  |
| `matchStatus` | `string` | 否 |  |
| `revision` | `number` | 否 |  |
| `openingPattern` | `string` | 否 |  |
| `manualEdited` | `boolean` | 否 |  |
| `cost` | `number \| null` | 否 |  |
| `roi` | `number \| null` | 否 |  |

#### `GET /api/v1/teardown/creative/library`

**创意库分页列表（服务端筛选/分面/对比统计）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `q` | query | `string` | 否 |  |
| `owner` | query | `string` | 否 |  |
| `productIds` | query | `string` | 否 |  |
| `competitorIds` | query | `string` | 否 |  |
| `ownership` | query | `string` | 否 |  |
| `origin` | query | `string` | 否 |  |
| `formTags` | query | `string` | 否 |  |
| `techniqueTags` | query | `string` | 否 |  |
| `customTags` | query | `string` | 否 |  |
| `manualOnly` | query | `boolean` | 否 |  |
| `sort` | query | `string` | 否 |  |
| `limit` | query | `number` | 否 |  |
| `offset` | query | `number` | 否 |  |

**响应** `ApiResponse<CreativeLibraryPageOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `CreativeItemOut[]` | 否 |  |
| `total` | `number` | 否 |  |
| `limit` | `number` | 否 |  |
| `offset` | `number` | 否 |  |
| `scopeTotal` | `number` | 否 |  |
| `facets` | `CreativeFacetsOut` | 否 |  |
| `ownerCounts` | `CreativeOwnerCountsOut` | 否 |  |
| `compare` | `CreativeCompareOut` | 否 |  |

#### `POST /api/v1/teardown/creative/links`

**粘贴抖音分享文本/链接：登记并自动下载原片补片（失败保持待补片可手动上传）**

**请求体** `TeardownCreativeLinksIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `text` | `string` | 是 |  |

**响应** `ApiResponse<TeardownCreativeLinksOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `created` | `TeardownCreativeLinkItemOut[]` | 否 |  |
| `already` | `TeardownCreativeLinkItemOut[]` | 否 |  |
| `rejected` | `TeardownCreativeLinkRejectedOut[]` | 否 |  |

#### `POST /api/v1/teardown/creative/upload`

**上传创意视频（原始字节流）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `title` | query | `string` | 否 |  |
| `uploadId` | query | `string` | 否 |  |
| `productId` | query | `string` | 否 |  |
| `period` | query | `string` | 否 |  |
| `X-File-Name` | header | `string` | 否 |  |

**响应** `ApiResponse<CreativeItemOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `title` | `string` | 是 |  |
| `origin` | `string` | 否 |  |
| `sourceLabel` | `string` | 否 |  |
| `sourceUrl` | `string` | 否 |  |
| `keyword` | `string` | 否 |  |
| `platform` | `string` | 否 |  |
| `authorName` | `string` | 否 |  |
| `sourceMeta` | `Record<string, string>` | 否 |  |
| `durationSec` | `number` | 否 |  |
| `shotCount` | `number` | 否 |  |
| `wordCount` | `number` | 否 |  |
| `rhythmAvgSec` | `number` | 否 |  |
| `rhythmLabel` | `string` | 否 |  |
| `coverSeed` | `string` | 否 |  |
| `productId` | `string \| null` | 否 |  |
| `ownershipKind` | `string` | 否 |  |
| `competitorId` | `string \| null` | 否 |  |
| `competitorName` | `string` | 否 |  |
| `status` | `string` | 否 |  |
| `importStatus` | `string` | 否 |  |
| `importError` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `ownerId` | `string` | 否 |  |
| `ownerName` | `string` | 否 |  |
| `videoUrl` | `string` | 否 |  |
| `playbackStatus` | `string` | 否 |  |
| `coverUrl` | `string` | 否 |  |
| `language` | `string` | 否 |  |
| `translated` | `boolean` | 否 |  |
| `latestReportId` | `string \| null` | 否 |  |
| `reportCount` | `number` | 否 |  |
| `latestReportStatus` | `"queued" \| "running" \| "succeeded" \| "failed" \| null` | 否 |  |
| `tags` | `CreativeTagSummaryOut` | 否 |  |
| `structureFormula` | `string` | 否 |  |
| `period` | `string` | 否 |  |
| `yytVideoId` | `string` | 否 |  |
| `matchStatus` | `string` | 否 |  |
| `revision` | `number` | 否 |  |
| `openingPattern` | `string` | 否 |  |
| `manualEdited` | `boolean` | 否 |  |
| `cost` | `number \| null` | 否 |  |
| `roi` | `number \| null` | 否 |  |

#### `POST /api/v1/teardown/creative/youmi/import`

**有米云导入（下载所选素材到创意库）**

**请求体** `TeardownYoumiImportIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `TeardownYoumiImportItemIn[]` | 否 |  |
| `mode` | `string` | 否 |  |
| `query` | `string` | 否 |  |
| `type` | `string` | 否 |  |
| `category` | `string` | 否 |  |

**响应** `ApiResponse<TeardownYoumiImportOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `results` | `TeardownYoumiImportResultOut[]` | 否 |  |

#### `POST /api/v1/teardown/creative/youmi/preview`

**有米云素材视频预览（缓存并返回可播放地址）**

**请求体** `TeardownYoumiPreviewIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `externalId` | `string` | 是 |  |
| `mode` | `string` | 否 |  |
| `query` | `string` | 否 |  |
| `type` | `string` | 否 |  |
| `category` | `string` | 否 |  |

**响应** `ApiResponse<TeardownYoumiPreviewOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `url` | `string` | 否 |  |
| `title` | `string` | 否 |  |

#### `POST /api/v1/teardown/creative/youmi/search`

**有米云搜索（按曝光量取前 10 条）**

**请求体** `TeardownYoumiSearchIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `mode` | `string` | 否 |  |
| `query` | `string` | 否 |  |
| `type` | `string` | 否 |  |
| `page` | `number` | 否 |  |
| `category` | `string` | 否 |  |

**响应** `ApiResponse<TeardownYoumiSearchOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `TeardownYoumiSearchResultOut[]` | 否 |  |
| `hasMore` | `boolean` | 否 |  |
| `page` | `number` | 否 |  |
| `mode` | `string` | 否 |  |

#### `GET /api/v1/teardown/creative/youmi/status`

**有米云采集状态**

**响应** `ApiResponse<TeardownYoumiStatusOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `status` | `string` | 否 |  |

#### `PUT /api/v1/teardown/creative/youmi/status`

**设置有米云采集状态**

**请求体** `TeardownYoumiStatusIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `status` | `string` | 否 |  |

**响应** `ApiResponse<TeardownYoumiStatusOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `status` | `string` | 否 |  |

#### `POST /api/v1/teardown/creative/yyt-batch`

**从柚柚兔素材明细批量发起拆解（同步投放数据快照）**

**请求体** `TeardownYytBatchIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `TeardownYytMaterialIn[]` | 是 |  |
| `startDate` | `string` | 是 |  |
| `endDate` | `string` | 是 |  |
| `authorType` | `number` | 否 |  |
| `authorId` | `string` | 否 |  |
| `authorName` | `string` | 否 |  |
| `templateId` | `string` | 否 |  |

**响应** `ApiResponse<TeardownYytBatchOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `created` | `number` | 否 |  |
| `retried` | `number` | 否 |  |
| `skipped` | `number` | 否 |  |
| `failed` | `number` | 否 |  |
| `items` | `TeardownYytBatchItemOut[]` | 否 |  |

#### `GET /api/v1/teardown/deliverables`

**成片列表（可按制作单/脚本筛选 + 分页）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `workOrderId` | query | `string` | 否 |  |
| `scriptId` | query | `string` | 否 |  |
| `page` | query | `number` | 否 |  |
| `pageSize` | query | `number` | 否 |  |

**响应** `ApiResponse<DeliverableListOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `DeliverableOut[]` | 否 |  |
| `total` | `number` | 否 |  |
| `page` | `number` | 否 |  |
| `pageSize` | `number` | 否 |  |

#### `POST /api/v1/teardown/deliverables`

**回填成片（挂制作单，链接与上传文件至少填一个）**

**请求体** `DeliverableCreateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `workOrderId` | `string` | 是 |  |
| `linkUrl` | `string` | 否 |  |
| `storageKey` | `string` | 否 |  |
| `fileName` | `string` | 否 |  |
| `actualMethod` | `"mixcut" \| "live" \| "aigc" \| "other"` | 是 |  |
| `durationSec` | `number \| null` | 否 |  |
| `note` | `string` | 否 |  |

**响应** `ApiResponse<DeliverableDetailOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `code` | `string` | 是 |  |
| `workOrderId` | `string` | 是 |  |
| `workOrderCode` | `string` | 否 |  |
| `scriptId` | `string` | 否 |  |
| `scriptTitle` | `string` | 否 |  |
| `versionId` | `string` | 否 |  |
| `versionNo` | `number` | 否 |  |
| `frameworkCode` | `string` | 否 |  |
| `linkUrl` | `string` | 否 |  |
| `storageKey` | `string` | 否 |  |
| `fileName` | `string` | 否 |  |
| `actualMethod` | `string` | 否 |  |
| `durationSec` | `number \| null` | 否 |  |
| `deliveredBy` | `string` | 否 |  |
| `deliveredByName` | `string` | 否 |  |
| `deliveredAt` | `string \| null` | 否 |  |
| `note` | `string` | 否 |  |
| `recheckStatus` | `string \| null` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |
| `lineage` | `DeliverableLineageOut` | 否 |  |

#### `POST /api/v1/teardown/deliverables/upload`

**上传成片文件到现有存储（原始字节流 + X-File-Name）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `X-File-Name` | header | `string` | 否 |  |

**响应** `ApiResponse<DeliverableUploadOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `storageKey` | `string` | 是 |  |
| `fileName` | `string` | 否 |  |
| `sizeBytes` | `number` | 否 |  |

#### `GET /api/v1/teardown/deliverables/{deliverable_id}`

**成片详情（含谱系）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `deliverable_id` | path | `string` | 是 |  |

**响应** `ApiResponse<DeliverableDetailOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `code` | `string` | 是 |  |
| `workOrderId` | `string` | 是 |  |
| `workOrderCode` | `string` | 否 |  |
| `scriptId` | `string` | 否 |  |
| `scriptTitle` | `string` | 否 |  |
| `versionId` | `string` | 否 |  |
| `versionNo` | `number` | 否 |  |
| `frameworkCode` | `string` | 否 |  |
| `linkUrl` | `string` | 否 |  |
| `storageKey` | `string` | 否 |  |
| `fileName` | `string` | 否 |  |
| `actualMethod` | `string` | 否 |  |
| `durationSec` | `number \| null` | 否 |  |
| `deliveredBy` | `string` | 否 |  |
| `deliveredByName` | `string` | 否 |  |
| `deliveredAt` | `string \| null` | 否 |  |
| `note` | `string` | 否 |  |
| `recheckStatus` | `string \| null` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |
| `lineage` | `DeliverableLineageOut` | 否 |  |

#### `PATCH /api/v1/teardown/deliverables/{deliverable_id}`

**修改成片回填内容**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `deliverable_id` | path | `string` | 是 |  |

**请求体** `DeliverableUpdateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `linkUrl` | `string \| null` | 否 |  |
| `storageKey` | `string \| null` | 否 |  |
| `fileName` | `string \| null` | 否 |  |
| `actualMethod` | `"mixcut" \| "live" \| "aigc" \| "other" \| null` | 否 |  |
| `durationSec` | `number \| null` | 否 |  |
| `note` | `string \| null` | 否 |  |

**响应** `ApiResponse<DeliverableDetailOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `code` | `string` | 是 |  |
| `workOrderId` | `string` | 是 |  |
| `workOrderCode` | `string` | 否 |  |
| `scriptId` | `string` | 否 |  |
| `scriptTitle` | `string` | 否 |  |
| `versionId` | `string` | 否 |  |
| `versionNo` | `number` | 否 |  |
| `frameworkCode` | `string` | 否 |  |
| `linkUrl` | `string` | 否 |  |
| `storageKey` | `string` | 否 |  |
| `fileName` | `string` | 否 |  |
| `actualMethod` | `string` | 否 |  |
| `durationSec` | `number \| null` | 否 |  |
| `deliveredBy` | `string` | 否 |  |
| `deliveredByName` | `string` | 否 |  |
| `deliveredAt` | `string \| null` | 否 |  |
| `note` | `string` | 否 |  |
| `recheckStatus` | `string \| null` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |
| `lineage` | `DeliverableLineageOut` | 否 |  |

#### `GET /api/v1/teardown/deliverables/{deliverable_id}/file`

**读取成片上传文件**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `deliverable_id` | path | `string` | 是 |  |

**响应** `ApiResponse<unknown>`（前端取 `res.data`）

#### `POST /api/v1/teardown/entry-tickets`

**创建一次性入口票据（60 秒有效）**

**请求体** `TeardownEntryTicketIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `scopeType` | `"all" \| "items"` | 否 |  |
| `itemIds` | `string[]` | 否 |  |
| `expiresSec` | `number` | 否 |  |

**响应** `ApiResponse<TeardownEntryTicketOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `ticket` | `string` | 是 |  |
| `expiresAt` | `string` | 是 |  |
| `scopeType` | `string` | 否 |  |
| `itemIds` | `string[]` | 否 |  |
| `ownerId` | `string` | 否 |  |

#### `POST /api/v1/teardown/entry-tickets/exchange`

**兑换一次性入口票据（票据放请求体，仅创建账号或其已配对设备，二次使用失败）**

**请求体** `TeardownEntryTicketExchangeIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `ticket` | `string` | 是 |  |

**响应** `ApiResponse<TeardownEntryTicketExchangeOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `ok` | `boolean` | 否 |  |
| `ownerId` | `string` | 否 |  |
| `scopeType` | `string` | 否 |  |
| `itemIds` | `string[]` | 否 |  |
| `linkId` | `string` | 否 |  |
| `redirect` | `string` | 否 |  |

#### `GET /api/v1/teardown/feedback`

**运维：拆解结果反馈队列（点踩，按处理状态筛选）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `status` | query | `string` | 否 |  |
| `limit` | query | `number` | 否 |  |

**响应** `ApiResponse<ReportFeedbackAdminListOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `ReportFeedbackAdminItemOut[]` | 否 |  |
| `openTotal` | `number` | 否 |  |
| `handledTotal` | `number` | 否 |  |

#### `PUT /api/v1/teardown/feedback/{feedback_id}/handle`

**运维：标记/撤销点踩反馈的处理状态（可带处理备注）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `feedback_id` | path | `string` | 是 |  |

**请求体** `ReportFeedbackHandleIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `handled` | `boolean` | 否 |  |
| `note` | `string` | 否 | 处理备注（选填，最多 500 字） |

**响应** `ApiResponse<ReportFeedbackAdminItemOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `reportId` | `string` | 是 |  |
| `itemId` | `string` | 是 |  |
| `itemTitle` | `string` | 否 |  |
| `userId` | `string` | 是 |  |
| `userName` | `string` | 否 |  |
| `comment` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |
| `handled` | `boolean` | 否 |  |
| `handledNote` | `string` | 否 |  |
| `handledBy` | `string` | 否 |  |
| `handledByName` | `string` | 否 |  |
| `handledAt` | `string \| null` | 否 |  |

#### `GET /api/v1/teardown/insights`

**AI 洞察统计与已缓存结论**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `productId` | query | `string` | 否 |  |
| `competitorId` | query | `string` | 否 |  |
| `ownershipKind` | query | `string` | 否 |  |

**响应** `ApiResponse<TeardownInsightOverviewOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `stats` | `TeardownInsightStatsOut` | 是 |  |
| `summary` | `TeardownInsightSummaryOut \| null` | 否 |  |
| `fingerprint` | `string` | 否 |  |

#### `GET /api/v1/teardown/insights/saved`

**已存成洞察的 AI 洞察 Agent 结论**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `limit` | query | `number` | 否 |  |

**响应** `ApiResponse<TeardownAgentInsightOut[]>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `[].id` | `string` | 是 |  |
| `[].threadId` | `string` | 否 |  |
| `[].messageId` | `string` | 否 |  |
| `[].title` | `string` | 否 |  |
| `[].content` | `string` | 否 |  |
| `[].cards` | `TeardownAgentCiteCardOut[]` | 否 |  |
| `[].scopeProductId` | `string` | 否 |  |
| `[].scopeCompetitorId` | `string` | 否 |  |
| `[].scopeOwnershipKind` | `string` | 否 |  |
| `[].scopeItemIds` | `string[]` | 否 |  |
| `[].model` | `string` | 否 |  |
| `[].createdAt` | `string` | 是 |  |

#### `POST /api/v1/teardown/insights/summary`

**生成 AI 洞察归纳（按筛选范围与数据指纹缓存）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `productId` | query | `string` | 否 |  |
| `competitorId` | query | `string` | 否 |  |
| `ownershipKind` | query | `string` | 否 |  |

**响应** `ApiResponse<TeardownInsightSummaryOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `summary` | `string` | 否 |  |
| `patterns` | `TeardownInsightPatternOut[]` | 否 |  |
| `learnings` | `string[]` | 否 |  |
| `model` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |

#### `GET /api/v1/teardown/insights/threads`

**AI 洞察 Agent 对话列表**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `limit` | query | `number` | 否 |  |

**响应** `ApiResponse<TeardownAgentThreadSummaryOut[]>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `[].id` | `string` | 是 |  |
| `[].title` | `string` | 否 |  |
| `[].scopeProductId` | `string` | 否 |  |
| `[].scopeCompetitorId` | `string` | 否 |  |
| `[].scopeOwnershipKind` | `string` | 否 |  |
| `[].scopeItemIds` | `string[]` | 否 |  |
| `[].turnCount` | `number` | 否 |  |
| `[].running` | `boolean` | 否 |  |
| `[].createdAt` | `string` | 是 |  |
| `[].updatedAt` | `string` | 是 |  |

#### `POST /api/v1/teardown/insights/threads`

**新建 AI 洞察 Agent 对话（可选带第一句问题）**

**请求体** `TeardownAgentThreadCreateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `productId` | `string` | 否 |  |
| `competitorId` | `string` | 否 |  |
| `ownershipKind` | `string` | 否 |  |
| `itemIds` | `string[]` | 否 |  |
| `question` | `string` | 否 |  |

**响应** `ApiResponse<TeardownAgentThreadOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `title` | `string` | 否 |  |
| `scopeProductId` | `string` | 否 |  |
| `scopeCompetitorId` | `string` | 否 |  |
| `scopeOwnershipKind` | `string` | 否 |  |
| `scopeItemIds` | `string[]` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |
| `messages` | `TeardownAgentMessageOut[]` | 否 |  |

#### `GET /api/v1/teardown/insights/threads/{thread_id}`

**AI 洞察 Agent 对话详情**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `thread_id` | path | `string` | 是 |  |

**响应** `ApiResponse<TeardownAgentThreadOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `title` | `string` | 否 |  |
| `scopeProductId` | `string` | 否 |  |
| `scopeCompetitorId` | `string` | 否 |  |
| `scopeOwnershipKind` | `string` | 否 |  |
| `scopeItemIds` | `string[]` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |
| `messages` | `TeardownAgentMessageOut[]` | 否 |  |

#### `DELETE /api/v1/teardown/insights/threads/{thread_id}`

**删除 AI 洞察 Agent 对话（同时删消息与已存洞察）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `thread_id` | path | `string` | 是 |  |

**响应** `ApiResponse<OkOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `ok` | `boolean` | 否 |  |

#### `POST /api/v1/teardown/insights/threads/{thread_id}/messages`

**继续追问（入队生成回答）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `thread_id` | path | `string` | 是 |  |

**请求体** `TeardownAgentAskIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `question` | `string` | 是 |  |

**响应** `ApiResponse<TeardownAgentMessageOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `threadId` | `string` | 是 |  |
| `turnIndex` | `number` | 否 |  |
| `question` | `string` | 否 |  |
| `answer` | `string` | 否 |  |
| `status` | `"running" \| "succeeded" \| "failed"` | 否 |  |
| `errorMessage` | `string` | 否 |  |
| `model` | `string` | 否 |  |
| `cards` | `TeardownAgentCiteCardOut[]` | 否 |  |
| `badCites` | `string[]` | 否 |  |
| `warnings` | `string[]` | 否 |  |
| `steps` | `TeardownAgentStepOut[]` | 否 |  |
| `llmCalls` | `number` | 否 |  |
| `usage` | `TeardownAgentUsageOut` | 否 |  |
| `durationMs` | `number` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `finishedAt` | `string \| null` | 否 |  |

#### `POST /api/v1/teardown/items/{item_id}/reports`

**发起拆解**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `item_id` | path | `string` | 是 |  |

**请求体** `CreateReportIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `templateId` | `string \| null` | 否 |  |

**响应** `ApiResponse<ReportOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `itemId` | `string` | 是 |  |
| `templateId` | `string` | 是 |  |
| `templateRevision` | `number` | 否 |  |
| `templateName` | `string` | 否 |  |
| `templateSnapshot` | `TeardownTemplateSpecOut` | 是 |  |
| `status` | `"queued" \| "running" \| "succeeded" \| "failed"` | 是 |  |
| `stage` | `string` | 是 |  |
| `errorMessage` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `models` | `string` | 否 |  |
| `usage` | `number \| null` | 否 |  |
| `contractDigest` | `string` | 否 |  |
| `usageDetail` | `TeardownReportUsageOut \| null` | 否 |  |
| `progressPct` | `number` | 否 |  |
| `shotsDone` | `number` | 否 |  |
| `shotsTotal` | `number` | 否 |  |
| `result` | `ReportResultOut \| null` | 否 |  |
| `warnings` | `string[]` | 否 |  |

#### `GET /api/v1/teardown/items/{item_id}/reports`

**某条创意视频的报告列表**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `item_id` | path | `string` | 是 |  |

**响应** `ApiResponse<ReportOut[]>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `[].id` | `string` | 是 |  |
| `[].itemId` | `string` | 是 |  |
| `[].templateId` | `string` | 是 |  |
| `[].templateRevision` | `number` | 否 |  |
| `[].templateName` | `string` | 否 |  |
| `[].templateSnapshot` | `TeardownTemplateSpecOut` | 是 |  |
| `[].status` | `"queued" \| "running" \| "succeeded" \| "failed"` | 是 |  |
| `[].stage` | `string` | 是 |  |
| `[].errorMessage` | `string` | 否 |  |
| `[].createdAt` | `string` | 是 |  |
| `[].finishedAt` | `string \| null` | 否 |  |
| `[].models` | `string` | 否 |  |
| `[].usage` | `number \| null` | 否 |  |
| `[].contractDigest` | `string` | 否 |  |
| `[].usageDetail` | `TeardownReportUsageOut \| null` | 否 |  |
| `[].progressPct` | `number` | 否 |  |
| `[].shotsDone` | `number` | 否 |  |
| `[].shotsTotal` | `number` | 否 |  |
| `[].result` | `ReportResultOut \| null` | 否 |  |
| `[].warnings` | `string[]` | 否 |  |

#### `GET /api/v1/teardown/jobs`

**拆解任务进度列表（排队 / 拆解中 / 失败）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `status` | query | `string` | 否 |  |
| `limit` | query | `number` | 否 |  |

**响应** `ApiResponse<TeardownJobListOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `TeardownJobOut[]` | 否 |  |
| `counts` | `Record<string, number>` | 否 |  |

#### `GET /api/v1/teardown/jobs/{report_id}`

**单个拆解任务进度**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `report_id` | path | `string` | 是 |  |

**响应** `ApiResponse<TeardownJobOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `itemId` | `string` | 是 |  |
| `kind` | `string` | 否 |  |
| `batchId` | `string` | 否 |  |
| `videoId` | `string` | 否 |  |
| `title` | `string` | 否 |  |
| `status` | `string` | 是 |  |
| `stage` | `string` | 否 |  |
| `progressPct` | `number` | 否 |  |
| `shotsDone` | `number` | 否 |  |
| `shotsTotal` | `number` | 否 |  |
| `errorMessage` | `string` | 否 |  |
| `templateId` | `string` | 否 |  |
| `templateName` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |
| `finishedAt` | `string \| null` | 否 |  |

#### `GET /api/v1/teardown/lan-address`

**手机看片局域网地址**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `path` | query | `string` | 否 |  |

**响应** `ApiResponse<TeardownLanAddressOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `url` | `string` | 否 |  |
| `candidates` | `string[]` | 否 |  |

#### `GET /api/v1/teardown/limits`

**拆解上传 / 时长 / 柚柚兔原片上限配置**

**响应** `ApiResponse<TeardownLimitsOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `maxUploadMb` | `number` | 否 |  |
| `maxUploadBytes` | `number` | 否 |  |
| `maxDurationSec` | `number` | 否 |  |
| `youyouMaxOriginalMb` | `number` | 否 |  |
| `youyouMaxBytes` | `number` | 否 |  |
| `youyouMaxDurationSec` | `number` | 否 |  |
| `uploadPartMb` | `number` | 否 |  |
| `uploadPartBytes` | `number` | 否 |  |
| `uploadSessionTtlHours` | `number` | 否 |  |

#### `PUT /api/v1/teardown/llm-debug/features/{feature}`

**LLM 配置页：保存创意拆解某项功能的生产配置**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `feature` | path | `string` | 是 |  |

**请求体** `TeardownLlmSettingsIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `model` | `string` | 否 |  |
| `fallbackModel` | `string` | 否 |  |
| `systemPrompt` | `string` | 是 |  |
| `userPromptTemplate` | `string` | 是 |  |
| `temperature` | `number` | 否 |  |
| `maxTokens` | `number` | 否 |  |
| `concurrency` | `number` | 否 |  |

**响应** `ApiResponse<TeardownLlmFeatureOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `key` | `string` | 是 |  |
| `label` | `string` | 是 |  |
| `group` | `string` | 否 |  |
| `description` | `string` | 否 |  |
| `requiresImage` | `boolean` | 否 |  |
| `defaultSystemPrompt` | `string` | 是 |  |
| `defaultUserPromptTemplate` | `string` | 是 |  |
| `placeholders` | `string[]` | 否 |  |
| `placeholderDocs` | `TeardownLlmPlaceholderOut[]` | 否 |  |
| `defaultTemperature` | `number` | 是 |  |
| `defaultMaxTokens` | `number` | 是 |  |
| `defaultConcurrency` | `number` | 否 |  |
| `model` | `string` | 否 |  |
| `fallbackModel` | `string` | 否 |  |
| `systemPrompt` | `string` | 是 |  |
| `userPromptTemplate` | `string` | 是 |  |
| `temperature` | `number` | 是 |  |
| `maxTokens` | `number` | 是 |  |
| `concurrency` | `number` | 否 |  |
| `customized` | `boolean` | 否 |  |

#### `GET /api/v1/teardown/llm-debug/options`

**LLM 配置页：创意拆解各功能的 LLM 配置与可调试样例**

**响应** `ApiResponse<TeardownLlmDebugOptionsOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `features` | `TeardownLlmFeatureOut[]` | 否 |  |
| `reports` | `TeardownLlmDebugSampleReportOut[]` | 否 |  |
| `templates` | `TeardownLlmDebugSampleTemplateOut[]` | 否 |  |
| `scripts` | `TeardownLlmDebugSampleScriptOut[]` | 否 |  |

#### `POST /api/v1/teardown/llm-debug/run`

**LLM 配置页：用样例运行一次创意拆解某项功能（不创建任务、不改生产配置）**

**请求体** `TeardownLlmDebugIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `feature` | `string` | 是 |  |
| `model` | `string` | 否 |  |
| `systemPrompt` | `string` | 是 |  |
| `userPromptTemplate` | `string` | 是 |  |
| `temperature` | `number` | 否 |  |
| `maxTokens` | `number` | 否 |  |
| `lines` | `string[]` | 否 |  |
| `reportId` | `string` | 否 |  |
| `reportIds` | `string[]` | 否 |  |
| `shotIndex` | `number \| null` | 否 |  |
| `imageBase64` | `string` | 否 |  |
| `transcript` | `string` | 否 |  |
| `templateId` | `string` | 否 |  |
| `durationSec` | `number \| null` | 否 |  |
| `itemTitle` | `string` | 否 |  |
| `shotsJson` | `string` | 否 |  |
| `leftReportId` | `string` | 否 |  |
| `rightReportId` | `string` | 否 |  |
| `leftTitle` | `string` | 否 |  |
| `rightTitle` | `string` | 否 |  |
| `leftResultJson` | `string` | 否 |  |
| `rightResultJson` | `string` | 否 |  |
| `statsJson` | `string` | 否 |  |
| `videosJson` | `string` | 否 |  |
| `brief` | `ScriptBriefIn \| null` | 否 |  |
| `scriptId` | `string` | 否 |  |
| `scriptJson` | `string` | 否 |  |
| `resultJson` | `string` | 否 |  |

**响应** `ApiResponse<TeardownLlmDebugOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `ok` | `boolean` | 是 |  |
| `error` | `string` | 否 |  |
| `feature` | `string` | 是 |  |
| `requestedModel` | `string` | 否 |  |
| `model` | `string` | 否 |  |
| `platformModel` | `string` | 否 |  |
| `systemPrompt` | `string` | 否 |  |
| `userPrompt` | `string` | 否 |  |
| `hasImage` | `boolean` | 否 |  |
| `rawOutput` | `string` | 否 |  |
| `parsed` | `Record<string, unknown>` | 否 |  |
| `finishReason` | `string` | 否 |  |
| `usage` | `TeardownLlmDebugUsageOut` | 否 |  |
| `latencyMs` | `number` | 否 |  |

#### `GET /api/v1/teardown/performance/data`

**表现分析数据集（口径聚合、排行、素材明细）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `threshold` | query | `number` | 否 |  |
| `basis` | query | `string` | 否 |  |
| `q` | query | `string` | 否 |  |
| `status` | query | `string` | 否 |  |
| `by` | query | `string` | 否 |  |
| `minSample` | query | `number` | 否 |  |
| `page` | query | `number` | 否 |  |
| `pageSize` | query | `number` | 否 |  |
| `duration` | query | `string` | 否 |  |
| `scope` | query | `string` | 否 |  |
| `productId` | query | `string` | 否 |  |
| `owner` | query | `string` | 否 |  |
| `brand` | query | `string` | 否 |  |
| `firstTag` | query | `string` | 否 |  |
| `midTag` | query | `string` | 否 |  |
| `lastTag` | query | `string` | 否 |  |

**响应** `ApiResponse<TeardownPerformanceDataOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `version` | `string` | 否 |  |
| `generatedAt` | `string` | 是 |  |
| `vocabVersion` | `string` | 否 |  |
| `dimensions` | `string[]` | 否 |  |
| `terms` | `string[][]` | 否 |  |
| `threshold` | `number` | 否 |  |
| `basis` | `string` | 否 |  |
| `stats` | `TeardownPerformanceStatsOut` | 否 |  |
| `groups` | `TeardownPerformanceGroupOut[]` | 否 |  |
| `curve` | `TeardownPerformanceCurvePointOut[]` | 否 |  |
| `outlook` | `TeardownPerformanceOutlookOut \| null` | 否 |  |
| `items` | `TeardownPerformanceItemOut[]` | 否 |  |
| `total` | `number` | 否 |  |
| `page` | `number` | 否 |  |
| `pageSize` | `number` | 否 |  |
| `facets` | `TeardownPerformanceFacetsOut` | 否 |  |
| `scanned` | `boolean` | 否 |  |
| `scannerVersion` | `string` | 否 |  |
| `scannedAt` | `string \| null` | 否 |  |
| `notices` | `string[]` | 否 |  |

#### `GET /api/v1/teardown/performance/group`

**表现排行：某个分组的素材明细**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `by` | query | `string` | 否 |  |
| `key` | query | `string` | 否 |  |
| `threshold` | query | `number` | 否 |  |
| `basis` | query | `string` | 否 |  |
| `duration` | query | `string` | 否 |  |
| `scope` | query | `string` | 否 |  |
| `productId` | query | `string` | 否 |  |
| `owner` | query | `string` | 否 |  |
| `brand` | query | `string` | 否 |  |
| `firstTag` | query | `string` | 否 |  |
| `midTag` | query | `string` | 否 |  |
| `lastTag` | query | `string` | 否 |  |

**响应** `ApiResponse<TeardownPerformanceGroupDetailOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `key` | `string` | 否 |  |
| `frame` | `string[]` | 否 |  |
| `stats` | `TeardownPerformanceStatsOut` | 否 |  |
| `items` | `TeardownPerformanceItemOut[]` | 否 |  |

#### `GET /api/v1/teardown/performance/item`

**表现分析：单条素材的完整复盘数据**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `itemId` | query | `string` | 是 |  |
| `threshold` | query | `number` | 否 |  |
| `basis` | query | `string` | 否 |  |

**响应** `ApiResponse<TeardownPerformanceItemOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `reportId` | `string` | 是 |  |
| `n` | `number` | 是 |  |
| `title` | `string` | 否 |  |
| `vid` | `string` | 否 |  |
| `productId` | `string` | 否 |  |
| `product` | `string` | 否 |  |
| `owner` | `string` | 否 |  |
| `brand` | `string` | 否 |  |
| `period` | `string` | 否 |  |
| `source` | `string` | 否 |  |
| `duplicate` | `boolean` | 否 |  |
| `dur` | `number` | 否 |  |
| `cost` | `number \| null` | 否 |  |
| `pay` | `number \| null` | 否 |  |
| `net` | `number \| null` | 否 |  |
| `orders` | `number \| null` | 否 |  |
| `shows` | `number \| null` | 否 |  |
| `clicks` | `number \| null` | 否 |  |
| `roi` | `number \| null` | 否 |  |
| `status` | `string` | 否 |  |
| `frame` | `string[]` | 否 |  |
| `images` | `string[]` | 否 |  |
| `playbackUrl` | `string` | 否 |  |
| `shots` | `TeardownPerformanceShotOut[]` | 否 |  |
| `reportUpdatedAt` | `string \| null` | 否 |  |

#### `GET /api/v1/teardown/performance/methodology`

**表现分析口径与免责声明**

**响应** `ApiResponse<TeardownPerformanceMethodologyOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `version` | `string` | 否 |  |
| `title` | `string` | 否 |  |
| `sections` | `Record<string, string>[]` | 否 |  |
| `formulas` | `Record<string, string>[]` | 否 |  |
| `disclaimer` | `string` | 否 |  |
| `deferred` | `TeardownDeferredMetricOut[]` | 否 |  |
| `params` | `Record<string, unknown>` | 否 |  |

#### `GET /api/v1/teardown/performance/metrics`

**投放素材表现快照列表**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `videoId` | query | `string` | 否 |  |
| `source` | query | `string` | 否 |  |
| `periodStart` | query | `string` | 否 |  |
| `periodEnd` | query | `string` | 否 |  |
| `batchId` | query | `string` | 否 |  |
| `page` | query | `number` | 否 |  |
| `pageSize` | query | `number` | 否 |  |

**响应** `ApiResponse<TeardownMetricSnapshotListOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `TeardownMetricSnapshotOut[]` | 否 |  |
| `total` | `number` | 否 |  |
| `page` | `number` | 否 |  |
| `pageSize` | `number` | 否 |  |

#### `POST /api/v1/teardown/performance/metrics/import-excel`

**导入柚柚兔报表 Excel（原始 xlsx 字节流）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `X-File-Name` | header | `string` | 否 |  |
| `X-Period-Start` | header | `string` | 否 |  |
| `X-Period-End` | header | `string` | 否 |  |
| `X-Period` | header | `string` | 否 |  |
| `X-Include-Unspent` | header | `string` | 否 |  |

**响应** `ApiResponse<TeardownBatchDetailOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 否 |  |
| `source` | `string` | 否 |  |
| `status` | `string` | 否 |  |
| `parentBatchId` | `string` | 否 |  |
| `plan` | `Record<string, unknown>` | 否 |  |
| `sourceRows` | `number` | 否 |  |
| `excludedCount` | `number` | 否 |  |
| `invalidCount` | `number` | 否 |  |
| `itemCount` | `number` | 否 |  |
| `fileName` | `string` | 否 |  |
| `rawKey` | `string` | 否 |  |
| `sourceSha256` | `string` | 否 |  |
| `contractDigest` | `string` | 否 |  |
| `createdBy` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string \| null` | 否 |  |
| `summary` | `Record<string, number>` | 否 |  |
| `items` | `TeardownMetricBatchItemOut[]` | 否 |  |
| `excludedRows` | `TeardownMetricSnapshotOut[]` | 否 |  |
| `excludedTotal` | `number` | 否 |  |
| `events` | `TeardownBatchEventOut[]` | 否 |  |

#### `POST /api/v1/teardown/performance/metrics/match`

**重新匹配创意条目与投放快照**

**响应** `ApiResponse<TeardownMetricMatchOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `total` | `number` | 否 |  |
| `matched` | `number` | 否 |  |
| `manual` | `number` | 否 |  |
| `unmatched` | `number` | 否 |  |

#### `GET /api/v1/teardown/performance/metrics/methodology`

**投放数据口径与暂缓项说明**

**响应** `ApiResponse<TeardownMetricMethodologyOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `version` | `string` | 否 |  |
| `sources` | `Record<string, string>[]` | 否 |  |
| `metrics` | `TeardownMetricDefinitionOut[]` | 否 |  |
| `deferred` | `TeardownDeferredMetricOut[]` | 否 |  |
| `notes` | `string[]` | 否 |  |

#### `POST /api/v1/teardown/performance/metrics/pull-yyt`

**从柚柚兔素材接口拉取投放表现快照**

**请求体** `TeardownMetricPullYytIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `startDate` | `string` | 是 |  |
| `endDate` | `string` | 是 |  |
| `authorType` | `number` | 否 |  |
| `authorId` | `string` | 是 |  |
| `refresh` | `boolean` | 否 |  |

**响应** `ApiResponse<TeardownMetricPullYytOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `pulled` | `number` | 否 |  |
| `created` | `number` | 否 |  |
| `updated` | `number` | 否 |  |
| `removed` | `number` | 否 |  |
| `authorType` | `number` | 否 |  |
| `authorId` | `string` | 否 |  |
| `authorName` | `string` | 否 |  |
| `periodStart` | `string` | 否 |  |
| `periodEnd` | `string` | 否 |  |
| `matched` | `number` | 否 |  |
| `manual` | `number` | 否 |  |
| `unmatched` | `number` | 否 |  |

#### `GET /api/v1/teardown/performance/metrics/template.xlsx`

**下载柚柚兔投放数据导入模板（xlsx）**

**响应** `ApiResponse<unknown>`（前端取 `res.data`）

#### `GET /api/v1/teardown/performance/pivot`

**元素透视矩阵**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `duration` | query | `string` | 否 |  |
| `scope` | query | `string` | 否 |  |
| `productId` | query | `string` | 否 |  |
| `owner` | query | `string` | 否 |  |
| `brand` | query | `string` | 否 |  |
| `firstTag` | query | `string` | 否 |  |
| `midTag` | query | `string` | 否 |  |
| `lastTag` | query | `string` | 否 |  |
| `rowDim` | query | `number` | 否 |  |
| `colDim` | query | `number` | 否 |  |
| `mode` | query | `string` | 否 |  |
| `metric` | query | `string` | 否 |  |
| `threshold` | query | `number` | 否 |  |
| `basis` | query | `string` | 否 |  |
| `minCount` | query | `number` | 否 |  |
| `reviewedOnly` | query | `boolean` | 否 |  |
| `whereDim` | query | `number` | 否 |  |
| `whereTerm` | query | `string` | 否 |  |
| `range` | query | `string` | 否 |  |
| `fromSec` | query | `number` | 否 |  |
| `toSec` | query | `number` | 否 |  |

**响应** `ApiResponse<TeardownPerformancePivotOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `dimensions` | `string[]` | 否 |  |
| `rowDim` | `number` | 否 |  |
| `colDim` | `number` | 否 |  |
| `rowName` | `string` | 否 |  |
| `colName` | `string` | 否 |  |
| `rows` | `string[]` | 否 |  |
| `cols` | `string[]` | 否 |  |
| `cells` | `TeardownPerformancePivotCellOut[]` | 否 |  |
| `rowTotals` | `TeardownPerformancePivotCellOut[]` | 否 |  |
| `totalShots` | `number` | 否 |  |
| `seen` | `number` | 否 |  |
| `reviewCount` | `number` | 否 |  |
| `minCount` | `number` | 否 |  |
| `mode` | `string` | 否 |  |
| `metric` | `string` | 否 |  |
| `threshold` | `number` | 否 |  |
| `basis` | `string` | 否 |  |
| `periodRange` | `string` | 否 |  |
| `dimTerms` | `string[][]` | 否 |  |

#### `GET /api/v1/teardown/performance/pivot/cell`

**元素透视：某个格子的命中素材与镜头**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `row` | query | `string` | 是 |  |
| `col` | query | `string` | 是 |  |
| `limit` | query | `number` | 否 |  |
| `duration` | query | `string` | 否 |  |
| `scope` | query | `string` | 否 |  |
| `productId` | query | `string` | 否 |  |
| `owner` | query | `string` | 否 |  |
| `brand` | query | `string` | 否 |  |
| `firstTag` | query | `string` | 否 |  |
| `midTag` | query | `string` | 否 |  |
| `lastTag` | query | `string` | 否 |  |
| `rowDim` | query | `number` | 否 |  |
| `colDim` | query | `number` | 否 |  |
| `mode` | query | `string` | 否 |  |
| `metric` | query | `string` | 否 |  |
| `threshold` | query | `number` | 否 |  |
| `basis` | query | `string` | 否 |  |
| `minCount` | query | `number` | 否 |  |
| `reviewedOnly` | query | `boolean` | 否 |  |
| `whereDim` | query | `number` | 否 |  |
| `whereTerm` | query | `string` | 否 |  |
| `range` | query | `string` | 否 |  |
| `fromSec` | query | `number` | 否 |  |
| `toSec` | query | `number` | 否 |  |

**响应** `ApiResponse<TeardownPerformancePivotDetailOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `r` | `string` | 是 |  |
| `c` | `string` | 是 |  |
| `metrics` | `TeardownPerformanceStatsOut` | 否 |  |
| `events` | `number` | 否 |  |
| `length` | `number` | 否 |  |
| `items` | `TeardownPerformancePivotHitOut[]` | 否 |  |

#### `GET /api/v1/teardown/performance/reuse`

**疑似复用：相似片段对（两段原片对照）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `basis` | query | `string` | 否 |  |
| `duration` | query | `string` | 否 |  |
| `scope` | query | `string` | 否 |  |
| `productId` | query | `string` | 否 |  |
| `owner` | query | `string` | 否 |  |
| `brand` | query | `string` | 否 |  |
| `firstTag` | query | `string` | 否 |  |
| `midTag` | query | `string` | 否 |  |
| `lastTag` | query | `string` | 否 |  |

**响应** `ApiResponse<TeardownPerformanceReuseListOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `scanned` | `boolean` | 否 |  |
| `scannerVersion` | `string` | 否 |  |
| `scannedAt` | `string \| null` | 否 |  |
| `items` | `TeardownPerformanceReuseOut[]` | 否 |  |
| `total` | `number` | 否 |  |

#### `POST /api/v1/teardown/performance/review`

**元素复核（追加版本，rev 乐观锁；需管理权限）**

**请求体** `TeardownPerformanceReviewIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `reportId` | `string` | 是 |  |
| `shotIndex` | `number` | 是 |  |
| `version` | `string` | 是 |  |
| `rev` | `number` | 是 |  |
| `values` | `unknown[]` | 是 |  |
| `note` | `string` | 否 |  |

**响应** `ApiResponse<TeardownPerformanceReviewOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 否 |  |
| `reportId` | `string` | 是 |  |
| `shotIndex` | `number` | 是 |  |
| `elementVersion` | `string` | 否 |  |
| `rev` | `number` | 是 |  |
| `values` | `unknown[]` | 否 |  |
| `note` | `string` | 否 |  |
| `createdBy` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |

#### `GET /api/v1/teardown/performance/reviews`

**元素复核历史**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `reportId` | query | `string` | 是 |  |
| `shotIndex` | query | `number` | 是 |  |
| `version` | query | `string` | 否 |  |

**响应** `ApiResponse<TeardownPerformanceReviewListOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `TeardownPerformanceReviewOut[]` | 否 |  |
| `latestRev` | `number` | 否 |  |

#### `POST /api/v1/teardown/performance/similarity/scan`

**发起相似片段近似扫描（关键帧 + 口播，后台任务；需管理权限）**

**响应** `ApiResponse<TeardownPerformanceScanOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `queued` | `boolean` | 否 |  |
| `scanned` | `boolean` | 否 |  |
| `items` | `number` | 否 |  |
| `matches` | `number` | 否 |  |
| `scannerVersion` | `string` | 否 |  |
| `scannedAt` | `string \| null` | 否 |  |
| `note` | `string` | 否 |  |

#### `GET /api/v1/teardown/performance/vocab`

**九维元素词表（选项与关键词）**

**响应** `ApiResponse<TeardownPerformanceVocabOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `dimensions` | `string[]` | 否 |  |
| `derivedDimensions` | `string[]` | 否 |  |
| `options` | `string[][]` | 否 |  |
| `terms` | `string[][]` | 否 |  |
| `points` | `TeardownPerformanceKeywordOut[]` | 否 |  |
| `speech` | `TeardownPerformanceKeywordOut[]` | 否 |  |
| `version` | `string` | 否 |  |
| `isDefault` | `boolean` | 否 |  |

#### `PUT /api/v1/teardown/performance/vocab`

**保存九维元素词表（选项 / 关键词，需管理权限）**

**请求体** `TeardownPerformanceVocabIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `options` | `string[][] \| null` | 否 |  |
| `points` | `TeardownPerformanceKeywordOut[] \| null` | 否 |  |
| `speech` | `TeardownPerformanceKeywordOut[] \| null` | 否 |  |
| `reset` | `boolean` | 否 |  |

**响应** `ApiResponse<TeardownPerformanceVocabOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `dimensions` | `string[]` | 否 |  |
| `derivedDimensions` | `string[]` | 否 |  |
| `options` | `string[][]` | 否 |  |
| `terms` | `string[][]` | 否 |  |
| `points` | `TeardownPerformanceKeywordOut[]` | 否 |  |
| `speech` | `TeardownPerformanceKeywordOut[]` | 否 |  |
| `version` | `string` | 否 |  |
| `isDefault` | `boolean` | 否 |  |

#### `GET /api/v1/teardown/products`

**产品列表（含创意数）**

**响应** `ApiResponse<TeardownProductWithCountOut[]>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `[].id` | `string` | 是 |  |
| `[].name` | `string` | 是 |  |
| `[].note` | `string` | 否 |  |
| `[].creativeCount` | `number` | 否 |  |

#### `POST /api/v1/teardown/products`

**新建产品**

**请求体** `TeardownProductIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 否 |  |
| `note` | `string` | 否 |  |

**响应** `ApiResponse<TeardownProductOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `note` | `string` | 否 |  |

#### `PUT /api/v1/teardown/products/{product_id}`

**编辑产品**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `product_id` | path | `string` | 是 |  |

**请求体** `TeardownProductUpdateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 否 |  |
| `note` | `string \| null` | 否 |  |

**响应** `ApiResponse<TeardownProductOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `note` | `string` | 否 |  |

#### `DELETE /api/v1/teardown/products/{product_id}`

**删除产品**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `product_id` | path | `string` | 是 |  |

**响应** `ApiResponse<OkOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `ok` | `boolean` | 否 |  |

#### `POST /api/v1/teardown/products/{product_id}/collect`

**收录创意到产品**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `product_id` | path | `string` | 是 |  |

**请求体** `TeardownCollectIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `creativeIds` | `string[]` | 否 |  |

**响应** `ApiResponse<TeardownUpdatedOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `updated` | `number` | 否 |  |

#### `GET /api/v1/teardown/remake-items`

**翻拍片单列表**

**响应** `ApiResponse<TeardownRemakeItemOut[]>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `[].creativeItemId` | `string` | 是 |  |
| `[].title` | `string` | 否 |  |
| `[].durationSec` | `number` | 否 |  |
| `[].sourceLabel` | `string` | 否 |  |
| `[].productName` | `string` | 否 |  |
| `[].competitorName` | `string` | 否 |  |
| `[].addedAt` | `string` | 是 |  |
| `[].hasReport` | `boolean` | 否 |  |
| `[].reportId` | `string \| null` | 否 |  |
| `[].coverSeed` | `string` | 否 |  |
| `[].coverUrl` | `string` | 否 |  |

#### `POST /api/v1/teardown/remake-items`

**加入翻拍片单**

**请求体** `TeardownRemakeAddIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `creativeIds` | `string[]` | 否 |  |

**响应** `ApiResponse<TeardownRemakeAddOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `added` | `number` | 否 |  |
| `already` | `number` | 否 |  |

#### `DELETE /api/v1/teardown/remake-items/{creative_item_id}`

**移出翻拍片单**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `creative_item_id` | path | `string` | 是 |  |

**响应** `ApiResponse<OkOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `ok` | `boolean` | 否 |  |

#### `POST /api/v1/teardown/reports/batch`

**批量开始拆解（跳过不可用视频）**

**请求体** `TeardownBatchReportIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `itemIds` | `string[]` | 否 |  |
| `templateId` | `string` | 否 |  |

**响应** `ApiResponse<TeardownBatchReportOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `created` | `ReportOut[]` | 否 |  |
| `skipped` | `TeardownBatchSkippedOut[]` | 否 |  |

#### `GET /api/v1/teardown/reports/{report_id}`

**拆解报告状态与结果**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `report_id` | path | `string` | 是 |  |

**响应** `ApiResponse<ReportOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `itemId` | `string` | 是 |  |
| `templateId` | `string` | 是 |  |
| `templateRevision` | `number` | 否 |  |
| `templateName` | `string` | 否 |  |
| `templateSnapshot` | `TeardownTemplateSpecOut` | 是 |  |
| `status` | `"queued" \| "running" \| "succeeded" \| "failed"` | 是 |  |
| `stage` | `string` | 是 |  |
| `errorMessage` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `models` | `string` | 否 |  |
| `usage` | `number \| null` | 否 |  |
| `contractDigest` | `string` | 否 |  |
| `usageDetail` | `TeardownReportUsageOut \| null` | 否 |  |
| `progressPct` | `number` | 否 |  |
| `shotsDone` | `number` | 否 |  |
| `shotsTotal` | `number` | 否 |  |
| `result` | `ReportResultOut \| null` | 否 |  |
| `warnings` | `string[]` | 否 |  |

#### `GET /api/v1/teardown/reports/{report_id}/evidence`

**拆解报告证据包（逐镜头多帧拼图、词级时间、语速与停顿）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `report_id` | path | `string` | 是 |  |

**响应** `ApiResponse<TeardownReportEvidenceOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `reportId` | `string` | 是 |  |
| `available` | `boolean` | 否 |  |
| `version` | `number` | 否 |  |
| `video` | `Record<string, unknown>` | 否 |  |
| `asr` | `Record<string, unknown>` | 否 |  |
| `shots` | `Record<string, unknown>[]` | 否 |  |
| `updatedAt` | `string \| null` | 否 |  |

#### `GET /api/v1/teardown/reports/{report_id}/export.xlsx`

**导出单报告四表 Excel（xlsx）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `report_id` | path | `string` | 是 |  |

**响应** `ApiResponse<unknown>`（前端取 `res.data`）

#### `GET /api/v1/teardown/reports/{report_id}/feedback`

**拆解报告反馈：点赞/点踩与评价列表**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `report_id` | path | `string` | 是 |  |

**响应** `ApiResponse<ReportFeedbackListOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `ReportFeedbackOut[]` | 否 |  |
| `total` | `number` | 否 |  |
| `likeTotal` | `number` | 否 |  |

#### `PUT /api/v1/teardown/reports/{report_id}/feedback`

**点踩这份拆解结果并写评价（选填，可修改）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `report_id` | path | `string` | 是 |  |

**请求体** `ReportFeedbackIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `kind` | `string` | 否 | like=点赞，dislike=点踩 |
| `comment` | `string` | 否 | 评价文字（选填，最多 1000 字；仅点踩可填） |

**响应** `ApiResponse<ReportFeedbackListOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `ReportFeedbackOut[]` | 否 |  |
| `total` | `number` | 否 |  |
| `likeTotal` | `number` | 否 |  |

#### `DELETE /api/v1/teardown/reports/{report_id}/feedback`

**取消本人对这份拆解结果的点踩与评价**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `report_id` | path | `string` | 是 |  |

**响应** `ApiResponse<ReportFeedbackListOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `ReportFeedbackOut[]` | 否 |  |
| `total` | `number` | 否 |  |
| `likeTotal` | `number` | 否 |  |

#### `GET /api/v1/teardown/reports/{report_id}/mixcut-draft`

**从拆解报告生成混剪框架草稿（只读，不落库）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `report_id` | path | `string` | 是 |  |

**响应** `ApiResponse<TeardownMixcutDraftOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 是 |  |
| `sourceReportId` | `string` | 是 |  |
| `sourceItemId` | `string` | 否 |  |
| `sourceTitle` | `string` | 否 |  |
| `sourceDurationSec` | `number` | 否 |  |
| `segments` | `TeardownMixcutDraftSegmentOut[]` | 否 |  |
| `limits` | `MixcutDraftLimitsOut` | 否 |  |

#### `GET /api/v1/teardown/reports/{report_id}/originals`

**报告的 AI 原值（人工修订前）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `report_id` | path | `string` | 是 |  |

**响应** `ApiResponse<TeardownReportOriginalsOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `videoFields` | `Record<string, TeardownOriginalVideoFieldOut>` | 否 |  |
| `shots` | `Record<string, TeardownOriginalShotOut>` | 否 |  |
| `videoTags` | `Record<string, TagRefOut[]>` | 否 |  |
| `shotFunctionTags` | `Record<string, TagRefOut[]>` | 否 |  |
| `segments` | `Record<string, TeardownOriginalSegmentOut>` | 否 |  |

#### `GET /api/v1/teardown/reports/{report_id}/raw`

**拆解报告原始档案（脱敏只读）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `report_id` | path | `string` | 是 |  |

**响应** `ApiResponse<TeardownReportRawOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `reportId` | `string` | 是 |  |
| `itemId` | `string` | 否 |  |
| `itemTitle` | `string` | 否 |  |
| `templateId` | `string` | 否 |  |
| `templateRevision` | `number` | 否 |  |
| `templateName` | `string` | 否 |  |
| `templateSnapshot` | `Record<string, unknown>` | 否 |  |
| `templateDigest` | `string` | 否 |  |
| `contractDigest` | `string` | 否 |  |
| `status` | `string` | 否 |  |
| `stage` | `string` | 否 |  |
| `errorMessage` | `string` | 否 |  |
| `models` | `string` | 否 |  |
| `usage` | `number \| null` | 否 |  |
| `usageDetail` | `unknown` | 否 |  |
| `warnings` | `string[]` | 否 |  |
| `createdAt` | `string \| null` | 否 |  |
| `startedAt` | `string \| null` | 否 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `result` | `unknown` | 否 |  |
| `originals` | `TeardownReportRawOriginalOut[]` | 否 |  |
| `source` | `TeardownReportRawSourceOut \| null` | 否 |  |
| `batch` | `TeardownReportRawBatchOut \| null` | 否 |  |
| `truncated` | `boolean` | 否 |  |

#### `POST /api/v1/teardown/reports/{report_id}/resplit`

**重新拆解单个镜头（按 1–4 个断点拆成 2–5 个镜头，只重跑新镜头与综合）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `report_id` | path | `string` | 是 |  |

**请求体** `TeardownReportResplitIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `shotId` | `string` | 是 |  |
| `breakpoints` | `number[]` | 否 |  |

**响应** `ApiResponse<ReportOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `itemId` | `string` | 是 |  |
| `templateId` | `string` | 是 |  |
| `templateRevision` | `number` | 否 |  |
| `templateName` | `string` | 否 |  |
| `templateSnapshot` | `TeardownTemplateSpecOut` | 是 |  |
| `status` | `"queued" \| "running" \| "succeeded" \| "failed"` | 是 |  |
| `stage` | `string` | 是 |  |
| `errorMessage` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `models` | `string` | 否 |  |
| `usage` | `number \| null` | 否 |  |
| `contractDigest` | `string` | 否 |  |
| `usageDetail` | `TeardownReportUsageOut \| null` | 否 |  |
| `progressPct` | `number` | 否 |  |
| `shotsDone` | `number` | 否 |  |
| `shotsTotal` | `number` | 否 |  |
| `result` | `ReportResultOut \| null` | 否 |  |
| `warnings` | `string[]` | 否 |  |

#### `POST /api/v1/teardown/reports/{report_id}/restore`

**恢复 AI 原值（字段 / 镜头 / 标签 / 段落）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `report_id` | path | `string` | 是 |  |

**请求体** `TeardownReportRestoreIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `videoFields` | `string[]` | 否 |  |
| `shots` | `TeardownReportRestoreShotIn[]` | 否 |  |
| `videoTags` | `string[]` | 否 |  |
| `shotFunctionTags` | `number[]` | 否 |  |
| `segments` | `number[]` | 否 |  |

**响应** `ApiResponse<ReportOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `itemId` | `string` | 是 |  |
| `templateId` | `string` | 是 |  |
| `templateRevision` | `number` | 否 |  |
| `templateName` | `string` | 否 |  |
| `templateSnapshot` | `TeardownTemplateSpecOut` | 是 |  |
| `status` | `"queued" \| "running" \| "succeeded" \| "failed"` | 是 |  |
| `stage` | `string` | 是 |  |
| `errorMessage` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `models` | `string` | 否 |  |
| `usage` | `number \| null` | 否 |  |
| `contractDigest` | `string` | 否 |  |
| `usageDetail` | `TeardownReportUsageOut \| null` | 否 |  |
| `progressPct` | `number` | 否 |  |
| `shotsDone` | `number` | 否 |  |
| `shotsTotal` | `number` | 否 |  |
| `result` | `ReportResultOut \| null` | 否 |  |
| `warnings` | `string[]` | 否 |  |

#### `POST /api/v1/teardown/reports/{report_id}/resume`

**继续拆解（复用已完成阶段与镜头，仅失败报告可用）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `report_id` | path | `string` | 是 |  |

**响应** `ApiResponse<ReportOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `itemId` | `string` | 是 |  |
| `templateId` | `string` | 是 |  |
| `templateRevision` | `number` | 否 |  |
| `templateName` | `string` | 否 |  |
| `templateSnapshot` | `TeardownTemplateSpecOut` | 是 |  |
| `status` | `"queued" \| "running" \| "succeeded" \| "failed"` | 是 |  |
| `stage` | `string` | 是 |  |
| `errorMessage` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `models` | `string` | 否 |  |
| `usage` | `number \| null` | 否 |  |
| `contractDigest` | `string` | 否 |  |
| `usageDetail` | `TeardownReportUsageOut \| null` | 否 |  |
| `progressPct` | `number` | 否 |  |
| `shotsDone` | `number` | 否 |  |
| `shotsTotal` | `number` | 否 |  |
| `result` | `ReportResultOut \| null` | 否 |  |
| `warnings` | `string[]` | 否 |  |

#### `POST /api/v1/teardown/reports/{report_id}/retry-failed-shots`

**补跑失败镜头（只重跑 vision_failed 镜头并重算综合，原地更新已完成报告）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `report_id` | path | `string` | 是 |  |

**响应** `ApiResponse<ReportOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `itemId` | `string` | 是 |  |
| `templateId` | `string` | 是 |  |
| `templateRevision` | `number` | 否 |  |
| `templateName` | `string` | 否 |  |
| `templateSnapshot` | `TeardownTemplateSpecOut` | 是 |  |
| `status` | `"queued" \| "running" \| "succeeded" \| "failed"` | 是 |  |
| `stage` | `string` | 是 |  |
| `errorMessage` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `models` | `string` | 否 |  |
| `usage` | `number \| null` | 否 |  |
| `contractDigest` | `string` | 否 |  |
| `usageDetail` | `TeardownReportUsageOut \| null` | 否 |  |
| `progressPct` | `number` | 否 |  |
| `shotsDone` | `number` | 否 |  |
| `shotsTotal` | `number` | 否 |  |
| `result` | `ReportResultOut \| null` | 否 |  |
| `warnings` | `string[]` | 否 |  |

#### `PUT /api/v1/teardown/reports/{report_id}/revision`

**人工修订报告（整条字段 / 逐镜头字段 / 卖点举证 / 画面文字）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `report_id` | path | `string` | 是 |  |

**请求体** `TeardownReportRevisionIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `videoFields` | `TeardownReportRevisionVideoFieldIn[]` | 否 |  |
| `shots` | `TeardownReportRevisionShotIn[]` | 否 |  |

**响应** `ApiResponse<ReportOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `itemId` | `string` | 是 |  |
| `templateId` | `string` | 是 |  |
| `templateRevision` | `number` | 否 |  |
| `templateName` | `string` | 否 |  |
| `templateSnapshot` | `TeardownTemplateSpecOut` | 是 |  |
| `status` | `"queued" \| "running" \| "succeeded" \| "failed"` | 是 |  |
| `stage` | `string` | 是 |  |
| `errorMessage` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `models` | `string` | 否 |  |
| `usage` | `number \| null` | 否 |  |
| `contractDigest` | `string` | 否 |  |
| `usageDetail` | `TeardownReportUsageOut \| null` | 否 |  |
| `progressPct` | `number` | 否 |  |
| `shotsDone` | `number` | 否 |  |
| `shotsTotal` | `number` | 否 |  |
| `result` | `ReportResultOut \| null` | 否 |  |
| `warnings` | `string[]` | 否 |  |

#### `GET /api/v1/teardown/reports/{report_id}/scripts`

**该报告的脚本草稿列表（最新在前）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `report_id` | path | `string` | 是 |  |

**响应** `ApiResponse<TeardownScriptOut[]>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `[].id` | `string` | 是 |  |
| `[].reportId` | `string` | 是 |  |
| `[].itemId` | `string` | 是 |  |
| `[].brief` | `ScriptBriefIn` | 是 |  |
| `[].script` | `ScriptBodyIn` | 是 |  |
| `[].model` | `string` | 否 |  |
| `[].status` | `"queued" \| "running" \| "succeeded" \| "failed"` | 否 |  |
| `[].errorMessage` | `string` | 否 |  |
| `[].finishedAt` | `string \| null` | 否 |  |
| `[].templateKey` | `string` | 否 |  |
| `[].templateName` | `string` | 否 |  |
| `[].templateEditUrl` | `string` | 否 |  |
| `[].selectionStale` | `boolean` | 否 |  |
| `[].selectionError` | `string` | 否 |  |
| `[].updatedAt` | `string` | 是 |  |

#### `POST /api/v1/teardown/reports/{report_id}/scripts`

**生成同款脚本草稿**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `report_id` | path | `string` | 是 |  |

**请求体** `ScriptBriefIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `productName` | `string` | 否 |  |
| `sellingPoints` | `string` | 否 |  |
| `audience` | `string` | 否 |  |
| `extra` | `string` | 否 |  |
| `durationSec` | `number` | 否 |  |
| `shotIndices` | `number[]` | 否 | 复刻的连续镜头序号（1 起） |
| `shotIds` | `string[]` | 否 | 复刻的镜头稳定编号 |
| `insightNotes` | `string[]` | 否 |  |

**响应** `ApiResponse<TeardownScriptOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `reportId` | `string` | 是 |  |
| `itemId` | `string` | 是 |  |
| `brief` | `ScriptBriefIn` | 是 |  |
| `script` | `ScriptBodyIn` | 是 |  |
| `model` | `string` | 否 |  |
| `status` | `"queued" \| "running" \| "succeeded" \| "failed"` | 否 |  |
| `errorMessage` | `string` | 否 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `templateKey` | `string` | 否 |  |
| `templateName` | `string` | 否 |  |
| `templateEditUrl` | `string` | 否 |  |
| `selectionStale` | `boolean` | 否 |  |
| `selectionError` | `string` | 否 |  |
| `updatedAt` | `string` | 是 |  |

#### `PUT /api/v1/teardown/reports/{report_id}/tags`

**修改报告标签（整条 / 逐镜头 / 结构段落）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `report_id` | path | `string` | 是 |  |

**请求体** `ReportTagUpdateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `videoTags` | `VideoTagSelectionIn[] \| null` | 否 |  |
| `shotFunctionTags` | `ShotFunctionTagsIn[] \| null` | 否 |  |
| `segmentTags` | `SegmentTagIn[] \| null` | 否 |  |

**响应** `ApiResponse<ReportOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `itemId` | `string` | 是 |  |
| `templateId` | `string` | 是 |  |
| `templateRevision` | `number` | 否 |  |
| `templateName` | `string` | 否 |  |
| `templateSnapshot` | `TeardownTemplateSpecOut` | 是 |  |
| `status` | `"queued" \| "running" \| "succeeded" \| "failed"` | 是 |  |
| `stage` | `string` | 是 |  |
| `errorMessage` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `models` | `string` | 否 |  |
| `usage` | `number \| null` | 否 |  |
| `contractDigest` | `string` | 否 |  |
| `usageDetail` | `TeardownReportUsageOut \| null` | 否 |  |
| `progressPct` | `number` | 否 |  |
| `shotsDone` | `number` | 否 |  |
| `shotsTotal` | `number` | 否 |  |
| `result` | `ReportResultOut \| null` | 否 |  |
| `warnings` | `string[]` | 否 |  |

#### `GET /api/v1/teardown/review-orders`

**审稿队列（只收卡审已通过版本）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `only` | query | `"all" | "pending" | "recheck"` | 否 | 全部 / 待审（含审阅中）/ 复审 |
| `scriptId` | query | `string` | 否 |  |
| `versionId` | query | `string` | 否 |  |
| `page` | query | `number` | 否 |  |
| `pageSize` | query | `number` | 否 |  |

**响应** `ApiResponse<ReviewOrderListOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `ReviewOrderSummaryOut[]` | 否 |  |
| `total` | `number` | 否 |  |
| `page` | `number` | 否 |  |
| `pageSize` | `number` | 否 |  |
| `counts` | `ReviewOrderCountsOut` | 否 |  |

#### `GET /api/v1/teardown/review-orders/{review_id}`

**审稿单详情**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `review_id` | path | `string` | 是 |  |

**响应** `ApiResponse<ReviewOrderDetailOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `code` | `string` | 是 |  |
| `scriptId` | `string` | 是 |  |
| `scriptTitle` | `string` | 否 |  |
| `versionId` | `string` | 是 |  |
| `versionNo` | `number` | 否 |  |
| `qId` | `string` | 否 |  |
| `qCode` | `string` | 否 |  |
| `frameworkCode` | `string` | 否 |  |
| `roundNo` | `number` | 否 |  |
| `status` | `string` | 否 |  |
| `assigneeId` | `string` | 否 |  |
| `assigneeName` | `string` | 否 |  |
| `submittedBy` | `string` | 否 |  |
| `submittedByName` | `string` | 否 |  |
| `submittedAt` | `string \| null` | 否 |  |
| `firstOpenedAt` | `string \| null` | 否 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `summaryNote` | `string` | 否 |  |
| `commentCount` | `number` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |
| `gates` | `ReviewGatesOut` | 否 |  |
| `checklist` | `ReviewChecklistOut` | 否 |  |
| `version` | `ContentScriptVersionOut \| null` | 否 |  |
| `comments` | `ReviewCommentOut[]` | 否 |  |
| `history` | `ReviewOrderSummaryOut[]` | 否 |  |

#### `POST /api/v1/teardown/review-orders/{review_id}/claim`

**认领审稿单（未认领时也可在首次勾选/批注时自动认领）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `review_id` | path | `string` | 是 |  |

**响应** `ApiResponse<ReviewOrderDetailOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `code` | `string` | 是 |  |
| `scriptId` | `string` | 是 |  |
| `scriptTitle` | `string` | 否 |  |
| `versionId` | `string` | 是 |  |
| `versionNo` | `number` | 否 |  |
| `qId` | `string` | 否 |  |
| `qCode` | `string` | 否 |  |
| `frameworkCode` | `string` | 否 |  |
| `roundNo` | `number` | 否 |  |
| `status` | `string` | 否 |  |
| `assigneeId` | `string` | 否 |  |
| `assigneeName` | `string` | 否 |  |
| `submittedBy` | `string` | 否 |  |
| `submittedByName` | `string` | 否 |  |
| `submittedAt` | `string \| null` | 否 |  |
| `firstOpenedAt` | `string \| null` | 否 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `summaryNote` | `string` | 否 |  |
| `commentCount` | `number` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |
| `gates` | `ReviewGatesOut` | 否 |  |
| `checklist` | `ReviewChecklistOut` | 否 |  |
| `version` | `ContentScriptVersionOut \| null` | 否 |  |
| `comments` | `ReviewCommentOut[]` | 否 |  |
| `history` | `ReviewOrderSummaryOut[]` | 否 |  |

#### `POST /api/v1/teardown/review-orders/{review_id}/comments`

**新增审稿批注（段+字段或案例/框架）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `review_id` | path | `string` | 是 |  |

**请求体** `ReviewCommentIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `segmentKey` | `string` | 否 |  |
| `field` | `"voiceover" \| "visual" \| "subtitle" \| "case" \| "framework"` | 是 |  |
| `issue` | `string` | 是 |  |
| `suggestion` | `string` | 否 |  |

**响应** `ApiResponse<ReviewOrderDetailOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `code` | `string` | 是 |  |
| `scriptId` | `string` | 是 |  |
| `scriptTitle` | `string` | 否 |  |
| `versionId` | `string` | 是 |  |
| `versionNo` | `number` | 否 |  |
| `qId` | `string` | 否 |  |
| `qCode` | `string` | 否 |  |
| `frameworkCode` | `string` | 否 |  |
| `roundNo` | `number` | 否 |  |
| `status` | `string` | 否 |  |
| `assigneeId` | `string` | 否 |  |
| `assigneeName` | `string` | 否 |  |
| `submittedBy` | `string` | 否 |  |
| `submittedByName` | `string` | 否 |  |
| `submittedAt` | `string \| null` | 否 |  |
| `firstOpenedAt` | `string \| null` | 否 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `summaryNote` | `string` | 否 |  |
| `commentCount` | `number` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |
| `gates` | `ReviewGatesOut` | 否 |  |
| `checklist` | `ReviewChecklistOut` | 否 |  |
| `version` | `ContentScriptVersionOut \| null` | 否 |  |
| `comments` | `ReviewCommentOut[]` | 否 |  |
| `history` | `ReviewOrderSummaryOut[]` | 否 |  |

#### `DELETE /api/v1/teardown/review-orders/{review_id}/comments/{comment_id}`

**删除审稿批注（本人或超管，审稿单未结束时）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `review_id` | path | `string` | 是 |  |
| `comment_id` | path | `string` | 是 |  |

**响应** `ApiResponse<ReviewOrderDetailOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `code` | `string` | 是 |  |
| `scriptId` | `string` | 是 |  |
| `scriptTitle` | `string` | 否 |  |
| `versionId` | `string` | 是 |  |
| `versionNo` | `number` | 否 |  |
| `qId` | `string` | 否 |  |
| `qCode` | `string` | 否 |  |
| `frameworkCode` | `string` | 否 |  |
| `roundNo` | `number` | 否 |  |
| `status` | `string` | 否 |  |
| `assigneeId` | `string` | 否 |  |
| `assigneeName` | `string` | 否 |  |
| `submittedBy` | `string` | 否 |  |
| `submittedByName` | `string` | 否 |  |
| `submittedAt` | `string \| null` | 否 |  |
| `firstOpenedAt` | `string \| null` | 否 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `summaryNote` | `string` | 否 |  |
| `commentCount` | `number` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |
| `gates` | `ReviewGatesOut` | 否 |  |
| `checklist` | `ReviewChecklistOut` | 否 |  |
| `version` | `ContentScriptVersionOut \| null` | 否 |  |
| `comments` | `ReviewCommentOut[]` | 否 |  |
| `history` | `ReviewOrderSummaryOut[]` | 否 |  |

#### `POST /api/v1/teardown/review-orders/{review_id}/decision`

**审稿结论（通过并冻结 / 退回修改）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `review_id` | path | `string` | 是 |  |

**请求体** `ReviewDecisionIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `decision` | `"approved" \| "returned"` | 是 |  |
| `summaryNote` | `string` | 否 |  |

**响应** `ApiResponse<ReviewOrderDetailOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `code` | `string` | 是 |  |
| `scriptId` | `string` | 是 |  |
| `scriptTitle` | `string` | 否 |  |
| `versionId` | `string` | 是 |  |
| `versionNo` | `number` | 否 |  |
| `qId` | `string` | 否 |  |
| `qCode` | `string` | 否 |  |
| `frameworkCode` | `string` | 否 |  |
| `roundNo` | `number` | 否 |  |
| `status` | `string` | 否 |  |
| `assigneeId` | `string` | 否 |  |
| `assigneeName` | `string` | 否 |  |
| `submittedBy` | `string` | 否 |  |
| `submittedByName` | `string` | 否 |  |
| `submittedAt` | `string \| null` | 否 |  |
| `firstOpenedAt` | `string \| null` | 否 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `summaryNote` | `string` | 否 |  |
| `commentCount` | `number` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |
| `gates` | `ReviewGatesOut` | 否 |  |
| `checklist` | `ReviewChecklistOut` | 否 |  |
| `version` | `ContentScriptVersionOut \| null` | 否 |  |
| `comments` | `ReviewCommentOut[]` | 否 |  |
| `history` | `ReviewOrderSummaryOut[]` | 否 |  |

#### `PATCH /api/v1/teardown/review-orders/{review_id}/gates`

**勾选三关 / 6 项检查单**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `review_id` | path | `string` | 是 |  |

**请求体** `ReviewOrderGatesUpdateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `gates` | `ReviewGatesPatchIn \| null` | 否 |  |
| `checklist` | `ReviewChecklistPatchIn \| null` | 否 |  |

**响应** `ApiResponse<ReviewOrderDetailOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `code` | `string` | 是 |  |
| `scriptId` | `string` | 是 |  |
| `scriptTitle` | `string` | 否 |  |
| `versionId` | `string` | 是 |  |
| `versionNo` | `number` | 否 |  |
| `qId` | `string` | 否 |  |
| `qCode` | `string` | 否 |  |
| `frameworkCode` | `string` | 否 |  |
| `roundNo` | `number` | 否 |  |
| `status` | `string` | 否 |  |
| `assigneeId` | `string` | 否 |  |
| `assigneeName` | `string` | 否 |  |
| `submittedBy` | `string` | 否 |  |
| `submittedByName` | `string` | 否 |  |
| `submittedAt` | `string \| null` | 否 |  |
| `firstOpenedAt` | `string \| null` | 否 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `summaryNote` | `string` | 否 |  |
| `commentCount` | `number` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |
| `gates` | `ReviewGatesOut` | 否 |  |
| `checklist` | `ReviewChecklistOut` | 否 |  |
| `version` | `ContentScriptVersionOut \| null` | 否 |  |
| `comments` | `ReviewCommentOut[]` | 否 |  |
| `history` | `ReviewOrderSummaryOut[]` | 否 |  |

#### `GET /api/v1/teardown/review/dimension`

**内容复盘：维度 × 指标的提升度与置信区间**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `dimension` | query | `string` | 是 | 维度键，如 open / form / end |
| `metric` | query | `string` | 是 | 指标键，如 rate_3s / roi |
| `startDate` | query | `string` | 是 | 统计开始日期 YYYY-MM-DD |
| `endDate` | query | `string` | 是 | 统计结束日期 YYYY-MM-DD |
| `minCost` | query | `number` | 否 | 最小消耗门槛（元） |

**响应** `ApiResponse<ReviewDimensionOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `dimension` | `string` | 是 |  |
| `dimensionName` | `string` | 是 |  |
| `metric` | `string` | 是 |  |
| `metricName` | `string` | 是 |  |
| `startDate` | `string` | 是 |  |
| `endDate` | `string` | 是 |  |
| `minCost` | `number` | 是 |  |
| `poolN` | `number` | 否 |  |
| `poolCost` | `number` | 否 |  |
| `base` | `number \| null` | 否 |  |
| `terms` | `ReviewTermOut[]` | 否 |  |

#### `GET /api/v1/teardown/review/experiments`

**内容实验台账：建议 → 采纳 → 结果**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `startDate` | query | `string | null` | 否 | 统计开始日期 YYYY-MM-DD（默认最近 30 天） |
| `endDate` | query | `string | null` | 否 | 统计结束日期 YYYY-MM-DD（默认最近 30 天） |

**响应** `ApiResponse<ReviewExperimentOut[]>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `[].id` | `string` | 是 |  |
| `[].title` | `string` | 是 |  |
| `[].hypothesis` | `string` | 否 |  |
| `[].status` | `string` | 是 |  |
| `[].owner` | `string` | 否 |  |
| `[].sourceDimension` | `string` | 否 |  |
| `[].sourceDimensionName` | `string` | 否 |  |
| `[].sourceTerm` | `string` | 否 |  |
| `[].sourceMetric` | `string` | 否 |  |
| `[].sourceMetricName` | `string` | 否 |  |
| `[].sourceLift` | `number \| null` | 否 |  |
| `[].adoptedAt` | `string \| null` | 否 |  |
| `[].resultNote` | `string` | 否 |  |
| `[].createdBy` | `string` | 否 |  |
| `[].createdAt` | `string` | 是 |  |
| `[].updatedAt` | `string` | 是 |  |
| `[].items` | `ReviewExperimentItemOut[]` | 否 |  |
| `[].result` | `ReviewExperimentResultOut` | 否 |  |

#### `POST /api/v1/teardown/review/experiments`

**新建内容实验建议**

**请求体** `ReviewExperimentCreateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `title` | `string` | 是 |  |
| `hypothesis` | `string` | 否 |  |
| `sourceDimension` | `string` | 否 |  |
| `sourceTerm` | `string` | 否 |  |
| `sourceMetric` | `string` | 否 |  |
| `sourceLift` | `number \| null` | 否 |  |
| `owner` | `string` | 否 |  |
| `itemIds` | `string[]` | 否 |  |

**响应** `ApiResponse<ReviewExperimentOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `title` | `string` | 是 |  |
| `hypothesis` | `string` | 否 |  |
| `status` | `string` | 是 |  |
| `owner` | `string` | 否 |  |
| `sourceDimension` | `string` | 否 |  |
| `sourceDimensionName` | `string` | 否 |  |
| `sourceTerm` | `string` | 否 |  |
| `sourceMetric` | `string` | 否 |  |
| `sourceMetricName` | `string` | 否 |  |
| `sourceLift` | `number \| null` | 否 |  |
| `adoptedAt` | `string \| null` | 否 |  |
| `resultNote` | `string` | 否 |  |
| `createdBy` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |
| `items` | `ReviewExperimentItemOut[]` | 否 |  |
| `result` | `ReviewExperimentResultOut` | 否 |  |

#### `PATCH /api/v1/teardown/review/experiments/{experiment_id}`

**更新内容实验（状态 / 结果备注 / 关联成片）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `experiment_id` | path | `string` | 是 |  |

**请求体** `ReviewExperimentUpdateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `title` | `string \| null` | 否 |  |
| `hypothesis` | `string \| null` | 否 |  |
| `status` | `string \| null` | 否 |  |
| `owner` | `string \| null` | 否 |  |
| `resultNote` | `string \| null` | 否 |  |
| `itemIds` | `string[] \| null` | 否 |  |

**响应** `ApiResponse<ReviewExperimentOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `title` | `string` | 是 |  |
| `hypothesis` | `string` | 否 |  |
| `status` | `string` | 是 |  |
| `owner` | `string` | 否 |  |
| `sourceDimension` | `string` | 否 |  |
| `sourceDimensionName` | `string` | 否 |  |
| `sourceTerm` | `string` | 否 |  |
| `sourceMetric` | `string` | 否 |  |
| `sourceMetricName` | `string` | 否 |  |
| `sourceLift` | `number \| null` | 否 |  |
| `adoptedAt` | `string \| null` | 否 |  |
| `resultNote` | `string` | 否 |  |
| `createdBy` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |
| `items` | `ReviewExperimentItemOut[]` | 否 |  |
| `result` | `ReviewExperimentResultOut` | 否 |  |

#### `DELETE /api/v1/teardown/review/experiments/{experiment_id}`

**删除内容实验**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `experiment_id` | path | `string` | 是 |  |

**响应** `ApiResponse<OkOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `ok` | `boolean` | 否 |  |

#### `GET /api/v1/teardown/review/item/{item_id}`

**内容复盘：单片诊断**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `item_id` | path | `string` | 是 |  |
| `startDate` | query | `string` | 是 | 统计开始日期 YYYY-MM-DD |
| `endDate` | query | `string` | 是 | 统计结束日期 YYYY-MM-DD |

**响应** `ApiResponse<ReviewItemOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `itemId` | `string` | 是 |  |
| `yytVideoId` | `string` | 否 |  |
| `videoName` | `string` | 否 |  |
| `reportId` | `string` | 否 |  |
| `templateRevision` | `number` | 否 |  |
| `durationSec` | `number` | 否 |  |
| `teamName` | `string` | 否 |  |
| `groupName` | `string` | 否 |  |
| `authorName` | `string` | 否 |  |
| `cate2` | `string` | 否 |  |
| `cate3` | `string` | 否 |  |
| `launchStatusText` | `string` | 否 |  |
| `tags` | `string[][]` | 否 |  |
| `formTags` | `string[]` | 否 |  |
| `openTags` | `string[]` | 否 |  |
| `midTags` | `string[]` | 否 |  |
| `endTags` | `string[]` | 否 |  |
| `contentDirection` | `string` | 否 |  |
| `hook5s` | `string` | 否 |  |
| `shotCount` | `number` | 否 |  |
| `first3ShotCount` | `number` | 否 |  |
| `avgShotSec` | `number` | 否 |  |
| `cost` | `number` | 否 |  |
| `pay` | `number` | 否 |  |
| `roi` | `number \| null` | 否 |  |
| `funnel` | `ReviewFunnelStepOut[]` | 否 |  |
| `segments` | `ReviewSegmentOut[]` | 否 |  |
| `daily` | `ReviewDailyPointOut[]` | 否 |  |

#### `GET /api/v1/teardown/review/overview`

**内容复盘概览：池基线与显著结论**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `startDate` | query | `string` | 是 | 统计开始日期 YYYY-MM-DD |
| `endDate` | query | `string` | 是 | 统计结束日期 YYYY-MM-DD |
| `minCost` | query | `number` | 否 | 最小消耗门槛（元） |

**响应** `ApiResponse<ReviewOverviewOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `pool` | `ReviewPoolOut` | 是 |  |
| `findings` | `ReviewTermOut[]` | 否 |  |
| `findingDimensions` | `string[]` | 否 |  |
| `alignment` | `ReviewAlignmentOut[]` | 否 |  |
| `notices` | `string[]` | 否 |  |

#### `GET /api/v1/teardown/rule-bindings`

**拆解规则绑定（公司默认 / 按商品默认）**

**响应** `ApiResponse<TeardownRuleBindingsOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `company` | `TeardownRuleBindingItemOut \| null` | 否 |  |
| `products` | `TeardownRuleBindingItemOut[]` | 否 |  |

#### `PUT /api/v1/teardown/rule-bindings`

**设置规则绑定（productId 为空串 = 公司默认）**

**请求体** `TeardownRuleBindingIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `productId` | `string` | 否 |  |
| `templateId` | `string` | 是 |  |

**响应** `ApiResponse<TeardownRuleBindingsOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `company` | `TeardownRuleBindingItemOut \| null` | 否 |  |
| `products` | `TeardownRuleBindingItemOut[]` | 否 |  |

#### `DELETE /api/v1/teardown/rule-bindings`

**取消规则绑定（productId 为空串 = 公司默认）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `productId` | query | `string` | 否 |  |

**响应** `ApiResponse<TeardownRuleBindingsOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `company` | `TeardownRuleBindingItemOut \| null` | 否 |  |
| `products` | `TeardownRuleBindingItemOut[]` | 否 |  |

#### `GET /api/v1/teardown/scripts`

**复刻任务列表（翻拍清单，最新在前）**

**响应** `ApiResponse<TeardownScriptTaskOut[]>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `[].id` | `string` | 是 |  |
| `[].reportId` | `string` | 是 |  |
| `[].itemId` | `string` | 是 |  |
| `[].itemTitle` | `string` | 否 |  |
| `[].videoUrl` | `string` | 否 |  |
| `[].brief` | `ScriptBriefIn` | 是 |  |
| `[].script` | `ScriptBodyIn` | 是 |  |
| `[].model` | `string` | 否 |  |
| `[].status` | `"queued" \| "running" \| "succeeded" \| "failed"` | 否 |  |
| `[].errorMessage` | `string` | 否 |  |
| `[].finishedAt` | `string \| null` | 否 |  |
| `[].updatedAt` | `string` | 是 |  |
| `[].templateKey` | `string` | 否 |  |
| `[].templateName` | `string` | 否 |  |
| `[].templateEditUrl` | `string` | 否 |  |
| `[].selectionStale` | `boolean` | 否 |  |
| `[].selectionError` | `string` | 否 |  |
| `[].shots` | `TeardownScriptShotOut[]` | 否 |  |

#### `GET /api/v1/teardown/scripts/{script_id}`

**同款脚本草稿详情**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `script_id` | path | `string` | 是 |  |

**响应** `ApiResponse<TeardownScriptOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `reportId` | `string` | 是 |  |
| `itemId` | `string` | 是 |  |
| `brief` | `ScriptBriefIn` | 是 |  |
| `script` | `ScriptBodyIn` | 是 |  |
| `model` | `string` | 否 |  |
| `status` | `"queued" \| "running" \| "succeeded" \| "failed"` | 否 |  |
| `errorMessage` | `string` | 否 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `templateKey` | `string` | 否 |  |
| `templateName` | `string` | 否 |  |
| `templateEditUrl` | `string` | 否 |  |
| `selectionStale` | `boolean` | 否 |  |
| `selectionError` | `string` | 否 |  |
| `updatedAt` | `string` | 是 |  |

#### `PUT /api/v1/teardown/scripts/{script_id}`

**保存同款脚本草稿**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `script_id` | path | `string` | 是 |  |

**请求体** `TeardownScriptUpdateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `script` | `ScriptBodyIn` | 是 |  |

**响应** `ApiResponse<TeardownScriptOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `reportId` | `string` | 是 |  |
| `itemId` | `string` | 是 |  |
| `brief` | `ScriptBriefIn` | 是 |  |
| `script` | `ScriptBodyIn` | 是 |  |
| `model` | `string` | 否 |  |
| `status` | `"queued" \| "running" \| "succeeded" \| "failed"` | 否 |  |
| `errorMessage` | `string` | 否 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `templateKey` | `string` | 否 |  |
| `templateName` | `string` | 否 |  |
| `templateEditUrl` | `string` | 否 |  |
| `selectionStale` | `boolean` | 否 |  |
| `selectionError` | `string` | 否 |  |
| `updatedAt` | `string` | 是 |  |

#### `POST /api/v1/teardown/scripts/{script_id}/package-template`

**把复刻脚本的提示词封装为模板草稿（不发布、不生成）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `script_id` | path | `string` | 是 |  |

**请求体** `TeardownScriptPackageIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 否 |  |
| `key` | `string` | 否 |  |
| `model` | `string` | 否 |  |
| `durationSec` | `number \| null` | 否 |  |
| `aspectRatio` | `string` | 否 |  |
| `resolution` | `string` | 否 |  |
| `slotTagIds` | `Record<string, string[]>` | 否 |  |

**响应** `ApiResponse<TeardownScriptOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `reportId` | `string` | 是 |  |
| `itemId` | `string` | 是 |  |
| `brief` | `ScriptBriefIn` | 是 |  |
| `script` | `ScriptBodyIn` | 是 |  |
| `model` | `string` | 否 |  |
| `status` | `"queued" \| "running" \| "succeeded" \| "failed"` | 否 |  |
| `errorMessage` | `string` | 否 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `templateKey` | `string` | 否 |  |
| `templateName` | `string` | 否 |  |
| `templateEditUrl` | `string` | 否 |  |
| `selectionStale` | `boolean` | 否 |  |
| `selectionError` | `string` | 否 |  |
| `updatedAt` | `string` | 是 |  |

#### `POST /api/v1/teardown/scripts/{script_id}/retry`

**重试失败的复刻任务**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `script_id` | path | `string` | 是 |  |

**响应** `ApiResponse<TeardownScriptTaskOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `reportId` | `string` | 是 |  |
| `itemId` | `string` | 是 |  |
| `itemTitle` | `string` | 否 |  |
| `videoUrl` | `string` | 否 |  |
| `brief` | `ScriptBriefIn` | 是 |  |
| `script` | `ScriptBodyIn` | 是 |  |
| `model` | `string` | 否 |  |
| `status` | `"queued" \| "running" \| "succeeded" \| "failed"` | 否 |  |
| `errorMessage` | `string` | 否 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `updatedAt` | `string` | 是 |  |
| `templateKey` | `string` | 否 |  |
| `templateName` | `string` | 否 |  |
| `templateEditUrl` | `string` | 否 |  |
| `selectionStale` | `boolean` | 否 |  |
| `selectionError` | `string` | 否 |  |
| `shots` | `TeardownScriptShotOut[]` | 否 |  |

#### `GET /api/v1/teardown/share-links`

**分享链接列表**

**响应** `ApiResponse<TeardownShareLinkOut[]>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `[].id` | `string` | 是 |  |
| `[].label` | `string` | 否 |  |
| `[].scopeType` | `string` | 否 |  |
| `[].itemIds` | `string[]` | 否 |  |
| `[].writable` | `boolean` | 否 |  |
| `[].expiresAt` | `string \| null` | 否 |  |
| `[].revokedAt` | `string \| null` | 否 |  |
| `[].expired` | `boolean` | 否 |  |
| `[].lastUsedAt` | `string \| null` | 否 |  |
| `[].useCount` | `number` | 否 |  |
| `[].createdAt` | `string` | 是 |  |
| `[].token` | `string` | 否 |  |
| `[].accessUrl` | `string` | 否 |  |

#### `POST /api/v1/teardown/share-links`

**创建分享链接（指定素材 1–30 条或全部已拆解；只读/可写）**

**请求体** `TeardownShareLinkIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `scopeType` | `"all" \| "items"` | 否 |  |
| `itemIds` | `string[]` | 否 |  |
| `writable` | `boolean` | 否 |  |
| `expiresInHours` | `number \| null` | 否 |  |
| `label` | `string` | 否 |  |

**响应** `ApiResponse<TeardownShareLinkOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `label` | `string` | 否 |  |
| `scopeType` | `string` | 否 |  |
| `itemIds` | `string[]` | 否 |  |
| `writable` | `boolean` | 否 |  |
| `expiresAt` | `string \| null` | 否 |  |
| `revokedAt` | `string \| null` | 否 |  |
| `expired` | `boolean` | 否 |  |
| `lastUsedAt` | `string \| null` | 否 |  |
| `useCount` | `number` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `token` | `string` | 否 |  |
| `accessUrl` | `string` | 否 |  |

#### `GET /api/v1/teardown/share-links/{link_id}`

**分享链接详情与审计流水**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `link_id` | path | `string` | 是 |  |

**响应** `ApiResponse<TeardownShareLinkDetailOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `label` | `string` | 否 |  |
| `scopeType` | `string` | 否 |  |
| `itemIds` | `string[]` | 否 |  |
| `writable` | `boolean` | 否 |  |
| `expiresAt` | `string \| null` | 否 |  |
| `revokedAt` | `string \| null` | 否 |  |
| `expired` | `boolean` | 否 |  |
| `lastUsedAt` | `string \| null` | 否 |  |
| `useCount` | `number` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `token` | `string` | 否 |  |
| `accessUrl` | `string` | 否 |  |
| `events` | `TeardownShareEventOut[]` | 否 |  |

#### `POST /api/v1/teardown/share-links/{link_id}/revoke`

**撤销分享链接**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `link_id` | path | `string` | 是 |  |

**响应** `ApiResponse<TeardownShareLinkOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `label` | `string` | 否 |  |
| `scopeType` | `string` | 否 |  |
| `itemIds` | `string[]` | 否 |  |
| `writable` | `boolean` | 否 |  |
| `expiresAt` | `string \| null` | 否 |  |
| `revokedAt` | `string \| null` | 否 |  |
| `expired` | `boolean` | 否 |  |
| `lastUsedAt` | `string \| null` | 否 |  |
| `useCount` | `number` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `token` | `string` | 否 |  |
| `accessUrl` | `string` | 否 |  |

#### `GET /api/v1/teardown/shared`

**分享链接公开访问：按查询参数 token 解析范围返回素材列表**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `token` | query | `string` | 是 |  |

**响应** `ApiResponse<TeardownSharedViewOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `linkId` | `string` | 是 |  |
| `label` | `string` | 否 |  |
| `scopeType` | `string` | 否 |  |
| `writable` | `boolean` | 否 |  |
| `expiresAt` | `string \| null` | 否 |  |
| `items` | `CreativeItemOut[]` | 否 |  |

#### `GET /api/v1/teardown/shared/items/{item_id}`

**分享链接公开访问：范围内的素材详情（token 走查询参数）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `item_id` | path | `string` | 是 |  |
| `token` | query | `string` | 是 |  |

**响应** `ApiResponse<CreativeItemOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `title` | `string` | 是 |  |
| `origin` | `string` | 否 |  |
| `sourceLabel` | `string` | 否 |  |
| `sourceUrl` | `string` | 否 |  |
| `keyword` | `string` | 否 |  |
| `platform` | `string` | 否 |  |
| `authorName` | `string` | 否 |  |
| `sourceMeta` | `Record<string, string>` | 否 |  |
| `durationSec` | `number` | 否 |  |
| `shotCount` | `number` | 否 |  |
| `wordCount` | `number` | 否 |  |
| `rhythmAvgSec` | `number` | 否 |  |
| `rhythmLabel` | `string` | 否 |  |
| `coverSeed` | `string` | 否 |  |
| `productId` | `string \| null` | 否 |  |
| `ownershipKind` | `string` | 否 |  |
| `competitorId` | `string \| null` | 否 |  |
| `competitorName` | `string` | 否 |  |
| `status` | `string` | 否 |  |
| `importStatus` | `string` | 否 |  |
| `importError` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `ownerId` | `string` | 否 |  |
| `ownerName` | `string` | 否 |  |
| `videoUrl` | `string` | 否 |  |
| `playbackStatus` | `string` | 否 |  |
| `coverUrl` | `string` | 否 |  |
| `language` | `string` | 否 |  |
| `translated` | `boolean` | 否 |  |
| `latestReportId` | `string \| null` | 否 |  |
| `reportCount` | `number` | 否 |  |
| `latestReportStatus` | `"queued" \| "running" \| "succeeded" \| "failed" \| null` | 否 |  |
| `tags` | `CreativeTagSummaryOut` | 否 |  |
| `structureFormula` | `string` | 否 |  |
| `period` | `string` | 否 |  |
| `yytVideoId` | `string` | 否 |  |
| `matchStatus` | `string` | 否 |  |
| `revision` | `number` | 否 |  |
| `openingPattern` | `string` | 否 |  |
| `manualEdited` | `boolean` | 否 |  |
| `cost` | `number \| null` | 否 |  |
| `roi` | `number \| null` | 否 |  |

#### `PUT /api/v1/teardown/shared/items/{item_id}/classification`

**分享链接公开访问：可写链接范围内修改素材归类（token 走查询参数）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `item_id` | path | `string` | 是 |  |
| `token` | query | `string` | 是 |  |

**请求体** `ClassificationIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `productId` | `string \| null` | 否 |  |
| `ownershipKind` | `string` | 否 |  |
| `competitorId` | `string \| null` | 否 |  |
| `revision` | `number \| null` | 否 |  |

**响应** `ApiResponse<TeardownShareClassifyOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `item` | `CreativeItemOut` | 是 |  |

#### `GET /api/v1/teardown/tag-groups`

**拆解标签词表（按组）**

**响应** `ApiResponse<TagGroupWithTagsOut[]>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `[].id` | `string` | 是 |  |
| `[].name` | `string` | 是 |  |
| `[].purpose` | `"structure" \| "video" \| "shot"` | 是 |  |
| `[].selectionMode` | `"single" \| "multi"` | 否 |  |
| `[].aiSelectable` | `boolean` | 否 |  |
| `[].sortOrder` | `number` | 否 |  |
| `[].tags` | `TeardownTagOut[]` | 否 |  |

#### `POST /api/v1/teardown/tag-groups/{group_id}/tags`

**新增标签**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `group_id` | path | `string` | 是 |  |

**请求体** `TeardownTagIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 否 |  |
| `stage` | `"opening" \| "middle" \| "ending" \| null` | 否 |  |

**响应** `ApiResponse<TeardownTagOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `groupId` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `stage` | `"opening" \| "middle" \| "ending" \| null` | 否 |  |
| `sortOrder` | `number` | 否 |  |
| `active` | `boolean` | 否 |  |

#### `PUT /api/v1/teardown/tags/{tag_id}`

**编辑标签**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `tag_id` | path | `string` | 是 |  |

**请求体** `TeardownTagUpdateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string \| null` | 否 |  |
| `stage` | `"opening" \| "middle" \| "ending" \| null` | 否 |  |

**响应** `ApiResponse<TeardownTagOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `groupId` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `stage` | `"opening" \| "middle" \| "ending" \| null` | 否 |  |
| `sortOrder` | `number` | 否 |  |
| `active` | `boolean` | 否 |  |

#### `DELETE /api/v1/teardown/tags/{tag_id}`

**停用标签**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `tag_id` | path | `string` | 是 |  |

**响应** `ApiResponse<OkOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `ok` | `boolean` | 否 |  |

#### `GET /api/v1/teardown/templates`

**拆解模板列表**

**响应** `ApiResponse<TemplateOut[]>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `[].id` | `string` | 是 |  |
| `[].name` | `string` | 是 |  |
| `[].description` | `string` | 否 |  |
| `[].spec` | `TeardownTemplateSpecOut` | 是 |  |
| `[].builtIn` | `boolean` | 否 |  |
| `[].revision` | `number` | 否 |  |
| `[].ready` | `boolean` | 否 |  |
| `[].readyReason` | `string` | 否 |  |

#### `POST /api/v1/teardown/templates`

**新建拆解模板**

**请求体** `TeardownTemplateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 否 |  |
| `description` | `string` | 否 |  |
| `spec` | `TeardownTemplateSpecOut` | 是 |  |

**响应** `ApiResponse<TemplateOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `description` | `string` | 否 |  |
| `spec` | `TeardownTemplateSpecOut` | 是 |  |
| `builtIn` | `boolean` | 否 |  |
| `revision` | `number` | 否 |  |
| `ready` | `boolean` | 否 |  |
| `readyReason` | `string` | 否 |  |

#### `GET /api/v1/teardown/templates/{template_id}`

**拆解模板详情**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `template_id` | path | `string` | 是 |  |

**响应** `ApiResponse<TemplateOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `description` | `string` | 否 |  |
| `spec` | `TeardownTemplateSpecOut` | 是 |  |
| `builtIn` | `boolean` | 否 |  |
| `revision` | `number` | 否 |  |
| `ready` | `boolean` | 否 |  |
| `readyReason` | `string` | 否 |  |

#### `PUT /api/v1/teardown/templates/{template_id}`

**编辑拆解模板（内置模板只读）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `template_id` | path | `string` | 是 |  |

**请求体** `TeardownTemplateUpdateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string \| null` | 否 |  |
| `description` | `string \| null` | 否 |  |
| `spec` | `TeardownTemplateSpecOut` | 是 |  |

**响应** `ApiResponse<TemplateOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `description` | `string` | 否 |  |
| `spec` | `TeardownTemplateSpecOut` | 是 |  |
| `builtIn` | `boolean` | 否 |  |
| `revision` | `number` | 否 |  |
| `ready` | `boolean` | 否 |  |
| `readyReason` | `string` | 否 |  |

#### `DELETE /api/v1/teardown/templates/{template_id}`

**删除拆解模板（内置模板不可删）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `template_id` | path | `string` | 是 |  |

**响应** `ApiResponse<OkOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `ok` | `boolean` | 否 |  |

#### `POST /api/v1/teardown/templates/{template_id}/duplicate`

**复制拆解模板**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `template_id` | path | `string` | 是 |  |

**响应** `ApiResponse<TemplateOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `description` | `string` | 否 |  |
| `spec` | `TeardownTemplateSpecOut` | 是 |  |
| `builtIn` | `boolean` | 否 |  |
| `revision` | `number` | 否 |  |
| `ready` | `boolean` | 否 |  |
| `readyReason` | `string` | 否 |  |

#### `POST /api/v1/teardown/uploads/multipart/start`

**开始或续传分块上传**

**请求体** `TeardownUploadStartIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `filename` | `string` | 是 |  |
| `sizeBytes` | `number` | 是 |  |
| `contentType` | `string` | 否 |  |
| `fingerprint` | `string` | 否 |  |
| `purpose` | `"creative" \| "capture" \| "youyou"` | 否 |  |
| `itemId` | `string` | 否 |  |
| `direct` | `boolean` | 否 |  |

**响应** `ApiResponse<TeardownUploadStartOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `sessionId` | `string` | 是 |  |
| `mode` | `string` | 否 |  |
| `partSize` | `number` | 是 |  |
| `totalParts` | `number` | 是 |  |
| `filename` | `string` | 否 |  |
| `resumed` | `boolean` | 否 |  |
| `expiresAt` | `string` | 是 |  |
| `parts` | `TeardownUploadPartOut[]` | 否 |  |

#### `GET /api/v1/teardown/uploads/multipart/{session_id}`

**查看分块上传会话**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `session_id` | path | `string` | 是 |  |

**响应** `ApiResponse<TeardownUploadSessionOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `sessionId` | `string` | 是 |  |
| `state` | `string` | 否 |  |
| `mode` | `string` | 否 |  |
| `filename` | `string` | 否 |  |
| `sizeBytes` | `number` | 否 |  |
| `partSize` | `number` | 否 |  |
| `totalParts` | `number` | 否 |  |
| `sha256` | `string` | 否 |  |
| `parts` | `TeardownUploadPartOut[]` | 否 |  |
| `expiresAt` | `string \| null` | 否 |  |
| `error` | `string` | 否 |  |

#### `POST /api/v1/teardown/uploads/multipart/{session_id}/abort`

**取消分块上传**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `session_id` | path | `string` | 是 |  |

**响应** `ApiResponse<TeardownUploadSessionOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `sessionId` | `string` | 是 |  |
| `state` | `string` | 否 |  |
| `mode` | `string` | 否 |  |
| `filename` | `string` | 否 |  |
| `sizeBytes` | `number` | 否 |  |
| `partSize` | `number` | 否 |  |
| `totalParts` | `number` | 否 |  |
| `sha256` | `string` | 否 |  |
| `parts` | `TeardownUploadPartOut[]` | 否 |  |
| `expiresAt` | `string \| null` | 否 |  |
| `error` | `string` | 否 |  |

#### `POST /api/v1/teardown/uploads/multipart/{session_id}/complete`

**完成分块上传并校验**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `session_id` | path | `string` | 是 |  |

**请求体** `TeardownUploadCompleteIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `parts` | `TeardownUploadPartOut[]` | 否 |  |
| `sha256` | `string` | 否 |  |
| `filename` | `string` | 否 |  |

**响应** `ApiResponse<TeardownUploadSessionOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `sessionId` | `string` | 是 |  |
| `state` | `string` | 否 |  |
| `mode` | `string` | 否 |  |
| `filename` | `string` | 否 |  |
| `sizeBytes` | `number` | 否 |  |
| `partSize` | `number` | 否 |  |
| `totalParts` | `number` | 否 |  |
| `sha256` | `string` | 否 |  |
| `parts` | `TeardownUploadPartOut[]` | 否 |  |
| `expiresAt` | `string \| null` | 否 |  |
| `error` | `string` | 否 |  |

#### `POST /api/v1/teardown/uploads/multipart/{session_id}/fallback`

**直传不可用时切换服务器中转**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `session_id` | path | `string` | 是 |  |

**响应** `ApiResponse<TeardownUploadStartOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `sessionId` | `string` | 是 |  |
| `mode` | `string` | 否 |  |
| `partSize` | `number` | 是 |  |
| `totalParts` | `number` | 是 |  |
| `filename` | `string` | 否 |  |
| `resumed` | `boolean` | 否 |  |
| `expiresAt` | `string` | 是 |  |
| `parts` | `TeardownUploadPartOut[]` | 否 |  |

#### `POST /api/v1/teardown/uploads/multipart/{session_id}/part-urls`

**取分块预签名地址 / 已传分块**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `session_id` | path | `string` | 是 |  |

**请求体** `TeardownUploadPartUrlIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `partNumbers` | `number[]` | 是 |  |

**响应** `ApiResponse<TeardownUploadPartUrlOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `sessionId` | `string` | 是 |  |
| `mode` | `string` | 否 |  |
| `partSize` | `number` | 是 |  |
| `totalParts` | `number` | 是 |  |
| `urls` | `TeardownUploadPartUrlItemOut[]` | 否 |  |

#### `PUT /api/v1/teardown/uploads/multipart/{session_id}/parts/{part_number}`

**服务器中转：上传一块**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `session_id` | path | `string` | 是 |  |
| `part_number` | path | `number` | 是 |  |

**响应** `ApiResponse<TeardownUploadPartOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `partNumber` | `number` | 是 |  |
| `etag` | `string` | 否 |  |
| `size` | `number` | 否 |  |

#### `GET /api/v1/teardown/work-orders`

**制作单列表（状态筛选 + 分页）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `status` | query | `"all" | "pending_dispatch" | "preparing" | "waiting_material" | "rework" | "delivered" | "cancelled"` | 否 | 制作单状态筛选 |
| `q` | query | `string` | 否 | 搜制作单编号/脚本标题 |
| `page` | query | `number` | 否 |  |
| `pageSize` | query | `number` | 否 |  |

**响应** `ApiResponse<WorkOrderListOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `WorkOrderSummaryOut[]` | 否 |  |
| `total` | `number` | 否 |  |
| `page` | `number` | 否 |  |
| `pageSize` | `number` | 否 |  |
| `counts` | `WorkOrderCountsOut` | 否 |  |

#### `POST /api/v1/teardown/work-orders`

**建制作单（只绑 Q/P 双通过的最新版本）**

**请求体** `WorkOrderCreateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `versionId` | `string` | 是 |  |
| `dueAt` | `string` | 否 |  |
| `note` | `string` | 否 |  |

**响应** `ApiResponse<WorkOrderOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `code` | `string` | 是 |  |
| `scriptId` | `string` | 是 |  |
| `scriptTitle` | `string` | 否 |  |
| `versionId` | `string` | 是 |  |
| `versionNo` | `number` | 否 |  |
| `frameworkCode` | `string` | 否 |  |
| `qCode` | `string` | 否 |  |
| `pCode` | `string` | 否 |  |
| `ownerId` | `string` | 否 |  |
| `ownerName` | `string` | 否 |  |
| `dueAt` | `string` | 否 |  |
| `note` | `string` | 否 |  |
| `status` | `string` | 否 |  |
| `progress` | `WorkOrderProgressOut` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |
| `qId` | `string` | 否 |  |
| `pId` | `string` | 否 |  |
| `segments` | `WorkOrderSegmentOut[]` | 否 |  |

#### `GET /api/v1/teardown/work-orders/eligible-versions`

**可下单版本（Q+P 双通过且未建有效制作单）**

**响应** `ApiResponse<WorkOrderEligibleVersionOut[]>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `[].scriptId` | `string` | 是 |  |
| `[].scriptTitle` | `string` | 否 |  |
| `[].versionId` | `string` | 是 |  |
| `[].versionNo` | `number` | 否 |  |
| `[].category` | `string` | 否 |  |
| `[].frameworkCode` | `string` | 否 |  |
| `[].qId` | `string` | 否 |  |
| `[].qCode` | `string` | 否 |  |
| `[].pId` | `string` | 否 |  |
| `[].pCode` | `string` | 否 |  |
| `[].ownerId` | `string` | 否 |  |
| `[].ownerName` | `string` | 否 |  |
| `[].pFinishedAt` | `string \| null` | 否 |  |
| `[].segmentKeys` | `string[]` | 否 |  |

#### `GET /api/v1/teardown/work-orders/{work_order_id}`

**制作单详情**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `work_order_id` | path | `string` | 是 |  |

**响应** `ApiResponse<WorkOrderOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `code` | `string` | 是 |  |
| `scriptId` | `string` | 是 |  |
| `scriptTitle` | `string` | 否 |  |
| `versionId` | `string` | 是 |  |
| `versionNo` | `number` | 否 |  |
| `frameworkCode` | `string` | 否 |  |
| `qCode` | `string` | 否 |  |
| `pCode` | `string` | 否 |  |
| `ownerId` | `string` | 否 |  |
| `ownerName` | `string` | 否 |  |
| `dueAt` | `string` | 否 |  |
| `note` | `string` | 否 |  |
| `status` | `string` | 否 |  |
| `progress` | `WorkOrderProgressOut` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |
| `qId` | `string` | 否 |  |
| `pId` | `string` | 否 |  |
| `segments` | `WorkOrderSegmentOut[]` | 否 |  |

#### `PATCH /api/v1/teardown/work-orders/{work_order_id}`

**修改制作单状态 / 交期 / 备注**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `work_order_id` | path | `string` | 是 |  |

**请求体** `WorkOrderUpdateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `status` | `"pending_dispatch" \| "preparing" \| "waiting_material" \| "rework" \| "delivered" \| "cancelled" \| null` | 否 |  |
| `dueAt` | `string \| null` | 否 |  |
| `note` | `string \| null` | 否 |  |

**响应** `ApiResponse<WorkOrderOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `code` | `string` | 是 |  |
| `scriptId` | `string` | 是 |  |
| `scriptTitle` | `string` | 否 |  |
| `versionId` | `string` | 是 |  |
| `versionNo` | `number` | 否 |  |
| `frameworkCode` | `string` | 否 |  |
| `qCode` | `string` | 否 |  |
| `pCode` | `string` | 否 |  |
| `ownerId` | `string` | 否 |  |
| `ownerName` | `string` | 否 |  |
| `dueAt` | `string` | 否 |  |
| `note` | `string` | 否 |  |
| `status` | `string` | 否 |  |
| `progress` | `WorkOrderProgressOut` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |
| `qId` | `string` | 否 |  |
| `pId` | `string` | 否 |  |
| `segments` | `WorkOrderSegmentOut[]` | 否 |  |

#### `PATCH /api/v1/teardown/work-orders/{work_order_id}/segments`

**批量更新段位派发（做法/执行人/交期/状态/素材/备注）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `work_order_id` | path | `string` | 是 |  |

**请求体** `WorkOrderSegmentsUpdateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `segments` | `WorkOrderSegmentPatchIn[]` | 是 |  |

**响应** `ApiResponse<WorkOrderOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `code` | `string` | 是 |  |
| `scriptId` | `string` | 是 |  |
| `scriptTitle` | `string` | 否 |  |
| `versionId` | `string` | 是 |  |
| `versionNo` | `number` | 否 |  |
| `frameworkCode` | `string` | 否 |  |
| `qCode` | `string` | 否 |  |
| `pCode` | `string` | 否 |  |
| `ownerId` | `string` | 否 |  |
| `ownerName` | `string` | 否 |  |
| `dueAt` | `string` | 否 |  |
| `note` | `string` | 否 |  |
| `status` | `string` | 否 |  |
| `progress` | `WorkOrderProgressOut` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |
| `qId` | `string` | 否 |  |
| `pId` | `string` | 否 |  |
| `segments` | `WorkOrderSegmentOut[]` | 否 |  |

#### `POST /api/v1/teardown/youyou/items`

**提交柚柚兔详情解析结果（服务端下载或返回需中转）**

**请求体** `TeardownYouyouSubmitIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `videoId` | `string` | 是 |  |
| `detailUrl` | `string` | 是 |  |
| `title` | `string` | 否 |  |
| `author` | `string` | 否 |  |
| `originalUrl` | `string` | 否 |  |
| `backupUrl` | `string` | 否 |  |
| `duration` | `number \| null` | 否 |  |
| `durationSource` | `string` | 否 |  |
| `switchClicks` | `number` | 否 |  |
| `capturedAt` | `string` | 否 |  |
| `observation` | `Record<string, unknown>` | 否 |  |
| `productId` | `string` | 否 |  |
| `ownershipKind` | `string` | 否 |  |
| `competitorId` | `string` | 否 |  |
| `batchId` | `string` | 否 |  |
| `lease` | `string` | 否 |  |

**响应** `ApiResponse<TeardownYouyouSubmitOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `itemId` | `string` | 否 |  |
| `batchId` | `string` | 否 |  |
| `needRelay` | `boolean` | 否 |  |
| `existing` | `boolean` | 否 |  |
| `queued` | `boolean` | 否 |  |
| `message` | `string` | 否 |  |
| `title` | `string` | 否 |  |
| `maxBytes` | `number` | 否 |  |

#### `POST /api/v1/teardown/youyou/items/{item_id}/source`

**扩展中转上传柚柚兔原片**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `item_id` | path | `string` | 是 |  |
| `uploadId` | query | `string` | 否 |  |
| `batchId` | query | `string` | 否 |  |
| `lease` | query | `string` | 否 |  |
| `videoId` | query | `string` | 否 |  |
| `detailUrl` | query | `string` | 否 |  |
| `sourceVersion` | query | `string` | 否 |  |
| `X-File-Name` | header | `string` | 否 |  |

**响应** `ApiResponse<TeardownYouyouSubmitOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `itemId` | `string` | 否 |  |
| `batchId` | `string` | 否 |  |
| `needRelay` | `boolean` | 否 |  |
| `existing` | `boolean` | 否 |  |
| `queued` | `boolean` | 否 |  |
| `message` | `string` | 否 |  |
| `title` | `string` | 否 |  |
| `maxBytes` | `number` | 否 |  |

#### `POST /api/v1/teardown/youyou/links`

**粘贴柚柚兔详情链接建单条批次**

**请求体** `TeardownYouyouLinkIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `detailUrl` | `string` | 是 |  |
| `title` | `string` | 否 |  |
| `productId` | `string` | 否 |  |

**响应** `ApiResponse<TeardownBatchDetailOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 否 |  |
| `source` | `string` | 否 |  |
| `status` | `string` | 否 |  |
| `parentBatchId` | `string` | 否 |  |
| `plan` | `Record<string, unknown>` | 否 |  |
| `sourceRows` | `number` | 否 |  |
| `excludedCount` | `number` | 否 |  |
| `invalidCount` | `number` | 否 |  |
| `itemCount` | `number` | 否 |  |
| `fileName` | `string` | 否 |  |
| `rawKey` | `string` | 否 |  |
| `sourceSha256` | `string` | 否 |  |
| `contractDigest` | `string` | 否 |  |
| `createdBy` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string \| null` | 否 |  |
| `summary` | `Record<string, number>` | 否 |  |
| `items` | `TeardownMetricBatchItemOut[]` | 否 |  |
| `excludedRows` | `TeardownMetricSnapshotOut[]` | 否 |  |
| `excludedTotal` | `number` | 否 |  |
| `events` | `TeardownBatchEventOut[]` | 否 |  |

### 4.9 数据复盘（18 个）

| 方法 | 路径 | 说明 | 鉴权 |
|---|---|---|---|
| `GET` | `/api/v1/yyt/accounts` | 平台下已授权账户（支持关键词搜索） | 🔒 |
| `GET` | `/api/v1/yyt/analytics/detail` | 投放日明细下钻（成片×日，分页） | 🔒 |
| `GET` | `/api/v1/yyt/analytics/facets` | 复盘分析筛选项与数据日期范围 | 🔒 |
| `GET` | `/api/v1/yyt/analytics/pivot` | 投放日明细透视（行列维度交叉聚合） | 🔒 |
| `POST` | `/api/v1/yyt/analytics/sync` | 手动补采投放日明细（最多 31 天，入队后台任务） | 🔒 |
| `GET` | `/api/v1/yyt/analytics/sync-status` | 投放日明细同步状态（数据范围与最近运行） | 🔒 |
| `GET` | `/api/v1/yyt/analytics/videos/{video_id}/cover` | 成片封面（首次拉取后缓存到对象存储） | 🔒 |
| `GET` | `/api/v1/yyt/analytics/videos/{video_id}/trend` | 单个成片逐日趋势（时间序列指标） | 🔒 |
| `GET` | `/api/v1/yyt/analytics/videos/{video_id}/video` | 成片视频内容（首次拉取后缓存到对象存储，后续直接读缓存） | 🔒 |
| `GET` | `/api/v1/yyt/materials` | 按团队 / 小组 / 成员查看每个素材的投放表现（分页） | 🔒 |
| `GET` | `/api/v1/yyt/materials/cover` | 素材封面图片（服务端代理，需登录） | 🔒 |
| `GET` | `/api/v1/yyt/materials/video` | 素材视频播放（服务端代理，支持 Range，需登录） | 🔒 |
| `GET` | `/api/v1/yyt/org/options` | 素材下钻的团队 / 小组 / 成员选项 | 🔒 |
| `GET` | `/api/v1/yyt/platforms` | 当前账号可用的平台与授权账户数 | 🔒 |
| `GET` | `/api/v1/yyt/reports/investment` | 投放报表大盘与分日趋势（巨量千川） | 🔒 |
| `GET` | `/api/v1/yyt/tags` | 公共标签组与标签（素材明细筛选用） | 🔒 |
| `GET` | `/api/v1/yyt/tasks/report` | 任务报表汇总与分日趋势 | 🔒 |
| `GET` | `/api/v1/yyt/tasks/states` | 指定维度的任务视频审核状态分布 | 🔒 |

#### `GET /api/v1/yyt/accounts`

**平台下已授权账户（支持关键词搜索）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `platform` | query | `string` | 是 | 平台标识：qianchuan/kuaishou/taobao/tiktok/adq |
| `keyword` | query | `string` | 否 | 账户名称或 ID 关键词 |
| `page` | query | `number` | 否 | 页码，从 1 开始 |
| `pageSize` | query | `number` | 否 | 每页数量 |

**响应** `ApiResponse<AccountsOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `AccountOut[]` | 否 |  |
| `total` | `number` | 否 |  |
| `page` | `number` | 否 |  |
| `pageSize` | `number` | 否 |  |

#### `GET /api/v1/yyt/analytics/detail`

**投放日明细下钻（成片×日，分页）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `startDate` | query | `string` | 是 | 统计开始日期 YYYY-MM-DD |
| `endDate` | query | `string` | 是 | 统计结束日期 YYYY-MM-DD |
| `rowDim` | query | `string` | 否 |  |
| `rowValue` | query | `string` | 否 |  |
| `colDim` | query | `string` | 否 |  |
| `colValue` | query | `string` | 否 |  |
| `page` | query | `number` | 否 |  |
| `pageSize` | query | `number` | 否 |  |
| `sortMetric` | query | `string` | 否 |  |
| `sortOrder` | query | `string` | 否 |  |
| `teamId` | query | `string` | 否 |  |
| `groupId` | query | `string` | 否 |  |
| `authorId` | query | `string` | 否 |  |
| `cate1` | query | `string` | 否 |  |
| `cate2` | query | `string` | 否 |  |
| `cate3` | query | `string` | 否 |  |
| `status` | query | `string` | 否 |  |
| `tagId` | query | `string` | 否 |  |
| `q` | query | `string` | 否 |  |

**响应** `ApiResponse<AnalyticsDetailOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `startDate` | `string` | 是 |  |
| `endDate` | `string` | 是 |  |
| `page` | `number` | 否 |  |
| `pageSize` | `number` | 否 |  |
| `total` | `number` | 否 |  |
| `items` | `AnalyticsDetailRowOut[]` | 否 |  |

#### `GET /api/v1/yyt/analytics/facets`

**复盘分析筛选项与数据日期范围**

**响应** `ApiResponse<AnalyticsFacetsOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `teams` | `AnalyticsAxisOut[]` | 否 |  |
| `groups` | `AnalyticsAxisOut[]` | 否 |  |
| `authors` | `AnalyticsAxisOut[]` | 否 |  |
| `cate1` | `string[]` | 否 |  |
| `cate2` | `string[]` | 否 |  |
| `cate3` | `string[]` | 否 |  |
| `statuses` | `string[]` | 否 |  |
| `tags` | `AnalyticsTagOut[]` | 否 |  |
| `dataStartDate` | `string \| null` | 否 |  |
| `dataEndDate` | `string \| null` | 否 |  |

#### `GET /api/v1/yyt/analytics/pivot`

**投放日明细透视（行列维度交叉聚合）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `startDate` | query | `string` | 是 | 统计开始日期 YYYY-MM-DD |
| `endDate` | query | `string` | 是 | 统计结束日期 YYYY-MM-DD |
| `rowDim` | query | `string` | 否 |  |
| `colDim` | query | `string` | 否 |  |
| `metrics` | query | `string` | 否 | 指标键，英文逗号分隔 |
| `sortMetric` | query | `string` | 否 |  |
| `sortOrder` | query | `string` | 否 |  |
| `teamId` | query | `string` | 否 |  |
| `groupId` | query | `string` | 否 |  |
| `authorId` | query | `string` | 否 |  |
| `cate1` | query | `string` | 否 |  |
| `cate2` | query | `string` | 否 |  |
| `cate3` | query | `string` | 否 |  |
| `status` | query | `string` | 否 |  |
| `tagId` | query | `string` | 否 |  |
| `q` | query | `string` | 否 |  |

**响应** `ApiResponse<AnalyticsPivotOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `startDate` | `string` | 是 |  |
| `endDate` | `string` | 是 |  |
| `rowDim` | `string` | 是 |  |
| `colDim` | `string` | 否 |  |
| `metrics` | `string[]` | 否 |  |
| `columns` | `AnalyticsAxisOut[]` | 否 |  |
| `rows` | `AnalyticsPivotRowOut[]` | 否 |  |
| `grandTotal` | `Record<string, number \| null>` | 否 |  |
| `columnTotals` | `AnalyticsPivotCellOut[]` | 否 |  |
| `hasData` | `boolean` | 否 |  |

#### `POST /api/v1/yyt/analytics/sync`

**手动补采投放日明细（最多 31 天，入队后台任务）**

**请求体** `YytSyncTriggerIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `startDate` | `string` | 是 |  |
| `endDate` | `string` | 是 |  |

**响应** `ApiResponse<YytSyncTriggerOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `queued` | `boolean` | 否 |  |
| `days` | `number` | 否 |  |
| `message` | `string` | 否 |  |

#### `GET /api/v1/yyt/analytics/sync-status`

**投放日明细同步状态（数据范围与最近运行）**

**响应** `ApiResponse<YytSyncStatusOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `dataStartDate` | `string \| null` | 否 |  |
| `dataEndDate` | `string \| null` | 否 |  |
| `dayCount` | `number` | 否 |  |
| `videoCount` | `number` | 否 |  |
| `lastRun` | `YytSyncRunOut \| null` | 否 |  |
| `recentRuns` | `YytSyncRunOut[]` | 否 |  |
| `scheduleHour` | `number` | 否 |  |
| `scheduleMinute` | `number` | 否 |  |
| `rerollDays` | `number` | 否 |  |
| `bootstrapDays` | `number` | 否 |  |

#### `GET /api/v1/yyt/analytics/videos/{video_id}/cover`

**成片封面（首次拉取后缓存到对象存储）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `video_id` | path | `string` | 是 |  |

**响应** `ApiResponse<unknown>`（前端取 `res.data`）

#### `GET /api/v1/yyt/analytics/videos/{video_id}/trend`

**单个成片逐日趋势（时间序列指标）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `video_id` | path | `string` | 是 |  |
| `startDate` | query | `string` | 是 | 统计开始日期 YYYY-MM-DD |
| `endDate` | query | `string` | 是 | 统计结束日期 YYYY-MM-DD |

**响应** `ApiResponse<AnalyticsVideoTrendOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `videoId` | `string` | 是 |  |
| `startDate` | `string` | 是 |  |
| `endDate` | `string` | 是 |  |
| `points` | `AnalyticsTrendPointOut[]` | 否 |  |

#### `GET /api/v1/yyt/analytics/videos/{video_id}/video`

**成片视频内容（首次拉取后缓存到对象存储，后续直接读缓存）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `video_id` | path | `string` | 是 |  |

**响应** `ApiResponse<unknown>`（前端取 `res.data`）

#### `GET /api/v1/yyt/materials`

**按团队 / 小组 / 成员查看每个素材的投放表现（分页）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `authorId` | query | `string` | 是 | 团队 / 小组 / 成员 ID |
| `startDate` | query | `string` | 是 | 统计开始日期 YYYY-MM-DD |
| `endDate` | query | `string` | 是 | 统计结束日期 YYYY-MM-DD |
| `authorType` | query | `number` | 否 | 1 团队，2 小组，3 成员 |
| `sort` | query | `string` | 否 | 排序字段：stat_cost / pay_order_amount / roi / pay_order_count |
| `publicTag` | query | `string | null` | 否 | 公共标签 ID，多个用英文逗号分隔，任一命中 |
| `page` | query | `number` | 否 | 页码，从 1 开始 |
| `pageSize` | query | `number` | 否 | 每页数量 |
| `refresh` | query | `boolean` | 否 | 忽略缓存重新查询 |

**响应** `ApiResponse<MaterialsOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `startDate` | `string` | 是 |  |
| `endDate` | `string` | 是 |  |
| `authorType` | `number` | 是 |  |
| `authorId` | `string` | 是 |  |
| `sort` | `string` | 是 |  |
| `page` | `number` | 否 |  |
| `pageSize` | `number` | 否 |  |
| `total` | `number` | 否 |  |
| `totalPages` | `number` | 否 |  |
| `rows` | `MaterialRowOut[]` | 否 |  |
| `hasData` | `boolean` | 否 |  |

#### `GET /api/v1/yyt/materials/cover`

**素材封面图片（服务端代理，需登录）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `path` | query | `string` | 是 | 封面相对路径，来自素材明细的 coverPath |

**响应** `ApiResponse<unknown>`（前端取 `res.data`）

#### `GET /api/v1/yyt/materials/video`

**素材视频播放（服务端代理，支持 Range，需登录）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `path` | query | `string` | 是 | 视频相对路径，来自素材明细的 videoPath |

**响应** `ApiResponse<unknown>`（前端取 `res.data`）

#### `GET /api/v1/yyt/org/options`

**素材下钻的团队 / 小组 / 成员选项**

**响应** `ApiResponse<OrgOptionsOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `teams` | `OrgOptionOut[]` | 否 |  |
| `groups` | `OrgOptionOut[]` | 否 |  |
| `users` | `OrgOptionOut[]` | 否 |  |

#### `GET /api/v1/yyt/platforms`

**当前账号可用的平台与授权账户数**

**响应** `ApiResponse<PlatformOut[]>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `[].id` | `string` | 是 |  |
| `[].label` | `string` | 是 |  |
| `[].accountCount` | `number` | 否 |  |
| `[].reportSupported` | `boolean` | 否 |  |
| `[].ok` | `boolean` | 否 |  |

#### `GET /api/v1/yyt/reports/investment`

**投放报表大盘与分日趋势（巨量千川）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `startDate` | query | `string` | 是 | 统计开始日期 YYYY-MM-DD |
| `endDate` | query | `string` | 是 | 统计结束日期 YYYY-MM-DD |
| `platform` | query | `string` | 否 | 平台标识，目前仅支持 qianchuan |
| `advertiserId` | query | `string | null` | 否 | 千川广告账户 ID，可选 |
| `advertiserName` | query | `string | null` | 否 | 广告账户名称，仅用于展示回显 |
| `refresh` | query | `boolean` | 否 | 忽略缓存重新查询 |

**响应** `ApiResponse<InvestmentOverviewOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `platform` | `string` | 是 |  |
| `platformLabel` | `string` | 是 |  |
| `advertiserId` | `string \| null` | 否 |  |
| `advertiserName` | `string \| null` | 否 |  |
| `startDate` | `string` | 是 |  |
| `endDate` | `string` | 是 |  |
| `metrics` | `InvestmentMetricOut[]` | 否 |  |
| `trend` | `TrendPointOut[]` | 否 |  |
| `latestTime` | `string \| null` | 否 |  |
| `hasData` | `boolean` | 否 |  |

#### `GET /api/v1/yyt/tags`

**公共标签组与标签（素材明细筛选用）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `refresh` | query | `boolean` | 否 | 忽略缓存重新查询 |

**响应** `ApiResponse<TagGroupOut[]>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `[].id` | `string` | 是 |  |
| `[].name` | `string` | 是 |  |
| `[].tags` | `TagOptionOut[]` | 否 |  |

#### `GET /api/v1/yyt/tasks/report`

**任务报表汇总与分日趋势**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `startDate` | query | `string` | 是 | 统计开始日期 YYYY-MM-DD |
| `endDate` | query | `string` | 是 | 统计结束日期 YYYY-MM-DD |
| `reqType` | query | `number` | 否 | 1 发布的任务，2 被指派的任务 |
| `type` | query | `number` | 否 | 1 团队，2 小组，3 个人 |
| `dateType` | query | `number` | 否 | 1 下单日期，2 出片日期 |

**响应** `ApiResponse<TaskReportOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `reqType` | `number` | 是 |  |
| `type` | `number` | 是 |  |
| `dateType` | `number` | 是 |  |
| `startDate` | `string` | 是 |  |
| `endDate` | `string` | 是 |  |
| `totals` | `TaskTotalsOut` | 否 |  |
| `rows` | `TaskRowOut[]` | 否 |  |
| `trend` | `TaskTrendPointOut[]` | 否 |  |
| `hasData` | `boolean` | 否 |  |

#### `GET /api/v1/yyt/tasks/states`

**指定维度的任务视频审核状态分布**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `startDate` | query | `string` | 是 | 统计开始日期 YYYY-MM-DD |
| `endDate` | query | `string` | 是 | 统计结束日期 YYYY-MM-DD |
| `dimensionId` | query | `string` | 是 | 团队/小组/个人 ID |
| `reqType` | query | `number` | 否 | 1 发布的任务，2 被指派的任务 |
| `type` | query | `number` | 否 | 1 团队，2 小组，3 个人 |
| `dateType` | query | `number` | 否 | 1 下单日期，2 出片日期 |

**响应** `ApiResponse<TaskStatesOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `TaskStateOut[]` | 否 |  |

### 4.10 语音识别配置（4 个）

| 方法 | 路径 | 说明 | 鉴权 |
|---|---|---|---|
| `PUT` | `/api/v1/asr-config/chain` | 保存默认供应商与降级顺序（第一项为默认） | 🔒 |
| `GET` | `/api/v1/asr-config/providers` | 列出语音识别供应商与降级链（密钥脱敏） | 🔒 |
| `PUT` | `/api/v1/asr-config/providers` | 新增或更新语音识别供应商，下一次转写即生效 | 🔒 |
| `DELETE` | `/api/v1/asr-config/providers/{name}` | 删除语音识别供应商配置 | 🔒 |

#### `PUT /api/v1/asr-config/chain`

**保存默认供应商与降级顺序（第一项为默认）**

**请求体** `AsrChainIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `providers` | `string[]` | 否 |  |

**响应** `ApiResponse<AsrProvidersOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `providers` | `AsrProviderOut[]` | 否 |  |
| `chain` | `string[]` | 否 |  |
| `chainError` | `string` | 否 |  |
| `status` | `AsrStatusOut` | 是 |  |
| `local` | `AsrLocalStatusOut` | 是 |  |
| `recentFallbacks` | `AsrFallbackOut[]` | 否 |  |

#### `GET /api/v1/asr-config/providers`

**列出语音识别供应商与降级链（密钥脱敏）**

**响应** `ApiResponse<AsrProvidersOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `providers` | `AsrProviderOut[]` | 否 |  |
| `chain` | `string[]` | 否 |  |
| `chainError` | `string` | 否 |  |
| `status` | `AsrStatusOut` | 是 |  |
| `local` | `AsrLocalStatusOut` | 是 |  |
| `recentFallbacks` | `AsrFallbackOut[]` | 否 |  |

#### `PUT /api/v1/asr-config/providers`

**新增或更新语音识别供应商，下一次转写即生效**

**请求体** `AsrProviderSaveIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 是 |  |
| `apiKey` | `string` | 否 |  |
| `config` | `AsrHttpConfigIn` | 是 |  |

**响应** `ApiResponse<AsrProviderOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 是 |  |
| `source` | `string` | 否 | environment = 进程环境变量；database = 配置库；default = 默认值 |
| `config` | `AsrHttpConfigIn \| null` | 否 |  |
| `configError` | `string` | 否 |  |
| `available` | `boolean` | 否 |  |
| `reason` | `string` | 否 |  |
| `model` | `string` | 否 |  |
| `modelVersion` | `string` | 否 |  |
| `language` | `string` | 否 |  |
| `apiKeyConfigured` | `boolean` | 否 |  |
| `apiKeyMasked` | `string` | 否 |  |
| `apiKeyFingerprint` | `string` | 否 |  |

#### `DELETE /api/v1/asr-config/providers/{name}`

**删除语音识别供应商配置**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `name` | path | `string` | 是 |  |

**响应** `ApiResponse<AsrProvidersOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `providers` | `AsrProviderOut[]` | 否 |  |
| `chain` | `string[]` | 否 |  |
| `chainError` | `string` | 否 |  |
| `status` | `AsrStatusOut` | 是 |  |
| `local` | `AsrLocalStatusOut` | 是 |  |
| `recentFallbacks` | `AsrFallbackOut[]` | 否 |  |

### 4.11 导出（6 个）

| 方法 | 路径 | 说明 | 鉴权 |
|---|---|---|---|
| `GET` | `/api/v1/exports` | 我的导出记录 | 🔒 |
| `POST` | `/api/v1/exports` | 创建导出（异步生成，202） | 🔒 |
| `GET` | `/api/v1/exports/sources` | 可导出的数据源 | 🔒 |
| `GET` | `/api/v1/exports/{export_id}` | 导出详情 | 🔒 |
| `DELETE` | `/api/v1/exports/{export_id}` | 删除导出（连带产物） | 🔒 |
| `GET` | `/api/v1/exports/{export_id}/download` | 下载导出文件（本地驱动直出，远端驱动 307） | 🔒 |

#### `GET /api/v1/exports`

**我的导出记录**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `status` | query | `string | null` | 否 | 状态筛选：queued/running/succeeded/failed/… |
| `data_source` | query | `string | null` | 否 | 数据源筛选 |
| `page` | query | `number` | 否 | 页码，从 1 开始 |
| `pageSize` | query | `number` | 否 | 每页条数 |

**响应** `ApiResponse<Page<ExportOut>>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `ExportOut[]` | 是 | 当前页数据 |
| `total` | `number` | 是 | 总条数（用于分页器） |
| `page` | `number` | 是 | 当前页码，从 1 开始 |
| `pageSize` | `number` | 是 | 每页条数 |

#### `POST /api/v1/exports`

**创建导出（异步生成，202）**

**请求体** `CreateExportIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `dataSource` | `ExportSource` | 是 | 数据源，见 enums.ExportSource |
| `params` | `ExportParams` | 否 | 筛选条件；不填表示该源的全量 |

**响应** `ApiResponse<ExportOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `dataSource` | `string` | 是 |  |
| `params` | `Record<string, unknown>` | 否 |  |
| `status` | `string` | 是 |  |
| `rowCount` | `number` | 否 |  |
| `byteSize` | `number` | 否 |  |
| `error` | `string \| null` | 否 |  |
| `attempts` | `number` | 否 |  |
| `requestedBy` | `string` | 是 |  |
| `createdAt` | `string \| null` | 否 |  |
| `startedAt` | `string \| null` | 否 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `expiresAt` | `string \| null` | 否 |  |

#### `GET /api/v1/exports/sources`

**可导出的数据源**

**响应** `ApiResponse<ExportSourceOut[]>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `[].name` | `string` | 是 |  |
| `[].label` | `string` | 是 |  |
| `[].columns` | `string[]` | 是 | CSV 列，同时也是列顺序 |
| `[].permission` | `string \| null` | 否 | 导出该源额外需要的权限码；null 表示只需 export:read |

#### `GET /api/v1/exports/{export_id}`

**导出详情**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `export_id` | path | `string` | 是 |  |

**响应** `ApiResponse<ExportDetailOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `dataSource` | `string` | 是 |  |
| `params` | `Record<string, unknown>` | 否 |  |
| `status` | `string` | 是 |  |
| `rowCount` | `number` | 否 |  |
| `byteSize` | `number` | 否 |  |
| `error` | `string \| null` | 否 |  |
| `attempts` | `number` | 否 |  |
| `requestedBy` | `string` | 是 |  |
| `createdAt` | `string \| null` | 否 |  |
| `startedAt` | `string \| null` | 否 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `expiresAt` | `string \| null` | 否 |  |
| `downloadable` | `boolean` | 否 |  |

#### `DELETE /api/v1/exports/{export_id}`

**删除导出（连带产物）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `export_id` | path | `string` | 是 |  |

**响应** `ApiResponse<unknown>`（前端取 `res.data`）

#### `GET /api/v1/exports/{export_id}/download`

**下载导出文件（本地驱动直出，远端驱动 307）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `export_id` | path | `string` | 是 |  |

**响应** `ApiResponse<unknown>`（前端取 `res.data`）

### 4.12 消息中心（15 个）

| 方法 | 路径 | 说明 | 鉴权 |
|---|---|---|---|
| `GET` | `/api/v1/inbox/messages` | 我的收件箱（分页） | 🔒 |
| `POST` | `/api/v1/inbox/messages` | 发布消息通知（需 inbox:send） | 🔒 |
| `POST` | `/api/v1/inbox/messages/read-all` | 全部标记已读 | 🔒 |
| `POST` | `/api/v1/inbox/messages/{message_id}/read` | 标记一条消息已读（幂等） | 🔒 |
| `POST` | `/api/v1/inbox/notifications` | 投递站内通知（服务间，X-Inbox-Service-Token 校验） | 公开 |
| `GET` | `/api/v1/inbox/recipient-roles` | 接收人角色筛选项（需 inbox:send） | 🔒 |
| `GET` | `/api/v1/inbox/recipients` | 可选接收人（启用用户，分页，需 inbox:send） | 🔒 |
| `POST` | `/api/v1/inbox/service/recipients` | 服务间取人（X-Inbox-Service-Token 校验；按权限码或姓名精确匹配启用用户） | 公开 |
| `POST` | `/api/v1/inbox/service/todos` | 服务间开/更新待办（X-Inbox-Service-Token 校验，按 source+refKey+userId 幂等） | 公开 |
| `POST` | `/api/v1/inbox/service/todos/close` | 服务间关闭待办（X-Inbox-Service-Token 校验；按 todoId 或 source+refKey） | 公开 |
| `GET` | `/api/v1/inbox/summary` | 铃铛汇总：未读总数 + 最近 3 条未读 | 🔒 |
| `GET` | `/api/v1/inbox/todos` | 我的待办（分页，可按状态筛选） | 🔒 |
| `POST` | `/api/v1/inbox/todos/{todo_id}/complete` | 完成待办 | 🔒 |
| `POST` | `/api/v1/inbox/todos/{todo_id}/reopen` | 重新打开待办 | 🔒 |
| `GET` | `/api/v1/inbox/unread-count` | 未读总数（未读消息 + 待处理待办） | 🔒 |

#### `GET /api/v1/inbox/messages`

**我的收件箱（分页）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `unreadOnly` | query | `boolean` | 否 | 只看未读 |
| `page` | query | `number` | 否 | 页码，从 1 开始 |
| `pageSize` | query | `number` | 否 | 每页条数 |

**响应** `ApiResponse<Page<InboxMessageOut>>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `InboxMessageOut[]` | 是 | 当前页数据 |
| `total` | `number` | 是 | 总条数（用于分页器） |
| `page` | `number` | 是 | 当前页码，从 1 开始 |
| `pageSize` | `number` | 是 | 每页条数 |

#### `POST /api/v1/inbox/messages`

**发布消息通知（需 inbox:send）**

**请求体** `InboxSendIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `recipientIds` | `string[]` | 是 | 接收人用户 ID 列表（自动去重） |
| `title` | `string` | 是 | 标题 |
| `body` | `string` | 否 | 正文 |
| `feishuUrgent` | `boolean` | 否 | 是否同时发飞书应用内加急（未绑定飞书的收件人自动跳过） |

**响应** `ApiResponse<InboxNotificationOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `messageId` | `string` | 是 | 创建的消息 ID |
| `delivered` | `number` | 否 | 实际投递的收件人数（去重后） |
| `feishuUrgent` | `InboxFeishuUrgentOut \| null` | 否 | 飞书加急投递结果；未选该渠道时为 null |

#### `POST /api/v1/inbox/messages/read-all`

**全部标记已读**

**响应** `ApiResponse<InboxReadAllOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `updated` | `number` | 否 | 本次标记为已读的条数 |

#### `POST /api/v1/inbox/messages/{message_id}/read`

**标记一条消息已读（幂等）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `message_id` | path | `string` | 是 |  |

**响应** `ApiResponse<InboxMessageOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 消息 ID |
| `kind` | `"system" \| "direct"` | 否 | 消息类型：system / direct |
| `senderId` | `string \| null` | 否 | 发件人用户 ID；系统通知为 null |
| `senderName` | `string` | 否 | 发件人显示名 |
| `title` | `string` | 是 | 标题 |
| `body` | `string` | 否 | 正文 |
| `source` | `string` | 否 | 来源产品：workbench / creative 等 |
| `linkUrl` | `string \| null` | 否 | 点击消息要打开的站内链接（可选） |
| `createdAt` | `string` | 是 | 发送时间（UTC） |
| `readAt` | `string \| null` | 否 | 已读时间；未读为 null |

#### `POST /api/v1/inbox/notifications`

**投递站内通知（服务间，X-Inbox-Service-Token 校验）**

**请求体** `InboxNotificationIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `recipientIds` | `string[]` | 是 | 收件人用户 ID 列表（自动去重） |
| `title` | `string` | 是 | 标题 |
| `body` | `string` | 否 | 正文 |
| `linkUrl` | `string \| null` | 否 | 点击消息要打开的站内链接（可选） |
| `source` | `string` | 否 | 来源产品：workbench / creative 等 |
| `kind` | `"system" \| "direct"` | 否 | 消息类型，默认 system |
| `senderId` | `string \| null` | 否 | 发件人用户 ID（服务间调用可选） |
| `senderName` | `string` | 否 | 发件人显示名（服务间调用可选） |
| `channels` | `("inbox" \| "feishu_urgent")[]` | 否 | 通知渠道：inbox=站内信（默认；收件箱是权威记录，始终落库）；feishu_urgent=额外发飞书应用内加急（未绑定飞书的收件人跳过） |

**响应** `ApiResponse<InboxNotificationOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `messageId` | `string` | 是 | 创建的消息 ID |
| `delivered` | `number` | 否 | 实际投递的收件人数（去重后） |
| `feishuUrgent` | `InboxFeishuUrgentOut \| null` | 否 | 飞书加急投递结果；未选该渠道时为 null |

#### `GET /api/v1/inbox/recipient-roles`

**接收人角色筛选项（需 inbox:send）**

**响应** `ApiResponse<InboxRecipientRoleOut[]>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `[].id` | `string` | 是 | 角色 ID |
| `[].code` | `string` | 是 | 角色标识 |
| `[].name` | `string` | 是 | 角色名 |

#### `GET /api/v1/inbox/recipients`

**可选接收人（启用用户，分页，需 inbox:send）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `keyword` | query | `string` | 否 | 按姓名或账号搜索 |
| `roleId` | query | `string | null` | 否 | 按角色筛选 |
| `page` | query | `number` | 否 | 页码，从 1 开始 |
| `pageSize` | query | `number` | 否 | 每页条数 |

**响应** `ApiResponse<Page<InboxRecipientOut>>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `InboxRecipientOut[]` | 是 | 当前页数据 |
| `total` | `number` | 是 | 总条数（用于分页器） |
| `page` | `number` | 是 | 当前页码，从 1 开始 |
| `pageSize` | `number` | 是 | 每页条数 |

#### `POST /api/v1/inbox/service/recipients`

**服务间取人（X-Inbox-Service-Token 校验；按权限码或姓名精确匹配启用用户）**

**请求体** `InboxServiceRecipientsIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `permissionCodes` | `string[]` | 否 | 按权限码取启用用户（任一命中） |
| `names` | `string[]` | 否 | 按姓名/账号精确匹配启用用户 |
| `excludeUserIds` | `string[]` | 否 | 排除的用户 ID |

**响应** `ApiResponse<InboxServiceRecipientsOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `InboxRecipientRefOut[]` | 否 |  |

#### `POST /api/v1/inbox/service/todos`

**服务间开/更新待办（X-Inbox-Service-Token 校验，按 source+refKey+userId 幂等）**

**请求体** `InboxServiceTodoIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `userId` | `string` | 是 | 收件人用户 ID |
| `title` | `string` | 是 | 待办标题 |
| `body` | `string` | 否 | 说明 |
| `linkUrl` | `string \| null` | 否 | 点击跳转的站内路径 |
| `source` | `string` | 否 | 来源：teardown 等 |
| `refKey` | `string` | 是 | 业务幂等/关闭键：同 source + ref_key + user_id 为同一条待办 |

**响应** `ApiResponse<InboxServiceTodoOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 待办 ID |

#### `POST /api/v1/inbox/service/todos/close`

**服务间关闭待办（X-Inbox-Service-Token 校验；按 todoId 或 source+refKey）**

**请求体** `InboxServiceTodoCloseIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `todoId` | `string \| null` | 否 | 按待办 ID 关闭（与 source+refKey 二选一） |
| `source` | `string` | 否 | 来源 |
| `refKey` | `string` | 否 | 业务幂等/关闭键 |
| `userId` | `string \| null` | 否 | 可选：只关闭该用户的待办 |
| `cancelled` | `boolean` | 否 | true=取消（流程撤销），false=完成 |

**响应** `ApiResponse<InboxServiceTodoCloseOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `closed` | `number` | 否 | 本次关闭的待办条数 |

#### `GET /api/v1/inbox/summary`

**铃铛汇总：未读总数 + 最近 3 条未读**

**响应** `ApiResponse<InboxSummaryOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `count` | `number` | 否 | 未读总数 = 未读消息 + 待处理待办 |
| `unreadMessages` | `number` | 否 | 未读消息数 |
| `pendingTodos` | `number` | 否 | 待处理待办数 |
| `recent` | `InboxRecentItemOut[]` | 否 | 最近 3 条未读（未读消息 + 待处理待办，按时间倒序） |

#### `GET /api/v1/inbox/todos`

**我的待办（分页，可按状态筛选）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `status` | query | `"pending" | "done" | null` | 否 | pending=待处理 / done=已完成；不传=全部（不含已取消） |
| `page` | query | `number` | 否 | 页码，从 1 开始 |
| `pageSize` | query | `number` | 否 | 每页条数 |

**响应** `ApiResponse<Page<InboxTodoOut>>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `InboxTodoOut[]` | 是 | 当前页数据 |
| `total` | `number` | 是 | 总条数（用于分页器） |
| `page` | `number` | 是 | 当前页码，从 1 开始 |
| `pageSize` | `number` | 是 | 每页条数 |

#### `POST /api/v1/inbox/todos/{todo_id}/complete`

**完成待办**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `todo_id` | path | `string` | 是 |  |

**响应** `ApiResponse<InboxTodoOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 待办 ID |
| `title` | `string` | 是 | 待办标题 |
| `body` | `string` | 否 | 说明 |
| `linkUrl` | `string \| null` | 否 | 点击跳转的站内路径 |
| `source` | `string` | 否 | 来源：task_order 等 |
| `taskOrderId` | `string \| null` | 否 | 关联任务单 ID |
| `stepId` | `string \| null` | 否 | 关联任务单步骤 ID |
| `status` | `"pending" \| "done" \| "cancelled"` | 否 | pending / done / cancelled |
| `createdAt` | `string` | 是 | 创建时间（UTC） |
| `doneAt` | `string \| null` | 否 | 完成时间；未完成为 null |

#### `POST /api/v1/inbox/todos/{todo_id}/reopen`

**重新打开待办**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `todo_id` | path | `string` | 是 |  |

**响应** `ApiResponse<InboxTodoOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 待办 ID |
| `title` | `string` | 是 | 待办标题 |
| `body` | `string` | 否 | 说明 |
| `linkUrl` | `string \| null` | 否 | 点击跳转的站内路径 |
| `source` | `string` | 否 | 来源：task_order 等 |
| `taskOrderId` | `string \| null` | 否 | 关联任务单 ID |
| `stepId` | `string \| null` | 否 | 关联任务单步骤 ID |
| `status` | `"pending" \| "done" \| "cancelled"` | 否 | pending / done / cancelled |
| `createdAt` | `string` | 是 | 创建时间（UTC） |
| `doneAt` | `string \| null` | 否 | 完成时间；未完成为 null |

#### `GET /api/v1/inbox/unread-count`

**未读总数（未读消息 + 待处理待办）**

**响应** `ApiResponse<InboxUnreadCountOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `count` | `number` | 否 | 未读总数 = 未读消息 + 待处理待办 |
| `messages` | `number` | 否 | 未读消息数 |
| `todos` | `number` | 否 | 待处理待办数 |

### 4.13 资产库（49 个）

| 方法 | 路径 | 说明 | 鉴权 |
|---|---|---|---|
| `GET` | `/api/v1/library/assets` | 资产库列表（分页 + 分面） | 🔒 |
| `POST` | `/api/v1/library/assets/bulk` | 批量写：逐条判定，部分失败返回明细 | 🔒 |
| `POST` | `/api/v1/library/assets/from-generation` | 生成结果入库（落草稿箱，按 sourceKey 幂等） | 🔒 |
| `POST` | `/api/v1/library/assets/upload` | 上传图片 / 视频 / 音频 / 文本（流式，按内容秒传） | 🔒 |
| `PATCH` | `/api/v1/library/assets/{asset_id}` | 改名 / 换标签（不含可见性） | 🔒 |
| `DELETE` | `/api/v1/library/assets/{asset_id}` | 移入回收站（软删，可恢复） | 🔒 |
| `GET` | `/api/v1/library/assets/{asset_id}` | 资产详情（含标签与生成参数） | 🔒 |
| `GET` | `/api/v1/library/assets/{asset_id}/file` | 下载或预览原文件 | 🔒 |
| `GET` | `/api/v1/library/assets/{asset_id}/frame` | 视频截帧（指定时间点，image/jpeg） | 🔒 |
| `GET` | `/api/v1/library/assets/{asset_id}/large` | 读取悬浮大图（长边 1280 的派生图） | 🔒 |
| `GET` | `/api/v1/library/assets/{asset_id}/preview` | 受控公共预览（视频给派生流） | 🔒 |
| `POST` | `/api/v1/library/assets/{asset_id}/purpose` | 设置用途：普通素材 / 模板案例 | 🔒 |
| `GET` | `/api/v1/library/assets/{asset_id}/stream` | 浏览器兼容视频预览（派生流，不改原片） | 🔒 |
| `GET` | `/api/v1/library/assets/{asset_id}/text` | 读取文本正文与当前版本 | 🔒 |
| `PUT` | `/api/v1/library/assets/{asset_id}/text` | 在线编辑文本（追加一版，可带 expectedVersion 防覆盖） | 🔒 |
| `GET` | `/api/v1/library/assets/{asset_id}/text/raw` | 纯文本取件（text/plain + nosniff） | 🔒 |
| `POST` | `/api/v1/library/assets/{asset_id}/text/restore` | 恢复历史版本（写成新的一版，不改历史行） | 🔒 |
| `GET` | `/api/v1/library/assets/{asset_id}/text/versions` | 文本版本历史（默认不带正文） | 🔒 |
| `GET` | `/api/v1/library/assets/{asset_id}/text/versions/{number}` | 读取某一历史版本正文 | 🔒 |
| `GET` | `/api/v1/library/assets/{asset_id}/thumbnail` | 读取缩略图 | 🔒 |
| `GET` | `/api/v1/library/downloads` | 我最近发起的打包任务 | 🔒 |
| `POST` | `/api/v1/library/downloads` | 发起批量打包（异步，返回任务） | 🔒 |
| `GET` | `/api/v1/library/downloads/{job_id}` | 打包任务状态 | 🔒 |
| `GET` | `/api/v1/library/downloads/{job_id}/file` | 取打包好的 zip | 🔒 |
| `POST` | `/api/v1/library/drafts/{asset_id}/approve` | 草稿采纳：进入个人素材库 | 🔒 |
| `POST` | `/api/v1/library/drafts/{asset_id}/reject` | 草稿驳回：进回收站，可恢复回草稿 | 🔒 |
| `GET` | `/api/v1/library/facets` | 资产库分面统计 | 🔒 |
| `GET` | `/api/v1/library/groups` | 我的小组（含是否负责人） | 🔒 |
| `PUT` | `/api/v1/library/groups/{group_id}/leaders` | 设置小组负责人（整体替换） | 🔒 |
| `POST` | `/api/v1/library/packs` | 建封装：把一组素材打成一个包 | 🔒 |
| `GET` | `/api/v1/library/packs` | 封装列表（模板库选择器用） | 🔒 |
| `GET` | `/api/v1/library/packs/page` | 封装列表（分页，模板库选择器用） | 🔒 |
| `PATCH` | `/api/v1/library/packs/{pack_id}` | 改封装（名字 / 成员） | 🔒 |
| `GET` | `/api/v1/library/packs/{pack_id}` | 封装详情（成员与预览） | 🔒 |
| `GET` | `/api/v1/library/selection` | 选择器：只返回库内资产 | 🔒 |
| `POST` | `/api/v1/library/share-requests` | 发起共享 / 撤销共享申请 | 🔒 |
| `GET` | `/api/v1/library/share-requests` | 申请单列表（我提交的 / 待我审核） | 🔒 |
| `POST` | `/api/v1/library/share-requests/{request_id}/approve` | 通过申请 | 🔒 |
| `POST` | `/api/v1/library/share-requests/{request_id}/cancel` | 撤回自己提交的申请 | 🔒 |
| `POST` | `/api/v1/library/share-requests/{request_id}/reject` | 驳回申请 | 🔒 |
| `POST` | `/api/v1/library/source-videos` | 上传模板库参考视频（只收视频） | 🔒 |
| `GET` | `/api/v1/library/tags` | 标签列表（两级平铺，含当前入口的素材数，按添加时间排序） | 🔒 |
| `POST` | `/api/v1/library/tags` | 新建标签（同名返回已有那条） | 🔒 |
| `PATCH` | `/api/v1/library/tags/{tag_id}` | 重命名标签（不做隐式合并） | 🔒 |
| `DELETE` | `/api/v1/library/tags/{tag_id}` | 删除标签（旗下子级提升一级，资产不受影响） | 🔒 |
| `PATCH` | `/api/v1/library/tags/{tag_id}/parent` | 移动标签层级（parentId 为空则提升为一级，最多两级） | 🔒 |
| `POST` | `/api/v1/library/text-assets` | 站内新建文本资产（直接写正文，不传文件） | 🔒 |
| `DELETE` | `/api/v1/library/trash/{asset_id}` | 彻底删除（不可逆，先过引用检查） | 🔒 |
| `POST` | `/api/v1/library/trash/{asset_id}/restore` | 从回收站恢复（强制回到个人库，不恢复共享） | 🔒 |

#### `GET /api/v1/library/assets`

**资产库列表（分页 + 分面）**

`state=draft|trash` 时忽略 `library`：草稿与回收站不在任何可见范围内。

代审 / 管理员看全量靠权限点（`library:draft:review` / `library:delete:any`），
不靠一个 `mine=false` 参数——参数能被任何人传，权限点不能。

`purpose=case` 是**案例池**入口：只有持 `library:case:read` 的人能浏览全部
案例。默认反过来——不传就从普通列表里排除案例，否则每个人打开「全部」都会
看到一堆模板的展示素材，还会把它们算进自己的数量。

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `library` | query | `LibraryTab` | 否 |  |
| `state` | query | `LibraryAssetState` | 否 |  |
| `kind` | query | `LibraryAssetKind | null` | 否 |  |
| `tagIds` | query | `string[] | null` | 否 |  |
| `keyword` | query | `string` | 否 |  |
| `sort` | query | `AssetSort` | 否 |  |
| `origin` | query | `LibraryAssetOrigin[] | null` | 否 |  |
| `purpose` | query | `string | null` | 否 |  |
| `includeFacets` | query | `boolean` | 否 | 是否在列表响应里附带分面统计（默认否，侧栏用 /library/facets） |
| `page` | query | `number` | 否 | 页码，从 1 开始 |
| `pageSize` | query | `number` | 否 | 每页条数 |

**响应** `ApiResponse<LibraryAssetPage>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `LibraryAssetOut[]` | 否 |  |
| `total` | `number` | 否 |  |
| `page` | `number` | 否 |  |
| `pageSize` | `number` | 否 |  |
| `facets` | `LibraryFacets` | 否 |  |

#### `POST /api/v1/library/assets/bulk`

**批量写：逐条判定，部分失败返回明细**

**请求体** `BulkIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `ids` | `string[]` | 是 |  |
| `action` | `BulkAction` | 是 |  |
| `payload` | `Record<string, unknown>` | 否 |  |
| `expectedVersions` | `Record<string, number>` | 否 |  |

**响应** `ApiResponse<BulkOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `succeeded` | `number` | 否 |  |
| `failed` | `number` | 否 |  |
| `results` | `BulkItemResult[]` | 否 |  |

#### `POST /api/v1/library/assets/from-generation`

**生成结果入库（落草稿箱，按 sourceKey 幂等）**

`state=draft` / `visibility=personal` 由服务层强制，入参给不了。

命中幂等（同一个 `sourceKey`，或同一份字节已在该 owner 的库里）时返回
**200 + `created=false`**：调用方据此知道「这条已经入过库了」，不必再关联一次。

**请求体** `FromGenerationIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `sourceModule` | `string` | 是 |  |
| `sourceTaskId` | `string` | 是 |  |
| `sourceKey` | `string` | 是 |  |
| `kind` | `GenerationKind` | 是 |  |
| `name` | `string` | 否 |  |
| `storageKey` | `string` | 否 |  |
| `archiveKey` | `string` | 否 |  |
| `sourceUrl` | `string` | 否 |  |
| `mimeType` | `string` | 否 |  |
| `sizeBytes` | `number` | 否 |  |
| `tagIds` | `string[]` | 否 |  |
| `generation` | `GenerationSnapshotIn` | 否 |  |

**响应** `ApiResponse<IngestOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `assetId` | `string` | 是 |  |
| `created` | `boolean` | 是 |  |

#### `POST /api/v1/library/assets/upload`

**上传图片 / 视频 / 音频 / 文本（流式，按内容秒传）**

使用者自己挑文件上传：图片 / 视频（.mp4）/ 音频 / 文本，一律 `origin=upload`。

视频为什么**还**有一个 `/source-videos`：分开的理由不是「类型不同」，而是
**来源语义不同**。模板库的参考原片需要 `origin=template_source` 才能在切换后
继续被模板封装挑中；而这里的视频是普通素材，来源由本接口写死为 `upload`，
不会混进「原片」那一档。两条路径都写死来源，前端没有传 origin 的入口。

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `filename` | query | `string` | 是 |  |
| `kind` | query | `UploadKind` | 否 |  |
| `sourceKey` | query | `string | null` | 否 |  |
| `purpose` | query | `string | null` | 否 |  |

**响应** `ApiResponse<LibraryAssetOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `kind` | `LibraryAssetKind` | 是 |  |
| `purpose` | `string` | 否 |  |
| `origin` | `string` | 是 | upload / generated / template_source / imported / mixcut |
| `mimeType` | `string \| null` | 否 |  |
| `sizeBytes` | `number` | 否 |  |
| `durationSec` | `number \| null` | 否 |  |
| `hasAudio` | `boolean` | 否 |  |
| `ownerId` | `string` | 是 |  |
| `ownerName` | `string \| null` | 否 |  |
| `visibility` | `LibraryVisibility` | 是 |  |
| `state` | `LibraryAssetState` | 是 |  |
| `stateVersion` | `number` | 否 |  |
| `coverUrl` | `string \| null` | 否 |  |
| `url` | `string` | 否 |  |
| `previewUrl` | `string \| null` | 否 |  |
| `streamUrl` | `string \| null` | 否 |  |
| `width` | `number \| null` | 否 |  |
| `height` | `number \| null` | 否 |  |
| `groupIds` | `string[]` | 否 |  |
| `tags` | `LibraryTagOut[]` | 否 |  |
| `trashReason` | `string \| null` | 否 |  |
| `trashExpiresAt` | `string \| null` | 否 |  |
| `textExcerpt` | `string \| null` | 否 |  |
| `textVersion` | `number` | 否 |  |
| `textUrl` | `string \| null` | 否 |  |
| `memberCount` | `number` | 否 |  |
| `packId` | `string \| null` | 否 |  |
| `packName` | `string \| null` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string \| null` | 否 |  |

#### `PATCH /api/v1/library/assets/{asset_id}`

**改名 / 换标签（不含可见性）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `asset_id` | path | `string` | 是 |  |

**请求体** `AssetPatchIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string \| null` | 否 |  |
| `tagIds` | `string[] \| null` | 否 |  |
| `expectedVersion` | `number \| null` | 否 |  |

**响应** `ApiResponse<LibraryAssetDetailOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `kind` | `LibraryAssetKind` | 是 |  |
| `purpose` | `string` | 否 |  |
| `origin` | `string` | 是 | upload / generated / template_source / imported / mixcut |
| `mimeType` | `string \| null` | 否 |  |
| `sizeBytes` | `number` | 否 |  |
| `durationSec` | `number \| null` | 否 |  |
| `hasAudio` | `boolean` | 否 |  |
| `ownerId` | `string` | 是 |  |
| `ownerName` | `string \| null` | 否 |  |
| `visibility` | `LibraryVisibility` | 是 |  |
| `state` | `LibraryAssetState` | 是 |  |
| `stateVersion` | `number` | 否 |  |
| `coverUrl` | `string \| null` | 否 |  |
| `url` | `string` | 否 |  |
| `previewUrl` | `string \| null` | 否 |  |
| `streamUrl` | `string \| null` | 否 |  |
| `width` | `number \| null` | 否 |  |
| `height` | `number \| null` | 否 |  |
| `groupIds` | `string[]` | 否 |  |
| `tags` | `LibraryTagOut[]` | 否 |  |
| `trashReason` | `string \| null` | 否 |  |
| `trashExpiresAt` | `string \| null` | 否 |  |
| `textExcerpt` | `string \| null` | 否 |  |
| `textVersion` | `number` | 否 |  |
| `textUrl` | `string \| null` | 否 |  |
| `memberCount` | `number` | 否 |  |
| `packId` | `string \| null` | 否 |  |
| `packName` | `string \| null` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string \| null` | 否 |  |
| `groups` | `LibraryGroupRef[]` | 否 |  |
| `packItems` | `PackMemberOut[]` | 否 |  |
| `generation` | `LibraryGenerationOut \| null` | 否 |  |
| `references` | `string[] \| null` | 否 |  |
| `shareHistory` | `ShareHistoryItem[]` | 否 |  |
| `archive` | `LibraryArchiveOut \| null` | 否 |  |
| `reviewedBy` | `string \| null` | 否 |  |
| `reviewedAt` | `string \| null` | 否 |  |
| `rejectReason` | `string \| null` | 否 |  |
| `trashedFromState` | `string \| null` | 否 |  |

#### `DELETE /api/v1/library/assets/{asset_id}`

**移入回收站（软删，可恢复）**

删除矩阵见设计 §3.4。

已共享返回 409 `SHARED_ASSET_NOT_DELETABLE`，`details.canRevokeAndDelete`
告诉前端要不要把按钮换成「撤销共享并删除」。判定与执行共用同一个条件，
前端不自己算。

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `asset_id` | path | `string` | 是 |  |
| `revokeOwnGroupShare` | query | `boolean` | 否 | 组长的窄口：本人所有、仅共享给本组时，一步撤销共享并删除 |
| `revokeShared` | query | `boolean` | 否 | 所有者的合并动作：删除已共享给团队/小组的资产时，自动写一条已通过的自审撤销单并移入回收站；理由可省略 |
| `reason` | query | `string` | 否 |  |

**响应** `ApiResponse<null>`（前端取 `res.data`）

#### `GET /api/v1/library/assets/{asset_id}`

**资产详情（含标签与生成参数）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `asset_id` | path | `string` | 是 |  |

**响应** `ApiResponse<LibraryAssetDetailOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `kind` | `LibraryAssetKind` | 是 |  |
| `purpose` | `string` | 否 |  |
| `origin` | `string` | 是 | upload / generated / template_source / imported / mixcut |
| `mimeType` | `string \| null` | 否 |  |
| `sizeBytes` | `number` | 否 |  |
| `durationSec` | `number \| null` | 否 |  |
| `hasAudio` | `boolean` | 否 |  |
| `ownerId` | `string` | 是 |  |
| `ownerName` | `string \| null` | 否 |  |
| `visibility` | `LibraryVisibility` | 是 |  |
| `state` | `LibraryAssetState` | 是 |  |
| `stateVersion` | `number` | 否 |  |
| `coverUrl` | `string \| null` | 否 |  |
| `url` | `string` | 否 |  |
| `previewUrl` | `string \| null` | 否 |  |
| `streamUrl` | `string \| null` | 否 |  |
| `width` | `number \| null` | 否 |  |
| `height` | `number \| null` | 否 |  |
| `groupIds` | `string[]` | 否 |  |
| `tags` | `LibraryTagOut[]` | 否 |  |
| `trashReason` | `string \| null` | 否 |  |
| `trashExpiresAt` | `string \| null` | 否 |  |
| `textExcerpt` | `string \| null` | 否 |  |
| `textVersion` | `number` | 否 |  |
| `textUrl` | `string \| null` | 否 |  |
| `memberCount` | `number` | 否 |  |
| `packId` | `string \| null` | 否 |  |
| `packName` | `string \| null` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string \| null` | 否 |  |
| `groups` | `LibraryGroupRef[]` | 否 |  |
| `packItems` | `PackMemberOut[]` | 否 |  |
| `generation` | `LibraryGenerationOut \| null` | 否 |  |
| `references` | `string[] \| null` | 否 |  |
| `shareHistory` | `ShareHistoryItem[]` | 否 |  |
| `archive` | `LibraryArchiveOut \| null` | 否 |  |
| `reviewedBy` | `string \| null` | 否 |  |
| `reviewedAt` | `string \| null` | 否 |  |
| `rejectReason` | `string \| null` | 否 |  |
| `trashedFromState` | `string \| null` | 否 |  |

#### `GET /api/v1/library/assets/{asset_id}/file`

**下载或预览原文件**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `asset_id` | path | `string` | 是 |  |

**响应** `ApiResponse<unknown>`（前端取 `res.data`）

#### `GET /api/v1/library/assets/{asset_id}/frame`

**视频截帧（指定时间点，image/jpeg）**

模板封装截帧换元素 / 模板库帧源预览：按可读性取视频指定时间点的一帧。

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `asset_id` | path | `string` | 是 |  |
| `timeSec` | query | `number` | 否 |  |

**响应** `ApiResponse<unknown>`（前端取 `res.data`）

#### `GET /api/v1/library/assets/{asset_id}/large`

**读取悬浮大图（长边 1280 的派生图）**

网格里悬停时看细节用的那一张。

封面（`/thumbnail`）只有 360×240，几十像素的方块看不清产品图；
原图（`/file`）平均 2.6MB、悬停一次拉一次。这一档是折中：
长边 1280 的派生 JPEG，几百 KB，按内容摘要缓存 —— 同一份原图只生成一次。

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `asset_id` | path | `string` | 是 |  |

**响应** `ApiResponse<unknown>`（前端取 `res.data`）

#### `GET /api/v1/library/assets/{asset_id}/preview`

**受控公共预览（视频给派生流）**

旧库把「非本人的公共原片」的 url 改写成 `/assets/{id}/preview`；v2 补同款。

可见性仍由 `load_visible` 判定，这个端点不额外发权限，只负责「视频别给原件」。

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `asset_id` | path | `string` | 是 |  |

**响应** `ApiResponse<unknown>`（前端取 `res.data`）

#### `POST /api/v1/library/assets/{asset_id}/purpose`

**设置用途：普通素材 / 模板案例**

把素材移入案例池（`purpose=case`）或移回普通素材（空串）。

「选已有素材当案例」走这个接口：字节不复制，模板引用的仍是同一个 id。
移入案例池要 `library:case:write`——它会改变这条素材的可见范围，
不是一次普通的改名。

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `asset_id` | path | `string` | 是 |  |

**请求体** `SetPurposeIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `purpose` | `string` | 否 |  |
| `expectedVersion` | `number \| null` | 否 |  |

**响应** `ApiResponse<LibraryAssetOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `kind` | `LibraryAssetKind` | 是 |  |
| `purpose` | `string` | 否 |  |
| `origin` | `string` | 是 | upload / generated / template_source / imported / mixcut |
| `mimeType` | `string \| null` | 否 |  |
| `sizeBytes` | `number` | 否 |  |
| `durationSec` | `number \| null` | 否 |  |
| `hasAudio` | `boolean` | 否 |  |
| `ownerId` | `string` | 是 |  |
| `ownerName` | `string \| null` | 否 |  |
| `visibility` | `LibraryVisibility` | 是 |  |
| `state` | `LibraryAssetState` | 是 |  |
| `stateVersion` | `number` | 否 |  |
| `coverUrl` | `string \| null` | 否 |  |
| `url` | `string` | 否 |  |
| `previewUrl` | `string \| null` | 否 |  |
| `streamUrl` | `string \| null` | 否 |  |
| `width` | `number \| null` | 否 |  |
| `height` | `number \| null` | 否 |  |
| `groupIds` | `string[]` | 否 |  |
| `tags` | `LibraryTagOut[]` | 否 |  |
| `trashReason` | `string \| null` | 否 |  |
| `trashExpiresAt` | `string \| null` | 否 |  |
| `textExcerpt` | `string \| null` | 否 |  |
| `textVersion` | `number` | 否 |  |
| `textUrl` | `string \| null` | 否 |  |
| `memberCount` | `number` | 否 |  |
| `packId` | `string \| null` | 否 |  |
| `packName` | `string \| null` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string \| null` | 否 |  |

#### `GET /api/v1/library/assets/{asset_id}/stream`

**浏览器兼容视频预览（派生流，不改原片）**

模板库悬停/播放用的取件口。旧库在 `/assets/{id}/stream`，v2 补在同位置。

`/file` 给的是原件，`/stream` 给的是 H.264 8-bit 派生版，两者不能互相代替：
10-bit 原片 Chrome 解不了，而把原件当「预览」发给别人等于放行整份下载。

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `asset_id` | path | `string` | 是 |  |

**响应** `ApiResponse<unknown>`（前端取 `res.data`）

#### `GET /api/v1/library/assets/{asset_id}/text`

**读取文本正文与当前版本**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `asset_id` | path | `string` | 是 |  |

**响应** `ApiResponse<TextAssetOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `content` | `string` | 是 |  |
| `version` | `number` | 是 |  |
| `sha256` | `string` | 是 |  |
| `sizeBytes` | `number` | 是 |  |
| `excerpt` | `string` | 是 |  |
| `updatedAt` | `string \| null` | 否 |  |

#### `PUT /api/v1/library/assets/{asset_id}/text`

**在线编辑文本（追加一版，可带 expectedVersion 防覆盖）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `asset_id` | path | `string` | 是 |  |

**请求体** `TextAssetUpdateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `content` | `string` | 是 |  |
| `expectedVersion` | `number \| null` | 否 |  |
| `note` | `string` | 否 |  |

**响应** `ApiResponse<TextAssetOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `content` | `string` | 是 |  |
| `version` | `number` | 是 |  |
| `sha256` | `string` | 是 |  |
| `sizeBytes` | `number` | 是 |  |
| `excerpt` | `string` | 是 |  |
| `updatedAt` | `string \| null` | 否 |  |

#### `GET /api/v1/library/assets/{asset_id}/text/raw`

**纯文本取件（text/plain + nosniff）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `asset_id` | path | `string` | 是 |  |

**响应** `ApiResponse<unknown>`（前端取 `res.data`）

#### `POST /api/v1/library/assets/{asset_id}/text/restore`

**恢复历史版本（写成新的一版，不改历史行）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `asset_id` | path | `string` | 是 |  |

**请求体** `TextAssetRestoreIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `version` | `number` | 是 |  |
| `expectedVersion` | `number \| null` | 否 |  |

**响应** `ApiResponse<TextAssetOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `content` | `string` | 是 |  |
| `version` | `number` | 是 |  |
| `sha256` | `string` | 是 |  |
| `sizeBytes` | `number` | 是 |  |
| `excerpt` | `string` | 是 |  |
| `updatedAt` | `string \| null` | 否 |  |

#### `GET /api/v1/library/assets/{asset_id}/text/versions`

**文本版本历史（默认不带正文）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `asset_id` | path | `string` | 是 |  |

**响应** `ApiResponse<TextAssetVersionOut[]>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `[].version` | `number` | 是 |  |
| `[].sha256` | `string` | 是 |  |
| `[].sizeBytes` | `number` | 是 |  |
| `[].excerpt` | `string` | 是 |  |
| `[].note` | `string` | 否 |  |
| `[].createdBy` | `string` | 是 |  |
| `[].createdAt` | `string` | 是 |  |
| `[].content` | `string \| null` | 否 |  |

#### `GET /api/v1/library/assets/{asset_id}/text/versions/{number}`

**读取某一历史版本正文**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `asset_id` | path | `string` | 是 |  |
| `number` | path | `number` | 是 |  |

**响应** `ApiResponse<TextAssetVersionOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `version` | `number` | 是 |  |
| `sha256` | `string` | 是 |  |
| `sizeBytes` | `number` | 是 |  |
| `excerpt` | `string` | 是 |  |
| `note` | `string` | 否 |  |
| `createdBy` | `string` | 是 |  |
| `createdAt` | `string` | 是 |  |
| `content` | `string \| null` | 否 |  |

#### `GET /api/v1/library/assets/{asset_id}/thumbnail`

**读取缩略图**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `asset_id` | path | `string` | 是 |  |

**响应** `ApiResponse<unknown>`（前端取 `res.data`）

#### `GET /api/v1/library/downloads`

**我最近发起的打包任务**

**响应** `ApiResponse<DownloadJobOut[]>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `[].id` | `string` | 是 |  |
| `[].status` | `string` | 是 |  |
| `[].assetCount` | `number` | 否 |  |
| `[].sizeBytes` | `number` | 否 |  |
| `[].error` | `string` | 否 |  |
| `[].downloadUrl` | `string \| null` | 否 |  |
| `[].expiresAt` | `string \| null` | 否 |  |
| `[].createdAt` | `string` | 是 |  |
| `[].finishedAt` | `string \| null` | 否 |  |
| `[].skipped` | `DownloadSkip[]` | 否 |  |

#### `POST /api/v1/library/downloads`

**发起批量打包（异步，返回任务）**

**可见即可下载**：能看见的 `state=active` 条目都能进包。

草稿与回收站里的 id 不整单失败，而是在 `skipped` 里逐条给原因。
超限（100 项 / 2GB）返回 413，`details` 带 `limit` 与 `actual`。

**请求体** `DownloadIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `ids` | `string[]` | 是 |  |

**响应** `ApiResponse<DownloadJobOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `status` | `string` | 是 |  |
| `assetCount` | `number` | 否 |  |
| `sizeBytes` | `number` | 否 |  |
| `error` | `string` | 否 |  |
| `downloadUrl` | `string \| null` | 否 |  |
| `expiresAt` | `string \| null` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `skipped` | `DownloadSkip[]` | 否 |  |

#### `GET /api/v1/library/downloads/{job_id}`

**打包任务状态**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `job_id` | path | `string` | 是 |  |

**响应** `ApiResponse<DownloadJobOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `status` | `string` | 是 |  |
| `assetCount` | `number` | 否 |  |
| `sizeBytes` | `number` | 否 |  |
| `error` | `string` | 否 |  |
| `downloadUrl` | `string \| null` | 否 |  |
| `expiresAt` | `string \| null` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `skipped` | `DownloadSkip[]` | 否 |  |

#### `GET /api/v1/library/downloads/{job_id}/file`

**取打包好的 zip**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `job_id` | path | `string` | 是 |  |

**响应** `ApiResponse<unknown>`（前端取 `res.data`）

#### `POST /api/v1/library/drafts/{asset_id}/approve`

**草稿采纳：进入个人素材库**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `asset_id` | path | `string` | 是 |  |

**请求体** `DraftDecisionIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `reason` | `string` | 否 |  |
| `expectedVersion` | `number \| null` | 否 |  |

**响应** `ApiResponse<LibraryAssetDetailOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `kind` | `LibraryAssetKind` | 是 |  |
| `purpose` | `string` | 否 |  |
| `origin` | `string` | 是 | upload / generated / template_source / imported / mixcut |
| `mimeType` | `string \| null` | 否 |  |
| `sizeBytes` | `number` | 否 |  |
| `durationSec` | `number \| null` | 否 |  |
| `hasAudio` | `boolean` | 否 |  |
| `ownerId` | `string` | 是 |  |
| `ownerName` | `string \| null` | 否 |  |
| `visibility` | `LibraryVisibility` | 是 |  |
| `state` | `LibraryAssetState` | 是 |  |
| `stateVersion` | `number` | 否 |  |
| `coverUrl` | `string \| null` | 否 |  |
| `url` | `string` | 否 |  |
| `previewUrl` | `string \| null` | 否 |  |
| `streamUrl` | `string \| null` | 否 |  |
| `width` | `number \| null` | 否 |  |
| `height` | `number \| null` | 否 |  |
| `groupIds` | `string[]` | 否 |  |
| `tags` | `LibraryTagOut[]` | 否 |  |
| `trashReason` | `string \| null` | 否 |  |
| `trashExpiresAt` | `string \| null` | 否 |  |
| `textExcerpt` | `string \| null` | 否 |  |
| `textVersion` | `number` | 否 |  |
| `textUrl` | `string \| null` | 否 |  |
| `memberCount` | `number` | 否 |  |
| `packId` | `string \| null` | 否 |  |
| `packName` | `string \| null` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string \| null` | 否 |  |
| `groups` | `LibraryGroupRef[]` | 否 |  |
| `packItems` | `PackMemberOut[]` | 否 |  |
| `generation` | `LibraryGenerationOut \| null` | 否 |  |
| `references` | `string[] \| null` | 否 |  |
| `shareHistory` | `ShareHistoryItem[]` | 否 |  |
| `archive` | `LibraryArchiveOut \| null` | 否 |  |
| `reviewedBy` | `string \| null` | 否 |  |
| `reviewedAt` | `string \| null` | 否 |  |
| `rejectReason` | `string \| null` | 否 |  |
| `trashedFromState` | `string \| null` | 否 |  |

#### `POST /api/v1/library/drafts/{asset_id}/reject`

**草稿驳回：进回收站，可恢复回草稿**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `asset_id` | path | `string` | 是 |  |

**请求体** `DraftDecisionIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `reason` | `string` | 否 |  |
| `expectedVersion` | `number \| null` | 否 |  |

**响应** `ApiResponse<LibraryAssetDetailOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `kind` | `LibraryAssetKind` | 是 |  |
| `purpose` | `string` | 否 |  |
| `origin` | `string` | 是 | upload / generated / template_source / imported / mixcut |
| `mimeType` | `string \| null` | 否 |  |
| `sizeBytes` | `number` | 否 |  |
| `durationSec` | `number \| null` | 否 |  |
| `hasAudio` | `boolean` | 否 |  |
| `ownerId` | `string` | 是 |  |
| `ownerName` | `string \| null` | 否 |  |
| `visibility` | `LibraryVisibility` | 是 |  |
| `state` | `LibraryAssetState` | 是 |  |
| `stateVersion` | `number` | 否 |  |
| `coverUrl` | `string \| null` | 否 |  |
| `url` | `string` | 否 |  |
| `previewUrl` | `string \| null` | 否 |  |
| `streamUrl` | `string \| null` | 否 |  |
| `width` | `number \| null` | 否 |  |
| `height` | `number \| null` | 否 |  |
| `groupIds` | `string[]` | 否 |  |
| `tags` | `LibraryTagOut[]` | 否 |  |
| `trashReason` | `string \| null` | 否 |  |
| `trashExpiresAt` | `string \| null` | 否 |  |
| `textExcerpt` | `string \| null` | 否 |  |
| `textVersion` | `number` | 否 |  |
| `textUrl` | `string \| null` | 否 |  |
| `memberCount` | `number` | 否 |  |
| `packId` | `string \| null` | 否 |  |
| `packName` | `string \| null` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string \| null` | 否 |  |
| `groups` | `LibraryGroupRef[]` | 否 |  |
| `packItems` | `PackMemberOut[]` | 否 |  |
| `generation` | `LibraryGenerationOut \| null` | 否 |  |
| `references` | `string[] \| null` | 否 |  |
| `shareHistory` | `ShareHistoryItem[]` | 否 |  |
| `archive` | `LibraryArchiveOut \| null` | 否 |  |
| `reviewedBy` | `string \| null` | 否 |  |
| `reviewedAt` | `string \| null` | 否 |  |
| `rejectReason` | `string \| null` | 否 |  |
| `trashedFromState` | `string \| null` | 否 |  |

#### `GET /api/v1/library/facets`

**资产库分面统计**

给「不加载列表也要显示角标」的页面用（侧栏、首页卡片）。

**响应** `ApiResponse<LibraryFacets>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `all` | `number` | 否 |  |
| `personal` | `number` | 否 |  |
| `group` | `number` | 否 |  |
| `team` | `number` | 否 |  |
| `drafts` | `number` | 否 |  |
| `trash` | `number` | 否 |  |

#### `GET /api/v1/library/groups`

**我的小组（含是否负责人）**

前端用它渲染「小组素材库」的分组筛选与审批入口。

不直接调用 `/identity/groups`：那个接口要 `identity:group:read`，
普通成员没有；而且它返回全站小组，会泄露别人的组织结构。

**响应** `ApiResponse<LibraryGroupOut[]>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `[].id` | `string` | 是 |  |
| `[].name` | `string` | 否 |  |
| `[].isLeader` | `boolean` | 否 |  |

#### `PUT /api/v1/library/groups/{group_id}/leaders`

**设置小组负责人（整体替换）**

负责人表现在只服务删除窄口与 `isLeader` 展示；审批资格改由三个审批权限点
按申请目标范围判定（`_can_approve_target`），本接口仍由全站审批码守护。

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `group_id` | path | `string` | 是 |  |

**请求体** `GroupLeadersIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `userIds` | `string[]` | 否 |  |

**响应** `ApiResponse<string[]>`（前端取 `res.data`）

#### `POST /api/v1/library/packs`

**建封装：把一组素材打成一个包**

成员的选择顺序就是包内顺序；包自动继承成员的**共同标签**。

包本身是一行 `kind=pack` 的资产（没有自己的字节），所以列表/标签/删除
都走既有路径，不为它单开分支。

**请求体** `PackIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 否 |  |
| `assetIds` | `string[]` | 是 |  |

**响应** `ApiResponse<PackOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `coverUrl` | `string \| null` | 否 |  |
| `memberCount` | `number` | 否 |  |
| `stateVersion` | `number` | 否 |  |
| `tagIds` | `string[]` | 否 |  |
| `members` | `PackMemberOut[]` | 否 |  |

#### `GET /api/v1/library/packs`

**封装列表（模板库选择器用）**

`tagIds` 传**槽位的候选标签**。

- `mode=any`（默认）：与包内成员标签有交集就返回 —— 「这个包能不能填这一格」；
- `mode=all`：成员标签的并集要覆盖全部 `tagIds` —— 「能不能把这一组格子都填上」。
  封装容器用它：容器里有几格，包就得有几张对得上，否则点一次只填一半。

判据就是「这个包能不能填那一格 / 那一组」，所以不需要给包再加一个「类型」字段。

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `tagIds` | query | `string[] | null` | 否 |  |
| `keyword` | query | `string` | 否 |  |
| `mode` | query | `"any" | "all"` | 否 |  |

**响应** `ApiResponse<PackSummaryOut[]>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `[].id` | `string` | 是 |  |
| `[].name` | `string` | 是 |  |
| `[].coverUrl` | `string \| null` | 否 |  |
| `[].memberCount` | `number` | 否 |  |
| `[].stateVersion` | `number` | 否 |  |
| `[].tagIds` | `string[]` | 否 |  |

#### `GET /api/v1/library/packs/page`

**封装列表（分页，模板库选择器用）**

与 `/packs` 同口径，但返回 `items/total` 并支持页码。

标签过滤在 SQL 里完成后再分页，只对当前页加载成员与标签。

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `tagIds` | query | `string[] | null` | 否 |  |
| `keyword` | query | `string` | 否 |  |
| `mode` | query | `"any" | "all"` | 否 |  |
| `page` | query | `number` | 否 | 页码，从 1 开始 |
| `pageSize` | query | `number` | 否 | 每页条数 |

**响应** `ApiResponse<Page<PackSummaryOut>>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `PackSummaryOut[]` | 是 | 当前页数据 |
| `total` | `number` | 是 | 总条数（用于分页器） |
| `page` | `number` | 是 | 当前页码，从 1 开始 |
| `pageSize` | `number` | 是 | 每页条数 |

#### `PATCH /api/v1/library/packs/{pack_id}`

**改封装（名字 / 成员）**

换成员后，包身上的标签会**重算成新成员的共同标签**。

那是派生值：模板库靠它判断「这个包能不能填那一格」，增量维护会留下一堆
已经不再共同的旧标签，选择器就会把包放进填不上的槽位里。

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `pack_id` | path | `string` | 是 |  |

**请求体** `PackPatchIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string \| null` | 否 |  |
| `assetIds` | `string[] \| null` | 否 |  |
| `expectedVersion` | `number \| null` | 否 |  |

**响应** `ApiResponse<PackOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `coverUrl` | `string \| null` | 否 |  |
| `memberCount` | `number` | 否 |  |
| `stateVersion` | `number` | 否 |  |
| `tagIds` | `string[]` | 否 |  |
| `members` | `PackMemberOut[]` | 否 |  |

#### `GET /api/v1/library/packs/{pack_id}`

**封装详情（成员与预览）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `pack_id` | path | `string` | 是 |  |

**响应** `ApiResponse<PackOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `coverUrl` | `string \| null` | 否 |  |
| `memberCount` | `number` | 否 |  |
| `stateVersion` | `number` | 否 |  |
| `tagIds` | `string[]` | 否 |  |
| `members` | `PackMemberOut[]` | 否 |  |

#### `GET /api/v1/library/selection`

**选择器：只返回库内资产**

生成页 / 工作台挑素材用。

**硬过滤 `state=active`**：草稿与回收站永远不出现在选择器里。这不是一个
可选的筛选参数——调用方忘了传就会把用户删掉的东西塞进生成任务。

`library` 与列表同一个枚举、同一份判定（`access.tab_clause`）：模板工作台
的「我的原片 / 公共原片」就是 `personal` / `team`。**不新造一个
`scope=mine|public` 参数**——那等于给可见性写第二套定义，两套一漂移就是
「列表里没有、选择器里有」。默认 `all` 与切换前的行为完全一致。

`purpose=case` 是**展示案例**入口（模板封装页的「从资产库选图片/视频」）：
与列表那边**同一条规则** —— 要 `library:case:read`，这时只看案例；不传则
一律排除案例。少了这一档，作者上传过的案例在第二次使用时根本挑不到 ——
案例不进普通列表，选择器又把它排掉，等于只能用一次。

`excludeLibraryAssetIds` 是「已在该位置」的排除集合（混剪选择器按目标
产品+目录排除已添加项）：与其它筛选条件同一套可见口径，排除在 SQL 里、
在 count 之前生效，因此 `total` 是排除后的条数；一次最多 200 条。

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `kind` | query | `LibraryAssetKind | null` | 否 |  |
| `tagIds` | query | `string[] | null` | 否 |  |
| `excludeLibraryAssetIds` | query | `string[] | null` | 否 |  |
| `keyword` | query | `string` | 否 |  |
| `origin` | query | `LibraryAssetOrigin[] | null` | 否 |  |
| `library` | query | `LibraryTab` | 否 |  |
| `purpose` | query | `string | null` | 否 |  |
| `page` | query | `number` | 否 | 页码，从 1 开始 |
| `pageSize` | query | `number` | 否 | 每页条数 |

**响应** `ApiResponse<LibrarySelectionPage>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `LibraryAssetOut[]` | 否 |  |
| `total` | `number` | 否 |  |
| `page` | `number` | 否 |  |
| `pageSize` | `number` | 否 |  |

#### `POST /api/v1/library/share-requests`

**发起共享 / 撤销共享申请**

`action=revoke` 必须带 `reason`（400 `REVOKE_REASON_REQUIRED`）。

申请人自己就是**该目标**的审批人时直接通过并记自审（全站码
`library:share:approve`，或目标对应的 `library:share:approve:team` /
`library:share:approve:group`），否则会出现「自己申请、等自己批」的死锁。

**请求体** `ShareRequestIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `assetId` | `string` | 是 |  |
| `action` | `ShareAction` | 否 |  |
| `target` | `ShareTarget` | 否 |  |
| `groupId` | `string` | 否 |  |
| `reason` | `string` | 否 |  |
| `expectedVersion` | `number \| null` | 否 |  |

**响应** `ApiResponse<ShareRequestOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `assetId` | `string` | 是 |  |
| `assetName` | `string` | 否 |  |
| `assetDeleted` | `boolean` | 否 |  |
| `stateVersion` | `number` | 否 |  |
| `requestStateVersion` | `number` | 否 |  |
| `applicantId` | `string` | 是 |  |
| `applicantName` | `string \| null` | 否 |  |
| `action` | `ShareAction` | 是 |  |
| `target` | `ShareTarget` | 是 |  |
| `groupId` | `string` | 否 |  |
| `groupName` | `string \| null` | 否 |  |
| `status` | `string` | 是 |  |
| `reviewerId` | `string \| null` | 否 |  |
| `note` | `string` | 否 |  |
| `reason` | `string` | 否 |  |
| `decidedAt` | `string \| null` | 否 |  |
| `createdAt` | `string` | 是 |  |

#### `GET /api/v1/library/share-requests`

**申请单列表（我提交的 / 待我审核）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `scope` | query | `string` | 否 |  |

**响应** `ApiResponse<ShareRequestOut[]>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `[].id` | `string` | 是 |  |
| `[].assetId` | `string` | 是 |  |
| `[].assetName` | `string` | 否 |  |
| `[].assetDeleted` | `boolean` | 否 |  |
| `[].stateVersion` | `number` | 否 |  |
| `[].requestStateVersion` | `number` | 否 |  |
| `[].applicantId` | `string` | 是 |  |
| `[].applicantName` | `string \| null` | 否 |  |
| `[].action` | `ShareAction` | 是 |  |
| `[].target` | `ShareTarget` | 是 |  |
| `[].groupId` | `string` | 否 |  |
| `[].groupName` | `string \| null` | 否 |  |
| `[].status` | `string` | 是 |  |
| `[].reviewerId` | `string \| null` | 否 |  |
| `[].note` | `string` | 否 |  |
| `[].reason` | `string` | 否 |  |
| `[].decidedAt` | `string \| null` | 否 |  |
| `[].createdAt` | `string` | 是 |  |

#### `POST /api/v1/library/share-requests/{request_id}/approve`

**通过申请**

审批资格按申请目标范围在服务层判（全站 / 团队 / 所在小组），路由只要求
`library:read`；组长身份本身不再给审批权。

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `request_id` | path | `string` | 是 |  |

**请求体** `ShareDecisionIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `note` | `string` | 否 |  |
| `expectedVersion` | `number \| null` | 否 |  |

**响应** `ApiResponse<ShareRequestOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `assetId` | `string` | 是 |  |
| `assetName` | `string` | 否 |  |
| `assetDeleted` | `boolean` | 否 |  |
| `stateVersion` | `number` | 否 |  |
| `requestStateVersion` | `number` | 否 |  |
| `applicantId` | `string` | 是 |  |
| `applicantName` | `string \| null` | 否 |  |
| `action` | `ShareAction` | 是 |  |
| `target` | `ShareTarget` | 是 |  |
| `groupId` | `string` | 否 |  |
| `groupName` | `string \| null` | 否 |  |
| `status` | `string` | 是 |  |
| `reviewerId` | `string \| null` | 否 |  |
| `note` | `string` | 否 |  |
| `reason` | `string` | 否 |  |
| `decidedAt` | `string \| null` | 否 |  |
| `createdAt` | `string` | 是 |  |

#### `POST /api/v1/library/share-requests/{request_id}/cancel`

**撤回自己提交的申请**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `request_id` | path | `string` | 是 |  |

**响应** `ApiResponse<ShareRequestOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `assetId` | `string` | 是 |  |
| `assetName` | `string` | 否 |  |
| `assetDeleted` | `boolean` | 否 |  |
| `stateVersion` | `number` | 否 |  |
| `requestStateVersion` | `number` | 否 |  |
| `applicantId` | `string` | 是 |  |
| `applicantName` | `string \| null` | 否 |  |
| `action` | `ShareAction` | 是 |  |
| `target` | `ShareTarget` | 是 |  |
| `groupId` | `string` | 否 |  |
| `groupName` | `string \| null` | 否 |  |
| `status` | `string` | 是 |  |
| `reviewerId` | `string \| null` | 否 |  |
| `note` | `string` | 否 |  |
| `reason` | `string` | 否 |  |
| `decidedAt` | `string \| null` | 否 |  |
| `createdAt` | `string` | 是 |  |

#### `POST /api/v1/library/share-requests/{request_id}/reject`

**驳回申请**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `request_id` | path | `string` | 是 |  |

**请求体** `ShareDecisionIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `note` | `string` | 否 |  |
| `expectedVersion` | `number \| null` | 否 |  |

**响应** `ApiResponse<ShareRequestOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `assetId` | `string` | 是 |  |
| `assetName` | `string` | 否 |  |
| `assetDeleted` | `boolean` | 否 |  |
| `stateVersion` | `number` | 否 |  |
| `requestStateVersion` | `number` | 否 |  |
| `applicantId` | `string` | 是 |  |
| `applicantName` | `string \| null` | 否 |  |
| `action` | `ShareAction` | 是 |  |
| `target` | `ShareTarget` | 是 |  |
| `groupId` | `string` | 否 |  |
| `groupName` | `string \| null` | 否 |  |
| `status` | `string` | 是 |  |
| `reviewerId` | `string \| null` | 否 |  |
| `note` | `string` | 否 |  |
| `reason` | `string` | 否 |  |
| `decidedAt` | `string \| null` | 否 |  |
| `createdAt` | `string` | 是 |  |

#### `POST /api/v1/library/source-videos`

**上传模板库参考视频（只收视频）**

等价于旧 `POST /assets/upload?category=source`，只是路径与来源不同。

模板库前端切换时只改 `archive.api.ts` 里一个 URL 常量，界面一行不动。

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `filename` | query | `string` | 是 |  |
| `sourceKey` | query | `string | null` | 否 |  |
| `purpose` | query | `string | null` | 否 |  |

**响应** `ApiResponse<LibraryAssetOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `kind` | `LibraryAssetKind` | 是 |  |
| `purpose` | `string` | 否 |  |
| `origin` | `string` | 是 | upload / generated / template_source / imported / mixcut |
| `mimeType` | `string \| null` | 否 |  |
| `sizeBytes` | `number` | 否 |  |
| `durationSec` | `number \| null` | 否 |  |
| `hasAudio` | `boolean` | 否 |  |
| `ownerId` | `string` | 是 |  |
| `ownerName` | `string \| null` | 否 |  |
| `visibility` | `LibraryVisibility` | 是 |  |
| `state` | `LibraryAssetState` | 是 |  |
| `stateVersion` | `number` | 否 |  |
| `coverUrl` | `string \| null` | 否 |  |
| `url` | `string` | 否 |  |
| `previewUrl` | `string \| null` | 否 |  |
| `streamUrl` | `string \| null` | 否 |  |
| `width` | `number \| null` | 否 |  |
| `height` | `number \| null` | 否 |  |
| `groupIds` | `string[]` | 否 |  |
| `tags` | `LibraryTagOut[]` | 否 |  |
| `trashReason` | `string \| null` | 否 |  |
| `trashExpiresAt` | `string \| null` | 否 |  |
| `textExcerpt` | `string \| null` | 否 |  |
| `textVersion` | `number` | 否 |  |
| `textUrl` | `string \| null` | 否 |  |
| `memberCount` | `number` | 否 |  |
| `packId` | `string \| null` | 否 |  |
| `packName` | `string \| null` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string \| null` | 否 |  |

#### `GET /api/v1/library/tags`

**标签列表（两级平铺，含当前入口的素材数，按添加时间排序）**

计数按 `state` + `library` + `kind` + `purpose` 与列表同口径。

`state=draft|trash` 时忽略 `library`；`kind` 与列表的类别筛选同口径
（悬浮栏按类别看库时，胶囊上的数字必须也是「这一类里有几条」）。

`purpose=case` 是案例池入口：只有持 `library:case:read` 的人能看案例池，
且计数只算案例。不传时一律排除案例——与列表同一口径。

`tagIds` 是**候选范围**（模板库用）：只统计符合这组标签的素材。
模板作者圈了候选集之后，模板库要显示的是「这批素材身上实际有的二级标签」
—— 按全库算会列出一堆这批素材一个都没挂的标签，用户点了只得到空列表。

`includePackMembers`：**封装成员算不算一条**。默认 false —— 成员进了包就只
在包里出现（资产库列表不单列），所以计数把它们**折叠进那个包**，数字与
点进去的条数一致。模板库按候选集统计时传 true：那里挑的是**成员**
（选择器不藏成员），折叠过去就看不到成员身上的标签了。

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `library` | query | `LibraryTab` | 否 |  |
| `state` | query | `LibraryAssetState` | 否 |  |
| `kind` | query | `LibraryAssetKind | null` | 否 |  |
| `purpose` | query | `string | null` | 否 |  |
| `tagIds` | query | `string[] | null` | 否 |  |
| `includePackMembers` | query | `boolean` | 否 |  |

**响应** `ApiResponse<LibraryTagStatOut[]>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `[].id` | `string` | 是 |  |
| `[].name` | `string` | 是 |  |
| `[].parentId` | `string \| null` | 否 |  |
| `[].parentName` | `string \| null` | 否 |  |
| `[].depth` | `number` | 否 |  |
| `[].assetCount` | `number` | 否 |  |
| `[].childCount` | `number` | 否 |  |
| `[].createdAt` | `string` | 是 |  |

#### `POST /api/v1/library/tags`

**新建标签（同名返回已有那条）**

`parentId` 给父标签的 id 就建成它的下一级（最多两级）；留空建成一级。

**请求体** `modules__library__schema__TagIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 是 |  |
| `parentId` | `string \| null` | 否 |  |

**响应** `ApiResponse<LibraryTagOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `parentId` | `string \| null` | 否 |  |
| `parentName` | `string \| null` | 否 |  |
| `depth` | `number` | 否 |  |

#### `PATCH /api/v1/library/tags/{tag_id}`

**重命名标签（不做隐式合并）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `tag_id` | path | `string` | 是 |  |

**请求体** `modules__library__schema__TagIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 是 |  |
| `parentId` | `string \| null` | 否 |  |

**响应** `ApiResponse<LibraryTagOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `parentId` | `string \| null` | 否 |  |
| `parentName` | `string \| null` | 否 |  |
| `depth` | `number` | 否 |  |

#### `DELETE /api/v1/library/tags/{tag_id}`

**删除标签（旗下子级提升一级，资产不受影响）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `tag_id` | path | `string` | 是 |  |

**响应** `ApiResponse<null>`（前端取 `res.data`）

#### `PATCH /api/v1/library/tags/{tag_id}/parent`

**移动标签层级（parentId 为空则提升为一级，最多两级）**

最多两级：带子标签的二级不能当父、不能指向自己或自己的下级。

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `tag_id` | path | `string` | 是 |  |

**请求体** `modules__library__schema__TagParentIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `parentId` | `string \| null` | 否 |  |

**响应** `ApiResponse<LibraryTagOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `parentId` | `string \| null` | 否 |  |
| `parentName` | `string \| null` | 否 |  |
| `depth` | `number` | 否 |  |

#### `POST /api/v1/library/text-assets`

**站内新建文本资产（直接写正文，不传文件）**

`.txt` / `.md`、UTF-8、≤1MB。正文按纯文本保存，Markdown 不转 HTML。

**请求体** `TextAssetIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 是 |  |
| `content` | `string` | 是 |  |
| `extension` | `string` | 否 |  |
| `tagIds` | `string[]` | 否 |  |

**响应** `ApiResponse<TextAssetOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `content` | `string` | 是 |  |
| `version` | `number` | 是 |  |
| `sha256` | `string` | 是 |  |
| `sizeBytes` | `number` | 是 |  |
| `excerpt` | `string` | 是 |  |
| `updatedAt` | `string \| null` | 否 |  |

#### `DELETE /api/v1/library/trash/{asset_id}`

**彻底删除（不可逆，先过引用检查）**

被下载任务引用时返回 409 `TRASH_ENTRY_REFERENCED` 并列出引用方。

不做批量彻底删除：不可逆的动作用「勾选十条点一下」来触发太危险。

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `asset_id` | path | `string` | 是 |  |

**响应** `ApiResponse<null>`（前端取 `res.data`）

#### `POST /api/v1/library/trash/{asset_id}/restore`

**从回收站恢复（强制回到个人库，不恢复共享）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `asset_id` | path | `string` | 是 |  |

**响应** `ApiResponse<LibraryAssetDetailOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `kind` | `LibraryAssetKind` | 是 |  |
| `purpose` | `string` | 否 |  |
| `origin` | `string` | 是 | upload / generated / template_source / imported / mixcut |
| `mimeType` | `string \| null` | 否 |  |
| `sizeBytes` | `number` | 否 |  |
| `durationSec` | `number \| null` | 否 |  |
| `hasAudio` | `boolean` | 否 |  |
| `ownerId` | `string` | 是 |  |
| `ownerName` | `string \| null` | 否 |  |
| `visibility` | `LibraryVisibility` | 是 |  |
| `state` | `LibraryAssetState` | 是 |  |
| `stateVersion` | `number` | 否 |  |
| `coverUrl` | `string \| null` | 否 |  |
| `url` | `string` | 否 |  |
| `previewUrl` | `string \| null` | 否 |  |
| `streamUrl` | `string \| null` | 否 |  |
| `width` | `number \| null` | 否 |  |
| `height` | `number \| null` | 否 |  |
| `groupIds` | `string[]` | 否 |  |
| `tags` | `LibraryTagOut[]` | 否 |  |
| `trashReason` | `string \| null` | 否 |  |
| `trashExpiresAt` | `string \| null` | 否 |  |
| `textExcerpt` | `string \| null` | 否 |  |
| `textVersion` | `number` | 否 |  |
| `textUrl` | `string \| null` | 否 |  |
| `memberCount` | `number` | 否 |  |
| `packId` | `string \| null` | 否 |  |
| `packName` | `string \| null` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string \| null` | 否 |  |
| `groups` | `LibraryGroupRef[]` | 否 |  |
| `packItems` | `PackMemberOut[]` | 否 |  |
| `generation` | `LibraryGenerationOut \| null` | 否 |  |
| `references` | `string[] \| null` | 否 |  |
| `shareHistory` | `ShareHistoryItem[]` | 否 |  |
| `archive` | `LibraryArchiveOut \| null` | 否 |  |
| `reviewedBy` | `string \| null` | 否 |  |
| `reviewedAt` | `string \| null` | 否 |  |
| `rejectReason` | `string \| null` | 否 |  |
| `trashedFromState` | `string \| null` | 否 |  |

### 4.14 LLM 配置（7 个）

| 方法 | 路径 | 说明 | 鉴权 |
|---|---|---|---|
| `PUT` | `/api/v1/llm-config/model-chain` | 保存默认模型与降级顺序（第一项为默认） | 🔒 |
| `GET` | `/api/v1/llm-config/providers` | 列出 LLM 供应商配置（密钥脱敏） | 🔒 |
| `PUT` | `/api/v1/llm-config/providers` | 新增或更新 LLM 供应商，下一次请求即生效 | 🔒 |
| `DELETE` | `/api/v1/llm-config/providers/{name}` | 删除 LLM 供应商配置 | 🔒 |
| `POST` | `/api/v1/llm-config/providers/{name}/models:fetch` | 从供应商网关拉取真实模型 id | 🔒 |
| `POST` | `/api/v1/llm-config/providers/{name}/rename` | 重命名供应商（同步迁移键、模型前缀、降级链） | 🔒 |
| `POST` | `/api/v1/llm-config/providers/{name}/test` | 对供应商发一次真实最小请求 | 🔒 |

#### `PUT /api/v1/llm-config/model-chain`

**保存默认模型与降级顺序（第一项为默认）**

模型优先链：第一项是默认模型，后续项按顺序降级。

每个 id 都必须已存在于某个供应商的模型映射里 —— 链指向不存在的模型
等于把故障留到调用时；这里当场拒掉。

**请求体** `ModelChainIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `models` | `string[]` | 否 |  |

**响应** `ApiResponse<LlmProvidersOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `providers` | `LlmProviderOut[]` | 否 |  |
| `modelChain` | `string[]` | 否 |  |
| `modelChainError` | `string` | 否 |  |

#### `GET /api/v1/llm-config/providers`

**列出 LLM 供应商配置（密钥脱敏）**

**响应** `ApiResponse<LlmProvidersOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `providers` | `LlmProviderOut[]` | 否 |  |
| `modelChain` | `string[]` | 否 |  |
| `modelChainError` | `string` | 否 |  |

#### `PUT /api/v1/llm-config/providers`

**新增或更新 LLM 供应商，下一次请求即生效**

**请求体** `SaveProviderIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 是 |  |
| `baseUrl` | `string` | 是 |  |
| `apiKey` | `string` | 否 |  |
| `models` | `LlmModelOut[]` | 否 |  |

**响应** `ApiResponse<LlmProviderOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 是 |  |
| `baseUrl` | `string` | 是 |  |
| `apiKeyConfigured` | `boolean` | 否 |  |
| `apiKeyMasked` | `string` | 否 |  |
| `apiKeyFingerprint` | `string` | 否 |  |
| `models` | `LlmModelOut[]` | 否 |  |
| `source` | `string` | 否 | environment = 进程环境变量；database = 配置库；default = 默认值 |
| `configError` | `string` | 否 |  |

#### `DELETE /api/v1/llm-config/providers/{name}`

**删除 LLM 供应商配置**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `name` | path | `string` | 是 |  |

**响应** `ApiResponse<LlmProvidersOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `providers` | `LlmProviderOut[]` | 否 |  |
| `modelChain` | `string[]` | 否 |  |
| `modelChainError` | `string` | 否 |  |

#### `POST /api/v1/llm-config/providers/{name}/models:fetch`

**从供应商网关拉取真实模型 id**

GET {base_url}/models，返回上游 id 列表。只读外网请求。

新供应商还没保存，网关/密钥由请求体带过来；已保存的可以省略请求体，
或只带改过的字段。这样「填完 → 拉模型 → 勾选」不必先存一遍。

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `name` | path | `string` | 是 |  |

**请求体**（内联结构）

**响应** `ApiResponse<FetchModelsOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `models` | `UpstreamModelOut[]` | 否 |  |

#### `POST /api/v1/llm-config/providers/{name}/rename`

**重命名供应商（同步迁移键、模型前缀、降级链）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `name` | path | `string` | 是 |  |

**请求体** `RenameProviderIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 是 |  |

**响应** `ApiResponse<LlmProviderOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 是 |  |
| `baseUrl` | `string` | 是 |  |
| `apiKeyConfigured` | `boolean` | 否 |  |
| `apiKeyMasked` | `string` | 否 |  |
| `apiKeyFingerprint` | `string` | 否 |  |
| `models` | `LlmModelOut[]` | 否 |  |
| `source` | `string` | 否 | environment = 进程环境变量；database = 配置库；default = 默认值 |
| `configError` | `string` | 否 |  |

#### `POST /api/v1/llm-config/providers/{name}/test`

**对供应商发一次真实最小请求**

连通验收：验的是文本真的能取回来，不是 HTTP 200。

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `name` | path | `string` | 是 |  |
| `model_id` | query | `string` | 否 | 平台模型 id，留空取该供应商第一个 |

**响应** `ApiResponse<ProviderTestOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `model` | `string` | 是 |  |
| `finishReason` | `string` | 否 |  |
| `text` | `string` | 否 |  |
| `promptTokens` | `number` | 否 |  |
| `completionTokens` | `number` | 否 |  |

### 4.15 模型驱动（14 个）

| 方法 | 路径 | 说明 | 鉴权 |
|---|---|---|---|
| `GET` | `/api/v1/model-driver/config` | 运行时配置清单（密钥脱敏） | 🔒 |
| `PUT` | `/api/v1/model-driver/config` | 修改运行时配置，下一次请求即生效 | 🔒 |
| `GET` | `/api/v1/model-driver/drivers` | 已自动载入的模型驱动清单 | 🔒 |
| `GET` | `/api/v1/model-driver/libtv/account` | LibTV 账号额度、免费权益与队列名额（全部已配置账号） | 🔒 |
| `GET` | `/api/v1/model-driver/libtv/consumption` | 积分消耗明细（含上游 task_id，对账用） | 🔒 |
| `POST` | `/api/v1/model-driver/libtv/progress` | 批量查上游进度与排队位次（只读，不触发下载） | 🔒 |
| `GET` | `/api/v1/model-driver/models` | 统一生成接口可用的模型目录 | 🔒 |
| `POST` | `/api/v1/model-driver/refresh` | 刷新驱动目录，热接上新增的驱动文件 | 🔒 |
| `GET` | `/api/v1/model-driver/tag-dimensions` | 任务中心卡片显示哪些标签（按一级维度配置） | 🔒 |
| `PUT` | `/api/v1/model-driver/tag-dimensions` | 设置任务中心卡片显示哪些标签 | 🔒 |
| `POST` | `/api/v1/model-driver/tasks` | 提交一次统一生成任务 | 🔒 |
| `GET` | `/api/v1/model-driver/tasks/{task_id}` | 查询统一生成任务 | 🔒 |
| `POST` | `/api/v1/model-driver/tasks/{task_id}/cancel` | 取消生成任务 | 🔒 |
| `POST` | `/api/v1/model-driver/tasks/{task_id}/retry` | 人工重试失败的生成任务 | 🔒 |

#### `GET /api/v1/model-driver/config`

**运行时配置清单（密钥脱敏）**

列出运维页可编辑的配置项。

密钥字段的 `value` 恒为空，只有 `configured` 与 8 位指纹；
`source=environment` 的项由进程环境变量注入，改库不生效，页面只读。

先拉一次 revision：别的副本刚保存的改动要在这里可见。从未加载成功过
（库不可用 / 缺主密钥）直接 503 —— 返回一份空快照会让所有密钥看起来
「没配」，症状要到第一个任务才出现。

**响应** `ApiResponse<ConfigListOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `ConfigItemOut[]` | 否 |  |
| `envFile` | `string` | 否 |  |
| `groups` | `string[]` | 否 |  |

#### `PUT /api/v1/model-driver/config`

**修改运行时配置，下一次请求即生效**

把改动写进 `runtime_settings`，保存的这个副本立刻生效。

`values` 里只提交要改的键；密钥空串表示「不改」，可选非密钥空串表示
「删除该行、回落默认值」。只接受声明清单里的键，白名单值做 host 校验，
避免把出网白名单写成 SSRF 后门。

**请求体** `ConfigUpdateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `values` | `Record<string, string>` | 否 |  |

**响应** `ApiResponse<ConfigUpdateOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `updated` | `string[]` | 否 |  |
| `unchanged` | `string[]` | 否 |  |
| `skipped` | `string[]` | 否 |  |

#### `GET /api/v1/model-driver/drivers`

**已自动载入的模型驱动清单**

**响应** `ApiResponse<DriverListOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `DriverOut[]` | 否 |  |
| `total` | `number` | 否 |  |
| `errors` | `string[]` | 否 |  |

#### `GET /api/v1/model-driver/libtv/account`

**LibTV 账号额度、免费权益与队列名额（全部已配置账号）**

返回配置过的每个账号的快照（`accounts`）；顶层字段是默认账号，兼容旧调用。

传 `account=` 时只看这一个账号（运维排查用），`accounts` 也只有它自己。

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `account` | query | `string` | 否 | CDP 地址；留空返回所有已配置账号（免费池 + 积分池去重） |

**响应** `ApiResponse<LibTvAccountOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `account` | `string` | 否 | 查询用的 CDP 地址（如 http://127.0.0.1:9411） |
| `asset` | `LibTvAssetOut \| null` | 否 |  |
| `freePower` | `number` | 否 |  |
| `freePowerExpireAt` | `string \| null` | 否 |  |
| `zeroPowerBenefits` | `LibTvBenefitOut[]` | 否 |  |
| `accounts` | `LibTvAccountItemOut[]` | 否 | 配置过的每个账号各一份快照（免费池 + 积分池去重）；单账号时只有自己 |

#### `GET /api/v1/model-driver/libtv/consumption`

**积分消耗明细（含上游 task_id，对账用）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `page` | query | `number` | 否 | 页码，从 1 开始 |
| `pageSize` | query | `number` | 否 | 每页条数 |
| `account` | query | `string` | 否 | CDP 地址，留空按规则挑 |

**响应** `ApiResponse<LibTvConsumptionOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `total` | `number` | 否 |  |
| `page` | `number` | 否 |  |
| `pageSize` | `number` | 否 |  |
| `totalCount` | `number` | 否 |  |
| `totalAmount` | `number` | 否 |  |
| `items` | `LibTvConsumptionItemOut[]` | 否 |  |

#### `POST /api/v1/model-driver/libtv/progress`

**批量查上游进度与排队位次（只读，不触发下载）**

**请求体** `LibTvProgressIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `taskIds` | `string[]` | 否 | 上游 task_id 列表（最多 100 个；不属于当前账号的会被忽略） |
| `account` | `string` | 否 | 留空按配置挑：积分看 9412，免费队列看第一个在线的；只接受配置里登记过的 CDP 账号 |

**响应** `ApiResponse<LibTvProgressOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `LibTvQueueItemOut[]` | 否 |  |

#### `GET /api/v1/model-driver/models`

**统一生成接口可用的模型目录**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `capability` | query | `string` | 否 | 能力筛选：video / image / audio |

**响应** `ApiResponse<core__response__ApiResponse_ModelListOut___2>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `code` | `number` | 否 | 0 表示成功，其余为业务错误码 |
| `message` | `string` | 否 |  |
| `data` | `modules__model_driver__schema__ModelListOut \| null` | 否 |  |

#### `POST /api/v1/model-driver/refresh`

**刷新驱动目录，热接上新增的驱动文件**

重新扫描驱动目录，把**新增**的驱动文件热接上。

- **进程级**：只影响本实例。多实例部署时其他实例靠各自的周期刷新收敛。
- **改已加载的文件不热替换**（reload 会丢正在跑的实例状态），要重启才生效 ——
  返回结果里的 `changedFiles` 就是这条提醒。
- 刷新会**连带重跑**必填项与提交预算预检：配置被改坏要在这里就发现，
  而不是等下次重启。

**响应** `ApiResponse<RefreshOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `added` | `string[]` | 否 |  |
| `kept` | `string[]` | 否 |  |
| `changedFiles` | `string[]` | 否 |  |
| `missingHandlers` | `string[]` | 否 |  |
| `errors` | `string[]` | 否 |  |
| `operator` | `string` | 否 |  |
| `refreshedAt` | `string` | 否 |  |

#### `GET /api/v1/model-driver/tag-dimensions`

**任务中心卡片显示哪些标签（按一级维度配置）**

当前配置 + 词表里可选的一级维度。

先拉一次 revision：别的副本刚保存的改动要在这里可见（与 `/config` 同一口径）。
词表只有素材库知道，所以经注入口问它 —— 运维模块不 import 素材库模块。

**响应** `ApiResponse<TagDimensionsOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `configured` | `string[]` | 否 | 已启用的一级标签 id |
| `dimensions` | `TagDimensionOut[]` | 否 | 词表里的一级标签（可选清单） |
| `source` | `string` | 否 | 配置来源 |
| `editable` | `boolean` | 否 | 是否可以在页面上改 |

#### `PUT /api/v1/model-driver/tag-dimensions`

**设置任务中心卡片显示哪些标签**

勾选一级维度，下一次请求即生效。

空列表 = 不过滤：卡片显示素材上的全部标签（与配置之前一致）。
勾了「产品」就只显示产品这个维度下面的二级取值。

**请求体** `TagDimensionsIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `dimensionIds` | `string[]` | 否 |  |

**响应** `ApiResponse<TagDimensionsOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `configured` | `string[]` | 否 | 已启用的一级标签 id |
| `dimensions` | `TagDimensionOut[]` | 否 | 词表里的一级标签（可选清单） |
| `source` | `string` | 否 | 配置来源 |
| `editable` | `boolean` | 否 | 是否可以在页面上改 |

#### `POST /api/v1/model-driver/tasks`

**提交一次统一生成任务**

**请求体** `SubmitIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `model` | `string` | 是 |  |
| `prompt` | `string` | 是 |  |
| `name` | `string` | 否 |  |
| `params` | `Record<string, unknown>` | 否 |  |
| `referenceUrls` | `string[]` | 否 |  |
| `source` | `string` | 否 |  |

**响应** `ApiResponse<core__response__ApiResponse_TaskOut___1>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `code` | `number` | 否 | 0 表示成功，其余为业务错误码 |
| `message` | `string` | 否 |  |
| `data` | `modules__model_driver__schema__TaskOut \| null` | 否 |  |

#### `GET /api/v1/model-driver/tasks/{task_id}`

**查询统一生成任务**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `task_id` | path | `string` | 是 |  |

**响应** `ApiResponse<core__response__ApiResponse_TaskOut___1>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `code` | `number` | 否 | 0 表示成功，其余为业务错误码 |
| `message` | `string` | 否 |  |
| `data` | `modules__model_driver__schema__TaskOut \| null` | 否 |  |

#### `POST /api/v1/model-driver/tasks/{task_id}/cancel`

**取消生成任务**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `task_id` | path | `string` | 是 |  |

**响应** `ApiResponse<core__response__ApiResponse_TaskOut___1>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `code` | `number` | 否 | 0 表示成功，其余为业务错误码 |
| `message` | `string` | 否 |  |
| `data` | `modules__model_driver__schema__TaskOut \| null` | 否 |  |

#### `POST /api/v1/model-driver/tasks/{task_id}/retry`

**人工重试失败的生成任务**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `task_id` | path | `string` | 是 |  |
| `confirmCharged` | query | `boolean` | 否 | 确认供应商可能已计费 |

**响应** `ApiResponse<core__response__ApiResponse_TaskOut___1>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `code` | `number` | 否 | 0 表示成功，其余为业务错误码 |
| `message` | `string` | 否 |  |
| `data` | `modules__model_driver__schema__TaskOut \| null` | 否 |  |

### 4.16 任务单（8 个）

| 方法 | 路径 | 说明 | 鉴权 |
|---|---|---|---|
| `POST` | `/api/v1/task-orders` | 创建任务单 | 🔒 |
| `GET` | `/api/v1/task-orders` | 任务单列表 | 🔒 |
| `GET` | `/api/v1/task-orders/{order_id}` | 任务单详情 | 🔒 |
| `PATCH` | `/api/v1/task-orders/{order_id}` | 修改任务单基本信息 | 🔒 |
| `POST` | `/api/v1/task-orders/{order_id}/cancel` | 取消任务单（发起人或管理员） | 🔒 |
| `PATCH` | `/api/v1/task-orders/{order_id}/steps/{step_id}` | 调整步骤（改名 / 执行人 / 审核人） | 🔒 |
| `POST` | `/api/v1/task-orders/{order_id}/steps/{step_id}/review` | 审核步骤（审核人） | 🔒 |
| `POST` | `/api/v1/task-orders/{order_id}/steps/{step_id}/submit` | 提交步骤（执行人） | 🔒 |

#### `POST /api/v1/task-orders`

**创建任务单**

**请求体** `TaskOrderCreateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `title` | `string` | 是 | 任务单标题 |
| `description` | `string` | 否 | 说明 |
| `priority` | `"low" \| "normal" \| "high"` | 否 | 优先级 |
| `dueAt` | `string \| null` | 否 | 截止时间（UTC） |
| `steps` | `TaskOrderStepIn[]` | 是 | 步骤列表（按顺序执行） |

**响应** `ApiResponse<TaskOrderOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 任务单 ID |
| `title` | `string` | 是 | 标题 |
| `description` | `string` | 否 | 说明 |
| `status` | `"open" \| "completed" \| "cancelled"` | 否 | 状态 |
| `priority` | `"low" \| "normal" \| "high"` | 否 | 优先级 |
| `creatorId` | `string` | 是 | 发起人用户 ID |
| `assigneeId` | `string \| null` | 否 | 当前步骤执行人用户 ID |
| `reviewerId` | `string \| null` | 否 | 当前待审核人用户 ID |
| `dueAt` | `string \| null` | 否 | 截止时间 |
| `createdAt` | `string` | 是 | 创建时间（UTC） |
| `updatedAt` | `string` | 是 | 更新时间（UTC） |
| `steps` | `TaskOrderStepOut[]` | 否 | 步骤列表 |

#### `GET /api/v1/task-orders`

**任务单列表**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `status` | query | `"open" | "completed" | "cancelled" | null` | 否 | 按状态筛选：open / completed / cancelled |
| `assigneeId` | query | `string | null` | 否 | 按当前执行人筛选 |
| `creatorId` | query | `string | null` | 否 | 按发起人筛选 |
| `page` | query | `number` | 否 | 页码，从 1 开始 |
| `pageSize` | query | `number` | 否 | 每页条数 |

**响应** `ApiResponse<Page<TaskOrderOut>>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `TaskOrderOut[]` | 是 | 当前页数据 |
| `total` | `number` | 是 | 总条数（用于分页器） |
| `page` | `number` | 是 | 当前页码，从 1 开始 |
| `pageSize` | `number` | 是 | 每页条数 |

#### `GET /api/v1/task-orders/{order_id}`

**任务单详情**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `order_id` | path | `string` | 是 |  |

**响应** `ApiResponse<TaskOrderOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 任务单 ID |
| `title` | `string` | 是 | 标题 |
| `description` | `string` | 否 | 说明 |
| `status` | `"open" \| "completed" \| "cancelled"` | 否 | 状态 |
| `priority` | `"low" \| "normal" \| "high"` | 否 | 优先级 |
| `creatorId` | `string` | 是 | 发起人用户 ID |
| `assigneeId` | `string \| null` | 否 | 当前步骤执行人用户 ID |
| `reviewerId` | `string \| null` | 否 | 当前待审核人用户 ID |
| `dueAt` | `string \| null` | 否 | 截止时间 |
| `createdAt` | `string` | 是 | 创建时间（UTC） |
| `updatedAt` | `string` | 是 | 更新时间（UTC） |
| `steps` | `TaskOrderStepOut[]` | 否 | 步骤列表 |

#### `PATCH /api/v1/task-orders/{order_id}`

**修改任务单基本信息**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `order_id` | path | `string` | 是 |  |

**请求体** `TaskOrderUpdateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `title` | `string \| null` | 否 | 标题 |
| `description` | `string \| null` | 否 | 说明 |
| `priority` | `"low" \| "normal" \| "high" \| null` | 否 | 优先级 |
| `dueAt` | `string \| null` | 否 | 截止时间；显式传 null 清空，不传不改 |

**响应** `ApiResponse<TaskOrderOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 任务单 ID |
| `title` | `string` | 是 | 标题 |
| `description` | `string` | 否 | 说明 |
| `status` | `"open" \| "completed" \| "cancelled"` | 否 | 状态 |
| `priority` | `"low" \| "normal" \| "high"` | 否 | 优先级 |
| `creatorId` | `string` | 是 | 发起人用户 ID |
| `assigneeId` | `string \| null` | 否 | 当前步骤执行人用户 ID |
| `reviewerId` | `string \| null` | 否 | 当前待审核人用户 ID |
| `dueAt` | `string \| null` | 否 | 截止时间 |
| `createdAt` | `string` | 是 | 创建时间（UTC） |
| `updatedAt` | `string` | 是 | 更新时间（UTC） |
| `steps` | `TaskOrderStepOut[]` | 否 | 步骤列表 |

#### `POST /api/v1/task-orders/{order_id}/cancel`

**取消任务单（发起人或管理员）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `order_id` | path | `string` | 是 |  |

**响应** `ApiResponse<TaskOrderOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 任务单 ID |
| `title` | `string` | 是 | 标题 |
| `description` | `string` | 否 | 说明 |
| `status` | `"open" \| "completed" \| "cancelled"` | 否 | 状态 |
| `priority` | `"low" \| "normal" \| "high"` | 否 | 优先级 |
| `creatorId` | `string` | 是 | 发起人用户 ID |
| `assigneeId` | `string \| null` | 否 | 当前步骤执行人用户 ID |
| `reviewerId` | `string \| null` | 否 | 当前待审核人用户 ID |
| `dueAt` | `string \| null` | 否 | 截止时间 |
| `createdAt` | `string` | 是 | 创建时间（UTC） |
| `updatedAt` | `string` | 是 | 更新时间（UTC） |
| `steps` | `TaskOrderStepOut[]` | 否 | 步骤列表 |

#### `PATCH /api/v1/task-orders/{order_id}/steps/{step_id}`

**调整步骤（改名 / 执行人 / 审核人）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `order_id` | path | `string` | 是 |  |
| `step_id` | path | `string` | 是 |  |

**请求体** `TaskOrderStepUpdateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string \| null` | 否 | 步骤名 |
| `assigneeId` | `string \| null` | 否 | 执行人；显式传 null 清空，不传不改 |
| `reviewerId` | `string \| null` | 否 | 审核人；显式传 null 清空，不传不改 |

**响应** `ApiResponse<TaskOrderOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 任务单 ID |
| `title` | `string` | 是 | 标题 |
| `description` | `string` | 否 | 说明 |
| `status` | `"open" \| "completed" \| "cancelled"` | 否 | 状态 |
| `priority` | `"low" \| "normal" \| "high"` | 否 | 优先级 |
| `creatorId` | `string` | 是 | 发起人用户 ID |
| `assigneeId` | `string \| null` | 否 | 当前步骤执行人用户 ID |
| `reviewerId` | `string \| null` | 否 | 当前待审核人用户 ID |
| `dueAt` | `string \| null` | 否 | 截止时间 |
| `createdAt` | `string` | 是 | 创建时间（UTC） |
| `updatedAt` | `string` | 是 | 更新时间（UTC） |
| `steps` | `TaskOrderStepOut[]` | 否 | 步骤列表 |

#### `POST /api/v1/task-orders/{order_id}/steps/{step_id}/review`

**审核步骤（审核人）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `order_id` | path | `string` | 是 |  |
| `step_id` | path | `string` | 是 |  |

**请求体** `TaskOrderReviewIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `approve` | `boolean` | 是 | true 通过 / false 驳回（退回执行人修改） |
| `note` | `string` | 否 | 审核意见 |

**响应** `ApiResponse<TaskOrderOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 任务单 ID |
| `title` | `string` | 是 | 标题 |
| `description` | `string` | 否 | 说明 |
| `status` | `"open" \| "completed" \| "cancelled"` | 否 | 状态 |
| `priority` | `"low" \| "normal" \| "high"` | 否 | 优先级 |
| `creatorId` | `string` | 是 | 发起人用户 ID |
| `assigneeId` | `string \| null` | 否 | 当前步骤执行人用户 ID |
| `reviewerId` | `string \| null` | 否 | 当前待审核人用户 ID |
| `dueAt` | `string \| null` | 否 | 截止时间 |
| `createdAt` | `string` | 是 | 创建时间（UTC） |
| `updatedAt` | `string` | 是 | 更新时间（UTC） |
| `steps` | `TaskOrderStepOut[]` | 否 | 步骤列表 |

#### `POST /api/v1/task-orders/{order_id}/steps/{step_id}/submit`

**提交步骤（执行人）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `order_id` | path | `string` | 是 |  |
| `step_id` | path | `string` | 是 |  |

**响应** `ApiResponse<TaskOrderOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 任务单 ID |
| `title` | `string` | 是 | 标题 |
| `description` | `string` | 否 | 说明 |
| `status` | `"open" \| "completed" \| "cancelled"` | 否 | 状态 |
| `priority` | `"low" \| "normal" \| "high"` | 否 | 优先级 |
| `creatorId` | `string` | 是 | 发起人用户 ID |
| `assigneeId` | `string \| null` | 否 | 当前步骤执行人用户 ID |
| `reviewerId` | `string \| null` | 否 | 当前待审核人用户 ID |
| `dueAt` | `string \| null` | 否 | 截止时间 |
| `createdAt` | `string` | 是 | 创建时间（UTC） |
| `updatedAt` | `string` | 是 | 更新时间（UTC） |
| `steps` | `TaskOrderStepOut[]` | 否 | 步骤列表 |

### 4.17 模板封装（40 个）

| 方法 | 路径 | 说明 | 鉴权 |
|---|---|---|---|
| `GET` | `/api/v1/template-cases` | 案例列表（library=公共案例库 / mine=我发布的 / trash=回收站） | 🔒 |
| `POST` | `/api/v1/template-cases` | 把模板发布为案例（快照当前草稿） | 🔒 |
| `GET` | `/api/v1/template-cases/{case_id}` | 案例详情（含可复用的配置快照） | 🔒 |
| `PATCH` | `/api/v1/template-cases/{case_id}` | 编辑案例（名称/描述/分类） | 🔒 |
| `DELETE` | `/api/v1/template-cases/{case_id}` | 删除案例（软删，进回收站） | 🔒 |
| `POST` | `/api/v1/template-cases/{case_id}/offline` | 下架案例（不可复用，可重新上架） | 🔒 |
| `POST` | `/api/v1/template-cases/{case_id}/online` | 重新上架案例 | 🔒 |
| `POST` | `/api/v1/template-cases/{case_id}/restore` | 从回收站恢复案例 | 🔒 |
| `POST` | `/api/v1/template-specs` | 保存草稿（同内容幂等，revision 冲突 409） | 🔒 |
| `GET` | `/api/v1/template-specs` | 本人可见的规格列表 | 🔒 |
| `POST` | `/api/v1/template-specs/debug/rewrite` | LLM 调试台：改写并预览生成提示词（不创建任务） | 🔒 |
| `PUT` | `/api/v1/template-specs/debug/settings` | LLM 调试台：把当前 system prompt / 温度 / 模型保存为生产配置 | 🔒 |
| `GET` | `/api/v1/template-specs/debug/templates` | LLM 调试台：可调试的模板与默认改写参数 | 🔒 |
| `GET` | `/api/v1/template-specs/limits` | 编辑页要显示的上限（存草稿 / 可发布） | 🔒 |
| `GET` | `/api/v1/template-specs/published` | 模板库：已发布 / 测试中卡片 | 🔒 |
| `GET` | `/api/v1/template-specs/tags` | 模板标签词表（两级平铺，含每个标签的模板数） | 🔒 |
| `POST` | `/api/v1/template-specs/tags` | 新建模板标签（同父同名返回已有那条） | 🔒 |
| `PATCH` | `/api/v1/template-specs/tags/{tag_id}` | 重命名模板标签 | 🔒 |
| `DELETE` | `/api/v1/template-specs/tags/{tag_id}` | 删除模板标签 | 🔒 |
| `PATCH` | `/api/v1/template-specs/tags/{tag_id}/parent` | 移动模板标签层级 | 🔒 |
| `GET` | `/api/v1/template-specs/trash` | 回收站：已软删的规格 | 🔒 |
| `POST` | `/api/v1/template-specs/validate` | 预检模板规格（不落库） | 🔒 |
| `GET` | `/api/v1/template-specs/{key}` | 规格详情（含草稿与最近发布） | 🔒 |
| `DELETE` | `/api/v1/template-specs/{key}` | 移进回收站（软删，可恢复） | 🔒 |
| `POST` | `/api/v1/template-specs/{key}/compile` | 填表结果 → 执行请求体（纯映射，不落库） | 🔒 |
| `POST` | `/api/v1/template-specs/{key}/disable` | 下架（历史版本保留） | 🔒 |
| `GET` | `/api/v1/template-specs/{key}/estimated-cost` | 模板预估花费（近 30 天成功任务均值） | 🔒 |
| `GET` | `/api/v1/template-specs/{key}/estimated-cost/models` | 多模型模板的各模型预估（不回退到别的模型） | 🔒 |
| `POST` | `/api/v1/template-specs/{key}/frame-batches` | 创建帧候选批次：抽帧并调用生图模型生成候选新帧 | 🔒 |
| `GET` | `/api/v1/template-specs/{key}/frame-batches` | 本人未过期/未丢弃的帧候选批次（恢复用） | 🔒 |
| `GET` | `/api/v1/template-specs/{key}/frame-batches/{batch_id}` | 帧候选批次详情 | 🔒 |
| `DELETE` | `/api/v1/template-specs/{key}/frame-batches/{batch_id}` | 丢弃批次（未终态标记 discarded，并清理候选 blob） | 🔒 |
| `GET` | `/api/v1/template-specs/{key}/frame-batches/{batch_id}/candidates/{candidate_id}/image` | 读取候选帧图片（仅批次 owner、未过期/未丢弃） | 🔒 |
| `POST` | `/api/v1/template-specs/{key}/frame-batches/{batch_id}/retry` | 重试失败候选（attempts 达上限拒绝） | 🔒 |
| `POST` | `/api/v1/template-specs/{key}/frame-batches/{batch_id}/select` | 选择候选帧（只允许 succeeded 候选） | 🔒 |
| `POST` | `/api/v1/template-specs/{key}/publish` | 发布：把当前草稿冻结成新版本 | 🔒 |
| `POST` | `/api/v1/template-specs/{key}/publish-test` | 发布测试版（仅作者可测试） | 🔒 |
| `POST` | `/api/v1/template-specs/{key}/restore` | 从回收站恢复 | 🔒 |
| `PATCH` | `/api/v1/template-specs/{key}/tags` | 给模板打标签（完整替换，不改草稿/不发版） | 🔒 |
| `POST` | `/api/v1/template-specs/{key}/withdraw` | 已发布 → 测试中（立即取消其他人的使用资格） | 🔒 |

#### `GET /api/v1/template-cases`

**案例列表（library=公共案例库 / mine=我发布的 / trash=回收站）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `scope` | query | `"library" | "mine" | "trash"` | 否 |  |
| `status` | query | `string` | 否 |  |
| `category` | query | `string` | 否 |  |
| `keyword` | query | `string` | 否 |  |
| `page` | query | `number` | 否 |  |
| `pageSize` | query | `number` | 否 |  |

**响应** `ApiResponse<TemplateCaseListOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `TemplateCaseOut[]` | 否 |  |
| `total` | `number` | 否 |  |
| `categories` | `string[]` | 否 |  |

#### `POST /api/v1/template-cases`

**把模板发布为案例（快照当前草稿）**

**请求体** `TemplateCaseCreateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `specKey` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `description` | `string` | 否 |  |
| `category` | `string` | 否 |  |

**响应** `ApiResponse<TemplateCaseOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `description` | `string` | 是 |  |
| `category` | `string` | 是 |  |
| `status` | `"published" \| "offline"` | 是 |  |
| `specId` | `string` | 是 |  |
| `specKey` | `string` | 是 |  |
| `specName` | `string` | 是 |  |
| `specVersion` | `number` | 是 |  |
| `sourceMissing` | `boolean` | 否 |  |
| `config` | `Record<string, unknown>` | 否 |  |
| `ownerId` | `string` | 是 |  |
| `ownerName` | `string` | 是 |  |
| `publishedAt` | `string \| null` | 否 |  |
| `offlineAt` | `string \| null` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |

#### `GET /api/v1/template-cases/{case_id}`

**案例详情（含可复用的配置快照）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `case_id` | path | `string` | 是 |  |

**响应** `ApiResponse<TemplateCaseOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `description` | `string` | 是 |  |
| `category` | `string` | 是 |  |
| `status` | `"published" \| "offline"` | 是 |  |
| `specId` | `string` | 是 |  |
| `specKey` | `string` | 是 |  |
| `specName` | `string` | 是 |  |
| `specVersion` | `number` | 是 |  |
| `sourceMissing` | `boolean` | 否 |  |
| `config` | `Record<string, unknown>` | 否 |  |
| `ownerId` | `string` | 是 |  |
| `ownerName` | `string` | 是 |  |
| `publishedAt` | `string \| null` | 否 |  |
| `offlineAt` | `string \| null` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |

#### `PATCH /api/v1/template-cases/{case_id}`

**编辑案例（名称/描述/分类）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `case_id` | path | `string` | 是 |  |

**请求体** `TemplateCaseUpdateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string \| null` | 否 |  |
| `description` | `string \| null` | 否 |  |
| `category` | `string \| null` | 否 |  |

**响应** `ApiResponse<TemplateCaseOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `description` | `string` | 是 |  |
| `category` | `string` | 是 |  |
| `status` | `"published" \| "offline"` | 是 |  |
| `specId` | `string` | 是 |  |
| `specKey` | `string` | 是 |  |
| `specName` | `string` | 是 |  |
| `specVersion` | `number` | 是 |  |
| `sourceMissing` | `boolean` | 否 |  |
| `config` | `Record<string, unknown>` | 否 |  |
| `ownerId` | `string` | 是 |  |
| `ownerName` | `string` | 是 |  |
| `publishedAt` | `string \| null` | 否 |  |
| `offlineAt` | `string \| null` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |

#### `DELETE /api/v1/template-cases/{case_id}`

**删除案例（软删，进回收站）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `case_id` | path | `string` | 是 |  |

**响应** `ApiResponse<TemplateCaseOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `description` | `string` | 是 |  |
| `category` | `string` | 是 |  |
| `status` | `"published" \| "offline"` | 是 |  |
| `specId` | `string` | 是 |  |
| `specKey` | `string` | 是 |  |
| `specName` | `string` | 是 |  |
| `specVersion` | `number` | 是 |  |
| `sourceMissing` | `boolean` | 否 |  |
| `config` | `Record<string, unknown>` | 否 |  |
| `ownerId` | `string` | 是 |  |
| `ownerName` | `string` | 是 |  |
| `publishedAt` | `string \| null` | 否 |  |
| `offlineAt` | `string \| null` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |

#### `POST /api/v1/template-cases/{case_id}/offline`

**下架案例（不可复用，可重新上架）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `case_id` | path | `string` | 是 |  |

**响应** `ApiResponse<TemplateCaseOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `description` | `string` | 是 |  |
| `category` | `string` | 是 |  |
| `status` | `"published" \| "offline"` | 是 |  |
| `specId` | `string` | 是 |  |
| `specKey` | `string` | 是 |  |
| `specName` | `string` | 是 |  |
| `specVersion` | `number` | 是 |  |
| `sourceMissing` | `boolean` | 否 |  |
| `config` | `Record<string, unknown>` | 否 |  |
| `ownerId` | `string` | 是 |  |
| `ownerName` | `string` | 是 |  |
| `publishedAt` | `string \| null` | 否 |  |
| `offlineAt` | `string \| null` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |

#### `POST /api/v1/template-cases/{case_id}/online`

**重新上架案例**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `case_id` | path | `string` | 是 |  |

**响应** `ApiResponse<TemplateCaseOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `description` | `string` | 是 |  |
| `category` | `string` | 是 |  |
| `status` | `"published" \| "offline"` | 是 |  |
| `specId` | `string` | 是 |  |
| `specKey` | `string` | 是 |  |
| `specName` | `string` | 是 |  |
| `specVersion` | `number` | 是 |  |
| `sourceMissing` | `boolean` | 否 |  |
| `config` | `Record<string, unknown>` | 否 |  |
| `ownerId` | `string` | 是 |  |
| `ownerName` | `string` | 是 |  |
| `publishedAt` | `string \| null` | 否 |  |
| `offlineAt` | `string \| null` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |

#### `POST /api/v1/template-cases/{case_id}/restore`

**从回收站恢复案例**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `case_id` | path | `string` | 是 |  |

**响应** `ApiResponse<TemplateCaseOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `description` | `string` | 是 |  |
| `category` | `string` | 是 |  |
| `status` | `"published" \| "offline"` | 是 |  |
| `specId` | `string` | 是 |  |
| `specKey` | `string` | 是 |  |
| `specName` | `string` | 是 |  |
| `specVersion` | `number` | 是 |  |
| `sourceMissing` | `boolean` | 否 |  |
| `config` | `Record<string, unknown>` | 否 |  |
| `ownerId` | `string` | 是 |  |
| `ownerName` | `string` | 是 |  |
| `publishedAt` | `string \| null` | 否 |  |
| `offlineAt` | `string \| null` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |

#### `POST /api/v1/template-specs`

**保存草稿（同内容幂等，revision 冲突 409）**

**请求体** `TemplateSpecIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `key` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `description` | `string` | 否 |  |
| `model` | `string` | 是 |  |
| `allowedModels` | `string[]` | 否 |  |
| `params` | `Record<string, unknown>` | 否 |  |
| `prompt` | `string` | 是 |  |
| `randomPrompt` | `string` | 否 |  |
| `slots` | `SpecSlotIn[]` | 否 |  |
| `groups` | `SpecGroupIn[]` | 否 |  |
| `attributes` | `Record<string, string>` | 否 |  |
| `demoAssetId` | `string \| null` | 否 |  |
| `frameCandidateCount` | `number` | 否 |  |
| `frameImageModel` | `string` | 否 |  |
| `revision` | `number \| null` | 否 |  |

**响应** `ApiResponse<TemplateSpecOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `key` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `description` | `string` | 是 |  |
| `ownerId` | `string` | 是 |  |
| `ownerName` | `string` | 否 | 封装人显示名 |
| `status` | `"draft" \| "published" \| "testing" \| "disabled"` | 是 |  |
| `revision` | `number` | 是 |  |
| `fingerprint` | `string` | 是 |  |
| `currentVersion` | `number` | 是 |  |
| `publishedAt` | `string \| null` | 否 |  |
| `disabledAt` | `string \| null` | 否 |  |
| `deletedAt` | `string \| null` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |
| `firstPublishedAt` | `string \| null` | 否 |  |
| `draft` | `TemplateSpecIn \| null` | 否 |  |
| `demoAssetId` | `string \| null` | 否 |  |
| `tagIds` | `string[]` | 否 |  |
| `usageCount` | `number` | 是 | 累计使用次数（含失败/进行中） |
| `frameCandidateCount` | `number` | 否 |  |
| `frameImageModel` | `string` | 否 |  |
| `latest` | `SpecVersionOut \| null` | 否 |  |

#### `GET /api/v1/template-specs`

**本人可见的规格列表**

模板封装（本人列表）：status / keyword / 标签 / 排序 / 日期范围均走服务端。

筛选与排序参数与模板库 `/published` 同名同义（`list_out` 同一份实现），
模板封装页的「按名称 / 状态 / 排序 / 时间范围」直接复用。

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `status` | query | `string` | 否 |  |
| `keyword` | query | `string` | 否 |  |
| `tagIds` | query | `string[] | null` | 否 |  |
| `sort` | query | `SpecSort` | 否 | 排序：-updatedAt（默认）/ updatedAt / -firstPublishedAt / firstPublishedAt |
| `dateField` | query | `SpecDateField | null` | 否 | 日期筛选字段：updatedAt（缺省）/ firstPublishedAt |
| `dateFrom` | query | `string | null` | 否 | 起始时间（含），ISO 8601；本地自然日零点转 UTC |
| `dateTo` | query | `string | null` | 否 | 结束时间（不含），ISO 8601；结束日次日零点转 UTC |
| `page` | query | `number` | 否 |  |
| `pageSize` | query | `number` | 否 |  |

**响应** `ApiResponse<TemplateSpecListOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `TemplateSpecOut[]` | 否 |  |
| `total` | `number` | 否 |  |

#### `POST /api/v1/template-specs/debug/rewrite`

**LLM 调试台：改写并预览生成提示词（不创建任务）**

调一次模型 + 纯函数编译；不落库、不调 task、不物化素材。

**请求体** `RewriteDebugIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `templateKey` | `string` | 是 |  |
| `version` | `number \| null` | 否 |  |
| `model` | `string` | 否 |  |
| `fallbackModel` | `string` | 否 |  |
| `systemPrompt` | `string` | 是 |  |
| `temperature` | `number` | 否 |  |
| `maxTokens` | `number \| null` | 否 |  |
| `extraParams` | `Record<string, unknown>` | 否 |  |
| `callTimeoutSec` | `number` | 否 |  |
| `totalBudgetSec` | `number` | 否 |  |

**响应** `ApiResponse<RewriteDebugOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `ok` | `boolean` | 是 |  |
| `error` | `string` | 否 |  |
| `requestedModel` | `string` | 否 |  |
| `systemPrompt` | `string` | 是 |  |
| `userPayload` | `string` | 是 |  |
| `requestParams` | `Record<string, unknown>` | 否 |  |
| `rawOutput` | `string` | 否 |  |
| `rewrittenTexts` | `Record<string, string>` | 否 |  |
| `finalPrompt` | `string` | 否 |  |
| `referenceLibraryIds` | `string[]` | 否 |  |
| `textLibraryIds` | `string[]` | 否 |  |
| `compiledParams` | `Record<string, unknown>` | 否 |  |
| `promptLength` | `number` | 否 |  |
| `promptLimit` | `number` | 否 |  |
| `capability` | `string` | 否 |  |
| `llmModel` | `string` | 否 |  |
| `llmPlatformModel` | `string` | 否 |  |
| `finishReason` | `string` | 否 |  |
| `usage` | `RewriteDebugUsageOut` | 否 |  |
| `latencyMs` | `number` | 否 |  |
| `syntheticSlots` | `string[]` | 否 |  |

#### `PUT /api/v1/template-specs/debug/settings`

**LLM 调试台：把当前 system prompt / 温度 / 模型保存为生产配置**

写入 `app_meta.llm.random_rewrite`；下一次随机档编译即生效。

**请求体** `RandomRewriteSettingsIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `model` | `string` | 否 |  |
| `fallbackModel` | `string` | 否 |  |
| `systemPrompt` | `string` | 是 |  |
| `temperature` | `number` | 否 |  |
| `maxTokens` | `number \| null` | 否 |  |
| `extraParams` | `Record<string, unknown>` | 否 |  |
| `callTimeoutSec` | `number` | 否 |  |
| `totalBudgetSec` | `number` | 否 |  |

**响应** `ApiResponse<RandomRewriteSettingsOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `model` | `string` | 是 |  |
| `fallbackModel` | `string` | 否 |  |
| `systemPrompt` | `string` | 是 |  |
| `temperature` | `number` | 是 |  |
| `maxTokens` | `number \| null` | 否 |  |
| `extraParams` | `Record<string, unknown>` | 否 |  |
| `callTimeoutSec` | `number` | 是 |  |
| `totalBudgetSec` | `number` | 是 |  |

#### `GET /api/v1/template-specs/debug/templates`

**LLM 调试台：可调试的模板与默认改写参数**

只读：列出有发布版本的模板，并给出默认 system prompt / 温度。

**响应** `ApiResponse<RewriteDebugOptionsOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `templates` | `DebugTemplateOut[]` | 否 |  |
| `defaultSystemPrompt` | `string` | 是 |  |
| `defaultTemperature` | `number` | 是 |  |
| `maxSourceChars` | `number` | 是 |  |
| `currentSettings` | `RandomRewriteSettingsOut` | 是 |  |
| `customized` | `boolean` | 否 |  |

#### `GET /api/v1/template-specs/limits`

**编辑页要显示的上限（存草稿 / 可发布）**

上限只在这里给一次，前端不再抄一份数字。

必须声明在 `/{key}` 之前，否则 `limits` 会被当成一个规格 key。

**响应** `ApiResponse<SpecLimitsOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `promptMax` | `number` | 否 |  |
| `promptExecutionLimit` | `number` | 否 |  |
| `imagePromptExecutionLimit` | `number` | 否 |  |

#### `GET /api/v1/template-specs/published`

**模板库：已发布 / 测试中卡片**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `status` | query | `"published" | "testing"` | 否 | 已发布 / 测试中 |
| `keyword` | query | `string` | 否 |  |
| `tagIds` | query | `string[] | null` | 否 |  |
| `target` | query | `"all" | "replacement" | "generation"` | 否 | 按模型声明的替换能力筛：replacement / generation / all |
| `sort` | query | `SpecSort` | 否 | 排序：-updatedAt（默认）/ updatedAt / -firstPublishedAt / firstPublishedAt |
| `dateField` | query | `SpecDateField | null` | 否 | 日期筛选字段：updatedAt（缺省）/ firstPublishedAt |
| `dateFrom` | query | `string | null` | 否 | 起始时间（含），ISO 8601；本地自然日零点转 UTC |
| `dateTo` | query | `string | null` | 否 | 结束时间（不含），ISO 8601；结束日次日零点转 UTC |
| `mine` | query | `boolean` | 否 | 只看当前用户自己封装的模板（模板库「只看自己的」） |
| `ownerKeyword` | query | `string` | 否 | 按封装人显示名或账号 id 模糊筛（模板库「按封装人筛选」） |
| `page` | query | `number` | 否 |  |
| `pageSize` | query | `number` | 否 |  |

**响应** `ApiResponse<TemplateSpecListOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `TemplateSpecOut[]` | 否 |  |
| `total` | `number` | 否 |  |

#### `GET /api/v1/template-specs/tags`

**模板标签词表（两级平铺，含每个标签的模板数）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `scope` | query | `"all" | "mine" | "published"` | 否 | 计数口径：all / 我的全部状态 / 模板库 |
| `status` | query | `"published" | "testing"` | 否 | scope=published 时的计数状态 |

**响应** `ApiResponse<TagOut[]>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `[].id` | `string` | 是 |  |
| `[].name` | `string` | 是 |  |
| `[].parentId` | `string \| null` | 否 |  |
| `[].parentName` | `string \| null` | 否 |  |
| `[].depth` | `number` | 否 |  |
| `[].specCount` | `number` | 否 |  |

#### `POST /api/v1/template-specs/tags`

**新建模板标签（同父同名返回已有那条）**

**请求体** `modules__template_pack__spec_schema__TagIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 是 |  |
| `parentId` | `string \| null` | 否 |  |

**响应** `ApiResponse<TagOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `parentId` | `string \| null` | 否 |  |
| `parentName` | `string \| null` | 否 |  |
| `depth` | `number` | 否 |  |
| `specCount` | `number` | 否 |  |

#### `PATCH /api/v1/template-specs/tags/{tag_id}`

**重命名模板标签**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `tag_id` | path | `string` | 是 |  |

**请求体** `modules__template_pack__spec_schema__TagIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 是 |  |
| `parentId` | `string \| null` | 否 |  |

**响应** `ApiResponse<TagOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `parentId` | `string \| null` | 否 |  |
| `parentName` | `string \| null` | 否 |  |
| `depth` | `number` | 否 |  |
| `specCount` | `number` | 否 |  |

#### `DELETE /api/v1/template-specs/tags/{tag_id}`

**删除模板标签**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `tag_id` | path | `string` | 是 |  |

**响应** `ApiResponse<null>`（前端取 `res.data`）

#### `PATCH /api/v1/template-specs/tags/{tag_id}/parent`

**移动模板标签层级**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `tag_id` | path | `string` | 是 |  |

**请求体** `modules__template_pack__spec_schema__TagParentIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `parentId` | `string \| null` | 否 |  |

**响应** `ApiResponse<TagOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `parentId` | `string \| null` | 否 |  |
| `parentName` | `string \| null` | 否 |  |
| `depth` | `number` | 否 |  |
| `specCount` | `number` | 否 |  |

#### `GET /api/v1/template-specs/trash`

**回收站：已软删的规格**

必须声明在 `/{key}` 之前，否则 `trash` 会被当成一个 key。

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `keyword` | query | `string` | 否 |  |
| `page` | query | `number` | 否 |  |
| `pageSize` | query | `number` | 否 |  |

**响应** `ApiResponse<TemplateSpecListOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `TemplateSpecOut[]` | 否 |  |
| `total` | `number` | 否 |  |

#### `POST /api/v1/template-specs/validate`

**预检模板规格（不落库）**

**请求体** `TemplateSpecIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `key` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `description` | `string` | 否 |  |
| `model` | `string` | 是 |  |
| `allowedModels` | `string[]` | 否 |  |
| `params` | `Record<string, unknown>` | 否 |  |
| `prompt` | `string` | 是 |  |
| `randomPrompt` | `string` | 否 |  |
| `slots` | `SpecSlotIn[]` | 否 |  |
| `groups` | `SpecGroupIn[]` | 否 |  |
| `attributes` | `Record<string, string>` | 否 |  |
| `demoAssetId` | `string \| null` | 否 |  |
| `frameCandidateCount` | `number` | 否 |  |
| `frameImageModel` | `string` | 否 |  |
| `revision` | `number \| null` | 否 |  |

**响应** `ApiResponse<SpecValidateOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `valid` | `boolean` | 否 |  |
| `fingerprint` | `string` | 是 |  |

#### `GET /api/v1/template-specs/{key}`

**规格详情（含草稿与最近发布）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `key` | path | `string` | 是 |  |

**响应** `ApiResponse<TemplateSpecOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `key` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `description` | `string` | 是 |  |
| `ownerId` | `string` | 是 |  |
| `ownerName` | `string` | 否 | 封装人显示名 |
| `status` | `"draft" \| "published" \| "testing" \| "disabled"` | 是 |  |
| `revision` | `number` | 是 |  |
| `fingerprint` | `string` | 是 |  |
| `currentVersion` | `number` | 是 |  |
| `publishedAt` | `string \| null` | 否 |  |
| `disabledAt` | `string \| null` | 否 |  |
| `deletedAt` | `string \| null` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |
| `firstPublishedAt` | `string \| null` | 否 |  |
| `draft` | `TemplateSpecIn \| null` | 否 |  |
| `demoAssetId` | `string \| null` | 否 |  |
| `tagIds` | `string[]` | 否 |  |
| `usageCount` | `number` | 是 | 累计使用次数（含失败/进行中） |
| `frameCandidateCount` | `number` | 否 |  |
| `frameImageModel` | `string` | 否 |  |
| `latest` | `SpecVersionOut \| null` | 否 |  |

#### `DELETE /api/v1/template-specs/{key}`

**移进回收站（软删，可恢复）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `key` | path | `string` | 是 |  |

**响应** `ApiResponse<TemplateSpecOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `key` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `description` | `string` | 是 |  |
| `ownerId` | `string` | 是 |  |
| `ownerName` | `string` | 否 | 封装人显示名 |
| `status` | `"draft" \| "published" \| "testing" \| "disabled"` | 是 |  |
| `revision` | `number` | 是 |  |
| `fingerprint` | `string` | 是 |  |
| `currentVersion` | `number` | 是 |  |
| `publishedAt` | `string \| null` | 否 |  |
| `disabledAt` | `string \| null` | 否 |  |
| `deletedAt` | `string \| null` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |
| `firstPublishedAt` | `string \| null` | 否 |  |
| `draft` | `TemplateSpecIn \| null` | 否 |  |
| `demoAssetId` | `string \| null` | 否 |  |
| `tagIds` | `string[]` | 否 |  |
| `usageCount` | `number` | 是 | 累计使用次数（含失败/进行中） |
| `frameCandidateCount` | `number` | 否 |  |
| `frameImageModel` | `string` | 否 |  |
| `latest` | `SpecVersionOut \| null` | 否 |  |

#### `POST /api/v1/template-specs/{key}/compile`

**填表结果 → 执行请求体（纯映射，不落库）**

给模板库用：拿到出参后由前端直接 `POST /tasks`。

挂 `rate_limit` 是因为路由策略按 HTTP 方法扫写路由（POST 一律要限流），
而这条虽然无副作用，形状上是 POST。

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `key` | path | `string` | 是 |  |

**请求体** `SpecCompileIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `version` | `number \| null` | 否 |  |
| `model` | `string \| null` | 否 |  |
| `slotValues` | `Record<string, string[]>` | 否 |  |
| `frameSelections` | `Record<string, string>` | 否 |  |
| `useRandomPrompt` | `boolean` | 否 |  |
| `slotTextOverrides` | `Record<string, string>` | 否 |  |
| `paramOverrides` | `Record<string, unknown>` | 否 |  |

**响应** `ApiResponse<SpecCompileOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `version` | `number` | 是 |  |
| `model` | `string` | 是 |  |
| `prompt` | `string` | 是 |  |
| `params` | `Record<string, unknown>` | 是 |  |
| `referenceLibraryIds` | `string[]` | 否 |  |
| `textLibraryIds` | `string[]` | 否 |  |
| `frameReferenceIds` | `string[]` | 否 |  |
| `slots` | `CompiledSlotOut[]` | 否 |  |

#### `POST /api/v1/template-specs/{key}/disable`

**下架（历史版本保留）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `key` | path | `string` | 是 |  |

**响应** `ApiResponse<TemplateSpecOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `key` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `description` | `string` | 是 |  |
| `ownerId` | `string` | 是 |  |
| `ownerName` | `string` | 否 | 封装人显示名 |
| `status` | `"draft" \| "published" \| "testing" \| "disabled"` | 是 |  |
| `revision` | `number` | 是 |  |
| `fingerprint` | `string` | 是 |  |
| `currentVersion` | `number` | 是 |  |
| `publishedAt` | `string \| null` | 否 |  |
| `disabledAt` | `string \| null` | 否 |  |
| `deletedAt` | `string \| null` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |
| `firstPublishedAt` | `string \| null` | 否 |  |
| `draft` | `TemplateSpecIn \| null` | 否 |  |
| `demoAssetId` | `string \| null` | 否 |  |
| `tagIds` | `string[]` | 否 |  |
| `usageCount` | `number` | 是 | 累计使用次数（含失败/进行中） |
| `frameCandidateCount` | `number` | 否 |  |
| `frameImageModel` | `string` | 否 |  |
| `latest` | `SpecVersionOut \| null` | 否 |  |

#### `GET /api/v1/template-specs/{key}/estimated-cost`

**模板预估花费（近 30 天成功任务均值）**

模板库右侧栏的「大概要花多少」。

**不校验 key 是否存在**：这是纯聚合值，一个从没被结算过的模板（或 key
拼错）得到的都是「样本不足」，404 只会让前端多写一段无用的分支。
端口未接上 / 读失败同样给空预估 —— 花费是次要信息，不能挡住选模板。

声明在 `GET /{key}` 之前：虽然两段路径不会被单段的 `/{key}` 吃掉，但
`key` 下的只读子资源都排在同一处（与 `/published`、`/trash`、`/limits`
一个规矩），从上往下读路由表时不用逐个确认哪条会先命中。

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `key` | path | `string` | 是 |  |
| `version` | query | `number | null` | 否 | 模板版本；不传 = 按整个模板 |
| `model` | query | `string | null` | 否 | 模型 id；不传 = 该模板全部模型 |

**响应** `ApiResponse<TemplateCostEstimateOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `amountFen` | `number \| null` | 否 | 预估净额（整数分）；null = 样本不足，不是 0 |
| `samples` | `number` | 否 | 参与均值的成功任务数 |
| `scope` | `"model" \| "model_key" \| "version" \| "key" \| "insufficient"` | 否 | 口径：model 当前模型+当前版本 / model_key 当前模型跨版本 / version 当前版本跨模型 / key 整个模板 / insufficient 样本不足 |
| `convertedShare` | `number` | 否 | 样本里由积分按比例折算的占比，0-1（换算过就有误差） |
| `windowDays` | `number` | 否 | 均值窗口（天） |

#### `GET /api/v1/template-specs/{key}/estimated-cost/models`

**多模型模板的各模型预估（不回退到别的模型）**

多模型模板的右侧栏区间：**每个模型各算一份**，前端取最小/最大。

与单模型预估的区别：这里不做跨模型回退。一个模型样本不足时，它的
`amountFen` 就是 null，由前端说明「覆盖了几个模型」，而不是拿别的模型
的价格冒充它。端口未接 / 读失败同样返回空列表，不挡住模板库。

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `key` | path | `string` | 是 |  |
| `version` | query | `number | null` | 否 | 模板版本；不传 = 按整个模板 |
| `models` | query | `string | null` | 否 | 逗号分隔的模型 id；前端按模板 allowedModels 传 |

**响应** `ApiResponse<TemplateCostModelsOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `models` | `TemplateModelEstimateOut[]` | 否 | 按请求的模型顺序返回；样本不足的项 amountFen 为 null |
| `windowDays` | `number` | 否 | 均值窗口（天） |

#### `POST /api/v1/template-specs/{key}/frame-batches`

**创建帧候选批次：抽帧并调用生图模型生成候选新帧**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `key` | path | `string` | 是 |  |

**请求体** `FrameBatchIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `version` | `number \| null` | 否 |  |
| `slotValues` | `Record<string, string[]>` | 否 |  |

**响应** `ApiResponse<FrameBatchOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `specKey` | `string` | 是 |  |
| `specVersion` | `number` | 是 |  |
| `status` | `string` | 是 |  |
| `imageModel` | `string` | 是 |  |
| `candidateCount` | `number` | 是 |  |
| `ownerId` | `string` | 是 |  |
| `error` | `string` | 否 |  |
| `selections` | `Record<string, string>` | 否 |  |
| `frames` | `FrameBatchFrameOut[]` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `startedAt` | `string \| null` | 否 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `expiresAt` | `string \| null` | 否 |  |

#### `GET /api/v1/template-specs/{key}/frame-batches`

**本人未过期/未丢弃的帧候选批次（恢复用）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `key` | path | `string` | 是 |  |
| `version` | query | `number | null` | 否 |  |

**响应** `ApiResponse<FrameBatchOut[]>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `[].id` | `string` | 是 |  |
| `[].specKey` | `string` | 是 |  |
| `[].specVersion` | `number` | 是 |  |
| `[].status` | `string` | 是 |  |
| `[].imageModel` | `string` | 是 |  |
| `[].candidateCount` | `number` | 是 |  |
| `[].ownerId` | `string` | 是 |  |
| `[].error` | `string` | 否 |  |
| `[].selections` | `Record<string, string>` | 否 |  |
| `[].frames` | `FrameBatchFrameOut[]` | 否 |  |
| `[].createdAt` | `string` | 是 |  |
| `[].startedAt` | `string \| null` | 否 |  |
| `[].finishedAt` | `string \| null` | 否 |  |
| `[].expiresAt` | `string \| null` | 否 |  |

#### `GET /api/v1/template-specs/{key}/frame-batches/{batch_id}`

**帧候选批次详情**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `key` | path | `string` | 是 |  |
| `batch_id` | path | `string` | 是 |  |

**响应** `ApiResponse<FrameBatchOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `specKey` | `string` | 是 |  |
| `specVersion` | `number` | 是 |  |
| `status` | `string` | 是 |  |
| `imageModel` | `string` | 是 |  |
| `candidateCount` | `number` | 是 |  |
| `ownerId` | `string` | 是 |  |
| `error` | `string` | 否 |  |
| `selections` | `Record<string, string>` | 否 |  |
| `frames` | `FrameBatchFrameOut[]` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `startedAt` | `string \| null` | 否 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `expiresAt` | `string \| null` | 否 |  |

#### `DELETE /api/v1/template-specs/{key}/frame-batches/{batch_id}`

**丢弃批次（未终态标记 discarded，并清理候选 blob）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `key` | path | `string` | 是 |  |
| `batch_id` | path | `string` | 是 |  |

**响应** `ApiResponse<null>`（前端取 `res.data`）

#### `GET /api/v1/template-specs/{key}/frame-batches/{batch_id}/candidates/{candidate_id}/image`

**读取候选帧图片（仅批次 owner、未过期/未丢弃）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `key` | path | `string` | 是 |  |
| `batch_id` | path | `string` | 是 |  |
| `candidate_id` | path | `string` | 是 |  |

**响应** `ApiResponse<unknown>`（前端取 `res.data`）

#### `POST /api/v1/template-specs/{key}/frame-batches/{batch_id}/retry`

**重试失败候选（attempts 达上限拒绝）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `key` | path | `string` | 是 |  |
| `batch_id` | path | `string` | 是 |  |

**请求体** `FrameBatchRetryIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `candidateIds` | `string[]` | 否 |  |

**响应** `ApiResponse<FrameBatchOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `specKey` | `string` | 是 |  |
| `specVersion` | `number` | 是 |  |
| `status` | `string` | 是 |  |
| `imageModel` | `string` | 是 |  |
| `candidateCount` | `number` | 是 |  |
| `ownerId` | `string` | 是 |  |
| `error` | `string` | 否 |  |
| `selections` | `Record<string, string>` | 否 |  |
| `frames` | `FrameBatchFrameOut[]` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `startedAt` | `string \| null` | 否 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `expiresAt` | `string \| null` | 否 |  |

#### `POST /api/v1/template-specs/{key}/frame-batches/{batch_id}/select`

**选择候选帧（只允许 succeeded 候选）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `key` | path | `string` | 是 |  |
| `batch_id` | path | `string` | 是 |  |

**请求体** `FrameBatchSelectIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `selections` | `Record<string, string>` | 否 |  |

**响应** `ApiResponse<FrameBatchOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `specKey` | `string` | 是 |  |
| `specVersion` | `number` | 是 |  |
| `status` | `string` | 是 |  |
| `imageModel` | `string` | 是 |  |
| `candidateCount` | `number` | 是 |  |
| `ownerId` | `string` | 是 |  |
| `error` | `string` | 否 |  |
| `selections` | `Record<string, string>` | 否 |  |
| `frames` | `FrameBatchFrameOut[]` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `startedAt` | `string \| null` | 否 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `expiresAt` | `string \| null` | 否 |  |

#### `POST /api/v1/template-specs/{key}/publish`

**发布：把当前草稿冻结成新版本**

发布是**对外公开**的那一刻：从这里起，固定槽位的素材与展示案例必须
**所有登录用户都读得到**（`purpose=case` 或 `visibility=team`），否则 400。

草稿阶段不这么判 —— 作者在自己的工作区里引用自己的私有素材完全正常。
收紧的理由见 `spec_gate._check_fixed_refs`：复用者填表时是用**复用者的
身份**再判一次可见性的，而固定槽位在编译期必须等于作者钉的那一条
（复用者没法自己换一张），所以作者的私有素材一发布，这个模板对所有人
就是坏的 —— 错误还要延迟到别人点「生成」才炸出来。

草稿里已经钉了私有素材的作者有两条出路：把素材移进案例池，或改成团队可见。

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `key` | path | `string` | 是 |  |
| `expectedRevision` | query | `number | null` | 否 | 预检/保存时看到的修订号 |

**响应** `ApiResponse<SpecPublishOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `version` | `number` | 是 |  |
| `spec` | `TemplateSpecOut` | 是 |  |

#### `POST /api/v1/template-specs/{key}/publish-test`

**发布测试版（仅作者可测试）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `key` | path | `string` | 是 |  |
| `expectedRevision` | query | `number | null` | 否 | 预检/保存时看到的修订号 |

**响应** `ApiResponse<SpecPublishOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `version` | `number` | 是 |  |
| `spec` | `TemplateSpecOut` | 是 |  |

#### `POST /api/v1/template-specs/{key}/restore`

**从回收站恢复**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `key` | path | `string` | 是 |  |

**响应** `ApiResponse<TemplateSpecOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `key` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `description` | `string` | 是 |  |
| `ownerId` | `string` | 是 |  |
| `ownerName` | `string` | 否 | 封装人显示名 |
| `status` | `"draft" \| "published" \| "testing" \| "disabled"` | 是 |  |
| `revision` | `number` | 是 |  |
| `fingerprint` | `string` | 是 |  |
| `currentVersion` | `number` | 是 |  |
| `publishedAt` | `string \| null` | 否 |  |
| `disabledAt` | `string \| null` | 否 |  |
| `deletedAt` | `string \| null` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |
| `firstPublishedAt` | `string \| null` | 否 |  |
| `draft` | `TemplateSpecIn \| null` | 否 |  |
| `demoAssetId` | `string \| null` | 否 |  |
| `tagIds` | `string[]` | 否 |  |
| `usageCount` | `number` | 是 | 累计使用次数（含失败/进行中） |
| `frameCandidateCount` | `number` | 否 |  |
| `frameImageModel` | `string` | 否 |  |
| `latest` | `SpecVersionOut \| null` | 否 |  |

#### `PATCH /api/v1/template-specs/{key}/tags`

**给模板打标签（完整替换，不改草稿/不发版）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `key` | path | `string` | 是 |  |

**请求体** `SpecTagsIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `tagIds` | `string[]` | 否 |  |

**响应** `ApiResponse<TemplateSpecOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `key` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `description` | `string` | 是 |  |
| `ownerId` | `string` | 是 |  |
| `ownerName` | `string` | 否 | 封装人显示名 |
| `status` | `"draft" \| "published" \| "testing" \| "disabled"` | 是 |  |
| `revision` | `number` | 是 |  |
| `fingerprint` | `string` | 是 |  |
| `currentVersion` | `number` | 是 |  |
| `publishedAt` | `string \| null` | 否 |  |
| `disabledAt` | `string \| null` | 否 |  |
| `deletedAt` | `string \| null` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |
| `firstPublishedAt` | `string \| null` | 否 |  |
| `draft` | `TemplateSpecIn \| null` | 否 |  |
| `demoAssetId` | `string \| null` | 否 |  |
| `tagIds` | `string[]` | 否 |  |
| `usageCount` | `number` | 是 | 累计使用次数（含失败/进行中） |
| `frameCandidateCount` | `number` | 否 |  |
| `frameImageModel` | `string` | 否 |  |
| `latest` | `SpecVersionOut \| null` | 否 |  |

#### `POST /api/v1/template-specs/{key}/withdraw`

**已发布 → 测试中（立即取消其他人的使用资格）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `key` | path | `string` | 是 |  |

**响应** `ApiResponse<TemplateSpecOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `key` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `description` | `string` | 是 |  |
| `ownerId` | `string` | 是 |  |
| `ownerName` | `string` | 否 | 封装人显示名 |
| `status` | `"draft" \| "published" \| "testing" \| "disabled"` | 是 |  |
| `revision` | `number` | 是 |  |
| `fingerprint` | `string` | 是 |  |
| `currentVersion` | `number` | 是 |  |
| `publishedAt` | `string \| null` | 否 |  |
| `disabledAt` | `string \| null` | 否 |  |
| `deletedAt` | `string \| null` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |
| `firstPublishedAt` | `string \| null` | 否 |  |
| `draft` | `TemplateSpecIn \| null` | 否 |  |
| `demoAssetId` | `string \| null` | 否 |  |
| `tagIds` | `string[]` | 否 |  |
| `usageCount` | `number` | 是 | 累计使用次数（含失败/进行中） |
| `frameCandidateCount` | `number` | 否 |  |
| `frameImageModel` | `string` | 否 |  |
| `latest` | `SpecVersionOut \| null` | 否 |  |

### 4.18 用量看板（4 个）

| 方法 | 路径 | 说明 | 鉴权 |
|---|---|---|---|
| `GET` | `/api/v1/usage/cost` | 用量花费（趋势 / 用户 / 模板） | 🔒 |
| `GET` | `/api/v1/usage/overview` | 用量总览（汇总 / 趋势 / 构成） | 🔒 |
| `GET` | `/api/v1/usage/records` | 用量明细 | 🔒 |
| `GET` | `/api/v1/usage/template-authors` | 封装（模板）用量：按作者汇总，含每张模板的区间使用数据 | 🔒 |

#### `GET /api/v1/usage/cost`

**用量花费（趋势 / 用户 / 模板）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `start` | query | `string | null` | 否 | 区间起点（含，YYYY-MM-DD）。默认：结束日往前推 30 天 |
| `end` | query | `string | null` | 否 | 区间终点（含，YYYY-MM-DD）。默认：今天 |
| `granularity` | query | `UsageGranularity` | 否 | 时间桶粒度：day / week |
| `scope` | query | `UsageScope` | 否 | 数据范围：mine（自己）/ all（全部成员，需要 usage:read:all） |

**响应** `ApiResponse<UsageCostOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `summary` | `UsageCostSummaryOut` | 是 | 区间汇总 |
| `trend` | `UsageCostTrendPointOut[]` | 是 | 时间趋势（区间内补零） |
| `byUser` | `UsageCostGroupOut[]` | 是 | 按使用人分解；没有 `usage:read:all` 时只有本人 |
| `byTemplate` | `UsageCostGroupOut[]` | 是 | 按模板分解；直接生成的任务归到「未使用模板」 |

#### `GET /api/v1/usage/overview`

**用量总览（汇总 / 趋势 / 构成）**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `start` | query | `string | null` | 否 | 区间起点（含，YYYY-MM-DD）。默认：结束日往前推 30 天 |
| `end` | query | `string | null` | 否 | 区间终点（含，YYYY-MM-DD）。默认：今天 |
| `granularity` | query | `UsageGranularity` | 否 | 时间桶粒度：day / week |
| `scope` | query | `UsageScope` | 否 | 数据范围：mine（自己）/ all（全部成员，需要 usage:read:all） |

**响应** `ApiResponse<UsageOverviewOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `summary` | `UsageSummaryOut` | 是 | 区间汇总 |
| `trend` | `UsageTrendPointOut[]` | 是 | 时间趋势 |
| `breakdown` | `UsageBreakdownItemOut[]` | 是 | 构成行 |
| `templateUsers` | `UsageTemplateUserOut[]` | 是 | 模板 × 使用人（只含有模板来源的记录） |
| `sources` | `string[]` | 是 | 实际接上的数据来源标识 |

#### `GET /api/v1/usage/records`

**用量明细**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `start` | query | `string | null` | 否 | 区间起点（含，YYYY-MM-DD）。默认：结束日往前推 30 天 |
| `end` | query | `string | null` | 否 | 区间终点（含，YYYY-MM-DD）。默认：今天 |
| `scope` | query | `UsageScope` | 否 | 数据范围：mine（自己）/ all（全部成员，需要 usage:read:all） |
| `page` | query | `number` | 否 | 页码，从 1 开始 |
| `pageSize` | query | `number` | 否 | 每页条数 |

**响应** `ApiResponse<Page<UsageRecordOut>>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `UsageRecordOut[]` | 是 | 当前页数据 |
| `total` | `number` | 是 | 总条数（用于分页器） |
| `page` | `number` | 是 | 当前页码，从 1 开始 |
| `pageSize` | `number` | 是 | 每页条数 |

#### `GET /api/v1/usage/template-authors`

**封装（模板）用量：按作者汇总，含每张模板的区间使用数据**

| 参数 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `start` | query | `string | null` | 否 | 区间起点（含，YYYY-MM-DD）。默认：结束日往前推 30 天 |
| `end` | query | `string | null` | 否 | 区间终点（含，YYYY-MM-DD）。默认：今天 |
| `scope` | query | `UsageScope` | 否 | 数据范围：mine（自己）/ all（全部成员，需要 usage:read:all） |

**响应** `ApiResponse<UsageTemplateAuthorsOut>`（前端取 `res.data`）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `start` | `string` | 是 | 区间起点（UTC，含当日） |
| `end` | `string` | 是 | 区间终点（UTC，含当日） |
| `scope` | `UsageScope` | 是 | **实际生效**的作者范围（越权会被降级为 mine） |
| `clamped` | `boolean` | 是 | 请求区间超过上限被截断；前端据此提示 |
| `templateCount` | `number` | 是 | 区间内首次公开发布的模板数 |
| `authorCount` | `number` | 是 | 区间内有首次公开发布模板的作者数 |
| `total` | `number` | 是 | 尝试次数合计 |
| `succeeded` | `number` | 是 | 成功次数合计 |
| `failed` | `number` | 是 | 失败次数合计 |
| `pending` | `number` | 是 | 排队 / 进行中合计 |
| `successRate` | `number` | 是 | 成功率，0-1 |
| `authors` | `UsageTemplateAuthorOut[]` | 是 | 按作者分组；mine 时只有本人 |
| `sources` | `string[]` | 是 | 实际接上的数据来源标识（含取数失败的来源） |

---

## 5. 数据模型

### `AccountOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |

### `AccountsOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `AccountOut[]` | 否 |  |
| `total` | `number` | 否 |  |
| `page` | `number` | 否 |  |
| `pageSize` | `number` | 否 |  |

### `AnalyticsAxisOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `key` | `string` | 是 |  |
| `label` | `string` | 是 |  |

### `AnalyticsDetailOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `startDate` | `string` | 是 |  |
| `endDate` | `string` | 是 |  |
| `page` | `number` | 否 |  |
| `pageSize` | `number` | 否 |  |
| `total` | `number` | 否 |  |
| `items` | `AnalyticsDetailRowOut[]` | 否 |  |

### `AnalyticsDetailRowOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `statDate` | `string` | 是 |  |
| `videoId` | `string` | 是 |  |
| `videoName` | `string` | 是 |  |
| `coverPath` | `string` | 否 |  |
| `videoPath` | `string` | 否 |  |
| `linkUrl` | `string` | 否 |  |
| `teamName` | `string` | 否 |  |
| `groupName` | `string` | 否 |  |
| `authorName` | `string` | 否 |  |
| `cate1` | `string` | 否 |  |
| `cate2` | `string` | 否 |  |
| `cate3` | `string` | 否 |  |
| `tags` | `AnalyticsTagOut[]` | 否 |  |
| `launchStatusText` | `string` | 否 |  |
| `materialIds` | `string[]` | 否 |  |
| `videoCached` | `boolean` | 否 |  |
| `coverCached` | `boolean` | 否 |  |
| `teardownItemId` | `string` | 否 |  |
| `teardownReportId` | `string` | 否 |  |
| `teardownReportStatus` | `string` | 否 |  |
| `metrics` | `Record<string, number \| null>` | 否 |  |

### `AnalyticsFacetsOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `teams` | `AnalyticsAxisOut[]` | 否 |  |
| `groups` | `AnalyticsAxisOut[]` | 否 |  |
| `authors` | `AnalyticsAxisOut[]` | 否 |  |
| `cate1` | `string[]` | 否 |  |
| `cate2` | `string[]` | 否 |  |
| `cate3` | `string[]` | 否 |  |
| `statuses` | `string[]` | 否 |  |
| `tags` | `AnalyticsTagOut[]` | 否 |  |
| `dataStartDate` | `string \| null` | 否 |  |
| `dataEndDate` | `string \| null` | 否 |  |

### `AnalyticsPivotCellOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `columnKey` | `string` | 是 |  |
| `metrics` | `Record<string, number \| null>` | 否 |  |

### `AnalyticsPivotOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `startDate` | `string` | 是 |  |
| `endDate` | `string` | 是 |  |
| `rowDim` | `string` | 是 |  |
| `colDim` | `string` | 否 |  |
| `metrics` | `string[]` | 否 |  |
| `columns` | `AnalyticsAxisOut[]` | 否 |  |
| `rows` | `AnalyticsPivotRowOut[]` | 否 |  |
| `grandTotal` | `Record<string, number \| null>` | 否 |  |
| `columnTotals` | `AnalyticsPivotCellOut[]` | 否 |  |
| `hasData` | `boolean` | 否 |  |

### `AnalyticsPivotRowOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `key` | `string` | 是 |  |
| `label` | `string` | 是 |  |
| `metrics` | `Record<string, number \| null>` | 否 |  |
| `cells` | `AnalyticsPivotCellOut[]` | 否 |  |

### `AnalyticsTagOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `groupId` | `string` | 否 |  |
| `groupName` | `string` | 否 |  |

### `AnalyticsTrendPointOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `statDate` | `string` | 是 |  |
| `metrics` | `Record<string, number \| null>` | 否 |  |

### `AnalyticsVideoTrendOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `videoId` | `string` | 是 |  |
| `startDate` | `string` | 是 |  |
| `endDate` | `string` | 是 |  |
| `points` | `AnalyticsTrendPointOut[]` | 否 |  |

### `AspectRatio`（枚举）

取值：`9:16`、`16:9`、`1:1`

### `AsrChainIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `providers` | `string[]` | 否 |  |

### `AsrFallbackOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `at` | `string` | 是 |  |
| `provider` | `string` | 是 |  |
| `error` | `string` | 是 |  |

### `AsrHttpConfigIn`

一个通用 HTTP 转写供应商的全部配置（不含名字与密钥）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `model` | `string` | 否 |  |
| `mode` | `string` | 否 |  |
| `url` | `string` | 否 |  |
| `method` | `string` | 否 |  |
| `headers` | `Record<string, string>` | 否 |  |
| `authHeader` | `string` | 否 |  |
| `authPrefix` | `string` | 否 |  |
| `contentType` | `string` | 否 |  |
| `bodyTemplate` | `string` | 否 |  |
| `formFields` | `Record<string, string>` | 否 |  |
| `fileField` | `string` | 否 |  |
| `language` | `string` | 否 |  |
| `timeoutSec` | `number` | 否 |  |
| `maxDurationSec` | `number` | 否 |  |
| `maxBytes` | `number` | 否 |  |
| `textPath` | `string` | 否 |  |
| `segmentsPath` | `string` | 否 |  |
| `segmentText` | `string` | 否 |  |
| `segmentStart` | `string` | 否 |  |
| `segmentEnd` | `string` | 否 |  |
| `timeUnit` | `string` | 否 |  |
| `languagePath` | `string` | 否 |  |
| `taskIdPath` | `string` | 否 |  |
| `pollUrl` | `string` | 否 |  |
| `pollMethod` | `string` | 否 |  |
| `pollHeaders` | `Record<string, string>` | 否 |  |
| `statusPath` | `string` | 否 |  |
| `successValues` | `string[]` | 否 |  |
| `failureValues` | `string[]` | 否 |  |
| `resultUrlPath` | `string` | 否 |  |
| `pollIntervalSec` | `number` | 否 |  |
| `pollTimeoutSec` | `number` | 否 |  |

### `AsrLocalStatusOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `available` | `boolean` | 是 |  |
| `reason` | `string` | 否 |  |
| `model` | `string` | 否 |  |
| `modelVersion` | `string` | 否 |  |
| `language` | `string` | 否 |  |

### `AsrProviderOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 是 |  |
| `source` | `string` | 否 | environment = 进程环境变量；database = 配置库；default = 默认值 |
| `config` | `AsrHttpConfigIn \| null` | 否 |  |
| `configError` | `string` | 否 |  |
| `available` | `boolean` | 否 |  |
| `reason` | `string` | 否 |  |
| `model` | `string` | 否 |  |
| `modelVersion` | `string` | 否 |  |
| `language` | `string` | 否 |  |
| `apiKeyConfigured` | `boolean` | 否 |  |
| `apiKeyMasked` | `string` | 否 |  |
| `apiKeyFingerprint` | `string` | 否 |  |

### `AsrProviderSaveIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 是 |  |
| `apiKey` | `string` | 否 |  |
| `config` | `AsrHttpConfigIn` | 是 |  |

### `AsrProvidersOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `providers` | `AsrProviderOut[]` | 否 |  |
| `chain` | `string[]` | 否 |  |
| `chainError` | `string` | 否 |  |
| `status` | `AsrStatusOut` | 是 |  |
| `local` | `AsrLocalStatusOut` | 是 |  |
| `recentFallbacks` | `AsrFallbackOut[]` | 否 |  |

### `AsrStatusOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `provider` | `string` | 否 |  |
| `available` | `boolean` | 否 |  |
| `reason` | `string` | 否 |  |
| `model` | `string` | 否 |  |
| `modelVersion` | `string` | 否 |  |
| `language` | `string` | 否 |  |
| `chain` | `string[]` | 否 |  |

### `AssetPatchIn`

改名 / 换标签。**不含可见性**：共享必须走申请单，否则审批就没有意义了。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string \| null` | 否 |  |
| `tagIds` | `string[] \| null` | 否 |  |
| `expectedVersion` | `number \| null` | 否 |  |

### `AssetSort`（枚举）

取值：`-createdAt`、`createdAt`、`name`、`-sizeBytes`

### `BatchClassificationIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `BatchClassificationItemIn[]` | 是 |  |
| `productId` | `string \| null` | 否 |  |
| `ownershipKind` | `string` | 否 |  |
| `competitorId` | `string \| null` | 否 |  |

### `BatchClassificationItemIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `itemId` | `string` | 是 |  |
| `revision` | `number` | 是 |  |

### `BatchClassificationOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `updated` | `number` | 否 |  |

### `BulkAction`（枚举）

取值：`addTag`、`removeTag`、`rename`、`delete`、`restore`、`approveDraft`、`rejectDraft`、`requestShare`、`requestRevoke`

### `BulkIn`

批量写。**逐条判定、逐条提交**：一批里 3 条已共享就返回 7 成功 + 3 条明细。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `ids` | `string[]` | 是 |  |
| `action` | `BulkAction` | 是 |  |
| `payload` | `Record<string, unknown>` | 否 |  |
| `expectedVersions` | `Record<string, number>` | 否 |  |

### `BulkItemResult`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `ok` | `boolean` | 是 |  |
| `errorCode` | `number` | 否 |  |
| `message` | `string` | 否 |  |
| `details` | `Record<string, unknown> \| null` | 否 |  |

### `BulkOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `succeeded` | `number` | 否 |  |
| `failed` | `number` | 否 |  |
| `results` | `BulkItemResult[]` | 否 |  |

### `Capability`（枚举）

取值：`video`、`image`、`audio`

### `CardSubmissionCountsOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `total` | `number` | 否 |  |
| `pendingSubmit` | `number` | 否 |  |
| `submitted` | `number` | 否 |  |
| `approved` | `number` | 否 |  |
| `rejected` | `number` | 否 |  |

### `CardSubmissionCreateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `versionId` | `string` | 是 |  |
| `platform` | `string` | 是 |  |
| `account` | `string` | 否 |  |

### `CardSubmissionListOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `CardSubmissionOut[]` | 否 |  |
| `total` | `number` | 否 |  |
| `page` | `number` | 否 |  |
| `pageSize` | `number` | 否 |  |
| `counts` | `CardSubmissionCountsOut` | 否 |  |

### `CardSubmissionOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `code` | `string` | 是 |  |
| `scriptId` | `string` | 是 |  |
| `scriptTitle` | `string` | 否 |  |
| `versionId` | `string` | 是 |  |
| `versionNo` | `number` | 否 |  |
| `platform` | `string` | 否 |  |
| `account` | `string` | 否 |  |
| `precheckId` | `string` | 否 |  |
| `status` | `string` | 否 |  |
| `submittedBy` | `string` | 否 |  |
| `submittedByName` | `string` | 否 |  |
| `submittedAt` | `string \| null` | 否 |  |
| `resultBy` | `string` | 否 |  |
| `resultByName` | `string` | 否 |  |
| `resultAt` | `string \| null` | 否 |  |
| `rejectText` | `string` | 否 |  |
| `rejectAttachments` | `string[]` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |

### `CardSubmissionResultIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `result` | `"approved" \| "rejected"` | 是 |  |
| `rejectText` | `string` | 否 |  |
| `rejectAttachments` | `string[]` | 否 |  |

### `ClassificationIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `productId` | `string \| null` | 否 |  |
| `ownershipKind` | `string` | 否 |  |
| `competitorId` | `string \| null` | 否 |  |
| `revision` | `number \| null` | 否 |  |

### `ComparisonBlockDiffOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `aBlockId` | `string \| null` | 否 |  |
| `bBlockId` | `string \| null` | 否 |  |
| `diff` | `string` | 否 |  |

### `ComparisonBlockOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `segmentIndex` | `number` | 否 |  |
| `label` | `string` | 否 |  |
| `stage` | `"opening" \| "middle" \| "ending" \| "unmarked"` | 否 |  |
| `functionTags` | `string[]` | 否 |  |
| `startSec` | `number` | 否 |  |
| `endSec` | `number` | 否 |  |
| `durationSec` | `number` | 否 |  |
| `coveredSec` | `number` | 否 |  |
| `shots` | `ComparisonBlockShotOut[]` | 否 |  |

### `ComparisonBlockShotOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `index` | `number` | 否 |  |
| `startSec` | `number` | 否 |  |
| `endSec` | `number` | 否 |  |
| `transcript` | `string` | 否 |  |
| `provenSellingPoints` | `string` | 否 |  |
| `functionTags` | `string[]` | 否 |  |
| `onScreenText` | `string[]` | 否 |  |

### `ComparisonConclusionOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `summary` | `string` | 否 |  |
| `blocksA` | `ComparisonBlockOut[]` | 否 |  |
| `blocksB` | `ComparisonBlockOut[]` | 否 |  |
| `statsA` | `ComparisonStatsOut` | 否 |  |
| `statsB` | `ComparisonStatsOut` | 否 |  |
| `differences` | `ComparisonBlockDiffOut[]` | 否 |  |
| `learnings` | `string[]` | 否 |  |
| `suggestions` | `string[]` | 否 |  |

### `ComparisonStageStatOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `stage` | `"opening" \| "middle" \| "ending" \| "unmarked"` | 是 |  |
| `label` | `string` | 否 |  |
| `durationSec` | `number` | 否 |  |
| `ratio` | `number` | 否 |  |
| `blockCount` | `number` | 否 |  |

### `ComparisonStatsOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `totalDurationSec` | `number` | 否 |  |
| `shotCount` | `number` | 否 |  |
| `blockCount` | `number` | 否 |  |
| `coveredSec` | `number` | 否 |  |
| `coverageRatio` | `number` | 否 |  |
| `avgBlockDurationSec` | `number` | 否 |  |
| `stageStats` | `ComparisonStageStatOut[]` | 否 |  |

### `CompiledSlotOut`

哪几张素材拿到了哪个编号 —— 只给前端画角标，不参与提交。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `key` | `string` | 是 |  |
| `tokens` | `string[]` | 否 |  |
| `assetIds` | `string[]` | 否 |  |

### `ComplianceCheckIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `versionId` | `string` | 否 |  |
| `title` | `string` | 否 |  |
| `segments` | `PrecheckSegmentIn[] \| null` | 否 |  |
| `text` | `string` | 否 |  |
| `persist` | `boolean` | 否 |  |

### `ComplianceCheckListOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `ComplianceCheckSummaryOut[]` | 否 |  |
| `total` | `number` | 否 |  |

### `ComplianceCheckOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 否 |  |
| `scriptId` | `string` | 否 |  |
| `versionId` | `string` | 否 |  |
| `trigger` | `string` | 否 |  |
| `passed` | `boolean` | 否 |  |
| `high` | `number` | 否 |  |
| `medium` | `number` | 否 |  |
| `low` | `number` | 否 |  |
| `ruleCount` | `number` | 否 |  |
| `hits` | `ComplianceHitOut[]` | 否 |  |
| `createdBy` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |

### `ComplianceCheckSummaryOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `scriptId` | `string` | 否 |  |
| `versionId` | `string` | 否 |  |
| `trigger` | `string` | 否 |  |
| `passed` | `boolean` | 否 |  |
| `high` | `number` | 否 |  |
| `medium` | `number` | 否 |  |
| `low` | `number` | 否 |  |
| `ruleCount` | `number` | 否 |  |
| `createdBy` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |

### `ComplianceHitOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 否 |  |
| `ruleId` | `string` | 否 |  |
| `ruleCode` | `string` | 否 |  |
| `violationType` | `string` | 否 |  |
| `riskLevel` | `string` | 否 |  |
| `segmentKey` | `string` | 否 |  |
| `field` | `string` | 否 |  |
| `matchedText` | `string` | 否 |  |
| `quote` | `string` | 否 |  |
| `suggestion` | `string` | 否 |  |
| `status` | `string` | 否 |  |

### `ComplianceRuleImportOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `created` | `number` | 否 |  |
| `codes` | `string[]` | 否 |  |

### `ComplianceRuleIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `violationType` | `string` | 是 |  |
| `riskLevel` | `"high" \| "medium" \| "low"` | 否 |  |
| `matchType` | `"literal" \| "variant" \| "regex"` | 否 |  |
| `terms` | `string[]` | 是 |  |
| `fieldScope` | `("voiceover" \| "subtitle" \| "title" \| "visual_prompt")[]` | 否 |  |
| `platforms` | `string[]` | 否 |  |
| `industries` | `string[]` | 否 |  |
| `basisCase` | `string` | 否 |  |
| `safeReplacement` | `string` | 否 |  |
| `effectiveFrom` | `string \| null` | 否 |  |
| `effectiveTo` | `string \| null` | 否 |  |
| `status` | `"active" \| "inactive"` | 否 |  |
| `sourceChannel` | `string` | 否 |  |
| `sourceRef` | `string` | 否 |  |

### `ComplianceRuleListOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `ComplianceRuleOut[]` | 否 |  |
| `total` | `number` | 否 |  |
| `page` | `number` | 否 |  |
| `pageSize` | `number` | 否 |  |
| `summary` | `ComplianceRuleSummaryOut` | 否 |  |

### `ComplianceRuleOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `code` | `string` | 是 |  |
| `violationType` | `string` | 否 |  |
| `riskLevel` | `string` | 否 |  |
| `matchType` | `string` | 否 |  |
| `terms` | `string[]` | 否 |  |
| `fieldScope` | `string[]` | 否 |  |
| `platforms` | `string[]` | 否 |  |
| `industries` | `string[]` | 否 |  |
| `basisCase` | `string` | 否 |  |
| `safeReplacement` | `string` | 否 |  |
| `effectiveFrom` | `string \| null` | 否 |  |
| `effectiveTo` | `string \| null` | 否 |  |
| `status` | `string` | 否 |  |
| `sourceChannel` | `string` | 否 |  |
| `sourceRef` | `string` | 否 |  |
| `historyHits` | `number` | 否 |  |
| `maintainerId` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |

### `ComplianceRuleSummaryOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `total` | `number` | 否 |  |
| `active` | `number` | 否 |  |
| `high` | `number` | 否 |  |
| `visual` | `number` | 否 |  |

### `ComplianceRuleUpdateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `violationType` | `string \| null` | 否 |  |
| `riskLevel` | `"high" \| "medium" \| "low" \| null` | 否 |  |
| `matchType` | `"literal" \| "variant" \| "regex" \| null` | 否 |  |
| `terms` | `string[] \| null` | 否 |  |
| `fieldScope` | `("voiceover" \| "subtitle" \| "title" \| "visual_prompt")[] \| null` | 否 |  |
| `platforms` | `string[] \| null` | 否 |  |
| `industries` | `string[] \| null` | 否 |  |
| `basisCase` | `string \| null` | 否 |  |
| `safeReplacement` | `string \| null` | 否 |  |
| `effectiveFrom` | `string \| null` | 否 |  |
| `effectiveTo` | `string \| null` | 否 |  |
| `status` | `"active" \| "inactive" \| null` | 否 |  |

### `ConfigChoiceOut`

select 项的一个互斥选项。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `value` | `string` | 是 |  |
| `label` | `string` | 是 |  |

### `ConfigItemOut`

一项可编辑配置。密钥的 `value` 恒为空串，只有指纹，不回显明文。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `key` | `string` | 是 |  |
| `label` | `string` | 是 |  |
| `group` | `string` | 是 |  |
| `secret` | `boolean` | 是 |  |
| `value` | `string` | 否 |  |
| `configured` | `boolean` | 否 |  |
| `fingerprint` | `string` | 否 |  |
| `masked` | `string` | 否 |  |
| `source` | `string` | 否 | environment = 进程环境变量；database = 配置库；default = 默认值 |
| `editable` | `boolean` | 否 |  |
| `hint` | `string` | 否 |  |
| `required` | `boolean` | 否 |  |
| `inputType` | `string` | 否 |  |
| `choices` | `ConfigChoiceOut[]` | 否 |  |
| `default` | `string` | 否 |  |
| `minimum` | `number \| null` | 否 |  |
| `maximum` | `number \| null` | 否 |  |
| `warning` | `string` | 否 | value 不可用时的解释（如环境变量值非法，运行时按默认值生效）；空串表示无需说明 |

### `ConfigListOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `ConfigItemOut[]` | 否 |  |
| `envFile` | `string` | 否 |  |
| `groups` | `string[]` | 否 |  |

### `ConfigUpdateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `values` | `Record<string, string>` | 否 |  |

### `ConfigUpdateOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `updated` | `string[]` | 否 |  |
| `unchanged` | `string[]` | 否 |  |
| `skipped` | `string[]` | 否 |  |

### `ContentScriptAssignIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `mode` | `"" \| "aigc" \| "live" \| "edit" \| "existing"` | 否 |  |
| `assigneeId` | `string \| null` | 否 |  |

### `ContentScriptAssignOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `mode` | `string` | 否 |  |
| `assigneeId` | `string \| null` | 否 |  |

### `ContentScriptBenchmarkIn`

对标出处：拆解报告的段落 / 镜头 + 时间码 + 原话摘录。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `reportId` | `string` | 否 |  |
| `itemId` | `string` | 否 |  |
| `segmentIndex` | `number` | 否 |  |
| `shotId` | `string` | 否 |  |
| `label` | `string` | 否 |  |
| `itemTitle` | `string` | 否 |  |
| `startSec` | `number` | 否 |  |
| `endSec` | `number` | 否 |  |
| `excerpt` | `string` | 否 |  |

### `ContentScriptBenchmarkOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `reportId` | `string` | 否 |  |
| `itemId` | `string` | 否 |  |
| `segmentIndex` | `number` | 否 |  |
| `shotId` | `string` | 否 |  |
| `label` | `string` | 否 |  |
| `itemTitle` | `string` | 否 |  |
| `startSec` | `number` | 否 |  |
| `endSec` | `number` | 否 |  |
| `excerpt` | `string` | 否 |  |

### `ContentScriptCreateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `title` | `string` | 是 |  |
| `category` | `string` | 否 |  |
| `segments` | `ContentScriptSegmentIn[]` | 否 |  |
| `references` | `ContentScriptBenchmarkIn[]` | 否 |  |
| `sourceRefs` | `ContentScriptSourceRefIn[]` | 否 |  |

### `ContentScriptDetailOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `title` | `string` | 是 |  |
| `category` | `string` | 否 |  |
| `ownerId` | `string` | 否 |  |
| `ownerName` | `string` | 否 |  |
| `frameworkCode` | `string` | 否 |  |
| `currentVersionId` | `string` | 否 |  |
| `currentVersionNo` | `number` | 否 |  |
| `status` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |
| `versions` | `ContentScriptVersionMetaOut[]` | 否 |  |
| `currentVersion` | `ContentScriptVersionOut \| null` | 否 |  |

### `ContentScriptListOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `ContentScriptOut[]` | 否 |  |
| `total` | `number` | 否 |  |
| `page` | `number` | 否 |  |
| `pageSize` | `number` | 否 |  |

### `ContentScriptOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `title` | `string` | 是 |  |
| `category` | `string` | 否 |  |
| `ownerId` | `string` | 否 |  |
| `ownerName` | `string` | 否 |  |
| `frameworkCode` | `string` | 否 |  |
| `currentVersionId` | `string` | 否 |  |
| `currentVersionNo` | `number` | 否 |  |
| `status` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |

### `ContentScriptSegmentIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `key` | `"A" \| "B" \| "C" \| "D"` | 是 |  |
| `benchmark` | `ContentScriptBenchmarkIn[]` | 否 |  |
| `content` | `string` | 否 |  |
| `visual` | `string` | 否 |  |
| `subtitle` | `string` | 否 |  |
| `assign` | `ContentScriptAssignIn` | 否 |  |

### `ContentScriptSegmentOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `key` | `string` | 是 |  |
| `benchmark` | `ContentScriptBenchmarkOut[]` | 否 |  |
| `content` | `string` | 否 |  |
| `visual` | `string` | 否 |  |
| `subtitle` | `string` | 否 |  |
| `assign` | `ContentScriptAssignOut` | 否 |  |

### `ContentScriptSourceRefIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `kind` | `"F" \| "D" \| "V" \| "N" \| "E"` | 是 |  |
| `id` | `string` | 否 |  |
| `note` | `string` | 否 |  |

### `ContentScriptSourceRefOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `kind` | `string` | 是 |  |
| `id` | `string` | 否 |  |
| `note` | `string` | 否 |  |

### `ContentScriptVersionCreateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `segments` | `ContentScriptSegmentIn[]` | 否 |  |
| `references` | `ContentScriptBenchmarkIn[]` | 否 |  |
| `sourceRefs` | `ContentScriptSourceRefIn[]` | 否 |  |

### `ContentScriptVersionMetaOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `versionNo` | `number` | 是 |  |
| `createdBy` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |

### `ContentScriptVersionOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `scriptId` | `string` | 是 |  |
| `versionNo` | `number` | 是 |  |
| `segments` | `ContentScriptSegmentOut[]` | 否 |  |
| `references` | `ContentScriptBenchmarkOut[]` | 否 |  |
| `sourceRefs` | `ContentScriptSourceRefOut[]` | 否 |  |
| `createdBy` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |

### `CreateExportIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `dataSource` | `ExportSource` | 是 | 数据源，见 enums.ExportSource |
| `params` | `ExportParams` | 否 | 筛选条件；不填表示该源的全量 |

### `CreateReportIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `templateId` | `string \| null` | 否 |  |

### `CreateTaskIn`

创建任务入参。

`model` / `durationSec` 不设默认值：合法取值来自模型目录（`GET /models`），
由 service 按供应商声明的 `paramSchema` 校验，写死默认值会在换模型时变成错值。
两者都可以不传：不传模型取该能力的默认模型，不传时长取模型 schema 的默认档位。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `prompt` | `string` | 是 | 画面描述 |
| `title` | `string \| null` | 否 | 不传则截取 prompt |
| `idempotencyKey` | `string \| null` | 否 | 客户端为**一次提交意图**生成的幂等键（8~64 位字母/数字/下划线/连字符）。同键同内容重试返回原任务、不重复提交供应商；同键不同内容 409。不同键可以并发提交，不受“等上一条完成”限制 |
| `model` | `string \| null` | 否 | 模型 id 或名称，缺省取默认模型 |
| `durationSec` | `number \| null` | 否 | 视频时长（秒），缺省取模型的默认档位 |
| `aspectRatio` | `AspectRatio` | 否 | 画幅比例，缺省 9:16 竖屏 |
| `referenceLibraryIds` | `string[]` | 否 | 参考素材的资产库 v2 资产 id，最多 20 个，**顺序即提交顺序**。受理时校验：必须存在、当前账号能读、不在回收站 / 草稿里，且是 `image` / `video` / `audio` 之一（能否收图、收几张由模型的 `maxReferences` 决定）。传 id 而不是 URL：取件链接是私签的，供应商取不到 |
| `frameReferenceIds` | `string[]` | 否 | 模板帧替换选中的候选帧 id（`template_frame_candidates.id`），按帧槽顺序最多 3 个。受理时校验：候选属于当前账号与请求的模板版本、生成成功、批次未过期未丢弃；候选字节会复制到任务自有快照，批次过期/清理不影响已受理任务。不传时行为与旧请求完全一致 |
| `textLibraryIds` | `string[]` | 否 | 要拼进提示词的文本资产 id，按顺序对应 `{{Text 1}}` / `{{Text 2}}`…；提交时按当时版本冻结正文，之后编辑资产不影响本次生成与重试。只接受当前账号可读、在库的 text 类型资产，最多 8 份 |
| `stylePreset` | `string \| null` | 否 | 风格预设标识，留空为不套风格。**只在模型声明了 `stylePreset` 参数时可用**，取值须在它的 options 内；未声明的模型传非空值直接 400 |
| `billingMode` | `string \| null` | 否 | 计费模式：`free` 免费队列 / `credits` 积分加速。**只在模型声明了 `billingMode` 参数时可用**（当前只有 LibTV 两条队列），取值须在它的 options 内；未声明的模型传非空值直接 400 |
| `params` | `Record<string, unknown>` | 否 | 模型声明的**其余**参数，键与 `GET /models` 返回的 `paramSchema` 一致（如 `quality` / `seed`）。未声明的键会被 400 拒绝 —— 打错字被静默忽略的话，用户改的那个值从来没生效过，页面看起来却一切正常。顶层那几个键（`durationSec` / `aspectRatio` / `stylePreset` / `billingMode`）走各自的字段，不进这里 |
| `templateKey` | `string \| null` | 否 | 模板库提交时带上的模板身份（`TemplateSpec.spec_key`），用于使用次数统计。直接建任务不传。只做计数，不改变生成内容。 |
| `templateVersion` | `number \| null` | 否 | 本次使用的模板发布版本号（仅统计） |
| `templateName` | `string \| null` | 否 | 提交时的模板名快照（仅展示） |

### `CreativeCompareGroupOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `key` | `string` | 否 |  |
| `label` | `string` | 否 |  |
| `count` | `number` | 否 |  |
| `avgDuration` | `number` | 否 |  |
| `openings` | `CreativeCompareOpeningOut[]` | 否 |  |

### `CreativeCompareOpeningOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `label` | `string` | 否 |  |
| `count` | `number` | 否 |  |

### `CreativeCompareOut`

当前筛选结果的分组对比统计（不受分页影响；口径同前端 compareGroups）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `product` | `CreativeCompareGroupOut[]` | 否 |  |
| `ownership` | `CreativeCompareGroupOut[]` | 否 |  |
| `competitor` | `CreativeCompareGroupOut[]` | 否 |  |

### `CreativeFacetsOut`

创意库服务端分面计数（口径同前端原 computeFacets：每个分面排除自身筛选）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `total` | `number` | 否 |  |
| `product` | `Record<string, number>` | 否 |  |
| `competitor` | `Record<string, number>` | 否 |  |
| `form` | `Record<string, number>` | 否 |  |
| `technique` | `Record<string, number>` | 否 |  |
| `custom` | `Record<string, number>` | 否 |  |

### `CreativeItemOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `title` | `string` | 是 |  |
| `origin` | `string` | 否 |  |
| `sourceLabel` | `string` | 否 |  |
| `sourceUrl` | `string` | 否 |  |
| `keyword` | `string` | 否 |  |
| `platform` | `string` | 否 |  |
| `authorName` | `string` | 否 |  |
| `sourceMeta` | `Record<string, string>` | 否 |  |
| `durationSec` | `number` | 否 |  |
| `shotCount` | `number` | 否 |  |
| `wordCount` | `number` | 否 |  |
| `rhythmAvgSec` | `number` | 否 |  |
| `rhythmLabel` | `string` | 否 |  |
| `coverSeed` | `string` | 否 |  |
| `productId` | `string \| null` | 否 |  |
| `ownershipKind` | `string` | 否 |  |
| `competitorId` | `string \| null` | 否 |  |
| `competitorName` | `string` | 否 |  |
| `status` | `string` | 否 |  |
| `importStatus` | `string` | 否 |  |
| `importError` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `ownerId` | `string` | 否 |  |
| `ownerName` | `string` | 否 |  |
| `videoUrl` | `string` | 否 |  |
| `playbackStatus` | `string` | 否 |  |
| `coverUrl` | `string` | 否 |  |
| `language` | `string` | 否 |  |
| `translated` | `boolean` | 否 |  |
| `latestReportId` | `string \| null` | 否 |  |
| `reportCount` | `number` | 否 |  |
| `latestReportStatus` | `"queued" \| "running" \| "succeeded" \| "failed" \| null` | 否 |  |
| `tags` | `CreativeTagSummaryOut` | 否 |  |
| `structureFormula` | `string` | 否 |  |
| `period` | `string` | 否 |  |
| `yytVideoId` | `string` | 否 |  |
| `matchStatus` | `string` | 否 |  |
| `revision` | `number` | 否 |  |
| `openingPattern` | `string` | 否 |  |
| `manualEdited` | `boolean` | 否 |  |
| `cost` | `number \| null` | 否 |  |
| `roi` | `number \| null` | 否 |  |

### `CreativeLibraryPageOut`

创意库分页列表：当前页条目 + 筛选总数 + 归属用户/标签分面计数 + 对比统计。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `CreativeItemOut[]` | 否 |  |
| `total` | `number` | 否 |  |
| `limit` | `number` | 否 |  |
| `offset` | `number` | 否 |  |
| `scopeTotal` | `number` | 否 |  |
| `facets` | `CreativeFacetsOut` | 否 |  |
| `ownerCounts` | `CreativeOwnerCountsOut` | 否 |  |
| `compare` | `CreativeCompareOut` | 否 |  |

### `CreativeOwnerCountOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 否 |  |
| `count` | `number` | 否 |  |

### `CreativeOwnerCountsOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `me` | `number` | 否 |  |
| `all` | `number` | 否 |  |
| `users` | `CreativeOwnerCountOut[]` | 否 |  |

### `CreativeTagSummaryOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `form` | `string[]` | 否 |  |
| `technique` | `string[]` | 否 |  |
| `custom` | `string[]` | 否 |  |

### `DebugTemplateOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `key` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `version` | `number` | 是 |  |
| `status` | `string` | 是 |  |

### `DeleteImagesIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `ids` | `string[]` | 是 | 要删除的生图记录 ID 列表 |

### `DeleteImagesOut`

与 `DELETE /tasks` 同一形状：删了几条、哪些被跳过。

跳过的原因是「不存在」或「属于他人且没有 `image:read:all`」——两者对外
不做区分（不向无权限者泄漏「这个 id 存在」），细节只进服务端日志。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `deleted` | `number` | 是 | 实际删除的条数 |
| `skipped` | `string[]` | 否 | 被跳过的记录 ID：不存在，或属于他人且没有 `image:read:all` |

### `DeleteTasksIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `ids` | `string[]` | 是 | 要删除的任务 ID 列表 |

### `DeleteTasksOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `deleted` | `number` | 是 | 实际删除的条数 |
| `skipped` | `string[]` | 否 | 被跳过的任务 ID：不存在，或属于他人且没有 `task:read:all` |

### `DeliverableCreateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `workOrderId` | `string` | 是 |  |
| `linkUrl` | `string` | 否 |  |
| `storageKey` | `string` | 否 |  |
| `fileName` | `string` | 否 |  |
| `actualMethod` | `"mixcut" \| "live" \| "aigc" \| "other"` | 是 |  |
| `durationSec` | `number \| null` | 否 |  |
| `note` | `string` | 否 |  |

### `DeliverableDetailOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `code` | `string` | 是 |  |
| `workOrderId` | `string` | 是 |  |
| `workOrderCode` | `string` | 否 |  |
| `scriptId` | `string` | 否 |  |
| `scriptTitle` | `string` | 否 |  |
| `versionId` | `string` | 否 |  |
| `versionNo` | `number` | 否 |  |
| `frameworkCode` | `string` | 否 |  |
| `linkUrl` | `string` | 否 |  |
| `storageKey` | `string` | 否 |  |
| `fileName` | `string` | 否 |  |
| `actualMethod` | `string` | 否 |  |
| `durationSec` | `number \| null` | 否 |  |
| `deliveredBy` | `string` | 否 |  |
| `deliveredByName` | `string` | 否 |  |
| `deliveredAt` | `string \| null` | 否 |  |
| `note` | `string` | 否 |  |
| `recheckStatus` | `string \| null` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |
| `lineage` | `DeliverableLineageOut` | 否 |  |

### `DeliverableLineageOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `workOrder` | `LineageWorkOrderOut \| null` | 否 |  |
| `reviewOrder` | `LineageReviewOut \| null` | 否 |  |
| `submission` | `LineageSubmissionOut \| null` | 否 |  |
| `script` | `LineageScriptOut \| null` | 否 |  |
| `version` | `LineageVersionOut \| null` | 否 |  |
| `references` | `ContentScriptBenchmarkOut[]` | 否 |  |

### `DeliverableListOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `DeliverableOut[]` | 否 |  |
| `total` | `number` | 否 |  |
| `page` | `number` | 否 |  |
| `pageSize` | `number` | 否 |  |

### `DeliverableOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `code` | `string` | 是 |  |
| `workOrderId` | `string` | 是 |  |
| `workOrderCode` | `string` | 否 |  |
| `scriptId` | `string` | 否 |  |
| `scriptTitle` | `string` | 否 |  |
| `versionId` | `string` | 否 |  |
| `versionNo` | `number` | 否 |  |
| `frameworkCode` | `string` | 否 |  |
| `linkUrl` | `string` | 否 |  |
| `storageKey` | `string` | 否 |  |
| `fileName` | `string` | 否 |  |
| `actualMethod` | `string` | 否 |  |
| `durationSec` | `number \| null` | 否 |  |
| `deliveredBy` | `string` | 否 |  |
| `deliveredByName` | `string` | 否 |  |
| `deliveredAt` | `string \| null` | 否 |  |
| `note` | `string` | 否 |  |
| `recheckStatus` | `string \| null` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |

### `DeliverableUpdateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `linkUrl` | `string \| null` | 否 |  |
| `storageKey` | `string \| null` | 否 |  |
| `fileName` | `string \| null` | 否 |  |
| `actualMethod` | `"mixcut" \| "live" \| "aigc" \| "other" \| null` | 否 |  |
| `durationSec` | `number \| null` | 否 |  |
| `note` | `string \| null` | 否 |  |

### `DeliverableUploadOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `storageKey` | `string` | 是 |  |
| `fileName` | `string` | 否 |  |
| `sizeBytes` | `number` | 否 |  |

### `DownloadIn`

发起打包。上限在服务层判：请求最多 200 个 id（封装要展开），
**展开后**的条目数与总字节数才是真正的闸门（100 项 / 2GB）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `ids` | `string[]` | 是 |  |

### `DownloadJobOut`

打包任务。

`skipped` 只在 `POST /downloads` 的响应里非空：它解释的是「你选的这批里
哪几个为什么没进来」，轮询状态时不再重复（前端在发起那一刻就该提示）。
落库只存 id 列表与结果，不存这份解释——省一张明细表，也避免它变成第二真相源。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `status` | `string` | 是 |  |
| `assetCount` | `number` | 否 |  |
| `sizeBytes` | `number` | 否 |  |
| `error` | `string` | 否 |  |
| `downloadUrl` | `string \| null` | 否 |  |
| `expiresAt` | `string \| null` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `skipped` | `DownloadSkip[]` | 否 |  |

### `DownloadSkip`

没能进包的条目与原因。**不整单失败**：一批 20 个里有 1 个是草稿，
剩下的 19 个仍然该能下。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 否 |  |
| `reason` | `string` | 是 |  |

### `DraftDecisionIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `reason` | `string` | 否 |  |
| `expectedVersion` | `number \| null` | 否 |  |

### `DriverListOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `DriverOut[]` | 否 |  |
| `total` | `number` | 否 |  |
| `errors` | `string[]` | 否 |  |

### `DriverOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 是 |  |
| `label` | `string` | 是 |  |
| `version` | `string` | 是 |  |
| `path` | `string` | 是 |  |
| `capabilities` | `string[]` | 否 |  |
| `modelCount` | `number` | 否 |  |
| `supportsPoll` | `boolean` | 否 |  |
| `loaded` | `boolean` | 否 |  |
| `error` | `string` | 否 |  |

### `EffectivePermissionsOut`

某用户的权限来源。前端只读展示，**判定永远走 effective**。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `team` | `string[]` | 否 | 团队基础权限（全体启用账号） |
| `groups` | `GroupLayerOut[]` | 否 | 各所属小组授予的权限 |
| `personal` | `string[]` | 否 | 单独授予的权限 |
| `roles` | `string[]` | 否 | 现有角色授予的权限 |
| `pages` | `string[]` | 否 | 授予的页面权限（page:*）；决定侧栏与路由能进哪一页 |
| `gatedOff` | `string[]` | 否 | 被页面门控关掉的接口权限：四层并集里有、但它所属的页面一页都没授予。`资源:*` 会先摊成具体码再判定，所以这里列的是被关掉的**具体码**。界面拿它解释「为什么我有 task:read 却仍然 403」 |
| `effective` | `string[]` | 否 | 四层并集过完页面门控的结果；`*` 表示超级管理员。require() 唯一判据 |
| `roleDetails` | `RoleLayerOut[]` | 否 | 按角色拆开的授予明细（`roles` 是合并后的） |
| `sources` | `PermissionSourceOut[]` | 否 | 每个权限码的来源层。界面据此在每一行上标「来自 角色·内容编辑」。键是**摊开通配之后**的码，所以 `task:*` 也逐条列出具体动作 |
| `denied` | `string[]` | 否 | 个人例外：对这个账号单独关闭的码。**包含当前不生效的那些** ——角色撤了但那条例外还在，它必须仍然可见、可撤销，否则就是一个谁也看不见的隐藏状态 |
| `deniedOff` | `string[]` | 否 | 因为本人例外而不生效的码（授予了、但被关掉）。与 `gatedOff` 互斥：一个码不生效只有「你自己关的」和「页面没开」两种原因，界面按它分流 |

### `ExportDetailOut`

详情多一个 `downloadable`：让前端不必重复实现「能不能下」的判断。

这条规则有两处（`succeeded` 且未被回收），前端各写一遍必然和回收任务
对不上——用户会看到「按钮是亮的，点进去 410」。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `dataSource` | `string` | 是 |  |
| `params` | `Record<string, unknown>` | 否 |  |
| `status` | `string` | 是 |  |
| `rowCount` | `number` | 否 |  |
| `byteSize` | `number` | 否 |  |
| `error` | `string \| null` | 否 |  |
| `attempts` | `number` | 否 |  |
| `requestedBy` | `string` | 是 |  |
| `createdAt` | `string \| null` | 否 |  |
| `startedAt` | `string \| null` | 否 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `expiresAt` | `string \| null` | 否 |  |
| `downloadable` | `boolean` | 否 |  |

### `ExportOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `dataSource` | `string` | 是 |  |
| `params` | `Record<string, unknown>` | 否 |  |
| `status` | `string` | 是 |  |
| `rowCount` | `number` | 否 |  |
| `byteSize` | `number` | 否 |  |
| `error` | `string \| null` | 否 |  |
| `attempts` | `number` | 否 |  |
| `requestedBy` | `string` | 是 |  |
| `createdAt` | `string \| null` | 否 |  |
| `startedAt` | `string \| null` | 否 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `expiresAt` | `string \| null` | 否 |  |

### `ExportParams`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `status` | `string \| null` | 否 | 仅 tasks：按任务状态过滤（queued / running / completed / failed） |
| `modelId` | `string \| null` | 否 | 仅 tasks：按模型目录 id 过滤 |
| `action` | `string \| null` | 否 | 仅 audit_events：按动作前缀过滤（如 task.） |
| `since` | `string \| null` | 否 | 起始时间（含），ISO 8601 |
| `until` | `string \| null` | 否 | 结束时间（不含），ISO 8601 |

### `ExportSource`（枚举）

取值：`tasks`、`audit_events`

### `ExportSourceOut`

可导出的数据源。前端据此渲染下拉，不要硬编码数据源名单。

这份列表来自运行时注册表（`core.ports.export_sources` + 内置源），
新模块注册一个源之后这里自动多一项——前端不需要跟着发版。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 是 |  |
| `label` | `string` | 是 |  |
| `columns` | `string[]` | 是 | CSV 列，同时也是列顺序 |
| `permission` | `string \| null` | 否 | 导出该源额外需要的权限码；null 表示只需 export:read |

### `FeishuDepartmentOut`

飞书通讯录部门（平铺；由前端按 parentId 组树）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `departmentId` | `string` | 是 | 部门 ID（open_department_id；根部门为 0） |
| `name` | `string` | 是 | 部门名称 |
| `parentId` | `string \| null` | 否 | 上级部门 ID；根部门为 null |

### `FeishuDepartmentsOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `FeishuDepartmentOut[]` | 否 | 部门平铺列表（根部门在前，逐层展开） |

### `FeishuUserOut`

飞书通讯录成员（选人候选项）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `openId` | `string` | 是 | 飞书用户 open_id |
| `name` | `string` | 否 | 姓名 |
| `email` | `string \| null` | 否 | 工作邮箱（取决于应用通讯录权限） |
| `mobile` | `string \| null` | 否 | 手机号（取决于应用通讯录权限） |
| `departmentIds` | `string[]` | 否 | 所属部门 ID 列表 |

### `FetchModelsIn`

拉取模型时的草稿覆盖：新供应商还没保存，只能把网关/密钥带过来。

留空 = 用已保存的配置（编辑老供应商时不必重填密钥）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `baseUrl` | `string` | 否 |  |
| `apiKey` | `string` | 否 |  |

### `FetchModelsOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `models` | `UpstreamModelOut[]` | 否 |  |

### `FrameBatchFrameOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `frameSlotKey` | `string` | 是 |  |
| `frameIndex` | `number` | 是 |  |
| `timeSec` | `number` | 是 |  |
| `targetSlotKeys` | `string[]` | 否 |  |
| `prompt` | `string` | 是 |  |
| `candidates` | `FrameCandidateOut[]` | 否 |  |

### `FrameBatchIn`

创建候选批次：`version` 缺省取当前发布版本；`slotValues` 给各目标参考图槽 1 张图。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `version` | `number \| null` | 否 |  |
| `slotValues` | `Record<string, string[]>` | 否 |  |

### `FrameBatchOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `specKey` | `string` | 是 |  |
| `specVersion` | `number` | 是 |  |
| `status` | `string` | 是 |  |
| `imageModel` | `string` | 是 |  |
| `candidateCount` | `number` | 是 |  |
| `ownerId` | `string` | 是 |  |
| `error` | `string` | 否 |  |
| `selections` | `Record<string, string>` | 否 |  |
| `frames` | `FrameBatchFrameOut[]` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `startedAt` | `string \| null` | 否 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `expiresAt` | `string \| null` | 否 |  |

### `FrameBatchRetryIn`

重试失败候选；`candidateIds` 为空 = 全部失败候选。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `candidateIds` | `string[]` | 否 |  |

### `FrameBatchSelectIn`

选择候选：`{frameSlotKey: candidateId}`（只允许 succeeded 候选）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `selections` | `Record<string, string>` | 否 |  |

### `FrameCandidateOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `frameSlotKey` | `string` | 是 |  |
| `frameIndex` | `number` | 是 |  |
| `candidateIndex` | `number` | 是 |  |
| `status` | `string` | 是 |  |
| `imageJobId` | `string \| null` | 否 |  |
| `mimeType` | `string` | 否 |  |
| `sizeBytes` | `number` | 否 |  |
| `width` | `number` | 否 |  |
| `height` | `number` | 否 |  |
| `error` | `string` | 否 |  |
| `attempts` | `number` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |

### `FromGenerationIn`

生成结果入库（也经 `library-ingest` 注入口供后端模块调用）。

字节来源三选一，**必须能物化**：`storageKey`（主对象存储）、
`archiveKey`（归档存储，模板库替换成片用）、`sourceUrl`（服务端下载）。
只存外部链接的详情页与下载都会裂（链接会过期）。优先级按上面顺序，
同时给多个时取靠前的那个。

`archiveKey` 只应由受信任的服务端调用方填写：它指向归档盘里的对象，
而归档盘是另一个驱动、没有资产行可反查归属，所以 **HTTP 端点不收它**
（只有 `library-ingest` 端口能用）。`storageKey` 则必须指向调用方自己
名下的素材行：这两个键都是「调用方给的对象存储地址」，不校验归属就等于
开放「读主存储里的任意对象」。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `sourceModule` | `string` | 是 |  |
| `sourceTaskId` | `string` | 是 |  |
| `sourceKey` | `string` | 是 |  |
| `kind` | `GenerationKind` | 是 |  |
| `name` | `string` | 否 |  |
| `storageKey` | `string` | 否 |  |
| `archiveKey` | `string` | 否 |  |
| `sourceUrl` | `string` | 否 |  |
| `mimeType` | `string` | 否 |  |
| `sizeBytes` | `number` | 否 |  |
| `tagIds` | `string[]` | 否 |  |
| `generation` | `GenerationSnapshotIn` | 否 |  |

### `GenerateImageIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `prompt` | `string` | 是 | 画面描述 |
| `idempotencyKey` | `string \| null` | 否 | 客户端为**一次提交意图**生成的幂等键（8~64 位字母/数字/下划线/连字符）。同键同内容重试返回原记录、不重复提交供应商；同键不同内容 409。不同键可以并发提交，不受“等上一条完成”限制 |
| `name` | `string` | 否 | 任务名（生图历史 / 任务中心卡片上显示的名字）。留空时仍从提示词派生。模板库提交时传模板名 —— 否则一长段提示词会把卡片挤满，同名模板的多条任务也看不出是同一个模板出的。上限 200 与视频任务标题（`CreateTaskIn.title`）一致：模板名允许 160 字，模板库把模板名原样当任务名传，上限比它小就会在提交阶段被 422 打回。 |
| `templateKey` | `string \| null` | 否 | 模板库提交时带上的模板身份（`TemplateSpec.spec_key`），用于使用次数统计。直接生图不传。只做计数，不改变生成内容。 |
| `templateVersion` | `number \| null` | 否 | 本次使用的模板发布版本号（仅统计） |
| `templateName` | `string \| null` | 否 | 提交时的模板名快照（仅展示） |
| `size` | `string` | 否 | 宽x高，如 `1024x1536`；留空取模型 `paramSchema.size.default` |
| `count` | `number` | 否 | 张数；`0` 表示取模型默认。当前产物链路只保存单张结果，超过 1 张会被拒绝（供应商按 n 计费而我们只能落一张） |
| `params` | `Record<string, unknown>` | 否 | 模型声明的其他参数，键与 `GET /models` 返回的 `paramSchema` 一致（如 `quality` / `seed`）。未声明的键会被 400 拒绝，避免打错字被静默忽略；与顶层 `size` / `count` 重复时以顶层为准 |
| `model` | `string` | 否 | 模型 id，留空取默认 |
| `referenceLibraryIds` | `string[]` | 否 | 参考图（图生图 / 多图合成）的素材库资产 id，**按顺序生效**：多图合成时提示词里的「第一张 / 第二张」指的就是这个顺序，重排会让提示词与图片错位。只接受 `image` 类型且当前账号能读的资产，张数上限由模型 `maxReferences` 决定（`0` = 该模型不支持参考图）。传 id 而不是 URL：我们的取件链接是私签的、供应商访问不到，服务端读字节后以 `data:image/...;base64,...` 交给供应商 |
| `textLibraryIds` | `string[]` | 否 | 要拼进提示词的文本资产 id，**按顺序生效**：`{{Text 1}}` 指第 1 份、`{{Text 2}}` 指第 2 份。提交时把正文按当时版本冻结进任务，之后编辑资产不会改变这次生成与它的重试。只接受当前账号可读、在库的 `text` 类型资产；一次最多 8 份 |

### `GenerationKind`（枚举）

取值：`video`、`image`

### `GenerationSnapshotIn`

生成参数快照。字段与 `library_asset_generation` 一一对应，全部可选。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `model` | `string` | 否 |  |
| `modelId` | `string` | 否 |  |
| `prompt` | `string` | 否 |  |
| `size` | `string` | 否 |  |
| `count` | `number` | 否 |  |
| `durationSec` | `number` | 否 |  |
| `aspectRatio` | `string` | 否 |  |
| `stylePreset` | `string` | 否 |  |
| `seed` | `string` | 否 |  |
| `referenceLibraryIds` | `string[]` | 否 |  |
| `packId` | `string` | 否 |  |
| `packVersion` | `number` | 否 |  |
| `promptSpec` | `Record<string, unknown>` | 否 |  |
| `configuration` | `Record<string, unknown>` | 否 |  |
| `externalId` | `string` | 否 |  |
| `credits` | `number` | 否 |  |
| `generatedAt` | `string \| null` | 否 |  |

### `GroupCreateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 是 | 小组名称，唯一 |
| `description` | `string` | 否 | 小组说明 |

### `GroupLayerOut`

分层权限明细里的一段：这条权限来自哪个小组。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 小组 ID |
| `name` | `string` | 是 | 小组名称 |
| `permissions` | `string[]` | 否 | 该组授予的权限码 |
| `memberCount` | `number` | 否 | 组内成员数（不含本人）。界面拿它写清「关掉这条会影响多少人」——改共享单元前必须知道影响面，而这个数字猜不出来 |

### `GroupLeadersIn`

整体替换某组的负责人列表（只服务删除窄口）。空数组 = 清空。
审批资格由 `library:share:approve*` 三个权限点按申请目标判定，与这张表无关。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `userIds` | `string[]` | 否 |  |

### `GroupMembersIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `userIds` | `string[]` | 否 | 成员用户 id，整组替换；传空数组即清空 |

### `GroupOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 小组 ID |
| `name` | `string` | 是 | 小组名称，唯一 |
| `description` | `string` | 否 | 小组说明 |
| `createdAt` | `string` | 是 | 创建时间（UTC） |
| `permissions` | `string[]` | 否 | 小组整体权限；成员自动获得 |
| `memberIds` | `string[]` | 否 | 成员用户 id；编辑成员时整组替换 |
| `memberCount` | `number` | 否 | 成员数 |

### `GroupUpdateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string \| null` | 否 | 小组名称 |
| `description` | `string \| null` | 否 | 小组说明 |

### `HTTPValidationError`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `detail` | `ValidationError[]` | 否 |  |

### `HealthOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `status` | `string` | 否 |  |
| `app` | `string` | 是 |  |
| `env` | `string` | 是 |  |
| `version` | `string` | 否 |  |

### `ImageFeedItem`

一条生图记录的任务中心投影，字段够卡片与详情弹窗用即可。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 生图记录 ID |
| `title` | `string` | 是 | 展示标题（记录名） |
| `ownerId` | `string` | 是 | 归属用户 ID |
| `ownerName` | `string` | 否 | 归属用户显示名（按组织目录解析；查不到时为空串） |
| `status` | `string` | 是 | 原始状态：queued / running / succeeded / failed |
| `group` | `"all" \| "queued" \| "running" \| "completed" \| "failed" \| "attention" \| "cancelled"` | 是 | 统一筛选分组 |
| `createdAt` | `string` | 是 | 创建时间（UTC） |
| `progress` | `number` | 否 | 生成进度 0-100 |
| `model` | `string` | 否 | 模型可读名 |
| `modelId` | `string \| null` | 否 | 模型目录 id |
| `size` | `string` | 否 | 尺寸，如 1024x1024 |
| `count` | `number` | 否 | 一次生成的张数 |
| `prompt` | `string` | 否 | 画面描述 |
| `referenceLibraryIds` | `string[]` | 否 | 参考图资产 id，顺序即 `{{Mixed N}}` |
| `textLibraryIds` | `string[]` | 否 | 文本资产 id，顺序即 `{{Text N}}` |
| `materialTags` | `string[]` | 否 | 所用素材（参考图）上的标签名（短名）；由任务中心回填，没有时为空数组 |
| `coverUrl` | `string` | 否 | 封面图地址（已按当前存储驱动现签，可直接用于 <img>） |
| `outputUrl` | `string \| null` | 否 | 成图地址（成功后才有），同样已现签 |
| `errorMessage` | `string \| null` | 否 | 失败原因 |
| `externalId` | `string \| null` | 否 | 供应商任务号；有值时重试需先确认可能已扣费 |
| `detailUrl` | `string \| null` | 否 | 生图历史页深链接 |

### `ImageJobOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 生图记录 ID |
| `name` | `string` | 是 | 名称 |
| `prompt` | `string` | 是 | 画面描述 |
| `size` | `string` | 是 | 尺寸，如 `1024x1024` |
| `count` | `number` | 否 | 一次生成的张数 |
| `params` | `Record<string, unknown>` | 否 | 模型额外参数（不含 size / count），键按提交时的模型 `paramSchema` |
| `status` | `string` | 否 | 状态：`queued` / `running` / `succeeded` / `failed` |
| `progress` | `number` | 否 | 进度 0-100 |
| `model` | `string` | 否 | 模型可读名 |
| `modelId` | `string \| null` | 否 | 模型目录 id |
| `coverUrl` | `string` | 否 | 封面图地址（落库存对象 key，出参按当前存储驱动现签，可直接用于 <img>） |
| `outputUrl` | `string \| null` | 否 | 成图地址（成功后才有）：同样是按当前驱动现签的可访问地址，不要把它当「永久链接」持久化到别处 |
| `errorMessage` | `string \| null` | 否 | 失败原因 |
| `externalId` | `string \| null` | 否 | 供应商侧任务号；提交成功后有值，可用于对账 |
| `previousExternalId` | `string \| null` | 否 | 上一次提交的供应商任务号；带 confirmCharged 重试后保留的对账凭证 |
| `previousExternalIds` | `string[]` | 否 | 被替换掉的全部供应商任务号（旧的在前）。连续多次确认已扣费重试时，previousExternalId 只保留最近一个，全量凭证看这里 |
| `referenceLibraryIds` | `string[]` | 否 | 提交时带的参考图资产 id（顺序即提交顺序）；纯文生图为空 |
| `textLibraryIds` | `string[]` | 否 | 绑定的文本资产 id（顺序即提示词里 `{{Text N}}` 的编号顺序） |
| `textBindings` | `Record<string, unknown>[]` | 否 | 绑定的文案与版本快照（不含正文）：assetId / name / version / sha256 |
| `createdAt` | `string` | 是 | 创建时间（UTC） |

### `ImageRetryOut`

重试只回 id / status。

不回整份 `ImageJobOut`：持有 `image:retry:any` 的人可以帮别人重跑，
但没有 `image:read:all`，不该顺带读到别人的 prompt（与 task 的重试同一口径）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 生图记录 ID |
| `status` | `string` | 是 | 重试后的状态，固定为 `queued` |

### `InboxFeishuUrgentOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `requested` | `number` | 否 | 选择飞书加急的收件人数 |
| `delivered` | `number` | 否 | 飞书加急成功人数 |
| `skipped` | `number` | 否 | 未绑定飞书账号而跳过的人数 |
| `failed` | `number` | 否 | 发送或加急失败的人数 |
| `errors` | `string[]` | 否 | 失败原因摘要（最多 5 条） |

### `InboxMessageOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 消息 ID |
| `kind` | `"system" \| "direct"` | 否 | 消息类型：system / direct |
| `senderId` | `string \| null` | 否 | 发件人用户 ID；系统通知为 null |
| `senderName` | `string` | 否 | 发件人显示名 |
| `title` | `string` | 是 | 标题 |
| `body` | `string` | 否 | 正文 |
| `source` | `string` | 否 | 来源产品：workbench / creative 等 |
| `linkUrl` | `string \| null` | 否 | 点击消息要打开的站内链接（可选） |
| `createdAt` | `string` | 是 | 发送时间（UTC） |
| `readAt` | `string \| null` | 否 | 已读时间；未读为 null |

### `InboxNotificationIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `recipientIds` | `string[]` | 是 | 收件人用户 ID 列表（自动去重） |
| `title` | `string` | 是 | 标题 |
| `body` | `string` | 否 | 正文 |
| `linkUrl` | `string \| null` | 否 | 点击消息要打开的站内链接（可选） |
| `source` | `string` | 否 | 来源产品：workbench / creative 等 |
| `kind` | `"system" \| "direct"` | 否 | 消息类型，默认 system |
| `senderId` | `string \| null` | 否 | 发件人用户 ID（服务间调用可选） |
| `senderName` | `string` | 否 | 发件人显示名（服务间调用可选） |
| `channels` | `("inbox" \| "feishu_urgent")[]` | 否 | 通知渠道：inbox=站内信（默认；收件箱是权威记录，始终落库）；feishu_urgent=额外发飞书应用内加急（未绑定飞书的收件人跳过） |

### `InboxNotificationOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `messageId` | `string` | 是 | 创建的消息 ID |
| `delivered` | `number` | 否 | 实际投递的收件人数（去重后） |
| `feishuUrgent` | `InboxFeishuUrgentOut \| null` | 否 | 飞书加急投递结果；未选该渠道时为 null |

### `InboxReadAllOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `updated` | `number` | 否 | 本次标记为已读的条数 |

### `InboxRecentItemOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `kind` | `"message" \| "todo"` | 是 | 条目类型：message 未读消息 / todo 待处理待办 |
| `id` | `string` | 是 | 消息或待办的 ID |
| `title` | `string` | 是 | 标题 |
| `source` | `string` | 否 | 来源 |
| `createdAt` | `string` | 是 | 创建时间（UTC） |
| `linkUrl` | `string \| null` | 否 | 点击跳转的站内路径（可选） |

### `InboxRecipientOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 用户 ID |
| `username` | `string` | 是 | 登录账号 |
| `displayName` | `string` | 是 | 显示名 |
| `jobRoles` | `string[]` | 否 | 岗位 |
| `roleNames` | `string[]` | 否 | 所属角色名 |

### `InboxRecipientRefOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 用户 ID |
| `name` | `string` | 否 | 显示名或账号 |
| `username` | `string` | 否 | 登录账号（按名字解析时返回） |

### `InboxRecipientRoleOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 角色 ID |
| `code` | `string` | 是 | 角色标识 |
| `name` | `string` | 是 | 角色名 |

### `InboxSendIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `recipientIds` | `string[]` | 是 | 接收人用户 ID 列表（自动去重） |
| `title` | `string` | 是 | 标题 |
| `body` | `string` | 否 | 正文 |
| `feishuUrgent` | `boolean` | 否 | 是否同时发飞书应用内加急（未绑定飞书的收件人自动跳过） |

### `InboxServiceRecipientsIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `permissionCodes` | `string[]` | 否 | 按权限码取启用用户（任一命中） |
| `names` | `string[]` | 否 | 按姓名/账号精确匹配启用用户 |
| `excludeUserIds` | `string[]` | 否 | 排除的用户 ID |

### `InboxServiceRecipientsOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `InboxRecipientRefOut[]` | 否 |  |

### `InboxServiceTodoCloseIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `todoId` | `string \| null` | 否 | 按待办 ID 关闭（与 source+refKey 二选一） |
| `source` | `string` | 否 | 来源 |
| `refKey` | `string` | 否 | 业务幂等/关闭键 |
| `userId` | `string \| null` | 否 | 可选：只关闭该用户的待办 |
| `cancelled` | `boolean` | 否 | true=取消（流程撤销），false=完成 |

### `InboxServiceTodoCloseOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `closed` | `number` | 否 | 本次关闭的待办条数 |

### `InboxServiceTodoIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `userId` | `string` | 是 | 收件人用户 ID |
| `title` | `string` | 是 | 待办标题 |
| `body` | `string` | 否 | 说明 |
| `linkUrl` | `string \| null` | 否 | 点击跳转的站内路径 |
| `source` | `string` | 否 | 来源：teardown 等 |
| `refKey` | `string` | 是 | 业务幂等/关闭键：同 source + ref_key + user_id 为同一条待办 |

### `InboxServiceTodoOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 待办 ID |

### `InboxSummaryOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `count` | `number` | 否 | 未读总数 = 未读消息 + 待处理待办 |
| `unreadMessages` | `number` | 否 | 未读消息数 |
| `pendingTodos` | `number` | 否 | 待处理待办数 |
| `recent` | `InboxRecentItemOut[]` | 否 | 最近 3 条未读（未读消息 + 待处理待办，按时间倒序） |

### `InboxTodoOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 待办 ID |
| `title` | `string` | 是 | 待办标题 |
| `body` | `string` | 否 | 说明 |
| `linkUrl` | `string \| null` | 否 | 点击跳转的站内路径 |
| `source` | `string` | 否 | 来源：task_order 等 |
| `taskOrderId` | `string \| null` | 否 | 关联任务单 ID |
| `stepId` | `string \| null` | 否 | 关联任务单步骤 ID |
| `status` | `"pending" \| "done" \| "cancelled"` | 否 | pending / done / cancelled |
| `createdAt` | `string` | 是 | 创建时间（UTC） |
| `doneAt` | `string \| null` | 否 | 完成时间；未完成为 null |

### `InboxUnreadCountOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `count` | `number` | 否 | 未读总数 = 未读消息 + 待处理待办 |
| `messages` | `number` | 否 | 未读消息数 |
| `todos` | `number` | 否 | 待处理待办数 |

### `IngestOut`

生成入库结果。`created=False` = 命中幂等（sourceKey 重复或内容相同）。

不返回整条资产：调用方（生成侧）需要的是「拿到 id 去关联任务」，
而它可能并不持有 `library:read` 之外的权限去读详情。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `assetId` | `string` | 是 |  |
| `created` | `boolean` | 是 |  |

### `InvestmentMetricOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `key` | `string` | 是 |  |
| `label` | `string` | 是 |  |
| `unit` | `string` | 是 |  |
| `now` | `number \| null` | 否 |  |
| `lastWeek` | `number \| null` | 否 |  |
| `rate` | `number \| null` | 否 |  |

### `InvestmentOverviewOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `platform` | `string` | 是 |  |
| `platformLabel` | `string` | 是 |  |
| `advertiserId` | `string \| null` | 否 |  |
| `advertiserName` | `string \| null` | 否 |  |
| `startDate` | `string` | 是 |  |
| `endDate` | `string` | 是 |  |
| `metrics` | `InvestmentMetricOut[]` | 否 |  |
| `trend` | `TrendPointOut[]` | 否 |  |
| `latestTime` | `string \| null` | 否 |  |
| `hasData` | `boolean` | 否 |  |

### `LibTvAccountItemOut`

单个 LibTV 账号的快照（多账号展示时每号一份）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `account` | `string` | 否 | 查询用的 CDP 地址（如 http://127.0.0.1:9411） |
| `asset` | `LibTvAssetOut \| null` | 否 |  |
| `freePower` | `number` | 否 |  |
| `freePowerExpireAt` | `string \| null` | 否 |  |
| `zeroPowerBenefits` | `LibTvBenefitOut[]` | 否 |  |

### `LibTvAccountOut`

账号额度响应：顶层是默认账号（兼容旧调用），`accounts` 是每个已配置账号。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `account` | `string` | 否 | 查询用的 CDP 地址（如 http://127.0.0.1:9411） |
| `asset` | `LibTvAssetOut \| null` | 否 |  |
| `freePower` | `number` | 否 |  |
| `freePowerExpireAt` | `string \| null` | 否 |  |
| `zeroPowerBenefits` | `LibTvBenefitOut[]` | 否 |  |
| `accounts` | `LibTvAccountItemOut[]` | 否 | 配置过的每个账号各一份快照（免费池 + 积分池去重）；单账号时只有自己 |

### `LibTvAssetOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `usablePower` | `number` | 否 | 可用积分（含赠送与套餐） |
| `freeUsablePower` | `number` | 否 | 其中赠送积分部分 |
| `usedPower` | `number` | 否 | 历史累计已用 |
| `totalPower` | `number` | 否 | 累计获得 |
| `taskCanSubmit` | `number` | 否 | 账号当下还能提交几个任务 |
| `concurrent` | `number` | 否 | -1 表示不限制并发 |
| `memberLevel` | `string` | 否 |  |
| `expireDate` | `string` | 否 |  |

### `LibTvBenefitOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `modelVersionId` | `number \| null` | 否 |  |
| `targetName` | `string` | 否 |  |
| `activityName` | `string` | 否 |  |
| `endTime` | `string` | 否 | 权益到期时间；到期后同一批任务会开始扣积分 |
| `tags` | `string[]` | 否 |  |

### `LibTvConsumptionItemOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `amount` | `number` | 否 |  |
| `seconds` | `number` | 否 | 扣费时间（Unix 秒） |
| `sourceName` | `string` | 否 |  |
| `taskId` | `string` | 否 | 上游 task_id（originalBizNo）：对账用 |
| `projectName` | `string` | 否 |  |
| `modelName` | `string` | 否 |  |
| `summary` | `string` | 否 |  |

### `LibTvConsumptionOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `total` | `number` | 否 |  |
| `page` | `number` | 否 |  |
| `pageSize` | `number` | 否 |  |
| `totalCount` | `number` | 否 |  |
| `totalAmount` | `number` | 否 |  |
| `items` | `LibTvConsumptionItemOut[]` | 否 |  |

### `LibTvProgressIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `taskIds` | `string[]` | 否 | 上游 task_id 列表（最多 100 个；不属于当前账号的会被忽略） |
| `account` | `string` | 否 | 留空按配置挑：积分看 9412，免费队列看第一个在线的；只接受配置里登记过的 CDP 账号 |

### `LibTvProgressOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `LibTvQueueItemOut[]` | 否 |  |

### `LibTvQueueItemOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `taskId` | `string` | 是 |  |
| `status` | `number` | 否 | 0 排队/生成中 · 1 生成中 · 2 成功 · 3 失败 |
| `percent` | `number` | 否 |  |
| `queueReason` | `string` | 否 | UNLIMITED_SERIAL = 0 积分队列排队；RATE_LIMIT = 被上游限流推迟 |
| `queuePosition` | `number` | 否 | 这台机器在该队列里的位次 |
| `queueTotal` | `number` | 否 |  |
| `queueLimit` | `number` | 否 | 画布 0 积分队列的名额，默认 10 |
| `power` | `number` | 否 |  |
| `benefitTag` | `string` | 否 |  |
| `remainSeconds` | `number` | 否 |  |
| `failedReason` | `string` | 否 | 上游失败原因（status=3 时返回） |
| `describe` | `string` | 否 | 给人看的一句话，省得前端自己拼 |

### `LibraryArchiveOut`

归档信息。只给所有者与管理员：存储键与幂等键对外没有意义，只会泄露内部结构。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `storageKey` | `string` | 否 |  |
| `sha256` | `string` | 否 |  |
| `sourceKey` | `string` | 否 |  |
| `sizeBytes` | `number` | 否 |  |
| `referenceCount` | `number` | 否 |  |

### `LibraryAssetDetailOut`

详情 = 列表项 + 标签 + 生成参数（有才返回）。

生成参数用 `None` 而不是空对象：前端要区分「不是生成来的」与
「是生成来的但历史数据没记全」，两者显示逻辑不同。

M3 补齐详情页六个区的数据源（设计 §7.2）：

- 媒体区 → `packItems`（仅封装）与 `coverUrl`；
- 基础信息 → `state` / `trashedFromState` / `reviewedBy` / `rejectReason`；
- 媒体规格 → 继承的 `sizeBytes` / `durationSec` / `width`… 由前端自己排；
- 生成参数 → `generation`；
- 使用与引用 → `references` + `shareHistory`；
- 归档信息 → `archive`（仅所有者 / 管理员可见）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `kind` | `LibraryAssetKind` | 是 |  |
| `purpose` | `string` | 否 |  |
| `origin` | `string` | 是 | upload / generated / template_source / imported / mixcut |
| `mimeType` | `string \| null` | 否 |  |
| `sizeBytes` | `number` | 否 |  |
| `durationSec` | `number \| null` | 否 |  |
| `hasAudio` | `boolean` | 否 |  |
| `ownerId` | `string` | 是 |  |
| `ownerName` | `string \| null` | 否 |  |
| `visibility` | `LibraryVisibility` | 是 |  |
| `state` | `LibraryAssetState` | 是 |  |
| `stateVersion` | `number` | 否 |  |
| `coverUrl` | `string \| null` | 否 |  |
| `url` | `string` | 否 |  |
| `previewUrl` | `string \| null` | 否 |  |
| `streamUrl` | `string \| null` | 否 |  |
| `width` | `number \| null` | 否 |  |
| `height` | `number \| null` | 否 |  |
| `groupIds` | `string[]` | 否 |  |
| `tags` | `LibraryTagOut[]` | 否 |  |
| `trashReason` | `string \| null` | 否 |  |
| `trashExpiresAt` | `string \| null` | 否 |  |
| `textExcerpt` | `string \| null` | 否 |  |
| `textVersion` | `number` | 否 |  |
| `textUrl` | `string \| null` | 否 |  |
| `memberCount` | `number` | 否 |  |
| `packId` | `string \| null` | 否 |  |
| `packName` | `string \| null` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string \| null` | 否 |  |
| `groups` | `LibraryGroupRef[]` | 否 |  |
| `packItems` | `PackMemberOut[]` | 否 |  |
| `generation` | `LibraryGenerationOut \| null` | 否 |  |
| `references` | `string[] \| null` | 否 |  |
| `shareHistory` | `ShareHistoryItem[]` | 否 |  |
| `archive` | `LibraryArchiveOut \| null` | 否 |  |
| `reviewedBy` | `string \| null` | 否 |  |
| `reviewedAt` | `string \| null` | 否 |  |
| `rejectReason` | `string \| null` | 否 |  |
| `trashedFromState` | `string \| null` | 否 |  |

### `LibraryAssetKind`（枚举）

取值：`video`、`audio`、`image`、`text`、`pack`

### `LibraryAssetOrigin`（枚举）

取值：`upload`、`generated`、`template_source`、`imported`、`mixcut`

### `LibraryAssetOut`

列表项。字段对齐 `library_assets` 表，M1 建表后不再**改**形状。

后面补的五个字段是「只增不改」：取件地址与媒体规格本来就在表里/由 id 决定，
以前让前端自己拼 URL、自己猜哪套库。模板库切换时前端只要改接口调用，
不必在业务组件里补一段「按 id 拼 /file」的适配代码。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `kind` | `LibraryAssetKind` | 是 |  |
| `purpose` | `string` | 否 |  |
| `origin` | `string` | 是 | upload / generated / template_source / imported / mixcut |
| `mimeType` | `string \| null` | 否 |  |
| `sizeBytes` | `number` | 否 |  |
| `durationSec` | `number \| null` | 否 |  |
| `hasAudio` | `boolean` | 否 |  |
| `ownerId` | `string` | 是 |  |
| `ownerName` | `string \| null` | 否 |  |
| `visibility` | `LibraryVisibility` | 是 |  |
| `state` | `LibraryAssetState` | 是 |  |
| `stateVersion` | `number` | 否 |  |
| `coverUrl` | `string \| null` | 否 |  |
| `url` | `string` | 否 |  |
| `previewUrl` | `string \| null` | 否 |  |
| `streamUrl` | `string \| null` | 否 |  |
| `width` | `number \| null` | 否 |  |
| `height` | `number \| null` | 否 |  |
| `groupIds` | `string[]` | 否 |  |
| `tags` | `LibraryTagOut[]` | 否 |  |
| `trashReason` | `string \| null` | 否 |  |
| `trashExpiresAt` | `string \| null` | 否 |  |
| `textExcerpt` | `string \| null` | 否 |  |
| `textVersion` | `number` | 否 |  |
| `textUrl` | `string \| null` | 否 |  |
| `memberCount` | `number` | 否 |  |
| `packId` | `string \| null` | 否 |  |
| `packName` | `string \| null` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string \| null` | 否 |  |

### `LibraryAssetPage`

列表响应 = 标准分页 + 分面统计。

继承 `Page` 而不是复制 `items/total/page/pageSize`：前端的通用分页组件
认的是那四个字段，复制一遍迟早出现「这个页面 pageSize 拼错成 page_size」。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `LibraryAssetOut[]` | 否 |  |
| `total` | `number` | 否 |  |
| `page` | `number` | 否 |  |
| `pageSize` | `number` | 否 |  |
| `facets` | `LibraryFacets` | 否 |  |

### `LibraryAssetState`（枚举）

取值：`draft`、`active`、`trash`

### `LibraryFacets`

分面统计：五个一级入口的条数，前端直接渲染成侧栏角标。

与 `items` 同一次查询算出，不额外发起请求——否则切换 tab 时角标会跳。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `all` | `number` | 否 |  |
| `personal` | `number` | 否 |  |
| `group` | `number` | 否 |  |
| `team` | `number` | 否 |  |
| `drafts` | `number` | 否 |  |
| `trash` | `number` | 否 |  |

### `LibraryGenerationOut`

生成溯源快照。入库那一刻冻结，不联表查；缺失字段前端显示「未记录」。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `sourceModule` | `string` | 是 |  |
| `sourceTaskId` | `string` | 是 |  |
| `model` | `string` | 否 |  |
| `modelId` | `string` | 否 |  |
| `prompt` | `string` | 否 |  |
| `size` | `string` | 否 |  |
| `count` | `number` | 否 |  |
| `durationSec` | `number` | 否 |  |
| `aspectRatio` | `string` | 否 |  |
| `stylePreset` | `string` | 否 |  |
| `seed` | `string` | 否 |  |
| `referenceLibraryIds` | `string[]` | 否 |  |
| `packId` | `string` | 否 |  |
| `packVersion` | `number` | 否 |  |
| `promptSpec` | `Record<string, unknown>` | 否 |  |
| `configuration` | `Record<string, unknown>` | 否 |  |
| `externalId` | `string` | 否 |  |
| `credits` | `number` | 否 |  |
| `generatedAt` | `string \| null` | 否 |  |

### `LibraryGroupOut`

我的小组。`isLeader` 现在只用于删除窄口（§3.4.1）的入口展示；
「待我审核」按审批权限点与「是不是该组成员」收窄，与组长身份无关。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 否 |  |
| `isLeader` | `boolean` | 否 |  |

### `LibraryGroupRef`

资产共享到的小组。名称走组织目录注入口，不在本模块 join 身份的表。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 否 |  |

### `LibrarySelectionPage`

选择器返回：只含 `state=active` 的条目，不带分面（选择器不显示角标）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `LibraryAssetOut[]` | 否 |  |
| `total` | `number` | 否 |  |
| `page` | `number` | 否 |  |
| `pageSize` | `number` | 否 |  |

### `LibraryTab`（枚举）

取值：`all`、`personal`、`group`、`team`

### `LibraryTagOut`

词表里的一条标签。**最多三级**，不返回嵌套树。

为什么仍是平铺数组：标签栏、卡片、打标选择器、上传弹窗、批量栏、素材库
悬浮栏六个消费点全都按平铺渲染；改成嵌套树要全量重写，而且「计数与排序」
会跟着乱。`parentId` + `depth` 足够让前端自己分三行、显示 `产品 / 3030 / T35`。

库里用空串表示一级（见 models.py），出参统一转成 `null`：前端按真假值判断
层级就行，不必知道哨兵串的存在。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `parentId` | `string \| null` | 否 |  |
| `parentName` | `string \| null` | 否 |  |
| `depth` | `number` | 否 |  |

### `LibraryTagStatOut`

标签栏的列表项：比卡片上的标签多「素材数」「直属子标签数」与「添加时间」。

`asset_count` 是**当前入口**（`state` + `library`）下挂了这个标签的素材数，
不是全库总量——标签栏上点一下就按这个入口筛，数字必须与结果对得上。
一个标签的数字是「自身 + 全部下级」按资产去重后的合计，与「点一级展开到
全部下级」的筛选口径一致；否则会出现「标签旁写 8、点进去只有 3 条」。

`child_count` 给前端判断「这是一级分组还是可打标的叶子」。
`created_at` 给前端按「添加时间先后」排序用。

单独出一个类型而不是往 `LibraryTagOut` 上加这几个字段：卡片里 24 条资产
每条都带一遍计数与时间戳，既没用也容易被人误当成卡片上的真实数据。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `parentId` | `string \| null` | 否 |  |
| `parentName` | `string \| null` | 否 |  |
| `depth` | `number` | 否 |  |
| `assetCount` | `number` | 否 |  |
| `childCount` | `number` | 否 |  |
| `createdAt` | `string` | 是 |  |

### `LibraryVisibility`（枚举）

取值：`personal`、`group`、`team`

### `LineageReviewOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `code` | `string` | 是 |  |
| `roundNo` | `number` | 否 |  |
| `status` | `string` | 否 |  |
| `assigneeId` | `string` | 否 |  |
| `assigneeName` | `string` | 否 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `summaryNote` | `string` | 否 |  |
| `comments` | `ReviewCommentOut[]` | 否 |  |

### `LineageScriptOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `title` | `string` | 否 |  |
| `category` | `string` | 否 |  |
| `ownerId` | `string` | 否 |  |
| `ownerName` | `string` | 否 |  |

### `LineageSubmissionOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `code` | `string` | 是 |  |
| `status` | `string` | 否 |  |
| `platform` | `string` | 否 |  |
| `account` | `string` | 否 |  |
| `submittedAt` | `string \| null` | 否 |  |
| `resultAt` | `string \| null` | 否 |  |
| `rejectText` | `string` | 否 |  |

### `LineageVersionOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `versionNo` | `number` | 否 |  |
| `frameworkCode` | `string` | 否 |  |
| `segments` | `ContentScriptSegmentOut[]` | 否 |  |

### `LineageWorkOrderOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `code` | `string` | 是 |  |
| `status` | `string` | 否 |  |
| `ownerId` | `string` | 否 |  |
| `ownerName` | `string` | 否 |  |
| `dueAt` | `string` | 否 |  |
| `note` | `string` | 否 |  |
| `segments` | `LineageWorkOrderSegmentOut[]` | 否 |  |

### `LineageWorkOrderSegmentOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `segmentKey` | `string` | 否 |  |
| `seq` | `number` | 否 |  |
| `title` | `string` | 否 |  |
| `method` | `string` | 否 |  |
| `assigneeId` | `string` | 否 |  |
| `status` | `string` | 否 |  |
| `libraryAssetId` | `string` | 否 |  |
| `note` | `string` | 否 |  |

### `LlmModelOut`

一个模型：平台 id、上游名、能力标记。

能力默认 `text`：网关 `/models` 不带能力字段，只能人工标注；旧页面不带
这个字段提交/读取时，行为与以前一致（纯文本模型）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `upstream` | `string` | 是 |  |
| `capabilities` | `string[]` | 否 | 模型能力：text / image / video；省略为 text |
| `inputPricePerMtok` | `number \| null` | 否 | 每百万输入 token 单价；不填表示未配置 |
| `outputPricePerMtok` | `number \| null` | 否 | 每百万输出 token 单价；不填表示未配置 |
| `thinking` | `boolean` | 否 | 是否启用模型思考；关闭时请求带 enable_thinking=false |

### `LlmProviderOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 是 |  |
| `baseUrl` | `string` | 是 |  |
| `apiKeyConfigured` | `boolean` | 否 |  |
| `apiKeyMasked` | `string` | 否 |  |
| `apiKeyFingerprint` | `string` | 否 |  |
| `models` | `LlmModelOut[]` | 否 |  |
| `source` | `string` | 否 | environment = 进程环境变量；database = 配置库；default = 默认值 |
| `configError` | `string` | 否 |  |

### `LlmProvidersOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `providers` | `LlmProviderOut[]` | 否 |  |
| `modelChain` | `string[]` | 否 |  |
| `modelChainError` | `string` | 否 |  |

### `LoginEventListOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `LoginEventOut[]` | 否 | 按时间倒序 |

### `LoginEventOut`

一次登录尝试。审计用，只读。

字段名 `at` 与库里的 `created_at` 不同：契约里这一列叫 `at`（前端需求文档的写法），
转换放在 service 里显式做一次，比给 `created_at` 起两个别名好读。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `at` | `string` | 是 | 发生时间（UTC） |
| `success` | `boolean` | 是 | 是否成功 |
| `ip` | `string` | 否 | 来源 IP |
| `userAgent` | `string` | 否 | 客户端 UA |
| `reason` | `string \| null` | 否 | 失败原因：`bad_password` / `disabled` / `rate_limited`；成功为 null |

### `LoginIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `username` | `string` | 是 | 用户名 |
| `password` | `string` | 是 | 密码 |

### `MaterialRowOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `videoId` | `string` | 是 |  |
| `fileName` | `string` | 是 |  |
| `coverPath` | `string` | 否 |  |
| `videoPath` | `string` | 否 |  |
| `linkUrl` | `string \| null` | 否 |  |
| `category` | `string` | 否 |  |
| `tags` | `string[]` | 否 |  |
| `teamName` | `string` | 否 |  |
| `groupName` | `string` | 否 |  |
| `authorName` | `string` | 否 |  |
| `materialIds` | `string[]` | 否 |  |
| `statCost` | `number` | 否 |  |
| `payOrderAmount` | `number` | 否 |  |
| `payOrderCount` | `number` | 否 |  |
| `roi` | `number \| null` | 否 |  |
| `showCount` | `number` | 否 |  |
| `clickCount` | `number` | 否 |  |
| `clickRate` | `number \| null` | 否 |  |
| `convertCount` | `number` | 否 |  |
| `convertRate` | `number \| null` | 否 |  |
| `convertCost` | `number \| null` | 否 |  |
| `payOrderCost` | `number \| null` | 否 |  |
| `totalPlay` | `number` | 否 |  |
| `playOverRate` | `number \| null` | 否 |  |
| `likeCount` | `number` | 否 |  |
| `commentCount` | `number` | 否 |  |
| `launchStatus` | `number \| null` | 否 |  |
| `launchStatusText` | `string` | 否 |  |
| `auditReason` | `string` | 否 |  |
| `createTime` | `string` | 否 |  |

### `MaterialsOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `startDate` | `string` | 是 |  |
| `endDate` | `string` | 是 |  |
| `authorType` | `number` | 是 |  |
| `authorId` | `string` | 是 |  |
| `sort` | `string` | 是 |  |
| `page` | `number` | 否 |  |
| `pageSize` | `number` | 否 |  |
| `total` | `number` | 否 |  |
| `totalPages` | `number` | 否 |  |
| `rows` | `MaterialRowOut[]` | 否 |  |
| `hasData` | `boolean` | 否 |  |

### `MeOut`

`GET /identity/me`：前端靠 `permissions` 渲染菜单与按钮。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 用户 ID |
| `username` | `string` | 是 | 登录名，入库前已转小写 |
| `displayName` | `string` | 否 | 昵称（顶栏展示用） |
| `email` | `string \| null` | 否 | 邮箱，未填为 null |
| `avatarUrl` | `string \| null` | 否 | 头像 URL，未设置为 null |
| `phone` | `string \| null` | 否 | 手机号，仅展示，未填为 null |
| `position` | `string \| null` | 否 | 职务，仅展示，未填为 null |
| `feishuOpenId` | `string \| null` | 否 | 绑定的飞书账号 open_id（通讯录选择）；未绑定为 null |
| `feishuName` | `string` | 否 | 绑定的飞书账号显示名 |
| `jobRoles` | `("supervisor" \| "director" \| "shooter" \| "editor" \| "aigc")[]` | 否 | 岗位（多选）：supervisor 主管 / director 编导 / shooter 拍摄 / editor 剪辑 / aigc |
| `isActive` | `boolean` | 否 | 是否启用；停用后无法登录且令牌立即失效 |
| `lastLoginAt` | `string \| null` | 否 | 最后登录时间，从未登录为 null |
| `createdAt` | `string` | 是 | 创建时间（UTC） |
| `roles` | `RoleBriefOut[]` | 否 | 拥有的角色 |
| `permissions` | `string[]` | 否 | 展开后的权限码；含 `*` 表示超级管理员 |
| `workbenchUsername` | `string` | 否 | 个人配置的 AI 工作台账号 |
| `workbenchPasswordSet` | `boolean` | 否 | 是否已保存 AI 工作台密码 |

### `MixcutAssetCopyIn`

把选中的引用复制到目标位置：类别与标签从源引用克隆，不复制字节。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `assetIds` | `string[]` | 是 |  |
| `productId` | `string` | 否 |  |
| `folderId` | `string` | 否 |  |

### `MixcutAssetMoveIn`

把选中的引用移动到目标位置（剪贴板的剪切/粘贴；跨产品也允许）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `assetIds` | `string[]` | 是 |  |
| `productId` | `string` | 否 |  |
| `folderId` | `string` | 否 |  |

### `MixcutAssetOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `libraryAssetId` | `string` | 是 |  |
| `productId` | `string` | 否 |  |
| `folderId` | `string` | 否 |  |
| `name` | `string` | 是 |  |
| `kind` | `string` | 是 |  |
| `durationSec` | `number \| null` | 否 |  |
| `width` | `number \| null` | 否 |  |
| `height` | `number \| null` | 否 |  |
| `hasAudio` | `boolean` | 否 |  |
| `coverUrl` | `string \| null` | 否 |  |
| `streamUrl` | `string \| null` | 否 |  |
| `categoryId` | `string \| null` | 是 |  |
| `tagIds` | `string[]` | 否 |  |
| `valid` | `boolean` | 是 |  |
| `createdAt` | `string` | 是 |  |

### `MixcutAssetPatchIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `categoryId` | `string \| null` | 否 |  |
| `tagIds` | `string[] \| null` | 否 |  |

### `MixcutAssetRemovedOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `removed` | `boolean` | 是 |  |

### `MixcutAssetSummaryOut`

产品墙特殊卡的全站计数。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `allReferences` | `number` | 否 |  |
| `unassigned` | `number` | 否 |  |
| `unfiled` | `number` | 否 |  |
| `unclassified` | `number` | 否 |  |
| `invalid` | `number` | 否 |  |

### `MixcutAssetsAddedOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `added` | `number` | 是 |  |
| `skipped` | `number` | 是 |  |

### `MixcutAssetsCopiedOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `copied` | `number` | 是 |  |
| `skipped` | `number` | 是 |  |

### `MixcutAssetsIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `libraryAssetIds` | `string[]` | 是 |  |
| `categoryId` | `string \| null` | 否 |  |
| `tagIds` | `string[]` | 否 |  |
| `productId` | `string` | 否 |  |
| `folderId` | `string` | 否 |  |

### `MixcutAssetsMovedOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `moved` | `number` | 是 |  |
| `skipped` | `number` | 是 |  |

### `MixcutBulkIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `assetIds` | `string[]` | 是 |  |
| `action` | `"setCategory" \| "addTags" \| "removeTags" \| "remove" \| "setProduct" \| "moveFolder"` | 是 |  |
| `categoryId` | `string \| null` | 否 |  |
| `tagIds` | `string[]` | 否 |  |
| `productId` | `string \| null` | 否 |  |
| `folderId` | `string \| null` | 否 |  |

### `MixcutBulkOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `affected` | `number` | 是 |  |
| `skipped` | `number` | 是 |  |

### `MixcutCategoryOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `sortOrder` | `number` | 是 |  |
| `assetCount` | `number` | 是 |  |
| `frameworkCount` | `number` | 否 |  |

### `MixcutClassificationSettingsIn`

保存素材分类生产配置；测试页只有显式保存才提交这一份。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `model` | `string` | 是 | 平台模型 id；必须已在 LLM 配置里标记 video 能力 |
| `fallbackModel` | `string` | 否 | 备用模型 id（可选）；必须已在 LLM 配置里标记 video 能力 |
| `systemPrompt` | `string` | 是 | 生产分类的 system prompt；不能为空或只有空白 |
| `userPromptTemplate` | `string` | 否 | 生产分类的用户指令模板；留空用内置默认；可用占位符 {{taxonomy}}/{{asset_name}}/{{duration_sec}} |
| `temperature` | `number` | 否 | 采样温度 0–2 |
| `maxTokens` | `number` | 否 | 最大输出 token |
| `timeoutSec` | `number` | 否 | 单次请求超时（秒） |
| `budgetSec` | `number` | 否 | 整次任务总预算（秒），不能小于单次超时 |
| `extraParams` | `Record<string, unknown>` | 否 | 额外供应商参数（必须是 JSON 对象）；不能包含 model/messages/stream/temperature/max_tokens |

### `MixcutClassificationSettingsOut`

素材分类的生产配置：模型、提示词、参数与预算。

`customized=false` 表示库里没有保存过，返回的是代码默认值；`model` 为空串
说明还没有选择视频模型，生产任务发起前必须显式保存。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `model` | `string` | 否 | 平台模型 id；空串表示还没保存 |
| `fallbackModel` | `string` | 否 | 备用模型 id（可选）；空串表示未配置 |
| `systemPrompt` | `string` | 是 | 生产分类的 system prompt |
| `userPromptTemplate` | `string` | 是 | 生产分类的用户指令模板 |
| `temperature` | `number` | 是 | 采样温度 0–2 |
| `maxTokens` | `number` | 是 | 最大输出 token |
| `timeoutSec` | `number` | 是 | 单次请求超时（秒） |
| `budgetSec` | `number` | 是 | 单条调用的总预算（秒）；保证不小于单次超时 |
| `extraParams` | `Record<string, unknown>` | 否 | 额外供应商参数（必须是 JSON 对象） |
| `customized` | `boolean` | 否 | 是否保存过覆盖配置；false 表示代码默认值 |

### `MixcutClassifyApplyIn`

应用一批（部分或全部）已完成的建议。

一次请求只处理这个任务里被勾选的条目；未出现的建议保持原状。批内某条冲突
（素材已被人工分类、版本已变、标签非法等）不会让整批失败，结果里逐条给出原因。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `MixcutClassifyApplyItemIn[]` | 否 | 要应用的建议及人工编辑后的类别/标签；50 条以内 |

### `MixcutClassifyApplyItemIn`

应用一条建议时**人工编辑后**的类别与标签。

`category_id` 为空 = 操作人明确不采纳这条建议：服务端把建议置为「已跳过」，
素材保持未分类，不写任何标签（未分类素材不能带标签）。`tag_ids` 可以留空，
表示只写类别；换类别时标签必须一起换成新类别词表里的项，否则整条跳过。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `suggestionId` | `string` | 是 | 分类建议 id |
| `categoryId` | `string \| null` | 否 | 人工确认后的类别 id；null 表示跳过这条建议、素材保持未分类 |
| `tagIds` | `string[]` | 否 | 人工勾选后的标签 id；必须属于所选类别，空数组表示只写类别 |

### `MixcutClassifyApplyOut`

一次应用的结果汇总 + 刷新后的任务（建议状态与任务计数一致）。

`skipped` 是**这次请求**没写成的条数（含「类别写错、改对重试」这类校验失败），
与 `task.skippedCount`（建议真正定案为已跳过的条数）不是同一口径。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `applied` | `number` | 否 |  |
| `skipped` | `number` | 否 |  |
| `results` | `MixcutClassifyApplyResultOut[]` | 否 |  |
| `task` | `MixcutClassifyTaskOut` | 是 |  |

### `MixcutClassifyApplyResultOut`

单条建议的应用结果：`applied` 才真正写入素材。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `suggestionId` | `string` | 是 |  |
| `assetId` | `string` | 是 |  |
| `status` | `"applied" \| "skipped"` | 是 |  |
| `categoryId` | `string \| null` | 否 |  |
| `tagIds` | `string[]` | 否 |  |
| `reason` | `string` | 否 |  |

### `MixcutClassifyModelOut`

当前生产分类模型 id（轻量只读）。

素材库发起确认只需要摊开「会调用哪个付费模型」；提示词、采样参数和预算
仍留在 ``GET /mixcut/classification/settings``（``llm_config:read``），
不因为发起确认的 ``mixcut:asset:classify`` 权限一起下发。

``model`` 为空串表示还没保存过视频模型，此时后端拒绝发起任务。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `model` | `string` | 否 | 当前生产分类模型 id；空串表示还没保存 |

### `MixcutClassifyParsedOut`

模型输出里解析出来的建议（测试不落库）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `categoryId` | `string` | 是 | 建议类别 id；空串表示判断不出 |
| `categoryName` | `string` | 否 | 建议类别名 |
| `tagIds` | `string[]` | 否 | 建议标签 id 列表 |
| `tagNames` | `string[]` | 否 | 建议标签名列表 |
| `confidence` | `number` | 是 | 置信度 0–1 |
| `reason` | `string` | 是 | 模型给出的简短理由 |

### `MixcutClassifySuggestionOut`

一条素材的建议与它的执行结果。

`raw_response` 默认不返回（可能几 KB，一屏 50 条纯浪费带宽）：
需要定位「模型问题还是解析问题」时带 `includeRaw=true` 再读。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `assetId` | `string` | 是 |  |
| `libraryAssetId` | `string` | 否 |  |
| `position` | `number` | 否 |  |
| `status` | `string` | 是 |  |
| `categoryId` | `string \| null` | 否 |  |
| `tagIds` | `string[]` | 否 |  |
| `confidence` | `number \| null` | 否 |  |
| `reason` | `string` | 否 |  |
| `error` | `string` | 否 |  |
| `promptTokens` | `number` | 否 |  |
| `completionTokens` | `number` | 否 |  |
| `totalTokens` | `number` | 否 |  |
| `elapsedMs` | `number` | 否 |  |
| `assetVersion` | `number` | 否 |  |
| `appliedBy` | `string` | 否 |  |
| `appliedByName` | `string` | 否 |  |
| `appliedAt` | `string \| null` | 否 |  |
| `appliedCategoryId` | `string \| null` | 否 |  |
| `appliedTagIds` | `string[]` | 否 |  |
| `rawResponse` | `string` | 否 |  |

### `MixcutClassifyTaskIn`

从未分类素材发起一次分类任务。

只传素材：模型、提示词与参数来自 LLM 配置页保存的生产配置，并在发起时冻结
成任务快照——否则「确认弹窗里的模型」和「真正发出去的模型」可能不是同一个。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `assetIds` | `string[]` | 否 | 剪辑素材引用 id 列表；50 条以内、重复直接拒绝（不去重）、且必须都是未分类视频 |

### `MixcutClassifyTaskOut`

任务状态、汇总与逐条建议。

汇总计数由执行方维护（总数在建任务时确定；跳过条数按建议现算）；逐条状态才是
界面上的进度来源——`succeeded + failed + skipped` 与任务总数不一定相等（还在
排队/运行的条目既不算成功也不算跳过）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `status` | `string` | 是 |  |
| `createdBy` | `string` | 是 |  |
| `createdByName` | `string` | 否 |  |
| `model` | `string` | 是 |  |
| `promptVersion` | `string` | 是 |  |
| `settings` | `MixcutClassifyTaskSettingsOut` | 是 |  |
| `totalCount` | `number` | 否 |  |
| `succeededCount` | `number` | 否 |  |
| `failedCount` | `number` | 否 |  |
| `skippedCount` | `number` | 否 |  |
| `error` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `startedAt` | `string \| null` | 否 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `suggestions` | `MixcutClassifySuggestionOut[]` | 否 |  |

### `MixcutClassifyTaskSettingsOut`

发起时冻结的分类设置快照（不含 system prompt：提示词在 LLM 配置页管）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `model` | `string` | 是 | 发起时使用的平台模型 id |
| `fallbackModel` | `string` | 否 | 发起时使用的备用模型 id；空串表示未配置 |
| `temperature` | `number` | 是 | 采样温度 0–2 |
| `maxTokens` | `number` | 是 | 最大输出 token |
| `timeoutSec` | `number` | 是 | 单条请求超时（秒） |
| `budgetSec` | `number` | 是 | 单条素材调用的总预算（秒）；整批串行按条累计 |
| `extraParams` | `Record<string, unknown>` | 否 | 发起时使用的额外供应商参数 |

### `MixcutClassifyTaskSummaryOut`

任务历史列表里的一行：只回答「谁、何时、用哪个模型、几成几败」。

刻意不带逐条建议：分页默认一页 24 条（素材库历史弹窗显式要 10 条）、每条最多
50 条建议，全带上就是一页 1200 行的读取，而这个页面只用来挑一条任务重新打开。
要看建议就点进去读详情。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `status` | `string` | 是 |  |
| `createdBy` | `string` | 是 |  |
| `createdByName` | `string` | 否 |  |
| `model` | `string` | 是 |  |
| `promptVersion` | `string` | 是 |  |
| `totalCount` | `number` | 否 |  |
| `succeededCount` | `number` | 否 |  |
| `failedCount` | `number` | 否 |  |
| `skippedCount` | `number` | 否 |  |
| `error` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `startedAt` | `string \| null` | 否 |  |
| `finishedAt` | `string \| null` | 否 |  |

### `MixcutClassifyTestIn`

LLM 配置页「素材分类测试」的一次运行参数。

测试只读：不写素材、不写建议、不改生产配置。`asset_id` 是剪辑素材**引用**
id；原片超过全局上下限时直接 400，不做抽帧、压缩或换 File ID。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `assetId` | `string` | 是 | 剪辑素材引用 id（不是素材库原片 id） |
| `modelId` | `string` | 是 | 平台模型 id；必须已在 LLM 配置里标记 video 能力 |
| `fallbackModel` | `string` | 否 | 备用模型 id（可选）；必须已在 LLM 配置里标记 video 能力 |
| `systemPrompt` | `string` | 否 | 临时 system prompt；留空用内置默认（任务说明与 JSON schema 始终内置） |
| `userPromptTemplate` | `string` | 否 | 临时用户指令模板；留空用内置默认（可用占位符 {{taxonomy}}/{{asset_name}}/{{duration_sec}}） |
| `temperature` | `number` | 否 | 采样温度 0–2 |
| `maxTokens` | `number` | 否 | 最大输出 token |
| `timeoutSec` | `number` | 否 | 单次请求超时（秒），上限 600 |
| `budgetSec` | `number` | 否 | 整次测试总预算（秒），上限 600 |
| `extraParams` | `Record<string, unknown>` | 否 | 额外供应商参数（如 top_p）；不能包含 model/messages/stream/temperature/max_tokens |

### `MixcutClassifyTestOut`

分类测试结果：解析结果、原始响应、用量与耗时。

`ok=false` 表示**模型回复解析失败**（HTTP 仍是 200，因为调用本身成功且已计费）；
这时 `raw_response` 与 `error` 一定同时返回，页面必须把两者都显示出来。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `ok` | `boolean` | 是 | 模型回复是否解析成功；false 时看 error 与 rawResponse |
| `model` | `string` | 否 | 实际使用的平台模型 id |
| `result` | `MixcutClassifyParsedOut \| null` | 否 | 解析后的建议；ok=false 时为 null |
| `rawResponse` | `string` | 否 | 模型原始回复 |
| `finishReason` | `string` | 否 | 上游 finish_reason |
| `usage` | `MixcutClassifyUsageOut` | 否 | token 用量 |
| `elapsedMs` | `number` | 否 | 模型调用耗时（毫秒） |
| `error` | `string` | 否 | 解析失败原因；ok=true 时为空 |

### `MixcutClassifyUsageOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `promptTokens` | `number` | 否 | 输入 token |
| `completionTokens` | `number` | 否 | 输出 token |
| `totalTokens` | `number` | 否 | 合计 token |

### `MixcutCutOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `index` | `number` | 是 |  |
| `status` | `string` | 是 |  |
| `picks` | `MixcutPickOut[]` | 否 |  |
| `render` | `MixcutRenderOut \| null` | 否 |  |
| `thumbnailUrl` | `string \| null` | 否 |  |
| `reviewDecision` | `string` | 否 |  |
| `reviewReason` | `string` | 否 |  |
| `reviewedAt` | `string \| null` | 否 |  |

### `MixcutCutSubtitleCueOut`

一条识别文本 cue：时间点只读，只有文本可编辑。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `startSec` | `number` | 是 |  |
| `endSec` | `number` | 是 |  |
| `text` | `string` | 是 |  |

### `MixcutCutSubtitleOut`

审片字幕文本：时间点 + 文本 + 版本/编辑人；`editable` 由后端判定。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `cutId` | `string` | 是 |  |
| `orderId` | `string` | 是 |  |
| `mode` | `"auto" \| "manual" \| "none"` | 是 |  |
| `editable` | `boolean` | 是 |  |
| `version` | `number` | 是 |  |
| `editedBy` | `string` | 否 |  |
| `editedAt` | `string \| null` | 否 |  |
| `cues` | `MixcutCutSubtitleCueOut[]` | 否 |  |

### `MixcutCutSubtitleUpdateIn`

保存审片字幕文本：只接受版本号与等长文本数组（时间点不可改）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `expectedVersion` | `number` | 是 |  |
| `texts` | `string[]` | 是 |  |

### `MixcutDedupe`

素材去重：视觉扰动强度六档（主）+ 口播去重（C）。

旧字段 `overlap`（源区间重合率闸门）与 `visual`（画面扰动开关）**已废弃**：
仅用于解析旧配置，不再参与选材/UI。旧配置里 `visual=true` 且未显式给
`visualLevel` 时归一为 `strongest`（保留旧全强度扰动）；显式 `visualLevel`
（包括 `none`）优先，不被旧字段覆盖。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `visualLevel` | `"none" \| "weakest" \| "weak" \| "mid" \| "strong" \| "strongest"` | 否 | 视觉扰动强度六档：none=无 effects、无倍速；weakest/weak/mid/strong/strongest 按最强档的 20/40/60/80/100% 幅度缩放（最强=放大 7–10%、旋转 0.3–0.6°、调色、提速 2–3%）。 |
| `overlap` | `"none" \| "weakest" \| "weak" \| "mid" \| "strong" \| "strongest"` | 否 | 已废弃：旧源区间重合率闸门，仅保留解析兼容，不再参与选材。 |
| `visual` | `boolean` | 否 | 已废弃：旧画面扰动开关，仅保留解析兼容；visual=true 且未显式给 visualLevel 时归一为 strongest。 |
| `voiceover` | `"off" \| "standard" \| "strict"` | 否 |  |

### `MixcutDraftLimitsOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `assetMaxUsesPerOrder` | `number` | 否 |  |
| `cutMaxDurationSec` | `number \| null` | 否 |  |

### `MixcutEstimateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `productId` | `string` | 是 |  |
| `frameworkId` | `string \| null` | 否 |  |
| `config` | `MixcutOrderConfig \| null` | 否 |  |
| `cutCount` | `number` | 否 |  |
| `previewSeed` | `string \| null` | 否 |  |

### `MixcutEstimateOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `maxCuts` | `number` | 是 |  |
| `previewSeed` | `string` | 是 |  |
| `segments` | `MixcutSegmentEstimateOut[]` | 否 |  |
| `shortages` | `MixcutShortageOut[]` | 否 |  |
| `minDurationSec` | `number \| null` | 否 |  |
| `maxDurationSec` | `number \| null` | 否 |  |
| `cutMaxDurationSec` | `number \| null` | 否 |  |
| `voiceover` | `MixcutVoiceoverStatusOut \| null` | 否 |  |
| `globalCutMaxDurationSec` | `number \| null` | 否 |  |

### `MixcutFolderCopyIn`

复制文件夹：新目录 + 目录结构 + 其中引用的新引用。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `productId` | `string` | 否 |  |
| `parentId` | `string` | 否 |  |
| `name` | `string \| null` | 否 |  |

### `MixcutFolderCopyOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `folder` | `MixcutFolderOut` | 是 |  |
| `copiedFolders` | `number` | 是 |  |
| `copiedAssets` | `number` | 是 |  |
| `skipped` | `number` | 是 |  |

### `MixcutFolderIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `productId` | `string` | 是 |  |
| `parentId` | `string` | 否 |  |
| `name` | `string` | 是 |  |
| `sortOrder` | `number` | 否 |  |

### `MixcutFolderOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `productId` | `string` | 是 |  |
| `parentId` | `string` | 否 |  |
| `name` | `string` | 是 |  |
| `sortOrder` | `number` | 是 |  |
| `assetCount` | `number` | 否 |  |

### `MixcutFolderPatchIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string \| null` | 否 |  |
| `parentId` | `string \| null` | 否 |  |
| `sortOrder` | `number \| null` | 否 |  |

### `MixcutFrameworkConfig`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `schemaVersion` | `2` | 否 |  |
| `segments` | `MixcutSegment[]` | 是 |  |
| `limits` | `MixcutFrameworkLimits` | 否 |  |
| `settings` | `Record<string, unknown>` | 否 |  |
| `dedupe` | `MixcutDedupe` | 否 |  |
| `sourceReportId` | `string` | 否 |  |
| `sourceTitle` | `string` | 否 |  |

### `MixcutFrameworkIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 是 |  |
| `config` | `MixcutFrameworkConfig` | 是 |  |

### `MixcutFrameworkLimits`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `assetMaxUsesPerOrder` | `number` | 否 |  |
| `cutMaxDurationSec` | `number \| null` | 否 |  |

### `MixcutFrameworkOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `ownerId` | `string` | 是 |  |
| `config` | `MixcutFrameworkConfig` | 是 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |
| `lastUsedAt` | `string \| null` | 否 |  |

### `MixcutFrameworkPatchIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string \| null` | 否 |  |
| `config` | `MixcutFrameworkConfig \| null` | 否 |  |

### `MixcutLibraryCutOut`

混剪成片库的一条已通过、已入库成片。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `cutId` | `string` | 是 |  |
| `orderId` | `string` | 是 |  |
| `orderTitle` | `string` | 是 |  |
| `cutIndex` | `number` | 是 |  |
| `productId` | `string` | 否 |  |
| `productName` | `string` | 否 |  |
| `generatedAt` | `string \| null` | 否 |  |
| `durationSec` | `number \| null` | 否 |  |
| `sizeBytes` | `number` | 否 |  |
| `coverUrl` | `string \| null` | 否 |  |

### `MixcutLibraryPageOut`

成片库列表：分页 + 当前可见成片里出现过的产品（筛选项）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `MixcutLibraryCutOut[]` | 否 |  |
| `total` | `number` | 否 |  |
| `page` | `number` | 否 |  |
| `pageSize` | `number` | 否 |  |
| `products` | `MixcutLibraryProductOut[]` | 否 |  |

### `MixcutLibraryProductOut`

成片库可选的产品筛选项。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |

### `MixcutLimitsOut`

只读的运维范围限制：配方编辑器拿它当输入上界。

只回传一个值：成片时长上限。前端按整数取整后当 `max` 用；缺失/旧后端
404 时按「暂时拿不到全局上限」处理。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `cutMaxDurationSec` | `number` | 是 |  |

### `MixcutMusic`

工单配乐：引用素材库音频，渲染时循环裁剪后与原声混音。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `assetId` | `string` | 是 |  |
| `name` | `string` | 否 |  |
| `volume` | `number` | 否 |  |

### `MixcutOrderConfig`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `schemaVersion` | `2` | 否 |  |
| `segments` | `MixcutOrderSegment[]` | 是 |  |
| `limits` | `MixcutFrameworkLimits` | 否 |  |
| `settings` | `Record<string, unknown>` | 否 |  |
| `dedupe` | `MixcutDedupe` | 否 |  |
| `subtitle` | `MixcutSubtitle \| null` | 否 |  |
| `music` | `MixcutMusic \| null` | 否 |  |

### `MixcutOrderIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `title` | `string \| null` | 否 |  |
| `productId` | `string` | 是 |  |
| `frameworkId` | `string \| null` | 否 |  |
| `config` | `MixcutOrderConfig \| null` | 否 |  |
| `cutCount` | `number` | 否 |  |
| `previewSeed` | `string \| null` | 否 |  |
| `reviewerId` | `string \| null` | 否 |  |
| `submit` | `boolean` | 否 |  |
| `reuseOrderId` | `string \| null` | 否 |  |

### `MixcutOrderOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `title` | `string` | 是 |  |
| `ownerId` | `string` | 是 |  |
| `ownerName` | `string \| null` | 否 |  |
| `reviewerId` | `string` | 是 |  |
| `frameworkId` | `string` | 是 |  |
| `productId` | `string` | 是 |  |
| `status` | `string` | 是 |  |
| `cutCount` | `number` | 是 |  |
| `stateVersion` | `number` | 否 |  |
| `error` | `string` | 否 |  |
| `config` | `MixcutOrderConfig` | 是 |  |
| `segmentCounts` | `MixcutSegmentCountOut[]` | 否 |  |
| `cuts` | `MixcutCutOut[]` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `submittedAt` | `string \| null` | 否 |  |
| `finishedAt` | `string \| null` | 否 |  |

### `MixcutOrderPatchIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `title` | `string \| null` | 否 |  |
| `config` | `MixcutOrderConfig \| null` | 否 |  |
| `cutCount` | `number \| null` | 否 |  |
| `reviewerId` | `string \| null` | 否 |  |

### `MixcutOrderReuseOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `title` | `string` | 是 |  |
| `reviewerId` | `string` | 是 |  |
| `productId` | `string` | 是 |  |
| `config` | `MixcutOrderConfig` | 是 |  |
| `cutCount` | `number` | 是 |  |

### `MixcutOrderReviewOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `order` | `MixcutOrderOut` | 是 |  |
| `reviews` | `MixcutReviewOut[]` | 否 |  |
| `approvedCount` | `number` | 否 |  |
| `rejectedCount` | `number` | 否 |  |
| `pendingCount` | `number` | 否 |  |

### `MixcutOrderSegment`

工单里的段：在配方上叠加本单的文件夹范围与手选例外。

例外按**素材库原片 id** 记，不按引用 id：同一原片可能有多条引用（不同目录），
用户想取消的是「这条素材」，而不是某一条组织关系。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `key` | `string` | 是 |  |
| `categoryId` | `string` | 是 |  |
| `tagIds` | `string[]` | 否 |  |
| `clipDurationSec` | `number \| null` | 否 |  |
| `speed` | `number` | 否 |  |
| `volume` | `number` | 否 |  |
| `transition` | `"none" \| "dissolve" \| "flash"` | 否 |  |
| `visualRequirement` | `string` | 否 |  |
| `folderIds` | `string[]` | 否 |  |
| `includeAssetIds` | `string[]` | 否 |  |
| `excludeAssetIds` | `string[]` | 否 |  |

### `MixcutOrderSummaryOut`

任务中心/审片队列的**轻量**工单摘要。

刻意不复用 `MixcutOrderOut`：列表轮询只传状态与计数，不带
`config/cuts/picks/renders/reviews`；「看成片」只给第一个已入库资产 id，
详情再拉全量。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `title` | `string` | 是 |  |
| `ownerId` | `string` | 是 |  |
| `ownerName` | `string \| null` | 否 |  |
| `reviewerId` | `string` | 是 |  |
| `reviewerName` | `string \| null` | 否 |  |
| `status` | `string` | 是 |  |
| `phase` | `"draft" \| "queued" \| "rendering" \| "pending_review" \| "rejected" \| "cancelled" \| "completed" \| "failed"` | 是 |  |
| `cutCount` | `number` | 是 |  |
| `approvedCount` | `number` | 否 |  |
| `rejectedCount` | `number` | 否 |  |
| `pendingCount` | `number` | 否 |  |
| `queuedCount` | `number` | 否 |  |
| `renderingCount` | `number` | 否 |  |
| `failedCount` | `number` | 否 |  |
| `firstApprovedLibraryAssetId` | `string \| null` | 否 |  |
| `coverUrls` | `string[]` | 否 |  |
| `error` | `string` | 否 |  |
| `latestErrorCode` | `string \| null` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `submittedAt` | `string \| null` | 否 |  |
| `finishedAt` | `string \| null` | 否 |  |

### `MixcutPickOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `segmentKey` | `string` | 是 |  |
| `categoryId` | `string` | 是 |  |
| `assetId` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `durationSec` | `number \| null` | 否 |  |
| `width` | `number \| null` | 否 |  |
| `height` | `number \| null` | 否 |  |
| `hasAudio` | `boolean` | 否 |  |
| `startSec` | `number \| null` | 否 |  |
| `clipDurationSec` | `number \| null` | 否 |  |
| `categoryName` | `string \| null` | 否 |  |
| `speed` | `number` | 否 |  |
| `volume` | `number` | 否 |  |
| `transition` | `"none" \| "dissolve" \| "flash"` | 否 |  |
| `thumbnailUrl` | `string \| null` | 否 |  |

### `MixcutPoolAssetOut`

池子里的一个原片（按原片去重，带代表引用所在目录与标签）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `libraryAssetId` | `string` | 是 |  |
| `referenceId` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `durationSec` | `number \| null` | 否 |  |
| `folderId` | `string` | 否 |  |
| `folderName` | `string` | 否 |  |
| `tagIds` | `string[]` | 否 |  |
| `inScope` | `boolean` | 否 |  |
| `inPool` | `boolean` | 否 |  |

### `MixcutPoolPreviewIn`

补充/取消选择器的数据源：一次只解析一段。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `productId` | `string` | 是 |  |
| `segment` | `MixcutOrderSegment` | 是 |  |
| `limit` | `number` | 否 |  |

### `MixcutPoolPreviewOut`

两组成员分开返回：范围内（取消侧）与范围外（补充侧）各自截断、各自计数。

分开是为了让「范围内」的素材不被范围外的素材挤出前 N 条：大产品 + 小范围时，
取消侧仍能拿到要取消的那几条，补充侧收窄目录/标签也确实会换一批条目。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `segmentKey` | `string` | 是 |  |
| `categoryId` | `string` | 是 |  |
| `candidateCount` | `number` | 是 |  |
| `eligibleCount` | `number` | 是 |  |
| `scopeCount` | `number` | 否 |  |
| `scopeTruncated` | `boolean` | 否 |  |
| `scopeAssets` | `MixcutPoolAssetOut[]` | 否 |  |
| `outsideCount` | `number` | 否 |  |
| `outsideTruncated` | `boolean` | 否 |  |
| `outsideAssets` | `MixcutPoolAssetOut[]` | 否 |  |
| `maxManual` | `number \| null` | 否 |  |

### `MixcutProductIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 是 |  |
| `sortOrder` | `number` | 否 |  |

### `MixcutProductOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `sortOrder` | `number` | 是 |  |
| `archived` | `boolean` | 否 |  |
| `assetCount` | `number` | 否 |  |
| `folderCount` | `number` | 否 |  |
| `videoCount` | `number` | 否 |  |
| `imageCount` | `number` | 否 |  |
| `totalDurationSec` | `number` | 否 |  |
| `createdAt` | `string \| null` | 否 |  |
| `updatedAt` | `string \| null` | 否 |  |
| `previewAssets` | `MixcutProductPreviewOut[]` | 否 |  |

### `MixcutProductPatchIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string \| null` | 否 |  |
| `sortOrder` | `number \| null` | 否 |  |
| `archived` | `boolean \| null` | 否 |  |

### `MixcutProductPreviewOut`

产品卡上的视频缩略图（取最近加入、可用且有封面的视频）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `referenceId` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `durationSec` | `number \| null` | 否 |  |
| `coverUrl` | `string \| null` | 否 |  |

### `MixcutReferencedIdsOut`

某个目标位置已经引用过的素材库原片 id（去重、按 id 升序、不分页）。

只给 id、不给元数据：调用方（素材选择器）只拿它做「已在该位置」的
排除/禁用判断，返回整行会把几千条引用的响应白白放大一个数量级。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `libraryAssetIds` | `string[]` | 是 |  |
| `total` | `number` | 是 |  |

### `MixcutRemovedOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `removed` | `boolean` | 是 |  |

### `MixcutRenderErrorOut`

一次渲染失败的可读错误详情（受权限约束）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `renderId` | `string` | 是 |  |
| `cutId` | `string` | 是 |  |
| `orderId` | `string` | 是 |  |
| `attempt` | `number` | 是 |  |
| `code` | `string` | 否 |  |
| `message` | `string` | 否 |  |
| `stage` | `string` | 否 |  |
| `exitCode` | `number \| null` | 否 |  |
| `stderrTail` | `string \| null` | 否 |  |
| `createdAt` | `string \| null` | 否 |  |

### `MixcutRenderOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `attempt` | `number` | 是 |  |
| `kind` | `"review" \| "final"` | 否 |  |
| `status` | `string` | 是 |  |
| `progress` | `number` | 是 |  |
| `videoUrl` | `string \| null` | 否 |  |
| `libraryAssetId` | `string` | 否 |  |
| `durationSec` | `number \| null` | 否 |  |
| `error` | `string` | 否 |  |
| `errorCode` | `string` | 否 |  |

### `MixcutReviewBatchOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `results` | `MixcutReviewResultOut[]` | 否 |  |

### `MixcutReviewIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `decision` | `"approve" \| "reject"` | 是 |  |
| `reason` | `string` | 否 |  |
| `onReject` | `"remake" \| "discard" \| null` | 否 |  |

### `MixcutReviewOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `orderId` | `string` | 是 |  |
| `cutId` | `string` | 是 |  |
| `renderId` | `string` | 是 |  |
| `reviewerId` | `string` | 是 |  |
| `decision` | `string` | 是 |  |
| `reason` | `string` | 是 |  |
| `createdAt` | `string` | 是 |  |

### `MixcutReviewResultOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `cutId` | `string` | 是 |  |
| `ok` | `boolean` | 是 |  |
| `message` | `string` | 否 |  |

### `MixcutReviewerOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |

### `MixcutSegment`

框架里的段：类别是硬边界，标签是软边界（空 = 不按标签过滤，多选 = 组内 OR）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `key` | `string` | 是 |  |
| `categoryId` | `string` | 是 |  |
| `tagIds` | `string[]` | 否 |  |
| `clipDurationSec` | `number \| null` | 否 |  |
| `speed` | `number` | 否 |  |
| `volume` | `number` | 否 |  |
| `transition` | `"none" \| "dissolve" \| "flash"` | 否 |  |
| `visualRequirement` | `string` | 否 |  |

### `MixcutSegmentCountOut`

工单详情里的段池规模：只给数量，不回传大池。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `segmentKey` | `string` | 是 |  |
| `libraryAssetCount` | `number` | 是 |  |

### `MixcutSegmentEstimateOut`

单段估算：候选数、补充/取消数、按本段单独能出几条、缺口。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `segmentKey` | `string` | 是 |  |
| `categoryId` | `string` | 是 |  |
| `candidateCount` | `number` | 是 |  |
| `includeCount` | `number` | 否 |  |
| `excludeCount` | `number` | 否 |  |
| `maxCuts` | `number` | 是 |  |
| `shortage` | `number` | 否 |  |
| `minDurationSec` | `number \| null` | 否 |  |
| `maxDurationSec` | `number \| null` | 否 |  |

### `MixcutShortageOut`

某一段不够用：`available` 是去重后可用的原片数，缺口 = 条数 - 可出条数。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `segmentKey` | `string` | 是 |  |
| `available` | `number` | 是 |  |
| `missing` | `number` | 否 |  |
| `reason` | `string` | 否 |  |

### `MixcutSubtitle`

工单字幕（ADR-0006 / ADR-0016）：文本随 config 存，渲染时烧录。

`mode` 缺省 `manual`：旧数据（无 mode 字段）按人工字幕读取，行为不变；
`mode="auto"` 表示自动字幕（素材语音转写，渲染时生成 SRT）。
`asr_model_version` / `asr_language` 仅由服务端在 auto 模式固化写入
（建单 / 改草稿时），请求里的值不被信任。
`content` 在**列表响应**里会被剥离为 None（保留 format/name），避免每页
12 条 × 200KB 的体积；详情/审片仍返回完整文本。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `mode` | `"manual" \| "auto"` | 否 |  |
| `format` | `"srt" \| "text"` | 否 |  |
| `content` | `string \| null` | 否 |  |
| `name` | `string` | 否 |  |
| `asrModelVersion` | `string \| null` | 否 |  |
| `asrLanguage` | `string \| null` | 否 |  |

### `MixcutTagCreateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 是 |  |
| `sortOrder` | `number` | 否 |  |
| `categoryId` | `string` | 是 |  |

### `MixcutTagOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `categoryId` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `sortOrder` | `number` | 是 |  |
| `assetCount` | `number` | 是 |  |
| `frameworkCount` | `number` | 否 |  |

### `MixcutTaskCenterPageOut`

任务中心分页 + 各 phase 计数（计数忽略当前 phase 过滤）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `MixcutOrderSummaryOut[]` | 否 |  |
| `total` | `number` | 否 |  |
| `page` | `number` | 否 |  |
| `pageSize` | `number` | 否 |  |
| `phaseCounts` | `Record<string, number>` | 否 |  |

### `MixcutTaxonomyNameIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 是 |  |
| `sortOrder` | `number` | 否 |  |

### `MixcutTaxonomyOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `categories` | `MixcutCategoryOut[]` | 否 |  |
| `tags` | `MixcutTagOut[]` | 否 |  |
| `unclassified` | `number` | 否 |  |

### `MixcutTaxonomyPatchIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string \| null` | 否 |  |
| `sortOrder` | `number \| null` | 否 |  |

### `MixcutVoiceoverPrepareIn`

语音转写准备（口播去重/自动字幕共用）：与 estimate/create 同一产品/框架/config 解析路径。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `productId` | `string` | 是 |  |
| `frameworkId` | `string \| null` | 否 |  |
| `config` | `MixcutOrderConfig \| null` | 否 |  |
| `retryFailed` | `boolean` | 否 |  |

### `MixcutVoiceoverStatusOut`

prepare 的计数与状态；`enabled` = 口播去重 ≠ off 或 自动字幕开。

重复 POST 同一请求即可轮询。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `enabled` | `boolean` | 是 |  |
| `model` | `string` | 是 |  |
| `modelVersion` | `string` | 是 |  |
| `language` | `string` | 是 |  |
| `total` | `number` | 否 |  |
| `succeeded` | `number` | 否 |  |
| `pending` | `number` | 否 |  |
| `running` | `number` | 否 |  |
| `failed` | `number` | 否 |  |
| `noAudio` | `number` | 否 |  |
| `ready` | `boolean` | 否 |  |
| `enqueued` | `number` | 否 |  |
| `failedAssetIds` | `string[]` | 否 |  |
| `failedTruncated` | `boolean` | 否 |  |

### `MixcutVoiceoverTermOut`

口播词表一行：错误形式 → 正确形式；歧义项备注「待确认」。

只读展示用，不参与判重、不写入 ASR prompt（ADR-0010 决策 5）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `wrong` | `string` | 是 |  |
| `correct` | `string` | 是 |  |
| `note` | `string` | 否 |  |

### `ModelChainIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `models` | `string[]` | 否 |  |

### `OkOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `ok` | `boolean` | 否 |  |

### `OrgOptionOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |

### `OrgOptionsOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `teams` | `OrgOptionOut[]` | 否 |  |
| `groups` | `OrgOptionOut[]` | 否 |  |
| `users` | `OrgOptionOut[]` | 否 |  |

### `PackIn`

建封装：一次挑一组素材（同产品同颜色的多个视角）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 否 |  |
| `assetIds` | `string[]` | 是 |  |

### `PackMemberOut`

包成员：模板库只读它来判断「这个包能填哪几格」。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `kind` | `string` | 是 |  |
| `coverUrl` | `string \| null` | 否 |  |
| `tagIds` | `string[]` | 否 |  |
| `deleted` | `boolean` | 否 |  |

### `PackOut`

详情：带成员明细，供预览与取图。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `coverUrl` | `string \| null` | 否 |  |
| `memberCount` | `number` | 否 |  |
| `stateVersion` | `number` | 否 |  |
| `tagIds` | `string[]` | 否 |  |
| `members` | `PackMemberOut[]` | 否 |  |

### `PackPatchIn`

改封装。两个字段都可选，**传哪个改哪个**（`None` = 不动）。

分成两个独立字段而不是「整包覆盖」：改名和换成员是两件事，
强制调用方每次都把成员列表原样回传，会在并发编辑时把别人的改动冲掉。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string \| null` | 否 |  |
| `assetIds` | `string[] \| null` | 否 |  |
| `expectedVersion` | `number \| null` | 否 |  |

### `PackSummaryOut`

列表用的摘要：不含成员明细，省流量。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `coverUrl` | `string \| null` | 否 |  |
| `memberCount` | `number` | 否 |  |
| `stateVersion` | `number` | 否 |  |
| `tagIds` | `string[]` | 否 |  |

### `PasswordChangeIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `oldPassword` | `string` | 是 | 当前密码 |
| `newPassword` | `string` | 是 | 新密码；至少 10 位，不能是纯数字，且不能与当前密码相同 |

### `PasswordPolicyOut`

口令策略下发。**文案也由后端给**：前端四处表单不该各拼一份。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `minLength` | `number` | 是 | 最短长度 |
| `maxLength` | `number` | 是 | 最长长度 |
| `forbidAllNumeric` | `boolean` | 是 | 是否禁止纯数字 |
| `forbidSameAsUsername` | `boolean` | 是 | 是否禁止与用户名相同；当前未启用，前端按 false 处理 |
| `message` | `string` | 是 | 可直接展示的一句话，前端不要自己拼 |

### `PermissionCatalogOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `groups` | `PermissionGroupOut[]` | 否 | 按分组组织的全部权限点，角色编辑界面直接渲染 |
| `total` | `number` | 否 | 权限点总数 |

### `PermissionExceptionsIn`

个人例外（`effect='deny'`）的整组替换入参。

与 `PermissionsIn` 分开命名：同一张表、两个方向，混用一个类会让调用方
以为「传空数组 = 清空他的权限」，而它清的是**例外**。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `exceptions` | `string[]` | 否 | 对这个账号单独关闭的权限码（整组替换）。只接受目录里的具体码：不接受通配（`task:*` 的「关掉」没有唯一解释），也不接受 `identity:*` |

### `PermissionGroupOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `group` | `string` | 是 | 分组名，如「任务」「身份」 |
| `items` | `PermissionOut[]` | 否 | 该组下的权限点 |

### `PermissionOriginOut`

一个权限码的一个来源层。`kind` 是开放枚举：加层不用改这个形状。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `kind` | `string` | 是 | 来源类型：team / group / user（个人层）/ role |
| `id` | `string` | 否 | 来源实体 id（team 为空） |
| `name` | `string` | 否 | 来源实体名称（team 固定为「团队」） |

### `PermissionOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `code` | `string` | 是 | 权限码，如 `task:create` |
| `name` | `string` | 是 | 权限名称 |
| `description` | `string` | 否 | 权限说明 |
| `requires` | `string[]` | 否 | 页面权限关联的接口权限码（只有页面项有）。前端用它把「页面 → 接口」的层级画出来，而不是让人从描述文字里读 |
| `route` | `string` | 否 | 页面路由（如 `/tasks`）；只有页面项有 |

### `PermissionSourceOut`

某个权限码由哪几层给到。空 `layers` = 目录外（只可能出现在例外里）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `code` | `string` | 是 | 权限码 |
| `layers` | `PermissionOriginOut[]` | 否 | 给出这个码的全部来源 |

### `PermissionTreeGroupOut`

一个分组，以及它的成员（成员顺序按账号排序，前端不再排）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 小组 ID |
| `name` | `string` | 是 | 小组名称 |
| `members` | `PermissionTreeUserOut[]` | 否 | 组内成员 |

### `PermissionTreeOut`

「分组 → 用户」的完整树。

为什么单独一个接口，而不是让前端用「小组列表 + 用户列表」拼：
用户列表是分页的，拼出来的树在人多时会**静默少人**，而看的人以为
那就是全部。这里一次给全，没有分页参数。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `groups` | `PermissionTreeGroupOut[]` | 否 |  |
| `ungrouped` | `PermissionTreeUserOut[]` | 否 | 不属于任何分组的账号 |

### `PermissionTreeUserOut`

树上的一个账号：只够画一行，不含权限。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 用户 ID |
| `username` | `string` | 是 | 账号 |
| `displayName` | `string` | 否 | 昵称 |
| `isActive` | `boolean` | 否 | 是否启用（停用的排后面并置灰） |

### `PermissionsIn`

团队 / 小组 / 个人三层共用的「整组替换」入参。

三层共用一份形状不是偷懒：写接口的守卫、权限码合法性校验、以及前端的
权限勾选组件对三层完全一样，分成三个类只会让「改了一处忘两处」变大概率事件。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `permissions` | `string[]` | 否 | 整组替换；传空数组即清空。出现未登记的权限码会被拒绝 |

### `PlatformOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `label` | `string` | 是 |  |
| `accountCount` | `number` | 否 |  |
| `reportSupported` | `boolean` | 否 |  |
| `ok` | `boolean` | 否 |  |

### `PrecheckSegmentIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `key` | `string` | 否 |  |
| `content` | `string` | 否 |  |
| `subtitle` | `string` | 否 |  |
| `visual` | `string` | 否 |  |

### `ProfileUpdateIn`

`PATCH /identity/me` 的自助可写字段。

刻意**不含** `is_active`：停用是管理动作，用户误点一下就把自己锁在门外，
而恢复只有管理员一个入口。自助路径能改的只有「展示信息」。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `displayName` | `string \| null` | 否 | 昵称 |
| `email` | `string \| null` | 否 | 邮箱；传 null 清空 |
| `currentPassword` | `string \| null` | 否 | 当前密码；仅当本次要修改邮箱时必填 |
| `avatarUrl` | `string \| null` | 否 | 头像 URL；传 null 清空 |
| `phone` | `string \| null` | 否 | 手机号；传 null 清空 |
| `position` | `string \| null` | 否 | 职务；传 null 清空 |
| `workbenchUsername` | `string \| null` | 否 | AI 工作台账号；传空串清空 |
| `workbenchPassword` | `string \| null` | 否 | AI 工作台密码；不传=不改，传空串清空 |

### `ProviderTestOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `model` | `string` | 是 |  |
| `finishReason` | `string` | 否 |  |
| `text` | `string` | 否 |  |
| `promptTokens` | `number` | 否 |  |
| `completionTokens` | `number` | 否 |  |

### `RandomRewriteSettingsIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `model` | `string` | 否 |  |
| `fallbackModel` | `string` | 否 |  |
| `systemPrompt` | `string` | 是 |  |
| `temperature` | `number` | 否 |  |
| `maxTokens` | `number \| null` | 否 |  |
| `extraParams` | `Record<string, unknown>` | 否 |  |
| `callTimeoutSec` | `number` | 否 |  |
| `totalBudgetSec` | `number` | 否 |  |

### `RandomRewriteSettingsOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `model` | `string` | 是 |  |
| `fallbackModel` | `string` | 否 |  |
| `systemPrompt` | `string` | 是 |  |
| `temperature` | `number` | 是 |  |
| `maxTokens` | `number \| null` | 否 |  |
| `extraParams` | `Record<string, unknown>` | 否 |  |
| `callTimeoutSec` | `number` | 是 |  |
| `totalBudgetSec` | `number` | 是 |  |

### `ReadyOut`

就绪状态。`checks` 说明每一项依赖的结论，status ∈ ok / degraded / down。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `status` | `string` | 是 |  |
| `database` | `string` | 是 |  |
| `queueSize` | `number` | 是 |  |
| `checks` | `RuntimeCheckOut[]` | 否 |  |

### `ReferenceLimitOut`

供应商对**一类**参考素材的硬性限制。

与 `maxReferences` 的区别：那个是**总数**上限，这个是分类的。视频模型
常见「5 张图 + 3 段音频 = 总数 8」—— 只把总数交给前端，用户加到第 6 张图
时界面还说「还能再加」，提交才吃 400。前端按这里逐类算余量。

`maxCount = 0` 表示这一类不限（供应商没声明）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `maxCount` | `number` | 否 |  |
| `minSide` | `number` | 否 |  |
| `maxSide` | `number` | 否 |  |
| `minSeconds` | `number` | 否 | 参考视频/音频单段最小时长（秒）；0 表示未声明，前端按 1 秒兜底 |
| `maxSeconds` | `number` | 否 | 参考视频/音频单段最大时长（秒）；0 表示未声明，前端按 15 秒兜底 |
| `maxTotalSeconds` | `number` | 否 | 参考视频/音频同类合计最大时长（秒）；0 表示未声明，前端按 15 秒兜底 |

### `RefreshIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `refreshToken` | `string` | 是 | 登录时拿到的刷新令牌 |

### `RefreshOut`

一次驱动刷新的结果。

每一项都对应一个具体动作：哪些热生效了（`added`）、哪些要重启才生效
（`changedFiles`）、哪里坏了（`errors`）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `added` | `string[]` | 否 |  |
| `kept` | `string[]` | 否 |  |
| `changedFiles` | `string[]` | 否 |  |
| `missingHandlers` | `string[]` | 否 |  |
| `errors` | `string[]` | 否 |  |
| `operator` | `string` | 否 |  |
| `refreshedAt` | `string` | 否 |  |

### `RenameProviderIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 是 |  |

### `ReportAsrOut`

本次拆解实际使用的语音识别信息（供详情页展示与排查）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `status` | `string` | 否 |  |
| `provider` | `string` | 否 |  |
| `model` | `string` | 否 |  |
| `modelVersion` | `string` | 否 |  |
| `degraded` | `boolean` | 否 |  |
| `error` | `string` | 否 |  |

### `ReportEvidenceRefOut`

逐镜头证据引用（结论回指）。

claim 结论 / source 来源 / quote 证据原文 / verified 是否经程序核对。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `claim` | `string` | 否 |  |
| `source` | `string` | 否 |  |
| `quote` | `string` | 否 |  |
| `frameIndex` | `number` | 否 |  |
| `verified` | `boolean` | 否 |  |

### `ReportFeedbackAdminItemOut`

运维面板「拆解结果反馈」的一行：点踩记录 + 视频标题 + 处理状态。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `reportId` | `string` | 是 |  |
| `itemId` | `string` | 是 |  |
| `itemTitle` | `string` | 否 |  |
| `userId` | `string` | 是 |  |
| `userName` | `string` | 否 |  |
| `comment` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |
| `handled` | `boolean` | 否 |  |
| `handledNote` | `string` | 否 |  |
| `handledBy` | `string` | 否 |  |
| `handledByName` | `string` | 否 |  |
| `handledAt` | `string \| null` | 否 |  |

### `ReportFeedbackAdminListOut`

运维面板反馈列表：筛选后的条目 + 待处理/已处理总数。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `ReportFeedbackAdminItemOut[]` | 否 |  |
| `openTotal` | `number` | 否 |  |
| `handledTotal` | `number` | 否 |  |

### `ReportFeedbackHandleIn`

标记/撤销点踩反馈的处理状态（可带处理备注）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `handled` | `boolean` | 否 |  |
| `note` | `string` | 否 | 处理备注（选填，最多 500 字） |

### `ReportFeedbackIn`

对拆解报告整体结果反馈：点赞或点踩（互斥二选一）；点踩可写评价（选填，最多 1000 字）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `kind` | `string` | 否 | like=点赞，dislike=点踩 |
| `comment` | `string` | 否 | 评价文字（选填，最多 1000 字；仅点踩可填） |

### `ReportFeedbackListOut`

一份拆解报告的反馈汇总：全部反馈（按时间倒序）、点踩总数与点赞总数。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `ReportFeedbackOut[]` | 否 |  |
| `total` | `number` | 否 |  |
| `likeTotal` | `number` | 否 |  |

### `ReportFeedbackOut`

一份拆解报告上的一条反馈（点赞或点踩，含评价文字与评价人显示名）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `reportId` | `string` | 是 |  |
| `itemId` | `string` | 否 |  |
| `userId` | `string` | 是 |  |
| `userName` | `string` | 否 |  |
| `kind` | `string` | 否 |  |
| `comment` | `string` | 否 |  |
| `handled` | `boolean` | 否 |  |
| `handledNote` | `string` | 否 |  |
| `handledBy` | `string` | 否 |  |
| `handledAt` | `string \| null` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |

### `ReportOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `itemId` | `string` | 是 |  |
| `templateId` | `string` | 是 |  |
| `templateRevision` | `number` | 否 |  |
| `templateName` | `string` | 否 |  |
| `templateSnapshot` | `TeardownTemplateSpecOut` | 是 |  |
| `status` | `"queued" \| "running" \| "succeeded" \| "failed"` | 是 |  |
| `stage` | `string` | 是 |  |
| `errorMessage` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `models` | `string` | 否 |  |
| `usage` | `number \| null` | 否 |  |
| `contractDigest` | `string` | 否 |  |
| `usageDetail` | `TeardownReportUsageOut \| null` | 否 |  |
| `progressPct` | `number` | 否 |  |
| `shotsDone` | `number` | 否 |  |
| `shotsTotal` | `number` | 否 |  |
| `result` | `ReportResultOut \| null` | 否 |  |
| `warnings` | `string[]` | 否 |  |

### `ReportResultOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `transcriptLanguage` | `string` | 否 |  |
| `translated` | `boolean` | 否 |  |
| `asr` | `ReportAsrOut` | 否 |  |
| `transcriptSegments` | `TranscriptSegmentOut[]` | 否 |  |
| `shots` | `ReportShotOut[]` | 否 |  |
| `structureSegments` | `StructureSegmentOut[]` | 否 |  |
| `videoFields` | `VideoFieldValueOut[]` | 否 |  |
| `videoTags` | `VideoTagGroupValueOut[]` | 否 |  |
| `warnings` | `string[]` | 否 |  |
| `manualEdits` | `TeardownManualEditsOut \| null` | 否 |  |
| `splitShots` | `ReportSplitRecordOut[]` | 否 |  |

### `ReportShotOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `index` | `number` | 是 |  |
| `shotId` | `string` | 否 |  |
| `startSec` | `number` | 是 |  |
| `endSec` | `number` | 是 |  |
| `segmentIndex` | `number` | 否 |  |
| `transcriptOriginal` | `string` | 否 |  |
| `transcriptZh` | `string` | 否 |  |
| `transcriptLines` | `ReportTranscriptLineOut[]` | 否 |  |
| `onScreenText` | `string[]` | 否 |  |
| `provenSellingPoints` | `string` | 否 |  |
| `functionTags` | `TagRefOut[]` | 否 |  |
| `fields` | `Record<string, string>` | 否 |  |
| `elements` | `Record<string, string>` | 否 |  |
| `evidenceRefs` | `ReportEvidenceRefOut[]` | 否 |  |
| `keyframeSeed` | `string` | 否 |  |
| `keyframeUrl` | `string` | 否 |  |
| `visionFailed` | `boolean` | 否 |  |

### `ReportSplitRecordOut`

单镜头重新拆解记录：原镜头按断点拆成哪些新镜头。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `parentShotId` | `string` | 否 |  |
| `parentIndex` | `number` | 否 |  |
| `shotIds` | `string[]` | 否 |  |
| `breakpoints` | `number[]` | 否 |  |

### `ReportTagUpdateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `videoTags` | `VideoTagSelectionIn[] \| null` | 否 |  |
| `shotFunctionTags` | `ShotFunctionTagsIn[] \| null` | 否 |  |
| `segmentTags` | `SegmentTagIn[] \| null` | 否 |  |

### `ReportTranscriptLineOut`

逐句台词行（带说话人/声线标注，可在报告页人工修改）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `startSec` | `number` | 否 |  |
| `endSec` | `number` | 否 |  |
| `original` | `string` | 否 |  |
| `zh` | `string` | 否 |  |
| `speaker` | `string` | 否 |  |
| `voice` | `string` | 否 |  |
| `speakerLabel` | `string` | 否 |  |

### `ResetPasswordIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `newPassword` | `string` | 是 | 管理员设置的新密码；至少 10 位，不能是纯数字 |

### `ReviewAlignOptionOut`

一个可选的指标：键（调 /dimension 用）与展示名。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `key` | `string` | 是 |  |
| `label` | `string` | 是 |  |

### `ReviewAlignmentOut`

一个维度 + 它允许对齐的指标。

必须带**指标键**：像「手法·中段」的指标从不进 findings，前端只能从这里拿到
`metric` 参数，否则拼不出 /review/dimension 的请求。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `key` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `metrics` | `ReviewAlignOptionOut[]` | 否 |  |

### `ReviewChecklistOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `caseValid` | `boolean` | 否 |  |
| `originalOk` | `boolean` | 否 |  |
| `frameworkMatch` | `boolean` | 否 |  |
| `audienceMatch` | `boolean` | 否 |  |
| `hook3s` | `boolean` | 否 |  |
| `ctaProduct` | `boolean` | 否 |  |

### `ReviewChecklistPatchIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `caseValid` | `boolean \| null` | 否 |  |
| `originalOk` | `boolean \| null` | 否 |  |
| `frameworkMatch` | `boolean \| null` | 否 |  |
| `audienceMatch` | `boolean \| null` | 否 |  |
| `hook3s` | `boolean \| null` | 否 |  |
| `ctaProduct` | `boolean \| null` | 否 |  |

### `ReviewCommentIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `segmentKey` | `string` | 否 |  |
| `field` | `"voiceover" \| "visual" \| "subtitle" \| "case" \| "framework"` | 是 |  |
| `issue` | `string` | 是 |  |
| `suggestion` | `string` | 否 |  |

### `ReviewCommentOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `reviewId` | `string` | 否 |  |
| `versionId` | `string` | 否 |  |
| `segmentKey` | `string` | 否 |  |
| `field` | `string` | 否 |  |
| `issue` | `string` | 否 |  |
| `suggestion` | `string` | 否 |  |
| `authorId` | `string` | 否 |  |
| `authorName` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |

### `ReviewDailyPointOut`

单片逐日：消耗与前 3 秒留存。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `statDate` | `string` | 是 |  |
| `cost` | `number` | 否 |  |
| `pay` | `number` | 否 |  |
| `roi` | `number \| null` | 否 |  |
| `plays` | `number` | 否 |  |
| `rate3s` | `number \| null` | 否 |  |

### `ReviewDecisionIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `decision` | `"approved" \| "returned"` | 是 |  |
| `summaryNote` | `string` | 否 |  |

### `ReviewDimensionOut`

一个维度 × 一个指标的全部取值。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `dimension` | `string` | 是 |  |
| `dimensionName` | `string` | 是 |  |
| `metric` | `string` | 是 |  |
| `metricName` | `string` | 是 |  |
| `startDate` | `string` | 是 |  |
| `endDate` | `string` | 是 |  |
| `minCost` | `number` | 是 |  |
| `poolN` | `number` | 否 |  |
| `poolCost` | `number` | 否 |  |
| `base` | `number \| null` | 否 |  |
| `terms` | `ReviewTermOut[]` | 否 |  |

### `ReviewExperimentCreateIn`

新建一条实验建议。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `title` | `string` | 是 |  |
| `hypothesis` | `string` | 否 |  |
| `sourceDimension` | `string` | 否 |  |
| `sourceTerm` | `string` | 否 |  |
| `sourceMetric` | `string` | 否 |  |
| `sourceLift` | `number \| null` | 否 |  |
| `owner` | `string` | 否 |  |
| `itemIds` | `string[]` | 否 |  |

### `ReviewExperimentItemOut`

实验关联的成片引用。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |

### `ReviewExperimentOut`

内容实验台账一条：建议 → 采纳 → 结果。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `title` | `string` | 是 |  |
| `hypothesis` | `string` | 否 |  |
| `status` | `string` | 是 |  |
| `owner` | `string` | 否 |  |
| `sourceDimension` | `string` | 否 |  |
| `sourceDimensionName` | `string` | 否 |  |
| `sourceTerm` | `string` | 否 |  |
| `sourceMetric` | `string` | 否 |  |
| `sourceMetricName` | `string` | 否 |  |
| `sourceLift` | `number \| null` | 否 |  |
| `adoptedAt` | `string \| null` | 否 |  |
| `resultNote` | `string` | 否 |  |
| `createdBy` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |
| `items` | `ReviewExperimentItemOut[]` | 否 |  |
| `result` | `ReviewExperimentResultOut` | 否 |  |

### `ReviewExperimentResultOut`

关联成片在日期区间内的聚合表现（口径与复盘一致）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `n` | `number` | 否 |  |
| `cost` | `number` | 否 |  |
| `metrics` | `Record<string, number \| null>` | 否 |  |

### `ReviewExperimentUpdateIn`

修改实验：只传要改的字段（itemIds 传了就整体替换关联成片）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `title` | `string \| null` | 否 |  |
| `hypothesis` | `string \| null` | 否 |  |
| `status` | `string \| null` | 否 |  |
| `owner` | `string \| null` | 否 |  |
| `resultNote` | `string \| null` | 否 |  |
| `itemIds` | `string[] \| null` | 否 |  |

### `ReviewFunnelStepOut`

漏斗一环：绝对量 + 相对上一环的留存。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `key` | `string` | 是 |  |
| `label` | `string` | 是 |  |
| `value` | `number` | 否 |  |
| `keepRate` | `number \| null` | 否 |  |

### `ReviewGatesOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `caseVideo` | `boolean` | 否 |  |
| `framework` | `boolean` | 否 |  |
| `script` | `boolean` | 否 |  |

### `ReviewGatesPatchIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `caseVideo` | `boolean \| null` | 否 |  |
| `framework` | `boolean \| null` | 否 |  |
| `script` | `boolean \| null` | 否 |  |

### `ReviewItemOut`

单片诊断：漏斗 + 段落时间轴 + 逐日 + 内容特征。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `itemId` | `string` | 是 |  |
| `yytVideoId` | `string` | 否 |  |
| `videoName` | `string` | 否 |  |
| `reportId` | `string` | 否 |  |
| `templateRevision` | `number` | 否 |  |
| `durationSec` | `number` | 否 |  |
| `teamName` | `string` | 否 |  |
| `groupName` | `string` | 否 |  |
| `authorName` | `string` | 否 |  |
| `cate2` | `string` | 否 |  |
| `cate3` | `string` | 否 |  |
| `launchStatusText` | `string` | 否 |  |
| `tags` | `string[][]` | 否 |  |
| `formTags` | `string[]` | 否 |  |
| `openTags` | `string[]` | 否 |  |
| `midTags` | `string[]` | 否 |  |
| `endTags` | `string[]` | 否 |  |
| `contentDirection` | `string` | 否 |  |
| `hook5s` | `string` | 否 |  |
| `shotCount` | `number` | 否 |  |
| `first3ShotCount` | `number` | 否 |  |
| `avgShotSec` | `number` | 否 |  |
| `cost` | `number` | 否 |  |
| `pay` | `number` | 否 |  |
| `roi` | `number \| null` | 否 |  |
| `funnel` | `ReviewFunnelStepOut[]` | 否 |  |
| `segments` | `ReviewSegmentOut[]` | 否 |  |
| `daily` | `ReviewDailyPointOut[]` | 否 |  |

### `ReviewItemRefOut`

成片引用：id 用于调单片诊断，name 是可读的成片名（内容人认得出）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |

### `ReviewOrderCountsOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `total` | `number` | 否 |  |
| `pending` | `number` | 否 |  |
| `recheck` | `number` | 否 |  |
| `returned` | `number` | 否 |  |
| `approved` | `number` | 否 |  |

### `ReviewOrderDetailOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `code` | `string` | 是 |  |
| `scriptId` | `string` | 是 |  |
| `scriptTitle` | `string` | 否 |  |
| `versionId` | `string` | 是 |  |
| `versionNo` | `number` | 否 |  |
| `qId` | `string` | 否 |  |
| `qCode` | `string` | 否 |  |
| `frameworkCode` | `string` | 否 |  |
| `roundNo` | `number` | 否 |  |
| `status` | `string` | 否 |  |
| `assigneeId` | `string` | 否 |  |
| `assigneeName` | `string` | 否 |  |
| `submittedBy` | `string` | 否 |  |
| `submittedByName` | `string` | 否 |  |
| `submittedAt` | `string \| null` | 否 |  |
| `firstOpenedAt` | `string \| null` | 否 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `summaryNote` | `string` | 否 |  |
| `commentCount` | `number` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |
| `gates` | `ReviewGatesOut` | 否 |  |
| `checklist` | `ReviewChecklistOut` | 否 |  |
| `version` | `ContentScriptVersionOut \| null` | 否 |  |
| `comments` | `ReviewCommentOut[]` | 否 |  |
| `history` | `ReviewOrderSummaryOut[]` | 否 |  |

### `ReviewOrderGatesUpdateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `gates` | `ReviewGatesPatchIn \| null` | 否 |  |
| `checklist` | `ReviewChecklistPatchIn \| null` | 否 |  |

### `ReviewOrderListOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `ReviewOrderSummaryOut[]` | 否 |  |
| `total` | `number` | 否 |  |
| `page` | `number` | 否 |  |
| `pageSize` | `number` | 否 |  |
| `counts` | `ReviewOrderCountsOut` | 否 |  |

### `ReviewOrderSummaryOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `code` | `string` | 是 |  |
| `scriptId` | `string` | 是 |  |
| `scriptTitle` | `string` | 否 |  |
| `versionId` | `string` | 是 |  |
| `versionNo` | `number` | 否 |  |
| `qId` | `string` | 否 |  |
| `qCode` | `string` | 否 |  |
| `frameworkCode` | `string` | 否 |  |
| `roundNo` | `number` | 否 |  |
| `status` | `string` | 否 |  |
| `assigneeId` | `string` | 否 |  |
| `assigneeName` | `string` | 否 |  |
| `submittedBy` | `string` | 否 |  |
| `submittedByName` | `string` | 否 |  |
| `submittedAt` | `string \| null` | 否 |  |
| `firstOpenedAt` | `string \| null` | 否 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `summaryNote` | `string` | 否 |  |
| `commentCount` | `number` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |

### `ReviewOverviewOut`

概览：池基线 + 显著结论（只含置信区间不含 1.0 的）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `pool` | `ReviewPoolOut` | 是 |  |
| `findings` | `ReviewTermOut[]` | 否 |  |
| `findingDimensions` | `string[]` | 否 |  |
| `alignment` | `ReviewAlignmentOut[]` | 否 |  |
| `notices` | `string[]` | 否 |  |

### `ReviewPoolOut`

复盘池基线：区间、门槛、样本量与各指标加权值。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `startDate` | `string` | 是 |  |
| `endDate` | `string` | 是 |  |
| `minCost` | `number` | 是 |  |
| `n` | `number` | 否 |  |
| `cost` | `number` | 否 |  |
| `metrics` | `Record<string, number \| null>` | 否 |  |

### `ReviewSegmentOut`

段落时间轴一段。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `label` | `string` | 是 |  |
| `stage` | `string` | 否 |  |
| `startSec` | `number` | 否 |  |
| `endSec` | `number` | 否 |  |

### `ReviewTermOut`

某个维度取值在一个指标上的表现。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `term` | `string` | 是 |  |
| `dimension` | `string` | 否 |  |
| `dimensionName` | `string` | 否 |  |
| `metric` | `string` | 否 |  |
| `metricName` | `string` | 否 |  |
| `n` | `number` | 否 |  |
| `cost` | `number` | 否 |  |
| `value` | `number \| null` | 否 |  |
| `base` | `number \| null` | 否 |  |
| `lift` | `number \| null` | 否 |  |
| `ciLow` | `number \| null` | 否 |  |
| `ciHigh` | `number \| null` | 否 |  |
| `significant` | `boolean` | 否 |  |
| `consistentSlices` | `number` | 否 |  |
| `totalSlices` | `number` | 否 |  |
| `weeklyLift` | `number[]` | 否 |  |
| `items` | `ReviewItemRefOut[]` | 否 |  |

### `RevokedSessionsOut`

吊销会话的结果。两个「踢下线」类接口都返回这个形状。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `revoked` | `number` | 是 | 本次吊销的会话数；已经失效的会话不计入 |

### `RewriteDebugIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `templateKey` | `string` | 是 |  |
| `version` | `number \| null` | 否 |  |
| `model` | `string` | 否 |  |
| `fallbackModel` | `string` | 否 |  |
| `systemPrompt` | `string` | 是 |  |
| `temperature` | `number` | 否 |  |
| `maxTokens` | `number \| null` | 否 |  |
| `extraParams` | `Record<string, unknown>` | 否 |  |
| `callTimeoutSec` | `number` | 否 |  |
| `totalBudgetSec` | `number` | 否 |  |

### `RewriteDebugOptionsOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `templates` | `DebugTemplateOut[]` | 否 |  |
| `defaultSystemPrompt` | `string` | 是 |  |
| `defaultTemperature` | `number` | 是 |  |
| `maxSourceChars` | `number` | 是 |  |
| `currentSettings` | `RandomRewriteSettingsOut` | 是 |  |
| `customized` | `boolean` | 否 |  |

### `RewriteDebugOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `ok` | `boolean` | 是 |  |
| `error` | `string` | 否 |  |
| `requestedModel` | `string` | 否 |  |
| `systemPrompt` | `string` | 是 |  |
| `userPayload` | `string` | 是 |  |
| `requestParams` | `Record<string, unknown>` | 否 |  |
| `rawOutput` | `string` | 否 |  |
| `rewrittenTexts` | `Record<string, string>` | 否 |  |
| `finalPrompt` | `string` | 否 |  |
| `referenceLibraryIds` | `string[]` | 否 |  |
| `textLibraryIds` | `string[]` | 否 |  |
| `compiledParams` | `Record<string, unknown>` | 否 |  |
| `promptLength` | `number` | 否 |  |
| `promptLimit` | `number` | 否 |  |
| `capability` | `string` | 否 |  |
| `llmModel` | `string` | 否 |  |
| `llmPlatformModel` | `string` | 否 |  |
| `finishReason` | `string` | 否 |  |
| `usage` | `RewriteDebugUsageOut` | 否 |  |
| `latencyMs` | `number` | 否 |  |
| `syntheticSlots` | `string[]` | 否 |  |

### `RewriteDebugUsageOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `promptTokens` | `number` | 否 |  |
| `completionTokens` | `number` | 否 |  |
| `totalTokens` | `number` | 否 |  |

### `RoleBriefOut`

用户出参里内嵌的角色摘要。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 角色 ID |
| `code` | `string` | 是 | 角色标识，如 `editor` |
| `name` | `string` | 是 | 角色名称 |
| `isSuperuser` | `boolean` | 否 | 是否超级管理员角色（权限展开为 `*`） |

### `RoleCreateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `code` | `string` | 是 | 角色标识，唯一且不可改 |
| `name` | `string` | 是 | 角色名称 |
| `description` | `string` | 否 | 角色说明 |
| `permissions` | `string[]` | 否 | 权限码列表 |
| `isSuperuser` | `boolean` | 否 | 仅超级管理员可设置 |

### `RoleLayerOut`

分层权限明细里的一段：这条权限来自哪个角色。

`roles` 那份合并集合说不清「是哪个角色给的」，而「去哪撤」正需要这个 ——
所以额外给一份按角色拆开的明细。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 角色 ID |
| `code` | `string` | 是 | 角色标识 |
| `name` | `string` | 是 | 角色名称 |
| `permissions` | `string[]` | 否 | 该角色授予的权限码 |
| `userCount` | `number` | 否 | 除本人外还挂着这个角色的人数（影响面） |

### `RoleOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 角色 ID |
| `code` | `string` | 是 | 角色标识，唯一；内置角色不可改 |
| `name` | `string` | 是 | 角色名称 |
| `description` | `string` | 否 | 角色说明 |
| `isSuperuser` | `boolean` | 否 | 持有即展开为 `*`，拥有全部权限 |
| `isBuiltin` | `boolean` | 否 | 内置角色：不可删除 |
| `sortOrder` | `number` | 否 | 排序值，小的在前 |
| `createdAt` | `string` | 是 | 创建时间（UTC） |
| `permissions` | `string[]` | 否 | 角色拥有的权限码 |
| `userCount` | `number` | 否 | 使用该角色的用户数 |
| `orphanedPermissions` | `string[]` | 否 | 已失效的权限码（权限点被删或改名后残留） |

### `RolePermissionsIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `permissions` | `string[]` | 否 | 整组替换；出现未登记的权限码会被拒绝 |

### `RoleUpdateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string \| null` | 否 | 角色名称 |
| `description` | `string \| null` | 否 | 角色说明 |
| `isSuperuser` | `boolean \| null` | 否 | 仅超级管理员可设置 |

### `RuntimeCheckOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 是 |  |
| `ok` | `boolean` | 是 |  |
| `detail` | `string` | 是 |  |
| `required` | `boolean` | 否 |  |

### `SaveProviderIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 是 |  |
| `baseUrl` | `string` | 是 |  |
| `apiKey` | `string` | 否 |  |
| `models` | `LlmModelOut[]` | 否 |  |

### `ScriptBodyIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `title` | `string` | 否 |  |
| `summary` | `string` | 否 |  |
| `shots` | `ScriptShotIn[]` | 否 |  |
| `videoPrompt` | `string` | 否 |  |
| `referenceSlots` | `ScriptReferenceSlotIn[]` | 否 |  |
| `qualityIssues` | `string[]` | 否 |  |

### `ScriptBriefIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `productName` | `string` | 否 |  |
| `sellingPoints` | `string` | 否 |  |
| `audience` | `string` | 否 |  |
| `extra` | `string` | 否 |  |
| `durationSec` | `number` | 否 |  |
| `shotIndices` | `number[]` | 否 | 复刻的连续镜头序号（1 起） |
| `shotIds` | `string[]` | 否 | 复刻的镜头稳定编号 |
| `insightNotes` | `string[]` | 否 |  |

### `ScriptReferenceSlotIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `index` | `number` | 否 |  |
| `role` | `string` | 否 |  |
| `note` | `string` | 否 |  |

### `ScriptShotDialogueIn`

脚本分镜的一句台词及说话人标签（供下游提示词逐句归属）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `speaker` | `string` | 否 |  |
| `text` | `string` | 否 |  |

### `ScriptShotIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `index` | `number` | 否 |  |
| `durationSec` | `number` | 否 |  |
| `voiceover` | `string` | 否 |  |
| `visualPrompt` | `string` | 否 |  |
| `speaker` | `string` | 否 |  |
| `dialogue` | `ScriptShotDialogueIn[]` | 否 |  |

### `SegmentTagIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `segmentIndex` | `number` | 是 |  |
| `tagId` | `string \| null` | 否 |  |

### `SessionOut`

一条登录会话。前端「我的登录设备」列表用它。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 会话 ID，踢下线时用它 |
| `userAgent` | `string` | 否 | 登录时的 UA，未记录为空串 |
| `ip` | `string` | 否 | 登录时的来源 IP |
| `lastSeenAt` | `string \| null` | 否 | 最近一次续期时间，从未续期为 null |
| `expiresAt` | `string` | 是 | 刷新令牌到期时间（UTC） |
| `createdAt` | `string` | 是 | 登录时间（UTC） |
| `current` | `boolean` | 否 | 是否是发起本次请求的会话；前端据此标「本机」 |

### `SetPurposeIn`

设置资产用途：空串 = 普通素材，`case` = 模板库的展示案例。

单独一个接口而不是塞进 `AssetPatchIn`：改名是日常操作，改用途会**改变这条
素材的可见范围**（案例对所有人可读）与它出现的位置（进案例池、退出个人库），
混在一起会让「只想改个错别字」的请求顺手把素材推出自己的库。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `purpose` | `string` | 否 |  |
| `expectedVersion` | `number \| null` | 否 |  |

### `ShareAction`（枚举）

取值：`share`、`revoke`

### `ShareDecisionIn`

审批 / 驳回 / 撤回申请单。`note` 会进申请单与审计。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `note` | `string` | 否 |  |
| `expectedVersion` | `number \| null` | 否 |  |

### `ShareHistoryItem`

可见性变更的一条记录。`reason` 是撤销申请里填的理由，审核人当时看的就是它。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `action` | `ShareAction` | 是 |  |
| `target` | `ShareTarget` | 是 |  |
| `groupId` | `string` | 否 |  |
| `groupName` | `string` | 否 |  |
| `status` | `string` | 是 |  |
| `applicantId` | `string` | 是 |  |
| `applicantName` | `string \| null` | 否 |  |
| `reviewerId` | `string \| null` | 否 |  |
| `reviewerName` | `string \| null` | 否 |  |
| `reason` | `string` | 否 |  |
| `note` | `string` | 否 |  |
| `decidedAt` | `string \| null` | 否 |  |
| `createdAt` | `string` | 是 |  |

### `ShareRequestIn`

发起共享或撤销共享。

`action=revoke` 必须带 `reason`：撤销会让正在用这个素材的同事突然拿不到文件，
理由要留在申请单里（设计 §3.5）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `assetId` | `string` | 是 |  |
| `action` | `ShareAction` | 否 |  |
| `target` | `ShareTarget` | 否 |  |
| `groupId` | `string` | 否 |  |
| `reason` | `string` | 否 |  |
| `expectedVersion` | `number \| null` | 否 |  |

### `ShareRequestOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `assetId` | `string` | 是 |  |
| `assetName` | `string` | 否 |  |
| `assetDeleted` | `boolean` | 否 |  |
| `stateVersion` | `number` | 否 |  |
| `requestStateVersion` | `number` | 否 |  |
| `applicantId` | `string` | 是 |  |
| `applicantName` | `string \| null` | 否 |  |
| `action` | `ShareAction` | 是 |  |
| `target` | `ShareTarget` | 是 |  |
| `groupId` | `string` | 否 |  |
| `groupName` | `string \| null` | 否 |  |
| `status` | `string` | 是 |  |
| `reviewerId` | `string \| null` | 否 |  |
| `note` | `string` | 否 |  |
| `reason` | `string` | 否 |  |
| `decidedAt` | `string \| null` | 否 |  |
| `createdAt` | `string` | 是 |  |

### `ShareTarget`（枚举）

取值：`group`、`team`

### `ShotFunctionTagsIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `shotIndex` | `number` | 是 |  |
| `tagIds` | `string[]` | 否 |  |

### `SpecCompileIn`

填表结果：`{slotKey: [assetId…]}`。

槽位按用户挑选顺序传素材 id。`version` 为空表示用当前发布版本。

**没有 `promptOverride`**（2026-11-14 起）：模板库不改整段文字。需要可变内容
的地方在模板里放 `text` 槽位 —— 填表时选一份文案，`compile` 把它排在
`{{Text N}}` 的第 N 位，执行层按 `textLibraryIds` 注入正文。这个入口曾经存在
（改写"可编辑段"），与"提示词只有一段"冲突，一并删掉。

但**单个可选槽位的「未选时文案」可以改**（`slot_text_overrides`，2026-11-21）：
那段话本来就是「这一格空着时说什么」，作者写的是通用版本，使用者知道得更具体。
改的是插入点里的那一段，不是提示词的骨架 —— 与上面删掉的那个入口不是一回事。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `version` | `number \| null` | 否 |  |
| `model` | `string \| null` | 否 |  |
| `slotValues` | `Record<string, string[]>` | 否 |  |
| `frameSelections` | `Record<string, string>` | 否 |  |
| `useRandomPrompt` | `boolean` | 否 |  |
| `slotTextOverrides` | `Record<string, string>` | 否 |  |
| `paramOverrides` | `Record<string, unknown>` | 否 |  |

### `SpecCompileOut`

编译结果（模板层）。

**不是**任何端点的请求体：`/tasks` 的时长与画幅是顶层字段、不接受自由
`params`。摊平由提交方按目标端点做（模板库页面对照生成的 `CreateTaskIn` 类型），
这里刻意不假设端点，否则换端点就要改编译规则。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `version` | `number` | 是 |  |
| `model` | `string` | 是 |  |
| `prompt` | `string` | 是 |  |
| `params` | `Record<string, unknown>` | 是 |  |
| `referenceLibraryIds` | `string[]` | 否 |  |
| `textLibraryIds` | `string[]` | 否 |  |
| `frameReferenceIds` | `string[]` | 否 |  |
| `slots` | `CompiledSlotOut[]` | 否 |  |

### `SpecDateField`（枚举）

取值：`updatedAt`、`firstPublishedAt`

### `SpecFrameIn`

帧插槽元数据：从 `videoSlotKey` 视频的 `timeSec` 截帧，
按 `targetSlotKeys` 顺序用参考图槽位替换元素。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `videoSlotKey` | `string` | 是 |  |
| `timeSec` | `number` | 是 |  |
| `targetSlotKeys` | `string[]` | 是 |  |
| `prompt` | `string` | 是 |  |

### `SpecGroupIn`

封装容器的名字：`key` 对应槽位上的 `group`，`label` 是作者起的名字。

**不在这里校验「key 必须真的有成员」**：草稿阶段作者把成员挪走了、容器名
还留着，是编辑中的正常状态；发布时它只是写不进任何一行（没有成员就没有行），
不会变成坏数据。反过来强校验会挡住「先建容器、再加槽位」这个正常顺序。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `key` | `string` | 是 |  |
| `label` | `string` | 否 |  |

### `SpecLimitsOut`

编辑页要显示的**上限**。

这些数是后端的常量（`core/template_spec/models.py`），前端以前各抄一份
常量 + 一条「对着 openapi 读一遍」的漂移守卫。改成从接口取之后，
只有一处真值 —— 调上限只改后端。

两个数说的是不同的事，别混：

- `promptMax`：**存草稿**的上限（20000）。草稿允许很长，写一半也能存。
- `promptExecutionLimit`：**能不能发布**的上限（7000），按**原文字数**比。

编辑页显示的是后者：它是真正会拦住作者的那个数。注意它只是**下限保证** ——
槽位文案展开之后还可能更长，那一步的判据在编译期（`compile` 按展开后的
成品长度再比一次）。引用本身只有单个写法（`{{Mixed N}}`），没有整组展开。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `promptMax` | `number` | 否 |  |
| `promptExecutionLimit` | `number` | 否 |  |
| `imagePromptExecutionLimit` | `number` | 否 |  |

### `SpecPublishOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `version` | `number` | 是 |  |
| `spec` | `TemplateSpecOut` | 是 |  |

### `SpecSlotIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `key` | `string` | 是 |  |
| `type` | `"image" \| "video" \| "audio" \| "text"` | 是 |  |
| `binding` | `"fixed" \| "user"` | 否 |  |
| `refMode` | `"mixed" \| "attachment"` | 否 |  |
| `group` | `string` | 否 |  |
| `minCount` | `number` | 否 |  |
| `maxCount` | `number` | 否 |  |
| `label` | `string` | 否 |  |
| `assetId` | `string \| null` | 否 |  |
| `filledText` | `string` | 否 |  |
| `emptyText` | `string` | 否 |  |
| `emptyTextFromAnchor` | `boolean` | 否 |  |
| `tagIds` | `string[]` | 否 |  |
| `position` | `number` | 否 |  |
| `frame` | `SpecFrameIn \| null` | 否 |  |

### `SpecSlotOut`

槽位出参：与入参同形。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `key` | `string` | 是 |  |
| `type` | `"image" \| "video" \| "audio" \| "text"` | 是 |  |
| `binding` | `"fixed" \| "user"` | 否 |  |
| `refMode` | `"mixed" \| "attachment"` | 否 |  |
| `group` | `string` | 否 |  |
| `minCount` | `number` | 否 |  |
| `maxCount` | `number` | 否 |  |
| `label` | `string` | 否 |  |
| `assetId` | `string \| null` | 否 |  |
| `filledText` | `string` | 否 |  |
| `emptyText` | `string` | 否 |  |
| `emptyTextFromAnchor` | `boolean` | 否 |  |
| `tagIds` | `string[]` | 否 |  |
| `position` | `number` | 否 |  |
| `frame` | `SpecFrameIn \| null` | 否 |  |

### `SpecSort`（枚举）

取值：`-updatedAt`、`updatedAt`、`-firstPublishedAt`、`firstPublishedAt`

### `SpecTagsIn`

给一个模板打标签：交回**完整** id 数组（空数组 = 清空）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `tagIds` | `string[]` | 否 |  |

### `SpecValidateOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `valid` | `boolean` | 否 |  |
| `fingerprint` | `string` | 是 |  |

### `SpecVersionOut`

一次发布快照。`slots` 的顺序就是编号顺序（`position` 升序返回）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `version` | `number` | 是 |  |
| `model` | `string` | 是 |  |
| `allowedModels` | `string[]` | 否 |  |
| `params` | `Record<string, unknown>` | 是 |  |
| `prompt` | `string` | 是 |  |
| `randomPrompt` | `string` | 否 |  |
| `demoAssetId` | `string \| null` | 否 |  |
| `slots` | `SpecSlotOut[]` | 是 |  |
| `groups` | `SpecGroupIn[]` | 否 |  |
| `frameCandidateCount` | `number` | 否 |  |
| `frameImageModel` | `string` | 否 |  |
| `fingerprint` | `string` | 否 |  |
| `publishedBy` | `string` | 否 |  |
| `publishedAt` | `string \| null` | 否 |  |

### `StoryboardListOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `StoryboardOut[]` | 否 |  |
| `total` | `number` | 否 |  |

### `StoryboardOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `description` | `string` | 是 |  |
| `shotCount` | `number` | 是 |  |
| `durationSec` | `number` | 是 |  |
| `aspectRatio` | `AspectRatio` | 是 |  |
| `coverUrl` | `string` | 是 |  |
| `createdAt` | `string` | 是 |  |

### `StructureSegmentOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `index` | `number` | 是 |  |
| `startSec` | `number` | 是 |  |
| `endSec` | `number` | 是 |  |
| `tagId` | `string \| null` | 否 |  |
| `label` | `string` | 否 |  |
| `stage` | `"opening" \| "middle" \| "ending" \| null` | 否 |  |

### `SubmitIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `model` | `string` | 是 |  |
| `prompt` | `string` | 是 |  |
| `name` | `string` | 否 |  |
| `params` | `Record<string, unknown>` | 否 |  |
| `referenceUrls` | `string[]` | 否 |  |
| `source` | `string` | 否 |  |

### `TagDimensionOut`

一个一级维度及其下的二级取值。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `values` | `TagValueOut[]` | 否 |  |

### `TagDimensionsIn`

要启用的一级标签 id。空列表 = 不过滤（卡片显示素材上的全部标签）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `dimensionIds` | `string[]` | 否 |  |

### `TagDimensionsOut`

任务中心卡片显示哪些标签（按一级维度配置）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `configured` | `string[]` | 否 | 已启用的一级标签 id |
| `dimensions` | `TagDimensionOut[]` | 否 | 词表里的一级标签（可选清单） |
| `source` | `string` | 否 | 配置来源 |
| `editable` | `boolean` | 否 | 是否可以在页面上改 |

### `TagGroupOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `tags` | `TagOptionOut[]` | 否 |  |

### `TagGroupWithTagsOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `purpose` | `"structure" \| "video" \| "shot"` | 是 |  |
| `selectionMode` | `"single" \| "multi"` | 否 |  |
| `aiSelectable` | `boolean` | 否 |  |
| `sortOrder` | `number` | 否 |  |
| `tags` | `TeardownTagOut[]` | 否 |  |

### `TagOptionOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |

### `TagOut`

词表里的一条模板标签（平铺，两级：`parentId` 空 = 一级维度）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `parentId` | `string \| null` | 否 |  |
| `parentName` | `string \| null` | 否 |  |
| `depth` | `number` | 否 |  |
| `specCount` | `number` | 否 |  |

### `TagRefOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `tagId` | `string` | 是 |  |
| `name` | `string` | 是 |  |

### `TagValueOut`

一个二级取值（「产品 / 3030」里的「3030」）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |

### `TaskCostOut`

一次生成的花费。

`amountFen` 是**整数分**，为空表示「不知道花了多少」——不是 0。
供应商明确上报 0 元时照抄 `settled + 0`，前端显示 `¥0.00`；无论免费供应商
还是付费供应商，0 元都只有这一种展示，不改写成 `free`。`free` 只留给
「免费队列且没有净额（无记录或金额为空）」：免费队列真留下 0 或正数净额时
同样照抄端口（0 元 / 异常扣费都要看得见）。付费队列扣过又全额退回时净额为 0，
但 `refundedFen` 保留退款记录，也不显示成免费。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `amountFen` | `number \| null` | 否 | 净花费（整数分）；null = 未知，不是 0 |
| `state` | `"settled" \| "estimate" \| "unknown" \| "free"` | 否 | settled 已结算 / estimate 仅预估 / unknown 无数据 / free 免费队列（未花钱） |
| `kind` | `"money" \| "credits" \| null` | 否 | 计费单位：money 现金 / credits 积分；未知为 null |
| `converted` | `boolean` | 否 | 金额是否由积分按比例换算得出（换算过就有误差） |
| `refundedFen` | `number` | 否 | 已退回的积分/金额（整数分），无退款为 0 |
| `occurredAt` | `string \| null` | 否 | 花费发生的时刻（UTC）；未知为 null |

### `TaskFeedItem`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `key` | `string` | 是 | 带来源前缀的唯一键，不是上游任务 ID |
| `id` | `string` | 是 | 原始任务或生图记录 ID |
| `source` | `"video" \| "image"` | 是 | 任务来源 |
| `title` | `string` | 是 | 展示标题 |
| `status` | `string` | 是 | 原始状态，保留各链路的精确状态 |
| `group` | `"all" \| "queued" \| "running" \| "completed" \| "failed" \| "attention" \| "cancelled"` | 是 | 统一筛选分组；running 包含排队 |
| `createdAt` | `string` | 是 | 创建时间 |
| `progress` | `number` | 否 | 生成进度 |
| `sourceName` | `string` | 否 | 来源名称（当前两路都留空） |
| `outputUrl` | `string \| null` | 否 | 成片 / 成图地址，两路都已按当前存储驱动现签；没有产物时为 null |
| `errorMessage` | `string \| null` | 否 | 失败或需处理原因 |
| `detailUrl` | `string \| null` | 否 | 来源页面的深链接 |
| `cost` | `TaskCostOut` | 否 | 这条任务的花费（视频与生图都有）；没有计费数据时 `state` 为 unknown。供应商上报 0 元是 settled + ¥0.00；`free` 只表示免费队列 |
| `video` | `modules__task__schema__TaskOut \| null` | 否 | 通用视频任务数据；其他来源为 null |
| `image` | `ImageFeedItem \| null` | 否 | 生图任务数据；其他来源为 null |

### `TaskFeedOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `TaskFeedItem[]` | 否 |  |
| `total` | `number` | 否 |  |
| `page` | `number` | 否 |  |
| `pageSize` | `number` | 否 |  |
| `stats` | `TaskFeedStats` | 否 | 状态页签统计；传 tagId 时只统计匹配标签的视频任务 |
| `canReadAll` | `boolean` | 否 | 可否查看他人的通用任务 |
| `warnings` | `string[]` | 否 | 部分来源不可用时的提示 |

### `TaskFeedStats`

状态页签统计；传 tagId 时只统计匹配的视频任务（生图不参与）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `all` | `number` | 否 | 总数 |
| `running` | `number` | 否 | 正在执行，包含排队 |
| `completed` | `number` | 否 | 生成完成，不代表人工验收通过 |
| `failed` | `number` | 否 | 执行失败 |
| `attention` | `number` | 否 | 等待核对、免费额度、登录或人工处理 |
| `cancelled` | `number` | 否 | 已取消 |

### `TaskListOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `modules__task__schema__TaskOut[]` | 否 |  |
| `total` | `number` | 否 |  |
| `page` | `number` | 否 |  |
| `pageSize` | `number` | 否 |  |
| `stats` | `TaskStats` | 否 | 侧边栏角标用的分组计数 |
| `canReadAll` | `boolean` | 否 | 当前账号能否查看他人任务；false 时前端应收起「全部」选项 |

### `TaskOrderCreateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `title` | `string` | 是 | 任务单标题 |
| `description` | `string` | 否 | 说明 |
| `priority` | `"low" \| "normal" \| "high"` | 否 | 优先级 |
| `dueAt` | `string \| null` | 否 | 截止时间（UTC） |
| `steps` | `TaskOrderStepIn[]` | 是 | 步骤列表（按顺序执行） |

### `TaskOrderOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 任务单 ID |
| `title` | `string` | 是 | 标题 |
| `description` | `string` | 否 | 说明 |
| `status` | `"open" \| "completed" \| "cancelled"` | 否 | 状态 |
| `priority` | `"low" \| "normal" \| "high"` | 否 | 优先级 |
| `creatorId` | `string` | 是 | 发起人用户 ID |
| `assigneeId` | `string \| null` | 否 | 当前步骤执行人用户 ID |
| `reviewerId` | `string \| null` | 否 | 当前待审核人用户 ID |
| `dueAt` | `string \| null` | 否 | 截止时间 |
| `createdAt` | `string` | 是 | 创建时间（UTC） |
| `updatedAt` | `string` | 是 | 更新时间（UTC） |
| `steps` | `TaskOrderStepOut[]` | 否 | 步骤列表 |

### `TaskOrderReviewIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `approve` | `boolean` | 是 | true 通过 / false 驳回（退回执行人修改） |
| `note` | `string` | 否 | 审核意见 |

### `TaskOrderStepIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 是 | 步骤名（自由填写，如 写脚本 / 审核 / 剪辑） |
| `assigneeId` | `string \| null` | 否 | 执行人用户 ID |
| `reviewerId` | `string \| null` | 否 | 审核人用户 ID；不填则提交即完成该步骤 |

### `TaskOrderStepOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 步骤 ID |
| `seq` | `number` | 是 | 步骤序号（从 1 开始） |
| `name` | `string` | 是 | 步骤名 |
| `assigneeId` | `string \| null` | 否 | 执行人用户 ID |
| `reviewerId` | `string \| null` | 否 | 审核人用户 ID |
| `status` | `"pending" \| "in_progress" \| "waiting_review" \| "done" \| "cancelled"` | 否 | 步骤状态 |
| `reviewNote` | `string` | 否 | 最近一次审核意见 |
| `submittedAt` | `string \| null` | 否 | 提交审核时间 |
| `completedAt` | `string \| null` | 否 | 完成时间 |

### `TaskOrderStepUpdateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string \| null` | 否 | 步骤名 |
| `assigneeId` | `string \| null` | 否 | 执行人；显式传 null 清空，不传不改 |
| `reviewerId` | `string \| null` | 否 | 审核人；显式传 null 清空，不传不改 |

### `TaskOrderUpdateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `title` | `string \| null` | 否 | 标题 |
| `description` | `string \| null` | 否 | 说明 |
| `priority` | `"low" \| "normal" \| "high" \| null` | 否 | 优先级 |
| `dueAt` | `string \| null` | 否 | 截止时间；显式传 null 清空，不传不改 |

### `TaskReportOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `reqType` | `number` | 是 |  |
| `type` | `number` | 是 |  |
| `dateType` | `number` | 是 |  |
| `startDate` | `string` | 是 |  |
| `endDate` | `string` | 是 |  |
| `totals` | `TaskTotalsOut` | 否 |  |
| `rows` | `TaskRowOut[]` | 否 |  |
| `trend` | `TaskTrendPointOut[]` | 否 |  |
| `hasData` | `boolean` | 否 |  |

### `TaskRetryOut`

重试的结果：只描述「这一次动作」。

刻意**不**返回整份 `TaskOut`（R6-05）：`task:retry:any` 与 `task:read:all`
是两个独立开关，客服只需要「帮别人重跑一次」，不该顺带获得
「按 id 读任意失败任务的 prompt 与作者」这条读通道。
重试是一个动作，不是一次查询——前端拿到结果后刷新列表即可。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 任务 ID |
| `status` | `TaskStatus` | 是 | 重试后的状态，正常为 queued |
| `updatedAt` | `string` | 是 | 状态变更时间（UTC），即重新排队的时间 |

### `TaskRowOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `taskNum` | `number` | 否 |  |
| `orderNum` | `number` | 否 |  |
| `outNum` | `number` | 否 |  |
| `pendingNum` | `number` | 否 |  |
| `finishNum` | `number` | 否 |  |

### `TaskScope`（枚举）

取值：`mine`、`team`、`all`

### `TaskSort`（枚举）

取值：`createdAt_desc`、`createdAt_asc`、`title_asc`

### `TaskStateOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `stateTitle` | `string` | 是 |  |
| `videoNum` | `number` | 否 |  |
| `percentage` | `number \| null` | 否 |  |
| `backgroundColor` | `string \| null` | 否 |  |
| `fontColor` | `string \| null` | 否 |  |

### `TaskStatesOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `TaskStateOut[]` | 否 |  |

### `TaskStats`

各状态任务数：不受状态筛选影响，但受搜索/范围影响；传标签时只统计匹配任务。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `all` | `number` | 否 | 总数 |
| `queued` | `number` | 否 | 排队中 |
| `running` | `number` | 否 | 生成中 |
| `completed` | `number` | 否 | 已完成 |
| `failed` | `number` | 否 | 失败 |
| `cancelled` | `number` | 否 | 已取消 |

### `TaskStatus`（枚举）

取值：`queued`、`running`、`completed`、`failed`、`cancelled`

### `TaskStatusFilter`（枚举）

取值：`all`、`queued`、`running`、`completed`、`failed`、`cancelled`

### `TaskTagDimensionOut`

一个一级维度及其下**实际被用到**的取值。

`values` 为空表示孤立的一级：没有下级、本身就能直接当筛选值。
有下级的维度只作分组，自身不是可选值。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `values` | `TaskTagValueOut[]` | 否 |  |

### `TaskTagOptionsOut`

任务中心标签筛选的选项；只覆盖视频任务实际用到的标签。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `dimensions` | `TaskTagDimensionOut[]` | 否 |  |

### `TaskTagValueOut`

标签筛选的一个可取值（二级取值，或孤立的一级叶子）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |

### `TaskTotalsOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `taskNum` | `number` | 否 |  |
| `orderNum` | `number` | 否 |  |
| `outNum` | `number` | 否 |  |
| `pendingNum` | `number` | 否 |  |
| `finishNum` | `number` | 否 |  |
| `dimensionCount` | `number` | 否 |  |

### `TaskTrendPointOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `date` | `string` | 是 |  |
| `taskNum` | `number` | 否 |  |
| `orderNum` | `number` | 否 |  |
| `outNum` | `number` | 否 |  |
| `pendingNum` | `number` | 否 |  |
| `finishNum` | `number` | 否 |  |

### `TaskVariantOut`

一条派生任务（目前只有「去字幕版」）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 派生任务 ID |
| `status` | `TaskStatus` | 是 | 状态：queued / running / completed / failed |
| `progress` | `number` | 否 | 生成进度 0-100 |
| `outputUrl` | `string \| null` | 否 | 去字幕成片地址；未完成时为 null |
| `errorMessage` | `string \| null` | 否 | 失败原因，成功时为 null |

### `TeardownAdapterOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 是 |  |
| `version` | `string` | 否 |  |
| `kind` | `string` | 否 |  |
| `description` | `string` | 否 |  |
| `enabled` | `boolean` | 否 |  |
| `ready` | `boolean` | 否 |  |
| `reason` | `string` | 否 |  |
| `sha256` | `string` | 否 |  |
| `adminOnly` | `boolean` | 否 |  |
| `timeoutSec` | `number` | 否 |  |
| `memoryMb` | `number` | 否 |  |
| `maxOutputBytes` | `number` | 否 |  |

### `TeardownAdapterRunIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `base` | `Record<string, unknown>` | 否 |  |
| `input` | `Record<string, unknown>` | 否 |  |
| `expectedDigest` | `string` | 否 |  |

### `TeardownAdapterRunOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 是 |  |
| `kind` | `string` | 是 |  |
| `sha256` | `string` | 是 |  |
| `output` | `unknown` | 是 |  |

### `TeardownAdapterToggleIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `enabled` | `boolean` | 否 |  |

### `TeardownAgentAskIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `question` | `string` | 是 |  |

### `TeardownAgentCiteCardOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `key` | `string` | 否 |  |
| `marker` | `string` | 否 |  |
| `reportId` | `string` | 否 |  |
| `itemId` | `string` | 否 |  |
| `title` | `string` | 否 |  |
| `ownershipKind` | `string` | 否 |  |
| `fromShot` | `number \| null` | 否 |  |
| `toShot` | `number \| null` | 否 |  |
| `startSec` | `number` | 否 |  |
| `endSec` | `number` | 否 |  |
| `transcript` | `string` | 否 |  |
| `provenSellingPoints` | `string` | 否 |  |
| `onScreenText` | `string` | 否 |  |
| `reason` | `string` | 否 |  |

### `TeardownAgentInsightOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `threadId` | `string` | 否 |  |
| `messageId` | `string` | 否 |  |
| `title` | `string` | 否 |  |
| `content` | `string` | 否 |  |
| `cards` | `TeardownAgentCiteCardOut[]` | 否 |  |
| `scopeProductId` | `string` | 否 |  |
| `scopeCompetitorId` | `string` | 否 |  |
| `scopeOwnershipKind` | `string` | 否 |  |
| `scopeItemIds` | `string[]` | 否 |  |
| `model` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |

### `TeardownAgentMessageOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `threadId` | `string` | 是 |  |
| `turnIndex` | `number` | 否 |  |
| `question` | `string` | 否 |  |
| `answer` | `string` | 否 |  |
| `status` | `"running" \| "succeeded" \| "failed"` | 否 |  |
| `errorMessage` | `string` | 否 |  |
| `model` | `string` | 否 |  |
| `cards` | `TeardownAgentCiteCardOut[]` | 否 |  |
| `badCites` | `string[]` | 否 |  |
| `warnings` | `string[]` | 否 |  |
| `steps` | `TeardownAgentStepOut[]` | 否 |  |
| `llmCalls` | `number` | 否 |  |
| `usage` | `TeardownAgentUsageOut` | 否 |  |
| `durationMs` | `number` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `finishedAt` | `string \| null` | 否 |  |

### `TeardownAgentStepOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 否 |  |
| `label` | `string` | 否 |  |
| `argsBrief` | `string` | 否 |  |
| `state` | `string` | 否 |  |

### `TeardownAgentThreadCreateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `productId` | `string` | 否 |  |
| `competitorId` | `string` | 否 |  |
| `ownershipKind` | `string` | 否 |  |
| `itemIds` | `string[]` | 否 |  |
| `question` | `string` | 否 |  |

### `TeardownAgentThreadOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `title` | `string` | 否 |  |
| `scopeProductId` | `string` | 否 |  |
| `scopeCompetitorId` | `string` | 否 |  |
| `scopeOwnershipKind` | `string` | 否 |  |
| `scopeItemIds` | `string[]` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |
| `messages` | `TeardownAgentMessageOut[]` | 否 |  |

### `TeardownAgentThreadSummaryOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `title` | `string` | 否 |  |
| `scopeProductId` | `string` | 否 |  |
| `scopeCompetitorId` | `string` | 否 |  |
| `scopeOwnershipKind` | `string` | 否 |  |
| `scopeItemIds` | `string[]` | 否 |  |
| `turnCount` | `number` | 否 |  |
| `running` | `boolean` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |

### `TeardownAgentUsageOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `promptTokens` | `number` | 否 |  |
| `completionTokens` | `number` | 否 |  |
| `totalTokens` | `number` | 否 |  |

### `TeardownBatchClaimOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `batchId` | `string` | 是 |  |
| `videoId` | `string` | 是 |  |
| `title` | `string` | 否 |  |
| `lease` | `string` | 是 |  |
| `attempts` | `number` | 否 |  |
| `expiresIn` | `number` | 否 |  |
| `detailUrl` | `string` | 否 |  |
| `record` | `Record<string, unknown>` | 否 |  |

### `TeardownBatchDetailOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 否 |  |
| `source` | `string` | 否 |  |
| `status` | `string` | 否 |  |
| `parentBatchId` | `string` | 否 |  |
| `plan` | `Record<string, unknown>` | 否 |  |
| `sourceRows` | `number` | 否 |  |
| `excludedCount` | `number` | 否 |  |
| `invalidCount` | `number` | 否 |  |
| `itemCount` | `number` | 否 |  |
| `fileName` | `string` | 否 |  |
| `rawKey` | `string` | 否 |  |
| `sourceSha256` | `string` | 否 |  |
| `contractDigest` | `string` | 否 |  |
| `createdBy` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string \| null` | 否 |  |
| `summary` | `Record<string, number>` | 否 |  |
| `items` | `TeardownMetricBatchItemOut[]` | 否 |  |
| `excludedRows` | `TeardownMetricSnapshotOut[]` | 否 |  |
| `excludedTotal` | `number` | 否 |  |
| `events` | `TeardownBatchEventOut[]` | 否 |  |

### `TeardownBatchEventOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `videoId` | `string` | 否 |  |
| `event` | `string` | 否 |  |
| `note` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |

### `TeardownBatchFailIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `lease` | `string` | 是 |  |
| `error` | `string` | 否 |  |

### `TeardownBatchItemStateOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `videoId` | `string` | 是 |  |
| `state` | `string` | 否 |  |
| `attempts` | `number` | 否 |  |
| `totalAttempts` | `number` | 否 |  |
| `error` | `string` | 否 |  |
| `lease` | `string` | 否 |  |
| `after` | `number` | 否 |  |
| `reportId` | `string` | 否 |  |

### `TeardownBatchOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 否 |  |
| `source` | `string` | 否 |  |
| `status` | `string` | 否 |  |
| `parentBatchId` | `string` | 否 |  |
| `plan` | `Record<string, unknown>` | 否 |  |
| `sourceRows` | `number` | 否 |  |
| `excludedCount` | `number` | 否 |  |
| `invalidCount` | `number` | 否 |  |
| `itemCount` | `number` | 否 |  |
| `fileName` | `string` | 否 |  |
| `rawKey` | `string` | 否 |  |
| `sourceSha256` | `string` | 否 |  |
| `contractDigest` | `string` | 否 |  |
| `createdBy` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string \| null` | 否 |  |
| `summary` | `Record<string, number>` | 否 |  |

### `TeardownBatchReportIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `itemIds` | `string[]` | 否 |  |
| `templateId` | `string` | 否 |  |

### `TeardownBatchReportOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `created` | `ReportOut[]` | 否 |  |
| `skipped` | `TeardownBatchSkippedOut[]` | 否 |  |

### `TeardownBatchRerunIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `templateId` | `string` | 否 |  |

### `TeardownBatchSkippedOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `itemId` | `string` | 是 |  |
| `title` | `string` | 否 |  |
| `reason` | `string` | 否 |  |

### `TeardownBatchTransferIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `lease` | `string` | 是 |  |

### `TeardownCaptureDeviceOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 否 |  |
| `browser` | `string` | 否 |  |
| `fingerprint` | `string` | 否 |  |
| `status` | `string` | 否 |  |
| `approvedAt` | `string \| null` | 否 |  |
| `lastUsedAt` | `string \| null` | 否 |  |
| `createdAt` | `string \| null` | 否 |  |

### `TeardownCaptureItemIn`

扩展提交的单条采集视频元数据（不含媒体地址与任何登录态）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `platform` | `string` | 是 |  |
| `videoId` | `string` | 是 |  |
| `awemeId` | `string \| null` | 否 |  |
| `pageUrl` | `string` | 是 |  |
| `title` | `string` | 否 |  |
| `author` | `string` | 否 |  |
| `metrics` | `Record<string, string>` | 否 |  |
| `productId` | `string \| null` | 否 |  |
| `ownershipKind` | `string` | 否 |  |
| `competitorId` | `string \| null` | 否 |  |

### `TeardownCaptureMeOut`

设备自检：扩展用它轮询配对状态/确认当前授权。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `status` | `string` | 是 |  |
| `deviceId` | `string` | 否 |  |
| `name` | `string` | 否 |  |
| `browser` | `string` | 否 |  |
| `fingerprint` | `string` | 否 |  |
| `ownerName` | `string` | 否 |  |

### `TeardownCaptureOptionOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |

### `TeardownCaptureOptionsOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `products` | `TeardownCaptureOptionOut[]` | 否 |  |
| `competitors` | `TeardownCaptureOptionOut[]` | 否 |  |
| `limits` | `TeardownLimitsOut` | 否 |  |

### `TeardownCaptureRequestCreatedOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `requestId` | `string` | 是 |  |
| `status` | `string` | 是 |  |
| `expiresAt` | `string` | 是 |  |

### `TeardownCaptureRequestIn`

扩展发起设备配对申请（未登录可调）：只提交密钥指纹，不提交密钥明文。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `fingerprint` | `string` | 是 |  |
| `name` | `string` | 否 |  |
| `browser` | `string` | 否 |  |

### `TeardownCaptureRequestOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `requestId` | `string` | 是 |  |
| `name` | `string` | 否 |  |
| `browser` | `string` | 否 |  |
| `fingerprint` | `string` | 否 |  |
| `status` | `string` | 否 |  |
| `expiresAt` | `string \| null` | 否 |  |
| `createdAt` | `string \| null` | 否 |  |

### `TeardownCaptureTemplateOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 否 |  |

### `TeardownCaptureTemplatesOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `TeardownCaptureTemplateOut[]` | 否 |  |

### `TeardownCollectIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `creativeIds` | `string[]` | 否 |  |

### `TeardownCompareCreateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `leftReportId` | `string` | 是 |  |
| `rightReportId` | `string` | 是 |  |

### `TeardownComparisonHistoryOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `leftReportId` | `string` | 是 |  |
| `rightReportId` | `string` | 是 |  |
| `leftTitle` | `string` | 否 |  |
| `rightTitle` | `string` | 否 |  |
| `status` | `"running" \| "succeeded" \| "failed"` | 是 |  |
| `model` | `string` | 否 |  |
| `errorMessage` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `finishedAt` | `string \| null` | 否 |  |

### `TeardownComparisonOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `leftReportId` | `string` | 是 |  |
| `rightReportId` | `string` | 是 |  |
| `status` | `"running" \| "succeeded" \| "failed"` | 是 |  |
| `conclusion` | `ComparisonConclusionOut \| null` | 否 |  |
| `model` | `string` | 否 |  |
| `sourceUpdated` | `boolean` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `finishedAt` | `string \| null` | 否 |  |

### `TeardownCompetitorIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 否 |  |
| `shopAccount` | `string` | 否 |  |
| `douyinUrl` | `string` | 否 |  |
| `note` | `string` | 否 |  |

### `TeardownCompetitorOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `status` | `"active" \| "archived"` | 否 |  |
| `shopAccount` | `string` | 否 |  |
| `douyinUrl` | `string` | 否 |  |
| `note` | `string` | 否 |  |

### `TeardownCompetitorUpdateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string \| null` | 否 |  |
| `shopAccount` | `string \| null` | 否 |  |
| `douyinUrl` | `string \| null` | 否 |  |
| `note` | `string \| null` | 否 |  |

### `TeardownCompetitorWithCountOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `status` | `"active" \| "archived"` | 否 |  |
| `shopAccount` | `string` | 否 |  |
| `douyinUrl` | `string` | 否 |  |
| `note` | `string` | 否 |  |
| `creativeCount` | `number` | 否 |  |
| `reportCount` | `number` | 否 |  |

### `TeardownCreativeLinkItemOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `itemId` | `string` | 是 |  |
| `title` | `string` | 否 |  |
| `sourceUrl` | `string` | 否 |  |

### `TeardownCreativeLinkRejectedOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `input` | `string` | 否 |  |
| `url` | `string` | 否 |  |
| `reason` | `string` | 否 |  |

### `TeardownCreativeLinksIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `text` | `string` | 是 |  |

### `TeardownCreativeLinksOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `created` | `TeardownCreativeLinkItemOut[]` | 否 |  |
| `already` | `TeardownCreativeLinkItemOut[]` | 否 |  |
| `rejected` | `TeardownCreativeLinkRejectedOut[]` | 否 |  |

### `TeardownDeferredMetricOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `key` | `string` | 是 |  |
| `label` | `string` | 是 |  |
| `status` | `string` | 否 |  |
| `reason` | `string` | 否 |  |
| `planned` | `string` | 否 |  |
| `decidedAt` | `string` | 否 |  |

### `TeardownEntryTicketExchangeIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `ticket` | `string` | 是 |  |

### `TeardownEntryTicketExchangeOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `ok` | `boolean` | 否 |  |
| `ownerId` | `string` | 否 |  |
| `scopeType` | `string` | 否 |  |
| `itemIds` | `string[]` | 否 |  |
| `linkId` | `string` | 否 |  |
| `redirect` | `string` | 否 |  |

### `TeardownEntryTicketIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `scopeType` | `"all" \| "items"` | 否 |  |
| `itemIds` | `string[]` | 否 |  |
| `expiresSec` | `number` | 否 |  |

### `TeardownEntryTicketOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `ticket` | `string` | 是 |  |
| `expiresAt` | `string` | 是 |  |
| `scopeType` | `string` | 否 |  |
| `itemIds` | `string[]` | 否 |  |
| `ownerId` | `string` | 否 |  |

### `TeardownInsightOverviewOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `stats` | `TeardownInsightStatsOut` | 是 |  |
| `summary` | `TeardownInsightSummaryOut \| null` | 否 |  |
| `fingerprint` | `string` | 否 |  |

### `TeardownInsightPatternOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `title` | `string` | 否 |  |
| `detail` | `string` | 否 |  |
| `evidence` | `string[]` | 否 |  |

### `TeardownInsightSegmentCountOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `tagId` | `string \| null` | 否 |  |
| `label` | `string` | 否 |  |
| `stage` | `string \| null` | 否 |  |
| `count` | `number` | 否 |  |

### `TeardownInsightStageCountOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `stage` | `string` | 否 |  |
| `label` | `string` | 否 |  |
| `count` | `number` | 否 |  |

### `TeardownInsightStatsOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `totalVideos` | `number` | 否 |  |
| `totalShots` | `number` | 否 |  |
| `totalSegments` | `number` | 否 |  |
| `stageCounts` | `TeardownInsightStageCountOut[]` | 否 |  |
| `segments` | `TeardownInsightSegmentCountOut[]` | 否 |  |
| `videoTags` | `TeardownInsightTagGroupCountOut[]` | 否 |  |
| `functionTags` | `TeardownInsightTagCountOut[]` | 否 |  |
| `structures` | `TeardownInsightStructureOut[]` | 否 |  |
| `videos` | `TeardownInsightVideoOut[]` | 否 |  |

### `TeardownInsightStructureOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `formula` | `string` | 否 |  |
| `count` | `number` | 否 |  |
| `titles` | `string[]` | 否 |  |

### `TeardownInsightSummaryOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `summary` | `string` | 否 |  |
| `patterns` | `TeardownInsightPatternOut[]` | 否 |  |
| `learnings` | `string[]` | 否 |  |
| `model` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |

### `TeardownInsightTagCountOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `tagId` | `string` | 否 |  |
| `name` | `string` | 否 |  |
| `count` | `number` | 否 |  |

### `TeardownInsightTagGroupCountOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `groupId` | `string` | 否 |  |
| `groupName` | `string` | 否 |  |
| `tags` | `TeardownInsightTagCountOut[]` | 否 |  |

### `TeardownInsightVideoOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `itemId` | `string` | 是 |  |
| `reportId` | `string` | 是 |  |
| `title` | `string` | 是 |  |
| `durationSec` | `number` | 否 |  |

### `TeardownItemMetricOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `itemId` | `string` | 是 |  |
| `matchStatus` | `string` | 否 |  |
| `yytVideoId` | `string` | 否 |  |
| `period` | `string` | 否 |  |
| `snapshots` | `TeardownMetricSnapshotOut[]` | 否 |  |

### `TeardownJobListOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `TeardownJobOut[]` | 否 |  |
| `counts` | `Record<string, number>` | 否 |  |

### `TeardownJobOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `itemId` | `string` | 是 |  |
| `kind` | `string` | 否 |  |
| `batchId` | `string` | 否 |  |
| `videoId` | `string` | 否 |  |
| `title` | `string` | 否 |  |
| `status` | `string` | 是 |  |
| `stage` | `string` | 否 |  |
| `progressPct` | `number` | 否 |  |
| `shotsDone` | `number` | 否 |  |
| `shotsTotal` | `number` | 否 |  |
| `errorMessage` | `string` | 否 |  |
| `templateId` | `string` | 否 |  |
| `templateName` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |
| `finishedAt` | `string \| null` | 否 |  |

### `TeardownLanAddressOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `url` | `string` | 否 |  |
| `candidates` | `string[]` | 否 |  |

### `TeardownLimitsOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `maxUploadMb` | `number` | 否 |  |
| `maxUploadBytes` | `number` | 否 |  |
| `maxDurationSec` | `number` | 否 |  |
| `youyouMaxOriginalMb` | `number` | 否 |  |
| `youyouMaxBytes` | `number` | 否 |  |
| `youyouMaxDurationSec` | `number` | 否 |  |
| `uploadPartMb` | `number` | 否 |  |
| `uploadPartBytes` | `number` | 否 |  |
| `uploadSessionTtlHours` | `number` | 否 |  |

### `TeardownLlmCallUsageOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `stage` | `string` | 否 |  |
| `shotIndex` | `number \| null` | 否 |  |
| `requestedModel` | `string` | 否 |  |
| `model` | `string` | 否 |  |
| `promptTokens` | `number` | 否 |  |
| `completionTokens` | `number` | 否 |  |
| `totalTokens` | `number` | 否 |  |
| `cost` | `number \| null` | 否 |  |
| `ok` | `boolean` | 否 |  |
| `fallback` | `boolean` | 否 |  |

### `TeardownLlmDebugIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `feature` | `string` | 是 |  |
| `model` | `string` | 否 |  |
| `systemPrompt` | `string` | 是 |  |
| `userPromptTemplate` | `string` | 是 |  |
| `temperature` | `number` | 否 |  |
| `maxTokens` | `number` | 否 |  |
| `lines` | `string[]` | 否 |  |
| `reportId` | `string` | 否 |  |
| `reportIds` | `string[]` | 否 |  |
| `shotIndex` | `number \| null` | 否 |  |
| `imageBase64` | `string` | 否 |  |
| `transcript` | `string` | 否 |  |
| `templateId` | `string` | 否 |  |
| `durationSec` | `number \| null` | 否 |  |
| `itemTitle` | `string` | 否 |  |
| `shotsJson` | `string` | 否 |  |
| `leftReportId` | `string` | 否 |  |
| `rightReportId` | `string` | 否 |  |
| `leftTitle` | `string` | 否 |  |
| `rightTitle` | `string` | 否 |  |
| `leftResultJson` | `string` | 否 |  |
| `rightResultJson` | `string` | 否 |  |
| `statsJson` | `string` | 否 |  |
| `videosJson` | `string` | 否 |  |
| `brief` | `ScriptBriefIn \| null` | 否 |  |
| `scriptId` | `string` | 否 |  |
| `scriptJson` | `string` | 否 |  |
| `resultJson` | `string` | 否 |  |

### `TeardownLlmDebugOptionsOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `features` | `TeardownLlmFeatureOut[]` | 否 |  |
| `reports` | `TeardownLlmDebugSampleReportOut[]` | 否 |  |
| `templates` | `TeardownLlmDebugSampleTemplateOut[]` | 否 |  |
| `scripts` | `TeardownLlmDebugSampleScriptOut[]` | 否 |  |

### `TeardownLlmDebugOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `ok` | `boolean` | 是 |  |
| `error` | `string` | 否 |  |
| `feature` | `string` | 是 |  |
| `requestedModel` | `string` | 否 |  |
| `model` | `string` | 否 |  |
| `platformModel` | `string` | 否 |  |
| `systemPrompt` | `string` | 否 |  |
| `userPrompt` | `string` | 否 |  |
| `hasImage` | `boolean` | 否 |  |
| `rawOutput` | `string` | 否 |  |
| `parsed` | `Record<string, unknown>` | 否 |  |
| `finishReason` | `string` | 否 |  |
| `usage` | `TeardownLlmDebugUsageOut` | 否 |  |
| `latencyMs` | `number` | 否 |  |

### `TeardownLlmDebugSampleReportOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `title` | `string` | 否 |  |
| `templateName` | `string` | 否 |  |
| `shots` | `number` | 否 |  |

### `TeardownLlmDebugSampleScriptOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `reportId` | `string` | 是 |  |
| `title` | `string` | 否 |  |

### `TeardownLlmDebugSampleTemplateOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 否 |  |

### `TeardownLlmDebugUsageOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `promptTokens` | `number` | 否 |  |
| `completionTokens` | `number` | 否 |  |
| `totalTokens` | `number` | 否 |  |

### `TeardownLlmFeatureOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `key` | `string` | 是 |  |
| `label` | `string` | 是 |  |
| `group` | `string` | 否 |  |
| `description` | `string` | 否 |  |
| `requiresImage` | `boolean` | 否 |  |
| `defaultSystemPrompt` | `string` | 是 |  |
| `defaultUserPromptTemplate` | `string` | 是 |  |
| `placeholders` | `string[]` | 否 |  |
| `placeholderDocs` | `TeardownLlmPlaceholderOut[]` | 否 |  |
| `defaultTemperature` | `number` | 是 |  |
| `defaultMaxTokens` | `number` | 是 |  |
| `defaultConcurrency` | `number` | 否 |  |
| `model` | `string` | 否 |  |
| `fallbackModel` | `string` | 否 |  |
| `systemPrompt` | `string` | 是 |  |
| `userPromptTemplate` | `string` | 是 |  |
| `temperature` | `number` | 是 |  |
| `maxTokens` | `number` | 是 |  |
| `concurrency` | `number` | 否 |  |
| `customized` | `boolean` | 否 |  |

### `TeardownLlmPlaceholderOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 是 |  |
| `description` | `string` | 否 |  |

### `TeardownLlmSettingsIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `model` | `string` | 否 |  |
| `fallbackModel` | `string` | 否 |  |
| `systemPrompt` | `string` | 是 |  |
| `userPromptTemplate` | `string` | 是 |  |
| `temperature` | `number` | 否 |  |
| `maxTokens` | `number` | 否 |  |
| `concurrency` | `number` | 否 |  |

### `TeardownLlmStageUsageOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `stage` | `string` | 否 |  |
| `calls` | `number` | 否 |  |
| `failedCalls` | `number` | 否 |  |
| `promptTokens` | `number` | 否 |  |
| `completionTokens` | `number` | 否 |  |
| `totalTokens` | `number` | 否 |  |
| `cost` | `number \| null` | 否 |  |
| `unpricedCalls` | `number` | 否 |  |

### `TeardownManualEditShotOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `index` | `number` | 是 |  |
| `fields` | `string[]` | 否 |  |
| `provenSellingPoints` | `boolean` | 否 |  |
| `onScreenText` | `boolean` | 否 |  |
| `segmentIndex` | `boolean` | 否 |  |
| `transcriptSpeakers` | `number[]` | 否 |  |

### `TeardownManualEditsOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `at` | `string` | 否 |  |
| `by` | `string` | 否 |  |
| `videoFields` | `string[]` | 否 |  |
| `shots` | `TeardownManualEditShotOut[]` | 否 |  |

### `TeardownMetricBatchItemOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `videoId` | `string` | 是 |  |
| `title` | `string` | 否 |  |
| `state` | `string` | 否 |  |
| `error` | `string` | 否 |  |
| `sourceRow` | `number` | 否 |  |
| `sourceSheet` | `string` | 否 |  |
| `itemId` | `string` | 否 |  |
| `reportId` | `string` | 否 |  |
| `reportStatus` | `string` | 否 |  |
| `downloadState` | `string` | 否 |  |
| `stage` | `string` | 否 |  |
| `attempts` | `number` | 否 |  |
| `updatedAt` | `string \| null` | 否 |  |

### `TeardownMetricDefinitionOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `key` | `string` | 是 |  |
| `label` | `string` | 是 |  |
| `unit` | `string` | 否 |  |
| `note` | `string` | 否 |  |

### `TeardownMetricLinkIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `videoId` | `string` | 是 |  |

### `TeardownMetricMatchOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `total` | `number` | 否 |  |
| `matched` | `number` | 否 |  |
| `manual` | `number` | 否 |  |
| `unmatched` | `number` | 否 |  |

### `TeardownMetricMethodologyOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `version` | `string` | 否 |  |
| `sources` | `Record<string, string>[]` | 否 |  |
| `metrics` | `TeardownMetricDefinitionOut[]` | 否 |  |
| `deferred` | `TeardownDeferredMetricOut[]` | 否 |  |
| `notes` | `string[]` | 否 |  |

### `TeardownMetricPullYytIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `startDate` | `string` | 是 |  |
| `endDate` | `string` | 是 |  |
| `authorType` | `number` | 否 |  |
| `authorId` | `string` | 是 |  |
| `refresh` | `boolean` | 否 |  |

### `TeardownMetricPullYytOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `pulled` | `number` | 否 |  |
| `created` | `number` | 否 |  |
| `updated` | `number` | 否 |  |
| `removed` | `number` | 否 |  |
| `authorType` | `number` | 否 |  |
| `authorId` | `string` | 否 |  |
| `authorName` | `string` | 否 |  |
| `periodStart` | `string` | 否 |  |
| `periodEnd` | `string` | 否 |  |
| `matched` | `number` | 否 |  |
| `manual` | `number` | 否 |  |
| `unmatched` | `number` | 否 |  |

### `TeardownMetricSnapshotListOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `TeardownMetricSnapshotOut[]` | 否 |  |
| `total` | `number` | 否 |  |
| `page` | `number` | 否 |  |
| `pageSize` | `number` | 否 |  |

### `TeardownMetricSnapshotOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `source` | `string` | 是 |  |
| `videoId` | `string` | 是 |  |
| `title` | `string` | 否 |  |
| `periodStart` | `string` | 否 |  |
| `periodEnd` | `string` | 否 |  |
| `authorType` | `number` | 否 |  |
| `authorId` | `string` | 否 |  |
| `authorName` | `string` | 否 |  |
| `batchId` | `string` | 否 |  |
| `rowNo` | `number` | 否 |  |
| `sourceSheet` | `string` | 否 |  |
| `excluded` | `string` | 否 |  |
| `contractDigest` | `string` | 否 |  |
| `fields` | `Record<string, unknown>` | 否 |  |
| `metrics` | `Record<string, unknown>` | 否 |  |
| `fetchedAt` | `string` | 是 |  |
| `createdBy` | `string` | 否 |  |

### `TeardownMixcutDraftOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 是 |  |
| `sourceReportId` | `string` | 是 |  |
| `sourceItemId` | `string` | 否 |  |
| `sourceTitle` | `string` | 否 |  |
| `sourceDurationSec` | `number` | 否 |  |
| `segments` | `TeardownMixcutDraftSegmentOut[]` | 否 |  |
| `limits` | `MixcutDraftLimitsOut` | 否 |  |

### `TeardownMixcutDraftSegmentOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `key` | `string` | 是 |  |
| `categoryId` | `string` | 否 |  |
| `tagIds` | `string[]` | 否 |  |
| `clipDurationSec` | `number \| null` | 否 |  |
| `visualRequirement` | `string` | 否 |  |
| `sourceLabel` | `string` | 否 |  |
| `sourceStage` | `"opening" \| "middle" \| "ending" \| "unmarked"` | 否 |  |
| `sourceFunctionTags` | `string[]` | 否 |  |
| `startSec` | `number` | 否 |  |
| `endSec` | `number` | 否 |  |
| `shotFrom` | `number \| null` | 否 |  |
| `shotTo` | `number \| null` | 否 |  |

### `TeardownOriginalSegmentOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `tagId` | `string \| null` | 否 |  |
| `label` | `string` | 否 |  |
| `stage` | `"opening" \| "middle" \| "ending" \| null` | 否 |  |

### `TeardownOriginalShotOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `fields` | `Record<string, string>` | 否 |  |
| `provenSellingPoints` | `string \| null` | 否 |  |
| `onScreenText` | `string[] \| null` | 否 |  |
| `segmentIndex` | `number \| null` | 否 |  |
| `transcriptSpeakers` | `Record<string, string>` | 否 |  |

### `TeardownOriginalVideoFieldOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `value` | `string \| string[] \| null` | 否 |  |
| `badge` | `string` | 否 |  |

### `TeardownPerformanceCurvePointOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `threshold` | `number` | 是 |  |
| `qualified` | `number` | 否 |  |

### `TeardownPerformanceDataOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `version` | `string` | 否 |  |
| `generatedAt` | `string` | 是 |  |
| `vocabVersion` | `string` | 否 |  |
| `dimensions` | `string[]` | 否 |  |
| `terms` | `string[][]` | 否 |  |
| `threshold` | `number` | 否 |  |
| `basis` | `string` | 否 |  |
| `stats` | `TeardownPerformanceStatsOut` | 否 |  |
| `groups` | `TeardownPerformanceGroupOut[]` | 否 |  |
| `curve` | `TeardownPerformanceCurvePointOut[]` | 否 |  |
| `outlook` | `TeardownPerformanceOutlookOut \| null` | 否 |  |
| `items` | `TeardownPerformanceItemOut[]` | 否 |  |
| `total` | `number` | 否 |  |
| `page` | `number` | 否 |  |
| `pageSize` | `number` | 否 |  |
| `facets` | `TeardownPerformanceFacetsOut` | 否 |  |
| `scanned` | `boolean` | 否 |  |
| `scannerVersion` | `string` | 否 |  |
| `scannedAt` | `string \| null` | 否 |  |
| `notices` | `string[]` | 否 |  |

### `TeardownPerformanceFacetsOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `products` | `Record<string, string>[]` | 否 |  |
| `brands` | `string[]` | 否 |  |
| `owners` | `string[]` | 否 |  |
| `firstTags` | `string[]` | 否 |  |
| `midTags` | `string[]` | 否 |  |
| `lastTags` | `string[]` | 否 |  |
| `periods` | `string[]` | 否 |  |
| `sources` | `string[]` | 否 |  |

### `TeardownPerformanceGroupDetailOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `key` | `string` | 否 |  |
| `frame` | `string[]` | 否 |  |
| `stats` | `TeardownPerformanceStatsOut` | 否 |  |
| `items` | `TeardownPerformanceItemOut[]` | 否 |  |

### `TeardownPerformanceGroupOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `count` | `number` | 否 |  |
| `valid` | `number` | 否 |  |
| `hits` | `number` | 否 |  |
| `hit` | `number \| null` | 否 |  |
| `cost` | `number \| null` | 否 |  |
| `qualified` | `number \| null` | 否 |  |
| `weighted` | `number \| null` | 否 |  |
| `all` | `number \| null` | 否 |  |
| `trim` | `number \| null` | 否 |  |
| `net` | `number \| null` | 否 |  |
| `ctr` | `number \| null` | 否 |  |
| `ratio` | `number \| null` | 否 |  |
| `after` | `number \| null` | 否 |  |
| `median` | `number \| null` | 否 |  |
| `bigId` | `string` | 否 |  |
| `bigN` | `number \| null` | 否 |  |
| `bigTitle` | `string` | 否 |  |
| `bigCost` | `number \| null` | 否 |  |
| `topId` | `string` | 否 |  |
| `key` | `string` | 否 |  |
| `frame` | `string[]` | 否 |  |
| `bigImages` | `string[]` | 否 |  |

### `TeardownPerformanceItemOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `reportId` | `string` | 是 |  |
| `n` | `number` | 是 |  |
| `title` | `string` | 否 |  |
| `vid` | `string` | 否 |  |
| `productId` | `string` | 否 |  |
| `product` | `string` | 否 |  |
| `owner` | `string` | 否 |  |
| `brand` | `string` | 否 |  |
| `period` | `string` | 否 |  |
| `source` | `string` | 否 |  |
| `duplicate` | `boolean` | 否 |  |
| `dur` | `number` | 否 |  |
| `cost` | `number \| null` | 否 |  |
| `pay` | `number \| null` | 否 |  |
| `net` | `number \| null` | 否 |  |
| `orders` | `number \| null` | 否 |  |
| `shows` | `number \| null` | 否 |  |
| `clicks` | `number \| null` | 否 |  |
| `roi` | `number \| null` | 否 |  |
| `status` | `string` | 否 |  |
| `frame` | `string[]` | 否 |  |
| `images` | `string[]` | 否 |  |
| `playbackUrl` | `string` | 否 |  |
| `shots` | `TeardownPerformanceShotOut[]` | 否 |  |
| `reportUpdatedAt` | `string \| null` | 否 |  |

### `TeardownPerformanceKeywordOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `label` | `string` | 是 |  |
| `pattern` | `string` | 是 |  |

### `TeardownPerformanceMethodologyOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `version` | `string` | 否 |  |
| `title` | `string` | 否 |  |
| `sections` | `Record<string, string>[]` | 否 |  |
| `formulas` | `Record<string, string>[]` | 否 |  |
| `disclaimer` | `string` | 否 |  |
| `deferred` | `TeardownDeferredMetricOut[]` | 否 |  |
| `params` | `Record<string, unknown>` | 否 |  |

### `TeardownPerformanceOutlookItemOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `itemId` | `string` | 是 |  |
| `reportId` | `string` | 否 |  |
| `n` | `number` | 是 |  |
| `title` | `string` | 否 |  |
| `vid` | `string` | 否 |  |
| `product` | `string` | 否 |  |
| `owner` | `string` | 否 |  |
| `brand` | `string` | 否 |  |
| `dur` | `number` | 否 |  |
| `cost` | `number \| null` | 否 |  |
| `pay` | `number \| null` | 否 |  |
| `net` | `number \| null` | 否 |  |
| `shows` | `number \| null` | 否 |  |
| `clicks` | `number \| null` | 否 |  |
| `roi` | `number \| null` | 否 |  |
| `status` | `string` | 否 |  |
| `frame` | `string[]` | 否 |  |
| `images` | `string[]` | 否 |  |
| `shotCount` | `number` | 否 |  |

### `TeardownPerformanceOutlookOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `threshold` | `number` | 否 |  |
| `qualified` | `number` | 否 |  |
| `loss` | `number` | 否 |  |
| `count` | `number` | 否 |  |
| `items` | `TeardownPerformanceOutlookItemOut[]` | 否 |  |

### `TeardownPerformancePivotCellOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `r` | `string` | 是 |  |
| `c` | `string` | 是 |  |
| `events` | `number` | 否 |  |
| `length` | `number` | 否 |  |
| `itemIds` | `string[]` | 否 |  |
| `metrics` | `TeardownPerformanceStatsOut` | 否 |  |

### `TeardownPerformancePivotDetailOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `r` | `string` | 是 |  |
| `c` | `string` | 是 |  |
| `metrics` | `TeardownPerformanceStatsOut` | 否 |  |
| `events` | `number` | 否 |  |
| `length` | `number` | 否 |  |
| `items` | `TeardownPerformancePivotHitOut[]` | 否 |  |

### `TeardownPerformancePivotHitOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `itemId` | `string` | 是 |  |
| `reportId` | `string` | 是 |  |
| `n` | `number` | 是 |  |
| `title` | `string` | 否 |  |
| `vid` | `string` | 否 |  |
| `product` | `string` | 否 |  |
| `owner` | `string` | 否 |  |
| `brand` | `string` | 否 |  |
| `dur` | `number` | 否 |  |
| `cost` | `number \| null` | 否 |  |
| `pay` | `number \| null` | 否 |  |
| `roi` | `number \| null` | 否 |  |
| `status` | `string` | 否 |  |
| `playbackUrl` | `string` | 否 |  |
| `images` | `string[]` | 否 |  |
| `shots` | `TeardownPerformanceShotOut[]` | 否 |  |

### `TeardownPerformancePivotOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `dimensions` | `string[]` | 否 |  |
| `rowDim` | `number` | 否 |  |
| `colDim` | `number` | 否 |  |
| `rowName` | `string` | 否 |  |
| `colName` | `string` | 否 |  |
| `rows` | `string[]` | 否 |  |
| `cols` | `string[]` | 否 |  |
| `cells` | `TeardownPerformancePivotCellOut[]` | 否 |  |
| `rowTotals` | `TeardownPerformancePivotCellOut[]` | 否 |  |
| `totalShots` | `number` | 否 |  |
| `seen` | `number` | 否 |  |
| `reviewCount` | `number` | 否 |  |
| `minCount` | `number` | 否 |  |
| `mode` | `string` | 否 |  |
| `metric` | `string` | 否 |  |
| `threshold` | `number` | 否 |  |
| `basis` | `string` | 否 |  |
| `periodRange` | `string` | 否 |  |
| `dimTerms` | `string[][]` | 否 |  |

### `TeardownPerformanceReuseListOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `scanned` | `boolean` | 否 |  |
| `scannerVersion` | `string` | 否 |  |
| `scannedAt` | `string \| null` | 否 |  |
| `items` | `TeardownPerformanceReuseOut[]` | 否 |  |
| `total` | `number` | 否 |  |

### `TeardownPerformanceReuseOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `a` | `TeardownPerformanceReuseSideOut` | 是 |  |
| `b` | `TeardownPerformanceReuseSideOut` | 是 |  |
| `shotA` | `number` | 否 |  |
| `shotB` | `number` | 否 |  |
| `startA` | `number` | 否 |  |
| `endA` | `number` | 否 |  |
| `startB` | `number` | 否 |  |
| `endB` | `number` | 否 |  |
| `score` | `number` | 否 |  |
| `scannerVersion` | `string` | 否 |  |
| `scannedAt` | `string` | 是 |  |
| `evidence` | `Record<string, unknown>` | 否 |  |

### `TeardownPerformanceReuseSideOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `itemId` | `string` | 是 |  |
| `reportId` | `string` | 否 |  |
| `n` | `number` | 否 |  |
| `title` | `string` | 否 |  |
| `vid` | `string` | 否 |  |
| `dur` | `number` | 否 |  |
| `cost` | `number \| null` | 否 |  |
| `pay` | `number \| null` | 否 |  |
| `roi` | `number \| null` | 否 |  |
| `playbackUrl` | `string` | 否 |  |
| `cover` | `string` | 否 |  |

### `TeardownPerformanceReviewIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `reportId` | `string` | 是 |  |
| `shotIndex` | `number` | 是 |  |
| `version` | `string` | 是 |  |
| `rev` | `number` | 是 |  |
| `values` | `unknown[]` | 是 |  |
| `note` | `string` | 否 |  |

### `TeardownPerformanceReviewListOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `TeardownPerformanceReviewOut[]` | 否 |  |
| `latestRev` | `number` | 否 |  |

### `TeardownPerformanceReviewOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 否 |  |
| `reportId` | `string` | 是 |  |
| `shotIndex` | `number` | 是 |  |
| `elementVersion` | `string` | 否 |  |
| `rev` | `number` | 是 |  |
| `values` | `unknown[]` | 否 |  |
| `note` | `string` | 否 |  |
| `createdBy` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |

### `TeardownPerformanceScanOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `queued` | `boolean` | 否 |  |
| `scanned` | `boolean` | 否 |  |
| `items` | `number` | 否 |  |
| `matches` | `number` | 否 |  |
| `scannerVersion` | `string` | 否 |  |
| `scannedAt` | `string \| null` | 否 |  |
| `note` | `string` | 否 |  |

### `TeardownPerformanceShotOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `index` | `number` | 是 |  |
| `startSec` | `number` | 否 |  |
| `endSec` | `number` | 否 |  |
| `segment` | `string` | 否 |  |
| `functionTags` | `string[]` | 否 |  |
| `sellingPoint` | `string` | 否 |  |
| `line` | `string` | 否 |  |
| `caption` | `string` | 否 |  |
| `values` | `unknown[]` | 否 |  |
| `base` | `unknown[]` | 否 |  |
| `version` | `string` | 否 |  |
| `reviewed` | `boolean` | 否 |  |
| `history` | `Record<string, unknown>[]` | 否 |  |
| `keyframeUrl` | `string` | 否 |  |

### `TeardownPerformanceStatsOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `count` | `number` | 否 |  |
| `valid` | `number` | 否 |  |
| `hits` | `number` | 否 |  |
| `hit` | `number \| null` | 否 |  |
| `cost` | `number \| null` | 否 |  |
| `qualified` | `number \| null` | 否 |  |
| `weighted` | `number \| null` | 否 |  |
| `all` | `number \| null` | 否 |  |
| `trim` | `number \| null` | 否 |  |
| `net` | `number \| null` | 否 |  |
| `ctr` | `number \| null` | 否 |  |
| `ratio` | `number \| null` | 否 |  |
| `after` | `number \| null` | 否 |  |
| `median` | `number \| null` | 否 |  |
| `bigId` | `string` | 否 |  |
| `bigN` | `number \| null` | 否 |  |
| `bigTitle` | `string` | 否 |  |
| `bigCost` | `number \| null` | 否 |  |
| `topId` | `string` | 否 |  |

### `TeardownPerformanceVocabIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `options` | `string[][] \| null` | 否 |  |
| `points` | `TeardownPerformanceKeywordOut[] \| null` | 否 |  |
| `speech` | `TeardownPerformanceKeywordOut[] \| null` | 否 |  |
| `reset` | `boolean` | 否 |  |

### `TeardownPerformanceVocabOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `dimensions` | `string[]` | 否 |  |
| `derivedDimensions` | `string[]` | 否 |  |
| `options` | `string[][]` | 否 |  |
| `terms` | `string[][]` | 否 |  |
| `points` | `TeardownPerformanceKeywordOut[]` | 否 |  |
| `speech` | `TeardownPerformanceKeywordOut[]` | 否 |  |
| `version` | `string` | 否 |  |
| `isDefault` | `boolean` | 否 |  |

### `TeardownProductIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 否 |  |
| `note` | `string` | 否 |  |

### `TeardownProductOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `note` | `string` | 否 |  |

### `TeardownProductUpdateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 否 |  |
| `note` | `string \| null` | 否 |  |

### `TeardownProductWithCountOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `note` | `string` | 否 |  |
| `creativeCount` | `number` | 否 |  |

### `TeardownRemakeAddIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `creativeIds` | `string[]` | 否 |  |

### `TeardownRemakeAddOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `added` | `number` | 否 |  |
| `already` | `number` | 否 |  |

### `TeardownRemakeItemOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `creativeItemId` | `string` | 是 |  |
| `title` | `string` | 否 |  |
| `durationSec` | `number` | 否 |  |
| `sourceLabel` | `string` | 否 |  |
| `productName` | `string` | 否 |  |
| `competitorName` | `string` | 否 |  |
| `addedAt` | `string` | 是 |  |
| `hasReport` | `boolean` | 否 |  |
| `reportId` | `string \| null` | 否 |  |
| `coverSeed` | `string` | 否 |  |
| `coverUrl` | `string` | 否 |  |

### `TeardownReportEvidenceOut`

拆解证据包（只读）：逐镜头多帧拼图、词级时间、语速与停顿。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `reportId` | `string` | 是 |  |
| `available` | `boolean` | 否 |  |
| `version` | `number` | 否 |  |
| `video` | `Record<string, unknown>` | 否 |  |
| `asr` | `Record<string, unknown>` | 否 |  |
| `shots` | `Record<string, unknown>[]` | 否 |  |
| `updatedAt` | `string \| null` | 否 |  |

### `TeardownReportOriginalsOut`

报告被人工修订过的条目对应的 AI 原值（未修订过的条目为空）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `videoFields` | `Record<string, TeardownOriginalVideoFieldOut>` | 否 |  |
| `shots` | `Record<string, TeardownOriginalShotOut>` | 否 |  |
| `videoTags` | `Record<string, TagRefOut[]>` | 否 |  |
| `shotFunctionTags` | `Record<string, TagRefOut[]>` | 否 |  |
| `segments` | `Record<string, TeardownOriginalSegmentOut>` | 否 |  |

### `TeardownReportRawBatchOut`

报告所属批次 / 条目 / 原表行（能定位时返回，已脱敏）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `batchId` | `string` | 是 |  |
| `batchName` | `string` | 否 |  |
| `batchSource` | `string` | 否 |  |
| `batchStatus` | `string` | 否 |  |
| `plan` | `Record<string, unknown>` | 否 |  |
| `videoId` | `string` | 否 |  |
| `title` | `string` | 否 |  |
| `state` | `string` | 否 |  |
| `error` | `string` | 否 |  |
| `sourceSheet` | `string` | 否 |  |
| `sourceRow` | `number` | 否 |  |
| `record` | `Record<string, unknown>` | 否 |  |
| `metricRows` | `TeardownMetricSnapshotOut[]` | 否 |  |
| `metricRowsTotal` | `number` | 否 |  |

### `TeardownReportRawOriginalOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `kind` | `string` | 是 |  |
| `targetKey` | `string` | 否 |  |
| `value` | `unknown` | 否 |  |
| `badge` | `string` | 否 |  |

### `TeardownReportRawOut`

报告原始档案（只读、脱敏）：规则快照、当前结果 / AI 原值、来源与批次、用量明细。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `reportId` | `string` | 是 |  |
| `itemId` | `string` | 否 |  |
| `itemTitle` | `string` | 否 |  |
| `templateId` | `string` | 否 |  |
| `templateRevision` | `number` | 否 |  |
| `templateName` | `string` | 否 |  |
| `templateSnapshot` | `Record<string, unknown>` | 否 |  |
| `templateDigest` | `string` | 否 |  |
| `contractDigest` | `string` | 否 |  |
| `status` | `string` | 否 |  |
| `stage` | `string` | 否 |  |
| `errorMessage` | `string` | 否 |  |
| `models` | `string` | 否 |  |
| `usage` | `number \| null` | 否 |  |
| `usageDetail` | `unknown` | 否 |  |
| `warnings` | `string[]` | 否 |  |
| `createdAt` | `string \| null` | 否 |  |
| `startedAt` | `string \| null` | 否 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `result` | `unknown` | 否 |  |
| `originals` | `TeardownReportRawOriginalOut[]` | 否 |  |
| `source` | `TeardownReportRawSourceOut \| null` | 否 |  |
| `batch` | `TeardownReportRawBatchOut \| null` | 否 |  |
| `truncated` | `boolean` | 否 |  |

### `TeardownReportRawSourceOut`

报告对应创意条目的来源快照（已脱敏）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `origin` | `string` | 否 |  |
| `sourceLabel` | `string` | 否 |  |
| `sourceUrl` | `string` | 否 |  |
| `sourceMeta` | `Record<string, unknown>` | 否 |  |
| `keyword` | `string` | 否 |  |
| `platform` | `string` | 否 |  |
| `authorName` | `string` | 否 |  |
| `productId` | `string` | 否 |  |
| `ownershipKind` | `string` | 否 |  |
| `competitorId` | `string` | 否 |  |
| `period` | `string` | 否 |  |
| `yytVideoId` | `string` | 否 |  |
| `matchStatus` | `string` | 否 |  |
| `createdAt` | `string \| null` | 否 |  |

### `TeardownReportResplitIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `shotId` | `string` | 是 |  |
| `breakpoints` | `number[]` | 否 |  |

### `TeardownReportRestoreIn`

恢复 AI 原值：指定要恢复的字段/镜头/标签/段落；至少一项。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `videoFields` | `string[]` | 否 |  |
| `shots` | `TeardownReportRestoreShotIn[]` | 否 |  |
| `videoTags` | `string[]` | 否 |  |
| `shotFunctionTags` | `number[]` | 否 |  |
| `segments` | `number[]` | 否 |  |

### `TeardownReportRestoreShotIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `shotIndex` | `number` | 是 |  |
| `fields` | `string[]` | 否 |  |
| `provenSellingPoints` | `boolean` | 否 |  |
| `onScreenText` | `boolean` | 否 |  |
| `segmentIndex` | `boolean` | 否 |  |
| `transcriptSpeakers` | `number[]` | 否 |  |

### `TeardownReportRevisionIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `videoFields` | `TeardownReportRevisionVideoFieldIn[]` | 否 |  |
| `shots` | `TeardownReportRevisionShotIn[]` | 否 |  |

### `TeardownReportRevisionShotIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `shotIndex` | `number` | 是 |  |
| `fields` | `Record<string, string> \| null` | 否 |  |
| `provenSellingPoints` | `string \| null` | 否 |  |
| `onScreenText` | `string[] \| null` | 否 |  |
| `segmentIndex` | `number \| null` | 否 |  |
| `transcriptSpeakers` | `TeardownReportRevisionTranscriptSpeakerIn[] \| null` | 否 |  |

### `TeardownReportRevisionTranscriptSpeakerIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `lineIndex` | `number` | 是 |  |
| `speaker` | `string` | 是 |  |

### `TeardownReportRevisionVideoFieldIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `key` | `string` | 是 |  |
| `value` | `string \| string[]` | 是 |  |

### `TeardownReportUsageOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `version` | `number` | 否 |  |
| `runs` | `TeardownReportUsageRunOut[]` | 否 |  |
| `stages` | `TeardownLlmStageUsageOut[]` | 否 |  |
| `totalTokens` | `number` | 否 |  |
| `cost` | `number \| null` | 否 |  |
| `unpricedCalls` | `number` | 否 |  |

### `TeardownReportUsageRunOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `kind` | `string` | 否 |  |
| `at` | `string` | 否 |  |
| `calls` | `TeardownLlmCallUsageOut[]` | 否 |  |
| `stages` | `TeardownLlmStageUsageOut[]` | 否 |  |
| `totalTokens` | `number` | 否 |  |
| `cost` | `number \| null` | 否 |  |
| `unpricedCalls` | `number` | 否 |  |

### `TeardownRuleBindingIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `productId` | `string` | 否 |  |
| `templateId` | `string` | 是 |  |

### `TeardownRuleBindingItemOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `productId` | `string` | 否 |  |
| `productName` | `string` | 否 |  |
| `templateId` | `string` | 否 |  |
| `templateName` | `string` | 否 |  |
| `updatedBy` | `string` | 否 |  |
| `updatedAt` | `string \| null` | 否 |  |

### `TeardownRuleBindingsOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `company` | `TeardownRuleBindingItemOut \| null` | 否 |  |
| `products` | `TeardownRuleBindingItemOut[]` | 否 |  |

### `TeardownRuleParamsOut`

拆解规则参数（全部可空 / 有默认；缺省时等价于改造前的行为）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `sceneThreshold` | `number \| null` | 否 |  |
| `minSeconds` | `number \| null` | 否 |  |
| `maxSeconds` | `number \| null` | 否 |  |
| `framePosition` | `number \| null` | 否 |  |
| `framePositions` | `number[]` | 否 |  |
| `anchors` | `number[]` | 否 |  |
| `asr` | `boolean` | 否 |  |
| `language` | `string` | 否 |  |
| `questions` | `string[]` | 否 |  |
| `adapter` | `string` | 否 |  |

### `TeardownScriptOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `reportId` | `string` | 是 |  |
| `itemId` | `string` | 是 |  |
| `brief` | `ScriptBriefIn` | 是 |  |
| `script` | `ScriptBodyIn` | 是 |  |
| `model` | `string` | 否 |  |
| `status` | `"queued" \| "running" \| "succeeded" \| "failed"` | 否 |  |
| `errorMessage` | `string` | 否 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `templateKey` | `string` | 否 |  |
| `templateName` | `string` | 否 |  |
| `templateEditUrl` | `string` | 否 |  |
| `selectionStale` | `boolean` | 否 |  |
| `selectionError` | `string` | 否 |  |
| `updatedAt` | `string` | 是 |  |

### `TeardownScriptPackageIn`

复刻脚本封装为模板草稿的入参（名称/key/模型/参数/每个参考槽位的候选标签）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 否 |  |
| `key` | `string` | 否 |  |
| `model` | `string` | 否 |  |
| `durationSec` | `number \| null` | 否 |  |
| `aspectRatio` | `string` | 否 |  |
| `resolution` | `string` | 否 |  |
| `slotTagIds` | `Record<string, string[]>` | 否 |  |

### `TeardownScriptShotOut`

复刻任务所选的单个镜头摘要（供翻拍任务列表查看）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `index` | `number` | 是 |  |
| `startSec` | `number` | 否 |  |
| `endSec` | `number` | 否 |  |
| `durationSec` | `number` | 否 |  |
| `transcript` | `string` | 否 |  |
| `keyframeUrl` | `string` | 否 |  |

### `TeardownScriptTaskOut`

翻拍任务列表里的复刻任务：脚本草稿 + 参考视频标题 + 所选镜头。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `reportId` | `string` | 是 |  |
| `itemId` | `string` | 是 |  |
| `itemTitle` | `string` | 否 |  |
| `videoUrl` | `string` | 否 |  |
| `brief` | `ScriptBriefIn` | 是 |  |
| `script` | `ScriptBodyIn` | 是 |  |
| `model` | `string` | 否 |  |
| `status` | `"queued" \| "running" \| "succeeded" \| "failed"` | 否 |  |
| `errorMessage` | `string` | 否 |  |
| `finishedAt` | `string \| null` | 否 |  |
| `updatedAt` | `string` | 是 |  |
| `templateKey` | `string` | 否 |  |
| `templateName` | `string` | 否 |  |
| `templateEditUrl` | `string` | 否 |  |
| `selectionStale` | `boolean` | 否 |  |
| `selectionError` | `string` | 否 |  |
| `shots` | `TeardownScriptShotOut[]` | 否 |  |

### `TeardownScriptUpdateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `script` | `ScriptBodyIn` | 是 |  |

### `TeardownShareClassifyOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `item` | `CreativeItemOut` | 是 |  |

### `TeardownShareEventOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `event` | `string` | 是 |  |
| `detail` | `string` | 否 |  |
| `clientIp` | `string` | 否 |  |
| `createdAt` | `string` | 是 |  |

### `TeardownShareLinkDetailOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `label` | `string` | 否 |  |
| `scopeType` | `string` | 否 |  |
| `itemIds` | `string[]` | 否 |  |
| `writable` | `boolean` | 否 |  |
| `expiresAt` | `string \| null` | 否 |  |
| `revokedAt` | `string \| null` | 否 |  |
| `expired` | `boolean` | 否 |  |
| `lastUsedAt` | `string \| null` | 否 |  |
| `useCount` | `number` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `token` | `string` | 否 |  |
| `accessUrl` | `string` | 否 |  |
| `events` | `TeardownShareEventOut[]` | 否 |  |

### `TeardownShareLinkIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `scopeType` | `"all" \| "items"` | 否 |  |
| `itemIds` | `string[]` | 否 |  |
| `writable` | `boolean` | 否 |  |
| `expiresInHours` | `number \| null` | 否 |  |
| `label` | `string` | 否 |  |

### `TeardownShareLinkOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `label` | `string` | 否 |  |
| `scopeType` | `string` | 否 |  |
| `itemIds` | `string[]` | 否 |  |
| `writable` | `boolean` | 否 |  |
| `expiresAt` | `string \| null` | 否 |  |
| `revokedAt` | `string \| null` | 否 |  |
| `expired` | `boolean` | 否 |  |
| `lastUsedAt` | `string \| null` | 否 |  |
| `useCount` | `number` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `token` | `string` | 否 |  |
| `accessUrl` | `string` | 否 |  |

### `TeardownSharedViewOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `linkId` | `string` | 是 |  |
| `label` | `string` | 否 |  |
| `scopeType` | `string` | 否 |  |
| `writable` | `boolean` | 否 |  |
| `expiresAt` | `string \| null` | 否 |  |
| `items` | `CreativeItemOut[]` | 否 |  |

### `TeardownTagIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 否 |  |
| `stage` | `"opening" \| "middle" \| "ending" \| null` | 否 |  |

### `TeardownTagOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `groupId` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `stage` | `"opening" \| "middle" \| "ending" \| null` | 否 |  |
| `sortOrder` | `number` | 否 |  |
| `active` | `boolean` | 否 |  |

### `TeardownTagUpdateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string \| null` | 否 |  |
| `stage` | `"opening" \| "middle" \| "ending" \| null` | 否 |  |

### `TeardownTemplateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 否 |  |
| `description` | `string` | 否 |  |
| `spec` | `TeardownTemplateSpecOut` | 是 |  |

### `TeardownTemplateSpecOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 是 |  |
| `description` | `string` | 否 |  |
| `analysisGuidance` | `string` | 否 |  |
| `structureInstruction` | `string` | 否 |  |
| `shotFields` | `TemplateShotFieldOut[]` | 否 |  |
| `videoFields` | `TemplateVideoFieldOut[]` | 否 |  |
| `videoTagGroupIds` | `string[]` | 否 |  |
| `shotTagGroupId` | `string` | 否 |  |
| `params` | `TeardownRuleParamsOut` | 否 |  |

### `TeardownTemplateUpdateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string \| null` | 否 |  |
| `description` | `string \| null` | 否 |  |
| `spec` | `TeardownTemplateSpecOut` | 是 |  |

### `TeardownUpdatedOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `updated` | `number` | 否 |  |

### `TeardownUploadCompleteIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `parts` | `TeardownUploadPartOut[]` | 否 |  |
| `sha256` | `string` | 否 |  |
| `filename` | `string` | 否 |  |

### `TeardownUploadPartOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `partNumber` | `number` | 是 |  |
| `etag` | `string` | 否 |  |
| `size` | `number` | 否 |  |

### `TeardownUploadPartUrlIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `partNumbers` | `number[]` | 是 |  |

### `TeardownUploadPartUrlItemOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `partNumber` | `number` | 是 |  |
| `url` | `string` | 否 |  |
| `uploaded` | `boolean` | 否 |  |
| `etag` | `string` | 否 |  |
| `size` | `number` | 否 |  |

### `TeardownUploadPartUrlOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `sessionId` | `string` | 是 |  |
| `mode` | `string` | 否 |  |
| `partSize` | `number` | 是 |  |
| `totalParts` | `number` | 是 |  |
| `urls` | `TeardownUploadPartUrlItemOut[]` | 否 |  |

### `TeardownUploadSessionOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `sessionId` | `string` | 是 |  |
| `state` | `string` | 否 |  |
| `mode` | `string` | 否 |  |
| `filename` | `string` | 否 |  |
| `sizeBytes` | `number` | 否 |  |
| `partSize` | `number` | 否 |  |
| `totalParts` | `number` | 否 |  |
| `sha256` | `string` | 否 |  |
| `parts` | `TeardownUploadPartOut[]` | 否 |  |
| `expiresAt` | `string \| null` | 否 |  |
| `error` | `string` | 否 |  |

### `TeardownUploadStartIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `filename` | `string` | 是 |  |
| `sizeBytes` | `number` | 是 |  |
| `contentType` | `string` | 否 |  |
| `fingerprint` | `string` | 否 |  |
| `purpose` | `"creative" \| "capture" \| "youyou"` | 否 |  |
| `itemId` | `string` | 否 |  |
| `direct` | `boolean` | 否 |  |

### `TeardownUploadStartOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `sessionId` | `string` | 是 |  |
| `mode` | `string` | 否 |  |
| `partSize` | `number` | 是 |  |
| `totalParts` | `number` | 是 |  |
| `filename` | `string` | 否 |  |
| `resumed` | `boolean` | 否 |  |
| `expiresAt` | `string` | 是 |  |
| `parts` | `TeardownUploadPartOut[]` | 否 |  |

### `TeardownYoumiImportIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `TeardownYoumiImportItemIn[]` | 否 |  |
| `mode` | `string` | 否 |  |
| `query` | `string` | 否 |  |
| `type` | `string` | 否 |  |
| `category` | `string` | 否 |  |

### `TeardownYoumiImportItemIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `externalId` | `string` | 否 |  |
| `title` | `string` | 否 |  |

### `TeardownYoumiImportOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `results` | `TeardownYoumiImportResultOut[]` | 否 |  |

### `TeardownYoumiImportResultOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `externalId` | `string` | 是 |  |
| `status` | `string` | 否 |  |
| `itemId` | `string \| null` | 否 |  |

### `TeardownYoumiPreviewIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `externalId` | `string` | 是 |  |
| `mode` | `string` | 否 |  |
| `query` | `string` | 否 |  |
| `type` | `string` | 否 |  |
| `category` | `string` | 否 |  |

### `TeardownYoumiPreviewOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `url` | `string` | 否 |  |
| `title` | `string` | 否 |  |

### `TeardownYoumiSearchIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `mode` | `string` | 否 |  |
| `query` | `string` | 否 |  |
| `type` | `string` | 否 |  |
| `page` | `number` | 否 |  |
| `category` | `string` | 否 |  |

### `TeardownYoumiSearchOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `TeardownYoumiSearchResultOut[]` | 否 |  |
| `hasMore` | `boolean` | 否 |  |
| `page` | `number` | 否 |  |
| `mode` | `string` | 否 |  |

### `TeardownYoumiSearchResultOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `externalId` | `string` | 是 |  |
| `title` | `string` | 否 |  |
| `durationSec` | `number` | 否 |  |
| `authorName` | `string` | 否 |  |
| `platform` | `string` | 否 |  |
| `coverSeed` | `string` | 否 |  |
| `metrics` | `string` | 否 |  |
| `sourceUrl` | `string` | 否 |  |
| `coverUrl` | `string` | 否 |  |
| `imported` | `boolean` | 否 |  |

### `TeardownYoumiStatusIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `status` | `string` | 否 |  |

### `TeardownYoumiStatusOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `status` | `string` | 否 |  |

### `TeardownYouyouLinkIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `detailUrl` | `string` | 是 |  |
| `title` | `string` | 否 |  |
| `productId` | `string` | 否 |  |

### `TeardownYouyouSubmitIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `videoId` | `string` | 是 |  |
| `detailUrl` | `string` | 是 |  |
| `title` | `string` | 否 |  |
| `author` | `string` | 否 |  |
| `originalUrl` | `string` | 否 |  |
| `backupUrl` | `string` | 否 |  |
| `duration` | `number \| null` | 否 |  |
| `durationSource` | `string` | 否 |  |
| `switchClicks` | `number` | 否 |  |
| `capturedAt` | `string` | 否 |  |
| `observation` | `Record<string, unknown>` | 否 |  |
| `productId` | `string` | 否 |  |
| `ownershipKind` | `string` | 否 |  |
| `competitorId` | `string` | 否 |  |
| `batchId` | `string` | 否 |  |
| `lease` | `string` | 否 |  |

### `TeardownYouyouSubmitOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `itemId` | `string` | 否 |  |
| `batchId` | `string` | 否 |  |
| `needRelay` | `boolean` | 否 |  |
| `existing` | `boolean` | 否 |  |
| `queued` | `boolean` | 否 |  |
| `message` | `string` | 否 |  |
| `title` | `string` | 否 |  |
| `maxBytes` | `number` | 否 |  |

### `TeardownYytBatchIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `TeardownYytMaterialIn[]` | 是 |  |
| `startDate` | `string` | 是 |  |
| `endDate` | `string` | 是 |  |
| `authorType` | `number` | 否 |  |
| `authorId` | `string` | 否 |  |
| `authorName` | `string` | 否 |  |
| `templateId` | `string` | 否 |  |

### `TeardownYytBatchItemOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `videoId` | `string` | 是 |  |
| `itemId` | `string` | 否 |  |
| `status` | `string` | 否 |  |
| `message` | `string` | 否 |  |

### `TeardownYytBatchOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `created` | `number` | 否 |  |
| `retried` | `number` | 否 |  |
| `skipped` | `number` | 否 |  |
| `failed` | `number` | 否 |  |
| `items` | `TeardownYytBatchItemOut[]` | 否 |  |

### `TeardownYytMaterialIn`

柚柚兔素材明细里勾选的一行（字段与 /yyt/materials 的素材行同口径）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `videoId` | `string` | 是 |  |
| `fileName` | `string` | 否 |  |
| `coverPath` | `string` | 否 |  |
| `videoPath` | `string` | 否 |  |
| `linkUrl` | `string \| null` | 否 |  |
| `category` | `string` | 否 |  |
| `tags` | `string[]` | 否 |  |
| `teamName` | `string` | 否 |  |
| `groupName` | `string` | 否 |  |
| `authorName` | `string` | 否 |  |
| `materialIds` | `string[]` | 否 |  |
| `statCost` | `number` | 否 |  |
| `payOrderAmount` | `number` | 否 |  |
| `payOrderCount` | `number` | 否 |  |
| `roi` | `number \| null` | 否 |  |
| `showCount` | `number` | 否 |  |
| `clickCount` | `number` | 否 |  |
| `clickRate` | `number \| null` | 否 |  |
| `convertCount` | `number` | 否 |  |
| `convertRate` | `number \| null` | 否 |  |
| `convertCost` | `number \| null` | 否 |  |
| `payOrderCost` | `number \| null` | 否 |  |
| `totalPlay` | `number` | 否 |  |
| `playOverRate` | `number \| null` | 否 |  |
| `likeCount` | `number` | 否 |  |
| `commentCount` | `number` | 否 |  |
| `launchStatus` | `number \| null` | 否 |  |
| `launchStatusText` | `string` | 否 |  |
| `auditReason` | `string` | 否 |  |
| `createTime` | `string` | 否 |  |

### `TemplateCaseCreateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `specKey` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `description` | `string` | 否 |  |
| `category` | `string` | 否 |  |

### `TemplateCaseListOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `TemplateCaseOut[]` | 否 |  |
| `total` | `number` | 否 |  |
| `categories` | `string[]` | 否 |  |

### `TemplateCaseOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `description` | `string` | 是 |  |
| `category` | `string` | 是 |  |
| `status` | `"published" \| "offline"` | 是 |  |
| `specId` | `string` | 是 |  |
| `specKey` | `string` | 是 |  |
| `specName` | `string` | 是 |  |
| `specVersion` | `number` | 是 |  |
| `sourceMissing` | `boolean` | 否 |  |
| `config` | `Record<string, unknown>` | 否 |  |
| `ownerId` | `string` | 是 |  |
| `ownerName` | `string` | 是 |  |
| `publishedAt` | `string \| null` | 否 |  |
| `offlineAt` | `string \| null` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |

### `TemplateCaseUpdateIn`

编辑案例。只改案例自己的字段，不碰模板。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string \| null` | 否 |  |
| `description` | `string \| null` | 否 |  |
| `category` | `string \| null` | 否 |  |

### `TemplateCostEstimateOut`

模板预估花费：近 30 天成功任务的结算净额均值。

`scope` 说的是这个均值**按什么口径**算的：`model` 是当前模型 + 当前版本；
`model_key` 是当前模型样本不足后回退到「同模型所有版本」；`version` 是
当前版本、跨模型；`key` 是跨模型跨版本（整个模板）；`insufficient` 是样本
不够（`amountFen` 为 null，前端显示「样本不足」）。`amountFen` 是整数分，
null 不是 0。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `amountFen` | `number \| null` | 否 | 预估净额（整数分）；null = 样本不足，不是 0 |
| `samples` | `number` | 否 | 参与均值的成功任务数 |
| `scope` | `"model" \| "model_key" \| "version" \| "key" \| "insufficient"` | 否 | 口径：model 当前模型+当前版本 / model_key 当前模型跨版本 / version 当前版本跨模型 / key 整个模板 / insufficient 样本不足 |
| `convertedShare` | `number` | 否 | 样本里由积分按比例折算的占比，0-1（换算过就有误差） |
| `windowDays` | `number` | 否 | 均值窗口（天） |

### `TemplateCostModelsOut`

多模型模板的各模型预估（前端据此算区间）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `models` | `TemplateModelEstimateOut[]` | 否 | 按请求的模型顺序返回；样本不足的项 amountFen 为 null |
| `windowDays` | `number` | 否 | 均值窗口（天） |

### `TemplateModelEstimateOut`

多模型模板里单个模型的预估（不回退到别的模型）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `model` | `string` | 是 | 模型 id |
| `amountFen` | `number \| null` | 否 | 该模型的预估净额（整数分）；null = 样本不足 |
| `samples` | `number` | 否 | 该模型参与均值的成功任务数 |
| `scope` | `"model" \| "model_key" \| "insufficient"` | 否 | 模型口径：model 当前版本 / model_key 同模型跨版本 / insufficient 样本不足 |
| `convertedShare` | `number` | 否 | 该模型样本里积分折算的占比 |

### `TemplateOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `description` | `string` | 否 |  |
| `spec` | `TeardownTemplateSpecOut` | 是 |  |
| `builtIn` | `boolean` | 否 |  |
| `revision` | `number` | 否 |  |
| `ready` | `boolean` | 否 |  |
| `readyReason` | `string` | 否 |  |

### `TemplateShotFieldOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `key` | `string` | 是 |  |
| `label` | `string` | 是 |  |
| `type` | `"text" \| "list"` | 否 |  |
| `instruction` | `string` | 否 |  |

### `TemplateSpecIn`

一份规格（草稿的整份内容）。`key` 是幂等边界，发布后不可改名。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `key` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `description` | `string` | 否 |  |
| `model` | `string` | 是 |  |
| `allowedModels` | `string[]` | 否 |  |
| `params` | `Record<string, unknown>` | 否 |  |
| `prompt` | `string` | 是 |  |
| `randomPrompt` | `string` | 否 |  |
| `slots` | `SpecSlotIn[]` | 否 |  |
| `groups` | `SpecGroupIn[]` | 否 |  |
| `attributes` | `Record<string, string>` | 否 |  |
| `demoAssetId` | `string \| null` | 否 |  |
| `frameCandidateCount` | `number` | 否 |  |
| `frameImageModel` | `string` | 否 |  |
| `revision` | `number \| null` | 否 |  |

### `TemplateSpecListOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `TemplateSpecOut[]` | 否 |  |
| `total` | `number` | 否 |  |

### `TemplateSpecOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `key` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `description` | `string` | 是 |  |
| `ownerId` | `string` | 是 |  |
| `ownerName` | `string` | 否 | 封装人显示名 |
| `status` | `"draft" \| "published" \| "testing" \| "disabled"` | 是 |  |
| `revision` | `number` | 是 |  |
| `fingerprint` | `string` | 是 |  |
| `currentVersion` | `number` | 是 |  |
| `publishedAt` | `string \| null` | 否 |  |
| `disabledAt` | `string \| null` | 否 |  |
| `deletedAt` | `string \| null` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |
| `firstPublishedAt` | `string \| null` | 否 |  |
| `draft` | `TemplateSpecIn \| null` | 否 |  |
| `demoAssetId` | `string \| null` | 否 |  |
| `tagIds` | `string[]` | 否 |  |
| `usageCount` | `number` | 是 | 累计使用次数（含失败/进行中） |
| `frameCandidateCount` | `number` | 否 |  |
| `frameImageModel` | `string` | 否 |  |
| `latest` | `SpecVersionOut \| null` | 否 |  |

### `TemplateVideoFieldOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `key` | `string` | 是 |  |
| `label` | `string` | 是 |  |
| `type` | `"text" \| "list"` | 否 |  |
| `source` | `"text" \| "audio"` | 否 |  |
| `badge` | `"" \| "ai_guess" \| "ai_draft"` | 否 |  |
| `instruction` | `string` | 否 |  |

### `TextAssetIn`

站内新建一份文本资产（不传文件，直接写正文）。

`extension` 只认 md / txt：文件名后缀决定 `mime_type` 与内容寻址 key 的后缀，
不能由用户随便给一个 `.html`——那会让下载下来的东西被浏览器当页面执行。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 是 |  |
| `content` | `string` | 是 |  |
| `extension` | `string` | 否 |  |
| `tagIds` | `string[]` | 否 |  |

### `TextAssetOut`

文本正文 + 当前版本。详情页与编辑器用，不进列表。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 是 |  |
| `content` | `string` | 是 |  |
| `version` | `number` | 是 |  |
| `sha256` | `string` | 是 |  |
| `sizeBytes` | `number` | 是 |  |
| `excerpt` | `string` | 是 |  |
| `updatedAt` | `string \| null` | 否 |  |

### `TextAssetRestoreIn`

把某一历史版本重新写成**新的一版**，不改历史行。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `version` | `number` | 是 |  |
| `expectedVersion` | `number \| null` | 否 |  |

### `TextAssetUpdateIn`

在线编辑。`expected_version` 是**内容版本**，不是 `stateVersion`：
两个人同时打开编辑框时，后保存的人必须看到「正文已被改过」而不是静默覆盖。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `content` | `string` | 是 |  |
| `expectedVersion` | `number \| null` | 否 |  |
| `note` | `string` | 否 |  |

### `TextAssetVersionOut`

一条历史版本。列表默认不带正文，按版本读时才带。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `version` | `number` | 是 |  |
| `sha256` | `string` | 是 |  |
| `sizeBytes` | `number` | 是 |  |
| `excerpt` | `string` | 是 |  |
| `note` | `string` | 否 |  |
| `createdBy` | `string` | 是 |  |
| `createdAt` | `string` | 是 |  |
| `content` | `string \| null` | 否 |  |

### `TokenOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `accessToken` | `string` | 是 | 访问令牌，放进 `Authorization: Bearer <token>` |
| `tokenType` | `string` | 否 | 令牌类型，固定 Bearer |
| `expiresIn` | `number` | 否 | 有效期（秒），过期后请求返回 401 |
| `refreshToken` | `string` | 否 | 刷新令牌，只用来换新的 accessToken，不能访问业务接口 |
| `refreshExpiresIn` | `number` | 否 | 刷新令牌有效期（秒）；续期时滑动延长 |
| `user` | `MeOut` | 是 | 登录用户，可省一次 `/me` 请求 |

### `TranscriptSegmentOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `startSec` | `number` | 是 |  |
| `endSec` | `number` | 是 |  |
| `original` | `string` | 否 |  |
| `zh` | `string` | 否 |  |

### `TrendPointOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `date` | `string` | 是 |  |
| `statCost` | `number` | 否 |  |
| `payOrderAmount` | `number` | 否 |  |
| `payOrderCount` | `number` | 否 |  |
| `roi` | `number \| null` | 否 |  |

### `UpdateTaskIn`

局部更新（目前只开放展示属性，生成参数不可改，需重试）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `title` | `string \| null` | 否 | 新标题 |
| `favorited` | `boolean \| null` | 否 | 收藏状态 |

### `UploadKind`（枚举）

取值：`image`、`audio`、`video`、`text`

### `UpstreamModelOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |

### `UsageBreakdownItemOut`

构成表的一行。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `dimension` | `UsageDimension` | 是 | 维度 |
| `key` | `string` | 是 | 维度内的稳定键 |
| `label` | `string` | 是 | 展示名 |
| `total` | `number` | 是 | 尝试次数 |
| `quantity` | `number` | 是 | 已产出数量 |
| `durationSec` | `number` | 是 | 已产出视频总时长（秒） |
| `share` | `number` | 是 | 占全部尝试次数的比例，0-1 |

### `UsageCostGroupOut`

花费分解的一行（按用户 / 按模板）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `key` | `string` | 是 | 维度内的稳定键：用户 ID / 模板 key |
| `label` | `string` | 是 | 展示名 |
| `amountFen` | `number` | 是 | 净花费（整数分） |
| `actualFen` | `number` | 是 | 实付金额（整数分） |
| `convertedFen` | `number` | 是 | 折算金额（整数分） |
| `tasks` | `number` | 是 | 这一组里的任务数 |

### `UsageCostItemOut`

一条记录的花费。

形状与任务中心的 `TaskCostOut` 一致（模块之间不互相 import，所以在这里
定义同形状的一份）。看板明细不做「免费队列」覆盖：生图作业没有
`billing_mode`，免费与否只有任务侧知道，明细照抄端口的状态。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `amountFen` | `number \| null` | 否 | 净花费（整数分）；null = 未知，不是 0 |
| `state` | `"settled" \| "estimate" \| "unknown" \| "free"` | 否 | settled 已结算 / estimate 仅预估 / unknown 无数据 / free 免费队列 |
| `kind` | `"money" \| "credits" \| null` | 否 | 计费单位：money 现金 / credits 积分；未知为 null |
| `converted` | `boolean` | 否 | 金额是否由积分按比例换算得出（换算过就有误差） |
| `refundedFen` | `number` | 否 | 已退回的积分/金额（整数分），无退款为 0 |
| `occurredAt` | `string \| null` | 否 | 花费发生的时刻（UTC）；未知为 null |

### `UsageCostOut`

用量花费：汇总 + 趋势 + 按人 + 按模板（一次请求拿齐）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `summary` | `UsageCostSummaryOut` | 是 | 区间汇总 |
| `trend` | `UsageCostTrendPointOut[]` | 是 | 时间趋势（区间内补零） |
| `byUser` | `UsageCostGroupOut[]` | 是 | 按使用人分解；没有 `usage:read:all` 时只有本人 |
| `byTemplate` | `UsageCostGroupOut[]` | 是 | 按模板分解；直接生成的任务归到「未使用模板」 |

### `UsageCostSummaryOut`

区间花费汇总。

`coveredTasks` / `uncoveredTasks` 的口径见读模型：有净额事件且金额已知的
任务算「覆盖」，只有预估 / 金额未知算「未覆盖」，一条事件都没有的任务
两个数都不计（前端显示「—」）。所以两数之和可能小于区间任务数。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `totalFen` | `number` | 是 | 净花费合计（整数分） |
| `actualFen` | `number` | 是 | 其中实付（非折算）的金额（整数分） |
| `convertedFen` | `number` | 是 | 其中由积分按比例折算的金额（整数分） |
| `coveredTasks` | `number` | 是 | 金额已知的任务数 |
| `uncoveredTasks` | `number` | 是 | 只有预估 / 金额未知的任务数 |

### `UsageCostTrendPointOut`

花费趋势上的一个点（区间内没花钱的那天也会补一个 0）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `bucket` | `string` | 是 | 时间桶键：day=YYYY-MM-DD，week=该周周一 |
| `amountFen` | `number` | 是 | 净花费（整数分） |
| `actualFen` | `number` | 是 | 实付金额（整数分） |
| `convertedFen` | `number` | 是 | 折算金额（整数分） |

### `UsageDimension`（枚举）

取值：`model`、`kind`、`owner`、`status`、`template`

### `UsageGranularity`（枚举）

取值：`day`、`week`

### `UsageOverviewOut`

看板总览：一次请求拿齐汇总 / 趋势 / 构成 / 模板×使用人。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `summary` | `UsageSummaryOut` | 是 | 区间汇总 |
| `trend` | `UsageTrendPointOut[]` | 是 | 时间趋势 |
| `breakdown` | `UsageBreakdownItemOut[]` | 是 | 构成行 |
| `templateUsers` | `UsageTemplateUserOut[]` | 是 | 模板 × 使用人（只含有模板来源的记录） |
| `sources` | `string[]` | 是 | 实际接上的数据来源标识 |

### `UsageRecordOut`

一条用量明细。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 记录 ID |
| `source` | `string` | 是 | 来源标识 |
| `title` | `string` | 是 | 展示标题 |
| `status` | `string` | 是 | 原始状态 |
| `modelId` | `string` | 是 | 模型目录 id |
| `modelName` | `string` | 是 | 模型可读名 |
| `quantity` | `number` | 是 | 本次产出数量 |
| `durationSec` | `number` | 是 | 视频时长（秒） |
| `createdAt` | `string` | 是 | 创建时间（UTC） |
| `ownerId` | `string` | 是 | 使用人 ID |
| `ownerName` | `string` | 是 | 使用人可读名 |
| `detailUrl` | `string` | 是 | 详情页深链接 |
| `templateKey` | `string \| null` | 是 | 模板 key（提交时快照）；直接生成时为 null |
| `templateName` | `string \| null` | 是 | 模板名（提交时快照）；直接生成时为 null |
| `cost` | `UsageCostItemOut` | 是 | 这一条的花费；没有计费数据时 `state` 为 unknown，不要当 0 显示 |

### `UsageScope`（枚举）

取值：`mine`、`all`

### `UsageSourceOut`

一个来源（视频 / 生图 / 将来接上的音频…）的分项。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `source` | `string` | 是 | 来源标识 |
| `total` | `number` | 是 | 尝试次数 |
| `succeeded` | `number` | 是 | 已产出次数 |
| `failed` | `number` | 是 | 失败次数 |
| `pending` | `number` | 是 | 排队 / 进行中 |
| `quantity` | `number` | 是 | 已产出数量 |
| `durationSec` | `number` | 是 | 已产出视频总时长（秒） |
| `error` | `string \| null` | 否 | 该来源取数失败时的原因；正常时为 null |

### `UsageSummaryOut`

区间汇总。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `start` | `string` | 是 | 区间起点（含） |
| `end` | `string` | 是 | 区间终点（含） |
| `granularity` | `UsageGranularity` | 是 | 实际使用的时间桶粒度 |
| `scope` | `UsageScope` | 是 | **实际生效**的数据范围（越权请求会被降级为 mine） |
| `total` | `number` | 是 | 尝试次数 |
| `succeeded` | `number` | 是 | 已产出次数 |
| `failed` | `number` | 是 | 失败次数 |
| `pending` | `number` | 是 | 排队 / 进行中 |
| `successRate` | `number` | 是 | 成功率，0-1 |
| `quantity` | `number` | 是 | 已产出数量合计 |
| `durationSec` | `number` | 是 | 已产出视频总时长（秒） |
| `avgDurationSec` | `number` | 是 | 平均单条视频时长（秒） |
| `sources` | `UsageSourceOut[]` | 是 | 各来源分项 |
| `clamped` | `boolean` | 否 | 请求区间超过上限（365 天）被服务端截断；前端据此提示而不是画一段空白 |

### `UsageTemplateAuthorOut`

一个封装作者在区间内的首发模板及用量。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `ownerId` | `string` | 是 | 作者账号 ID |
| `ownerName` | `string` | 是 | 作者可读名；目录不可用时为空 |
| `templateCount` | `number` | 是 | 区间内首次公开发布的模板数 |
| `templates` | `UsageTemplateItemOut[]` | 是 | 模板清单（含零使用） |

### `UsageTemplateAuthorsOut`

封装（模板）用量看板：区间汇总 + 按作者分组。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `start` | `string` | 是 | 区间起点（UTC，含当日） |
| `end` | `string` | 是 | 区间终点（UTC，含当日） |
| `scope` | `UsageScope` | 是 | **实际生效**的作者范围（越权会被降级为 mine） |
| `clamped` | `boolean` | 是 | 请求区间超过上限被截断；前端据此提示 |
| `templateCount` | `number` | 是 | 区间内首次公开发布的模板数 |
| `authorCount` | `number` | 是 | 区间内有首次公开发布模板的作者数 |
| `total` | `number` | 是 | 尝试次数合计 |
| `succeeded` | `number` | 是 | 成功次数合计 |
| `failed` | `number` | 是 | 失败次数合计 |
| `pending` | `number` | 是 | 排队 / 进行中合计 |
| `successRate` | `number` | 是 | 成功率，0-1 |
| `authors` | `UsageTemplateAuthorOut[]` | 是 | 按作者分组；mine 时只有本人 |
| `sources` | `string[]` | 是 | 实际接上的数据来源标识（含取数失败的来源） |

### `UsageTemplateItemOut`

区间内首次公开发布的一张模板（封装）及其区间使用数据。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `templateKey` | `string` | 是 | 模板 key |
| `templateName` | `string` | 是 | 模板当前名称 |
| `status` | `string` | 是 | 模板当前状态：published / testing / disabled |
| `currentVersion` | `number` | 是 | 当前已发布版本号；0 = 从未发布 |
| `firstPublishedAt` | `string` | 是 | 首次公开发布时间（UTC） |
| `total` | `number` | 是 | 尝试次数（所有来源合计） |
| `succeeded` | `number` | 是 | 成功次数 |
| `failed` | `number` | 是 | 失败次数 |
| `pending` | `number` | 是 | 排队 / 进行中 |
| `successRate` | `number` | 是 | 成功率，0-1 |
| `sources` | `UsageTemplateSourceOut[]` | 是 | 按来源拆分的用量（只含有数据的来源） |

### `UsageTemplateSourceOut`

一张模板在某一路来源（视频 / 生图）上的区间用量。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `source` | `string` | 是 | 来源标识 |
| `total` | `number` | 是 | 尝试次数 |
| `succeeded` | `number` | 是 | 成功次数 |
| `failed` | `number` | 是 | 失败次数 |
| `pending` | `number` | 是 | 排队 / 进行中 |
| `successRate` | `number` | 是 | 成功率，0-1 |
| `quantity` | `number` | 是 | 已产出数量（视频条数 / 图片张数） |
| `durationSec` | `number` | 是 | 已产出视频总时长（秒） |

### `UsageTemplateUserOut`

模板 × 使用人的一格。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `templateKey` | `string` | 是 | 模板 key |
| `templateName` | `string` | 是 | 模板名（提交时快照） |
| `ownerId` | `string` | 是 | 使用人 ID |
| `ownerName` | `string` | 是 | 使用人可读名；目录不可用时为空 |
| `total` | `number` | 是 | 尝试次数 |
| `succeeded` | `number` | 是 | 已产出次数 |
| `quantity` | `number` | 是 | 已产出数量 |

### `UsageTrendPointOut`

趋势上的一个点（区间内没有数据的那天也会补一个 0）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `bucket` | `string` | 是 | 时间桶键：day=YYYY-MM-DD，week=该周周一 |
| `total` | `number` | 是 | 尝试次数 |
| `succeeded` | `number` | 是 | 已产出次数 |
| `failed` | `number` | 是 | 失败次数 |
| `pending` | `number` | 是 | 排队 / 进行中 |
| `quantity` | `number` | 是 | 已产出数量 |
| `durationSec` | `number` | 是 | 已产出视频总时长（秒） |

### `UserCreateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `username` | `string` | 是 | 登录名，3-64 位字母数字或 `. _ -`，会被转成小写 |
| `password` | `string` | 是 | 初始密码，管理员指定；至少 10 位，不能是纯数字 |
| `displayName` | `string` | 否 | 昵称，留空则与用户名相同 |
| `email` | `string \| null` | 否 | 邮箱 |
| `avatarUrl` | `string \| null` | 否 | 头像 URL |
| `phone` | `string \| null` | 否 | 手机号，仅展示 |
| `position` | `string \| null` | 否 | 职务，仅展示 |
| `feishuOpenId` | `string \| null` | 否 | 飞书账号 open_id（通讯录选择，可留空） |
| `feishuName` | `string` | 否 | 飞书账号显示名 |
| `jobRoles` | `("supervisor" \| "director" \| "shooter" \| "editor" \| "aigc")[]` | 否 | 岗位（多选），可留空 |
| `roleIds` | `string[]` | 否 | 角色 id 列表，可留空 |
| `groupIds` | `string[]` | 否 | 建号时加入的小组 id 列表，可留空；小组不存在会报 404 |

### `UserOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 用户 ID |
| `username` | `string` | 是 | 登录名，入库前已转小写 |
| `displayName` | `string` | 否 | 昵称（顶栏展示用） |
| `email` | `string \| null` | 否 | 邮箱，未填为 null |
| `avatarUrl` | `string \| null` | 否 | 头像 URL，未设置为 null |
| `phone` | `string \| null` | 否 | 手机号，仅展示，未填为 null |
| `position` | `string \| null` | 否 | 职务，仅展示，未填为 null |
| `feishuOpenId` | `string \| null` | 否 | 绑定的飞书账号 open_id（通讯录选择）；未绑定为 null |
| `feishuName` | `string` | 否 | 绑定的飞书账号显示名 |
| `jobRoles` | `("supervisor" \| "director" \| "shooter" \| "editor" \| "aigc")[]` | 否 | 岗位（多选）：supervisor 主管 / director 编导 / shooter 拍摄 / editor 剪辑 / aigc |
| `isActive` | `boolean` | 否 | 是否启用；停用后无法登录且令牌立即失效 |
| `lastLoginAt` | `string \| null` | 否 | 最后登录时间，从未登录为 null |
| `createdAt` | `string` | 是 | 创建时间（UTC） |
| `roles` | `RoleBriefOut[]` | 否 | 拥有的角色 |

### `UserRolesIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `roleIds` | `string[]` | 否 | 整组替换，传空数组即清空 |

### `UserUpdateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `displayName` | `string \| null` | 否 | 昵称 |
| `email` | `string \| null` | 否 | 邮箱；传 null 清空 |
| `avatarUrl` | `string \| null` | 否 | 头像 URL；传 null 清空 |
| `phone` | `string \| null` | 否 | 手机号；传 null 清空 |
| `position` | `string \| null` | 否 | 职务；传 null 清空 |
| `feishuOpenId` | `string \| null` | 否 | 飞书账号 open_id；传 null 清空绑定 |
| `feishuName` | `string \| null` | 否 | 飞书账号显示名（随 feishuOpenId 一起传；清空绑定时忽略） |
| `jobRoles` | `("supervisor" \| "director" \| "shooter" \| "editor" \| "aigc")[] \| null` | 否 | 岗位（多选，整组替换）；传 null 或空数组清空 |
| `isActive` | `boolean \| null` | 否 | 启用/停用；不能停用自己，且必须保留一个启用的超管。不接受 null：停用请传 false，不想改就不要传这个字段 |

### `ValidationError`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `loc` | `(string \| number)[]` | 是 |  |
| `msg` | `string` | 是 |  |
| `type` | `string` | 是 |  |
| `input` | `unknown` | 否 |  |
| `ctx` | `Record<string, unknown>` | 否 |  |

### `VideoFieldValueOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `key` | `string` | 是 |  |
| `label` | `string` | 是 |  |
| `type` | `"text" \| "list"` | 否 |  |
| `source` | `"text" \| "audio"` | 否 |  |
| `badge` | `"" \| "ai_guess" \| "ai_draft" \| "manual"` | 否 |  |
| `value` | `string \| string[] \| null` | 否 |  |
| `evidenceShots` | `number[]` | 否 |  |

### `VideoTagGroupValueOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `groupId` | `string` | 是 |  |
| `groupName` | `string` | 是 |  |
| `selectionMode` | `"single" \| "multi"` | 否 |  |
| `aiSelectable` | `boolean` | 否 |  |
| `tags` | `TagRefOut[]` | 否 |  |

### `VideoTagSelectionIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `groupId` | `string` | 是 |  |
| `tagIds` | `string[]` | 否 |  |

### `WorkOrderCountsOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `total` | `number` | 否 |  |
| `pendingDispatch` | `number` | 否 |  |
| `preparing` | `number` | 否 |  |
| `waitingMaterial` | `number` | 否 |  |
| `rework` | `number` | 否 |  |
| `delivered` | `number` | 否 |  |
| `cancelled` | `number` | 否 |  |

### `WorkOrderCreateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `versionId` | `string` | 是 |  |
| `dueAt` | `string` | 否 |  |
| `note` | `string` | 否 |  |

### `WorkOrderEligibleVersionOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `scriptId` | `string` | 是 |  |
| `scriptTitle` | `string` | 否 |  |
| `versionId` | `string` | 是 |  |
| `versionNo` | `number` | 否 |  |
| `category` | `string` | 否 |  |
| `frameworkCode` | `string` | 否 |  |
| `qId` | `string` | 否 |  |
| `qCode` | `string` | 否 |  |
| `pId` | `string` | 否 |  |
| `pCode` | `string` | 否 |  |
| `ownerId` | `string` | 否 |  |
| `ownerName` | `string` | 否 |  |
| `pFinishedAt` | `string \| null` | 否 |  |
| `segmentKeys` | `string[]` | 否 |  |

### `WorkOrderListOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `WorkOrderSummaryOut[]` | 否 |  |
| `total` | `number` | 否 |  |
| `page` | `number` | 否 |  |
| `pageSize` | `number` | 否 |  |
| `counts` | `WorkOrderCountsOut` | 否 |  |

### `WorkOrderOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `code` | `string` | 是 |  |
| `scriptId` | `string` | 是 |  |
| `scriptTitle` | `string` | 否 |  |
| `versionId` | `string` | 是 |  |
| `versionNo` | `number` | 否 |  |
| `frameworkCode` | `string` | 否 |  |
| `qCode` | `string` | 否 |  |
| `pCode` | `string` | 否 |  |
| `ownerId` | `string` | 否 |  |
| `ownerName` | `string` | 否 |  |
| `dueAt` | `string` | 否 |  |
| `note` | `string` | 否 |  |
| `status` | `string` | 否 |  |
| `progress` | `WorkOrderProgressOut` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |
| `qId` | `string` | 否 |  |
| `pId` | `string` | 否 |  |
| `segments` | `WorkOrderSegmentOut[]` | 否 |  |

### `WorkOrderProgressOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `total` | `number` | 否 |  |
| `pending` | `number` | 否 |  |
| `inProgress` | `number` | 否 |  |
| `delivered` | `number` | 否 |  |
| `accepted` | `number` | 否 |  |

### `WorkOrderSegmentOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `workOrderId` | `string` | 否 |  |
| `segmentKey` | `string` | 否 |  |
| `seq` | `number` | 否 |  |
| `title` | `string` | 否 |  |
| `content` | `string` | 否 |  |
| `visual` | `string` | 否 |  |
| `subtitle` | `string` | 否 |  |
| `method` | `string` | 否 |  |
| `assigneeId` | `string` | 否 |  |
| `dueAt` | `string` | 否 |  |
| `effectiveDueAt` | `string` | 否 |  |
| `status` | `string` | 否 |  |
| `libraryAssetId` | `string` | 否 |  |
| `materialId` | `string` | 否 |  |
| `note` | `string` | 否 |  |

### `WorkOrderSegmentPatchIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `method` | `"" \| "aigc" \| "live" \| "edit" \| "existing" \| null` | 否 |  |
| `assigneeId` | `string \| null` | 否 |  |
| `dueAt` | `string \| null` | 否 |  |
| `status` | `"pending" \| "in_progress" \| "delivered" \| "accepted" \| null` | 否 |  |
| `libraryAssetId` | `string \| null` | 否 |  |
| `note` | `string \| null` | 否 |  |

### `WorkOrderSegmentsUpdateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `segments` | `WorkOrderSegmentPatchIn[]` | 是 |  |

### `WorkOrderSummaryOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `code` | `string` | 是 |  |
| `scriptId` | `string` | 是 |  |
| `scriptTitle` | `string` | 否 |  |
| `versionId` | `string` | 是 |  |
| `versionNo` | `number` | 否 |  |
| `frameworkCode` | `string` | 否 |  |
| `qCode` | `string` | 否 |  |
| `pCode` | `string` | 否 |  |
| `ownerId` | `string` | 否 |  |
| `ownerName` | `string` | 否 |  |
| `dueAt` | `string` | 否 |  |
| `note` | `string` | 否 |  |
| `status` | `string` | 否 |  |
| `progress` | `WorkOrderProgressOut` | 否 |  |
| `createdAt` | `string` | 是 |  |
| `updatedAt` | `string` | 是 |  |

### `WorkOrderUpdateIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `status` | `"pending_dispatch" \| "preparing" \| "waiting_material" \| "rework" \| "delivered" \| "cancelled" \| null` | 否 |  |
| `dueAt` | `string \| null` | 否 |  |
| `note` | `string \| null` | 否 |  |

### `YytSyncRunOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `statDate` | `string` | 是 |  |
| `trigger` | `string` | 是 |  |
| `status` | `string` | 是 |  |
| `rows` | `number` | 否 |  |
| `pages` | `number` | 否 |  |
| `error` | `string` | 否 |  |
| `startedAt` | `string` | 是 |  |
| `finishedAt` | `string \| null` | 否 |  |

### `YytSyncStatusOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `dataStartDate` | `string \| null` | 否 |  |
| `dataEndDate` | `string \| null` | 否 |  |
| `dayCount` | `number` | 否 |  |
| `videoCount` | `number` | 否 |  |
| `lastRun` | `YytSyncRunOut \| null` | 否 |  |
| `recentRuns` | `YytSyncRunOut[]` | 否 |  |
| `scheduleHour` | `number` | 否 |  |
| `scheduleMinute` | `number` | 否 |  |
| `rerollDays` | `number` | 否 |  |
| `bootstrapDays` | `number` | 否 |  |

### `YytSyncTriggerIn`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `startDate` | `string` | 是 |  |
| `endDate` | `string` | 是 |  |

### `YytSyncTriggerOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `queued` | `boolean` | 否 |  |
| `days` | `number` | 否 |  |
| `message` | `string` | 否 |  |

### `core__response__ApiResponse_ModelListOut___1`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `code` | `number` | 否 | 0 表示成功，其余为业务错误码 |
| `message` | `string` | 否 |  |
| `data` | `modules__catalog__schema__ModelListOut \| null` | 否 |  |

### `core__response__ApiResponse_ModelListOut___2`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `code` | `number` | 否 | 0 表示成功，其余为业务错误码 |
| `message` | `string` | 否 |  |
| `data` | `modules__model_driver__schema__ModelListOut \| null` | 否 |  |

### `core__response__ApiResponse_TaskOut___1`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `code` | `number` | 否 | 0 表示成功，其余为业务错误码 |
| `message` | `string` | 否 |  |
| `data` | `modules__model_driver__schema__TaskOut \| null` | 否 |  |

### `core__response__ApiResponse_TaskOut___2`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `code` | `number` | 否 | 0 表示成功，其余为业务错误码 |
| `message` | `string` | 否 |  |
| `data` | `modules__task__schema__TaskOut \| null` | 否 |  |

### `modules__catalog__schema__ModelListOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `modules__catalog__schema__ModelOut[]` | 否 |  |
| `total` | `number` | 否 |  |

### `modules__catalog__schema__ModelOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `label` | `string` | 是 |  |
| `capability` | `Capability` | 是 |  |
| `provider` | `string` | 是 |  |
| `description` | `string` | 否 |  |
| `paramSchema` | `Record<string, unknown>` | 否 |  |
| `maxReferences` | `number` | 否 | 这个模型最多接受几张参考图（图生图 / 多图合成），`0` 表示纯文生图。参考图不是 `paramSchema` 里的参数：它的值是「一批图片」，提交时走 `referenceLibraryIds` 这条独立入参 |
| `replacement` | `boolean` | 否 | 这个模型能不能跑替换链（按「原片 + 素材包」替换）。由驱动声明，模板目录按它筛；调用方不得从槽位组合推断 |
| `referenceKinds` | `string[]` | 否 | 这个模型能收哪几类参考素材（`image` / `video` / `audio`），空数组 = 纯文生图。前端据此渲染参考素材的类型筛选与数量上限，不在界面里写死 |
| `referenceLimits` | `Record<string, ReferenceLimitOut>` | 否 | 按素材类型分开的上限（键是 `image` / `audio` …）。`maxReferences` 仍是总数上限，两者要一起守；空对象 = 供应商没声明 |
| `aliases` | `string[]` | 否 | 兼容历史模型 id 或旧展示名的别名列表，供前端解析存量模板/任务 |
| `isDefault` | `boolean` | 否 |  |

### `modules__library__schema__TagIn`

新建 / 重命名标签。

`parent_id` **只在新建时生效**：给一个父标签的 id 就建成它的下一级（最多三级），
留 null 建成一级。改名时不改层级，走 `PATCH /tags/{id}/parent`——把改名与移动混在
一个接口里，会让「只想改个错别字」的请求顺手改变整棵树的形状。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 是 |  |
| `parentId` | `string \| null` | 否 |  |

### `modules__library__schema__TagParentIn`

移动标签：`parentId` 指向一个父标签（最多到二级），`null` 表示提升为一级。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `parentId` | `string \| null` | 否 |  |

### `modules__model_driver__schema__ModelListOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `modules__model_driver__schema__ModelOut[]` | 否 |  |
| `total` | `number` | 否 |  |

### `modules__model_driver__schema__ModelOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `label` | `string` | 是 |  |
| `capability` | `string` | 是 |  |
| `provider` | `string` | 是 |  |
| `description` | `string` | 否 |  |
| `paramSchema` | `Record<string, unknown>` | 否 |  |
| `replacement` | `boolean` | 否 | 这个模型能不能跑替换链（按「原片 + 素材包」替换人物/产品/场景）。由驱动声明：模板目录据此筛选，调用方不得从槽位组合推断 |
| `maxReferences` | `number` | 否 | 这个模型最多接受几张参考图（图生图 / 多图合成），`0` 表示纯文生图。参考图不是 `paramSchema` 里的参数：它的值是「一批图片」，提交时走 `referenceUrls` 这条独立入参 |

### `modules__model_driver__schema__TaskOut`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 |  |
| `name` | `string` | 否 |  |
| `model` | `string` | 是 |  |
| `capability` | `string` | 是 |  |
| `status` | `string` | 是 |  |
| `progress` | `number` | 否 |  |
| `outputUrl` | `string \| null` | 否 |  |
| `coverUrl` | `string \| null` | 否 |  |
| `error` | `string \| null` | 否 |  |
| `externalId` | `string \| null` | 否 |  |
| `ownerId` | `string` | 否 |  |
| `source` | `string` | 否 |  |
| `submitAttempts` | `number` | 否 |  |
| `createdAt` | `string \| null` | 否 |  |

### `modules__task__schema__TaskOut`

任务出参：字段名与前端 `VideoTask` 完全一致。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 任务 ID |
| `title` | `string` | 是 | 标题 |
| `status` | `TaskStatus` | 是 | 状态：queued 排队 / running 生成中 / completed 完成 / failed 失败 / cancelled 已取消 |
| `model` | `string` | 是 | 模型展示名，如 `Seedance 2.5` |
| `modelId` | `string \| null` | 否 | 模型目录 id，与 `GET /api/v1/models` 的 `id` 对齐 |
| `durationSec` | `number` | 是 | 视频时长（秒） |
| `aspectRatio` | `AspectRatio` | 是 | 画幅比例 |
| `progress` | `number` | 否 | 生成进度 0-100 |
| `coverUrl` | `string` | 否 | 封面图 URL，未生成完时为空串 |
| `prompt` | `string` | 否 | 画面描述 |
| `stylePreset` | `string \| null` | 否 | 风格预设标识，未设置时为 null |
| `referenceLibraryIds` | `string[]` | 否 | 参考图资产 id（资产库 v2），**按顺序生效**；图生视频用。只接受 `image` 类型、当前账号可读、未在回收站或草稿里的资产 |
| `textLibraryIds` | `string[]` | 否 | 绑定的文本资产 id（顺序即 `{{Text N}}` 编号） |
| `textBindings` | `Record<string, unknown>[]` | 否 | 绑定的文案与版本快照（不含正文） |
| `materialTags` | `string[]` | 否 | 本次生成所用素材（参考图 / 原片）上的标签名（短名），去重后按出现顺序。只包含**当前账号还能读到、且素材仍在库里（active）**的那些素材上的标签；没有标签时为空数组 |
| `authorId` | `string` | 是 | 作者用户 ID |
| `authorName` | `string` | 否 | 作者昵称快照（改名不回填历史） |
| `favorited` | `boolean` | 否 | 当前账号是否已收藏 |
| `canCancel` | `boolean` | 否 | 任务当前是否可取消（不含权限判断）：未提交的排队任务可直接取消；已提交的只有供应商仍在排队且驱动声明支持取消时才为 true |
| `downloadable` | `boolean` | 否 | 是否允许下载：已成功且有产物 |
| `errorMessage` | `string \| null` | 否 | 失败原因，成功时为 null |
| `createdAt` | `string` | 是 | 创建时间（UTC） |
| `updatedAt` | `string` | 是 | 更新时间（UTC） |
| `startedAt` | `string \| null` | 否 | 开始生成时间，未开始为 null |
| `subtitleErase` | `TaskVariantOut \| null` | 否 | 去字幕版；没有派生过时为 null。前端据此显示进度与「原片/去字幕」切换 |
| `externalId` | `string \| null` | 否 | 上游任务标识，形如 `<归档工作区>:<上游 task_id>`。**给排队查询用**：LibTV 的队列位次只能按上游 task_id 查，前端拿它拆出 task_id 去`POST /model-driver/libtv/progress`，不必由后端再存一份排队快照 |
| `cost` | `TaskCostOut` | 否 | 本次生成的花费；没有计费数据时 `state` 为 unknown，不要当 0 显示 |

### `modules__template_pack__spec_schema__TagIn`

新建 / 重命名标签。`parentId` 留空 = 一级维度。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | `string` | 是 |  |
| `parentId` | `string \| null` | 否 |  |

### `modules__template_pack__spec_schema__TagParentIn`

移动层级。`parentId` 留空 = 提升为一级。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `parentId` | `string \| null` | 否 |  |
