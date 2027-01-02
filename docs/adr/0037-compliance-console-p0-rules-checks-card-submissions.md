# ADR-0037：卡审台按 V9.2 10 落地 P0（规则库 K、文案预检与送审单 Q）

- 状态：**已接受**（2027-01-02，用户确认第二批「卡审台」复述口径）
- 实现状态：**已实现（第 2 批：卡审台文案版）**（2027-01-02；画面审 / AI 语义 / 豁免 / 完整统计待后续）
- 领域：creative · teardown
- 关联：ADR-0036（创意脚本按段脚本与只增版本快照）、ADR-0029（效果归因只到成片级）

## 背景

- 第一批「创意脚本」已能按段写稿、存不可变版本并从拆解报告引用对标，但写稿时无法检查违禁词/违规表达，提交前没有硬性拦截，也没有送审记录。
- 旧代码只有 `apps/creative/api/src/modules/teardown/script_audit.py` 里 12 条写死在拼装生成流程里的正则规则（文案 8 条 + 画面提示词 4 条），没有规则库管理、按段定位、正式预检记录与送审单；旧脚本库整条链路下线后它已无人调用。
- V9.2「10 卡审台」设计包含文案预检、画面帧审、OCR、AI 语义、画面库、历史问题库、一键替换、例外表、平台回传、变更影响扫描等一屏能力；按已确认口径与分期，**P0 只做文案（口播/字幕/标题）预检 + 规则库 K + 送审单 Q**，并按单页批次保持闭环。

## 决策

1. **本批范围**：卡审台页面 `/teardown/compliance`（规则库 K、预检工作台、送审队列 Q）＋ 创意脚本写作台联动（实时卡审提示、提交卡审、当前版本最新 Q 状态）。不做画面审/抽帧/OCR、AI 语义、画面库、历史问题库、一键替换、例外/豁免表、平台自动回传、规则变更扫描在制、成片复检、完整统计报表；不做消息中心待办/站内信、岗位角色扩展；不做审稿台/制作单/成片。
2. **数据模型（迁移 `e3b9a1c7d5f2`，5 张新表）**：
   - `teardown_object_sequences`（`kind`, `next_value`）：事务内行锁取号，本批生成 `K-0001`、`Q0001`；**脚本暂不补 `S####` 编号**（待后续需要谱系的批次统一补），规则与送审单编号保持固定宽度便于展示与引用。
   - `teardown_compliance_rules`：`code`、`violation_type`、`risk_level`（high/medium/low）、`platforms` / `industries` JSON（空=通用）、`match_type`（literal/variant/regex）、`terms` JSON、`field_scope` JSON（voiceover/subtitle/title/visual_prompt）、`basis_case`、`safe_replacement`、`effective_from/to`、`status`（active/inactive）、`source_channel/source_ref`、`history_hits`、`maintainer_id`、时间戳。
   - `teardown_compliance_checks`：正式预检记录（`script_id`、`version_id`、`trigger=formal`、`rule_count`、`high/medium/low`、`passed`、`created_by`）；实时预检不落库。
   - `teardown_compliance_hits`：命中明细（`check_id`、`rule_id`、`risk_level`、`segment_key`、`field`、`matched_text`、`quote`、`suggestion`、`status` 等），按「段 + 字段」定位。
   - `teardown_card_submissions`：送审单 Q（`code`、`script_id`、`version_id`、`platform`、`account`、`precheck_id`、`status` ∈ pending_submit/submitted/approved/rejected、`submitted_by/at`、`result_by/at`、`reject_text`、`reject_attachments` JSON）。
3. **规则种子与旧文件清理**：迁移把旧 `script_audit.py` 的 12 条 `AUDIT_RULES` 按 legacy `rule_id` 迁为 K 表初始行（`source_channel=historical`、`source_ref=legacy rule_id`、`match_type=regex`，正则/违规类型/依据/改法逐字核对一致）；文案类 8 条 `field_scope=["voiceover","subtitle","title"]` 本批生效，画面提示词类 4 条 `field_scope=["visual_prompt"]` 只入库、P0 不参与预检；风险等级按条款严重性预填（可在页面调整）。旧 `script_audit.py` 删除。
4. **预检引擎与处置口径（唯一写点 `compliance_engine.py`）**：
   - 只扫三个文本字段：标题（脚本主表 `title`，独立一条 `segment_key=""`）、每段口播（`content`）、字幕（`subtitle`）；`visual_prompt` 规则跳过。
   - 只评估 `status=active` 且当前日期在生效期内的规则；literal/variant 按不区分大小写的子串匹配（variant 是预先列出的写法变体，不做模糊推测），regex 使用 `re.I`；命中带原文摘录与安全替代建议，按风险高→低、段 A→D（标题最后）、字段口播→字幕→标题排序。
   - 处置：**高风险必须改、中风险必须改**（P0 不做豁免表/留痕）、低风险仅提示；`high+medium==0` 才 `passed=true`，低风险不阻断提交。
   - 实时预检 `persist=false` 不落库（写作台防抖约 450ms 自动调用）；正式预检 `persist=true` 对具体版本快照落库并生成 check + hits。
