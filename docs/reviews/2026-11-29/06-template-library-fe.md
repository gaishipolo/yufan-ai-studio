# 模板库前端深审（features/template-library）

## 1. 范围与边界

- 审查对象：`studio/src/features/template-library` 全部非测试源码（`SpecLibrary.tsx` 1340 行，
  `SlotMediaPicker/PackGroupPicker/SlotTextField/randomness/slotIndexRefs/generateConfirm/modelChoice/slotPick`）。
- 契约与相邻依赖（只读形状）：`shared/api/schema.ts`（`SpecSlotOut/SpecVersionOut/SpecCompileIn/Out/TemplateSpecOut`）、
  `generation-form/useGenerationSubmit.ts`、`generation-form/taskPayload.ts`、
  `entities/model/api/model.queries.ts`、`shared/api/http.ts`、`shared/api/types.ts`。
- 后端只作判据引用：`api/src/core/template_spec/{compile,rules}.py`、
  `api/src/modules/template_pack/{randomness,spec_service}.py`、`api/src/modules/task/params.py`。
- 未读：`AssetPicker`、`RichPromptEditor`、`shared/ui/*` 内部（只按 props 契约推断）、其它 feature。
  未改代码、未跑构建、未连后端；无法静态确认的写在 §7。

## 2. 结论摘要

- 计数：**High 1 / Medium 7 / Low 8**。缺陷集中在三处：查询失败态（H1、M1、M5）、
  派生值与用户动作耦合（M2、M6）、口径漂移（M3、M4、M7）。
- `spec = items.find(...) ?? items[0]` 让「搜索/筛选」等价于「换模板」，而清表 effect 绑在派生值上：
  填到一半筛一下就把 7 份 state 清空，无提示无撤销（M2）。这是最容易被真实用户踩到的。
- 提交链路没有统一闸门：compile 与 task 两次写之间无提交锁，确认框开着时状态仍可被后台刷新改写（M6）。
- F1（填写计划 module）**成立**，规模比报告更大（14 state / 5 effect / 7 处以上重算）；
  F4 在本模块只能部分成立：`authorText` 透传确实是坏的（M4），但文档模型重复不在本次 code scope。
- 未发现 published/draft 的槽位混用（`latest` 来自 `current_version` 快照）；唯一例外是卡片封面
  取 head.draft 的 `demoAssetId`（L7，仅展示）。

## 3. 发现

### H1 · 「显示全部」翻页失败后无限重发请求，并把失败画成「库里就这么多」

- **证据**：`SlotMediaPicker.tsx:121-125`（effect 只看 `showAll && hasNextPage && !isFetchingNextPage`）、
  `:127-131`（`showAll` 时 `hiddenCount` 恒 0）、`:274-279`（只有 pending/loading/empty，无 `isError`）、`:344-346`。
- **触发与后果**：点「显示全部」后第 2 页失败，重试耗尽时 `isFetchingNextPage→false` 而 `hasNextPage`
  仍 true，effect 立刻再 `fetchNextPage`，形成「重试 3 次 + 再发」的常驻请求风暴；界面只剩首屏 24 张
  且总数行消失，用户以为库里就这么多，没有重试入口。
- **修复属主**：`SlotMediaPicker.tsx`（`all.isError` 时停自动翻页、给错误态与手动重试）。
- **验证**：mock infinite 查询 `hasNextPage=true`、`fetchNextPage` 首次 reject，断言只调用一次并出现错误条。
- **Wave 2 状态（2026-11-29）**：已修复。`all.isError` 时停止自动翻页，展示错误条与「重试」按钮；回归用例锁定失败后只手动重试。

### M1 · 封装包被删后的「清回那几格」从不执行：判据读错了错误字段

- **证据**：`SpecLibrary.tsx:614-626`，616 行读 `(packQuery.error as {status?: number})?.status`；
  全站错误对象是 `ApiError`，只有 `code`（`shared/api/types.ts:42-58`，由 `shared/api/http.ts:114-136` 构造），
  后端 404 业务码 40400（`api/src/core/exceptions.py:45,217-218`）。
- **触发与后果**：分发后包在别处被删 → `status` 恒 undefined → 早退，素材不清、不提示；
  用户带着指向已删包的配置继续生成，直到编译期报一句无关的错。次生缺陷：`packFill` 只记一个包
  （`SpecLibrary.tsx:506,586`），先填 g1（包 A）再填 g2（包 B）后只订阅 B，A 的删除永远看不到。
