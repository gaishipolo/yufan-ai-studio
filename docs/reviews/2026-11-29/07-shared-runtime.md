# 共享运行时深审（shared/api + shared/access）

## 1. 范围与边界

- 审查单元：`studio/src/shared/api`（`http.ts` 178 行、`auth.ts` 97、`types.ts` 95、`retry.ts` 27、`rest.ts` 82、`query-client.ts` 49、`query-keys.ts` 17、`mock-adapter-loader.ts` 26、`permissions.ts` 217、`schema.ts` 生成物约 2.5k 行按需查阅）与 `studio/src/shared/access`（`session.ts` 408、`token-refresh.ts` 77、`end-session.ts` 54、`use-session-watch.ts` 111、`RequireAuth.tsx` 39、`RequirePermission.tsx` 20、`Can.tsx` 24、`evaluate.ts` 39、`use-access.ts` 19、`use-session.ts` 34、`SessionRecovery.tsx` 52、`AccessProvider/access-context/types`）。
- 对照件（只读、只作契约与时序参照，不评审其业务）：`studio/src/app/SessionBootstrap.tsx`、`app/providers.tsx`、`app/router.tsx`、`entities/session/api/session.queries.ts`、`modules/auth/mock.ts`、`api/src/modules/identity/{service,schema,errors}.py`、`api/src/core/{response,exceptions}.py`，以及 `@tanstack/query-core@5.106.0` 的 `mutationCache.js` / `queryClient.js` 实现。
- 测试阅读：`http.test.ts`、`token-refresh.test.ts`、`session.test.ts`、`use-session-watch.test.tsx`、`end-session.test.ts`、`evaluate.test.ts`、`RequireAuth.test.tsx`、`query-client.test.ts`、`mock-mode.test.ts`、`endpoints.test.ts`、`version-guard.test.ts`。用例只作覆盖度参照，不作正确性证明。
- 边界：不评审任何业务模块的页面逻辑；`permissions.ts` 只核对与后端目录/页面门控的一致性，不重评 RBAC 语义（已在 08-identity 覆盖）。只读源码与只读 git/`node_modules` 源码，未改代码、未跑构建。

## 2. 结论摘要

主干是成立的：会话三态、单一写入口、单飞续期、401「先换票再重放」、清场原子性（清 store + 清缓存）都按不变量落了地，注释还把每条设计取舍写在出事点上，是这套代码里少数「读注释就能复原故障史」的模块。401 重放的边界（`_retried`）、跨标签页「只认 refresh 被销毁」、`setSubject` 的「同一人才写」三处细节尤其可靠。

问题集中在**「换票失败」的语义被压扁成「会话结束」**。单飞解决的是同一标签页内的并发，但失败分支只做了一次「读 localStorage 看别人换没换」的快照判断，既没有区分错误性质（401 vs 网络/5xx），也没有给对方写入留时间窗；而失败之后的动作是把共享的 refresh 令牌从 localStorage 删掉。于是两种最普通的外部事件——后端滚动重启、两个标签页同时到点——都能把一个 7 天的会话连两端一起销毁，与被审查代码自己写下的目标（「用户不该因为开了两个标签页被迫重新登录」）正好相反。

本轮共 **2 High / 3 Medium / 6 Low**。三条建议先生效：H1（续期失败分类）、H2（跨标签页竞态不删共享 refresh）、M1（`SessionBootstrap` 的恢复页会让 anonymous 卡死、到不了登录页）。

## 3. 发现

### H1 续期失败不分「票废了」和「这次没换成」：一次 502 / 断网就把 7 天会话彻底删掉

