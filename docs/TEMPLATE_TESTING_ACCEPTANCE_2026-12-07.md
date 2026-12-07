# 模板封装「测试中」状态 · 手工验收记录（2026-12-07）

> 计划来源：<code>docs/superpowers/plans/2026-12-05-template-testing-state.md</code> Task 6 Step 6
> （六条手工验收）。此前这份计划没有任何执行痕迹，本轮按那六条逐条在浏览器里跑完。

## 0. 一句话结论

六条手工验收全部跑完：**五条通过**，第 2 条的「生成」只验到「提交成功」（隔离环境无供应商凭据、
worker 未启动，出不了片，属环境受限）。过程中抓到 **一个真实 UI 缺陷**：模板库在「已发布」集合
为空时，整个工具栏（含状态切换「已发布 / 测试中」）不渲染，导致刚「测试发布」的模板在模板库里
**没有任何入口能看到**。该缺陷已在同轮修掉并在浏览器里复验（见第 4 节末尾）。

## 1. 验收环境（与生产完全隔离）

| 项 | 值 | 说明 |
|---|---|---|
| 后端 | <code>127.0.0.1:8099</code> | <code>app serve --port 8099</code> |
| 前端 | <code>127.0.0.1:5173</code> | <code>vite --strictPort</code>，<code>VITE_API_PROXY_TARGET=http://127.0.0.1:8099</code> |
| 数据库 | 独立 sqlite <code>api/var/e2e-testing.db</code> | **不是** <code>.env</code> 里的 PostgreSQL <code>127.0.0.1:5433</code> |
| 存储 | <code>STORAGE_DRIVER=local</code> + <code>STORAGE_LOCAL_ROOT=api/var/e2e-storage</code> | <code>.env</code> 里是 <code>s3</code>（真实 OSS），已覆盖 |
| 归档 | <code>ARCHIVE_DRIVER=local</code> + <code>MEDIA_ARCHIVE_ROOT=api/var/e2e-archive</code> | <code>.env</code> 里指向 Z4S-XI5Y 共享盘，已覆盖 |
| 运行工作区 | <code>TASK_RUNS_ROOT=api/var/e2e-runs</code> | 同上，已覆盖 |
| worker | <code>WORKER_ENABLED=false</code> | 不提交任何真实生成任务 |
| 前端 mock | 未设 <code>VITE_USE_MOCK</code> → <code>USE_MOCK=false</code> | 走真实后端；证据：<code>GET 5173/api/v1/template-specs/limits</code> 返回后端真实值 <code>{promptMax:20000, promptExecutionLimit:7000, imagePromptExecutionLimit:2000}</code> |

**隔离核验（实测）**：上传的 4 个素材字节全部落在
<code>api/var/e2e-storage/library/blobs/</code>（3 个 PNG + 1 个 MP4），<code>api/var/e2e-archive/</code> 为空，
没有写进真实 S3 或共享盘。

## 2. 角色、素材与模板

| 角色 | 账号 | 权限 |
|---|---|---|
| A（作者） | <code>e2e_author</code> | template_pack:read/create/publish、catalog:read、library:read/update/create、task:create + 对应页面码 |
| B（读者） | <code>e2e_reader</code> | template_pack:read、catalog:read、library:read + 对应页面码 |

口令统一 <code>e2e-pass-12345</code>（隔离库内的临时账号）。

| 模板 key | 用途 | 验收时状态 |
|---|---|---|
| <code>e2e-spec-701798</code> | 主证据模板（作者 A） | testing |
| <code>e2e-pub-401489</code> | 「转测试 → 正式发布」往返 | published → testing → published |
| <code>e2e-fill2-363966</code> | 填表与提交（槽位带真素材库标签） | testing |
| <code>e2e-priv-401489</code> | 私有固定素材 → 正式发布应被 400 拦 | draft |
| <code>e2e-pub2-402025</code> | 让「已发布」集合非空（绕开第 4 节缺陷后继续验后面的条目） | published |

素材：一条 H.264 原片（<code>e2e-clip.mp4</code>）+ 三张 PNG（两张团队可见、一张仅自己可见），
并给两张图打了素材库标签「验收素材」。

## 3. 六条逐条结果

