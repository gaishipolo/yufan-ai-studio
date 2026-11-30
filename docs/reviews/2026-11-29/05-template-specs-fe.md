# 模板规格前端深审（features/template-specs）

## 1. 范围与边界

**已读（非测试源码）**：`SpecWorkspace.tsx`(2300)、`specDraft.ts`(1056)、`RichPromptEditor.tsx`(871)、`defaultText.ts`(500)、`promptDocument.ts`(120)、`requiredRefs.ts`(59)、`SlotCard.tsx`(388)、`AssetPicker.tsx`(294)、`MentionTextarea.tsx`(250)、`PromptBox.tsx`(144)、`DefaultTextMenu.tsx`(101)、`imageSlotPresets.ts`(110)、`mention.ts`(111)、`capsuleCount.ts`(18)。

**契约**：`studio/src/shared/api/schema.ts` 的 `SpecSlotIn` / `TemplateSpecIn` / `SpecLimitsOut` / `SpecValidateOut`（1665-1741），确认 `emptyTextFromAnchor`、`revision`、`promptExecutionLimit` 都在契约里。

**后端对照（只用于判前端是否漂移，不评审后端）**：`api/src/core/template_spec/{rules.py,compile.py,models.py}`、`api/src/modules/template_pack/{spec_gate.py,spec_service.py,spec_schema.py}`。

**测试用作缺口证据**：`SpecWorkspace.test.tsx`、`specDraft.test.ts`、`defaultText.test.ts`、`promptDocument.test.ts`、`SlotCard.test.tsx`、`AssetPicker.test.tsx`、`requiredRefs.test.ts`。

**未读（判定与本链路无关或只做样式）**：`CursorMenu.tsx`、`caretPoint.ts`、`AddSlotMenu.tsx`、`ModelPicker.tsx`、`SpecTagBar.tsx`、`TemplateTagManager.tsx`、`ImageSlotPresetModal.tsx`、`case-library/*`、`slotIcons.ts`、`specTagUtils.ts`。

**边界**：只读源码，不改代码、不跑构建；后端行为按源码结论引用，未跑测试验证。下文「同口径」指与后端规则函数对照，不是实测。

## 2. 结论摘要

1. **H1 是真损坏数据**：默认描述（锚点）存在时，正文里的 `@` 提及坐标系混用，选一个候选会把锚点标记与那段描述一起切掉，而写入门禁认为完全合法。
2. **H2 是静默丢输入**：保存/发布的响应一律 `openDraft` 覆盖本地草稿并把基线同步，请求在途期间打的字消失且「未保存」提示同时清零。
3. **F3 证实**：本地预检与真正提交/发布闸不是同一套判据，`optionalSlotRefCountError` 只活在测试里；但 `/validate` 走的是完整发布闸，因此表现为「预检按钮红/绿」与「保存并发布」两个入口结论不一致。
4. **F2 部分证实**：6 处 slice→renumber→setDraft 确认存在；「异步回调闭包旧草稿」证伪（弹窗期禁交互），真正代价是结构操作没有统一收尾（`normalize`/`groups` 清理只在 `removeSlots`）。
5. **恢复性缺口集中**：409（revision 冲突）没有恢复路径、可选槽位缺兜底没有本地判据、能力长度上限显示用了错误的数字。

## 3. 发现

### H1 · 有默认描述时用 `@` 插引用会切坏正文并静默丢掉那段描述