- 证据：`studio/src/shared/api/http.ts:85-100`（`refreshAccessToken()` 的 `catch { token = null }` 注释即「续不上：下面的清场才是结论」，随后 `handleUnauthorized(config?.url)`），`http.ts:108-113`（`endSession('unauthorized')`）；`studio/src/shared/access/session.ts:93-106`（`persistToken(null)` 分支同时删 `sf_refresh_token` / `sf_refresh_expires_at` 与快照）；第二条同形路径 `studio/src/shared/access/use-session-watch.ts:53-56`（`.catch(() => endSession('expired'))`）。对照实现 `studio/src/app/SessionBootstrap.tsx:59-66` 已经把两者分开（`isUnauthorizedError` 才 `endSession`，其余进可重试的恢复页）——同一个判断在三处入口只做对了一处。`auth.ts:22-26` 的 `authHttp` 没有重试，所以 502 / 超时直接落到失败分支。
- 触发与后果：后端发布重启（`/identity/refresh` 回 502 或 20s 超时）、笔记本合盖后唤醒时 WiFi 仍在重连、代理抖动——任一发生在 access 到点或任意业务请求 401 之后。结论是 `endSession(..., 'unauthorized'|'expired')` → `signOut` → 本地 access / refresh / 快照三样全清；用户回到登录页，重新登录才能继续。7 天的滑动续期在最需要它的场景（长期挂着的工作台）失效，且日志里只留一条「已登出」，看不出是网络问题。其余标签页随后因为 refresh 键被删而 `endSession('external')`（见 H2 的链路），一次 502 变成全端下线。
- 最小修复属主：`shared/api/http.ts::finishUnauthorized` 与 `shared/access/use-session-watch.ts::schedule`。判据统一为 `errorHttpStatus(error.code) === 401`（`shared/api/types.ts:37-40` 已有）：非 401 时不清场，`http` 侧把 `ApiError` 原样抛给调用方（页面显示「稍后重试」），watch 侧退化为「延迟 30s 再续一次，连续 N 次失败才 `endSession`」。
- 验证：`http.test.ts` 增加「`requestRefresh` 抛 `ApiError(502)`」用例，断言 `status` 仍为 `authenticated`、`localStorage.sf_refresh_token` 仍在；`use-session-watch.test.tsx:111-126` 把 `mockRejectedValue(new Error(...))` 换成 `ApiError(40102)` 并新增 502 用例（现在那个用例恰好把 H1 的错行为固化成了期望）。
- **状态（2026-11-29）**：已修复。`http` 只对 401 清场，其他错误原样抛出；`useSessionExpiryWatch` 对非 401 保留会话并 30 秒后重试。

### H2 两个标签页同时续期时，先失败的一侧会删掉共享 refresh，把成功的一侧一起踢下线

- 证据：`studio/src/shared/access/token-refresh.ts:57-64`（失败后只调用一次 `adoptStoredTokens()`，立即决定是跟票还是抛错）；`session.ts:364-371`（`if (!token || token === current.token) return false`——存储里还没被对方改写就等于「没跟到」）；`shared/access/end-session.ts:44-48`（`signOut` 后 `queryClient.clear()`）；`session.ts:96-100`（`persistToken(null)` 删 `sf_refresh_token`）；`shared/access/use-session-watch.ts:98-101`（别的标签页删掉 refresh = 真退出 → `endSession('external')`）。后端语义也确认「后到的那张旧 jti 只拒绝、不吊销」（`api/src/modules/identity/service.py:642-656`），也就是**输的一侧本可以什么都不做**。
- 触发与后果：两个标签页`expiresAt` 相同（同一登录时刻），到点同时续期，或两边同时收到一批 401。服务端条件更新只有一个成功（`service.py:692-708`），失败侧回 401 时对方的 `persistRefreshToken` 往往还没写回 localStorage（两次往返并发，先后只差几毫秒）→ `adoptStoredTokens()` 读到的仍是自己那张 → 返回 false → 抛错 → 上层 `endSession` → 本地删除 `sf_refresh_token` → **成功续期的那一侧收到 storage 事件，把手里刚换来的有效会话也清掉**。结果是两个标签页都回登录页，且服务端那条会话虽然还活着（见 M3）却没人再用得了。
- 最小修复属主：`shared/access/token-refresh.ts::runRefresh` 的 `catch`，配合 `shared/access/end-session.ts`。两点：① 401 类失败先 `await` 一个短延迟（如 300ms）再读一次 `adoptStoredTokens()`，或把「读存储」改成「轮询到对方写入或超时」；② 失败收场时用「只清本页内存态」的通道（`signOut` 的 keep-refresh 变体）而不是 `persistToken(null)`，让共享 refresh 只由真正的退出/登出路径删除。
- 验证：`token-refresh.test.ts:87-100` 补一条「`requestRefresh` reject 之后、测试再写入对方的票」的用例（模拟对方迟到），断言 `refreshAccessToken()` resolve 且 `sf_refresh_token` 未被删除；再加一条「对方始终没写回」的用例，断言不删 `sf_refresh_token`、不触发 storage 侧 `external`。
- **状态（2026-11-29）**：已缓解竞态窗口。401 失败后轮询 `adoptStoredTokens` 最长 600ms，对方写回即跟票；对方始终不写回仍按真正的 401 清场（此时 refresh 多半已失效）。