5. **送审单 Q 状态机**：创建 Q（`POST /card-submissions`）时后端对目标 `version_id` **重新跑一次正式预检并落库**（不信任前端已有结果或旧预检）；若未通过返回 409 `InvalidState`（details 带 checkId 与高/中/低计数），不创建 Q、不产生半条记录；通过则取号 `Q0001` 起、状态 `submitted`（审核中），绑定该次 `precheck_id` 并记录提交人/时间。只有 `submitted` 的 Q 可录入结果（通过 / 驳回），驳回必须填写驳回原文、可选最多 10 条截图链接；结果录入后不可更改；`pending_submit` 状态保留在模型/端值中供后续细分「待提交→提交」流程，本批创建即提交。同一版本可多次送审，结果按 Q 记录留痕；Q 通过是下一批「审稿台」队列的入口条件（本批不建 P）。
6. **权限与页面**：新增页面码 `page:teardown-compliance`（卡审台，路由 `/teardown/compliance`）与权限点 `teardown:compliance_manage`（维护 K 规则、录入 Q 结果）；查看规则/预检/送审单与执行预检沿用 `teardown:read`；提交送审沿用 `teardown:script_write`。内置 `editor` 默认加入 `teardown:compliance_manage` 与页面码，`viewer` 默认加入页面码但只读；`teardown:script_write` 与 `teardown:read` 的页面归属补上 `page:teardown-compliance`。所有新接口登记在 `core/creative_catalog.py` 与路由依赖中，契约由 `app export-openapi` 生成。
7. **批量导入规则**：`POST /compliance/rules/import` 接收原始 xlsx（第一张表）或 CSV/TSV 字节流（`X-File-Name` 编码文件名）；第一行表头，必需「违规类型」「词条」，可选风险等级/匹配方式/作用字段/平台/行业/依据案例/安全替代/生效开始/生效结束/状态；词条多值用分号或换行分隔（保留正则内 `|`）。先整批解析与校验，全部合法才在单个事务中创建；任意一行非法或非法正则整批拒绝；导入规则 `source_channel=import`、`source_ref=文件名`。
8. **前端**：卡审台三栏（规则库 K / 预检工作台含临时文本试跑 / 送审队列 Q）。规则库支持搜索、全部/高风险/画面类/已下架筛选、新建/编辑/上下架与导入；预检工作台支持选脚本+版本预检/正式预检并显示最近正式预检与命中；送审队列按状态筛选，管理员可通过/驳回。写作台右侧显示实时卡审提示与当前版本最新送审单状态/驳回原文；顶部「提交卡审」在有未保存修改时禁用，弹窗填平台/账号后提交，预检未通过时保留弹窗并展示后端错误。无管理权限时规则库不可编辑、送审队列不显示操作按钮。
9. **接口清单**（前缀 `/api/v1/teardown`）：`GET/POST /compliance/rules`、`PATCH /compliance/rules/{id}`、`POST /compliance/rules/import`、`POST /compliance/checks`、`GET /compliance/checks`、`GET /compliance/checks/{id}`、`GET/POST /card-submissions`、`GET /card-submissions/{id}`、`POST /card-submissions/{id}/result`；写接口均带 `rate_limit`。

## 否决的替代方案

- **只做规则库+预检，不做送审单 Q**：否决。没有 Q 的提交/审核/驳回留痕，卡审不闭环，下一批审稿台也没有入口条件。
- **中风险允许人工豁免（沿用 V9.2 完整例外表）**：否决。豁免表、留痕与防假阳性是 P1 范围，P0 以「高风险/中风险必须清零」为硬闸门，避免无审计线索的放行。
- **创建 Q 时只信前端已跑过的预检结果，不重新预检**：否决。版本可能已更新、预检可能过期或被绕过；不变量必须落在后端唯一写点，提交时 fresh formal 预检。
- **保留 `script_audit.py` 内存规则，不做 K 表与导入**：否决。需要可维护、可上下架、可导入、按字段生效的规则库；旧规则是仅用于拼装生成的死代码，迁成种子后即可删除。
- **本批一起做画面审/抽帧/OCR/AI 语义**：否决。依赖抽帧与视觉/模型能力、成本与验收面大幅膨胀，违反「单页批次、先闭环」与 P0 边界。
- **本批一起做消息中心待办/站内信打通**：否决。需要云端 inbox service 新接口、创意服远端端口与跨端配置，改动面跨产品且不影响卡审台自身闭环；后续单独批次再做。

## 后果

- 正面：脚本写完后有实时提示与硬性合规拦截；规则库可维护/导入/上下架；正式预检与送审单 Q 全程留痕（绑定具体版本与预检记录），被驳回后改稿新版本重新送审；为第 3 批审稿台留好「仅 Q=approved 的版本可进入」条件。
- 代价与运营前提：
  - 迁移 `e3b9a1c7d5f2` 新增 5 张表并写入 12 条 K 种子规则（文案 8 条生效、画面 4 条入库不参与预检）；旧 `script_audit.py` 删除（不再参与拼装生成，旧拼装链路已在第一批清理）。
  - 新权限 `teardown:compliance_manage` 与页面码 `page:teardown-compliance`：内置 editor 由启动时权限同步获得；自定义角色需管理员在云端「用户与权限」授予；viewer 仅只读查看。
  - 本批不提供脚本 `S####`、拆解条目/报告 `R/N` 编号、Q 待提交两步流程、消息待办与画面/AI/豁免能力；低风险不阻断提交但会展示在命中列表。
- 验证：后端 `api/tests/test_teardown_compliance.py`（规则 CRUD/导入、实时/正式预检、Q 提交/驳回/通过、权限与越权）、`api/tests/test_migrations.py`（新 head、5 表与 12 条种子规则）；前端 `apps/creative/studio/src/features/teardown/compliance/CompliancePage.test.tsx`、`content-scripts/ContentScriptDeskPage.test.tsx`、`registry.test.ts`；契约/路由/mock 覆盖生成与 `scripts/check_agents.py`。
