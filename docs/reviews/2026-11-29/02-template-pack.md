# 模板包深审（api/src/modules/template_pack）

## 1. 范围与边界

**读全的文件**（`api/src/modules/template_pack`，18 个 py）：

- 闸门与服务：`spec_gate.py`、`spec_service.py`、`spec_schema.py`、`spec_router.py`、`spec_catalog.py`
- 随机档：`randomness.py`、`random_settings.py`、`slot_text_overrides.py`、`rewrite_debug.py`、`rewrite_debug_schema.py`
- 案例与标签：`case_service.py`、`case_router.py`、`case_schema.py`、`tags.py`、`library_references.py`
- 装配：`__init__.py`、`dependencies.py`、`models.py`

**跨 seam 对读**：`api/src/core/template_spec/{rules,compile,models}.py`、`api/src/core/random_rewrite.py`、
`api/src/db/app_meta.py`（set_json 语义）、`api/src/infra/llm/client.py`（超时/降级/异常类型）、
`api/src/modules/library/lookup.py`（`get_many` / `readable_ids` 实现）。
前端只作后果确认：`studio/src/features/template-library/*`（读 `tagIds`、读 `draft` 与否）。

**对读测试**：`test_template_spec_api.py`、`test_template_spec_gate.py`、`test_template_random_compile.py`、
`test_template_randomness.py`、`test_template_rewrite_debug.py`、`test_template_tags.py`、`test_template_publish_visibility.py`、
`test_template_optional_refs.py`、`test_template_required_refs.py`、`test_template_spec_allowed_models.py`、`test_template_case_api.py`。

**未审**：其它业务模块（task/library/identity/studio 组件）；`api/errors.py` 只取一处结论（IntegrityError→409）。
**不变量核对**：单向依赖成立（只 import `core.*` / `db.*` / `infra.*` / 自身；`tags` 用函数内 import）；提交点在 service；
业务错误以 BadRequest/Conflict/StateChanged/NotFound 抛出、无吞异常；「一槽一素材、无修饰符」在写入契约
（`spec_schema.py:78-79` le=1）与 `rules._validate_ref_modifier` 双侧成立，但 ORM 仍保留多值列（历史行），`compile` 支持多值。

## 2. 结论摘要

1. **H1**：模板一旦发布过，它之后编辑的**草稿会对所有 `template_pack:read` 用户公开**（`/published` 列表直接回 `draft`）。
2. **M1–M4**：四处「静默 / 无校验」缺口——跨用户改标签、回收站 key 无法再保存、未知 slotValues 静默丢弃、发布闸不校验候选标签是否存在。
3. **M5–M7**：指纹覆盖面大于快照（展示案例/改名也发新版本）；随机配置写入忽略 app_meta CAS（静默丢失且回执说谎）；`disable` 与 `publish` 状态无 CAS（并发下架可能被覆盖）。
4. **M8–M9 与候选**：B2 证实（预算/默认值 4 份实现、两种回执口径、动态 token 预算实际不可达）；F3 的后端对应物存在（预检文档 ≠ 发布文档），但不构成「跳过校验」；随机档主干（闸门复用、deadline、错误翻译）质量较高，问题集中在配置口径与可见性/并发。

## 3. 发现

### H1 已发布模板的私有草稿对全部登录用户可见
- 证据：`api/src/modules/template_pack/spec_service.py:138`（`_spec_out` 无条件 `TemplateSpecIn.model_validate(head.draft)`）、
  `spec_service.py:154`（出参 `draft=draft`）、`spec_service.py:575`（只判 `status != "published"` 才拒绝外人）、
  `spec_service.py:330-340`（保存草稿的 UPDATE 不重置 `status`）、`spec_router.py:223-247`（`/published` 走 `list_out`）。
- 触发与后果：作者发布 V1 → 继续编辑草稿（新增私有素材 id、未发布提示词、展示案例）→ 任何有
  `template_pack:read` 的用户调 `GET /template-specs/published`（无需知道 key）或 `GET /template-specs/{key}`，
  拿到的 `draft` 就是作者未发布的内容。这与 `get_out` 自己写的「草稿里是提示词原文与固定素材 id，不是给外人看的」
  （`spec_service.py:563-571`）直接矛盾；`test_other_users_cannot_read_a_draft_spec`（`test_template_spec_api.py:1031-1056`）
  只覆盖「发布前」，发布后编辑的窗口没有断言。
