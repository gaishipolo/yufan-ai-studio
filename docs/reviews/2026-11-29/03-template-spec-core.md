# 模板规格基座深审（api/src/core/template_spec）

## 1. 范围与边界

读过的文件（逐行）：

- 审查单元：`api/src/core/template_spec/{__init__,models,rules,compile}.py`（共 4 个 py）；相邻基座 `core/{param_schema,prompt_refs,reference_limits}.py`。
- 只在「怎么消费这几条规则」的层面看了业务侧：`modules/template_pack/{spec_gate,spec_service,slot_text_overrides,randomness,rewrite_debug}.py`、
  `modules/task/schema.py`、`core/library_text.py`、`studio/src/shared/lib/promptTokens.ts`。
- 测试入口：`api/tests/test_template_spec_{compile,api,gate,allowed_models,models,equivalence,single_asset,legacy_pack}.py`、
  `test_library_reference_limits.py`；`param_schema` / `prompt_refs` 没有同名测试，只在 `test_image_params.py`、`test_task_params.py` 间接覆盖。
- 未做：不跑全量测试、不跑前端、不改代码；H1/M5/M7 用 `python -B` 就地复算（只 import 纯函数，不写盘）。

## 2. 结论摘要

1. `validate_spec` 只校验「引用指向的 key 存在」，不校验「这个位置的引用在编译期能不能落地」：**提示词引用音频槽位能过预检、能发布，任何一次编译都 400**（H1）。
2. 文本槽位（`{{Text N}}`）在 `template_spec` 里没有容量、去重与长度约束，执行层的 8 份 / 256KB / 提示词上限全在别处（M2）；
   容量口径还有两套（`MAX_SLOT_REFS=10` 与 `model.max_references=15`），发布放行的规格编译会拒（M3）。
3. 参数写入是「键在 core 之外判、值在 core 里判、作者与使用者走两条路」：作者参数只校验键，非法枚举值要到供应商异步失败（M4、M7）。
4. 「可选槽位」判据在 core 与业务侧各写一遍且过滤条件不同，文本槽位已经能逃过「单引用 / 框选来源」规则（M5）；引用形状有三份字母表（M6）。
5. 架构候选 B3 成立，但缺口比报告描述的大：除了形状常量，**「引用位置 × 槽位类型」矩阵与容量闸门**也应该一起收进来。

## 3. 发现

### H1 · 引用音频槽位的提示词能发布，之后每一次生成都 400

- 证据：`api/src/core/template_spec/rules.py:224`（`_validate_prompt_text` 只做 `ref not in keys` 一条存在性判断）、
  `api/src/core/template_spec/rules.py:649`（`_validate_slot` 只要求音频必须 `ref_mode=attachment`，不禁止被引用）、
  `api/src/core/template_spec/compile.py:194`（`_expander` 对 `attachment and type != "text"` 直接抛错）、
  `api/src/modules/template_pack/spec_gate.py:281`（`_check_executable` 只看长度/标签/兜底文案，不重放引用规则）。
- 触发：作者把 `{{slot:bgm}}` 写进提示词正文（`bgm` 是音频槽位，`min_count` 1 或 0 都行）。保存草稿过、预检过、发布过；
  使用者填完素材点生成，`compile_spec` 在展开阶段抛「它不参与编号」→ 每次 400。使用者无从修（要作者改提示词重发版）。
- 实测：同一 `TemplateSpec` 上 `validate_spec(spec)` 返回 PASS，`compile_spec` 抛 `BadRequest ... 附加输入`。
- 后果：一份已上架模板对所有复用者 100% 不可用，且错误在「填完素材点生成」这一刻才出现——正是 `rules.py:238` 注释里
  声称已经消灭的那类现场。
- 最小修复属主：`core/template_spec/rules.py`——在 `_validate_prompt_text` 增加「ref 对应槽位类型必须是 text 或 mixed」
  一条（复用 `_validate_slot` 的同一判据），`spec_gate` 不用改。可顺带把 `compile.py:196` 的兜底保留。
