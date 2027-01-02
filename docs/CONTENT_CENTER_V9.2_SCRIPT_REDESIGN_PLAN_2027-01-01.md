# 内容中心 V9.2 改造方案（脚本链路重做 · 在创意拆解内逐页落地）

- 日期：2027-01-01（2027-01-02 更新：人群画像暂缓）
- 阶段：**方案待确认（本轮不改代码）**
- 代码基线：`main` @ `eea82a89`
- 依据：
  - `E:/雨范RPA/12.31-雨范ai拆解工作台/` 三份 V9.2 文档
  - `docs/CONTENT_CENTER_V9.2_GAP_ANALYSIS_2027-01-01.md`（现状对照）
  - 2027-01-01 已确认的 4 条口径 + 2027-01-02 人群画像暂缓结论（见下）

---

## 0. 已确认口径

| 主题 | 已确认结论 | 对方案的含义 |
|---|---|---|
| 产品边界 | **保留现有「创意拆解」产品与导航，V9.2 仅作逐页设计参考**，不新建「内容中心」产品或一级入口 | 新页面挂进创意拆解侧栏；不铺 13 个页签；现有创意库/产品/竞品/拆片对比/AI 洞察/翻拍/模板等保留 |
| 脚本颗粒度 | **推翻原有脚本库链路，按 V9.2 重新设计；旧脚本数据直接清理** | 新对象、新表、新页面、新接口；旧脚本库页面/接口/表/单测清理（生产清理前备份并再次确认） |
| 效果归因 | **投放数据可以关联到拆解报告，从拆解报告获取 V9.2 所需信息** | 复用 `yyt_video_id` 关联 + 报告结构/标签特征；说明可覆盖的维度和数据边界（见第 7 节） |
| 角色与实验单 | 按建议：`job_roles` 增「内容管理」「运营」；现有内容实验台账扩展为 V9.2 实验单，不新建同名对象 | 岗位枚举加两个码；`teardown_experiments` 做字段扩展（P2），权限仍走权限点 |
| 拆解报告人群画像（2027-01-02 补记） | 拟接入**投放实际人群数据**做结构化画像块、历史报告按需回填；核查 yyt-cli 2.0.17 无人群/画像/受众素材接口、千川开放平台数据报表目录无短视频素材级受众接口且仓库无千川开放平台凭证 → **确认暂缓，等数据源明确** | 不改拆解模板、不先用 AI 推测替代；无数据展示口径已确认：显示「暂无投放人群数据」并保留现有「视频人群」；恢复条件见第 11 节第 7 条 |
| 本轮交付 | **先出改造方案** | 本文档；确认后再进入实施 |

---

## 1. 目标与边界

### 1.1 总目标

在**现有创意拆解产品内**，按 V9.2 的逐页设计重建「脚本 → 卡审 → 审稿 → 制作单 → 成片」这条主链路：

- 脚本按段写（A 开头 / B 开头补充 / C 卖点口播 / D 活动），每个借鉴点带拆解本 N + 原片时间码；
- 先过 **10 卡审台**（规则库 K + 文案预检 + 送审单 Q），再过 **11 审稿台**（逐条队列、三关、检查单、段+字段批注），两关都过才生成 **05 制作单 W**；
- 制作单按段派发，成片 F 回填，形成可追溯的 `F → W → P → Q → S·v → N → R 时间码` 谱系；
- 旧的脚本库链路（`teardown_creative_scripts` 等成稿、审核、派发、效果、参考检索、拼装生成）**整体停用并清理**。

### 1.2 不在本次（P0）范围

- 不新建「内容中心」产品、不新增顶级产品切换；不做 01 全流程总控台、07 组长视图、08 核对实剪、09 再起稿、13 运营台；
- 12 复盘台不新建页面，P2 在现有数据复盘/内容复盘上扩展；
- 02 收件箱/竞品拆解不做一屏合并重构（属于拆解侧独立快赢，可另排期并行）；
- 卡审 P0 只做**文案（口播/字幕/标题）预检 + 规则库 + 送审 Q**；AI 语义、画面审、历史问题库、一键替换、例外表、成片复检、平台回传放 P1；
- 效果归因扩展、实验单扩展、运营台、发布投放等放 P2（见第 9 节分期）。

---

## 2. 页面与导航落位（创意拆解内）

V9.2 页签只作为页面设计参考，不照搬 01–13 的编号导航。创意拆解侧栏在现有页基础上新增/替换如下入口（`apps/creative/studio/src/modules/teardown/module.ts` 修改）：

| 侧栏入口 | 路由（前端） | 对应 V9.2 | 阶段 | 说明 |
|---|---|---|---|---|
| 创意库 / 产品 / 竞品 / 拆片对比 / AI 洞察 / 任务进度 / 翻拍片单 / 拆解模板 | 现有路由不变 | 02 / 03 及既有能力 | 保留 | 不动 |
| **创意脚本**（替换原「脚本库」） | `/teardown/scripts`、`/teardown/scripts/:scriptId`（路由沿用，页面重写） | 04 创意脚本 | P0 | 列表 + 按段写作台 + 版本/审核状态 |
| **卡审台** | `/teardown/compliance` | 10 卡审台 | P0 | 规则库 K + 预检 + 送审单 Q |
| **审稿台** | `/teardown/reviews`、`/teardown/reviews/:reviewId` | 11 审稿台 | P0 | 逐条队列 + 三关/检查单/批注 |
| **制作单** | `/teardown/work-orders`、`/teardown/work-orders/:id` | 05 制作单 | P0 | 锁版本 + 按段派发 + 已有素材引用 |
| **成片** | `/teardown/deliverables`、`/teardown/deliverables/:id` | 06 成片 | P0 | 回填编号/链接/实际做法 + 谱系 |
| 数据复盘（现有） | `/yyt/review`、`/teardown/performance`、`/yyt/analytics` 等 | 12 复盘台 | P2 扩展 | 不新建「复盘台」页；后续扩展标准/体检/动作/实验单 |

- 页面码沿用 `page:teardown-scripts`（名称从「脚本库」改为「创意脚本」，旧授权不失效），新增：`page:teardown-compliance`、`page:teardown-reviews`、`page:teardown-work-orders`、`page:teardown-deliverables`（登记在 `api/src/core/creative_catalog.py` 的 `TEARDOWN_PAGES`）。
- 旧「开头实验室」`/teardown/scripts/openings` 不属于 V9.2 脚本链路：P0 **下线入口**（后端复盘指标数据不删，P2 如需再挂到数据复盘）；见第 11 节待确认小项。
- 后端新接口前缀统一 `/api/v1/teardown`，脚本资源用 `/content-scripts`（不复用旧 `/creative-scripts`，避免旧契约缓存；也不碰翻拍片单已有的 `/teardown/scripts` 路径）。

---

## 3. 对象与数据模型

### 3.1 业务编号

