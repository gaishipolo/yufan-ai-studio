# ADR-0018：模板封装「截帧换元素」与帧候选批次

- 状态：**已实现（待独立验收）**（2026-12-16；仅工作区，未提交/未推送/未部署）
- 领域：模板封装 · 模板库 · 任务帧参考 · 生图内部作业
- 关联：
  - 实施计划 `.scratch/agent-reports/20261216-template-frame-swap-plan.md`（任务 20261216-template-frame-swap，B1–B5）；
  - 细化契约见 `docs/TEMPLATE_SPEC.md` §4.1 / §4.2 / §6.4 / §8.1 / §12.28–34 与 `docs/TEMPLATE_LIBRARY_V2.md` §10；
  - 沿用既有约定：业务模块不互相 import、跨模块走 `core/ports/*`（`api/ports.py::PORT_CATALOG` 登记 + fail-closed）；
    契约四份由 `export-openapi` 生成；模板库使用者不新增权限码；候选不落素材库。

## 背景

模板封装需要支持「固定参考视频的某一帧里，把某个元素换成用户参考图里的内容」：

- 作者在封装页播放/暂停固定参考视频截帧，指定每帧替换哪个用户参考图槽、写帧提示词；
- 使用者填完参考素材后，为每个帧槽生成多张候选新帧（= 原视频帧图 + 目标参考图 → 生图模型），
  从中每帧选 1 张，再提交视频生成任务；最终参考 = 库内全部原参考 + 选中的新帧；
- 用户已拍板口径：**保留全部原参考（A）**；**作者选题图模型 + 3–5 张候选（A）**；
  **后端候选批次且不落素材库、模板库用户无需 `image:create`（B）**；**最多 3 帧**；
  不做真实模型效果预试点（上线后真实验证）；不做 mask/局部重绘（现有模型无此参数）。

## 决策

### D1 帧插槽采用 F3：带 `frame` 元数据的必填图片用户槽

- 不新增 `SlotType`，不新建独立表：`InputSlot.frame: FrameSpec | None`
  （`{videoSlotKey, timeSec, targetSlotKey, prompt}`，JSON 键同形），`frame != null` 即帧槽。
- 帧槽自身约束：`type=image`、`binding=user`、`ref_mode=mixed`、`min=1`、`max=1`、无 `group`、
  无 `filled_text`/`empty_text`；最多 **3** 个（`MAX_FRAME_SLOTS`），前端保存时自动追加在 `slots` 末尾
  （按帧创建顺序；编译编号不依赖 position，只按帧槽顺序追加，见 D3）。
- 跨槽位约束（`core/template_spec/rules.py::_validate_frame_refs`）：
  - `videoSlotKey` 必须是 `video` + `binding=fixed` + 带 `assetId` 的非帧槽（不支持非固定视频/多视频）；
  - `targetSlotKey` 必须是 `image` + `binding=user` 的非帧槽；同一目标可被多帧共用；
  - 被任何帧引用的目标槽必须 `min=1`（强制必填）；前端加帧时自动设为必填，移除最后一帧**不自动还原**；
  - `timeSec` 为 ≥0 的有限数字（已知视频时长时 ≤ 时长 +0.05s）；`prompt` 非空且 ≤500 字。
- 帧槽豁免「用户图片/视频槽必须圈候选标签」的发布闸门（候选来自截帧 + 目标槽素材），
  但仍沿用「必填槽必须在提示词正文被引用」（§12.24）—— 不引用就发布失败。
- 选择 F3 而不是独立帧定义/新槽位类型：复用既有 compile、必填、引用、容量、发布快照与前端草稿/指纹逻辑；
  老草稿缺键回退 `frame=null`。

### D2 模板级配置与发布闸门

- `TemplateSpec` / `TemplateSpecIn` / 版本快照新增 `frameCandidateCount`（3–5，默认 3）与
  `frameImageModel`（≤80，默认空串）；两者与槽位 `frame` 一起进草稿/发布指纹与发布快照。
- 发布/预检闸门（`spec_gate.py`）：
  - `_check_frame_config`：含帧模板必须选一个公共可用的 image 模型作为 `frameImageModel`，且
    `maxReferences >= 2`（原帧图 + 目标参考图）；模板的有效模型（`model` 与 `allowedModels`）必须全是视频模型；
  - `_check_frame_times`：已知固定视频时长时，`timeSec` 不得超出（+0.05s 容差）；时长未知跳过。

### D3 编译：库参考之后的编号、`frameSelections` 与 `frameReferenceIds`