- 验证：`test_template_spec_compile.py::test_bad_references_are_rejected` 已有 `("{{slot:bgm}}", "附加输入")` 的**编译期**用例；
  需新增 `test_template_spec_gate.py` 一条「引用音频槽位在 `review_publish` 就 blocked」+ 一条 `validate_spec` 用例。
- **Wave 2 状态（2026-11-29）**：已修复。`validate_spec` 现在把附加输入槽位（音频等）列入禁止引用集合，主提示词与两段槽位文案都会在保存/发布前拒绝；新增 `validate_spec` 回归用例。

### M1 · 固定文本内联把未校验的正文塞进提示词，模板可能发布后永久不可用

- 证据：`api/src/modules/template_pack/spec_gate.py:540`（`inline_slot_ref(prompt, slot.key, ref.content)`，正文原样替换）、
  `api/src/core/template_spec/rules.py:320`（`inline_slot_ref` 只做替换，不复检结果）、
  `api/src/modules/template_pack/spec_gate.py:250`（内联后只跑 `_check_executable`：长度/标签/兜底）、
  `api/src/core/template_spec/compile.py:218`（编译期残留检查 `_LEFTOVER` 才报错）。
- 触发：作为固定文本槽位绑定的文案正文里出现 `{{`（例如作者贴了一段带 `{{placeholder}}` 的模板文字）。
  发布时 `_check_executable` 不查占位符，快照落盘；之后任何编译在 `_expander` 的残留检查处 400，或（若正文恰好写成
  `{{Mixed 1}}`）被 `normalize_refs` 当成真引用、**静默指向另一个槽位**。后者更坏：内容错、无报错。
- 后果：前者是模板永久不可用（要重发版）；后者是产物指错素材且无痕迹。
- 最小修复属主：`core/template_spec/rules.py::inline_slot_ref`（或 `spec_gate._inline_fixed_text`）——内联前对 `ref.content`
  断言 `has_bad_placeholder` 为假并报「正文里不能有花括号占位符」，内联后对成品再跑一次 `has_bad_placeholder`。
- 验证：`test_template_spec_gate.py` 新增「固定文本正文含 `{{Mixed 1}}` / `{{` → 发布 blocked」，并保留 `test_固定文本内联后超长_发布拒绝`。
- **状态（2026-11-29）**：已修复（此前批次，详见 FIX_PLAN）。固定文本槽位按作者意图内联。

### M2 · 文本槽位的份数、去重与注入后长度在 core 里没有任何约束

- 证据：`api/src/core/template_spec/models.py:35`（`MAX_SLOTS=20` 同时管文本槽位，没有 `MAX_TEXT_SLOTS`）、
  `api/src/core/template_spec/compile.py:102`（`text_counter` 无上限，`text_ids` 直接 `extend`，不去重）、
  `api/src/core/library_text.py:39`（`MAX_TEXT_REFS = 8`）、`api/src/core/library_text.py:156`（`dict.fromkeys` 去重）、
  `api/src/modules/task/schema.py:174`（`text_library_ids` `max_length=8`）、
  `api/src/core/library_text.py:47`（注入正文总量 256KB）、`api/src/modules/template_pack/spec_service.py:814`（只判未注入的 `compiled.prompt`）。
- 触发与后果（三条同源，逐条都可复现）：
  1. 作者建 9 个文本槽位并都填上 → 发布过、填表过，提交时 `freeze_text_refs` 抛「一次最多绑定 8 份」；
  2. 两个文本槽位挑**同一份**文案（合理的复用需求）→ `compile` 出 `text_ids=('t1','t1')`、提示词里 `{{Text 2}}`，
     执行侧 `dict.fromkeys` 折叠成 1 份 → 受理期抛「引用了 {{Text 2}}, 但本次只绑定了 1 份」；
  3. 提示词 1900 字 + 一份 10KB 文案 → `compile_for` 的长度闸通过，注入后实际提示词远超 2000/7000，供应商侧才失败。
- 最小修复属主：`core/template_spec`（core 内新增 `MAX_TEXT_SLOTS`、编译期对 `{{Text N}}` 与 `text_ids` 做一次上限/去重口径裁决），
  长度闸由 `spec_service.compile_for` 补一条「编译期已知文本总字节」的估算。`library_text` 的常量保持唯一 owner。