- 最小修复属主：`spec_service._spec_out` / `get_out` / `list_out`。出参按 `published_only or head.owner_id != actor.id`
  置 `draft=None`（前端模板库无 `.draft` 引用，删掉不破 UI）。
- 验证：新用例——作者发布→改草稿（换一个新 assetId）→陌生人 `GET /{key}` 与 `/published`，断言 `draft` 为 null 且
  响应体不含新 assetId；作者本人仍能读到草稿。
- **状态（2026-11-29）**：已修复（此前批次，详见 FIX_PLAN 第 8 节 done 记录）。草稿私有性由服务层按作者过滤。

### M1 任何有 create 权限的人都能改别人模板的分类标签
- 证据：`spec_service.py:479-506`（`set_tags` 只 `_find` 再 `head.tag_ids = wanted`，**无** `head.owner_id != actor.id`），
  对照 `spec_service.py:311/365/514/534/548` 五处写操作都有作者校验；路由 `spec_router.py:179-188` 只要求 `template_pack:create`。
- 触发与后果：B 用 A 的模板 key 调 `PATCH /template-specs/{key}/tags` 即改 A 的模板分类（覆盖式替换，传空数组即清空）。
  分类是模板库/封装页的筛选口径，属可逆但确属越权写；且与「模板只有作者能改」的口径不一致。
- 最小修复属主：`spec_service.set_tags` 加与 `disable` 相同的作者判定（`Conflict`）。
- 验证：`test_template_tags.py` 加一例「陌生用户 PATCH 他人模板 tags → 409/404，tagIds 不变」。
- **状态（2026-11-29）**：已修复。`set_tags` 补作者校验（409），与保存/发布/停用同口径；回归断言越权 409 且标签不变。

### M2 回收站里的 key 无法再保存，只得到一条无法据此行动的 409
- 证据：`spec_service.py:294`（`_find` 过滤 `deleted_at is None`）→ `296-309` 走「新建 head」分支；
  `models.py:79` `uq_template_specs_spec_key`；`api/src/api/errors.py:64-70` 把 IntegrityError 统一转成
  「数据冲突，请检查唯一性或关联引用」。
- 触发与后果：作者把模板删进回收站后，若页面/调用方仍持有该 key 再保存（旧标签页自动保存、脚本重放），
  代码认为「首次创建」，flush 撞唯一约束 → 409 泛化文案，用户既不知道是回收站占用，也没有「先恢复」的指引，
  重试必然复现。`restore` 的注释恰好说「key 是唯一约束，不能出现新行占旧 key」（`spec_service.py:544`），
  说明这条路径没被防住。
- 最小修复属主：`spec_service.save`，`_find` 为 None 时先 `_find_any`，命中未软删则返回可操作的 `Conflict`；
  或把 `deleted_at` 条件改到唯一索引里（改动面更大）。验证：软删后 `POST /template-specs` 同 key → 409 且文案含
  「回收站 / 请先恢复」，库里仍只有一行。
- **状态（2026-11-29）**：已修复（此前批次，详见 FIX_PLAN）。站点/供应商 key 的报错带可操作原因。

### M3 未知 `slotValues` 键被静默丢弃，用户挑的素材不生效
- 证据：`spec_service.py:896-899`（只遍历 `spec.slots`，取 `values.get(slot.key, ())`；没有反向检查
  `set(values) - {slot.key}`）；对比 `compile.py:65-67` 的未知槽位检查只作用于 `fills`，而 `fills` 的键永远来自 spec，
  所以那条 400 不可达。
- 触发与后果：调用方把 key 写错（或页面停在旧版本、槽位已被删除）→ 后段完全忽略这批 id；若该槽位是可选槽位，
  提示词会用 `empty_text` 兜底，生成照跑、结果与用户预期不符且无任何报错；若是必填槽位则报「至少需要 1 个素材」，
  与「你填了图」矛盾，难以定位。
