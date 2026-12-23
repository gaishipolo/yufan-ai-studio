# 拆解源码包借鉴评估：不搬 / 可搬 / 必搬

- 日期：2026-12-23
- 当前项目：`apps/creative/api/src/modules/teardown/`（后端）、`apps/creative/studio/src/{pages,features,entities}/teardown/`（前端）、`apps/creative/api/src/modules/mixcut/frameworks.py`（混剪框架）
- 源码包：`unzipped/拆解与剪辑-源码-1.0/`；getref 的完整线上源码在 `拆解接剪辑/剪辑中台-兼容上线-20261116/getref/`

## 判定口径

- **必搬**：直接改善拆解质量、稳健性或可追溯性，和当前架构契合，改动面可控（主要落在 teardown 模块内）。
- **可搬**：方向正确，但依赖产品决策、前置基建或跨模块/跨端成本，按需排期。
- **不搬**：与当前技术栈、产品形态或工程约束冲突，或者当前已有等价甚至更优的实现。

## 结论速览

| 编号 | 项 | 类别 | 一句话理由 |
| --- | --- | --- | --- |
| B1 | 镜头三帧拼图视觉输入 | 必搬 | 单帧无法判断运镜/动作，三帧只换输入图 |
| B2 | 单镜头视觉失败隔离 | 必搬 | 一个镜头两次失败不应让整份报告失败 |
| B3 | 人工修订保留 AI 原值 | 必搬 | 现在人工一改 AI 原值就没了，无法回看/恢复 |
| B4 | 词表外标签记 warning + 数量上限 | 必搬 | 现在未知标签被静默丢弃，无观测 |
| B5 | 提示词证据口径（台词来源/语音状态/我方-竞品） | 必搬 | 外语/ASR 失败时模型会误读证据 |
| B6 | 非 H.264 上传源的播放兼容 | 必搬 | 详情页直接放原片，HEVC/10-bit 浏览器放不了 |
| C1 | 拆片对比按段落块对齐 + 程序算数 + 快照 | 可搬 | 价值高，但前后端改动中等 |
| C2 | 粘贴抖音分享文本/链接导入 | 可搬 | 解析成本低；自动下载受风控/运维成本约束 |
| C3 | AI 洞察做成可追问 Agent（7 工具 + 出处校验） | 可搬 | 价值高，但需先补 infra/llm 工具调用回路 |
| C4 | 插件式采集 + 设备配对（登录态不出本机） | 可搬 | 以后接卖家后台时更安全；本次不实施 |
| C5 | 从拆解报告生成混剪框架草稿 | 可搬 | 需先解决拆解与混剪两套词表的映射 |
| C6 | 投放批次口径（正消耗/观察行/哈希复用） | 可搬 | 取决于是否把投放表现绑到拆解上 |
| C7 | 上传直传 OSS 分片/断点/过期清理 | 可搬 | 仅当上传大文件成为瓶颈 |
| C8 | 分阶段成本记录 + 失败镜头备用模型 | 可搬 | 取决于用量核算需要 |
| N1 | 文件系统 JSON 存储 + meta.json 状态机 | 不搬 | 当前 Postgres + 队列 + 对象存储已覆盖 |
| N2 | pi 运行时 + Node 24 独立进程 + 硬编码 DeepSeek V4 Pro | 不搬 | 当前 Python + infra/llm 多供应商体系更合适 |
| N3 | 硬编码模型契约与 Pro 闸门 | 不搬 | 当前按功能配置模型更灵活；只借失败镜头补跑思路 |
| N4 | 硬编码创意形式/手法词表 | 不搬 | 当前词表可配置，已内置同类分组 |
| N5 | tk-review 整套 | 不搬 | TikTok 复盘业务域，与当前无关 |
| N6 | 通用版独立部署整包 | 不搬 | 当前已有账号权限体系与单实例多租户 |
| N7 | 悠悠兔 Excel + 扩展 + 服务器队列整链 | 不搬 | 当前 yyt 模块已只读直连报表/素材 |
| N8 | 单文件内嵌 HTML / 静态页实现 | 不搬 | 当前 studio 为 FSD + Tailwind + DESIGN.md |
| N9 | Playwright 浏览器下载作为默认入库路径 | 不搬 | 风险/维护成本高，只作为可选 worker（C2） |
| N10 | 手机页 / 局域网查看 | 不搬 | 当前已有 `lan.py` 局域网地址能力 |

