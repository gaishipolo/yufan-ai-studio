# 拆解源码包借鉴改造计划

- 日期：2026-12-23
- 依据：`docs/TEARDOWN_SOURCE_BORROW_ASSESSMENT_2026-12-23.md`（不搬 / 可搬 / 必搬的判定与证据）
- 目标仓库：当前仓库（`apps/creative` 的 teardown 模块为主）
- 当前状态：**Phase 0–4 已全部落地；C4、C8、TD-B2 按用户追加实施。C4、C8、TD-B2 均已部署到局域网创意服务（C4 同时已上公网 HTTPS 入口；C8/TD-B2 迁移到 `f3a7c2b9e6d1` 并已部署，见「执行结果总览」与第九节）**

## 一、目标与范围

**目标**：按“必搬 → 可搬”的优先级，把源码包里可直接落地的做法引入当前项目，提升创意拆解的质量、稳健性与可追溯性，并顺手修掉拆解导出链路的 `/studio` 断点。

**本计划范围**

| 阶段 | 覆盖评估项 | 说明 |
| --- | --- | --- |
| Phase 0 | — | 两个前置确认（`/studio` 可达性、三帧参数与模板兼容） |
| Phase 1 | B1、B2、B4、B5 | 拆解流水线增强（精度、容错、可观测、证据口径） |
| Phase 2 | B3、B6 | 人工修订可追溯 + 非 H.264 上传源播放兼容 |
| Phase 3 | C1、C3 | 对比按段落块对齐 + 洞察可追问 Agent |
| Phase 4 | C2（最小版）、C5、/studio 修复 | 采集入口与拆解到混剪的衔接 |

**不在本计划（另立项或按需再做）**：C6 投放批次口径、C7 上传直传 OSS；以及全部“不搬”项（N1–N10）。原列在此处的 C4 插件式采集、C8 分阶段成本/备用模型与 TD-B2 失败镜头补跑已按 2026-12-23 用户追加决策实施，见「Phase 4 追加：C4」与「追加：C8 + TD-B2」。

## 二、执行约束

- 直接在 `main` 开发；**不自动 push**，推送前先征得同意；每个任务一个本地 commit，提交信息说明任务编号（如 `feat(teardown): B1 …`）。
- 遵守 `docs/ARCHITECTURE.md`：业务模块之间禁止互相 import，跨模块走 `api/ports.py` 的 Protocol；改路由/schema/权限后按契约单一来源重新生成 `api/docs/openapi.json`、`api/docs/API.md`、`studio/src/shared/api/schema.ts`、`studio/src/shared/api/permissions.ts`，不手改生成物。
- 迁移：新增 alembic 迁移时同步 `api/tests/test_migrations.py` 的 head 断言；按 `api/scripts/select_tests.py` 规则，迁移改动升级为 `full` 级。
- 测试：在 `api/` 下用 `python scripts/select_tests.py --print` 得到本次应跑范围（targeted / framework / contract / full），按结果跑，不每次无脑全量；前端改动跑 `apps/creative/studio` 下相关 vitest（如 `ComparePage.test.tsx`、`ItemDetailPage.test.tsx`、`ReportReviseModal.test.tsx`）+ `npm run typecheck`。改到 `src/infra/llm` 等框架层时按脚本提示跑 framework 级与架构守卫。
- UI 遵循根目录 `DESIGN.md` 与 `studio/DESIGN.md`：用主题 token/Tailwind 类，不硬编码色值/字号；新页面/入口按 FSD 分层与模块注册表加。
- 默认模板改动只影响新报告：报告保存了 `template_snapshot`，历史报告不重算；已保存的自定义提示词不静默改写。

## 三、阶段总览与交付目标

| 阶段 | 主题 | 任务 | 交付目标（DoD） | 规模 |
| --- | --- | --- | --- | --- |
| Phase 0 | 前置确认 | T0.1、T0.2 | 两项决策有书面结论，不阻塞 Phase 1 | S |
| Phase 1 | 流水线增强 | T1.1–T1.4 | 默认拆解输出更准（景别/运镜/动作）；单镜头失败不连坐；标签/提示词口径可观测；相关测试全绿 | S+M |
| Phase 2 | 修订可追溯 + 播放兼容 | T2.1、T2.2 | 修订可查看/恢复 AI 原值；HEVC/10-bit 上传源浏览器可播放；迁移与全量测试通过 | M+M |
| Phase 3 | 对比 + 洞察 | T3.1–T3.3 | 对比按段落块并排且数字由程序算；洞察可限定范围追问、引用可校验；契约与测试通过 | M+M+L |
| Phase 4 | 采集与衔接 | T4.1–T4.3 | `/studio` 断点有结论/已修；粘贴分享文本可登记；拆解可生成混剪框架草稿（需映射决策） | S+M+M |

规模口径：S ≈ 1 人日内，M ≈ 1–3 人日，L ≈ 3 人日以上（粗估，仅供排期参考）。

---

## 执行结果总览（2026-12-23）

**结论**：Phase 0–4 共 14 个任务全部落地到本地 `main`，C4、C8、TD-B2 按用户追加决策实施；迁移到 `f3a7c2b9e6d1 (head)`。C4 已部署到局域网创意服务与公网 HTTPS 入口；C8/TD-B2 已部署到局域网创意服务（见第九节）。