### M1 `SessionBootstrap` 的恢复页会盖住登录页：另一端退出后状态已是 anonymous，界面仍停在「无法恢复登录状态」

- 证据：`studio/src/app/SessionBootstrap.tsx:49-51`（`needsRefresh` 与 `refreshError` / `refreshAttempt` 状态）、`53-71`（`setRefreshError(null)` 只在 `needsRefresh` 为真时执行，effect 依赖 `[needsRefresh, refreshAttempt]`）、`79-84`（`if (refreshError) return <SessionRecovery .../>` 在 `return <>{children}</>` 之前短路）。清场入口 `shared/access/use-session-watch.ts:93-106` 与 `http.ts:108-113` 都会把 `status` 置 `anonymous`，但都不会碰 `refreshError`。
- 触发与后果：冷启动只有刷新令牌 + 网络故障 → `refreshError` 被设上，用户看到恢复页；此时另一标签页退出（storage 事件）或一个迟到的 401 触发 `endSession` → `status` 变 `anonymous`、`refreshToken` 变 null → `needsRefresh` 变 false，effect 不再跑，`refreshError` 永远留着 → `children` 不被渲染，`<RequireAuth>` 根本没有机会执行重定向，登录页也不会出现。用户唯一的出路是点恢复页里的「重新登录」，后退/前进都不动（URL 还是原页面）。若恢复页还叠在 `/login` 之外的路由上，用户会以为整站挂了。
- 最小修复属主：`app/SessionBootstrap.tsx`——`refreshError` 与 `status` 绑定：`const stuck = refreshError && status !== 'anonymous'`，或在 `useSessionStore` 订阅里 `if (status === 'anonymous' && refreshError) setRefreshError(null)`（副作用放在 `useEffect([status])` 里）。
- 验证：`SessionBootstrap.test.tsx` 增加用例「网络失败 → 渲染恢复页 → 派发 storage 事件删掉 `sf_refresh_token` → 断言出现登录页 / `RequireAuth` 的 `Navigate`」，当前会停在恢复页。
- **状态（2026-11-29）**：已修复。`status === 'anonymous'` 时清掉 `refreshError`，恢复页不再挡住登录页。

### M2 续期拿回了新的 `user` 却丢掉：权限/角色变更在整条会话里都不生效，`<Can>` 与导航继续按旧快照渲染