- 验证：`test_template_spec_compile.py` 新增 9 文本槽位、重复 `text_ids` 两例；`test_template_spec_gate.py` 新增发布拦截用例。
- **状态（2026-11-29）**：已修复（此前批次，详见 FIX_PLAN）。文本槽位长度在 core 层有上限。

### M3 · 参考容量两套口径：发布按模型，编译按常量 10

- 证据：`api/src/core/template_spec/models.py:33`（`MAX_SLOT_REFS=10`，注释称「执行器侧的参考素材上限」）、
  `api/src/modules/template_pack/spec_gate.py:376`（发布闸用 `sum(max_count for mixed)` 与 `model.max_references` 比）、
  `api/src/modules/model_driver/drivers/grsai_video.py:90`（`10 + 5 = 15`）、`api/src/modules/task/schema.py:164`（端点收 20 个）。
- 触发：模型声明 `max_references=15`（grsai 视频）上建 11~15 个视觉槽位。发布闸 `upper(11..15) <= 15` 放行；填满后 `compile.py:122`
  抛「超过上限 10；请减少参考素材数量」。附带后果：`models.py:33` 的「执行器上限」说法已过时（端点是 20），常量的真身是历史值。
- 后果：模板对外宣称 15 个位、实际只能用 10 个；使用者在填表末尾被罚一次重填，报错指向的数字与发布时接受的数字互相矛盾。
- 最小修复属主：`core/template_spec`——把「本次可编号素材上限」做成入参（`compile_spec(..., max_refs=...)`）或让 `spec_gate`
  把自己算出的上限写进规格；`MAX_SLOT_REFS` 退化为兜底常量。
- 验证：`test_template_spec_api.py` 用 `model.max_references=15` 的模型发布 11 槽位，断言「发布与编译给出同一上限」。
- **状态（2026-11-29）**：已修复（此前批次，详见 FIX_PLAN）。参考素材按类型/张数/时长限制。

### M4 · 作者写的参数只校验键，值到供应商才失败（且已 201）

- 证据：`api/src/modules/template_pack/spec_gate.py:354`（`_check_model_params` 只做 `set(spec.params) - set(schema)` 与 `userSelectable` 两项）、
  `api/src/core/param_schema.py:153`（`resolve_params` 有完整取值校验，但模板发布路径从不调用它）、
  `api/src/core/template_spec/models.py:193`（注释只承诺「键必须在该模型的 param_schema 里」）、
  `api/src/modules/template_pack/spec_service.py:859`（**使用者**的运行时参数反而走 `resolve_params`）。
- 触发：作者在模板参数里写 `{"resolution": "4k"}`（模型 options 只有 480p/720p/1080p）或 `{"durationSec": 0}`。发布过；每次生成把原值摊进
  `CreateTaskIn`，`durationSec` 被 `ge=1` 拦成 422，`resolution` 则直接进供应商、异步失败（任务已 201）。
- 后果：作者与使用者的校验强度反了——最该被校验的默认值最松；失败发生在「已受理之后」，计费与重试语义都被污染。
- 最小修复属主：`core/param_schema.py` 提供 `validate_declared_params(model_id, schema, values)`（对作者值做 `_coerce`，
  跳过 `userSelectable` 的键），由 `spec_gate._check_model_params` 调用。写极性仍留在 business 侧。
- 验证：`test_template_spec_gate.py` 新增「枚举外取值 / 越界时长在发布时 blocked」；`test_image_params.py` 加 `_coerce` 直接单测。
- **状态（2026-11-29）**：已修复。新增 `validate_declared_params`，`_check_model_params` 对作者写死的值跑同一套 `_coerce`（跳过 `userSelectable`）；回归 `durationSec=0` 在保存/发布阶段 400。

### M5 · 「可选槽位」判据三处各写一遍，文本槽位已逃过单引用与框选来源规则

- 证据（三份定义）：`api/src/core/template_spec/rules.py:481`（`ref_mode=="mixed" and min_count==0 and binding!="fixed"`）、
  `api/src/modules/template_pack/spec_gate.py:331`（`min_count==0 and binding=="user"`，**不看 ref_mode**）、
  `api/src/modules/template_pack/randomness.py:202`（同 rules 的写法再抄一遍）。
