# 混剪第一阶段方案 · 按页面与接口拆

> 状态：**已实现并合入 main**（一期合并提交 `89e88e19`，2026-12-07；2026-12-08 增补本地上传 `fad6e04e`）。
> 决策来源：2026-11-30 的设计访谈（顶栏切换 / 剪辑素材库 / 规则/框架 / 随机与重做 / 审片 / 任务中心）。
> 2026-12-02 数据模型与范围口径升级为 v2：产品/文件夹/段级范围、引用行、段池 5000/手动各 500（`docs/superpowers/specs/2026-12-02-mixcut-asset-scope-design.md`）。本文中标注「v2 取代」的段落是 v1 历史口径，以范围 spec 与代码为准。
> 2026-12-08 增补：剪辑素材库内支持从本地上传 `.mp4`（§2.2、§2.4、§11.2），复用素材库上传接口，后端无改动。
> 2026-12-09 增补：创建工单页落地「用框架 / 自定义」双入口、两个上限输入、409 缺口可读与「预估仅供参考」提示；框架配方纳入成片时长上限，并新增只读 `GET /mixcut/limits`（ADR-0003）。本地提交 `990a5e7f`、`22bc5ee1`、`9065131f`、`0195159b`，**本地已提交、未推送**。
> 2026-12-09 状态补充 2：字幕烧录/BGM（ADR-0006）与段间转场/整段倍速/音量（ADR-0005）已落地；§0 与 §13 已按现状更新。
> 2026-12-11 增补（剪辑素材库「从素材库添加」）：落点前置三步、按目标位置预过滤已引用原片、选择器内资产库单标签筛选与全选当前页。**代码已实现于本地 main 工作区并通过独立验收；尚未提交、未部署。** 详见 §2.2 / §2.3 / §2.4 / §14。
> 本文按“页面 → 接口 → 数据 → 状态 → 权限”组织，方便逐页评审和拆工单。

---

## 0. 范围与硬规则

**第一阶段只做：**

1. 一个独立的一级产品「混剪」，顶栏与「AI 工作台」切换。
2. 剪辑素材库：引用素材库中的**视频**资产（可在库内从本地上传 `.mp4`：文件先进入素材库，再由用户确认加入剪辑库），自己维护类别与标签。
3. 创建工单：用框架快速出片，或自定义配置；可按标签自动挑，也可手动指定素材。
4. 平台用 ffmpeg 拼接成片（不接外部模型）。
5. 审片：逐条通过/驳回，驳回可重做或废弃。
6. 任务中心：所有工单与生成进度。

**硬规则（不再讨论）：**

- 一个素材只属于一个类别；标签可以多个。
- 一条成片里同一个素材最多出现一次。
- 随机只在“生成/重做”时抽一次；抽中结果落库，重试不换素材。
- 一条工单的同一素材有“最多用几次”的上限（跨这一批的所有成片）。
- 素材不够时**整体拒绝创建**，并告诉用户最多能出几条；不自动放宽、不静默少出。
- 审片通过才进素材库；驳回/废弃的成片不进素材库。
- 看板、成片精修本期不做；字幕/BGM（ADR-0006）、段间转场/整段倍速/音量（ADR-0005）已于 2026-12-09 落地。

---

## 1. 产品壳与导航

### 1.1 顶部切换

- 顶栏放两个产品：`AI 工作台` / `混剪`。切换后进入各自首页。
- 进入混剪后，左侧导航只显示混剪四页：

| 导航 | 路由 | 页面码 |
|---|---|---|
| 剪辑素材库 | `/mixcut/assets` | `page:mixcut-assets` |
| 创建工单 | `/mixcut/create` | `page:mixcut-create` |
| 任务中心 | `/mixcut/tasks` | `page:mixcut-tasks` |
| 审片 | `/mixcut/review` | `page:mixcut-review` |

- 没有任一项混剪页面权限的人，看不到「混剪」切换。
- 只有部分页面权限时，导航只显示有权限的项；切换后落到第一个可见页面。
- 产品切换统一跳产品首页，不保留上一个产品的中间状态（避免两个产品各记一半）。

### 1.2 需要的前端骨架改动

现有模块注册表只认识 `nav.group`，不认识“产品”。需要一次性加：

1. `AppModule`（或 module 级）新增 `product?: 'ai' | 'mixcut'`，默认 `ai`。
2. `create-registry` 按 `product` 分组导航；路由仍全部注册。
3. `TopBar` 增加产品切换；`Sidebar` 只渲染当前产品的导航。
4. 产品首页映射：`ai → /studio`，`mixcut → /mixcut/assets`。
5. 回归测试：切产品后导航不串、路由守卫仍按页面码生效。

---

## 2. 页面：剪辑素材库

### 2.1 页面区块

```
PageHeader  剪辑素材库  ·  共 N 条        [从素材库添加] [管理类别/标签]
─────────────────────────────────────────────────────────────
类别 Tabs：全部 | 前段 | 中段 | 后段 | 失效        [搜索] [标签筛选]
─────────────────────────────────────────────────────────────
卡片网格（封面 / 名称 / 时长 / 类别徽标 / 标签 / 勾选）
─────────────────────────────────────────────────────────────
批量条（勾选后出现）：设类别 | 加标签 | 去标签 | 移出剪辑库
```