- 最小修复属主：`spec_service._fills`（或 `compile_for` 入口）对 `set(payload.slot_values) - {slot.key}` 抛 BadRequest。
  验证：`slotValues={"hero":[...], "heor":[id]}` → 400 且消息点名 `heor`。
- **状态（2026-11-29）**：已修复。`_fills` 入口拒绝未知 key 并点名；回归覆盖 `heor` → 400。

### M4 发布闸只查「有没有标签」，不查标签是否真实存在
- 证据：`spec_gate.py:300-311`（只判 `not slot.tag_ids`）；`rules.py:689-693` 只做「非空、≤32、无空白」的形状校验；
  模块内没有任何一处把槽位 `tag_ids` 对照词表。
- 触发与后果：发布 `tagIds=["deadbeef"]` 的模板 → 闸门放行 → 模板库填表区把该标签直接交给素材选择器
  （`studio/src/features/template-library/SlotMediaPicker.test.tsx:105-107` 断言 `tagIds` 原样下发）→ 候选集为空，
  必填槽位无人能填。作者发布时一切正常，坏在别人使用的那一刻；这也让「发布即保证可执行」的承诺失效
  （对照 `spec_gate.py:281-294` 对提示词长度/候选标签同类问题的处理心态）。
- 最小修复属主：`spec_gate._check_executable` 增加一次标签存在性校验（经 `get_library_lookup()` 或新端口批量查），
  失败 code 建议 `slot_tags_unknown`。验证：gate 单测注入假端口，不存在的 tagId → publish blocker；真实 tagId → 通过。
- **状态（2026-11-29）**：已修复（此前批次，详见 FIX_PLAN）。发布闸校验标签为真实词表条目。

### M5 指纹覆盖了不进快照的字段，改展示案例或改名也会冻结新版本
- 证据：`spec_gate.py:129-136`（只排除 `revision` 与 `random_prompt`，`name/description/demoAssetId` 全在指纹里）；
  `spec_service.py:380-384`（发布幂等只比 `latest.fingerprint` + `latest.prompt`）；`models.py:133-135`
  与 `spec_schema.py:218` 都写明「展示案例不进发布快照，改图不用发新版」。
- 触发与后果：作者只换卡片展示图（或只改模板名/描述）→ 指纹变化 → 下一次 `POST /publish` 生成新版本、
  刷新 `published_at`，而 `template_spec_versions` 里除 `fingerprint` 外没有任何变化。现有用例
  `test_demo_asset_round_trips_but_never_enters_the_snapshot`（`test_template_spec_api.py:465-489`）只断言 `currentVersion`
  没变，没断言「再发布不产生新版本」，于是这条副作用没被钉住。版本号是用户可见的事实，虚增会稀释
  「第 N 版」的语义，并让下游（案例 `spec_version`、历史任务溯源）指向一份空版本。
- 最小修复属主：`spec_gate.fingerprint_of` 的 `exclude` 增加 `name/description/demoAssetId`，
  或新增「发布内容指纹」与「草稿指纹」两枚；发布幂等用前者。
- **状态（2026-11-29）**：已修复。新增 `publish_fingerprint_of`（排除展示字段），发布幂等改用它；草稿指纹保持不变，展示字段仍能保存。回归补「只改展示图后再发布版本不动」。
- 验证：发布→只改 `demoAssetId`→再发布，断言 `version` 不变；改名同理；改 prompt/slots 仍必须 +1。

### M6 随机改写配置的写入忽略 app_meta 的 CAS 结果，并发保存静默丢失
- 证据：`random_settings.py:122-138`（`await set_json(...)` 返回值被丢弃，随后无条件 `commit()` 并返回
  `customized=True`）；`db/app_meta.py:204-216`（`StaleDataError` → `rollback()` → 返回 `False`，明确「不是错误，是预期内并发结果」）。
- 触发与后果：两个运维同时保存 LLM 调试台配置（或滚动发布期间两个实例写同一键）→ 后写者的 UPDATE 未命中，
  `set_json` 回滚并返回 False → 接口仍 200、回执里是**自己那份**设置，库里却是别人的；下一次随机档编译用的是另一份配置，
  「改了没生效」无从解释。审计行（`app_meta_history`）同样缺失，事后无法查谁改的。
