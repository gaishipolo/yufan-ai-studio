# 混剪工作台 · 架构方案（最终版）

> 状态：**设计已收口**，待实施
> 日期：2026-11-30
> 配套：[开源参考调研](./MIXCUT_OPEN_SOURCE_REFERENCE_2026-11-30.md)、[术语表](../CONTEXT.md)、[决策记录](./adr/)
> 决策来源：2026-11-30 的 23 轮设计评审（grill）＋ GitHub 开源项目横向调研

---

## 0. 一句话结论

**在当前仓库继续开发，不重新起项目。** 混剪工作台作为一个新的业务垂直切片
（`api/src/modules/mixcut/` + `studio/src/{modules,entities,features}/mixcut/`）长出来，
复用现有的账号权限、素材库底座、队列、存储、媒体探测与契约导出机制。

用户拍板的三个前提：

| 决策 | 结论 |
|---|---|
| 与现有工作台的关系 | **同一套账号权限、同一个后端进程部署** |
| 是否自己出片 | **平台自己渲染**：选材 → 拼时间线 → ffmpeg 出片 |
| 素材库口径 | **另起一套剪辑专用素材库**（字节共享、元数据独立） |

评审过程中进一步收口的五件事（详见 [§10](#10-评审结论索引)）：

1. 产出形态是**混合** —— 规则出初稿，人工微调后渲染
2. 一条工单 = **一批**片子；驳回**只重渲那一条**
3. 规则是**确定性**的、可发布可复用的一等对象
4. 时间线用**顺序派生**，不用绝对时间戳
5. **混剪工单自己就是任务中心**，不接现有任务中心（不改动任何现有模块）

---

## 1. 为什么是「继续做」而不是「重新开发」

### 1.1 需要的底座，这个仓库已经有了

| 混剪需要的能力 | 仓库现状 | 结论 |
|---|---|---|
| 账号 / 角色 / 权限点 | `modules/identity` + `core/permissions.py` + 页面码/接口码分离 | 直接用 |
| 队列与后台执行 | `infra/queue`（db / memory 双驱动）+ `workers.py` 的 `register_handler` | 直接用 |
| 存储（本地 / S3） | `infra/storage`（local / s3 / static_token）+ 现签 URL | 直接用 |
| 媒体探测 / 抽帧 / 浏览器预览派生 | `infra/media_probe.py`（已带 `imageio_ffmpeg`） | 直接用 |
| 视频转码 / 分块物化 | `modules/library/service.py:667` 已有「分块物化 → ffmpeg 转码 → 写回派生 key」 | 参考复用 |
| 生成结果入库 | `core/ports/library_ingest.py` 的 `ingest_generated()` | 直接用 |
| 资产删除前的引用检查 | `core/ports/library_references.py`（声明式 + fail-closed） | 混剪接进去 |
| 契约四份单一来源 | `app export-openapi` → openapi.json / API.md / schema.ts / permissions.ts | 自动获得 |
| 架构守卫 | `tests/test_architecture.py`（AST 静态检查） | 自动获得 |

### 1.2 重新开发要重写的东西

账号体系、角色权限、后台队列、存储抽象、媒体探测、统一响应与错误码、契约导出、
审计留痕、指标、前端请求内核与权限守卫、任务中心聚合 —— **API 侧 6 万行 + 前端 6.6 万行**
里与混剪直接相关的部分要重写，而这些重写**不产生任何混剪特有的业务价值**。

### 1.3 仓库里没有的（必须新增的三块）

调研确认（`docs/MIXCUT_OPEN_SOURCE_REFERENCE_2026-11-30.md`）：

> 仓库里 `in_point` / `out_point` / `segment` / `EDL` 全仓零命中；
> `library_assets` 只有整条资产的 `width/height/duration/has_audio`，**无任何片段级字段**。

1. **片段级资产模型**
2. **时间线数据结构**
3. **多段合成执行路径**

这三块是纯新增。模板封装能复用的是它的「草稿 + 发布快照」范式，**不是**它的执行语义 ——
`template_pack` 的槽位是**并列参考素材**（一槽一张、`max` 恒为 1），不是时间上顺序排列的片段。

---

## 2. 模块落位

### 2.1 后端

```
api/src/modules/mixcut/
├── __init__.py          # ModuleSpec：router / permissions / pages / jobs
├── models.py            # ORM 实体
├── schema.py            # Pydantic 契约（camelCase）
├── service.py           # 工单 / 批次 / 审片 的业务逻辑
├── router.py            # HTTP 路由
├── permissions.py       # 权限点声明
├── enums.py             # 工单状态 / 片子状态 / 审片结论 / 规则参数枚举
├── errors.py            # 模块错误码（HTTP×100 + 模块号段×10 + 序号）
├── assets.py            # 剪辑素材库：上传 / 引用 / 可见性 / 预览派生
├── rules.py             # 混剪规则：草稿 / 发布快照 / 参数校验
├── normalize.py         # 规则参数 → 规范时间线（纯函数）
├── lower.py             # 规范时间线 → ffmpeg 计划（纯函数）
├── render.py            # 渲染 worker（@register_handler("mixcut.render")）
├── review.py            # 审片：判定 / 驳回 / 单条重渲
└── media_facts.py       # 媒体事实读取（时长/尺寸/音轨），只读、不碰文件
```

依赖方向遵守仓库既有约束：`api（装配）→ modules → generation → db / infra / core`。
**业务模块之间禁止互相 import**，跨模块一律走 `core/ports/` 的注入口。

混剪需要用到现素材库的地方，**全部走已有注入口**，不 import `modules/library`：

| 需要什么 | 走哪个口 |
|---|---|
| 读资产元数据与可读性 | `core/ports/library_lookup.py` |
| 把成片送进素材库 | `core/ports/library_ingest.py` 的 `ingest_generated()` |
| 声明「我在用某资产」，挡住删除 | `core/ports/library_references.py` 的 `bind_library_reference_sources()` |
| 媒体探测 / 预览派生 | `infra/media_probe.py`（底层，可直接用） |

### 2.2 前端

```
studio/src/
├── modules/mixcut/       # module.ts：路由 + 导航 + 权限（一个功能一个目录）
├── entities/mixcut/      # 领域实体：types + api + queries + ui
├── features/mixcut/      # 交互块：时间线编辑器、选材器、规则表单
└── pages/mixcut/         # 页面组装
```

**不引入第三方剪辑库**（见 [§7.1](#71-不引入-remotion)）。

---

## 3. 数据模型

### 3.1 剪辑素材库

**不复用 `library_assets`**，另起一套。原因：混剪素材带**片段级语义**（入出点、顺序），
与生成产物的「整文件资产」语义不同；复用会让 `library_assets` 背上剪辑专用字段，污染现有 12 张表的判据。

但**字节共享** —— 沿用现素材库的内容寻址布局 `library/blobs/<前2位>/<sha256><ext>`，
同一份字节物理只有一份。**元数据独立** —— 剪辑素材有自己的表与生命周期。

| 表 | 关键字段 | 说明 |
|---|---|---|
| `mixcut_assets` | id, owner_id, name, kind, state(draft/active/trash), visibility(personal/group/team), storage_key, cover_key, duration_sec, width, height, has_audio, source(linked/uploaded) | 一行一个可剪辑素材 |
| `mixcut_asset_groups` | asset_id, group_id | 小组归属 |
| `mixcut_tags` / `mixcut_asset_tags` | tag_id, asset_id | 标签 |

**与现素材库的关系**：`source=linked` 的行引用一个 `library_assets.id`，
**`storage_key` 直接沿用那一行的 key**，字节不复制。生命周期各自独立。

**可见性判据照抄** `modules/library/access.py` 的 `active_visible_clause` / `tab_clause` / `can_read` 口径，
不重新发明，并加一条对照测试锁住两库口径一致。

#### 不变量（引用计数挡删除）

剪辑素材引用了现素材库某资产的字节，而那个资产被「彻底删除」会让字节消失。
因此混剪必须**向 `library_references` 声明引用来源**：

> 只要有剪辑素材在用，现素材库那条资产就**不允许彻底删除**（进回收站可以）。

仓库这套机制是 **fail-closed** 的：漏声明来源 → 删除检查返回不完整 → 直接 503 拒绝删除。
所以这不是可选优化，是**接不对就删不掉**的硬要求。

### 3.2 混剪规则（可发布可复用的一等对象）

照抄 `template_specs` / `template_spec_versions` 的「草稿 + 发布快照」范式。

| 表 | 关键字段 | 说明 |
|---|---|---|
| `mixcut_rules` | id, name, owner_id, status(draft/published), tags | 规则草稿 head |
| `mixcut_rule_versions` | id, rule_id, version, params(JSON), published_at | **发布快照，只插不改** |
| `mixcut_rule_tags` | rule_id, tag_id | 规则分类 |

**规则参数表（九项）** —— 结构化、确定性、无嵌套：

| 组 | 字段 | 说明 |
|---|---|---|
| **选片** | `pick_count` | 取几条素材 |
| | `pick_filter` | `{ tags[], kind, duration_range: {min,max} }`，与素材库现有字段对齐 |
| | `pick_order` | 排序依据（创建时间 / 时长 / 名称） |
| **切段** | `segment_duration_sec` | 每条切多长 |
| | `segment_source` | **符号化**：`{from: 0, duration: 3}` / `{from: -5}` / `{from: 'start'}` |
| **画布** | `canvas_size` | 输出分辨率 |
| | `canvas_ratio` | 宽高比 |
| **音频** | `audio` | `{ mode: source|replace|mix, assetId, volume }` —— **一个对象，不拆两字段** |

**两个从开源调研来的修正**：

- **音频合并成一个对象。** editly 有四种重叠的音频机制（layer audio / keepSourceAudio /
  global audioTracks / audioFilePath），调研的判断是「一件事四种说法」是反面教材。
  我们的 `bgm_asset_id` + `bgm_volume` 两字段已经违规，合并为 `audio` 对象。
- **入出点符号化。** `from: -5` 表示最后 5 秒（Python 切片惯例），让规则作者不必算绝对秒数。
  但**不引入表达式语言** —— 不接受 `"duration - 5"` 这种字符串。

### 3.3 剪辑工单、批次与时间线

| 表 | 关键字段 | 说明 |
|---|---|---|
| `mixcut_orders` | id, title, owner_id, reviewer_id, rule_version_id, status, priority, due_at, overrides(JSON), created_at | **一条工单 = 一批片子** |
| `mixcut_cuts` | id, order_id, index, status, title | **批次里的第 N 条片子** |
| `mixcut_timeline_segments` | id, cut_id, order_index, asset_id, in_point, out_point, speed, volume | **有序片段列表** |
| `mixcut_renders` | id, cut_id, order_id, status, storage_key, duration_sec, error, timeline_snapshot(JSON), library_asset_id | 渲染记录 + 成片 |
| `mixcut_reviews` | id, cut_id, reviewer_id, decision, note, decided_at | 审片判定 |
| `mixcut_order_events` | order_id, from_status, to_status, actor_id, at | 状态迁移审计 |

#### 关键设计：时间线是「有序列表」，不是「绝对时间」

`mixcut_timeline_segments` **没有 `start_offset`**。片段按 `order_index` 排序，
输出时间由渲染时按顺序累加得出。

**理由**（来自调研，见 [参考文档 §1](./MIXCUT_OPEN_SOURCE_REFERENCE_2026-11-30.md)）：

> Shotstack 用绝对时间（每片段带 `start` + `length`），官方文档里挂着一句警告：
> 「不要让片段首尾重叠，否则会闪烁」。
> 即 **schema 允许表达非法状态，而用户真的会踩到** —— 调研称之为 gap/overlap bug class，
> 并下了判断：「文档里的警告就是 schema 的 bug」。

顺序派生让 gap/overlap **在类型上就无法表达**（序列是有序列表），这是最强的理由。
其次是不需要做算术，且规则产出的本来就是「顺序 + 取段」，不需要二次翻译。

**代价**：输出时间戳是**推导出来的**，用户不能直接编辑它 —— 能编辑就退化成绝对时间模型了。

#### 只有一条序列轴，不需要 tracks 表

调研的原则 6 明确：一条主序列轴 + 覆盖层，**任意的 NLE 多轨布局是「编辑器领地」，
按产品定义就出范围了**。我们已排除多轨叠加（[§10 排除项](#103-第一版明确不做的五件事)），
背景音乐是**输出级接线**（IR 里的 `output.audio.from`），不是第二条轨。

所以：**没有 `mixcut_timeline_tracks` 表**，背景音乐挂在 `mixcut_orders.audio` 上。

#### 不变量 1（时间线快照）

`mixcut_renders.timeline_snapshot` 存渲染时的完整时间线 JSON。
工单后续改动不影响已出的片子，审片意见永远指向那一刻的画面。

#### 不变量 2（工单状态机单向）

```
draft → in_progress → rendering → pending_review → approved → delivered
                    ↘ failed ↗        ↘ rejected ↗
```

每次迁移写 `mixcut_order_events`。**逆向迁移直接 400**，有守卫测试。

#### 不变量 3（重跑粒度是单条）

审片驳回**只重渲那一条**，同批其他片子不受影响。

> 整批重跑会把已通过审的片子一起毁掉 —— 这是「批量」形态下最伤用户信任的坑。

渲染记录挂在 `cut_id`（单条片子）上，`order_id` 作为冗余便于按批查。

#### 不变量 4（规则版本快照绑定）

工单引用**发布时的规则版本**（`rule_version_id`），不是活引用。
规则后来改了，已存在的工单不受影响。

**升级要显式**：提供「用新规则重排本工单」动作，把已有时间线标记为待重排，**不自动改**。
这条在「重跑粒度是单条」的框架下自洽。

#### 不变量 5（审片的单位与权限）

- 审片的单位是**单条片子**，不是工单。
- **默认发起人自审**（`reviewer_id` 缺省 = `owner_id`），**可指派给其他人**。
- 权限点 `mixcut:review` 决定「能不能审」；`reviewer_id` 决定「默认谁来审」。

#### 审片只判通过与否

**不做时间点批注**。审片的唯一职责是决定通不通过。

`mixcut_reviews` 上保留一个可选的 `note`（整片级别的一句话理由），
它**不是**时间点批注 —— 驳回时总得说句话，但不能演变成一个批注系统。

---

## 4. 渲染：平台自己出片

### 4.1 ffmpeg 能力已核实

`imageio_ffmpeg` 自带 **ffmpeg 9.0.2**（essentials_build），必需滤镜全部具备：
`concat / scale / trim / atrim / overlay / amix / fade / volume / setpts / drawtext / format`。
**无需引入新的媒体依赖。**

### 4.2 三个必须知道的坑（均已实测）

| 坑 | 现象 | 对策 |
|---|---|---|
| **尺寸不一致** | 直接 `concat` 崩，`rc=-22`，`Input link parameters do not match` | 每段先 `scale` + `pad` + `setsar=1` 到统一画布 |
| **片段无音轨** | `[1:a]` 匹配不到流，filtergraph 绑定失败，`rc=-22` | 无音轨片段用 `anullsrc` 补静音（详见 §4.4） |
| **静默变速** | editly 式的「设 duration 就悄悄变速凑数」 | **时长对不上必须报错**，绝不隐式变速 |

第三条来自调研：MoviePy 把 speed 放进「效果」桶（trim 却是方法），调研说「十年用户的困惑都源于
这条边界模糊」。**规则**：碰时间轴的（trim / speed / concat）是时间线词汇，
碰像素的（缩放 / 裁剪 / 滤镜）是效果，两者不可混。

### 4.3 执行载体：queue + worker，不是 generation 框架

| | `generation/` 框架 | `infra/queue` + worker | 混剪渲染 |
|---|---|---|---|
| 面向 | 外部供应商（提交 → 轮询 → 回调） | 本地进程内批处理 | **后者** |
| 已有实例 | 视频生成、生图 | `export.build` | 同款 |
| 需要轮询 | 需要 | 不需要（一次跑完） | 不需要 |

渲染是**一次性本地批处理**。照 `modules/export/worker.py` 写：
`@register_handler("mixcut.render")`，条件 UPDATE 领取保证互斥，失败不自动重试（用户主动重跑），
超时由 `workers.py` 的租约机制兜住。

> ⚠️ **部署硬要求**：`QUEUE_DRIVER` 默认是 `memory`（`api/.env.example`），
> 内存队列在进程重启后丢任务。**混剪渲染必须用 `db` 驱动**，
> 否则「排队中」的工单会静默消失。启动时要检查并告警。

### 4.4 音轨策略

素材有三种音轨情况：**整条有音轨 / 整条无音轨 / 有音轨但该区间是静音**。

策略：**只管「有没有音轨流」，不管「内容是不是静音」。**

- **音轨判断在时间线校验期完成**，不留给渲染阶段踩。
- 判据是**入库时探测并落库的 `has_audio` 元数据**（`mixcut_assets.has_audio`），
  渲染时直接读，**不碰文件**。
- 整批全无声 → 不建音轨；部分片段无声 → 用 `anullsrc` 补静音。

**不做音频内容分析（VAD）** —— 将来若要做，用 `silero-vad`（MIT, 10.8k★），不必从零。

### 4.5 渲染管线：三段纯函数

```
规则参数(surface) → normalize() → 时间线(canonical) → lower() → ffmpeg 计划
```

每段都是纯函数、各自可 golden test。**中间那段 `normalize()` 不能省** ——
它是「规则参数」到「时间线」的唯一转换点，省了就变成两套真相。

| 段 | 输入 | 输出 | 职责 |
|---|---|---|---|
| `normalize()` | 规则参数 + overrides + 媒体事实 | 规范时间线 | 解析符号、选片排序、音轨判定、算每段范围 |
| `lower()` | 规范时间线 + 媒体事实 | ffmpeg 参数 | 生成 filter_complex |
| 渲染 worker | ffmpeg 参数 | 成片字节 | 纯 IO |

**规范化时间线的形状**（IR 风格，示意）：

```jsonc
{
  "canvas": { "size": "1080x1920", "ratio": "9:16" },
  "sequence": [                          // 有序列表 = 输出顺序
    { "asset": "a1", "from": 0, "duration": 3 },
    { "asset": "a2", "from": -5 },       // 符号化：最后 5 秒
    { "asset": "a3", "from": 0, "duration": 2.5, "speed": 0.8 }
  ],
  "audio": { "mode": "mix", "assetId": "bgm1", "volume": 0.3 }
}
```

### 4.6 成片入库

混剪成片**进现素材库**，复用 `core/ports/library_ingest.py` 的 `ingest_generated()`
（强制 `state=draft`、`visibility=personal`、`origin=generated`）。

- `origin` 需要**新增一档 `mixcut`**，以便区分来源 —— 这会在现素材库上开一个口子，
  需一次小迁移。
- 混剪库只存编排态数据（工单 / 批次 / 时间线 / 规则 / 审片），**成片本身归素材库**。
- 成片若是 H.264 8-bit，素材库的浏览器预览派生逻辑应**跳过重复转码**。

---

## 5. 任务中心：混剪工单自己就是

**不接现有任务中心，不改动 `core/ports/generation_feed.py`，不改动 `modules/task`。**

原方案里「加第三路来源」的设想取消。理由：

1. 混剪工单**自带完整的状态机**（draft → in_progress → rendering → pending_review → approved → delivered），
   工单列表本身就是任务视图。再投喂到全局 feed，等于把同一件事在两个地方各建一遍模型。
2. 现有 feed 的两路是「视频生成」与「生图」，语义都是**一次生成作业**；
   混剪工单的语义是**一批产出的委托**，粒度与生命周期都不同，塞进去会扭曲那个模型。
3. 避免整份方案里**唯一一处改动现有模块**的地方 —— 现在混剪是纯增量，
   对现有工作台零回归风险。

全局任务中心仍然会显示混剪**产出**的成片吗？会 —— 因为成片进了素材库（§4.6），
但那是素材，不是任务。

---

## 6. 前端

### 6.1 时间线编辑器（第一版必做，但形态收窄）

Q14 定了「第一版就要能改时间线」，所以编辑器是必需品。但形态选**介于列表与拖拽之间**：

| 能力 | 第一版 | 说明 |
|---|---|---|
| 片段列表（顺序、增删） | ✅ | 表单/按钮操作 |
| 改入点 / 出点 / 速度 / 音量 | ✅ | 数值输入 |
| **时间轴视觉呈现** | ✅ | SVG 按时间比例画片段块（读 `duration` 算宽度） |
| **拖拽操作** | ❌ | 明确排除 |
| 播放头与预览同步 | ❌ | 明确排除（随拖拽一起排除） |

**理由**：混剪是视觉产物，没有视觉反馈很难用；但拖拽命中、缩放吸附、播放头同步、预览帧对齐
每一项都要单测，是前端唯一的大件。先有视觉反馈，交互走表单。

预览复用现素材库的**浏览器兼容派生流**（`/library/assets/{id}/stream` 那套）：
原片可能是 10-bit HEVC，Chrome 的 `<video>` 解不了，素材库已有一套 H.264 8-bit 派生机制
（`modules/library/service.py:638`）。

> **注意**：混剪剪辑素材是**自己的表**。引用现素材库字节的行直接复用其派生流；
> 混剪自己上传的行需要混剪侧也做一次预览派生（`infra/media_probe.create_browser_preview`
> 是底层函数，可直接调用，不构成模块间 import）。

### 6.2 页面

| 页面 | 内容 |
|---|---|
| 剪辑工单列表 | 工单卡片 + 批次内片子状态 + 进度 |
| 工单详情 | 规则参数 → 时间线（可编辑）→ 渲染 → 审片 |
| 规则库 | 规则列表 / 草稿编辑 / 发布 |
| 剪辑素材库 | 素材列表、编组、标签、可见性 |

---

## 7. 外部依赖：不引入，只借鉴

### 7.1 不引入 Remotion

Remotion 76.7k★，包结构印证了视频能力可以拆得很细（`player` / `timeline-utils` /
`transitions` / `studio`）。**但许可是双层的**：

> - 个人 / ≤3 名员工的营利组织 / 非营利组织 / 评估用途 → 免费，**含商用**
> - 更大规模的营利组织 → **必须购买公司许可**
> - 明确禁止：复制或修改 Remotion 代码来销售、租用、授权、转授权自己的衍生品

我们是商业产品，**不能把 Remotion 塞进产品里**。

**但 `player` 作为「参考实现」读源码完全可以** —— 它的时间线交互、播放头同步、
预览流处理是最佳实践样本。

另外，Remotion 的范式是「每帧是 React 组件」，这与我们「拼已有素材」的模型对不上，
本来也不该直接套。

### 7.2 调研结论的使用方式

[参考文档](./MIXCUT_OPEN_SOURCE_REFERENCE_2026-11-30.md) 里的 13 条原则
（carrot 的 ir-survey）当**评审清单**用 —— 本方案里每一条数据结构决定，都能拿它对一遍。

已采纳的四条：

| 原则 | 落点 |
|---|---|
| 顺序派生优于绝对时间 | `mixcut_timeline_segments` 去 `start_offset` |
| 效果不得改变时间轴、绝不隐式变速 | 时长不匹配报错；speed 归时间线侧 |
| 一种概念一种机制 | `bgm_asset_id` + `bgm_volume` → `audio` 对象 |
| 语法糖归一到规范核心 | 渲染管线三段纯函数，`normalize()` 不可省 |

---

## 8. 实施顺序

每个阶段都是「可独立验收」的垂直切片。

| 阶段 | 内容 | 验收口径 |
|---|---|---|
| **W0** | 收口仓库：推送未推提交 + 处理并行线的脏改动 | 工作区干净，CI 绿 |
| **W1** | 剪辑素材库：表 + 可见性判据 + 上传 + 预览派生 + **引用计数声明** | 与 `library/access.py` 口径一致；引用中的资产删不掉 |
| **W2** | 混剪规则：草稿 + 发布快照 + 九项参数校验 | 参数校验有守卫测试；发布版本只插不改 |
| **W3** | 工单 + 批次 + 状态机 + 审计 | 逆向迁移 400；驳回只重渲单条 |
| **W4** | 时间线模型 + `normalize()` + `lower()` | 三段各自的 golden test |
| **W5** | 渲染 worker + 成片入库（含 `origin=mixcut` 迁移） | 端到端：工单 → 队列 → 成片落素材库 |
| **W6** | 时间线编辑器（自研，SVG 比例块 + 表单交互） | 改入出点 → 保存 → 重渲一致 |
| **W7** | 审片：判定 + 驳回 + 单条重渲 | 驳回 → 回到 `in_progress`，同批其他片子不受影响 |

W0 先行是硬要求：现在 `main` 领先远端 7 个提交，且工作区有并行 LLM 线的未提交改动。
带着别人的脏工作区起新功能，后续 PR 会很难评审。

---

## 9. 风险清单

| 风险 | 影响 | 应对 |
|---|---|---|
| 时间线编辑器自研成本被低估 | W6 拖期 | 形态已收窄（不做拖拽）；SVG 比例块是纯计算，好测 |
| `generation_feed` 改动 | ~~回归~~ | **已取消** —— 不接现有任务中心 |
| `QUEUE_DRIVER=memory` 导致渲染任务丢 | 静默数据丢失 | 部署写死 `db`；启动检查并告警 |
| 两套素材库可见性判据漂移 | 判据不一致 | 判据抄 `library/access.py` + 对照测试 |
| ffmpeg 拼接崩溃 | 渲染失败 | 尺寸不匹配 → `scale+pad`；无音轨 → `anullsrc`；两条都有实测 |
| 大文件渲染占满 worker 槽位 | 阻塞其他任务 | 渲染 handler 独立超时；必要时单独 worker 进程 |
| `origin=mixcut` 要改现素材库 | 触碰现有模块 | 一次小迁移 + 现有测试兜底；影响面仅一列取值 |
| 规则参数日后要加嵌套 | 校验与前端表单失控 | 九项扁平结构；加嵌套需重新评审（ADR 0003） |

---

## 10. 评审结论索引

### 10.1 二十三条决策一览

| # | 决策 | 结论 |
|---|---|---|
| 1 | 与现有工作台的关系 | 同仓同进程同权限 |
| 2 | 是否自己出片 | 平台自己渲染（ffmpeg） |
| 3 | 素材库口径 | 另起剪辑专用素材库 |
| 4 | 产出形态 | 混合：规则出初稿 + 人工微调 |
| 5 | 工单粒度 | 一条工单 = 一批片子 |
| 6 | 驳回后重跑 | 只重渲那一条 |
| 7 | 字节关系 | 字节共享、元数据独立 |
| 8 | 字节归属 | 引用计数挡删除 |
| 9 | 规则的地位 | 可发布可复用的一等对象 |
| 10 | 批次内部关系 | 共享素材池、时间线各不相同；排除拆条 |
| 11 | 审片权限 | 权限点 + 指派；默认发起人自审 |
| 12 | 成片归宿 | 进现素材库（复用 `ingest_generated`） |
| 13 | 规则绑定 | 版本快照 + 显式升级 |
| 14 | 时间线结构 | 拆表 + 终稿冻结；顺序派生 |
| 15 | 无音轨素材 | 自动降级；校验期算清 |
| 16 | 规则确定性 | 确定性；随机排除（种子留给将来） |
| 17 | 人工微调 | 第一版就要能改时间线 |
| 18 | 审片批注 | **只判通过与否，不做时间点批注** |
| 19 | 音轨内容 | 只管有无音轨流；VAD 排除 |
| 20 | 编辑器形态 | 视觉比例块 + 表单交互；不做拖拽 |
| 21 | 预览 | 复用现素材库派生流 |
| 22 | Remotion | **不引入**，只读源码借鉴 |
| 23 | 任务中心 | **混剪工单自己就是**，不改现有模块 |

### 10.2 第一版明确不做的五件事

> 转场（`xfade`）、字幕轨（`drawtext`/ASS）、拆条（一片多段）、随机规则、多轨叠加（`overlay`）

以及：拖拽式时间线交互、音频内容分析（VAD）、隐式变速。

写进文档是为了让实现期不会飘进去。参照 `docs/TEMPLATE_SPEC.md` 的「一槽一张，已锁死」——
一句写死，后面所有代码都不用再纠结。

### 10.3 决策记录

| ADR | 主题 |
|---|---|
| `docs/adr/0001-mixcut-is-composition-not-generation.md` | 混剪是合成不是生成 |
| `docs/adr/0002-cut-order-produces-a-batch-rerun-per-clip.md` | 工单产出一批，重跑粒度是单条 |
| `docs/adr/0003-mixcut-rule-is-a-deterministic-first-class-object.md` | 规则是确定性一等对象 |
| `docs/adr/0004-first-version-exclusions.md` | 第一版的排除项 |
| `docs/adr/0005-mixcut-output-enters-the-main-library.md` | 成片进现素材库 |
| `docs/adr/0006-timeline-uses-sequence-derived-ordering.md` | 时间线顺序派生 |
| `docs/adr/0007-render-pipeline-is-three-pure-functions.md` | 渲染管线三段纯函数 |

### 10.4 术语

见 [`CONTEXT.md`](../CONTEXT.md)（仓库根目录）。
