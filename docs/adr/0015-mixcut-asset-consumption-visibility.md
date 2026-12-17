# ADR-0015：混剪素材消费按操作者可读性收窄（候选池与手动补充）

- 状态：**已被 [ADR-0019](0019-mixcut-asset-visibility-all-readers.md) 取代**（2026-12-17：混剪素材库对所有持 `mixcut:asset:read` 的账号全员可见；以下为历史记录）
- 实现状态：**已实现**（T0–T4，2026-12-15；仅工作区、未提交、未部署）
  - T0 文档：本 ADR、`CONTEXT.md`（混剪规则 / 剪辑素材）、spec 硬不变量 9；
  - T1 库侧判据：`library/access.py::readable_clause` + `LibraryLookup.readable_asset_id_query`
    与专用 PG 对账测试；
  - T2 候选池收窄：`resolve_pools` / `resolve_pool_preview` 接收 actor，SQL 子查询按操作者可读性过滤；
    `estimate / create / 编辑草稿 / 池明细 / 口播准备` 透传 actor；手动 `include` 不可读 →
    400 `MixcutAssetUnreadable`，`exclude` 不校验；
  - T3 产品墙预览：`list_products(actor)` 的 `previewAssets` 按 `readable_ids` 过滤，计数保持全局；
  - T4 前端「无权预览」：`useProtectedCoverState` + `AssetsPage` 私有 `AssetCardCover`，
    仅 `asset.valid && status === 'failed'` 显示；
  - T6（冻结后提交 / 重试 / 重做复核）按本 ADR 第 6 条决定不做。
- 领域：混剪工作台 · 权限 / 可见性
- 关联：
  - 2026-12-05 产品决策第 2 条「引用元数据保持全站共享：有 `mixcut:asset:read` 即可看名称、时长与原片深链；
    原片字节仍由资产库 ACL 保护」（`docs/superpowers/plans/2026-12-05-mixcut-asset-library-review-fixes.md:1098`）
  - ADR-0011（服务层做归属校验，路由门不是授权结论）
  - `docs/superpowers/specs/2026-12-02-mixcut-asset-scope-design.md` 硬不变量 8（历史工单候选池是快照）
  - 任务 20261215-mixcut-library-visibility；实施计划 `.scratch/agent-reports/20261215-mixcut-library-visibility-plan.md`

## 背景

剪辑素材库的引用元数据（产品、目录、引用行、计数）按 2026-12-05 决策全站共享；原片字节由资产库
逐资产 ACL 保护（`visibility` personal/group/team + `purpose=case` + 可见封装继承）。两套语义叠加后出现缺口：

- 候选池解析 `resolve_pools` / `resolve_pool_preview` 不按操作者过滤：B 播放不了 A 的私有原片，
  却能在 estimate / 建单 / 池明细 / 口播准备里把 A 的私有原片算作候选；
- 产品墙预览查询不按操作者过滤：B 拿到 A 私有原片的封面 URL，取图 404 后前端展示渐变占位，
  看起来像加载失败而不是无权预览。

用户 2026-12-15 拍板：**做 C（安全闸）+ B（体验），不做 A（读路径 / 计数按人收窄）**。

## 决策

1. **判定位置在服务层 / 池解析层**（对齐 ADR-0011「路由门不是授权结论」）：`pools.resolve_pools` /
   `resolve_pool_preview` 接收 actor，按资产库可读性收窄；路由只透传 actor。
2. **判定判据只有一份**：复用资产库 `can_read` 的语义。SQL 侧新增 `library/access.py::readable_clause`
   （只对 `state=active` 行有意义）+ 注入口方法 `LibraryLookup.readable_asset_id_query`；
   小集合（手动补充、产品预览）用既有 `readable_ids`。**禁止在 mixcut 里重写共享 / 小组判断**。
3. **性能**：候选池过滤走
   `MixcutAsset.library_asset_id.in_(SELECT library_assets.id WHERE state='active' AND deleted_at IS NULL AND <readable_clause>)`；
   不在 Python 侧对 5000 条逐个查，不把全量 id 列表塞进 `IN (...)`。
4. **手动补充 vs 取消（不对称）**：
   - `includeAssetIds`：不可读 → `MixcutAssetUnreadable`（既有错误，HTTP 400，
     `api/src/modules/mixcut/errors.py:36-39`，details `assetIds` 截断 20 条）。
   - `excludeAssetIds`：**不校验可读性**。理由：取消不消费字节，只从池中移除一条素材，
     且无法让不可读素材进入成片。这是明确取舍。
5. **空池语义**：过滤后某段为空 → `estimate` 200 + `candidateCount=0`（`maxCuts=0`、`shortage` 照常）；
   `create/update` 409 `MixcutInsufficientAssets`；`pool-preview` 返回空数组与 0 计数。不新增错误码。