---

## 一、必搬

### B1 镜头三帧拼图视觉输入

- **当前**：`pipeline.py:1050` 只取镜头中点一张帧；`llm_settings.py:98` 默认视觉提示词明确写“只有单个关键帧……运镜变化不要编造”，主动放弃景别/运镜/动作判断；`builtin.py` 默认模板的 `shot_fields` 只有画面/场景/人物。
- **源码做法**：`batch_getref_run.cjs:355-388` 对每个镜头在 0.15/0.5/0.85 处各抓一张 200px 宽小帧，再 `hstack=3` 拼成约 600px 宽的横条图（`detail: low`）；`VISION_PROMPT`（同文件约 168 行）让模型看三帧变化，输出景别、运镜、动作、画面文字、场景、人物、道具等字段。
- **理由**：只换“喂给模型的图”和提示词，不改结果结构；单张 low detail 拼图的成本与单帧同量级，却能恢复运镜/动作/景别维度；原 720px 单帧继续作为封面/关键帧展示。
- **落地注意**：
  - 三帧是各 200px 宽、拼图约 600px 宽，不是 200px 宽的图；
  - 用户已保存的自定义视觉提示词可能写死了“单关键帧”，后端应在模板之外固定追加一句事实说明（输入图为前/中/后三帧拼图，从左到右），默认模板同步更新；
  - `shot_fields` 改动只影响默认模板的新报告，旧报告用 `template_snapshot` 不受影响。
- **验收**：默认模板新报告的 `shot_fields` 包含景别/运镜/动作（道具可选）；同一视频对比时能填出这些字段且不再出现“单帧无法判断”的固定话术；旧自定义模板不报错。

### B2 单镜头视觉失败隔离

- **当前**：`pipeline.py:1074` 单镜头视觉重试后仍失败则 `raise PipelineError`，外层 `as_completed` 捕获后取消全部并发任务，整份报告失败（已有检查点续跑，但需要整轮成功产出）。
- **源码做法**：`batch_getref_run.cjs` 视觉循环每镜头最多尝试 2 次，失败置 `s.vision = null` 继续；只有 `visionFailed === shots.length`（全部失败）才抛错。
- **澄清**：带“备用模型只补失败镜头”的不是 getref 拆解流水线，而是同目录素材理解链路的 `batch_models.cjs:VISION_FALLBACK`（在 `batch_getref_run.cjs` / `batch_getref_server.cjs` 里没有调用）；这个思路可借（见 C8），但不算 getref 现有行为。
- **落地注意**：失败镜头写占位（空 fields / 空 function_tags）并记 warning，例如“第 N 个镜头视觉分析失败，字段为空”；检查点里的失败占位标记 `needs_retry`，续跑时跳过“已完成”的镜头但不跳过失败占位；全部失败或失败比例超过阈值（建议 50%）仍判整份失败；下游 macro、对比、洞察必须容忍空字段。
- **验收**：模拟 1 个镜头两次失败 → 报告成功、warning 含镜头号、其余镜头完整；模拟全部失败 → 仍失败；续跑只补失败镜头。

### B3 人工修订保留 AI 原值