V9.2 的谱系依赖可读编号。P0 需要：

- 新增 `teardown_object_sequences(kind, next_value)`，在事务内行锁取号；生成：`S0001`（脚本）、`K-0001`（卡审规则）、`Q0001`（送审单）、`P0001`（审稿单）、`W0001`（制作单）、`F0001`（成片）；后续 M / A / E / T 同机制。
- 给拆解条目与报告补 `code`：`teardown_items.code`（R####）+ `teardown_reports.code`（N####）；迁移按 `created_at, id` 回填现有数据，新建自动取号。不改现有关系，只加展示与引用字段。
- 展示规则：脚本显示 `S#### · vN`；版本号在脚本内从 1 递增。

### 3.2 P0 新表

#### 3.2.1 S 创意脚本

**`teardown_content_scripts`**（脚本主表）

| 字段 | 说明 |
|---|---|
| `id` / `code` | UUID / `S####` |
| `title` / `category` | 标题；分类沿用现有「创意形式」词表 |
| `owner_id` | 编导（脚本归属人，权限与「我的」筛选依据） |
| `framework_code` | 段组合展示，如 `A+C+D`（由最新版本段序生成，可读） |
| `current_version_id` / `current_version_no` | 当前版本指针 |
| `status` | 列表摘要状态缓存（由当前版本的 Q/P/W 状态派生；权威状态在版本与单据上） |

**`teardown_content_script_versions`**（版本快照，**只增不改**）

| 字段 | 说明 |
|---|---|
| `id` / `script_id` / `version_no` | 版本号 `v1, v2…`，同一脚本唯一 |
| `segments` JSON | 按段正文快照（见下方结构） |
| `references` JSON | 拆解本引用（报告/镜头/段落 + 出处；`stale` 由报告存在性计算） |
| `source_refs` JSON | 「带来源另起」来源：`[{kind, id, note}]`，kind 取 F / D / V / N / E |
| `created_by` / `created_at` | 保存人/时间 |

**`segments` 结构（camelCase JSON，前端契约同形）**

```json
{
  "segments": [
    {
      "key": "A",
      "title": "开头钩子",
      "durationSec": 4,
      "benchmark": [
        {
          "reportId": "rep_xxx",
          "itemId": "it_xxx",
          "segmentIndex": 0,
          "shotId": "sh_6",
          "label": "场景钩子",
          "startSec": 0,
          "endSec": 4,
          "excerpt": "一坐下，外套就皱得像揉过的纸…"
        }
      ],
      "content": "早上出门，最怕外套一坐就皱。",
      "visual": "起身 · 外套起皱特写",
      "subtitle": "一坐就皱？",
      "assign": { "mode": "live", "assigneeId": null }
    }
  ]
}
```

- `key` ∈ `A / B / C / D`；顺序即段序；可任意组合、可只写前段，中后段可留空占位；`B`（开头补充）与 `D` 可增删/追加。
- 每段：`benchmark`（对标同段话术 + N-ID + 时间码，只读）、`content`（我们的脚本，口播）、`visual`（画面）、`subtitle`（字幕）、`assign.mode` ∈ `aigc / live / edit / existing`（V9.2：AIGC / 实拍 / 剪辑混剪 / 已有素材）。
- 引用来源直接读现有拆解报告 `result.structureSegments` 与 `result.shots`（`ItemDetailPage.tsx:736-741`、拆解报告时间码字段），不另建全库检索索引；报告重拆后引用按 `reportId/shotId` 校验失效。

**保存与版本规则**：保存即生成新版本快照（`vN+1`），旧版本不可修改；送审 Q、审稿 P、制作单 W 一律绑定具体 `version_id`；在已送审/已通过版本基础上继续写，自动基于该版本生成新版本（`另存改稿`）。

#### 3.2.2 K 卡审规则与预检

**`teardown_compliance_rules`**（卡审表 K）

| 字段 | 说明 |
|---|---|
| `id` / `code` | UUID / `K-0001` |
| `violation_type` / `risk_level` | 违规类型；风险 `high / medium / low` |
| `platforms` / `industries` JSON | 适用平台 / 行业（P0 可空=通用） |
| `match_type` / `terms` JSON | `literal / variant / regex`（P1 加 `ai_semantic`）；词条、变体、正则 |
| `field_scope` JSON | 作用字段：`voiceover / subtitle / title / visual_prompt`（P0 只跑前三个文本字段） |
| `basis_case` / `safe_replacement` | 依据案例 / 安全替代或改写建议 |
| `effective_from` / `effective_to` / `status` | 生效期与上下架 |
| `source_channel` / `source_ref` | 来源渠道（历史卡审表/驳回/下架/巡检/自查/平台回传）与出处（P0 种子记旧 `rule_id`） |
| `history_hits` | 历史命中次数（P1 起累计；P0 默认 0） |
| `maintainer_id` / 时间戳 | 维护人 |

- **种子数据**：把现有 `apps/creative/api/src/modules/teardown/script_audit.py:38-236` 的 `AUDIT_RULES` 迁移成 K 表初始行（`source_channel=historical`，`source_ref=legacy rule_id`），文本类立即生效；画面提示词类规则入库但 P0 不参与预检（P1 画面审用）。旧 `script_audit.py` 代码随旧链路删除。
- **`teardown_compliance_checks`**：`id / target_kind(script_version) / target_id(version_id) / trigger(realtime|formal) / rule_snapshot_counts / high / medium / low / passed / created_by / created_at`。
  - 实时提示 `trigger=realtime` 不落库或只短暂保存（对未保存草稿 body 计算，写稿防抖 500ms）；提交前正式预检 `trigger=formal` 落库，Q 绑定其 `check_id`。
- **`teardown_compliance_hits`**：`check_id / rule_id / risk_level / segment_key / field(voiceover|subtitle|title) / matched_text / quote / suggestion / status(open|fixed) / resolved_by / resolved_at`；按「段 + 字段」定位返回，前端按段展示与高亮。
- **P0 处置规则**：高风险必须改，中风险必须改（P0 不做豁免表），低风险仅提示；高/中风险 `open` 数 > 0 时禁止提交 Q；豁免表 / 例外表放 P1（`teardown_compliance_exemptions`）。
- **P1 追加的表**：`teardown_compliance_exemptions`（例外/豁免留痕）、规则变更影响扫描记录、画面审帧/命中/画面库、平台驳回回流等，见 3.3。

#### 3.2.3 Q 送审单

**`teardown_card_submissions`**

| 字段 | 说明 |
|---|---|
| `id` / `code` | UUID / `Q0001` |
| `script_id` / `version_id` | 绑定提交卡审的 S·v |
| `platform` / `account` | 送审平台 / 账号 |
| `precheck_id` | 绑定的正式预检记录（必须 `passed`、高/中风险 0） |
| `status` | `pending_submit` 待提交 / `submitted` 审核中 / `approved` 通过 / `rejected` 驳回 |
| `submitted_by` / `submitted_at` / `result_by` / `result_at` | 提交与结果留痕 |
| `reject_text` / `reject_attachments` JSON | 驳回原文/截图（P0 文本记录，附件可存链接） |