6. **冻结策略**：建单时按下单人判定并冻结（spec 不变量 8：历史工单候选池是快照）；
   `submit / retry / _remake_cut（审片驳回重做）/ worker 渲染` **不复核**。
   - 残余窗口：建单后 A 撤销共享或被移出小组，已存在的草稿 / 在飞工单不会自动回收，
     其结果仍可能包含 A 的原片；
   - 处置：需要立即止血时由管理员取消对应工单（不自动改数据、不追溯改写已有快照）；
     若要求撤销共享立即阻止已建单内容，另走 T6 并先修订本条；
   - 重做由审片人触发，按 owner 重新鉴权会引入新失败面；worker 只信任提交时冻结的快照。
7. **不返回「排除数量」新字段**：`candidateCount` 即可读候选数；selector 现有
   `scopeCount/outsideCount/shortage` 足够解释；新增字段会牵动四份生成物与前端。
8. **B1 计数不按人收窄**：产品是组织单元，只有「预览封面」是逐人可读的字节；
   `list_products(actor)` 的 `previewAssets` 只返回当前账号可读的封面（≤4×产品数一次 `readable_ids`），
   产品卡计数（素材数 / 目录数 / 视频数 / 时长 / 更新时间）保持全局。产品卡可能少于 4 个预览槽，
   这是接受的行为。

## 与 2026-12-05 决策、ADR-0011、spec 不变量 8 的关系

- **补充而非取代 2026-12-05**：产品 / 目录 / 引用元数据仍全站共享，计数与引用列表不按人收窄
  （方案 A 不做）；新增的只是「内容消费」边界——段候选池只含操作者可读的 active 原片，
  手动补充不可读原片被拒绝。
- **ADR-0011**：延续「路由门不是授权结论、服务层做归属 / 可读性校验」；可读性判据统一来自
  `modules/library/access.py`，mixcut 只经 `core.ports.library_lookup` 注入。
- **spec 不变量 8**：不变量 8 规定历史工单候选池是快照、不受目录移动 / 引用删除影响；
  本 ADR 新增不变量 9（段候选池只包含操作者当前可读的原片），并明确可读性只在建单时判定、
  之后冻结、不做提交 / 重做 / worker 复核。

## 不采纳

| 备选 | 不采纳理由 |
|---|---|
| A：读路径 / 计数按人收窄 | 产品 / 引用元数据全站共享是已定语义；用户 2026-12-15 明确不做 |
| estimate 返回「排除数量」新字段 | 契约扩散（四份生成物 + 前端），现有 scopeCount/shortage 已够解释 |
| 在 worker 里做权限判定 | worker 只信任提交时冻结快照；在渲染期引入新的失败面 |
| 对 5000 条候选逐条 `readable_ids` | 性能不可接受；过滤必须下推到 SQL 子查询 |

## 后果

- B 对 A 的私有原片：estimate 候选数为 0、该段仅此素材时建单 409、手动补充 400
  `MixcutAssetUnreadable`、口播准备不为其入队；A 自己行为不变。
- 引用元数据（产品编号、计数、引用行名称 / 时长 / 类别 / 标签）仍对 B 可见；B 进入产品仍能看到
  完整引用列表；素材卡封面取图失败时前端显示「无权预览」而不是渐变占位。
- 产品墙预览只显示当前账号可读的封面，可能少于 4 个槽位。
- 无新增错误码 / 响应字段 / 权限码 / 迁移；四份生成物与 `docs/MOCK_COVERAGE.md` 已核对零 diff。
- 回滚：无迁移、无数据写入，回退代码 / 文档即恢复全局池旧行为。

## 验证

- `api/tests/test_mixcut_assets.py::test_readable_asset_id_query_matches_readable_ids`：
  SQL 判据与 `readable_ids` 矩阵对账（owner/team/group/case/封装继承 可读；
  personal/draft/trash 排除）；在专用 PG 上重跑（CI `postgres-mixcut` job）；去掉封装继承分支该测试失败。
- C 主体回归（T2）：`test_mixcut_pool_excludes_assets_unreadable_by_actor`、
  `test_mixcut_pool_preview_hides_unreadable_assets`、`test_mixcut_manual_include_rejects_unreadable_asset`、
  `test_mixcut_estimate_empty_pool_after_visibility_filter`、
  `test_mixcut_voiceover_prepare_skips_unreadable_assets`。
- B1 回归（T3）：`test_mixcut_products_previews_are_filtered_by_actor`。
- B3 回归（T4）：`studio/src/shared/lib/useProtectedCoverState.test.ts`、
  `studio/src/pages/mixcut/AssetsPage.cover.test.tsx`；「无权预览」只在 `asset.valid && status === 'failed'` 出现。