- `SpecCompileIn` 新增 `frameSelections: dict[str,str]`（帧槽 key → 候选 id）；`SpecCompileOut` 新增
  `frameReferenceIds: list[str]`。
- 服务端经 `frame-candidates` 端口校验每个候选：存在、属于当前使用者、属于当前模板 key+版本、
  `frameSlotKey` 匹配、`status=succeeded`、批次未过期/未丢弃、候选未过期；`frameSelections` 必须覆盖所有
  帧槽且无未知 key（否则 400/403，不静默替换）。
- 编号规则（`compile.py`）：帧槽不进库内 `counter`；先算完 `mixed_ids` 与 `attachment_ids`（音频等附件也占用
  `referenceLibraryIds` 位置），再取 `base = len(mixed_ids) + len(attachment_ids)`，帧槽按顺序展开为
  `{{Mixed base+i}}`。总参考数 = `mixed + attachment + frames` ≤ `MAX_SLOT_REFS`(10)；
  任务受理时还要过模型 `maxReferences` / 参考图张数与体积上限（帧按合成 `LibraryAssetRef` 计入）。
- 出参拆分：`referenceLibraryIds` = mixed + attachment；`frameReferenceIds` = 帧槽按顺序。
  最终任务参考顺序 = `referenceLibraryIds` → `frameReferenceIds`，与提示词里 `{{Mixed N}}` 一一对应。
- 随机档与含帧模板冲突：`useRandomPrompt=true` 时 `_check_random_request` 直接 400
  「含帧插槽的模板不支持随机档」；前端同步置灰随机档并写明原因。

### D4 候选批次：独立表、不落素材库、状态机与回收

- 新表（迁移 `c4e8b2a6f9d1`）：`template_frame_batches`（owner/spec_key/spec_version/status/image_model/
  candidate_count/inputs_json/selections_json/error/时间戳/expires_at）与
  `template_frame_candidates`（batch_id/frame_slot_key/frame_index/candidate_index/status/image_job_id/
  storage_key/mime/size/宽高/error/attempts；唯一 `(batch_id, frame_slot_key, candidate_index)`）。
- `inputs_json` 冻结创建时的目标素材与帧源 storage key、`imageParams` 等，使重试/恢复不受用户改选或模板改版影响。
- 批次状态机：`queued → running → {succeeded | partial | failed} → {expired | discarded}`；
  `partial` = 每帧至少 1 张成功但有失败候选；`failed` = 任一帧无成功候选或抽帧/提交失败；
  `failed/partial` 可重试（只重提 failed 候选，attempts+1，上限 `template_frame_max_retries=3`）。
- API（`frame_router.py`，前缀 `/template-specs`，全部沿用 `template_pack:read` + 模板可见性 + 批次 owner）：
  `POST /{key}/frame-batches`、`GET /{key}/frame-batches?version=`、`GET /{key}/frame-batches/{id}`、
  `POST …/{id}/select`、`POST …/{id}/retry`、`DELETE …/{id}`、`GET …/{id}/candidates/{cid}/image`；
  写接口挂 `rate_limit("template_pack.frame_batch")`。
- 创建批次时服务端校验：模板含帧、每个目标槽恰好 1 张 active/可读 image、固定视频可读且有 storage key、
  时间点不超时长、`frameImageModel` 可用；同一账号活跃批次（queued/running）达上限（默认 2）→ 429。
- 候选提示词固定包装：`{{Mixed 1}}` 原视频帧 + `{{Mixed 2}}` 替换元素参考图，保持构图/风格/光影，仅按作者
  `prompt` 替换；生图参数按原视频宽高比选 image 模型最接近档位。
- Worker/周期（`frame_worker.py`）：`template_pack.frame_batch` 队列 handler 抽帧并提交候选生图；
  `template_pack.frame_batch.reconcile`（每 5s 轮询作业、回填候选、汇总终态、单候选超时 `600s` 判失败）；
  `template_pack.frame_batch.reclaim`（每 900s、leader-only：过期批次 `TTL=86400s` 删 blob 并标 `expired`，
  保留行与 `image_jobs` 供审计/用量）。丢弃批次同步删候选/截帧/生图产物 blob。
- 抽帧共享 `infra.media_probe.extract_frame`（teardown 的关键帧抽取复用它）；库侧新增
  `GET /library/assets/{asset_id}/frame?timeSec=`（`library:read` + 资产可读性，视频专用，返回 `image/jpeg`，
  越界/非视频 400、回收站 404，`Cache-Control: private, max-age=300`，挂 `rate_limit("library.frame")`），
  作者截帧预览与模板库帧源预览共用。