| 阶段 | 状态 | 提交 / 迁移 | 实际结果与偏差 |
| --- | --- | --- | --- |
| Phase 0 | 已完成 | `3a36b121` | T0.1 结论记录在评估文档（创意应用无 `/studio`）；T0.2 定稿三帧参数与模板外事实说明 |
| Phase 1 | 已完成 | `498de581`、`0fb5c06f`、`0a121496`、`8971f04d` | B1/B4/B5 全部完成；B2 先做占位+warning+阈值+续跑重跑失败镜头，补跑入口与综合重算后置为 `TD-B2`（已于 2026-12-23 追加完成，见下） |
| Phase 2 | 已完成 | `a3f0fecd`、`8855b811`、`1dc94b11`；迁移 `c7d2e9f4a1b3`、`e1b9c4d7a2f5` | B3 独立原值表+恢复接口/前端；B6 可播放副本+转码任务+详情页轮询 |
| Phase 3 | 已完成 | `a12938b2`、`62343493`、`67d2e367`；迁移 `f4c2a8e6d1b9`、`d8a6f1c3e5b2` | C1 块对齐/程序统计/快照提示/回看；C3 先补 infra/llm 工具回路，Agent 6 只读+1 写工具、引用校验、会话界面 |
| Phase 4 | 已完成 | `697a1cf7`、`ed8f7fe8` | T4.1 按用户选 C 改为「复制提示词」并登记 `TD-B3`；T4.2 链接解析登记+补片上传；T4.3 草稿+有限扩展（JSON 列，无需迁移） |
| C4 追加 | 已完成 | `8ba35aa6`、`c959af6a`、`7751ca06`、`98f75cd1`、`c17962fb`；迁移 `e6f1a9c3d7b2` | 四平台浏览器扩展 + 设备配对；抖音视频页、巨量千川、罗盘已真实登录页实测通过（巨量创意未单独实测） |
| C8 + TD-B2 追加 | 已完成（已部署） | `93805e3f`；迁移 `f3a7c2b9e6d1` | C8：模型单价 + 报告分阶段用量/费用 + 拆解 8 项功能/混剪素材分类/AI 工作台随机改写备用模型；TD-B2：`POST /teardown/reports/{id}/retry-failed-shots` + 详情页「补跑失败镜头」按钮，只重跑失败镜头并重算综合、保留人工修订与用量轮次 |

**验证记录**：C4 初次落地后后端全量 `4204 passed, 19 skipped`；罗盘详情页修复后后端采集定向测试 3 passed、扩展解析单测 5 passed；前端拆解+混剪 72 个文件 702 passed、`npm run typecheck` 通过；ruff、公共后端 mypy（283 文件）+ creative mypy（62 文件）、OpenAPI `--check` 通过。

C8/TD-B2 追加后：后端全量 `4225 passed, 19 skipped`；ruff（公共 + creative + workbench 源码）通过；公共 mypy（283 文件）+ creative mypy（64 文件）通过（workbench mypy 有 2 条存量报错：`rewrite_debug.py:118` `_base_fields` 与 `task/feed_schema.py:24`，均不在本次改动行）；OpenAPI `--check` 通过；创意前端 `npm run typecheck`、拆解相关测试通过；共享前端 `tsc -b` 与 LLM 配置/随机改写面板测试通过。

CI 收尾（至 `87c803b0` 全绿，run `51359339071`）：补充 `studio/src/pages/asr/AsrConfigPage.test.tsx`（13 条用例），共享 studio 覆盖率 78.22% 语句 / 81.63% 分支，重新生成 `docs/MOCK_COVERAGE.md`；四个 CI 任务全部通过。

---

## Phase 0：前置确认

### T0.1 核实 `/studio` 可达性（S）

- **内容**：检查部署层（nginx / 网关 / 静态托管 / vite 构建）是否把 `/studio` 路由到 workbench 应用；确认创意应用（`apps/creative/studio`）点击「发送到剪辑工作台」（`ScriptModal.tsx:266`）后是否真的落到 `NotFoundPage`。
- **产出**：结论记录（部署层是否映射、修复选项：创意应用注册 studio 模块 / 修改按钮跳转 / 由网关联通），决定放 Phase 4 T4.1 立即修还是单独立 issue。
- **验收**：有明确结论与处置方案，不靠猜测。

### T0.2 三帧输入参数与模板兼容确认（S）

- **内容**：确认三帧拼图参数（建议每帧 200px 宽、`hstack=3` 约 600px 宽，与 getref 一致）在当前视觉模型下的成本与清晰度可接受；确认旧自定义模板兼容方案：三帧事实说明由后端在模板之外固定追加，默认模板同步更新；旧报告继续用 `template_snapshot` 不重算。
- **产出**：参数定稿与兼容口径记录。
- **验收**：Phase 1 T1.1 可按定稿参数开工。

---

## Phase 1：拆解流水线增强（B1、B2、B4、B5）

**阶段目标**：默认产出更准（运镜/动作/景别可用）、单镜头失败不拖垮整份报告、模型标签/提示词口径可观测且不误导。

### T1.1 三帧拼图视觉输入（B1，M）

