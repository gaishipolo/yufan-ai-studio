"""任务仓储：把 SQL 细节挡在 service 之外。"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sqlalchemy import Select, delete, false, func, or_, select

from core.context import CurrentUser
from core.ports.org_directory import user_ids_matching
from db.repository import BaseRepository
from modules.task.enums import TaskScope, TaskSort, TaskStatus, TaskStatusFilter
from modules.task.models import TaskAssetReference, TaskFavorite, VideoTask
from modules.task.permissions import PERM_READ_ALL
from modules.task.schema import TaskListQuery, TaskStats


class TaskRepository(BaseRepository[VideoTask]):
    model = VideoTask

    async def base_query(
        self,
        query: TaskListQuery,
        actor: CurrentUser,
        *,
        tag_asset_ids: set[str] | None = None,
    ) -> Select[Any]:
        """按范围 / 授权 / 关键词 / 标签过滤，返回未加状态与排序的语句。

        `tag_asset_ids` 是任务模块从 `LibraryLookup.tagged_asset_ids()` 拿到的
        「该标签下可读且在库」的素材 id 集合；这里只按引用索引收窄，不重做
        可见性判定（否则两处口径迟早漂）。空集合 = 该标签没有任何可用素材，
        直接返回空列表（`false()`），不能退化成「不过滤」。

        这里先归一成枚举再做身份比较（`TaskScope(query.scope)`），不要直接依赖
        Pydantic 字段的对象身份：曾经 `CamelModel` 开了 `use_enum_values=True`，
        显式传入的枚举会被转成 str，`query.scope is TaskScope.MINE` 恒为 False，
        作者过滤整个失效（跨用户看到全站任务）。那个配置已删，但这个归一保留——
        调用方传 str 是常态（查询串、JSON），归一比依赖注解更结实。

        数据范围只有**一个开关**：`task:read:all`。没有它时 `all` / `team` 一律
        降级为「只看自己」，与详情、删除的判定完全一致——列表能看见、点进去 403
        是最难排查的一种不一致。
        """
        stmt = select(VideoTask)
        # 派生任务（去字幕版）挂在父卡里切换，不进列表：否则同一段素材会出现两张卡，
        # 用户在任务中心看到「两条任务」而其实只生成过一次。
        stmt = stmt.where(VideoTask.derived_from_task_id.is_(None))

        scope = TaskScope(query.scope)
        can_read_all = actor.has(PERM_READ_ALL)

        if scope is TaskScope.MINE:
            stmt = stmt.where(VideoTask.author_id == actor.id)
        elif not can_read_all:
            # ALL / TEAM 都要求「能看他人数据」；没有该权限时安全降级而不是报错，
            # 保证前端的范围下拉在任何角色下都可用
            stmt = stmt.where(VideoTask.author_id == actor.id)
        # TEAM：团队概念接入后替换为「成员 ID 集合」；当前与 ALL 同义

        if query.only_authorized:
            stmt = stmt.where(VideoTask.downloadable.is_(True))

        keyword = query.keyword.strip()
        if keyword:
            pattern = f"%{keyword}%"
            # 归属人同时认两种口径：建任务时的作者名快照（卡片上显示它，旧名也能
            # 搜到）与身份目录按当前显示名/用户名解析出的 author_id（改名后用新名、
            # 早期快照为空的任务按用户名都能搜到）。和生图来源保持同一口径。
            owner_ids = await user_ids_matching(self.session, keyword)
            owner_terms = [VideoTask.author_id.in_(owner_ids)] if owner_ids else []
            stmt = stmt.where(
                or_(
                    VideoTask.title.ilike(pattern),
                    VideoTask.model.ilike(pattern),
                    VideoTask.id.ilike(pattern),
                    VideoTask.author_name.ilike(pattern),
                    *owner_terms,
                )
            )

        if tag_asset_ids is not None:
            if not tag_asset_ids:
                stmt = stmt.where(false())
            else:
                stmt = stmt.where(
                    VideoTask.id.in_(
                        select(TaskAssetReference.task_id).where(
                            TaskAssetReference.asset_id.in_(tag_asset_ids)
                        )
                    )
                )

        return stmt

    def apply_status(self, stmt: Select[Any], status: TaskStatusFilter) -> Select[Any]:
        if status == TaskStatusFilter.ALL:
            return stmt
        return stmt.where(VideoTask.status == str(status))

    def apply_sort(self, stmt: Select[Any], sort: TaskSort | str) -> Select[Any]:
        match TaskSort(sort):
            # 每条排序都以主键收尾：排序键不唯一时，翻页边界上的行顺序不确定，
            # 会出现「同一条出现在两页」或「哪一页都没有」（R8-06）
            case TaskSort.CREATED_ASC:
                return stmt.order_by(VideoTask.created_at.asc(), VideoTask.id.asc())
            case TaskSort.TITLE_ASC:
                return stmt.order_by(VideoTask.title.asc(), VideoTask.id.asc())
            case _:
                return stmt.order_by(VideoTask.created_at.desc(), VideoTask.id.desc())

    async def count_by_status(self, stmt: Select[Any]) -> TaskStats:
        """一条 group by 拿到各状态计数。

        直接把过滤条件（`whereclause`）搬到聚合语句上，而不是 `stmt.subquery()`
        再套一层——后者会把所有列都塞进子查询，数据量大时是全表宽行扫。
        """
        count_stmt = select(VideoTask.status, func.count())
        if stmt.whereclause is not None:
            count_stmt = count_stmt.where(stmt.whereclause)
        count_stmt = count_stmt.group_by(VideoTask.status)

        rows = (await self.session.execute(count_stmt)).all()

        counts = {str(status): int(total) for status, total in rows}
        return TaskStats(
            all=sum(counts.values()),
            queued=counts.get(TaskStatus.QUEUED.value, 0),
            running=counts.get(TaskStatus.RUNNING.value, 0),
            completed=counts.get(TaskStatus.COMPLETED.value, 0),
            failed=counts.get(TaskStatus.FAILED.value, 0),
            cancelled=counts.get(TaskStatus.CANCELLED.value, 0),
        )

    async def count_in_flight(self, author_id: str) -> int:
        """作者名下还没结束的任务数（queued + running）。

        用来挡「一个人攒几十条任务把队列顶满」。判据与 `is_in_flight` 同一口径
        （两个状态都算在途），但不 import 那个函数：这里是一次查询，用的是
        状态值本身。
        """
        return await self.count(
            select(VideoTask).where(
                VideoTask.author_id == author_id,
                VideoTask.status.in_([TaskStatus.QUEUED.value, TaskStatus.RUNNING.value]),
            )
        )

    async def get_many(self, ids: list[str]) -> list[VideoTask]:
        if not ids:
            return []
        rows = await self.session.scalars(select(VideoTask).where(VideoTask.id.in_(ids)))
        return list(rows)

    async def favorite_task_ids(
        self, user_id: str, task_ids: Sequence[str]
    ) -> set[str]:
        """这一批任务里，`user_id` 收藏了哪几条。

        出参的 `favorited` 是「当前账号」的语义，所以列表每页要按当前 actor 现查
        一次；一次 `IN` 查询取代「每行一次」是这里唯一要小心的地方（24 行 × 一次
        往返在小库看不出来，放大之后就明显了）。
        """
        if not task_ids:
            return set()
        rows = await self.session.scalars(
            select(TaskFavorite.task_id).where(
                TaskFavorite.user_id == user_id,
                TaskFavorite.task_id.in_(list(task_ids)),
            )
        )
        return set(rows)

    async def purge_favorites(self, task_ids: Sequence[str]) -> None:
        """删任务时顺手清掉收藏行（没有外键级联，必须显式清）。"""
        if not task_ids:
            return
        await self.session.execute(
            delete(TaskFavorite).where(TaskFavorite.task_id.in_(list(task_ids)))
        )

    def status_filter(self, base: Select[Any], status: str) -> Select[Any] | None:
        """按状态页签过滤；`attention` 只属于替换任务，通用任务没有对应状态。"""
        if status == "running":
            return base.where(VideoTask.status.in_(["queued", "running"]))
        if status == "attention":
            return None
        if status != "all":
            return base.where(VideoTask.status == status)
        return base

    async def count_candidates(self, base: Select[Any], status: str) -> int:
        """只算条数：统计接口要给出与列表一致的 `total`，但不拉行。"""
        stmt = self.status_filter(base, status)
        return 0 if stmt is None else await self.count(stmt)

    async def feed_candidates(
        self, base: Select[Any], status: str, sort: TaskSort | str, limit: int,
    ) -> tuple[list[VideoTask], int]:
        """合并前取前 offset+limit 条，避免把通用任务全表搬进内存。"""
        stmt = self.status_filter(base, status)
        if stmt is None:
            return [], 0
        total = await self.count(stmt)
        rows = await self.session.scalars(self.apply_sort(stmt, sort).limit(limit))
        return list(rows), total
