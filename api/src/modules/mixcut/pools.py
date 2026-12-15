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

from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import ColumnElement, Select, and_, distinct, false, func, not_, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.context import CurrentUser
from core.logging import get_logger
from core.ports.library_lookup import (
    LibraryAssetKind,
    LibraryAssetRef,
    LibraryAssetState,
    LibraryLookup,
)
from modules.mixcut.errors import (
    MixcutAssetUnreadable,
    MixcutFolderNotFound,
    MixcutManualConflict,
    MixcutManualLimitExceeded,
    MixcutManualOutOfScope,
    MixcutScopeTooLarge,
    MixcutTagCategoryMismatch,
)
from modules.mixcut.frameworks import MixcutOrderSegment
from modules.mixcut.models import (
    MixcutAsset,
    MixcutAssetProjection,
    MixcutAssetTag,
    MixcutFolder,
    MixcutTag,
)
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

    明细分成**两组互斥的窗口**，各自最多 `limit` 条、各自带总数与截断标记：

    - `scope_assets`：落在软边界（文件夹 + 标签）内的原片 —— 取消侧看这个；
    - `outside_assets`：硬边界内、软边界外的原片 —— 补充侧看这个。

    分开的理由是截断口径：两组按 `library_asset_id` 各自排序取前 N 条，大产品下
    范围外的素材再多，也挤不掉取消侧要取消的那几条（ticket 05 的 I1）。
    `candidate_count` 是最终候选池条数（范围内去掉取消，加上补进来的范围外原片）。
    """

    segment_key: str
    category_id: str
    scope_assets: tuple[PoolAsset, ...] = ()
    outside_assets: tuple[PoolAsset, ...] = ()
    #: 范围内原片总数（按原片去重，SQL 侧数，不把整段读进内存）
    scope_count: int = 0
    #: 范围外原片总数（硬边界减去范围）
    outside_count: int = 0
    #: 最终候选池条数
    candidate_count: int = 0
    scope_truncated: bool = False
    outside_truncated: bool = False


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

    wanted_tags = {tag_id for segment in segments for tag_id in segment.tag_ids}
    if wanted_tags:
        tag_categories = dict(
            (
                await session.execute(
                    select(MixcutTag.id, MixcutTag.category_id).where(
                        MixcutTag.id.in_(list(wanted_tags))
                    )
                )
            ).all()
        )
        for segment in segments:
            wrong = [
                tag_id
                for tag_id in segment.tag_ids
                if tag_categories.get(tag_id) != segment.category_id
            ]
            if wrong:
                raise MixcutTagCategoryMismatch(
                    details={
                        "segment": segment.key,
                        "categoryId": segment.category_id,
                        "tagIds": wrong,
                    }
                )


async def resolve_pools(
    session: AsyncSession,
    *,
    actor: CurrentUser,
    product_id: str,
    segments: Sequence[MixcutOrderSegment],
    lookup: LibraryLookup,
    limits: ScopeLimits | None = None,
) -> dict[str, SegmentPool]:
    """一次解析所有段（文件夹展开每个产品只查一遍）。

    候选池按操作者当前可读性收窄（ADR-0015）：只把 `actor` 可读的素材库原片
    计入池子；可读性判据只取一次 `readable_asset_id_query`，以子查询下推到 SQL
    （不对候选逐条查）。冻结策略下只在这里判定，提交 / 重试 / 重做 / worker 不复核。
    """
    scope_limits = limits or get_scope_limits()
    readable = await lookup.readable_asset_id_query(session, actor)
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
            actor=actor,
            product_id=product_id,
            segment=segment,
            folder_scope=subtree_cache[key] if segment.folder_ids else None,
            readable=readable,
            lookup=lookup,
            limits=scope_limits,
        )
        if len(assets) > scope_limits.max_pool:
            hard = await _segment_assets(
                session,
                actor=actor,
                product_id=product_id,
                segment=segment.model_copy(
                    update={"folder_ids": [], "tag_ids": []}
                ),
                folder_scope=None,
                readable=readable,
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
    actor: CurrentUser,
    product_id: str,
    segment: MixcutOrderSegment,
    lookup: LibraryLookup,
    limit: int,
    limits: ScopeLimits | None = None,
) -> SegmentPreview:
    """解析单段的池子明细（补充/取消选择器的数据源）。

    与 `resolve_pools` 共用同一套判定：手选例外的冲突/越界/上限照样在这里报，
    选择器里看到的「在范围内」「可补充」与真正建单时的结果不会分叉。
    解析范围同样按操作者可读性收窄（ADR-0015）：计数与两组明细都只含可读池。

    截断口径：范围内、范围外**各取前 `limit` 条**。曾经是先按硬边界全集排序再截断，
    大产品下取消侧要取消的那条会被范围外素材挤出窗口（看起来像「候选池是空的」），
    补充侧收窄目录/标签也不会改变拿到的条目。分组之后两侧互不影响。
    两侧的总数与候选数都在 SQL 侧数（`count(distinct library_asset_id)`），
    不再把整个池子读进内存再切。已知口径差：素材库侧已失效的原片仍算进总数
    （明细里会被跳过，候选池解析也不含它）——为了不再把整段读一遍，这里接受这点偏差。
    """
    scope_limits = limits or get_scope_limits()
    readable = await lookup.readable_asset_id_query(session, actor)
    subtree = await expand_folder_scope(
        session,
        product_id=product_id,
        folder_ids=segment.folder_ids,
        include_descendants=scope_limits.folder_include_descendants,
    )
    folder_scope = subtree if segment.folder_ids else None
    # 例外先校验：冲突/超限/补充越界/补充不可读都直接报，与建单同一入口（`_validated_manual`）。
    # 这里不传 `present`：预览没有「已在池子里」的基集，每条补充都要能进硬边界。
    manual = await _validated_manual(
        session,
        actor=actor,
        product_id=product_id,
        segment=segment,
        lookup=lookup,
        limits=scope_limits,
    )
    manual_ids = [*manual.include, *manual.exclude]
    manual_in_scope = await _scope_subset(
        session,
        product_id=product_id,
        segment=segment,
        folder_scope=folder_scope,
        library_asset_ids=manual_ids,
        readable=readable,
    )
    scope_count = await _count_assets(
        session,
        _reference_where(
            product_id=product_id,
            segment=segment,
            folder_scope=folder_scope,
            readable=readable,
        ),
    )
    outside_count = await _count_assets(
        session,
        _reference_where(
            product_id=product_id,
            segment=segment,
            folder_scope=folder_scope,
            outside_scope=True,
            readable=readable,
        ),
    )
    scope_assets, scope_truncated = await _bounded_assets(
        session,
        product_id=product_id,
        segment=segment,
        folder_scope=folder_scope,
        outside_scope=False,
        limit=limit,
        lookup=lookup,
        readable=readable,
    )
    outside_assets, outside_truncated = await _bounded_assets(
        session,
        product_id=product_id,
        segment=segment,
        folder_scope=folder_scope,
        outside_scope=True,
        limit=limit,
        lookup=lookup,
        readable=readable,
    )
    # 候选池 = 范围内 - 范围内被取消的 + 范围外补进来的（冲突/越界已在上面报过）
    excluded_in_scope = sum(1 for asset_id in manual.exclude if asset_id in manual_in_scope)
    included_outside = sum(
        1 for asset_id in manual.include if asset_id not in manual_in_scope
    )
    return SegmentPreview(
        segment_key=segment.key,
        category_id=segment.category_id,
        scope_assets=tuple(scope_assets),
        outside_assets=tuple(outside_assets),
        scope_count=scope_count,
        outside_count=outside_count,
        candidate_count=scope_count - excluded_in_scope + included_outside,
        scope_truncated=scope_truncated,
        outside_truncated=outside_truncated,
    )


async def _scope_subset(
    session: AsyncSession,
    *,
    product_id: str,
    segment: MixcutOrderSegment,
    folder_scope: set[str] | None,
    library_asset_ids: Sequence[str],
    readable: Select[Any] | None = None,
) -> set[str]:
    """给手选例外用的「其中哪些落在范围内」。

    入参只有勾选过的那几条（受 `maxManual` 限制，两侧合计最多 2×），规模有界。
    与计数同口径（`readable`）：不可读的取消项不算「在范围内」，避免候选数被扣两次。
    """
    if not library_asset_ids:
        return set()
    rows = await session.scalars(
        select(MixcutAsset.library_asset_id)
        .where(
            *_reference_where(
                product_id=product_id,
                segment=segment,
                folder_scope=folder_scope,
                library_asset_ids=library_asset_ids,
                readable=readable,
            )
        )
        .distinct()
    )
    return {str(library_asset_id) for library_asset_id in rows.all()}


async def _count_assets(
    session: AsyncSession, where: Sequence[ColumnElement[bool]]
) -> int:
    """按原片去重后的条数：只数不读，大库也不会把整段拉进内存。"""
    total = await session.scalar(
        select(func.count(distinct(MixcutAsset.library_asset_id))).where(*where)
    )
    return int(total or 0)


async def _bounded_assets(
    session: AsyncSession,
    *,
    product_id: str,
    segment: MixcutOrderSegment,
    folder_scope: set[str] | None,
    outside_scope: bool,
    limit: int,
    lookup: LibraryLookup,
    readable: Select[Any] | None = None,
) -> tuple[list[PoolAsset], bool]:
    """取一侧（范围内 / 范围外）的前 `limit` 个原片，附带是否被截断。

    先按原片 id 取前 `limit + 1` 个 id 再回查整行：截断发生在「原片」这一层，
    不会被同一原片的多条引用吃掉名额，也不依赖方言的 `DISTINCT ON`。
    """
    where = _reference_where(
        product_id=product_id,
        segment=segment,
        folder_scope=folder_scope,
        outside_scope=outside_scope,
        readable=readable,
    )
    ids = [
        str(library_asset_id)
        for library_asset_id in (
            await session.scalars(
                select(MixcutAsset.library_asset_id)
                .where(*where)
                .distinct()
                .order_by(MixcutAsset.library_asset_id)
                .limit(limit + 1)
            )
        ).all()
    ]
    truncated = len(ids) > limit
    if not ids:
        return [], False
    rows = (
        await session.execute(
            _reference_stmt(
                product_id=product_id,
                segment=segment,
                folder_scope=folder_scope,
                library_asset_ids=ids[:limit],
                outside_scope=outside_scope,
                readable=readable,
            )
        )
    ).all()
    return await _assets_from_rows(session, rows, lookup), truncated


async def _segment_assets(
    session: AsyncSession,
    *,
    actor: CurrentUser,
    product_id: str,
    segment: MixcutOrderSegment,
    folder_scope: set[str] | None,
    readable: Select[Any] | None,
    lookup: LibraryLookup,
    limits: ScopeLimits,
) -> list[PoolAsset]:
    base = await _resolve_assets(
        session,
        product_id=product_id,
        segment=segment,
        folder_scope=folder_scope,
        lookup=lookup,
        readable=readable,
    )
    return await _apply_manual(
        session,
        actor=actor,
        product_id=product_id,
        segment=segment,
        base=base,
        lookup=lookup,
        limits=limits,
    )


@dataclass(frozen=True, slots=True)
class _Manual:
    """校验通过的手选例外：去重后的 id，外加硬边界内取到的补充条目。"""

    include: tuple[str, ...]
    exclude: tuple[str, ...]
    #: 补充原片 -> 硬边界内的代表引用（只有真的需要补的才会有）
    additions: dict[str, PoolAsset] = field(default_factory=dict)


async def _apply_manual(
    session: AsyncSession,
    *,
    actor: CurrentUser,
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
    present = {asset.library_asset_id for asset in base}
    manual = await _validated_manual(
        session,
        actor=actor,
        product_id=product_id,
        segment=segment,
        lookup=lookup,
        limits=limits,
        present=present,
    )
    excluded = set(manual.exclude)
    kept = [asset for asset in base if asset.library_asset_id not in excluded]
    remaining = {asset.library_asset_id for asset in kept}
    missing = [asset_id for asset_id in manual.include if asset_id not in remaining]
    if not missing:
        return kept
    # 补充按用户勾选的顺序追加，结果可复现；同一原片已经在池子里的不会重复出现。
    return [*kept, *(manual.additions[asset_id] for asset_id in missing)]


async def _validated_manual(
    session: AsyncSession,
    *,
    actor: CurrentUser,
    product_id: str,
    segment: MixcutOrderSegment,
    lookup: LibraryLookup,
    limits: ScopeLimits,
    present: Collection[str] = (),
) -> _Manual:
    """校验并解析手选例外（建单与预览共用，避免两处判定各说各话）。

    `present` 是已经在基集里的原片 id：省掉一次「它们是否还在硬边界内」的查询。
    预览没有基集，传空即可 —— 每条补充都要能进硬边界，正是选择器要看到的结论。
    手动补充不可读的原片直接拒绝（400 `MixcutAssetUnreadable`，ADR-0015）；
    取消不校验可读性（不消费字节，只从池中移除）。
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

    missing = [asset_id for asset_id in include if asset_id not in present]
    if not missing:
        return _Manual(tuple(include), tuple(exclude))

    readable_ids = await lookup.readable_ids(session, actor, missing)
    unreadable = [asset_id for asset_id in missing if asset_id not in readable_ids]
    if unreadable:
        raise MixcutAssetUnreadable(details={"assetIds": unreadable[:20]})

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
            details["reason"] = "补充的素材在当前产品与类别下没有可用的素材"
        if unavailable:
            details["unavailableAssetIds"] = unavailable
            details["reason"] = "补充的素材已失效或不可读"
        raise MixcutManualOutOfScope(details=details)
    return _Manual(tuple(include), tuple(exclude), additions)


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


