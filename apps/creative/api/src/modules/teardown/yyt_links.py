"""拆解侧对外的柚柚兔成片关联查询：按 yyt_video_id 找最新拆解报告。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from sqlalchemy import select

from core.ports.teardown_reports import TeardownReportRef, register_teardown_reports_source
from db.session import get_session_factory
from modules.teardown.models import TeardownItem, TeardownReport


class _TeardownReportsSource:
    async def latest_reports_by_video_ids(
        self, video_ids: Sequence[str]
    ) -> Mapping[str, TeardownReportRef]:
        ids = list(dict.fromkeys(str(v).strip() for v in video_ids if str(v).strip()))
        if not ids:
            return {}
        async with get_session_factory()() as session:
            items = (
                await session.execute(
                    select(
                        TeardownItem.id,
                        TeardownItem.title,
                        TeardownItem.yyt_video_id,
                        TeardownItem.storage_key,
                        TeardownItem.playback_key,
                    )
                    .where(TeardownItem.yyt_video_id.in_(ids))
                    .order_by(TeardownItem.created_at.asc())
                )
            ).all()
            if not items:
                return {}
            item_info: dict[str, tuple[str, str, str, str, str]] = {}
            for item_id, title, video_id, storage_key, playback_key in items:
                # 同一视频若有多条条目，后建的覆盖先建的
                item_id_text = str(item_id)
                storage_text = str(storage_key or "")
                item_info[item_id_text] = (
                    str(video_id or ""),
                    str(title or ""),
                    storage_text,
                    str(playback_key or ""),
                    f"teardown/covers/{item_id_text}.jpg" if storage_text else "",
                )
            reports = (
                await session.execute(
                    select(
                        TeardownReport.id,
                        TeardownReport.item_id,
                        TeardownReport.status,
                        TeardownReport.created_at,
                    )
                    .where(TeardownReport.item_id.in_(list(item_info)))
                    .order_by(TeardownReport.created_at.asc())
                )
            ).all()
        latest_any: dict[str, tuple[str, str]] = {}
        latest_ok: dict[str, tuple[str, str]] = {}
        for report_id, item_id, status, _created in reports:
            key = str(item_id)
            state = str(status or "")
            latest_any[key] = (str(report_id), state)
            if state == "succeeded":
                latest_ok[key] = (str(report_id), state)
        result: dict[str, TeardownReportRef] = {}
        for item_id, (video_id, title, storage_key, playback_key, cover_key) in item_info.items():
            if not video_id:
                continue
            report_id, status = latest_ok.get(item_id) or latest_any.get(item_id) or ("", "")
            result[video_id] = TeardownReportRef(
                video_id=video_id,
                item_id=item_id,
                title=title,
                report_id=report_id,
                status=status,
                storage_key=storage_key,
                playback_key=playback_key,
                cover_key=cover_key,
            )
        return result


register_teardown_reports_source(_TeardownReportsSource())