- Q 绑版本；改稿生成新版本后旧 Q 结论不适用于新版本（须新 Q）。
- 只有 Q=`approved` 的版本才能进入 11 审稿队列（新建 P 审稿单）。
- P0 由编导提交 Q、具备 `teardown:compliance_manage` 权限的人录入结果（通过/驳回 + 驳回原文）；平台自动回传放 P1。

#### 3.2.4 P 审稿单与批注

**`teardown_review_orders`**

| 字段 | 说明 |
|---|---|
| `id` / `code` / `round_no` | `P0001`；同一脚本第几轮 |
| `script_id` / `version_id` / `q_id` | 绑定卡审过审版本 |
| `status` | `pending` 待审 / `in_review` 审阅中 / `returned` 退回修改 / `recheck` 复审中 / `approved` 已通过 |
| `assignee_id` | 审稿人（具备 `teardown:review` 权限，P0 可由有权限的人认领/指派） |
| `gates` JSON | 三关：`case_video` / `framework` / `script`（布尔，逐关勾选留痕） |
| `checklist` JSON | 6 项审稿检查单：案例引用成立 / 未照搬原片 / 框架一致且结构完整 / 人群与卖点匹配 / 钩子在前 3s / CTA 落到商品 |
| `submitted_by/at`、`first_opened_at`、`finished_at`、`summary_note` | 轮次耗时与结论 |

**`teardown_review_comments`**：`id / review_id / version_id / segment_key / field(voiceover|visual|subtitle|case|framework) / issue / suggestion / author_id / created_at`；强制挂「段 + 字段」（或 `case/framework` 关），记录「问题 + 建议改法」。

**`teardown_review_events`**：状态变更流水（轮次、操作人、备注）。

- P0 规则：逐条审稿，不设「全部通过」；三关未勾完 + 检查单未走完时「通过」禁用；退回至少 1 条段+字段批注；通过后冻结该 `version_id` 为审稿通过版（版本不可改，改稿另开新版本）。
- 退回后改稿 → 新版本 → 先回 10 重检 + 新 Q 过审 → 新 P（`recheck`，同一脚本新轮次）；P0 差异复审先简化为整份复审，P1 做「只看改动段」。
- P1 再做：审稿人转交、按账号/品类分工、自审拦截、SLA 24h 升级、退回模板、统计（一次通过率/平均轮次/退回 TOP）。

#### 3.2.5 W 制作单

**`teardown_work_orders`**

| 字段 | 说明 |
|---|---|
| `id` / `code` | `W0001` |
| `script_id` / `version_id` / `q_id` / `p_id` | 只绑定 Q 通过且 P 通过的版本（下单时锁定） |
| `owner_id` / `due_at` / `note` | 下单编导 / 交期 / 备注 |
| `status` | `pending_dispatch` 待派发 / `preparing` 备料中 / `waiting_material` 待补素材 / `rework` 需返工 / `delivered` 已交片 / `cancelled` 已取消 |

**`teardown_work_order_segments`**

`id / work_order_id / segment_key / seq / title / method(aigc|live|edit|existing) / assignee_id / status(pending|in_progress|delivered|accepted) / library_asset_id（P0 引用现有资产库）/ material_id（P1 M-ID，P0 空）/ note`；段内容从版本快照复制，不随脚本后续版本变化。

- 创建 W 的校验：目标版本存在 Q=`approved` + P=`approved`；同一版本只允许一张有效 W；只能为当前最新且通过两关的版本下单。
- P0 已有素材：从现有 **资产库**（`api/src/modules/library` 的 `library_assets`，全站唯一素材入口）手动选择并记录 `library_asset_id`，不复制文件、不新建素材存储；按框架+段位自动匹配、匹配度、授权状态放 P1「自建分镜库」。
- P0 不做 AIGC 工单 A、实拍派工单、缺漏待办、提词排期、段齐才开剪的执行流；这些在 P1 补（见 3.3 / 第 9 节）。

#### 3.2.6 F 成片

**`teardown_deliverables`**

| 字段 | 说明 |
|---|---|
| `id` / `code` | `F0001` |
| `work_order_id` / `script_id` / `version_id` | 归属 W 与锁定版本 |
| `link_url` / `storage_key` / `file_name` | 成片链接或上传文件 |
| `actual_method` | 实际做法 `mixcut / live / aigc / other`（必填，可与计划不同） |
| `duration_sec` / `delivered_by` / `delivered_at` / `note` | 回填字段 |
| `recheck_status` | P0 预留字段（null）；P1 成片复检写入 `pending/passed/failed` |
| `primary_flag` / `version_label` | P1 主推/备选、并排对比用 |

- P0 支持同一 W 回填多条成片（多条记录），但并排播放/差异高亮、编导自检、成片复检放 P1。
- 谱系页从 F 直接反查：W（制作单）→ P（审稿单+批注）→ Q（送审单+预检）→ S·v（版本快照）→ references（N 报告 + R 条目 + 镜头时间码）。

### 3.3 P1 / P2 追加对象（只列范围，不在 P0 建表）

- **P1**：`teardown_materials`（M 素材 ID）、`teardown_aigc_orders`（A 工单）、`teardown_fit_checks` / items（08 核对）、卡审画面审/画面库/历史问题库/例外表/平台回传相关表、素材上传/新剪登记、提词记录、成片复检结果、审稿统计与 SLA 字段。
- **P2**：复盘标准组/标准版本、单条复盘 V、组合结论 C、动作 T、假设台账、回写记录等；`teardown_experiments` 扩展为实验单 E（见第 8 节）；09 发布/投放记录/人群包、13 运营提报 O/会签/执行记录。人群画像待数据源明确后再排期（见 7.2 节与第 11 节第 7 条）。

### 3.4 旧脚本链路清理

**直接清理（旧表 drop，数据清空）**：

- `teardown_creative_scripts`（旧成稿）
- `teardown_script_videos`（脚本↔成片人工关联）
- `teardown_script_comments`、`teardown_script_status_logs`
- `teardown_script_tasks`、`teardown_script_task_logs`
- `teardown_script_segments`、`teardown_script_sentences`、`teardown_segment_modules`（旧脚本库派生参考索引，随旧链路删除；拆解报告本身不依赖它们）

**保留不动**：

- `teardown_scripts`（**翻拍片单/同款脚本**，`RemakePage` + `script_gen.py` 在用；与旧脚本库不同，别删错）；现有 `/teardown/scripts` 翻拍接口保留。
- `teardown_reports`、`teardown_report_originals`、`teardown_report_evidence`、`teardown_items`、`teardown_item_features`、`teardown_experiments` / `teardown_experiment_items`、`teardown_metrics`、`teardown_performance_reviews` 及内容复盘/表现分析/数据复盘/混剪/消息中心全部保留。