- 证据：`studio/src/shared/access/session.ts:280-283`（注释断言「`/identity/refresh` 不返回用户信息」）；实际契约 `studio/src/shared/api/schema.ts:2043-2048`（`TokenOut.user: MeOut`，必填），后端 `api/src/modules/identity/service.py:597-616`（`_issue()` 每次都带 `user=self._to_me(identity)`），mock 同口径 `studio/src/modules/auth/mock.ts:262-270`；消费侧 `shared/api/auth.ts:73-81` 原样返回 `TokenOut`，`token-refresh.ts:47-52` 只取四个令牌字段。身份刷新只有一条链路：`entities/session/api/session.queries.ts:23-33`（`staleTime: 5 * 60_000`、`refetchOnWindowFocus: false`），且 `useMe` 只在 `SessionBootstrap` 里订阅一次（`app/SessionBootstrap.tsx:41`），`query-client.ts:42` 又全局关掉聚焦重取。
- 触发与后果：管理员调整了某人的角色/小组/个人权限，或把人移出小组。该用户只要不刷新页面，界面就永远停在旧快照：被收掉的入口仍然显示、点了才 403；新开的页面入口看不见。`/me` 只在**每次页面加载**时拉一次，`refetchOnWindowFocus: false` 让它连切回标签页都不重取，`/identity/refresh` 里现成的新 `MeOut` 又被丢掉。前端不做鉴权，所以这不是越权，而是「界面与后端持续不一致」，且不一致的时长等于会话存活时长（7 天）。
- 最小修复属主：`shared/access/session.ts::applyRefreshedTokens` + `shared/access/token-refresh.ts`。`RefreshedTokensPayload` 增加可选 `subject?: Subject`，`runRefresh` 在 `tokens.user` 存在时 `toSubject(tokens.user)` 一并写入（`setSubject` 的「同一人才写」守卫已能兜住换号竞态）；同时把 `session.ts:280-283` 的注释改成事实。
- 验证：`token-refresh.test.ts` 增加「`requestRefresh` 返回带 `user` 的 `TokenOut`，断言 `subject.permissions` 被替换」；补一条「`user.id` 与当前 subject 不同时不写」的负例。
- **状态（2026-11-29）**：已修复。`subjectFromMe` 下沉到 shared/access；续期响应带 `user` 时同步更新 subject，换号时不覆盖。

### M3 只有手动退出才吊销服务端会话：非手动路径（尤其 H1 的误清场）留下一条最长 7 天的「幽灵在线」

- 证据：`studio/src/shared/access/end-session.ts:28-36`（只有 `manual` 需要通知服务端的论证）与 `end-session.ts:50-53`（`if (reason === 'manual' && token)`）。`expired` / `unauthorized` 拿不到服务端吊销，但这两条路径在 H1 场景下**手上是有 access 令牌的**（`http.ts:88` 刚刚换票失败、`token` 仍在 store 里）。会话寿命由 refresh 决定：`session.ts:112-122` 的 7 天滑动窗口，会话行只在 `revoke_all` / 手动登出 / 管理端踢人时被标记（`service.py:712-733`）。08-identity 已从后端侧记了同族问题（令牌过期时登出返回 200 但不吊销），本条是前端侧的补集。
- 触发与后果：一次 502 误清场（H1）后，本地什么凭证都不剩，但服务端那条 `user_sessions` 行仍然 `revoked_at IS NULL`、`expires_at` 还有 7 天：`/identity/me/sessions` 里这台机器继续显示「本机在线」，管理员/本人无法从前端撤掉它；若浏览器配置被整盘还原（或令牌曾落进可恢复的备份），那条 refresh 仍然换得出新票。共用电脑上「我被踢了但设备列表还显示在线」是最难解释给用户的一类状态。
- 最小修复属主：`shared/access/end-session.ts`——把条件从 `reason === 'manual'` 改成 `token && reason !== 'external'`（`external` 的前提是别的标签页已经调过）；`requestLogout` 本身幂等（`api/src/modules/identity/service.py:712-725`，解析失败即返回、吊销成功才 commit），失败已被 `.catch` 吞掉，不会出现「退不出去」。修完 H1 后这条路径的触发率自然下降，但语义仍应补齐。
- 验证：`end-session.test.ts:72-78` 的「过期 / 401 / 他页退出不再调后端」需要按新语义改写：`expired`/`unauthorized` 且带 token 时断言 `requestLogout` 被调用一次，`external` 仍不调用。
- **状态（2026-11-29）**：已修复。`token && reason !== 'external'` 时都调 `requestLogout`；`external` 仍由另一标签页负责。