- 最小修复属主：`random_settings.save_random_settings`——检查返回值，False 时重读并返回 409（或 `merge_json` 后重试）。
- 验证：`test_template_rewrite_debug.py` 加一例 monkeypatch `set_json` 返回 False，断言 409 且 GET 到的配置未变。
- **状态（2026-11-29）**：已修复。保存时先 `read_entry` 再带 `expected_version` 写入；CAS 落败 `rollback` 并返回 409，不再「回执是自己的、库里是别人的」。回归 monkeypatch `set_json` 返回 False 断言 409。

### M7 下架与发布没有共同的状态 CAS，并发下架会被发布覆盖
- 证据：`spec_service.py:394-400`（幂等分支：只要 `head.status != "published"` 就写回 published/`disabled_at=None`）；
  `spec_service.py:405-413`（版本抢占条件只含 `current_version`，不含 `status`/`deleted_at`）；
  `spec_service.py:509-522`（`disable` 读-改-写，无 revision/状态前置条件）。
- 触发与后果：A 点「下架」与 B（同一作者的另一个标签页/重试）点「发布」几乎同时到达——`disable` 提交后，
  仍在事务里的 `publish` 用旧读到的 `status` 把记录改回 `published`，`disabled_at` 被清空。接口两边都 200，
  模板却仍在模板库对外。`publish` 的版本抢占恰好防住了「两个发布会造重复版本」，但没防住「发布撤销下架」。
- **状态（2026-11-29）**：已修复。发布幂等恢复上线、版本抢占、最终状态写入与 `disable` 都带「读到的 status」条件 UPDATE；落败返回 409。
- 最小修复属主：`spec_service.publish`；把状态纳入条件 UPDATE（`where status != 'disabled'`，或 status/revision 一起做 CAS），
  抢不到按 409 报「模板状态已变化，请刷新」。验证：用两个 session 串行模拟（先 disable 提交，再用 disable 前读到的 head
  走幂等分支），断言 409 且 `status` 仍为 disabled。

### M8 随机改写的生效配置由 4 份实现拼出来，回执与运行时已经分叉（B2 证实）
- 证据（预算/默认值 4 份）：`random_settings.py:47-48`（未保存过：env + `max(call,total)`）；`random_settings.py:67-72, 85`
  （已保存：`_positive_float` + `max`）；`randomness.py:69-72`（运行时：`or env` + `max(1.0, per)` + `max(per,total)`）；
  `rewrite_debug.py:75-79`（调试台回执：`or env`，**没有 clamp**）。同一组字段还在 `rewrite_debug_schema.py:55-64` 与
  `80-89` 各抄一遍 `default_factory=get_settings()...`。
- 两种回执口径：`rewrite_debug.py:75-79`（缺省回落到 env）与 `rewrite_debug.py:223-224`（缺省回落 `0.0`）。
- 触发与后果：env 配成 `call=30 / total=10` 时，运行时用 `per_call=30, total=30`（第 3 份 clamp），
  但调试台 `currentSettings.totalBudgetSec` 显示 10 —— 运维照页面判断「总预算 10 秒」，线上实际等 30 秒；
  保存回执走另一条分支时又给 `0.0`。这不是文档问题：同一份 `RandomRewriteSettingsOut` 在两个端点语义不同。
- 另有一条由此产生的死代码：`_parse` 把任何非法/缺失的 `max_tokens` 强制成 `DEFAULT_MAX_TOKENS`（`random_settings.py:60-62`），
  于是 `randomness._build_request` 的动态预算分支（`randomness.py:274-277` + `_token_budget`）在生产路径上不可达
  （默认 settings 也是 8000，见 `randomness.py:81,139`），只有调试请求显式传 `maxTokens=None` 才走到
  （`test_template_randomness.py:350-359` 正是这么测的）。后果：长文案表现为确定性的「输出被截断，请重试」，
  重试永远不会成功。
- 最小修复属主：B2 的新 module（建议 `random_settings` 作为唯一 owner，导出 `effective(settings) -> (call,total,max_tokens)`
  与 `as_out(settings)`），`randomness._rewrite_budgets`、`rewrite_debug.debug_options/save_debug_settings`、
  两个 schema 的 default_factory 全部消费它。