- 证据：`RichPromptEditor.tsx:690-713`（`syncFromDom`：`at = caretOffset(root)` 是**含**锚点标记的 value 坐标，`text = serialize(root)` 是**不含**标记的 DOM 坐标，第 712 行把两者混用）；`RichPromptEditor.tsx:136-137,228`（`pointOffset` 把 `⟦e:key⟧`/`⟦/e⟧` 长度计入偏移）；`RichPromptEditor.tsx:91-93`（`serialize` 把锚点段还原成标记、但不是偏移单位）；`RichPromptEditor.tsx:683-688`（`choose` 用 `applyMention(value, mention, …)` 在 value 上切）；`mention.ts:69-79,100-111`。
- 触发：先框选一段设为默认描述，再在它后面输入 `@` 并选候选。
- 后果：`mention.start` 比 value 里的真实位置小「所有前置锚点标记长度」，`head = value.slice(0, start)` 落在 `⟦e:im` 中间 → 正文被截成 `⟦e:im {{Mixed 1}}`；`parseAnchors` 再也认不出锚点，`syncDefaultTexts`（`defaultText.ts:476-500`，`had.has(key)` 为真）把该槽位 `emptyText` 清空；`editMainPrompt`/`promptRefError`（`promptDocument.ts:33-63`、`specDraft.ts:993-1034`）不认为有问题，保存照常成功。用户看到的是「描述凭空没了 + 提示词被截断」，无任何提示。
- 最小修复属主：`RichPromptEditor.tsx`。把 mention 统一到 value 坐标系（用 `value` 与 value 坐标的 caret 计算 mention，或把 DOM 偏移换算成 value 偏移再传 `detectMention`）；`mention.ts` 不动。
- 验证：组件测试「框选设默认描述 → 段后输入 @ → 选候选」断言 `value` 完整且 `⟦e:…⟧` 仍在；再补一条「两个锚点之后 @」防单点修复。
- **Wave 2 复现结论（2026-11-29）**：未复现。`serialize()` 对锚点段会包回 `⟦e:…⟧` / `⟦/e⟧`，`caretOffset` 也计入标记长度，两者同口径；新增 PromptBox 用例「高亮段后选 @ 候选保持锚点完整」通过。保留为回归守卫，不实施坐标系重构。
- **状态（2026-11-29）**：撤回（未复现）。`serialize` 与 `caretOffset` 同口径，PromptBox 回归已覆盖（见 FIX_PLAN W2-2）。

### H2 · 保存/发布返回后覆盖草稿，请求在途时输入的内容直接消失

- 证据：`SpecWorkspace.tsx:434-435`（`save.mutateAsync(...)` 后 `openDraft(fromSpecOut(saved))`）、`440-441`（publish 同理）、`276-283`（`openDraft` 同时重设 `baseline`）；输入控件均未接 `busy`：`1681`（`PromptBox`）、`1406`、`1429`、`1439`，只有按钮 `1384-1392` 被禁用。
- 触发：点「保存并发布」后继续在提示词框打字（发布是 save→publish 两次往返，窗口可达秒级）。
- 后果：本地新输入被服务端快照覆盖，`baseline` 同步为新快照 → `dirty`（`265`）变 false，`useBlocker`/`beforeunload` 也不再拦；用户看到「已保存」并且以为都存住了，实际最后一句丢了。
- 最小修复属主：`SpecWorkspace.tsx`。保存前记下 `authoredFingerprint(draft)`，响应回来若本地指纹已变则只更新 `revision`、不覆盖正文（并提示「保存的是点击那一刻的内容」）；或在 `busy` 期间给编辑器加 `readOnly`。
- 验证：mock 保存延迟 1s，期间 `fireEvent.change` 输入，resolve 后断言输入仍在、`dirty` 仍为 true。
- **Wave 2 状态（2026-11-29）**：已修复。保存/发布前记 `authoredFingerprint`；响应回来若本地指纹已变，只推进 `revision`，不覆盖正文，并提示「期间的新输入还未提交」。

### M1 · 本地预检与真正的发布闸不是一套判据，`保存并发布` 会在「预检通过」之后 400

