"""柚柚兔素材明细 → 批量拆解。

从「柚柚兔数据 · 素材明细」勾选素材直接发起拆解，与浏览器采集 / 上传一样落到
创意拆解库（`teardown_items`），并额外做两件事：

- 把选中行当期的投放指标（消耗 / 成交金额 / ROI / 订单 / 播放…）按
  `teardown_metric_snapshots` 的 yyt 口径写成快照，并按 videoId 绑定到新条目
  （拆解详情「投放数据」与创意库的 消耗 / ROI 列直接可见）；
- 入队下载原片（走 `/yyt/materials/video` 同一上游），下载入库后由
  `backfill_item_source` 自动发起拆解（与其它来源一致）。

去重口径：同一 `yyt_video_id` 已有条目时——

- 有进行中（queued/running）或已成功（succeeded）报告 → 跳过（skipped）；
- 只有失败报告且视频已就绪 → 重新发起拆解（retried）；
- 视频还没就绪（待补片 / 下载失败）→ 重置为 pending 重新入队下载（retried）。
"""

from __future__ import annotations

import re
import tempfile
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.context import CurrentUser
from core.exceptions import BadRequest, Conflict
from core.logging import get_logger
from core.ports.yyt_materials import get_yyt_materials_source
from core.redact import redact_text
from db.base import utcnow
from infra import get_queue
from infra.queue.base import Job
from modules.teardown.contracts import snapshot_contract_digest
from modules.teardown.limits import get_limits
from modules.teardown.metrics import normalize_detail_link, validate_period, yyt_metrics
from modules.teardown.models import TeardownItem, TeardownMetricSnapshot, TeardownReport
from modules.teardown.schema import (
    TeardownYytBatchIn,
    TeardownYytBatchItemOut,
    TeardownYytBatchOut,
    TeardownYytMaterialIn,
)
from modules.teardown.search import refresh_item_search_text
from modules.teardown.service import TeardownService

logger = get_logger(__name__)

JOB_YYT_DOWNLOAD = "teardown.yyt.download"

_VIDEO_ID_RE = re.compile(r"[0-9]{1,20}")
_ASSET_PATH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_./-]*$")
_FILENAME_BAD_RE = re.compile(r'[\\/:*?"<>|\s]+')
_ACTIVE_REPORT = frozenset({"queued", "running"})

# 单条结果状态（前端按此汇总提示）
CREATED = "created"
RETRIED = "retried"
SKIPPED = "skipped"
FAILED = "failed"


def _clean_video_path(value: str) -> str:
    """校验素材原片的相对路径（与 /yyt/materials/video 的 path 参数同口径）。"""
    path = (value or "").strip().lstrip("/")
    if (
        not path
        or ".." in path.split("/")
        or not _ASSET_PATH_RE.match(path)
        or not path.lower().endswith((".mp4", ".m4v", ".mov", ".webm"))
    ):
        return ""
    return path


def _period_text(start: str, end: str) -> str:
    return start if start == end else f"{start} ~ {end}"


def _download_name(vid: str, title: str) -> str:
    stem = _FILENAME_BAD_RE.sub("_", title).strip("._") or f"yyt-{vid}"
    return f"{stem[:120]}.mp4"[:255]


def _result(
    video_id: str, status: str, *, item_id: str = "", message: str = ""
) -> TeardownYytBatchItemOut:
    return TeardownYytBatchItemOut(
        video_id=video_id, item_id=item_id, status=status, message=message
    )


