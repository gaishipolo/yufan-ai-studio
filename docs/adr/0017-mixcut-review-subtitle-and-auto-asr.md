# ADR-0017：无字幕审片、通过后烧录字幕与识别文本审片可编辑（含自动转写免手动准备）

- 状态：**已接受**（2026-12-15，用户拍板方案 B、编辑权限、审片视频边界）
- 实现状态：**已实现**（T0–T7，2026-12-15；仅工作区，待独立验收 / 提交）
- 领域：混剪工作台 · 审片 / 字幕 / 渲染
- 关联：
  - **修订 ADR-0016 D7**（渲染时按 cut 生成 SRT 并烧录 → 审片渲染不烧、存 cues、通过后 final 烧录）及 D6 的 final 分支；
  - **修订 ADR-0011**（reviewer 视频可见边界改为「目标 cut 的 `pending_review`」）；
  - 沿用 ADR-0006（字幕烧录 / 列表剥离）、ADR-0009/0010（ASR 缓存与 prepare；自动转写仍复用）、
    ADR-0004/0005（时间轴不变）、ADR-0012（并发守卫：cut 行锁 / FOR UPDATE）、ADR-0015（不新增权限复核）；
  - 任务 20261215-mixcut-subtitle-review-edit；实施计划 `.scratch/agent-reports/20261215-mixcut-subtitle-review-edit-plan.md`

## 背景

ADR-0016 的自动字幕在**审片渲染**时就把 SRT 烧进成片：审片人看到的已经是带字幕的视频，误识别无法修正；
同时审片视频可见边界按整单 `order.status == pending_review`，多 cut 混合态（一条已通过进入后续处理）时
审片人看不到其它待审 cut。另外手动「准备语音转写」面板增加了操作步骤。

用户 2026-12-15 拍板：
1. 烧录方式采用**方案 B**：审片成片不带字幕；审片人在审片页逐句修改识别文本（时间点固定），
   通过后对审片成片做**二次编码烧录字幕**（视频 `libx264`，音频 `-c:a copy`）并入库；
2. 字幕文本编辑权限 = 审片人（被指派或 `mixcut:order:read:any`，且持 `mixcut:review`）或工单 owner；
   **审批（通过/驳回）仍仅审片人**；
3. 审片视频可见边界放宽：被指派且持 `mixcut:review` 的审片人，只要**目标 cut 为 `pending_review`** 即可看。

## 决策

### D1 两阶段渲染与方案 B

- `review` 渲染（默认阶段）对自动字幕**只计算 cues 不烧字幕**，把 cues 写入 `mixcut_cuts.subtitle_cues`；
- `final` 渲染读取审片成片（最新 `succeeded` 的 `kind=review` render 的 `temp_key`）+ `cut.subtitle_cues`
  （编辑后的文本）→ 二次编码压字幕：`-c:v libx264 -preset veryfast -crf 18 -pix_fmt yuv420p -c:a copy
  -movflags +faststart`（`render_plan.build_burn_command` 新增；`build_command` 不动）；
- 选方案 B（非整条重渲方案 A）：只需对审片成片再编码一遍，素材解码/选材/转场不重跑，音频直接 copy。

### D2 `mixcut_renders.kind`（`review` 默认 / `final`）与异步通过

- 新增 `kind` 列：`review` = 审片成片；`final` = 通过后烧录字幕的终片；复用 `queued/rendering`，
  **不新增 cut 状态 / order phase**；
- approve 异步分支：建 `kind=final` render（attempt=next）+ `cut.status=queued` + `order.status=rendering`；
  不 ingest、不删审片 temp；commit 后入队 `mixcut.render`；
- 选 R1（render.kind）而不是新 cut 状态：复用现有状态机 / 队列 / 计数 / 前端轮询；
  `MixcutRenderOut.kind` 暴露给前端显示「正在烧录字幕」。

### D3 文本落 cut 级

- `mixcut_cuts` 增：`subtitle_cues`（JSON NULL）、`subtitle_version`（INT NOT NULL DEFAULT 0）、
  `subtitle_edited_by`（VARCHAR(32) NOT NULL DEFAULT ''）、`subtitle_edited_at`（TIMESTAMPTZ NULL）；
  单迁移 `b8f3c1d2e4a5`，`down_revision = a7d2e5f9c1b3`；无回填；
- 落 cut 而不是 order/config：字幕与单条成片同生命周期（`update_draft` 删 cut 自动清、`_remake_cut` 显式清），
  每条 cut 的编辑文本独立；`MixcutOrderOut` 不返回 cues。

### D4 字幕文本接口

