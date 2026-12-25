# tang-studio 合并方案与实施计划（2026-12-24）

> 对象：`unzipped/tang-studio/`（源：192.168.77.47 `/home/tang-studio/app`，唐老师拆解工作台的雨范实例，2026-12-23 同版，64 个文件）。
> 基线：当前仓库 main（含未提交文档改动）。本方案不含「不搬」项；「已有不用搬」只作对照，不进入计划。
> 用途：后续新对话问混剪 / 拆解待办时先读 `docs/TODO.md`，再读本文；转成 TODO 行时引用本文编号（MB-* / P1-* / P2-* / G-* / H-*）。
> 2026-12-24 晚补充：按「先看 tang 前端、再回后端验证」补做了拆解板块深度调研，见 §11（报告页 TFR-* / 其他页面 TFP-*）；分阶段实施计划见 §12（Phase 8–12）。

## 0. 结论速览

| 分类 | 编号 | 内容 | 计划阶段 |
| --- | --- | --- | --- |
| 必搬 | MB-1 | 表现分析看板（达标口径、排行、阈值复盘、元素透视、素材明细、元素复核、相似片段对照） | Phase 3 |
| 必搬 | MB-2 | 投放数据与拆解打通（素材级指标、统计区间、视频匹配、Excel 兜底） | Phase 1 |
| 可搬 P1 | P1-1 | 拆解规则参数化、按商品默认规则、换规则重拆继承、同条件复用 | Phase 2 |
| 可搬 P1 | P1-2 | 批量归类 + 产品与竞品对比面板 | Phase 5 |
| 可搬 P1 | P1-3 | 柚柚兔单条采集 + 原片服务端下载（校验 / 转码兜底 / 内网中转） | Phase 4 |
| 可搬 P1 | P1-4 | 浏览器分块直传对象存储（续传、收件箱、清理） | Phase 4 |
| 可搬 P1 | P1-5 | 批次 / 单报告导出（JSONL 台账 + 四张工作表 xlsx） | Phase 5 |
| 可搬 P1 | P1-6 | 任意勾选 1–30 条交给 AI 洞察 | Phase 5 |
| 可搬 P2 | P2-1 | 创意库搜索 / 已人工修改筛选 / 排序 / 详情摘要 | Phase 5 |
| 可搬 P2 | P2-2 | 拆解任务 / 进度页 | Phase 5 |
| 可搬 P2 | P2-3 | 扩展「我的批次」页 + 后台批次 worker | Phase 4 |
| 可搬 P2 | P2-4 | 云端 ASR 回退本地 + 临时音频清理 + 词级时间戳 | Phase 6 |
| 可搬 P2 | P2-5 | 自定义 Python 适配器机制 | Phase 6 |
| 可搬 P2 | P2-6 | 邀请链接与一次性工作台入口 | Phase 6 |
| 查漏补缺 | G-1 … G-11 | 见 `3.1，已分配到各 Phase | 分散 |
| 健壮性横切 | H-1 … H-3 | 见 `3.2，已分配到各 Phase | 分散 |
| 已有 | — | 见 `4（对照清单，不搬） | — |
| 不搬 | — | 见 `5（架构 / 体系差异） | — |

## 1. 对象、架构差异与合并原则

- tang-studio：每公司一实例；Python 标准库 `http.server` + SQLite + JSON 文件 + 本机落盘（可选阿里云 OSS 同步）；环境变量配置模型 / ASR / OSS；设备指纹 + 公司口令 + 邀请链接进入工作台；原生 JS 单页工作台（`workbench/studio.js` 91KB、`workbench/performance/` 约 100KB）。
- 当前工作台：FastAPI + PostgreSQL + Alembic + 队列 + S3（boto3）+ 账号 / 角色 / 权限 + React studio + MV3 采集扩展；拆解模块在 `apps/creative/api/src/modules/teardown/`，路由前缀 `/teardown`（对外 `/api/v1/teardown/...`），页面在 `apps/creative/studio/src/pages/teardown/`。
- 合并原则：
  1. 只把能力搬进当前体系（FastAPI / PG / 现有队列与存储 / 现有权限 / React studio / MV3 扩展），不引入 tang 的运行架构。
  2. 所有「必搬 + 可搬 + 查漏补缺」都进入实施计划，不按实施成本裁剪；判断标准是是否让工作台更完整、更健壮。
  3. 不破坏已有能力与数据：旧报告、旧模板、已有采集设备配对、现有前端导出全部保留兼容。
  4. 每项给出：tang 做法 / 当前差距 / 落点 / 验收；编号在实施计划与 TODO 中复用。

## 2. 关键证据（tang 源码 ↔ 当前仓库）

### 2.1 MB-1 表现分析看板

- tang 后端 `performance.py`：
  - `:21-25` 九个元素维度（NAMES）与硬编码词表（POINTS / SPEECH / OPTIONS，女性内衣卖点、口播句式）、`UNKNOWN='待确认'`；
  - `:45 tag()` 读取 `note['elements']` + 关键词兜底归类；
  - `:74 evidence_for()` 校验档案路径 / 实例 / 视频 / `source_sha256` / 镜头编号，防止过期或错配档案进入统计；
  - `:88 visible_rows()` 只对 `yufan`/`yf12231424` 实例 + 共享库开放；`:97 dataset()` 组装「拆解 + 投放 + 复用」数据集（其中 `duplicate=False` 恒为假，见 G-5）；
  - `:135-185` 元素复核：`element_reviews.sqlite3`，按 (task, 镜头, version) 追加版本，`rev` 不匹配即冲突。
- tang 接口：`studio.py:525` `POST /studio/performance/review`、`:568` `GET /studio/performance/data`。
- tang 前端：
  - `workbench/performance/index.html:13` 四个页签「表现分析 / 元素透视 / 阈值复盘 / 素材明细」，`:14`「数据口径」，`:45`「ROI 底线」，`:53` `#pivot`；
  - `dashboard.js:66` 初始状态（底线 `cut=250` 即 2.50、`basis=pay`、`scope=normal`、时长三档、分组样本下限、排序）；`:201 rank()` 排行、`:236 movies()` 看原片、`:293 comparison()` 两组对比；
  - `metrics.js`（约 16 行）口径函数：`roi = 金额/消耗`、`pass = 金额×100 ≥ 底线×消耗`、整组 ROI / 去头部 ROI / 中位数 / 达标率；
  - `pivot.js:3 createElementPivot`、`:161`「只看已复核镜头」、`:202`「同步对照两段原片」、`:287 reuseHTML`（相似片段复用列表）。
- 当前缺口：`apps/creative/api/src/modules/teardown/` 无 performance 模块，全仓无 ROI / 达标率 / 元素透视实现；`builtin.py:151-164` 内置模板逐镜头字段是自由文本（画面 / 景别 / 运镜 / 动作 / 道具 / 场景 / 人物），没有 `elements`；`pipeline.py:59-72` 镜头与抽帧参数写死。

### 2.2 MB-2 投放数据与拆解打通

- tang：`batch.py:23 parse()` 解析柚柚兔导出表（表头别名、`消耗` 别名、正消耗筛片、ID 与详情链接匹配、单一站点、12000 行 / 160 列 / 8MiB 上限见 README）；`:107 Batches`、`:128 create()`（按设备+文件摘要+plan+来源生成批次 ID、幂等）、`:170 finalize()`、`:225 action()`、`:355 export()`；`service.py:858` `/v1/batches`；`studio.py:206` 记录 `metric_source = 柚柚兔日表 · period` 等来源。
- tang 另有 `yyt-list` 批次来源，但本包内没有写入实现：只在 `job_monitor.py:96`、`studio.py:206`、`workbench/studio.js:1926/2015/2031`、`dashboard.js:40` 被读取（由外部「剪辑机」服务生成）——方案不依赖该外部服务。
- 当前已有可复用底座：`apps/creative/api/src/modules/yyt/router.py:136` `GET /yyt/materials`（按团队 / 小组 / 成员 + 日期区间分页），入参 `author_type 1-3 / author_id / start_date / end_date`；`schema.py:134 MaterialRowOut` 已含 `video_id / file_name / link_url / category / tags / author_name / stat_cost / pay_order_amount / pay_order_count / roi / show_count / click_count / click_rate / convert_* / total_play / play_over_rate / like_count / comment_count`；`service.py:788 get_materials()`、`:695 _material_row()`。
- 当前缺口：yyt 前端只有「投放报表 / 任务与审核」两页（`apps/creative/studio/src/modules/yyt/module.ts:11,17`），素材接口未露出；teardown 与 yyt 之间无关联、无统计区间字段、无素材级投放快照表；yyt 素材接口无「净成交金额」字段。

### 2.3 P1-1 规则参数化、默认规则、重拆继承、同条件复用

- tang：`settings.py:123 plan()` 合并「本次显式 → 商品默认 → 公司默认」；`service.py:174 new_plan()`；`service.py:434 rerun()` 换规则重拆（继承 `period`、原表硬链接、原片硬链接、继承归类、另存新批次，旧批次保留）；`:489 reuse_or_analyze()` 同文件 + 同规则复用原结果；`analysis.py:40 boundaries(duration, cuts, profile)` 读取 `scene_threshold / min_seconds / max_seconds / frame_position / anchors`；`adapters/structure.py` 用 `anchors`（示例 2/3/5/10 秒）；`settings.py:110 ready()` 缺视觉模型时该规则不可选。
- 当前：`pipeline.py:57-72` 固定 `MAX_DURATION_SEC=180 / MIN_DURATION_SEC=1 / MAX_SHOTS=24 / MIN_SHOT_SEC=0.8 / SPLIT_LONG_SHOT_SEC=5.0 / STRIP_FRAME_POSITIONS=(0.15, 0.5, 0.85)`；`models.py:56 TeardownTemplate` 有 `spec`（提示词 / 自定义字段）与 `revision`；`service.py:2148 create_report()`；`ItemDetailPage.tsx:411` openAnalyze 默认沿用当前报告模板、`:666` 历史报告切换、`:703` 重新拆解（另建报告，旧报告保留）。
- 差距：参数不可配、无锚点、无「按商品默认模板」、重拆不继承统计区间 / 原表 / 归类、无同条件复用。

### 2.4 P1-2 批量归类 + 产品与竞品对比

- tang：`classification.py:9 MAX_BATCH=200`；`:39 update()` 批量归类（`owner / product / brand / rival_item`，校验 `revision` 乐观锁冲突，改归属不改原件与拆解）；`:92 inherit()` 重拆继承归类；`workbench/studio.js:2260 renderClassCompare()` 按「产品 / 归属 / 品牌」分组显示视频数、平均时长、常见开场（前两段）与条数。
- 当前：`router.py` 有单条 `PUT /creative/items/{item_id}/classification`；`LibraryPage.tsx:95` 已有多选集合（用于 `:420` 批量开始拆解、加入翻拍片单、`:413` 固定 2 条拆片对比），无批量归类、无归类对比面板。

### 2.5 P1-3 柚柚兔单条采集 + 原片服务端下载

- tang：`build/yufan/extension/manifest.json` 含 `https://*.douyoyo.com/*` + `detail.js`；`extension/background.js:200 stepBatch()`（逐条取址）、`:232 importExcel()`；`service.py:222 receive_merchant_clip()`（内网原片经插件中转，`/v1/youyou-file`）、`:898 /v1/youyou-local`（局域网直取）、`:259 submit()`（客户端取址后提交任务与观察值）；`media.py verify_media()` 校验。
- 当前：`capture-extension/manifest.json:5` Chrome ≥111，仅四个平台站点；`capture.js:11 MAX_BYTES = 200MB`；`router.py:116 /creative/upload`、`:139 /creative/links`（链接解析登记 + 手工补片）；无柚柚兔详情采集、无服务端原片下载 / 校验 / 转码兜底 / 插件中转。
- 限制差异：柚柚兔原片 1GiB / 10 分钟（README）对比当前拆解 `MAX_DURATION_SEC=180`、上传 200MB → 见 `8 D-1。

### 2.6 P1-4 浏览器分块直传对象存储

- tang：`workbench/direct.js:3 StudioDirect`（共享给工作台与扩展页：start / 分块 PUT / done / abort，按文件 + 修改时间 + 大小续传，已传块本地记住）；`oss.py:207 initiate`、`:215 sign_part`、`:240 complete`（分块签名地址）；`inbox.py:109 take`、`:146 sweep`（过期清理）、`:165 control`（`/v1/upload` 与 `/studio/upload` 三个操作）；README：每块 8 MiB、CORS 直连否则经服务器、建议生命周期规则清未完成分块。
- 当前：`api/pyproject.toml` 已有 `boto3>=1.35`、`httpx`、`pillow`，无 `openpyxl`；上传为单请求（`router.py:116`、`capture_router.py` items/source）；无 multipart 会话表与清理任务。

### 2.7 P1-5 导出（台账 + 四张工作表）

- tang：`batch.py:355 export()`（JSONL 台账：状态、尝试次数、`source_observation`、归档相对路径、`sha256`）；`studio.py:733 report()` + `service.py:637 report()`（导出该报告所在批次 Excel，四张工作表：原表与出处 / 详情与创意指标 / 镜头与口播 / 规则与解读，README）；导出文件里带服务器相对路径供管理员查档。
- 当前：`ItemDetailPage.tsx:632/647/658`「导出表格」为前端直出 `.xls` / `.csv`（按模板字段顺序，`entities/teardown/model/format.ts:235` 起）；无后端导出、无批次台账、无四表工作簿。

### 2.8 P1-6 任意勾选 1–30 条交给 AI 洞察

- tang：`studio.py:365` 校验 `1 <= len(ids) <= 30`，`:649` `POST /studio/threads` 以所选 ids 建对话；`studio.py:358 answer()`；`agent/tools.cjs:313 / 329 / 354 / 370 / 414` 五个工具（list_videos / read_breakdown / tag_stats / find_segments / compare_groups）。
- 当前：`router.py:894 / 939` 已支持对话与已存洞察；`insights_agent.py:420 / 438 / 525 / 620 / 743 / 811 / 847` 已有 7 个工具（多 compare_videos、save_insight）；`InsightPage.tsx:482` 对话范围 = 筛选（`scopeProductId / scopeCompetitorId / scopeOwnershipKind`），不能任意勾选；`LibraryPage.tsx:413` 拆片对比固定 2 条。

### 2.9 P2 各项

- P2-1 搜索 / 筛选 / 排序：tang `workbench/studio.js` 搜索命中标题、编号、台词（`movies()` 中 `[x.title, x.vid, ...x.frame, ...x.shots.map(t => t[4])]`）；库内可排序 cost / roi（`renderLibrary` 中 `f.sort === 'cost' | 'roi'`）；有「已修改」筛选。当前 `selectors.ts:3-24 LibraryFilter` 只有 product / competitor / ownership / origin / owner / 三组标签，无关键词与 edited；`LibraryPage.tsx:90` 无搜索框。
- P2-2 任务 / 进度页：tang `studio.py:562` `/studio/jobs(/:id)?`、`job_monitor.py` progress / snapshot；工作台有「拆解任务」入口与 `renderQueue`（拆片中 / 下载校验中 / 排队 / 失败）。当前无 jobs 路由与页面，状态只在列表与详情展示。
- P2-3 扩展「我的批次」：tang `batch.py:20 LEASE=95` 秒、`:225` action（claim / fail / transfer / retry / pause）、`:260` 超时未回报 → `attempts>=3` 判解析失败、`:308` 退避 `min(30, 5×attempts)` 秒、transfer 中转延长 600 秒；`extension/page.html` 有「我的批次」面板（开始 / 继续、暂停取址、重试失败项、换规则重拆、导出 Excel、下载台账）。当前扩展无批次页与后台 worker（`capture.js` 单条采集）。
- P2-4 ASR 健壮性：tang `analysis.py:104 dashscope()` 限流 / 临时错误退避重试（每次 +5 秒）、`:168 transcribe_cloud()`（云端按文件转写、临时音频放对象存储、完成后删除，失败回退本地）、`:160 spoken_in()` 用字级时间取每镜台词、`:238 last_frame_time()`、`:99 brief()` 错误说明去掉签名地址并截断 160 字。当前 `api/src/infra/asr/http_provider.py`（通用 HTTP 转写，同步 / 异步 / 模板字段）+ `studio/src/pages/asr/AsrConfigPage.tsx` 配置页；自动回退本地与临时音频清理未见实现（G-7）。
- P2-5 自定义适配器：tang `adapters/vision.py:3`（每组最多 6 帧）、`:73 inspect`、`:143 whole`；`adapters/structure.py`（anchors 统计 + 复核问题）；`settings.py:110 ready / digest`。当前模板可自定义 shot / video 字段与提示词（`builtin.py:151-198`、LLM 配置页），无外部脚本适配器。
- P2-6 邀请链接 / 一次性入口：tang `studio.py:61 grant()`（`ticket` 60 秒一次作废 / `invite` 默认 30 天可重复打开）、`:74 exchange()`、`setup_client.py:97 invite()`、`plugin_access.py:53 enroll()`（公司连接密码首次接入）。当前是账号 + 角色 + 权限 + 采集设备 Web 配对（`capture_router.py:133-200`），无邀请 / 票据表。

### 2.10 健壮性横切证据

- 租约 / 重试 / 退避：`batch.py:20 / :260 / :308`；中转延长：`:290` 附近 `transfer` 设 `now+600`；批次事件流水：`batch_events`（`:107 init`）。
- 同条件复用：`service.py:489 reuse_or_analyze()`；重拆继承：`service.py:434 rerun()`、`classification.py:92 inherit()`。
- 档案绑定：`performance.py:74 evidence_for()`（instance / id / sha256 / 镜头编号与连续性）；`batch.py evidence()` 校验 `id` 与 `source_sha256`。
- 启动校验与规则就绪：`settings.py:23 check_settings`、`:61 check_vocabulary`、`:110 ready`。
- 错误脱敏：`analysis.py:99 brief()`；`service.py dispatch` 按异常类型映射 400 / 404 / 502 / 500 并截断消息。
- 乐观锁：`classification.py:39 update()`（revision 不匹配整批不保存）；`performance.py:151 review()`（rev 不匹配提示刷新）。
- 当前侧：已有 `pipeline.py:224 detect_boundaries / :1128 run_pipeline / :134 select_models`、`models.py:33/56/87/244`、模板 / 报告快照与人工修订（`router.py:381/409/423/435`）；新增能力需要按同套规范接入（鉴权、限流、分页、契约导出、迁移）。

## 3. 查漏补缺（对上一轮结论的修订与新增）

### 3.1 功能缺口（G）

| 编号 | 发现 | 影响 | 计划归属 |
| --- | --- | --- | --- |
| G-1 | 批次租约 / 重试 / 退避 / 暂停 / 失败项 / 事件流水（`batch.py:20/225/260/308`）；插件「中转」可延长 600 秒 | 没有它，交互式取址和原片下载会卡死或重复处理 | P1-3、P2-3、Phase 2.3 / 4.2 |
| G-2 | 同条件复用（文件 SHA + 规则摘要 → 原批次 / 原结果，`service.py:489`）与换规则重拆继承（`:434`：period、原表、原片硬链接、归类继承、旧档案保留） | 当前重拆不继承、不避免重复计算；批次换规则后会丢失统计区间语义 | P1-1、Phase 2.2 |
| G-3 | 相似片段扫描器不在本包：`element_index.json` 只有读取（`performance.py:100/132`），未见写入实现；前端「同步对照两段原片」（`pivot.js:202`）依赖它 | 不补扫描器，「相似片段复用 / 对照」就没有数据 | MB-1、Phase 3.5 |
| G-4 | 元素复核与现有「人工修订」是两套：tang 复核存 `element_reviews.sqlite3`（`performance.py:135-185`），不改模型结果；当前修订是 `revision / originals / restore`（`router.py:409/423/435`） | 两套口径并存会打架；需明确复核值只覆盖表现分析的「元素」，报告仍走现有修订，另在详情标注已复核 | MB-1、Phase 3.1 / 3.3 |
| G-5 | 「严格样本」的 `duplicate` 在 tang 里恒为 False（`performance.py dataset` 写死 `duplicate=False`，`dashboard.js:93` 严格样本依赖它） | 照搬会让该开关名不副实 | MB-1、Phase 3.6（补真实重片判定：同文件 SHA / 同 video_id 多任务 / 相似片段对） |
| G-6 | 阈值复盘与「底线 +0.1 预览」是两套：`dashboard.js:113-114` 用 `previous / cut` 比较两档；`:171-172` 即时显示「底线提高至 X → 达标消耗减少 / n 条掉线」 | 只做排行榜会缺「底线变化影响谁」的决策能力 | MB-1、Phase 3.2 / 3.4 |
| G-7 | 错误脱敏（`analysis.py:99`）、启动校验（`settings.py:23/61`）、规则就绪（`:110`）是独立健壮性项 | 直接关系到故障可定位、不泄露签名 URL / 密钥 | H-1、Phase 2.1 / 6.4 |
| G-8 | 九维元素的来源是 `interpretation.shots[].elements`（`performance.py:45`），而当前内置模板只有自由文本字段（`builtin.py:151-164`），且 tang 的词表 / 关键词（`performance.py:21-24`）硬编码为雨范女性内衣 | 只搬看板不补元素抽取会得到大量「待确认」；直接照搬词表会绑死业务 | MB-1、Phase 3.1 |
| G-9 | yyt 素材接口要按维度（`author_type 1-3 + author_id`）+ 日期区间分页遍历，且无净成交金额字段（`schema.py:134` 有 `pay_order_amount`、`roi`，无 `net`） | 决定「支付 ROI」能做、「净成交 ROI」要另取数或降级 | MB-2、Phase 1.1 / 1.4，决策 D-2 / D-6 |
| G-10 | 柚柚兔视频编号与当前采集编号口径可能不同（当前 `source_meta.videoId` 来自平台；yyt `video_id` 是柚柚兔素材编号）；tang 靠批次链接 / 详情 key 绑定 | 不核对映射会匹配不上（大量「待匹配」进不了分母） | MB-2、Phase 1.3 |
| G-11 | 时长 / 大小上限冲突：tang 柚柚兔原片 1GiB / 10 分钟，当前拆解 `MAX_DURATION_SEC=180`（`pipeline.py:57`）、采集 `MAX_BYTES=200MB`（`capture.js:11`） | 直接搬下载会让下游拒收；需统一护栏与提示 | P1-3、Phase 4.5，决策 D-1 |

补充的小项（并入对应条目，不单列编号）：
- 单报告四表导出（`studio.py:733`）并入 P1-5。
- 详情摘要（字数、节奏、平均镜头时长：`library.py:171 summarize`）并入 P2-1。
- 元素透视的「同片 / 同镜」两种模式、格间重叠不可相加、样本少于 3 条复核提示、消耗集中提示、固定对照与两组对比、只看已复核（`pivot.js:161 / 171 / 197-208`）全部并入 MB-1。
- 列表排序（消耗 / ROI）与「产品与竞品对比」的分组统计（视频数 / 平均时长 / 常见开场）并入 P1-2 / P2-1。
- 柚柚兔详情页 15 项广告指标读取并入 P1-3。
- tang 的 `yyt-list` 外部批次来源不重现；统一用 yyt 素材接口 / Excel 导入（见 `2.2）。