- 证据：`promptDocument.ts:107-120`（只查 `slotsMissingTag` + `requiredSlotRefError` + `optionalSlotRefError`）；`SpecWorkspace.tsx:422-428`（本地说通过才继续）；后端发布闸多两条：`spec_gate.py:315-342`（可选槽位被引用但没有 `empty_text` → 400）、`spec_gate.py:281-294` + `models.py:56-65`（按能力取长度上限）；`defaultText.ts:376-395`（`optionalSlotRefCountError` 全仓只有 `defaultText.test.ts:281-291` 引用）。
- 触发（可复现的假通过）：框选一段设为默认描述，随后把那几个字删掉——锚点还在、`emptyText` 已空（`defaultText.ts:494-498`），`{{Mixed N}}` 由 `anchorsToRefs` 落地。本地预检三项全过，保存成功，发布 400「这些可选槽位被提示词引用了，要写未选时文案」。
- 后果：一次成功的保存 + 一次 400，错误信息指向「提示词」，但作者刚做的是「删了几个字」；同一内容点「预检」按钮（走 `/validate` → 完整发布闸，`spec_service.py:276-284`）却是红的——两个入口对同一份内容给出相反结论。
- 最小修复属主：`promptDocument.publishPreflight`。补齐两条判据（可选槽位缺兜底、按能力长度），并把 `optionalSlotRefCountError` 接进来；`submit` 里先 `anchorsToRefs` 再造唯一一份 payload，预检与提交都用它。
- 验证：`promptDocument.test.ts` 加「锚点内容为空」；组件测试「预检命中 → 不发 save/publish」。
- **F3 状态（2026-11-30）**：已修复。`buildSubmissionView` 产出唯一 payload，预检/保存/发布/按钮共用；按能力长度已由 M2 修复。

### M2 · 字数上限显示的是视频口径，图片能力模板到发布才 400

- 证据：`SpecWorkspace.tsx:1050-1051`（`promptLimit = limits.data?.promptExecutionLimit`）与 `1710-1717`（计数与变红）；`schema.ts:1665-1672`（只有单一 `promptExecutionLimit`）；后端 `spec_schema.py:407` 默认 `EXECUTION_PROMPT_LIMIT`=7000，而 `models.py:56-58` 里 image 能力是 2000、`spec_gate.py:269-294` 取可跑模型的 **min**。
- 触发：模板用图片模型（或允许清单里混入图片模型）且提示词 >2000 字。
- 后果：界面显示「2500 / 7000」且不变红，作者按这个数写；发布 400「超过执行层上限 2000 字」，且 `promptOver` 永远不生效。
- 最小修复属主：`/template-specs/limits` 按能力返回（后端契约），或前端用模型目录 capability 取 min；预检补长度判据。
- 验证：组件测试（image 模型 + 2500 字 → 红字）；契约测试对着 `PROMPT_LIMITS_BY_CAPABILITY` 钉住。
- **状态（2026-11-29）**：已修复。`SpecLimitsOut` 增加 `imagePromptExecutionLimit`；编辑页按模板模型能力取上限，并在提交前拦下超限。

### M3 · 删槽位只清正文引用，别的槽位「选中时文案 / 未选时文案」里的引用留成悬空

- 证据：`SpecWorkspace.tsx:796-817`（只对 `next.prompt` 做 `stripSlotRefsAuthored` + `unwrapAnchor`）；`specDraft.ts:792-804`；而 `filledText` 允许引用「必定有素材」的其它槽位：`specDraft.ts:948-968`、后端 `rules.py:581-594`。
- 触发：A 的「选中时文案」写了 `{{Mixed 2}}`（指向必填 B），然后把 B 删掉。
- 后果：`renumberRefs`（`specDraft.ts:336-351`）把 A 的文案换成 `{{slot:B_key}}` 后 B 已不在 slots 里，这个 token 原样留下 → 保存 400「槽位「A」的选中时文案引用了…」；提示词里那几处却已被清掉，作者会以为删干净了。
- 最小修复属主：`SpecWorkspace.removeSlots`：对每个剩余槽位的 `filledText`/`emptyText` 也跑一次 `stripSlotRefs`，并把清零条数并入 toast。
- 验证：单测（删除后所有文案无悬空 key）+ 组件测试。
- **状态（2026-11-29）**：已修复。`removeSlots` 对剩余槽位的 `filledText` / `emptyText` 一并清引用，清除条数并入 toast。

### M4 · 槽位全部拖出封装后再建容器，新容器继承旧容器名（同 key 两条声明）