**后端清理**：

- 删除模块：`script_library.py`、`script_library_router.py`、`script_library_schema.py`、`script_reference.py`、`script_reference_router.py`、`script_reference_schema.py`、`script_modules.py`、`script_assemble.py`、`script_duplicate.py`、`script_comparison.py`、`script_openings.py`；
- `router.py:113-130` 去掉 `script_library_router` / `script_reference_router` 挂载；
- `service.py` / `worker.py` 去掉 `rebuild_report_index` 与旧脚本索引清理（`service.py:228、2128-2134、4811、5081、5411`，`worker.py:78、425、693、778`）；`cli.py`、`llm_settings.FEATURES` 去掉旧脚本专属项（拼装/模块等）；
- 旧单测（`test_teardown_script_library*`、`test_teardown_script_reference*`、`test_teardown_script_assemble*`、`test_teardown_script_duplicate*`、`test_teardown_script_comparison*`、`test_teardown_script_openings*` 等）随功能删除/替换。

**前端清理**：

- 删除旧 `features/teardown/scripts/*`（`ScriptLibraryPage`、`ScriptDeskPage`、`OpeningLabPage`、`ReferenceSearchPanel`、`ShotReferencePanel`、`ModuleLibrary`、`FunctionSamples`、`StructureFormulaPanel`、`QuoteToScriptModal`、`AssembleModal` 及其测试）以及 `pages/teardown/{ScriptLibraryPage,ScriptDeskPage,OpeningLabPage}.tsx` 包装页；
- 重写 `teardown/module.ts` 的脚本相关路由（`/teardown/scripts` 指向新页面，去掉 `/teardown/scripts/openings`）；清理 `entities/teardown/api` 中旧脚本/引用/拼装接口与类型；
- `ItemDetailPage` 的「按报告生成骨架」「引用到脚本」入口改为调用新脚本创建/引用（新页面按段预填），不再调用旧接口（`ItemDetailPage.tsx:858-891、1866-1869`）；
- 清理引用旧脚本的前端测试；`ItemDetailPage.test.tsx` 更新为验证新入口。

**迁移与安全**：

- 新迁移接当前 head `b7177b2a307d`：建新表 + 加 R/N 编号列 + seed K 规则 + drop 旧脚本表；生产执行前对旧表做备份（dump/JSON 导出，保留可回滚材料），并**再次确认清理窗口**后执行（用户已确认直接清理旧数据，但删除重要生产数据按约定仍先备份+确认）。

---

## 4. 流程与状态规则

### 4.1 端到端流转

```
新建/引用起稿 → 保存 v1 → 写稿实时卡审提示 → 提交卡审（正式预检，高/中风险清零）
→ Q 送审 → Q 通过 → 生成 P 审稿单进入 11 队列 → 三关 + 6 项检查单 + 段/字段批注
→ 通过冻结该版本 → 建 W 制作单（锁版本）→ 按段派发
→ 成片 F 回填（编号/链接/实际做法）→ F → W → P → Q → S·v → N → R 链路可查
```

- 任一环节被退回/驳回：必须改稿生成新版本；旧结论/旧 Q/旧 P 保留在旧版本上；新版本重新走预检 + Q（P0 全量重审，P1 差异重检/差异复审）。
- 状态一致性：`W` 创建前后端强制校验 `version` 有 `Q.approved` 且 `P.approved`（数据库查询，不信任前端）；`Q` 结果仅 `approved` 才允许创建 `P`。

### 4.2 卡审（P0 最小闭环）

- 写稿页面：每段口播/字幕/标题变更后防抖调用实时预检，按「段 + 字段」给出风险等级、命中词、建议；低风险仅提示，高/中风险必须改（P0 没有一键替换/豁免）。
- 正式预检：提交卡审时对目标版本跑一次并落库；高/中风险清零才可提交 Q；Q 绑定送审平台/账号；内容管理/有权限者录入通过或驳回（驳回原文/截图链接）。
- 统计：P0 先提供基础计数（规则数、预检通过率、最近驳回）；完整统计/驳回 TOP/平均送审时长放 P1。

### 4.3 审稿（P0 最小闭环）

- 队列只收 **Q=approved 的版本**，按提交时间排；每个版本一条 P 记录；页面只支持逐条打开。
- 审稿页三关：① 案例视频（读取脚本 references 的拆解报告/镜头时间码，支持对照查看）② 框架（对照 `framework_code`/段位完整性）③ 脚本（按段只读展示 + 批注）。
- 6 项检查单与三关勾选落库；批注必须挂 `segment_key + field`；「通过」需三关 + 检查单全绿；「退回修改」需至少一条批注。
- 通过后该版本冻结（不可编辑），界面显示「审稿通过版」；作者继续编辑 → 生成新版本。

### 4.4 制作单与成片（P0 最小闭环）

- 只有同时存在 Q 通过 + P 通过的目标版本才能建 W；建单时复制段位清单（A/C/D 实际使用的段），填写每段 `method`、执行人、交期。
- P0 不强制校验「段齐开剪」的硬闸门（没有实际素材交付状态流）；限制为：W 上的段可标记 `delivered/accepted`，前端展示段完成度。
- 成片 F 必填：编号/链接/实际做法；可选文件上传（复用现有存储）；谱系区展示 W/P/Q/S·v/N/R 引用与时间码。

### 4.5 消息中心/待办打通（P0 前置改造，跨端）

目前 `core.ports.todos` 与 `core.ports.notifications` 只有工作台 `inbox` 注册本地实现；创意服未注册远程实现，`notify_users()` 返回 0（`api/src/core/ports/notifications.py:7`、ADR-0031 决策 4：创意服事件触发通知留待下一期）。只有 `POST /inbox/notifications` 服务间接口，**没有**服务间开/关待办接口（`inbox_todos` 只有云端本地 writer；仅 `task_order` 能建）。

因此 P0 增加一项跨端前置改造：

1. **云端 inbox**：
   - 新增 `POST /inbox/service/todos`（open/upsert：`source` + `ref_key` + `user_id` + `title` + `body` + `link_url`）与 `POST /inbox/service/todos/close`（按 `source + ref_key` 或 todo_id 关闭）；均校验 `X-Inbox-Service-Token`。
   - `inbox_todos` 增 `ref_key` 列（用于业务事件幂等/关闭；不动现有 `task_order_id/step_id` 语义）；迁移只在 `module_available("inbox")` 的工作台组合执行，创意服 no-op。