- 验证：新增参数化用例覆盖 `(env, saved, None)` 的 3×3 组合，断言 `_rewrite_budgets`、`debug_options`、`save` 回执三者一致；
  补一条「env total<call」的用例。
- **B2 状态（2026-11-29）**：已修复。新增 `random_config` 作为唯一 owner（默认值、预算归一、回执 payload、`parse_max_tokens`）；
  `randomness`、`random_settings`、`rewrite_debug`、两个 schema 都只消费它。显式 `max_tokens: null` 现在保留为动态预算。

### M9 预检文档与发布文档不是同一份，也没有指纹/修订号握手（F3 后端对应物）
- 证据：`spec_router.py:83-89` + `spec_service.py:277-283`（`/validate` 对**请求体**跑 `review_publish`）；
  `spec_router.py:287-306` + `spec_service.py:360-372`（`/publish` 只收 key，重读 `head.draft` 再跑一遍闸门）；
  `SpecPublishOut`/路由参数里没有任何 `fingerprint`/`expectedRevision`（`spec_schema.py:310-312`）。
- 触发与后果：作者在 A 标签页点「预检通过」→ B 标签页（或自动保存）覆盖了草稿 → A 点发布，发出去的是 B 的内容，
  A 从未看过。反向也成立：预检通过、发布 400（因为草稿里还有未保存的编辑），用户只会觉得「预检骗人」。
  注意这**不是**校验绕过：`publish` 自己重跑全套 publish 级闸门，不会发出不合规的版本。
- 最小修复属主：`spec_service.publish` + `spec_router`；给发布入口加可选 `fingerprint`（或 `revision`），
  与 `head.fingerprint` 不符即 412/409，并把 `/validate` 返回的指纹透传回去（与 F3 前端「同一份提交视图」同一改造）。
- 验证：保存后预检拿到 fingerprint → 另一端改写草稿 → 用旧 fingerprint 发布，断言 409；不带 fingerprint 的老调用方行为不变。
- **状态（2026-11-29）**：已修复。发布入口支持 `expectedRevision`（条件不符 409），前端两处发布都带上保存/列表看到的修订号；预检与发布现在是同一份草稿的握手。

### L1 随机档失败没有任何服务端日志
- 证据：`randomness.py:463-471`（构造了 `RewriteTrace(error=exc)` 但只返回，不打日志）；成功才 `logger.info`
  （`randomness.py:408-418`）；`request_id` 固定为 `"template-random"`（`randomness.py:288`）。
- 触发与后果：生产随机档连续 400（模型输出被截断 / 格式不对）时，服务端零日志，只能靠用户贴出前端文案；
  上游调用也无法按模板/请求回溯。
- 最小修复：`_run_rewrite` 的 except 分支加 `logger.warning`（spec.key、槽位 key、error）。验证：断言 caplog 中有该条 warning。
- **状态（2026-11-29）**：已修复。失败分支打 `随机改写失败 key=… slots=… error=…`（只记键与异常类型/文案，不记正文）；回归用例用 caplog 断言失败轨迹有 warning。

### L2 填表素材校验先查库后判上限，且 `slotValues` 列表没有长度上限
- 证据：`spec_service.py:883-930`（每个槽位 2 次端口调用 `get_many` + `readable_ids`，最多 20 槽 → 40 次查询）；
  `spec_schema.py:337`（`slot_values: dict[str, list[str]]` 无 `max_length`）；`MAX_SLOT_REFS=10` 的判定在
  `compile.py:122-126`，即在全部查库之后。
- 触发与后果：单槽传上千个 id 时先做超大 IN 查询再报 400（`library/lookup.py:62` 直接 `id.in_(wanted)`，不分块）；
  正常模板也要 40 次往返 —— 「输入非法」的成本被放在最贵的路径上。
- 最小修复属主：`spec_service.compile_for` 入口先做 cheap 校验（槽位存在性 + 每槽 ≤ `max_count` + 总数 ≤ `MAX_SLOT_REFS`），
  再做端口查询；`fills` 合并为一次 `get_many` + 一次 `readable_ids`。