- 实测：`brief` 为 `min_count=0` 的文本槽位，提示词 `A {{slot:brief}} B {{slot:brief}} C {{slot:hero}}` 同时通过
  `validate_spec` 与 `validate_optional_slot_refs`，`compile_spec` 输出两处 `{{Text 1}}`。
- 后果：`rules.py:443` 的整段理由（「多出来的那处是粘贴进来的，打开草稿时无从分辨哪一处才是默认描述」）对文本槽位不成立；
  同时 `rules.py:517` 的「未选时文案必须来自框选段」也不适用于文本槽位，而 `spec_gate.py:331` 又**要求**这些文本槽位写 `empty_text`——
  同一条规则在发布侧更严、在结构侧更松。前端 `hydrateAnchors` 只能猜第一个插入点，作者原话会被顶掉。
- 最小修复属主：`core/template_spec/rules.py` 抽出 `is_optional_slot(slot)` / `is_attachment_slot(slot)` 两个判据，三处消费；
  再决定文本槽位是否纳入「单引用」约束（若要，`spec_gate` 的兜底要求才有意义）。
- 验证：把上面的 `brief` 用例固化进 `test_template_spec_compile.py`；`test_template_spec_api.py` 加一条「文本槽位双引用在发布时 blocked」。
- **状态（2026-11-30）**：已修复。发布闸按槽位类型收窄兜底要求；文本槽位纳入单引用约束——同一文本槽位在提示词里被引用多次直接 400，避免两个插入点分到不同 `{{Text N}}`。

### M6 · 引用形状有三份字母表，`rules.py` 的注释「只定义一次」只对 `_LEFTOVER` 成立

- 证据：`api/src/core/template_spec/rules.py:56`（`([a-z0-9_]+)` 无长度上限、`.N` 位数不限）、
  `api/src/core/template_spec/compile.py:49`（`([a-z][a-z0-9_]{0,39})`、`\.\d{1,3}`）、
  `studio/src/shared/lib/promptTokens.ts:17`（`[a-z][a-z0-9_]{0,39}` + `\.\d+`，第三份）、
  `api/src/core/template_spec/rules.py:65`（注释声明「只在这里定义一次」，实际共享的只有 `_LEFTOVER`）。
- 触发与后果（当前被顺序掩盖，属**潜伏**）：`compile_spec` 总是先 `validate_spec`，所以「`rules` 认、`compile` 不认」的形状
  （`{{slot:1abc}}`、41 字 key、`{{slot:hero.1234}}`）在编译前就被结构校验拒掉，只是**报错文案不同**——
  `rules` 说「引用了不存在的槽位」，`compile` 若先跑会说「无法解析」。任何新调用点（例如有人直接复用 `compile._SLOT_REF`
  或 `inline_slot_ref` 而不先 validate）就会拿到两种形状中的一种，落回注释里写过的「预检过、生成 400」。
- 最小修复属主：`core/template_spec/rules.py` 导出 `SLOT_KEY_PATTERN` / `MODIFIER_PATTERN` 两个源串，`compile.py` 与前端
  从同一字符串派生（前端目前只能手抄，属 F4/B3 交界）。
- 验证：新增一个参数化用例，遍历三份形状对同一批坏引用给出**同一结论**（接受/拒绝 + 文案关键字）；前端 `promptTokens.test.ts` 对齐。
- **状态（2026-11-29）**：已修复后端两份。`rules` 导出 `SLOT_KEY_PATTERN` / `MODIFIER_PATTERN`，`compile` 从同一串派生；回归断言坏 key 两处同拒。前端 `promptTokens.ts` 仍手抄（需契约生成，记入 F4/B3 后续）。
- **状态（2026-11-30）**：`compile` 不再定义本地正则，改导入 `rules.SLOT_REF`；`core/prompt_refs.py` 的 Mixed 形状也改为复用 `MIXED_REF`。新增 `test_template_spec_refs.py` 的跨端字母表守卫：前端 `SLOT_KEY_SOURCE` / `MODIFIER` 与后端不同即变红。