- **类别 Tabs**：来自可配置类别，默认内置前段/中段/后段；另有「失效」筛选。
- **标签筛选**：可多选，命中任一即显示（OR）。
- **卡片**：复用封面、悬浮预览、视频播放；“失效”条目加遮罩，显示“素材已失效”。
- **详情抽屉**：预览、改类别、改标签、打开原素材库条目；不含删除原片。
- **空状态**：引导“从素材库添加”。

### 2.2 交互

- **从素材库添加**（2026-12-11 起改为三步流程；代码已实现于本地 main 工作区，**未提交/未部署**）：
  1. **位置步骤**：先选目标产品 + 目录。默认取当前视图——文件夹视图预填当前产品/目录；产品根目录与「未归档」预填当前产品 + 空目录；产品墙与非产品视图默认「未归属产品 + 未归档」。
  2. **素材选择**：只列视频资产；目标位置在此锁定。打开选择器前先按 **精确 `productId` + `folderId`** 读取该位置已引用的原片 id：
     - 已添加 ≤200 条：作为排除集合交给服务端，已添加项完全不出现在候选与全选范围；顶部提示「已隐藏 N 条已在该位置的素材」。
     - 已添加 >200 条：不发送排除参数；已添加项显示「已在该位置」并禁用，全选跳过，顶部提示超过预过滤上限（降级，不静默伪装成空库）。
     - 读取失败：不排除、不禁用，提示「重复将在加入时跳过」。
     - 选择器内支持资产库**单标签**筛选（至多一个标签、不显示计数）与**全选当前页 / 取消全选**（翻页可再次全选并累计）；单次最多 200 条，手动选择与全选超限都整次拦截并提示。
  3. **确认分类**：位置只读；类别与混剪标签可编辑后提交 `POST /mixcut/assets`。提交时后端仍按「同产品 + 同目录、同原片唯一」跳过竞态重复，并汇总提示「加入 N 条，M 条重复」。
  - 选完素材后**不能原地改落点**，只能取消并重开（已选清空）。
  - 图片/音频/文本在加入接口直接拒绝。
- **本地上传**：在素材选择器（三步流程的步骤 2）内可从本地上传 `.mp4`；上传成功后自动进入已选，确认后按同一入库流程加入（见 §2.4）。
- **只收视频**：历史遗留的图片/音频/文本引用不进候选池（计数、窗口、手动补充的口径一致），避免估算说有几条、真建单时却挑不出来。
- **批量设类别/标签**：只改混剪自己的分类，不改素材库。
- **移出剪辑库**：只删混剪这条引用，不删素材库原片；已提交工单里已经选中的素材不受影响（工单存的是资产 id）。
- **失效素材**：原片被彻底删除或进回收站时，列表标失效；自动选择跳过；手动选择时禁止保存。
- **类别/标签管理**：见 §6.1。

### 2.3 接口

| 方法 | 路径 | 权限 | 作用 |
|---|---|---|---|
| GET | `/mixcut/taxonomy` | `mixcut:asset:read` | 类别 + 标签（含使用计数） |
| POST | `/mixcut/categories` | `mixcut:taxonomy:manage` | 新增类别 |
| PATCH | `/mixcut/categories/{id}` | `mixcut:taxonomy:manage` | 改名 / 排序 |
| DELETE | `/mixcut/categories/{id}` | `mixcut:taxonomy:manage` | 删除；被素材或框架使用时 409 |
| POST | `/mixcut/tags` | `mixcut:taxonomy:manage` | 新增标签 |
| PATCH | `/mixcut/tags/{id}` | `mixcut:taxonomy:manage` | 改名 / 排序 |
| DELETE | `/mixcut/tags/{id}` | `mixcut:taxonomy:manage` | 删除；被框架使用时 409，仅被素材使用时级联移除 |
| GET | `/mixcut/assets` | `mixcut:asset:read` | 分页列表：`categoryId / tagIds / q / invalid / page` |
| GET | `/mixcut/referenced-library-ids` | `mixcut:asset:manage` | 某目标位置已引用的原片 id：精确 `productId` + `folderId`（空串 = 未归属 / 未归档）、去重、按 id 升序、不分页；只返回 id，不返回元数据 |
| POST | `/mixcut/assets` | `mixcut:asset:manage` | 批量加入：`{libraryAssetIds, categoryId, tagIds, productId, folderId}`（空串 = 未归属 / 未归档）；同位置重复跳过，幂等 |
| PATCH | `/mixcut/assets/{libraryAssetId}` | `mixcut:asset:manage` | 改类别 / 标签 |
| DELETE | `/mixcut/assets/{libraryAssetId}` | `mixcut:asset:manage` | 移出剪辑库（只删引用） |
| POST | `/mixcut/assets/bulk` | `mixcut:asset:manage` | `{ids, action: setCategory\|addTags\|removeTags\|remove, ...}` |
| GET | `/mixcut/assets/{libraryAssetId}` | `mixcut:asset:read` | 详情（叠加实时素材信息） |