- 证据：`SpecWorkspace.tsx:674-690`（拖出只把 `group` 清空，不动 `draft.groups`）；`specDraft.ts:119-124`（`nextGroupKey` 只看槽位，`g1` 被释放）；`SpecWorkspace.tsx:767-787`（新容器 append `groups`）；`SpecWorkspace.tsx:1596`（名字用 `groups.find(key)`，取第一条）；`slotGroups.ts:71-78`（`declared` 先写先赢）。
- 触发：把 g1 的两个成员逐个拖到顶层（容器段消失，声明残留），再点「封装」。
- 后果：新容器显示并落库**旧容器名**；`renameGroup`（`353-362`）会同时改两条同 key 声明，作者改名时旧名也跟着变，`normalizeGroups` 去重后保留的仍是旧名。
- 最小修复属主：`SpecWorkspace` 的结构操作统一收尾（`normalize`，与 `removeSlots:816` 一致），或在 `nextGroupKey` 里同时避开 `draft.groups` 已声明的 key。
- 验证：组件测试「拖空容器 → 加封装 → 名字是新的、groups 只有一条」。
- **状态（2026-11-29）**：已修复。`addPackGroup` 先 `normalize` 再取 key；`nextGroupKey` 也避开已声明容器；单测覆盖 `g1` 残留 → 新 key `g2`。

### M5 · 素材选择器只取第一页 24 条，第 25 条之后挑不到

- 证据：`AssetPicker.tsx:65`（`PAGE_SIZE=24`）、`142-160`（`page:1` 固定，无翻页状态）、`229-289`（只渲染 `items`，无「加载更多」）。
- **状态（2026-11-29）**：已修复。AssetPicker 改用 `useLibrarySelectionInfinite`，列表底部有「加载更多」，第 25 张之后可选；测试 mock 同步更新。
- 触发：某槽位候选集（或案例池）命中超过 24 条且目标在之后；关键词搜索同样只回前 24 条。
- 后果：功能死路——作者挑不到自己的素材，只能改标签或改名去撞前 24 条；`selected` 里已有的那条也不会显示，看起来像「没选」。
- 最小修复属主：`AssetPicker`（接 `shared/ui/Pager` 或无限滚动；service 已回 `total`）。
- 验证：`AssetPicker.test.tsx` mock 两页，断言能翻到第 2 页并选中。

### M6 · 「选中时文案」写入路径不做任何引用校验，手打/粘贴错了只能等保存 400

- 证据：`SlotCard.tsx:343-365`（`onChange`/`onInsert` 直接 `onPatch({filledText})`，无校验）；`MentionTextarea.tsx:200-207`（普通 textarea，粘贴不过滤、返回值被忽略）；已有判据 `specDraft.ts:824-845`（`slotTextRefError`）与 `selfRefChips` 只保证候选正确，不保证输入正确；后端 `rules.py:581-594` 会让保存 400。
- 触发：在「选中时文案」里手打或粘贴 `{{Mixed 2}}` / `{{slot:other}}`（指向可选槽位）。
- 后果：保存 400，且错误与「刚才在这个框里打了一行字」对不上；正文同一条规则却有实时 hint（`promptDocument.ts:56-59`），两处口径不一致。
- 最小修复属主：`SlotCard` 走一个 `editSlotFilledText`（包装 `slotTextRefError(text, slots, {allowSelf:true, selfKey})`），与正文同一条提示路径。
- 验证：`SlotCard.test.tsx` 加一条「引用别的可选槽位 → 红字且不写入」。
- **状态（2026-11-29）**：已修复。`SlotCard` 用 `slotTextRefError` 实时提示（与正文同口径）；回归覆盖「引用可选槽位 → alert 红字」。输入仍保留以便修改，保存闸门继续拦截。

### M7 · 409（revision 冲突）没有恢复路径，重试永远失败，唯一出口是丢草稿