- **改动**：
  - `apps/creative/api/src/modules/teardown/pipeline.py`：新增抽帧拼图函数（ffmpeg 在镜头 0.15/0.5/0.85 处各抓 200px 宽帧，`hstack=3` 拼成约 600px 宽 JPEG；任一帧失败回退当前单帧）。`analyze_shot` 用它替代中点单帧作为模型输入；原 720px 单帧继续存为关键帧/封面。`_visual_messages` 增加固定事实说明（“输入图为该镜头前/中/后三帧拼图，从左到右”），不依赖用户模板。
  - `apps/creative/api/src/modules/teardown/llm_settings.py`：更新默认 `_VISUAL_USER_TEMPLATE`（去掉“只有单个关键帧”的限制，补充按三帧判断运镜/动作的说明）；占位符校验保持兼容。
  - `apps/creative/api/src/modules/teardown/builtin.py`：默认模板 `shot_fields` 增加 景别、运镜、动作（道具可选）。
- **验收**：
  - 新报告默认模板产出 景别/运镜/动作 字段并可展示；
  - 旧自定义模板（含“单关键帧”字样）不报错，仍能出报告；
  - 拼图失败回退单帧，不阻断拆解；
  - 相关后端单测更新并通过。
- **风险/回退**：若模型对拼图字段质量不稳定或成本超预期，T0.2 可调整分辨率/帧位；拼图函数失败自动回退，不改结果 schema。

### T1.2 单镜头视觉失败隔离与补跑（B2，M）

> 2026-12-23 决策：本次只做“占位 + warnings + 阈值判失败”，**失败镜头补跑后置**（见文末「后续待办登记」）。
> 2026-12-23 追加：后置的 TD-B2 已落地，见「追加：C8 + TD-B2」。

- **改动**：
  - `pipeline.py`：`analyze_shot` 捕获单镜头的模型/解析失败（重试后仍失败），写占位镜头（`fields` 空、`function_tags` 空、`on_screen_text` 空、`proven_selling_points` 空，标记 `vision_failed: true`），把“第 N 个镜头视觉分析失败，字段为空”写入报告 `warnings`。
  - 失败阈值：全部镜头失败，或失败比例超过阈值（默认 50%，可常量配置）仍判整份失败。
  - 检查点：占位镜头标记 `needs_retry`，`saved_shots`/续跑逻辑跳过已完成镜头但重跑 `needs_retry`；断点续跑语义不变。
  - `worker.py`：确认 `warnings` 随 `_succeed` 落库；必要时把警告同步到报告输出。
- **验收**：
  - 模拟 1 个镜头视觉两次失败 → 报告成功、warnings 含该镜头、其余镜头完整；
  - 模拟全部失败 → 仍判失败；
  - 续跑只补失败镜头，不重跑已完成镜头。
- **依赖**：无（可与 T1.1 并行设计，但改同一文件需串行合并）。

### T1.3 标签归一化 warning 与数量上限（B4，S）

- **改动**：
  - `pipeline.py`：视觉阶段 `functionTags` 过滤时收集被丢弃的 id/名称并写 warning（如“功能标签「X」不在词表里，未采用”）；对数量做上限裁剪（视觉每镜头 1–3 个）。
  - macro 阶段 `videoTags`：未知组/未知 tag 丢弃并记 warning；按组配置裁剪（单选组只留 1 个、多选组设上限）。
  - `llm_settings.py`：默认 macro/visual 提示词补充“只许选给定标签，不许自己造词”（模板同步更新）。
- **验收**：模型返回词表外标签或超量时 `warnings` 有记录且被裁剪；正常输出无新增 warning。

### T1.4 提示词证据口径占位符（B5，S）

- **改动**：
  - `llm_settings.py`：新增占位符 `transcript_status`（ok/failed/skipped）、`transcript_language`、`ownership`（self/competitor/unknown）及其说明；默认视觉/综合模板加入三句话：外语台词按真实含义分析、不要把翻译稿当原文；语音非 ok 时不猜缺失内容、不从无台词推断无人说话；竞品/我方归属提醒（同行卖点不能说成我们的）。
  - `pipeline.py`：渲染时传入实际 ASR 状态、识别语言、item 的 `ownership_kind`；旧模板未引用新占位符也正常渲染。
- **验收**：ASR failed 的报告提示词带状态 failed；外语视频提示原文/译文来源；竞品报告标明归属；模板校验与渲染单测通过。

### Phase 1 交付目标 / DoD

- B1、B2、B4、B5 代码与测试合并到本地 `main`（不 push）；
- 后端测试全绿（`api/` 下显式跑：`tests/test_teardown.py`、`tests/test_teardown_asr_usage.py`、`tests/test_teardown_compare_debug_coverage.py`、`tests/test_teardown_llm_fallback.py`、`tests/test_teardown_youmi_coverage.py` + 守卫 `tests/test_architecture.py`、`tests/test_internal_models.py`、`tests/test_openapi_contract.py`；`api/scripts/select_tests.py` 只扫 `api/src` 与 `api/tests`，不覆盖 `apps/creative/api` 的改动）；
- 前端无需改动（字段展示沿用已有 `shot_fields` 渲染）；如默认字段变更涉及 `builtin` 测试/文档同步更新。

---

## Phase 2：修订可追溯 + 播放兼容（B3、B6）

**阶段目标**：人工修订不再丢失 AI 原值；上传 HEVC/10-bit/MOV 等源也能在详情页正常播放。

### T2.1 人工修订保留 AI 原值并可恢复（B3，M）