- **当前**：`service.py:2215` 的修订直接覆盖 `field["value"]`，badge 改成 `manual`；`manual_edits`（`schema.py:TeardownManualEditsOut`）只记录改了哪些字段/镜头，不存 AI 原值，无法查看或恢复 AI 结果。
- **源码做法**：getref 把 `result.json`（机器结果）与 `edits.json`（人工修改）分开存，页面展示时叠加，重拆不丢人工修改；tk-review 保留 `*_ai` 原值 + `edited` 标记。
- **理由**：人工修订是报告的一部分，但 AI 原值是质量评估、点踩反馈复盘和“改错了恢复”的依据，丢了就不可追溯。
- **落地建议**：在 `result` 的字段/镜头对象上保存 AI 原值（如 `ai_original` / `ai_value`，或独立 revisions 表），`manual_edits` 保留“改过什么”的标记；对比/洞察仍读生效值；历史报告没有原值时按“原值=当前值”兼容，不强制回填。
- **验收**：修订某字段后可查看 AI 原值并一键恢复；恢复后 badge 与值正确；旧报告打开不报错。

### B4 词表外标签记 warning + 数量上限

- **当前**：`pipeline.py` 视觉阶段对 `functionTags` 只保留 `allowed_tags` 里的 id，其余静默丢弃；无数量上限；macro 的整条标签同理（实现时统一处理）。
- **源码做法**：`batch_getref.cjs:109` 的 `normalizeTags` 丢弃词表外标签时记录 `problems`（如“创意形式「X」不在词表里，没要”），并限制创意形式 ≤2、每段手法 ≤3；提示词明确“不许自己造词”。
- **理由**：丢弃不记录就无法发现模型 Prompt 漂移、词表不同步；数量上限防止输出失控并降低噪声。
- **验收**：模型返回词表外 tag id 时，报告 `warnings` 出现对应提示；超量截断并记 warning；正常输出无新增 warning。

### B5 提示词证据口径（台词来源 / 语音状态 / 我方-竞品）

- **当前**：`pipeline.py` 的 `transcript_for` 用 `zh or original` 拼给视觉，macro 同时给 `transcript` 与 `transcriptZh` 但没说明哪个是原文/译文；ASR 状态（ok/failed/skipped）没进提示词；item 的 `ownership_kind` 也没进提示词。翻译失败时 `zh` 被填成原文，模型可能把原文当译文。
- **源码做法**：`batch_getref_run.cjs` 的 `structurePrompt` 明确写：“台词可能是外语原文，按其真实含义分析，用中文写分析结论；不要把台词翻译稿当原文。语音非 ok 时，不猜缺失内容，不从无台词推断无人说话”；并区分“我方（self）/竞品/归属未知”，提醒“同行的卖点不能说成我们的”。
- **落地建议**：在 `llm_settings.py` 的占位符体系中新增 `transcript_status`、`transcript_language`、`ownership`，在 `pipeline.py` 渲染时传入；默认模板写入上述规则；自定义模板不引用新占位符也能正常渲染。
- **验收**：ASR 失败时提示词带“语音状态 failed”；外语视频提供原文/译文来源说明；竞品报告的提示词标明归属，输出不把竞品卖点写成“我方”。

### B6 非 H.264 上传源的播放兼容

- **当前**：上传接受 `.mp4/.mov/.m4v/.webm/.mkv`（`service.py:register_upload`）；`service.py:142` 的 `_presigned` 走 `browser_media_url`，`ItemDetailPage.tsx:591` 的 `<video src={item.videoUrl}>` 直接播放上传原片；拆解链路没有转码。公共基础设施有 `create_browser_preview`（`api/src/infra/media_probe.py:531`，H.264 8-bit + AAC + faststart），但只在 `modules/library/service.py:770` 与 `infra/archive/blobs.py:157` 调用。
- **源码做法**：`batch_getref_run.cjs` 的 `makePlayable`：`vcodec === 'h264'` 且长边 ≤1920 时 `-c:v copy`（音频非 AAC 转 AAC）；否则缩到 720 宽转码（`h264_nvenc` 失败退 `libx264`），输出加 `-movflags +faststart`。
- **理由**：HEVC / 10-bit / MOV 源在 Chrome/Edge 无法解码，详情页黑屏或只有声音，会被误当成拆解失败。
- **落地建议**：`TeardownItem` 增加 `playback_key`（可空）；登记上传时若源已是浏览器友好 H.264 8-bit（长边 ≤1920、AAC 或无音）则 `playback_key = storage_key` 不转码；否则入队转码任务生成 `teardown/playback/{item_id}.mp4` 并回填；`_serialize_item` 的 `videoUrl` 优先用 `playback_key`，没有则回退原片；原片保留用于拆解和下载；转码失败不阻断拆解，只记 warning。需要新增 alembic 迁移，并同步 `api/tests/test_migrations.py` 的 head 断言（迁移改动按测试选择脚本规则会升级到全量）。
- **验收**：上传 HEVC 10-bit 视频，等转码完成后详情页可播放；H.264 源不触发转码；转码失败时回退原片地址且不阻断拆解。

