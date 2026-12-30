"""`teardown.analyze`：执行一条拆解报告的后台任务（含 `repair` 失败镜头补跑）。

幂等：只有 `queued` 能 CAS 到 `running`；完成后写 `succeeded` + result，
失败落 `failed` + errorMessage（`repair` 失败则保留原成功报告并追加「补跑失败」warning），
不向队列抛异常（max_attempts=1，重试由用户重新发起一条报告）。
"""

from __future__ import annotations

import asyncio
import contextlib
import copy
import tempfile
import time
import uuid
from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select, update

from core.config import get_settings
from core.logging import get_logger
from core.scheduler import periodic
from db.app_meta import get_json, set_json
from db.base import utcnow
from db.jobs import ACTIVE_JOB_STATUSES, QueuedJob
from db.session import get_session_factory
from infra import get_storage
from infra.llm import ToolLoopLimitError
from infra.queue.base import Job
from modules.teardown.compare import generate_conclusion
from modules.teardown.contracts import report_contract_digest
from modules.teardown.evidence import EVIDENCE_VERSION, build_evidence
from modules.teardown.features import (
    build_item_feature,
    refresh_item_feature_for_report,
    upsert_item_feature,
)
from modules.teardown.insights_agent import (
    limit_error_message,
    load_agent_scope,
    run_agent_turn,
)
from modules.teardown.link_download import LINK_DOWNLOAD_JOB_NAME, process_link_download
from modules.teardown.llm_settings import read_all_feature_states
from modules.teardown.maintenance import delete_report_checkpoints
from modules.teardown.models import (
    TeardownAgentInsight,
    TeardownAgentMessage,
    TeardownAgentThread,
    TeardownBatch,
    TeardownBatchEvent,
    TeardownBatchItem,
    TeardownComparison,
    TeardownItem,
    TeardownReport,
    TeardownReportEvidence,
    TeardownReportOriginal,
    TeardownScript,
    TeardownTag,
    TeardownTagGroup,
    TeardownTemplate,
)
from modules.teardown.pipeline import run_pipeline
from modules.teardown.playback import transcode_for_browser
from modules.teardown.repair import RepairOutcome, run_repair_pipeline
from modules.teardown.resplit import ResplitOutcome, run_resplit_pipeline
from modules.teardown.rules import report_reuse_digest, spec_digest, stored_template_problems
from modules.teardown.script_gen import (
    MAX_REMAKE_DURATION_SEC,
    generate_script,
    script_selection_state,
    split_points,
    validate_shot_selection,
)
from modules.teardown.script_reference import rebuild_report_index
from modules.teardown.search import build_search_text
from modules.teardown.similarity import run_similarity_scan
from modules.teardown.usage import append_usage_run, build_usage_detail
from modules.teardown.youyou_capture import DOWNLOAD_JOB_NAME, process_youyou_download
from modules.teardown.yyt_batch import JOB_YYT_DOWNLOAD, process_yyt_download
from workers import register_handler

logger = get_logger(__name__)


async def _claim(report_id: str, *, stage: str = "preflight") -> bool:
    async with get_session_factory()() as session:
        claimed = await session.execute(
            update(TeardownReport)
            .where(TeardownReport.id == report_id)
            .where(TeardownReport.status == "queued")
            .values(
                status="running",
                stage=stage,
                progress_pct=0,
                shots_done=0,
                error_message="",
                started_at=utcnow(),
                finished_at=None,
                updated_at=utcnow(),
            )
            .execution_options(synchronize_session=False)
        )
        rowcount = getattr(claimed, "rowcount", 0)
        await session.commit()
        return rowcount == 1


async def _load_tag_groups() -> list[dict[str, Any]]:
    async with get_session_factory()() as session:
        groups = list(
            await session.scalars(
                select(TeardownTagGroup).order_by(TeardownTagGroup.sort_order, TeardownTagGroup.id)
            )
        )
        tags = list(
            await session.scalars(
                select(TeardownTag)
                .where(TeardownTag.active.is_(True))
                .order_by(TeardownTag.sort_order, TeardownTag.id)
            )
        )
    by_group: dict[str, list[dict[str, Any]]] = {}
    for tag in tags:
        by_group.setdefault(tag.group_id, []).append(
            {
                "id": tag.id,
                "group_id": tag.group_id,
                "name": tag.name,
                "stage": tag.stage,
                "sort_order": tag.sort_order,
                "active": tag.active,
            }
        )
    return [
        {
            "id": g.id,
            "name": g.name,
            "purpose": g.purpose,
            "selection_mode": g.selection_mode,
            "ai_selectable": g.ai_selectable,
            "sort_order": g.sort_order,
            "tags": by_group.get(g.id, []),
        }
        for g in groups
    ]


def _checkpoint_key(report_id: str) -> str:
    return f"teardown.report.checkpoint.{report_id}"


async def _save_checkpoint(report_id: str, state: dict[str, Any]) -> None:
    """保存拆解中间检查点（app_meta）：失败/中断后「继续拆解」从这里接着跑。"""
    async with get_session_factory()() as session:
        await set_json(
            session,
            _checkpoint_key(report_id),
            state,
            actor="",
            detail="拆解检查点",
        )
        await session.commit()


async def _store_keyframe(report_id: str, shot_index: int, data: bytes) -> str:
    """逐镜头关键帧即时落对象存储；失败只记日志、不阻断拆解。"""
    key = f"teardown/frames/{report_id}/shot-{int(shot_index)}.jpg"
    try:
        await get_storage().put(key, data, content_type="image/jpeg")
        return key
    except Exception as exc:  # noqa: BLE001 - 关键帧失败不影响报告主体
        logger.warning("关键帧写入失败 report=%s shot=%s: %s", report_id, shot_index, exc)
        return ""


async def _store_evidence(report_id: str, outcome: Any) -> None:
    """证据包落库：逐镜头多帧拼图落对象存储并把 stripKey 回填 payload，再写证据行。

    证据包保存失败只记日志、不影响报告主体（结论仍可用，只是缺证据可看）。
    """
    payload = getattr(outcome, "evidence", None)
    if not isinstance(payload, dict):
        return
    payload = copy.deepcopy(payload)
    shots = payload.get("shots")
    by_index: dict[int, dict[str, Any]] = {}
    if isinstance(shots, list):
        for shot in shots:
            if not isinstance(shot, dict):
                continue
            try:
                by_index[int(shot.get("index", -1))] = shot
            except (TypeError, ValueError):
                continue
    strips = getattr(outcome, "strips", None) or {}
    storage = get_storage()
    for shot_index, data in strips.items():
        if not data:
            continue
        entry = by_index.get(int(shot_index))
        if entry is None:
            continue
        frames = entry.get("frames")
        if not isinstance(frames, dict):
            frames = {}
            entry["frames"] = frames
        key = f"teardown/frames/{report_id}/shot-{int(shot_index)}-strip.jpg"
        try:
            await storage.put(key, data, content_type="image/jpeg")
        except Exception as exc:  # noqa: BLE001 - 拼图落存储失败不影响证据其它字段
            logger.warning("镜头拼图写入失败 report=%s shot=%s: %s", report_id, shot_index, exc)
            continue
        frames["stripKey"] = key
    async with get_session_factory()() as session:
        row = await session.get(TeardownReportEvidence, report_id)
        if row is None:
            row = TeardownReportEvidence(
                report_id=report_id, version=EVIDENCE_VERSION, payload=payload
            )
            session.add(row)
        else:
            row.version = EVIDENCE_VERSION
            row.payload = payload
            row.updated_at = utcnow()
        await session.commit()