class TeardownYytService:
    """柚柚兔素材明细批量拆解：写投放快照 + 建条目 + 入队下载原片。"""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def batch_teardown(
        self, actor: CurrentUser, payload: TeardownYytBatchIn
    ) -> TeardownYytBatchOut:
        start, end = validate_period(payload.start_date, payload.end_date)
        if not start or not end:
            raise BadRequest("从柚柚兔素材发起拆解时必须填写统计开始日期和结束日期")
        rows: list[TeardownYytMaterialIn] = []
        seen: set[str] = set()
        for row in payload.items:
            vid = row.video_id.strip()
            if not vid or vid in seen:
                continue
            seen.add(vid)
            rows.append(row)
        counts: dict[str, int] = {CREATED: 0, RETRIED: 0, SKIPPED: 0, FAILED: 0}
        results: list[TeardownYytBatchItemOut] = []
        for row in rows:
            vid = row.video_id.strip()
            try:
                result = await self._one(
                    actor,
                    row,
                    vid,
                    start=start,
                    end=end,
                    author_type=payload.author_type,
                    author_id=payload.author_id.strip(),
                    author_name=payload.author_name.strip(),
                    template_id=payload.template_id.strip(),
                )
            except Exception as exc:  # noqa: BLE001 - 单条失败不拖垮整批
                logger.exception("柚柚兔批量拆解单条失败 videoId=%s", vid)
                await self.session.rollback()
                result = _result(
                    vid, FAILED, message=redact_text(str(exc) or "拆解发起失败", 200)
                )
            counts[result.status] = counts.get(result.status, 0) + 1
            results.append(result)
        return TeardownYytBatchOut(
            created=counts.get(CREATED, 0),
            retried=counts.get(RETRIED, 0),
            skipped=counts.get(SKIPPED, 0),
            failed=counts.get(FAILED, 0),
            items=results,
        )

    async def _one(
        self,
        actor: CurrentUser,
        row: TeardownYytMaterialIn,
        vid: str,
        *,
        start: str,
        end: str,
        author_type: int,
        author_id: str,
        author_name: str,
        template_id: str,
    ) -> TeardownYytBatchItemOut:
        if not _VIDEO_ID_RE.fullmatch(vid):
            return _result(vid, FAILED, message="视频 ID 不合法")
        video_path = _clean_video_path(row.video_path)
        # 1) 投放快照：无论条目是否新建都先写入 / 刷新，拆解详情与创意库拿到的
        #    始终是这次勾选时看到的投放数据（区间 = 当前筛选的统计日期）。
        await self._upsert_snapshot(
            actor,
            row,
            vid,
            start=start,
            end=end,
            author_type=author_type,
            author_id=author_id,
            author_name=author_name,
        )
        # 2) 同一柚柚兔视频 ID 的已有拆解条目
        existing = await self.session.scalar(
            select(TeardownItem)
            .where(TeardownItem.yyt_video_id == vid)
            .order_by(TeardownItem.created_at.desc(), TeardownItem.id.desc())
            .limit(1)
        )
        if existing is not None:
            statuses = list(
                await self.session.scalars(
                    select(TeardownReport.status).where(
                        TeardownReport.item_id == existing.id
                    )
                )
            )
            if any(s in _ACTIVE_REPORT for s in statuses):
                await self.session.commit()
                return _result(vid, SKIPPED, item_id=existing.id, message="拆解进行中")
            if any(s == "succeeded" for s in statuses):
                await self.session.commit()
                return _result(vid, SKIPPED, item_id=existing.id, message="已拆解")
            if existing.import_status == "ready" and existing.storage_key:
                # 视频就绪、只有失败报告（或还没有报告）：重新发起一次拆解。
                await self.session.commit()
                try:
                    await TeardownService(self.session).create_report(
                        existing.id, template_id
                    )
                except Conflict:
                    return _result(vid, SKIPPED, item_id=existing.id, message="拆解进行中")
                return _result(vid, RETRIED, item_id=existing.id, message="重新发起拆解")
            # 视频还没就绪：重置为待补片并重新入队下载。
            if not video_path:
                meta = existing.source_meta if isinstance(existing.source_meta, dict) else {}
                video_path = _clean_video_path(str(meta.get("yytVideoPath") or ""))
            if not video_path:
                await self.session.commit()
                return _result(
                    vid, FAILED, item_id=existing.id, message="缺少视频地址，无法下载原片"
                )
            existing.import_status = "pending"
            existing.import_error = ""
            meta = dict(existing.source_meta) if isinstance(existing.source_meta, dict) else {}
            meta["yytVideoPath"] = video_path
            existing.source_meta = meta
            await self.session.commit()
            try:
                await self._enqueue_download(existing.id, video_path, actor.id, template_id)
            except Exception as exc:  # noqa: BLE001 - 入队失败要让条目可见地失败
                existing.import_status = "failed"
                existing.import_error = redact_text(f"下载任务入队失败：{exc}", 300)
                await self.session.commit()
                return _result(
                    vid, FAILED, item_id=existing.id, message="下载任务入队失败，请稍后重试"
                )
            return _result(vid, RETRIED, item_id=existing.id, message="已重新入队下载原片")
        # 3) 没有条目：新建并入队下载原片（下载入库后自动发起拆解）。
        if not video_path:
            await self.session.commit()
            return _result(vid, FAILED, message="缺少视频地址，无法下载原片")
        item_id = uuid.uuid4().hex
        title = (row.file_name or f"柚柚兔素材 {vid}").strip()[:120] or f"柚柚兔素材 {vid}"
        detail_url = normalize_detail_link(row.link_url or "", vid)
        item = TeardownItem(
            id=item_id,
            owner_id=actor.id,
            title=title,
            origin="youyou",
            source_label="柚柚兔素材",
            source_url=detail_url,
            platform="douyoyo",
            author_name=(row.author_name or "").strip()[:80],
            source_meta={
                "videoId": vid,
                "detailUrl": detail_url,
                "yytVideoPath": video_path,
                "teamName": row.team_name[:80],
                "groupName": row.group_name[:80],
                "category": row.category[:255],
                "tags": list(row.tags)[:50],
                "from": "yyt-materials",
            },
            duration_sec=0.0,
            storage_key="",
            playback_key="",
            playback_status="",
            file_name=_download_name(vid, title),
            content_type="video/mp4",
            yyt_video_id=vid,
            match_status="manual",
            import_status="pending",
            import_error="",
            ownership_kind="self",
            competitor_id=None,
            product_id=None,
            cover_seed=f"yy-{item_id[:8]}",
            period=_period_text(start, end)[:80],
        )
        refresh_item_search_text(item)
        self.session.add(item)
        await self.session.commit()
        try:
            await self._enqueue_download(item.id, video_path, actor.id, template_id)
        except Exception as exc:  # noqa: BLE001 - 入队失败要让条目可见地失败
            item.import_status = "failed"
            item.import_error = redact_text(f"下载任务入队失败：{exc}", 300)
            await self.session.commit()
            return _result(vid, FAILED, item_id=item.id, message="下载任务入队失败，请稍后重试")
        return _result(vid, CREATED, item_id=item.id, message="已发起拆解")

    async def _enqueue_download(
        self, item_id: str, video_path: str, actor_id: str, template_id: str
    ) -> None:
        await get_queue().enqueue(
            Job(
                name=JOB_YYT_DOWNLOAD,
                payload={
                    "itemId": item_id,
                    "videoPath": video_path,
                    "actorId": actor_id,
                    "templateId": template_id,
                },
                idempotency_key=f"teardown.yyt.download:{item_id}",
                max_attempts=1,
                timeout_sec=1800,
            )
        )

    async def _upsert_snapshot(
        self,
        actor: CurrentUser,
        row: TeardownYytMaterialIn,
        vid: str,
        *,
        start: str,
        end: str,
        author_type: int,
        author_id: str,
        author_name: str,
    ) -> None:
        fields = row.model_dump(mode="json", by_alias=True)
        snapshot = await self.session.scalar(
            select(TeardownMetricSnapshot).where(
                TeardownMetricSnapshot.source == "yyt",
                TeardownMetricSnapshot.batch_id == "",
                TeardownMetricSnapshot.video_id == vid,
                TeardownMetricSnapshot.period_start == start,
                TeardownMetricSnapshot.period_end == end,
                TeardownMetricSnapshot.author_type == author_type,
                TeardownMetricSnapshot.author_id == author_id,
                TeardownMetricSnapshot.source_sheet == "",
                TeardownMetricSnapshot.row_no == 0,
            )
        )
        if snapshot is None:
            snapshot = TeardownMetricSnapshot(
                source="yyt",
                batch_id="",
                video_id=vid,
                period_start=start,
                period_end=end,
                author_type=author_type,
                author_id=author_id,
                row_no=0,
                source_sheet="",
                excluded="",
                created_by=actor.id,
            )
            self.session.add(snapshot)
        metrics = yyt_metrics(fields)
        snapshot.title = str(fields.get("fileName") or f"柚柚兔 {vid}")[:255]
        snapshot.author_name = str(fields.get("authorName") or author_name or "")[:80]
        snapshot.fields = fields
        snapshot.metrics = metrics
        snapshot.contract_digest = snapshot_contract_digest("yyt", fields, metrics)
        snapshot.fetched_at = utcnow()


