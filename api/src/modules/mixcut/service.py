"""剪辑素材库：引用素材库原片，维护混剪自己的产品、文件夹、类别与标签。"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import delete, exists, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import get_settings
from core.context import CurrentUser
from core.ports.library_lookup import (
    LibraryAssetRef,
    LibraryAssetState,
    LibraryLookup,
    get_library_lookup,
)
from core.response import Page, PageParams
from db.base import utcnow
from db.session import get_session_factory
from modules.mixcut.errors import (
    MixcutAssetNotFound,
    MixcutAssetUnreadable,
    MixcutCategoryNotFound,
    MixcutFrameworkForbidden,
    MixcutFrameworkNotFound,
    MixcutInvalidFramework,
    MixcutLocationInvalid,
    MixcutTagNotFound,
    MixcutTaxonomyExists,
    MixcutTaxonomyInUse,
)
from modules.mixcut.frameworks import (
    MixcutFrameworkConfig,
    MixcutFrameworkOut,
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
from modules.mixcut.schema import (
    MixcutAssetOut,
    MixcutAssetsAddedOut,
    MixcutBulkOut,
    MixcutCategoryOut,
    MixcutFolderOut,
    MixcutProductOut,
    MixcutTagOut,
    MixcutTaxonomyOut,
)

DEFAULT_CATEGORIES: tuple[tuple[str, str, int], ...] = (
    ("cat_front", "前段", 1),
    ("cat_mid", "中段", 2),
    ("cat_back", "后段", 3),
)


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


async def validate_framework_config(
    session: AsyncSession, lookup: LibraryLookup, config: MixcutFrameworkConfig
) -> None:
    try:
        validate_segment_keys(config.segments)
    except ValueError as exc:
        raise MixcutInvalidFramework(details={"reason": str(exc)}) from exc

    categories = set(await session.scalars(select(MixcutCategory.id)))
    tags = set(await session.scalars(select(MixcutTag.id)))
    manual_ids = {
        asset_id
        for segment in config.segments
        if segment.mode == "manual"
        for asset_id in segment.asset_ids
    }
    # 同一原片可能有多条引用：按原片折叠，任一条引用满足类别就算命中。
    categories_by_library: dict[str, set[str]] = {}
    if manual_ids:
        for library_asset_id, category_id in (
            await session.execute(
                select(MixcutAsset.library_asset_id, MixcutAsset.category_id).where(
                    MixcutAsset.library_asset_id.in_(manual_ids)
                )
            )
        ).all():
            categories_by_library.setdefault(str(library_asset_id), set()).add(str(category_id))
    refs = await lookup.get_many(session, list(manual_ids))
    for segment in config.segments:
        if segment.category_id not in categories:
            raise MixcutInvalidFramework(
                details={"segment": segment.key, "categoryId": segment.category_id}
            )
        missing_tags = [tag_id for tag_id in segment.tag_ids if tag_id not in tags]
        if missing_tags:
            raise MixcutInvalidFramework(details={"segment": segment.key, "tagIds": missing_tags})
        if segment.mode == "manual":
            if not segment.asset_ids:
                raise MixcutInvalidFramework(
                    details={"segment": segment.key, "reason": "手动段至少选一条素材"}
                )
            for asset_id in segment.asset_ids:
                ref = refs.get(asset_id)
                if (
                    segment.category_id not in categories_by_library.get(asset_id, set())
                    or ref is None
                    or ref.state == LibraryAssetState.TRASH
                ):
                    raise MixcutInvalidFramework(
                        details={"segment": segment.key, "assetId": asset_id}
                    )


class MixcutAssetService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.lookup = get_library_lookup()
        self.settings = get_settings()

    async def taxonomy(self) -> MixcutTaxonomyOut:
        category_rows = (
            await self.session.execute(
                select(MixcutAsset.category_id, func.count()).group_by(MixcutAsset.category_id)
            )
        ).all()
        category_counts: dict[str, int] = {
            str(category): int(count) for category, count in category_rows
        }
        tag_rows = (
            await self.session.execute(
                select(MixcutAssetTag.tag_id, func.count()).group_by(MixcutAssetTag.tag_id)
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
                    name=row.name,
                    sort_order=row.sort_order,
                    asset_count=int(tag_counts.get(row.id, 0)),
                    framework_count=tag_frameworks.get(row.id, 0),
                )
                for row in tags
            ],
        )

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
        params: PageParams,
    ) -> Page[MixcutAssetOut]:
        stmt = select(MixcutAsset, MixcutAssetProjection).outerjoin(
            MixcutAssetProjection,
            MixcutAssetProjection.library_asset_id == MixcutAsset.library_asset_id,
        )
        if product_id:
            stmt = stmt.where(MixcutAsset.product_id == product_id)
        if folder_id:
            stmt = stmt.where(MixcutAsset.folder_id == folder_id)
        if unassigned_product:
            stmt = stmt.where(MixcutAsset.product_id == "")
        if unfiled:
            stmt = stmt.where(MixcutAsset.folder_id == "")
        if library_asset_id:
            stmt = stmt.where(MixcutAsset.library_asset_id == library_asset_id)
        if category_id:
            stmt = stmt.where(MixcutAsset.category_id == category_id)
        if tag_ids:
            tagged = select(MixcutAssetTag.mixcut_asset_id).where(
                MixcutAssetTag.tag_id.in_(list(tag_ids))
            )
            stmt = stmt.where(MixcutAsset.id.in_(tagged))
        needle = (keyword or "").strip().casefold()
        if needle:
            stmt = stmt.where(func.lower(MixcutAssetProjection.name).like(f"%{needle}%"))
        if invalid is True:
            stmt = stmt.where(
                or_(
                    MixcutAssetProjection.library_asset_id.is_(None),
                    MixcutAssetProjection.valid.is_(False),
                )
            )
        elif invalid is False:
            stmt = stmt.where(MixcutAssetProjection.valid.is_(True))

        total = int(
            await self.session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        )
        rows = (
            await self.session.execute(
                stmt.order_by(MixcutAsset.created_at.desc(), MixcutAsset.id)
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

    async def add_assets(
        self,
        actor: CurrentUser,
        *,
        library_asset_ids: Sequence[str],
        category_id: str,
        tag_ids: Sequence[str],
        product_id: str = "",
        folder_id: str = "",
    ) -> MixcutAssetsAddedOut:
        requested = [item for item in library_asset_ids if item]
        wanted = list(dict.fromkeys(requested))
        if not wanted:
            return MixcutAssetsAddedOut(added=0, skipped=0)

        await self._require_category(category_id)
        await self._require_tags(tag_ids)
        await self._require_location(product_id, folder_id)

        readable = await self.lookup.readable_ids(self.session, actor, wanted)
        missing = [asset_id for asset_id in wanted if asset_id not in readable]
        if missing:
            raise MixcutAssetUnreadable(details={"assetIds": missing[:20]})

        # 同一原片允许重复引用：每次加入都建一条新引用，只有请求里重复的 id 才跳过。
        added = 0
        for asset_id in wanted:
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
            added += 1
        await self.session.flush()
        await refresh_asset_projections(self.session, self.lookup, wanted)
        await self.session.commit()
        return MixcutAssetsAddedOut(added=added, skipped=len(requested) - len(wanted))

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
        if category_id is not None:
            await self._require_category(category_id)
            row.category_id = category_id
        if tag_ids is not None:
            await self._require_tags(tag_ids)
            await self.session.execute(
                delete(MixcutAssetTag).where(MixcutAssetTag.mixcut_asset_id == row.id)
            )
            for tag_id in dict.fromkeys(tag_ids):
                self.session.add(MixcutAssetTag(mixcut_asset_id=row.id, tag_id=tag_id))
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
        if count or framework_count:
            raise MixcutTaxonomyInUse(
                details={"assetCount": count, "frameworkCount": framework_count}
            )
        await self.session.delete(row)
        await self.session.commit()

    async def create_tag(self, *, name: str, sort_order: int) -> MixcutTagOut:
        if await self.session.scalar(select(MixcutTag.id).where(MixcutTag.name == name)):
            raise MixcutTaxonomyExists()
        row = MixcutTag(name=name, sort_order=sort_order)
        self.session.add(row)
        await self.session.commit()
        return MixcutTagOut(id=row.id, name=row.name, sort_order=row.sort_order, asset_count=0)

    async def update_tag(
        self, tag_id: str, *, name: str | None, sort_order: int | None
    ) -> MixcutTagOut:
        row = await self.session.get(MixcutTag, tag_id)
        if row is None:
            raise MixcutTagNotFound()
        if name is not None and name != row.name:
            if await self.session.scalar(select(MixcutTag.id).where(MixcutTag.name == name)):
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
    ) -> MixcutBulkOut:
        ids = list(dict.fromkeys(item for item in reference_ids if item))
        rows = (
            await self.session.execute(
                select(MixcutAsset.id, MixcutAsset.library_asset_id).where(
                    MixcutAsset.id.in_(ids)
                )
            )
        ).all()
        targets = [str(row.id) for row in rows]
        library_ids = list(dict.fromkeys(str(row.library_asset_id) for row in rows))

        if action == "setCategory":
            if not category_id:
                raise MixcutCategoryNotFound()
            await self._require_category(category_id)
            if targets:
                await self.session.execute(
                    update(MixcutAsset)
                    .where(MixcutAsset.id.in_(targets))
                    .values(category_id=category_id)
                )
            affected = len(targets)
        elif action == "addTags":
            await self._require_tags(tag_ids)
            pairs = set(
                (
                    await self.session.execute(
                        select(MixcutAssetTag.mixcut_asset_id, MixcutAssetTag.tag_id).where(
                            MixcutAssetTag.mixcut_asset_id.in_(targets)
                        )
                    )
                ).all()
            )
            for reference_id in targets:
                for tag_id in tag_ids:
                    if (reference_id, tag_id) not in pairs:
                        self.session.add(
                            MixcutAssetTag(mixcut_asset_id=reference_id, tag_id=tag_id)
                        )
            affected = len(targets)
        elif action == "removeTags":
            if targets and tag_ids:
                await self.session.execute(
                    delete(MixcutAssetTag).where(
                        MixcutAssetTag.mixcut_asset_id.in_(targets),
                        MixcutAssetTag.tag_id.in_(list(tag_ids)),
                    )
                )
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
        else:
            affected = 0
        await self.session.commit()
        return MixcutBulkOut(affected=affected)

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

    async def list_products(self) -> list[MixcutProductOut]:
        """产品卡片墙的数据源：只读列表 + 引用数。"""
        asset_rows = (
            await self.session.execute(
                select(MixcutAsset.product_id, func.count()).group_by(MixcutAsset.product_id)
            )
        ).all()
        asset_counts = {str(product_id): int(count) for product_id, count in asset_rows}
        folder_rows = (
            await self.session.execute(
                select(MixcutFolder.product_id, func.count()).group_by(MixcutFolder.product_id)
            )
        ).all()
        folder_counts = {str(product_id): int(count) for product_id, count in folder_rows}
        rows = (
            await self.session.scalars(
                select(MixcutProduct).order_by(MixcutProduct.sort_order, MixcutProduct.name)
            )
        ).all()
        return [
            MixcutProductOut(
                id=row.id,
                name=row.name,
                sort_order=row.sort_order,
                archived=row.archived,
                asset_count=asset_counts.get(row.id, 0),
                folder_count=folder_counts.get(row.id, 0),
            )
            for row in rows
        ]

    async def list_folders(self, product_id: str | None) -> list[MixcutFolderOut]:
        """文件夹只读列表：前端自己按 parentId 拼树。"""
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
        counts = {
            str(folder_id): int(count)
            for folder_id, count in (
                await self.session.execute(
                    select(MixcutAsset.folder_id, func.count()).group_by(MixcutAsset.folder_id)
                )
            ).all()
        }
        return [
            MixcutFolderOut(
                id=row.id,
                product_id=row.product_id,
                parent_id=row.parent_id,
                name=row.name,
                sort_order=row.sort_order,
                asset_count=counts.get(row.id, 0),
            )
            for row in rows
        ]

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
        return [self._framework_out(row, last_used_at=usage.get(row.id)) for row in rows]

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
        await validate_framework_config(self.session, self.lookup, config)

    def _require_framework_access(self, row: MixcutFramework, actor: CurrentUser) -> None:
        if row.owner_id != actor.id and not actor.has("mixcut:framework:manage:any"):
            raise MixcutFrameworkForbidden()

    def _framework_out(
        self, row: MixcutFramework, *, last_used_at: datetime | None = None
    ) -> MixcutFrameworkOut:
        return MixcutFrameworkOut(
            id=row.id,
            name=row.name,
            owner_id=row.owner_id,
            config=MixcutFrameworkConfig.model_validate(row.config),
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

    async def _require_tags(self, tag_ids: Sequence[str]) -> None:
        wanted = list(dict.fromkeys(tag_ids))
        if not wanted:
            return
        found = set(
            await self.session.scalars(select(MixcutTag.id).where(MixcutTag.id.in_(wanted)))
        )
        missing = [tag_id for tag_id in wanted if tag_id not in found]
        if missing:
            raise MixcutTagNotFound(details={"tagIds": missing})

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
                f"{prefix}/library/assets/{row.library_asset_id}/thumbnail"
                if projection.has_cover
                else None
            ),
            stream_url=(
                f"{prefix}/library/assets/{row.library_asset_id}/stream"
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
                f"{prefix}/library/assets/{row.library_asset_id}/thumbnail"
                if ref.cover_key
                else None
            ),
            stream_url=(
                f"{prefix}/library/assets/{row.library_asset_id}/stream"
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