### 3.2 健壮性横切（H）

| 编号 | 内容 | 依据 | 落点 |
| --- | --- | --- | --- |
| H-1 | 外部调用统一护栏：超时 / 退避重试 / 错误脱敏截断 / 下载大小与时长校验 / 来源白名单（SSRF）；规则与词表启动校验、规则就绪校验 | `analysis.py:99/104`、`settings.py:23/61/110`、`media.py verify_media` | 新增规则 / 下载 / 适配器 / ASR 路径；Phase 2.1 / 4.2 / 6.4 |
| H-2 | 数据契约版本化：模板 / 规则 / 元素词表 / 相似扫描都带版本摘要（digest）随批次与结果冻结；档案 ↔ 报告 ↔ 素材 sha 绑定；复核 / 归类用乐观锁 | `settings.py digest`、`performance.py:74`、`classification.py:39`、`performance.py:151` | Phase 1.3 / 2.1 / 3.1 / 6.4 |
| H-3 | 迁移与契约：新表走 Alembic 单 head，过 `api/tests/test_migrations.py` 的 upgrade + metadata 对比；接口变更后导出 OpenAPI 契约；新页面在 `modules/teardown/__init__.py` 注册权限（参考现有 `page:teardown-*`）并在 creative studio 注册导航 | `apps/creative/api/src/modules/teardown/__init__.py`、`api/pyproject.toml` | Phase 0.2；每个 Phase 收尾 |

## 4. 已有不用搬（对照清单）

| tang 能力 | 当前实现（证据） | 说明 |
| --- | --- | --- |
| 四平台页面采集（抖音 / 罗盘 / 千川 / 巨量创意）+ 候选 + 页面指标 + 待补片 | `apps/creative/capture-extension/`（`manifest.json:5` Chrome ≥111）、`capture_router.py:133-242`、`capture.js:11` | 当前是 Web 审批设备；tang 是 CLI allow/revoke + 公司密码（不搬） |
| 拆解主链：ASR、翻译、镜头切分、三帧拼图、逐镜头 + 综合、失败占位 / 补跑 / 继续 | `teardown/pipeline.py:224 / :1128`、`router.py:281 / :294`、`llm_settings.py` | 当前可配多供应商模型与提示词；tang 用环境变量 |
| 口播原文 / 中文对照 / 逐句跳转 / 结构公式 / 段落色带 / 逐镜头表 | `ItemDetailPage.tsx`（口播对照、段落色带、逐镜头）、`router.py:107` | 当前详情页已具备 |
| 人工修订：逐镜头 / 整条标签、段落、卖点、画面文字，留 AI 原值并可恢复 | `router.py:381 / :409 / :423 / :435`、`models.py:56` 模板 / 报告快照 | 比 tang `edits.json`（`library.py:237/262`）更全；元素复核按 G-4 另设 |
| 创意库筛选、批量选、翻拍片单、批量拆解、拆片对比 2 条 + 历史 | `router.py:107 / :395 / :754`、`LibraryPage.tsx:95/413/420`、`ComparePage.tsx:342` | 缺搜索 / 批量归类 / 任意范围洞察，分别在 P2-1 / P1-2 / P1-6 |
| AI 洞察对话、出处校验、引用卡片、存成洞察、对话历史；2 条报告 AI 对比 | `router.py:894 / :939`、`insights_agent.py:420-894`（7 工具） | 工具比 tang 多 `compare_videos / save_insight`；缺任意勾选范围（P1-6） |
| 模板 / 词表 / 产品 / 竞品管理 UI；模板修订号 | `models.py:33 / :56`、`builtin.py:151-198` | tang 用 `customer.json` 配置（不搬），规则参数化见 P1-1 |
| 对象存储 + 签名直链（原片 / 关键帧 / 转码副本） | `api/pyproject.toml` boto3、`router.py` 预签名 | tang 是本地落盘 + 后台上传 OSS（`oss.py:200/298`）；等价能力已在当前体系；缺浏览器直传（P1-4） |
| 模型 / 用量 / 权限：LLM 配置页、备用模型、单价与用量、ASR 配置、角色权限 | `llm_settings.py`、`studio/src/pages/asr/AsrConfigPage.tsx`、`teardown/__init__.py` | 比 tang 环境变量 + 每实例配置更完整 |
| 单报告导出（前端 xls / csv） | `ItemDetailPage.tsx:632/647/658`、`format.ts:235` | 保留；后端四表导出见 P1-5 |
| 拆解→混剪框架草稿、脚本草稿、反馈 / 点踩、对比、重试失败镜头、C8 费用 | `router.py:260 / :294 / :344 起` | tang 没有或更弱 |

## 5. 不搬（架构 / 体系差异）

- 每客户一实例、`customer.json`、SQLite + JSON 文件、标准库 `http.server`、环境变量配置模型 / OSS / ASR（tang `service.py` 顶层、`settings.py`）。
- 设备指纹 CLI（`setup_client.py allow / revoke`）+ 公司连接密码（`plugin_access.py:53`）+ `shared_library` 开关：当前是账号 / 角色 / 权限 + Web 设备审批；共享由「全部用户 / 归属范围」实现。只借「邀请链接 / 一次性入口」概念（P2-6，按当前权限体系重做）。
- noVNC `workbench/desk.js`（190KB）+ `window_bridge.py` 远程窗口：只是柚柚兔登录与内网原片中转配套，不搬整套。
- 雨范硬编码九维词表 / 关键词（`performance.py:21-24`）、实例白名单 `visible_rows`（`:88`）、原生 JS 单文件前端（`workbench/`）。
- `yyt-list` 外部「剪辑机」队列机制（本包无写入实现）；改用当前 yyt 素材接口或 Excel 导入。
- tang 的旧版 `/studio/history` + `insights` 表（与 threads 并存的两套洞察）：当前已有 threads + saved 统一模型，不引入旧套路。

## 6. 合并方案（目标设计）

### 6.1 模块落点

| 能力 | 后端落点（`apps/creative/api/src/modules/teardown/`） | 前端落点（`apps/creative/studio/src/`） | 扩展 / 其他 |
| --- | --- | --- | --- |
| MB-1 看板 | 新增 `performance.py`（元素抽取、口径、数据集、透视）、`performance_router.py`（`/teardown/performance/*`）、`similarity.py`（扫描 worker） | 新增 `pages/teardown/PerformancePage.tsx` + `features/teardown/performance/`（总览、排行、阈值复盘、素材明细、透视、复核抽屉、口径弹层）；路由与导航注册 | — |
| MB-2 投放数据 | 新增 `metrics.py`（快照 / 匹配 / 导入）、`metrics_router.py`（`/teardown/performance/metrics/*`）；调用 `modules/yyt/service.py:788 get_materials`；Excel 解析（新依赖 `openpyxl`） | 投放数据导入 / 状态 / 匹配修正界面（放在 Performance 或独立「投放数据」子页 / 弹窗） | — |
| P1-1 规则与批次 | 扩展 `TeardownTemplate.spec`（`params`：`scene_threshold / min_seconds / max_seconds / frame_position / frame_positions / anchors / asr / language / questions / adapter`）、新增 `rule_bindings` 支持按商品默认；扩展 `pipeline.py` 读取规则参数；`reuse_or_analyze` 等价函数；新增 `batches.py` + `batch_router.py` | 模板编辑表单（参数、锚点、抽帧位）；批量拆解 / 重拆选择规则与继承提示；「重新拆解」沿用历史报告；新建拆解弹窗 | — |
| P1-2 批量归类 / 对比 | `service.py` 新增批量归类接口（≤200、乐观锁）；归类对比可前端聚合或后端聚合 | `LibraryPage.tsx` 批量归类弹窗；产品与竞品对比面板 | — |
| P1-3 柚柚兔采集 | `youyou_capture.py`（详情解析 / 校验 / 下载 worker / 转码兜底 / 插件中转）接入现有 `worker.py` 队列 | 条目详情展示柚柚兔详情指标 / 来源 | 扩展新增 `detail.js`（`douyoyo.com`）与取址流程 |
| P1-4 分块直传 | `uploads.py` 扩展 multipart 会话 + `upload_router.py`；S3 `create_multipart_upload / upload_part presign / complete / abort`；`maintenance.py` 挂过期清理 | 共享 `StudioDirect` 等价前端模块（`features/teardown/lib/directUpload.ts`） | 扩展采集页接入分块上传 |
| P1-5 导出 | 新增 `exports.py` + 路由（批次 / 报告 / 台账）：xlsx 四表（`openpyxl`）、JSONL；对象存储保存原始快照与导出文件 | 批次页 / 详情页导出入口；保留现有前端导出 | — |
| P1-6 任意范围洞察 | 扩展 `insights_agent.py` / `service.py` threads：`scope = {filter | itemIds}`（1–30）；兼容已有按筛选会话 | `InsightPage.tsx` 勾选范围、范围条、超限提示；创意库「交给 AI 洞察」入口 | — |
| P2-1 … P2-6 | 见 `7 各 Phase；新表与接口见 `6.2 / `6.3 | 搜索框、edited 筛选、排序；任务页；邀请 / 票据管理；适配器注册校验 | 扩展「我的批次」页 |

### 6.2 数据模型（新增迁移，Alembic 单 head；均在 `api/migrations/versions/` 下）

| 表 | 关键字段 | 说明 |
| --- | --- | --- |
| `teardown_metric_snapshots` | id、video_id、source（`yyt / excel / page`）、`period_start / period_end`、维度（`author_type / author_id / author_name`，可空）、`metrics JSONB`、`fields JSONB`（Excel 原行 / 页面指标）、`raw_key`（原始表对象存储 key）、`source_sha256`、`batch_id`、`fetched_at` | 素材级投放快照；同来源+同区间+同视频+同批次唯一；支持「同一视频多条观察行」（保留多行，不累加） |
| `teardown_batches` | id、name、source（`excel / yyt / detail / creative / rerun`）、`parent_batch_id`、`plan JSONB`（product / template_id / template_digest / period / rule 参数 / include_unspent）、status、counts、`report_key`、created_by、created_at | 批次；同设备（账号）+ 文件摘要 + plan 摘要 + 来源生成幂等 ID |
| `teardown_batch_items` | batch_id、video_id、item_id、report_id、state、attempts、total_attempts、lease、after、error、last_failure、info JSONB、record JSONB（原行字段）、cache JSONB | 批次行；唯一 (batch_id, video_id)；状态：待解析 / 解析中 / 待处理 / 已复用 / 失败等 |
| `teardown_batch_events` | batch_id、video_id、event、at、note | 事件流水（领取 / 失败 / 中转 / 重试 / 重拆） |
| `teardown_metric_imports`（可选并入 batches） | id、filename、sha256、raw_key、created_by、created_at、row_count / excluded / invalid | Excel 原始快照登记 |
| `teardown_rule_bindings` | product_id（可空 = 公司默认）、template_id、updated_by、updated_at | 按商品默认规则；选择次序：本次显式 → 商品默认 → 公司默认 |
| `teardown_performance_reviews` | id、report_id、shot_index、`element_version`（报告元素 / 证据摘要）、rev、values JSONB、note、created_by、created_at；唯一 (report_id, shot_index, element_version, rev) | 元素复核版本；与现有 `report revision`（改报告）分开，见 G-4 |
| `teardown_similarity_matches` | id、item_a、item_b、shot_a、shot_b、score、`scanner_version`、scanned_at、evidence JSONB | 相似片段对（Phase 3.5 扫描器产出）；reuse 展示与双片对照 |
| `teardown_share_links` | id、token_hash、label、scope JSONB（页面 / 数据范围 / 只读或可写）、expires_at、revoked_at、created_by、last_used_at | 邀请链接（P2-6）；只存哈希，撤销即失效，留审计 |
| `teardown_entry_tickets` | id、token_hash、user_id / device_id、expires_at（60 秒）、consumed_at | 一次性工作台入口（P2-6，可由当前采集扩展 / 工作台生成） |
| `teardown_upload_sessions` | id、owner_id、filename、size、sha256、part_size、s3_upload_id、`key / inbox_key`、state、created_at、expires_at | 分块直传收件箱（P1-4）；过期由 maintenance 清理并 abort |

另：`teardown_items` 增加 `period` / 统计区间字段（文本，随批次冻结）与 `match_status / yyt_video_id`（或放 `source_meta`，迁移时确认）；`teardown_templates` 无需新列，规则参数放 `spec.params` 并加 `spec_digest` 计算字段（结果里存摘要）；`teardown_reports` 记录 `template_digest / result_version`（用于复核版本）。

### 6.3 接口清单（沿用 `/api/v1/teardown` 前缀；新增页面都要注册权限点）

- 投放数据与批次：`GET/POST /performance/metrics`（yyt 拉取快照 / 导入 Excel 兜底）、`GET /performance/metrics/summary`、`POST /batches`、`GET /batches`、`GET /batches/{id}`、`POST /batches/{id}/start|pause|retry|rerun`、`GET /batches/{id}/export.jsonl`、`GET /batches/{id}/report.xlsx`、`POST /batches/{id}/items/{video_id}/claim|fail|transfer`、`GET /batches/{id}/items/{video_id}/evidence`、`POST /items/{id}/match`（手动关联投放记录）。
- 规则 / 模板：扩展 `POST/PUT /templates`（接收 `params`）、`GET /templates` 返回 `ready / ready_reason`；`PUT /products/{id}/default-template` 或通用 `rule-bindings` 接口。
- 看板：`GET /performance/data`（筛选参数：`basis / duration / scope / structure / product / owner / brand / threshold`）、`GET /performance/pivot`（或由 data 返回前端计算）、`POST /performance/review`、`GET /performance/reviews`、`GET /performance/methodology`（口径文案 / 版本）、`GET /performance/reuse`。
- 洞察：`POST /insights/threads` 支持 `itemIds`（1–30）或筛选 scope；`POST /insights/threads/{id}/messages` 不变。
- 创意库：`GET /creative/items?q=`（标题 / 编号 / 台词搜索）、`?edited=1` 筛选、`GET /creative/items/class-compare`（或前端聚合）、`PUT /creative/items/classification/batch`（≤200，带 revision）。
- 任务：`GET /jobs`、`GET /jobs/{id}`（队列快照 + 进度 + 失败项）。
- 上传：`POST /uploads/multipart/start`、`POST /uploads/multipart/{id}/part-urls`（或每次请求返回该块签名）、`POST /uploads/multipart/{id}/complete`、`POST /uploads/multipart/{id}/abort`。
- 入口：`POST /share-links`、`GET /share-links`、`DELETE /share-links/{id}`、`POST /entry-tickets`；公开入口（链接 / 票据换会话或受限访问）挂在现有登录与鉴权层旁路。
- 导出：`GET /reports/{report_id}/export.xlsx`（四表）、批次 JSONL。

### 6.4 口径与关键设计决策

1. 达标口径照 `metrics.js`：`roi = 金额 / 消耗`（消耗 > 0 才算有效）；`pass : 金额 × 100 ≥ 底线 × 消耗`；达标消耗仅合计达标片；单片达标率 = 达标数 / 有效片数；整组 ROI = 全组成交 ÷ 全组消耗；去头部 ROI 剔除组内消耗最高一条；最大单片占比 = 最大达标片消耗 ÷ 达标消耗；中位数（成本）保留；默认只做支付 ROI，净成交流程位预留（D-2）。
2. 分母：有效素材 = 有消耗且有 ROI；未匹配投放的素材不进达标率分母（G-6 口径）；页面指标兜底作为「来源=页面快照」参与，但明确标记口径。
3. 筛选与展示：时长三档（<25s / 25–40s / >40s）、标准 / 严格样本（严格样本剔除重复片，需真实 `duplicate`，G-5）、结构条件（首镜 / 中段 / 末镜功能标签，预设「固定实测和直播间，比较开头」）、素材归类（产品 / 归属 / 竞品品牌）、分组样本下限、按框架组合 / 首镜 / 中段 / 末镜排行；格间可重叠不可相加；历史消耗不能预测新增预算的免责声明显示在方法论与页脚。
4. 元素抽取（G-8）：九维 = 出镜主体、拍摄场景、展示动作、卖点、口播讲法、景别、运镜、画面文字、人物细分。首选在模板 `shot_fields` 增加结构化 `elements`（或专用元素字段），视觉输出写入；次选由现有自由文本字段 + 关键词规则映射；所有选项、关键词（POINTS / SPEECH / OPTIONS）进租户级配置（系统设置 / 词表），不再硬编码雨范；未识别统一「待确认」/「未标卖点」/「无口播记录」/「其他」单选约束；每条元素带 `version`（= 报告结果摘要 + 元素词表版本），复核按月 G-4 存版本。
5. 复核 vs 修正：报告修改继续走现有 `revision / originals / restore`；元素复核（表现分析专用）存独立表，数据集按最新复核值覆盖自动元素，不改报告正文；详情页可显示「已复核」。两者都用版本摘要 + 乐观锁。
6. 视频匹配（G-10）：按 `yyt video_id == item.source_meta.videoId` 或 `awemeId` / `materialId` / 标题规范化自动尝试；未匹配可手动关联（写入 `match` 字段 / 映射表）；匹配后统计区间随快照区间；跨区间数据不混用。
7. 统计区间：批次与素材快照都带 `period_start / period_end`（以及展示文本 `period`），报告与导出带入 `metric_source` 标签（「柚柚兔日表 · 区间」「原表首条观察」「页面快照」）。
8. 上传与存储：沿用现有 S3 / MinIO，不引入阿里云 OSS 专用代码；分块 8 MiB、每块预签名 6 小时、总过期 24 小时清理；支持 CORS 直连与经服务器回退；收件箱对象完成取回后从临时位置移入正式存储（与现有对象布局兼容）。
9. 扩展：继续用 MV3 + 现有设备配对（`capture_router`）；新增后台 service worker 的批次步骤，设备密钥仍只存本机；请求带 `X-Studio` 等现有鉴权头替换为当前设备 Bearer；不引入公司口令。
10. 洞察范围：会话 scope 支持 `{kind:'filter', ...}` 与 `{kind:'items', ids:[...]}`（1–30，去重、必须已完成报告）；第一问定范围；历史恢复选片；超限提示。
11. 入口与分享（P2-6）：所有入口仍以当前账号权限为上限；邀请链接只存 token 哈希，可设只读页面 / 数据范围 / 过期 / 撤销 / 审计；60 秒 ticket 只对当前登录用户 / 已配对设备一次性换会话，复用现有会话服务。
12. 适配器（P2-5）：适配器放固定目录（后端部署目录），由管理员放置；注册表 / 白名单 + 脚本摘要校验（sha256）+ 子进程超时 + 只读工作目录 + 输出 JSON Schema 校验；规则 `spec.params.adapter` 引用；不开放通过 UI 上传 py 文件（除非另立安全评审）。
13. 错误与校验（H-1 / H-2）：外调错误统一脱敏（去 URL 签名 / 密钥 / 长参数，截断 160–200 字）；下载校验大小 / 时长 / sha256；启动校验模板参数、词表、适配器、yyt 配置；同条件复用按 `content_sha256 + plan_digest`；旧报告无 `elements` 时按文本映射兜底。

### 6.5 与现有系统边界

- 不新增应用、不建每客户实例；所有能力在 `modules/teardown` 与 creative studio 内；采集扩展保持 `apps/creative/capture-extension` 一个包。
- 权限：新页面 / 接口注册权限点（参考 `modules/teardown/__init__.py` 的 `page:teardown-*` 与 `teardown:read / manage / analyze`）；上传 / 邀请 / 复核等写接口按 `require("teardown:manage")` 或新增权限点。
- 队列：批次取址 / 下载 / 相似扫描 / 同步等耗时动作复用现有 worker + 队列（新增 job kind，带重试与恢复）；交互式领取（扩展 claim）用 `lease / attempts / after` 状态机，不引入 tang 的锁文件与线程。
- 迁移：新增字段对旧数据给默认值（`period=''`、`match_status='unmatched'` 等）；回滚按迁移 down 或 feature flag（新增能力开关放 runtime settings，便于灰度）。

## 7. 实施计划（覆盖所有必搬 + 可搬，不考虑实施成本）

> 原则：每个 Phase 自成一组可提交改动；后端迁移在 Phase 内一次到位并更新 `api/tests/test_migrations.py` 守卫；接口变更后重新导出 OpenAPI 契约；前端、扩展、共享 studio 按项目现有测试与覆盖率要求跑对应范围测试。

### Phase 0 · 准备与基线

| 任务 | 内容 | 验收 |
| --- | --- | --- |
| 0.1 依赖与迁移骨架 | `api/pyproject.toml` 加 `openpyxl`（Excel 导入 / 导出）；确认 boto3 multipart 能力；新增 `teardown` 迁移文件与模型；扩展 `tests/test_migrations.py` 覆盖 | 空库 `upgrade head` + `compare_metadata` 通过；单 head |
| 0.2 权限 / 导航 / 路由骨架 | 在 `modules/teardown/__init__.py` 注册新权限（`page:teardown-performance`、`page:teardown-jobs` 等）与角色默认；creative studio 模块注册新页面；OpenAPI 契约重导 | 契约检查通过；权限在角色中生效 |
| 0.3 评估文档与 TODO 挂号 | 本方案入库；`docs/TODO.md` 入口与速览表增加 tang-studio 合并方案行 | 新对话可从 TODO 找到本方案 |

### Phase 1 · 投放数据底座（MB-2；G-9 / G-10 / H-2）

1.1 模型与拉取：建 `teardown_metric_snapshots` / `teardown_metric_imports` / `teardown_batches` / `teardown_batch_items` / `teardown_batch_events`（表结构见 `6.2）；实现 yyt 素材拉取（遍历 `author_type 1–3` + `author_id` 分页、区间、`refresh`、限流与缓存），落快照（保留来源、区间、维度、原始字段）。
1.2 Excel 兜底导入：`openpyxl` 解析（表头别名、`消耗` / `总消耗` / `整体消耗`、阈值与规模限制、正消耗筛选、`include_unspent`、视频 ID 与详情链接校验、单站点、按视频去重、保留全部观察行不累加、原始表存对象存储）。
1.3 统计区间与匹配：为条目 / 快照增设 `period`；实现视频匹配（`video_id` 与 `source_meta.videoId / awemeId / materialId`、标题规范化、手动关联接口）；未匹配状态「待匹配」；页面指标快照作为来源之一。
1.4 查询与口径元数据：`/performance/metrics/*` 查询、刷新、导入状态；方法论文案与口径版本字段；错误脱敏与大小限制。
1.5 旧数据兼容：旧报告无投放数据时按「待匹配」处理，不影响现有页面。