- 返回值里每条带 `libraryAssetId / name / duration / coverUrl / category / tags / valid`；
  名称、时长、封面、有效性来自本地投影表（`mixcut_asset_projections`）。素材状态变化时由
  素材库观察者即时同步，周期巡检兜底；列表/搜索/有效性筛选都在本地 SQL 完成。
- 加入时校验：资产可读、类别存在；不可读直接 400，不静默跳过。
- 从素材库选原片复用现有 `GET /library/selection`（硬过滤 `state=active`），不新做一套选片接口；本次为该接口新增 `excludeLibraryAssetIds`：重复参数编码的 `list[str]`，一次最多 200 条，超限 422（不静默截断）。排除条件在服务端 SQL 的 `count` 之前生效，`total` 与分页同口径（不会出现 total 虚高、最后一页为空）。
- 「已添加集合」由 `GET /mixcut/referenced-library-ids` 提供，权限与加入相同（`mixcut:asset:manage`）；选择器在它加载完成前不发候选请求（显示加载态）。目标位置为空（流程未开始/已取消）时不请求。
- 本地上传复用素材库的 `POST /library/assets/upload`（权限 `library:create`），不新增端点。

### 2.4 本地上传（2026-12-08 增补）

- **入口**：只在「剪辑素材库」页的「从素材库添加」三步流程的**素材选择器**（步骤 2，共享组件 `LibraryPicker`）内的「本地上传」按钮；目标位置在步骤 1 已确定。工单页段落编辑器的候选池选择器没有这个入口。
- **只收 `.mp4`**：文件选择器只提供 `.mp4`；非 mp4 在选择阶段就地失败、不发上传请求。上传弹窗的提示文案与体积提示按可上传类型生成，素材库原有入口（默认四类）的文案与行为不变。
- **复用现有上传链路**：走素材库的 `POST /library/assets/upload`（单文件 ≤ 300 MB、按内容去重、写对象存储），不新增端点、参数、权限码或数据库迁移；后端零改动，四份生成契约无需重生成。
- **加入方式**：上传成功后素材先落到素材库，并自动进入选择器已选；用户确认后进入「确认分类」步骤（位置在步骤 1 已锁定、只读；类别/混剪标签可编辑）→ `POST /mixcut/assets`。**不是**「上传即自动加入剪辑库」。上传的素材若已在该位置，服务端仍按同位置去重跳过。
- **落点前置（2026-12-11）**：打开选择器前先选目标产品 + 目录；选择器内目标锁定。上传流程沿用这一落点，不会在选完素材后换位置（要换只能取消重开）。
- **入库后**：只弹汇总提示（「已加入 N 条」，有重复时为「加入 N 条，M 条重复」），**不跳转、不清筛选、不改页码**，列表停在用户原来的位置。
- **权限**：打开弹窗与入库需要 `mixcut:asset:manage`；上传需要 `library:create`。缺 `library:create` 时按钮禁用并显示「需要资产库上传权限」。
- **共享组件边界**：上传入口、类型收窄、已选注入都是 `LibraryPicker` / `LibraryUploadModal` 的可选能力，未传时零渲染；封装、文本引用、生图、工作台等其它调用点行为不变。
- **2026-12-11 新增能力同样是 opt-in**：资产库单标签筛选、全选当前页、按位置排除（`excludeLibraryAssetIds` / `excludeLoading`）、顶部提示与专用空态都由 `LibraryPicker` 的可选 props 控制，默认关闭；仅剪辑素材库页启用。封装成员、文本引用、配乐三个调用点不传这些 props，界面与请求参数保持不变；200 条上限也只由本页传入。

---

## 3. 页面：创建工单

### 3.1 页面区块

顶部：

```
[用框架] [自定义]       工单名 ______      审片人 [默认自己 ▾]
```

**用框架（快速三步）：**

1. 选产品（一单只混一个产品）。
2. 选框架卡片（名称 / 段数 / 上限 / 最近使用）+ 出几条。
3. 看“预计可出 N 条”与缺口，提交。

**自定义（单页）：**

```
左：片段顺序
  [1] 前段 · 标签[钩子] · 文件夹/手选例外      ↑ ↓ 删除
  [2] 中段 · 标签[产品介绍][卖点演示] ...
  [+ 加一段]
中：每段范围（类别 / 文件夹 / 标签 + 手动补充/取消）+ 出几条
右：预计可出 N 条 / 每段可用数
    [输出设置（后续，占位）]
    [保存为框架]  [提交工单]
```

- 段卡片是同一个组件，框架编辑也复用它（避免两套 UI）。
- v2 取代：不再有 `自动/手动` 开关。每段用「类别（硬边界）+ 文件夹（可选）+ 标签（可选）」圈候选池，再叠加手动补充/取消（详见 2026-12-02 范围 spec）。
- 手动补充/取消按素材库原片 id 记录：补充必须落在当前产品 + 段类别内，取消优先于补充；同一原片同时出现在两边报冲突。
- 段顺序用上移/下移按钮，不做拖拽。
- 输出设置区不再使用「烧录字幕」占位；字幕在工单媒体区上传（ADR-0006）。
- 审片人下拉默认创建者；候选 = 有审片权限的用户。

