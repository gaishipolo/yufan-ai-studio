# 素材库深审（api/src/modules/library）

## 1. 范围与边界

- 审查单元：`api/src/modules/library` 全部 20 个 py 文件（10202 行）：`service.py`(1564)、`router.py`(953)、`tags.py`(813)、`downloads.py`(779)、`schema.py`(769)、`sharing.py`(698)、`ingest.py`(688)、`lifecycle.py`(598)、`access.py`(532)、`maintenance.py`(489)、`models.py`(446)、`text_assets.py`(400)、`errors.py`(283)、`bulk.py`(238)、`cli.py`(193)、`lookup.py`(191)、`__init__.py`(176)、`health.py`(162)、`dependencies.py`(133)、`references.py`(97)。
- 只读核对的被消费方：`core/library_refs.py`、`core/library_text.py`、`core/library_assets.py`、`core/ports/library_lookup.py`、`core/ports/library_references.py`、`infra/storage/{base,local,s3}.py`、`db/session.py`、`app.py` 的静态挂载。
- 测试只作覆盖度参照：`test_library*`（28 个文件）、`library_support.py`；不当正确性证明。
- 未覆盖：PG 上的真实行锁/部分索引行为（本地只跑 SQLite）、对象桶的公开策略、前端如何使用 `coverUrl` / `/packs/{id}`、`modules/image`、`modules/task` 消费 `LibraryLookup` 的调用点内部（按 `09-task.md` 结论接受）。

## 2. 结论摘要

- 主干是对的：一次 service 方法 = 一次提交；可见性只有 `access.py` 一份（SQL 分支与 Python 分支同源）；`purge` 用 `DELETE ... WHERE state='trash'` + rowcount 做闸门，引用检查 fail-closed；下载任务用条件更新抢 `queued→running`，失败/终态都只覆盖自己那一次运行。
- 三处**授权/可见性**缺口是真的：`GET /library/packs/{id}` 完全不判可见性（H1）；封装继承的读权限不看成员状态，草稿可经共享封装被下载（H2）；封装成员不校验归属，可把别人的组共享素材装进自己的包再共享，等于替原作者扩大范围，同时让原主人的素材从自己的库里消失（H3）。
- 第二梯队集中在「状态机的并发与派生值」：`restore` 会撞部分唯一索引永久卡死（M1）；秒传路径吞掉 `purpose` / `origin`（M2）；草稿审批无并发闸（M3）；「一图一包」只有 check-then-insert（M4）；`purge` 的并发放弃返回 200（M5）；回收站 GC 一条异常停摆整轮（M6）；包的封面/标签在成员变动后不重算（M7）。
- 计数：**3 High / 9 Medium / 10 Low**（共 22 条）。

## 3. 发现

### H1 `GET /library/packs/{id}` 不判可见性：任意登录用户拿到 id 就能读别人私有封装的成员与封面

- 证据：`api/src/modules/library/service.py:1014-1024`（`get_pack(actor, pack_id)` 里 `select(LibraryAsset).where(id==pack_id, kind=="pack")`，`actor` 全程未使用，只判 `deleted_at` 与 `state=="active"`）；路由只卡 `library:read`（`router.py:388-392`）。对比同文件 `list_packs` 用了 `access.tab_clause`（`service.py:1046-1052`）。
- 触发与后果：任何持 `library:read` 的账号对任意活跃 pack id 发 `GET /library/packs/{id}`，得到 `name`、`cover_url`（未签名的对象地址）、全部成员 id/名字/标签/封面，即使这个包是别人的 `personal` 包。返回体里 `members[].id` 又是 `/library/assets/{id}/file` 的入口（后者会被 `load_readable` 拦，但 id 本身已泄漏）。这直接违反「权限/归属在每个读路径上」的不变式。
- 最小修复属主：`modules/library/service.py::get_pack`——改用 `access.load_readable`（或 `load_visible` + `kind=="pack"` 校验），与 `detail()` 同口径；`create_pack`/`update_pack` 的返回改为不需要可见性判定的内部构造。
- 验证：用户 A 建私有包，用户 B 用该 id 请求 `GET /library/packs/{id}`，断言 404；A 共享给 B 所在小组后断言 200。
- **状态（2026-11-29）**：已修复。`get_pack` 改用 `access.load_visible`，私有包对非所有者 404；回归用例已补。

### H2 封装继承读权限不看成员 `state`：草稿可经共享封装被下载，审核闸门被绕过

