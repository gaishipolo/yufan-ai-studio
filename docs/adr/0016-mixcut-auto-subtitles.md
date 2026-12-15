# ADR-0016：混剪字幕改为开关与素材语音自动字幕（ASR）

- 状态：**已接受**（2026-12-15，用户拍板方案 A）
- 修订：D7（渲染时按 cut 生成 SRT 并烧录）已由 ADR-0017 修订为「审片渲染不烧字幕、cues 落 cut；审片通过后 final 渲染二次编码烧录」；D6 的缺转写 fail-closed 继续有效；其余决策不变。
- 实现状态：**已实现**（T0–T5，2026-12-15；仅工作区，待独立验收 / 提交）：T0 文档、T1 字幕配置与校验、
  T2 ASR 启用与池过滤、T3 字幕生成与 worker 渲染、T4 契约与 mock、T5 前端开关与文案均已落工作区
- 领域：混剪工作台 · 字幕 / 语音转写
- 关联：
  - **扩展 ADR-0006**（字幕烧录与配乐混音）：字幕来源由人工上传扩展为「开关 + 自动字幕（ASR）」，人工字幕仅保留旧数据；
  - 复用 ADR-0009 / ADR-0010 的本地 ASR 缓存与 prepare 链路（不改口播判重算法 / 阈值 / 配置语义）；
  - 时间轴依据 ADR-0004（入点 / 片段时长）与 ADR-0005（倍速 / 段内 fade 不重叠）；
  - 任务 20261215-mixcut-auto-subtitles；实施计划 `.scratch/agent-reports/20261215-mixcut-auto-subtitles-plan.md`

## 背景

原字幕（ADR-0006）是人工上传的 `subtitle {format, content, name}`，只随工单 config 存、渲染时烧录。
用户希望新工单不再维护人工字幕文件，而是把字幕变成一个开关：打开后从素材音轨的语音转写自动生成字幕；
同时旧工单 / 旧草稿已存的人工字幕必须原样保留渲染与编辑可见。

## 决策

### D1 字幕模式与开关

- `MixcutSubtitle` 新增 `mode: Literal["manual", "auto"] = "manual"`；`subtitle == null` 表示关。
- `mode="auto"` 表示自动字幕（开关开）；旧数据缺 `mode` 解析为 `manual`，行为与校验不变。
- `subtitle` 仍是**工单资源**，不进框架配方（ADR-0006 决策 1 继续有效）。
- 新工单不再提供人工字幕上传；`manual` 仅用于旧工单 / 旧草稿的遗留数据（编辑时可见 / 可移除）。

### D2 自动字幕与人工内容的互斥

- `mode="auto"` 且 `content` 非空 → 400 拒绝（消息「自动字幕不接受人工字幕文本」）。
- 建单 / 改草稿时服务端归一 auto 的 `content=None`、`name=""`、`format="srt"`；manual 清空 `asr_*` 字段。
- `_resolve_config` 一律清空请求态（estimate / prepare / create / update 入参）里的 `asrModelVersion` / `asrLanguage`：
  这两个字段只由服务端写入，客户端值不被信任。

### D3 固化 ASR 缓存键

- `MixcutSubtitle` 新增 `asrModelVersion` / `asrLanguage`（仅 auto，服务端写入）。
- `create` / `update_draft` 在 `_validate_order_media` 之后、池解析 / 口播过滤之前，用当前 `get_asr_status()`
  固化 `asrModelVersion` + `asrLanguage`；`_remake_cut` / worker 读固化值，缺失回退当前 `get_asr_status()`。
- 理由：`model_version` 含包版本，任一 pip 升级都会换缓存键；不固化则旧草稿 / 失败片重试 / 重做会读不到转写。
  固化字段与缓存键 `(model, model_version, language)` 完全一致；固化不要求 ASR 可用（可用性由 prepare / 池过滤体现）。

### D4 启用条件与 estimate 字段复用

- ASR 启用条件：`voiceover != "off"` **或** `subtitle.mode == "auto"`。
- `estimate.voiceover` 在仅字幕自动时复用现有字段（`MixcutVoiceoverStatusOut(enabled=True, …)`），不新增契约字段；
  两者都关时仍为 `null`。
- `POST /mixcut/orders/voiceover-prepare` 是口播去重与自动字幕共用的 prepare 端点；同开时只转写一次。

### D5 仅字幕自动时的选材行为

- 仅字幕自动（口播 off）时：只做「池过滤 + 状态计数」，**不建口播索引、不做 prior 检查、不要求 OpenCC**。
- 口播仍开时沿用现逻辑（判定 / 阈值 / 配置不变）并额外建索引。
- 过滤规则复用 `filter_voiceover_pools`：有音轨但缺 succeeded 转写的素材移出候选池；无音轨素材保留（不出字幕）。

### D6 fail-closed

- prepare 时 ASR 不可用 → 503（既有）；仅自动字幕开启时同样生效。
- `create / update_draft`：池过滤后不足 → 409 `MixcutInsufficientAssets`（文案含「语音转写」）。
- worker 渲染：遇到「有音轨、未静音、非图片」的 pick 在固化键下没有 succeeded 转写 → 渲染失败
  （`RENDER_FAILED`，用户文案「自动字幕缺少语音转写，请重新准备语音转写后重试」）；
  无音轨 / 静音（`volume=0`）/ 图片跳过且不要求转写。不静默出无字幕成片。