**2026-12-09 增补：当前实现口径**（不改上文的设计意图，只记录已验收的落地行为）

- 入口为「用框架 / 自定义」双 Tab，默认「用框架」；`?reuse=` 复用路径**不显示 Tab**，直接按来源工单预填。切换 Tab 不清空输入、不重挂载面板，已选框架信息保留（自定义模式的「选择框架」按钮显示已选名称）。
- 用框架模式在面板顶部内联框架卡片；自定义模式保留「选择框架」弹窗。两处共用同一个框架卡片实现（`FrameworkPicker`），应用框架只有一个入口（`applyFramework`）。
- 预估结果旁常驻提示「预估仅供参考，以提交时素材为准」（不随预估状态条件渲染）。
- 提交被拒（素材不足 409）时，错误提示会展开「最多可出 N 条」与每段「段 X 差 Y 条（候选 Z）」。
- 两个上限输入的夹紧口径：成片时长上限的上界**只取运维全局值**（建单页与草稿弹窗用预估响应的 `globalCutMaxDurationSec`，框架编辑器用只读 `GET /mixcut/limits`）；全局值加载中/缺失/失败时不夹上界，并显示「暂时拿不到全局上限」的中性提示；留空表示继承全局。同一素材上限夹到 1–50 并取整。
- 布局口径：页头与 Tab 条不随入口切换位移；框架入口区为固定高度（窄屏 256px / 桌面 288px），列表超长时内部滚动。
- 草稿编辑弹窗同样可编辑这两个上限（成片上限上界仍只取预估响应的运维全局值）。
- 段级「片段时长（秒）」已按 ADR-0004 暴露：留空=整条原片；填了则从镜头边界随机取入点（无缓存/失败回退 `start=0`，素材更短时按实际长度）。框架配方与草稿同样保留该字段。

### 3.2 预计可出几条

- 输入变化后调用预估接口；显示“可出 N 条”和每段“可用 X 条”。
- 提交时如果 N < 请求条数，直接 409，返回 `maxCuts` 和缺口，不创建工单。
- 预估和提交使用同一个种子，保证“看到几条就能出几条”。
- 范围由工单产品 + 每段「类别 / 文件夹 / 标签」决定；单段候选池上限 5000 条、手动补充/取消各 500 条（运维可调）。v2 取代：v1 的「范围留空 = 整个剪辑素材库、勾选最多 500 条」已删除。

### 3.3 接口

| 方法 | 路径 | 权限 | 作用 |
|---|---|---|---|
| GET | `/mixcut/frameworks` | `mixcut:framework:read` | 我的框架；管理员可看全部 |
| POST | `/mixcut/frameworks` | `mixcut:framework:write` | 新建框架 |
| GET | `/mixcut/frameworks/{id}` | `mixcut:framework:read` | 框架详情 |
| PATCH | `/mixcut/frameworks/{id}` | `mixcut:framework:write` / `:manage:any` | 编辑 |
| DELETE | `/mixcut/frameworks/{id}` | `mixcut:framework:write` / `:manage:any` | 删除；已下工单靠快照不受影响 |
| GET | `/mixcut/limits` | `mixcut:framework:read` 或 `mixcut:order:create`（任一） | 只读的运维范围限制：`{cutMaxDurationSec}`；框架编辑器用它做成片上限的输入上界（ADR-0003） |
| GET | `/mixcut/reviewers` | `mixcut:order:create` | 审片人候选（有审片权限的用户） |
| POST | `/mixcut/orders/estimate` | `mixcut:order:create` | 预估：`{productId, frameworkId?/config?, cutCount}` → `{maxCuts, previewSeed, segments, shortages, minDurationSec?, maxDurationSec?, cutMaxDurationSec?}` |
| POST | `/mixcut/orders` | `mixcut:order:create` | 创建草稿或直接提交：`{title, productId, reviewerId?, frameworkId?/config?, cutCount, previewSeed?, submit}` |
| PATCH | `/mixcut/orders/{id}` | `mixcut:order:update` | 只改草稿 |
| POST | `/mixcut/orders/{id}/submit` | `mixcut:order:update` | 草稿 → 排队生成 |

- 框架下单时服务端读取框架配置并**复制**进工单；之后改框架不影响这张工单。
- “保存为框架”= 把当前自定义配置提交到 `POST /frameworks`，名称必填。
- 框架校验：段非空、类别存在、标签存在、上限 ≥1；v2 起框架不存文件夹与手选例外，产品在工单上选择。

---

## 4. 页面：任务中心

### 4.1 页面区块

```
筛选 Tabs：全部 | 草稿 | 生成中 | 失败 | 待审 | 已完成 | 已废弃      [只看我的]
─────────────────────────────────────────────────────────────
工单卡片：
  标题 · 创建人 · 时间
  出 5 条 / 已出 3 条 · 进度条
  状态徽标
  操作：继续编辑（草稿）| 取消生成（生成中）| 重试失败 | 去审片 | 查看结果
```