**验收**：给定区间能从 yyt 拉到素材指标并落库；Excel 导入符合校验规则（错误行有原因并保留）；同视频多行不累加；同一批重复导入幂等；匹配正确率抽检；未匹配不计分母；刷新 / 分页 / 限流测试通过。

### Phase 2 · 规则、批次与任务底座（P1-1、G-1、G-2、G-7 部分；H-1 / H-2）

2.1 规则参数化：扩展 `TeardownTemplate.spec`（`params`：`scene_threshold / min_seconds / max_seconds / frame_position / frame_positions / anchors / asr / language / questions`），`spec_digest` 计算；`pipeline.py` 的 `detect_boundaries / build_shots / 抽帧` 读取参数（默认值保持当前常量，向后兼容）；支持锚点强制切点（优先于最短间隔）；支持每组帧数与位置（默认三帧）；启动校验参数合法性。
2.2 模板选择与规则就绪：`teardown_rule_bindings`（公司默认 / 商品默认）；`create_report` 解析「本次显式 → 商品默认 → 公司默认」；模板返回 `ready / ready_reason`（缺视觉模型、ASR 未配置、适配器不可用等）；现有「重新拆解」沿用当前模板并允许选择规则。
2.3 批次与重拆：建 `batches` 服务（来源：`excel / yyt / detail / creative / rerun`；幂等建批；状态机：待开始 / 进行中 / 已暂停 / 已完成 / 部分失败；`start / pause / retry / rerun`）；`rerun` 继承 `period`、原表（对象存储复制 / 引用）、原片（引用或复制）、归类继承、旧批次与人工修订保留；同条件复用：`content_sha256 + plan_digest + product` 命中现有归档则标 `已复用`。
2.4 交互式领取：`claim / fail / transfer`（`lease=95s`、`attempts>=3` 判失败、退避 `min(30, 5×attempts)`、transfer 延长 600 秒、事件流水写 `batch_events`）；扩展回报校验（`video_id`、`lease`、`after`）；租约回收任务（后台定时或领取时惰性回收）。
2.5 任务 / 进度 API 与恢复：`/jobs`、`/jobs/{id}`（队列快照、拆解中 / 下载校验中 / 排队 / 失败、进度、失败原因）；重启恢复挂到现有 worker 的 `recover_interrupted`（参考 `modules/teardown/__init__.py` 的既有钩子）；单任务进度。

**验收**：修改模板参数 / 锚点后拆解结果按新参数产出且旧报告不变；按商品默认模板生效；换规则重拆生成新批次 / 新报告并保留旧数据；同条件再次提交命中复用；领取超时、失败、重试、退避、暂停 / 继续 / 重拆行为与单测一致。

### Phase 3 · 表现分析看板（MB-1；G-3 / G-4 / G-5 / G-6 / G-8；H-2）

3.1 元素抽取：在视觉提示词与结果 schema 增加结构化 `elements`（九维：出镜主体、拍摄场景、展示动作、卖点、口播讲法、景别、运镜、画面文字、人物细分）；旧报告回退到自由文本 + 规则映射（景别 / 运镜 / 场景 / 人物 / 卖点 / 台词 / 画面文字字段）；维度、选项、关键词配置化（不再硬编码雨范）；未知 / 其他单选约束；元素版本摘要（报告结果摘要 + 词表版本）。
3.2 口径引擎：实现 `metrics` 等价计算（ROI、达标、达标消耗、单片达标率、达标组 ROI、去头部 ROI、最大单片占比、中位数、点击率、达标 / 待匹配 / 未达标）；达标占比与聚合按去重任务；`duplicate` 真实计算（同文件 SHA、同 `video_id` 多任务、相似片段对，G-5）；严格样本剔除重复；阈值复盘（两档底线切换素材）与「底线 +0.1」预览数据。
3.3 数据集接口：`/performance/data`（筛选参数、排序、分页）、`/performance/pivot`（维度交叉、同片 / 同镜、指标、已复核过滤、固定对照）、`/performance/reuse`、`/performance/methodology`；错误脱敏；大结果集分页 / 懒加载。
3.4 复核：`/performance/review` / `/performance/reviews`（九维值校验，卖点 / 口播可多选且未知 / 其他单选约束；`rev` 乐观锁冲突 409；历史版本次序）；与现有报告修订分离（G-4）。
3.5 相似片段扫描：新增 worker（可基于镜头关键帧 / 抽帧指纹 + 口播文本指纹，阈值可配），产出 `teardown_similarity_matches`（版本化；增量扫描新片，未扫描不推断）；为 reuse 与「同步对照两段原片」供数。
3.6 前端 PerformancePage：四个页签（表现分析 / 元素透视 / 阈值复盘 / 素材明细）+ 数据口径；总览（ROI 底线步进 0.05、达标素材消耗、单片达标率、达标组 ROI、最大单片占比、底线 - 达标消耗曲线、底线上调预览、达标消耗第一框架、消耗集中提示）；筛选（口径 / 时长 / 样本 / 结构条件 / 素材归类）、排行（框架组合 / 首镜 / 中段 / 末镜、样本下限、列说明、看原片、选两组对比）；阈值复盘；素材明细（搜索、达标筛选、卡片、点击抽屉）；元素透视（矩阵、同片 / 同镜、指标切换、只看已复核、固定对照、两组对比、格子抽屉含命中镜头 / 关键帧跳播 / 逐镜明细 / 复核历史与编辑）；相似片段列表与双片同步播放对照。
3.7 导航与权限：`/teardown/performance` 页面 + 菜单项；只读角色可看不可复核；写操作需 `teardown:manage`（或新权限点）。

**验收**：口径函数单测与 metrics.js 公式逐条对应；给定样例数据所有页面数字一致；复核冲突、历史记录、严格样本去重可验证；旧报告（无 elements）可用关键词兜底且显示「待确认」；reuse 对照可播放两段原片；方法论与免责声明可查看。

### Phase 4 · 采集、上传与扩展（P1-3、P1-4、P2-3、G-1、G-11）

4.1 柚柚兔单条采集：扩展新增 `detail.js`（`*.douyoyo.com` 详情页解析 15 项广告指标 + 视频 ID 核对）；采集页 / 工作台新增单条链接直送；校验链接与 ID 一致；单条自成批次（来源 `detail`）。
4.2 原片服务端下载 worker：按详情 / 列表页取原片地址（白名单站点 + 协议 + 私网地址拦截，SSRF 防护）；分段下载（Range、并发可控）、超时重试与退避、大小 / 时长校验（按统一护栏，见 4.5）、sha256 校验、无效 / 失效地址重试与来源标识变化重下；`转码版` 兜底；内网原片经扩展中转（`/v1/youyou-file` 等价物：扩展上传到当前 API，校验批次 / 文件编号）；LAN 直取仅白名单并可配。
4.3 分块直传：`teardown_upload_sessions` + S3 multipart（`create_multipart_upload / presigned upload_part / complete / abort`）；`start`（按文件 / 修改时间 / 大小幂等续传）、`part-urls`、`complete`（校验 ETag 列表与大小 / sha256）、`abort`；收件箱 key 与正式 key 前缀；`maintenance` 定时清理过期会话与未完成分块；CORS 能力探测，不支持时回退到服务器中转；大小上限与现有采集 / 上传一致按配置。
4.4 扩展「我的批次」与后台 worker：扩展新页面（批次列表、Excel 导入、开始 / 继续、暂停取址、重试失败项、换规则重拆、导出入口、批次行状态 / 失败原因 / 失败项列表）；service worker `stepBatch`（`claim` → 打开 / 读取详情页 → 提交 / 回报 → `fail / transfer`；慢插件提示；`lease` 超时处理）；扩展页与工作台共用 `StudioDirect` 等价上传模块。
4.5 上限统一（D-1 落地）：拆解 `MAX_DURATION_SEC` / 上传 200MB / 柚柚兔 1GiB·10 分钟的上限做成配置并在 API 错误、前端提示、规则校验处统一引用。

**验收**：柚柚兔单条采集链路（解析 → 下载 → 校验 → 入库）通过；内网原片中转通过；失效地址重试与转码版兜底生效；>200MB 文件分块续传（关页重开续传）通过；过期会话与分块清理可测；批次页所有按钮行为与状态机一致；「我的批次」在扩展重启后恢复。

### Phase 5 · 工作台交互与导出（P1-2、P1-5、P1-6、P2-1、P2-2；G-9）

5.1 批量归类：`PUT /creative/items/classification/batch`（1–200 条、`revision` 乐观锁、字段映射到当前 product / competitor / ownership_kind；不改原件与报告；重拆继承归类）；前端多选工具条加「批量归类」弹窗与冲突提示。
5.2 产品与竞品对比面板：创意库「产品与竞品对比」展开面板，按产品 / 归属 / 竞品分组显示视频数、平均时长、常见开场（前两段）及条数（数据来自当前筛选结果 / 或后端聚合接口）。
5.3 搜索 / 筛选 / 排序 / 摘要：创意库搜索框（标题 / 编号 / 台词，防抖；后端 `q` 参数 + 索引，PG `pg_trgm` 或 `ILIKE` 加索引）；「已人工修改」筛选；排序（默认 / 消耗 / ROI，依赖 Phase 1 数据）；详情摘要（字数、节奏快 / 正常 / 慢、平均镜头时长：由 `summarize` 等价逻辑后端返回）。
5.4 任意范围洞察：`POST /insights/threads` 支持 `itemIds`（1–30）或筛选 scope；对话 scope 兼容两种模式并持久化；前端 InsightPage 范围条 / 勾选入口；创意库多选「交给 AI 洞察」（≤30，超限禁用并提示）；历史对话恢复范围；工具复用现有 7 个（不移植 tang 5 工具）。
5.5 导出：`GET /reports/{report_id}/export.xlsx` 与 `GET /batches/{id}/report.xlsx`（四张工作表：原表与出处 / 详情与创意指标 / 镜头与口播 / 规则与解读；含服务器相对路径、sha256、来源观察）；`GET /batches/{id}/export.jsonl` 台账；导出文件写对象存储并登记；保留现有前端 `.xls` / `.csv` 导出。
5.6 任务 / 进度页：新增 `JobsPage`（对应 `/teardown/jobs`）：队列快照（拆解中 / 下载校验中 / 排队 / 失败）、进度条、失败原因、轮询与自动刷新；从创意库与详情页可跳转。

**验收**：批量归类冲突整批不保存、成功后列表与报告归类一致且重拆继承；对比面板数字与筛选结果一致；搜索命中标题 / 编号 / 台词且防抖正常；任意勾选创建对话并在历史中恢复；四表 xlsx / JSONL 可由脚本回读、字段齐全；任务页能看到进行中与失败任务。

### Phase 6 · 健壮性、适配器与入口（P2-4、P2-5、P2-6；G-7；H-1）

6.1 ASR 健壮性：云端转写失败（限流 / 临时错误 / 超时）按退避重试（+5 秒递增）后自动回退本地模型，结果标记 `degraded`；词级 / 字级时间戳优先用于每镜台词（`spoken_in` 等价）；临时音频（对象存储 / 本地）在成功 / 失败后清理，失败重试清理并记账；错误消息脱敏（去签名 URL / 密钥编号，截断）。
6.2 适配器机制：`adapters` 注册表（固定目录 + 管理员放置）；`spec.params.adapter` 引用；输入 `base.json` / `input.json`（只读证据目录）、输出 JSON 校验（`summary` / `shots` / `segment` / `vision` / `function_tag` / `selling_point` / `answers`）；`sha256` 摘要校验（已领取 / 已建批次脚本变化即拒绝或换新版本名）；子进程超时、内存 / 输出上限、只读工作目录；适配器就绪状态影响模板可用性；提供 `structure`（anchors 统计）与 `vision`（6 帧）两个等价示例（仅管理员启用）。
6.3 入口与分享：`teardown_share_links`（token 哈希、范围、只读 / 可写、过期、撤销、审计、最近使用）；`teardown_entry_tickets`（60 秒一次性，只能换当前账号 / 已配对设备会话）；公开访问路由按链接 token 解析范围并复用现有鉴权 / 审计中间件；不引入公司口令与设备指纹 CLI。
6.4 校验横切：启动时校验模板 `params`、词表、适配器、yyt 配置（`check_settings / check_vocabulary` 等价物），错误写入启动日志 / 健康检查；所有外调（yyt、下载 CDN、ASR、视觉、适配器）统一超时 / 重试 / 脱敏；数据契约摘要落在报告 / 批次 / 快照上，旧数据缺省可读。

**验收**：断网 / 模拟云端 ASR 失败时仍能回退本地完成转写并标记 `degraded`；临时音频不残留；适配器样例通过且摘要不匹配会被拒；邀请链接过期 / 撤销立即失效并留审计，60 秒 ticket 二次使用失败；启动校验能报出配置错误。

### Phase 7 · 全量验证与交付

- 后端：`pytest -q -n auto --cov=src --cov-fail-under=80`、`ruff check src tests migrations`、`mypy --platform win32 src`；Alembic 迁移 head 守卫；OpenAPI 契约 `export-openapi --check`。
- 前端：`apps/creative/studio` 的 vitest / lint / tsc / build；触及共享 `studio` 时跑覆盖率闸门；新页面组件与逻辑单测。
- 扩展：`node --test test/core.test.cjs` 等现有测试 + 新增 batch / detail / 上传逻辑测试；模拟页面联调。
- 契约与部署检查：局域网创意服务迁移与前端产物更新、`/api/v1/health`、关键接口 401/200 抽查；文档（README、本方案、TODO）同步。
- 覆盖核对：对照 `0` 表逐项打勾，确认 MB-1、MB-2、P1-1…P1-6、P2-1…P2-6、G-1…G-11、H-1…H-3 全部有实现与验收证据。

## 8. 待拍板与风险（产品 / 安全决策；不阻塞方案，计划内已含默认处理）