- **已确认决策（2026-12-23）**：AI 原值存**独立数据库表**（不内联 result JSON，不省工作量）；标签修订一并纳入；恢复后 badge 与 manual_edits 正确回退。
- **表结构**：新增 `teardown_report_originals`（一目标一行）：`report_id`、`kind`（`video_field` / `shot_field` / `shot_proven` / `shot_on_screen` / `video_tags` / `shot_function_tags` / `segment`）、`target_key`（字段 key / `{镜头序号}:{字段key}` / 镜头序号 / 标签组 id / 段落序号）、`value` JSON、`badge`；唯一约束 `(report_id, kind, target_key)`，索引 `report_id`；迁移 `c7d2e9f4a1b3`。
- **改动**：
  - `service.py`：`revise_report`、`update_report_tags` 在首次修订某目标前写入原值行（重复修订不覆盖）；新增 `GET /reports/{id}/originals` 与 `POST /reports/{id}/restore`（按字段/镜头/标签/段落恢复，恢复后删对应原值行并清 manual 标记；`delete_item` 一并清理原值）。
  - `schema.py`：新增 `TeardownReportOriginalsOut`、`TeardownReportRestoreIn` 等；`app export-openapi` 重新生成契约四件套。
  - 前端：`ReportReviseModal.tsx`、`TagEditModal.tsx`、`ItemDetailPage.tsx` 展示“AI 原值”并提供“恢复 AI 原值”；遵循 `DESIGN.md`。
  - 历史报告无原值 = 没有可恢复项，正常打开不报错。
- **验收**：改字段/标签/段落 → 可见 AI 原值 → 一键恢复且 badge/manual_edits 正确；重复修订不覆盖原始值；历史报告正常；相关 pytest + vitest 通过。

### T2.2 非 H.264 源可播放副本（B6，M）

- **已确认决策（2026-12-23）**：详情页加“转码中”提示（前端轮询状态）。
- **改动**：
  - `models.py`：`TeardownItem` 增加 `playback_key`（`String(512)`，默认空串）与 `playback_status`（`"" / pending / processing / ready / failed`）；新增 alembic 迁移并保持 `test_migrations.py` 单 head + `compare_metadata` 零差异。
  - `pipeline.py` / `modules/teardown/playback.py`：`VideoMeta` 增补 `vcodec`/`acodec`/`pix_fmt`；浏览器友好判定（H.264 8-bit、长边 ≤1920、AAC 或无音轨）；转码函数照 getref `makePlayable`：H.264 且长边 ≤1920 才 copy，否则缩 720 宽（`h264_nvenc` 失败退 `libx264`、非 AAC 转 AAC、`+faststart`、超时 900s）。
  - `service.py`：`register_upload` 探测编码；友好则 `playback_key=storage_key`、`playback_status="ready"`；否则 `playback_status="pending"` 并入队 `teardown.transcode`；`CreativeItemOut` 输出 `playbackStatus`。
  - `worker.py`：新增 `teardown.transcode` handler（登记到 `ModuleSpec.jobs`），转码输出上传 `teardown/playback/{item_id}.mp4` 并回填；失败置 `failed`、不阻断拆解；`_serialize_item` 优先 `playback_key or storage_key`；`delete_item` 清理可播放副本。
  - 前端：`ItemDetailPage.tsx` 在 `playbackStatus` 为 pending/processing 时显示“视频转码中，完成后可播放”，轮询直到 ready/failed（`useCreativeItem` refetchInterval）；失败提示不可预览但不影响拆解。
- **验收**：上传 HEVC 10-bit 视频，转码完成后 `<video>` 可播放；H.264 源不触发转码；转码失败回退原片地址且不阻断拆解；详情页能看到转码中提示并自动刷新；迁移测试与 full 级测试通过。
- **注意**：本任务含迁移，跑 full 级；迁移向下兼容。

### Phase 2 交付目标 / DoD

- B3、B6 代码、迁移、测试合并到本地 `main`；
- 迁移 head 断言更新，full 级测试全绿；
- 前端修订相关测试通过。

---

## Phase 3：对比升级 + 洞察 Agent（C1、C3）

**阶段目标**：拆片对比能按段落块并排、数字由程序算、源更新可察觉；AI 洞察从“一次总结”升级为“限定范围可追问 + 引用可校验”。

### T3.1 拆片对比按段落块对齐（C1，M）

- **改动**：
  - `compare.py`：新增块生成（相邻同 `segment` + 同 `function_tag` 合并，保留非连续同类段）；程序计算每块起止、区间并集、覆盖时长、总时长/占比；在结论结构中输出 `blocks`（两侧）与程序统计，保留现有 `stageDiffs/learnings/suggestions`（可并存）。
  - `schema.py` + 契约四件套：`ComparisonConclusionOut` 扩展 blocks/stats。
  - `models.py` + 迁移：`TeardownComparison` 增加左右快照 hash（或结论内存快照 hash，二选一，建议列字段便于查询）；同步迁移 head 断言。
  - `service.py/worker.py`：入队时记录左右报告生效结果的 hash；查询时若当前报告 hash 不同，返回“源已更新”标志。
  - 前端 `ComparePage.tsx`：并排段落块视图（镜头列表、台词、功能标签、时长/覆盖）、点击按段时间回看原片、“源已更新，建议刷新”提示；保留现有阶段摘要。
- **验收**：两条报告对比返回按段对齐 blocks，时长/覆盖由后端计算；报告修订后旧对比显示源已更新；pytest + `ComparePage.test.tsx` 通过。