@contextlib.asynccontextmanager
async def _materialize(storage: Any, storage_key: str) -> AsyncIterator[Path]:
    local = storage.local_path(storage_key)
    if local is not None and await asyncio.to_thread(Path(local).is_file):
        yield Path(local)
        return
    suffix = Path(storage_key).suffix or ".mp4"
    with tempfile.TemporaryDirectory(prefix="teardown-src-") as folder:
        path = Path(folder) / f"input{suffix}"
        with path.open("wb") as handle:
            async for chunk in storage.iter_chunks(storage_key):
                await asyncio.to_thread(handle.write, chunk)
        yield path


async def _update_progress(
    report_id: str,
    stage: str,
    pct: int,
    shots_done: int | None,
    shots_total: int | None,
    models: str | None,
) -> None:
    values: dict[str, Any] = {
        "stage": stage,
        "progress_pct": max(0, min(100, int(pct))),
        "updated_at": utcnow(),
    }
    if shots_done is not None:
        values["shots_done"] = int(shots_done)
    if shots_total is not None:
        values["shots_total"] = int(shots_total)
    if models:
        values["models"] = models[:255]
    async with get_session_factory()() as session:
        await session.execute(
            update(TeardownReport)
            .where(TeardownReport.id == report_id, TeardownReport.status == "running")
            .values(**values)
            .execution_options(synchronize_session=False)
        )
        await session.commit()


async def _fail(report_id: str, message: str) -> None:
    async with get_session_factory()() as session:
        await session.execute(
            update(TeardownReport)
            .where(TeardownReport.id == report_id, TeardownReport.status == "running")
            .values(
                status="failed",
                stage="done",
                progress_pct=100,
                error_message=message[:300],
                finished_at=utcnow(),
                updated_at=utcnow(),
            )
            .execution_options(synchronize_session=False)
        )
        await session.commit()
    await _sync_batch_item(report_id, ok=False, error=message)


async def _sync_batch_item(report_id: str, *, ok: bool, error: str = "") -> None:
    """拆解报告结束后同步批次条目状态（queued → completed / failed）与批次汇总状态。"""

    async with get_session_factory()() as session:
        items = list(
            await session.scalars(
                select(TeardownBatchItem).where(TeardownBatchItem.report_id == report_id)
            )
        )
        if not items:
            return
        batch_ids: set[str] = set()
        for item in items:
            if item.state != "queued":
                continue
            item.state = "completed" if ok else "failed"
            if ok:
                item.error = ""
            else:
                item.error = (error or "拆解失败")[:300]
                item.last_failure = item.error
            item.lease = ""
            batch_ids.add(item.batch_id)
            session.add(
                TeardownBatchEvent(
                    batch_id=item.batch_id,
                    video_id=item.video_id,
                    event="report_succeeded" if ok else "report_failed",
                    note=item.error or "拆解完成",
                    created_by="",
                )
            )
        for batch_id in batch_ids:
            batch = await session.get(TeardownBatch, batch_id)
            if batch is None or batch.status != "running":
                continue
            all_items = list(
                await session.scalars(
                    select(TeardownBatchItem).where(TeardownBatchItem.batch_id == batch_id)
                )
            )
            active = ("pending", "claimed", "queued")
            if any((it.state or "") in active for it in all_items):
                continue
            batch.status = (
                "partial_failed" if any(it.state == "failed" for it in all_items) else "completed"
            )
        await session.commit()


async def _succeed(report_id: str, item_id: str, outcome: Any) -> None:
    result = outcome.result
    shots_total = len(result.get("shots") or [])
    async with get_session_factory()() as session:
        item = await session.get(TeardownItem, item_id)
        report_row = await session.get(TeardownReport, report_id)
        search_text = (
            build_search_text(
                item_id=item_id,
                title=item.title or "",
                yyt_video_id=item.yyt_video_id or "",
                source_meta=item.source_meta,
                result=result,
            )
            if item is not None
            else None
        )
        base_digest = ""
        if report_row is not None:
            base_digest = report_row.template_digest or spec_digest(
                report_row.template_snapshot or {}
            )
        reuse_digest = report_reuse_digest(
            base_digest,
            item.storage_key if item is not None else "",
            (item.ownership_kind or "") if item is not None else "",
        )
        await session.execute(
            update(TeardownReport)
            .where(TeardownReport.id == report_id, TeardownReport.status == "running")
            .values(
                status="succeeded",
                stage="done",
                progress_pct=100,
                shots_done=shots_total,
                shots_total=shots_total,
                result=result,
                reuse_digest=reuse_digest,
                warnings=list(result.get("warnings") or []),
                models=outcome.models[:255],
                contract_digest=report_contract_digest(result),
                usage=int(outcome.usage),
                usage_detail=(
                    build_usage_detail([outcome.usage_run])
                    if getattr(outcome, "usage_run", None)
                    else None
                ),
                error_message="",
                finished_at=utcnow(),
                updated_at=utcnow(),
            )
            .execution_options(synchronize_session=False)
        )
        await session.execute(
            update(TeardownItem)
            .where(TeardownItem.id == item_id)
            .values(
                language=str(result.get("transcript_language") or ""),
                translated=bool(result.get("translated")),
                updated_at=utcnow(),
                **({"search_text": search_text} if search_text is not None else {}),
            )
            .execution_options(synchronize_session=False)
        )
        # 成功后检查点不再需要（续跑只针对失败报告），与报告状态同一事务清理。
        await delete_report_checkpoints(session, [report_id])
        # 成片级内容特征与报告同事务落表：内容复盘按整条标签/字段做跨成片聚合，
        # 现解析 597 份报告的 result JSON 既慢又不稳（重拆后口径会漂）。
        if item is not None and report_row is not None:
            await upsert_item_feature(
                session,
                build_item_feature(
                    item_id=item_id,
                    yyt_video_id=item.yyt_video_id or "",
                    report_id=report_id,
                    template_revision=int(report_row.template_revision or 0),
                    duration_sec=float(item.duration_sec or 0.0),
                    result=result,
                ),
            )
        await rebuild_report_index(
            session, report_id=report_id, item_id=item_id, result=result
        )
        await session.commit()
    await _sync_batch_item(report_id, ok=True)