### L1 `endsWith` 让「精确比对」名不副实：`/x/identity/login` 的 401 会被静默当成密码错误

- 证据：`studio/src/shared/api/http.ts:48-59`（注释写「**精确比对路径**，不用 `includes`」，判定却是 `path === entry || path.endsWith(entry)`）；已有用例只覆盖 `/identity/login-audit` 与查询串（`http.test.ts:119-136`）。
- 触发与后果：未来出现 `/admin/identity/login`、`/proxy/identity/login` 这类后缀相同的路径时，它返回的 401 既不续期也不清场，直接按「密码错」抛给调用方——症状是「这个接口永远 401，但会话看起来正常」。
- 最小修复属主：`http.ts::isAuthEntryRequest`：`path === entry` 即可（URL 已是相对 baseURL 的路径）。验证：加一条 `/x/identity/login` 应走续期的用例。
- **状态（2026-11-29）**：已修复。改为 `AUTH_ENTRY_PATHS.includes(path)`；回归覆盖 `/x/identity/login` 走续期。

### L2 认证旁路把「已经是 ApiError」的错误二次归一成「无法连接后端服务」，并把 401 之外的失败伪装成网络故障

- 证据：`studio/src/shared/api/auth.ts:61-65`（`unwrap` 对 2xx + 非 0 业务码抛 `new ApiError(body.message, body.code)`）→ `auth.ts:79-81` / `95-96`（`catch (error) { throw toApiError(error) }`）→ `auth.ts:42-58`（`toApiError` 只认 `AxiosError` 形状，`axiosError.response` 为 undefined → `status = -1` → 「无法连接后端服务」）。
- 触发与后果：任何「HTTP 200 + 业务码非 0」的续期响应（网关改写、代理注入错误页、将来后端改成软 401）都会得到 `ApiError(code=-1)`：`SessionBootstrap` 的 `isUnauthorizedError` 判 false → 走「可重试」恢复页而不是回登录页，用户点重试永远失败。
- 最小修复属主：`auth.ts::toApiError` 首行 `if (error instanceof ApiError) return error;`。验证：给 `requestRefresh` 造一个 `{code: 40102}` 的 200 响应，断言抛出的 `code` 是 40102。
- **状态（2026-11-29）**：已修复。`toApiError` 透传已有 `ApiError`；新增单测断言 code 不被改写成 -1。

### L3 mock 适配器加载失败会被永久缓存成 rejected promise，之后每个请求都报「无法连接后端服务」

- 证据：`studio/src/shared/api/mock-adapter-loader.ts:20-25`（`adapterPromise ??= import(...)`，失败也留在模块级变量里）。错误随后被 `http.ts:36` 的 `await` 抛出，进 `toApiError` 的 `status < 0` 分支（`http.ts:127`）。
- 触发与后果：mock chunk 首次拉取失败（离线 dev、dev server 重启瞬间），当前标签页的后**所有**请求都失败且提示是「请确认服务已启动」——真实原因是动态 import 失败，排查方向被引到后端。
- 最小修复属主：`mock-adapter-loader.ts`：`.catch(err => { adapterPromise = null; throw err })`。验证：单测里 mock 一次 reject，断言第二次调用会重新 import。
- **状态（2026-11-29）**：已修复。失败时清空缓存并重新抛出；回归覆盖「首次失败、第二次成功」。

### L4 `adoptStoredTokens` 不校验刷新令牌的到期时刻，可能采纳一张已经过期的票