### M7 · `param_schema` 的 int 收敛吞掉小数，隐式 `minimum=1` 让 `seed=0` 不可用

- 证据：`api/src/core/param_schema.py:99`（`number = int(raw)`；`int(2.9) == 2`，不报错，与 `:76` 注释「`{"count": 2.5}` 会被静默截断」自相矛盾）、
  `api/src/core/param_schema.py:103`（未声明 `min` 时 `minimum` 取 1）、
  `api/src/modules/model_driver/drivers/grsai_video.py:144`（`"seed": {"type": "int"}` 没有 min/max）。
- 实测：`resolve_params('m', {'count': {'type':'int','min':1,'max':4}}, {'count': 2.9})` 返回 `{'count': 2}`；
  `{'seed': {'type':'int','max':100}}` + `seed=0` 抛「超出范围（1-100）」。
- 后果：前者让用户以为拿到了 3 张（页面显示 2.9）；后者让 grsai 视频的 `seed=0`（合法且常用）恒被拒，而报错说「超出范围」，
  用户看不出是「未声明 min 被默认成 1」。
- 最小修复属主：`core/param_schema.py`——int 分支拒绝 `isinstance(raw, float) and not raw.is_integer()`（与 bool 同样显式黑名单），
  并把隐式下界改成「仅当声明了 `min` 才判下界」或显式 `minimum = 0`（二者择一，需与 `test_image_params.py:155` 现有口径对齐）。
- 验证：`test_image_params.py` 加 `2.5` 必须 400、`seed` 无 min 时 `0` 通过；`test_task_params.py` 覆盖 `top_level` 为 `0`/`False` 的分支。
- **状态（2026-11-29）**：已修复。int 分支显式拒绝非整小数；未声明 `min` 不再隐式按 1 判下界（step 校验随之只在有 min 时生效）。两条回归已加。

### L1 · 多值填充只剩契约层一条腿，核心分支无成功用例

- 证据：`api/src/core/template_spec/rules.py:681`（注释明确「这里不重复拒：编译算法仍支持多值，test_template_spec_compile.py 守卫它的正确性」）、
  `api/src/core/template_spec/compile.py:115`（`counter + index + 1` 的多值分支）、
  但 `api/tests/test_template_spec_compile.py:197` 是唯一喂入 3 个素材的用例，且**断言必错**（「需要 1~1 个素材」）。
- 后果：注释承诺的「多值仍正确」没有一条绿用例；`counter` 位移、`slot_tokens` 多元素、`{{slot:x}}` 只取 `owned[0]` 一旦被改坏，测试不会红。
- 修复属主/验证：`test_template_spec_compile.py` 补一条 `max_count=3, min_count=1` 填 2 张的用例，断言第二个槽位拿到 `{{Mixed 4}}`；
  或删掉 `rules.py:681` 的承诺并把多值分支一并收缩（需 B3 一并决定）。
- **状态（2026-11-29）**：已修复。补 `test_multi_value_slot_assigns_consecutive_numbers`：hero 填 2 张占 2/3，detail 从 4 起，`reference_ids` 顺序与之对应。

### L2 · 槽位顺序写了 6 遍，其中一处键不同

- 证据：`rules.py:76`（`(position, key)`，官方导出 `ordered_slots`，但只被同文件 `visual_slot_keys` 用）、`compile.py:62`、`randomness.py:186`、
  `spec_gate.py:632`、`rewrite_debug.py:92` 都是 `(position, key)` 内联重抄；`spec_service.py:940` 只有 `position`。
- 后果：当前不可观测（DB 有 `uq_..._position`，`validate_spec` 也拒重复 position），但「position 相同时按 key」这条语义一旦被改，
  6 处里只会改到 1 处，编号与作者所见顺序分叉。
- 修复属主/验证：`compile.py:62`、`randomness.py:186`、`spec_gate.py:632`、`rewrite_debug.py:92`、`spec_service.py:940` 改调 `ordered_slots`；
  加一条守卫测试（`inspect.getsource` 或直接断言 6 处调用）。
- **状态（2026-11-29）**：已修复。`ordered_slots` 从 `core.template_spec` 导出；compile / randomness / rewrite_debug / spec_service / rules 全部改调它，DB 排序也补上 `slot_key` 收尾。

