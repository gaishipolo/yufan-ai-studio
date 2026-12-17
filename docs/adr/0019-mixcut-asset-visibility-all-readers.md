# ADR-0019：混剪素材库素材对所有混剪读者可见（取代 ADR-0015 的可读性收窄）

- 状态：**已接受并实现**（2026-12-17）
- 取代：[ADR-0015](0015-mixcut-asset-consumption-visibility.md) 的「候选池 / 预览 / 分类按资产库可读性收窄」
- 领域：混剪工作台 · 权限 / 可见性

## 背景

ADR-0015 让混剪候选池、手动补充、产品墙预览与分类按操作者的资产库可读性（`library/access.py`）收窄。
实际使用中混剪素材库是团队共用的素材池：A 加入的源片 B 常因资产库个人/小组范围看不到、不能播、不能进候选池。
2026-12-17 用户拍板：混剪素材库的素材**不分权限，直接所有人可见**，范围限定为「有混剪页面权限的登录用户」，
且「从素材库添加」仍只能选自己可读的资产。

## 决策

1. **域内全员可见**：所有持 `mixcut:asset:read`（混剪页面权限）的登录用户，对混剪素材库里的每条引用享有同等的查看、
   播放、估算、建单、编辑草稿、池明细、口播准备与分类权限；不再按资产库逐资产 ACL 收窄。
2. **只保留「原片仍然有效」**：候选池 / 手动补充 / 分类 / 媒体读取仍要求原片在素材库里 `state=active`、未删除、为视频
   （`pools._assets_from_rows`、`classification.require_video_asset`、`LibraryService._referenced_row`）。
   素材进回收站或删除后，混剪引用按既有无效逻辑失效。
3. **资产库权限不动**：`library/access.py`、`/library/assets/...` 接口、可见范围 / 共享审批保持原样。混剪页面播放与封面
   不再直接引用资产库受保护地址，改走**混剪专用读取通道**：
   - `GET /mixcut/assets/{reference_id}/thumbnail`
   - `GET /mixcut/assets/{reference_id}/stream`
   stream 要求 `mixcut:asset:read`；thumbnail 额外允许任一混剪读入口（`mixcut:order:read` / `mixcut:order:read:any` / `mixcut:review`），
   因为任务中心 / 审片卡片也要显示 picks 原片封面（2026-12-17 补充）。两者都按**引用 id**（`MixcutAsset.id`）定位混剪素材行，再把其 `library_asset_id` 交给
   `LibraryLookup.referenced_thumbnail` / `referenced_stream` 端口；只接受引用 id，直接传资产库 id 返回 404。
   实现复用 `LibraryService` 的派生流 / 缩略图逻辑（`referenced_stream` / `referenced_thumbnail`，均强制 active + 未删除；
   视频流转码失败时仅原所有者可回退原件，其余 400——与资产库 `stream()` 同一回退规则）。
   `MixcutAssetOut.coverUrl` / `streamUrl`、产品墙 `previewAssets[].coverUrl` 都改为指向上述混剪端点。
4. **从素材库添加仍按资产库可读**：`MixcutAssetService.add_assets` 的 `lookup.readable_ids` 校验保留
   （不可读 400 `MixcutAssetUnreadable`）；进入混剪后的素材不再受该限制。上传 `.mp4` 仍先入资产库再由本人确认加入，
   所以也只能加自己能读的。
5. **操作权限与路由权限不变**：`mixcut:asset:manage`（移动 / 删除 / 改类别）、`mixcut:asset:classify`、页面权限等继续生效；
   本次放开的是**数据可见性**，不是操作权限。
6. **历史数据与快照不变**：不需要数据迁移；已冻结的历史工单候选池 / 成片快照不改写；建单后仍按既有冻结策略，
   提交 / 重试 / 重做 / worker 不复核原片可读性（原片失效与否在重新解析池子时由 `_assets_from_rows` 处理）。

## 受影响代码

- `api/src/modules/mixcut/pools.py`：`resolve_pools` / `resolve_pool_preview` / `_reference_where` / `_bounded_assets` /
  `_validated_manual` 去掉可读性过滤与 `MixcutAssetUnreadable`；手动补充只校验有效性与硬边界。
- `api/src/modules/mixcut/classification.py`、`classification_tasks.py`：分类测试 / 任务不再查 `readable_ids`，
  继续用 `require_video_asset` 校验 active + 视频。
- `api/src/modules/mixcut/service.py`：`list_products` 去掉 `previewAssets` 可读性过滤、封面改混剪端点；
  `_to_out` / `_to_out_live` 输出混剪端点 URL；新增 `asset_stream` / `asset_thumbnail`。
- `api/src/modules/mixcut/router.py`：新增两个 GET 媒体端点（`MixcutAssetReadDep`）。
- `api/src/core/ports/library_lookup.py`、`api/src/modules/library/lookup.py`、`api/src/modules/library/service.py`：
  新增不经资产库 ACL 的 `referenced_stream` / `referenced_thumbnail`（调用方必须先完成域权限与引用校验，并在文档注释中写明）。
- 契约：`api/docs/openapi.json`、`api/docs/API.md`、`studio/src/shared/api/schema.ts` 由 `app export-openapi` 重新生成。

## 后果

- 任何持 `mixcut:asset:read` 的账号都能查看 / 播放所有混剪素材，即使原片在资产库是 personal / group。这是明确的
  产品选择；也意味着源视频字节对混剪读者放开（仅混剪域接口，资产库自身接口仍拒）。
- 资产库权限、共享审批、素材库列表口径不变；owner 在资产库删除 / 撤共享原片后，混剪里的引用按既有逻辑变无效
  （无法再被选入池子 / 播放返回 404），不会自动清理引用行或历史快照。
- 从素材库添加仍只能选自己可读的资产；别人已加入混剪的素材则对所有混剪读者可用。
- 无迁移、无数据写入；回滚即回退代码 / 契约生成物与文档。

## 验证

- 更新 `api/tests/test_mixcut_assets.py`：A 私有原片可被 B 估算 / 池预览 / 手动补充 / 建单 / 产品墙预览；trashed 原片进空池；
  混剪媒体端点 B 可读、传资产库 id 404、无 `mixcut:asset:read` 403、资产库接口仍被拒；
  `MixcutAssetOut` 与产品预览 URL 指向 `/mixcut/assets/{refId}/thumbnail|stream`。
- 更新 `test_mixcut_classification.py`、`test_mixcut_voiceover_prepare.py`：旧「不可读被拒 / 跳过」用例改为「全员可用」。
- 保留 `test_readable_asset_id_query_matches_readable_ids`（资产库自己的可读性判据未变）。