- 证据：`access.py:528-531`（`load_readable` 在 `can_read` 失败后只要「某个活跃封装可读」就放行，**不看成员状态**）；`pack_member_ids` 只过滤包的状态（`access.py:289-298`），而同一文件的列表口径 `pack_inherited_member_ids` 明确过滤 `LibraryAsset.state == "active"`（`access.py:337-343`）——两条路径对「成员是否在库」口径不一致；建包只校验可读、不校验状态（`service.py:951-956`），`readable_rows` 对 `draft` 放行 owner（`access.py:261-262`）。
- 触发与后果：作者把自己的生成草稿（`state=draft`）打进封装并共享到团队/小组。团队成员的 `GET /library/assets/{draftId}` 走 `load_readable` → 包可见 → 放行；`file()` 只拒绝 `trash`（`service.py:518-522`），于是 `GET /library/assets/{id}/file` 直接下载**未采纳的草稿**，`thumbnail`/`large`/`stream` 同理。审核（`library:draft:review`）只对列表与动作生效，唯独取件路径漏了。
- 最小修复属主：`modules/library/access.py`——`pack_member_ids` 增加 `成员 state == 'active'` 条件（与 `pack_inherited_member_ids` 同口径），或 `load_readable` 的封装分支拒绝 `draft/trash`；`_validate_pack_members` 同时只收 `state=active` 的素材。
- 验证：作者建含草稿的包并共享团队，成员请求草稿的 `/file`、`/thumbnail`、详情，断言 404；作者采纳草稿后再请求断言 200。
- **状态（2026-11-29）**：已修复。`readable_rows(via_pack)` 与 `load_readable` 的包分支都要求成员 `state=active` 且未删；草稿不再借包被下载。

### H3 封装成员不校验归属：可把别人的组共享素材「洗」给更广范围，并让它在原主人库里消失

- 证据：`service.py:951-956`（成员只要求 `access.readable_rows`，别人的 `group` 共享素材对我可读即通过，未要求 `owner_id == actor.id`）；包以 `actor.id` 为 owner 且默认 `personal`（`service.py:851-865`）；包可被共享到任意目标（`sharing.py:110`、`:153`、`:480-498` 对 pack 无任何限制）；读侧「包可见 ⇒ 成员可读」（`access.py:387-401`、`:530`）。同时 `packed_member_clause` 判定「是否被活跃封装收录」时**不看包的可见性**（`access.py:45-73`），并被列表与角标使用（`service.py:317-319`、`:1423`）。
- 触发与后果：(a) B 把素材共享给小组 G；A（G 成员）把它与自己的图打成包，`library:share:direct` 直达团队 → 团队所有人（含不在 G 的）都能读/下载 B 的素材，原作者从未同意；(b) 同一张图因为进了 A 的私有包，在**B 自己的**「个人」列表与侧栏角标里被排除（`~packed_member_clause()`），B 只能在按 id 打开时看到它，而 B 又看不到那个包（`list_packs` 走可见性）。表现为「我的素材凭空消失」。
- 最小修复属主：`modules/library/service.py::_validate_pack_members`——成员必须是本人素材（或要求 `purpose=case`/`team` 这类「本就全员可读」的素材）；`access.py::packed_member_clause` 若要支持他人成员，至少要限定「包对当前 actor 可见」才隐藏，否则「隐藏规则」与「可见规则」不同源。
- 验证：两用户 + 小组；B 上传并共享给小组，A 用该 id 建包，断言 400（或建包成功但 B 的列表/角标仍含该素材）；再以 A 的包共享团队，断言 B 之外的用户读不到该素材。
- **状态（2026-11-29）**：已修复。建包/改成员要求 `owner_id == actor.id`；`packed_member_clause` 只隐藏「同所有者自己的包」里的成员，跨所有者包不再让原主人素材消失。
- **补充（2026-11-30）**：新增独立协作权限 `library:pack:update:any`。非 owner 持此权限且包对本人可见时可改名字/成员；**新加成员仍必须是本人素材**，包里原有的他人成员可原样保留（协作者提交完整成员列表不会因归属被误拦），但**不能移出他人原有成员**；保存带 `expectedVersion`，并发编辑只有一方成功。
- **补充（2026-12-04，加）**：新增独立权限 `library:pack:member:any`（往可见封装加入任意可读素材）。建包与改成员都生效：持有者可以装入「自己可读但不归自己」的素材；包可见、素材可读、一张素材一个包、至少一个共同标签、不可嵌套这几道闸不变。
- **补充（2026-12-04，减）**：新增独立权限 `library:pack:member:remove:any`（从可见封装移出他人素材）。`update_pack` 的移出闸门从「owner 或 `library:delete:any`」放宽为「owner、`delete:any` 或本权限」；包可见性仍然照判，看不见的私有包仍 404。移出只是解绑，素材仍留在原主人库里——本权限不带来任何跨人删除能力。
  - 没有用 `library:delete:any` 顶替：那个码是资产库管理员开关（回收 / 恢复 / 彻底删除他人素材、改他人素材、批量打他人标签、看全库回收站、编辑看不见的私有包），远超「把素材从包里解绑」。
  - 加与减是两个独立授权，互不蕴含，也不蕴含 `delete:any`；两者都不授予任何内置角色，超管经 `*` 拥有。纯代码改动、无迁移，生产部署后需手动授予。

### M1 回收站恢复会撞部分唯一索引：先删后重传同一份文件，该素材就永久卡在回收站