- 卡片点击进入**工单详情页**（`/mixcut/tasks/:orderId`，同一页面码，不新增导航）。
- 详情：每条片子的序号、状态、进度、成片；操作与卡片一致。
- 生成中自动轮询（复用任务中心 2.5s 的轮询范式），完成后停止。
- “去审片”跳 `/mixcut/review/:orderId`（有审片权限且是该工单审片人/管理员）。
- “查看结果”打开已通过的成片（素材库条目）。

### 4.2 接口

| 方法 | 路径 | 权限 | 作用 |
|---|---|---|---|
| GET | `/mixcut/orders` | `mixcut:order:read` (+`:read:any`) | 列表：`status / mine / page` |
| GET | `/mixcut/orders/{id}` | `mixcut:order:read` (+`:read:any`) | 详情 + 每条 cut 的进度与当前成片 |
| POST | `/mixcut/orders/{id}/cancel` | `mixcut:order:update` | 草稿/生成中取消；临时成片删除 |
| POST | `/mixcut/cuts/{id}/retry` | `mixcut:order:update` | 渲染失败重试；素材与顺序不变 |
| GET | `/mixcut/cuts/{id}/video` | `mixcut:order:read` (+`:read:any`) | 播放当前临时成片（审核用） |

- 列表仅返回当前用户可看的工单：本人、被指派为审片人的、或持 `:read:any`。
- 进度字段：`rendered / total`、当前 cut 的 `progress`。

---

## 5. 页面：审片

### 5.1 页面区块

```
待审工单列表（卡片） → 点进审核工作台
─────────────────────────────────────────────────────────────
审核工作台：
  顶部：工单名 · 出 N 条 · 已通过 X / 已驳回 Y · [一键全部通过]
  卡片网格（每条成片）：
    第 1 条 · 时长 · 第 1 次生成
    <video 播放器>
    [通过] [驳回] [编辑成片（灰）]
  底部：全部处理完 → 返回列表
```

- 驳回弹窗：必填一句原因；选择“用原配置重做”或“废弃这条”。
- 重做替换原位置，生成新版本；旧版本保留在记录里，不在列表里并排。
- 通过即入库；入库失败则该条保持待审并提示，可重试。
- 一键全部通过只处理仍在待审的条目；逐条结果返回，失败的不隐藏。
- “编辑成片”本期只占位。

### 5.2 接口

| 方法 | 路径 | 权限 | 作用 |
|---|---|---|---|
| GET | `/mixcut/review/orders` | `mixcut:review` | 指派给我的待审工单；管理员可看全部 |
| GET | `/mixcut/orders/{id}/review` | `mixcut:review` | 审核数据：每条 cut、当前 attempt、视频地址、历史结论 |
| POST | `/mixcut/cuts/{id}/review` | `mixcut:review` | `{decision: approve\|reject, reason?, onReject?: remake\|discard}` |
| POST | `/mixcut/orders/{id}/review/approve-all` | `mixcut:review` | 批量通过；返回逐条结果 |

- `approve`：调用入库口 → 成功后才置为通过；失败返回 502 并保持待审。
- `reject + remake`：该条回排队，用新种子重新选材；工单回到“生成中”。
- `reject + discard`：该条废弃，临时文件删除；其余条继续审。
- 所有条终态后：至少一条通过 → 工单“已完成”；全部废弃 → “已废弃”。

---

## 6. 共享弹窗与抽屉

### 6.1 类别/标签管理

- 入口：剪辑素材库右上角。
- 两个 Tab：类别、标签；列表显示名称、排序、被多少素材/框架使用。
- 新增、改名、排序；删除按 §2.3 的守卫。
- 默认数据：前段、中段、后段；标签初始为空或由管理员预置。

### 6.2 框架管理抽屉

- 入口：创建工单页“管理框架”。
- 列表（我的；管理员可切全部）、新建、编辑、删除。
- 编辑器复用“自定义工单”的段编辑组件。
- 2026-12-09 增补：框架配方现包含**成片时长上限**（`limits.cutMaxDurationSec`），与「同一素材最多用」并列可编辑；输入上界来自只读 `GET /mixcut/limits`（加载/失败/缺失时不夹上界），随配方保存。决策、备选与回滚见 `docs/adr/0003-framework-recipe-includes-cut-max-limit.md`；服务端 `validate_framework_config` 仍是最后闸门。
- 删除框架不影响已创建工单（工单是快照）。

### 6.3 手动补充/取消

- 段编辑器的「手动补充/取消」打开：只列当前产品 + 该段类别下、有效的剪辑素材；支持搜索/标签筛选；多选。
- 补充/取消按素材库原片 id 记录，各最多 500 条（运维可调）；同一原片同时出现在两边报冲突；候选不足时报“该段最多几条”。

---

## 7. 数据模型

