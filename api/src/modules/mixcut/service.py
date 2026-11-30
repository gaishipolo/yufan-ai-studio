"""剪辑素材库：引用素材库资产，只维护混剪自己的类别与标签。"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import get_settings
from core.context import CurrentUser
from core.ports.library_lookup import (
    LibraryAssetRef,
    LibraryAssetState,
    get_library_lookup,
)
from core.response import Page, PageParams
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
    MixcutAssetTag,
    MixcutCategory,
    MixcutFramework,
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


class MixcutAssetService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.lookup = get_library_lookup()
        self.settings = get_settings()

    async def taxonomy(self) -> MixcutTaxonomyOut:
        category_counts = dict(
            (
                await self.session.execute(
                    select(MixcutAsset.category_id, func.count()).group_by(MixcutAsset.category_id)
                )
            ).all()
        )
        tag_counts = dict(
            (
                await self.session.execute(
                    select(MixcutAssetTag.tag_id, func.count()).group_by(MixcutAssetTag.tag_id)
                )
            ).all()
        )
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
                )
                for row in categories
            ],
            tags=[
                MixcutTagOut(
                    id=row.id,
                    name=row.name,
                    sort_order=row.sort_order,
                    asset_count=int(tag_counts.get(row.id, 0)),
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
        stmt = select(MixcutAsset).order_by(MixcutAsset.created_at.desc())
        if category_id:
            stmt = stmt.where(MixcutAsset.category_id == category_id)
        if tag_ids:
            tagged = select(MixcutAssetTag.library_asset_id).where(
                MixcutAssetTag.tag_id.in_(list(tag_ids))
            )
            stmt = stmt.where(MixcutAsset.library_asset_id.in_(tagged))
        rows = (await self.session.scalars(stmt)).all()
        if not rows:
            return Page.create([], 0, params)

        ids = [row.library_asset_id for row in rows]
        refs = await self.lookup.get_many(self.session, ids)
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

        needle = (keyword or "").strip().casefold()
        items: list[MixcutAssetOut] = []
        for row in rows:
            ref = refs.get(row.library_asset_id)
            if needle and (ref is None or needle not in ref.name.casefold()):
                continue
            item = self._to_out(
                row,
                ref=ref,
                tag_ids=tags_by_asset.get(row.library_asset_id, []),
            )
            if invalid is not None and item.valid == invalid:
                continue
            items.append(item)

        total = len(items)
        start = (params.page - 1) * params.page_size
        return Page.create(items[start : start + params.page_size], total, params)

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

        ref = (await self.lookup.get_many(self.session, [library_asset_id])).get(library_asset_id)
        current_tags = list(
            await self.session.scalars(
                select(MixcutAssetTag.tag_id).where(
                    MixcutAssetTag.library_asset_id == library_asset_id
                )
            )
        )
        return self._to_out(row, ref=ref, tag_ids=current_tags)

    async def remove_asset(self, library_asset_id: str) -> None:
        row = await self.session.get(MixcutAsset, library_asset_id)
        if row is None:
            raise MixcutAssetNotFound()
        await self.session.execute(
            delete(MixcutAssetTag).where(MixcutAssetTag.library_asset_id == library_asset_id)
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
            id=row.id, name=row.name, sort_order=row.sort_order, asset_count=count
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
        if count:
            raise MixcutTaxonomyInUse(details={"assetCount": count})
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
        return MixcutTagOut(id=row.id, name=row.name, sort_order=row.sort_order, asset_count=count)

    async def delete_tag(self, tag_id: str) -> None:
        row = await self.session.get(MixcutTag, tag_id)
        if row is None:
            raise MixcutTagNotFound()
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
            affected = len(targets)
        else:
            affected = 0
        await self.session.commit()
        return MixcutBulkOut(affected=affected)

    async def list_frameworks(self, actor: CurrentUser) -> list[MixcutFrameworkOut]:
        stmt = select(MixcutFramework).order_by(MixcutFramework.updated_at.desc())
        if not actor.has("mixcut:framework:manage:any"):
            stmt = stmt.where(MixcutFramework.owner_id == actor.id)
        rows = (await self.session.scalars(stmt)).all()
        return [self._framework_out(row) for row in rows]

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
        try:
            validate_segment_keys(config.segments)
        except ValueError as exc:
            raise MixcutInvalidFramework(details={"reason": str(exc)}) from exc

        categories = set(await self.session.scalars(select(MixcutCategory.id)))
        tags = set(await self.session.scalars(select(MixcutTag.id)))
        manual_ids = {
            asset_id
            for segment in config.segments
            if segment.mode == "manual"
            for asset_id in segment.asset_ids
        }
        rows = {
            row.library_asset_id: row
            for row in (
                await self.session.scalars(
                    select(MixcutAsset).where(MixcutAsset.library_asset_id.in_(manual_ids))
                )
            ).all()
        }
        for segment in config.segments:
            if segment.category_id not in categories:
                raise MixcutInvalidFramework(
                    details={"segment": segment.key, "categoryId": segment.category_id}
                )
            missing_tags = [tag_id for tag_id in segment.tag_ids if tag_id not in tags]
            if missing_tags:
                raise MixcutInvalidFramework(
                    details={"segment": segment.key, "tagIds": missing_tags}
                )
            if segment.mode == "manual":
                if not segment.asset_ids:
                    raise MixcutInvalidFramework(
                        details={"segment": segment.key, "reason": "手动段至少选一条素材"}
                    )
                for asset_id in segment.asset_ids:
                    row = rows.get(asset_id)
                    if row is None or row.category_id != segment.category_id:
                        raise MixcutInvalidFramework(
                            details={"segment": segment.key, "assetId": asset_id}
                        )

    def _require_framework_access(self, row: MixcutFramework, actor: CurrentUser) -> None:
        if row.owner_id != actor.id and not actor.has("mixcut:framework:manage:any"):
            raise MixcutFrameworkForbidden()

    def _framework_out(self, row: MixcutFramework) -> MixcutFrameworkOut:
        return MixcutFrameworkOut(
            id=row.id,
            name=row.name,
            owner_id=row.owner_id,
            config=MixcutFrameworkConfig.model_validate(row.config),
            created_at=row.created_at,
            updated_at=row.updated_at,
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
        *,
        ref: LibraryAssetRef | None,
        tag_ids: Sequence[str],
    ) -> MixcutAssetOut:
        preview = None
        stream = None
        valid = False
        name = "素材已失效"
        kind = "video"
        duration = None
        width = None
        height = None
        has_audio = False
        if ref is not None:
            prefix = self.settings.api_prefix
            valid = ref.state != LibraryAssetState.TRASH
            name = ref.name
            kind = ref.kind.value
            duration = ref.duration_ms / 1000 if ref.duration_ms else None
            width = ref.width or None
            height = ref.height or None
            has_audio = ref.has_audio
            if ref.cover_key:
                preview = f"{prefix}/library/assets/{row.library_asset_id}/thumbnail"
            if kind == "video":
                stream = f"{prefix}/library/assets/{row.library_asset_id}/stream"
        return MixcutAssetOut(
            library_asset_id=row.library_asset_id,
            name=name,
            kind=kind,
            duration_sec=duration,
            width=width,
            height=height,
            has_audio=has_audio,
            cover_url=preview,
            stream_url=stream,
            category_id=row.category_id,
            tag_ids=list(tag_ids),
            valid=valid,
            created_at=row.created_at,
        )


__all__ = [
    "DEFAULT_CATEGORIES",
    "MixcutAssetService",
    "bootstrap",
    "seed_defaults",
]