- 证据：`models.py:121-129`（`uq_library_assets_owner_sha_kind` 只在 `deleted_at IS NULL` 上唯一）；`service.py:1375-1383`（秒传口径 `deleted_at IS NULL`，回收站行不参与去重）；`lifecycle.py:261-274`（`restore` 直接 `row.deleted_at = None` 后 commit，无冲突处理）。
- 触发与后果：上传 X → 移入回收站 → 再上传同一份字节（去重查不到，新建一条 active 行）→ 恢复旧条目时部分唯一索引被两条 active 行撞上，commit 抛 `IntegrityError`，`restore` 返回通用 500/409；同一素材从此**每次恢复都失败**，只能彻底删除。用户视角是「回收站里的东西恢复不了」，且错误信息与恢复无关。
- 最小修复属主：`modules/library/lifecycle.py::restore`——写回前先按 `(owner, sha256, kind)` 查活跃行：命中就拒绝并提示「库里已有内容相同的素材（id）」；或把唯一索引改成含 `state` 的表达式并接受重复。
- 验证：按上述顺序操作后调用 `POST /library/trash/{id}/restore`，断言返回可读的 409 且行仍在回收站，不出现 500；再断言不重复上传时恢复仍 200。
- **状态（2026-11-29）**：已修复。恢复前按 `owner+sha256+kind` 查活跃重复行，命中返回 409 并点名；回归用例已补。

### M2 秒传/幂等命中直接返回旧行：`purpose=case`、`origin=template_source` 与标签被静默吞掉

- 证据：`service.py:787-800`（`upload` 收 `purpose` / `origin`）→ `service.py:1259-1265`（`source_key` 与 `_find_duplicate` 命中即 `return self._to_out(existing/duplicate)`，未写 `purpose`/`origin`/`name`）；`text_assets.py:152-158`（文本秒传返回旧行，`payload.tag_ids` 未应用）。
- 触发与后果：已有一份 `origin=upload` 的普通视频，再以 `/library/source-videos` 上传同一份字节 → 201 返回的是旧行，`origin` 仍是 `upload`，模板库按 `origins=["template_source"]` 挑「原片」永远挑不到，用户以为模板库坏了。同理 `upload?purpose=case` 对已存在素材返回 `purpose=""`：接口 201、素材不在案例池，模板卡片看不到；文本「新建 + 打标签」命中秒传时标签被丢。
- 最小修复属主：`modules/library/service.py::_ingest` 与 `text_assets.py::create`——命中时按本次入参做**最小补丁**（仅当旧值更弱时提升：`origin` 保持首次来源、`purpose` 允许从空升到 `case`、标签做并集），或明确返回 `created=false` 让调用方知道没有生效。
- 验证：先普通上传，再以 `source-videos`/`purpose=case` 上传同字节，断言响应 `origin`/`purpose` 与入口一致（或返回 `created=false`）；文本：同名内容二次提交带 `tagIds`，断言标签已写入。
- **状态（2026-11-30）**：已修复。秒传命中时 `purpose`/`origin` 按来源升级，文本秒传标签并集写回；`name` 保留旧行是有意行为（秒传不能静默改名）。

### M3 草稿采纳/驳回没有并发闸：两人同时审批会写两条轨迹、版本只 +1，采纳与驳回还能互相覆盖

- 证据：`lifecycle.py:522-536`（`_draft_for_review` 只在 Python 里比 `state_version`，无锁）；`lifecycle.py:457-475`（`approve_draft` 读行 → 改字段 → `session.add(LibraryDraftReview)` → commit）；`lifecycle.py:492-508`（`reject_draft` 同样）。对比同模块已用「条件 UPDATE + rowcount」的地方（`sharing.py:306-324`、`lifecycle.py:381-394`）。
- 触发与后果：两个审批人（或有 `draft:review` 的同事）几乎同时点「采纳」：两边都读到 `draft` 与同一 `state_version`，都通过校验，各写一条 `approved` 轨迹、各把 `state_version` 设为 `v+1`（丢失一次自增）。更糟的是「采纳」与「驳回」并发：最终状态由最后提交者决定，可能出现「驳回进了回收站、轨迹里却有一条 approved」或反之，运营对账时无法判断谁生效。
- 最小修复属主：`modules/library/lifecycle.py::approve_draft/reject_draft`——用 `UPDATE ... WHERE id=? AND state='draft' AND state_version=?` 抢占，rowcount≠1 抛 `DraftNotReviewable`/`StateChanged`，再插入轨迹行。
- 验证：两个 session 各拿同一快照，先后执行 approve，断言第二次得 409、`LibraryDraftReview` 只有一行、`state_version` 只前进一次；approve 与 reject 各一次时断言只有一方成功。
- **状态（2026-11-29）**：已修复。采纳/驳回都改为 `UPDATE … WHERE state='draft' AND state_version=?` 抢占后写轨迹；后到者 409，不会写出第二条轨迹或互相覆盖。回归用「持有 draft 快照、库里已被采纳」复现并发窗口。

### M4 「一张素材只进一个封装」只有应用层 check-then-insert：并发建包可让同一素材进两个包

- 证据：`service.py:963-973`（`_pack_of(include_trashed=True)` 查询后判冲突，再插入）；`models.py:223-229`（`uq_library_pack_items` 是 `(pack_id, asset_id)`，`ix_library_pack_items_asset` 非唯一）。
- 触发与后果：两个请求同时用同一素材建包（或一个建包、一个改成员），两边都查不到「已被收录」，各自插入成功。之后 `_pack_of` 用 1:1 字典（`service.py:1136-1139`）任取一个包返回，`packed_member_clause` 仍隐藏成员，模板库按两个包各分发一次同一张图；删除其中一个包后另一个才「显现」，行为不可预测。
- 最小修复属主：`modules/library/models.py`——给 `LibraryPackItem.asset_id` 加唯一索引（部分索引排除已删包不必要，包删即删行）；或对成员行 `SELECT ... FOR UPDATE` 串行化。
- 验证：两个并发 `POST /library/packs`（同一 assetId、不同包名）断言只成功一个，另一个 409；或单测直接并发 `create_pack` 后断言该 asset 只有一行 `LibraryPackItem`。
- **状态（2026-11-29）**：已修复。`library_pack_items.asset_id` 加唯一索引（迁移先清理历史重复行），建包/改包捕获 `IntegrityError` 返回 409。