| 表 | 关键字段 | 说明 |
|---|---|---|
| `mixcut_categories` | id, name, sort_order, created_at | 类别，默认三条；全局 |
| `mixcut_tags` | id, category_id, name, sort_order, created_at | 二级标签：挂在类别下；`(category_id, name)` 唯一，同名可跨类别 |
| `mixcut_assets` | **id (PK)**, library_asset_id, product_id, folder_id, category_id?, created_by, created_at | v2 取代：一条**引用行**；`(product_id, folder_id, library_asset_id)` 唯一；`category_id` 可空 = 未分类；v1 的「library_asset_id 作主键」已删除 |
| `mixcut_asset_projections` | **library_asset_id (PK)**, name, kind, duration_sec, width, height, has_audio, has_cover, valid, library_state, synced_at | 素材元数据本地投影；列表/搜索/有效性判断只查它 |
| `mixcut_asset_tags` | mixcut_asset_id, tag_id | 标签挂在**引用**上；`(mixcut_asset_id, tag_id)` 唯一 |
| `mixcut_frameworks` | id, name, owner_id, config(JSON), created_at, updated_at | 框架；个人，管理员可管全部 |
| `mixcut_orders` | id, title, owner_id, reviewer_id, framework_id?, **product_id**, config(JSON), cut_count, seed, status, error, state_version, submitted_at, finished_at | 产品必填；下单时复制框架配置并叠加本单段范围；v2 取代：v1 的 `scope(JSON)` 已删除 |
| `mixcut_cuts` | id, order_id, index, status, seed, picks(JSON), created_at | 一条片；`picks` 含每段最终素材与事实 |
| `mixcut_renders` | id, cut_id, attempt, status, progress, temp_key, duration, error_code, error, library_asset_id, started_at, finished_at | 每次渲染尝试 |
| `mixcut_reviews` | id, cut_id, render_id, reviewer_id, decision, reason, created_at | 审核历史 |
| `mixcut_cut_assets` | cut_id, segment_key, asset_id | 供引用检查、批次用量统计 |

v2 另新增 `mixcut_products` / `mixcut_folders` / `mixcut_segment_pools`（段候选池快照），字段见 2026-12-02 范围 spec §数据模型（`docs/superpowers/specs/2026-12-02-mixcut-asset-scope-design.md:92-181`）。

**配置文档（v2；框架 / 工单共用同一版本号）：**

框架配置（产品无关，不存文件夹与手选例外）：

```jsonc
{
  "schemaVersion": 2,
  "segments": [
    { "key": "s1", "categoryId": "cat_front", "tagIds": ["tag_hook"] }
  ],
  "limits": { "assetMaxUsesPerOrder": 2 },
  "settings": { "burnSubtitles": false }
}
```

工单配置（框架配方快照 + 本单每段范围）：

```jsonc
{
  "schemaVersion": 2,
  "segments": [
    { "key": "s1", "categoryId": "cat_front", "tagIds": ["tag_hook"],
      "folderIds": [], "includeAssetIds": [], "excludeAssetIds": [] }
  ],
  "limits": { "assetMaxUsesPerOrder": 2 },
  "settings": { "burnSubtitles": false }
}
```

- v2 取代：`schemaVersion: 1`、`mode`、`assetIds`、`scopeAssetIds`、旧 `scope` 语义均已删除；段范围由 `categoryId`（硬边界）+ `folderIds` / `tagIds`（软边界）+ `includeAssetIds` / `excludeAssetIds` 表达。
- `settings` 本期只占位，不参与渲染。
- 投影表是派生数据：加入剪辑库时写入；素材删除/恢复时由素材库观察者同步；`mixcut.projection.refresh` 周期巡检补齐缺失与过期行。渲染前仍以素材库实时查询为准。
- 一个素材一条成片最多一次是代码不变量，不是配置项。

---

## 8. 状态流转

### 8.1 工单

```
draft ──submit──▶ rendering ──全部渲完──▶ pending_review ──▶ completed
  │                   │                        │
  │                   ├─有失败──▶ failed ──retry──▶ rendering
  └──cancel───────────┴──────────────────────────▶ discarded
                                                 （全部驳回/废弃）
```

- `failed`：只要有一条渲染失败就停在这里；重试失败条目后回 `rendering`。
- `pending_review`：所有条目都渲完且无失败。
- `completed`：至少一条通过，其余通过或废弃。
- `discarded`：全部废弃或取消。

### 8.2 单条

```
queued ─▶ rendering ─▶ pending_review ─▶ approved
              │               │
              ├─失败─▶ failed  ├─驳回+重做─▶ queued（新种子/新尝试）
              │        │       └─驳回+废弃─▶ discarded
              └─retry──┘
```

- 通过：入库成功后才置 `approved`（带 `library_asset_id`）。
- 重做：同一序号，新 attempt，新种子；旧 attempt 保留在 `mixcut_renders` / `mixcut_reviews`。
- 重试：同一 picks、同一种子，只重渲。

---

## 9. 生成、随机与上限

1. 提交时生成一个工单种子；每条 cut 由 `(seed, cutIndex)` 派生子种子。
2. 逐条生成：每段在候选里随机取一条，跳过本条已用、跳过达到批次上限的素材。
3. 任一段取不到 → 整体不创建，返回“最多能出 K 条”和缺口段。
4. `picks` 落库后，渲染只用它；重试不重新抽。
5. “重做”生成新种子和新 picks；旧 picks 从上限统计里释放。
6. 批次上限统计以“当前未废弃条的 picks”为准；历史 attempt 不计。