| 编号 | 事项 | 选项 / 默认建议 |
| --- | --- | --- |
| D-1 | 视频大小 / 时长上限（当前拆解 1–180 秒、上传 200MB；tang 柚柚兔 1GiB / 10 分钟） | 统一为配置项；默认保持现有护栏，柚柚兔原片单独配置上限并同步放开拆解时长（或保留 180 秒并提示）；需产品确认 |
| D-2 | 「净成交 ROI」数据源 — **2026-12-24 已拍板：本期不做，留痕** | 原因：yyt 素材接口只有支付口径（消耗 / 成交金额 / ROI），没有净成交金额字段，不臆造数据；痕迹：`metrics.py` 的 `DEFERRED_METRICS`、`GET /teardown/performance/metrics/methodology` 的 `deferred` 字段、Excel 模板「填写说明」与接口注释；计划：**Phase 3 表现分析看板接入前再评估**——yyt 素材接口或 Excel 导入能提供「净成交金额」就启用净成交 ROI 与支付 / 净成交口径切换，否则看板只提供支付 ROI 并在数据口径页标注 |
| D-3 | 相似片段扫描算法与阈值 — **2026-12-24 已拍板** | tang-studio 源码包内没有扫描器（只读 `element_index.json` 的 `matches` 展示「每秒 6 帧、约 1.5 秒以上连续相似」）；经确认先用现有镜头关键帧（dHash）+ 口播 / 画面文字（二元组 Jaccard）做近似扫描（阈值可配、结果版本化、先人工复核不直接下结论），后续拿到 tang 扫描器源码再替换 |
| D-4 | 适配器安全边界 | 默认只允许管理员在服务器目录放置；不开放 UI 上传可执行脚本；如要开放需另做沙箱与审批 |
| D-5 | 邀请链接 / 入口范围 | 默认只读、限定页面与数据范围、最长 30 天、可随时撤销，全部记审计；对外分享需确认 |
| D-6 | yyt 素材维度口径 | 按团队 / 小组 / 成员遍历落快照（默认团队 + 可选成员）；若要「全部素材」聚合需推动 yyt 接口或缓存合并 |
| D-7 | 严格样本的「重复」定义 | 同文件 SHA（已有） + 同 `video_id` 多任务 + 相似片段对；默认三者合并去重并在方法论中写明 |

## 9. 维护约定

- 新对话问「混剪 / 拆解待办」：先读 `docs/TODO.md`，再读本方案；本方案管 tang-studio 这一来源，`docs/MIXCUT_TEARDOWN_UNPORTED_2026-12-24.md` 管「拆解与剪辑-源码-1.0」那一来源。
- 决定实施某项时，在 `docs/TODO.md` 转一行（带本文编号与落点 / 验收）；完成后在本方案对应条目标注「已落地（提交号）」。
- 单项拆成 TODO 时请保留 `MB-* / P1-* / P2-* / G-* / H-*` 编号，便于本文与补充的代码与证据保持可追溯。

## 10. 进展记录

### 2026-12-24 · Phase 0 + Phase 1 已落地（本地已提交，未推送）

- **数据模型 / 迁移**：`api/migrations/versions/b7e4c2a9d6f1_teardown_metrics_batches.py`（down_revision `f3a7c2b9e6d1`）新增 `teardown_metric_snapshots`、`teardown_batches`、`teardown_batch_items`、`teardown_batch_events`，并给 `teardown_items` 加 `period / yyt_video_id / match_status`；`api/tests/test_migrations.py` 的 head 断言同步为 `b7e4c2a9d6f1`。
- **后端服务**：`apps/creative/api/src/modules/teardown/metrics.py`（yyt 拉取 / Excel 解析与模板 / 匹配 / 手动关联 / 口径 / 批次查询）；`metrics_router.py` 挂到 teardown 主路由，接口：`GET/POST /teardown/performance/metrics*`（列表、`methodology`、`template.xlsx`、`pull-yyt`、`import-excel`、`match`）、`GET/DELETE /teardown/creative/items/{id}/metrics`、`POST/DELETE /teardown/creative/items/{id}/metric-link`、`GET /teardown/batches`、`GET /teardown/batches/{id}`。
- **依赖**：`api/pyproject.toml` 新增 `openpyxl>=3.1`（Excel 解析与模板生成）。
- **Excel 兜底**：解析规则对齐 tang `batch.parse`（表头别名、正消耗筛选 / 可勾选未投放、视频 ID 与详情链接校验、单站点、12000 行 / 160 列 / 8MiB、zip 体积上限、同视频多行不累加、同内容+同区间幂等）；原始表入对象存储 `teardown/metric-imports/<batch_id>/source.xlsx`；模板 `GET /teardown/performance/metrics/template.xlsx`（表头 + 填写说明，含净成交 ROI 暂缓说明）。
- **匹配**：自动按 `source_meta` 的 videoId / awemeId / materialId 与快照 `video_id` 比对，其次规范化标题唯一命中；其余 `unmatched`；手动 `/metric-link` 记 `manual` 并保留。命中时条目 `period` 取最新快照区间展示文本。
- **净成交 ROI**：本期未做；留痕见 D-2（代码 `DEFERRED_METRICS`、`methodology` 的 `deferred`、模板「填写说明」）；计划 Phase 3 看板接入前评估数据源后启用。
- **测试 / 检查**：`api/tests/test_teardown_metrics.py` 10 条通过；`tests/test_migrations.py` 22 条通过；`test_openapi_contract.py` 21 条通过（契约已重新导出 `api/docs/openapi.json`、`api/docs/API.md`、`studio/src/shared/api/schema.ts`）；ruff（CI 口径）与 mypy（creative src）通过。
- **未做**：前端界面（导入 / 批次列表 / 匹配入口等）留给 Phase 3 看板或 Phase 5 页面；统计区间目前由导入时头字段 / yyt 拉取参数写入，条目 `period` 随匹配带出，暂无手动编辑接口。

### 2026-12-24 · Phase 2 已落地（本地，未提交）

- **规则参数（2.1）**：`TeardownTemplate.spec` 增加 `params`（`scene_threshold / min_seconds / max_seconds / frame_position / frame_positions / anchors / asr / language / questions`，默认值等于改造前行为）；`rules.py` 负责校验 / 规范化、`spec_digest` 规则摘要与就绪检查；`pipeline.py` 的 `detect_boundaries`（scdet 阈值）、`build_shots`（最短/最长镜头 + 锚点强制切点，锚点边界不被合并掉）、`extract_shot_strip`（多帧抽帧，默认三帧）、ASR 跳过 / 语种、`questions` 注入分析指导占位符全部读参数；`recover_interrupted` 启动时校验库内模板参数并记 warning 日志。
- **规则绑定与就绪（2.2）**：新增 `teardown_rule_bindings`（`product_id = ''` 公司默认，其余为商品默认）；`PUT/GET/DELETE /teardown/rule-bindings`；`TemplateOut` 增加 `ready / ready_reason`（视觉/文本模型缺失或 ASR 未配置时给原因，仅提示不阻止创建）；`create_report` 解析顺序 **本次显式 → 商品默认 → 公司默认 → builtin 兜底**（`CreateReportIn.templateId` 省略或空串走解析；显式传值保持不变；旧调用省略模板时仍回落 builtin，兼容现有前后端）；`GET /rule-bindings`、模板列表/详情均返回解析所需数据。
- **批次状态机与重拆（2.3）**：`batches.py` 实现 `start / pause / retry / rerun` 与状态 `pending / running / paused / completed / partial_failed`（兼容 Phase 1 存量 `imported` 状态：迁移把存量改为 `pending`，`start` 也认 `imported` 别名；新导入批次状态为 `pending`）。`rerun` 新建 `source=rerun` 批次并写入 `parent_batch_id`，**引用**原批次统计区间（period）、原表（`raw_key` 不复制）、原片（同一个创意条目）、归类；旧批次 / 旧报告 / 人工修订保留。**同条件复用**：`start` 时同一条目 + 同一规则摘要 + 商品匹配（批次指定 productId 时）命中已完成报告 → 条目 `state=reused` 并指向原报告，不新建报告、不调模型；旧报告 `template_digest` 为空时按 `template_snapshot` 现算摘要再比。
- **领取租约（2.4）**：`POST /batches/{id}/claim`（租约 95 秒）、`POST /batches/{id}/items/{video_id}/fail`（每轮最多 3 次，失败退避 `min(30, 5×attempts)` 秒，用尽判 failed 并触发批次 `partial_failed`）、`POST .../transfer`（转插件中转，延长 600 秒）；租约过期在 claim 与启动恢复时自动回收；所有动作写 `teardown_batch_events`；批次详情的 items 补充 `itemId / reportId`，并返回最近 200 条 events。
- **任务进度（2.5）**：`GET /teardown/jobs`（默认排队 / 拆解中 / 失败 + `counts` + 进度 / 失败原因，支持 `status`、`limit`）与 `GET /teardown/jobs/{report_id}`；启动恢复 `worker.recover_interrupted` 增加回收过期批次租约（attempts≥3 判 failed）与模板参数校验日志。当前 jobs 只覆盖拆解报告任务，批次取址 / 下载校验任务在 Phase 4 接入。
- **前端界面本轮未做（按确认）**：原因——本轮只落规则 / 批次 / 任务底座与接口，先把状态机、租约、复用和测试做扎实，避免界面跟着未稳定接口返工；计划：**Phase 4** 接入扩展「我的批次」页（导入 / 开始暂停重试 / 重拆入口）；**Phase 5** 接入工作台模板参数与默认规则编辑、批次操作与任务进度页面；届时以本阶段接口为准。
- **测试 / 检查**：新增 `api/tests/test_teardown_phase2.py` 11 条；全部 `tests/test_teardown*.py` 140 passed；`tests/test_migrations.py` 22 passed（新 head `c3f8a1d6e2b4`）；`tests/test_openapi_contract.py` 21 passed（契约已重导）；ruff（CI 口径）与 mypy（creative src 71 文件）通过；共享 studio 与 creative studio `tsc -b` 通过。
- **边界说明**：`questions` 目前追加到模板分析指导占位符供模型填字段时参考（输出仍是模板字段；结构化问答留 Phase 6 适配器）；`rerun` 要求原批次至少一条已完成报告且至少一条已关联创意条目；批次界面与模板参数表单见上条计划。

### 2026-12-24 · Phase 3 已落地（表现分析看板）

- **元素抽取（3.1）**：`llm_settings.py` 视觉输出形状与默认提示词增加结构化 `elements`（主体 / 场景 / 动作 / 人物细分，旧提示词没给时自动忽略）；`pipeline._shot_from_parsed` 写入镜头 `elements`（最多 20 字），`ReportShotOut` 同步出参；`performance_math.py` 实现九维元素抽取：结构化值优先（非空但不合格直接「待确认」，不再回落关键词），旧报告回退字段 + 卖点 / 口播关键词；九维默认选项、卖点与口播关键词（含品牌词「雨范」）逐项对齐 tang `performance.py`；画面文字判定与 tang 一样用开头匹配 `re.match`；词表可经 `app_meta teardown.performance.vocab` 覆盖（`GET/PUT /performance/vocab`，`reset` 恢复默认）；镜头元素版本摘要 = 镜头证据 + 词表版本。
- **口径引擎（3.2）**：`performance_math.aggregate` 逐条对齐 tang `metrics.js`（ROI / 达标 / 有效片数 / 单片达标率 / 达标组 ROI / 整组 ROI / 去头部 ROI / 最大单片占比 / 去头部达标消耗 / 中位数 / 点击率 / 净成交流程位）；金额单位元，底线为 ROI 倍数（2.5 = tang 250）；达标判定用 Decimal 避免边界误差；`duplicate` 真实计算（同投放 video_id、同文件对象、相似片段对较晚一方），严格样本剔除重复。
- **数据集接口（3.3）**：`GET /teardown/performance/data` 支持口径 / 时长三档 / 标准·严格样本 / 产品 / 归属 / 竞品品牌 / 首镜·中段·末镜结构条件 / 搜索 / 达标筛选 / 分页，返回按去重任务聚合的 `stats`、排行 `groups`、底线-达标消耗 `curve`（2.00–3.30 步进 0.05）与底线 +0.1 预览 `outlook`（含受影响素材）；`GET /performance/pivot`（13 维交叉、同镜 / 同片、10 个指标、每格样本下限、限定元素、镜头范围、只看已复核）、`GET /performance/pivot/cell`（命中素材与镜头）、`GET /performance/reuse`、`GET /performance/methodology`（各口径说明、公式、暂缓项与免责声明）。
- **元素复核（3.4）**：新增 `teardown_performance_reviews`（按 report_id + shot_index + element_version + rev 唯一）；`POST /performance/review` 校验版本、词表与「未知 / 其他只能单选」，rev 不匹配 409（含 IntegrityError 并发兜底）；`GET /performance/reviews` 查历史；复核不改报告正文，数据集按最新复核值覆盖自动值并保留 `base` 与 `history`。
- **相似片段（3.5）**：新增 `similarity.py` + `teardown_similarity_matches` 表；tang 源码包无扫描器，按确认用镜头关键帧 dHash（纯色帧跳过）+ 口播 / 画面文字二元组 Jaccard 近似扫描，阈值 `VISUAL_MAX_DISTANCE=10`、`TEXT_MIN_SIMILARITY=0.45`、`MIN_MATCH_DURATION=1.5s`，连续相似镜头合并为区间；`POST /performance/similarity/scan` 入队后台任务 `teardown.similarity`（ModuleSpec.jobs 已登记）；结果写 `scanner_version`（阈值摘要）与 `scanned_at`，未扫描 / 版本变化不推断；`/performance/reuse` 供两段原片同步对照。
- **前端（3.6 / 3.7）**：新增 `apps/creative/studio/src/features/teardown/performance/`（`PerformancePage` 四个页签：表现分析 / 元素透视 / 阈值复盘 / 素材明细；总览四卡、底线步进 0.05 与可点曲线、底线上调预览、达标消耗第一框架、排行与两组对比、素材搜索与卡片、原片复盘弹窗；`PivotPanel` 矩阵 / 格子抽屉 / 复核 / 疑似复用与双原片同步播放对照；`ReviewEditorModal`、`VocabModal`、`MethodologyModal`、`MetricsImportModal` 投放数据导入 / 拉取 / 重新匹配）；路由 `/teardown/performance` 菜单「表现分析」，页面码 `page:teardown-performance` 挂在 `teardown:read`（只读角色可看），复核 / 词表保存 / 发起扫描需 `teardown:manage`；契约已重导（openapi.json / API.md / schema.ts / permissions.ts）。
- **测试与验收**：`api/tests/test_teardown_performance.py` 11 条通过（口径对齐、元素抽取含结构化优先级与画面文字开头匹配、词表增删改 / reset、数据筛选与曲线预览、透视与格子详情、复核校验 / 409 / 历史、相似扫描与复用、真实 viewer / editor 账号权限）；`tests/test_teardown.py` + `test_openapi_contract.py` 89 passed；`test_teardown_phase2.py` + `test_teardown_metrics.py` + 本文件 32 passed；`test_migrations.py` 22 passed（新 head `e9b2d4c7a1f3`）；ruff（CI 口径）与 mypy（creative 75 文件）通过；creative studio `tsc -b` 与 eslint（新增文件）通过；共享 studio `registry.test.ts` / `endpoints.test.ts` / `permission-catalog.test.ts` 通过；用临时 SQLite 库 + 5 条样例数据在桌面视口（1280×720）实机检查首屏与四个页签、投放数据弹窗，控制台无报错。
- **边界说明**：相似片段不是 tang 原算法（源码不包含），按确认做关键帧 + 口播近似扫描；净成交 ROI 仍按 D-2 暂缓，看板只展示支付 ROI；投放数据导入 / 拉取界面为简化版（Excel 兜底 + 柚柚兔接口，手动关联条目仍走既有接口）。

### 2026-12-24 · Phase 4 已落地（采集、上传与扩展）

- **上限统一（4.5）**：`api/src/core/config.py` 新增 `TEARDOWN_MAX_UPLOAD_MB=200`、`TEARDOWN_MAX_DURATION_SEC=180`、`TEARDOWN_YOUYOU_MAX_ORIGINAL_MB=200`、`TEARDOWN_YOUYOU_MAX_DURATION_SEC=180`、`TEARDOWN_UPLOAD_PART_MB=8`、`TEARDOWN_UPLOAD_SESSION_TTL_HOURS=24`、`TEARDOWN_YOUYOU_LAN_FETCH=false`、`TEARDOWN_YOUYOU_LAN_CIDRS`；`modules/teardown/limits.py` 统一出参，`GET /teardown/limits` 与 `GET /teardown/capture/options` 返回当前上限；上传（直传 / 中转）、拆解管道时长校验、柚柚兔下载校验、扩展与工作台提示共用。默认 180 秒 / 200MB（按确认从方案原 1GiB·10 分钟调整，仅做成可配置）。
- **柚柚兔单条采集（4.1）**：扩展新增 `detail.js`，在 `*.douyoyo.com/videoDetails?key=<数字>` 详情页解析 15 项广告指标并核对视频编号；`core.js` 识别 `youyou` 平台并限制为同租户媒体域名；`POST /teardown/youyou/items` 校验详情链接与视频编号一致、创建 / 复用 `origin=youyou` 素材并写入页面指标快照与批次条目；`POST /teardown/youyou/links` 建 `source=detail` 单条批次；工作台创意库新增「单条采集」弹窗，扩展采集页支持单条链接直送。
- **原片服务端下载 worker（4.2）**：`youyou_capture.py` 做来源白名单（同租户详情 / 媒体域名、https、禁私网解析、端口与路径穿越校验；LAN 直取默认关闭，可配 `TEARDOWN_YOUYOU_LAN_FETCH` + CIDR）、Range 分段并发下载与重试退避、源站忽略 Range 时回退整段流式、原片失败自动尝试 `_transcode.mp4` 转码版、ffprobe 时长与大小校验、sha256 摘要；来源标识（mediaIdentity）变化时新建条目重下、旧报告保留；内网原片走扩展中转（`POST /teardown/youyou/items/{id}/source` 校验条目 / 详情链接 / 批次条目归属与租约）；`teardown.youyou.download` 注册到 worker，完成后 `intake_success` 自动启动拆解。下载来源按 tang `youyou.py` 白名单思路实现。
- **分块直传（4.3）**：新增 `teardown_upload_sessions`（迁移 `f1c3a7d9e2b5`，down_revision `e9b2d4c7a1f3`）；`infra/storage/s3.py` 增加 multipart 方法；`multipart.py` 实现 `start`（按文件 / 修改时间 / 大小续传）、`part-urls`、relay 分块 PUT、direct 预签名直传、`complete`（大小 + sha256 + 服务端 list parts 校验 ETag / 大小）、`abort`、查询；本地存储走 relay，S3 走直传，直传失败自动回退 relay；既有上传接口支持 `?uploadId=` 消费收件箱对象（`/creative/upload`、`/creative/items/{id}/source`、`/capture/items/{id}/source`）；周期任务 `teardown.upload_cleanup` 清理过期会话与未完成分块。
- **扩展「我的批次」与后台 worker（4.4）**：新增 `batches.html/css/js`（批次列表、开始 / 继续 / 暂停、重试失败项、换规则重拆、导出、单条链接建批、Excel 导入、4 秒轮询与 storage 状态同步）；`background.js` 改为 classic service worker runner（`CREATIVE_BATCH_RUN/STOP`、claim → 打开详情页解析 → 提交 → 需中转时转存原片 → 回报 fail / 完成，alarm 恢复）；`upload.js` 分块上传模块与工作台 `entities/teardown/api/chunkUpload.ts` 同流程（`features/teardown/lib/directUpload.ts` 改为重导出）；`manifest.json` 增加 `alarms` 权限、`https://*.douyoyo.com/*` host 与 detail.js 内容脚本；新增 `/capture/batches*`、`/capture/templates`、`/youyou/*`、`/uploads/*`、`/limits` 可由设备密钥调用（原 `/batches`、`/performance/metrics` 权限边界未放开）。
- **测试与检查**：`tests/test_teardown_phase4.py` 15 + `tests/test_migrations.py` 22 = 37 passed（迁移 head 断言同步为 `f1c3a7d9e2b5`）；`tests/test_openapi_contract.py` 21 passed（契约已重导 `openapi.json` / `API.md` / `schema.ts`）；ruff（CI 口径）与 mypy（creative 82 文件）通过；creative studio `tsc --noEmit`、eslint（改动文件）、`LibraryPage.test.tsx`（含新增单条采集 1 条）与 `registry.test.ts` 14 passed；共享 studio `endpoints.test.ts` 5 passed；扩展 `node --test test/core.test.cjs test/upload.test.cjs` 8 passed，`node build.mjs --api-origin https://8.148.228.101` 已重建 `dist/capture-extension` 与 zip。
- **边界说明**：S3 direct 分块在单测中用假 storage 验证，真实 S3/MinIO multipart 与浏览器 CORS 仍需部署环境验收；未做显式的 CORS 能力探测接口，采用直传失败自动回退 relay；`detail.js` 尚未在真实柚柚兔登录页实机验证。