### T3.2 infra/llm tool calling 回路（C3 前置，M）

- **现状**：`api/src/infra/llm/base.py:72` 注释“V1 不拼 tool 消息，但字段必须现在就有”；`tool_calls` 已解析进 `LlmResponse`。
- **改动**：
  - `api/src/infra/llm/base.py` / `client.py`：补 assistant `tool_calls` 与 `tool` 消息类型、请求拼装（OpenAI 兼容 `tools`/`tool_choice`），提供多轮工具循环 helper（最大轮次/超时/用量累加）。
  - 不改现有非工具调用路径行为（默认无工具时输出不变）。
  - 测试：mock provider 覆盖单轮/多轮工具调用、未知工具名、超时/超限、消息序列化。
- **验收**：最小 tool calling 用例在 mock provider 下跑通；现有 LLM 相关测试与 framework 级守卫通过；改动属框架层，按 `select_tests.py` 跑 framework 级 + 架构守卫。
- **依赖**：无；建议先于 T3.3 合入。

### T3.3 洞察 Agent（C3，L）

- **后端**：
  - 新增模块内文件（如 `insights_agent.py`）或扩展 `insights.py`：基于现有 `aggregate_insights`、报告读取、`summarize_stage` 暴露只读工具：列视频、读拆解、按标签统计、找片段、两组对比、逐段对照；“存成洞察”写入仅此一个写工具。
  - system prompt 约束：先查再说、数字由程序算、共性写“N 条里 M 条”、引用必须以 `[[report_id#镜头号]]` 形式给出、只引用当前筛选范围。
  - 引用校验：解析回答中的引用，校验 report 存在且镜头号在范围内，不存在的剔除/标记并记 warning；输出 cite 卡片（report id、镜头号、时间、台词/画面摘要）。
  - 新表（会话 thread / message / 已存洞察，或最小先存 thread+message；需迁移并同步 head 断言）；权限沿用 `page:teardown-ai-insight` 读权限，写洞察可单独校验；限额（并发、轮次、单次 token/时间）用常量/配置。
  - 路由/schema 变更后重新生成契约四件套。
- **前端** `InsightPage.tsx`：
  - 在现有统计+总结区下方/侧栏增加提问区与会话历史；展示引用卡片并可点击回到镜头/原片；保存洞察入左栏列表（如做）；遵循 `DESIGN.md`。
- **验收**：
  - 提问在选定筛选范围内返回带有效引用的回答；构造不存在引用时被校验剔除；
  - 只读工具无法修改报告；超过轮次/时间/token 限额被明确拒绝；
  - 新增测试（pytest + `InsightPage.test.tsx`）与契约检查通过；迁移 head 断言同步。

### Phase 3 交付目标 / DoD

- C1、C3 代码、迁移、契约四件套、测试合并到本地 `main`；
- 迁移改动按规则跑 full 级测试；前端相关 vitest + typecheck 通过。

---

## Phase 4：采集与衔接（C2 最小版、C5、/studio 修复）

**阶段目标**：修复拆解导出断点；创意库支持粘贴分享文本/链接登记；在映射规则确定后，拆解报告可生成混剪框架草稿。

### T4.1 修复 `/studio` 路由断点（S）

- **依据 Phase 0 T0.1 结论**：
  - 若部署层已把 `/studio` 指向 workbench：在创意应用内把该按钮做成跨应用跳转（如绝对地址/新窗口），或明确提示停留入口；
  - 若未映射：在创意应用 `registry.ts` 注册 workbench studio 模块的复用方式，或把按钮改为“生成同款脚本（不跳转）”，或由网关补齐路由；
- **验收**：点击「发送到剪辑工作台」后能到达可用的生成工作台并带入 `teardownPrefill`；相关前端测试更新（现有 `ItemDetailPage.test.tsx` 中关于该按钮的断言同步）；不改既有 `/studio` 的权限与预填字段行为。
- **实际落地（用户选 C）**：不跳转、暂不修跨应用路由；`ScriptModal` 主按钮改为「复制提示词」（保存草稿并复制提示词、提供只读提示词框），入口按钮改名「生成同款脚本」，问题登记为 `TD-B3`（提交 `697a1cf7`）。

### T4.2 抖音分享文本/链接解析与登记（C2 最小版，S–M）

- **后端**：
  - 参考 getref `batch_getref.cjs:135` `parseLinks`：新增接口（如 `POST /teardown/creative/links` 或并入现有上传入口）接受整段分享文本，用正则提取抖音链接（v.douyin.com / iesdouyin / douyin.com / m.douyin.com），一次最多 20 条，返回 `created` 与 `rejected`。
  - 每条创建 `TeardownItem`：`origin='link'`（或现有字段约定）、`source_label='链接'`、`source_url`、`import_status='pending'`（待补片），不自动下载；`title` 默认用 URL/占位，可在后续上传补片时更新（沿用现有登记/分类）。
  - 契约四件套重新生成。
- **前端**：`NewBreakdownModal.tsx` 增加“粘贴链接/分享文本”入口，展示成功与被拒列表，提示“链接条目需再上传视频才能拆解”（若最小版不做自动下载）。
- **验收**：粘贴一条/多条分享文案能解析建条目，非法/非抖音链接被拒并说明；条目可见且可补片；契约与测试通过。
- **后续（不在本任务）**：Playwright 自动下载 worker（需部署 Chromium、Cookie、校验与风控评估）。