**预估**：同一套算法用 `previewSeed` 干跑，返回 `maxCuts`；提交带同一个 `previewSeed`，保证预估与实际一致。范围为空 = 当前全部有效剪辑素材。

**成片时长上限**（ADR-0002 / ADR-0003）：工单与框架配方都可设 `limits.cutMaxDurationSec`，生效值 = min(本单/配方, 运维全局)，只能收紧；输入界面的上界只取运维全局值（建单/草稿来自预估响应，框架编辑器来自只读 `GET /mixcut/limits`），缺失/失败时不夹上界（见 §3.1 增补）。

---

## 10. 渲染、临时文件与入库

- 渲染 worker：`@register_handler("mixcut.render")`，一次只跑一条，失败不自动重试。
- 输出先写临时对象存储前缀 `mixcut/tmp/<order>/<cut>/<attempt>.mp4`；审核通过后入库、删除临时文件；废弃/取消删除临时文件。
- 定时清理超过 24 小时的临时文件（periodic job）。
- 入库：
  - `sourceKey = mixcut:<orderId>:<cutId>:<attempt>`，每次尝试唯一；
  - `origin=mixcut`：**代码已实现并通过独立验收；已提交（`dd73cb71`）、尚未部署，生产存量回填迁移尚未执行**。
    - 枚举新增 `mixcut`；内部入库端口 `IngestRequest.origin` 可选、默认 `generated`，未知值在写入前被拒；HTTP `POST /assets/from-generation` 不暴露 origin（`api/src/modules/library/schema.py:117`、`api/src/core/ports/library_ingest.py:102`、`api/src/modules/library/ingest.py:270-276`）。
    - 混剪审片通过入库显式传 `origin="mixcut"`，`sourceKey` 前缀为 `mixcut:`（`api/src/modules/mixcut/orders.py:948`）。
    - 同内容秒传命中既有资产时保留原 origin，不改写；前端只把 `mixcut` 显示为「混剪成片」，不加来源筛选；四份契约已由 `export-openapi` 重新生成并通过 `--check`。
    - 存量回填由 Alembic 数据迁移 `c4f8a1d29b60_backfill_mixcut_origin.py` 完成：只回填 `origin='generated'` 且 `library_asset_generation.source_module='mixcut'` 的资产；不使用 `mixcut_renders.library_asset_id`，`source_key` 前缀只作核对；`downgrade()` 不做无条件反向改回，回滚靠备份。**该迁移尚未在生产执行**，执行前需部署代码、备份、预览数量并取得批准。
  - 通过审片后由 `confirm_generated` 置为**个人库可用（active）**状态（`api/src/modules/library/ingest.py:607-618`）；默认入库仍是草稿；
  - 名称 = 工单名 + “-第 N 条”；不带标签，用户可自行整理。
- 引用检查：工单处于 `draft / rendering / failed / pending_review` 时，`mixcut_cut_assets` 阻止原片彻底删除；工单完成/废弃后释放。剪辑素材库的引用**不阻止**删除，失效条目按 §2.2 处理。

---

## 11. 权限与页面码

### 11.1 页面

| 页面码 | 路由 |
|---|---|
| `page:mixcut-assets` | `/mixcut/assets` |
| `page:mixcut-create` | `/mixcut/create` |
| `page:mixcut-tasks` | `/mixcut/tasks` |
| `page:mixcut-review` | `/mixcut/review` |

### 11.2 接口权限

| 权限码 | 含义 | 归属页面 |
|---|---|---|
| `mixcut:asset:read` | 看剪辑素材库/分类/标签 | assets, create |
| `mixcut:asset:manage` | 加入/移出/改类别标签 | assets |
| `library:create` | 在剪辑素材库内上传新原片（复用素材库上传接口） | assets |
| `mixcut:taxonomy:manage` | 增删改类别/标签 | assets |
| `mixcut:framework:read` | 看自己的框架 | create |
| `mixcut:framework:write` | 增改删自己的框架 | create |
| `mixcut:framework:manage:any` | 管理所有人的框架 | create |
| `mixcut:order:create` | 创建/预估/选审片人 | create |
| `mixcut:order:read` | 看自己的或被指派的工单 | tasks, review |
| `mixcut:order:read:any` | 看所有工单 | tasks, review |
| `mixcut:order:update` | 改草稿/提交/取消/重试 | tasks |
| `mixcut:review` | 审片（通过/驳回/批量） | review |

- 审片人候选 = 持 `mixcut:review` 的用户；需要一个“按权限列用户”的小能力（现有权限目录只支持按用户查权限）。
- `GET /mixcut/limits` **不新增权限码**：复用 `mixcut:framework:read` 或 `mixcut:order:create`（any-of）。该全局值本已通过预估响应暴露给建单者；决策见 ADR-0003。
- 页面权限决定顶栏切换是否出现：任一 `page:mixcut-*` 可见即出现。

---

## 12. 需要的小范围改动（不改变现有功能）