---

## 二、可搬

### C1 拆片对比按段落块对齐 + 程序算数 + 快照

- **当前**：`compare.py` 把两份报告压成 opening/middle/ending/unmarked 四个阶段摘要，模型输出 `stageDiffs/learnings/suggestions`；对比记录只有 left/right report id，没存快照 hash，源报告修订后旧对比不会提示过期。
- **源码做法**：`batch_getref_compare.cjs` 读取人工修订后的有效结果，把相邻同段落 + 同功能标签的镜头合并成块，程序计算每块起止、区间并集、总时长与占比，按段并排，记录快照 hash，源更新时提示刷新，并支持原片按段回看。
- **条件**：`ComparePage.tsx` 前端改动中等；是否保留现有 4 阶段 `stageDiffs` 需要产品决定（建议保留并叠加块视图）。
- **证据**：`batch_getref_compare.cjs` 顶部的 `interval/total/describe` 等函数；当前 `compare.py` 的 `summarize_stage/_brief_report`。

### C2 粘贴抖音分享文本/链接导入

- **当前**：创意库只有上传 + 有米云搜索导入（`youmi.py`）；`NewBreakdownModal` 无链接导入入口。
- **源码做法**：`batch_getref.cjs:135` 的 `parseLinks` 从整段分享文案里提取多条链接（服务端限制一次最多 20 条）；下载走 Playwright 完整版 Chromium（详情接口地址优先，否则页面实际在播地址，带 cookie 下载，校验有画面 + 有声音 + ≥2s，换新浏览器重试 2 次），失败提示“先保存到本地再用传视频”。
- **建议**：最小版只做链接解析 + 登记条目（人工补片/上传），自动下载作为独立可选 worker；Playwright 需部署机装 Chromium，受平台风控和改版影响，维护成本高。

### C3 AI 洞察做成可追问 Agent

- **当前**：`insights.py` 确定性聚合 + 一次归纳 + fingerprint 缓存；`InsightPage.tsx` 只有筛选、生成、勾选 patterns/learnings，没有提问框；`api/src/infra/llm/base.py:72` 注明 V1 只解析 `tool_calls`、不拼 tool 消息。
- **源码做法**：`batch_getref_ai.cjs` 侧共有 7 个工具（`batch_getref_ai_tools.cjs:203` 起的 `TOOLS`）：逐段对照 `compare_videos:205`、列视频、读拆解、按标签统计、找片段、两组对比、存成洞察 `save_insight:302`；只有存成洞察写入，其余 6 个只读。回答必须带 `[[拆解编号#镜头号]]` 出处并校验（`citeCards:342`）；`LIMITS`（`batch_getref_ai.cjs:34`）为 2 并发、14 次模型调用、$0.5、6 分钟；system prompt 约束“先查再说、数数交给程序、共性写 N 条里 M 条”。
- **前置成本**：补 `infra/llm` 的 tool calling 回路（或自己用 JSON 协议编排）；新增会话/洞察表迁移；权限与限额；前端对话 UI。
- **建议**：先做“限定筛选范围的只读问答”，引用必须校验存在；存入洞察可后置。

### C4 插件式采集 + 设备配对（登录态不出本机）