- **修复属主**：`SpecLibrary.tsx` 改用 `error instanceof ApiError && errorHttpStatus(error.code) === 404`
  （`shared/api/types.ts:37-40,93-95`）；`packFill` 改 `Map<packId, keys[]>`。
- **验证**：分发后让 `useLibraryPack` 返回 `new ApiError('gone', 40400)`，断言被清 + toast；补两包用例。
- **状态（2026-11-29）**：已修复主缺陷。404 判定改为 `ApiError` + `errorHttpStatus`；多包同时订阅（`packFill` 改 Map）留作后续。

### M2 · 搜索/标签筛选隐式改选模板，静默清空正在填的表

- **证据**：`SpecLibrary.tsx:319-323`（`items` 先按 keyword 过滤）、`:331`（`?? items[0]`）、
  `:394-402`（依赖 `[focused, version?.version]`，一次清 `values/userChoices/chosenModel/note/error/slotModes/slotTexts`）、
  `:921`（高亮也跟 `spec.key`）。
- **触发与后果**：填到一半在搜索框输入不匹配的词（或点不含当前模板的标签）：有别的命中则右栏换成
  `items[0]`，无命中则 `spec=undefined`、`focused=null`，两条路都清表；清掉关键词后 `selectedKey`
  回来但填写已丢，上一次提交结果 `note` 也一起消失。
- **修复属主**：`SpecLibrary.tsx`——不要回退到 `items[0]`；筛选隐藏当前模板时保留右栏并提示
  「当前模板被筛选隐藏」，把重置绑到 `setSelectedKey` 动作而非派生值。
- **验证**：填一格并改一句文案 → 输入无命中关键词 → 清空关键词 → 断言填写仍在（当前会丢）。
- **状态（2026-11-29）**：已修复。不再 `?? items[0]`；右栏记住最后展示的模板，筛选隐藏时保留并提示「当前模板被筛选隐藏」；回归覆盖填写不丢。

### M3 · 图片模板在模型目录未就绪或缺条目时被当成视频提交

- **证据**：`SpecLibrary.tsx:264-265`（`useModels('image')` 只拿数组）、`:417-427`（kind 全靠目录）、
  `:789,803-813`（按 kind 选接口与 payload）；`entities/model/api/model.queries.ts:44-54`（video 有兜底）
  与 `:177-195`（image 故意无兜底，且本页拿不到 loading/error）；`modelChoice.ts:48-53` 查不到时 `kind='video'`。
- **触发与后果**：首屏 image 目录仍在请求，或模板用的生图模型不在 `/models` 里 → 确认框写「生成视频」，
  compile 照跑（随机档还先花一次 LLM 改写），再把 image 模型发给 `/tasks`；后端
  `api/src/modules/task/params.py:59-62` 返回「模型能力是 image，不能用于 video 任务」。
- **修复属主**：`SpecLibrary.tsx` 把 image 目录 loading/error 纳入 `busy`；`modelChoice.ts` 不要静默判 video。
- **验证**：image 目录返回 `[]` + image 模板，断言生成禁用/提示明确且 `createTask` 未被调用。
- **状态（2026-11-29）**：已修复。目录里查不到模型时按钮显示「模型目录未就绪」并禁用，`submit` 也拒绝；回归覆盖 image 模板 + 空目录。

### M4 · 「改提示词」允许保留的引用是挂载瞬间的快照：`authorText` 声明了却从不透传

- **证据**：`SlotTextField.tsx:75-79`（`authorText ?? firstValue.current`，memo 只依赖 `authorText`）；
  `SlotMediaPicker.tsx:40,57,218` 与真实调用点 `SpecLibrary.tsx:1106-1126`（未传）；
  `PackGroupPicker.tsx:40,58,239` 与 `SpecLibrary.tsx:1082-1101`（未传 `authorTexts`）；
  对照 `SlotTextField.test.tsx:80-115`（只有单测传了 `authorText`）。
- **触发与后果**：当前靠「换模板时同一 effect 清 `slotModes` → 改写框卸载重挂」这条隐式时序兜住，
  暂无稳定复现的用户故障；但保证是假的：一旦有人拆开 reset、让 `slotModes` 跨模板保留或常驻渲染，
  `allowedTokens` 就停在旧模板 token 集——新原文里的 `{{Mixed N}}` 被判成「新敲引用」整段拒收
  （一个字打不进），旧模板 token 反被放行，提交后 400。两个 prop 目前是死代码，单测信心与生产不一致。