### 2026-12-24 · Phase 5 已落地（工作台交互与导出）

- **批量归类（5.1）**：迁移 `a5d8c2e4f6b7` 给 `teardown_items` 增加 `revision` 乐观锁列；新增 `PUT /teardown/creative/items/classification/batch`（1–200 条、不允许重复、revision 必填），任一 revision 冲突（409）或素材缺失（400）整批不落库；只改 `product_id / ownership_kind / competitor_id`，不动原片与报告；重拆继承同一素材所以沿用归类。单条归类接口也支持可选 `revision` 并自增。创意库多选工具栏新增「批量归类」弹窗（冲突提示，失败自动刷新列表）。
- **对比面板（5.2）**：`CreativeItemOut` 增加 `openingPattern`（按确认口径 ①：结构段落前两段标签拼接，如「痛点开场 → 产品展示」；缺段落时退回前两镜首个功能标签）；创意库新增可展开「产品与竞品对比」面板，数据来自当前筛选结果，支持按产品 / 归属 / 竞品分组展示视频数、平均时长、常见开场（前两段）及条数，不新增后端聚合接口。
- **搜索 / 筛选 / 排序 / 摘要（5.3）**：`teardown_items` 增加 `search_text`（标题 / 编号（条目 id、柚柚兔视频编号、来源平台视频编号）/ 最新成功报告台词），写入时维护并在迁移里回填；`GET /teardown/creative/items?q=` 统一 ILIKE（转义 `%` / `_`），PostgreSQL 迁移优先 `CREATE EXTENSION pg_trgm` + GIN 索引，无权限时自动降级普通 ILIKE；`CreativeItemOut` 增加 `manualEdited`（存在未恢复的人工修订记录）、`cost / roi`（最新有效投放快照，口径同表现分析）；创意库新增防抖 300ms 搜索框、「已人工修改」筛选、排序（默认 / 消耗 / ROI，无数据排最后）。摘要（字数 / 节奏 / 平均镜头时长）保持后端返回并补测试覆盖。
- **任意范围洞察（5.4）**：`teardown_agent_threads / teardown_agent_insights` 增加 `scope_item_ids`；`POST /teardown/insights/threads` 支持 `itemIds`（1–30，与筛选范围二选一，要求所选素材均已完成拆解）并持久化；`load_agent_scope` 与 worker 按勾选素材构建范围快照，prompt 的 scope_json 带 `itemIds`；创意库多选工具栏新增「交给 AI 洞察」（>30 禁用并提示）跳转 `/teardown/ai-insight?items=...`；InsightPage 新增对话范围条（可逐条移除素材 / 切回筛选范围），点击历史对话与已存洞察恢复当时的筛选或勾选范围。
- **导出（5.5）**：新增 `teardown_exports` 登记表；`GET /teardown/reports/{id}/export.xlsx`、`GET /teardown/batches/{id}/report.xlsx` 输出四张工作表（原表与出处 / 详情与创意指标 / 镜头与口播 / 规则与解读，含归档相对路径、sha256、来源观察、排除行、人工修订标记），`GET /teardown/batches/{id}/export.jsonl` 输出批次台账（状态、尝试次数、来源观察、归档路径、sha256 等）；导出文件写入 `teardown/exports/...` 并在 `teardown_exports` 登记；详情页导出菜单新增「四表 Excel (.xlsx)」，原前端 `.xls` / `.csv` 导出保留。
- **任务进度页（5.6）**：`GET /teardown/jobs` 汇总拆解报告任务（`kind=analyze`）与柚柚兔下载校验任务（`kind=download`，状态由持久化的 `batch_item.info.download`：queued / downloading / failed 派生；worker 开始时标 downloading，成功后移除、失败保留 failed，重试清空）；新增 `/teardown/jobs` 页面（计数卡、状态筛选、进度条、失败原因、3 秒轮询自动刷新），侧栏导航 + 创意库 + 详情页均有入口。
- **测试与检查**：新增 `api/tests/test_teardown_phase5.py` 6 条通过；拆解相关后端测试 135 passed；`tests/test_migrations.py` 22 passed（head `a5d8c2e4f6b7`）；`tests/test_openapi_contract.py` 21 passed（契约已重导）；ruff（CI 口径）与 mypy（creative 84 文件）通过；creative studio `tsc --noEmit`、改动文件 eslint、相关 vitest 59 passed（LibraryPage / InsightPage / ItemDetailPage / JobsPage / selectors / registry）；共享 studio `endpoints.test.ts` 5 passed；`npm run build:creative` 构建通过。
- **边界说明**：pg_trgm 扩展只在 PostgreSQL 迁移里尝试创建，无建扩展权限时自动降级为普通 ILIKE；`openingPattern` 按确认口径取结构段落前两段（缺段落时退回前两镜首个功能标签）；批次 JSONL 的 `archive.exportDir` 是约定路径前缀（批次 xlsx 登记在 `teardown_exports`，通过批次 id 关联）。

### 2026-12-24 · Phase 6 已落地（健壮性、适配器与入口）

- **ASR 健壮性（6.1）**：`infra/asr` 云端供应商遇到限流 / 临时错误 / 超时（`AsrRetryableError`：HTTP 429/5xx、超时、连接错误）按 +5 秒递增退避重试（`ASR_RETRY_ATTEMPTS=3`、`ASR_RETRY_BACKOFF_SEC=5`），仍失败切下一个供应商（本地兜底）；经历失败回退时结果 `degraded=true`；`faster-whisper` 打开 `word_timestamps=True`，`http_provider` 解析段内 `words`（含分块时间偏移）并统一成 `Transcript.words`；`pipeline._assign_transcripts_to_shots` 优先按词中点把台词分到镜头（中文 / 未翻译且 zh 与原文一致时两列按词；外文未翻译只填 `transcript_original`、`transcript_zh` 留空；带译文时中文按段中点）；临时音频本地清理 / 云端上传音频 `finally` 删除并 `record_audio_cleanup` 记账（`audio_cleanup_stats()`）；新增 `core/redact.py` 去掉 URL / Bearer / 密钥片段并截断，ASR 回退记录、转写错误、批次、柚柚兔采集错误统一脱敏。
- **适配器机制（6.2）**：新增 `adapters.py` 注册表（固定目录 `TEARDOWN_ADAPTER_DIR`，默认 `api/var/teardown-adapters`；`<name>/adapter.json` + 入口脚本；启用状态存 `_state.json`）；输出按 kind 校验（`summary / shots / segment / vision / function_tag / selling_point / answers`）；入口脚本 `sha256` 绑定（`run_adapter(expected_digest=...)` 不匹配拒绝；模板引用适配器时 `spec_digest` 计入适配器摘要，脚本变化摘要变化）；子进程超时、输出大小上限、POSIX 内存上限、只读证据目录（`base.json` / `input.json`）；`spec.params.adapter` 参数、`template_ready` 与 `spec_digest` 已接入，pipeline 执行后把结果写入 `result.adapter_outputs`；自带 `structure`（anchors 统计，kind=segment）与 `vision`（6 帧示例，kind=vision）两个示例默认不启用，启动时落到适配器目录；管理接口 `GET /teardown/adapters`、`POST /teardown/adapters/samples`、`PUT /teardown/adapters/{name}/enabled`（管理员权限 `llm_config:write`）、`POST /teardown/adapters/{name}/run`。
- **入口与分享（6.3）**：新增 `teardown_share_links` / `teardown_share_events` / `teardown_entry_tickets`（迁移 `b6e2f4a8c1d3`）；分享 token 只存哈希，创建时一次性返回明文与访问地址（`/api/v1/teardown/shared?token=...`，token 走查询参数不进访问日志）；范围支持「全部已拆解」（仅含已有报告的素材）或指定 1–30 条，只读 / 可写（可写可改范围内归类），有效期到点或撤销立即失效并写审计事件（created / used / write / revoked / rejected）；公开接口 `GET /teardown/shared`、`GET /teardown/shared/items/{id}`、`PUT /teardown/shared/items/{id}/classification`；入口票据 60 秒一次性，`POST /teardown/entry-tickets` 创建、`POST /teardown/entry-tickets/exchange` 兑换（票据放请求体；只能创建账号或其已配对设备兑换，二次使用 409）；工作台创意库新增「分享」弹窗（创建、复制链接、查看使用次数、撤销）。
- **校验横切（6.4）**：新增 `selfcheck.py` 启动校验（模板 params / 模板引用词表 / 词表非空与重名 / 适配器就绪 / yyt-cli），结果写启动日志 + `app_meta`（`teardown.selfcheck`），`ModuleSpec.doctor` 输出 `teardown.selfcheck.*` 条目；启动恢复时顺带安装示例适配器并执行校验；报告 / 批次 / 快照新增 `contract_digest` 列（`contracts.py`，版本 `2026-12-24.1`），成功报告、批次创建、快照创建 / 刷新时写入，旧数据空串可读；出参 `ReportOut` / `TeardownBatchOut` / `TeardownMetricSnapshotOut` 带 `contractDigest`；外调错误脱敏与超时 / 重试沿用现有链路并补齐 ASR / 适配器 / 下载失败口。
- **测试与检查**：新增 `api/tests/test_teardown_phase6.py` 14 条通过；相关后端测试 132 passed；`tests/test_migrations.py` 22 + `test_openapi_contract.py` 21 共 43 passed（head `b6e2f4a8c1d3`）；ruff（CI 口径）与 mypy（creative 92 文件）通过；creative studio `tsc --noEmit`、改动文件 eslint、相关 vitest 58 passed（含 ShareLinksModal）；共享 studio `endpoints.test.ts` 5 passed；`npm run build:creative` 构建通过。
- **边界说明**：适配器内存上限仅在 POSIX 生效（Windows 仅超时与输出上限）；公开分享本期为 API 地址（返回范围内素材 JSON / 可写归类），未做独立匿名前端页面；入口票据本期末做前端 UI（API 可用）；启动校验在 worker 实例的启动恢复里执行，纯只读 API 实例由 `app doctor` 读取最近一次结果。


### 2026-12-24 · Phase 7 已落地（全量验证与交付）

- **后端收尾修复**：
  - 架构守卫：新增只读注入口 `core/ports/yyt_materials.py`（`YytMaterialsSource` / `YytMaterialsPage`，`PORT_CATALOG` 登记 `yyt-materials`，未注册 fail-closed 503），`modules/yyt/__init__.py` import 期注册实现（`get_materials` 出参转 camelCase 纯字典），`teardown/metrics.py` 改为经注入口取数，去掉对 `modules.yyt` 的横向 import；`test_teardown_metrics.py` 打桩点随迁。
  - 写路由限流守卫：补齐 21 条写路由（扩展批次 8、分块上传 6、柚柚兔采集 3、分享撤销/票据兑换 2、适配器 2）。混合鉴权（用户令牌或设备密钥）路由统一用 `rate_limit_by_subject` + `auth.teardown_rate_subject`（设备密钥取 SHA-256 指纹，登录令牌取令牌摘要，不把凭证原文当缓存键；取不到时回落 IP）；公开分享接口 `/teardown/shared*` 由 `rate_limit` 改 `rate_limit_by_ip`，修掉生产匿名访问被 `ActorDep` 拦成 401 的问题；`capture_router` 复用同一主体函数。
  - 指标上限：`api/instrumentation.py` 的 `_HTTP_SERIES_LIMIT` 3000 → 6000（覆盖当前 418 操作 × 8 状态码并留余量）。
  - 配置守卫：`adapters.py` / `infra/asr/__init__.py` 改为直接读 `settings.teardown_adapter_dir`、`settings.asr_retry_attempts`、`settings.asr_retry_backoff_sec`；`api/.env.example` 补齐 11 个键（拆解上传/时长/柚柚兔/分块/内网/适配器目录 + ASR 重试次数与退避基数）。
  - 测试夹具：`api/tests/library_support.py` 的 `_mixcut_test_video` 改为对象已存在时不重写（缺失才写回）；避免 Windows 上重复 `os.replace` 覆盖 `mixcut-tests/sample.mp4` 时因只读句柄占用报 WinError 5（首轮串行全量唯一失败点），被孤儿清理删掉后仍会重新写回，语义不变。
- **后端全量验证**：`pytest -q --cov=src --cov-report=term:skip-covered --cov-fail-under=80`（串行）**4292 passed / 19 skipped / 0 failed**，耗时 23:33，覆盖率 **82.98%**（≥80% 门槛通过）。说明：本机 Windows 上用 `-n 4` 并发时出现过 sqlite `database is locked`、`sample.mp4` 原子替换 `WinError 5` 与事件循环停顿阈值等资源竞争失败（对应用例单独复跑均通过）；其中测试夹具重复覆盖 `sample.mp4` 的问题已改为「对象存在时不重写」（见「后端收尾修复」），并以串行全量 0 failed 验证。
- **静态与契约**：ruff（CI 口径：`src tests migrations ../apps/workbench/api/src ../apps/creative/api/src` + `scripts`）全过；mypy（`src` 285 文件、workbench 81 文件、creative 92 文件）全过；`tests/test_migrations.py` 22 passed（head `b6e2f4a8c1d3`）；重导 OpenAPI 契约（`openapi.json` / `API.md` 更新，`schema.ts` / `permissions.ts` 无变化），`tests/test_openapi_contract.py` 全过；契约变化仅为 3 条公开分享接口去掉 `bearerAuth`（公开访问不再要求登录）。
- **前端验证**：creative studio `tsc --noEmit`、全量 `eslint src --max-warnings 0`、全量 `vitest run`（79 files / 751 tests）通过，`npm run build:creative` 构建通过；共享 studio `vitest run --coverage` 通过（statements ≥75 / branches ≥76 闸门）；`VocabModal.tsx` 去掉品牌字标硬编码（改为「tang-studio 参考实例」）。
- **扩展验证**：`detail.js` 导出 `CreativeDetail`（`METRIC_KEYS / FIELD_NAMES / observations / mediaKind`，无 `chrome.runtime` 时提前返回不改页面行为）；新增 `test/detail.test.cjs`（3 条：15 项指标解析与标题/发布时间、非法值忽略、mediaKind 分类）与 `test/batch.test.cjs`（4 条：vm 模拟 chrome/fetch/tabs/alarms/storage，覆盖 claim→详情解析→提交→清理、needRelay 中转、详情 ID 不一致 fail 回报、onStartup 恢复批次）；`node --test` 四个文件 15 passed；`dist/capture-extension` 与 zip 已重建（公网 origin）；扩展 README 测试命令同步。
- **本地服务抽查**（127.0.0.1:8099，关闭 worker/调度器、强制登录）：`/api/v1/health` 200、`/health/ready` 200；未登录 `GET /teardown/creative/items` 401；公开分享 `GET /teardown/shared?token=bogus` 404（非 401）；admin 登录 200 后 `creative/items`、`adapters`、`jobs`、`share-links`、`performance/vocab`、`limits` 均 200。临时服务已停止、端口释放。
- **文档同步**：README 文档导航加入本方案；TODO 条目更新为「Phase 0–7 已落地（本地提交，未推送；部署待确认）」。
- **边界说明**：已按确认部署到局域网实例（见下方部署记录）；扩展真实页面抽查按确认暂缓；扩展 `dist/` 不入库。

#### 部署记录（2026-12-24 局域网）

- 目标：局域网创意服务 `192.168.77.47:8080`，`/home/yufan_studio/yufan/app`，systemd `yufan-creative.service`（`APP_ENV=prod`，生产库 `192.168.77.64:5432`）。
- 部署前备份：`/home/yufan_studio/yufan/backups/pre-phase7-20261224-102326.tar.gz`（源码 + 旧 dist，17M）、`pre-phase7-db-20261224-102326.dump`（数据库，8.3M）。
- 代码同步：通过 paramiko 上传源代码包（`api/src`、`api/migrations`、`api/pyproject.toml`、`api/docs`、`apps/creative/api/src`、`apps/creative/studio/src`、`studio/src`）与本地构建的 `apps/creative/studio/dist`；旧 dist 保留为 `dist.bak-<时间戳>`。
- 依赖：服务器 venv 安装 `openpyxl 3.1.5`（本次新增的唯一依赖）；`from app import create_app` 导入通过。
- 迁移：`alembic upgrade head` 从 `f3a7c2b9e6d1` 连续推进 6 步到 `b6e2f4a8c1d3 (head)`（`alembic current` 与 `heads` 一致）；`alembic check` 仅剩历史遗留的 remove_table / remove_index 差异，无 add/modify（新表与新列与 ORM 元数据一致）。
- 重启与验证：`systemctl is-active yufan-creative` = active；`/api/v1/health` 200、`/api/v1/health/ready` 200；首页返回 `assets/index-CD-dh3fk.js`（新构建）；未登录 `GET /api/v1/teardown/capture/me` 401、`adapters` 401、`limits` 401；公开分享 `GET /api/v1/teardown/shared?token=bogus` 404（非 401）；启动日志 `拆解启动校验通过（模板 1 个 / 标签 40 个）`，无 Traceback/ERROR；局域网入口 `http://192.168.77.47:8080/` 与 `/api/v1/health` 均 200；前端产物含 `PerformancePage-16rY_dB5.js` / `JobsPage-DMO54thp.js`。

#### 覆盖对账清单（对第 2 节总表逐项核对）

