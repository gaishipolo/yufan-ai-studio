"""剪辑素材库：引用素材库资产，只维护混剪自己的类别与标签。"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import delete, func, or_, select, update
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
    MixcutFramework,
    MixcutOrder,
    MixcutTag,
)
from modules.mixcut.schema import (
    MixcutAssetOut,
    MixcutAssetsAddedOut,
    MixcutBulkOut,
    MixcutCategoryOut,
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
    rows = {
        row.library_asset_id: row
        for row in (
            await session.scalars(
                select(MixcutAsset).where(MixcutAsset.library_asset_id.in_(manual_ids))
            )
        ).all()
    }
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
                row = rows.get(asset_id)
                ref = refs.get(asset_id)
                if (
                    row is None
                    or row.category_id != segment.category_id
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
        if category_id:
            stmt = stmt.where(MixcutAsset.category_id == category_id)
        if tag_ids:
            tagged = select(MixcutAssetTag.library_asset_id).where(
                MixcutAssetTag.tag_id.in_(list(tag_ids))
            )
            stmt = stmt.where(MixcutAsset.library_asset_id.in_(tagged))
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
                stmt.order_by(MixcutAsset.created_at.desc(), MixcutAsset.library_asset_id)
                .offset(params.offset)
                .limit(params.limit)
            )
        ).all()

        ids = [row.library_asset_id for row, _ in rows]
        tag_rows = (
            await self.session.execute(
                select(MixcutAssetTag.library_asset_id, MixcutAssetTag.tag_id).where(
                    MixcutAssetTag.library_asset_id.in_(ids)
                )
            )
        ).all()
        tags_by_asset: dict[str, list[str]] = {}
        for asset_id, tag_id in tag_rows:
            tags_by_asset.setdefault(asset_id, []).append(tag_id)

        items = [
            self._to_out(
                row,
                projection,
                tag_ids=tags_by_asset.get(row.library_asset_id, []),
            )
            for row, projection in rows
        ]
        return Page.create(items, total, params)

    async def asset_detail(self, library_asset_id: str) -> MixcutAssetOut:
        row = await self.session.get(MixcutAsset, library_asset_id)
        if row is None:
            raise MixcutAssetNotFound()
        projection = await self.session.get(MixcutAssetProjection, library_asset_id)
        tag_ids = list(
            await self.session.scalars(
                select(MixcutAssetTag.tag_id).where(
                    MixcutAssetTag.library_asset_id == library_asset_id
                )
            )
        )
        if projection is None:
            ref = (await self.lookup.get_many(self.session, [library_asset_id])).get(
                library_asset_id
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
    ) -> MixcutAssetsAddedOut:
        wanted = list(dict.fromkeys(item for item in library_asset_ids if item))
        if not wanted:
            return MixcutAssetsAddedOut(added=0, skipped=0)

        await self._require_category(category_id)
        await self._require_tags(tag_ids)

        readable = await self.lookup.readable_ids(self.session, actor, wanted)
        missing = [asset_id for asset_id in wanted if asset_id not in readable]
        if missing:
            raise MixcutAssetUnreadable(details={"assetIds": missing[:20]})

        existing = set(
            await self.session.scalars(
                select(MixcutAsset.library_asset_id).where(MixcutAsset.library_asset_id.in_(wanted))
            )
        )
        added = 0
        for asset_id in wanted:
            if asset_id in existing:
                continue
            self.session.add(
                MixcutAsset(
                    library_asset_id=asset_id,
                    category_id=category_id,
                    created_by=actor.id,
                )
            )
            for tag_id in tag_ids:
                self.session.add(MixcutAssetTag(library_asset_id=asset_id, tag_id=tag_id))
            added += 1
        await self.session.flush()
        await refresh_asset_projections(self.session, self.lookup, wanted)
        await self.session.commit()
        return MixcutAssetsAddedOut(added=added, skipped=len(wanted) - added)

    async def patch_asset(
        self,
        library_asset_id: str,
        *,
        category_id: str | None,
        tag_ids: Sequence[str] | None,
    ) -> MixcutAssetOut:
        row = await self.session.get(MixcutAsset, library_asset_id)
        if row is None:
            raise MixcutAssetNotFound()
        if category_id is not None:
            await self._require_category(category_id)
            row.category_id = category_id
        if tag_ids is not None:
            await self._require_tags(tag_ids)
            await self.session.execute(
                delete(MixcutAssetTag).where(MixcutAssetTag.library_asset_id == library_asset_id)
            )
            for tag_id in dict.fromkeys(tag_ids):
                self.session.add(MixcutAssetTag(library_asset_id=library_asset_id, tag_id=tag_id))
        await self.session.commit()

        current_tags = list(
            await self.session.scalars(
                select(MixcutAssetTag.tag_id).where(
                    MixcutAssetTag.library_asset_id == library_asset_id
                )
            )
        )
        projection = await self.session.get(MixcutAssetProjection, library_asset_id)
        if projection is None:
            ref = (await self.lookup.get_many(self.session, [library_asset_id])).get(
                library_asset_id
            )
            return self._to_out_live(row, ref=ref, tag_ids=current_tags)
        return self._to_out(row, projection, tag_ids=current_tags)

    async def remove_asset(self, library_asset_id: str) -> None:
        row = await self.session.get(MixcutAsset, library_asset_id)
        if row is None:
            raise MixcutAssetNotFound()
        await self.session.execute(
            delete(MixcutAssetTag).where(MixcutAssetTag.library_asset_id == library_asset_id)
        )
        await self.session.execute(
            delete(MixcutAssetProjection).where(
                MixcutAssetProjection.library_asset_id == library_asset_id
            )
        )
        await self.session.delete(row)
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
        library_asset_ids: Sequence[str],
        *,
        action: str,
        category_id: str | None,
        tag_ids: Sequence[str],
    ) -> MixcutBulkOut:
        ids = list(dict.fromkeys(item for item in library_asset_ids if item))
        existing = set(
            await self.session.scalars(
                select(MixcutAsset.library_asset_id).where(MixcutAsset.library_asset_id.in_(ids))
            )
        )
        targets = [asset_id for asset_id in ids if asset_id in existing]

        if action == "setCategory":
            if not category_id:
                raise MixcutCategoryNotFound()
            await self._require_category(category_id)
            if targets:
                await self.session.execute(
                    update(MixcutAsset)
                    .where(MixcutAsset.library_asset_id.in_(targets))
                    .values(category_id=category_id)
                )
            affected = len(targets)
        elif action == "addTags":
            await self._require_tags(tag_ids)
            pairs = set(
                (
                    await self.session.execute(
                        select(MixcutAssetTag.library_asset_id, MixcutAssetTag.tag_id).where(
                            MixcutAssetTag.library_asset_id.in_(targets)
                        )
                    )
                ).all()
            )
            for asset_id in targets:
                for tag_id in tag_ids:
                    if (asset_id, tag_id) not in pairs:
                        self.session.add(MixcutAssetTag(library_asset_id=asset_id, tag_id=tag_id))
            affected = len(targets)
        elif action == "removeTags":
            if targets and tag_ids:
                await self.session.execute(
                    delete(MixcutAssetTag).where(
                        MixcutAssetTag.library_asset_id.in_(targets),
                        MixcutAssetTag.tag_id.in_(list(tag_ids)),
                    )
                )
            affected = len(targets)
        elif action == "remove":
            if targets:
                await self.session.execute(
                    delete(MixcutAssetTag).where(MixcutAssetTag.library_asset_id.in_(targets))
                )
                await self.session.execute(
                    delete(MixcutAsset).where(MixcutAsset.library_asset_id.in_(targets))
                )
                await self.session.execute(
                    delete(MixcutAssetProjection).where(
                        MixcutAssetProjection.library_asset_id.in_(targets)
                    )
                )
            affected = len(targets)
        else:
            affected = 0
        await self.session.commit()
        return MixcutBulkOut(affected=affected)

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
            library_asset_id=row.library_asset_id,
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
                library_asset_id=row.library_asset_id,
                name="素材已失效",
                kind="video",
                category_id=row.category_id,
                tag_ids=list(tag_ids),
                valid=False,
                created_at=row.created_at,
            )
        kind = ref.kind.value
        return MixcutAssetOut(
            library_asset_id=row.library_asset_id,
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