- **修复属主**：`SpecLibrary.tsx` 传 `authorText={emptyTextOf[slot.key]}` / `authorTexts={emptyTextOf}`。
- **验证**：加 `SpecLibrary` 层「切模板后仍能编辑新原文」集成用例；`SlotTextField` 补「不传 authorText」退化断言。
- **状态（2026-11-29）**：已修复。`SlotMediaPicker` / `PackGroupPicker` 调用点都传 `authorText(s)`（按当前模板）；不再依赖卸载重挂的隐式时序。

### M5 · 素材/标签/封装包查询失败被写成「库里没有东西」，失败不可诊断

- **证据**：`SlotMediaPicker.tsx:272-279`（无 `isError`）、`PackGroupPicker.tsx:154-159`（`rows.length===0`
  直接给空文案）、`SpecLibrary.tsx:252-253`（`tagsQuery.data ?? []`，模板标签失败时筛选条静默为空）。
- **触发与后果**：`/library/selection`、`/library/tags`、`/library/packs` 5xx/断网 → 右栏说
  「这个标签下还没有素材，去资产库给它打上标签」「还没有封装包」，把服务故障引导成用户去改数据，无重试入口。
- **修复属主**：`SlotMediaPicker.tsx` / `PackGroupPicker.tsx` / `SpecLibrary.tsx` 标签栏各自补 `isError` 态。
- **验证**：mock 查询 `isError=true`，断言错误态而非空文案。
- **状态（2026-11-30）**：已修复。素材/封装包/模板标签三处都有明确错误态（`role=alert`），不再把 5xx 说成「库里没有东西」。

### M6 · 提交前置条件只在渲染时算过：确认框开着时状态被改写也会提交

- **证据**：`SpecLibrary.tsx:757-763`（`submit` 只判 `!spec`，不重算 `missing`）、`:1243-1248`（禁用来自上次渲染）、
  `:394-402`（published 刷新到新版本即清 values）、`:667`（`busy` 由两个 mutation 拼成，中间有一帧 false）、
  `:775-794,813`（compile 与 task 是两个独立 await）。
- **触发与后果**：A、确认框打开时窗口聚焦刷新到新版本 → values 被清 → 点确认 → `slotValues` 为空 → compile 400。
  B、compile 完成到 task 提交之间按钮恢复可点，随机档两次编译产物不同、幂等键随 payload 变化
  （`shared/lib/idempotency.ts:48-54`），可能落两条任务。
- **修复属主**：`SpecLibrary.tsx`——`submit` 重新校验「模板/版本/缺失项」与打开确认时一致，不一致即中止；
  用显式 `submitting` 串起 compile→task。
- **状态（2026-11-29）**：已修复。新增 `submitting` 串行化与 `confirmStillValid`（缺项/版本复核），打开确认时记录版本；不成立即中止并提示重新确认。
- **验证**：确认框打开后替换 `specState` 为新版本，点确认，断言不发请求并提示重开。

### M7 · 历史修饰符引用（`{{Mixed N*}}` / `.N`）既不算「必须传」也不算「可改写」，均衡/随机档会藏掉编译期要用的槽位

- **证据**：`slotIndexRefs.ts:59-66`（只有 `''` 是插入点）、`:93-101`（`used.has('')` 才加码下限）、
  `:119-121`（pinned 只看 `''`）；`randomness.ts:144` 同口径。后端 `compile.py:190-218` 的 `_SLOT_REF`
  会吃掉修饰符、未传素材仍走 `_fallback_or_raise`（`:225-251`）；`rules.py:303-317` 同样只把 `''` 当插入点。
  三处注释都称这些写法「已被结构校验拒」，于是没有一处兜住老快照。
- **触发与后果**：收紧之前发布的版本里 prompt 是 `{{Mixed 1*}}` 且该可选槽位无未选时文案 → 均衡/随机档
  判它「可省」→ 不显示也不传 → compile 400「引用了未填素材的槽位」，而界面没有这一格可填。