| # | 计划要求 | 实测结果 | 证据 |
|---|---|---|---|
| 1 | 作者在封装页保存并点「测试发布」：成功提示引导到模板库「测试中」 | 保存草稿 → toast「已保存（第 2 次修订）」；点「测试发布」→ toast「**已生成测试版 v1；切到模板库「测试中」筛选即可测试**」 | 浏览器实测 |
| 2 | 模板库默认「已发布」看不到该模板；切「测试中」能看到，A 可正常填表、生成 | 默认档只给空态「还没有已发布的模板」；切「测试中」→ 列表 1 个模板、标签筛选「验收标签 1」；选中后主图槽位「**已选 1/1 · 共 2**」，生成按钮从「还缺 1 项素材」变为可点的「生成视频」；确认框「确认生成视频？」列出模板/模型/素材/参数/计费 → 提交 → toast「**已提交：填表模板 363966**」 | 浏览器实测（**出片属环境受限**，见第 5 节） |
| 3 | B 切「测试中」能看到卡片，但卡片置灰、显示「仅作者可测试」；点击只弹提示，不进入填表 | B 视角：卡片带「仅作者可测试」文字，<code>aria-disabled="true"</code>、<code>disabled=true</code>、<code>cursor-not-allowed</code>；点击被浏览器层拒绝（<code>NOT_ACTIONABLE: it is disabled</code>）；右栏显示「这些模板正在测试中 / 只有作者可以填表和生成」，**没有**填表面板 | 浏览器实测。**与计划原文有出入**：实现是「直接不可点」，不是「点击弹提示」，见第 5 节 |
| 4 | B 用接口直接调 <code>compile</code> / 详情，得到 404 | B：<code>GET /template-specs/{key}</code> → **404**；<code>POST /template-specs/{key}/compile</code> → **404**。同接口作者调用返回 400（槽位参数校验，非权限问题） | 接口实测 |
| 5 | A 对已发布模板点「转测试」：确认后 B 在「已发布」中消失；A 仍可在「测试中」使用 | 确认框原文：「转为测试中？『已发布模板 401489』会立即从其他人的模板库中移除，作者仍可继续测试。…不会新增版本；之后点「正式发布」即可恢复所有人可用。」→ toast「已转为测试中：已发布模板 401489」。B 的 published 列表**不含**该 key、testing **含**该 key；A 在模板库「测试中」档选中它 → 填表面板正常出现、无「仅作者可测试」 | 浏览器 + 接口实测 |
| 6 | A 点「正式发布」：B 重新在「已发布」看到完整模板；若模板含私有固定素材，正式发布被 400 拦住 | 重新发布 → 卡片回到「已发布 v1」；B 的 published 列表**含**该 key、testing 不含；B 的详情 **200**，<code>status=published</code>、<code>currentVersion=1</code>、带完整版本内容；B 在模板库「已发布」档能看到该卡片且可点（<code>disabled=false</code>）。私有素材那条：点「发布」→ 页面提示「**固定素材只有你自己能看到，发布后别人用不了：db1cf03e601f4c3d99cea7362e538fce。请把它移进案例池，或改成团队可见。**」（接口同回 400） | 浏览器 + 接口实测 |

## 4. 抓到的缺陷：模板库在「已发布」集合为空时，状态切换入口整体消失

**现象**：模板库的「已发布 / 测试中」是**换集合**的开关（<code>Segmented</code>，<code>aria-label="模板状态"</code>），
但它长在工具栏里；而工具栏在「整页空态」分支**之后**才渲染。于是：

- 作者刚「测试发布」完、还没发布任何正式模板时 → 模板库整页是空态
  「还没有已发布的模板 / 去模板封装新建」，**工具栏不渲染** → 没有「测试中」这个选项可点；
- 作者把最后一个已发布模板「转测试」后 → 同样回到这个空态，**再次失去「测试中」入口**。

而此时后端是好的：<code>GET /api/v1/template-specs/published?status=testing</code> 明确返回了这些模板
（本轮实测：作者与读者都能拿到 <code>e2e-spec-701798</code>）。**即后端有、UI 够不着。**

**复现（本轮两次，均实测）**

1. 新建模板 → 测试发布 → 打开模板库 → 页面停在空态，找不到「测试中」按钮；
2. 打开模板库 → 已发布档 → 把最后一个已发布模板转测试 → 回到模板库 → 又回到空态。