- 证据：`studio/src/shared/access/session.ts:373-377`（只校验 access 的 `TOKEN_EXPIRES_STORAGE_KEY`，`refreshExpiresAt` 原样带过，不做 `Date.now()` 比较）；`token-refresh.ts:32-34` 会在下次续期时用本地时间判死并抛 401。
- 触发与后果：另一个标签页刚冷启动（只清了 access、留着 refresh），本页跟票后拿到一个 refresh 已过期的组合 → 下一次到点续期不发请求直接失败 → `endSession('expired')`。用户看到的是「刚续上又被踢」。
- 最小修复属主：`session.ts::adoptStoredTokens` 增加 `if (refreshExpiresAt && Date.now() >= refreshExpiresAt) return false`。
- **状态（2026-11-29）**：已修复。refresh 已过期时拒绝采纳；回归覆盖过期 refresh 不跟票。

### L5 `ApiResponse.data` 在前端是必填，在后端是 `T | None`

- 证据：`studio/src/shared/api/types.ts:2-6`（`data: T`）vs `api/src/core/response.py:23-28`（`data: T | None = None`）。`http.ts:145` 无条件 `response.data = body.data`，`api.get<T>` 直接把结果断言成 `T`（`http.ts:165-166`）。
- 触发与后果：后端某接口返回 `data: null`（`ApiResponse.ok()` 的默认值）而前端把返回类型写成对象时，调用方在 `res.items` / `res.deleted` 上崩在渲染期而不是错误态。当前调用点大多显式写 `<null>`，属契约级的窄口。
- 最小修复属主：`shared/api/types.ts`：`data: T` 改为 `data: T`（保持）但 `api.*` 增加 `data: T | null` 的重载，或让生成物如实导成 `| null`，由调用方决定非空断言位置。
- **状态（2026-11-29）**：部分修复。生成器把 `ApiResponse.data` 如实导成 `T | null`；`shared/api/types.ts` 的手写封套与 `api.*` 解包仍按 `T`，运行时判空未加（调用方按接口语义自行处理）。

### L6 全局 mutation `onError` 用的是 `defaultOptions`，任何 hook 级 `onError` 都会静默顶掉它

- 证据：`studio/src/shared/api/query-client.ts:44-47`（`mutations: { retry: 0, onError: handleStateChanged }`）；`@tanstack/query-core@5.106.0` 的 `queryClient.js:703-711`（`defaultMutationOptions` 把 `...options` 放最后，per-hook `onError` 直接覆盖默认值），而 `mutation.js:205` 才是有「缓存级、永远执行」语义的那一层。当前仓库 55 处 `onError` 全是 `mutate(vars, {onError})` 的 per-call 形式（如 `features/library/LibraryDetail.tsx:200`、`LibraryWorkspace.tsx:261`），不会触发；但 `query-client.test.ts:24-31` 只测了「无自定义 onError」的 mutation。
- 触发与后果：下一个写 `useMutation({ mutationFn, onError: toast })` 的人会让 409 `state_changed` 的「全量失效 + 明确提示」静默失效，回到「提示刷新、数据仍是旧的」那个已被修过的坑。
- 最小修复属主：`query-client.ts` 改用 `new QueryClient({ mutationCache: new MutationCache({ onError: handleStateChanged }), ... })`。验证：补一条「hook 级 onError 存在时全局仍然执行」的用例。
- **状态（2026-11-29）**：已修复。全局处置移到 `mutationCache.onError`；新增 vitest：hook 自带 onError 时两者都执行，缓存仍失效。

## 4. 健壮性检查表