| 编号 | 实现落点 | 验收证据 |
| --- | --- | --- |
| MB-1 | `performance.py` / `performance_math.py` / `performance_router.py` / `similarity.py`；迁移 `e9b2d4c7a1f3`；前端 `pages/teardown/PerformancePage.tsx` + `features/teardown/performance/`（总览、排行、阈值复盘、素材明细、透视、复核抽屉、口径弹层、词表弹窗） | `test_teardown_performance.py` 11 条；creative vitest 全量含 PerformancePage / VocabModal / ReviewEditorModal / PivotPanel 等 |
| MB-2 | `metrics.py` / `metrics_router.py`（yyt 主路经 `yyt-materials` 注入口 + Excel 兜底、快照匹配与手动关联）；迁移 `b7e4c2a9d6f1` | `test_teardown_metrics.py`（模板 / 校验 / 导入 / 分页 upsert-prune / 匹配 / 手动关联）；Phase 7 注入口改造后复跑全过 |
| P1-1 | `rules.py` / `batches.py` / `batch_router.py` / `jobs.py`；模板 `spec.params` 与规则绑定、`reuse_or_analyze`；迁移 `c3f8a1d6e2b4` | `test_teardown_phase2.py` + `test_teardown.py` 相关用例 |
| P1-2 | `service.batch_classify_items`（≤200、乐观锁）；前端 `LibraryComparePanel.tsx` / `BatchClassifyModal.tsx` | `test_teardown_phase5.py`；`LibraryPage.test.tsx` 等 vitest |
| P1-3 | `youyou_capture.py` / `youyou_router.py`；扩展 `detail.js`（15 项广告指标） | `test_teardown_phase4.py`；扩展 `test/detail.test.cjs` |
| P1-4 | `multipart.py` / `upload_router.py` / S3 multipart；扩展 `upload.js`、前端 `directUpload.ts`；迁移 `f1c3a7d9e2b5` | `test_teardown_phase4.py`；真实本地 MinIO + 浏览器直传已人工验证；扩展 `test/upload.test.cjs` |
| P1-5 | `exports.py` + 导出路由（批次 / 报告 / 台账，xlsx 四表 + JSONL）；迁移 `a5d8c2e4f6b7`（`teardown_exports`） | `test_teardown_phase5.py`；前端导出入口与测试 |
| P1-6 | `scope_item_ids` / `load_agent_scope` itemIds（1–30）；`InsightPage` 范围条、创意库「交给 AI 洞察」入口 | `test_teardown_phase5.py`；`InsightPage.test.tsx` / `LibraryPage.test.tsx` |
| P2-1 | `search.py`（`search_text` 维护与回填、ILIKE 转义、pg_trgm 优先无权限降级）；`manualEdited / cost / roi` 出参；前端搜索 / 已人工修改筛选 / 排序 / 摘要 | `test_teardown_phase5.py`；`LibraryPage.test.tsx` 等 |
| P2-2 | `jobs.py` / 路由 `/teardown/jobs`；前端 `JobsPage.tsx` + 导航与入口 | `test_teardown_phase5.py`；`JobsPage.test.tsx` |
| P2-3 | 扩展 `batches.js/html/css`、`background.js` 批次 runner、`upload.js` | 扩展 `test/batch.test.cjs`（4 条）；`node --test` 15 passed |
| P2-4 | ASR 重试 / 降级、词级时间戳、临时音频清理、错误脱敏（`infra/asr/*`、`core/redact.py`、`pipeline.py`） | `test_teardown_phase6.py` 14 条；ASR 相关测试 |
| P2-5 | `adapters.py` / `adapters_router.py` / `adapter_samples/{structure,vision}`；`rules.py` template_ready；pipeline `adapter_outputs` | `test_teardown_phase6.py` |
| P2-6 | `share.py` / `share_router.py` / 迁移 `b6e2f4a8c1d3`；前端 `ShareLinksModal.tsx`；入口票据 API | `test_teardown_phase6.py`；`ShareLinksModal.test.tsx`；本地 401/200 抽查 |
| G-1 | 批次租约 / 重试 / 退避 / 暂停 / 失败 / 事件流水；扩展 claim / fail / transfer（中转可延长 600 秒） | `test_teardown_phase2.py` / `test_teardown_phase4.py` / 扩展 `batch.test.cjs` |
| G-2 | 同条件复用（内容 SHA + 规则摘要 → 原批次 / 原结果）与换规则重拆继承（period、原表、原片硬链接、归类、旧档案保留） | `test_teardown_phase2.py` / `test_teardown_phase4.py` / `test_teardown_phase5.py` |
| G-3 | `similarity.py` 相似片段扫描（写入 `element_index`，供 pivot 对照） | `test_teardown_performance.py`；PerformancePage 透视测试 |
| G-4 | 元素复核独立表（`teardown_performance_reviews`），只覆盖表现分析元素、不改报告正文，复核值保守旧版本与乐观锁 | `test_teardown_performance.py`；ReviewEditorModal 测试 |
| G-5 | 真实重片判定（同文件 SHA / 同 video_id 多任务 / 相似片段对）驱动严格样本 `duplicate` | `test_teardown_performance.py` |
| G-6 | 阈值复盘 + 「底线 +0.1」预览（达标消耗减少 / n 条掉线） | `test_teardown_performance.py`；PerformancePage 测试 |
| G-7 | 错误脱敏（`core/redact.py`）、启动校验 `selfcheck.py`、规则就绪 `template_ready` | `test_teardown_phase6.py`；启动日志 + `app_meta teardown.selfcheck` |
| G-8 | 九维元素结构化抽取 + 可配词表（`app_meta teardown.performance.vocab`，`GET/PUT /performance/vocab`，reset 恢复默认）；前端 `VocabModal` | `test_teardown_performance.py`；`VocabModal` 相关 vitest |
| G-9 | yyt 维度分页（`author_type 1–3` + 日期区间）；净成交 ROI 留痕暂缓（`DEFERRED_METRICS` + methodology 说明） | `test_teardown_metrics.py`；Phase 7 经注入口分页拉取复测通过 |
| G-10 | 视频编号匹配 + 手动关联 / 取消关联（matched / manual / unmatched） | `test_teardown_metrics.py` |
| G-11 | 上传 / 时长 / 柚柚兔原片 / 分块 / 适配器目录统一配置（`core/config.py` + `GET /teardown/limits` + `.env.example`） | `test_teardown_phase4.py`；配置守卫测试通过 |
| H-1 | 外部调用护栏：超时 / 退避重试 / 错误脱敏截断 / 下载大小与时长校验 / 来源白名单；规则与词表启动校验、规则就绪 | `test_teardown_phase6.py`、`selfcheck.py`、`test_config_guard.py` |
| H-2 | 数据契约版本化：`contracts.py`（`2026-12-24.1`），报告 / 批次 / 快照 `contract_digest`；档案-报告-素材 sha 绑定；复核 / 归类乐观锁 | `test_teardown_phase6.py`、`test_teardown_performance.py` |
| H-3 | Alembic 单 head 迁移与 `test_migrations.py` 守卫；接口变更后重导 OpenAPI 契约；新页面在 `modules/teardown/__init__.py` 注册权限并在 creative studio 注册导航 | `test_migrations.py` 22 passed（head `b6e2f4a8c1d3`）；`test_openapi_contract.py` 全过；本地抽查 200/401 |

---

## 11. 深度调研补充：tang 前端功能对照（拆解板块，尤其报告页 · 2026-12-24 晚）

> **起因**：Phase 0–7 落地后，用户要求「别光看后端，看看前端更能看到 tang 有哪些功能，再结合后端验证，特别是拆解报告页面」。上一轮证据主要取自 tang 后端职责；本轮改为「先读 tang 前端页面骨架与渲染逻辑 → 列出用户看得到的每个入口 → 到当前 React 前端与 FastAPI 后端逐项实证」。
> **对象**：从 `192.168.77.47:/home/tang-studio/app` 重新拉取的 tang-studio 同版（2026-12-24，65 个文件，解包到本地 `.scratch/tang-src` 核对，不入库；行号与上文 `unzipped/tang-studio/` 一致）。
> **当前基线**：本地 `main`（`c46ce067` → 工作区含 `d45ffc06`，2026-12-24 晚）。
> **范围**：只调研、只补文档，不改代码。编号 `TFR-*` = 拆解报告页；`TFP-*` = 拆解板块其他页面/流程。

### 11.1 结论速览

- 本轮共核实 **13 项**（报告页 9 项 `TFR-1…9`、其他拆解页面 4 项 `TFP-1…4`）：其中 **10 项真实缺口**（此前 §2–§10 未列，或只记了后端、没发现前端未露出）、2 项体验增强（TFR-7/8）、1 项入口/说明类小缺口（TFR-9）；另在 11.4 列出「已有等价/更优」不重复搬。
- **影响正确性/口径的两项（优先）**：
  1. **TFR-1 段落归属不能按镜头改**：tang 逐镜头表可直接把某个镜头改到另一个段落并重算结构公式；当前只能改段落名/阶段和镜头功能标签，前后端都没有「镜头改归段落」的接口。
  2. **TFP-2 按商品默认规则前端未接**：后端 `rules_router.py` 的 `/rule-bindings` 已存在，但全前端没有任何调用；拆解 / 批量拆解弹窗都把模板硬默认成 `builtin` 并显式提交，绕过了后端「本次显式 → 商品默认 → 公司默认」的解析。
- **报告页最值得先补的三项**：TFR-1（段落归属，前后端）、TFR-2（「画面上的字」展示，纯前端）、TFR-4（投放指标 / 统计区间进报告页，后端接口已就绪、纯前端接入）。

### 11.2 拆解报告页缺口（TFR）

| 编号 | tang 有什么（前端入口 / 交互） | tang 证据 | 当前核实（前端 + 后端） | 性质 / 建议 |
| --- | --- | --- | --- | --- |
| TFR-1 | 逐镜头表「段落」「功能标签」两列都是下拉框，改完即保存，结构积木 / 公式 / 汇总随之重算 | `index.html:220`；`studio.js:950-966`（selectCell）、`1026-1047`（changeShot → `POST /studio/item/<id>/shot`）；`library.py:237`（save_shot） | 报告页段落列是只读 chip（`ItemDetailPage.tsx:1421-1425`），仅功能标签有行内铅笔编辑（`1426-1497`）；修订入参 `TeardownReportRevisionShotIn`（`schema.py:1138-1147`）无 segment 字段；`PUT /reports/{id}/tags` 的 `segment_tags` 只改已有段落的 tag（`service.py:3357-3404`）；`TagEditModal.tsx:392` 只改段名/阶段 | **前后端都缺**；P1。需新接口（改 `shot.segment_index` 并按新段重算 `structure_segments` / 结构公式 / 汇总）+ 行内下拉 |
| TFR-2 | 逐镜头独立列「画面上的字」（OCR 字幕） | `index.html:220`；`studio.js:984` 取 `s.picture['画面上的字']` | 后端有 `ReportShotOut.on_screen_text`（`schema.py:123`），可修订（`schema.py:1142`；`ReportReviseModal.tsx:324-345` 可编辑 + 恢复原值）；但 `ItemDetailPage.tsx` 全文 0 处引用 `onScreenText`，页面任何位置都不展示；测试还断言「画面上的字也不再单独成列」（`ItemDetailPage.test.tsx:209-211`） | **纯前端展示缺口**；P1/P2。数据已在库，目前「只能改不能看」；若属刻意去掉需产品确认，否则恢复列或并入台词列 |
| TFR-3 | 折叠区「原始档案（来源快照、原表记录、本次拆片规则）」，懒加载完整 JSON | `index.html:228-231`；`studio.js:1060-1068`（loadRaw → `GET /studio/item/<id>/raw`）；`studio.py:579-580`、`321-326`（返回 evidence / observations / capture） | 后端路由清单无 raw 等价接口；前端无原始档案区；仅四表 xlsx 含「原表与出处 / 规则与解读」（Phase 5.5） | **前后端都缺**；P2（排障 / 追溯）。可新增只读 `GET /reports/{id}/raw` 或复用批次 JSONL |
| TFR-4 | 标题下方的「来源 / 数据」区：来源 + 批次名、作者/类目、采集时间；主指标（整体消耗、整体支付ROI、整体点击率、净成交ROI，缺省 `pickMetrics` 4 项）+「全部指标 · N 项」折叠 + 统计区间 + 指标来源 + 无数据提示 | `studio.js:652-690`（drawSource）、`313-317`（pickMetrics）；`studio.py:224-251`（metric_list / period / metric_source） | 后端已有素材级接口 `GET /teardown/creative/items/{item_id}/metrics`（`metrics_router.py:158-165`）与手动关联 `POST/DELETE .../metric-link`（`167-185`）；`CreativeItemOut` 也带 `period / yytVideoId / matchStatus / cost / roi`（`schema.py:384-398`）。但前端 `teardown.paths.ts` 只有 `performance/metrics/*` 批量接口（`119-123`），无单条指标路径；`ItemDetailPage.tsx` 检索 `metrics / 投放 / 消耗 / ROI / period` 零命中 | **后端已就绪、报告页未接**；P1。报告页加投放数据区 + 匹配状态/手动关联入口 |
| TFR-5 | 详情页基本信息：归属、对应产品、竞品（品牌/款式）、原始商品、账号（author）、采集时间、时长、镜头、字数、节奏；来源区还有 profile 等 | `studio.js:652-717`（drawSource / drawFacts）；`studio.py:206-251` | 当前页头（`ItemDetailPage.tsx:789-848`）只展示 sourceLabel、导入时间（createdAt）、来源链接、产品、归属（competitorName）、归属用户、时长、镜头、字数、节奏、用量。后端 `CreativeItemOut` 已有 `authorName / platform / keyword / sourceMeta`（含 metrics / ranking / capturedAt，`schema.py:353-354` 与 `types.ts:386-395`），页面未使用 | **纯前端信息展示缺口**；P2。补齐作者、平台/关键词、来源榜单数据、采集时间等 |
| TFR-6 | 折叠「全片卖点 · N 条（AI）」：把所有镜头 `selling_point` 去重（含旧档案 summary 汇总），每条附可点击时间点跳播放 | `studio.js:853-881`（drawPoints） | 当前只有逐镜头「证明的卖点」列（`ItemDetailPage.tsx:1501-1520`），无全片汇总 / 按点跳转；模板里的「中部卖点」是模型单独输出（`builtin.py:206-212`），不是逐镜头卖点汇总 | **纯前端缺口**；P2（数据已有 `provenSellingPoints`） |
| TFR-7 | 播放到某镜头时，结构积木底部「证据」面板实时显示该镜头关键帧 + 镜头号/功能标签 + 卖点/口播/画面 +「从此镜播放」 | `studio.js:812-851`（followEvidence） | 当前有播放同步高亮（口播行、逐镜头行、色带块 ring），但没有跟随证据面板 | **前端体验增强**；P3 |
| TFR-8 | 逐镜头表按段落插组头（段落名 · 时间范围 · N 个镜头）；结构积木按「段落 + 功能标签」合并成编号块（带人工改过 sup 标记、宽度按时长） | `studio.js:992-1015`（drawShots）、`739-810`（structureOf / drawBlocks） | 当前表逐行重复段落 chip（`ItemDetailPage.tsx:1329、1421-1425`）；「整条怎么搭的」按段落分组色带 + 每镜头小块、可点跳、有图例（`1107-1180`），但无功能合块 / 编号 / 改过标记 | 部分等价；P3 排版增强（组头 + 合块） |
| TFR-9 | 无画面解读时说明原因（人工标 / 位置暂记）；页脚说明模型、按位置补段落数、重拆保留；详情页「复制链接」「交给 AI 洞察」；镜头级深链 `#/a/<id>/s/<shot>` 直达并定位高亮 | `studio.js:883-890`（dNoModel）、`1049-1058`（drawFoot）、`1828-1835`（copyLink）、`154-166`（route）；`index.html:168-169` | 当前只有 warnings + ASR 状态（`ItemDetailPage.tsx:933-942、1222-1226`），无上述说明；详情页头无「复制链接」「交给 AI 洞察」（分享弹窗在创意库 `ShareLinksModal`，AI 洞察已支持 items 范围）；深链只支持 `?t=秒`（`302`），不支持 `?shot=` | 小缺口；P3（能力已有，缺入口 / 深链 / 文案） |

### 11.3 拆解板块其他页面 / 流程缺口（TFP）

| 编号 | tang 有什么 | tang 证据 | 当前核实（前端 + 后端） | 性质 / 建议 |
| --- | --- | --- | --- | --- |
| TFP-1 | 拆解任务页是**批次视角**：左侧「全部批次」（可搜批次名/编号）；右侧批次概要（商品 / 统计区间 / 规则 / 创建与最近进度、完成率、7 态计数：待解析、解析中、服务器排队、下载校验、拆片中、已完成、失败、异常提示与插件指引）+ 逐条进度（表行 / 视频 / 当前状态 / 进度与原因，可按状态筛选、搜索）；每 5 秒刷新；创意库顶部还有任务横幅 | `index.html:128-155`；`studio.js:2008-2220`、`2179-2185`（jobBanner） | `JobsPage.tsx:65-198` 是拆解报告与下载校验的平铺列表 + 4 个计数 + 状态筛选；`jobs.py:1-120` 只聚合 `TeardownReport` 与 batch 下载状态。用户端没有批次列表/汇总/逐条进度接口（`batch_router.py` 只有 POST 操作 + `GET /jobs/{report_id}`；`GET /batches` 在 `capture_batch_router.py`，是设备密钥给扩展用的）；扩展侧已有「我的批次」页（Phase 4） | **Web 端前后端都缺批次视角**；P2（扩展页有部分兜底） |
| TFP-2 | 「新建拆解」弹窗一次填：商品（匹配产品自动用其规则）、统计区间、拆片规则（仅 ready 的规则）、本地多文件（可改每个文件标题、逐文件上传进度），开始后进拆片队列 | `index.html:338-380`；`studio.js:1593-1723`（addFiles / paintFiles / startNew）、`293-297`（usable 规则） | `NewBreakdownModal.tsx` 有有米云搜索/导入、链接登记、本地多文件上传（仅总进度 + 汇总，`471-519`），无商品 / 统计区间 / 规则字段，无逐文件标题编辑；`POST /creative/upload` 只收 `title`（`router.py:161-182`）。后端 `rules_router.py:27-52` 的 `GET/PUT/DELETE /rule-bindings` 全前端零调用；拆解模板弹窗默认 `'builtin'` 且显式提交（`ItemDetailPage.tsx:1757-1767`；`BatchAnalyzeModal.tsx:23、44`），绕开后端默认规则解析 | **真实缺口**；P1。前端补 rule-bindings hook + 弹窗「默认（按商品/公司）」选项；新建拆解补统计区间 / 规则 / 商品与逐文件标题 |
| TFP-3 | 创意库内嵌「进行中队列」折叠块 + 顶部任务横幅；分页（上一页 / 页码 / 下一页）；标签栏内搜索；行内展示 `metric_list` 选出的 4 项指标 + 指标来源；状态列标「人工改过 / 没做画面解读 / 存云端中」；行内分类标签可点改、行内「重拆」 | `index.html:72-116`；`studio.js:510-550`（renderQueue）、`576-599`（tick）、`313-403`（pickMetrics / libraryRow）、`278-312`（标签内查找） | `LibraryPage.tsx` 已有搜索、已人工修改、排序、来源 / 归属 / 手法 / 创意形式 / 自定义筛选、产品与竞品对比、批量归类 / 拆解 / 交给 AI 洞察、分享、单条采集、采集设备（`369-524`）；但无库内队列 / 顶部横幅（要去 JobsPage）、无分页（一次前端筛选全量）、无标签内查找；有「消耗 / ROI」排序（`55-59`）但表格不展示消耗 / ROI 数值（列见 `568-576`、来源列 `640-650`）；行内缺「没做画面解读」标记与「重拆」 | 小缺口；P2/P3。优先补消耗/ROI 列与状态标记，再评估队列 / 分页 |
| TFP-4 | AI 洞察右侧「找到的创意」卡片夹（可收起 / 展开，tab「这次对话 / 全部拆解」），卡片可定位回原拆解镜头；等待回答时可点「停」；可删除一个对话 | `index.html:281-295`；`studio.js:1340-1440`（cards / cardNode / locate）、`1195、1496-1529、1930`（aiStop）、`1817-1826`（deleteThread） | `InsightPage.tsx` 有筛选 / 范围条（`730-755`，含「改用筛选范围」）、历史对话 / 已存洞察（`760-817`）、Agent 问答与引用卡片（`819-876`），但没有右侧找到的创意卡片夹、停止等待、删除对话；后端路由清单也没有 `DELETE /insights/threads/{id}`（只有 GET/POST threads、GET thread、POST messages、GET saved） | 真实缺口；P2（删除需前后端；卡片夹 / 停止可纯前端） |

### 11.4 已有等价 / 更优（不用搬，本轮复核）

| tang 能力 | 当前等价实现（证据） | 结论 |
| --- | --- | --- |
| 逐镜头改功能标签 / 改整条标签 / 段落名与阶段 | `ItemDetailPage.tsx:1426-1497`（行内改功能标签）、`TagEditModal.tsx`（改标签 + 结构段落名与阶段 `392`）；后端 `PUT /reports/{id}/tags`（`router.py:488-499`） | 已覆盖；且当前多一层 AI 原值 + 恢复（`TagEditModal.tsx:363-376`） |
| 结构段落色带 / 结构公式 / 点积木回看原片 | `ItemDetailPage.tsx:1107-1180`（段落链 + 色带 + 时间轴 + 色带图例 + 点跳） | 等价（块内按镜头而非按功能合块，见 TFR-8） |
| 口播原文逐句点击跳转 | `ItemDetailPage.tsx:946-990`（口播原文 / 中文对照、按句跳转、当前句高亮） | 当前更全（多译文对照） |
| 整条字段（前5秒 / 末镜 / 价格机制 / 人群 / 爆点） | 模板 `video_fields`（`builtin.py:196-245`：5秒钩子、中部卖点、尾部引导、价格机制、视频人群、爆点归因）+ `ItemDetailPage.tsx:1182-1221` | 等价（字段可配；无「末镜内容 / 平均镜长」独立行） |
| 导出表格 | 四表 xlsx + xls + csv（`ItemDetailPage.tsx:668-729`），Phase 5.5 后端导出 | 当前更全 |
| 改标签后 AI 原标签、原值恢复 | 后端 originals / restore（`schema.py:1167-1191`）；`TagEditModal.tsx:363-376` 按组显示 AI 原值 + 恢复 | 已覆盖（详情页不内联，入口在弹窗） |
| 批量归类（保留归属/产品、乐观锁）、对比面板、已人工修改筛选、任意范围 AI 洞察、模板/词表、表现分析、投放数据底座、任务/进度（报告级） | 见 §10 覆盖对账清单与 Phase 0–7 记录 | 已覆盖（批次级任务页见 TFP-1） |