### L3 · `has_bad_placeholder` 与 `strip_valid_refs` 是同一个实现

- 证据：`rules.py:289-290` 与 `rules.py:364` 都是 `_SLOT_REF.sub("", text)`，只差调用方再判一次花括号。
- 后果：两处判据将来若一处加「容全角括号」、另一处没加，就出现「发布说合法、改写闸说非法」（`slot_text_overrides.py:131` 用的是后一份）。
- 修复属主/验证：合并为 `leftover_placeholder(text) -> str`，两个调用点改用一个返回值；现有测试无需改。
- **状态（2026-11-29）**：已修复。`has_bad_placeholder` 直接调用 `strip_valid_refs`，摘引用只剩一份实现。

### L4 · 两处报错信息对「空值」和「字符集」没有约束

- 证据：`rules.py:207`（`f"槽位 key 不合法：{slot.key}"`，`key=""` 时消息以冒号结尾、无内容）、
  `rules.py:256-274`（`_validate_allowed_models` 只判非空与 `len<=80`，`"model\nid"`、`"a b"` 都能进清单）。
- 后果：前者让「作者删空了 key」与「key 有非法字符」两种错误长得一样；后者把脏 id 留到 `_check_model` 才变成「模型不存在」，
  作者看不出是自己多敲了空格。
- 修复属主/验证：key 的报错改为带上 `repr(slot.key)` 与规则说明；模型 id 复用 `^[a-z0-9][a-z0-9._:-]{0,79}$` 形状并加用例。
- **状态（2026-11-29）**：已修复。槽位 key 报错带 `repr` 与规则；`allowed_models` 用 `_MODEL_ID.fullmatch` 校验（空格/换行/大写直接 400），新增单测。

### L5 · `prompt_refs` / `reference_limits` 的边界与文案

- 证据：`prompt_refs.py:96`（越界只说「提示词引用了不存在的 Mixed 素材」，不带编号，多个编号时无法定位）、
  `prompt_refs.py:60-63`（`converted is None` 才回退原文；驱动返回 `""` 会被当成成功翻译，**整段提示词变空**）、
  `reference_limits.py:35`（不校验 `min_side <= max_side`，声明写反时任何图片都被拒且文案自相矛盾）。
- 后果：均为低频但「失败无迹可循」型：提示词悄悄变空、编号定位不到、声明错误断言成素材错误。
- 修复属主/验证：`prompt_refs.py` 报错带 `match[1]`、把 `not converted` 与 `is None` 一起判空；`reference_limits.py` 开头断言
  `min_side <= max_side`（`ValueError`，属配置错误不是用户错误）。补 `test_library_reference_limits.py` 一例。
- **状态（2026-11-29）**：已修复。翻译返回空串回退原文；缺失引用报错带 `{{Mixed N}}`；边长声明反转抛 `ValueError`。三条回归用例已加。

## 4. 健壮性检查表

| 维度 | 现状 | 判断 |
|---|---|---|
| 输入校验 | `_KEY`/`_SPEC_KEY`/tag id 长度都有；模型 id 只判长度；`params` 只判扁平 | 部分（L4、M4） |
| 空值/边界 | prompt 空、name 空、`{{Text N}}`、`Mixed` 越界都有明确文案；空 key 文案为空（L4） | 基本可用 |
| 错误处理 | 全部 `BadRequest`，中文、指出槽位；H1/M5 的「合法但编译必错」形态没有闸门 | 有结构性缺口 |
| 事务边界 | 本单元纯函数；`compile_for` 在 `rewrite_slot_texts` 前 `commit`，边界清晰 | 合格 |
| 异步/并发 | 本单元无 IO、规格 `frozen=True`、编号不落库（`test_compile_is_pure`）；随机档 45s 预算在 business 侧 | 合格 |
| 超时/重试/幂等 | 无网络；`_LEFTOVER` 保证坏占位符不进供应商请求（未被绕过时）；`normalize_refs`/`translate_prompt` 幂等有注释与用例 | 合格 |
| 权限 | 本单元不涉及；固定素材可见性在 gate | 合格 |
| 日志/观测 | 本单元不打日志（纯函数，合理）；编译期 400 不带模板 key/版本，排查要反查调用方 | 待补 |