### M5 彻底删除遇到并发恢复时静默返回成功：接口 200、无审计、用户以为已删

- 证据：`lifecycle.py:381-394`（`DELETE ... WHERE state='trash'` 的 `rowcount != 1` → `rollback()` 后 `return`）；`lifecycle.py:288-303`（`purge` 不接收任何「跳过」信号）；对比 `purge_expired` 至少返回 `bool` 让 GC 记账（`lifecycle.py:328-337`）。
- 触发与后果：用户点「彻底删除」的同时另一处恢复成功 → 主行删 0 行，服务层静默放弃，路由仍 `ApiResponse.ok(None)`（`router.py:704-712`）。用户以为不可逆动作已完成，实际素材还在库里；审计里也没有 `library.asset.purge` 行，事后无法解释。
- 最小修复属主：`modules/library/lifecycle.py::_purge_row`——把「跳过」变成可观测结果（返回 bool）并由 `purge` 抛 `StateChanged`/409，或至少落一条审计说明跳过原因。
- 验证：复用 `test_library_lifecycle.py:330` 的「快照已过期」构造，但走 API：断言 `DELETE /library/trash/{id}` 返回 409/404 而不是 200，且无 purge 审计。
- **状态（2026-11-29）**：已修复。`_purge_row` 返回是否真的删到；`purge` 在并发恢复导致 rowcount=0 时抛 `StateChanged`（409），不再静默 200。`purge_expired` 直接透传该布尔值。回归用「引用检查期间被恢复」构造窗口。

### M6 回收站 GC 一条异常停摆整轮：引用注入口未接上时每轮都在第一条过期项上 503

- 证据：`maintenance.py:139-146`（`for asset_id in asset_ids: await service.purge_expired(...)`，循环内无 try）；`lifecycle.py:328-337`（`purge_expired` 直接 `ask_library_references`，来源不齐时按设计抛 `Unavailable`）；`maintenance.py:147-156`（审计只在循环正常结束后写）。
- 触发与后果：`library-references` 某个来源未装配（doctor 会报 FAIL，但服务仍在线），或某一条的 DB/存储异常 → 第一条过期项就抛 503，`run_trash_gc` 整体失败，本轮 **0 条清理、0 条审计**，下一次同样位置再炸。过期条目无限堆积且没有报告，正是该模块注释里要防的「不报错但会慢慢坏」。
- 最小修复属主：`modules/library/maintenance.py::run_trash_gc`——循环内 try/except 记 `errors`（与 `BlobPruneReport.errors` 同形），把「已被引用」与「查询失败」分开计数；审计放在 finally 或逐条写。
- 验证：monkeypatch `ask_library_references` 对第一个 id 抛 `Unavailable`，断言其余 id 仍被处理、报告含 errors、审计仍有一条。
- **状态（2026-11-29）**：已修复。`run_trash_gc` 逐条 try/except 并 rollback，失败进 `TrashGcReport.errors`；审计与日志带异常条数，CLI 也打印失败原因。回归覆盖「第一条失败、其余照删」。

### M7 包的封面与标签是派生值，但成员变动后不重算：删掉封面成员后卡片继续显示它，标签筛选还会列出填不上的包

- 证据：`service.py:928-930`（封面与标签只在 `update_pack` 时重算）；`lifecycle.py:560-598`（`_to_trash` 只改自身状态，不碰所属包）；`lifecycle.py:425-430`（purge 只删 `LibraryPackItem` 两向关系）；`tags.py:446-471`（`set_asset_tags` 不维护包投影）；读侧 `list_packs` 用成员实时标签（`service.py:1069-1087`）而资产库列表命中包用的是包自身标签（`tags.py:236-250`）。
- 触发与后果：(a) 删除/彻底删除提供封面的那张成员后，`LibraryAsset.cover_key`（包行）仍指向它的封面，包卡片继续显示一张已删除的图；彻底删除时 `_other_holders` 还会因为包行引用而保留该封面字节（`lifecycle.py:355-371`），字节永远留着。(b) 成员被撤掉某个标签后，包上那份「共同标签」不更新，按该标签筛资产库仍返回这个包，打开后没有任何成员命中——与「标签旁写 N、点进去 N 条」是同一类不一致。
- 最小修复属主：`modules/library`——在 `_to_trash`/`_purge_row`/`set_asset_tags` 中触发所属包的 `_recompute(pack)`（封面 + 共同标签），或把包标签彻底改为读时派生、不再落行。
- 验证：建成包后删除封面成员，断言 `GET /library/packs/{id}` 的 `cover_url` 改变或为空、包标签不再含该成员独有词；按被撤标签筛选断言该包不出现。
- **状态（2026-11-29）**：已修复。`set/add/remove_asset_tags`、移入回收站、恢复、彻底删除都会调用 `refresh_pack_projections` 重算封面与共同标签；回归覆盖删封面成员与撤标签。