### 11.5 建议处理顺序（如后续要补）

1. **TFR-1**（段落归属行内编辑：后端补「改镜头段落 + 重算」接口与修订字段，前端段落列改下拉）——唯一影响结构数据正确性的缺口。
2. **TFP-2**（前端接 `/rule-bindings`、拆解弹窗加「默认规则」、新建拆解补商品 / 统计区间 / 规则 / 逐文件标题）——让「按商品默认规则」真正生效。
3. **TFR-2 + TFR-4 + TFR-5**（报告页「画面上的字」、投放指标 / 统计区间 / 匹配状态、作者 / 平台 / 来源数据等基本信息）——后端数据基本都已就绪，以纯前端接入为主。
4. **TFP-1**（Web 端批次任务页：批次列表 / 汇总 / 逐条进度 / 筛选）与 **TFR-3**（原始档案只读接口 + 折叠查看）。
5. **TFR-6 / TFP-4**（全片卖点汇总；AI 洞察找到的创意卡片夹、停止、删除对话），其余 P3 排版与入口按需。

### 11.6 复核方法说明

- tang 侧：`workbench/index.html` 全部页面骨架逐块核对；`workbench/studio.js` 按函数清单核对（详情页 `drawDetail / drawSource / drawFacts / drawTranscript / drawStructure / drawBlocks / followEvidence / drawPoints / drawTags / drawShots / changeShot / loadRaw` 等）；`studio.py` 的 `detail()`、`info()`、`item/<id>/raw`、`item/<id>/shot`；`library.py` 的 `build / summarize / save_shot / save_tags`。
- 当前侧：先看 React 前端（`ItemDetailPage.tsx`、`LibraryPage.tsx`、`NewBreakdownModal.tsx`、`JobsPage.tsx`、`InsightPage.tsx`、`ReportReviseModal.tsx`、`TagEditModal.tsx`、`teardown.paths.ts`），再用后端 schema / service / 路由逐项确认（`schema.py`、`service.py`、`router.py`、`metrics_router.py`、`rules_router.py`、`jobs.py`、`batch_router.py`）。
- 局限：本轮为静态代码与路由核实，未在浏览器逐项点测；`unzipped/` 已空，tang 源码系从 `192.168.77.47:/home/tang-studio/app` 重新拉取（65 个文件，2026-12-24 同版）核对后解在 `.scratch/tang-src`（不入库）。

---

## 12. 补充缺口的分阶段实施计划（Phase 8–12 · 2026-12-24 晚）

> 依据：§11 深度调研（报告页 `TFR-1…9`、其他拆解页面 `TFP-1…4`）。沿用 §1 / §7 的合并原则：只把能力搬进当前体系（FastAPI + PG + 队列 + 对象存储 + 账号权限 + React studio），不引入 tang 运行架构；每个 Phase 独立可交付、可验证、可单独上线。
> 规模口径同 §7：S ≈ 1 人日内 / M ≈ 1–3 人日 / L ≈ 3 人日以上（粗估，仅供排期）。
> **通用收尾（每个 Phase）**：接口变更重导 OpenAPI（`api/docs/openapi.json`、`API.md`、`studio/src/shared/api/schema.ts`）；新增/变更端点跑 `npm run gen:routes`、`gen:mock-coverage`；新增迁移同步 `api/tests/test_migrations.py` 的 head 断言；按 `api/scripts/select_tests.py` 选范围测试 + ruff/mypy + creative tsc/eslint/相关 vitest/build；本地提交不自动 push；部署前确认。

### 12.1 阶段总览

| Phase | 主题 | 覆盖项 | 端 | 规模 | 前置决策 |
| --- | --- | --- | --- | --- | --- |
| Phase 8 | 报告页数据正确性：段落归属 + 画面上的字 | TFR-1、TFR-2 | 后端 + 前端 | M | D-A1 |
| Phase 9 | 默认规则与新建拆解闭环 | TFP-2 | 前端为主 + 后端小改 | M | D-A2 |
| Phase 10 | 报告页信息补齐 | TFR-4、TFR-5、TFR-6 | 前端为主（视返回结构补 1 个字段） | S–M | — |
| Phase 11 | 追溯与批次任务闭环 | TFR-3、TFP-1 | 后端 + 前端 | L | D-A3 |
| Phase 12 | 体验与入口收尾（含按需项） | TFP-4、TFR-7、TFR-8、TFR-9、TFP-3 | 前端为主；删除对话需后端 | M | D-A4、D-A5 |

建议节奏：**8 → 9 → 10（可与 9 并行）→ 11 → 12**。若只做一轮，先做 8 + 9（正确性与口径），再做 10（报告页信息），剩余按需。

### 12.2 Phase 8 · 报告页数据正确性（TFR-1 段落归属 + TFR-2 画面上的字）— M

**目标**：段落拆错时能把单个镜头改归另一段并立即重算；后端已有的「画面上的字」在报告页可见可改。

1. **后端（TFR-1）**
   - 在 `PUT /teardown/reports/{report_id}/revision` 的 `TeardownReportRevisionShotIn` 增加可选 `segment_index`（默认扩展现有接口，复用同一把报告行锁、原值记录与恢复链路；不建议另起单字段接口）；只允许当前报告已有的目标段落，且与原值不同。
   - 更新 `shot.segment_index` 后重算：`structure_segments` 起止时间（成员镜头最小 `start_sec` / 最大 `end_sec`）；派生 `structure_formula` / `opening_pattern` / `search_text`（若落库则同步）；`manual_edits` 标记；AI 原值表记录镜头原 `segment_index`（扩展 `TeardownOriginalShotOut` 或新增原值 kind），`POST /reports/{id}/restore` 支持恢复。
   - 测试（`tests/test_teardown.py` 增用例）：合法改段后段落时间/公式更新；目标段落不存在 400；无变化/重复；恢复原值后结构还原；`manual_edits` 与 `originals` 正确。
2. **前端（TFR-1 + TFR-2）**
   - 逐镜头表「段落」列（桌面表格；窄屏卡片同步）改为下拉选择当前报告段落，保存调 `useReviseReport`，成功后刷新 report + originals，toast「段落已更新」；非管理权限保持只读 chip；已改动镜头标「人工改过」，并复用「恢复 AI 原值」。
   - 「画面上的字」：桌面表在「台词·原文/中文」旁恢复独立列（`shot.onScreenText` 多行展示），窄屏卡片在台词下加「画面文字」行；`ReportReviseModal` 编辑与 AI 原值恢复保留；更新 `ItemDetailPage.test.tsx`（删除「画面上的字不再单独成列」断言，改为断言列存在）。
3. **验收**：改段落 → 结构色带 / 段落链 / 公式 / 人工修订标记即时更新；恢复原值生效；画面上的字在报告页可见可改；OpenAPI 重导；相关 pytest + creative tsc/eslint/ItemDetailPage vitest/build 通过。
4. **决策 D-A1（默认方案）**：只支持在现有段落之间改归；段边界按成员镜头重算；空段保留（显示 0 镜）不删原值。若需「新建段落 / 合并段落」另立小项。
5. **进展（2026-12-24 晚）**：用户决定「画面上的字不需要」，**TFR-2 不做**；**TFR-1 已落地**（报告页段落列改下拉行内改归、人工改过 + AI 原值恢复、段起止重算，前后端与测试已完成，本地提交）。

### 12.3 Phase 9 · 默认规则与新建拆解闭环（TFP-2）— M

**目标**：让后端已有的「本次显式 → 商品默认 → 公司默认」真正被前端使用；新建拆解可填商品 / 统计区间 / 规则并逐文件命名。

1. **前端**
   - 新增 rule-bindings API paths/hooks（`GET/PUT/DELETE /teardown/rule-bindings`，schema `TeardownRuleBindingsOut / TeardownRuleBindingIn` 已有），在模板页（或独立「规则绑定」区）配置公司默认 + 按产品默认，展示产品名 / 模板名 / 更新人时间。
   - `ItemDetailPage` 拆解模板弹窗与 `BatchAnalyzeModal`：模板下拉加「按商品/公司默认」选项并默认选中（提交 `templateId` 缺省/null）；条目已绑产品时提示将使用的规则；手动选具体模板仍可覆盖。
   - `NewBreakdownModal`：新增「商品」（现有产品 datalist，未知名称走新建/留空）、「统计区间」、「拆片规则」三项；本地上传文件列表每行可编辑标题、显示逐文件进度；保持现有「上传 → 待拆解」提示（D-A2 默认）。
2. **后端**
   - `POST /teardown/creative/upload` 扩展可选入参：`period`（写入 `teardown_items.period`）、`productId`（写入归类）及可选默认 `templateId`（或让条目按商品默认规则在发起拆解时解析）；`register_upload` / `TeardownItem` 已有 `period`、产品字段，无需迁移（核对后确认）。
   - 若选 D-A2 备选「上传即开拆」：入队并返回 report id；默认不做，保持权限与待拆解流程不变。
   - 测试：upload 带 period/product 的校验与落库；rule-bindings 后端用例已有则补齐契约；OpenAPI 重导。
3. **验收**：设置公司/商品默认后，详情/批量拆解弹窗默认提交实际使用该模板；带商品名的新建拆解自动套用商品规则；统计区间落库并在 Phase 10 的投放区显示；多文件可逐文件改名；相关 vitest（NewBreakdownModal / BatchAnalyzeModal / TemplatesPage）+ 后端测试通过。
4. **决策 D-A2（默认）**：保持「上传 → 待拆解 → 手动开始拆解」两步，不自动开拆；如需一键开拆另评估。
5. **进展（2026-12-24 晚）**：用户选方案 A（新建拆解只补商品、统计区间，不加规则选择；不改变「上传 → 待拆解 → 手动开始」）；**TFP-2 已落地**——模板页新增「规则绑定」面板（公司默认 + 按商品默认）、详情/批量拆解弹窗默认「按商品/公司默认」并显示将使用的模板、本地上传逐文件可改标题并显示各自状态且可带商品/统计区间落库；批量拆解空模板逐条按条目解析默认规则；OpenAPI 契约重导，后端/前端相关测试与构建通过，本地提交。

### 12.4 Phase 10 · 报告页信息补齐（TFR-4、TFR-5、TFR-6）— S–M

**目标**：报告页顶部补齐来源与投放数据、基本信息完整、结构区有全片卖点汇总；后端基本已就绪，以纯前端为主。

1. **TFR-4 投放数据区**
   - 前端补单条指标 path/hook：`GET /teardown/creative/items/{item_id}/metrics`（`TeardownItemMetricOut`：matchStatus / yytVideoId / period / snapshots），及 `POST/DELETE .../metric-link`；`ItemDetailPage` 新增「来源 / 投放数据」区：主指标按快照 metrics 取整体消耗 / 整体支付ROI / 整体点击率 / 净成交ROI（缺省按消耗 / ROI / 点击 / 播放取前 4）+「全部指标 · N 项」折叠 + 统计区间 + 指标来源（snapshot.source / fetchedAt，必要时后端在 `TeardownItemMetricOut` 补 `metric_source` 字符串）+ 匹配状态（已匹配 / 手动关联 / 未匹配）+ 无数据提示「这条没有带平台数据」；有管理权限时可手动关联 / 取消或给入口。
2. **TFR-5 基本信息**
   - 页头补：作者/账号（`authorName`）、平台 / 关键词（`platform` / `keyword`）、来源榜单数据（`sourceMeta.metrics` / `ranking`）、采集时间（`sourceMeta.capturedAt`）；区分「采集时间」与「导入时间」。竞品款式 / 原始商品模型无字段，列暂缓（12.8）。
3. **TFR-6 全片卖点**
   - 结构区加折叠「全片卖点 · N 条」：对 `shot.provenSellingPoints` 去重并保留关联镜头时间，点时间跳 `seek`；无卖点时不显示。
4. **验收/测试**：`ItemDetailPage.test.tsx` 补三组（指标区主指标/全部指标折叠/无数据；作者/平台/来源信息；全片卖点去重与跳转）；若后端补字段跑 `test_teardown_metrics.py` 与契约重导；creative tsc/eslint/vitest/build。
5. **风险**：未匹配 / 无快照时避免空面板（显示提示 + 手动关联入口）；指标口径说明沿用现有 methodology，不在报告页重复复杂说明。
6. **进展（2026-12-24 晚）**：用户选方案 B（报告页含管理员手动关联 / 取消关联弹窗）；**TFR-4 / TFR-5 / TFR-6 已落地**——报告页新增「投放数据」面板（匹配状态、统计区间、主指标 4 项、全部指标折叠、来源与更新时间、无数据提示、管理员手动关联/取消关联）、页头补齐作者/平台/关键词/来源数据与采集时间（区分导入时间）、结构区新增可折叠「全片卖点」去重汇总并可点击时间跳镜头；纯前端 + mock，后端接口与契约未改，相关测试与构建通过，本地提交。

### 12.5 Phase 11 · 追溯与批次任务闭环（TFR-3、TFP-1）— L

**目标**：报告页可查看原始档案；Web 端任务进度有批次视角（批次列表 + 概要 + 逐条进度 + 筛选/搜索）。

1. **TFR-3 原始档案**
   - 后端新增只读接口 `GET /teardown/reports/{report_id}/raw`（`teardown:read`）：返回结构化 JSON —— 报告基础与 `template_snapshot`（规则/参数）、当前结果与 AI 原值 `originals`、所属批次条目 / 原表行 / 批次 plan（能定位时）、来源与 `source_meta`、`usage_detail` / `contract_digest`；统一脱敏（复用 `core/redact`，不返回签名 URL / 凭据），并做体积上限或截断提示；无报告 404。
   - 前端右栏底部 `<details>`「原始档案（来源快照、原表记录、本次拆片规则）」，首次展开懒加载，`pre` 展示 + 复制按钮。
   - 测试：raw 结构、权限 401 / 404、脱敏断言；前端懒加载测试；契约重导。
2. **TFP-1 Web 批次任务页**
   - 后端（用户态，`teardown:read`）：`GET /teardown/batches`（列表，`q` 搜名称/编号；返回批次基础 + 进度汇总 total/done/failed/queued/running/downloading/pending + updated_at）与 `GET /teardown/batches/{batch_id}`（概要 + 逐条条目：表行 / video_id / 标题 / 状态 / 错误 / report_id / 下载状态，支持状态筛选与搜索）。复用 `TeardownMetricsService.list_batches / get_batch` 与 `TeardownJobsService` 的统计口径，在 teardown 内部实现；扩展用 `/capture/batches` 保持不动；现有 `GET /teardown/jobs` 报告级列表保留。
   - 前端 `JobsPage` 改两 tab：「拆解批次」（默认）左侧批次列表 + 搜索，右侧批次概要（商品 / 统计区间 / 规则 / 创建与最近进度 / 完成率 / 分态计数 / 异常提示）与逐条进度表（表行、视频/编号、状态、进度与原因、打开报告），状态筛选（全部 / 正在处理 / 异常与重试 / 等待插件 / 服务器排队 / 已完成）+ 关键字搜索，进行中 5 秒轮询；「报告任务」保留现有列表与计数。
   - 测试：新增批次列表/详情聚合、权限、筛选用例；`JobsPage.test.tsx` 扩展；mock handlers（`mock.ts` / `mockStore.ts`）与 `gen:routes` / `gen:mock-coverage` 同步；契约重导。
3. **验收**：批次 tab 能看最近批次与进度、进入单批看逐条并跳详情/报告；报告页原始档案可展开且不含敏感信息；后端相关 pytest + 前端 vitest/tsc/eslint/build 通过。
4. **风险**：批次状态/下载状态聚合口径需与扩展「我的批次」一致（以 `batch_items.state` + `info.download` + 关联 report.status 为准）；批次多时列表 limit + 详情筛选/分页，避免全量拉取。决策 D-A3：raw 档案默认 `teardown:read` 可看（与报告同权）；如要求仅管理角色另配权限。
5. **进展（2026-12-25）**：用户选方案 A（`teardown:read` 可看原始档案，统一脱敏）；**TFR-3 / TFP-1 已落地**——后端新增 `GET /teardown/reports/{report_id}/raw`（脱敏 + 截断标记 + 批次/原表定位，复用 `core/redact` 新增 `redact_data`）；`GET /teardown/batches` 支持 `q`/`limit` 并返回进度汇总与 `updated_at`，`GET /teardown/batches/{batch_id}` 支持 `state`/`q` 筛选与逐条 `stage`/`reportStatus`/`downloadState`（扩展 `/capture/batches` 与 `/teardown/jobs` 保持不动）；前端任务页改为「拆解批次（默认）+ 报告任务」两页签，批次页含列表搜索、概要、分态计数、逐条进度/操作与 5 秒轮询；报告页底部新增懒加载「原始档案」折叠 + 复制。契约重导、后端/前端相关测试与构建通过，本地提交。

### 12.6 Phase 12 · 体验与入口收尾（TFP-4、TFR-7、TFR-8、TFR-9、TFP-3）— M（部分按需）

1. **TFP-4 AI 洞察（前后端）**
   - 后端 `DELETE /teardown/insights/threads/{thread_id}`（按现有 threads 归属口径，删 thread 及 messages / 相关 saved；限流；不存在 404；契约重导；测试）。
   - 前端 `InsightPage`：右侧「找到的创意」卡片夹（当前对话引用/范围聚合；tabs「这次对话 / 全部拆解」；收起/展开；点卡片定位原拆解与镜头）；等待回答时「停」（中止前端等待、保留问题）；「删除对话」（确认弹窗 → DELETE → 刷新列表）。
2. **TFR-7 跟随证据面板**：`ItemDetailPage` 随播放显示当前镜头关键帧 + 镜头号/功能标签 + 卖点/口播/画面 +「从此镜播放」（复用现有 `shots` / `seek`）。
3. **TFR-8 分组与合块**：逐镜头表按段落插组头行（段名 · 时间范围 · N 个镜头）；结构色带按「段落 + 功能标签」合块并显示编号 / 改过标记（保持现有 aria-label 与测试）。
4. **TFR-9 入口与深链**：详情页头加「复制链接」（默认复制当前页 URL，D-A4）、「交给 AI 洞察」（仅已完成，跳 `/teardown/ai-insight?items=<itemId>`）；支持 `?shot=<index>` 滚动高亮并跳转；无画面解读 / 重拆保留等提示文案（无 `position_default` 字段时仅展示 `warnings`）。
5. **TFP-3 创意库**：列表补消耗 / ROI 列（`CreativeItemOut.cost/roi` 已有，无值显示 —）；补可由现有字段推导的行内标记（如「已人工修改」已有、`没做画面解读` 视字段条件）；库内队列 / 顶部横幅先做轻量版（复用 `/jobs` 轮询或入口链接）；分页、标签内查找、按分类标签行内改归类列为按需评估（D-A5）。
6. **验收**：每项独立 vitest / 后端测试；删除对话接口契约、路由、mock 覆盖；不回归现有测试。
7. **进展（2026-12-25）**：用户确认 D-A4 / D-A5 默认口径；**TFP-4、TFR-7、TFR-8、TFR-9、TFP-3（精简版）已落地**——后端新增 `DELETE /teardown/insights/threads/{thread_id}`（连带删消息与已存洞察，`teardown:analyze` 权限，限流，404；契约重导 + mock 路由）；洞察页新增「找到的创意」卡片夹（这次对话 / 全部拆解、收起展开、点击定位）、等待回答可「停」并可「继续等待」、删除对话确认弹窗；详情页新增跟随播放的「当前镜头」证据面板、逐镜头表段落组头行、结构色带按「段落 + 功能标签」合块并显示编号与改过标记、页头「复制链接」「交给 AI 洞察（仅已完成）」、`?shot=<index>` 滚动高亮并跳转、warnings 提示；创意库新增消耗 / ROI 列、人工改过行内标记与顶部进行中任务横幅。相关测试与构建通过，本地提交。
8. **本期不做（原因 / 何时再做）**
   - **TFP-3 分页、标签内查找、按分类标签行内改归类**（D-A5 确认本期不做）：当前创意库列表在前端做筛选、现有数据量下滚动查找可接受，先控制这一轮表格改动的风险与范围，只补消耗 / ROI 列、行内标记与轻量任务横幅。**何时做**：当单次筛选结果明显增多（如超过一两百条）导致滚动/查找困难，或用户明确提出分页、标签内搜索、行内改归类需求时，单独排期。
   - **创意库「没做画面解读」行内标记**：后端 `CreativeItemOut` 目前没有条目级的「是否做过画面解读 / 视觉是否降级」字段（只有报告结果里逐镜头的 `visionFailed`），无法可靠推导，本轮不臆造。**何时做**：需要按「未做画面解读」筛选/标记素材时（例如视觉失败补跑场景增多），先在 `CreativeItemOut` 补条目级字段并重导契约，再加库内标记。
   - **详情页「重拆保留 / 无画面解读」结构化提示**：没有 `position_default` 等后端字段，本轮只展示现有 `warnings`（外加当前镜头「画面未解读」标记）。**何时做**：后端报告结果提供对应字段或状态枚举后再接结构化提示。
   - **AI 洞察 Agent 的 mock 路由（列表 / 详情 / 提问 / 已存洞察）**：mock 层原本就没有 Agent 问答能力，本轮只补 `DELETE /teardown/insights/threads/{id}` 的 mock 路由用于覆盖与删除演示，纯 mock 模式的 AI 洞察问答仍不支持（页面测试用 queries hook mock）。**何时做**：需要纯 mock 演示 AI 洞察问答时，再补整套 threads / messages / saved 内存 mock。