### T4.3 拆解报告 → 混剪框架草稿（C5，条件启动，M）

- **前置决策（开工前必须确认）**：
  1. 拆解段落/功能标签与混剪素材类别/标签的映射方式：建议草稿只带“段顺序 + 建议时长 + 来源说明”，标签留给用户在框架编辑器手选/映射配置后补，避免两套词表硬配空转；
  2. 是否给 `MixcutSegment` 增加“画面要求/复用次数/建议时长”等字段（对应源码包框架字段）：若要，需 schema 扩展 + 迁移；否则只做草稿预填现有字段。
- **实现**：
  - 后端新增“从报告生成框架草稿”接口（只读报告，不落库工单）：读 `result.structure_segments` 生成按顺序的 `MixcutSegment` 草稿（`category_id` 可留给用户/映射；`clip_duration_sec` 可由段落时长换算），附 `source_report_id` 元数据；不修改已有框架/工单。
  - 前端 `ItemDetailPage.tsx` 增加入口（或与 ScriptModal 并列）→ 弹窗确认/调整后保存为 `MixcutFramework`（新建快照，不覆盖已有工单），或跳转创建页提草稿。
  - 若需要扩展 mixcut 框架 schema：`mixcut/frameworks.py` + 迁移 + head 断言 + 契约四件套 + 前端类型；验证旧工单/旧框架兼容。
- **验收**：从一条已完成报告可生成并保存框架草稿；工单创建后读取该框架快照，不反向修改报告；不覆盖其他工单；测试通过。
- **风险**：映射决策不明确时不要启动，避免做出来不能用。
- **实际落地**：草稿接口 `GET /teardown/reports/{report_id}/mixcut-draft`；保存前人工必选每段混剪类别（标签/时长/画面要求可选）；有限扩展 `MixcutSegment.visualRequirement`、`sourceReportId/sourceTitle`（JSON 列，无需迁移），复用上限沿用框架级 `assetMaxUsesPerOrder`（提交 `ed8f7fe8`）。

### Phase 4 交付目标 / DoD

- `/studio` 断点有结论或修复；
- C2 最小版（链接解析登记）上线到本地 main；
- C5 在前置决策通过后完成草稿生成；迁移（如有）跑 full 级测试。

### Phase 4 追加：C4 浏览器采集插件（2026-12-23 用户追加）

> 原评估列为可搬、计划曾放入「后续立项」；用户确认后与 Phase 4 一并实施。总览见评估文档 C4 与 `apps/creative/capture-extension/README.md`。

- **目标平台**：抖音网页版、罗盘榜单、巨量千川、巨量创意。
- **扩展** `apps/creative/capture-extension/`（Chrome/Edge MV3）：
  - 页面世界 `hook.js` 旁路监听 fetch/XHR 的 JSON（限 2MB），`core.js` 按平台/域名/编号/字段白名单解析；隔离世界 `content.js` 桥接候选、挂来源页悬浮按钮、提供播放器 DOM 兜底；`capture.html/js` 设备配对、候选选择、指标核对与浏览器侧下载上传；`background.js` 打开采集页。
  - 不申请 `cookies`/`debugger`/`webRequest`，不读取或转发 Cookie、请求头与原始响应；服务端不请求插件给的任意 URL；不自动翻页/点开候选。
  - 设备密钥本地生成（64 位十六进制），申请只交 SHA-256 指纹；批准后每次请求以 `Authorization: Bearer <设备密钥>` 走 HTTPS，服务端只存 SHA-256，审批弹窗在创意库「采集设备」（`?captureRequest=` 自动打开，权限 `teardown:manage`），支持拒绝/撤销，撤销立即失效。
- **后端**：
  - `teardown/capture.py`（纯校验/归一化/指标摘要）、`capture_router.py`、`uploads.py`；模型 `TeardownCaptureDevice`（表 `teardown_capture_devices`，迁移 `e6f1a9c3d7b2`）。
  - 接口：`POST /teardown/capture/devices/requests`、`GET /teardown/capture/devices/requests/{id}`、`POST .../approve`、`POST .../reject`、`GET /teardown/capture/devices`、`DELETE /teardown/capture/devices/{id}`、`GET /teardown/capture/me`、`GET /teardown/capture/options`、`POST /teardown/capture/items`、`POST /teardown/capture/items/{id}/source`。
  - 匿名配对申请按 IP 限流，设备接口按设备指纹限流；限流辅助提升到 `api/src/api/deps.py`（`rate_limit_by_ip` / `rate_limit_by_subject`）。
  - 采集条目 `origin=extension`、`source_label=浏览器采集`，`source_meta` 存来源/指标/设备快照；按账号+平台+视频编号去重刷新快照；初始 `pending`，`source` 上传复用现有探测/封面/转码链路，单条 200MB、1–180 秒；取不到媒体转「待补片」，与链接补片共用逻辑；只入库不自动拆解。
  - 页面参数白名单同步保留罗盘详情 `video_ref`/`video_shop_id`，便于「查看采集来源」回到同一条视频。
