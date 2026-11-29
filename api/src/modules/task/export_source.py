"""任务模块的导出源：把 `video_tasks` 交给导出功能，但不 import 导出模块。

注册在 `__init__.py` 的 import 期完成（副作用导入）。导出模块只认
`core.ports.export_sources` 的协议，两边互不认识。

数据范围：**只导自己的任务**。有 `task:read:all` 的人能在页面上看别人的任务，
但导出不做这件事——「一键带走全公司数据」是另一种事故，和「能不能看」不是一回事。
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from modules.task.models import TaskFavorite, VideoTask


def _as_datetime(value: object) -> datetime | None:
    """params 从 JSON 列读回来时是 ISO 字符串，这里统一转回 UTC datetime。

    导出层写入时已归一 UTC；旧行或手工塞进来的偏移量在这里也要归一，
    否则 sqlite 的 `DATETIME` 绑定丢掉 tzinfo 后，墙钟会直接和 UTC 列比较。
    """
    if isinstance(value, datetime):
        moment = value
    elif isinstance(value, str) and value:
        try:
            moment = datetime.fromisoformat(value)
        except ValueError:
            return None
    else:
        return None
    if moment.tzinfo is None:
        return moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC)


class TaskExportSource:
    name: str = "tasks"
    label: str = "视频任务"
    columns: tuple[str, ...] = (
        "id",
        "title",
        "status",
        "model",
        "duration_sec",
        "progress",
        "favorited",
        "created_at",
        "finished_at",
        "error_message",
    )
    # 只要 export:read 即可；数据范围由下面那句 where 保证，与权限无关
    permission: str | None = None

    async def fetch(
        self,
        session: AsyncSession,
        *,
        actor_id: str,
        params: dict[str, Any],
        limit: int,
    ) -> list[Sequence[Any]]:
        stmt = select(VideoTask).where(
            VideoTask.author_id == actor_id,
            # 派生任务不是用户「又生成了一条」，导出不能多两行。
            VideoTask.derived_from_task_id.is_(None),
        )

        status = params.get("status")
        if isinstance(status, str) and status:
            stmt = stmt.where(VideoTask.status == status)

        model_id = params.get("model_id")
        if isinstance(model_id, str) and model_id:
            stmt = stmt.where(VideoTask.model_id == model_id)

        since = _as_datetime(params.get("since"))
        if since is not None:
            stmt = stmt.where(VideoTask.created_at >= since)

        until = _as_datetime(params.get("until"))
        if until is not None:
            stmt = stmt.where(VideoTask.created_at < until)

        # 排序键以主键收尾：同一毫秒创建的两行必须有稳定顺序，
        # 否则「截断到 limit」时每次导出的最后几行可能不同。
        stmt = stmt.order_by(VideoTask.created_at.desc(), VideoTask.id.desc())
        # LIMIT 下推：不要把全表拉回进程再切片
        stmt = stmt.limit(limit)

        rows = (await session.execute(stmt)).scalars().all()
        # 收藏按账号存（`task_favorites`），导出的 `favorited` 列同样只看**导出者自己**
        # 的收藏 —— 这一列要是取全局值，等于把别人的收藏习惯混进你的导出文件。
        favorited: set[str] = set()
        if rows:
            favorited = set(
                await session.scalars(
                    select(TaskFavorite.task_id).where(
                        TaskFavorite.user_id == actor_id,
                        TaskFavorite.task_id.in_([r.id for r in rows]),
                    )
                )
            )
        return [
            [
                r.id,
                r.title,
                r.status,
                r.model,
                r.duration_sec,
                r.progress,
                r.id in favorited,
                r.created_at,
                r.finished_at,
                r.error_message,
            ]
            for r in rows
        ]


TASK_EXPORT_SOURCE = TaskExportSource()