### D5 内部生图作业：`image_jobs.purpose='frame_candidate'`

- 复用 `modules/image` 的模型校验/通道/落盘/计费/用量/重试；`ImageJob` 增 `purpose`（默认 `user`）。
- 出口差异：`archive_request` 对非 `user` 返回 None（不产生 library 资产/草稿箱）；`list_jobs` /
  `delete_jobs` / `retry` 只认 `purpose='user'`（不出现在 `/generations/image` 历史）；
  `read_template_counts`（模板使用次数）只计 `purpose='user'`；用量看板与计费**不过滤**，按真实 image 模型记账。
- 选内部作业而不是把候选直接落库为资产：不要求使用者具备 `library:create`/`image:create`，不污染素材库/草稿箱，
  不需要为候选登记库引用保护；批次丢弃即可整体清理。

### D6 两个新跨模块端口（fail-closed）

- `frame-image-generation`（`core/ports/frame_image_generation.py`，`modules/image` 的
  `InternalImageGeneration` 注册）：`submit` / `status` / `purge_output`；未注册时批次 worker 标 failed
  「生图能力未装配」，调用方 503；`template_pack` 不 import `modules/image`。
- `frame-candidates`（`core/ports/frame_candidates.py`，`modules/template_pack` 的
  `SpecFrameReferenceResolver` 注册）：按 id 批量返回候选归属/版本/槽位/状态/过期/存储信息；未注册时
  带 `frameSelections`/`frameReferenceIds` 的 compile 与任务返回 503，不静默丢参考帧。
- 两者登记进 `api/ports.py::PORT_CATALOG`，有 `test_architecture` / `test_assembly` 守卫。

### D7 任务帧参考：`frameReferenceIds` + 受理时快照

- `CreateTaskIn` 增 `frame_reference_ids`（`max_length=3`，JSON `frameReferenceIds`）；任务受理时校验
  候选归属当前用户、模板 key/版本与请求一致、成功、批次未过期/丢弃、候选未过期、storage key 非空。
- 受理时把每个候选字节复制到任务自有 key `task-frames/{task_id}/{i}{suffix}`，把条目
  `[{id, key, kind:"image", name, mime}]` 写入 `video_tasks.frame_refs_json`（迁移 `c4e8b2a6f9d1`）。
  批次过期/回收/候选 blob 删除不影响已受理任务与重试；复制失败直接 400 且清理半截 key，不留任务行。
- `VideoTaskStore.load`：先解析库参考（`reference_library_ids`），再把帧快照追加到
  `params["referenceKeys"]` 与 `reference_urls`；`frame_refs_json` 坏 JSON 或缺少 key 直接
  `BadRequest("参考帧素材已不可用…")` 整条拒绝（编号错位不能静默发生）。
- 不影响旧任务：无 `frameReferenceIds` 时 `frame_refs_json=""`，请求指纹与加载行为不变。
- 删除任务（批量删除含派生任务）时清理该任务 `frame_refs_json` 中 `task-frames/` 前缀的快照 blob；
  受理失败/幂等竞争/在途上限淘汰时已清本次复制 key；候选原始 blob 由批次管理，不随任务删除。

### D8 前端

- 封装页（B3）：`FrameSwapModal`（播放/暂停参考视频、首帧/尾帧/当前帧截帧、每帧目标槽与提示词、候选数与
  生图模型、最多 3 帧）、`frameSwap.ts` 纯校验；`specDraft.ts`/`draftOps.ts` 支持帧槽草稿与
  `replaceFrames` 操作（目标槽自动必填、不自动还原；改/删帧同步清理提示词引用与槽位文案）；
  `SlotCard` 只读摘要 + 固定视频槽入口；`libraryApi.frame`。
- 模板库（B4）：`FrameSlotPanel`（源帧预览、目标槽名、帧提示词、前置禁用说明、确认框展示
  N 帧 × M 张 = 总生图次数与模型、「不影响个人素材库」、3s 轮询、候选单选与服务端同步失败不阻断本地选择、
  重试失败项/重新生成/丢弃/过期提示）、`frameBatches.ts` 纯函数（`sessionStorage` key
  `frame-batch:{specKey}:{version}:{frameSignature}`、恢复、状态推导、缺失校验）；
  `fillPlan.ts` 把帧槽从 `slotValues` 分离，产出 `frameSelections` / 帧确认行；
  `SpecLibrary` 模板/版本作用域下恢复选择、禁用随机档、提交拦截与 `compile`/`toTaskPayload` 透传
  `frameReferenceIds`；无帧模板不渲染帧面板、compile/submit 不带帧字段。