async def process_yyt_download(session: AsyncSession, payload: dict[str, Any]) -> None:
    """下载 worker：流式取回柚柚兔素材原片 → 入库 → 自动发起拆解。"""
    item_id = str(payload.get("itemId") or "").strip()
    video_path = _clean_video_path(str(payload.get("videoPath") or ""))
    actor_id = str(payload.get("actorId") or "").strip()
    template_id = str(payload.get("templateId") or "").strip()
    item = await session.get(TeardownItem, item_id)
    if item is None or not video_path:
        return
    if item.import_status == "ready" and item.storage_key:
        return
    max_bytes = get_limits().youyou_max_bytes
    with tempfile.TemporaryDirectory(prefix="teardown-yyt-") as folder:
        dest = Path(folder) / "original.mp4"
        try:
            source = get_yyt_materials_source()
            size = 0
            with dest.open("wb") as handle:
                async for chunk in source.iter_material_video(video_path):
                    size += len(chunk)
                    if size > max_bytes:
                        raise BadRequest(
                            f"原片超过 {max_bytes // (1024 * 1024)}MB 上限"
                        )
                    handle.write(chunk)
            if size <= 0:
                raise BadRequest("原片下载为空")
        except Exception as exc:  # noqa: BLE001 - 下载失败落状态，不抛给队列
            logger.warning("柚柚兔素材原片下载失败 item=%s: %s", item_id, exc)
            item.import_status = "failed"
            item.import_error = redact_text(f"原片下载失败：{exc}", 300)
            await session.commit()
            return
        actor = CurrentUser(
            id=actor_id or item.owner_id, name="", roles=(), permissions=frozenset()
        )
        try:
            await TeardownService(session).backfill_item_source(
                actor,
                item.id,
                local_path=dest,
                file_name=item.file_name or f"yyt-{item.yyt_video_id}.mp4",
                title="",
                content_type="video/mp4",
                analyze_template_id=template_id,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("柚柚兔素材原片入库失败 item=%s: %s", item_id, exc)
            await session.rollback()
            item = await session.get(TeardownItem, item_id)
            if item is not None:
                item.import_status = "failed"
                item.import_error = redact_text(f"原片入库失败：{exc}", 300)
                await session.commit()
            return
    # backfill 已入库并把条目置为 ready；重新读一次拿到最新时长 / storage_key 等字段。
    await session.refresh(item)
    meta = dict(item.source_meta) if isinstance(item.source_meta, dict) else {}
    meta.update(
        {
            "videoId": item.yyt_video_id or meta.get("videoId", ""),
            "mediaMethod": "yyt素材下载",
            "durationSec": round(float(item.duration_sec or 0.0), 2),
        }
    )
    item.source_meta = meta
    await session.commit()