**根因**：<code>studio/src/features/template-library/SpecLibrary.tsx:866</code>

    if (items.length === 0 && !hasActiveFilter && !published.isLoading) {
      return <EmptyState title="还没有已发布的模板" ... />;   // ← 提前 return
    }
    return (
      <div ...>
        <div className="sticky ...">   // ← 状态切换 Segmented 在这里（约 :914）

也就是说：**只要当前档一张都没有，整页（含状态切换）被空态顶掉**。而
<code>testing</code> 空态分支里其实已经写好了对称的「看已发布模板」按钮（约 <code>:868-878</code>），
published 空态却没有「看测试中的模板」—— 两侧不对称。

**影响**：作者把模板转成测试中之后，模板在模板库里等于消失；别人（读者）也无法从模板库
切到「测试中」去看它有没有可测的东西。功能本身（后端语义、卡片置灰、404 守卫）是对的，
坏的是**入口**。

**建议修法（两条，二选一）**

1. 把状态切换从工具栏里提出来，在空态分支也渲染（最小改动，但要动 JSX 层级）；
2. 给 published 空态补一个与 testing 空态对称的「看测试中的模板」按钮，
   点击切到 <code>libraryStatus='testing'</code>（局部改动，与既有写法一致）。

另外可以给「测试中集合非空但当前档为空」补一条提示，让人知道还有别的东西可看。

**已修（2026-12-07）**：采用上面第 2 条修法 —— published 空态补一个「看测试中的模板」按钮
（与 testing 空态已有的「看已发布模板」对称），点击切到 <code>libraryStatus='testing'</code>。

- 改动：<code>studio/src/features/template-library/SpecLibrary.tsx</code>（空态分支的 action）
  + <code>SpecLibrary.test.tsx</code> 新增一条用例（空态有出口 → 切档 → 看到测试中的模板）
- 前端用例：<code>SpecLibrary.test.tsx</code> 55 passed；<code>tsc -b</code> 无错
- 浏览器复验（隔离环境，实测）：空态按钮为「去模板封装新建 / 看测试中的模板」；
  点「看测试中的模板」后列表出现那条测试中的模板，作者可继续填表

修法选择上没有采用「第 1 条把状态切换提到空态之外」：那要动 JSX 层级，而两条空态已经有
「看另一档」的按钮，补一个对称的按钮更小、也更贴现有的写法。

## 5. 与计划原文的差异 / 未实测项

| 项 | 说明 |
|---|---|
| 第 3 条「点击只弹提示」 | 计划原文这么写；**实测实现是按钮 disabled，点不动**，没有提示弹窗。这比计划描述更严格，行为上不算缺陷，但计划文档这句话与实现对不上 |
| 第 2 条「A 可正常填表、生成」 | 只验到**提交成功**（toast「已提交：填表模板 363966」）。隔离环境 worker 关闭、无供应商凭据 → 不会出片，属环境受限，不是产品行为 |
| 随机 / 均衡 / 自定义档 | 本轮模板没有可选槽位，三档均提示不可用（文案正确，但没验到这三档的正常路径） |
| 多模型模板 | 未验（本轮模板只绑一个模型） |

## 6. 怎么再跑一遍

1. 建隔离库：把 <code>DB_URL</code> / <code>STORAGE_*</code> / <code>ARCHIVE_*</code> / <code>TASK_RUNS_ROOT</code>
   全指向 <code>api/var/e2e-*</code>，并设 <code>WORKER_ENABLED=false</code>；再 <code>app init-db</code> + <code>app seed</code>；
2. 起后端 <code>app serve --port 8099</code>（先 source 隔离环境变量）、起前端
   <code>vite --port 5173</code> 并设 <code>VITE_API_PROXY_TARGET=http://127.0.0.1:8099</code>；
3. 数据准备：建 A/B 两个账号 → 上传原片与图片 → 给图片打素材库标签（槽位候选靠它）→
   建模板 → <code>publish-test</code>；
4. 浏览器里按第 3 节的六条逐条走。

> 槽位的 <code>tagIds</code> 是**素材库标签 id**，不是模板标签 id —— 用错的话发布能过（发布闸只查
> 「有没有给」），但填表时候选集为空、素材一张都选不出来。