def _reference_where(
    *,
    product_id: str,
    segment: MixcutOrderSegment,
    folder_scope: set[str] | None,
    library_asset_ids: Sequence[str] | None = None,
    outside_scope: bool = False,
    readable: Select[Any] | None = None,
) -> list[ColumnElement[bool]]:
    """引用行的过滤条件（硬边界 + 软边界 + 可读性），两套查询共用一份定义。

    `outside_scope=True` 取**软边界的补集**：硬边界内、但不满足文件夹/标签
    条件的那些行。没有软边界时全部都在范围内，补集为空 —— 不能退化成「全部」。
    `readable` 是 `SELECT library_assets.id` 子查询（操作者可读的 active 原片）：
    过滤下推到 SQL，不对候选逐条查（ADR-0015）。
    """
    where: list[ColumnElement[bool]] = [
        MixcutAsset.product_id == product_id,
        MixcutAsset.category_id == segment.category_id,
        # 剪辑素材库只收视频：类型过滤放在 SQL 侧，计数、窗口名额与最终池子口径一致。
        # 只在组装时过滤的话，选择器里的总数会虚高，`limit` 窗口还会被非视频占位。
        # 投影表是本模块自己的类型快照，每条引用都有一行（回填迁移 + 写入路径 + observer）。
        MixcutAsset.library_asset_id.in_(
            select(MixcutAssetProjection.library_asset_id).where(
                MixcutAssetProjection.kind == LibraryAssetKind.VIDEO.value
            )
        ),
    ]
    if readable is not None:
        where.append(MixcutAsset.library_asset_id.in_(readable))
    if library_asset_ids is not None:
        where.append(MixcutAsset.library_asset_id.in_(list(library_asset_ids)))
    soft: list[ColumnElement[bool]] = []
    if folder_scope is not None:
        soft.append(MixcutAsset.folder_id.in_(sorted(folder_scope)))
    if segment.tag_ids:
        soft.append(
            MixcutAsset.id.in_(
                select(MixcutAssetTag.mixcut_asset_id).where(
                    MixcutAssetTag.tag_id.in_(list(dict.fromkeys(segment.tag_ids)))
                )
            )
        )
    if outside_scope:
        if soft:
            where.append(not_(and_(*soft)))
            # 同一原片可能一条引用在范围内、另一条在范围外；范围外这一侧必须
            # 排除「已经有范围内引用」的原片，否则它会同时出现在补充与取消两组，
            # eligibleCount 也会重复计数。
            in_scope_asset_ids = (
                select(MixcutAsset.library_asset_id)
                .where(
                    MixcutAsset.product_id == product_id,
                    MixcutAsset.category_id == segment.category_id,
                    *soft,
                )
                .distinct()
                .correlate(None)
            )
            where.append(MixcutAsset.library_asset_id.not_in(in_scope_asset_ids))
        else:
            where.append(false())
    else:
        where.extend(soft)
    return where


def _reference_stmt(
    *,
    product_id: str,
    segment: MixcutOrderSegment,
    folder_scope: set[str] | None,
    library_asset_ids: Sequence[str] | None = None,
    outside_scope: bool = False,
    readable: Select[Any] | None = None,
) -> Select[str, str, str]:
    return (
        select(
            MixcutAsset.id, MixcutAsset.library_asset_id, MixcutAsset.folder_id
        )
        .where(
            *_reference_where(
                product_id=product_id,
                segment=segment,
                folder_scope=folder_scope,
                library_asset_ids=library_asset_ids,
                outside_scope=outside_scope,
                readable=readable,
            )
        )
        .order_by(
            MixcutAsset.library_asset_id, MixcutAsset.created_at, MixcutAsset.id
        )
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
    readable: Select[Any] | None = None,
) -> list[PoolAsset]:
    rows = (
        await session.execute(
            _reference_stmt(
                product_id=product_id,
                segment=segment,
                folder_scope=folder_scope,
                readable=readable,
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
        # 剪辑素材库只接受视频；历史图片/音频/文本引用即使还在库里，也不能进候选池。
        if ref.kind != LibraryAssetKind.VIDEO:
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