- `GET /mixcut/cuts/{cut_id}/subtitle`：返回 `cutId / orderId / mode(auto|manual|none) / editable / version /
  editedBy / editedAt / cues[{startSec,endSec,text}]`；
- `PATCH /mixcut/cuts/{cut_id}/subtitle`：只接受 `{expectedVersion, texts[]}`（`extra="forbid"`，传
  `cues/start/end` 等未知键 → 422）；`texts` 必须与 cues 等长（不等 400 `BadRequest`）、每条 ≤200 字符
  （422）、允许空串、服务端 strip；
- 仅 `cut.status == pending_review` 且 `subtitle_cues IS NOT NULL` 可改（否则 409 `MixcutOrderState`）；
  `expectedVersion != subtitle_version` → 409（含「刷新」文案）；成功 `version += 1`、写
  `edited_by / edited_at`、审计 `mixcut.subtitle.edit`；时间 `start/end` 逐位原样保留；
- 读任意状态可只读，编辑仅待审。

### D5 权限矩阵

- 路由门复用既有 `MixcutOrderVideoAccessDep`（any-of `mixcut:order:read` / `mixcut:order:read:any` /
  `mixcut:review`），不新增权限码；
- 服务层 `_can_manage_cut_subtitle(order, actor)` = owner OR `mixcut:order:read:any` OR
  （`order.reviewer_id == actor.id` 且持 `mixcut:review`）；owner 无 `mixcut:review` 也可编辑；
- 审批仍仅 `MixcutReviewDep`（owner 不因编辑权获得审批权）。

### D6 审片视频可见边界

- `_require_video_access(order, actor)`：owner / `mixcut:order:read:any` 不变；reviewer 当
  `order.reviewer_id == actor.id` + `mixcut:review` 时可看该工单全部成片；
  （2026-12-18 修订：原「**`cut.status == pending_review`**」限制取消，通过后的成片可回看，见 ADR-0011）；
- `video_key_for_cut` / `video_key` 仍做 render→cut→order 一致性检查；`cuts/{id}/video` 对已通过成片读资产库存档。

### D7 通过分支

- auto 且 `subtitle_cues` 非 NULL 且存在非空文本 → 异步 final（D2）；
- manual / cues NULL（旧待审 auto 单）/ cues 全空或全空白 → 原同步入库（旧行为不变）。

### D8 final 渲染与幂等入库

- final 读最新 `succeeded` 且 `kind=review` 的 render 的 `temp_key` 作输入；`subtitle_cues` 中空文本句跳过；
  **全部为空 → 不烧，直接把审片 temp 入库**；
- `source_key = f"mixcut:{order_id}:{cut_id}:final"`（稳定幂等；入库成功但提交/崩溃后重试不产生第二条资产）；
- 成功后清 review/final 两个 temp、`render.library_asset_id` 落 final render、`cut=approved`、
  `finish_order_if_done`；失败（ffmpeg/入库）→ `render.error_code="FINALIZE_FAILED"` + cut/order failed，
  **保留审片 temp 供重试**；
- `ingest_cut_video` / `finish_order_if_done` 抽到 `modules/mixcut/lifecycle.py` 复用
  `core.ports.library_ingest`（同步分支 `source_suffix=render.id` 保持原 `source_key`）。

### D9 重试 / 重做 / 取消 / 恢复

- `retry_cut` 按最新 render 的 `kind` 重排（final 失败 → 重排 final 并保留 cues；review 失败 → 重排 review）；
- `_remake_cut` 清空 cues / version / edited 字段并排 `kind=review`；
- `cancel` 现有逻辑覆盖（删所有 temp、discard queued/rendering、active cut → discarded）；
- `_discard_cut` 仅在无其它 `queued/rendering` cut 时把整单置 `pending_review`（多 cut 混合态保持 rendering）；
- `recover_interrupted_renders` 覆盖 `kind=final`（置 failed → retry 按 latest kind=final）。

### D10 GC 豁免

- `reclaim_temp_renders` 不按 24h 清：`kind=review` 且属于「待审 cut」或「最终阶段 cut（最新 render 为
  final 且 cut 为 queued/rendering/failed）」的 temp，**最长 7 天**（`_REVIEW_TEMP_TTL`）；
- 其它仍 24h 清；超过 7 天照旧清并导致后续通过失败（文档写明）。
- 现有 GC 测试（不存在的 cut）不受影响。

### D11 隐藏转写面板

- 移除 `MixcutVoiceoverPanel` 的渲染与组件；`CustomOrderPanel` / `EditDraftModal` 在「需要 ASR + 已选产品 +
  `estimate` 已返回且未就绪」时自动 `preparation.run(false)`，**同一 poolSignature 只自动触发一次**
  （失败后不自动重试，给失败 `Notice` + 「重试」按钮，`failed>0` 用 `run(true)`）；