- **当前**：`youmi.py` 通过本机 CDP Chrome（默认 `127.0.0.1:9421`）取 `.youcloud.com` Cookie 后由服务器调 GraphQL；yyt 模块走 `yyt-cli` 只读。
- **源码做法**：创意采集助手（MV3 扩展监听页面 fetch/XHR，不读 Cookie/请求头，服务端不请求插件给的任意媒体 URL，域名/编号白名单）；通用版设备指纹 + 一次性 60 秒入口换 8 小时会话；tk-review 同源只读会话 Cookie。
- **适用**：以后接罗盘/千川/巨量创意/抖音/悠悠兔等卖家后台时采用；有米云不是同一类站点，可维持现状。本次不实施。

### C5 从拆解报告生成混剪框架草稿

- **当前现状澄清**：详情页「发送到剪辑工作台」打开 `ScriptModal` 生成同款脚本，再 `navigate('/studio', { state: { teardownPrefill } })`（`ScriptModal.tsx:266`）。创意应用 `registry.ts` 只装配 auth/ops/llm/asr/mixcut/teardown/yyt，`docs/ROUTES_CREATIVE.md` 16 条路由没有 `/studio`，未匹配落到 `NotFoundPage`；唯一消费 `teardownPrefill` 的是 `apps/workbench/studio/src/pages/studio/StudioPage.tsx:129`（只消费 prompt/title/durationSec/aspectRatio/referenceSlots，`sourceReportId`/`scriptDraftId` 未被消费）。这条是“脚本 → 生成工作台”且当前在创意应用内不通（除非部署层把 `/studio` 指向 workbench）。
- **源码做法**：拆解接剪辑 README：拆解详情“发送到剪辑工作台”进建单页；“保存当前框架”（段落顺序、功能标签、画面要求、复用次数、建议时长、拆解来源）；“从框架创建剪辑工单”每次复制独立快照、重新匹配产品素材；明确“画面要求保留但自动语义核验未接入”。
- **条件**：当前混剪框架（`mixcut/frameworks.py`）是产品无关的段 + 类别/标签 + 时长/倍速/转场/去重，与拆解的段落/功能标签词表不同，需要映射配置或草稿人工确认；若保留“画面要求/复用次数/建议时长”等字段要扩展框架 schema 与迁移。先修 `/studio` 断点（见附带发现）。

### C6 投放批次口径与观察行

- **当前**：`TeardownItem.source_meta` 可存来源信息；yyt 模块只有只读投放报表/任务审核，没有和拆解打通（模块间也禁止直接 import，需通过 port/独立接口）。
- **源码做法**：悠悠兔批量试用说明 / 调研与首版方案：报表只认「视频id」「柚柚兔素材链接（详情页链接）」「消耗」，只选消耗 > 0；同一视频多条观察行保留但不累加；统计区间缺失记“未知”，不用导出时间替代；按文件 SHA-256 复用原片与拆解版本；批次台账逐行状态。
- **适用**：只有当希望“按消耗/曝光筛选拆解、按投放表现复盘创意”时再做；可直接引 yyt 数据，不必照搬 Excel+扩展。

### C7 上传直传 OSS 分片/断点续传/24h 过期清理

- **源码做法**：getref 上传先建“传视频”状态，浏览器分块直传 OSS 的 `getref/<id>/src.<ext>`，全传完合并并校验块不丢，按内容 SHA-256 查重，半截上传 24 小时后清理（`batch_getref.cjs:UPLOAD_STALE_MS`），单文件上限 2GB。
- **适用**：当前上传经服务端（`register_upload` → 对象存储），180 秒时长上限下文件通常不大；除非以后上传大文件/带宽瓶颈，否则不做。

### C8 分阶段成本记录 + 失败镜头备用模型

- **源码做法**：`batch_models.cjs` 的 `VISION_FALLBACK = qwen3.5-flash` 只对失败镜头补跑并记 `vision_model`，`usdOf` 按 input/output token 计 USD；当前报告 `usage` 只是一个总 token 整数。
- **适用**：如果运营要用量/成本核算，可把 `usage` 扩展为分阶段、分模型的 token 与费用；失败镜头备用模型可与 B2 的补跑流程合并实现。

