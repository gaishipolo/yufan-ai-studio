"""任务进度查询（Phase 2 + Phase 5.6）：拆解报告任务与柚柚兔原片下载校验任务。"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.exceptions import NotFound
from modules.teardown.models import TeardownBatchItem, TeardownItem, TeardownReport
from modules.teardown.schema import TeardownJobListOut, TeardownJobOut

TRACKED_STATUSES = ("queued", "running", "failed")
DOWNLOAD_STATUS = {"queued": "queued", "downloading": "running", "failed": "failed"}


class TeardownJobsService:
    """任务进度：列表（拆解排队 / 拆解中 / 下载校验中 / 失败）与单任务详情。"""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    @staticmethod
    def _job_out(report: TeardownReport, title: str) -> TeardownJobOut:
        return TeardownJobOut(
            id=report.id,
            item_id=report.item_id,
            kind="analyze",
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

    async def _download_jobs(self) -> list[TeardownJobOut]:
        rows = list(
            await self.session.scalars(
                select(TeardownBatchItem)
                .where(TeardownBatchItem.state.in_(("pending", "claimed", "failed")))
                .order_by(TeardownBatchItem.updated_at.desc())
                .limit(500)
            )
        )
        jobs: list[TeardownJobOut] = []
        for row in rows:
            info = row.info if isinstance(row.info, dict) else {}
            state = str(info.get("download") or "")
            status = DOWNLOAD_STATUS.get(state)
            if status is None:
                continue
            record = row.record if isinstance(row.record, dict) else {}
            raw_fields = record.get("fields")
            fields = raw_fields if isinstance(raw_fields, dict) else {}
            title = row.title or str(fields.get("视频名称") or "") or row.video_id
            jobs.append(
                TeardownJobOut(
                    id=f"dl-{row.id}",
                    item_id=row.item_id or "",
                    kind="download",
                    batch_id=row.batch_id,
                    video_id=row.video_id,
                    title=title,
                    status=status,
                    stage="download",
                    progress_pct=50 if status == "running" else 0,
                    shots_done=0,
                    shots_total=0,
                    error_message=row.error or "",
                    template_id="",
                    template_name="",
                    created_at=row.created_at,
                    updated_at=row.updated_at,
                    finished_at=None,
                )
            )
        return jobs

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
        jobs = [self._job_out(row, titles.get(row.item_id, "")) for row in rows]
        downloads = await self._download_jobs()
        if wanted:
            downloads = [job for job in downloads if job.status == wanted]
        combined = sorted(
            jobs + downloads,
            key=lambda job: (job.updated_at.isoformat(), job.id),
            reverse=True,
        )[:limit]
        counts = await self._counts()
        for job in downloads:
            if job.status in counts:
                counts[job.status] = int(counts.get(job.status, 0)) + 1
        return TeardownJobListOut(items=combined, counts=counts)

    async def get_job(self, report_id: str) -> TeardownJobOut:
        row = await self.session.get(TeardownReport, report_id)
        if row is None:
            raise NotFound("任务不存在")
        titles = await self._titles([row.item_id])
        return self._job_out(row, titles.get(row.item_id, ""))