- `开始生成` 继续等待 ready → re-estimate → 提交；`EditDraftModal` 自动触发使保存不再被缺口死锁；
- 端点 / 权限 / 契约不变（`voiceover-prepare` 保留）。

### D12 契约变化

- 新 `GET/PATCH /mixcut/cuts/{cut_id}/subtitle`（新 schema `MixcutCutSubtitleOut` / `MixcutCutSubtitleCueOut` /
  `MixcutCutSubtitleUpdateIn`）、`MixcutRenderOut.kind` 新字段；`permissions.ts` 无变化；
- 四份生成物 + `docs/MOCK_COVERAGE.md` + `studio/src/modules/mixcut/mock.ts` 同批同步（T6）。

## 与既有 ADR 的关系

- **ADR-0016**：修订 D7（字幕从「审片渲染时烧录」改为「审片渲染不烧、存 cues；通过后 final 烧录」）；
  D6 的缺转写 fail-closed 继续有效（final 分支同样缺转写即失败）；其余决策（mode、pins、池过滤等）不变。
- **ADR-0011**：修订 reviewer 视频可见边界（按 cut 的 `pending_review`，多 cut 混合态仍可看其它待审 cut）；
  owner / read:any 不变。
- **ADR-0006**：字幕样式、列表剥离正文、配置存法不变；`manual` 旧工单仍走原同步入库。
- **ADR-0009/0010**：自动字幕继续复用同一 ASR 缓存与 prepare 端点，不改口播判重语义。
- **ADR-0004/0005**：时间轴与倍速/音量/转场语义不变。
- **ADR-0012**：编辑走 cut 行锁 + `subtitle_version` 乐观锁；审片/批量通过沿用 cut 行锁与状态复核。
- **ADR-0015**：不新增提交 / 重试 / 重做时的权限复核。

## 不采纳

| 备选 | 不采纳理由 |
|---|---|
| 新增 cut 状态 / order phase | 状态机、队列、计数、前端都要跟着改；`render.kind` 足够表达「正在烧录字幕」 |
| 整条重渲（方案 A） | 重新解码/选材/转场成本高；方案 B 仅对审片成片二次编码，音频 copy |
| 建单时预存 SRT | 选材与渲染参数渲染时才确定，且编辑文本发生在审片后 |
| 词级时间轴 | 需换 `model_version` 重转写，留后续 |
| 允许改时间 / 增删行 | 只改文字即可修正误识别；时间点固定避免与画面不同步 |
| 字幕样式配置 | 固定 `SUBTITLE_STYLE`，首版不做 |
| owner 可审批 | 审批仍仅审片人；编辑权不改变审批语义 |
| 新权限码 / 错误码体系 | 复用 `MixcutOrderState` 409 / `BadRequest` 400 / `MixcutOrderForbidden` 403；final 失败用 `FINALIZE_FAILED` 字符串 |
| 旧数据回填 | 旧 `pending_review` auto 单（`subtitle_cues=NULL`）与 manual 走原同步入库，不需回填 |

## 后果 / 风险与回滚

- 二次编码画质：一次 libx264 再编码（CRF 18，veryfast）；用户已接受；音频 `-c:a copy` 无再编码。
- 通过变异步：`POST /cuts/{id}/review approve` 对 auto+cues 不再立即 approved / 入库；订单短暂为
  `rendering`，前端以 `render.kind == final` 显示「正在烧录字幕…」。
- 多 cut 混合态：一条 finalizing 时订单为 rendering；审片人仍可按 cut 的 `pending_review` 看其它待审视频（D6）。
- GC 7 天：待审 / 待烧录的 review temp 超过 7 天会被清，之后通过会失败（「审片成片不可用 / 请重做」）；文档写明。
- final 失败 → `FINALIZE_FAILED`，保留审片 temp，owner 重试按 latest kind=final 重排（保留编辑文本）；
  入库幂等由稳定 `source_key` 保证。
- 并发：编辑与编辑以 `subtitle_version` 乐观锁 + cut 行锁串行；审批/批量沿用 ADR-0012 的 cut 行锁与状态复核。
- **回滚**：无数据回填；迁移 `downgrade` 删除新增列（`kind` 默认 review）。回滚代码后新列被忽略；
  `final` render 行对旧代码是普通 render，回滚前应先停止新流程并清理在途 final 渲染（或取消相关工单）；
  建议前后端 / worker 同批回退。`subtitle_cues/version` 留在表里无害（旧代码忽略）。
