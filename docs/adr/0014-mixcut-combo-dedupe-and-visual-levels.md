# ADR-0014：混剪组合唯一去重与视觉扰动六档

- 状态：**已接受**（2026-12-14，用户确认语义：组合唯一 + 单成片同区间 + cap 0 不限 + 视觉六档）
- 实现状态：T1–T3 后端与 T4 前端已实现（2026-12-14）；**仅工作区代码，未提交、未部署、未执行生产迁移**
- 领域：混剪工作台 · 素材去重 / 视觉扰动
- 关联：取代 ADR-0008 的 A（同单重合率）与 B（画面扰动开关）；口播去重仍见 ADR-0009/0010；
  渲染/时长/字幕依据见 ADR-0004/0005/0006；并发与 409 状态依据见 ADR-0012

## 背景

ADR-0008 的 A 维度用「新成片与任一条已生成成片的源区间重合比例」限制选材（六档
`dedupe.overlap`），B 维度用一个 `dedupe.visual` 布尔给每条成片加全强度扰动。实际使用
暴露两个问题：

1. **A 过度限制**：只要素材被用过一次，后续成片即使组合不同也可能被重合率挡住；
   用户真正要防的是「同一工单里两条成片的素材集合完全一样」，而不是任意区间重叠。
2. **B 只有开/关**：开关只有全强度（放大 7–10%、旋转 0.3–0.6°、调色、提速 2–3%），
   无法按素材/题材选择更轻微的处理；前端也把 B 与 A 混在「素材去重」里表达不清。

2026-12-14 用户确认新语义：**组合唯一 + 同一成片内同素材同区间禁止 + 同一素材次数
默认不限 + 视觉扰动六档（无/最弱/弱/中/强/最强）**。

## 决策

### 1. 组合唯一（工单级）

- 一条成片的「组合」= 其 picks 的 **assetId 集合**（排序去重，重复出现只算一次）。
  签名：`sha256("|".join(sorted(set(assetIds))))`，64 hex。
- 同一工单内两条未废弃（`status != 'discarded'`）成片的集合签名不能相同；顺序、
  段位、重复出现都不改变集合语义。
- 落库：`mixcut_cuts.combo_signature`（String(64), nullable）+ 部分唯一索引
  `uq_mixcut_cuts_order_combo (order_id, combo_signature)`，条件
  `combo_signature IS NOT NULL AND status != 'discarded'`（SQLite/PG 同条件）。
- **旧 cuts 不回填**：历史工单可能已有重复集合，回填会撞唯一索引；旧行保持 NULL，
  生成时从 `prior_picks` 现场计算签名参与比较，DB 索引只兜新行。
- 并发兜底：create/update/remake 提交前的 `IntegrityError` 翻译为既有 409
  `MixcutInsufficientAssets`（40995），`details.reason` 说明组合重复；不回 500，
  不新增错误码。

### 2. 同一成片内同素材同区间

- 允许同一 assetId 出现在一条成片的不同段（例如前段与后段都抽到同一原片），但
  **完全相同的源区间**不能出现两次：
  - 整段原片（无片段时长）复用 → 区间相同 → 禁止；
  - 同 start、不同片段长度 → 区间不同 → 允许（按字面规则）；
  - 同素材不同入点 → 允许，即使区间部分重叠；
  - 时长未知的同素材两次 → 无法证明不同区间，保守禁止。
- DB 约束同步：`mixcut_cut_assets` 唯一约束由 `(cut_id, asset_id)` 改为
  `(cut_id, segment_key)`；同一 cut 的同一段仍只能一条。
- 该检查在应用层完成（DB 不存区间）；与组合唯一、口播去重共用 20 次重选预算。

### 3. 同一素材最多用：0 = 不限

- `MixcutFrameworkLimits.assetMaxUsesPerOrder` 默认 **0**，范围 0–50；0 表示不限，
  1–50 为工单内硬上限。
- 计数口径：按 **pick 次数** 累计（同一素材在一条成片里出现两次算 2 次）。
- 旧配置显式 1 保留，不自动迁移为 0。
- estimate 的段级 `maxCuts`：cap=0 时按请求条数展示（不构成瓶颈）；>0 时为
  「候选数 × 上限」。全局 `maxCuts` 仍由 `_generate` 的组合模拟结果（同 seed、同算法）
  决定，不硬编码理论笛卡尔积。

### 4. 视觉扰动六档

`dedupe.visualLevel`（Literal）：`none / weakest / weak / mid / strong / strongest`，
默认 `none`。按「相对中性幅度」缩放，而不是乘绝对 zoom：

| 档位 | scale | zoom | 旋转 | 调色（brightness/contrast/saturation） | 提速 |
|---|---:|---|---|---|---|
| 无 | 0 | 无 effects | 无 | 无 | 1.0 |
| 最弱 | 0.2 | 1.014–1.020 | 0.06–0.12° | ±0.006 / ±0.006 / ±0.01 | 1.004–1.006 |
| 弱 | 0.4 | 1.028–1.040 | 0.12–0.24° | ±0.012 / ±0.012 / ±0.02 | 1.008–1.012 |
| 中 | 0.6 | 1.042–1.060 | 0.18–0.36° | ±0.018 / ±0.018 / ±0.03 | 1.012–1.018 |
| 强 | 0.8 | 1.056–1.080 | 0.24–0.48° | ±0.024 / ±0.024 / ±0.04 | 1.016–1.024 |
| 最强 | 1.0 | 1.07–1.10 | 0.3–0.6° | ±0.03 / ±0.03 / ±0.05 | 1.02–1.03 |