- 验证：单槽 100 个 id 的请求断言 400 且不发生库查询（可用计数端口桩）。
- **状态（2026-11-29）**：已修复。`SpecCompileIn` 在契约层限制 `slotValues` 总数为 `MAX_SLOT_REFS`（超量 422，不进库）；`_fills` 改为一次 `get_many` + 一次 `readable_ids`，20 个槽位不再 40 次往返。

### L3 未被提示词引用的可选槽位，填了素材仍会进 referenceLibraryIds
- 证据：`compile.py:76-120`（凡 `fills` 里的素材都分配 `{{Mixed N}}` 并 `mixed_ids.extend`，不看提示词是否引用）；
  `rules.py:489-493`（可选槽位零引用是合法的，见 `test_template_spec_api.py` 中「既没被引用也没有未选时文案」用例）。
- 触发与后果：使用者给一个没被提示词引用的可选槽位挑了图 → 该图作为参考素材发给供应商、占一个编号与
  `MAX_SLOT_REFS`/模型 `max_references` 名额，提示词里却没有任何一句话指向它。生成结果与成本被静默改变。
  与「没填就报错、不留空」的响亮失败策略不一致。
- 最小修复属主：`core/template_spec/compile.py`（B3 归口处）：只为 `slot_ref_modes` 中出现的 slot 分配编号；
  未被引用的可选槽位若被填则 400（或由发布闸禁止该形状）。
- 验证：`compile_spec` 单测——可选槽位未被引用却被 fill，断言行为（当前是静默通过）。
- **状态（2026-11-29）**：已修复。`compile_spec` 对「可选、user、mixed、未被提示词引用」的已填槽位直接 400（不占编号、不计费）；单测覆盖。

### L4 随机档先付一次模型调用，再判成品提示词长度
- 证据：`spec_service.py:790-796`（commit 后调 `rewrite_slot_texts`）→ `798` 编译 → `810-819` 才判上限。
- 触发与后果：接近上限的模板（原文 6900/7000）改写后必然超限，每次都在**付过一次上游调用之后**才 400；
  用户按提示重试仍是同样结果（改写只是加长，不会变短）。
- 最小修复：编译前用 `len(compiled.prompt)` 的估算上界（或 `_max_chars` 之和）先判一次，超限直接 400 且不调模型。
  验证：把 `rewrite_slot_texts` 换成计数桩，原文接近上限时断言未被调用。
- **状态（2026-11-30）**：按「偶尔白付一次调用」定稿。当前提示词已确定超限时在调模型前 400；当前未超、仅改写后可能超的仍先调模型，编译后按真实长度判，不做上界估算以免误伤短稿。

### L5 只改 `random_prompt` 的保存请求 200 但不落库
- 证据：`spec_service.py:319-323`（指纹相同即早返回，不写 `draft`）；`spec_gate.py:129-136`（指纹排除 `random_prompt`）；
  `test_template_random_compile.py:219-232` 钉住「只改它不产生新版本」。
- 触发与后果：字段已声明为死数据（`spec_schema.py:208-212`），所以语义上无害；但接口对外仍是可写字段，
  调用方改完 200 后 `GET` 回来还是旧值，且 `revision` 不变——「写成功但不生效」这类最难诊断的形态。
- 最小修复属主：`spec_schema.TemplateSpecIn` 直接删掉该字段（契约变更，需重导 openapi），或在保存时显式 400「已下线」。
  验证：改该字段保存 → 断言 400（或字段已不在 openapi）。
- **状态（2026-11-30）**：已修复（保存/预检时 400）。读取路径继续接受老草稿里的 `randomPrompt`（否则列表 500），写路径在 `save`/`validate` 入口明确拒绝并提示改槽位文案；回归覆盖老草稿可读与新写入被拒。

## 4. 健壮性检查表

