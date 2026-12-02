"""段候选池解析：硬边界（工单产品 + 段类别）→ 软边界（文件夹子树 + 标签）→ 去重、手选例外、上限。

一段的候选池按固定顺序算：

1. **硬边界**：只取工单产品的引用，且类别等于段类别。产品是工单级的，类别是段的；
   两者都不能被软边界或手动补充越过。
2. **软边界**：选了文件夹就取这些目录（按运维配置决定是否连带子目录）下的引用；
   标签非空就取带任一选中标签的引用（组内 OR，空 = 不过滤）；两者同时存在取交集。
3. **按原片去重**：同一原片可能有多条引用（不同文件夹/产品），只留一条**代表引用**
   —— `(library_asset_id, created_at, id)` 排序后的第一条，结果可复现。
4. **手选例外**（ticket 05）：先按原片去掉 `excludeAssetIds`，再补上
   `includeAssetIds`。补充可以越过文件夹/标签（软边界），但每条必须至少有一条引用
   落在硬边界内，否则整单拒绝并说明原因；同一原片同时出现在两边直接报冲突——
   不替用户猜「取消优先」到底是生效还是被忽略。
5. **上限**：去重后（含补充、已去掉取消）的原片数超过运维配置的单段上限时报
   「范围太大」，并把「去掉软边界还剩多少」一起带回去，方便判断该收窄哪个维度。
   手动补充/取消各自还有一条 `maxManual` 上限（默认各 500 条）。

上限、文件夹深度、默认含子树都只从 `scope_config.get_scope_limits()` 读 —— 运维页
改值立刻生效，这里不留任何写死的数字。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.logging import get_logger
from core.ports.library_lookup import LibraryAssetRef, LibraryAssetState, LibraryLookup
from modules.mixcut.errors import (
    MixcutFolderNotFound,
    MixcutManualConflict,
    MixcutManualLimitExceeded,
    MixcutManualOutOfScope,
    MixcutScopeTooLarge,
)
from modules.mixcut.frameworks import MixcutOrderSegment
from modules.mixcut.models import MixcutAsset, MixcutAssetTag, MixcutFolder
from modules.mixcut.scope_config import ScopeLimits, get_scope_limits

__all__ = [
    "PoolAsset",
    "SegmentPool",
    "SegmentPreview",
    "expand_folder_scope",
    "resolve_pool_preview",
    "resolve_pools",
    "validate_segment_ranges",
]

logger = get_logger(__name__)

#: 引用行的原始形态：代表引用 id、原片 id、所在目录。
_ReferenceRow = tuple[str, str, str]


@dataclass(frozen=True, slots=True)
class PoolAsset:
    """去重后的一个原片：代表引用 + 素材库元数据。"""

    library_asset_id: str
    reference_id: str
    ref: LibraryAssetRef
    #: 代表引用所在的目录（空串 = 未归档）；补充/取消选择器用它显示上下文
    folder_id: str = ""
    #: 代表引用的标签（原片的类别/标签是「引用的属性」，所以取代表引用那一行）
    tag_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class SegmentPool:
    segment_key: str
    category_id: str
    assets: tuple[PoolAsset, ...]

    @property
    def count(self) -> int:
        return len(self.assets)


@dataclass(frozen=True, slots=True)
class SegmentPreview:
    """一段的池子明细：给补充/取消选择器用，不参与建单。

    `candidates` 是硬边界内的全部原片（含软边界外的），`in_scope` 是落在软边界
    （文件夹 + 标签）内的原片，`pool` 是最终候选池（去掉取消、加上补充）。
    三者都是去重后的原片 id，前端据此决定每个原片能出现在哪个选择器里。
    """

    segment_key: str
    category_id: str
    candidates: tuple[PoolAsset, ...] = ()
    in_scope: frozenset[str] = field(default_factory=frozenset)
    pool: frozenset[str] = field(default_factory=frozenset)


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
    """工单级范围的前置校验：文件夹必须属于本单产品。

    手选例外（补充/取消）在解析池子时校验：它需要按原片查硬边界，早于产品/类别
    的解析去判断只会得出误导的结论（见 `_apply_manual`）。
    """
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
        assets = await _segment_assets(
            session,
            product_id=product_id,
            segment=segment,
            folder_scope=subtree_cache[key] if segment.folder_ids else None,
            lookup=lookup,
            limits=scope_limits,
        )
        if len(assets) > scope_limits.max_pool:
            hard = await _segment_assets(
                session,
                product_id=product_id,
                segment=segment.model_copy(
                    update={"folder_ids": [], "tag_ids": []}
                ),
                folder_scope=None,
                lookup=lookup,
                limits=scope_limits,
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


async def resolve_pool_preview(
    session: AsyncSession,
    *,
    product_id: str,
    segment: MixcutOrderSegment,
    lookup: LibraryLookup,
    limits: ScopeLimits | None = None,
) -> SegmentPreview:
    """解析单段的池子明细（补充/取消选择器的数据源）。

    与 `resolve_pools` 共用同一套规则：选择器里看到的「在范围内 / 可补充」与真正
    建单时的判定不会分叉。硬边界内的原片按代表引用排序返回，供调用方截断。
    """
    scope_limits = limits or get_scope_limits()
    subtree = await expand_folder_scope(
        session,
        product_id=product_id,
        folder_ids=segment.folder_ids,
        include_descendants=scope_limits.folder_include_descendants,
    )
    candidates = await _resolve_assets(
        session,
        product_id=product_id,
        segment=segment.model_copy(update={"folder_ids": [], "tag_ids": []}),
        folder_scope=None,
        lookup=lookup,
    )
    in_scope = await _resolve_assets(
        session,
        product_id=product_id,
        segment=segment,
        folder_scope=subtree if segment.folder_ids else None,
        lookup=lookup,
    )
    pool = await _apply_manual(
        session,
        product_id=product_id,
        segment=segment,
        base=in_scope,
        lookup=lookup,
        limits=scope_limits,
    )
    return SegmentPreview(
        segment_key=segment.key,
        category_id=segment.category_id,
        candidates=tuple(candidates),
        in_scope=frozenset(asset.library_asset_id for asset in in_scope),
        pool=frozenset(asset.library_asset_id for asset in pool),
    )


async def _segment_assets(
    session: AsyncSession,
    *,
    product_id: str,
    segment: MixcutOrderSegment,
    folder_scope: set[str] | None,
    lookup: LibraryLookup,
    limits: ScopeLimits,
) -> list[PoolAsset]:
    base = await _resolve_assets(
        session,
        product_id=product_id,
        segment=segment,
        folder_scope=folder_scope,
        lookup=lookup,
    )
    return await _apply_manual(
        session,
        product_id=product_id,
        segment=segment,
        base=base,
        lookup=lookup,
        limits=limits,
    )


async def _apply_manual(
    session: AsyncSession,
    *,
    product_id: str,
    segment: MixcutOrderSegment,
    base: Sequence[PoolAsset],
    lookup: LibraryLookup,
    limits: ScopeLimits,
) -> list[PoolAsset]:
    """叠加手选例外：先取消、再补充；冲突/超限/越界都直接拒绝并说明。

    取消按原片 id 生效（同一原片的多条引用一起消失）；补充同样按原片 id，代表引用
    取硬边界内 `(library_asset_id, created_at, id)` 的第一条，与普通池子一致。
    """
    include = list(dict.fromkeys(segment.include_asset_ids))
    exclude = list(dict.fromkeys(segment.exclude_asset_ids))
    for kind, ids in (("include", include), ("exclude", exclude)):
        if len(ids) > limits.max_manual:
            raise MixcutManualLimitExceeded(
                details={
                    "segment": segment.key,
                    "kind": kind,
                    "count": len(ids),
                    "maxManual": limits.max_manual,
                }
            )
    conflict = sorted(set(include) & set(exclude))
    if conflict:
        raise MixcutManualConflict(details={"segment": segment.key, "assetIds": conflict})

    excluded = set(exclude)
    kept = [asset for asset in base if asset.library_asset_id not in excluded]
    present = {asset.library_asset_id for asset in kept}
    missing = [asset_id for asset_id in include if asset_id not in present]
    if not missing:
        return kept

    additions, out_of_scope, unavailable = await _include_assets(
        session,
        product_id=product_id,
        segment=segment,
        asset_ids=missing,
        lookup=lookup,
    )
    if out_of_scope or unavailable:
        details: dict[str, object] = {"segment": segment.key, "productId": product_id}
        if out_of_scope:
            details["assetIds"] = out_of_scope
            details["reason"] = "补充的素材在当前产品与类别下没有任何引用"
        if unavailable:
            details["unavailableAssetIds"] = unavailable
            details["reason"] = "补充的素材已失效或不可读"
        raise MixcutManualOutOfScope(details=details)
    # 补充按用户勾选的顺序追加，结果可复现；同一原片已经在池子里的不会重复出现。
    return [*kept, *(additions[asset_id] for asset_id in missing)]


async def _include_assets(
    session: AsyncSession,
    *,
    product_id: str,
    segment: MixcutOrderSegment,
    asset_ids: Sequence[str],
    lookup: LibraryLookup,
) -> tuple[dict[str, PoolAsset], list[str], list[str]]:
    """按原片 id 在**硬边界**内找代表引用（忽略文件夹/标签）。

    返回 `(可用的原片, 硬边界内没有任何引用的, 有引用但原片已失效的)`。
    """
    rows = (
        await session.execute(
            _reference_stmt(
                product_id=product_id,
                # 补充只看硬边界：文件夹与标签都不参与（否则「补充」会被软边界拦住）
                segment=segment.model_copy(update={"folder_ids": [], "tag_ids": []}),
                folder_scope=None,
                library_asset_ids=list(asset_ids),
            )
        )
    ).all()
    representative = _representative(rows)
    assets = await _assets_from_rows(session, rows, lookup)
    available = {asset.library_asset_id: asset for asset in assets}
    out_of_scope = [asset_id for asset_id in asset_ids if asset_id not in representative]
    unavailable = [
        asset_id
        for asset_id in asset_ids
        if asset_id in representative and asset_id not in available
    ]
    return available, out_of_scope, unavailable


def _reference_stmt(
    *,
    product_id: str,
    segment: MixcutOrderSegment,
    folder_scope: set[str] | None,
    library_asset_ids: Sequence[str] | None = None,
) -> Select[str, str, str]:
    stmt = select(
        MixcutAsset.id, MixcutAsset.library_asset_id, MixcutAsset.folder_id
    ).where(
        MixcutAsset.product_id == product_id,
        MixcutAsset.category_id == segment.category_id,
    )
    if folder_scope is not None:
        stmt = stmt.where(MixcutAsset.folder_id.in_(sorted(folder_scope)))
    if library_asset_ids is not None:
        stmt = stmt.where(MixcutAsset.library_asset_id.in_(list(library_asset_ids)))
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


def _representative(rows: Sequence[_ReferenceRow]) -> dict[str, str]:
    picked: dict[str, str] = {}
    for reference_id, library_asset_id, _folder_id in rows:
        picked.setdefault(str(library_asset_id), str(reference_id))
    return picked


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
    return await _assets_from_rows(session, rows, lookup)


async def _assets_from_rows(
    session: AsyncSession,
    rows: Sequence[_ReferenceRow],
    lookup: LibraryLookup,
) -> list[PoolAsset]:
    """把引用行按原片去重成池子条目，并丢掉素材库侧已不可用的原片。"""
    representative = _representative(rows)
    if not representative:
        return []
    folder_of = {
        str(library_asset_id): str(folder_id)
        for reference_id, library_asset_id, folder_id in rows
        if representative.get(str(library_asset_id)) == str(reference_id)
    }
    tags_of = await _tags_of(session, list(representative.values()))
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
                folder_id=folder_of.get(library_asset_id, ""),
                tag_ids=tags_of.get(reference_id, ()),
            )
        )
    return assets


async def _tags_of(
    session: AsyncSession, reference_ids: Sequence[str]
) -> dict[str, tuple[str, ...]]:
    """代表引用的标签（按引用 id 关联）：选择器要显示标签上下文。"""
    if not reference_ids:
        return {}
    rows = (
        await session.execute(
            select(MixcutAssetTag.mixcut_asset_id, MixcutAssetTag.tag_id)
            .where(MixcutAssetTag.mixcut_asset_id.in_(list(reference_ids)))
            .order_by(MixcutAssetTag.mixcut_asset_id, MixcutAssetTag.tag_id)
        )
    ).all()
    grouped: dict[str, list[str]] = {}
    for reference_id, tag_id in rows:
        grouped.setdefault(str(reference_id), []).append(str(tag_id))
    return {key: tuple(value) for key, value in grouped.items()}