| 检查项 | 位置 | 结论 | 备注 |
|---|---|---|---|
| 会话状态单一真相 | `access/session.ts:298-408` | 通过 | store 是唯一写入口，`index.ts` 不导出 `signOut` |
| 令牌刷新单飞 | `token-refresh.ts:24,72-77` | 通过（同标签页） | 跨标签页是 H2 |
| 续期失败分类 | `http.ts:85-100`、`use-session-watch.ts:54-56` | **不通过** | H1 |
| 401 重放只一次 | `http.ts:62,85-96` | 通过 | `_retried` + 嵌套拦截器归一，`http.test.ts:87-96` 覆盖 |
| 认证入口排除 | `http.ts:46-59` | 部分 | L1（`endsWith`） |
| 重放不动路由 | `http.ts:103-113` | 通过 | 清场后由 `RequireAuth` 跳转 |
| 清场原子性 | `end-session.ts:44-54` | 通过 | store + `queryClient.clear()` 一处 |
| 清场后迟到写回 | `session.ts:347-362`（`setSubject` 有令牌守卫） | 部分 | `queryClient.setQueryData` 无守卫；`mutationCache.clear()` 不中断在飞 `execute`（`query-core/mutationCache.js:126-138`），当前唯一写点是 `session.queries.ts:76`，会被下次登录覆盖，故列为隐患 |
| 轮换/落盘顺序 | `session.ts:322-345` | 通过 | 先 access 后 refresh，缺字段时保留旧值 |
| 跨标签页同步 | `use-session-watch.ts:91-111` | 部分 | 只认 refresh 被删是对的；失败侧的删除会连坐（H2） |
| 守卫与重定向 | `RequireAuth.tsx:26-38`、`router.tsx:24-56` | 通过 | `from !== LOGIN_PATH` 已挡自环；无页面权限者落 `/tasks` 得 403，不成环 |
| 错误分支 `code // 100` | `types.ts:37-40`、`retry.ts:20-27` | 通过 | mock 的裸 HTTP 码也兼容（`code < 1000` 原样返回） |
| 重试语义 | `retry.ts:18-27`、`query-client.ts:40-47` | 通过 | 4xx 不重试、mutation 不重试 |
| 权限判定 | `evaluate.ts:19-30` | 通过 | 通配/精确/前缀三分支，`task:read` 不命中 `task:read:all`（`evaluate.test.ts:39-41`） |
| 契约一致性 | `schema.ts:2035-2049` vs `service.py:605-615` | **漂移** | M2（`TokenOut.user` 被丢弃）、L5（`data` 可空） |
| 未捕获 rejection | `use-session-watch.ts:54`、`end-session.ts:52`、`SessionRecovery.tsx:45` | 通过 | 全部 `.catch` / `void`；`me.refetch()` 内部自带 `noop` |
| 计时器边界 | `use-session-watch.ts:19-20,44-60` | 通过 | 2^31 分段、休眠唤醒后 `left<=0` 立即处理 |
| mock/真后端同口径 | `mock-adapter-loader.ts:18`、`auth.ts:36-39`、`http.test.ts` | 通过 | 两个 axios 实例都挂适配器，`mock-mode.test.ts` 端到端守住 |

## 5. 测试缺口

- **续期失败的分类完全没有用例**：`use-session-watch.test.tsx:111-126` 用 `new Error` 断言「登出」，把 H1 的错行为写成了期望；`http.test.ts:78-85` 同样只用「refresh 被吊销」一种失败。缺少 502 / 超时 / 离线三种输入。
- **跨标签页只有「理想时序」**：`token-refresh.test.ts:87-100` 先把对方的票写好再触发失败；没有「对方尚未写回」的用例（H2 的实际形状），也没有「对方始终不写回」时是否允许删除共享 refresh 的断言。
- `SessionBootstrap.test.tsx` 无「恢复页已渲染 + 另一端 `endSession`」的组合（M1），也无「冷启动换票成功但 `/me` 慢」的时序。
- 无「`requestRefresh` 返回 200 + 非 0 业务码」的用例（L2）。
- `query-client.test.ts` 只测默认 `onError`；没有 hook 级 `onError` 的覆盖语义用例（L6），也没有「清场时存在在飞 mutation」的用例。
- `token-refresh.test.ts` 无 `TokenOut.user` 相关断言（M2），`session.test.ts:256-279` 只断言 token 与 subject 不变。
- `end-session.test.ts` 未覆盖 `expired`/`unauthorized` 带 token 时是否应吊销（M3），也未覆盖重复 `endSession` 期间 `requestLogout` 只发一次。
- `evaluate.test.ts` 缺 `page:*` 与 `*` 的组合、缺「空 permissions 快照」在 UI 层的行为断言（session 层已有 `parseSubject` 负例）。
- `http.test.ts` 缺 `_retried` 与「重放时 store 已被清空」的组合（重放会把 config 里残留的旧 Authorization 发出去，`http.ts:39-41` 只在 token 非空时覆盖），风险低但缺证据。
- `endpoints.test.ts:14-16` 已自述边界：`createRestResource` 拼出的 detail 路径与运行时替换的 URL 不在守卫内。