| 维度 | 结论 | 证据 |
|---|---|---|
| 输入校验 | 形状校验扎实（key/位置去重、修饰符、坏占位符、`extra=forbid`、旧字段兼容），但四类语义缺口：标签存在性（M4）、未知 slotValues（M3）、`slotValues` 长度（L2）、`params` 只拦嵌套不拦类型/范围（`spec_schema.py:223-229`） | `rules.py:184-222`、`spec_gate.py:300-311`、`spec_schema.py:337` |
| 错误处理 | 业务错误统一抛 AppError，闸门只捕获 BadRequest 并保留 `details`（`spec_gate.py:176-190`）；非 BadRequest 的端口异常（如模型目录未就绪）会直接 500 而不是 blocker | `spec_gate.py:345-351` |
| 事务边界 | 提交点在 service，读接口不 commit（`db/session.py:102-113`）；随机档在调模型前显式 commit 释放连接（`spec_service.py:790-793`，有测试钉顺序）；`set_tags` 先 commit 再读回执（`spec_service.py:504-506`） | 同上 |
| 异步阻塞 | 无同步 IO；外部调用最长 45s 且有 deadline 压缩单次超时（`infra/llm/client.py:383-400`）；一次改写只发 1 个请求，无重试（避免重复计费） | `randomness.py:449-456` |
| 并发/竞态 | 保存（revision 条件 UPDATE）与发布（current_version 抢占）做了；**状态位未做**（M7）；案例同名检查是读后写（`case_service.py:239-249`，无唯一约束）；配置写入忽略 CAS（M6） | `spec_service.py:327-351` |
| 超时/重试 | 预算/默认值 4 份实现、口径已分叉（M8）；上游失败翻译成 502 且区分「已受理可能计费」（`randomness.py:367-378`） | 同 M8 |
| 幂等 | 草稿同内容不加修订；发布同草稿同版本，且能撤销 disable（有两条用例）；文本资产改正文会正确发新版本（`spec_service.py:380-384`）；指纹过宽导致反向不幂等（M5） | `test_template_spec_api.py:201-226, 307-364, 1814-1838` |
| 资源清理 | 无文件/临时资源；事务由依赖层回滚（`db/session.py:109-113`）；无泄漏点 | — |
| 权限 | 六处写操作五处有作者校验，`set_tags` 漏（M1）；读侧 404 而非 403 的取舍正确（`spec_service.py:575`）；调试台用 `llm_config:write` 但**不校验模板归属/状态**（`spec_router.py:80, 96-124`），属运维角色可接受，需在文档里写明 | `dependencies.py:25-42` |
| 日志/观测 | 编译/发布无任何日志（发布是新版本产生的唯一入口，`spec_service.py:427-476`）；随机档失败无日志（L1）；`request_id` 固定值 | 同 L1 |

## 5. 测试缺口

1. **H1**：发布后编辑草稿，陌生人 `GET /{key}` 与 `/published` 的 `draft` 断言（现有用例止于「发布前」与「发布后能读」）。
2. **M1**：跨用户 `PATCH /{key}/tags`。
3. **M2**：软删后同 key 再保存（现有 `test_delete_moves_spec_to_trash_and_restore_brings_it_back` 只测 restore）。
4. **M3**：`slotValues` 含未知 key；以及「必填槽位填了素材却报至少需要 1 个」的反向文案。
5. **M4**：不存在的 tagId 能发布（gate 单测无标签维度）。
6. **M5**：只改 `demoAssetId` / 只改名后**再发布**的版本号（现有只断言 `currentVersion`）。
7. **M6/M7**：`set_json` 返回 False 的保存；disable 与 publish 的时序交错（串行模拟即可）。
8. **M9**：带旧 fingerprint 发布；预检与发布之间另一端改写草稿。
9. **L3/L4**：未引用可选槽位被填、随机档超长时是否调用模型（都可用桩计数）。
10. **随机配置边界**：`env total < call`、`max_tokens=None` 经 app_meta 往返后的实际值（现有 `test_动态预算随原文字数增长`
    绕过 app_meta，正是 M8 漏检的原因）。

## 6. 与架构报告的对应

- **B2「随机改写生效配置」：证实。** 预算/默认值 4 份（`random_settings._parse` 两分支、`randomness._rewrite_budgets`、
  `rewrite_debug.debug_options`，另有 `rewrite_debug_schema` 两份 `default_factory`），回执两种缺省口径
  （`rewrite_debug.py:75-79` env vs `223-224` 0.0）。额外证据：动态 `max_tokens` 预算在生产路径不可达（M8），
  说明分叉已经产生行为差异，不再只是重复代码。B2 的新 module 还应拥有 `RandomRewriteSettingsIn/Out` 的字段定义，
  否则「上游参数」仍会在 schema 层再分一份。