### D7 渲染时按 cut 生成 SRT（不落库）

- worker 按固化键读 `mixcut_asset_transcripts`（一次查询）→ 纯函数生成 cue → `cues_to_srt` → `write_srt` →
  现有 `build_command(subtitle_path=…)`；每个 render 使用独立临时目录，重试 / 重做自动重算。
- 不新增表 / 列 / 迁移；`render_plan.py` 不改。

### D8 时间映射用 `RenderSegment` 实际值

- 用 worker 实际渲染参数 `start / source_duration / duration / speed / volume / has_audio / is_image`
  （不用 `_pick` 理论值；worker 对短素材有 `max(0.1)` 夹取，实际渲染值是权威）。
- 源窗口 `[start, start + source_duration]` 与转写 segment `[a, b]` 取交集 `[a2, b2]`；
  成片时间 `out = offset + (t - start) / max(speed, 0.5)`；段间 `offset += duration`（转场是段内 fade，不重叠）。
  交集不足 `AUTO_CUE_MIN_OVERLAP_SEC`（0.2s）的丢弃；跨段按 start 稳定排序并把前一条 end 夹到后一条 start。

### D9 切行与阈值

- `AUTO_CUE_MAX_CHARS = 18`（字符）、`AUTO_CUE_MIN_OVERLAP_SEC = 0.2`。
- 按中文 / 英文标点切句并**保留标点**（`split_sentences` 丢标点只用于判重，不复用）；
  片内按字符数比例分摊时间；超过 18 字符的片按字符硬切成多片。
- 样式沿用现有 `SUBTITLE_STYLE`（`FontSize=18/Align=2/MarginV=40`）；常量可调。

### D10 无 cue 不加字幕滤镜

- 全静音 / 无音轨 / 转写为空（segments 为空）→ 不写 `subtitle.srt`、不加 `subtitles` 滤镜
  （与手动无字幕时的命令一致）。无语音 / 纯配乐不出字幕（幻觉接受）。

### 契约变化

- `MixcutSubtitle` 新增 `mode`、`asrModelVersion`、`asrLanguage`（均可选，服务端语义见 D2/D3）；
  四份生成物与 `docs/MOCK_COVERAGE.md` 已同批同步（T4）。
- 不新增端点 / 表 / 迁移 / 权限码 / 错误码 / 配置键；`permissions.ts` 无 diff。

## 与既有 ADR / spec 的关系

- **ADR-0006**：扩展而非取代——人工字幕（manual）旧数据保留原样渲染；配乐、列表剥离、不新增端点 / 权限、
  默认行为逐字不变四条继续有效。
- **ADR-0009 / ADR-0010**：复用同一本地 ASR（`faster-whisper` + `mixcut_asset_transcripts`）与
  `voiceover-prepare` 链路，不新增并行字幕 ASR 链路；不改口播判重算法 / 阈值 / 三档语义。
- **ADR-0004 / ADR-0005**：时间映射以入点 / 片段时长 / 倍速后的实际成片时间轴为准；
  转场是段内 fade、不重叠，段偏移按 `duration` 累加。
- **ADR-0015**：可读性冻结策略不变，不新增提交 / 重试 / 重做时的权限复核。

## 不采纳

| 备选 | 不采纳理由 |
|---|---|
| 独立字幕 ASR 链路（词级时间戳 / 独立缓存 / 新端点） | 与口播共用缓存与 prepare 即可覆盖首版；词级留后续（需换 `model_version` 重转写） |
| 建单时预生成 SRT 落库 | 需新列 / 迁移；选材与渲染参数在渲染时才确定，重试 / 重做应自动重算 |
| 渲染时跑 ASR | 渲染期变慢且引入模型依赖失败面；只读缓存、缺转写 fail-closed |
| 新工单保留人工上传 | 用户拍板新工单彻底移除人工上传；旧数据保留可见 / 可移除 |
| 新增错误码 / 响应字段 | 复用既有 400 / 409 / 503 与 `estimate.voiceover`，不扩契约 |

## 后果 / 风险与回滚

- ASR 不可用 / 模型未安装：自动字幕不可用，prepare 503；不影响 manual 旧工单。
- 段级时间戳过长 / 不同步：标点 + 18 字切行 + 比例分摊；`AUTO_CUE_MAX_CHARS` 可调；静音段（volume=0）不出字幕；
  无语音 / 纯配乐可能幻觉或缺失字幕（用户已确认首版接受）。
- 包升级换 `model_version`：auto 工单 config 固化 pins，worker 按 pins 读；缺转写 → 失败并提示重新准备。
- 候选池上限 200（与口播共用）与模型 / 依赖前置同口播；不新增配置键。
- fail-closed 让「开始生成」多一步准备等待（复用既有自动 prepare 轮询）。
- **回滚**：无迁移、无数据写入；回退代码 + 文档 + 四份生成物 + mock。旧代码忽略 `mode` 等未知字段 →
  auto 工单 `content=null` 不烧字幕，且旧校验对空 content 会 400；回滚需前后端同批回退，必要时把
  `subtitle.mode=auto` 的草稿移除字幕（或 `subtitle=null`）后再编辑。
- 验证与发布冒烟随交付 / 独立验收记录；本 ADR 不把未执行的核对写成已执行。