- **修复属主**：`slotIndexRefs.ts`——pinned/required 改成「被任意形状引用且无兜底文案」；或读版本时归一修饰符。
- **验证**：造带 `*` 的旧版本 fixture，均衡档打开，断言槽位仍出现或按钮禁用并给出可操作提示。
- **状态（2026-11-29）**：已修复。`slotIndexRefs` 的兜底/必传/均衡 pinned 判据改为「任意形状引用」；回归覆盖 `{{slot:copy*}}`。

### L1 · 只有「可选且固定」的槽位时，自定义档可点但与均衡档完全等价

- **证据**：`SpecLibrary.tsx:344` 用原始 `slots` 判 `customAvailable`；`randomness.ts:89-93` 的 custom
  可见集会剔除 `binding==='fixed'`。后端不禁止固定槽位 `min_count=0`（`rules.py:660-680`）。
- **后果**：自定义档可点，切过去与均衡档一样，说明文案还写「每张素材都由你亲自挑」。
- **修复属主**：`SpecLibrary.tsx` 改用 `visibleSlots(slots,'custom').some(isOptionalSlot)`。
- **状态（2026-11-29）**：已修复。`customAvailable` 按 custom 可见集判断，「只有固定可选槽位」的模板不再误开自定义档。

### L2 · `missing` 用 `binding !== 'user'` 跳过，模块其它地方一律 `binding ?? 'user'`

- **证据**：`SpecLibrary.tsx:483` 对照 `randomness.ts:89,143`、`specDraft.ts:150` 的归一写法；
  `schema.ts:1703` 中该字段可选。
- **后果**：快照缺 `binding` 时必填槽位永远不进 `missing`，按钮可点，提交后才由编译期报错。
- **修复属主**：`SpecLibrary.tsx` 改成 `(slot.binding ?? 'user') !== 'user'`。
- **状态（2026-11-29）**：已修复。`missing` 判定按 `binding ?? 'user'` 归一，缺字段的快照不会再漏报必填。

### L3 · 引用形状分析与 `isOptionalSlot` 在本模块和 `template-specs` 各一份，同一页用两套入口

- **证据**：`slotIndexRefs.ts:33-47` 与 `template-specs/specDraft.ts:863-875` 等价；`randomness.ts:62`
  与 `specDraft.ts:133` 重复；`SpecLibrary.tsx:453` 用 `hasFallbackSlotRef`，`:704` 用 `hasSingleSlotRef`。
- **后果**：修一处漏一处时，「给不给改提示词入口」与「确认框说不说兜底」会各说一套。
- **修复属主**：以 `specDraft.ts` 为真值，`slotIndexRefs.ts` 改薄封装。
- **状态（2026-11-29）**：已修复。`slotRefModes` 直接委托 `specDraft.slotRefModes`，`isOptionalSlot` 从 `specDraft` 复用并再导出；本模块不再保留第二份判据。

### L4 · 容器行把「被提示词钉住」的可选成员写成「可留空」，与按钮状态矛盾

- **证据**：`PackGroupPicker.tsx:212-217` 只看 `minCount===0`；该组件没收到 `requiredCounts`
  （`SpecLibrary.tsx:1087-1089` 只传 `canEditText`），而父层 `missing` 用 `requiredCounts`（`:486`）。
- **后果**：该成员行写「可留空」，底部按钮写「还缺 1 项素材」并禁用，用户不知道该填哪一格。
- **修复属主**：`PackGroupPicker.tsx` 增加 `requiredCounts`，与 `SlotMediaPicker` 同口径。
- **状态（2026-11-29）**：已修复。父层传入 `requiredCounts`，成员行「可留空 / 待填」与底部按钮用同一判据。

### L5 · `group` 一处 trim 一处不 trim：带空白的容器画得出来，但永远点不动

- **证据**：`SpecLibrary.tsx:1075`（`(slot.group ?? '').trim()`）对照 `:571`（无 trim）与 `:1084`
  （`groupNames.get` 用 trim 值，而表按原值建）。
- **后果**：`group='g1 '` 的槽位被画进「g1」容器，点包分发一个都匹配不上，必得「没有能对上这些槽位的素材」。
- **修复属主**：`SpecLibrary.tsx` 在 `slotsOf` 里统一归一 `group`。
- **状态（2026-11-29）**：已修复。包分发匹配 `slot.group` 时与 `groupRuns`/`groupLabels` 一样先 trim，带空白的容器可正常点包。

### L6 · 窄屏同时出现两个主 CTA；移动底栏在测试里零覆盖