## 5. 测试缺口

1. **发布闸 × 音频引用 / 多值填充**：`test_template_spec_compile.py:188` 只钉了编译期报错，没有一条断言「发布就该拦」（H1 的缺口正是这里）；
   唯一喂多素材的用例（`:197`）是期望失败的，多值成功路径没有绿用例（L1）。
2. **容量口径**：没有「模型 max_references=15 + 11 个视觉槽位」的用例；也没有 9 个文本槽位的用例（M3、M2）。
3. **文本槽位**：重复 `text_ids`、注入后长度、文本槽位的「单引用 / 框选来源」规则（M2、M5）。
4. **固定文本内联的注入面**：正文含 `{{`（M1）。
5. **引用形状三端一致性**：没有后端 `rules._SLOT_REF` / `compile._SLOT_REF` / 前端 `promptTokens` 的对照用例（M6）。
6. **`param_schema` / `prompt_refs` 本体**：没有 `int(2.9)`、无 `min` 的 int、`top_level` 为 `0`/`False`、「多个越界编号定位」、「驱动返回空串」的用例（M7、L5）。

## 6. 与架构报告的对应

- **B3「槽位语法收进 core」：证实，且需要扩大范围。**
  - 引用形状：不是两份而是三份（`rules.py:56`、`compile.py:49`、`promptTokens.ts:17`），报告说的「两个字母表」成立；共享的只有 `_LEFTOVER`。
  - 顺序：报告说 4 次，实际 6 次（含 `spec_service.py:940` 的键不同）；`ordered_slots` 已存在却只被一处调用——**seam 已经在，只是没接上**。
  - 兜底判据：4 处（`compile.py:199`、`rules.py:481`、`spec_gate.py:331`、`randomness.py:202`），且**过滤条件不同**，文本槽位已有可复现的分叉（M5）：
    不是「重复」，而是「同一概念三种语义」。
  - 参数写入极性：确实是两个模块各写一遍（`spec_gate.py:362` 禁止作者写 `userSelectable` 键、`spec_service.py:842` 只允许使用者写 `userSelectable` 键），
    但两者是**镜像且都只判键**；真正的洞在 `core/param_schema.py` 没有提供「作者声明值」的校验入口（M4）。
- **B3 的建议形状（供 FIX_PLAN 参考）**：deep module 的接口应是
  `slot_ref(text)` / `ordered_slots` / `is_optional_slot` / `fallback_for(slot)` / `declared_params_checked(...)` 五件事，
  而不是只把三个正则搬到一个文件——后者解决不了 H1/M2/M3/M5（它们缺的是**判据**，不是**常量**）。
- 与 F3/F1 的交界：M5 一旦修好，前端的 `optionalSlotRefCountError` 才有唯一真值可对齐；M2 修好后模板库填表页才能少一次「填完才 400」。

## 7. 未验证与开放问题

1. **未验证**：H1 的发布闸结论来自读 `review_publish` 的检查序列（`spec_gate.py:216-253`），没跑 HTTP 级用例；若前端另有拦截，触发面会缩小。以 §5 第 1 条定案。
2. **未验证**：前端把 `compiled.params` 摊进 `CreateTaskIn` 的具体代码未读（属 05/06 单元）；M4 的「供应商异步失败」结论依赖这一点。
3. **推测**：M1 的「正文里出现 `{{`」在真实素材里有多常见——没有统计。若几乎为零，可降为 L，但修复成本同样小。
4. **开放**：`MAX_SLOT_REFS=10` 是历史值还是产品约束？端点是 20、grsai 视频声明 15，需要产品口径才能决定 M3 的修法（收紧末端还是放宽 core）。
5. **开放**：`random_prompt` 已降级为死字段但仍落库（`models.py:182`），「读出来像个能用字段」对下一位维护者是陷阱，建议 B3 一并处理；
   `core/library_text.py` 的 `MAX_TEXT_REF_BYTES` 用字符数当「KB」判（`:104`），与 M2 的长度闸同源，建议一起收口。