### M8 文本资产的读入口判定不同源：封装继承可读的文本 `/file` 能下，`/text` 与 `/text/raw` 却 404

- 证据：`text_assets.py:326-338`（`_text_row` 用 `access.load_visible`，不含封装继承）；`text_assets.py:134-138`（`raw` 先 `_text_row` 再委托 `file`）；`service.py:515-518`（`file` 用 `load_readable`，含继承）。
- 触发与后果：团队共享了一个含文本素材的封装；成员在模板库能选中该文本（`lookup.read_text_many` 走 `readable_rows(via_pack=True)`，`lookup.py:100`），详情页「查看正文」调 `GET /library/assets/{id}/text` 得到 404，而同一 id 的 `/file` 能下到纯文本。用户看到「素材存在但正文打不开」，前端只能靠 `/file` 兜底。
- 最小修复属主：`modules/library/text_assets.py::_text_row`——读路径改用 `access.load_readable`（写路径保持 `load_visible`）。
- 验证：建含文本的包并共享团队，成员分别请求 `/text`、`/text/raw`、`/file`，断言三者同为 200 且正文一致。
- **状态（2026-11-29）**：已修复。`_text_row` 读路径改用 `load_readable`（含封装继承），写路径仍是 `load_visible`。回归覆盖团队共享文本包的三条读入口。

### M9 `update_pack` 无版本校验、无锁，且 `delete:any` 可整包改写他人封装

- 证据：`service.py:897-934`（按 id 读行后直接改 `name`、删/插全部成员、重写标签，无 `expected_version`、无 `with_for_update`）；权限口径 `owner_id != actor.id and not actor.has(PERM_DELETE_ANY)`（`service.py:903-908`）——用「删除」权限给了「改写他人封装」的能力。
- 触发与后果：两个编辑者同时改成员：后提交者整体覆盖（成员、`position`、封面、标签全替换），前一位的操作无提示丢失；管理员（`delete:any`）可以静默替换别人包里的图，而 `library:update` 的语义是「修改本人资产」（`__init__.py:79-84`）。`state_version` 只在最后 +1，前端拿到的版本无法用于检测。
- 最小修复属主：`modules/library/service.py::update_pack`——加 `expectedVersion`（与 `patch` 同口径，条件 UPDATE 抢占），并把改写他人包的权限换成显式管理员码或禁止。
- 验证：两个请求带同一 `expectedVersion` 改同一包，断言第二个 409；非 owner 且只有 `library:delete:any` 的账号改包，断言 403（或产品确认后补测试固定现状）。
- **状态（2026-11-30）**：已修复并发；权限口径**维持现状**（持 `library:delete:any` 可改包，与删除权限一致，已在权限文案写明）。

### L1 `cover_url` 用未签名地址，与受控的 `/thumbnail` 两套口径

- 证据：`service.py:1533`、`:435-437`、`:1196-1198`（`storage.url_for(row.cover_key)`）；`infra/storage/local.py:208-209`（`/static/<key>`）；`app.py:372-378`（本地驱动把存储根整体挂到 `/static`，无鉴权）；S3 版 `url_for` 是裸桶地址（`infra/storage/s3.py:213-217`），私有桶下必然 403。
- 后果：本地部署下任何人拿到 `cover_url` 即可匿名取封面（key 是 `sha256` 摘要，猜到内容即可构造）；S3 私有桶下这个字段则是死链，前端若用它就会裂图。与「缩略图必须走 `/thumbnail`」的设计相反。
- 修复属主：`service.py` / `schema`——出参统一给 `/assets/{id}/thumbnail` 这类受控 URL，或只在本地驱动返回 `/static`。
- 验证：远端驱动下断言 `coverUrl` 不是裸桶地址；本地驱动下未登录请求 `coverUrl` 断言 401/404。
- **状态（2026-11-30）**：已修复。封面统一走 `presigned_download_url`（6 小时）：S3 私有桶得到对象签名；本地驱动改为 `/static/<key>?token=<exp>.<hmac>`，由受控路由校验签名/过期/路径，未签名或篡改一律 401。`<img>` 仍可直接使用。

### L2 关键词搜索把 `%` / `_` 当通配符，且只搜名字