- `zoom = 1 + U(0.07,0.10) × scale`、`speed = 1 + U(0.02,0.03) × scale`；同一 seed/index
  在不同档位下方向一致、仅幅度按比例缩小，可复现。
- `none`：`_cut_effects_for` 返回 `None`，落库 `effects = NULL`，picks 无倍速
  （`speed = 1.0`），estimate 的时长倍率区间为 `(1.0,)`。
- 非 none：`effects.version = 2`；`speed` 是整体倍率，乘到每段 `segment.speed` 上并
  写入 picks；渲染层只读数值、不读 version，也不再次应用。
- estimate 时长边界按档位收紧：最小用 `1+0.03×scale`、最大用 `1+0.02×scale`
  （并集罩住实际随机倍率）；`none` 为 1.0。
- 生命周期：create / update_draft / remake 按当前档位生成新 effects；
  **retry 复用已落库 effects 与 picks，不重抽**。旧 cut（version=1 或 NULL）原样保留，
  不回填、不迁移。
- 旧字段兼容：显式 `visualLevel` 优先；缺省且旧 `visual=true` → `strongest`；
  `visual=false/缺省` → `none`。旧 `overlap` 保留解析但**不再参与选材**；新前端保存时
  写 `visualLevel`，并把 `visual=false`、`overlap='none'` 一并落盘，避免旧后端歧义。

### 5. 迁移与数据

迁移 `a7d2e5f9c1b3`（父 `f4a1c8d70b29`）：

1. `mixcut_cuts` 加 `combo_signature String(64) nullable`；
2. 建部分唯一索引 `uq_mixcut_cuts_order_combo`（已存在则跳过，重复 upgrade 安全）；
3. `mixcut_cut_assets` 唯一约束 `(cut_id, asset_id)` → `(cut_id, segment_key)`
   （SQLite 用 `batch_alter_table` + 显式 `copy_from`，PG 原生 ALTER）；
4. 无数据回填、无业务默认值变更。

`downgrade()` 删索引与列，但**有意不恢复**旧 `(cut_id, asset_id)` 唯一：新版数据可能
包含同一 cut 同素材不同段的合法行，恢复会失败或拒绝合法数据。要彻底回到旧 schema
需先人工清理重复行、再手工恢复约束。

### 6. 边界

- 不新增权限点、端点或错误码；组合/区间/口播耗尽复用 40995。
- 不做抽帧/镜像/画中画/MD5 等对抗平台检测的手段；不承诺平台不判重。
- 口播去重（C）语义不变，仍由 ADR-0009/0010 管理；与组合/区间共用重选预算。

## 备选与不采纳

| 备选 | 不采纳的理由 |
|---|---|
| 保留旧重合率闸门，另加组合唯一 | 两条规则叠加会让小池几乎出不了片；用户已明确旧闸门退役 |
| 组合唯一按「顺序 + 段位」比较 | 同一组素材换顺序仍是相同组合，用户要防的是这一层相似 |
| 回填旧 cuts 的 combo_signature | 历史数据可能已有重复集合，回填会撞唯一索引；现场计算即可参与比较 |
| cap 继续默认 1 | 与「跨成片复用素材」的新方向冲突；0=不限更符合组合约束本身 |
| 视觉档位做成运行时配置 | 属于工单/框架配方的一部分，应随配置保存/审计，不引入全局开关 |
| 直接乘绝对 zoom | 最弱会得到 1.07×0.2=0.214 这类非法值；必须对相对幅度缩放 |
| downgrade 无条件恢复旧唯一约束 | 新版合法数据可能冲突，导致回滚失败；见上 |

## 后果

- 小池工单仍可能出不满：组合/同区间/口播任一耗尽 → estimate 报缺口、create/update/remake
  409，reason 可读（“工单内已有相同素材组合”“同一成片内同区间重复”等）。
- 跨成片复用同一素材成为常态（只要集合不同）；cap=0 时素材使用次数仅受组合与区间约束。
- 旧工单打开时按 `visual` 映射档位；保存后写显式 `visualLevel`。旧 cut 的 effects 不回填，
  retry 结果与升级前一致。
- 视觉最弱档的 zoom 仅 1.4–2.0%，渲染层 `_effects_chain` 的 overscan（1.03）仍覆盖
  旋转余量；`eq` 继续按 `1+delta` 处理小幅度值。
- 契约新增 `visualLevel`，`overlap`/`visual` 标记 deprecated；无权限变化。

## 回滚

- **应用回滚**（保留新库结构）：旧代码忽略 `combo_signature`/`visualLevel`，按旧
  `visual`/`overlap` 解析；旧代码每段只插一条 cut_asset，对 `(cut_id, segment_key)`
  唯一约束兼容。
- **行为回滚**：新前端把 `visualLevel` 设 `none`、`visual=false`、`overlap='none'`；
  后端 `none` 时不生成 effects。
- **数据库回滚**：`alembic downgrade` 会删索引与 `combo_signature` 列，但保留
  `(cut_id, segment_key)` 唯一约束（见 §5）；如需恢复旧约束，先清理同 cut 同素材
  多段行并评估旧工单数据。
- 已生成 cuts 的 effects/speed 已落库：只回代码不会撤销已加速/已扰动的成片；要回到
  1x/无扰动需 remake。

## 关联 ADR

- ADR-0008：A 同单重合率 / B 画面扰动开关 —— **被本 ADR 取代**（保留历史）；
- ADR-0009/0010：口播去重与三档 / 自动准备 —— 继续有效；
- ADR-0004/0005/0006：片段时长与入点 / 段级倍速音量转场 / 字幕与 BGM —— 渲染与时长口径依据；
- ADR-0012：并发锁与 409 状态 —— 组合唯一冲突复用其提交/回滚语义。