async def _restore_after_failed_partial(
    report_id: str, message: str, *, prefix: str
) -> None:
    """补跑失败 / 单镜头重拆失败：保留原成功报告（结果/用量不动），追加失败 warning。"""
    warning = f"{prefix}：{message}"[:300]
    started = f"{prefix}："
    async with get_session_factory()() as session:
        row = await session.scalar(
            select(TeardownReport)
            .where(TeardownReport.id == report_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if row is None or row.status != "running":
            return
        result = copy.deepcopy(row.result) if isinstance(row.result, dict) else None
        total_shots = (
            len([s for s in result.get("shots") or [] if isinstance(s, dict)])
            if isinstance(result, dict)
            else int(row.shots_total or 0)
        )
        warnings = [
            str(w) for w in (row.warnings or []) if w and not str(w).startswith(started)
        ]
        warnings.append(warning)
        if isinstance(result, dict):
            result["warnings"] = warnings
            row.result = result
        row.status = "succeeded"
        row.stage = "done"
        row.progress_pct = 100
        row.shots_done = total_shots
        row.shots_total = total_shots
        row.warnings = warnings
        row.error_message = ""
        row.finished_at = utcnow()
        row.updated_at = utcnow()
        await session.commit()


async def _restore_after_failed_repair(report_id: str, message: str) -> None:
    """补跑失败：保留原成功报告（结果/用量不动），追加一条「补跑失败」warning。"""
    await _restore_after_failed_partial(report_id, message, prefix="补跑失败")


async def _update_evidence_after_resplit(report_id: str, outcome: ResplitOutcome) -> None:
    """单镜头重拆后更新证据包：新镜头用新拼图/OCR，未动镜头沿用原证据。"""
    async with get_session_factory()() as session:
        row = await session.get(TeardownReportEvidence, report_id)
        existing_payload = (
            copy.deepcopy(row.payload)
            if row is not None and isinstance(row.payload, dict)
            else {}
        )
    result = outcome.result
    shots = [s for s in result.get("shots") or [] if isinstance(s, dict)]
    storage = get_storage()
    strip_keys: dict[str, str] = {}
    for sid, data in outcome.strips.items():
        if not data:
            continue
        key = f"teardown/frames/{report_id}/{sid}-strip.jpg"
        try:
            await storage.put(key, data, content_type="image/jpeg")
        except Exception as exc:  # noqa: BLE001 - 拼图失败不影响报告主体
            logger.warning("重拆镜头拼图写入失败 report=%s shot=%s: %s", report_id, sid, exc)
            continue
        strip_keys[sid] = key

    old_rows: dict[tuple[float, float], dict[str, Any]] = {}
    for item in existing_payload.get("shots") or []:
        if not isinstance(item, dict):
            continue
        try:
            bounds = (
                round(float(item.get("startSec") or 0.0), 2),
                round(float(item.get("endSec") or 0.0), 2),
            )
        except (TypeError, ValueError):
            continue
        old_rows[bounds] = item

    strip_meta: dict[int, dict[str, Any]] = {}
    ocr_by_index: dict[int, list[dict[str, Any]]] = {}
    strip_key_by_index: dict[int, str] = {}
    for shot in shots:
        try:
            index = int(shot.get("index") or 0)
            bounds = (
                round(float(shot.get("start_sec") or 0.0), 2),
                round(float(shot.get("end_sec") or 0.0), 2),
            )
        except (TypeError, ValueError):
            continue
        sid = str(shot.get("shot_id") or "")
        old_row = old_rows.get(bounds)
        if sid in outcome.strip_meta:
            strip_meta[index] = outcome.strip_meta[sid]
        elif old_row is not None and isinstance(old_row.get("frames"), dict):
            frames = old_row["frames"]
            strip_meta[index] = {
                "positions": frames.get("positions") or [],
                "frameCount": frames.get("count") or 0,
                "frameWidth": frames.get("width") or 0,
            }
        if sid in outcome.ocr_by_id:
            ocr_by_index[index] = outcome.ocr_by_id[sid]
        elif old_row is not None and isinstance(old_row.get("ocr"), list):
            ocr_by_index[index] = old_row["ocr"]
        if sid in strip_keys:
            strip_key_by_index[index] = strip_keys[sid]
        elif old_row is not None and isinstance(old_row.get("frames"), dict):
            old_key = str(old_row["frames"].get("stripKey") or "")
            if old_key:
                strip_key_by_index[index] = old_key

    video_raw = existing_payload.get("video")
    video_payload = video_raw if isinstance(video_raw, dict) else {}
    duration = max((float(s.get("end_sec") or 0.0) for s in shots), default=0.0)
    video = {
        "duration_sec": float(video_payload.get("durationSec") or duration),
        "width": int(video_payload.get("width") or 0),
        "height": int(video_payload.get("height") or 0),
        "fps": float(video_payload.get("fps") or 0.0),
        "has_audio": bool(video_payload.get("hasAudio")),
    }
    existing_asr = existing_payload.get("asr")
    existing_asr = existing_asr if isinstance(existing_asr, dict) else {}
    raw_words: list[dict[str, Any]] = []
    for word in existing_asr.get("words") or []:
        if not isinstance(word, dict):
            continue
        raw_words.append(
            {
                "start_sec": word.get("startSec", word.get("start_sec", 0.0)),
                "end_sec": word.get("endSec", word.get("end_sec", 0.0)),
                "text": str(word.get("text") or ""),
            }
        )
    asr_raw = result.get("asr")
    asr_info = asr_raw if isinstance(asr_raw, dict) else {}
    raw_segments = [
        dict(seg)
        for seg in (result.get("transcript_segments") or [])
        if isinstance(seg, dict)
    ]
    audio_raw = existing_payload.get("audio")
    payload = build_evidence(
        video=video,
        asr_info=asr_info,
        language=str(result.get("transcript_language") or ""),
        translated=bool(result.get("translated")),
        raw_words=raw_words,
        raw_segments=raw_segments,
        shots=shots,
        strip_meta=strip_meta,
        ocr_by_index=ocr_by_index,
        words_source=str(existing_asr.get("wordsSource") or ""),
        audio=audio_raw if isinstance(audio_raw, dict) else None,
    )
    for item in payload.get("shots") or []:
        if not isinstance(item, dict):
            continue
        try:
            index = int(item.get("index") or 0)
        except (TypeError, ValueError):
            continue
        if index in strip_key_by_index and isinstance(item.get("frames"), dict):
            item["frames"]["stripKey"] = strip_key_by_index[index]
    async with get_session_factory()() as session:
        row = await session.get(TeardownReportEvidence, report_id)
        if row is None:
            row = TeardownReportEvidence(
                report_id=report_id, version=EVIDENCE_VERSION, payload=payload
            )
            session.add(row)
        else:
            row.version = EVIDENCE_VERSION
            row.payload = payload
            row.updated_at = utcnow()
        await session.commit()


async def _succeed_resplit(report_id: str, item_id: str, outcome: ResplitOutcome) -> None:
    result = outcome.result
    shots_total = len([s for s in result.get("shots") or [] if isinstance(s, dict)])
    async with get_session_factory()() as session:
        item = await session.get(TeardownItem, item_id)
        search_text = (
            build_search_text(
                item_id=item_id,
                title=item.title or "",
                yyt_video_id=item.yyt_video_id or "",
                source_meta=item.source_meta,
                result=result,
            )
            if item is not None
            else None
        )
        row = await session.get(TeardownReport, report_id)
        existing_usage = int(row.usage or 0) if row is not None else 0
        existing_detail = row.usage_detail if row is not None else None
        merged_usage = existing_usage + int(outcome.usage)
        merged_detail = append_usage_run(existing_detail, outcome.usage_run)
        await session.execute(
            update(TeardownReport)
            .where(TeardownReport.id == report_id, TeardownReport.status == "running")
            .values(
                status="succeeded",
                stage="done",
                progress_pct=100,
                shots_done=shots_total,
                shots_total=shots_total,
                result=result,
                warnings=list(result.get("warnings") or []),
                models=outcome.models[:255],
                contract_digest=report_contract_digest(result),
                usage=merged_usage,
                usage_detail=merged_detail,
                error_message="",
                finished_at=utcnow(),
                updated_at=utcnow(),
            )
            .execution_options(synchronize_session=False)
        )
        await session.execute(
            update(TeardownItem)
            .where(TeardownItem.id == item_id)
            .values(
                language=str(result.get("transcript_language") or ""),
                translated=bool(result.get("translated")),
                updated_at=utcnow(),
                **({"search_text": search_text} if search_text is not None else {}),
            )
            .execution_options(synchronize_session=False)
        )
        await session.execute(
            delete(TeardownReportOriginal).where(
                TeardownReportOriginal.report_id == report_id
            )
        )
        await session.flush()
        for original in outcome.originals:
            session.add(
                TeardownReportOriginal(
                    report_id=report_id,
                    kind=str(original.get("kind") or ""),
                    target_key=str(original.get("target_key") or ""),
                    value=copy.deepcopy(original.get("value")),
                    badge=str(original.get("badge") or ""),
                )
            )
        await delete_report_checkpoints(session, [report_id])
        if row is not None:
            await refresh_item_feature_for_report(
                session,
                item_id=item_id,
                report_id=report_id,
                template_revision=int(row.template_revision or 0),
                result=result,
            )
        await rebuild_report_index(
            session, report_id=report_id, item_id=item_id, result=result
        )
        await session.commit()


async def _succeed_repair(
    report_id: str,
    item_id: str,
    outcome: RepairOutcome,
    original_ids: dict[tuple[str, str], str],
) -> None:
    result = outcome.result
    shots_total = len(result.get("shots") or [])
    async with get_session_factory()() as session:
        item = await session.get(TeardownItem, item_id)
        search_text = (
            build_search_text(
                item_id=item_id,
                title=item.title or "",
                yyt_video_id=item.yyt_video_id or "",
                source_meta=item.source_meta,
                result=result,
            )
            if item is not None
            else None
        )
        row = await session.get(TeardownReport, report_id)
        existing_usage = int(row.usage or 0) if row is not None else 0
        existing_detail = row.usage_detail if row is not None else None
        merged_usage = existing_usage + int(outcome.usage)
        merged_detail = append_usage_run(existing_detail, outcome.usage_run)
        await session.execute(
            update(TeardownReport)
            .where(TeardownReport.id == report_id, TeardownReport.status == "running")
            .values(
                status="succeeded",
                stage="done",
                progress_pct=100,
                shots_done=shots_total,
                shots_total=shots_total,
                result=result,
                warnings=list(result.get("warnings") or []),
                models=outcome.models[:255],
                contract_digest=report_contract_digest(result),
                usage=merged_usage,
                usage_detail=merged_detail,
                error_message="",
                finished_at=utcnow(),
                updated_at=utcnow(),
            )
            .execution_options(synchronize_session=False)
        )
        await session.execute(
            update(TeardownItem)
            .where(TeardownItem.id == item_id)
            .values(
                language=str(result.get("transcript_language") or ""),
                translated=bool(result.get("translated")),
                updated_at=utcnow(),
                **({"search_text": search_text} if search_text is not None else {}),
            )
            .execution_options(synchronize_session=False)
        )
        for (kind, target_key), new_ai in outcome.original_updates.items():
            row_id = original_ids.get((kind, target_key))
            if not row_id:
                continue
            values: dict[str, Any] = {"value": new_ai.get("value")}
            if kind == "video_field":
                values["badge"] = str(new_ai.get("badge") or "")
            await session.execute(
                update(TeardownReportOriginal)
                .where(TeardownReportOriginal.id == row_id)
                .values(**values)
                .execution_options(synchronize_session=False)
            )
        if row is not None:
            await refresh_item_feature_for_report(
                session,
                item_id=item_id,
                report_id=report_id,
                template_revision=int(row.template_revision or 0),
                result=result,
            )
        await rebuild_report_index(
            session, report_id=report_id, item_id=item_id, result=result
        )
        await session.commit()
    await _sync_batch_item(report_id, ok=True)


async def _fail_comparison(comparison_id: str, message: str) -> None:
    async with get_session_factory()() as session:
        await session.execute(
            update(TeardownComparison)
            .where(
                TeardownComparison.id == comparison_id,
                TeardownComparison.status == "running",
            )
            .values(
                status="failed",
                error_message=message[:300],
                finished_at=utcnow(),
                updated_at=utcnow(),
            )
            .execution_options(synchronize_session=False)
        )
        await session.commit()


async def _fail_script(script_id: str, message: str) -> None:
    async with get_session_factory()() as session:
        await session.execute(
            update(TeardownScript)
            .where(TeardownScript.id == script_id, TeardownScript.status == "running")
            .values(
                status="failed",
                error_message=message[:300],
                finished_at=utcnow(),
                updated_at=utcnow(),
            )
            .execution_options(synchronize_session=False)
        )
        await session.commit()


@register_handler("teardown.analyze")
async def analyze_report(job: Job) -> None:
    report_id = str(job.payload.get("reportId") or "").strip()
    repair = bool(job.payload.get("repair"))
    resplit_raw = job.payload.get("resplit")
    resplit = resplit_raw if isinstance(resplit_raw, dict) else None
    resplit_shot_id = (
        str(resplit.get("shotId") or resplit.get("shot_id") or "").strip()
        if resplit is not None
        else ""
    )
    raw_breakpoints = resplit.get("breakpoints") if resplit is not None else None
    resplit_breakpoints = raw_breakpoints if isinstance(raw_breakpoints, list) else []
    if not report_id:
        return
    stage = "resplit" if resplit is not None else ("visual" if repair else "preflight")
    if not await _claim(report_id, stage=stage):
        return

    repair_outcome: RepairOutcome | None = None
    resplit_outcome: ResplitOutcome | None = None
    outcome: Any = None
    try:
        repair_result: dict[str, Any] | None = None
        resplit_result: dict[str, Any] | None = None
        original_ids: dict[tuple[str, str], str] = {}
        originals: list[dict[str, Any]] = []
        resplit_originals: list[dict[str, Any]] = []
        async with get_session_factory()() as session:
            report = await session.get(TeardownReport, report_id)
            if report is None:
                raise RuntimeError("拆解报告不存在")
            item = await session.get(TeardownItem, report.item_id)
            if item is None or not item.storage_key:
                raise RuntimeError("创意视频不存在或没有可读取的源文件")
            item_id = item.id
            storage_key = item.storage_key
            template_spec = dict(report.template_snapshot or {})
            coverage_id = item.cover_seed or "shot"
            ownership = item.ownership_kind or ""
            llm_settings = await read_all_feature_states(session)
            saved_checkpoint = await get_json(session, _checkpoint_key(report_id))
            if resplit is not None:
                if not isinstance(report.result, dict):
                    raise RuntimeError("报告没有可重新拆解的结果")
                resplit_result = copy.deepcopy(report.result)
                original_rows = list(
                    await session.scalars(
                        select(TeardownReportOriginal).where(
                            TeardownReportOriginal.report_id == report_id
                        )
                    )
                )
                resplit_originals = [
                    {
                        "kind": original.kind,
                        "target_key": original.target_key,
                        "value": copy.deepcopy(original.value),
                        "badge": original.badge or "",
                    }
                    for original in original_rows
                ]
            if repair:
                if not isinstance(report.result, dict):
                    raise RuntimeError("报告没有可补跑的结果")
                repair_result = copy.deepcopy(report.result)
                original_rows = list(
                    await session.scalars(
                        select(TeardownReportOriginal).where(
                            TeardownReportOriginal.report_id == report_id
                        )
                    )
                )
                for original in original_rows:
                    original_ids[(original.kind, original.target_key)] = original.id
                    originals.append({"kind": original.kind, "target_key": original.target_key})

        groups = await _load_tag_groups()
        storage = get_storage()
        async with _materialize(storage, storage_key) as video_path:
            if resplit is not None:
                resplit_outcome = await run_resplit_pipeline(
                    video_path,
                    existing_result=resplit_result or {},
                    template_spec=template_spec,
                    tag_groups=groups,
                    shot_id=resplit_shot_id,
                    breakpoints=resplit_breakpoints,
                    progress=lambda stage, pct, done, total, models: _update_progress(
                        report_id, "resplit", pct, done, total, models
                    ),
                    llm_settings=llm_settings,
                    ownership=ownership,
                    coverage_id=coverage_id,
                    existing_originals=resplit_originals,
                )
            elif repair:
                repair_outcome = await run_repair_pipeline(
                    video_path,
                    existing_result=repair_result or {},
                    template_spec=template_spec,
                    tag_groups=groups,
                    progress=lambda stage, pct, done, total, models: _update_progress(
                        report_id, stage, pct, done, total, models
                    ),
                    llm_settings=llm_settings,
                    ownership=ownership,
                    coverage_id=coverage_id,
                    originals=originals,
                )
            else:
                outcome = await run_pipeline(
                    video_path,
                    template_spec=template_spec,
                    tag_groups=groups,
                    progress=lambda stage, pct, done, total, models: _update_progress(
                        report_id, stage, pct, done, total, models
                    ),
                    coverage_id=coverage_id,
                    llm_settings=llm_settings,
                    resume=saved_checkpoint if isinstance(saved_checkpoint, dict) else None,
                    checkpoint=lambda state: _save_checkpoint(report_id, state),
                    store_keyframe=lambda index, data: _store_keyframe(report_id, index, data),
                    ownership=ownership,
                )
        if resplit is not None:
            assert resplit_outcome is not None
            for shot in resplit_outcome.result.get("shots") or []:
                sid = str(shot.get("shot_id") or "")
                data = resplit_outcome.keyframes.get(sid)
                if not sid or not data:
                    continue
                key = f"teardown/frames/{report_id}/{sid}.jpg"
                try:
                    await storage.put(key, data, content_type="image/jpeg")
                except Exception as exc:  # noqa: BLE001 - 关键帧失败不影响报告主体
                    logger.warning(
                        "重拆镜头关键帧写入失败 report=%s shot=%s: %s", report_id, sid, exc
                    )
                    continue
                shot["keyframe_key"] = key
            await _succeed_resplit(report_id, item_id, resplit_outcome)
            try:
                await _update_evidence_after_resplit(report_id, resplit_outcome)
            except Exception as exc:  # noqa: BLE001 - 证据更新失败不影响报告主体
                logger.warning("重新拆解证据包更新失败 report=%s: %s", report_id, exc)
            return
        if repair:
            assert repair_outcome is not None
            await _succeed_repair(report_id, item_id, repair_outcome, original_ids)
            return
        # 证据包落库（逐镜头多帧拼图 + 词级时间/语速/停顿）：失败不影响报告主体
        try:
            await _store_evidence(report_id, outcome)
        except Exception as exc:  # noqa: BLE001
            logger.warning("证据包保存失败 report=%s: %s", report_id, exc)
        # 逐镜头关键帧落对象存储，报告里只存 key（读取时再签短期地址）
        for shot_index, data in outcome.keyframes.items():
            key = f"teardown/frames/{report_id}/shot-{int(shot_index)}.jpg"
            try:
                await storage.put(key, data, content_type="image/jpeg")
            except Exception as exc:  # noqa: BLE001 - 关键帧失败不影响报告主体
                logger.warning("关键帧写入失败 report=%s shot=%s: %s", report_id, shot_index, exc)
                continue
            for shot in outcome.result.get("shots") or []:
                if int(shot.get("index", -1)) == int(shot_index):
                    shot["keyframe_key"] = key
                    break
        await _succeed(report_id, item_id, outcome)
    except asyncio.CancelledError:
        # 队列超时 / 停机取消：外层 wait_for 注入的是 CancelledError（BaseException），
        # 不落 failed 会让报告一直停在 running、前端无限轮询。
        if resplit is not None:
            await asyncio.shield(
                _restore_after_failed_partial(
                    report_id, "重新拆解被中断，已保留原报告", prefix="重新拆解失败"
                )
            )
        elif repair:
            await asyncio.shield(
                _restore_after_failed_repair(report_id, "补跑被中断，已保留原报告")
            )
        else:
            await asyncio.shield(_fail(report_id, "拆解任务被中断，可点击继续拆解"))
        raise
    except Exception as exc:  # noqa: BLE001 - 任务失败要落 failed 让前端可见
        logger.warning("拆解任务失败 report=%s: %s", report_id, exc)
        if resplit is not None:
            await _restore_after_failed_partial(
                report_id, str(exc) or "重新拆解失败", prefix="重新拆解失败"
            )
        elif repair:
            await _restore_after_failed_repair(report_id, str(exc) or "补跑失败")
        else:
            await _fail(report_id, str(exc) or "拆解失败")


@register_handler("teardown.transcode")
async def transcode_item(job: Job) -> None:
    """为上传的非浏览器友好视频生成可播放副本（H.264 8-bit / AAC / faststart）。"""
    item_id = str(job.payload.get("itemId") or "").strip()
    if not item_id:
        return
    async with get_session_factory()() as session:
        item = await session.get(TeardownItem, item_id)
        if item is None or not item.storage_key:
            return
        if item.playback_key and item.playback_status == "ready":
            return
        source_key = item.storage_key
        item.playback_status = "processing"
        item.updated_at = utcnow()
        await session.commit()
    storage = get_storage()
    playback_key = f"teardown/playback/{item_id}.mp4"
    ok = False
    try:
        async with _materialize(storage, source_key) as source_path:
            with tempfile.TemporaryDirectory(prefix="teardown-transcode-") as folder:
                target = Path(folder) / "playback.mp4"
                ok = await asyncio.to_thread(transcode_for_browser, source_path, target)
                if ok:
                    await storage.put_file(playback_key, target, content_type="video/mp4")
    except Exception as exc:  # noqa: BLE001 - 转码失败回退原片，不影响拆解
        logger.warning("拆解视频转码失败 item=%s: %s", item_id, exc)
        ok = False
    async with get_session_factory()() as session:
        row = await session.get(TeardownItem, item_id)
        if row is None:
            if ok:
                with contextlib.suppress(Exception):
                    await storage.delete(playback_key)
            return
        if ok:
            row.playback_key = playback_key
            row.playback_status = "ready"
        else:
            row.playback_status = "failed"
        row.updated_at = utcnow()
        await session.commit()


@register_handler(LINK_DOWNLOAD_JOB_NAME)
async def link_download(job: Job) -> None:
    """抖音分享链接自动下载：分享页解析 → 无水印原片 → 补片入库。"""
    async with get_session_factory()() as session:
        await process_link_download(session, dict(job.payload or {}))


@register_handler("teardown.similarity")
async def similarity_scan(job: Job) -> None:
    """表现分析：相似片段近似扫描（镜头关键帧 dHash + 口播 / 画面文字）。"""
    async with get_session_factory()() as session:
        result = await run_similarity_scan(session)
    logger.info(
        "相似片段扫描完成 items=%s matches=%s",
        result.get("items"),
        result.get("matches"),
    )


@register_handler(DOWNLOAD_JOB_NAME)
async def youyou_download(job: Job) -> None:
    """柚柚兔原片下载：白名单校验 → Range 下载 / 转码版兜底 → 校验 → 入库 → 进入批次拆解。"""

    payload = dict(job.payload or {})
    async with get_session_factory()() as session:
        await process_youyou_download(session, payload)


@register_handler(JOB_YYT_DOWNLOAD)
async def yyt_download(job: Job) -> None:
    """柚柚兔素材明细批量拆解：从素材上游下载原片 → 入库 → 自动发起拆解。"""

    payload = dict(job.payload or {})
    async with get_session_factory()() as session:
        await process_yyt_download(session, payload)


@register_handler("teardown.compare")
async def compare_reports(job: Job) -> None:
    """执行一条拆片对比：读取两份报告 → 文本模型生成差异 → 回写结论。"""
    comparison_id = str(job.payload.get("comparisonId") or "").strip()
    if not comparison_id:
        return
    async with get_session_factory()() as session:
        row = await session.get(TeardownComparison, comparison_id)
        if row is None or row.status != "running":
            return
        left = await session.get(TeardownReport, row.left_report_id)
        right = await session.get(TeardownReport, row.right_report_id)
        if (
            left is None
            or right is None
            or left.status != "succeeded"
            or right.status != "succeeded"
            or not isinstance(left.result, dict)
            or not isinstance(right.result, dict)
        ):
            row.status = "failed"
            row.error_message = "对比的拆解报告不存在或未完成"
            row.finished_at = utcnow()
            await session.commit()
            return
        left_item = await session.get(TeardownItem, left.item_id)
        right_item = await session.get(TeardownItem, right.item_id)
        left_title = left_item.title if left_item is not None else "视频 A"
        right_title = right_item.title if right_item is not None else "视频 B"
        left_result = dict(left.result)
        right_result = dict(right.result)
        llm_settings = await read_all_feature_states(session)

    try:
        conclusion, model = await generate_conclusion(
            left_title=left_title,
            left_result=left_result,
            right_title=right_title,
            right_result=right_result,
            llm_settings=llm_settings,
        )
    except asyncio.CancelledError:
        await asyncio.shield(_fail_comparison(comparison_id, "对比任务被中断，请重新生成"))
        raise
    except Exception as exc:  # noqa: BLE001 - 失败落 failed，不向队列抛
        logger.warning("拆片对比失败 id=%s: %s", comparison_id, exc)
        await _fail_comparison(comparison_id, str(exc))
        return

    async with get_session_factory()() as session:
        await session.execute(
            update(TeardownComparison)
            .where(
                TeardownComparison.id == comparison_id,
                TeardownComparison.status == "running",
            )
            .values(
                status="succeeded",
                conclusion=conclusion,
                model=model[:120],
                error_message="",
                finished_at=utcnow(),
                updated_at=utcnow(),
            )
            .execution_options(synchronize_session=False)
        )
        await session.commit()


@register_handler("teardown.script")
async def generate_script_draft(job: Job) -> None:
    """执行一条同款脚本生成：CAS queued→running，回写 script 或 failed。

    幂等：只有 queued 能抢到 running；任何异常落 failed + errorMessage，不向队列抛
    （max_attempts=1，重试由用户重新发起）。
    """
    script_id = str(job.payload.get("scriptId") or "").strip()
    if not script_id:
        return
    async with get_session_factory()() as session:
        claimed = await session.execute(
            update(TeardownScript)
            .where(TeardownScript.id == script_id, TeardownScript.status == "queued")
            .values(status="running", error_message="", updated_at=utcnow())
            .execution_options(synchronize_session=False)
        )
        rowcount = getattr(claimed, "rowcount", 0)
        await session.commit()
    if rowcount != 1:
        return

    try:
        async with get_session_factory()() as session:
            row = await session.get(TeardownScript, script_id)
            if row is None:
                raise RuntimeError("脚本草稿不存在")
            report = await session.get(TeardownReport, row.report_id)
            if (
                report is None
                or report.status != "succeeded"
                or not isinstance(report.result, dict)
            ):
                raise RuntimeError("拆解报告不存在或未完成")
            item = await session.get(TeardownItem, report.item_id)
            item_title = item.title if item is not None else "参考视频"
            brief = dict(row.brief or {})
            report_result = dict(report.result)
            llm_settings = await read_all_feature_states(session)
        points = split_points(str(brief.get("selling_points") or ""))
        if not points:
            raise ValueError("请填写核心卖点")
        insight_notes = [
            str(note).strip()[:300]
            for note in (brief.get("insight_notes") or [])
            if str(note).strip()
        ][:8]
        raw_indices = brief.get("shot_indices")
        if not isinstance(raw_indices, list):
            raw_indices = []
        raw_ids = brief.get("shot_ids")
        if not isinstance(raw_ids, list):
            raw_ids = []
        stale, stale_error = script_selection_state(report_result, brief)
        if stale:
            raise ValueError(stale_error)
        shot_indices, _shot_ids, selected_total = validate_shot_selection(
            report_result,
            shot_ids=[str(x) for x in raw_ids],
            shot_indices=raw_indices,
        )
        duration_sec = float(brief.get("duration_sec") or 0.0) or selected_total
        if duration_sec < 1.0 or duration_sec > MAX_REMAKE_DURATION_SEC:
            raise ValueError(f"目标时长需在 1～{MAX_REMAKE_DURATION_SEC:g} 秒之间")
        body, model = await generate_script(
            item_title=item_title,
            result=report_result,
            product_name=str(brief.get("product_name") or "我们的产品"),
            points=points,
            audience=str(brief.get("audience") or "目标人群"),
            extra=str(brief.get("extra") or ""),
            duration_sec=duration_sec,
            insight_notes=insight_notes,
            shot_indices=shot_indices,
            llm_settings=llm_settings,
        )
    except asyncio.CancelledError:
        await asyncio.shield(_fail_script(script_id, "脚本生成任务被中断，请重新生成"))
        raise
    except Exception as exc:  # noqa: BLE001 - 任务失败要落 failed 让前端可见
        logger.warning("脚本生成任务失败 script=%s: %s", script_id, exc)
        message = str(exc).strip() or "生成同款脚本失败"
        await _fail_script(script_id, message)
        return

    async with get_session_factory()() as session:
        await session.execute(
            update(TeardownScript)
            .where(TeardownScript.id == script_id, TeardownScript.status == "running")
            .values(
                status="succeeded",
                script=body,
                model=model[:120],
                error_message="",
                finished_at=utcnow(),
                updated_at=utcnow(),
            )
            .execution_options(synchronize_session=False)
        )
        await session.commit()


async def _fail_agent_message(
    message_id: str,
    error: str,
    *,
    duration_ms: int = 0,
    llm_calls: int = 0,
    usage: Any = None,
) -> None:
    async with get_session_factory()() as session:
        row = await session.get(TeardownAgentMessage, message_id)
        if row is None or row.status != "running":
            return
        row.status = "failed"
        row.error_message = (error or "回答失败，请重新提问")[:300]
        row.duration_ms = duration_ms
        row.llm_calls = llm_calls
        if usage is not None:
            row.prompt_tokens = int(getattr(usage, "prompt_tokens", 0) or 0)
            row.completion_tokens = int(getattr(usage, "completion_tokens", 0) or 0)
            row.total_tokens = int(getattr(usage, "total_tokens", 0) or 0)
        row.finished_at = utcnow()
        row.updated_at = utcnow()
        await session.commit()


@register_handler("teardown.insight_agent")
async def insight_agent_turn(job: Job) -> None:
    """执行一轮 AI 洞察问答：范围快照 → 工具回路 → 校验引用 → 回写消息与已存洞察。"""
    message_id = str(job.payload.get("messageId") or "").strip()
    if not message_id:
        return
    started = time.monotonic()
    async with get_session_factory()() as session:
        msg = await session.get(TeardownAgentMessage, message_id)
        if msg is None or msg.status != "running":
            return
        thread = await session.get(TeardownAgentThread, msg.thread_id)
        if thread is None:
            scope = None
            question = ""
            history: list[tuple[str, str]] = []
            llm_settings: dict[str, Any] = {}
        else:
            question = msg.question
            history_rows = list(
                await session.scalars(
                    select(TeardownAgentMessage)
                    .where(
                        TeardownAgentMessage.thread_id == msg.thread_id,
                        TeardownAgentMessage.status == "succeeded",
                        TeardownAgentMessage.turn_index < msg.turn_index,
                    )
                    .order_by(TeardownAgentMessage.turn_index)
                )
            )
            history = [(r.question, r.answer) for r in history_rows if r.answer.strip()]
            scope = await load_agent_scope(
                session,
                product_id=thread.scope_product_id,
                competitor_id=thread.scope_competitor_id,
                ownership_kind=thread.scope_ownership_kind,
                item_ids=list(thread.scope_item_ids or []),
            )
            llm_settings = await read_all_feature_states(session)
    if scope is None:
        await _fail_agent_message(message_id, "对话不存在")
        return
    if not scope.videos:
        await _fail_agent_message(message_id, "当前筛选范围内没有已拆解视频")
        return
    try:
        result = await run_agent_turn(
            scope=scope,
            history=history,
            question=question,
            llm_settings=llm_settings,
        )
    except asyncio.CancelledError:
        await asyncio.shield(
            _fail_agent_message(
                message_id,
                "回答被中断，请重新提问",
                duration_ms=int((time.monotonic() - started) * 1000),
            )
        )
        raise
    except ToolLoopLimitError as exc:
        await _fail_agent_message(
            message_id,
            limit_error_message(exc),
            duration_ms=int((time.monotonic() - started) * 1000),
            llm_calls=exc.rounds,
            usage=exc.usage,
        )
        return
    except Exception as exc:  # noqa: BLE001 - 失败落 failed 让前端可见
        logger.warning("AI 洞察问答失败 message=%s: %s", message_id, exc)
        message = str(exc).strip() or "AI 洞察回答失败，请稍后重试"
        await _fail_agent_message(
            message_id,
            message,
            duration_ms=int((time.monotonic() - started) * 1000),
        )
        return

    async with get_session_factory()() as session:
        row = await session.get(TeardownAgentMessage, message_id)
        if row is None or row.status != "running":
            return
        now = utcnow()
        row.answer = result.answer
        row.cards = result.cards
        row.bad_cites = result.bad_cites
        row.warnings = result.warnings
        row.steps = result.steps
        row.model = result.model[:120]
        row.llm_calls = result.llm_calls
        row.prompt_tokens = result.usage.prompt_tokens
        row.completion_tokens = result.usage.completion_tokens
        row.total_tokens = result.usage.total_tokens
        row.duration_ms = result.duration_ms
        row.status = "succeeded"
        row.error_message = ""
        row.finished_at = now
        row.updated_at = now
        thread_row = await session.get(TeardownAgentThread, row.thread_id)
        if thread_row is not None:
            if not thread_row.title:
                thread_row.title = row.question[:40]
            thread_row.updated_at = now
            if result.saved_title and result.answer.strip():
                session.add(
                    TeardownAgentInsight(
                        id=uuid.uuid4().hex,
                        thread_id=thread_row.id,
                        message_id=row.id,
                        title=result.saved_title[:60],
                        content=result.answer,
                        cards=result.cards,
                        scope_product_id=thread_row.scope_product_id,
                        scope_competitor_id=thread_row.scope_competitor_id,
                        scope_ownership_kind=thread_row.scope_ownership_kind,
                        scope_item_ids=list(thread_row.scope_item_ids or []),
                        model=result.model[:120],
                    )
                )
        await session.commit()


#: 持久队列下回收「没有在途 job 的 running 行」前的宽限期（秒）。
#: 对比 / 洞察对话是「先以 running 落库、提交后再入队」：刚创建的行在队列里
#: 暂时还没有 job，周期补扫（每 60 秒）或别的实例启动不能把它当成崩溃残留。
#: 取得比一轮补扫间隔大得多，入队失败/入队慢都有足够时间落定。
RECOVER_GRACE_SEC = 180.0


async def _active_teardown_job_keys(session: Any) -> set[str]:
    """`queued_jobs` 里还在途（pending / running）的拆解类任务幂等键。"""
    keys = await session.scalars(
        select(QueuedJob.idempotency_key).where(
            QueuedJob.status.in_(ACTIVE_JOB_STATUSES),
            QueuedJob.idempotency_key.is_not(None),
            QueuedJob.idempotency_key.like("teardown.%"),
        )
    )
    return {str(key) for key in keys if key}


def _has_active_job(active_keys: set[str], job_name: str, row_id: str) -> bool:
    """这一行对应的队列任务是否还在途。

    幂等键形如 `<job>:<row_id>` 或 `<job>:<row_id>:resume:<随机>`（续拆 / 补跑 /
    重拆 / 脚本重试），统一按前缀匹配。
    """
    prefix = f"{job_name}:{row_id}"
    return any(key == prefix or key.startswith(f"{prefix}:") for key in active_keys)


async def _recover_orphaned_runs(session: Any, *, persistent: bool) -> None:
    """把「确实没人再做」的中断任务判失败（2026-12-27 审查 P1-1）。

    `persistent=True`（`QUEUE_DRIVER=db`，支持多实例）：只回收 `queued_jobs`
    里已经没有活跃记录（pending / running）的 running 行 —— 别的实例正在跑的任务
    不能因为本实例启动就被判死。还在途的交给队列引擎按租约接管 / 转死信；队列把
    job 判死之后，由启动恢复或周期补扫 `teardown.recover` 收尾。
    `persistent=False`（内存队列，单实例）：队列随进程消失，全部判失败（原行为）。

    持久队列下还有 `RECOVER_GRACE_SEC` 宽限期：只回收 `updated_at` 早于宽限期的
    行 —— 对比 / 洞察对话先以 running 落库、提交后再入队，刚创建的行队列里还
    没有 job，不能被补扫误杀。
    """
    active: set[str] = (
        await _active_teardown_job_keys(session) if persistent else set()
    )
    cutoff = utcnow() - timedelta(seconds=RECOVER_GRACE_SEC)

    async def _fail_rows(
        model: Any,
        status_col: Any,
        statuses: tuple[str, ...],
        job_name: str,
        values: dict[str, Any],
    ) -> None:
        conditions: list[Any] = [status_col.in_(statuses)]
        if persistent:
            stale_ids = [
                row_id
                for row_id in await session.scalars(
                    select(model.id).where(
                        status_col.in_(statuses),
                        model.updated_at <= cutoff,
                    )
                )
                if not _has_active_job(active, job_name, row_id)
            ]
            if not stale_ids:
                return
            conditions.append(model.id.in_(stale_ids))
        await session.execute(
            update(model)
            .where(*conditions)
            .values(**values)
            .execution_options(synchronize_session=False)
        )

    await _fail_rows(
        TeardownReport,
        TeardownReport.status,
        ("running",) if persistent else ("queued", "running"),
        "teardown.analyze",
        {
            "status": "failed",
            "stage": "done",
            "progress_pct": 100,
            "error_message": "拆解任务被中断，可点击继续拆解",
            "finished_at": utcnow(),
            "updated_at": utcnow(),
        },
    )
    await _fail_rows(
        TeardownComparison,
        TeardownComparison.status,
        ("running",),
        "teardown.compare",
        {
            "status": "failed",
            "error_message": "对比任务被中断，请重新生成",
            "finished_at": utcnow(),
            "updated_at": utcnow(),
        },
    )
    await _fail_rows(
        TeardownScript,
        TeardownScript.status,
        ("running",) if persistent else ("queued", "running"),
        "teardown.script",
        {
            "status": "failed",
            "error_message": "脚本生成任务被中断，请重新生成",
            "finished_at": utcnow(),
            "updated_at": utcnow(),
        },
    )
    await _fail_rows(
        TeardownItem,
        TeardownItem.playback_status,
        ("processing",) if persistent else ("pending", "processing"),
        "teardown.transcode",
        {"playback_status": "failed", "updated_at": utcnow()},
    )
    await _fail_rows(
        TeardownAgentMessage,
        TeardownAgentMessage.status,
        ("running",),
        "teardown.insight_agent",
        {
            "status": "failed",
            "error_message": "回答被中断，请重新提问",
            "finished_at": utcnow(),
            "updated_at": utcnow(),
        },
    )


async def recover_interrupted() -> None:
    """进程启动时把「确实没人再做」的中断任务判失败，避免永远「拆解中」。

    内存队列（`QUEUE_DRIVER=memory`）重启即丢任务，`queued` 行同样永远不会有人
    消费；持久队列驱动（`QUEUE_DRIVER=db`）支持多实例，只回收队列里已经没有活跃
    任务的行（见 `_recover_orphaned_runs`），不再误杀别的实例正在跑的任务。
    """
    persistent = get_settings().queue_driver != "memory"
    async with get_session_factory()() as session:
        await _recover_orphaned_runs(session, persistent=persistent)
        # Phase 2：回收过期的批次领取租约（重试次数用尽则判失败），并校验库内模板规则参数。
        now = time.time()
        expired = list(
            await session.scalars(
                select(TeardownBatchItem).where(
                    TeardownBatchItem.state == "claimed",
                    TeardownBatchItem.after <= now,
                )
            )
        )
        for item in expired:
            if (item.attempts or 0) >= 3:
                item.state = "failed"
            else:
                item.state = "pending"
            item.lease = ""
            item.after = 0.0
            item.error = "租约已过期，已回收"
            item.last_failure = item.error
            session.add(
                TeardownBatchEvent(
                    batch_id=item.batch_id,
                    video_id=item.video_id,
                    event="lease_expired",
                    note=item.error,
                    created_by="",
                )
            )
        for template in await session.scalars(select(TeardownTemplate)):
            problems = stored_template_problems(template.spec)
            if problems:
                logger.warning("模板 %s 规则参数异常：%s", template.id, "；".join(problems))
        await session.commit()
        # Phase 6.4：启动校验模板参数 / 词表 / 适配器 / yyt 配置，并落日志 + app_meta
        try:
            from modules.teardown.adapters import seed_sample_adapters
            from modules.teardown.selfcheck import run_checks

            seed_sample_adapters()
            await run_checks(session)
        except Exception as exc:  # noqa: BLE001 - 启动校验失败不阻断启动
            logger.warning("拆解启动校验执行失败：%s", type(exc).__name__)


@periodic("teardown.recover", every=60, immediate=False)
async def sweep_interrupted() -> None:
    """周期补扫：队列把中断任务的 job 转死信后，把对应的 running 行收尾。

    只在持久队列下运行；内存队列的任务生命周期绑在本进程，由启动恢复一次处理。
    幂等：只更新没有在途 job 的 running 行，多实例同时扫结果一致。
    """
    if get_settings().queue_driver == "memory":
        return
    try:
        async with get_session_factory()() as session:
            await _recover_orphaned_runs(session, persistent=True)
            await session.commit()
    except Exception as exc:  # noqa: BLE001 - 补扫失败留待下一轮
        logger.warning("拆解中断任务周期补扫失败：%s", exc)