- 证据：`SpecWorkspace.tsx:434`（每次都用草稿里的 `revision` 提交）、`444-447`（catch → `fail` → 吸顶条）、`1398`；后端 `spec_service.py:313-317`（revision 不匹配 → Conflict「请刷新后重试」）。
- 触发：两个标签页/两台设备编辑同一模板，或本页在别处被改过（`revision` 停留在旧值）。
- 后果：所有后续保存都撞 409，错误文案劝人「刷新」，而刷新就是丢掉屏幕上的全部修改；没有「以服务端为准重载 / 覆盖」的二选一，`leaveOpen` 的「保存后离开」也会一直失败（`499-515`）。
- 最小修复属主：`SpecWorkspace.submit` 的 catch：识别 409 后提供「拉取最新 revision 并重试」或「强制覆盖（用当前 revision 重发）」；同时在失败时保留用户可导出的正文。
- **状态（2026-11-29）**：已修复（保存路径）。409 时拉取最新详情，用本地内容带新 revision 重发一次并提示；发布路径仍按原错误提示。回归覆盖「一次冲突后自动重发成功」。
- 验证：组件测试 mock 409 → 出现恢复入口 → 重试成功。

### L1 · `rekeySlot` 的「被引用就不改名」判据对图片/成片槽位恒为假

- 证据：`SpecWorkspace.tsx:611-629`（先 `renumberRefs`，注释说「此时引用变成了 key 形态」），但 `renumberRefs` 的输出是**作者写法** `{{Mixed N}}`（`specDraft.ts:341,659-666`），而 `rekeySlot` 用 `slotRefPattern(slot.key).test(prompt)` 判断（`specDraft.ts:447`）——只剩文本槽位能命中。
- 触发：图片槽位改类型（image↔video）且正文引用了它。
- 后果：目前靠「编号是位置语义」侥幸不产生悬空引用，行为正确但判据是死的；一旦有人按注释「修正」成别的顺序，就会静默改 key 并留下悬空引用。属误导性死代码。
- 最小修复属主：`specDraft.rekeySlot`（改成用 `referencedKeys`/Mixed 解析后的 key 集合判断）；或改注释承认这是「改名安全」而非「防护」。
- 验证：`specDraft.test.ts` 加「正文引用过的 image 槽位改 video → key 不变」。
- **状态（2026-11-29）**：已修复。`rekeySlot` 改用 `referencedKeys(prompt, slots)`（先换算 Mixed→key）判断；新增 `{{Mixed 1}}` 形态回归。

### L2 · 字数计数把锚点标记算进去，与后端按归一化后的字数比不一致

- 证据：`SpecWorkspace.tsx:1051,1716`（`draft.prompt.length` 含 `⟦e:key⟧`/`⟦/e⟧`，每段约 +15 字符）；后端 `spec_gate.py:288` 比的是归一化后的 prompt。
- 触发：多个默认描述段 + 接近上限的提示词。
- 后果：计数虚高（提前变红、提前「超限」的错觉），或与预检 400 的字数对不上（同一屏两个数）。
- 最小修复属主：`SpecWorkspace`：计数与 `promptOver` 用 `stripAnchors(...)` 后的长度。
- 验证：`defaultText.test.ts` 或组件测试对比两个数。
- **状态（2026-11-29）**：已修复。保存预检、红字提示、计数条统一用 `stripAnchors(prompt).length`，与后端归一化口径一致。

### L3 · `AssetPicker` 用 effect 派生重置筛选，切换目标后有一帧用旧筛选发请求

- 证据：`AssetPicker.tsx:125-127`（`useEffect` 清 `picked`）、`165-167`（`useEffect` 复位 `pool`）；`136-160` 的 `filterIds`/`params` 在 effect 之前的那次渲染仍用旧 `picked`。
- 触发：槽位 A 挑了筛选标签后关闭，改选槽位 B（同一标签范围）。
- 后果：多一次注定被丢弃的 selection 请求；`keyword` 完全不复位（`100`），重新打开时还挂着上次的搜索词，看起来像「库里没素材」。
- 最小修复属主：`AssetPicker`：把 `picked`/`pool`/`keyword` 的复位放到 `key`（按 `open`+scope 重建）或用 `useState` 初始化 + `open` 变化时同步一次，别放在 effect 里。
- 验证：`AssetPicker.test.tsx` 断言重开时不带上次关键词。
- **状态（2026-11-30）**：已修复。复位改用 `useLayoutEffect`，在 React Query 取数 effect 之前清空 picked/pool/keyword；重开同一槽位也会清空上次勾选。