2. **创意服**：注册远端 `NotificationSender`（调现有 `POST /inbox/notifications`）与远端 `TodoWriter`（调新增 service 接口）；读取现有 `INBOX_REMOTE_BASE_URL` + `INBOX_SERVICE_TOKEN` 配置（创意服 `.env` 需补 token，部署时不要打印）。远端失败只记录日志，不回滚业务事务（端口中性语义）。
3. **事件接入**：
   - 提交 Q → 给具备 `teardown:review` / `teardown:compliance_manage` 的用户开待办（`link_url=/teardown/compliance` 或 `/teardown/reviews`）并发站内信（用现有 `core.ports.reviewer_directory` / `user_directory` 取人，不 import identity）；
   - Q 驳回 / P 退回 → 给脚本 owner 开待办（`link_url=/teardown/scripts/{id}`）；
   - P 通过 / W 派发 → 通知脚本 owner / 段执行人（待办链接到制作单）；
   - 对应状态完成/取消时关闭待办（按 `source + ref_key`）。
   - 超时 SLA（2h/4h/24h 升级）P1 再做；飞书加急仍受飞书应用权限阻塞（与本次无关）。

### 4.6 角色与权限

**岗位（`users.job_roles`，`api/src/modules/identity/schema.py:32`）**：新增 `content_manager 内容管理`、`operator 运营`，前端用户表单与筛选同步；`job_roles` 仅作候选筛选，授权仍走权限点。

**权限点建议**（新增列在 `api/src/core/creative_catalog.py`，云端「用户与权限」配置）：

| 权限点 | 用途 | 关联页面码 | 初始授予建议 |
|---|---|---|---|
| `teardown:read`（已有，扩展 pages） | 查看脚本/卡审/审稿/制作单/成片 | 新增 4 个页面码 + 现有 | 保持现有 editor/viewer 可读 |
| `teardown:script_write`（新） | 新建/保存版本/提交卡审与送审 | `page:teardown-scripts` | 编导 / 编辑角色按需授予 |
| `teardown:compliance_manage`（新） | 维护 K 规则、录入 Q 结果、后续豁免 | `page:teardown-compliance` | 内容管理角色 |
| `teardown:review`（新） | 认领/审稿、通过/退回/转交 | `page:teardown-reviews` | 内容管理角色 |
| `teardown:produce`（新） | 建制作单/派发/成片回填 | `page:teardown-work-orders`、`page:teardown-deliverables` | 编导 / 剪辑 / AIGC 按需授予 |
| `teardown:manage` / `teardown:analyze`（已有） | 保留拆解库、标签模板、拆解/对比/翻拍等 | 现有页面 | 不动；从 `page:teardown-scripts` 解绑（脚本写改用新权限点） |

- 上线注意：新权限点不会自动出现在存量角色上；需要在云端「用户与权限」给对应角色补授（或按既有内置角色默认补齐机制处理，发布前核对 `creative_access` 默认值与生产角色授权）。
- 页面-接口门控按现有 `test_pages.py` 语义：接口权限声明 `pages`，被授权页面后才生效；新增页面/权限必须同步契约与权限覆盖测试。

---

## 5. 接口设计（P0，前缀 `/api/v1/teardown`）

| 分组 | 方法与路径 | 用途 | 权限 |
|---|---|---|---|
| 脚本 | `GET /content-scripts` | 列表（我的/状态/关键词/分页） | `teardown:read` |
| 脚本 | `POST /content-scripts` | 新建脚本/空稿/带 references、sourceRefs 起稿 | `teardown:script_write` |
| 脚本 | `GET /content-scripts/{id}` | 详情：当前版本、版本列表、Q/P/W 摘要、状态链 | `teardown:read` |
| 脚本 | `POST /content-scripts/{id}/versions` | 保存新版本（基于某版本另存/编辑保存） | `teardown:script_write` |
| 脚本 | `GET /content-scripts/{id}/versions/{version_id}` | 版本快照 | `teardown:read` |
| 脚本 | `GET /content-scripts/{id}/diff?from=&to=` | 两版本按段差异（页面版本对比） | `teardown:read` |
| 脚本 | `POST /content-scripts/{id}/versions/{version_id}/copy` | 另存改稿（基于版本复制出新版本草稿） | `teardown:script_write` |
| 卡审 | `GET/POST/PATCH /compliance/rules`、`POST /compliance/rules/import` | K 规则列表、新建/编辑/上下架、批量导入 | 读 `teardown:read`；写 `teardown:compliance_manage` |
| 卡审 | `POST /compliance/checks` | 预检：`persist=false` 实时提示；`persist=true` 对版本正式预检 | `teardown:script_write`（实时/提交）；查看 `teardown:read` |
| 卡审 | `GET /compliance/checks?versionId=` / `GET /compliance/checks/{id}` | 预检结果与命中列表 | `teardown:read` |
| 送审 Q | `GET /card-submissions`、`POST /card-submissions` | 送审单列表 / 基于通过预检的版本创建并提交 | 读 `teardown:read`；建/提交 `teardown:script_write` |
| 送审 Q | `POST /card-submissions/{id}/result` | 录入通过/驳回（驳回原文） | `teardown:compliance_manage` |
| 审稿 P | `GET /review-orders`（队列，`only=all / pending / recheck`） | 11 审稿队列（只列 Q 通过版本） | `teardown:read` |
| 审稿 P | `POST /review-orders` | 由 Q 通过版本生成 P 审稿单 | `teardown:review`（或由 Q 通过自动建单，P0 取自动建单+认领） |
| 审稿 P | `GET /review-orders/{id}` | 审稿详情（版本、对标、三关、检查单、批注） | `teardown:read` |
| 审稿 P | `PATCH /review-orders/{id}/gates` | 勾选三关/检查单 | `teardown:review` |
| 审稿 P | `POST /review-orders/{id}/comments`（及删除） | 新增/删除段+字段批注 | `teardown:review` |
| 审稿 P | `POST /review-orders/{id}/decision` | 通过（冻结版本）/退回修改（带批注） | `teardown:review` |
| 制作单 W | `GET /work-orders`、`POST /work-orders` | 列表 / 从两关通过版本建单（校验版本锁） | 读 `teardown:read`；写 `teardown:produce` |
| 制作单 W | `GET/PATCH /work-orders/{id}` | 详情 / 状态、交期、备注 | 读 `teardown:read`；写 `teardown:produce` |
| 制作单 W | `PATCH /work-orders/{id}/segments` | 批量更新段位派发（method/执行人/状态/libraryAssetId） | `teardown:produce` |
| 成片 F | `GET/POST /deliverables`、`GET/PATCH /deliverables/{id}` | 成片列表/回填/详情（含谱系） | 读 `teardown:read`；写 `teardown:produce` |

- 不新增「inbox 业务接口」：走 `POST /inbox/service/todos`、`POST /inbox/service/todos/close`、`POST /inbox/notifications`（服务间 token，见 4.5）。
- 所有破坏性/写接口按现有约定加 `rate_limit`；删除类接口（如规则下架）按 `idempotency`/审计处理。
- 契约变更走既有唯一产出点：`app export-openapi` → `npm run gen:routes` → `npm run gen:mock-coverage`；同步 `api/tests/test_migrations.py` head 与 `test_openapi_contract.py`/权限/页面测试。