---

## 三、不搬

| 编号 | 不搬的项 | 原因与证据 |
| --- | --- | --- |
| N1 | 文件系统 JSON 存储（`runs/getref/analyses/<id>/meta.json/result.json/edits.json`）与 `meta.json` 状态机 | 当前是 Postgres + 队列 + 对象存储 + 检查点（`worker.py`、`db/jobs.py`）；已有事务/行锁/审计/契约导出/权限体系。照搬破坏 `docs/ARCHITECTURE.md` 的单一数据路径与模块边界 |
| N2 | pi 运行时 + Node 24 独立进程 + 硬编码 DeepSeek V4 Pro | 当前 Python + `infra/llm` 多供应商 + `llm_settings` 按功能配置；引入 Node 24 runtime 增加部署和依赖负担，且 `batch_getref_ai.cjs` 是独立小进程（127.0.0.1:8341），与当前服务模型不一致 |
| N3 | 硬编码模型契约与 Pro 闸门（`batch_models.cjs`） | 当前模型由运营在 LLM 配置页按功能选择（`llm_settings.py`：model 留空自动按能力挑），有 fallback 链；硬锁模型会让运营配置失效。只借“只补失败镜头的备用模型”思路（C8） |
| N4 | 硬编码创意形式/手法词表作为代码常量 | 当前 `builtin.py` 已有可配置的 `teardown_tag_groups/tags`（结构段落/创意形式/手法·开头·中段·结尾/自定义/功能标签）与模板界面；不把天火手电筒业务词表写死。若词条不全可更新种子数据，但不是搬机制 |
| N5 | tk-review 整套（Node 后端 + 前端 + TikTok Shop API + 紫鸟插件 + 飞书同步） | 业务域是 TikTok 内容与经营复盘，当前项目没有 TK 业务；其 Node 单进程文件存储/本地 JSON 也不符合当前架构 |
| N6 | 通用版（`视频采集与拆解-通用版`）整包独立部署方案 | 当前已有账号/角色/权限点（`modules/identity`、JWT、`RequirePermission`）与单实例多租户；通用版是“每家公司独立部署 + SQLite + 设备指纹”，架构方向不同。只借插件采集/会话思路（C4） |
| N7 | 悠悠兔 Excel + 浏览器扩展 + 服务器队列整链 | 当前 `modules/yyt` 已通过 `yyt-cli` 只读直连投放报表/任务审核/素材；再维护一套 Excel 导入和扩展解析是重复建设。只借口径（C6） |
| N8 | aicut/getref 单文件内嵌 HTML（`PAGE`/`MOBILE_PAGE` 常量、内联 Vue/CSS、`getref-guide.html`） | 当前 studio 是 FSD + Tailwind + 共享 UI 基件，必须遵循 `DESIGN.md`/`studio/DESIGN.md` 与骨架约束，禁止硬编码样式；照搬违反设计系统 |
| N9 | Playwright 浏览器下载作为默认入库路径 | 当前上传链路稳定（`register_upload`）；浏览器抓抖音受平台风控/改版影响、需在部署机装完整 Chromium。只作为 C2 的可选下载 worker |
| N10 | getref 手机页 / 使用说明静态页 | 当前已有 `teardown/lan.py` 的局域网手机看片地址与 QR 入口；静态使用说明可另写，不必搬实现 |

---

## 四、附带发现（非搬运项）

**`/studio` 路由断点（建议单独立 issue 并先核实部署层）**