### L4 · 模板卡把服务端标签抄进本地 state

- 证据：`SpecWorkspace.tsx:2252`（打开打标面板时 `setTagIds(item.tagIds ?? [])`），卡片常驻本地 `tagIds`（`2079`）。
- 触发：标签面板开着时列表被失效刷新（保存/打标回来都会 `invalidateQueries`）。
- 后果：面板上的勾选还是旧值，点「保存标签」会把别处刚加的标签覆盖掉——非镜像原则（服务端数据走 React Query）在这里被破坏。
- 最小修复属主：`SpecCard`：面板打开时每次从 `item.tagIds` 派生（或受控给父级）。
- 验证：组件测试（刷新后勾选跟着变）。
- **状态（2026-11-29）**：已修复。打标面板打开期间用 effect 跟随 `item.tagIds` 更新本地勾选；服务端刷新后不再用旧值覆盖。

### L5 · 作者把容器名清空后新建容器，两个容器同名

- 证据：`specDraft.ts:239-246`（`nextGroupLabel` 过滤掉空标签，于是把空名容器视为「未占用」）；`slotGroups.ts:71-78`（空标签走段序回退 `封装槽位N`，与新建的名字相同）。
- 触发：容器 g1 名字清空（`SpecWorkspace.tsx:353-362` 允许写空），再「加封装」。
- 后果：界面上两个容器都叫「封装槽位1」，模板库两块标题一样；落库也是两条同名（不同 key）。
- 最小修复属主：`specDraft.nextGroupLabel`：把回退名也纳入占用集合（用 `groupLabels` 的结果）。
- 验证：单测（清空名 + 新建 → 名字不重复）。
- **状态（2026-11-29）**：已修复。`nextGroupLabel(slots, groups)` 用 `groupLabels` 的全量名字（含回退名）算占用；单测「空名 g1 + 新建 → 封装槽位2」。

### L6 · 模型目录未就绪时不清洗 `userSelectable` 参数，老草稿保存 400

- 证据：`SpecWorkspace.tsx:231`（`models` 由两个 query 拼）、`366-372`（`userSelectableKeys` 依赖目录命中，未命中返回 `[]`）、`397-400`（`dropUserSelectableParams` 空列表直接原样返回）。
- 触发：目录请求失败/未返回时打开含历史 `billingMode` 的草稿并保存。
- 后果：保存 400「计费模式由使用模板的人来选」——而前端本意是替他剔掉。属「清理逻辑依赖可选数据」的偶发失败。
- 最小修复属主：`SpecWorkspace`：`userSelectableKeys` 缺失时把「已知的 userSelectable 键」按契约常量兜底，或把清洗放到后端保存闸。
- 验证：组件测试（models 空数组 + 历史参数 → 提交 payload 不含该键）。
- **状态（2026-11-29）**：已修复。`userSelectableKeys` 始终并上契约已知键 `billingMode`，模型目录未就绪时也会剔除历史参数，保存不再 400。

## 4. 健壮性检查表