---

## 6. 前端页面（P0）

1. **创意脚本 `/teardown/scripts`（列表）**：标题/筛选（我的、状态、搜索）；行展示 `S####·vN`、标题、归属、框架组合、段位色块、当前 Q/P/W 状态链、更新时间；按钮「新建脚本」「复制改写」；无数据/筛选空态。
2. **写作台 `/teardown/scripts/:scriptId`**：
   - 顶部：脚本编号版本、框架组合、状态链（卡审 Q / 审稿 P / 下单 W）、保存、版本对比、另存改稿、提交卡审；
   - 中部：按段卡片（A/B/C/D）：左侧只读对标同段话术（N-ID + 时间码 + 原文 excerpt）、右侧我们的脚本（口播 content / 画面 visual / 字幕 subtitle）+ 段尾「派给谁（AIGC/实拍/剪辑混剪/已有素材）+ 执行人」；段序可增删（B 开头补充 / D 活动）；
   - 右侧：实时卡审提示（按段+字段）、审核进度/记录、版本列表、批注与退回意见；
   - 拆解报告详情页的「按报告生成骨架 / 引用到脚本」直接跳到新建脚本或写作台并预填引用（替代旧 QuoteToScriptModal）。
3. **卡审台 `/teardown/compliance`**：规则表 K 列表（编号/违规类型/等级/字段/替代表达/状态/维护）+ 新建/编辑/导入；预检工作台（选版本/实时输入 → 按段+字段命中列表、等级统计、建议）；送审单 Q 队列（待提交/审核中/通过/驳回、驳回原文）。
4. **审稿台 `/teardown/reviews`**：队列（待我审/复审/全部；只列 Q 通过版本；显示提交人、版本、等待时长、轮次）；逐条详情（只读脚本按段、对标入口、三关勾选、6 项检查单、段+字段批注、通过/退回、轮次记录）。
5. **制作单 `/teardown/work-orders`**：列表 + 详情（绑定版本 Q/P 信息只读、段位派发表：做法/执行人/交期/状态、已有素材从资产库选择、成片区回填入口）。
6. **成片 `/teardown/deliverables`**：列表 + 详情（回填表单：链接/上传/实际做法/时长/备注；谱系条 F→W→P→Q→S·v→N→R 时间码；同一 W 多成片列表）。

前端沿用现有 design tokens 与 `shared/ui`，不新增辅助说明标签堆砌；页面导航继承 `permissions` 自动显隐。

---

## 7. 效果归因落地（按用户确认口径）

### 7.1 现有数据链（已核实，可直接用）

- **投放数据**：yyt 模块落库 `yyt_video_daily / yyt_video_dims`，`core.ports.yyt_metrics` 提供 `YytVideoMetrics`（消耗、成交、订单、展示、点击、转化、播放、完播、点赞评论关注、2s/3s/5s/10s 播放率）与 `YytVideoProfile`（团队/小组/作者/三级分类/上下线状态/标签）（`api/src/core/ports/yyt_metrics.py:35-80`）。
- **投放 ↔ 拆解关联**：`teardown_items.yyt_video_id` + `match_status`（`matched / manual / unmatched`，自动匹配/手动关联/解绑在 `metrics.py:1026-1116`）；`yyt_links.py:15-84` 能按 `yyt_video_id` 取最新成功拆解报告；`review.py:102-132` 复盘池就是 `TeardownItemFeature` × yyt metrics（按 `yyt_video_id` join，消耗 ≥ 500 元门槛），已被内容复盘/实验台账/开头实验室使用。
- **拆解报告特征**：`teardown_item_features`（`models.py:285-333`）已落：`form_tags / open_tags / mid_tags / end_tags`、`content_direction / pain_points / trust_evidence / price_mechanism / ending_guide / audience / viral_attribution`、`core_selling_points / mid_selling_points`、`segment_seq / segment_labels / shot_count / duration_sec / avg_shot_sec`；报告 `result` 含 `structureSegments`（label/stage/start/end/shotCount）与 `shots`（时间码/口播/画面/字段/镜头功能），以及 `videoTags` 与证据原帧。

### 7.2 与 V9.2 维度的对应

| V9.2 所需信息 | 从哪里来 | 现状 |
|---|---|---|
| 开头钩子/开头素材（A 段） | 报告 `structureSegments`（stage=opening）、`open_tags`、开头镜头时间码 | 已有 |
| 卖点口播（C 段）/痛点击穿/信任证据/价格机制/收口 CTA（D 段） | `core_selling_points`、`mid_selling_points`、`content_direction`、`pain_points`、`trust_evidence`、`price_mechanism`、`ending_guide`、`audience` | 已有 |
| 段位结构（A / C / D、开头/中段/结尾） | `structureSegments.stage`（opening/middle/ending）+ label；`segment_seq/segment_labels` | 已有；新维度固定 `opening→开头(A) / middle→卖点(C) / ending→活动(D)` 映射（标签缺失时按阶段） |
| 手法/创意形式/开头·中段·结尾标签 | `form_tags`、`open_tags`、`mid_tags`、`end_tags`、`videoTags` | 已有 |
| 框架码（J-03 = A+C+D） | 报告目前无框架码字段；新脚本 `framework_code` 由段组合确定，F→W→S 带出；旧成片只能用报告段位序列近似 | 新链路可得；旧成片需后续补标（P2） |
| 账号/团队/小组/作者（运营分析） | `YytVideoProfile`（team/group/author/cate1-3） | 已有 |
| 编导 | 旧数据无内部编导字段（item.owner 是采集/拆解人，不等于编导）；新链路 F→W→S.owner_id 提供编导 | 新链路可得；旧数据不准确 |
| 素材 M-ID / 单素材贡献 | 报告没有投放级素材；P1 建 M 表并绑段/成片/账号，用于追溯；投放数据仍只有成片×日 | **边界**：可追溯 M-ID，但不能把消耗拆分到单素材/单镜头 |
| 人群画像（性别/年龄/地域/兴趣） | 当前 yyt/report 均无；yyt-cli 2.0.17 检索「人群/画像/受众/性别/年龄/地域」等无素材报表相关接口，`getProduceVideo` 响应只有指标/标签/团队/素材字段 | **暂缓（2027-01-02）**：千川开放平台数据报表目录无短视频素材级受众接口（仅直播间用户洞察、DMP 人群包/定向预估等），仓库无千川开放平台凭证；待数据源明确后再做（见第 11 节第 7 条） |
| 发布/下架/审核状态 | yyt profile 有 `launch_status_text`/status 维度；完整发布记录与下架/限流归 P2 的 09 | 部分已有 |

### 7.3 落地方式与边界