- `apps/creative/studio/src/features/teardown/ui/ScriptModal.tsx:266`：`navigate('/studio', { state: { teardownPrefill: prefill } })`。
- `apps/creative/studio/src/registry.ts` 只装配 `auth/ops/llm/asr/mixcut/teardown/yyt` 七个模块；`docs/ROUTES_CREATIVE.md` 的 16 条路由不含 `/studio`。
- `studio/src/app/router.tsx` 未匹配路由走 `NotFoundPage`。
- 唯一消费 `teardownPrefill` 的是 `apps/workbench/studio/src/pages/studio/StudioPage.tsx:129`（workbench 应用）。
- 结论：除非部署层（nginx/网关）把 `/studio` 路由到 workbench 应用，否则创意应用里点击「发送到剪辑工作台」后落到 404 页。需要先核实部署，再决定是在创意应用注册 studio 模块/修改跳转，还是明确由网关联通。

---

## 五、证据索引

**当前项目**

- `apps/creative/api/src/modules/teardown/pipeline.py`：`run_pipeline`、`_visual_messages`、`analyze_shot`（1050 行单帧、1074 失败抛出）、检查点续跑
- `apps/creative/api/src/modules/teardown/llm_settings.py`：`_VISUAL_USER_TEMPLATE`（81-100 行，98 行单帧声明）、`_MACRO_USER_TEMPLATE`、`_INSIGHT_USER_TEMPLATE`、`_COMPARE_USER_TEMPLATE`
- `apps/creative/api/src/modules/teardown/builtin.py`：`TAG_GROUPS`、`TAGS`、`builtin_template_spec`
- `apps/creative/api/src/modules/teardown/service.py`：`_presigned`（142 行）、`register_upload`（502 行）、`revise_report`（2177 行，2215 行覆盖 value）
- `apps/creative/api/src/modules/teardown/schema.py`：`ReportResultOut`、`TeardownManualEditsOut`、`TeardownComparisonOut`
- `apps/creative/api/src/modules/teardown/compare.py`、`insights.py`、`youmi.py`、`worker.py`
- `apps/creative/api/src/modules/mixcut/frameworks.py`：`MixcutSegment`、`MixcutFrameworkLimits`
- `apps/creative/studio/src/pages/teardown/ItemDetailPage.tsx:591`（`<video src={item.videoUrl}>`）、`InsightPage.tsx`、`ComparePage.tsx`
- `apps/creative/studio/src/features/teardown/ui/ScriptModal.tsx:256-266`、`ReportReviseModal.tsx`
- `apps/creative/studio/src/registry.ts`、`docs/ROUTES_CREATIVE.md`、`studio/src/app/router.tsx`
- `apps/workbench/studio/src/pages/studio/StudioPage.tsx:129-153`
- `api/src/infra/media_probe.py:531`（`create_browser_preview`）、`modules/library/service.py:770`、`infra/archive/blobs.py:157`
- `api/src/infra/llm/base.py:72`（V1 不拼 tool 消息）

**源码包**

- `…/getref/tools/batch_getref_run.cjs`：30 行 `VISION_BATCH=12`；约 168 行 `VISION_PROMPT`；355-388 行三帧拼图；`makePlayable`；视觉失败置空；`structurePrompt`
- `…/getref/tools/batch_getref.cjs`：109 行 `normalizeTags`；135 行 `parseLinks`；314 行 `mergeShots`
- `…/getref/tools/batch_getref_ai.cjs`：34 行 `LIMITS`；45 行 `systemPrompt`
- `…/getref/tools/batch_getref_ai_tools.cjs`：203 行 `TOOLS`；205 行 `compare_videos`（逐段对照）；302 行 `save_insight`；342 行 `citeCards`
- `…/getref/tools/batch_getref_compare.cjs`：`interval`/`total`/`describe`
- `…/getref/tools/batch_models.cjs`：`VISION_FALLBACK`（素材理解链路）
- `…/getref/tools/batch_framework.cjs`：框架 = 按顺序的段（开头/中段/结尾）+ 功能标签 + 复用次数
- `拆解接剪辑/剪辑中台-兼容上线-20261116/README.md`：框架复用、从框架创建剪辑工单、快照语义
- `拆解/悠悠兔采集拆片工具/单条直送/批量试用说明.md`、`调研与首版方案.md`：投放口径与批次规则
- `拆解/视频采集与拆解-通用版/README.md`：设备指纹/入口会话/规则版本