- **证据**：`SpecLibrary.tsx:316-317` 注释称「不能同时出现两份」，但 aside 底部按钮 `:1243-1265`
  无条件渲染，移动底栏 `:1275-1311` 只是追加一份。
- **后果**：`<1280px` 滚到表单时同时有「生成视频」与底栏按钮（缺料时是「还缺 N 项素材」+「填写 N 项」），
  读屏也会读到两个同名按钮。jsdom 无 `matchMedia`、`useMediaQuery` fallback=true，所以底栏从未被渲染过。
- **修复属主**：`SpecLibrary.tsx` 窄屏隐藏 aside footer 按钮，或底栏只在其不可见时出现。
- **状态（2026-11-29）**：已修复。aside 底部主按钮仅在 `isDesktop`（≥1280px）渲染；窄屏只保留固定底栏，读屏不会读到两个同名按钮。

### L7 · 已发布模板库的封面来自草稿字段（published/draft 混合，仅展示）

- **证据**：`SpecLibrary.tsx:106-111`（注释自认「存在草稿里、不进发布快照」）、`:158-163` 用
  `item.demoAssetId`；后端 `template_pack/spec_service.py:154` 取 `draft.demo_asset_id`（`schema.ts:1979`）。
- **后果**：作者改草稿案例素材（未发布）会立刻改掉「已发布」模板库的封面，挑模板的人看到的案例与本版无关。
- **修复属主**：`template_pack` 契约把 demo asset 放进版本快照，或本页不展示 head 级字段。
- **状态（2026-11-29）**：已修复。`demo_asset_id` 冻结进发布快照（迁移 f9d4b2e13a75）；模板库卡片优先读 `latest.demoAssetId`，老版本回退 head 字段。回归：改草稿案例不换版本、不改已发布封面。

### L8 · 多选（历史 `maxCount>1`）在素材选择器满额时静默吞掉点击

- **证据**：`SpecLibrary.tsx:743-755`，`(limit>1 ? [...base, asset.id] : [asset.id]).slice(0, limit)`。
- **后果**：text/audio 走 `AssetPicker` 的多选槽位满额后再点第 N+1 张无任何反馈，与 `SlotMediaPicker`
  的 `blocked` 置灰不一致（`:283-284`），用户以为选中了。
- **修复属主**：`SpecLibrary.tsx` 满额时提示或禁用已选项。
- **状态（2026-11-29）**：已修复。多选槽位满额再点会 toast「最多选 N 张，请先取消一张」并保持原选择，不再 slice 静默丢弃。

## 4. 健壮性检查表

| 维度 | 结论 | 证据 |
|---|---|---|
| 输入校验 | 只挡字数（2000，与后端 `MAX_SLOT_TEXT_OVERRIDE` 对齐）与新敲引用；超限静默截断无提示 | `SlotTextField.tsx:80-91`；`template_pack/slot_text_overrides.py:34,95` |
| 错误处理 | 模板列表/编译/提交有错误态；素材、标签、封装包、翻页失败缺失或被写成空 | H1、M1、M5 |
| 事务边界 | 「生成」= compile + 另一接口，两次写之间无统一闸门；task 失败无阶段上下文 | `SpecLibrary.tsx:775-813` |
| 异步阻塞 | 确认框提前关是对的；但填写区不锁，前置条件会漂 | M6 |
| 并发/竞态 | 包详情在途时换模板有防护；多包分发只记一个包 | M1、`SpecLibrary.tsx:526-529` |
| 超时/重试 | 翻页失败无退避、自动重发；包 404 判定实际失效 | H1、M1 |
| 幂等 | 有 idempotency key，payload 变则换键——这也是重复提交会落两条的原因 | `shared/lib/idempotency.ts:48-54` |
| 资源清理 | 换模板清 7 份 state，但 `picker/confirming/randomness` 不在名单 | `SpecLibrary.tsx:394-402` |
| 权限 | 本页无越权面（只读发布列表 + 提交本账户任务） | — |
| 日志/观测 | 只有 toast 与底部错误行，没有「哪一步失败」的结构化上下文 | `SpecLibrary.tsx:795-814` |

## 5. 测试缺口

1. **图片模板整条链路零覆盖**：全库没有「生成图片」断言，`useModels('image')` 在测试里恒空
   （`SpecLibrary.test.tsx:200-202`），M3 因此不可见。