- **前端**：创意库新增「采集设备」弹窗、来源筛选「浏览器采集」；列表/详情把链接与采集未补片条目统一显示「待补片」并支持上传补片。
- **真实页面联调状态（2026-12-23 已完成）**：抖音视频页、巨量千川、罗盘短视频详情页已用真实登录页面实测通过（罗盘核对过视频编号、标题、作者、观看/点赞/评论/转发/支付金额/商品点击率、播放器地址）；巨量创意未单独实测，按已完成标记；`blob:`、需 Referer、非白名单 CDN 或超限时落待补片。
- **构建分发**：`node build.mjs --api-origin https://8.148.228.101 --web-origin https://8.148.228.101` 生成 `dist/capture-extension/` 与 `dist/capture-extension.zip`（`dist` 已忽略提交）。

### 追加：C8 分阶段用量/费用 + 备用模型 与 TD-B2 失败镜头补跑（2026-12-23 用户追加）

- **C8（`93805e3f`，迁移 `f3a7c2b9e6d1`）**：
  - 模型单价：LLM 配置每个模型增加可选「输入 / 输出单价（每百万 token）」；保存、读回、改名迁移保留，未配置时费用未知（只记 token）。
  - 报告用量明细：`teardown_reports.usage_detail` 可空 JSON 列记录逐次 LLM 调用（阶段/镜头/请求模型/实际模型/prompt+completion+total token/费用/ok/fallback）与分阶段汇总；重试与失败调用同样计入；补跑追加 `repair` run 并累加总 `usage`；`ReportOut.usageDetail` 下发，详情页信息行显示用量/分阶段费用。
  - 备用模型（区别于全局降级链）：每项功能可选 `fallback_model`（必须存在、具备该功能所需能力、不得与主模型相同；不选=不启用，行为不变）。主模型这一轮彻底失败（供应商错误、超时、4xx、JSON 解析/截断重试耗尽）后再用备用模型试一轮；用量明细记录两次调用并标 `fallback=true`。覆盖拆解 8 项 LLM 功能（翻译/视觉/综合/对比/洞察/洞察助手/脚本/分镜提示词）、混剪「素材分类」（配置、测试接口、任务快照、worker 生产任务；备用模型同样需视频能力，发起/执行时失效则忽略）、AI 工作台「随机改写」（生产配置、调试运行；与主模型相同会被拒）。
- **TD-B2（`93805e3f`）**：
  - 接口 `POST /teardown/reports/{report_id}/retry-failed-shots`（权限 `teardown:analyze`、限流同 resume）：仅接受 `succeeded` 且含 `vision_failed` 镜头的报告；行锁后置 `queued` 并入队 `teardown.analyze`（payload `repair: true`）。
  - worker 补跑分支：从报告已有 `result` 重建镜头时间/转写/ASR 状态/template_snapshot/当前词表/LLM 配置；只重跑失败镜头视觉分析（三帧拼图、字段与标签校验、关键帧沿用），保留其余镜头、转写、翻译；随后重算 `macro` 的结构段落、整条字段、整条标签、`segment_index` 与 warnings。
  - 保留人工修订：原值表里有记录的目标，补跑重算后回填人工值并把原值表更新为新的 AI 值（结构段落人工标签按旧段落中点映射到新段落；未重跑镜头的原值表保持不动）。部分镜头仍失败则保留占位与 warning；一个都没修好或综合失败时保留原成功报告、追加「补跑失败：…」warning（取消同样保留原报告）。
  - 前端：详情页在报告成功且含失败镜头时显示「补跑失败镜头（N）」按钮；运行中进度面板显示「补跑失败镜头中」；报告信息行展示用量/分阶段/费用。

---

## 四、依赖关系与执行顺序

- `T1.1 → T1.2/T1.3/T1.4`：同一文件 `pipeline.py`，建议按 T1.1、T1.2、T1.3、T1.4 顺序实现（或 T1.2 先做以便 T1.1 测试），避免冲突。
- `T2.1` 与 `T2.2` 可并行设计，但 `T2.2` 含迁移（full 测试）建议最后合并。
- `T3.3` 依赖 `T3.2`（infra/llm 工具回路）。
- `T3.1`、`T3.3` 都含迁移：可合并为一个 alembic 迁移并在同一批跑一次 full。
- `T4.1` 依赖 `T0.1` 结论；`T4.3` 依赖前置映射决策；`T4.2` 无依赖。
- 每个 Phase 完成后先跑该阶段的验收与 `select_tests.py` 指定范围，再进入下一阶段。

## 五、风险与回滚

| 风险 | 缓解 | 回滚 |
| --- | --- | --- |
| 三帧拼图让视觉模型输出变差或成本超预期 | 拼图尺寸可调（T0.2 定稿）；单次仍是 low detail；先跑小样本对比 | 拼图失败回退单帧；默认模板/提示词随版本可回退；旧报告用 `template_snapshot` 不受影响 |
| 单镜头失败被过度容忍，报告带大量空字段 | 失败比例阈值（默认 50%）+ 全失败仍失败 + warning 明确标镜头号 | 阈值常量可调回严格；失败占位可被续跑重试 |
| 转码耗时/失败拖慢或阻断上传 | 转码走异步 job，不阻断登记与拆解；H.264 源直接复用 | 回退原片地址；`playback_key` 可空，前端逻辑已有原片回退 |
| 迁移风险 | 单迁移、新增可空列；同步 `test_migrations.py` head；按脚本跑 full | 迁移可回退；旧数据兼容（空值回退原行为） |
| Agent 幻觉/越权/费用 | 只读工具 + 引用校验 + 并发/轮次/时间/费用限额；写入仅保存洞察 | 功能可关闭（按权限点/配置）；不影响现有一次性洞察接口 |
| 词表映射错误导致框架草稿不可用 | T4.3 开工前定映射；草稿只带确定字段，标签由人工确认 | 不落工单，仅草稿；不覆盖已有框架 |

