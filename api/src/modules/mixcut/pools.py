"""段候选池解析：硬边界（工单产品 + 段类别）→ 软边界（文件夹子树 + 标签）→ 去重与上限。

一段的候选池按固定顺序算：

1. **硬边界**：只取工单产品的引用，且类别等于段类别。产品是工单级的，类别是段的；
   两者都不能被软边界越过。
2. **软边界**：选了文件夹就取这些目录（按运维配置决定是否连带子目录）下的引用；
   标签非空就取带任一选中标签的引用（组内 OR，空 = 不过滤）；两者同时存在取交集。
3. **按原片去重**：同一原片可能有多条引用（不同文件夹/产品），只留一条**代表引用**
   —— `(library_asset_id, created_at, id)` 排序后的第一条，结果可复现。
4. **上限**：去重且仍有效的原片数超过运维配置的单段上限时报「范围太大」，并把
   「去掉软边界还剩多少」一起带回去，方便判断该收窄哪个维度。

手动补充/取消（`includeAssetIds` / `excludeAssetIds`）属于 ticket 05，这里只预留字段：
非空直接拒绝，避免「填了却没生效」的静默错误。

上限、文件夹深度、默认含子树都只从 `scope_config.get_scope_limits()` 读 —— 运维页
改值立刻生效，这里不留任何写死的数字。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.logging import get_logger
from core.ports.library_lookup import LibraryAssetRef, LibraryAssetState, LibraryLookup
from modules.mixcut.errors import (
    MixcutFolderNotFound,
    MixcutInvalidFramework,
    MixcutScopeTooLarge,
)
from modules.mixcut.frameworks import MixcutOrderSegment
from modules.mixcut.models import MixcutAsset, MixcutAssetTag, MixcutFolder
from modules.mixcut.scope_config import ScopeLimits, get_scope_limits

__all__ = [
    "PoolAsset",
    "SegmentPool",
    "expand_folder_scope",
    "resolve_pools",
    "validate_segment_ranges",
]

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class PoolAsset:
    """去重后的一个原片：代表引用 + 素材库元数据。"""

    library_asset_id: str
    reference_id: str
    ref: LibraryAssetRef


@dataclass(frozen=True, slots=True)
class SegmentPool:
    segment_key: str
    category_id: str
    assets: tuple[PoolAsset, ...]

    @property
    def count(self) -> int:
        return len(self.assets)


async def expand_folder_scope(
    session: AsyncSession,
    *,
    product_id: str,
    folder_ids: Sequence[str],
    include_descendants: bool,
) -> set[str]:
    """把选中的目录展开成「本次生效的目录集合」（含子孙时取整棵子树）。

    父子同时选中时天然归一化成父目录：集合去重。不属于该产品的目录 id 一律忽略
    （调用方已经校验过；这里不因为一条脏数据把整段池算空）。
    """
    if not folder_ids:
        return set()
    rows = (
        await session.execute(
            select(MixcutFolder.id, MixcutFolder.parent_id).where(
                MixcutFolder.product_id == product_id
            )
        )
    ).all()
    known = {str(folder_id) for folder_id, _ in rows}
    selected = {str(folder_id) for folder_id in folder_ids if str(folder_id) in known}
    if not include_descendants:
        return selected
    children: dict[str, list[str]] = {}
    for folder_id, parent_id in rows:
        children.setdefault(str(parent_id), []).append(str(folder_id))
    stack = list(selected)
    while stack:
        for child in children.get(stack.pop(), ()):
            if child not in selected:
                selected.add(child)
                stack.append(child)
    return selected


async def validate_segment_ranges(
    session: AsyncSession,
    *,
    product_id: str,
    segments: Sequence[MixcutOrderSegment],
) -> None:
    """工单级范围的前置校验：文件夹必须属于本单产品，手选例外暂不支持。"""
    wanted = {folder_id for segment in segments for folder_id in segment.folder_ids}
    if wanted:
        rows = (
            await session.execute(
                select(MixcutFolder.id, MixcutFolder.product_id).where(
                    MixcutFolder.id.in_(list(wanted))
                )
            )
        ).all()
        product_of = {str(folder_id): str(owner) for folder_id, owner in rows}
        for segment in segments:
            for folder_id in segment.folder_ids:
                if product_of.get(folder_id) != product_id:
                    raise MixcutFolderNotFound(
                        details={
                            "segment": segment.key,
                            "folderId": folder_id,
                            "productId": product_id,
                        }
                    )
    for segment in segments:
        if segment.include_asset_ids or segment.exclude_asset_ids:
            raise MixcutInvalidFramework(
                details={
                    "segment": segment.key,
                    "reason": "手动补充/取消暂未支持，请留空",
                }
            )


async def resolve_pools(
    session: AsyncSession,
    *,
    product_id: str,
    segments: Sequence[MixcutOrderSegment],
    lookup: LibraryLookup,
    limits: ScopeLimits | None = None,
) -> dict[str, SegmentPool]:
    """一次解析所有段（文件夹展开每个产品只查一遍）。"""
    scope_limits = limits or get_scope_limits()
    subtree_cache: dict[frozenset[str], set[str]] = {}
    pools: dict[str, SegmentPool] = {}
    for segment in segments:
        key = frozenset(segment.folder_ids)
        if key not in subtree_cache:
            subtree_cache[key] = await expand_folder_scope(
                session,
                product_id=product_id,
                folder_ids=segment.folder_ids,
                include_descendants=scope_limits.folder_include_descendants,
            )
        assets = await _resolve_assets(
            session,
            product_id=product_id,
            segment=segment,
            folder_scope=subtree_cache[key] if segment.folder_ids else None,
            lookup=lookup,
        )
        if len(assets) > scope_limits.max_pool:
            hard = await _resolve_assets(
                session,
                product_id=product_id,
                segment=segment.model_copy(
                    update={"folder_ids": [], "tag_ids": []}
                ),
                folder_scope=None,
                lookup=lookup,
            )
            raise MixcutScopeTooLarge(
                details={
                    "segmentKey": segment.key,
                    "count": len(assets),
                    "maxPool": scope_limits.max_pool,
                    # 去掉文件夹与标签后还剩多少：告诉调用方「收窄软边界有没有用」
                    "hardCount": len(hard),
                }
            )
        pools[segment.key] = SegmentPool(
            segment_key=segment.key,
            category_id=segment.category_id,
            assets=tuple(assets),
        )
    return pools


def _reference_stmt(
    *, product_id: str, segment: MixcutOrderSegment, folder_scope: set[str] | None
) -> Select[str, str]:
    stmt = select(MixcutAsset.id, MixcutAsset.library_asset_id).where(
        MixcutAsset.product_id == product_id,
        MixcutAsset.category_id == segment.category_id,
    )
    if folder_scope is not None:
        stmt = stmt.where(MixcutAsset.folder_id.in_(sorted(folder_scope)))
    if segment.tag_ids:
        stmt = stmt.where(
            MixcutAsset.id.in_(
                select(MixcutAssetTag.mixcut_asset_id).where(
                    MixcutAssetTag.tag_id.in_(list(dict.fromkeys(segment.tag_ids)))
                )
            )
        )
    return stmt.order_by(
        MixcutAsset.library_asset_id, MixcutAsset.created_at, MixcutAsset.id
    )


async def _resolve_assets(
    session: AsyncSession,
    *,
    product_id: str,
    segment: MixcutOrderSegment,
    folder_scope: set[str] | None,
    lookup: LibraryLookup,
) -> list[PoolAsset]:
    rows = (
        await session.execute(
            _reference_stmt(
                product_id=product_id, segment=segment, folder_scope=folder_scope
            )
        )
    ).all()
    representative: dict[str, str] = {}
    for reference_id, library_asset_id in rows:
        representative.setdefault(str(library_asset_id), str(reference_id))
    if not representative:
        return []
    refs = await lookup.get_many(session, list(representative))
    assets: list[PoolAsset] = []
    for library_asset_id, reference_id in representative.items():
        ref = refs.get(library_asset_id)
        if ref is None or ref.state != LibraryAssetState.ACTIVE:
            continue
        assets.append(
            PoolAsset(
                library_asset_id=library_asset_id,
                reference_id=reference_id,
                ref=ref,
            )
        )
    return assets