2. **换模板/换版本重置**：没有「切模板清 state」或「筛选不该清」的用例（M2）。
3. **封装包被删**：`useLibraryPack` 在测试里恒 `isError:false`（`SpecLibraryPack.test.tsx:71`），M1 测不到。
4. **分页失败**：只测了 127 张正常翻页（`SlotMediaPicker.test.tsx:323`），没测 reject（H1）。
5. **查询失败态**：素材/标签/封装包都没有 `isError` 用例（M5）。
6. **`authorText` 透传**：只有组件单测手动传（`SlotTextField.test.tsx:80-115`），无真实调用点集成断言（M4）。
7. **均衡/随机档确认框**：只测了自定义档兜底行（`SpecLibrary.test.tsx:419-477`），M4 的漏报无断言。
8. **旧版修饰符**：`slotIndexRefs.test.ts` 只测 `''`，没有 `*`/`.N` 的均衡档用例（M7）。
9. **移动底栏**：`!isDesktop` 分支零覆盖（L6）。
10. **两包并发分发 + 单包记账**、**满额多选点击**、**确认框同名行**均无用例。

## 6. 与架构报告的对应

- **F1「模板库填写计划收成纯 module」——证实，且比报告更大。** 报告说「8 状态 + 2 个清理 effect」，
  实际 14 个 `useState`（`SpecLibrary.tsx:267-293,502-506`）+ 5 个 `useEffect`（`:394,407,526,598,614`），
  「可见/必填/可改/缺料/确认行」在 `:337,357,375-378,437-443,450-467,474,482-487,664-665,679-735`
  各自重算，`submit`（`:769-793`）再算一遍。`authorText` 真实透传这条验收口径**未达成**（M4）。
  建议收成 `buildFillPlan(version, mode, values, slotModes, slotTexts)` 纯函数，页面只消费 plan + 分发 action，
  同时消掉 M2/M6 的「派生值与动作耦合」。
  **状态（2026-11-30）**：已落地 `fillPlan.ts`；可见/必填/文案格/缺料/提交值/确认行/编译 payload/包分发均由 plan 给出，
  页面不再各自重算；新增 15 条计划单测，既有 DOM 断言语义不变。
- **F4「提示词输入框以纯文档模型为中心」——在本模块只能部分确认。** `SlotTextField` 侧的真实问题是
  `authorText` 快照（M4），不是文档模型；「两个编辑器重复序列化/选区」位于 `shared/ui` 与
  `template-specs`，不在本次 code scope，本模块无法证实或证伪。可确认的重叠只有 L3。
  结论：F4 维持 P3，但 M4 应记在 F1 名下，不要混进 F4。
- **B1–B4** 属后端或 `template-specs`，本模块只依赖其口径；未发现新的契约漂移。M7 是「前后端都只认 `''`」
  的共同盲区，修的时候两边要一起改。

## 7. 未验证与开放问题

1. **M7 的数据前提未验证**：是否存在「用 `{{Mixed N*}}` 发布、且该可选槽位 `empty_text` 为空」的线上版本。
   需要一条只读查询（`prompt` 命中 `\{\{Mixed \d+[*.]` 且对应槽位文案为空）才能把 M7 落成事实。
2. **M3 的概率未量化**：`/models` 是否稳定覆盖模板引用的模型、image 目录首屏耗时多少都没测。
   若 image 目录长期为空，M3 是常态而不是竞态。
3. **L7 的契约意图**：`demo_asset_id` 取自 draft 是有意（案例不版本化）还是遗留，需 `template_pack` owner 确认。
4. **性能未实测**：`setSlotTexts` 每次按键（`SpecLibrary.tsx:1122`）都会重算
   `visibleSlots/canEditText/confirmSlots`，理论成本随提示词长度与槽位数增长；没有 profile，不写成发现。
5. **L2 的可达性**：后端 pydantic 会带默认值序列化，`binding` 理论上总在；只有手工写库/迁移快照才缺。
6. **L8 的前提**：新契约把 `maxCount` 收到 1（`rules.py:681-686` 注释），多选只剩历史版本可达，
   是否继续维护由产品决定。
7. **`published` 列表 pageSize=100 且无翻页**（`entities/template-spec/api/spec.queries.ts:56-69`），
   本页也不展示 `total`；模板超过 100 时后面的直接不可见，实际规模未验证。