- 证据：`service.py:320-321`、`service.py:1053-1054`（`LibraryAsset.name.ilike(f"%{keyword}%")`，无转义）。
- 后果：搜「100%」命中全库；搜「A_B」把 `AXB` 也算命中。用户无法做精确子串搜索，且 PG 上前后通配的 `ilike` 用不到索引。
- **状态（2026-11-29）**：已修复。资产与包两处搜索都过 `_escape_like` 并显式 `escape="\\"`，`%`/`_` 按字面匹配。
- 修复属主：`service.py`——转义 `% _ \` 或用 `position(lower(keyword) in lower(name))`；如需按标签/所有者搜，另立参数。
- 验证：建 `a%b` 与 `axb` 两条资产，搜 `a%b` 断言只返回前者。

### L3 列表每页都重算六个角标并重复加载整张标签表

- 证据：`service.py:375`（`list_assets` 每次都 `_facets`）→ `:1428-1441`（6 条 `COUNT`，其中 4 条带相关子查询与 `packed_member_clause`）；`service.py:1494`（`_tags_of` 再 `all_tags`），而标签筛选路径已经查过一次（`:327`）。
- 后果：翻页、改关键词、悬停筛选都会触发 6 次全量计数；库变大后列表响应时间随页数线性放大，且侧栏数字与列表是两次快照，可能不一致。
- 修复属主：`service.py`——角标拆成独立接口按需取（已有 `/facets`），列表只在显式请求时附带；`_tags_of` 复用已加载的词表。
- 验证：计时/计数断言 `GET /library/assets` 的 SQL 条数不随 `page` 增长，且无重复 `library_tags` 查询。
- **状态（2026-11-30）**：**定稿接受**。列表默认不算分面，侧栏走独立 `/facets`；`_tags_of` 的词表复用收益有限，保留现状。

### L4 `list_packs` 无分页、无上限，一次拉全部可见包 + 全部成员 + 全部标签绑定

- 证据：`service.py:1046-1057`（`select(...)` 无 `limit`/`offset`）；`:1061-1064`（`_pack_members` 与 `tag_ids_by_asset` 全量 `IN`）。
- 后果：模板库每次打开容器选择器都把这批包的所有成员与标签装进内存；包数量到千级时单请求变慢、内存放大，且没有「还有更多」的表达。
- 修复属主：`service.py::list_packs`（+ `schema`/`router`）——加分页参数，或在 `mode=all` 时先在 SQL 里按标签收窄再取成员。
- 验证：造 200 个可见包，断言默认返回有上限且带总数；`mode=all` 的结果与全量计算一致。
- **状态（2026-11-30）**：已修复。标签过滤下推到 SQL（any=EXISTS 语义、all=分组计数），再 `limit/offset`，只对当前页加载成员；新增 `GET /library/packs/page` 返回 `items/total`，选择器默认取前 100 个并在超出时提示用标签收窄。旧 `/packs` 保留并加 500 上限。

### L5 彻底删除不清草稿轨迹与非 pending 申请单：孤儿行与新接口的空名称

- 证据：`lifecycle.py:396-430`（删 tag/group/generation/text_version/pack_item，只把 `pending` 申请单置 cancelled；`LibraryDraftReview` 与非 pending 的 `LibraryShareRequest` 不删）；`sharing.py:662-681`（历史申请单里 `asset_name` 取不到时给空串）。
- 后果：`GET /library/share-requests?scope=mine` 会长期列出已彻底删除资产的申请（名称为空、版本 0），用户点进去 404；`library_draft_reviews` 无主行累积，后续按 asset_id 统计会失真。
- 修复属主：`lifecycle.py::_purge_row`——删除或归档 `LibraryDraftReview`；对历史申请单保留但出参标 `assetDeleted=true`（需 schema 增字段）。
- **状态（2026-11-30）**：已修复。彻底删除时一并删除 `LibraryDraftReview`；`ShareRequestOut` 新增 `assetDeleted`，资产已删的历史申请单不再只表现为空名称。
- 验证：purge 一条被驳回过的草稿资产，断言 `library_draft_reviews` 无残留；申请单列表里该行有明确「素材已删除」标记而不是空名字。

### L6 `_to_trash` 只在 `visibility != personal` 时清组行，数据漂移时不变量 B 不成立

- 证据：`lifecycle.py:573-577`（`if row.visibility != "personal": delete(LibraryAssetGroup)...`）。
- 后果：只要出现「`visibility=personal` 但 `library_asset_groups` 有行」的历史/竞态数据（例如 `_apply_revoke` 与审批交错写入后的残行），移入回收站时组行保留，`active_visible_clause` 的小组分支在资产恢复前的脏状态下仍可能把它列进小组库，与「删除即对同事不可见」冲突。
- **状态（2026-11-29）**：已修复。`_to_trash` 无条件清组行（不再看 visibility）。
- 修复属主：`lifecycle.py::_to_trash`——无条件按 `asset_id` 清组行（多一条 DELETE 的成本可忽略）。
- 验证：手工插入 personal + 组行，调 `delete`，断言 `library_asset_groups` 无该 asset 行。

### L7 注释与实现漂移，会误导后续修改

- 证据：`models.py:159` 与 `router.py:917`、`:934` 仍写「最多三级」，实现是两级（`tags.py:94-100`）；`models.py:93-94` 写「0 表示没带版本」，而 `_check_version` 与 `ExpectedVersion(ge=1)` 明确 0 不合法（`service.py:1455-1469`、`schema.py:77-85`）。
- 后果：下一次「按注释改代码」很容易把两级模型改回三级，或把 0 当哨兵重新引入（P2-2 已修过一次）。
- 修复属主：`models.py` / `router.py` 注释。
- 验证：无运行时验证；review 时对照 `MAX_TAG_DEPTH` 与 `ExpectedVersion` 即可。
- **状态（2026-11-29）**：已修复。`models.py` / `router.py` 统一改成「最多两级」；`state_version` 注释改为「显式版本必须 ≥1」，不再把 0 说成哨兵。

### L8 标签树索引把超过两级的链截断，历史三级标签的 `depth`/`parentName` 显示错误

- 证据：`tags.py:118-129`（`while` 循环里 `if len(chain) >= MAX_TAG_DEPTH: break`）。
- 后果：升级前遗留的三级标签（模型注释承认历史上有三级）在卡片上只显示「一级 / 二级」，`depth` 恒为 2；而 `_descendants` 不封顶（`tags.py:142-151`），计数却包含三级后代——同一行标签「显示两层、统计三层」。
- 修复属主：`tags.py::tag_tree_index`——路径按真实链算，深度用真实长度；或在迁移里把历史三级拍平。
- 验证：构造三级链（直接 SQL 写入），断言 `path` 含三段、`depth==3`，且 `list_tags` 计数口径不变。
- **状态（2026-11-29）**：已修复。`tag_tree_index` 不再按 `MAX_TAG_DEPTH` 截断，历史三级链给出完整路径与真实深度；环由 `seen` 兜住。单测覆盖三级链。

### L9 `create_tag` 只要 `library:create`，rename/move/delete 要 `library:tag:manage`

- 证据：`router.py:908-918`（`LibraryCreateDep`）vs `:921-951`（`LibraryTagManageDep`）；`__init__.py:133-138` 的码描述只覆盖「改名 / 删除」。
- 后果：任何能上传的人都能往全局词表里加词（含维度级空分组），而整理/纠正要另一个码；测试（`test_library_pack_inherited.py:_pack`）正是依赖这一点。若这是有意设计，应在 `PermissionSpec` 描述里写清「新建随上传开放」，否则权限表读者会以为洞。
- 修复属主：`router.py` 或 `__init__.py`（口径二选一）。
- 验证：仅持 `library:create` 的账号 `POST /library/tags` 断言 200/403 与最终口径一致。
- **状态（2026-11-29）**：按「新建随上传开放」定稿。`library:create` 描述写明含新建标签，改名/移动/删除归 `library:tag:manage`；两处权限文案同步，行为不变。

### L10 `_assert_own_key` 接受自己的 `cover_key` 与回收站行，可把缩略图当原片入库

- 证据：`ingest.py:507-535`（判定条件只有 `storage_key == key OR cover_key == key` 且 `owner_id` 匹配，不看 `state`、不看是不是原片列）。
- 后果：持 `library:generation:ingest` 的账号（或回调被重放）可以把自己的 `previews/<sha>.jpg` 当 `storageKey` 再入库一条「原片」，得到 360×240 的假素材；也能把回收站里的行当来源复用。
- 修复属主：`ingest.py::_assert_own_key`——只认 `storage_key` 且 `state != 'trash'`，或在返回前校验探测出的尺寸/摘要与源一致。
- 验证：用自己资产的 `coverKey` 调 `POST /assets/from-generation`，断言 403。
- **状态（2026-11-29）**：已修复。`_assert_own_key` 只认 `storage_key`，且要求 `deleted_at is null` 与 `state != 'trash'`；封面键与回收站行不能再当原片来源。

## 4. 健壮性检查表

| 检查项 | 结论 | 证据 |
|---|---|---|
| 单向依赖 | 通过：只 import `core.*` / `infra.*`，跨模块一律走 `core/ports` | `ingest.py:78-85`、`lookup.py:19-27`、`__init__.py:11-21` |
| 表归属 | 通过：全部 `library_*`，无外键、级联靠服务层 | `models.py:43-447` |
| 提交点 | 基本通过：service 内显式 commit；`_ingest` 先 put 后 commit（孤儿由 prune 兜） | `service.py:1318`、`maintenance.py:203-260` |
| 权限/归属（读） | **失败**：`get_pack` 无判定；封装继承不看成员状态 | H1、H2 |
| 权限/归属（写） | 通过：patch/set_purpose/bulk 都有 owner 或 `delete:any`；回收站不可编辑 | `service.py:678-685`、`bulk.py:223-238` |
| 软删/回收站 | 通过：`_to_trash` 强制 A/B；但 personal+组行漂移时不变量 B 不保证（L6） | `lifecycle.py:560-598` |
| 彻底删除 | 通过 fail-closed + rowcount 闸门；并发放弃静默成功（M5） | `lifecycle.py:288-303`、`:381-394` |
| 引用保护 | 通过：下载任务关联表精确 `IN`，超 200 直接 503 | `references.py:44-62`、`:79-97` |
| 上传生命周期 | 通过：临时目录 + 流式 + 探测先于落库；秒传丢弃入参（M2） | `service.py:812-831`、`:1246-1265` |
| 去重/键冲突 | 部分：唯一索引与查询口径一致；恢复会撞索引（M1） | `models.py:121-137`、`lifecycle.py:261-274` |
| 标签树/计数 | 部分：列表与计数共用 `visible_asset_clause`；包的派生标签会过期（M7） | `tags.py:617-648`、`service.py:928-930` |
| 列表/搜索/分页 | 部分：排序以主键收尾；`list_packs` 无分页（L4）、关键词未转义（L2） | `service.py:1444-1453`、`:1046-1057` |
| 并发/幂等 | 部分：共享审批、打包任务做得好；草稿审批与建包是 check-then-act（M3、M4） | `sharing.py:306-324`、`downloads.py:534-553` |
| 资源清理 | 部分：下载 GC 先删字节再清 key；GC 单点异常停摆（M6） | `downloads.py:706-726`、`maintenance.py:139-146` |
| 契约产物 | 未在本单元生成/校验；出参由 `schema.py` 的 CamelModel 固定 | `schema.py:209-215` |

## 5. 测试缺口

- 封装 × 生命周期：没有「含草稿/回收站成员的包被共享后取件」的用例（H2）；`test_library_pack_inherited.py` 只覆盖 active 成员。
- 封装 × 归属：没有「A 把 B 的组共享素材建包 / 共享包」的用例（H3），也没有「原主人列表与角标仍包含该素材」的断言。
- `GET /library/packs/{id}` 没有非成员访问的用例（H1）。
- 去重 × 回收站：没有「删除 → 重传同字节 → 恢复」的用例（M1）；`test_library_upload.py:69` 只覆盖活跃行秒传。
- 秒传 × 入参：没有 `purpose=case` / `source-videos` / `tagIds` 命中秒传的用例（M2）。
- 草稿审批并发：`test_library_lifecycle.py` 全为串行；没有「approve 两次」或「approve 与 reject 并发」的双 session 用例（M3）。
- 建包并发：没有并发 `create_pack`/`update_pack` 的用例，也没有「同一素材只出现一行 `LibraryPackItem`」的不变量断言（M4）。
- `purge` 的并发放弃只测到服务层（`test_library_lifecycle.py:330` 直接调 `_purge_row`），没有断言 API 的状态码与审计（M5）。
- GC 异常路径：没有「引用注入口缺失 / 单条 purge 抛错」时 `run_trash_gc` 仍处理其余条目的用例（M6）。
- 派生值：没有「删封面成员后包封面/标签重算」的用例（M7）；`test_library_tag_pack_fold.py` 只覆盖计数的折叠。
- 文本 × 封装：没有「继承可读的文本能否读正文」的用例（M8）。
- 权限矩阵：`update_pack` 的 `delete:any` 分支、`create_tag` 的 `library:create` 口径都没有专门用例（M9、L9）。

## 6. 与架构报告的对应

- 本单元对应 `README.md` 的 Batch 3 首位（`FIX_PLAN.md:74` 把 `library` 列在 Batch 3 后端清单第一项），此前 Batch 1/2 未覆盖本模块。
- 设计不变式 A/B（`lifecycle.py:10-18`、`models.py:16-19`）已由 `test_library_lifecycle.py`、`test_library_regressions.py` 钉住；本轮的 H2/H3 不是这两条不变式失效，而是**「封装继承」这扇新门没有沿用「在库 + 归属」的口径**——与该文件头「同一条规则不能写第二遍」的自我要求相悖（`access.py:1-23`）。
- 与 `03-template-spec-core.md`、`09-task.md` 的交叉点在 `LibraryLookup`：`09-task.md` 的 H1 修复后，任务侧参考图统一走 `resolve_reference_images`；本轮确认该入口的 `readable_ids` 会继承封装成员（`lookup.py:47-53`），所以 H2/H3 的影响面不止 UI——一旦将来封装允许收草稿/他人素材，生成链路会跟着一起放宽（当前 `library_refs.py:83-87` 的 `state is ACTIVE` 恰好挡住了草稿）。
- 引用保护与 `09-task.md` L 项（`modules/task/library_references.py` 的 LIKE 粗筛）互为反面：v2 已经用关联表 + `IN`（`references.py:79-97`），那条结论不应被复制到本模块。

## 7. 未验证与开放问题

- **产品口径**：封装到底允不允许收「别人共享给我的素材」？`test_library_pack_inherited.py` 只用本人素材，代码与注释都没写；如果允许，H3(a) 需要另一条补偿规则（例如包共享范围不得超出成员原有可见集），而不是简单禁掉。
- **前端是否用 `GET /library/packs/{id}` 打开别人共享的包**：如果前端只从 `list_packs` 拿 id，H1 的实际暴露面取决于 id 的流转（分享链接、模板配置里可能持久化 pack id）——未读前端代码。
- **PG 上 `load_asset_for_update` 是否覆盖所有审批入口**：`decide()` 已加锁（`sharing.py:263-267`），但 `_request_share` 的 direct 分支（`sharing.py:174-176`）不加锁；两路并发（直接共享 + 审批通过）是否可能让 `visibility` 与组行不一致，未在 PG 上验证。
- **`_purge_row` 的 ORM 副作用**：`delete(LibraryAsset)` 之后仍用 `row.id/owner_id/size_bytes` 写审计（`lifecycle.py:396-450`），本仓库 `expire_on_commit=False`（`db/session.py:96-101`）所以当前安全；若将来改回默认值会退化成 `ObjectDeletedError`，属隐性耦合。
- **对象桶策略**：`cover_url`（L1）是否真能匿名访问取决于部署；未读部署配置，`s3.url_for` 也可能是对内网 endpoint 的可达地址。
- 未实测规模效应：`_facets` 的 6 条相关子查询、`_asset_ids_by_tag` 的全量绑定行读取在 10 万级资产下的耗时；只做了静态判断（L3、L4）。
- `library:create` 兼管「新建标签」是否是有意（L9），以及 `library:delete:any` 兼管「改写他人封装」（M9）是否产品认可——两处都需要产品/权限表 owner 拍板，代码本身看不出结论。