- 契约与 mock：`frameReferenceIds` 等进入四份生成物（`openapi.json` / `API.md` / `schema.ts` /
  `permissions.ts` 无新权限码）；`templates.mock.ts` 增帧批次接口与字段，`catalog.mock.ts` 增
  `/library/assets/{id}/frame` 占位返回，`docs/MOCK_COVERAGE.md` 同步。

### D9 迁移与兼容

- `b1f3a7c9d2e4`（down_revision `9e4b7c2f1a6d`）：`template_spec_slots.frame` JSON NULL；
  `template_spec_versions.frame_candidate_count INT NOT NULL`（默认 3）与 `frame_image_model VARCHAR(80)`
  （默认空串，建列后去 server default，约束回到应用层）。
- `c4e8b2a6f9d1`（down_revision `b1f3a7c9d2e4`）：两张帧批次/候选表 + 索引；
  `video_tasks.frame_refs_json TEXT NOT NULL default ''`；`image_jobs.purpose VARCHAR(24) NOT NULL default 'user'`。
- 老数据全部取默认值 = 无帧配置/普通生图/无帧任务，行为不变；两批迁移均需 PG 与 SQLite 往返验证。

## 考虑过但未采用

- **候选帧写入素材库/草稿箱**：会要求模板库使用者具备 library 写权限，污染个人素材库与生图历史，
  并需要为候选登记库引用保护/删除拦截；改用内部生图作业 + 批次表，任务受理时复制快照。
- **新建槽位类型或顶层 `frames[]` 定义（F1/F2）**：会复制一套 compile/编号/必填/引用/草稿/指纹规则；
  F3 复用既有 `image` user mixed 槽位语义。
- **帧候选进任务时引用候选 blob 而不是复制快照**：批次 24h 过期或丢弃后任务加载/重试会断；改为受理时
  复制到 `task-frames/`。
- **前端计算帧编号或由前端直接调生图接口**：编号规则必须只有后端一处；候选批次需要归属/过期/计费/重试
  与限流的服务端约束，且使用者不应需要 image 写权限。
- **支持随机档**：随机档会改写可选槽位兜底文案，而帧候选选择不能被丢弃/重排；直接拒绝并让前端置灰说明。
- **支持 mask/局部重绘**：现有模型无该参数，且用户已确认不做。

## 回滚

- 代码回滚：B1–B4 改动均未提交，回滚工作区即可；老请求/老模板因默认值保持旧行为。
- 数据库回滚：`alembic downgrade 9e4b7c2f1a6d` 会依次撤销 `c4e8b2a6f9d1`（删两张帧表、`video_tasks.frame_refs_json`、
  `image_jobs.purpose`）与 `b1f3a7c9d2e4`（删帧配置列），**丢弃帧批次/快照与已有帧配置数据**；已上传的
  `task-frames/`、`template-frames/` 对象留在存储，需要另行清理。
- 契约回滚：回滚生成物 `openapi.json` / `API.md` / `schema.ts` / `permissions.ts` 并重导。

## 验证与已知边界

- 后端：`tests/test_template_frame_compile.py`、`test_template_frame_batches.py`、`test_task_frame_references.py`、
  `test_image_internal_jobs.py`、`test_library_frame.py`、`test_media_probe.py` 及既有 spec/task/image/library 套件；
  fail-if-reverted 探针覆盖目标槽必填、帧编号（含 audio attachment）、tag 豁免、内部作业出口/列表过滤、
  候选归属/过期、加载合并、受理快照、模型目录校验、库资产引用检查；迁移 SQLite/PG 往返。
- 前端：`template-specs`、`template-library`、`entities/template-spec`、`entities/image`、
  `generation-form` 与 mock coverage 测试；`frameSwap` / `FrameSwapModal` / `FrameSlotPanel` / `frameBatches` /
  `fillPlan` / `SpecLibrary` 用例；探针覆盖提交拦截、`frameSelections` 负载、`frameReferenceIds` 透传、
  目标槽前置条件。
- 已知边界：不做真实模型效果试点（用户接受上线后真实验证）；候选批次仅 owner 可用（不共享）；
  帧来源仅固定参考视频；不支持 mask；`docs/USER_MANUAL.md` 不提交（gitignore）。