- **口径**：延续现有 ADR-0029 的核心——投放数据的最小统计单位仍是「成片 × 日」；但把 V9.2 需要的内容特征（开头/卖点/段位/标签等）作为**拆解报告特征维度**加入归因，即「成片投放指标 × 最新拆解报告特征」的读时聚合（不落冗余效果列，`review.build_pool` 同源）。EC 报告段落/镜头只做描述与诊断，不把投放指标归到单一镜头或单一素材（数据里没有这个粒度）。
- **实现（P2）**：在现有 `review`/`review_math` 维度体系中补 V9.2 维度映射（A/C/D 阶段、卖点字段、框架码来自新链路 F→W→S）；搭 V9.2 12 的复盘标准/单条体检/大盘时直接复用 `get_yyt_metrics_source().aggregate_videos / get_profiles / get_daily_series`；修正「未匹配清单」入口（未关联 yyt 的拆解条目/未拆解的投放视频）。
- **新链路埋点**：F 记录 `actual_method` 与 W/版本引用；P2 12 的编导视角从 `S.owner_id`/W 负责人取；09 再起稿携带 F/D/V/N 引用与假设进新 S 的 `source_refs`。
- **ADR**：新增 ADR 记录「投放数据 × 拆解报告特征归因」口径，替代/修订 ADR-0029 中与 V9.2 冲突的表述（保留成片级统计边界，明确 M-ID 只做追溯不做效果拆分）。
- **人群画像**：2027-01-02 已确认暂缓，不纳入 P2 默认范围；将来数据源明确后按「实际投放人群数据 → 结构化画像块 → 历史按需回填」接入（无数据时显示「暂无投放人群数据」并保留现有「视频人群」）。

---

## 8. 实验单扩展（P2，按已确认建议）

现有 `teardown_experiments`（`models.py:847-880`）：`title / hypothesis / source_dimension / source_term / source_metric / source_lift / status(suggested|adopted|done|dropped) / owner / adopted_at / result_note / created_by`，关联成片在 `teardown_experiment_items`。

**做法**：不新建同名「实验单」表，做**增量扩展**（全部新列可空或有默认值，保留存量记录）：

| 新增字段 | 说明 |
|---|---|
| `code` | `E-####` |
| `question` | 要回答的问题 |
| `variable` | 唯一变量（只改 1 个） |
| `control_group` | 对照组（原版/历史成片/说明） |
| `sample_target` / `budget` | 样本/预算目标 |
| `observation_window` JSON | T+0 上线 / T+1 只看消耗 / T+3 首判 / T+7 终判 的日期与状态 |
| `decision_rule` | 判定线（引用当时复盘标准版本） |
| `due_at` | 到点日期（P1 接入待办/超时提醒） |
| `verdict` / `verdict_at` | 到点三选一：`achieved / not_achieved / extended` 与时间 |
| 新关联表 `teardown_experiment_scripts` | 关联在测脚本 S / 版本（V9.2 E 的「在测脚本」）；原有 `teardown_experiment_items` 继续关联成片用于结果回看 |

- 状态沿用原有 4 态（待采纳/已采纳/有结果/已放弃），到点三选一单独放 `verdict`；UI 在数据复盘「内容复盘」内展示，审核与详情复用 `ExperimentPanel` 扩展。
- 角色：`job_roles` 新增 `content_manager`、`operator`（`identity` 前后端同步），供选人与后续 13 运营台使用。

---

## 9. 分期、任务拆解与验收

### 9.1 分期总览

| 阶段 | 范围 | 主要交付 |
|---|---|---|
| **P0 最小闭环（本次实施范围）** | 清理旧脚本链路；S 按段脚本+版本；K 卡审规则+文本预检+Q；P 审稿队列/三关/检查单/批注；W 制作单锁版本+按段派发+引用资产库；F 成片回填+谱系；inbox 远程通知/待办接入 | 新表/新接口/新页面；旧脚本数据与代码删除；K 规则种子；权限与契约更新；端到端验收 |
| **P1 协作与质量** | 卡审 P1（AI 语义、画面审抽帧 OCR/画面内容/ASR、画面库、历史问题库、一键替换、例外表、差异重检、成片复检、变更影响扫描、平台驳回回流）；05 P1（AIGC 工单 A、实拍派工、自建分镜库按框架+段位匹配、新剪素材登记、缺漏待办、M-ID 绑定、提词）；11 P1（差异复审、转交、SLA 升级、自审拦截、统计）；08 核对实剪；07 组长视图；01 总控台/评论标注/02 竞品一屏与有米云切片（可并行） | 按 V9.2 P1 验收 |
| **P2 经营与复盘** | 12 复盘台（标准组与版本、单条五项体检、开头/整体分开、账号/编导/框架大盘、动作 T、实验单 E 扩展、假设台账、沉淀回写、异常快复盘）；效果归因（投放×拆解报告特征）页面与维度；09 发布投放与再起稿；13 运营台；01/07 完善；Mobile 轻量版 | 按 V9.2 P2 验收 |

### 9.2 P0 工作包拆解

| 工作包 | 内容 | 依赖/产出 |
|---|---|---|
| WP0 设计与规范 | 新增 ADR-0036（脚本链路重做+旧数据清理，替代 ADR-0030）、ADR-0037（效果归因口径，修订 ADR-0029）；更新 `docs/modules.yaml`、`docs/adr/README.md`、ROUTES/MOCK 文档 | 先评审确认 |
| WP1 数据清理与模型 | 迁移：新表、R/N 编号、K 种子、drop 旧表；删除旧后端模块/路由/任务/CLI/测试；前端删旧 scripts 组件与 API；新表 ORM/service | 依赖 WP0；单次发布，不可先清理后上新 |
| WP2 后端 API | `/content-scripts`、`/compliance/*`、`/card-submissions`、`/review-orders`、`/work-orders`、`/deliverables` 及状态机校验、权限门控、限流 | 依赖 WP1 |
| WP3 跨端 inbox 前置 | 云端 inbox service todo 接口 + `ref_key` 列；创意服 RemoteNotificationSender/RemoteTodoWriter；`.env` 配 `INBOX_SERVICE_TOKEN`；事件接入 | 云端先于创意服部署 |
| WP4 前端页面 | 创意脚本列表/写作台、卡审台、审稿台、制作单、成片；ItemDetail 引用入口改造；导航/权限路由；旧测试清理 | 依赖 WP2 契约 |
| WP5 契约/验证/上线 | export-openapi → gen:routes → gen:mock-coverage；test_migrations head、权限/页面测试、新后端与前端单测；生产备份与迁移清理；端到端验收脚本 | 依赖 WP1–WP4；生产删除需再次确认 |

### 9.3 P0 验收标准