### 12.7 待拍板清单

| 编号 | 决策 | 默认方案（不阻塞开工） |
| --- | --- | --- |
| D-A1 | 段落改归的范围与重算规则 | 仅在已有段落间改归；段边界按成员镜头重算；空段保留；新建/合并段落另立小项 |
| D-A2 | 新建拆解上传后是否自动开始拆解 | 不自动开拆，保持「上传 → 待拆解 → 手动开始」两步 |
| D-A3 | 原始档案的可见范围 | `teardown:read` 可看（与报告同权）；返回前统一脱敏、去签名链接 |
| D-A4 | 详情页「复制链接」复制什么 | 复制当前页面 URL；生成公开分享链接继续走现有分享弹窗 |
| D-A5 | 创意库分页 / 队列 / 标签内查找是否本期做 | 本期只做消耗/ROI 列与轻量横幅，其余按数据量与反馈评估 |

### 12.8 明确不做 / 暂缓（本轮计划外）

- **竞品款式 / 原始商品 / 品牌结构化字段**（tang `dFacts` 有）：当前数据模型只有产品与竞品（`competitor_name`），不为此单开迁移；如以后要按品牌筛选，另立需求。
- **把 tang 的 `summary.selling_points` 当主数据**：当前以逐镜头 `provenSellingPoints` 为准；Phase 10 只做去重展示，不引入第二套卖点表。
- **tang 的整包 `raw` 原样输出（含 observations / capture 签名路径）**：按当前数据模型组字段并脱敏，不照搬文件路径。
- **上传即自动拆片 / 剪辑机 yyt-list 外部队列**：维持现有账号权限与两步流程；外部剪辑机队列不搬（§5 已定）。

### 12.9 每阶段完成标准（Definition of Done）

- 对应编号项在测试中可复现（后端用例 / 前端 vitest），不新增跳过用例；
- 后端：`ruff check`、`mypy`（含 creative）、`pytest` 范围内全过；改了迁移则 `tests/test_migrations.py` 通过（head 断言同步）；改了接口则 `test_openapi_contract.py` 通过；
- 前端：creative `tsc --noEmit`、改动文件 `eslint --max-warnings 0`、相关 vitest、`npm run build:creative`；新增/变更端点时 `gen:routes`、`gen:mock-coverage` 同步且提交生成物；
- 部署前另行确认；部署后按前几轮口径验证 health/ready 200、新 index 产物、关键页面无报错。

### 13. 拆细 Phase 1：证据包 v1 + 抽帧升级（2026-12-25 已落地）
- **目标链路**：先拆细（把视频里可采的信号尽量完整采出来）→ 再拆准（大模型基于证据下结论）→ 复刻提示词；本轮只做拆细地基，不动提示词字段与复刻逻辑。
- **抽帧升级**：视觉拼图每帧宽 200px → 320px；模板未显式配置抽帧位置时按镜头时长自适应 3 帧（不足 3 秒）/ 4 帧（3 秒及以上）；模板显式配置 frame_positions / frame_position 仍照用；视觉提示词里的「三帧」措辞改为「多帧」。
- **证据包**：新增 teardown_report_evidence（迁移 b9e3c7d1f4a2，report_id 主键，version + payload JSON），与 LLM 结论分开存：
  - video：时长 / 分辨率 / 帧率 / 有无音轨；
  - asr：状态 / 模型 / 语种、timingLevel（word | segment | none）、时间条目、分段原文与译文、字数 / 语速 / 停顿；
  - shots：逐镜头起止、frames（帧数 / 每帧宽 / 位置 / stripKey）、该镜头词级或句级时间条目、wordCount / speechChars / speechRate / pauseCount / pauseSec。
  - 逐镜头多帧拼图落对象存储 teardown/frames/{report_id}/shot-{n}-strip.jpg；证据行存 stripKey，接口返回时签 stripUrl。
  - ASR 供应商不返回词级时间（生产 minimax 只给整段文本）时退回句级时间段并标记 timingLevel=segment；连分段都没有则 none。
- **接口与前端**：GET /api/v1/teardown/reports/{report_id}/evidence（teardown:read；旧报告 available=false 不臆造）；报告页底部新增折叠面板「证据包」（默认折叠、展开才请求），展示视频 / 口播汇总与逐镜头拼图、帧数、语速、停顿、口播文本。
- **复用门槛**：同条件复用要求报告带当前版本（EVIDENCE_VERSION=2）的证据包；升级前拆的旧报告不复用，再点拆解会重新调模型（已与用户确认）。
- **实测（生产，36.7 秒 7 镜头样本）**：token 15246 → 18484（+21.2%），耗时 19.8s → 19.2s；证据包 7 镜全部有拼图（3/4 帧 × 320px），接口 available=true、stripUrl 签发正常。
- **本期不做 / 待后续**：
  - OCR 屏显文字（字幕 / 贴纸 / 价格大字）：用户已确认「OCR 喂给大模型，报告不单独加列」；属 Phase 2，本次未含。
  - 词级 / 句级时间质量：生产 ASR 供应商 minimax 只返回整段文本（36.7 秒视频仅 1 段），句级兜底后每镜归属仍粗；若需真词级时间，需把本地 faster-whisper（已启用 word_timestamps）加入 ASR 链或切换主供应商——待决定。
  - 证据回指（结论 → 镜头 / 时间 / 帧 / OCR / 口播句）与大模型提示词改造属 Phase 3；复刻提示词生成更后。
  - 旧报告的可视化证据：上线前的旧报告没有证据行，面板提示重拆即可；本地 mock 已带证据包数据。
- **运维备注**：迁移前 pg_dump 因部署脚本按 DATABASE_URL 取值失败（实际 .env 用 DB_URL），迁移为单表新增空表；迁移后已用 DB_URL 补备份 backups/post-evidence-20261225-053603-db.dump。

### 14. 拆细 Phase 2：OCR 画面文字 + 本地 whisper 词级时间补齐（2026-12-25 已落地）
- **OCR 屏显文字**：新增 modules/teardown/ocr.py；引擎 rapidocr-onnxruntime（可选依赖 extra ocr，本地 CPU，惰性导入，未安装时自动跳过、不阻断拆解）；输入为逐镜头多帧拼图（320px/帧），按文字框中心 x 坐标映射到所属帧与相对时刻；同一文本跨帧合并（保留首次出现帧与最大置信度），置信度低于 0.5 丢弃；结果只进视觉 / 综合提示词与证据包，不在报告主表格单独加列（用户口径）。
- **词级时间补齐**：主 ASR 有口播分段但未返回词级时间时（生产 minimax 只给整段文本），后台任务用本地 faster-whisper small 补一份词级时间证据（独立抽音频，与翻译 / 视觉分析并行，不改写主转写文本；纯音乐 / 无口播不补，避免幻听）；证据 asr.timingLevel=word、wordsSource=local_whisper；无词级时间仍按句级时间段兜底（timingLevel=segment）。
- **证据包版本 v3**：逐镜头新增 ocr（text / confidence / frameIndex / timeSec / frameIndexes），asr 新增 wordsSource；复用门槛要求报告证据版本 == 3，升级前报告不复用（再点拆解会重跑模型）。
- **前端**：证据包面板每镜显示「画面文字 OCR …」；时间粒度按 词级（本地转写补齐）/ 句级（ASR 未返回词级）标注；mock 数据同步。
- **实测（同一 36.7 秒 7 镜头样本）**：原始基线 token 15246 / 耗时 19.8s → Phase 1（抽帧升级+证据包）18484 / 19.2s → Phase 2 串行版 20190 / 34.7s（+75% 超预算）→ 改为后台并行后 20121 / 25.0s（对比原始 token +32%、耗时 +26%；对比 Phase 1 token +8.9%、耗时 +30%）。证据包 v3：7 镜全部有拼图与 OCR（合计 119 条，如「你说在别人家买的话」），词级时间 225 词（wordsSource=local_whisper）。
- **部署**：生产 venv 安装 rapidocr-onnxruntime 1.4.4（api/pyproject.toml 增加可选依赖组 ocr）；重启 yufan-creative 生效；无数据库迁移。备份：backups/pre-phase2-20261225-060145-src.tar.gz、dist.bak-20261225-060145、backups/pre-p2opt-*-src.tar.gz。
- **待后续**：音频节奏特征（BGM 有无 / 静音段 / 音量）未做；主 ASR 仍用 minimax（若切本地 whisper 可同时得到词级时间与转写，但文本质量需评估）；OCR 结果回指（结论 → 画面文字来源）与提示词字段改造属 Phase 3；复刻提示词生成更后。

### 15. 拆细 Phase 2.5：音频特征（2026-12-25 已落地）
- 新增 modules/teardown/audio_features.py：ffmpeg volumedetect（平均 / 峰值 dB）+ silencedetect（阈值 -35dB、最短 0.4s，静音区间裁剪到时长）；静音占比 ≤5% 记 continuousAudio（可能是 BGM 或连续人声，不臆测 BGM 结论）；无音轨 / 检测失败 analyzed=false 不臆造。
- 证据包 v4：新增顶层 audio 与逐镜头 audio（silenceSec / silenceRatio / soundSec / hasSound，按区间重叠计算）；综合提示词末尾追加「音频信号（ffmpeg 客观统计，不代表内容结论）」；证据面板汇总行显示音频与逐镜头静音占比。
- 实测（同一 36.7s 7 镜头样本）：token 20112（上轮 20121；vs 最初 15246 为 +31.9%），耗时 24.9s（上轮 25.0s；vs 最初 19.8s 为 +25.8%）；audio：平均 -23.6dB / 峰值 -2.1dB / 静音 0 处 / continuousAudio=true；7 镜 with_strip=7、with_ocr=7、词级时间 225 词。
- 部署：无新依赖、无迁移；重启 yufan-creative，首页 index-9i7cC5CA.js；备份 backups/pre-audio-20261225-061836-src.tar.gz / dist.bak-20261225-061836。
- 未做 / 后续：BGM 分类模型（YAMNet 等）未接入，只用静音占比给客观提示；语音情绪 / 重音等未做。

### 16. 拆细 Phase 3：结论回指证据（2026-12-25 已落地）
- **回指设计**：视觉阶段模型可选输出逐镜头 evidenceRefs（claim 结论 / source：ocr|transcript|frame / quote 证据原文 / frameIndex），综合阶段模型可选输出 fieldEvidence（字段 key → 镜头号数组）。
- **程序校验**（新增 modules/teardown/evidence_refs.py）：
  - normalize_evidence_refs：ocr / transcript 的 quote 去空白后必须是该镜头 OCR 文本 / 口播的子串，命中记 verified=true，不命中丢弃并计入 dropped；frame 类无法自动核对原文，保留但 verified=false，frameIndex 夹到有效帧范围；去重，每镜上限 8 条，claim ≤120 字、quote ≤200 字。
  - normalize_field_evidence：只保留 1..镜头数 内的整数镜头号，去重升序，每字段最多 12 个。
  - evaluate_grounding：汇总镜头覆盖率、引用命中率、被丢弃数、帧类引用数、字段带证据率、字段依据链接数、不确定字段数、视觉失败镜头数（客观指标，脚本可复算）。
- **提示词**：视觉输出形状与模板第 6 条加 evidenceRefs（1–3 条可选，没有可引用证据就省略）；综合输出形状与模板第 6 条加 fieldEvidence；生产 app_meta 无 teardown.llm.* 自定义覆盖，默认提示词直接生效。
- **写入与契约**：pipeline 的 analyze_visual_shot 写入 shot.evidence_refs / evidence_refs_dropped；_apply_macro_parsed 写入各 video_field.evidence_shots；schema 新增 ReportEvidenceRefOut、ReportShotOut.evidence_refs、VideoFieldValueOut.evidence_shots 并重导 openapi.json / API.md / schema.ts；EVIDENCE_VERSION 升到 5（处理逻辑变更，旧报告不复用，再点拆解重跑模型）。
- **前端**：详情页「当前镜头」面板显示证据引用（依据 claim：「quote」来源 / 已核对）；整条字段显示「依据镜头」芯片按钮，点击跳到对应镜头 startSec；types 与 mock 数据同步。
- **实测（同一 36.7 秒 7 镜头样本，新报告 0516017c0d5c4ac7a1e8986e4ae351d0，上一版 4e54b4e7…）**：
  - 用量与耗时：token 20112 → 22327（+11.0%；对比最初基线 15246 为 +46.4%）；耗时 24.9s → 30.2s（+21.3%；对比最初 19.8s 为 +52.5%），在 30%–60% 预算内。
  - 回指指标：shotsTotal 7、shotsWithRefs 7（100%）、refsTotal 13（verified 6、frame 7 未机检）、refsDropped 3、refsVerifiedRatio 0.462（可机检的 ocr / transcript 引用 6 条全部命中）、fieldsTotal 6、fieldsWithEvidence 6（100%）、fieldLinks 15、uncertainFields 0、visionFailedShots 0。
  - 重跑一致性（与上一版报告的客观对比）：结构分段完全一致（4 段 start / end / tag 均相同）；7 个镜头功能标签逐镜一致 7/7；整条字段值逐字一致 0/6；各字段字符二元组 Jaccard 0.213–0.594；mid_selling_points 列表条目 6 → 4、逐字相同条目 0（旧版条目「机洗手洗不变形」「抖音榜单排名…」新版未列出）。单次重跑不足以判断稳定性，需多次重跑统计。
- **部署**：无新依赖、无迁移；重启 yufan-creative，首页 assets/index-93Jcmz4t.js；备份 backups/pre-phase3-20261225-063226-src.tar.gz、apps/creative/studio/dist.bak-20261225-063226。线上验证 health / ready 200。
- **未做 / 后续**：frame 类引用无法自动机检（保留但 verified=false）；fieldEvidence 只校验镜头号范围，不校验字段 key 是否存在或依据是否恰当；多次重跑的稳定性统计；复刻提示词生成属后续阶段。

### 17. 镜头切分改进与逐镜台词 / 口播分段（2026-12-25 已落地）
- **镜头切分（仿 tang）**：
  - 切点过滤改为双向间距：切点距上一个保留切点、距下一个锚点（或区间终点）都 ≥ min_seconds 才保留（保留较早切点）；anchors 仍是强制切点。
  - 候选段数保护：切分前候选段超过 1000 段直接报 PipelineError（提示调高场景阈值或放大最短镜头）。
  - 超长段拆分：max_seconds 默认 5 → 15（与复刻 15 秒上限一致）；超过 max_seconds 的镜头在 ASR 后用本地 whisper 句级分段的边界拆成 ≤ max_seconds 的段（在可行区间内选最接近均分目标的句子边界；拿不到句子边界时均分兜底）。流水线在 ASR 后拆分，只有存在超长镜头时才等待本地时间任务；拆分后重排编号并丢弃旧检查点里已完成的镜头。
  - 场景阈值保持 9 不变。
- **中文逐镜台词与口播分段**：本地 whisper 句级分段（繁体转简体）作为 result.transcript_segments（口播原文/中文对照）及中文逐镜台词的来源；逐镜台词按句子起始时间归属（0.04s 容差：边界差几毫秒的句子归后一镜）；视觉提示里的逐镜台词与证据包 asr.segments 同步改用本地句级分段；EVIDENCE_VERSION 升到 6（旧报告不复用）。非中文仍走主 ASR 分段与翻译流程。
- **实测（21.73 秒样本 item 7f27ed53ec11415a8e3ea8ebbdedbe97）**：
  - 旧报告 7b977136（evidence v2）：9137 token / 16.5s / 3 镜（4.1–21.73 一镜 17.63 秒）/ 1 条整段转写，逐镜台词全部挤在第 3 镜。
  - 新报告 f5d64b98031348d3a595d59fc95ba5f6（evidence v6）：14998 token / 29.7s / 4 镜：0–2.13、2.13–4.1、4.1–13.22、13.22–21.73（时长 2.13 / 1.97 / 9.12 / 8.51s）；逐镜台词「239 有点贵」「199 还是贵 149」「今天给我降到底 … 拍一发三」「拍二发六 … 赶紧冲」；口播分段 20 条；证据 words 103（local_whisper）、sentences 20；回指：4 镜均带引用，refsTotal 12（verified 8、frame 4）、dropped 0、6/6 字段带依据、fieldLinks 17。
  - 耗时：中文视频在视觉分析前等待本地 whisper（本次多约 9 秒）；旧报告不含 Phase 2/3 特性，token 差异主要来自 4 镜视觉与 Phase 3 回指输出，不完全可比。
- **已知问题 / 后续**：
  - 本地 whisper 中文有错字（如「正壮」「去白瓶华」「第一辈的小兵校」「别加大额历剑」），小模型同音错误；minimax 整段原文目前只在翻译 / 兜底流程内部使用，未写入 result / evidence 输出字段。如需保留准确文案又要细时间轴，可后续做「用 whisper 时间轴切 minimax 文案」或更换主 ASR。
  - 逐镜台词实际按句级分段归属（不是按词），避免把「149」拆成「14 / 9」；非中文逐镜中文翻译暂未分句。
  - 部署：备份 backups/pre-seg-20261225-072834-src.tar.gz；重启 yufan-creative，前端不变（index-93Jcmz4t.js），health / ready 200；已用内置浏览器确认新报告逐镜台词列与口播分段正常渲染。
- **2026-12-25 追加修复（7b6e72e2）**：逐镜台词归属由「按句首」改为「按句子与镜头重叠时长最长」（重叠相同归较早镜头，零长度 / 无重叠按句中点）——跨 4.1s 切点的「149」（3.94–4.86s，与第二镜重叠 0.16s、第三镜 0.76s）归第三镜；EVIDENCE_VERSION 升到 7。重拆新报告 0d050ea905da4cf78b425678e8eed35c：第二镜「199 还是贵」、第三镜以「149 今天给我降到底…」开头，4 镜与 20 条口播分段不变，14527 token / 30.2s；备份 backups/pre-linefix-20261225-073724-src.tar.gz。
- **2026-12-25 再次修复（6da3f6a3）**：中文台词改为「主 ASR（minimax）原文 + 本地 whisper 时间轴对齐」——按标点切短句，字级对齐（数字转中文、幺→一、繁转简、去标点）给每句起止，未匹配字在相邻时间间插值；对不齐退回 whisper 句级分段；主 ASR 本身已有 ≥2 条细分段时直接用主 ASR 分段。EVIDENCE_VERSION 升到 8。重拆新报告 3b21b3f3b62d485989ee49c861428e04：4 镜台词为 minimax 原文（「二三九有点贵」「啊幺九九还是贵」「幺四九今天给我降到底 …拍一发三」「拍二发六 …赶紧冲」），无 whisper 错字；口播分段 11 条；14446 token / 32.8s；备份 backups/pre-typo-20261225-074513-src.tar.gz。