1. **前端骨架**：模块 `product` 字段 + 顶栏产品切换 + 侧栏按产品过滤（§1.2）。
2. **入库口**：增加受信任的“确认/激活”能力，让审片通过的成片进入个人库可用状态；默认草稿行为不变。
3. **权限目录**：增加“按权限码列用户”，供审片人下拉。
4. **错误码**：与 `export` 共用 9 号段（媒体生产），`seq` 避开已占用的 1、2；按仓库错误码规范声明。
5. **契约**：新模块四份生成物（openapi / API.md / schema.ts / permissions.ts）随导出更新。
6. **引用检查**：`ModuleSpec.library_reference_sources` 声明 `mixcut_cut_assets`。

---

## 13. 本期不做

- 看板、成片精修（仍待产品确认）；手动入点/出点（镜头边界随机入点 + 片段时长见 ADR-0004）。
- 字幕烧录/BGM（ADR-0006）与段间转场/整段倍速/音量（ADR-0005）已实现，不再属于本期不做。
- 成片在线编辑（只留按钮位置）。
- 框架/素材的团队共享与协作。
- 移动端专门适配（沿用桌面壳）。
- 自动重试、通知推送、导出到本地。

---

## 14. 验收清单

**剪辑素材库**
- 从素材库加入：先选产品 + 目录 → 选素材（该位置已添加的原片不出现；>200 条时显示但禁用并提示）→ 确认分类（位置只读）。重复加入不产生两行。
- 选择器内可按资产库单标签筛选（不显示计数）、全选当前页/取消（跨页累计）；单次最多 200 条，超限整次拦截并提示。
- 从本地上传 `.mp4`：先进入素材库并自动成为选择器已选，确认后加入剪辑库；非 mp4 在选择阶段被拒。
- 改类别/标签只影响剪辑库；原片删除后条目标失效，自动选择跳过。
- 被素材或框架使用的类别/标签不能删。

**创建工单**
- 框架三步：选产品 → 选框架 → 填 3 条 → 预估 3 条 → 提交成功。
- 自定义：每段按类别/文件夹/标签圈范围，可手动补充/取消；范围不足时提示最多几条。
- 素材不足：提示最多 2 条，不创建工单。
- 保存为框架后，下次可直接选用。

**任务中心**
- 草稿可继续编辑；生成中可取消；失败可重试（素材不变）。
- 进度自动刷新；完成后状态变“待审”。

**审片**
- 逐条通过；一键通过剩余；驳回填原因。
- 重做替换同一序号，新片素材组合不同；废弃进回收逻辑（临时文件删除）。
- 通过的成片出现在素材库个人库；素材库删除原片不会影响已入库成片。

**权限**
- 只给“创建工单”不给“审片”的人看不到审片页、接口 403。
- 审片人下拉只出现有审片权限的人。

---

## 15. 默认口径（评审时如无异议按此实现）

1. 审片通过的成片进**个人库、可用状态**；共享仍走素材库现有流程。
2. 剪辑素材库的引用不阻止原片删除；进行中的工单阻止；失效条目可见可移除。
3. 框架默认私有，管理员可管理全部；团队共享后续再做。
4. 删除框架不影响已创建工单（工单存快照）。
5. 类别/标签被使用时禁止删除；改名/排序随时可做。
6. 批量通过逐条返回结果；入库失败的单条保持待审。
7. 临时成片保留 24 小时，超时清理；通过/废弃立即清理。
8. 工单名可空，默认“未命名工单-日期”；成片名 = 工单名 + 序号。
---

## 16. 工程取舍与触发条件

**数据库**
- 本地开发使用 Docker PostgreSQL 专用库；单元测试默认临时 SQLite，CI 额外用 PostgreSQL 跑混剪用例（JSON、时间、随机选材、审片状态机）。
- 触发升级：其余模块的 SQLite/PG 分叉开始影响发布时，再把更多用例迁到 CI PostgreSQL。

**框架 JSON 完整性**
- 第一阶段保留 JSON；保存时由 `validate_framework_config` 校验，删除类别/标签时由 `_framework_usage` 扫描全部框架，二者共用同一类判据。
- 不拆 `mixcut_framework_segments` 的理由：当前框架数量与段数都小，拆表会把「编辑一个配置」变成多表事务。
- 触发拆表：需要按段查询/统计框架、单账号框架数量达到数千、或出现并发编辑冲突。

**渲染资源**
- 已有：单条 ffmpeg 900 秒超时、worker 并发上限、每账号同时渲染工单数、每账号临时成片存储上限、24 小时临时回收。
- 输入按不可信处理：不经过 shell、只读本地临时文件、ffmpeg 使用 `-nostdin`。
- 延后：Windows Job Object / cgroup 级 CPU、内存、进程数硬限制。触发条件：出现用户上传异常媒体导致 worker 内存或 CPU 被单条渲染拖垮。

**产品壳与审片人目录**
- 两个产品继续用 `product` 字段；产品数增长到需要独立导航/权限/构建时，升级为多应用壳，不再堆字段。
- 审片人目录当前遍历用户求有效权限；出现明显延迟或用户规模上千时，加权限投影或缓存。
- 不引入 Temporal/Celery 等外部工作流引擎；保持现有队列 + 状态机 + 启动恢复。