1. **清理验收**：旧脚本 9 张表已 drop 且数据为空；旧 `/teardown/creative-scripts` 等接口从 OpenAPI 消失、调用 404；旧页面组件/路由/测试清理完；`/teardown/scripts` 打开新创意脚本页；拆解/对比/AI 洞察/翻拍/内容复盘/表现分析/数据复盘/混剪/消息中心回归通过。
2. **脚本验收**：新建空白脚本 → 保存 v1 → 修改保存 v2；可查看/对比版本；每段有 A/B/C/D 字段、对标引用（N 报告 + R 条目 + 镜头时间码）与「派给谁」；报告页「引用到脚本/按报告生成骨架」可预填进新脚本；改稿/已送审版本不可覆盖。
3. **卡审验收**：K 规则可维护/导入（初版由旧 `script_audit` 规则迁入）；写稿实时提示按段+字段返回；高/中风险未清零时提交 Q 被后端拒绝；Q 通过后版本才出现在审稿队列；驳回后可改稿新版本重新预检。
4. **审稿验收**：队列只显示 Q 通过版本；三关 + 6 项检查单全部勾选才能通过；通过冻结版本；退回必须带段+字段批注；通过版本才可建制作单；无「全部通过」入口。
5. **制作单/成片验收**：W 只绑定 Q/P 双通过版本；按段记录做法/执行人/状态；可从资产库选已有素材；F 回填编号/链接/实际做法；从任意 F 在 3 步内查到 W → P → Q → S·v → N/R 时间码。
6. **消息待办验收**：提交 Q、Q 驳回、P 退回/通过、W 派发产生对应站内信/待办（铃铛未读数增加，链接可跳到对应新页面）；完成/关闭后待办关闭；创意服通过远端 token 调通云端（未配置时不影响业务）。
7. **工程验收**：`scripts/check_agents.py`、ruff、mypy（工作台仅既有旧错）、`pytest` 相关+全量（迁移/契约/装配涉及，按规则跑全量）、前端 typecheck/lint/test/build 通过。

### 9.4 P1/P2 验收概要

- P1 按 V9.2 P1：成片改词/花字/贴纸违规能被复检拦下；K 新增词条（含历史导入）能扫出在制命中；高风险一键替换且重检通过；例外表不误报、有留痕；制作单每段可追素材来源与 M-ID；组长 2 次点击内定位驳回/审稿超时/返工/未回填。
- P2 按 V9.2 P2：每条复盘按账号×品类标准逐项判并给出动作/回写；能说清哪类人群/哪条素材贡献（在数据可得范围内）；每个「继续测」有实验单与到点结论；每条结论有动作、负责人、验收；加投/暂停能追到运营提报 O、拍板与执行。

---

## 10. 契约、文档与测试改动清单

- **新增 ADR**：`docs/adr/0036-*.md`（V9.2 脚本与审核链路重做 + 旧脚本库清理，替代 ADR-0030 的实现状态说明）、`docs/adr/0037-*.md`（投放数据 × 拆解报告特征归因，修订 ADR-0029）；同步 `docs/adr/README.md`。
- **文档**：`docs/modules.yaml`（teardown 能力/reuse_hint 更新：脚本、卡审、审稿、制作单、成片；inbox 端口远端化说明）、`docs/ROUTES.md` / `docs/ROUTES_CREATIVE.md`、`docs/MOCK_COVERAGE.md`、`docs/PERMISSION_PAGES.md`（如涉及）。
- **契约生成物（禁止手改）**：`api/docs/openapi.json`、`api/docs/API.md`、`studio/src/shared/api/schema.ts`、`studio/src/shared/api/permissions.ts`、路由/mock 覆盖；执行 `app.exe export-openapi`、`npm run gen:routes`、`npm run gen:mock-coverage`。
- **后端测试**：新脚本版本/引用/权限、卡审规则与预检阻断、Q/P/W/F 状态机与非法流转拒绝、旧表 drop/迁移 head、inbox service todo 接口与 token 校验、远端端口注册/降级返回中性值、拆解/复盘回归；`test_migrations.py` head 更新；`test_pages.py`/`test_permission_coverage.py` 更新。
- **前端测试**：新页面交互（版本切换、实时提示、Q/P 操作、检查单禁用逻辑、W/F 回填、谱系展示）；ItemDetail 引用入口；删旧脚本测试。

---

## 11. 风险与待确认小项

1. **旧数据清理**：方案按「旧表直接 drop、数据清空」写；生产执行前会备份旧表并提供确认窗口；若要求保留备份恢复能力，需在备份保留策略上确认。
2. **跨端 inbox 依赖**：云端先发 service 接口与 `inbox_todos.ref_key` 迁移，创意服配同一 `INBOX_SERVICE_TOKEN` 后再发创意服；否则待办/通知不会产生（业务不报错但无提醒）。
3. **卡审初始规则**：默认把 `script_audit.py` 现有规则迁为 K 种子；历史两份卡审 Excel（11.28 卡审点 / 素材卡审记录）是否 P0 导入由内容管理提供表格；规则引擎支持 literal/variant/regex，P1 再加 AI 语义与豁免表。
4. **05 已有素材**：P0 默认从现有资产库 `library_assets` 手动选；如果要求 P0 就按框架+段位自动匹配的「自建分镜库」，需把 P1 的分镜库视图/匹配度提前并确认数据来源（资产库 / 混剪镜头库 / 新上传）。
5. **开头实验室**：默认 P0 下线旧入口（不复用旧脚本库代码），复盘底层数据保留，P2 再评估挂回数据复盘；若希望立即保留入口，可单独把它迁到 `/yyt/review/openings`（低成本）。
6. **旧脚本历史数据**：已确认直接清理；现有 `README`/ADR-0030/演示页等文档同步标注作废或删除（`docs/SCRIPT_LIBRARY_DEMO.html`、`docs/SCRIPT_LIBRARY_TASKS.md` 等未跟踪文件不动）。
7. **效果归因数据边界与人群画像（2027-01-02 更新）**：报告能给出开头/卖点/段位/标签特征，但**投放数据没有镜头/单素材粒度**；P2 做 12 复盘台时按成片×报告特征核对口径，不对外宣称单素材级归因。**人群画像**：用户要求拆解报告增加结构化人群画像（投放实际数据、历史按需回填；无数据时显示「暂无投放人群数据」并保留现有「视频人群」）；核查 yyt-cli 2.0.17 无人群/画像/受众相关素材接口、千川开放平台数据报表目录无短视频素材级受众接口（仅直播间用户洞察、DMP 人群包/定向预估等）且仓库无千川开放平台凭证，2027-01-02 确认**暂缓，等数据源明确**；恢复所需任一材料：可用千川人群接口文档+授权凭证 / 千川后台受众导出 Excel/CSV 样例 / yyt-cli 补齐人群查询能力。
8. **飞书加急**：仍受飞书应用权限（99991672）阻塞，与本方案无直接依赖；P1 做 SLA 自动加急前需先让用户侧开通权限。