| 维度 | 结论 | 证据 |
|---|---|---|
| 输入校验 | 正文有实时门禁（非法引用/未闭合/手写编号），**槽位文案没有** | `promptDocument.ts:42-54`；`SlotCard.tsx:343-365`（M6） |
| 错误处理 | 统一 `fail` 到吸顶条；409 无恢复分支 | `SpecWorkspace.tsx:387-388,444-447`（M7） |
| 事务边界 | 保存与发布是两次请求，中间无原子性；发布失败留下已保存的新草稿 | `SpecWorkspace.tsx:434-443` |
| 异步阻塞 | 只禁按钮，不禁输入；响应覆盖草稿 | `1384-1392` vs `1681`（H2） |
| 并发/竞态 | 服务端 revision 乐观锁正确；前端无冲突解决；结构操作不统一收尾 | `spec_service.py:313-329`；`SpecWorkspace.tsx:620-816`（M4） |
| 超时/重试 | 保存/发布用全局 20s；无自动重试（合理，写操作） | `spec.api.ts:43-46`；`spec.queries.ts:105-110` |
| 幂等 | 保存同内容幂等、发布同指纹同版本；重复点按钮被 `busy` 挡住 | `spec_service.py:289,371-385` |
| 资源清理 | 锚点/引用清理覆盖正文；文案与跨槽位引用不覆盖 | `SpecWorkspace.tsx:796-817`（M3） |
| 权限 | 三类案例权限、发布权限、词表权限都按 `useCan` 收敛，无泄露入口 | `SpecWorkspace.tsx:238-249,1365-1373` |
| 日志/观测 | 前端只 toast，无事件上报；预检/发布失败无可关联 id（指纹仅预检成功时展示） | `SpecWorkspace.tsx:431` |

## 5. 测试缺口

1. **@ 与锚点共存**：没有任何用例在「已有默认描述」之后用 @（`SpecWorkspace.test.tsx` 只有粘贴引用与框选两类），H1 因此全绿。
2. **保存期间继续输入**：组件测试都是「点保存 → 断言请求体」，没有「请求在途改内容」的时序（H2）。
3. **预检 → 阻断**：`promptDocument.test.ts:23-56` 只测纯函数；`SpecWorkspace.test.tsx` 没有「本地预检命中 → 不发 save/publish」。FIX_PLAN 里 F3 的验收口径正是这一条。
4. **`optionalSlotRefCountError`**：只有 `defaultText.test.ts:281-291`，接线后需要组件级用例。
5. **能力长度上限**：只有 7000 的口径（`SpecWorkspace.test.tsx:473-481`），没有图片能力 2000 的用例（M2）。
6. **删槽位的连带清理**：只有正文引用计数（`SpecWorkspace.test.tsx` 删除相关用例），没有「其它槽位文案里的引用」（M3）。
7. **结构操作收尾**：拖空容器后新建容器（M4）、清空容器名后新建（L5）都没有用例。
8. **选择器分页**：`AssetPicker.test.tsx` 只覆盖首屏与标签筛选，没有第 2 页/翻页（M5）。
9. **409 / 保存失败后的状态**：`SpecWorkspace.test.tsx:1037` 只测「保存失败不走」，没测「失败后如何恢复」（M7）。
10. **异步 promote 失败路径**：只测成功（`SpecWorkspace.test.tsx:1729-1775`），`onError` 走 `fail` 未断言。

## 6. 与架构报告的对应

**F2 草稿结构编辑 module —— 部分证实，理由要换。**
- 证实：6 处 `slice → position → renumberRefs → setDraft` 确实存在（`SpecWorkspace.tsx:620-638`、`690`、`711`、`744`、`775`、`816`）。
- 证伪：报告说的「异步回调闭包旧草稿」在 `promoteCase`（`302-324`）不可达——确认框是 `fixed inset-0` 的 `Modal`（`shared/ui/Modal.tsx:166-174`），在途期间页面不可交互，索引不会失效。
- 真正的收益：结构操作缺少**统一收尾**（只有 `removeSlots` 调 `normalize`，`moveSlotTo` 不清 `groups` → M4），以及 `rekeySlot` 的判据因顺序而失效（L1）。收成一个 `(draft, op) -> (draft', notices)` 时应把「顺序→编号→锚点→文案」四步写在 module 内，`setDraft` 只留一处。
- **状态（2026-11-30）**：已落地 `draftOps.ts`；patch/move/add/remove/rename 六类操作统一收口，`normalize`/`groups` 清理与重编号顺序只留一处，页面 `setDraft` 仅剩 `applyOp` 一个写点；新增 10 条操作单测。