- **B3「槽位语法在 core」：证实，但已部分收敛。** 引用形状仍有三份：`rules._SLOT_REF`（`rules.py:56`）、
  `compile._SLOT_REF`（`compile.py:49`，注释自认需抓修饰符）、`randomness._FORBIDDEN_PLACEHOLDER`（`randomness.py:86`）；
  key/group 形状在 `rules.py:26-28` 与 `spec_schema.py:32-36` 各一份。**顺序**至少有 6 处各自排序：
  `rules.ordered_slots:76`、`compile.py:62`、`randomness.py:187`、`rewrite_debug.py:92`、`spec_service.py:940`、
  `spec_service.py:210`（SQL order_by）。**插入点**判据（「只有单张引用算插入点」）在 `rules.slot_ref_modes:303`
  之上被 4 处二次解释（`slot_text_overrides.py:88`、`spec_gate.py:329`、`randomness.py:204`、`compile.py:209`）。
  **参数可写性**有两份对称实现：作者侧「不许写 userSelectable」`spec_gate.py:354-375` 与使用者侧「只许写 userSelectable」
  `spec_service.py:823-860`，文案各写一遍。结论：core 已是 owner，但「派生使用」没收口，B3 的完成口径应写成
  「只导出 `ordered_slots / insertion_points / writable_params` 三个判据」，否则仍会漂。
- **F3（后端对应物）：证实存在，但性质是「两份文档」而非「跳过校验」。** `/validate` 对提交体跑闸门，
  `/publish` 对库里草稿再跑一遍，两者之间没有指纹/修订号握手（M9）。publish 自己重跑全套检查，所以不会发布不合规内容；
  危害是「发布的内容不是作者刚预检的那份」。与 F3 前端的改造应共享同一个 fingerprint 参数，否则前端改成同一提交视图后，
  后端仍然无法证明「验的==发的」。

## 7. 未验证与开放问题

- **H1 是否为有意设计**：`get_out` 的文档明说草稿私有，但 `list_out` 的模板库路径又照发草稿。我按「与文档/前端用法不符」
  判为缺陷；若产品确实要「已发布即可见当前草稿」，应在文档与契约里写死，并至少对 `demoAssetId` 之外的字段脱敏。
- **M4 的后果强度**：只验证了后端放行与前端把 `tagIds` 原样下发给素材选择器；「候选为空」是据 `SlotMediaPicker`
  的筛选语义推断的（未跑前端）。若选择器在空结果时回退成「全部素材」，M4 降为 Low。
- **L2 的 500 风险**：是否触发取决于 SQLite 变量上限与请求体大小上限（`library/lookup.py:62` 不分块），未做压测；
  确定的是「先查库后判上限」的顺序问题。**L3 是否可达**取决于模板库是否给「未被引用的可选槽位」渲染填表控件。
- **槽位候选标签与模板标签是两套词表**：`tags.TagService.delete` 只清理 `template_specs.tag_ids`
  （`tags.py:297-301`），不清已发布槽位行里的 `template_spec_slots.tag_ids`。素材库标签被删后，已发布模板的槽位
  仍引用旧 id，症状与 M4 相同。跨模块修复，本次未纳入，留给 B3/Batch 2。
- **调试台权限边界**：`/debug/templates|rewrite` 只要求 `llm_config:write`，可读到任意模板（含 disabled）的提示词与
  固定素材 id（`rewrite_debug.py:146-160` 无归属/状态校验）。运维角色内部是否算越权，需要产品口径。
- **`_check_fixed_refs` / `_check_demo_ref` 的 fail-open**：`get_many` 未返回该 id 时（`spec_gate.py:444-445, 482-486`）
  会跳过「全员可读」判定。`readable_ids` 已放行、`get_many` 却缺失属不一致状态，未构造出触发路径，仅记录。
- B1/B4、F1/F2/F4 不在本模块范围，未评。