"""`LibraryLookup` 注入口的 SQL 实现。

模板 / 任务 / 选择器在并存期要问「这个 v2 资产还在不在、是什么」，
但它们不能 import 本模块，所以由这里注册。

与旧 `AssetLookup` 并行存在，回答的是**两套 id 空间**的问题：拿旧 id 来查会
得到空结果，这是对的——把两套合并成「先查 A 再查 B」会让调用方无法判断
自己拿到的到底是哪一边的对象。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.context import CurrentUser
from core.ports.library_lookup import (
    LibraryAssetKind,
    LibraryAssetRef,
    LibraryAssetState,
    LibraryLookup,
    LibraryTagDimension,
    LibraryTagValue,
    LibraryTextRef,
    LibraryVisibility,
    register_library_lookup,
)
from core.serving import Served
from modules.library.access import all_groups, readable_clause, readable_rows
from modules.library.models import (
    LibraryAsset,
    LibraryAssetTag,
    LibraryTag,
    LibraryTextVersion,
)
from modules.library.tags import all_tags, tag_filter_clause, tag_ids_by_asset

__all__ = ["SqlLibraryLookup", "lookup", "install"]

#: 候选窗口 = `limit` × 这个倍数。见 `find_ids()` 的 docstring：可读性只能逐行判，
#: 窗口太窄会让「过滤完的条数」取决于别人的库有多大。
_CANDIDATE_FACTOR = 5
#: 单页最小条数。`limit=1` 时乘出来的窗口太小，一次只看 5 条就翻页很浪费。
_MIN_PAGE = 50
#: 翻页上限。再大就退化成「把整张表拉进内存」，而调用方要的只是几十个 id。
_MAX_CANDIDATES = 500


def _allowed_tag_ids(
    rows: Sequence[LibraryTag], dimension_ids: Sequence[str]
) -> set[str]:
    """按一级维度算出「能显示」的标签 id 集合。

    规则只有一条：**一条标签归哪个维度，看它的父**。二级取值的父是维度；
    孤立的一级（没有下级）没有父，就归它自己 —— 它本身是个能打标的词。

    没有配置维度 = 不过滤（全给）：配置是收窄工具，没配就保持原样，
    而不是让卡片一个标签都不显示。
    """
    wanted = {item for item in dimension_ids if item}
    if not wanted:
        return {row.id for row in rows}
    parents = {row.parent_id for row in rows if row.parent_id}
    allowed: set[str] = set()
    for row in rows:
        if row.parent_id:
            if row.parent_id in wanted:
                allowed.add(row.id)
            continue
        # 一级：有下级的是维度本身（显示的是它下面的取值，不是它）；
        # 没有下级的那一种才是能直接打的词。
        if row.id in wanted and row.id not in parents:
            allowed.add(row.id)
    return allowed


class SqlLibraryLookup(LibraryLookup):
    async def readable_ids(
        self, session: AsyncSession, actor: CurrentUser, asset_ids: Sequence[str]
    ) -> set[str]:
        # 判据在 `access.readable_rows`（含小组判定与「可见封装的成员」），
        # 这里只转发：换个地方重写一份，第一处漂的永远是「小组共享」。
        rows = await readable_rows(session, list(asset_ids), actor, via_pack=True)
        return set(rows)

    async def readable_asset_id_query(
        self, session: AsyncSession, actor: CurrentUser
    ) -> Select[Any]:
        """`SELECT library_assets.id`：actor 可读的 active 资产（含可见封装成员）。

        判据复用 `access.readable_clause`（与 `readable_ids`/`can_read` 同源），
        这里只补上 active 与未删除这两个行级前提。
        """
        groups = await all_groups(session, actor)
        return select(LibraryAsset.id).where(
            LibraryAsset.state == "active",
            LibraryAsset.deleted_at.is_(None),
            readable_clause(actor, groups),
        )

    async def referenced_stream(
        self, session: AsyncSession, asset_id: str, actor: CurrentUser
    ) -> Served:
        from infra import get_storage
        from modules.library.service import LibraryService

        return await LibraryService(session, get_storage()).referenced_stream(asset_id, actor)

    async def referenced_thumbnail(self, session: AsyncSession, asset_id: str) -> Served:
        from infra import get_storage
        from modules.library.service import LibraryService

        return await LibraryService(session, get_storage()).referenced_thumbnail(asset_id)

    async def get_many(
        self, session: AsyncSession, asset_ids: Sequence[str]
    ) -> Mapping[str, LibraryAssetRef]:
        wanted = [asset_id for asset_id in dict.fromkeys(asset_ids) if asset_id]
        if not wanted:
            return {}
        rows = (
            await session.scalars(select(LibraryAsset).where(LibraryAsset.id.in_(wanted)))
        ).all()
        return {
            row.id: LibraryAssetRef(
                id=row.id,
                owner_id=row.owner_id,
                kind=LibraryAssetKind(row.kind),
                name=row.name,
                state=LibraryAssetState(row.state),
                visibility=LibraryVisibility(row.visibility),
                purpose=row.purpose or "",
                mime_type=row.mime_type,
                storage_key=row.storage_key,
                cover_key=row.cover_key,
                size_bytes=row.size_bytes,
                sha256=row.sha256 or "",
                width=row.width,
                height=row.height,
                duration_ms=int(row.duration * 1000) if row.duration else None,
                has_audio=row.has_audio,
            )
            for row in rows
        }

    async def read_text_many(
        self, session: AsyncSession, actor: CurrentUser, asset_ids: Sequence[str]
    ) -> Mapping[str, LibraryTextRef]:
        """文本正文快照。**判据只有 `readable_rows` 一份**：共享出去的都算，
        失权的一律不返回，调用方按缺失报错而不是
        「查不到就当没引用」把别人的私有文案跳过。

        正文来自 `library_text_versions` 的最新版，不读 blob：注入发生在提交期，
        那时候不该再为每条引用开一次对象存储的读。版本行是行内不可变快照，
        编辑资产不会改写它，重试拿到的是同一段正文。
        """
        wanted = [asset_id for asset_id in dict.fromkeys(asset_ids) if asset_id]
        if not wanted:
            return {}
        rows = await readable_rows(session, wanted, actor, via_pack=True)
        text_ids = [
            asset_id
            for asset_id, row in rows.items()
            if row.kind == "text" and row.state == "active"
        ]
        if not text_ids:
            return {}
        versions = (
            await session.scalars(
                select(LibraryTextVersion).where(
                    LibraryTextVersion.asset_id.in_(text_ids)
                )
            )
        ).all()
        latest: dict[str, LibraryTextVersion] = {}
        for version in versions:
            current = latest.get(version.asset_id)
            if current is None or version.version > current.version:
                latest[version.asset_id] = version
        return {
            asset_id: LibraryTextRef(
                id=asset_id,
                name=rows[asset_id].name,
                version=version.version,
                sha256=version.sha256,
                content=version.content,
                size_bytes=version.size_bytes,
            )
            for asset_id, version in latest.items()
        }

    async def tag_dimensions(
        self, session: AsyncSession
    ) -> Sequence[LibraryTagDimension]:
        """一级标签及其二级取值。

        一级 = `parent_id` 为空；二级 = `parent_id` 指向它。一级没有下级时
        （删掉维度后它的取值被提升上来）照样列出来 —— 那不是维度，是个能
        直接打在素材上的词，配置页要能选到它。
        """
        rows = await all_tags(session)
        children: dict[str, list[LibraryTag]] = {}
        for row in rows:
            if row.parent_id:
                children.setdefault(row.parent_id, []).append(row)
        dimensions: list[LibraryTagDimension] = []
        for row in rows:
            if row.parent_id:
                continue
            dimensions.append(
                LibraryTagDimension(
                    id=row.id,
                    name=row.name,
                    values=tuple(
                        LibraryTagValue(id=child.id, name=child.name)
                        for child in children.get(row.id, ())
                    ),
                )
            )
        return dimensions

    async def tag_names(
        self,
        session: AsyncSession,
        asset_ids: Sequence[str],
        *,
        dimension_ids: Sequence[str] = (),
    ) -> Mapping[str, list[str]]:
        """素材身上的标签名（短名）。

        判据与 get_many 同源：只认库里真实挂着的（library_asset_tags 关联表），
        标签已被删掉的出现。顺序跟随素材上的挂载顺序。

        `dimension_ids` 给了就只给这些一级维度下的标签（规则见端口说明）。
        """
        by_asset = await tag_ids_by_asset(session, asset_ids)
        if not by_asset:
            return {}
        rows = await all_tags(session)
        names = {tag.id: tag.name for tag in rows}
        allowed = _allowed_tag_ids(rows, dimension_ids)
        result: dict[str, list[str]] = {}
        for asset_id, tag_ids in by_asset.items():
            picked = [
                names[tag_id]
                for tag_id in tag_ids
                if tag_id in names and tag_id in allowed
            ]
            if picked:
                result[asset_id] = picked
        return result

    async def tagged_asset_ids(
        self, session: AsyncSession, actor: CurrentUser, tag_id: str
    ) -> set[str]:
        """该标签下、actor 可读且在库的资产 id。

        可见性**完全复用** `readable_rows(via_pack=True)`（与任务卡 `materialTags`
        同源，含「通过对当前账号可见的封装才能读」的成员）；不另写一套 SQL 条件，
        否则封装成员这一支迟早漂成「卡片看得到标签、筛选筛不出」。
        """
        if not tag_id:
            return set()
        # 可见性含「通过对当前账号可见的封装才能读」的成员，只能逐行判
        # （`readable_rows(via_pack=True)`），所以候选 id 会先取回 Python。
        # 单标签素材量接近 sqlite 32766 / PG 65535 个绑定参数时，任务侧的
        # `IN (...)` 会触碰方言上限；彻底改法是在 `access.py` 抽一条
        # pack-aware 的可见性 SQL，再由任务侧用子查询衔接（见本轮报告 R2）。
        candidate_ids = list(
            (
                await session.scalars(
                    select(LibraryAssetTag.asset_id)
                    .where(LibraryAssetTag.tag_id == tag_id)
                    .distinct()
                )
            ).all()
        )
        readable = await readable_rows(
            session, candidate_ids, actor, via_pack=True
        )
        return {
            asset_id
            for asset_id, row in readable.items()
            if row.state == "active" and row.deleted_at is None
        }

    async def used_tag_dimensions(
        self,
        session: AsyncSession,
        actor: CurrentUser,
        asset_ids: Sequence[str],
        *,
        dimension_ids: Sequence[str] = (),
    ) -> Sequence[LibraryTagDimension]:
        """资产实际用到的维度/取值；空 values 表示孤立一级叶子。"""
        wanted = [asset_id for asset_id in dict.fromkeys(asset_ids) if asset_id]
        if not wanted:
            return ()
        readable = await readable_rows(session, wanted, actor, via_pack=True)
        visible_ids = [
            asset_id
            for asset_id, row in readable.items()
            if row.state == "active" and row.deleted_at is None
        ]
        if not visible_ids:
            return ()
        rows = await session.scalars(
            select(LibraryAssetTag.tag_id)
            .where(LibraryAssetTag.asset_id.in_(visible_ids))
            .distinct()
        )
        used = set(rows.all())
        if not used:
            return ()
        vocab = await all_tags(session)
        children: dict[str, list[LibraryTag]] = {}
        for row in vocab:
            if row.parent_id:
                children.setdefault(row.parent_id, []).append(row)
        configured = {item for item in dimension_ids if item}
        result: list[LibraryTagDimension] = []
        for row in vocab:
            if row.parent_id:
                continue
            if configured and row.id not in configured:
                continue
            child_rows = children.get(row.id)
            if child_rows:
                values = tuple(
                    LibraryTagValue(id=child.id, name=child.name)
                    for child in child_rows
                    if child.id in used
                )
                if values:
                    result.append(
                        LibraryTagDimension(id=row.id, name=row.name, values=values)
                    )
                continue
            # 孤立一级：没有下级，它本身就是能直接筛选的叶子。
            if row.id in used:
                result.append(LibraryTagDimension(id=row.id, name=row.name, values=()))
        return result

    async def find_ids(
        self,
        session: AsyncSession,
        actor: CurrentUser,
        *,
        kind: LibraryAssetKind | None = None,
        tag_ids: Sequence[str] = (),
        owner_id: str | None = None,
        limit: int = 50,
    ) -> list[str]:
        """按条件列 id。`state=active` 是硬过滤，`tag_ids` 按维度筛选。

        判据与 `GET /library/selection` 同口径（同一张表、同一套标签展开、
        同一条 `readable_rows`），差别只是这里只回 id：调用方（演示数据、导入器）
        拿着 id 还要自己决定挑哪几张，先取 24 份元数据纯属浪费。

        **分页捞到够为止**：可读性是逐行判的（`readable_rows` 要查小组），压不进
        这一条 SQL，所以只能「取一批 → 过滤 → 不够再取」。只取一次的话，
        「凑到几条」取决于库里别人有多少资产排在前面——调用方会静默拿到一个偏短的
        列表（演示数据少一半，而且不报错）。翻页上限 `_MAX_CANDIDATES` 兜住
        「整库都不可读」这种极端情况，避免扫全表。
        """
        picked: list[str] = []
        offset = 0
        page_size = max(limit * _CANDIDATE_FACTOR, _MIN_PAGE)
        # 标签条件只算一次：它在循环里每轮都要查一次标签表，而结果与 offset 无关。
        tag_clause = (
            tag_filter_clause(await all_tags(session), tag_ids) if tag_ids else None
        )
        while len(picked) < limit and offset < _MAX_CANDIDATES:
            query = select(LibraryAsset.id).where(LibraryAsset.state == "active")
            if kind is not None:
                query = query.where(LibraryAsset.kind == kind.value)
            if owner_id:
                query = query.where(LibraryAsset.owner_id == owner_id)
            if tag_clause is not None:
                query = query.where(tag_clause)
            page = list(
                (
                    await session.scalars(
                        query.order_by(LibraryAsset.created_at, LibraryAsset.id)
                        .offset(offset)
                        .limit(page_size)
                    )
                ).all()
            )
            if not page:
                break
            readable = await readable_rows(session, page, actor, via_pack=True)
            picked.extend(asset_id for asset_id in page if asset_id in readable)
            offset += len(page)
        return picked[:limit]


lookup = SqlLibraryLookup()


def install() -> None:
    """import 期挂到注入口。幂等——每次传的是同一个实例。"""
    register_library_lookup(lookup)