**F3 提交视图 —— 证实。**
- 预检对象与提交对象不同：`submit` 用**带锚点**的 `payload` 预检（`423`），发出去的是 `payloadWithoutAnchors`（`415-418,430,434`）。
- `optionalSlotRefCountError`（`defaultText.ts:376-395`）只被测试引用。
- 但要注意：`/validate`（预检按钮）跑的是**完整发布闸**（`spec_service.py:276-284`），所以分叉的表现是「两个入口结论不一致」（M1），不是「两边都误判」。修的时候让 payload 只构造一次，并把 `publishPreflight` 的判据补齐到后端 `_check_executable`/`validate_optional_slot_refs` 的同一集合。

**F4 提示词文档模型 —— 部分证实。**
- 重复确实存在：`RichPromptEditor.tsx:349-377,403-411,736-770` 与 `MentionTextarea.tsx:106-125,162-183` 各有一份 mention 检测/过滤/键盘导航/CursorMenu。
- 但 H1 的根因不是「组件里代码多」，而是**两套坐标（DOM 偏移 / value 偏移）没有单一 owner**：`serialize`、`lengthOf`、`pointOffset`、`setCaret`（`77-286`）各自维持换算，调用点（`712`）漏转一次就坏数据。所以 F4 的落点应是「值坐标系 + 锚点清单」的纯 module（`serialize`/`caretToValueOffset`/`paint` 的输入输出都只进出一个坐标系），而不是把两个编辑器合成一个；`contenteditable` 与 `textarea` 的 DOM 形态不同，共用面只能到这一层。
- **状态（2026-11-30）**：已落地 `promptCoordinates.ts`：序列化、值长度、DOM 点→值偏移、选区、设光标、公共前缀只此一份；锚点拼写由 `defaultText.anchorOpen` / `ANCHOR_CLOSE` 提供；补 8 条坐标单测，`RichPromptEditor` 只消费函数。

## 7. 未验证与开放问题

1. **React Query 的 onSuccess 闭包时机**：我按 v5「options 每渲染更新」判断 `promoteCase` 用的是最新渲染的 `patchSlot`；若版本行为不同，该路径存在旧 `draft` 快照覆盖的风险。F2 的结论不依赖它（弹窗期不可交互），但若将来去掉模态，需重评。
2. **`fromCaseSnapshot` 透传未知键**：`specDraft.ts:291-309` 用 `{...blankSpec(), ...raw}` 把案例快照原样并入；若快照里带 `id`/时间戳等非契约键，`TemplateSpecIn` 是否 `extra=forbid` 未读后端模型，未验证。
3. **锚点被浏览器拆成嵌套 span**：在锚点段首/段中打字时 `paint` 会重建 DOM，但用户拖选/粘贴可能让同一段出现两个 `data-anchor` 节点；`serialize`（`91-93`）会产出嵌套标记，`parseAnchors` 只取一层，残留 `⟦/e⟧` 会被 `stripAnchors` 处理掉、但那份内容可能进 `empty_text`。未构造复现，标记为猜测。
4. **音频槽位被引用**：`referenceChipsOf` 明确不提供音频（`specDraft.ts:710-712` 注释「引用必然 400」），但 `promptRefError`（`993-1034`）只判 key 存在、不判 `refMode`，`DefaultTextMenu` 也不排除音频/文本（`DefaultTextMenu.tsx:57-59`）→ 通过框选可以产出 `{{slot:audio_1}}`。保存/发布是否当场拒，我只确认了编译期会拒（`compile.py:194-198`），未确认 `validate_spec` 是否也拒；若不拒，就存在「发布成功但填表点生成才 400」的时间差，应按 M 级补一条前端判据。
5. **`/template-specs/limits` 是否可能改成按能力返回**：当前契约只有一个数（`schema.ts:1670-1673`），M2 的修法要么扩契约、要么前端借模型目录取 min；未评估契约生成物改动成本。
6. **`dirty` 的每次渲染开销**：`authoredFingerprint`（`specDraft.ts:535-559`）在每次按键都做全量 `stableStringify`（`SpecWorkspace.tsx:265`），20 个槽位 × 每次输入；未做 profile，不确定是否达到可感知的卡顿，故未立项。