## 6. 与架构报告的对应

- `docs/ARCHITECTURE.md:689`（「任意 401 → 先换票再重放 → 换不到 → `endSession('unauthorized')`」）把「换不到」定义得过宽：它同时覆盖了「票废了」与「这次没换成」，H1 正是这条流程图的边界缺失。
- `ARCHITECTURE.md:786`（「并发续期不单飞 → 5 个续期失败 → 用户莫名掉线」）只解决了同标签页并发；跨标签页的同形问题（H2）仍然存在，且症状相同，容易被误判为「单飞没生效」。建议在该行补一句「失败侧不得删除共享 refresh」。
- `ARCHITECTURE.md:553`（「单飞 + 跟票 + 不改身份」）与 M2 相关：「不改身份」曾是刻意的取舍，但契约里 `TokenOut.user` 一直存在（`schema.ts:2043-2048`、`service.py:615`），取舍的前提已经不成立。
- `ARCHITECTURE.md:361`（「`SessionBootstrap` 失败分三种结局」）在三种结局之间漏了「结局之后状态又变了」的第四次跃迁（M1）。
- 与 `08-identity.md` 的分工：后端侧已记「access 过期时登出不吊销会话」；本条 M3 是前端侧「非手动路径从不尝试吊销」，两者修完才闭环。
- 与 `REVIEW_CHECKLIST` / 架构「别踩的坑」表一致的部分（拦截器不跳转、清缓存只走 `endSession`、`localStorage` 只由 store 写）本轮均复核通过，不再重复。

## 7. 未验证与开放问题

- **未运行任何测试或构建**（read-only 约束）。H1/H2 的失败路径由源码阅读 + `query-core` 源码确认，具体概率（如「失败侧读存储早于对方写回」的窗口有多大）未实测；建议用两条假计时器用例量化。
- 多标签页时序在本机未实测（jsdom 的 `StorageEvent` 是手工派发的，`use-session-watch.test.tsx:139`）。真实浏览器里 `storage` 事件的投递顺序、以及「A 删键 / B 写键」交错的顺序，需要在 Chrome 里用两个标签页复现一次 H2。
- `bfcache` / 页面从后退缓存恢复时 `expiresAt` 计时器与 `storage` 事件是否都还在，未验证；`useSessionExpiryWatch` 只依赖 `setTimeout`，磁盘休眠后的补跑依赖浏览器实现。
- mock kernel 的 401 封套形状（`code` 用 HTTP 码还是 5 位业务码）只核到 `modules/auth/mock.ts` 的 `HttpError`，未逐条读 `mocks/kernel`；`errorHttpStatus` 的兼容分支目前只有 mock 模式在用。
- `refreshAccessToken` 单飞在「失败 → 立即重试」时的放大倍数（每个 401 请求各触发一次新续期）未量化；理论上界等于并发请求数，是否需要「失败后冷却」取决于 H1 的修法。
- `session.ts` 的模块顶层 `resolveInitialSession()` 在 import 时就删除 `sf_subject` / `sf_token`（`session.ts:296`）。多个标签页同时冷启动时，谁先加载谁先删，是否会短暂影响另一个标签页的快照读取（它有可能读到「有 token 无 subject」→ 多一次 `/me`）未实测，暂按「可接受的额外请求」处理。