"""剪辑素材库：引用素材库原片，维护混剪自己的产品、文件夹、类别与标签。"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import and_, case, delete, exists, func, or_, select, tuple_, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from core.config import get_settings
from core.context import CurrentUser
from core.exceptions import BadRequest
from core.logging import get_logger
from core.ports.library_lookup import (
    LibraryAssetKind,
    LibraryAssetRef,
    LibraryAssetState,
    LibraryLookup,
    get_library_lookup,
)
from core.response import Page, PageParams
from core.serving import Served
from db.base import utcnow
from db.session import get_session_factory
from modules.mixcut.errors import (
    MixcutAssetNotFound,
    MixcutAssetNotVideo,
    MixcutAssetUnreadable,
    MixcutCategoryNotFound,
    MixcutCategoryRequired,
    MixcutFolderDepthExceeded,
    MixcutFolderMoveInvalid,
    MixcutFolderNotFound,
    MixcutFrameworkForbidden,
    MixcutFrameworkNotFound,
    MixcutInvalidFramework,
    MixcutLocationInvalid,
    MixcutNameExists,
    MixcutProductNotFound,
    MixcutTagCategoryMismatch,
    MixcutTagNotFound,
    MixcutTaxonomyExists,
    MixcutTaxonomyInUse,
)
from modules.mixcut.frameworks import (
    MixcutFrameworkConfig,
    MixcutFrameworkOut,
    MixcutOrderConfig,
    load_framework_config,
    validate_segment_keys,
)
from modules.mixcut.models import (
    MixcutAsset,
    MixcutAssetProjection,
    MixcutAssetTag,
    MixcutCategory,
    MixcutFolder,
    MixcutFramework,
    MixcutOrder,
    MixcutProduct,
    MixcutTag,
)
from modules.mixcut.scene import enqueue_scene_job
from modules.mixcut.schema import (
    MixcutAssetOut,
    MixcutAssetsAddedOut,
    MixcutAssetsCopiedOut,
    MixcutAssetsMovedOut,
    MixcutAssetSummaryOut,
    MixcutBulkOut,
    MixcutCategoryOut,
    MixcutFolderCopyOut,
    MixcutFolderOut,
    MixcutProductOut,
    MixcutProductPreviewOut,
    MixcutReferencedIdsOut,
    MixcutTagOut,
    MixcutTaxonomyOut,
)
from modules.mixcut.scope_config import get_scope_limits

DEFAULT_CATEGORIES: tuple[tuple[str, str, int], ...] = (
    ("cat_front", "前段", 1),
    ("cat_mid", "中段", 2),
    ("cat_back", "后段", 3),
)


def _asset_scope_filters(
    *,
    product_id: str | None = None,
    folder_id: str | None = None,
    unassigned_product: bool = False,
    unfiled: bool = False,
    invalid: bool | None = None,
) -> list[ColumnElement[bool]]:
    """列表、类别计数、特殊卡计数共用的引用范围条件。"""
    filters: list[ColumnElement[bool]] = []
    if product_id:
        filters.append(MixcutAsset.product_id == product_id)
    if folder_id:
        filters.append(MixcutAsset.folder_id == folder_id)
    if unassigned_product:
        filters.append(MixcutAsset.product_id == "")
    if unfiled:
        filters.append(MixcutAsset.folder_id == "")
    if invalid is True:
        filters.append(
            or_(
                MixcutAssetProjection.library_asset_id.is_(None),
                MixcutAssetProjection.valid.is_(False),
            )
        )
    elif invalid is False:
        filters.append(MixcutAssetProjection.valid.is_(True))
    return filters


logger = get_logger(__name__)


async def bootstrap() -> None:
    """幂等补齐内置类别；用户改名/排序后不会被覆盖。"""
    factory = get_session_factory()
    async with factory() as session:
        await _ensure_default_categories(session)
        await session.commit()


async def seed_defaults(session: AsyncSession, _context: object) -> int:
    """`app seed --reset` 会清空元数据表；演示库仍需要三个默认类别。"""
    added = await _ensure_default_categories(session)
    await session.commit()
    return added


async def _ensure_default_categories(session: AsyncSession) -> int:
    existing = set(await session.scalars(select(MixcutCategory.id)))
    added = 0
    for category_id, name, sort_order in DEFAULT_CATEGORIES:
        if category_id in existing:
            continue
        session.add(MixcutCategory(id=category_id, name=name, sort_order=sort_order))
        added += 1
    return added


async def refresh_asset_projections(
    session: AsyncSession, lookup: LibraryLookup, asset_ids: Sequence[str]
) -> int:
    """把素材库最新元数据写进本地投影；调用方负责提交。"""
    wanted = [asset_id for asset_id in dict.fromkeys(asset_ids) if asset_id]
    if not wanted:
        return 0
    refs = await lookup.get_many(session, wanted)
    existing = {
        row.library_asset_id: row
        for row in (
            await session.scalars(
                select(MixcutAssetProjection).where(
                    MixcutAssetProjection.library_asset_id.in_(wanted)
                )
            )
        ).all()
    }
    synced_at = utcnow()
    for asset_id in wanted:
        row = existing.get(asset_id)
        if row is None:
            row = MixcutAssetProjection(
                library_asset_id=asset_id,
                name="素材已失效",
                kind="video",
                has_audio=False,
                has_cover=False,
                valid=False,
                library_state="",
                synced_at=synced_at,
            )
            session.add(row)
        ref = refs.get(asset_id)
        row.synced_at = synced_at
        if ref is None:
            row.valid = False
            row.library_state = "missing"
            continue
        row.name = ref.name
        row.kind = ref.kind.value
        row.duration_sec = ref.duration_ms / 1000 if ref.duration_ms else None
        row.width = ref.width or None
        row.height = ref.height or None
        row.has_audio = ref.has_audio
        row.has_cover = bool(ref.cover_key)
        row.valid = ref.state != LibraryAssetState.TRASH
        row.library_state = ref.state.value
    return len(wanted)


def _check_cut_max_duration(
    config: MixcutFrameworkConfig | MixcutOrderConfig,
) -> None:
    """配方/工单里的成片时长上限不能超过运维全局上限。

    运维那个键（`MIXCUT_CUT_MAX_DURATION_SEC`）是**护栏**，不是默认值：
    工单级参数的作用是让这一单更短（贴合平台要求），不是绕过护栏。
    要更长得由运维在 OPS 调全局。

    越界就报错，别静默收紧 —— 静默收紧会让人以为自己设的 90 秒生效了。
    """
    override = config.limits.cut_max_duration_sec
    if override is None:
        return
    global_limit = float(get_scope_limits().cut_max_duration_sec)
    if override > global_limit:
        raise BadRequest(
            "成片时长上限不能超过运维全局上限",
            details={
                "reason": (
                    f"这一单要 {override:g} 秒，运维全局上限是 {global_limit:g} 秒"
                ),
                "cutMaxDurationSec": override,
                "globalCutMaxDurationSec": global_limit,
            },
        )


async def validate_framework_config(
    session: AsyncSession,
    config: MixcutFrameworkConfig | MixcutOrderConfig,
) -> None:
    """v2 配方校验：段 key 唯一、类别存在、标签存在、成片时长上限不越界。

    产品/文件夹/手动素材都不在框架里 —— 它们在工单上（产品必选、文件夹属于本单
    产品、补充/取消按原片落在硬边界内），所以这里只认类别与标签这两张全站词表。

    时长上限也在这里校验：框架保存与下单走的是同一个入口，闸只有一道。
    """
    try:
        validate_segment_keys(config.segments)
    except ValueError as exc:
        raise MixcutInvalidFramework(details={"reason": str(exc)}) from exc

    categories = set(await session.scalars(select(MixcutCategory.id)))
    tag_categories = dict(
        (await session.execute(select(MixcutTag.id, MixcutTag.category_id))).all()
    )
    for segment in config.segments:
        if segment.category_id not in categories:
            raise MixcutInvalidFramework(
                details={"segment": segment.key, "categoryId": segment.category_id}
            )
        missing_tags = [tag_id for tag_id in segment.tag_ids if tag_id not in tag_categories]
        if missing_tags:
            raise MixcutInvalidFramework(details={"segment": segment.key, "tagIds": missing_tags})
        wrong_tags = [
            tag_id
            for tag_id in segment.tag_ids
            if tag_categories[tag_id] != segment.category_id
        ]
        if wrong_tags:
            raise MixcutInvalidFramework(
                details={
                    "segment": segment.key,
                    "categoryId": segment.category_id,
                    "tagIds": wrong_tags,
                }
            )

    _check_cut_max_duration(config)


class MixcutAssetService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.lookup = get_library_lookup()
        self.settings = get_settings()

    async def taxonomy(
        self,
        *,
        product_id: str | None = None,
        folder_id: str | None = None,
        unassigned_product: bool = False,
        unfiled: bool = False,
        invalid: bool | None = None,
    ) -> MixcutTaxonomyOut:
        """类别与标签；计数跟当前范围走，和列表点进去看到的条数一致。"""
        filters = _asset_scope_filters(
            product_id=product_id,
            folder_id=folder_id,
            unassigned_product=unassigned_product,
            unfiled=unfiled,
            invalid=invalid,
        )
        category_rows = (
            await self.session.execute(
                select(MixcutAsset.category_id, func.count())
                .select_from(MixcutAsset)
                .outerjoin(
                    MixcutAssetProjection,
                    MixcutAssetProjection.library_asset_id == MixcutAsset.library_asset_id,
                )
                .where(*filters)
                .group_by(MixcutAsset.category_id)
            )
        ).all()
        category_counts: dict[str, int] = {
            str(category): int(count)
            for category, count in category_rows
            # 未分类（category_id 为 NULL）单独作为 unclassified 维度返回
            if category is not None
        }
        unclassified = int(
            await self.session.scalar(
                select(func.count())
                .select_from(MixcutAsset)
                .outerjoin(
                    MixcutAssetProjection,
                    MixcutAssetProjection.library_asset_id == MixcutAsset.library_asset_id,
                )
                .where(*filters, MixcutAsset.category_id.is_(None))
            )
            or 0
        )
        tag_rows = (
            await self.session.execute(
                select(MixcutAssetTag.tag_id, func.count())
                .select_from(MixcutAssetTag)
                .join(MixcutAsset, MixcutAsset.id == MixcutAssetTag.mixcut_asset_id)
                .outerjoin(
                    MixcutAssetProjection,
                    MixcutAssetProjection.library_asset_id == MixcutAsset.library_asset_id,
                )
                .where(*filters)
                .group_by(MixcutAssetTag.tag_id)
            )
        ).all()
        tag_counts: dict[str, int] = {str(tag): int(count) for tag, count in tag_rows}
        category_frameworks: dict[str, int] = {}
        tag_frameworks: dict[str, int] = {}
        for config in (await self.session.scalars(select(MixcutFramework.config))).all():
            for segment in (config or {}).get("segments", []):
                category_id = str(segment.get("category_id") or segment.get("categoryId") or "")
                if category_id:
                    category_frameworks[category_id] = category_frameworks.get(category_id, 0) + 1
                for tag_id in segment.get("tag_ids") or segment.get("tagIds") or []:
                    key = str(tag_id)
                    tag_frameworks[key] = tag_frameworks.get(key, 0) + 1
        categories = (
            await self.session.scalars(
                select(MixcutCategory).order_by(MixcutCategory.sort_order, MixcutCategory.name)
            )
        ).all()
        tags = (
            await self.session.scalars(
                select(MixcutTag).order_by(MixcutTag.sort_order, MixcutTag.name)
            )
        ).all()
        return MixcutTaxonomyOut(
            categories=[
                MixcutCategoryOut(
                    id=row.id,
                    name=row.name,
                    sort_order=row.sort_order,
                    asset_count=int(category_counts.get(row.id, 0)),
                    framework_count=category_frameworks.get(row.id, 0),
                )
                for row in categories
            ],
            tags=[
                MixcutTagOut(
                    id=row.id,
                    category_id=row.category_id,
                    name=row.name,
                    sort_order=row.sort_order,
                    asset_count=int(tag_counts.get(row.id, 0)),
                    framework_count=tag_frameworks.get(row.id, 0),
                )
                for row in tags
            ],
            unclassified=unclassified,
        )

    async def asset_summary(self) -> MixcutAssetSummaryOut:
        """产品墙特殊卡的计数；有效引用与「失效」分开。"""
        valid = MixcutAssetProjection.valid.is_(True)
        invalid = or_(
            MixcutAssetProjection.library_asset_id.is_(None),
            MixcutAssetProjection.valid.is_(False),
        )

        async def count(*conditions: ColumnElement[bool]) -> int:
            stmt = (
                select(func.count())
                .select_from(MixcutAsset)
                .outerjoin(
                    MixcutAssetProjection,
                    MixcutAssetProjection.library_asset_id == MixcutAsset.library_asset_id,
                )
                .where(*conditions)
            )
            return int(await self.session.scalar(stmt) or 0)

        return MixcutAssetSummaryOut(
            all_references=await count(valid),
            unassigned=await count(MixcutAsset.product_id == "", valid),
            unfiled=await count(MixcutAsset.folder_id == "", valid),
            unclassified=await count(MixcutAsset.category_id.is_(None), valid),
            invalid=await count(invalid),
        )

    # 引用元数据全站共享（2026-12-05 决策），原片媒体走混剪专用读取通道（2026-12-17
    # 决策）：有 mixcut:asset:read 即可看名称、时长、封面与派生视频流，不按资产库
    # 逐资产 ACL 收窄；从素材库添加新原片仍按 add_assets 的可读性校验。
    async def list_assets(
        self,
        *,
        product_id: str | None,
        folder_id: str | None,
        unassigned_product: bool,
        unfiled: bool,
        library_asset_id: str | None,
        category_id: str | None,
        tag_ids: Sequence[str],
        keyword: str | None,
        invalid: bool | None,
        unclassified: bool = False,
        sort: str = "-createdAt",
        params: PageParams,
    ) -> Page[MixcutAssetOut]:
        stmt = (
            select(MixcutAsset, MixcutAssetProjection)
            .outerjoin(
                MixcutAssetProjection,
                MixcutAssetProjection.library_asset_id == MixcutAsset.library_asset_id,
            )
            .where(
                *_asset_scope_filters(
                    product_id=product_id,
                    folder_id=folder_id,
                    unassigned_product=unassigned_product,
                    unfiled=unfiled,
                    invalid=invalid,
                )
            )
        )
        if library_asset_id:
            stmt = stmt.where(MixcutAsset.library_asset_id == library_asset_id)
        if unclassified:
            # 未分类是独立维度：`categoryId` 这时不该同时传，传了也以未分类为准。
            stmt = stmt.where(MixcutAsset.category_id.is_(None))
        elif category_id:
            stmt = stmt.where(MixcutAsset.category_id == category_id)
        if tag_ids:
            tagged = select(MixcutAssetTag.mixcut_asset_id).where(
                MixcutAssetTag.tag_id.in_(list(tag_ids))
            )
            stmt = stmt.where(MixcutAsset.id.in_(tagged))
        needle = (keyword or "").strip().casefold()
        if needle:
            stmt = stmt.where(func.lower(MixcutAssetProjection.name).like(f"%{needle}%"))

        total = int(
            await self.session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        )
        # 四个分支的排序项数量与类型都不同（有的带 case、有的带 func.lower），
        # 不显式标注的话 mypy 会按第一个分支推断成二元组，后面两个分支直接报错。
        ordering: tuple[Any, ...]
        if sort == "createdAt":
            ordering = (MixcutAsset.created_at.asc(), MixcutAsset.id)
        elif sort == "name":
            ordering = (
                func.lower(MixcutAssetProjection.name).asc(),
                MixcutAsset.created_at.desc(),
                MixcutAsset.id,
            )
        elif sort == "duration":
            ordering = (
                case(
                    (MixcutAssetProjection.duration_sec.is_(None), 1),
                    else_=0,
                ),
                MixcutAssetProjection.duration_sec.desc(),
                MixcutAsset.created_at.desc(),
                MixcutAsset.id,
            )
        else:
            ordering = (MixcutAsset.created_at.desc(), MixcutAsset.id)
        rows = (
            await self.session.execute(
                stmt.order_by(*ordering)
                .offset(params.offset)
                .limit(params.limit)
            )
        ).all()

        reference_ids = [row.id for row, _ in rows]
        tag_rows = (
            await self.session.execute(
                select(MixcutAssetTag.mixcut_asset_id, MixcutAssetTag.tag_id).where(
                    MixcutAssetTag.mixcut_asset_id.in_(reference_ids)
                )
            )
        ).all()
        tags_by_reference: dict[str, list[str]] = {}
        for reference_id, tag_id in tag_rows:
            tags_by_reference.setdefault(reference_id, []).append(tag_id)

        items = [
            self._to_out(
                row,
                projection,
                tag_ids=tags_by_reference.get(row.id, []),
            )
            for row, projection in rows
        ]
        return Page.create(items, total, params)

    async def asset_detail(self, reference_id: str) -> MixcutAssetOut:
        row = await self.session.get(MixcutAsset, reference_id)
        if row is None:
            raise MixcutAssetNotFound()
        projection = await self.session.get(MixcutAssetProjection, row.library_asset_id)
        tag_ids = list(
            await self.session.scalars(
                select(MixcutAssetTag.tag_id).where(MixcutAssetTag.mixcut_asset_id == row.id)
            )
        )
        if projection is None:
            ref = (await self.lookup.get_many(self.session, [row.library_asset_id])).get(
                row.library_asset_id
            )
            return self._to_out_live(row, ref=ref, tag_ids=tag_ids)
        return self._to_out(row, projection, tag_ids=tag_ids)

    async def asset_stream(self, reference_id: str, actor: CurrentUser) -> Served:
        """混剪引用素材的浏览器兼容视频流。

        先按**引用 id** 找到混剪素材库里的那一行，再把其原片 id 交给资产库端口；
        这样只有进入混剪素材库的原片能被这条通道读到，直接传资产库 id 查不到。
        """
        row = await self.session.get(MixcutAsset, reference_id)
        if row is None:
            raise MixcutAssetNotFound()
        return await self.lookup.referenced_stream(self.session, row.library_asset_id, actor)

    async def asset_thumbnail(self, reference_id: str) -> Served:
        row = await self.session.get(MixcutAsset, reference_id)
        if row is None:
            raise MixcutAssetNotFound()
        return await self.lookup.referenced_thumbnail(self.session, row.library_asset_id)

    async def referenced_library_ids(
        self, product_id: str = "", folder_id: str = ""
    ) -> MixcutReferencedIdsOut:
        """某个目标位置已经引用过的原片 id（去重、按 id 升序；不分页）。

        位置按**精确** product+folder 匹配：空串分别是「未归属产品 / 未归档」
        的哨兵，与 `MixcutAsset` 的存法一致。不同位置可以各自引用同一原片，
        所以这里不能跨位置合并，也不做「全库唯一」的推断。
        """
        rows = await self.session.scalars(
            select(MixcutAsset.library_asset_id)
            .where(
                MixcutAsset.product_id == product_id,
                MixcutAsset.folder_id == folder_id,
            )
            .distinct()
            .order_by(MixcutAsset.library_asset_id)
        )
        ids = list(rows)
        return MixcutReferencedIdsOut(library_asset_ids=ids, total=len(ids))

    async def add_assets(
        self,
        actor: CurrentUser,
        *,
        library_asset_ids: Sequence[str],
        category_id: str | None,
        tag_ids: Sequence[str],
        product_id: str = "",
        folder_id: str = "",
    ) -> MixcutAssetsAddedOut:
        requested = [item for item in library_asset_ids if item]
        wanted = list(dict.fromkeys(requested))
        if not wanted:
            return MixcutAssetsAddedOut(added=0, skipped=0)

        # 空串等同「不传」：老前端把下拉的空值直接抄进请求体，不能因此写出
        # `category_id = ''`（那是一条非法类别，而不是未分类）。
        category_id = (category_id or "").strip() or None
        # 不传类别 = 暂不分类：未分类素材不能带标签（标签是类别下的二级词表）。
        if category_id:
            await self._require_category(category_id)
        await self._require_tags(category_id, tag_ids)
        await self._require_location(product_id, folder_id)

        readable = await self.lookup.readable_ids(self.session, actor, wanted)
        missing = [asset_id for asset_id in wanted if asset_id not in readable]
        if missing:
            raise MixcutAssetUnreadable(details={"assetIds": missing[:20]})

        refs = await self.lookup.get_many(self.session, wanted)
        not_video = [
            asset_id
            for asset_id in wanted
            if (ref := refs.get(asset_id)) is not None
            and ref.kind != LibraryAssetKind.VIDEO
        ]
        if not_video:
            raise MixcutAssetNotVideo(details={"assetIds": not_video[:20]})

        # 同一产品+同一文件夹内同一原片唯一：请求内重复、以及目标位置已存在的都算跳过。
        existing = await self._library_ids_at(product_id, folder_id, wanted)
        added = 0
        added_ids: list[str] = []
        for asset_id in wanted:
            if asset_id in existing:
                continue
            row = MixcutAsset(
                library_asset_id=asset_id,
                product_id=product_id,
                folder_id=folder_id,
                category_id=category_id,
                created_by=actor.id,
            )
            self.session.add(row)
            await self.session.flush()
            for tag_id in dict.fromkeys(tag_ids):
                self.session.add(MixcutAssetTag(mixcut_asset_id=row.id, tag_id=tag_id))
            existing.add(asset_id)
            added_ids.append(asset_id)
            added += 1
        await self.session.flush()
        await refresh_asset_projections(self.session, self.lookup, wanted)
        await self.session.commit()
        # 入队失败不影响「已加入剪辑库」：检测只是入点优化的前置，缺了回退 start=0。
        for asset_id in added_ids:
            ref = refs.get(asset_id)
            if (
                ref is None
                or ref.kind != LibraryAssetKind.VIDEO
                or not ref.duration_ms
            ):
                continue
            try:
                await enqueue_scene_job(asset_id, ref.duration_ms / 1000)
            except Exception:  # noqa: BLE001 - 队列故障不该回滚已完成的加入
                logger.warning("镜头边界 job 入队失败 asset=%s", asset_id, exc_info=True)
        return MixcutAssetsAddedOut(added=added, skipped=len(requested) - added)

    async def patch_asset(
        self,
        reference_id: str,
        *,
        category_id: str | None,
        tag_ids: Sequence[str] | None,
    ) -> MixcutAssetOut:
        row = await self.session.get(MixcutAsset, reference_id)
        if row is None:
            raise MixcutAssetNotFound()
        touched = False
        if category_id is not None:
            await self._require_category(category_id)
            if category_id != row.category_id:
                # 标签是类别下的二级词表：换类别后旧标签不再适用，直接清空。
                await self.session.execute(
                    delete(MixcutAssetTag).where(
                        MixcutAssetTag.mixcut_asset_id == row.id
                    )
                )
                row.category_id = category_id
                touched = True
        if tag_ids is not None:
            await self._require_tags(row.category_id, tag_ids)
            current = set(
                await self.session.scalars(
                    select(MixcutAssetTag.tag_id).where(
                        MixcutAssetTag.mixcut_asset_id == row.id
                    )
                )
            )
            desired = set(tag_ids)
            if current != desired:
                await self.session.execute(
                    delete(MixcutAssetTag).where(MixcutAssetTag.mixcut_asset_id == row.id)
                )
                for tag_id in dict.fromkeys(tag_ids):
                    self.session.add(MixcutAssetTag(mixcut_asset_id=row.id, tag_id=tag_id))
                touched = True
        if touched:
            # 分类状态变了：版本 +1，让「发起时快照」的 AI 建议在应用时能被判为过期。
            row.classification_version += 1
        await self.session.commit()

        current_tags = list(
            await self.session.scalars(
                select(MixcutAssetTag.tag_id).where(MixcutAssetTag.mixcut_asset_id == row.id)
            )
        )
        projection = await self.session.get(MixcutAssetProjection, row.library_asset_id)
        if projection is None:
            ref = (await self.lookup.get_many(self.session, [row.library_asset_id])).get(
                row.library_asset_id
            )
            return self._to_out_live(row, ref=ref, tag_ids=current_tags)
        return self._to_out(row, projection, tag_ids=current_tags)

    async def remove_asset(self, reference_id: str) -> None:
        row = await self.session.get(MixcutAsset, reference_id)
        if row is None:
            raise MixcutAssetNotFound()
        # 先锁投影行再删引用：让「删最后一条引用 → 清孤儿投影」串行化（见 helper 注释）。
        await self._lock_projection_rows([row.library_asset_id])
        await self.session.execute(
            delete(MixcutAssetTag).where(MixcutAssetTag.mixcut_asset_id == row.id)
        )
        await self.session.delete(row)
        await self.session.flush()
        # 投影按原片维护：只有最后一条引用消失时才清理。
        await self._drop_orphan_projections([row.library_asset_id])
        await self.session.commit()

    async def copy_assets(
        self,
        actor: CurrentUser,
        *,
        reference_ids: Sequence[str],
        product_id: str,
        folder_id: str,
    ) -> MixcutAssetsCopiedOut:
        """复制成**新的引用**：克隆类别与标签，产品/文件夹取目标位置，不复制字节。

        目标位置已有同一原片时跳过（不产出一条重复卡片），由界面提示跳过了几条。
        """
        rows = await self._require_references(reference_ids)
        await self._require_location(product_id, folder_id)
        if not rows:
            return MixcutAssetsCopiedOut(copied=0, skipped=0)

        tags_by_reference = await self._tags_by_reference([row.id for row in rows])
        existing = await self._library_ids_at(
            product_id, folder_id, [row.library_asset_id for row in rows]
        )
        copied = 0
        skipped = 0
        for row in sorted(rows, key=lambda item: (item.created_at, item.id)):
            if row.library_asset_id in existing:
                skipped += 1
                continue
            new_row = MixcutAsset(
                library_asset_id=row.library_asset_id,
                product_id=product_id,
                folder_id=folder_id,
                category_id=row.category_id,
                created_by=actor.id,
            )
            self.session.add(new_row)
            await self.session.flush()
            for tag_id in tags_by_reference.get(row.id, []):
                self.session.add(MixcutAssetTag(mixcut_asset_id=new_row.id, tag_id=tag_id))
            existing.add(row.library_asset_id)
            copied += 1
        await self.session.flush()
        await refresh_asset_projections(
            self.session, self.lookup, [row.library_asset_id for row in rows]
        )
        await self.session.commit()
        return MixcutAssetsCopiedOut(copied=copied, skipped=skipped)

    async def move_assets(
        self,
        *,
        reference_ids: Sequence[str],
        product_id: str,
        folder_id: str,
    ) -> MixcutAssetsMovedOut:
        """把引用移到目标位置；目标位置已有同一原片的那条**留在原地**并计入跳过。

        拖拽只在当前产品内，但接口本身允许跨产品：剪贴板的剪切/粘贴要靠它，
        跨产品时文件夹由调用方显式给出（空串 = 未归档）。
        """
        rows = await self._require_references(reference_ids)
        await self._require_location(product_id, folder_id)
        moved, skipped = await self._relocate(rows, lambda _row: (product_id, folder_id))
        await self.session.commit()
        return MixcutAssetsMovedOut(moved=moved, skipped=skipped)

    async def copy_folder(
        self,
        actor: CurrentUser,
        folder_id: str,
        *,
        product_id: str = "",
        parent_id: str = "",
        name: str | None = None,
    ) -> MixcutFolderCopyOut:
        """复制目录结构与其中的引用：新目录里的引用是**新的引用 id**。

        目标产品为空 = 同产品复制（剪贴板粘到当前产品）；非空 = 跨产品复制。
        目标父级与根目录同名时自动加「（副本）」，避免复制到同一父级直接撞名。
        """
        source = await self.session.get(MixcutFolder, folder_id)
        if source is None:
            raise MixcutFolderNotFound()
        target_product_id = product_id or source.product_id
        await self._require_product(target_product_id)
        depths = await self._folder_depths(target_product_id)
        if parent_id and parent_id not in depths:
            raise MixcutFolderNotFound()
        # 目标父目录在 source 的子树里 → 复制会造出一个套住自己的目录树。
        if source.id in await self._folder_ancestors(parent_id):
            raise MixcutFolderMoveInvalid(details={"reason": "不能复制到自己的子目录"})
        new_depth = (depths[parent_id] + 1) if parent_id else 1
        height = await self._folder_subtree_height(source.product_id, source.id)
        limit = get_scope_limits().folder_max_depth
        if new_depth + height > limit:
            raise MixcutFolderDepthExceeded(
                details={"depth": new_depth + height, "maxDepth": limit}
            )

        source_rows = (
            await self.session.execute(
                select(
                    MixcutFolder.id,
                    MixcutFolder.parent_id,
                    MixcutFolder.name,
                    MixcutFolder.sort_order,
                ).where(MixcutFolder.product_id == source.product_id)
            )
        ).all()
        children: dict[str, list[str]] = {}
        meta: dict[str, tuple[str, int]] = {}
        for child_id, child_parent, child_name, child_sort in source_rows:
            children.setdefault(str(child_parent or ""), []).append(str(child_id))
            meta[str(child_id)] = (str(child_name), int(child_sort))
        for siblings in children.values():
            siblings.sort(key=lambda item: (meta[item][1], meta[item][0], item))

        root_name = await self._unique_copy_folder_name(
            target_product_id, parent_id, name or source.name
        )
        new_root = MixcutFolder(
            product_id=target_product_id,
            parent_id=parent_id,
            name=root_name,
            sort_order=source.sort_order,
        )
        self.session.add(new_root)
        await self.session.flush()
        folder_map: dict[str, str] = {source.id: new_root.id}
        frontier = [source.id]
        while frontier:
            next_frontier: list[str] = []
            for current in frontier:
                for child in children.get(current, []):
                    if child in folder_map:
                        continue
                    child_name, child_sort = meta[child]
                    created = MixcutFolder(
                        product_id=target_product_id,
                        parent_id=folder_map[current],
                        name=child_name,
                        sort_order=child_sort,
                    )
                    self.session.add(created)
                    await self.session.flush()
                    folder_map[child] = created.id
                    next_frontier.append(child)
            frontier = next_frontier

        references = (
            await self.session.scalars(
                select(MixcutAsset)
                .where(MixcutAsset.folder_id.in_(list(folder_map)))
                .order_by(MixcutAsset.created_at, MixcutAsset.id)
            )
        ).all()
        tags_by_reference = await self._tags_by_reference([row.id for row in references])
        copied_assets = 0
        skipped = 0
        seen: dict[str, set[str]] = {}
        for row in references:
            new_folder_id = folder_map[row.folder_id]
            placed = seen.setdefault(new_folder_id, set())
            if row.library_asset_id in placed:
                skipped += 1
                continue
            new_row = MixcutAsset(
                library_asset_id=row.library_asset_id,
                product_id=target_product_id,
                folder_id=new_folder_id,
                category_id=row.category_id,
                created_by=actor.id,
            )
            self.session.add(new_row)
            await self.session.flush()
            for tag_id in tags_by_reference.get(row.id, []):
                self.session.add(MixcutAssetTag(mixcut_asset_id=new_row.id, tag_id=tag_id))
            placed.add(row.library_asset_id)
            copied_assets += 1
        await self.session.flush()
        await refresh_asset_projections(
            self.session, self.lookup, [row.library_asset_id for row in references]
        )
        await self.session.commit()
        return MixcutFolderCopyOut(
            folder=self._folder_out(new_root, asset_count=len(seen.get(new_root.id, ()))),
            copied_folders=len(folder_map),
            copied_assets=copied_assets,
            skipped=skipped,
        )

    async def create_category(self, *, name: str, sort_order: int) -> MixcutCategoryOut:
        if await self.session.scalar(select(MixcutCategory.id).where(MixcutCategory.name == name)):
            raise MixcutTaxonomyExists()
        row = MixcutCategory(name=name, sort_order=sort_order)
        self.session.add(row)
        await self.session.commit()
        return MixcutCategoryOut(id=row.id, name=row.name, sort_order=row.sort_order, asset_count=0)

    async def update_category(
        self, category_id: str, *, name: str | None, sort_order: int | None
    ) -> MixcutCategoryOut:
        row = await self.session.get(MixcutCategory, category_id)
        if row is None:
            raise MixcutCategoryNotFound()
        if name is not None and name != row.name:
            if await self.session.scalar(
                select(MixcutCategory.id).where(MixcutCategory.name == name)
            ):
                raise MixcutTaxonomyExists()
            row.name = name
        if sort_order is not None:
            row.sort_order = sort_order
        await self.session.commit()
        count = int(
            await self.session.scalar(
                select(func.count()).where(MixcutAsset.category_id == category_id)
            )
            or 0
        )
        return MixcutCategoryOut(
            id=row.id,
            name=row.name,
            sort_order=row.sort_order,
            asset_count=count,
            framework_count=await self._framework_usage(category_id=category_id),
        )

    async def delete_category(self, category_id: str) -> None:
        row = await self.session.get(MixcutCategory, category_id)
        if row is None:
            raise MixcutCategoryNotFound()
        count = int(
            await self.session.scalar(
                select(func.count()).where(MixcutAsset.category_id == category_id)
            )
            or 0
        )
        framework_count = await self._framework_usage(category_id=category_id)
        tag_count = int(
            await self.session.scalar(
                select(func.count()).where(MixcutTag.category_id == category_id)
            )
            or 0
        )
        if count or framework_count or tag_count:
            raise MixcutTaxonomyInUse(
                details={
                    "assetCount": count,
                    "frameworkCount": framework_count,
                    "tagCount": tag_count,
                }
            )
        await self.session.delete(row)
        await self.session.commit()

    async def create_tag(
        self, *, category_id: str, name: str, sort_order: int
    ) -> MixcutTagOut:
        await self._require_category(category_id)
        if await self.session.scalar(
            select(MixcutTag.id).where(
                MixcutTag.category_id == category_id, MixcutTag.name == name
            )
        ):
            raise MixcutTaxonomyExists()
        row = MixcutTag(category_id=category_id, name=name, sort_order=sort_order)
        self.session.add(row)
        await self.session.commit()
        return MixcutTagOut(
            id=row.id,
            category_id=row.category_id,
            name=row.name,
            sort_order=row.sort_order,
            asset_count=0,
        )

    async def update_tag(
        self, tag_id: str, *, name: str | None, sort_order: int | None
    ) -> MixcutTagOut:
        row = await self.session.get(MixcutTag, tag_id)
        if row is None:
            raise MixcutTagNotFound()
        if name is not None and name != row.name:
            if await self.session.scalar(
                select(MixcutTag.id).where(
                    MixcutTag.category_id == row.category_id, MixcutTag.name == name
                )
            ):
                raise MixcutTaxonomyExists()
            row.name = name
        if sort_order is not None:
            row.sort_order = sort_order
        await self.session.commit()
        count = int(
            await self.session.scalar(select(func.count()).where(MixcutAssetTag.tag_id == tag_id))
            or 0
        )
        return MixcutTagOut(
            id=row.id,
            category_id=row.category_id,
            name=row.name,
            sort_order=row.sort_order,
            asset_count=count,
            framework_count=await self._framework_usage(tag_id=tag_id),
        )

    async def delete_tag(self, tag_id: str) -> None:
        row = await self.session.get(MixcutTag, tag_id)
        if row is None:
            raise MixcutTagNotFound()
        framework_count = await self._framework_usage(tag_id=tag_id)
        if framework_count:
            raise MixcutTaxonomyInUse(
                details={"assetCount": 0, "frameworkCount": framework_count}
            )
        await self.session.execute(delete(MixcutAssetTag).where(MixcutAssetTag.tag_id == tag_id))
        await self.session.delete(row)
        await self.session.commit()

    async def bulk_assets(
        self,
        reference_ids: Sequence[str],
        *,
        action: str,
        category_id: str | None,
        tag_ids: Sequence[str],
        product_id: str | None = None,
        folder_id: str | None = None,
    ) -> MixcutBulkOut:
        ids = list(dict.fromkeys(item for item in reference_ids if item))
        # 有任何一个 id 不存在就整批 404：静默 200 会让前端以为那几条也处理了。
        rows = await self._require_references(ids)
        targets = [str(row.id) for row in rows]
        library_ids = list(dict.fromkeys(str(row.library_asset_id) for row in rows))
        # None = 未分类；保留 None 供批量校验区分「没有类别」与某个具体类别。
        category_of: dict[str, str | None] = {
            str(row.id): (str(row.category_id) if row.category_id else None)
            for row in rows
        }
        skipped = 0

        if action == "setCategory":
            if not category_id:
                raise MixcutCategoryRequired()
            await self._require_category(category_id)
            if targets:
                changed = [target for target in targets if category_of[target] != category_id]
                if changed:
                    await self.session.execute(
                        update(MixcutAsset)
                        .where(MixcutAsset.id.in_(changed))
                        .values(
                            category_id=category_id,
                            # 分类状态被改写：版本 +1（AI 建议的过期判断靠它）。
                            classification_version=MixcutAsset.classification_version + 1,
                        )
                    )
                    await self.session.execute(
                        delete(MixcutAssetTag).where(
                            MixcutAssetTag.mixcut_asset_id.in_(changed)
                        )
                    )
            affected = len(targets)
        elif action == "addTags":
            selected_categories = set(category_of.values())
            if len(selected_categories) > 1:
                raise MixcutTagCategoryMismatch(
                    details={"reason": "selected-assets-have-different-categories"}
                )
            if selected_categories:
                await self._require_tags(next(iter(selected_categories)), tag_ids)
            pairs = set(
                (
                    await self.session.execute(
                        select(MixcutAssetTag.mixcut_asset_id, MixcutAssetTag.tag_id).where(
                            MixcutAssetTag.mixcut_asset_id.in_(targets)
                        )
                    )
                ).all()
            )
            added_targets: set[str] = set()
            for reference_id in targets:
                for tag_id in tag_ids:
                    if (reference_id, tag_id) not in pairs:
                        self.session.add(
                            MixcutAssetTag(mixcut_asset_id=reference_id, tag_id=tag_id)
                        )
                        added_targets.add(reference_id)
            if added_targets:
                await self._bump_versions(sorted(added_targets))
            affected = len(targets)
        elif action == "removeTags":
            if targets and tag_ids:
                attached = {
                    str(reference_id)
                    for reference_id, _tag_id in (
                        await self.session.execute(
                            select(MixcutAssetTag.mixcut_asset_id, MixcutAssetTag.tag_id).where(
                                MixcutAssetTag.mixcut_asset_id.in_(targets),
                                MixcutAssetTag.tag_id.in_(list(tag_ids)),
                            )
                        )
                    ).all()
                }
                if attached:
                    await self.session.execute(
                        delete(MixcutAssetTag).where(
                            MixcutAssetTag.mixcut_asset_id.in_(targets),
                            MixcutAssetTag.tag_id.in_(list(tag_ids)),
                        )
                    )
                    await self._bump_versions(sorted(attached))
            affected = len(targets)
        elif action == "remove":
            if targets:
                # 先锁投影行再删引用，与单删走同一套串行化（见 helper 注释）。
                await self._lock_projection_rows(library_ids)
                await self.session.execute(
                    delete(MixcutAssetTag).where(MixcutAssetTag.mixcut_asset_id.in_(targets))
                )
                await self.session.execute(
                    delete(MixcutAsset).where(MixcutAsset.id.in_(targets))
                )
                await self.session.flush()
                await self._drop_orphan_projections(library_ids)
            affected = len(targets)
        elif action == "setProduct":
            affected, skipped = await self._bulk_set_product(targets, product_id or "")
        elif action == "moveFolder":
            affected, skipped = await self._bulk_move_folder(targets, folder_id or "")
        else:
            affected = 0
        await self.session.commit()
        return MixcutBulkOut(affected=affected, skipped=skipped)

    async def _bulk_set_product(self, targets: Sequence[str], product_id: str) -> tuple[int, int]:
        """批量设产品：换产品时清空**不属于新产品的**文件夹。

        同一产品内保留原目录（例如从「未归档」挑几条归位），换了产品就清空，
        否则会留下「产品 A 的素材挂在产品 B 的目录里」这种跨产品脏位置。
        """
        if not targets:
            return 0, 0
        if product_id:
            await self._require_product(product_id)
        rows = (
            await self.session.scalars(select(MixcutAsset).where(MixcutAsset.id.in_(targets)))
        ).all()
        folder_products = {
            str(folder_id): str(folder_product_id)
            for folder_id, folder_product_id in (
                await self.session.execute(
                    select(MixcutFolder.id, MixcutFolder.product_id)
                )
            ).all()
        }

        def destination(row: MixcutAsset) -> tuple[str, str]:
            keep_folder = product_id and folder_products.get(row.folder_id) == product_id
            return (product_id, row.folder_id if keep_folder else "")

        return await self._relocate(rows, destination)

    async def _bulk_move_folder(self, targets: Sequence[str], folder_id: str) -> tuple[int, int]:
        """批量移动文件夹：只允许落在素材当前产品的目录里。

        空串 = 移回「未归档」；非空要求每条引用的产品与目标目录的产品一致，
        否则会把引用放到一个它不该出现的目录里。
        """
        if not targets:
            return 0, 0
        rows = (
            await self.session.scalars(select(MixcutAsset).where(MixcutAsset.id.in_(targets)))
        ).all()
        if not folder_id:
            return await self._relocate(rows, lambda row: (row.product_id, ""))
        folder = await self.session.get(MixcutFolder, folder_id)
        if folder is None:
            raise MixcutFolderNotFound()
        mismatched = [row.id for row in rows if row.product_id != folder.product_id]
        if mismatched:
            raise MixcutLocationInvalid(
                details={
                    "folderId": folder_id,
                    "assetIds": mismatched[:20],
                    "reason": "文件夹必须与素材同产品",
                }
            )
        return await self._relocate(rows, lambda row: (row.product_id, folder_id))

    async def _relocate(
        self,
        rows: Sequence[MixcutAsset],
        destination: Callable[[MixcutAsset], tuple[str, str]],
    ) -> tuple[int, int]:
        """把一批引用挪到各自目标位置，目标位置已有同一原片的行留在原地。

        「同一产品+同一文件夹内同一原片唯一」由数据库约束兜底；这里先按位置占用
        跳过冲突行，避免把用户的选择变成一条 500。按 `created_at, id` 顺序处理，
        让结果与选择顺序无关。
        """
        if not rows:
            return 0, 0
        targets = {destination(row) for row in rows}
        library_ids = list(dict.fromkeys(row.library_asset_id for row in rows))
        occupied = await self._occupancy(targets, library_ids)
        moved = 0
        skipped = 0
        for row in sorted(rows, key=lambda item: (item.created_at, item.id)):
            target = destination(row)
            occupants = occupied.setdefault(target, {}).setdefault(
                row.library_asset_id, set()
            )
            if any(other != row.id for other in occupants):
                skipped += 1
                continue
            previous = occupied.get((row.product_id, row.folder_id), {}).get(
                row.library_asset_id
            )
            if previous is not None:
                previous.discard(row.id)
            row.product_id, row.folder_id = target
            occupants.add(row.id)
            moved += 1
        await self.session.flush()
        return moved, skipped

    async def _occupancy(
        self,
        targets: set[tuple[str, str]],
        library_ids: Sequence[str],
    ) -> dict[tuple[str, str], dict[str, set[str]]]:
        """目标位置上已有哪些引用（位置 → 原片 → 引用 id），用于移动前的冲突判定。"""
        wanted = [item for item in dict.fromkeys(library_ids) if item]
        if not targets or not wanted:
            return {}
        rows = (
            await self.session.execute(
                select(
                    MixcutAsset.product_id,
                    MixcutAsset.folder_id,
                    MixcutAsset.library_asset_id,
                    MixcutAsset.id,
                )
                .where(tuple_(MixcutAsset.product_id, MixcutAsset.folder_id).in_(list(targets)))
                .where(MixcutAsset.library_asset_id.in_(wanted))
            )
        ).all()
        occupied: dict[tuple[str, str], dict[str, set[str]]] = {}
        for product_id, folder_id, library_asset_id, reference_id in rows:
            occupied.setdefault((str(product_id), str(folder_id)), {}).setdefault(
                str(library_asset_id), set()
            ).add(str(reference_id))
        return occupied

    async def _library_ids_at(
        self,
        product_id: str,
        folder_id: str,
        library_ids: Sequence[str],
    ) -> set[str]:
        """某个位置已经引用了哪些原片（加入/复制时的跳过判定）。"""
        wanted = [item for item in dict.fromkeys(library_ids) if item]
        if not wanted:
            return set()
        return set(
            await self.session.scalars(
                select(MixcutAsset.library_asset_id).where(
                    MixcutAsset.product_id == product_id,
                    MixcutAsset.folder_id == folder_id,
                    MixcutAsset.library_asset_id.in_(wanted),
                )
            )
        )

    async def _require_references(self, reference_ids: Sequence[str]) -> list[MixcutAsset]:
        """按引用 id 取行；有任何一个不存在就整批拒绝（前端据此整批提示）。"""
        wanted = [item for item in dict.fromkeys(reference_ids) if item]
        if not wanted:
            return []
        rows = list(
            await self.session.scalars(select(MixcutAsset).where(MixcutAsset.id.in_(wanted)))
        )
        found = {row.id for row in rows}
        missing = [item for item in wanted if item not in found]
        if missing:
            raise MixcutAssetNotFound(details={"assetIds": missing[:20]})
        return rows

    async def _tags_by_reference(
        self, reference_ids: Sequence[str]
    ) -> dict[str, list[str]]:
        wanted = [item for item in dict.fromkeys(reference_ids) if item]
        if not wanted:
            return {}
        rows = (
            await self.session.execute(
                select(MixcutAssetTag.mixcut_asset_id, MixcutAssetTag.tag_id).where(
                    MixcutAssetTag.mixcut_asset_id.in_(wanted)
                )
            )
        ).all()
        tags: dict[str, list[str]] = {}
        for reference_id, tag_id in rows:
            tags.setdefault(str(reference_id), []).append(str(tag_id))
        return tags

    async def _unique_copy_folder_name(
        self, product_id: str, parent_id: str, base: str
    ) -> str:
        """复制目录的命名：原名可用就用原名，否则「（副本）」「（副本 2）」…"""
        existing = set(
            await self.session.scalars(
                select(MixcutFolder.name).where(
                    MixcutFolder.product_id == product_id,
                    MixcutFolder.parent_id == parent_id,
                )
            )
        )
        trimmed = base[:80]
        if trimmed not in existing:
            return trimmed
        index = 1
        while True:
            index += 1
            suffix = "（副本）" if index == 2 else f"（副本 {index - 1}）"
            candidate = f"{trimmed[: 80 - len(suffix)]}{suffix}"
            if candidate not in existing:
                return candidate

    async def _lock_projection_rows(self, library_ids: Sequence[str]) -> None:
        """删除引用**之前**，按确定顺序锁住涉及的投影行，串行化并发删除。

        两个事务各删同一原片的一条引用时，若不串行化，双方都看得到对方尚未提交的
        引用 → 都不删投影 → 提交后原片零引用却留下孤儿投影。这里对投影行做
        `SELECT ... FOR UPDATE`（按 `library_asset_id` 升序，避免多行时交叉死锁），
        让后到的事务等前一个提交；此时 `NOT EXISTS` 才能看到对方已删的引用。

        SQLite 不支持 FOR UPDATE（编译期忽略），但它用库级写锁天然串行；该行锁
        语义真正在 PostgreSQL 上生效（测试默认跑 SQLite，故并发窗口靠推理 + PG 验证）。
        """
        wanted = [item for item in dict.fromkeys(library_ids) if item]
        if not wanted:
            return
        await self.session.execute(
            select(MixcutAssetProjection.library_asset_id)
            .where(MixcutAssetProjection.library_asset_id.in_(wanted))
            .order_by(MixcutAssetProjection.library_asset_id)
            .with_for_update()
        )

    async def _drop_orphan_projections(self, library_ids: Sequence[str]) -> None:
        """投影按原片维护：一条语句删掉「已无任何引用」的投影行。

        `NOT EXISTS` 表达唯一不变量（有投影 ⇔ 至少一条引用），单删与批量删共用这一份
        实现，不再各自 count 再删，避免两份逻辑漂移。
        """
        wanted = [item for item in dict.fromkeys(library_ids) if item]
        if not wanted:
            return
        await self.session.execute(
            delete(MixcutAssetProjection).where(
                MixcutAssetProjection.library_asset_id.in_(wanted),
                ~exists().where(
                    MixcutAsset.library_asset_id == MixcutAssetProjection.library_asset_id
                ),
            )
        )

    async def list_products(
        self, actor: CurrentUser, include_archived: bool = True
    ) -> list[MixcutProductOut]:
        """产品卡片墙的数据源：只读列表 + 引用数 + 最近视频缩略图。

        `include_archived` 默认 True，保持 01/02 的产品墙语义（归档产品也展示并标
        「已归档」）；需要「只给可选项」的消费方（如 04 的产品选择器）显式传 False。
        产品 / 计数 / 预览对所有有 `mixcut:asset:read` 的账号一致（2026-12-17 决策）：
        封面走混剪引用素材的缩略图接口，不再按资产库逐资产可读性过滤。
        """
        stat_rows = (
            await self.session.execute(
                select(
                    MixcutAsset.product_id,
                    func.count().label("asset_count"),
                    func.sum(
                        case((MixcutAssetProjection.kind == "video", 1), else_=0)
                    ).label("video_count"),
                    func.sum(
                        case((MixcutAssetProjection.kind == "image", 1), else_=0)
                    ).label("image_count"),
                    func.sum(
                        case(
                            (
                                and_(
                                    MixcutAssetProjection.kind == "video",
                                    MixcutAssetProjection.valid.is_(True),
                                ),
                                MixcutAssetProjection.duration_sec,
                            ),
                            else_=0,
                        )
                    ).label("duration"),
                    func.max(MixcutAsset.updated_at).label("updated_at"),
                )
                .select_from(MixcutAsset)
                .outerjoin(
                    MixcutAssetProjection,
                    MixcutAssetProjection.library_asset_id == MixcutAsset.library_asset_id,
                )
                .group_by(MixcutAsset.product_id)
            )
        ).all()
        stats = {str(row.product_id): row for row in stat_rows}

        folder_rows = (
            await self.session.execute(
                select(MixcutFolder.product_id, func.count()).group_by(MixcutFolder.product_id)
            )
        ).all()
        folder_counts = {str(product_id): int(count) for product_id, count in folder_rows}

        ranked_previews = (
            select(
                MixcutAsset.product_id.label("product_id"),
                MixcutAsset.id.label("reference_id"),
                MixcutAsset.library_asset_id.label("library_asset_id"),
                MixcutAssetProjection.name.label("name"),
                MixcutAssetProjection.duration_sec.label("duration_sec"),
                MixcutAssetProjection.has_cover.label("has_cover"),
                func.row_number()
                .over(
                    partition_by=MixcutAsset.product_id,
                    order_by=(MixcutAsset.created_at.desc(), MixcutAsset.id.desc()),
                )
                .label("rank"),
            )
            .select_from(MixcutAsset)
            .join(
                MixcutAssetProjection,
                MixcutAssetProjection.library_asset_id == MixcutAsset.library_asset_id,
            )
            .where(
                MixcutAssetProjection.valid.is_(True),
                MixcutAssetProjection.kind == "video",
                MixcutAssetProjection.has_cover.is_(True),
            )
            .subquery()
        )
        preview_rows = (
            await self.session.execute(
                select(ranked_previews)
                .where(ranked_previews.c.rank <= 4)
                .order_by(ranked_previews.c.product_id, ranked_previews.c.rank)
            )
        ).all()
        prefix = self.settings.api_prefix
        previews: dict[str, list[MixcutProductPreviewOut]] = {}
        for row in preview_rows:
            previews.setdefault(str(row.product_id), []).append(
                MixcutProductPreviewOut(
                    reference_id=str(row.reference_id),
                    name=str(row.name or ""),
                    duration_sec=row.duration_sec,
                    cover_url=(
                        f"{prefix}/mixcut/assets/{row.reference_id}/thumbnail"
                        if row.has_cover
                        else None
                    ),
                )
            )

        stmt = select(MixcutProduct)
        if not include_archived:
            stmt = stmt.where(MixcutProduct.archived.is_(False))
        rows = (
            await self.session.scalars(
                stmt.order_by(MixcutProduct.sort_order, MixcutProduct.name)
            )
        ).all()
        result: list[MixcutProductOut] = []
        # 循环变量叫 product 而不是 row：上面 preview_rows 那轮把 row 定成了 Row，
        # 这里 rows 里的元素是 MixcutProduct，同名变量 mypy 会判成类型冲突。
        for product in rows:
            stat = stats.get(product.id)
            updated = [product.updated_at]
            if stat is not None and stat.updated_at is not None:
                updated.append(stat.updated_at)
            result.append(
                MixcutProductOut(
                    id=product.id,
                    name=product.name,
                    sort_order=product.sort_order,
                    archived=product.archived,
                    asset_count=int(stat.asset_count) if stat is not None else 0,
                    folder_count=folder_counts.get(product.id, 0),
                    video_count=int(stat.video_count or 0) if stat is not None else 0,
                    image_count=int(stat.image_count or 0) if stat is not None else 0,
                    total_duration_sec=(
                        float(stat.duration or 0) if stat is not None else 0.0
                    ),
                    created_at=product.created_at,
                    updated_at=max(updated),
                    preview_assets=previews.get(product.id, []),
                )
            )
        return result

    async def list_folders(self, product_id: str | None) -> list[MixcutFolderOut]:
        """文件夹只读列表：前端自己按 parentId 拼树；计数含所有子目录。"""
        stmt = select(MixcutFolder)
        if product_id:
            stmt = stmt.where(MixcutFolder.product_id == product_id)
        rows = (
            await self.session.scalars(
                stmt.order_by(
                    MixcutFolder.product_id,
                    MixcutFolder.parent_id,
                    MixcutFolder.sort_order,
                    MixcutFolder.name,
                )
            )
        ).all()
        direct_counts = {
            str(folder_id): int(count)
            for folder_id, count in (
                await self.session.execute(
                    select(MixcutAsset.folder_id, func.count()).group_by(MixcutAsset.folder_id)
                )
            ).all()
        }
        children: dict[str, list[str]] = {}
        for row in rows:
            children.setdefault(row.parent_id or "", []).append(row.id)
        subtree_counts: dict[str, int] = {}

        def subtree_count(folder_id: str, visiting: set[str]) -> int:
            if folder_id in subtree_counts:
                return subtree_counts[folder_id]
            if folder_id in visiting:
                return direct_counts.get(folder_id, 0)
            visiting.add(folder_id)
            total = direct_counts.get(folder_id, 0)
            for child_id in children.get(folder_id, ()):
                total += subtree_count(child_id, visiting)
            visiting.remove(folder_id)
            subtree_counts[folder_id] = total
            return total

        for row in rows:
            subtree_count(row.id, set())
        return [
            MixcutFolderOut(
                id=row.id,
                product_id=row.product_id,
                parent_id=row.parent_id,
                name=row.name,
                sort_order=row.sort_order,
                asset_count=subtree_counts.get(row.id, 0),
            )
            for row in rows
        ]

    async def create_product(
        self, actor: CurrentUser, *, name: str, sort_order: int
    ) -> MixcutProductOut:
        await self._require_unique_product_name(name)
        row = MixcutProduct(name=name, sort_order=sort_order, archived=False, created_by=actor.id)
        self.session.add(row)
        await self.session.commit()
        return self._product_out(row)

    async def update_product(
        self,
        product_id: str,
        *,
        name: str | None,
        sort_order: int | None,
        archived: bool | None,
    ) -> MixcutProductOut:
        row = await self._require_product(product_id)
        if name is not None and name != row.name:
            await self._require_unique_product_name(name, exclude_id=product_id)
            row.name = name
        if sort_order is not None:
            row.sort_order = sort_order
        if archived is not None:
            row.archived = archived
        await self.session.commit()
        return await self._product_out_with_counts(row)

    async def delete_product(self, product_id: str) -> None:
        row = await self._require_product(product_id)
        asset_count = int(
            await self.session.scalar(
                select(func.count()).where(MixcutAsset.product_id == product_id)
            )
            or 0
        )
        folder_count = int(
            await self.session.scalar(
                select(func.count()).where(MixcutFolder.product_id == product_id)
            )
            or 0
        )
        # 历史工单也钉住产品：API 允许删引用/移目录，只剩工单时硬删会让
        # `productId` 悬空（详情显示一个不存在的产品、复用预填再建单 404）。
        order_count = int(
            await self.session.scalar(
                select(func.count()).where(MixcutOrder.product_id == product_id)
            )
            or 0
        )
        if asset_count or folder_count or order_count:
            # 被引用（或还有目录/工单）的产品只能归档：删掉会让历史工单和目录树丢上下文。
            raise MixcutTaxonomyInUse(
                details={
                    "kind": "product",
                    "assetCount": asset_count,
                    "folderCount": folder_count,
                    "orderCount": order_count,
                }
            )
        await self.session.delete(row)
        await self.session.commit()

    async def create_folder(
        self,
        *,
        product_id: str,
        parent_id: str,
        name: str,
        sort_order: int,
    ) -> MixcutFolderOut:
        await self._require_product(product_id)
        depths = await self._folder_depths(product_id)
        depth = 1
        if parent_id:
            if parent_id not in depths:
                raise MixcutFolderNotFound()
            depth = depths[parent_id] + 1
        limit = get_scope_limits().folder_max_depth
        if depth > limit:
            raise MixcutFolderDepthExceeded(details={"depth": depth, "maxDepth": limit})
        await self._require_unique_folder_name(product_id, parent_id, name)
        row = MixcutFolder(
            product_id=product_id,
            parent_id=parent_id,
            name=name,
            sort_order=sort_order,
        )
        self.session.add(row)
        await self.session.commit()
        return self._folder_out(row, asset_count=0)

    async def update_folder(
        self,
        folder_id: str,
        *,
        name: str | None,
        parent_id: str | None,
        sort_order: int | None,
    ) -> MixcutFolderOut:
        row = await self.session.get(MixcutFolder, folder_id)
        if row is None:
            raise MixcutFolderNotFound()
        if parent_id is not None and parent_id != row.parent_id:
            await self._move_folder(row, parent_id)
        if name is not None and name != row.name:
            await self._require_unique_folder_name(
                row.product_id, row.parent_id, name, exclude_id=row.id
            )
            row.name = name
        if sort_order is not None:
            row.sort_order = sort_order
        await self.session.commit()
        count = int(
            await self.session.scalar(
                select(func.count()).where(MixcutAsset.folder_id == folder_id)
            )
            or 0
        )
        return self._folder_out(row, asset_count=count)

    async def _move_folder(self, row: MixcutFolder, parent_id: str) -> None:
        """改父目录：同产品、不能进自己的子树、移动后子树深度不能超上限。"""
        if parent_id == row.id:
            raise MixcutFolderMoveInvalid(details={"reason": "不能移动到自身"})
        depths = await self._folder_depths(row.product_id)
        if parent_id and parent_id not in depths:
            raise MixcutFolderNotFound()
        # 目标父目录在 row 的子树里 → 会成环。
        if row.id in await self._folder_ancestors(parent_id):
            raise MixcutFolderMoveInvalid(details={"reason": "不能移动到自己的子目录"})
        new_depth = (depths[parent_id] + 1) if parent_id else 1
        height = await self._folder_subtree_height(row.product_id, row.id)
        limit = get_scope_limits().folder_max_depth
        if new_depth + height > limit:
            raise MixcutFolderDepthExceeded(
                details={"depth": new_depth + height, "maxDepth": limit}
            )
        # 同父级唯一对根目录（parent_id = ""）同样生效：不能靠 DB 约束兜底成通用 40900。
        await self._require_unique_folder_name(
            row.product_id, parent_id, row.name, exclude_id=row.id
        )
        row.parent_id = parent_id

    async def delete_folder(self, folder_id: str) -> None:
        row = await self.session.get(MixcutFolder, folder_id)
        if row is None:
            raise MixcutFolderNotFound()
        child_names = list(
            await self.session.scalars(
                select(MixcutFolder.name)
                .where(MixcutFolder.parent_id == folder_id)
                .order_by(MixcutFolder.sort_order, MixcutFolder.name)
            )
        )
        asset_count = int(
            await self.session.scalar(
                select(func.count()).where(MixcutAsset.folder_id == folder_id)
            )
            or 0
        )
        if child_names or asset_count:
            # 非空目录拒绝删除，并把占用的子目录/引用数明确列出来。
            raise MixcutTaxonomyInUse(
                details={
                    "kind": "folder",
                    "childFolders": child_names,
                    "assetCount": asset_count,
                }
            )
        await self.session.delete(row)
        await self.session.commit()

    async def _require_product(self, product_id: str) -> MixcutProduct:
        row = await self.session.get(MixcutProduct, product_id)
        if row is None:
            raise MixcutProductNotFound()
        return row

    async def _require_unique_product_name(
        self, name: str, *, exclude_id: str = ""
    ) -> None:
        stmt = select(MixcutProduct.id).where(MixcutProduct.name == name)
        if exclude_id:
            stmt = stmt.where(MixcutProduct.id != exclude_id)
        if await self.session.scalar(stmt):
            raise MixcutNameExists(details={"name": name})

    async def _require_unique_folder_name(
        self,
        product_id: str,
        parent_id: str,
        name: str,
        *,
        exclude_id: str = "",
    ) -> None:
        stmt = select(MixcutFolder.id).where(
            MixcutFolder.product_id == product_id,
            MixcutFolder.parent_id == parent_id,
            MixcutFolder.name == name,
        )
        if exclude_id:
            stmt = stmt.where(MixcutFolder.id != exclude_id)
        if await self.session.scalar(stmt):
            raise MixcutNameExists(details={"name": name, "parentId": parent_id})

    async def _folder_ancestors(self, folder_id: str) -> list[str]:
        """从 `folder_id` 自身开始往上取父级链；根目录的 `""` 不进链。

        移动与复制都要回答同一个问题：目标父级是不是自己的子树？两处共用这条链
        （`row.id in chain`）。`visited` 不是可有可无的防御：库里的父子关系成环
        时，上溯永远走不到根，请求会挂在这里直到超时——成环按无效移动收口。
        """
        chain: list[str] = []
        seen: set[str] = set()
        cursor: str | None = folder_id
        while cursor:
            if cursor in seen:
                raise MixcutFolderMoveInvalid(
                    details={"reason": "目录父子关系成环，不能移动或复制"}
                )
            seen.add(cursor)
            chain.append(cursor)
            parent = await self.session.scalar(
                select(MixcutFolder.parent_id).where(MixcutFolder.id == cursor)
            )
            cursor = str(parent) if parent else ""
        return chain

    async def _folder_depths(self, product_id: str) -> dict[str, int]:
        """产品下每个文件夹的绝对深度（根目录 = 1）。

        一次读出父子关系在内存里展开，避免每层一次查询；脏数据成环时跳过该支，
        不让一个坏节点把整个产品卡死。
        """
        parent_rows = (
            await self.session.execute(
                select(MixcutFolder.id, MixcutFolder.parent_id).where(
                    MixcutFolder.product_id == product_id
                )
            )
        ).all()
        parents = {str(folder_id): str(pid or "") for folder_id, pid in parent_rows}
        depths: dict[str, int] = {}
        for folder_id in parents:
            if folder_id in depths:
                continue
            chain: list[str] = []
            seen: set[str] = set()
            cursor = folder_id
            while cursor and cursor not in depths:
                if cursor in seen:
                    break
                seen.add(cursor)
                chain.append(cursor)
                cursor = parents.get(cursor, "")
            base = depths.get(cursor, 0) if cursor else 0
            for item in reversed(chain):
                base += 1
                depths[item] = base
        return depths

    async def _folder_subtree_height(self, product_id: str, folder_id: str) -> int:
        """文件夹自身相对子树的高度：叶子 = 0，每深一层 +1。"""
        parent_rows = (
            await self.session.execute(
                select(MixcutFolder.id, MixcutFolder.parent_id).where(
                    MixcutFolder.product_id == product_id
                )
            )
        ).all()
        children: dict[str, list[str]] = {}
        for child_id, pid in parent_rows:
            children.setdefault(str(pid or ""), []).append(str(child_id))
        height = 0
        frontier = [folder_id]
        seen = {folder_id}
        while frontier:
            next_frontier: list[str] = []
            for current in frontier:
                for child in children.get(current, []):
                    if child in seen:
                        continue
                    seen.add(child)
                    next_frontier.append(child)
            if next_frontier:
                height += 1
                frontier = next_frontier
            else:
                break
        return height

    def _product_out(self, row: MixcutProduct) -> MixcutProductOut:
        return MixcutProductOut(
            id=row.id,
            name=row.name,
            sort_order=row.sort_order,
            archived=row.archived,
            asset_count=0,
            folder_count=0,
            created_at=row.created_at,
        )

    async def _product_out_with_counts(self, row: MixcutProduct) -> MixcutProductOut:
        asset_count = int(
            await self.session.scalar(
                select(func.count()).where(MixcutAsset.product_id == row.id)
            )
            or 0
        )
        folder_count = int(
            await self.session.scalar(
                select(func.count()).where(MixcutFolder.product_id == row.id)
            )
            or 0
        )
        return MixcutProductOut(
            id=row.id,
            name=row.name,
            sort_order=row.sort_order,
            archived=row.archived,
            asset_count=asset_count,
            folder_count=folder_count,
            created_at=row.created_at,
        )

    def _folder_out(self, row: MixcutFolder, *, asset_count: int) -> MixcutFolderOut:
        return MixcutFolderOut(
            id=row.id,
            product_id=row.product_id,
            parent_id=row.parent_id,
            name=row.name,
            sort_order=row.sort_order,
            asset_count=asset_count,
        )

    async def list_frameworks(
        self, actor: CurrentUser, *, mine: bool = False
    ) -> list[MixcutFrameworkOut]:
        stmt = select(MixcutFramework).order_by(MixcutFramework.updated_at.desc())
        if mine or not actor.has("mixcut:framework:manage:any"):
            stmt = stmt.where(MixcutFramework.owner_id == actor.id)
        rows = (await self.session.scalars(stmt)).all()
        versions = [row.id for row in rows]
        usage_rows = (
            (
                await self.session.execute(
                    select(
                        MixcutFramework.id,
                        func.max(MixcutOrder.created_at),
                    )
                    .join(
                        MixcutOrder,
                        MixcutOrder.framework_id == MixcutFramework.id,
                    )
                    .where(MixcutFramework.id.in_(versions))
                    .group_by(MixcutFramework.id)
                )
            ).all()
            if versions
            else []
        )
        usage: dict[str, datetime] = {
            str(framework_id): created_at
            for framework_id, created_at in usage_rows
        }
        items: list[MixcutFrameworkOut] = []
        for row in rows:
            try:
                items.append(self._framework_out(row, last_used_at=usage.get(row.id)))
            except MixcutInvalidFramework:
                # v1 旧行还没被 ticket 07 清场：列出来也点不开，直接跳过并留痕，
                # 不让一条旧配置把整个框架列表变成 400。
                logger.warning("跳过旧版本框架配置 framework=%s", row.id)
        return items

    async def get_framework(self, framework_id: str, actor: CurrentUser) -> MixcutFrameworkOut:
        row = await self.session.get(MixcutFramework, framework_id)
        if row is None:
            raise MixcutFrameworkNotFound()
        self._require_framework_access(row, actor)
        return self._framework_out(row)

    async def create_framework(
        self, actor: CurrentUser, *, name: str, config: MixcutFrameworkConfig
    ) -> MixcutFrameworkOut:
        await self._validate_framework_config(config)
        row = MixcutFramework(
            name=name,
            owner_id=actor.id,
            config=config.model_dump(by_alias=False),
        )
        self.session.add(row)
        await self.session.commit()
        await self.session.refresh(row)
        return self._framework_out(row)

    async def update_framework(
        self,
        framework_id: str,
        actor: CurrentUser,
        *,
        name: str | None,
        config: MixcutFrameworkConfig | None,
    ) -> MixcutFrameworkOut:
        row = await self.session.get(MixcutFramework, framework_id)
        if row is None:
            raise MixcutFrameworkNotFound()
        self._require_framework_access(row, actor)
        if config is not None:
            await self._validate_framework_config(config)
            row.config = config.model_dump(by_alias=False)
        if name is not None:
            row.name = name
        await self.session.commit()
        await self.session.refresh(row)
        return self._framework_out(row)

    async def delete_framework(self, framework_id: str, actor: CurrentUser) -> None:
        row = await self.session.get(MixcutFramework, framework_id)
        if row is None:
            raise MixcutFrameworkNotFound()
        self._require_framework_access(row, actor)
        await self.session.delete(row)
        await self.session.commit()

    async def _validate_framework_config(self, config: MixcutFrameworkConfig) -> None:
        await validate_framework_config(self.session, config)

    def _require_framework_access(self, row: MixcutFramework, actor: CurrentUser) -> None:
        if row.owner_id != actor.id and not actor.has("mixcut:framework:manage:any"):
            raise MixcutFrameworkForbidden()

    def _framework_out(
        self, row: MixcutFramework, *, last_used_at: datetime | None = None
    ) -> MixcutFrameworkOut:
        try:
            config = load_framework_config(row.config)
        except ValueError as exc:
            raise MixcutInvalidFramework(details={"reason": str(exc)}) from exc
        return MixcutFrameworkOut(
            id=row.id,
            name=row.name,
            owner_id=row.owner_id,
            config=config,
            created_at=row.created_at,
            updated_at=row.updated_at,
            last_used_at=last_used_at,
        )

    async def _framework_usage(
        self, *, category_id: str | None = None, tag_id: str | None = None
    ) -> int:
        used = 0
        for config in (await self.session.scalars(select(MixcutFramework.config))).all():
            for segment in (config or {}).get("segments", []):
                segment_category = segment.get("category_id") or segment.get("categoryId")
                segment_tags = segment.get("tag_ids") or segment.get("tagIds") or []
                if category_id is not None and segment_category == category_id:
                    used += 1
                    break
                if tag_id is not None and tag_id in segment_tags:
                    used += 1
                    break
        return used

    async def _require_location(self, product_id: str, folder_id: str) -> None:
        """空串是「未归属 / 未归档」哨兵；有文件夹就必须有产品，且文件夹属于该产品。"""
        if not folder_id:
            if product_id and not await self.session.scalar(
                select(MixcutProduct.id).where(MixcutProduct.id == product_id)
            ):
                raise MixcutLocationInvalid(details={"productId": product_id})
            return
        if not product_id:
            raise MixcutLocationInvalid(details={"reason": "文件夹必须挂在产品下"})
        folder_product = await self.session.scalar(
            select(MixcutFolder.product_id).where(MixcutFolder.id == folder_id)
        )
        if folder_product is None or folder_product != product_id:
            raise MixcutLocationInvalid(
                details={"productId": product_id, "folderId": folder_id}
            )

    async def _require_category(self, category_id: str) -> None:
        found = await self.session.scalar(
            select(MixcutCategory.id).where(MixcutCategory.id == category_id)
        )
        if found is None:
            raise MixcutCategoryNotFound()

    async def _require_tags(self, category_id: str | None, tag_ids: Sequence[str]) -> None:
        wanted = list(dict.fromkeys(tag_ids))
        if not wanted:
            return
        if not category_id:
            # 未分类素材不能带标签：没有类别就没有合法的二级词表。
            raise MixcutTagCategoryMismatch(
                "未分类素材不能带标签，请先选择类别",
                details={"reason": "unclassified-assets-cannot-have-tags", "tagIds": wanted},
            )
        found = dict(
            (
                await self.session.execute(
                    select(MixcutTag.id, MixcutTag.category_id).where(
                        MixcutTag.id.in_(wanted)
                    )
                )
            ).all()
        )
        missing = [tag_id for tag_id in wanted if tag_id not in found]
        if missing:
            raise MixcutTagNotFound(details={"tagIds": missing})
        wrong = [tag_id for tag_id in wanted if found[tag_id] != category_id]
        if wrong:
            raise MixcutTagCategoryMismatch(
                details={"categoryId": category_id, "tagIds": wrong}
            )

    async def _bump_versions(self, reference_ids: Sequence[str]) -> None:
        """批量改标签后递增分类版本：AI 建议的应用要用它判断素材是否被人工动过。

        一次 `UPDATE` 而不是逐行 `+= 1`：目标可能上百条，逐行读改写会让这批
        引用在事务里来回取行锁。重复递增没有副作用（应用方只比较相等）。
        """
        if not reference_ids:
            return
        await self.session.execute(
            update(MixcutAsset)
            .where(MixcutAsset.id.in_(list(reference_ids)))
            .values(classification_version=MixcutAsset.classification_version + 1)
        )

    def _to_out(
        self,
        row: MixcutAsset,
        projection: MixcutAssetProjection,
        *,
        tag_ids: Sequence[str],
    ) -> MixcutAssetOut:
        prefix = self.settings.api_prefix
        return MixcutAssetOut(
            id=row.id,
            library_asset_id=row.library_asset_id,
            product_id=row.product_id,
            folder_id=row.folder_id,
            name=projection.name or "素材已失效",
            kind=projection.kind,
            duration_sec=projection.duration_sec,
            width=projection.width,
            height=projection.height,
            has_audio=projection.has_audio,
            cover_url=(
                f"{prefix}/mixcut/assets/{row.id}/thumbnail"
                if projection.has_cover
                else None
            ),
            stream_url=(
                f"{prefix}/mixcut/assets/{row.id}/stream"
                if projection.kind == "video"
                else None
            ),
            category_id=row.category_id,
            tag_ids=list(tag_ids),
            valid=projection.valid,
            created_at=row.created_at,
        )

    def _to_out_live(
        self,
        row: MixcutAsset,
        *,
        ref: LibraryAssetRef | None,
        tag_ids: Sequence[str],
    ) -> MixcutAssetOut:
        """投影缺失时的兜底（正常只会在刚升级、巡检还没跑到的窗口出现）。"""
        prefix = self.settings.api_prefix
        if ref is None:
            return MixcutAssetOut(
                id=row.id,
                library_asset_id=row.library_asset_id,
                product_id=row.product_id,
                folder_id=row.folder_id,
                name="素材已失效",
                kind="video",
                category_id=row.category_id,
                tag_ids=list(tag_ids),
                valid=False,
                created_at=row.created_at,
            )
        kind = ref.kind.value
        return MixcutAssetOut(
            id=row.id,
            library_asset_id=row.library_asset_id,
            product_id=row.product_id,
            folder_id=row.folder_id,
            name=ref.name,
            kind=kind,
            duration_sec=ref.duration_ms / 1000 if ref.duration_ms else None,
            width=ref.width or None,
            height=ref.height or None,
            has_audio=ref.has_audio,
            cover_url=(
                f"{prefix}/mixcut/assets/{row.id}/thumbnail"
                if ref.cover_key
                else None
            ),
            stream_url=(
                f"{prefix}/mixcut/assets/{row.id}/stream"
                if kind == "video"
                else None
            ),
            category_id=row.category_id,
            tag_ids=list(tag_ids),
            valid=ref.state != LibraryAssetState.TRASH,
            created_at=row.created_at,
        )


__all__ = [
    "DEFAULT_CATEGORIES",
    "MixcutAssetService",
    "bootstrap",
    "refresh_asset_projections",
    "seed_defaults",
    "validate_framework_config",
]
