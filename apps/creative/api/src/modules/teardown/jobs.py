"""任务进度查询（Phase 2）：把拆解报告当成任务列出排队 / 拆解中 / 失败与进度。"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.exceptions import NotFound
from modules.teardown.models import TeardownItem, TeardownReport
from modules.teardown.schema import TeardownJobListOut, TeardownJobOut

TRACKED_STATUSES = ("queued", "running", "failed")


class TeardownJobsService:
    """任务进度：列表（默认排队 / 拆解中 / 失败）与单任务详情。"""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    @staticmethod
    def _job_out(report: TeardownReport, title: str) -> TeardownJobOut:
        return TeardownJobOut(
            id=report.id,
            item_id=report.item_id,
            title=title,
            status=report.status,
            stage=report.stage or "",
            progress_pct=report.progress_pct or 0,
            shots_done=report.shots_done or 0,
            shots_total=report.shots_total or 0,
            error_message=report.error_message or "",
            template_id=report.template_id or "",
            template_name=report.template_name or "",
            created_at=report.created_at,
            updated_at=report.updated_at,
            finished_at=report.finished_at,
        )

    async def _titles(self, item_ids: Sequence[str]) -> dict[str, str]:
        wanted = [i for i in dict.fromkeys(item_ids) if i]
        if not wanted:
            return {}
        rows = await self.session.execute(
            select(TeardownItem.id, TeardownItem.title).where(TeardownItem.id.in_(wanted))
        )
        return {str(item_id): str(title or "") for item_id, title in rows.all()}

    async def _counts(self) -> dict[str, int]:
        rows = await self.session.execute(
            select(TeardownReport.status, func.count())
            .where(TeardownReport.status.in_(TRACKED_STATUSES))
            .group_by(TeardownReport.status)
        )
        counts = {status: 0 for status in TRACKED_STATUSES}
        for status, count in rows.all():
            counts[str(status)] = int(count)
        return counts

    async def list_jobs(self, *, status: str = "", limit: int = 50) -> TeardownJobListOut:
        wanted = (status or "").strip()
        query = select(TeardownReport)
        if wanted:
            query = query.where(TeardownReport.status == wanted)
        else:
            query = query.where(TeardownReport.status.in_(TRACKED_STATUSES))
        rows = list(
            await self.session.scalars(
                query.order_by(
                    TeardownReport.updated_at.desc(), TeardownReport.created_at.desc()
                ).limit(limit)
            )
        )
        titles = await self._titles([row.item_id for row in rows])
        return TeardownJobListOut(
            items=[self._job_out(row, titles.get(row.item_id, "")) for row in rows],
            counts=await self._counts(),
        )

    async def get_job(self, report_id: str) -> TeardownJobOut:
        row = await self.session.get(TeardownReport, report_id)
        if row is None:
            raise NotFound("任务不存在")
        titles = await self._titles([row.item_id])
        return self._job_out(row, titles.get(row.item_id, ""))