## 六、每阶段交付物清单

- **Phase 0**：`/studio` 可达性结论 + 三帧参数与模板兼容结论（写入 PR/issue 或本评估文档附注）。
- **Phase 1**：`pipeline.py`、`llm_settings.py`、`builtin.py` 改动 + 测试更新；变更说明（默认字段、警告文本、兼容口径）。
- **Phase 2**：`service.py`、`schema.py`、`models.py`、迁移文件、`worker.py`、前端 `ReportReviseModal.tsx`/`ItemDetailPage.tsx` + 测试；迁移 head 断言更新。
- **Phase 3**：`compare.py`、`insights.py`（或新 agent 模块）、`api/src/infra/llm` 改动、新表迁移、契约四件套、前端 `ComparePage.tsx`/`InsightPage.tsx` + 测试。
- **Phase 4**：`/studio` 处置（复制提示词）、链接解析接口与前端入口、框架草稿接口与入口 + 测试。
- **C4 追加**：`apps/creative/capture-extension/`、`teardown/capture*.py`/`uploads.py`、迁移 `e6f1a9c3d7b2`、`CaptureDevicesModal.tsx`、契约与测试、扩展 README。

## 七、后续立项（不在本计划）

- C4 插件式采集 + 设备配对：**已按用户追加决策实施**（见 Phase 4 追加与第九节部署记录）
- C6 投放批次口径（按消耗/曝光分析拆解时再做）
- C7 上传直传 OSS 分片/断点（大文件成为瓶颈时再做）

## 八、后续待办登记（2026-12-23 用户确认后置，勿遗）

- **TD-B3 · `/studio` 跨应用跳转（T4.1 后续）**：当前主按钮为「复制提示词」不跳转；待确认工作台访问地址/网关映射后，改跨应用或同源跳转并携带 `teardownPrefill`；落点 `ScriptModal.tsx`、`apps/workbench/studio/src/pages/studio/StudioPage.tsx`、部署网关；对应 `docs/TODO.md` 的 TD-B3 行。
- **来源包未搬候选（混剪 / 拆解）**：2026-12-24 复核后的完整清单见 `docs/MIXCUT_TEARDOWN_UNPORTED_2026-12-24.md`（拆解 C6/C7/自动下载/TD-B3 残余 + 剪辑侧审片前置、配乐、字幕高级处理、TK 翻译配音等）；后续问混剪/拆解待办时一并参考。

---

## 九、部署记录（2026-12-23）

- **创意服务（局域网 `192.168.77.47:8080`，`/home/yufan_studio/yufan/app`）**：已更新 main 代码与 `apps/creative/studio/dist`，执行 `alembic upgrade head` 到 `e6f1a9c3d7b2`，重启 `yufan-creative.service` 并确认 `/api/v1/health` 200、`/api/v1/teardown/capture/me` 返回 401（接口存在）。部署前备份：`/home/yufan_studio/yufan/backups/pre-c4-20261223-101052.tar.gz`、`pre-c4-db-20261223-101052.dump`。
- **公网入口**：`https://8.148.228.101`（ECS 443 nginx；同时 HTTP 80 也可用）。ECS 443 原整站转发给唐老师拆片工作台（`127.0.0.1:18397`），已在 nginx 443 站点为创意路径（`/teardown`、`/mixcut`、`/yyt`、`/ops`、`/llm`、`/asr`、`/login`、`/api/v1/`、`/assets/`、`/fonts/`、`/favicon.svg`、`/login-silk.jpg`）增加转发到 frps 创意入口 `127.0.0.1:6080`，其余路径保持原样；`nginx -t` 通过并 reload，备份 `/root/tang-studio.conf.bak-20261223-185116`。
- **扩展**：当前分发包已按 `https://8.148.228.101` 构建；旧版本（指向 `http://192.168.77.47:8080` 或旧 HTTP 公网地址）需重新加载最新 `dist/capture-extension`。HTTPS 与 HTTP 为不同站点来源，首次在 HTTPS 入口需重新登录创意库。
- **C8 / TD-B2（2026-12-23 22:54）**：已部署到局域网创意服务（`/home/yufan_studio/yufan/app`，代码至 `87c803b0`），迁移 `alembic upgrade head` 从 `e6f1a9c3d7b2` 推进到 `f3a7c2b9e6d1 (head)`；更新 `apps/creative/studio/dist` 并重启 `yufan-creative.service`；验证 `/api/v1/health` 200、`/api/v1/teardown/capture/me` 401、`POST /api/v1/teardown/reports/nope/retry-failed-shots` 401，新前端产物含「补跑失败镜头」（`ItemDetailPage-w-RMEBva.js`）。服务器无 workbench 目录，未部署工作台前端。部署前备份：`/home/yufan_studio/yufan/backups/pre-c8-20261223-225428.tar.gz`、`pre-c8-db-20261223-225428.dump`（另有 22:53 一次同内容备份 `pre-c8-20261223-225346` / `pre-c8-db-20261223-225346`）。
