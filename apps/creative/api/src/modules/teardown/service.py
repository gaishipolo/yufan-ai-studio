"""创意拆解业务服务：词表/模板读取、创意视频登记、报告创建/读取/改标签。

所有事务边界都在本层：提交后返回、入队失败时把报告落为 failed。
"""

from __future__ import annotations

import asyncio
import copy
import json
import re
import shutil
import tempfile
import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote

from sqlalchemy import and_, delete, func, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from core.context import CurrentUser
from core.exceptions import BadRequest, Conflict, NotFound, Unavailable, UpstreamError
from core.logging import get_logger
from core.ports.org_directory import user_names
from core.ports.user_workbench import user_workbench_config
from core.redact import redact_data
from core.template_spec.prompt_pack import build_prompt_template_payload
from db.app_meta import get_json, set_json
from db.base import utcnow
from infra import get_queue, get_storage
from infra.queue.base import Job
from infra.storage.media_url import browser_media_url
from modules.teardown import youmi
from modules.teardown.builtin import G_CUSTOM, G_FORM, G_TECH_END, G_TECH_MID, G_TECH_OPEN
from modules.teardown.capture import (
    build_capture_meta,
    is_valid_fingerprint,
    normalize_capture_payload,
)
from modules.teardown.clips import ClipError, cut_clip
from modules.teardown.compare import result_fingerprint
from modules.teardown.evidence import EVIDENCE_VERSION
from modules.teardown.features import refresh_item_feature_for_report
from modules.teardown.insights import (
    aggregate_insights,
    generate_insight,
    insight_fingerprint,
)
from modules.teardown.insights_agent import (
    AGENT_QUESTION_MAX_CHARS,
    AGENT_RUNNING_LIMIT,
    load_agent_scope,
)
from modules.teardown.lan import list_lan_ips
from modules.teardown.link_download import LINK_DOWNLOAD_JOB_NAME, LINK_DOWNLOAD_STALE_SEC
from modules.teardown.links import parse_share_links
from modules.teardown.llm_settings import read_all_feature_states
from modules.teardown.maintenance import (
    delete_report_checkpoints,
    remember_orphan_objects,
)
from modules.teardown.mixcut_draft import build_mixcut_draft
from modules.teardown.models import (
    TeardownAgentInsight,
    TeardownAgentMessage,
    TeardownAgentThread,
    TeardownBatch,
    TeardownBatchEvent,
    TeardownBatchItem,
    TeardownCaptureDevice,
    TeardownComparison,
    TeardownCompetitor,
    TeardownInsight,
    TeardownItem,
    TeardownItemFeature,
    TeardownMetricSnapshot,
    TeardownProduct,
    TeardownRemakeItem,
    TeardownReport,
    TeardownReportEvidence,
    TeardownReportFeedback,
    TeardownReportOriginal,
    TeardownRuleBinding,
    TeardownScript,
    TeardownScriptSegment,
    TeardownScriptSentence,
    TeardownSegmentModule,
    TeardownTag,
    TeardownTagGroup,
    TeardownTemplate,
)
from modules.teardown.pipeline import (
    MAX_DURATION_SEC,
    MIN_DURATION_SEC,
    PipelineError,
    extract_keyframe,
    probe_video,
    sync_warnings,
)
from modules.teardown.playback import TRANSCODE_JOB_NAME, is_browser_playable
from modules.teardown.resplit import normalize_breakpoints
from modules.teardown.rules import (
    normalize_rule_params,
    report_reuse_digest,
    spec_digest,
    template_ready,
)
from modules.teardown.schema import (
    BatchClassificationIn,
    BatchClassificationOut,
    ClassificationIn,
    ComparisonConclusionOut,
    CreativeCompareGroupOut,
    CreativeCompareOut,
    CreativeFacetsOut,
    CreativeItemOut,
    CreativeLibraryPageOut,
    CreativeOwnerCountOut,
    CreativeOwnerCountsOut,
    CreativeTagSummaryOut,
    ReportFeedbackAdminItemOut,
    ReportFeedbackAdminListOut,
    ReportFeedbackHandleIn,
    ReportFeedbackIn,
    ReportFeedbackListOut,
    ReportFeedbackOut,
    ReportOut,
    ReportResultOut,
    ReportTagUpdateIn,
    ScriptBodyIn,
    ScriptBriefIn,
    TagGroupWithTagsOut,
    TagRefOut,
    TeardownAgentAskIn,
    TeardownAgentCiteCardOut,
    TeardownAgentInsightOut,
    TeardownAgentMessageOut,
    TeardownAgentStepOut,
    TeardownAgentThreadCreateIn,
    TeardownAgentThreadOut,
    TeardownAgentThreadSummaryOut,
    TeardownAgentUsageOut,
    TeardownBatchReportIn,
    TeardownBatchReportOut,
    TeardownBatchSkippedOut,
    TeardownCaptureDeviceOut,
    TeardownCaptureItemIn,
    TeardownCaptureMeOut,
    TeardownCaptureOptionOut,
    TeardownCaptureOptionsOut,
    TeardownCaptureRequestCreatedOut,
    TeardownCaptureRequestOut,
    TeardownCollectIn,
    TeardownCompareCreateIn,
    TeardownComparisonHistoryOut,
    TeardownComparisonOut,
    TeardownCompetitorIn,
    TeardownCompetitorOut,
    TeardownCompetitorUpdateIn,
    TeardownCompetitorWithCountOut,
    TeardownCreativeLinkItemOut,
    TeardownCreativeLinkRejectedOut,
    TeardownCreativeLinksIn,
    TeardownCreativeLinksOut,
    TeardownInsightOverviewOut,
    TeardownInsightPatternOut,
    TeardownInsightStatsOut,
    TeardownInsightSummaryOut,
    TeardownLanAddressOut,
    TeardownMixcutDraftOut,
    TeardownOriginalSegmentOut,
    TeardownOriginalShotOut,
    TeardownOriginalVideoFieldOut,
    TeardownProductIn,
    TeardownProductOut,
    TeardownProductUpdateIn,
    TeardownProductWithCountOut,
    TeardownRemakeAddIn,
    TeardownRemakeAddOut,
    TeardownRemakeItemOut,
    TeardownReportEvidenceOut,
    TeardownReportOriginalsOut,
    TeardownReportRawBatchOut,
    TeardownReportRawOriginalOut,
    TeardownReportRawOut,
    TeardownReportRawSourceOut,
    TeardownReportResplitIn,
    TeardownReportRestoreIn,
    TeardownReportRevisionIn,
    TeardownReportUsageOut,
    TeardownRuleBindingItemOut,
    TeardownRuleBindingsOut,
    TeardownRuleParamsOut,
    TeardownScriptOut,
    TeardownScriptPackageIn,
    TeardownScriptShotOut,
    TeardownScriptTaskOut,
    TeardownScriptUpdateIn,
    TeardownTagIn,
    TeardownTagOut,
    TeardownTagUpdateIn,
    TeardownTemplateIn,
    TeardownTemplateSpecOut,
    TeardownTemplateUpdateIn,
    TeardownUpdatedOut,
    TeardownYoumiImportIn,
    TeardownYoumiImportOut,
    TeardownYoumiImportResultOut,
    TeardownYoumiPreviewIn,
    TeardownYoumiPreviewOut,
    TeardownYoumiSearchIn,
    TeardownYoumiSearchOut,
    TeardownYoumiStatusIn,
    TeardownYoumiStatusOut,
    TemplateOut,
)
from modules.teardown.script_gen import (
    MAX_REMAKE_DURATION_SEC,
    script_quality_issues,
    script_selection_state,
    split_points,
    validate_shot_selection,
)
from modules.teardown.script_reference import rebuild_report_index
from modules.teardown.search import (
    escape_like,
    refresh_item_search_text,
    refresh_item_search_text_from_db,
)
from modules.teardown.shot_identity import (
    ensure_shot_ids,
    find_shot_by_id,
    shot_id_of,
    shot_id_or_legacy,
)
from modules.teardown.workbench_client import WorkbenchError, create_template_draft

logger = get_logger(__name__)

ANALYZE_JOB_NAME = "teardown.analyze"
SCRIPT_JOB_NAME = "teardown.script"

#: 有米云状态覆盖（app_meta）：auto = 按 CDP 浏览器实际登录态检测；也可手动置为 disabled/expired
_YOUMI_STATUS_KEY = "teardown.youmi.status"
_YOUMI_OVERRIDES = ("auto", "disabled", "expired")
MAX_TITLE_LEN = 120
MAX_BATCH_REPORTS = 20
#: 采集设备配对请求有效期（秒）：过期后需在扩展里重新发起，或由原 pending 行刷新。
CAPTURE_REQUEST_TTL_SEC = 600


#: 视频/关键帧签名地址有效期（秒）：够一次页面浏览与拖进度条，过期刷新页面即可重签
PRESIGN_TTL_SEC = 6 * 3600


async def _presigned(key: str) -> str:
    if not key:
        return ""
    try:
        return await browser_media_url(key, expires_in=PRESIGN_TTL_SEC, storage=get_storage())
    except Exception as exc:  # noqa: BLE001 - 签名失败降级为空地址，不影响报告文本
        logger.warning("生成对象签名地址失败 key=%s: %s", key, exc)
        return ""


def _cover_key(item_id: str) -> str:
    return f"teardown/covers/{item_id}.jpg"


async def _cover_url(item_id: str, storage_key: str) -> str:
    """上传时生成的视频封面；对象不存在（旧数据/生成失败）返回空串，前端回退占位封面。"""
    if not storage_key:
        return ""
    key = _cover_key(item_id)
    try:
        if not await get_storage().exists(key):
            return ""
    except Exception as exc:  # noqa: BLE001 - 封面查询失败不影响列表
        logger.warning("查询视频封面失败 item=%s: %s", item_id, exc)
        return ""
    return await _presigned(key)


async def _cover_url_fast(item_id: str, storage_key: str) -> str:
    """列表用：不逐条探测封面对象是否存在，直接签发固定封面 key。

    封面在登记时写成 teardown/covers/{item_id}.jpg；历史缺封面的条目由前端图片 onError
    回退到占位封面。列表接口不再对每条创意发一次 S3 HEAD，耗时随条目数线性增长。
    """
    if not storage_key:
        return ""
    return await _presigned(_cover_key(item_id))


def _transcript_line_from_segment(seg: Mapping[str, Any]) -> dict[str, Any]:
    line: dict[str, Any] = {
        "start_sec": round(float(seg.get("start_sec", seg.get("startSec", 0.0)) or 0.0), 2),
        "end_sec": round(float(seg.get("end_sec", seg.get("endSec", 0.0)) or 0.0), 2),
        "original": str(seg.get("original") or "").strip(),
        "zh": str(seg.get("zh") or "").strip(),
    }
    for key in ("speaker", "voice", "speaker_label"):
        value = str(seg.get(key) or "").strip()
        if value:
            line[key] = value
    return line


def _ensure_transcript_lines(payload: dict[str, Any]) -> None:
    """旧报告没有 transcript_lines 时，用 transcript_segments 按镜头归属派生出可编辑的逐句行。

    只影响输出/编辑副本，不改变原有 transcript_original / transcript_zh 文本；新报告已带
    transcript_lines 的镜头保持原样。
    """
    shots = [s for s in payload.get("shots") or [] if isinstance(s, dict)]
    need = [
        s
        for s in shots
        if not isinstance(s.get("transcript_lines"), list) or not s.get("transcript_lines")
    ]
    if not need:
        return
    bounds: list[tuple[dict[str, Any], float, float]] = []
    for shot in shots:
        try:
            start = float(shot.get("start_sec") or 0.0)
            end = max(start, float(shot.get("end_sec") or start))
        except (TypeError, ValueError):
            start = end = 0.0
        bounds.append((shot, start, end))
    buckets: dict[int, list[tuple[float, dict[str, Any]]]] = {}
    for seg in payload.get("transcript_segments") or []:
        if not isinstance(seg, dict) or not (
            str(seg.get("original") or "").strip() or str(seg.get("zh") or "").strip()
        ):
            continue
        try:
            seg_start = float(seg.get("start_sec", seg.get("startSec", 0.0)) or 0.0)
            raw_end = seg.get("end_sec", seg.get("endSec", seg_start))
            seg_end = max(seg_start, float(raw_end if raw_end is not None else seg_start))
        except (TypeError, ValueError):
            continue
        target: dict[str, Any] | None = None
        best = 0.0
        for shot, lo, hi in bounds:
            overlap = min(seg_end, hi) - max(seg_start, lo)
            if overlap > best + 1e-9:
                best = overlap
                target = shot
        if target is None:
            mid = (seg_start + seg_end) / 2
            for shot, lo, hi in bounds:
                if lo <= mid < hi:
                    target = shot
                    break
        if target is None:
            continue
        bucket = buckets.setdefault(int(target.get("index", -1)), [])
        bucket.append((seg_start, _transcript_line_from_segment(seg)))
    for shot in need:
        lines = [
            row
            for _, row in sorted(
                buckets.get(int(shot.get("index", -1)), []), key=lambda pair: pair[0]
            )
        ]
        if not lines:
            try:
                start = round(float(shot.get("start_sec") or 0.0), 2)
                end = round(float(shot.get("end_sec") or start), 2)
            except (TypeError, ValueError):
                start = end = 0.0
            original = str(shot.get("transcript_original") or "").strip()
            zh = str(shot.get("transcript_zh") or "").strip()
            if original or zh:
                lines = [
                    {"start_sec": start, "end_sec": end, "original": original, "zh": zh}
                ]
        if lines:
            shot["transcript_lines"] = lines


async def _report_out(row: TeardownReport) -> ReportOut:
    result = None
    if row.result is not None:
        payload = copy.deepcopy(row.result)
        ensure_shot_ids(payload)
        _ensure_transcript_lines(payload)
        for shot in payload.get("shots") or []:
            key = str(shot.pop("keyframe_key", "") or "")
            shot["keyframe_url"] = await _presigned(key)
        result = ReportResultOut.model_validate(payload)
    return ReportOut(
        id=row.id,
        item_id=row.item_id,
        template_id=row.template_id,
        template_revision=row.template_revision,
        template_name=row.template_name,
        template_snapshot=TeardownTemplateSpecOut.model_validate(row.template_snapshot),
        status=row.status,  # type: ignore[arg-type]
        stage=row.stage,
        error_message=row.error_message,
        created_at=row.created_at,
        finished_at=row.finished_at,
        models=row.models,
        usage=row.usage,
        contract_digest=row.contract_digest or "",
        usage_detail=(
            TeardownReportUsageOut.model_validate(row.usage_detail)
            if isinstance(row.usage_detail, dict)
            else None
        ),
        progress_pct=row.progress_pct,
        shots_done=row.shots_done,
        shots_total=row.shots_total,
        result=result,
        warnings=list(row.warnings or []),
    )


def _workbench_base_url() -> str:
    """AI 工作台地址（运维面板全局配置 WORKBENCH_BASE_URL）：调接口与跳转链接共用。

    读运行时配置快照；读不到返回空串 —— 拿不到地址只影响「去工作台修改」链接与封装
    时的提示，不能让脚本列表 / 详情整个报错。
    """
    try:
        from infra.runtime_settings.resolve import get_resolver

        value, _source = get_resolver().effective("WORKBENCH_BASE_URL", "")
    except Exception:  # noqa: BLE001
        return ""
    return str(value or "").strip().rstrip("/")


def _template_edit_url(template_key: str) -> str:
    key = (template_key or "").strip()
    base = _workbench_base_url()
    if not key or not base:
        return ""
    return f"{base}/templates/specs?key={quote(key, safe='')}"


def _workbench_package_error(exc: WorkbenchError) -> Exception:
    """把调 AI 工作台的失败翻译成用户能照着改的提示。"""
    message = exc.message.strip() or "调用失败"
    if exc.stage == "network":
        return Unavailable(
            "连接 AI 工作台失败：请检查运维面板全局配置的「AI 工作台地址」以及服务器网络（"
            + message
            + "）"
        )
    if exc.stage == "login":
        if exc.status_code in (400, 401, 403):
            return BadRequest(
                "登录 AI 工作台失败（"
                + message
                + "）：请检查个人资料里的工作台账号和密码"
            )
        return Unavailable(
            "AI 工作台登录接口异常（HTTP " + str(exc.status_code) + "）：" + message
        )
    if exc.status_code == 409:
        return Conflict("AI 工作台：" + message)
    if exc.status_code == 403:
        return BadRequest(
            "AI 工作台拒绝（403）："
            + message
            + "（请确认该账号拥有模板封装权限 template_pack:create）"
        )
    if exc.status_code in (400, 401, 404, 422):
        return BadRequest("AI 工作台：" + message)
    return Unavailable(
        "AI 工作台返回异常（HTTP " + str(exc.status_code) + "）：" + message
    )


def _num_or_none(value: Any) -> float | None:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if num == num and num not in (float("inf"), float("-inf")) else None


def _best_metric_by_video(
    snaps: Sequence[TeardownMetricSnapshot],
) -> dict[str, TeardownMetricSnapshot]:
    """同一 vid 多条有效快照按 (区间、抓取时间、行号、id) 取最大一条（与列表口径一致）。"""

    def _rank(snap: TeardownMetricSnapshot) -> tuple[str, str, str, int, str]:
        fetched = snap.fetched_at.isoformat() if snap.fetched_at else ""
        return (
            snap.period_end or "",
            snap.period_start or "",
            fetched,
            int(snap.row_no or 0),
            snap.id,
        )

    best: dict[str, TeardownMetricSnapshot] = {}
    for snap in snaps:
        prev = best.get(snap.video_id)
        if prev is None or _rank(snap) > _rank(prev):
            best[snap.video_id] = snap
    return best


def _tag_summary(groups: Any) -> tuple[list[str], list[str], list[str]]:
    """把报告 result.video_tags 拆成 (创意形式, 手法, 自定义) 三组标签名。"""
    form: list[str] = []
    technique: list[str] = []
    custom: list[str] = []
    if not isinstance(groups, Sequence) or isinstance(groups, (str, bytes)):
        return form, technique, custom
    for group in groups:
        if not isinstance(group, Mapping):
            continue
        names = [
            str(t.get("name") or "")
            for t in group.get("tags") or []
            if isinstance(t, Mapping) and t.get("name")
        ]
        gid = group.get("group_id")
        if gid == G_FORM:
            form = names
        elif gid in (G_TECH_OPEN, G_TECH_MID, G_TECH_END):
            technique.extend(names)
        elif gid == G_CUSTOM:
            custom = names
    return form, technique, custom


def _opening_pattern(result: dict[str, Any]) -> str:
    """常见开场：结构段落前两段标签；旧报告没有段落时用前两个镜头的首个功能标签。"""
    segments = [seg for seg in (result.get("structure_segments") or []) if isinstance(seg, dict)]
    segments.sort(key=lambda seg: int(seg.get("index") or 0))
    labels = [str(seg.get("label") or "").strip() for seg in segments]
    labels = [label for label in labels if label]
    if not labels:
        for shot in (result.get("shots") or [])[:2]:
            if not isinstance(shot, dict):
                continue
            for tag in shot.get("function_tags") or []:
                if isinstance(tag, dict) and str(tag.get("name") or "").strip():
                    labels.append(str(tag.get("name")).strip())
                    break
    return " → ".join(labels[:2])


_LIBRARY_SUMMARY_CACHE: dict[str, tuple[Any, dict[str, Any]]] = {}
_LIBRARY_SUMMARY_CACHE_MAX = 6000


def _report_library_summary(result: Any) -> dict[str, Any]:
    """报告里分面/对比要用的最小摘要：三组标签名 + 开场（前两段标签）。"""
    data = result if isinstance(result, dict) else {}
    form, technique, custom = _tag_summary(data.get("video_tags"))
    return {
        "form": form,
        "technique": technique,
        "custom": custom,
        "opening": _opening_pattern(data),
    }


async def _library_report_summaries(
    session: AsyncSession,
) -> dict[str, dict[str, Any]]:
    """item_id -> 最新报告摘要（含状态）。

    先只查报告元数据（不搬 result），只对缓存里没有或 updated_at 变过的报告读取 result
    并解析成摘要，按报告 id+updated_at 缓存在进程内——列表翻页/筛选/轮询不再反复解析
    全部报告的 JSON；报告被编辑后 updated_at 变化会自动重新解析。
    """
    meta = (
        await session.execute(
            select(
                TeardownReport.item_id,
                TeardownReport.id,
                TeardownReport.status,
                TeardownReport.updated_at,
            ).order_by(TeardownReport.created_at.desc(), TeardownReport.id.desc())
        )
    ).all()
    latest: dict[str, tuple[str, str, Any]] = {}
    for item_id, rid, status, updated in meta:
        if item_id not in latest:
            latest[item_id] = (rid, status, updated)
    miss: list[str] = []
    updated_by_id: dict[str, Any] = {}
    for rid, _status, updated in latest.values():
        updated_by_id[rid] = updated
        cached = _LIBRARY_SUMMARY_CACHE.get(rid)
        if cached is None or cached[0] != updated:
            miss.append(rid)
    if miss:
        rows = (
            await session.execute(
                select(TeardownReport.id, TeardownReport.result).where(
                    TeardownReport.id.in_(miss)
                )
            )
        ).all()
        for rid, result in rows:
            _LIBRARY_SUMMARY_CACHE[rid] = (
                updated_by_id.get(rid),
                _report_library_summary(result),
            )
        if len(_LIBRARY_SUMMARY_CACHE) > _LIBRARY_SUMMARY_CACHE_MAX:
            overflow = len(_LIBRARY_SUMMARY_CACHE) - _LIBRARY_SUMMARY_CACHE_MAX + 1000
            for key in list(_LIBRARY_SUMMARY_CACHE)[:overflow]:
                _LIBRARY_SUMMARY_CACHE.pop(key, None)
    summaries: dict[str, dict[str, Any]] = {}
    for item_id, (rid, _status, _updated) in latest.items():
        cached = _LIBRARY_SUMMARY_CACHE.get(rid)
        if cached is not None:
            item = dict(cached[1])
            item["latest_status"] = _status
            summaries[item_id] = item
    return summaries


def _structure_formula(result: dict[str, Any]) -> str:
    segments = result.get("structure_segments") or []
    if not segments:
        return ""
    parts = []
    for seg in segments:
        label = seg.get("label") or "未命名"
        parts.append(
            f"{label}({float(seg.get('start_sec', 0)):.1f}-{float(seg.get('end_sec', 0)):.1f}s)"
        )
    return " → ".join(parts)


def _sync_structure_segment_ranges(result: dict[str, Any]) -> None:
    """按镜头实际归属重算各结构段落的起止时间（成员镜头最早开始 ~ 最晚结束）。

    空段落保留原记录与原起止时间（不删段落、不丢标签原值）。
    """
    segments = [seg for seg in (result.get("structure_segments") or []) if isinstance(seg, dict)]
    if not segments:
        return
    bounds: dict[int, list[float]] = {}
    for shot in result.get("shots") or []:
        if not isinstance(shot, dict):
            continue
        try:
            index = int(shot.get("segment_index", -1))
            start = float(shot.get("start_sec") or 0.0)
            end = float(shot.get("end_sec") or 0.0)
        except (TypeError, ValueError):
            continue
        pair = bounds.get(index)
        if pair is None:
            bounds[index] = [start, end]
        else:
            pair[0] = min(pair[0], start)
            pair[1] = max(pair[1], end)
    for seg in segments:
        try:
            index = int(seg.get("index", -1))
        except (TypeError, ValueError):
            continue
        pair = bounds.get(index)
        if pair is None:
            continue
        seg["start_sec"] = pair[0]
        seg["end_sec"] = pair[1]


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


def _awaits_source(row: TeardownItem) -> bool:
    """条目是否还在等待视频补片（链接登记 / 浏览器采集未取到媒体）。"""
    return (
        row.origin in ("link", "extension", "youyou")
        and not row.storage_key
        and row.import_status == "pending"
    )


def _serialize_item(
    row: TeardownItem,
    reports: Sequence[TeardownReport],
    video_url: str = "",
    cover_url: str = "",
    competitor_name: str = "",
    owner_name: str = "",
    *,
    manual_edited: bool = False,
    cost: float | None = None,
    roi: float | None = None,
) -> CreativeItemOut:
    latest = reports[0] if reports else None
    import_status = row.import_status
    if import_status == "importing":
        status = "importing"
    elif import_status == "failed":
        status = "import_failed"
    elif latest is None:
        status = "pending"
    elif latest.status in ("queued", "running"):
        status = "analyzing"
    elif latest.status == "failed":
        status = "failed"
    else:
        status = "completed"

    result: dict[str, Any] | None = None
    if latest is not None and latest.status == "succeeded" and isinstance(latest.result, dict):
        result = latest.result

    tags = CreativeTagSummaryOut()
    if result:
        form, technique, custom = _tag_summary(result.get("video_tags"))
        tags = CreativeTagSummaryOut(form=form, technique=technique, custom=custom)

    shot_count = len(result.get("shots") or []) if result else 0
    word_count = 0
    if result:
        for shot in result.get("shots") or []:
            word_count += len(str(shot.get("transcript_zh") or "").replace(" ", ""))
    duration = float(row.duration_sec or 0)
    avg = duration / shot_count if shot_count > 0 else 0.0
    rhythm_label = (
        "偏快"
        if shot_count and avg <= 3.4
        else "偏慢"
        if shot_count and avg >= 6
        else ("正常" if shot_count else "")
    )

    if row.ownership_kind == "self":
        resolved_competitor = "我方"
    elif row.ownership_kind == "competitor" and row.competitor_id:
        resolved_competitor = competitor_name or "未归属"
    else:
        resolved_competitor = "未归属"

    language = str(result.get("transcript_language") or row.language) if result else row.language
    translated = bool(result.get("translated")) if result else row.translated
    return CreativeItemOut(
        id=row.id,
        title=row.title,
        origin=row.origin,
        source_label=row.source_label,
        source_url=row.source_url,
        keyword=row.keyword,
        platform=row.platform,
        author_name=row.author_name,
        source_meta={str(k): str(v) for k, v in (row.source_meta or {}).items() if v is not None},
        duration_sec=round(duration, 2),
        shot_count=shot_count,
        word_count=word_count,
        rhythm_avg_sec=round(avg, 1),
        rhythm_label=rhythm_label,
        cover_seed=row.cover_seed,
        product_id=row.product_id,
        ownership_kind=row.ownership_kind,
        competitor_id=row.competitor_id,
        competitor_name=resolved_competitor,
        status=status,
        import_status=import_status,
        import_error=row.import_error,
        created_at=row.created_at,
        owner_id=row.owner_id,
        owner_name=owner_name,
        video_url=video_url,
        playback_status=row.playback_status or "",
        cover_url=cover_url,
        language=language,
        translated=translated,
        latest_report_id=latest.id if latest else None,
        report_count=len(reports),
        latest_report_status=latest.status if latest else None,  # type: ignore[arg-type]
        tags=tags,
        structure_formula=_structure_formula(result) if result else "",
        period=row.period or "",
        yyt_video_id=row.yyt_video_id or "",
        match_status=row.match_status or "",
        revision=int(row.revision or 1),
        opening_pattern=_opening_pattern(result) if result else "",
        manual_edited=manual_edited,
        cost=round(cost, 2) if cost is not None else None,
        roi=round(roi, 4) if roi is not None else None,
    )


def _validate_template_spec(
    spec: TeardownTemplateSpecOut, groups: Sequence[TagGroupWithTagsOut]
) -> None:
    name = spec.name.strip()
    if not name:
        raise BadRequest("请填写模板名称")
    if len(name) > 40:
        raise BadRequest("模板名称不超过 40 个字")
    if len(spec.shot_fields) > 15:
        raise BadRequest("逐镜头字段最多 15 个")
    if len(spec.video_fields) > 15:
        raise BadRequest("整条字段最多 15 个")

    def check_fields(fields: Sequence[Any], kind: str) -> None:
        seen: set[str] = set()
        for field in fields:
            label = field.label.strip()
            if not label:
                raise BadRequest(kind + "字段名称不能为空")
            if len(label) > 20:
                raise BadRequest(kind + "字段「" + label + "」名称不超过 20 个字")
            if len(field.instruction) > 300:
                raise BadRequest(kind + "字段「" + label + "」说明不超过 300 个字")
            key = field.key.strip()
            if not key:
                raise BadRequest(kind + "字段缺少 key")
            if key in seen:
                raise BadRequest(kind + "字段 key 重复：" + key)
            seen.add(key)

    check_fields(spec.shot_fields, "逐镜头")
    check_fields(spec.video_fields, "整条")
    if len(spec.analysis_guidance) > 2000:
        raise BadRequest("整体拆解指导不超过 2000 个字")
    if len(spec.structure_instruction) > 800:
        raise BadRequest("结构分段说明不超过 800 个字")
    group_by_id = {g.id: g for g in groups}
    for gid in spec.video_tag_group_ids:
        group = group_by_id.get(gid)
        if group is None or group.purpose != "video":
            raise BadRequest("启用的整条标签组无效：" + gid)
    if spec.shot_tag_group_id:
        group = group_by_id.get(spec.shot_tag_group_id)
        if group is None or group.purpose != "shot":
            raise BadRequest("逐镜头功能标签组无效")
    normalized = normalize_rule_params(spec.params.model_dump())
    spec.params = TeardownRuleParamsOut.model_validate(normalized)


RAW_ARCHIVE_MAX_CHARS = 300_000


class TeardownService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # ---------------- 词表 / 模板 ----------------
    async def list_tag_groups(self) -> list[TagGroupWithTagsOut]:
        groups = list(
            await self.session.scalars(
                select(TeardownTagGroup).order_by(TeardownTagGroup.sort_order, TeardownTagGroup.id)
            )
        )
        tags = list(
            await self.session.scalars(
                select(TeardownTag)
                .where(TeardownTag.active.is_(True))
                .order_by(TeardownTag.sort_order, TeardownTag.id)
            )
        )
        by_group: dict[str, list[TeardownTagOut]] = {}
        for tag in tags:
            by_group.setdefault(tag.group_id, []).append(TeardownTagOut.model_validate(tag))
        return [
            TagGroupWithTagsOut(
                id=g.id,
                name=g.name,
                purpose=g.purpose,  # type: ignore[arg-type]
                selection_mode=g.selection_mode,  # type: ignore[arg-type]
                ai_selectable=g.ai_selectable,
                sort_order=g.sort_order,
                tags=by_group.get(g.id, []),
            )
            for g in groups
        ]

    async def _tag_groups_dicts(self) -> list[dict[str, Any]]:
        groups = await self.list_tag_groups()
        return [g.model_dump(by_alias=False) for g in groups]

    async def list_templates(self) -> list[TemplateOut]:
        rows = list(
            await self.session.scalars(
                select(TeardownTemplate).order_by(
                    TeardownTemplate.built_in.desc(), TeardownTemplate.created_at
                )
            )
        )
        return [self._template_out(row) for row in rows]

    @staticmethod
    def _template_out(row: TeardownTemplate) -> TemplateOut:
        ready, ready_reason = template_ready(row.spec)
        return TemplateOut(
            id=row.id,
            name=row.name,
            description=row.description,
            spec=TeardownTemplateSpecOut.model_validate(row.spec),
            built_in=row.built_in,
            revision=row.revision,
            ready=ready,
            ready_reason=ready_reason,
        )

    async def get_template(self, template_id: str) -> TemplateOut:
        row = await self.session.get(TeardownTemplate, template_id)
        if row is None:
            raise NotFound("拆解模板不存在")
        return self._template_out(row)

    # ---------------- 拆解规则绑定（商品默认 / 公司默认） ----------------
    async def list_rule_bindings(self) -> TeardownRuleBindingsOut:
        bindings = list(await self.session.scalars(select(TeardownRuleBinding)))
        templates = {
            row.id: row.name for row in await self.session.scalars(select(TeardownTemplate))
        }
        products = {row.id: row.name for row in await self.session.scalars(select(TeardownProduct))}
        company: TeardownRuleBindingItemOut | None = None
        items: list[TeardownRuleBindingItemOut] = []
        for binding in sorted(bindings, key=lambda b: (b.product_id == "", b.product_id)):
            out = TeardownRuleBindingItemOut(
                product_id=binding.product_id,
                product_name=products.get(binding.product_id, "") if binding.product_id else "",
                template_id=binding.template_id,
                template_name=templates.get(binding.template_id, ""),
                updated_by=binding.updated_by or "",
                updated_at=binding.updated_at,
            )
            if not binding.product_id:
                company = out
            else:
                items.append(out)
        return TeardownRuleBindingsOut(company=company, products=items)

    async def set_rule_binding(
        self, actor: CurrentUser, product_id: str, template_id: str
    ) -> TeardownRuleBindingsOut:
        pid = (product_id or "").strip()
        tid = (template_id or "").strip()
        if pid:
            product = await self.session.get(TeardownProduct, pid)
            if product is None:
                raise BadRequest("产品不存在")
        template = await self.session.get(TeardownTemplate, tid)
        if template is None:
            raise BadRequest("拆解模板不存在")
        row = await self.session.get(TeardownRuleBinding, pid)
        if row is None:
            row = TeardownRuleBinding(product_id=pid, template_id=tid, updated_by=actor.id)
            self.session.add(row)
        else:
            row.template_id = tid
            row.updated_by = actor.id
        await self.session.commit()
        return await self.list_rule_bindings()

    async def delete_rule_binding(self, product_id: str) -> TeardownRuleBindingsOut:
        pid = (product_id or "").strip()
        row = await self.session.get(TeardownRuleBinding, pid)
        if row is not None:
            await self.session.delete(row)
            await self.session.commit()
        return await self.list_rule_bindings()

    async def resolve_template_id(self, item: TeardownItem, template_id: str) -> str:
        """本次显式 → 商品默认 → 公司默认 → builtin 兜底（兼容历史省略模板的调用方）。"""
        requested = (template_id or "").strip()
        if requested:
            return requested
        product_id = item.product_id or ""
        keys = [product_id, ""] if product_id else [""]
        rows = list(
            await self.session.scalars(
                select(TeardownRuleBinding).where(TeardownRuleBinding.product_id.in_(keys))
            )
        )
        by_product = {row.product_id: row.template_id for row in rows}
        resolved = (by_product.get(product_id, "") if product_id else "") or by_product.get("", "")
        if resolved:
            return resolved
        builtin = await self.session.get(TeardownTemplate, "builtin")
        if builtin is not None:
            return "builtin"
        raise BadRequest("请选择拆解模板（或为商品 / 公司配置默认规则）")

    # ---------------- 创意视频 ----------------
    async def _reports_by_item(self, item_ids: Sequence[str]) -> dict[str, list[TeardownReport]]:
        wanted = [i for i in dict.fromkeys(item_ids) if i]
        if not wanted:
            return {}
        rows = list(
            await self.session.scalars(
                select(TeardownReport)
                .where(TeardownReport.item_id.in_(wanted))
                .order_by(TeardownReport.created_at.desc(), TeardownReport.id.desc())
            )
        )
        grouped: dict[str, list[TeardownReport]] = {}
        for row in rows:
            grouped.setdefault(row.item_id, []).append(row)
        return grouped

    async def list_items(self, *, q: str = "") -> list[CreativeItemOut]:
        stmt = select(TeardownItem)
        keyword = (q or "").strip()
        if keyword:
            pattern = "%" + escape_like(keyword) + "%"
            stmt = stmt.where(TeardownItem.search_text.ilike(pattern, escape="\\"))
        items = list(
            await self.session.scalars(
                stmt.order_by(TeardownItem.created_at.desc(), TeardownItem.id.desc())
            )
        )
        reports = await self._reports_by_item([i.id for i in items])
        comp_names = await self._competitor_names([i.competitor_id or "" for i in items])
        owner_names = await user_names(self.session, [i.owner_id for i in items])
        manual, metrics = await self._item_extras(items)
        covers = await self._cover_urls(items)
        serialized: list[CreativeItemOut] = []
        for item in items:
            cost, roi = metrics.get(item.id, (None, None))
            serialized.append(
                _serialize_item(
                    item,
                    reports.get(item.id, []),
                    await _presigned(item.playback_key or item.storage_key),
                    covers.get(item.id, ""),
                    comp_names.get(item.competitor_id or "", ""),
                    owner_names.get(item.owner_id, ""),
                    manual_edited=item.id in manual,
                    cost=cost,
                    roi=roi,
                )
            )
        return serialized

    async def _cover_urls(self, items: Sequence[TeardownItem]) -> dict[str, str]:
        """旧全量列表用：保留「封面不存在返回空串」语义，但并发探测封面（上限 16）。"""
        sem = asyncio.Semaphore(16)

        async def _one(it: TeardownItem) -> tuple[str, str]:
            async with sem:
                return it.id, await _cover_url(it.id, it.storage_key)

        pairs = await asyncio.gather(*(_one(it) for it in items))
        return dict(pairs)


    # ---------------- 创意库分页（服务端筛选 + 分面/对比计数） ----------------
    async def _library_light_rows(self, *, q: str) -> list[dict[str, Any]]:
        """分页/筛选/计数用的轻量行：不搬报告大 JSON、不发存储请求。

        最新报告的标签/开场摘要来自进程内报告摘要缓存（只解析新增或更新过的报告），
        投放快照按本次条目的 yyt 视频号过滤后取最新一条消耗 / ROI。
        """
        summaries = await _library_report_summaries(self.session)
        stmt = (
            select(
                TeardownItem.id,
                TeardownItem.owner_id,
                TeardownItem.product_id,
                TeardownItem.ownership_kind,
                TeardownItem.competitor_id,
                TeardownItem.source_label,
                TeardownItem.duration_sec,
                TeardownItem.yyt_video_id,
            )
            .order_by(TeardownItem.created_at.desc(), TeardownItem.id.desc())
        )
        keyword = (q or "").strip()
        if keyword:
            pattern = "%" + escape_like(keyword) + "%"
            stmt = stmt.where(TeardownItem.search_text.ilike(pattern, escape="\\"))
        raw = (await self.session.execute(stmt)).all()
        if not raw:
            return []
        manual_rows = await self.session.execute(
            select(TeardownReport.item_id)
            .join(TeardownReportOriginal, TeardownReportOriginal.report_id == TeardownReport.id)
            .distinct()
        )
        manual = {str(r[0]) for r in manual_rows.all()}
        vids = list(
            dict.fromkeys(str(r.yyt_video_id or "").strip() for r in raw if r.yyt_video_id)
        )
        snaps: list[TeardownMetricSnapshot] = []
        if vids:
            snaps = list(
                await self.session.scalars(
                    select(TeardownMetricSnapshot).where(
                        TeardownMetricSnapshot.excluded == "",
                        TeardownMetricSnapshot.video_id.in_(vids),
                    )
                )
            )
        best = _best_metric_by_video(snaps)
        rows: list[dict[str, Any]] = []
        for r in raw:
            summary = summaries.get(r.id) or {}
            vid = str(r.yyt_video_id or "").strip()
            matched = best.get(vid) if vid else None
            cost: float | None = None
            roi: float | None = None
            if matched is not None and isinstance(matched.metrics, dict):
                cost = _num_or_none(matched.metrics.get("cost"))
                pay = _num_or_none(matched.metrics.get("pay"))
                roi = pay / cost if cost is not None and cost > 0 and pay is not None else None
            rows.append(
                {
                    "id": r.id,
                    "owner_id": r.owner_id or "",
                    "product_id": r.product_id,
                    "ownership_kind": r.ownership_kind or "",
                    "competitor_id": r.competitor_id,
                    "source_label": r.source_label or "",
                    "duration": float(r.duration_sec or 0.0),
                    "tags_form": list(summary.get("form") or []),
                    "tags_technique": list(summary.get("technique") or []),
                    "tags_custom": list(summary.get("custom") or []),
                    "manual_edited": r.id in manual,
                    "cost": cost,
                    "roi": roi,
                    "opening": str(summary.get("opening") or ""),
                }
            )
        return rows

    @staticmethod
    def _compare_groups(
        rows: Sequence[dict[str, Any]],
        *,
        dimension: str,
        product_names: Mapping[str, str],
        competitor_names: Mapping[str, str],
    ) -> list[dict[str, Any]]:
        """按当前筛选结果算对比分组（口径同前端 compareGroups）。"""
        groups: dict[str, dict[str, Any]] = {}
        for row in rows:
            if dimension == "product":
                key = row["product_id"] or "__none__"
                label = (
                    product_names.get(row["product_id"], "") if row["product_id"] else ""
                ) or "未标产品"
            elif dimension == "ownership":
                kind = row["ownership_kind"]
                key = kind or "__none__"
                label = "我方" if kind == "self" else ("竞品" if kind == "competitor" else "未归属")
            else:
                kind = row["ownership_kind"]
                if kind == "self":
                    key, label = "__self__", "我方"
                elif kind == "competitor":
                    key = row["competitor_id"] or "__none__"
                    label = (
                        competitor_names.get(row["competitor_id"] or "", "") or "未归属"
                    )
                else:
                    key, label = "__none__", "未归属"
            bucket = groups.get(key)
            if bucket is None:
                bucket = {"key": key, "label": label, "count": 0, "dur": 0.0, "openings": {}}
                groups[key] = bucket
            bucket["count"] += 1
            bucket["dur"] += row["duration"]
            opening = str(row["opening"] or "").strip()
            if opening:
                bucket["openings"][opening] = bucket["openings"].get(opening, 0) + 1
        result: list[dict[str, Any]] = []
        for bucket in groups.values():
            openings = sorted(
                (
                    {"label": label, "count": count}
                    for label, count in bucket["openings"].items()
                ),
                key=lambda o: (-o["count"], o["label"]),
            )
            count = bucket["count"]
            result.append(
                {
                    "key": bucket["key"],
                    "label": bucket["label"],
                    "count": count,
                    "avg_duration": round(bucket["dur"] / count, 1) if count else 0.0,
                    "openings": openings,
                }
            )
        result.sort(key=lambda g: (-g["count"], g["label"]))
        return result

    async def list_library_page(
        self,
        actor: CurrentUser,
        *,
        q: str = "",
        owner: str = "all",
        product_ids: Sequence[str] = (),
        competitor_ids: Sequence[str] = (),
        ownership: str = "all",
        origin: str = "all",
        form_tags: Sequence[str] = (),
        technique_tags: Sequence[str] = (),
        custom_tags: Sequence[str] = (),
        manual_only: bool = False,
        sort: str = "default",
        limit: int = 20,
        offset: int = 0,
    ) -> CreativeLibraryPageOut:
        """创意库分页列表：服务端筛选、排序、分面计数、归属用户计数与对比分组。"""
        limit = max(1, min(int(limit or 20), 100))
        offset = max(0, int(offset or 0))
        rows = await self._library_light_rows(q=q)
        pids = [str(x) for x in product_ids if str(x)]
        cids = [str(x) for x in competitor_ids if str(x)]
        ftags = [str(x) for x in form_tags if str(x)]
        ttags = [str(x) for x in technique_tags if str(x)]
        ctags = [str(x) for x in custom_tags if str(x)]
        owner_wanted = (owner or "all").strip() or "all"
        me_id = str(actor.id or "")
        own_kind = (ownership or "all").strip()

        def _match_owner(row: dict[str, Any]) -> bool:
            if owner_wanted == "me":
                return bool(me_id) and row["owner_id"] == me_id
            if owner_wanted != "all":
                return row["owner_id"] == owner_wanted
            return True

        def _comp_key(row: dict[str, Any]) -> str:
            if row["ownership_kind"] == "competitor" and row["competitor_id"]:
                return str(row["competitor_id"])
            return "__none__"

        def _match(row: dict[str, Any], skip: str | None = None) -> bool:
            if skip != "owner" and not _match_owner(row):
                return False
            if skip != "productIds" and pids and (row["product_id"] or "__none__") not in pids:
                return False
            if skip != "competitorIds" and cids and _comp_key(row) not in cids:
                return False
            if (
                skip != "ownership"
                and own_kind in ("self", "competitor")
                and row["ownership_kind"] != own_kind
            ):
                return False
            if skip != "origin" and origin and origin != "all" and row["source_label"] != origin:
                return False
            if skip != "formTags" and ftags and not any(t in row["tags_form"] for t in ftags):
                return False
            if (
                skip != "techniqueTags"
                and ttags
                and not any(t in row["tags_technique"] for t in ttags)
            ):
                return False
            if skip != "customTags" and ctags and not any(t in row["tags_custom"] for t in ctags):
                return False
            return not (manual_only and not row["manual_edited"])

        facets = CreativeFacetsOut()
        for row in rows:
            if _match(row, "productIds"):
                pkey = row["product_id"] or "__none__"
                facets.product[pkey] = facets.product.get(pkey, 0) + 1
            if _match(row, "competitorIds"):
                ckey = _comp_key(row)
                facets.competitor[ckey] = facets.competitor.get(ckey, 0) + 1
            if _match(row, "formTags"):
                for t in row["tags_form"]:
                    facets.form[t] = facets.form.get(t, 0) + 1
            if _match(row, "techniqueTags"):
                for t in row["tags_technique"]:
                    facets.technique[t] = facets.technique.get(t, 0) + 1
            if _match(row, "customTags"):
                for t in row["tags_custom"]:
                    facets.custom[t] = facets.custom.get(t, 0) + 1
        filtered = [row for row in rows if _match(row)]
        facets.total = len(filtered)
        scope_total = sum(1 for row in rows if _match_owner(row))

        # 归属用户计数：来自搜索词过滤后的全部行（与前端 ownerOptions 同口径）
        owners_raw: dict[str, int] = {}
        for row in rows:
            oid = row["owner_id"]
            if oid:
                owners_raw[oid] = owners_raw.get(oid, 0) + 1
        owner_names_map = (
            await user_names(self.session, list(owners_raw)) if owners_raw else {}
        )
        users = [
            CreativeOwnerCountOut(id=oid, name=owner_names_map.get(oid, ""), count=cnt)
            for oid, cnt in owners_raw.items()
            if oid != me_id
        ]
        users.sort(key=lambda u: (-u.count, u.name or ""))
        owner_counts = CreativeOwnerCountsOut(
            me=owners_raw.get(me_id, 0) if me_id else 0, all=len(rows), users=users
        )

        product_names = {
            str(p.id): str(p.name or "")
            for p in await self.session.scalars(select(TeardownProduct))
        }
        competitor_names = {
            str(c.id): str(c.name or "")
            for c in await self.session.scalars(select(TeardownCompetitor))
        }
        compare = CreativeCompareOut(
            product=[
                CreativeCompareGroupOut.model_validate(g)
                for g in self._compare_groups(
                    filtered,
                    dimension="product",
                    product_names=product_names,
                    competitor_names=competitor_names,
                )
            ],
            ownership=[
                CreativeCompareGroupOut.model_validate(g)
                for g in self._compare_groups(
                    filtered,
                    dimension="ownership",
                    product_names=product_names,
                    competitor_names=competitor_names,
                )
            ],
            competitor=[
                CreativeCompareGroupOut.model_validate(g)
                for g in self._compare_groups(
                    filtered,
                    dimension="competitor",
                    product_names=product_names,
                    competitor_names=competitor_names,
                )
            ],
        )

        if sort in ("cost", "roi"):
            field = sort
            filtered = sorted(
                filtered, key=lambda r: (r[field] is None, -(r[field] or 0.0))
            )
        page_rows = filtered[offset : offset + limit]
        page_ids = [row["id"] for row in page_rows]
        out_items: list[CreativeItemOut] = []
        if page_ids:
            orm_items = {
                it.id: it
                for it in await self.session.scalars(
                    select(TeardownItem).where(TeardownItem.id.in_(page_ids))
                )
            }
            reports = await self._reports_by_item(page_ids)
            comp_names = await self._competitor_names(
                [orm_items[pid].competitor_id or "" for pid in page_ids if pid in orm_items]
            )
            page_owner_names = await user_names(
                self.session,
                [orm_items[pid].owner_id for pid in page_ids if pid in orm_items],
            )
            row_by_id = {row["id"]: row for row in page_rows}
            for pid in page_ids:
                it = orm_items.get(pid)
                if it is None:
                    continue
                row = row_by_id[pid]
                out_items.append(
                    _serialize_item(
                        it,
                        reports.get(pid, []),
                        await _presigned(it.playback_key or it.storage_key),
                        await _cover_url_fast(it.id, it.storage_key),
                        comp_names.get(it.competitor_id or "", ""),
                        page_owner_names.get(it.owner_id, ""),
                        manual_edited=bool(row["manual_edited"]),
                        cost=row["cost"],
                        roi=row["roi"],
                    )
                )
        return CreativeLibraryPageOut(
            items=out_items,
            total=facets.total,
            limit=limit,
            offset=offset,
            scope_total=scope_total,
            facets=facets,
            owner_counts=owner_counts,
            compare=compare,
        )

    async def _get_item_row(self, item_id: str) -> TeardownItem:
        row = await self.session.get(TeardownItem, item_id)
        if row is None:
            raise NotFound("创意视频不存在")
        return row

    async def _competitor_names(self, ids: Sequence[str]) -> dict[str, str]:
        wanted = [i for i in dict.fromkeys(ids) if i]
        if not wanted:
            return {}
        rows = await self.session.scalars(
            select(TeardownCompetitor).where(TeardownCompetitor.id.in_(wanted))
        )
        return {c.id: c.name for c in rows}

    async def _item_extras(
        self, items: Sequence[TeardownItem]
    ) -> tuple[set[str], dict[str, tuple[float | None, float | None]]]:
        """批量算条目的已人工修改标记与最新有效投放（消耗 / ROI）。"""
        ids = [i.id for i in items]
        manual: set[str] = set()
        if ids:
            rows = await self.session.execute(
                select(TeardownReport.item_id)
                .join(
                    TeardownReportOriginal,
                    TeardownReportOriginal.report_id == TeardownReport.id,
                )
                .where(TeardownReport.item_id.in_(ids))
                .distinct()
            )
            manual = {str(r[0]) for r in rows.all()}
        vids = [
            vid
            for vid in dict.fromkeys((i.yyt_video_id or "").strip() for i in items)
            if vid
        ]
        snaps: list[TeardownMetricSnapshot] = []
        if vids:
            snaps = list(
                await self.session.scalars(
                    select(TeardownMetricSnapshot).where(
                        TeardownMetricSnapshot.excluded == "",
                        TeardownMetricSnapshot.video_id.in_(vids),
                    )
                )
            )
        best = _best_metric_by_video(snaps)
        metrics: dict[str, tuple[float | None, float | None]] = {}
        for item in items:
            vid = (item.yyt_video_id or "").strip()
            matched = best.get(vid) if vid else None
            if matched is None or not isinstance(matched.metrics, dict):
                metrics[item.id] = (None, None)
                continue
            cost = _num_or_none(matched.metrics.get("cost"))
            pay = _num_or_none(matched.metrics.get("pay"))
            roi = pay / cost if cost is not None and cost > 0 and pay is not None else None
            metrics[item.id] = (cost, roi)
        return manual, metrics

    async def get_item(self, item_id: str) -> CreativeItemOut:
        row = await self._get_item_row(item_id)
        reports = (await self._reports_by_item([row.id])).get(row.id, [])
        names = await self._competitor_names([row.competitor_id or ""])
        owners = await user_names(self.session, [row.owner_id])
        manual, metrics = await self._item_extras([row])
        cost, roi = metrics.get(row.id, (None, None))
        return _serialize_item(
            row,
            reports,
            await _presigned(row.playback_key or row.storage_key),
            await _cover_url(row.id, row.storage_key),
            names.get(row.competitor_id or "", ""),
            owners.get(row.owner_id, ""),
            manual_edited=row.id in manual,
            cost=cost,
            roi=roi,
        )

    async def _store_uploaded_video(
        self,
        *,
        item_id: str,
        local_path: Path,
        file_name: str,
        content_type: str,
    ) -> tuple[float, str, str, bool]:
        """探测并保存上传视频与封面；返回 (时长, storage key, mime, 浏览器是否可直接播放)。"""
        try:
            meta = await asyncio.to_thread(probe_video, local_path)
        except PipelineError as exc:
            logger.warning("视频无法解析 file=%s: %s", file_name, exc)
            raise BadRequest("视频无法解析，请确认文件是有效的视频文件") from exc
        if meta.duration_sec < MIN_DURATION_SEC:
            raise BadRequest("视频时长过短，无法拆解")
        if meta.duration_sec > MAX_DURATION_SEC:
            raise BadRequest(
                f"视频时长 {meta.duration_sec:.0f} 秒超过当前上限 {MAX_DURATION_SEC:.0f} 秒"
            )

        suffix = Path(file_name).suffix.lower()
        if suffix not in (".mp4", ".mov", ".m4v", ".webm", ".mkv"):
            suffix = ".mp4"
        key = f"teardown/uploads/{item_id}{suffix}"
        mime = content_type if content_type.startswith("video/") else "video/mp4"
        await get_storage().put_file(key, local_path, content_type=mime)

        # 用视频首段画面生成真实封面（约 10% 处，最长 0.5 秒）；
        # 失败不影响登记，列表回退占位封面
        try:
            cover_at = min(0.5, max(0.0, meta.duration_sec * 0.1))
            cover_file = local_path.parent / f"{item_id}-cover.jpg"
            cover_bytes = await asyncio.to_thread(
                extract_keyframe, local_path, cover_at, cover_file
            )
            await get_storage().put(_cover_key(item_id), cover_bytes, content_type="image/jpeg")
        except Exception as exc:  # noqa: BLE001
            logger.warning("生成视频封面失败 item=%s: %s", item_id, exc)

        return round(meta.duration_sec, 2), key, mime, is_browser_playable(meta)

    async def _enqueue_transcode(self, row: TeardownItem) -> None:
        """非浏览器友好源入队转码；入队失败只影响在线预览，不阻断登记/拆解。"""
        try:
            await get_queue().enqueue(
                Job(
                    name=TRANSCODE_JOB_NAME,
                    payload={"itemId": row.id},
                    idempotency_key=f"teardown.transcode:{row.id}",
                    max_attempts=1,
                    timeout_sec=900,
                )
            )
        except Exception as exc:  # noqa: BLE001 - 入队失败只影响在线预览，不阻断登记/拆解
            logger.warning("拆解视频转码入队失败 item=%s: %s", row.id, exc)
            row.playback_status = "failed"
            await self.session.commit()
            await self.session.refresh(row)

    async def register_upload(
        self,
        actor: CurrentUser,
        *,
        local_path: Path,
        file_name: str,
        title: str,
        content_type: str,
        product_id: str = "",
        period: str = "",
    ) -> CreativeItemOut:
        stem = Path(file_name).stem if file_name else ""
        clean_title = (title or stem or "未命名视频").strip()[:MAX_TITLE_LEN] or "未命名视频"
        pid = (product_id or "").strip()
        if pid:
            product = await self.session.get(TeardownProduct, pid)
            if product is None:
                raise BadRequest("产品不存在")
        clean_period = (period or "").strip()[:80]
        item_id = uuid.uuid4().hex
        duration, key, mime, browser_playable = await self._store_uploaded_video(
            item_id=item_id, local_path=local_path, file_name=file_name, content_type=content_type
        )
        row = TeardownItem(
            id=item_id,
            owner_id=actor.id,
            title=clean_title,
            origin="upload",
            source_label="上传",
            file_name=file_name[:255],
            content_type=mime,
            storage_key=key,
            playback_key=key if browser_playable else "",
            playback_status="ready" if browser_playable else "pending",
            duration_sec=duration,
            cover_seed=f"up-{item_id[:8]}",
            author_name=actor.name or "我方账号",
            product_id=pid or None,
            period=clean_period,
            import_status="ready",
        )
        refresh_item_search_text(row)
        self.session.add(row)
        await self.session.commit()
        await self.session.refresh(row)
        if not browser_playable:
            await self._enqueue_transcode(row)
        await self._auto_analyze_item(row)
        return _serialize_item(
            row,
            (await self._reports_by_item([row.id])).get(row.id, []),
            await _presigned(row.playback_key or row.storage_key),
            await _cover_url(row.id, row.storage_key),
            owner_name=actor.name or "",
        )

    async def _enqueue_link_download(self, row: TeardownItem) -> None:
        """登记抖音链接后入队自动下载补片；入队失败只落状态，不阻断登记。"""
        try:
            await get_queue().enqueue(
                Job(
                    name=LINK_DOWNLOAD_JOB_NAME,
                    payload={"itemId": row.id},
                    idempotency_key=f"teardown.link.download:{row.id}",
                    max_attempts=1,
                    timeout_sec=600,
                )
            )
        except Exception as exc:  # noqa: BLE001 - 入队失败不阻断登记，仍可手动补片
            logger.warning("抖音链接下载入队失败 item=%s: %s", row.id, exc)
            meta = dict(row.source_meta or {}) if isinstance(row.source_meta, dict) else {}
            meta["download"] = "failed"
            row.source_meta = meta
            row.import_error = "下载任务入队失败，请重新粘贴链接重试，或手动上传补片"
            row.updated_at = utcnow()
            await self.session.commit()

    async def create_link_items(
        self, actor: CurrentUser, payload: TeardownCreativeLinksIn
    ) -> TeardownCreativeLinksOut:
        """从分享文本提取抖音链接并登记，随后入队自动下载原片补片。"""
        text = payload.text.strip()
        if not text:
            raise BadRequest("请粘贴分享文本或链接")
        ok, rejected = parse_share_links(text)
        created: list[TeardownCreativeLinkItemOut] = []
        already: list[TeardownCreativeLinkItemOut] = []
        pending_rows: list[TeardownItem] = []
        for link in ok:
            url = link.url[:2000]
            existing = await self.session.scalar(
                select(TeardownItem)
                .where(TeardownItem.source_url == url)
                .order_by(TeardownItem.created_at.desc(), TeardownItem.id.desc())
                .limit(1)
            )
            if existing is not None:
                already.append(
                    TeardownCreativeLinkItemOut(
                        item_id=existing.id,
                        title=existing.title,
                        source_url=existing.source_url,
                    )
                )
                # 之前登记过但还待补片（含下载失败/历史未下载）：重新入队尝试下载。
                # 只处理链接来源条目：采集条目虽然同为待补片，但不归链接下载任务管。
                if existing.origin == "link" and _awaits_source(existing):
                    meta = (
                        dict(existing.source_meta)
                        if isinstance(existing.source_meta, dict)
                        else {}
                    )
                    state = str(meta.get("download") or "")
                    stale = False
                    if state in ("queued", "downloading"):
                        updated = _as_utc(existing.updated_at)
                        stale = updated is not None and (
                            datetime.now(UTC) - updated
                        ).total_seconds() > LINK_DOWNLOAD_STALE_SEC
                    if state not in ("queued", "downloading") or stale:
                        meta["download"] = "queued"
                        existing.source_meta = meta
                        existing.import_error = ""
                        existing.updated_at = utcnow()
                        pending_rows.append(existing)
                continue
            item_id = uuid.uuid4().hex
            row = TeardownItem(
                id=item_id,
                owner_id=actor.id,
                title=url[:MAX_TITLE_LEN] or "抖音链接视频",
                origin="link",
                source_label="链接",
                source_url=url,
                source_meta={"link": url, "download": "queued"},
                cover_seed=f"link-{item_id[:8]}",
                import_status="pending",
                duration_sec=0.0,
                storage_key="",
                playback_key="",
                playback_status="",
                file_name="",
                content_type="",
                author_name="",
                language="",
                translated=False,
            )
            refresh_item_search_text(row)
            self.session.add(row)
            pending_rows.append(row)
            created.append(
                TeardownCreativeLinkItemOut(item_id=item_id, title=row.title, source_url=url)
            )
        await self.session.commit()
        for row in pending_rows:
            await self._enqueue_link_download(row)
        return TeardownCreativeLinksOut(
            created=created,
            already=already,
            rejected=[
                TeardownCreativeLinkRejectedOut(input=item.input, url=item.url, reason=item.reason)
                for item in rejected
            ],
        )

    async def backfill_item_source(
        self,
        actor: CurrentUser,
        item_id: str,
        *,
        local_path: Path,
        file_name: str,
        title: str,
        content_type: str,
        analyze_template_id: str = "",
    ) -> CreativeItemOut:
        """给待补片的链接条目上传视频：补齐媒体并转为 ready，可继续拆解。"""
        row = await self._get_item_row(item_id)
        if not _awaits_source(row):
            raise BadRequest("只有待补片的链接条目或采集条目可以补片")
        duration, key, mime, browser_playable = await self._store_uploaded_video(
            item_id=item_id, local_path=local_path, file_name=file_name, content_type=content_type
        )
        stem = Path(file_name).stem if file_name else ""
        clean_title = (title or "").strip()[:MAX_TITLE_LEN]
        if clean_title:
            row.title = clean_title
        elif not row.title or row.title.startswith(("http://", "https://")):
            row.title = (stem or "链接视频")[:MAX_TITLE_LEN] or "链接视频"
        row.file_name = file_name[:255]
        row.content_type = mime
        row.storage_key = key
        row.playback_key = key if browser_playable else ""
        row.playback_status = "ready" if browser_playable else "pending"
        row.duration_sec = duration
        row.import_status = "ready"
        row.import_error = ""
        if not row.author_name:
            row.author_name = actor.name or "我方账号"
        await refresh_item_search_text_from_db(self.session, row)
        await self.session.commit()
        await self.session.refresh(row)
        if not browser_playable:
            await self._enqueue_transcode(row)
        await self._auto_analyze_item(row, template_id=analyze_template_id)
        reports = (await self._reports_by_item([row.id])).get(row.id, [])
        owners = await user_names(self.session, [row.owner_id])
        names = await self._competitor_names([row.competitor_id or ""])
        manual, metrics = await self._item_extras([row])
        cost, roi = metrics.get(row.id, (None, None))
        return _serialize_item(
            row,
            reports,
            await _presigned(row.playback_key or row.storage_key),
            await _cover_url(row.id, row.storage_key),
            names.get(row.competitor_id or "", ""),
            owners.get(row.owner_id, ""),
            manual_edited=row.id in manual,
            cost=cost,
            roi=roi,
        )

    # ---------------- 浏览器采集设备与采集条目 ----------------
    def _capture_device_out(self, row: TeardownCaptureDevice) -> TeardownCaptureDeviceOut:
        return TeardownCaptureDeviceOut(
            id=row.id,
            name=row.name,
            browser=row.browser,
            fingerprint=row.fingerprint,
            status=row.status,
            approved_at=_as_utc(row.approved_at),
            last_used_at=_as_utc(row.last_used_at),
            created_at=row.created_at,
        )

    def _capture_effective_status(self, row: TeardownCaptureDevice) -> str:
        if row.status == "pending":
            expires = _as_utc(row.expires_at)
            if expires is not None and expires <= utcnow():
                return "expired"
        return row.status

    async def create_capture_request(
        self, *, fingerprint: str, name: str, browser: str
    ) -> TeardownCaptureRequestCreatedOut:
        """扩展发起配对申请：只登记指纹与设备名，等待登录用户在创意库批准。"""
        fp = fingerprint.strip().lower()
        if not is_valid_fingerprint(fp):
            raise BadRequest("设备指纹格式不正确")
        clean_name = (name or "").strip()[:64] or "未命名设备"
        clean_browser = (browser or "").strip()[:120]
        row = await self.session.scalar(
            select(TeardownCaptureDevice).where(TeardownCaptureDevice.fingerprint == fp)
        )
        now = utcnow()
        expires = now + timedelta(seconds=CAPTURE_REQUEST_TTL_SEC)
        if row is not None:
            if row.status == "approved":
                raise Conflict("设备已配对，无需重复申请")
            if row.status == "revoked":
                raise Conflict("设备已被撤销，请在扩展里重置设备后重新配对")
            row.name = clean_name
            row.browser = clean_browser
            row.expires_at = expires
        else:
            row = TeardownCaptureDevice(
                id=uuid.uuid4().hex,
                fingerprint=fp,
                name=clean_name,
                browser=clean_browser,
                status="pending",
                owner_id="",
                expires_at=expires,
            )
            self.session.add(row)
        await self.session.commit()
        await self.session.refresh(row)
        return TeardownCaptureRequestCreatedOut(
            request_id=row.id,
            status="pending",
            expires_at=_as_utc(row.expires_at) or expires,
        )

    async def get_capture_request(self, request_id: str) -> TeardownCaptureRequestOut:
        row = await self.session.get(TeardownCaptureDevice, request_id)
        if row is None:
            raise NotFound("配对请求不存在")
        return TeardownCaptureRequestOut(
            request_id=row.id,
            name=row.name,
            browser=row.browser,
            fingerprint=row.fingerprint,
            status=self._capture_effective_status(row),
            expires_at=_as_utc(row.expires_at),
            created_at=row.created_at,
        )

    async def approve_capture_request(
        self, actor: CurrentUser, request_id: str
    ) -> TeardownCaptureDeviceOut:
        row = await self.session.get(TeardownCaptureDevice, request_id)
        if row is None:
            raise NotFound("配对请求不存在")
        if row.status == "revoked":
            raise BadRequest("配对请求已失效")
        if row.status == "approved":
            if row.owner_id != actor.id:
                raise Conflict("该配对请求已被其他账号处理")
            return self._capture_device_out(row)
        if self._capture_effective_status(row) == "expired":
            raise BadRequest("配对请求已过期，请在扩展里重新发起")
        row.status = "approved"
        row.owner_id = actor.id
        row.approved_at = utcnow()
        row.expires_at = None
        row.revoked_at = None
        await self.session.commit()
        await self.session.refresh(row)
        return self._capture_device_out(row)

    async def reject_capture_request(self, request_id: str) -> None:
        row = await self.session.get(TeardownCaptureDevice, request_id)
        if row is None:
            raise NotFound("配对请求不存在")
        if row.status == "approved":
            raise BadRequest("设备已授权，请改用撤销设备")
        if row.status == "pending":
            row.status = "revoked"
            row.revoked_at = utcnow()
            row.expires_at = None
            await self.session.commit()

    async def list_capture_devices(self, actor: CurrentUser) -> list[TeardownCaptureDeviceOut]:
        rows = list(
            await self.session.scalars(
                select(TeardownCaptureDevice)
                .where(
                    TeardownCaptureDevice.owner_id == actor.id,
                    TeardownCaptureDevice.status.in_(("approved", "revoked")),
                )
                .order_by(TeardownCaptureDevice.created_at.desc(), TeardownCaptureDevice.id.desc())
            )
        )
        return [self._capture_device_out(row) for row in rows]

    async def revoke_capture_device(
        self, actor: CurrentUser, device_id: str
    ) -> TeardownCaptureDeviceOut:
        row = await self.session.get(TeardownCaptureDevice, device_id)
        if row is None or row.owner_id != actor.id:
            raise NotFound("采集设备不存在")
        if row.status != "revoked":
            row.status = "revoked"
            row.revoked_at = utcnow()
            await self.session.commit()
            await self.session.refresh(row)
        return self._capture_device_out(row)

    def capture_me(
        self, device: TeardownCaptureDevice, *, owner_name: str = ""
    ) -> TeardownCaptureMeOut:
        return TeardownCaptureMeOut(
            status=self._capture_effective_status(device),
            device_id=device.id,
            name=device.name,
            browser=device.browser,
            fingerprint=device.fingerprint,
            owner_name=owner_name,
        )

    async def get_capture_options(self) -> TeardownCaptureOptionsOut:
        products = list(
            await self.session.scalars(
                select(TeardownProduct).order_by(TeardownProduct.created_at, TeardownProduct.id)
            )
        )
        competitors = list(
            await self.session.scalars(
                select(TeardownCompetitor)
                .where(TeardownCompetitor.status == "active")
                .order_by(TeardownCompetitor.name, TeardownCompetitor.id)
            )
        )
        from modules.teardown.limits import get_limits
        from modules.teardown.schema import TeardownLimitsOut

        return TeardownCaptureOptionsOut(
            products=[TeardownCaptureOptionOut(id=p.id, name=p.name) for p in products],
            competitors=[TeardownCaptureOptionOut(id=c.id, name=c.name) for c in competitors],
            limits=TeardownLimitsOut.model_validate(get_limits().out()),
        )

    async def create_capture_item(
        self,
        actor: CurrentUser,
        device: TeardownCaptureDevice,
        payload: TeardownCaptureItemIn,
    ) -> CreativeItemOut:
        """登记一条浏览器采集的视频元数据；同一账号同平台同视频编号去重并刷新快照。"""
        capture = normalize_capture_payload(payload.model_dump())
        kind = (payload.ownership_kind or "").strip()
        if kind not in ("", "self", "competitor"):
            raise BadRequest("归属类型不合法")
        product_id = (payload.product_id or "").strip() or None
        if product_id and await self.session.get(TeardownProduct, product_id) is None:
            raise BadRequest("产品不存在")
        competitor_id = (payload.competitor_id or "").strip() or None
        if kind == "competitor":
            comp = await self.session.get(TeardownCompetitor, competitor_id or "")
            if comp is None:
                raise BadRequest("请选择归属竞品")
            if comp.status == "archived":
                raise BadRequest("已归档竞品不可选择")
        meta = build_capture_meta(
            capture,
            device_id=device.id,
            device_name=device.name,
            browser=device.browser,
        )
        title = (capture.title or f"{capture.platform_label}视频 {capture.video_id}")[
            :MAX_TITLE_LEN
        ]
        existing_rows = await self.session.scalars(
            select(TeardownItem)
            .where(
                TeardownItem.owner_id == actor.id,
                TeardownItem.origin == "extension",
                TeardownItem.platform == capture.platform,
            )
            .order_by(TeardownItem.created_at.desc(), TeardownItem.id.desc())
        )
        existing = next(
            (
                row
                for row in existing_rows
                if isinstance(row.source_meta, dict)
                and row.source_meta.get("videoId") == capture.video_id
            ),
            None,
        )
        if existing is not None:
            merged = dict(existing.source_meta or {})
            merged.update(meta)
            existing.source_meta = merged
            existing.source_url = capture.page_url
            if capture.author and not existing.author_name:
                existing.author_name = capture.author
            if not existing.title:
                existing.title = title
            await refresh_item_search_text_from_db(self.session, existing)
            await self.session.commit()
            await self.session.refresh(existing)
            return await self.get_item(existing.id)
        item_id = uuid.uuid4().hex
        row = TeardownItem(
            id=item_id,
            owner_id=actor.id,
            title=title,
            origin="extension",
            source_label="浏览器采集",
            source_url=capture.page_url,
            platform=capture.platform,
            author_name=capture.author,
            source_meta=meta,
            product_id=product_id,
            ownership_kind=kind,
            competitor_id=competitor_id if kind == "competitor" else None,
            cover_seed=f"cap-{item_id[:8]}",
            import_status="pending",
            duration_sec=0.0,
            storage_key="",
            playback_key="",
            playback_status="",
            file_name="",
            content_type="",
            language="",
            translated=False,
        )
        refresh_item_search_text(row)
        self.session.add(row)
        await self.session.commit()
        await self.session.refresh(row)
        return await self.get_item(row.id)

    async def delete_item(self, item_id: str) -> None:
        row = await self._get_item_row(item_id)
        # 排队中的报告（如刚上传后自动拆解）直接随条目一起删掉即可；
        # 只有正在跑的报告才拦（报告行被删会让在跑任务失去落点）。
        active = await self.session.scalar(
            select(TeardownReport.id)
            .where(TeardownReport.item_id == item_id, TeardownReport.status == "running")
            .limit(1)
        )
        if active is not None:
            raise Conflict("该视频正在拆解中，暂不能删除")
        keys_to_delete: list[str] = []
        if row.storage_key:
            keys_to_delete.append(row.storage_key)
            keys_to_delete.append(_cover_key(item_id))
        if row.playback_key and row.playback_key != row.storage_key:
            keys_to_delete.append(row.playback_key)
        reports = list(
            await self.session.scalars(
                select(TeardownReport).where(TeardownReport.item_id == item_id)
            )
        )
        report_ids = [rep.id for rep in reports]
        # 排队中的报告会随条目一起删掉；对应的批次条目必须在同一事务里标失败并
        # 重算批次状态，否则 worker 领取不到报告、批次条目永远停在 queued（审查 P2-8）。
        batch_conditions = [TeardownBatchItem.item_id == item_id]
        if report_ids:
            batch_conditions.append(TeardownBatchItem.report_id.in_(report_ids))
        batch_items = list(
            await self.session.scalars(
                select(TeardownBatchItem).where(
                    TeardownBatchItem.state.in_(("pending", "claimed", "queued")),
                    or_(*batch_conditions),
                )
            )
        )
        affected_batches: set[str] = set()
        for batch_item in batch_items:
            batch_item.state = "failed"
            batch_item.error = "视频已删除"
            batch_item.last_failure = batch_item.error
            batch_item.lease = ""
            affected_batches.add(batch_item.batch_id)
            self.session.add(
                TeardownBatchEvent(
                    batch_id=batch_item.batch_id,
                    video_id=batch_item.video_id,
                    event="item_failed",
                    note=batch_item.error,
                    created_by="",
                )
            )
        active_batch_states = ("pending", "claimed", "queued")
        for batch_id in affected_batches:
            batch = await self.session.get(TeardownBatch, batch_id)
            if batch is None or batch.status != "running":
                continue
            all_items = list(
                await self.session.scalars(
                    select(TeardownBatchItem).where(TeardownBatchItem.batch_id == batch_id)
                )
            )
            if any((it.state or "") in active_batch_states for it in all_items):
                continue
            batch.status = (
                "partial_failed" if any(it.state == "failed" for it in all_items) else "completed"
            )
        for rep in reports:
            if isinstance(rep.result, dict):
                for shot in rep.result.get("shots") or []:
                    key = str(shot.get("keyframe_key") or "") if isinstance(shot, dict) else ""
                    if key:
                        keys_to_delete.append(key)
            ev = await self.session.get(TeardownReportEvidence, rep.id)
            payload = ev.payload if ev is not None and isinstance(ev.payload, dict) else {}
            for shot in payload.get("shots") or []:
                frames = shot.get("frames") if isinstance(shot, dict) else None
                key = str(frames.get("stripKey") or "") if isinstance(frames, dict) else ""
                if key:
                    keys_to_delete.append(key)
        # 关联的脚本/对比与检查点一起清掉：无外键，不删会留下按脚本 id 仍可读写的孤儿行。
        if report_ids:
            await self.session.execute(
                delete(TeardownScript).where(TeardownScript.report_id.in_(report_ids))
            )
            await self.session.execute(
                delete(TeardownComparison).where(
                    or_(
                        TeardownComparison.left_report_id.in_(report_ids),
                        TeardownComparison.right_report_id.in_(report_ids),
                    )
                )
            )
            await delete_report_checkpoints(self.session, report_ids)
            await self.session.execute(
                delete(TeardownReportOriginal).where(
                    TeardownReportOriginal.report_id.in_(report_ids)
                )
            )
            await self.session.execute(
                delete(TeardownReportEvidence).where(
                    TeardownReportEvidence.report_id.in_(report_ids)
                )
            )
        await self.session.execute(
            delete(TeardownScriptSegment).where(TeardownScriptSegment.item_id == item_id)
        )
        await self.session.execute(
            delete(TeardownScriptSentence).where(TeardownScriptSentence.item_id == item_id)
        )
        await self.session.execute(
            delete(TeardownSegmentModule).where(TeardownSegmentModule.item_id == item_id)
        )
        await self.session.execute(
            delete(TeardownReportFeedback).where(TeardownReportFeedback.item_id == item_id)
        )
        await self.session.execute(delete(TeardownReport).where(TeardownReport.item_id == item_id))
        await self.session.execute(
            delete(TeardownRemakeItem).where(TeardownRemakeItem.creative_item_id == item_id)
        )
        await self.session.execute(
            delete(TeardownItemFeature).where(TeardownItemFeature.item_id == item_id)
        )
        await self.session.delete(row)
        await self.session.commit()
        orphan_keys: list[str] = []
        for key in dict.fromkeys(keys_to_delete):
            try:
                await get_storage().delete(key)
            except Exception as exc:  # noqa: BLE001 - 记录已删，失败的 key 登记供周期任务重试
                logger.warning("删除创意视频文件失败，登记待回收 key=%s: %s", key, exc)
                orphan_keys.append(key)
        if orphan_keys:
            await remember_orphan_objects(self.session, orphan_keys)
            await self.session.commit()

    async def _validate_classification_target(
        self, product_id: str | None, kind_value: str, competitor_id: str | None
    ) -> tuple[str | None, str, str | None]:
        kind = kind_value.strip()
        if kind not in ("", "self", "competitor"):
            raise BadRequest("归属类型不合法")
        product_id = (product_id or "").strip() or None
        if product_id and await self.session.get(TeardownProduct, product_id) is None:
            raise BadRequest("产品不存在")
        competitor_id = (competitor_id or "").strip() or None
        if kind == "competitor":
            comp = await self.session.get(TeardownCompetitor, competitor_id or "")
            if comp is None:
                raise BadRequest("请选择归属竞品")
            if comp.status == "archived":
                raise BadRequest("已归档竞品不可选择")
        return product_id, kind, competitor_id if kind == "competitor" else None

    async def classify_item(self, item_id: str, payload: ClassificationIn) -> CreativeItemOut:
        row = await self._get_item_row(item_id)
        if payload.revision is not None and int(payload.revision) != int(row.revision or 1):
            raise Conflict("该素材已被修改，请刷新后重试")
        product_id, kind, competitor_id = await self._validate_classification_target(
            payload.product_id, payload.ownership_kind, payload.competitor_id
        )
        row.product_id = product_id
        row.ownership_kind = kind
        row.competitor_id = competitor_id
        row.revision = int(row.revision or 1) + 1
        await self.session.commit()
        await self.session.refresh(row)
        reports = (await self._reports_by_item([row.id])).get(row.id, [])
        names = await self._competitor_names([row.competitor_id or ""])
        owners = await user_names(self.session, [row.owner_id])
        manual, metrics = await self._item_extras([row])
        cost, roi = metrics.get(row.id, (None, None))
        return _serialize_item(
            row,
            reports,
            await _presigned(row.playback_key or row.storage_key),
            await _cover_url(row.id, row.storage_key),
            names.get(row.competitor_id or "", ""),
            owners.get(row.owner_id, ""),
            manual_edited=row.id in manual,
            cost=cost,
            roi=roi,
        )

    async def batch_classify_items(self, payload: BatchClassificationIn) -> BatchClassificationOut:
        """批量归类：1–200 条，revision 乐观锁，任一冲突整批不保存。"""
        seen: set[str] = set()
        for entry in payload.items:
            if entry.item_id in seen:
                raise BadRequest("素材不能重复")
            seen.add(entry.item_id)
        product_id, kind, competitor_id = await self._validate_classification_target(
            payload.product_id, payload.ownership_kind, payload.competitor_id
        )
        ids = [entry.item_id for entry in payload.items]
        rows = list(
            await self.session.scalars(select(TeardownItem).where(TeardownItem.id.in_(ids)))
        )
        by_id = {row.id: row for row in rows}
        missing = [item_id for item_id in ids if item_id not in by_id]
        if missing:
            raise BadRequest(f"有 {len(missing)} 条素材不存在或已被移除，请刷新后重试")
        conflicts = [
            entry.item_id
            for entry in payload.items
            if int(entry.revision) != int(by_id[entry.item_id].revision or 1)
        ]
        if conflicts:
            raise Conflict(f"有 {len(conflicts)} 条素材已被修改，请刷新后重试")
        for entry in payload.items:
            row = by_id[entry.item_id]
            row.product_id = product_id
            row.ownership_kind = kind
            row.competitor_id = competitor_id
            row.revision = int(row.revision or 1) + 1
        await self.session.commit()
        return BatchClassificationOut(updated=len(rows))

    # ---------------- 产品 / 竞品 ----------------
    async def list_products(self) -> list[TeardownProductWithCountOut]:
        products = list(
            await self.session.scalars(
                select(TeardownProduct).order_by(TeardownProduct.created_at, TeardownProduct.id)
            )
        )
        rows = await self.session.execute(
            select(TeardownItem.product_id, func.count())
            .where(TeardownItem.product_id.is_not(None))
            .group_by(TeardownItem.product_id)
        )
        counts = {pid: int(n) for pid, n in rows.all() if pid}
        return [
            TeardownProductWithCountOut(
                id=p.id, name=p.name, note=p.note, creative_count=counts.get(p.id, 0)
            )
            for p in products
        ]

    async def create_product(self, payload: TeardownProductIn) -> TeardownProductOut:
        name = payload.name.strip()
        if not name:
            raise BadRequest("请填写产品名称")
        if len(name) > 80:
            raise BadRequest("产品名称不超过 80 个字")
        exists = await self.session.scalar(
            select(TeardownProduct.id).where(TeardownProduct.name == name)
        )
        if exists:
            raise Conflict("产品名称已存在")
        row = TeardownProduct(id=uuid.uuid4().hex, name=name, note=payload.note.strip())
        self.session.add(row)
        await self.session.commit()
        await self.session.refresh(row)
        return TeardownProductOut.model_validate(row)

    async def update_product(
        self, product_id: str, payload: TeardownProductUpdateIn
    ) -> TeardownProductOut:
        row = await self.session.get(TeardownProduct, product_id)
        if row is None:
            raise NotFound("产品不存在")
        name = payload.name.strip()
        if not name:
            raise BadRequest("请填写产品名称")
        if len(name) > 80:
            raise BadRequest("产品名称不超过 80 个字")
        dup = await self.session.scalar(
            select(TeardownProduct.id).where(
                TeardownProduct.name == name, TeardownProduct.id != product_id
            )
        )
        if dup:
            raise Conflict("产品名称已存在")
        row.name = name
        row.note = (payload.note or "").strip()
        await self.session.commit()
        await self.session.refresh(row)
        return TeardownProductOut.model_validate(row)

    async def delete_product(self, product_id: str) -> None:
        row = await self.session.get(TeardownProduct, product_id)
        if row is None:
            raise NotFound("产品不存在")
        used = await self.session.scalar(
            select(TeardownItem.id).where(TeardownItem.product_id == product_id).limit(1)
        )
        if used:
            raise Conflict("该产品下还有关联创意，请先调整创意归类")
        await self.session.delete(row)
        await self.session.commit()

    async def collect_product(
        self, product_id: str, payload: TeardownCollectIn
    ) -> TeardownUpdatedOut:
        row = await self.session.get(TeardownProduct, product_id)
        if row is None:
            raise NotFound("产品不存在")
        ids = [i for i in dict.fromkeys(payload.creative_ids) if i]
        items = (
            list(await self.session.scalars(select(TeardownItem).where(TeardownItem.id.in_(ids))))
            if ids
            else []
        )
        for item in items:
            item.product_id = product_id
        await self.session.commit()
        return TeardownUpdatedOut(updated=len(items))

    async def list_competitors(self) -> list[TeardownCompetitorWithCountOut]:
        competitors = list(
            await self.session.scalars(
                select(TeardownCompetitor).order_by(
                    TeardownCompetitor.created_at, TeardownCompetitor.id
                )
            )
        )
        items = list(
            await self.session.scalars(
                select(TeardownItem).where(
                    TeardownItem.ownership_kind == "competitor",
                    TeardownItem.competitor_id.is_not(None),
                )
            )
        )
        creative_counts: dict[str, int] = {}
        item_owner: dict[str, str] = {}
        for item in items:
            if item.competitor_id:
                creative_counts[item.competitor_id] = creative_counts.get(item.competitor_id, 0) + 1
                item_owner[item.id] = item.competitor_id
        report_counts: dict[str, int] = {}
        if item_owner:
            succeeded = await self.session.scalars(
                select(TeardownReport.item_id).where(
                    TeardownReport.status == "succeeded",
                    TeardownReport.item_id.in_(list(item_owner)),
                )
            )
            for item_id in succeeded:
                cid = item_owner.get(item_id)
                if cid:
                    report_counts[cid] = report_counts.get(cid, 0) + 1
        return [
            TeardownCompetitorWithCountOut(
                id=c.id,
                name=c.name,
                status=c.status,  # type: ignore[arg-type]
                shop_account=c.shop_account,
                douyin_url=c.douyin_url,
                note=c.note,
                creative_count=creative_counts.get(c.id, 0),
                report_count=report_counts.get(c.id, 0),
            )
            for c in competitors
        ]

    async def create_competitor(self, payload: TeardownCompetitorIn) -> TeardownCompetitorOut:
        name = payload.name.strip()
        if not name:
            raise BadRequest("请填写竞品名称")
        if len(name) > 80:
            raise BadRequest("竞品名称不超过 80 个字")
        exists = await self.session.scalar(
            select(TeardownCompetitor.id).where(TeardownCompetitor.name == name)
        )
        if exists:
            raise Conflict("竞品名称已存在")
        row = TeardownCompetitor(
            id=uuid.uuid4().hex,
            name=name,
            status="active",
            shop_account=payload.shop_account.strip()[:120],
            douyin_url=payload.douyin_url.strip(),
            note=payload.note.strip(),
        )
        self.session.add(row)
        await self.session.commit()
        await self.session.refresh(row)
        return TeardownCompetitorOut.model_validate(row)

    async def update_competitor(
        self, competitor_id: str, payload: TeardownCompetitorUpdateIn
    ) -> TeardownCompetitorOut:
        row = await self.session.get(TeardownCompetitor, competitor_id)
        if row is None:
            raise NotFound("竞品不存在")
        if payload.name is not None:
            name = payload.name.strip()
            if not name:
                raise BadRequest("请填写竞品名称")
            if len(name) > 80:
                raise BadRequest("竞品名称不超过 80 个字")
            dup = await self.session.scalar(
                select(TeardownCompetitor.id).where(
                    TeardownCompetitor.name == name, TeardownCompetitor.id != competitor_id
                )
            )
            if dup:
                raise Conflict("竞品名称已存在")
            row.name = name
        if payload.shop_account is not None:
            row.shop_account = payload.shop_account.strip()[:120]
        if payload.douyin_url is not None:
            row.douyin_url = payload.douyin_url.strip()
        if payload.note is not None:
            row.note = payload.note.strip()
        await self.session.commit()
        await self.session.refresh(row)
        return TeardownCompetitorOut.model_validate(row)

    async def toggle_competitor_archive(self, competitor_id: str) -> TeardownCompetitorOut:
        row = await self.session.get(TeardownCompetitor, competitor_id)
        if row is None:
            raise NotFound("竞品不存在")
        row.status = "archived" if row.status == "active" else "active"
        await self.session.commit()
        await self.session.refresh(row)
        return TeardownCompetitorOut.model_validate(row)

    async def collect_competitor(
        self, competitor_id: str, payload: TeardownCollectIn
    ) -> TeardownUpdatedOut:
        row = await self.session.get(TeardownCompetitor, competitor_id)
        if row is None:
            raise NotFound("竞品不存在")
        if row.status == "archived":
            raise BadRequest("已归档竞品不能收录创意")
        ids = [i for i in dict.fromkeys(payload.creative_ids) if i]
        items = (
            list(await self.session.scalars(select(TeardownItem).where(TeardownItem.id.in_(ids))))
            if ids
            else []
        )
        for item in items:
            item.ownership_kind = "competitor"
            item.competitor_id = competitor_id
        await self.session.commit()
        return TeardownUpdatedOut(updated=len(items))

    # ---------------- 标签 CRUD ----------------
    async def add_tag(self, group_id: str, payload: TeardownTagIn) -> TeardownTagOut:
        group = await self.session.get(TeardownTagGroup, group_id)
        if group is None:
            raise NotFound("标签组不存在")
        name = payload.name.strip()
        if not name:
            raise BadRequest("请填写标签名称")
        if len(name) > 20:
            raise BadRequest("标签名称不超过 20 个字")
        dup = await self.session.scalar(
            select(TeardownTag.id).where(
                TeardownTag.group_id == group_id,
                TeardownTag.name == name,
                TeardownTag.active.is_(True),
            )
        )
        if dup:
            raise Conflict("该标签已存在")
        stage = payload.stage if group.purpose == "structure" else None
        inactive = await self.session.scalar(
            select(TeardownTag).where(
                TeardownTag.group_id == group_id,
                TeardownTag.name == name,
                TeardownTag.active.is_(False),
            )
        )
        if inactive is not None:
            inactive.active = True
            inactive.stage = stage
            row = inactive
        else:
            max_order = await self.session.scalar(select(func.max(TeardownTag.sort_order)))
            row = TeardownTag(
                id=uuid.uuid4().hex,
                group_id=group_id,
                name=name,
                stage=stage,
                sort_order=int(max_order or 0) + 1,
                active=True,
            )
            self.session.add(row)
        await self.session.commit()
        await self.session.refresh(row)
        return TeardownTagOut.model_validate(row)

    async def update_tag(self, tag_id: str, payload: TeardownTagUpdateIn) -> TeardownTagOut:
        row = await self.session.get(TeardownTag, tag_id)
        if row is None or not row.active:
            raise NotFound("标签不存在")
        group = await self.session.get(TeardownTagGroup, row.group_id)
        if payload.name is not None:
            name = payload.name.strip()
            if not name or len(name) > 20:
                raise BadRequest("标签名称需为 1–20 个字")
            dup = await self.session.scalar(
                select(TeardownTag.id).where(
                    TeardownTag.group_id == row.group_id,
                    TeardownTag.name == name,
                    TeardownTag.active.is_(True),
                    TeardownTag.id != tag_id,
                )
            )
            if dup:
                raise Conflict("同组内标签重名")
            row.name = name
        if (
            group is not None
            and group.purpose == "structure"
            and "stage" in payload.model_fields_set
        ):
            row.stage = payload.stage
        await self.session.commit()
        await self.session.refresh(row)
        return TeardownTagOut.model_validate(row)

    async def delete_tag(self, tag_id: str) -> None:
        row = await self.session.get(TeardownTag, tag_id)
        if row is None or not row.active:
            raise NotFound("标签不存在")
        group = await self.session.get(TeardownTagGroup, row.group_id)
        if group is not None and group.purpose == "structure":
            active_count = await self.session.scalar(
                select(func.count())
                .select_from(TeardownTag)
                .where(TeardownTag.group_id == row.group_id, TeardownTag.active.is_(True))
            )
            if int(active_count or 0) <= 1:
                raise BadRequest("结构段落标签至少保留一个")
        row.active = False
        await self.session.commit()

    # ---------------- 模板 CRUD ----------------
    async def create_template(self, payload: TeardownTemplateIn) -> TemplateOut:
        groups = await self.list_tag_groups()
        name = (payload.name or payload.spec.name).strip()
        spec = payload.spec.model_copy(deep=True)
        spec.name = name
        _validate_template_spec(spec, groups)
        row = TeardownTemplate(
            id=uuid.uuid4().hex,
            name=name,
            description=payload.description.strip(),
            spec=spec.model_dump(),
            built_in=False,
            revision=1,
        )
        self.session.add(row)
        await self.session.commit()
        await self.session.refresh(row)
        return self._template_out(row)

    async def update_template(
        self, template_id: str, payload: TeardownTemplateUpdateIn
    ) -> TemplateOut:
        row = await self.session.get(TeardownTemplate, template_id)
        if row is None:
            raise NotFound("拆解模板不存在")
        if row.built_in:
            raise BadRequest("内置模板只读，请复制后修改")
        groups = await self.list_tag_groups()
        name = (payload.name if payload.name is not None else payload.spec.name).strip()
        spec = payload.spec.model_copy(deep=True)
        spec.name = name
        _validate_template_spec(spec, groups)
        row.name = name
        row.description = (
            payload.description if payload.description is not None else row.description
        ).strip()
        row.spec = spec.model_dump()
        row.revision += 1
        await self.session.commit()
        await self.session.refresh(row)
        return self._template_out(row)

    async def delete_template(self, template_id: str) -> None:
        row = await self.session.get(TeardownTemplate, template_id)
        if row is None:
            raise NotFound("拆解模板不存在")
        if row.built_in:
            raise BadRequest("内置模板不可删除")
        await self.session.execute(
            delete(TeardownRuleBinding).where(TeardownRuleBinding.template_id == row.id)
        )
        await self.session.delete(row)
        await self.session.commit()

    async def duplicate_template(self, template_id: str) -> TemplateOut:
        src = await self.session.get(TeardownTemplate, template_id)
        if src is None:
            raise NotFound("拆解模板不存在")
        groups = await self.list_tag_groups()
        name = (src.name + " 副本")[:40]
        spec = TeardownTemplateSpecOut.model_validate(copy.deepcopy(src.spec))
        spec.name = name
        _validate_template_spec(spec, groups)
        row = TeardownTemplate(
            id=uuid.uuid4().hex,
            name=name,
            description=src.description,
            spec=spec.model_dump(),
            built_in=False,
            revision=1,
        )
        self.session.add(row)
        await self.session.commit()
        await self.session.refresh(row)
        return self._template_out(row)

    # ---------------- 翻拍片单 / 有米云状态 / 手机地址 ----------------
    async def list_remake_items(self) -> list[TeardownRemakeItemOut]:
        rows = list(
            await self.session.scalars(
                select(TeardownRemakeItem).order_by(
                    TeardownRemakeItem.created_at.desc(), TeardownRemakeItem.creative_item_id
                )
            )
        )
        ids = [r.creative_item_id for r in rows]
        if not ids:
            return []
        items = {
            i.id: i
            for i in await self.session.scalars(
                select(TeardownItem).where(TeardownItem.id.in_(ids))
            )
        }
        product_ids = [i.product_id for i in items.values() if i.product_id]
        products = (
            {
                p.id: p.name
                for p in await self.session.scalars(
                    select(TeardownProduct).where(TeardownProduct.id.in_(set(product_ids)))
                )
            }
            if product_ids
            else {}
        )
        comp_names = await self._competitor_names([i.competitor_id or "" for i in items.values()])
        reports = await self._reports_by_item(list(items))
        out: list[TeardownRemakeItemOut] = []
        for row in rows:
            item = items.get(row.creative_item_id)
            if item is None:
                continue
            succeeded = next((r for r in reports.get(item.id, []) if r.status == "succeeded"), None)
            comp_name = (
                comp_names.get(item.competitor_id or "", "")
                if item.ownership_kind == "competitor"
                else ""
            )
            out.append(
                TeardownRemakeItemOut(
                    creative_item_id=item.id,
                    title=item.title,
                    duration_sec=round(float(item.duration_sec or 0), 2),
                    source_label=item.source_label,
                    product_name=products.get(item.product_id or "", ""),
                    competitor_name=comp_name,
                    added_at=row.created_at,
                    has_report=succeeded is not None,
                    report_id=succeeded.id if succeeded else None,
                    cover_seed=item.cover_seed,
                    cover_url=await _cover_url(item.id, item.storage_key),
                )
            )
        return out

    async def add_remake_items(self, payload: TeardownRemakeAddIn) -> TeardownRemakeAddOut:
        ids = [i for i in dict.fromkeys(payload.creative_ids) if i]
        if not ids:
            return TeardownRemakeAddOut()
        existing_items = set(
            await self.session.scalars(select(TeardownItem.id).where(TeardownItem.id.in_(ids)))
        )
        existing_rows = set(
            await self.session.scalars(
                select(TeardownRemakeItem.creative_item_id).where(
                    TeardownRemakeItem.creative_item_id.in_(ids)
                )
            )
        )
        added = already = 0
        for item_id in ids:
            if item_id not in existing_items:
                continue
            if item_id in existing_rows:
                already += 1
                continue
            self.session.add(TeardownRemakeItem(creative_item_id=item_id))
            added += 1
        await self.session.commit()
        return TeardownRemakeAddOut(added=added, already=already)

    async def remove_remake_item(self, creative_item_id: str) -> None:
        await self.session.execute(
            delete(TeardownRemakeItem).where(
                TeardownRemakeItem.creative_item_id == creative_item_id
            )
        )
        await self.session.commit()

    async def _youmi_override(self) -> str:
        value = await get_json(self.session, _YOUMI_STATUS_KEY)
        return value if value in _YOUMI_OVERRIDES else "auto"

    async def get_youmi_status(self) -> TeardownYoumiStatusOut:
        """返回状态快照；浏览器未连接时把拉起 / 自动登录丢到后台，不等它完成。"""
        override = await self._youmi_override()
        if override in ("disabled", "expired"):
            return TeardownYoumiStatusOut(status=override)
        snapshot = await youmi.status_snapshot()
        if snapshot == "connected":
            return TeardownYoumiStatusOut(status=snapshot)
        if not youmi.session_busy():
            youmi.kick_session()
        if youmi.session_busy():
            return TeardownYoumiStatusOut(status="starting")
        return TeardownYoumiStatusOut(status=snapshot)

    async def set_youmi_status(self, payload: TeardownYoumiStatusIn) -> TeardownYoumiStatusOut:
        status = payload.status.strip()
        if status not in ("connected", "expired", "disabled"):
            raise BadRequest("有米云状态不合法")
        override = "auto" if status == "connected" else status
        # 覆盖状态落 app_meta：进程重启/多实例下保持一致（不再是进程内全局变量）。
        await set_json(
            self.session,
            _YOUMI_STATUS_KEY,
            override,
            detail="有米云采集状态",
        )
        await self.session.commit()
        if override == "auto":
            # 用户主动点「重新检测」：不等冷却，立刻在后台重新连一次
            youmi.kick_session(force=True)
        return await self.get_youmi_status()

    async def _youmi_ready(self) -> None:
        status = (await self.get_youmi_status()).status
        if status == "starting":
            raise BadRequest("有米云采集浏览器正在启动，请稍后再试")
        if status == "disabled":
            raise BadRequest("有米云采集未启用或采集浏览器未启动")
        if status == "expired":
            raise BadRequest("有米云登录态已失效，请在采集浏览器重新登录")

    async def _youmi_imported_ids(self) -> set[str]:
        metas = await self.session.scalars(
            select(TeardownItem.source_meta).where(TeardownItem.origin == "youmi_web")
        )
        out: set[str] = set()
        for meta in metas:
            if isinstance(meta, dict) and meta.get("externalId"):
                out.add(str(meta["externalId"]))
        return out

    async def _competitor_by_youmi_name(self, name: str) -> TeardownCompetitor | None:
        """按有米云解析出的竞品名匹配启用中的竞品（忽略首尾空白与大小写）。"""
        target = name.strip().casefold()
        if not target:
            return None
        rows = list(
            await self.session.scalars(
                select(TeardownCompetitor).where(TeardownCompetitor.status == "active")
            )
        )
        return next(
            (row for row in rows if row.name.strip().casefold() == target),
            None,
        )

    async def _youmi_item_by_external_id(self, external_id: str) -> str | None:
        rows = await self.session.execute(
            select(TeardownItem.id, TeardownItem.source_meta).where(
                TeardownItem.origin == "youmi_web"
            )
        )
        for item_id, meta in rows.all():
            if isinstance(meta, dict) and str(meta.get("externalId") or "") == external_id:
                return str(item_id)
        return None

    async def search_youmi(self, payload: TeardownYoumiSearchIn) -> TeardownYoumiSearchOut:
        await self._youmi_ready()
        data = await youmi.search(payload)
        imported = await self._youmi_imported_ids()
        for item in data["items"]:
            item["imported"] = str(item.get("externalId") or "") in imported
        return TeardownYoumiSearchOut.model_validate(data)

    async def youmi_preview(self, payload: TeardownYoumiPreviewIn) -> TeardownYoumiPreviewOut:
        await self._youmi_ready()
        url, title = await youmi.prepare_preview_url(payload, payload.external_id.strip())
        return TeardownYoumiPreviewOut(url=url, title=title)

    async def import_youmi(
        self, actor: CurrentUser, payload: TeardownYoumiImportIn
    ) -> TeardownYoumiImportOut:
        await self._youmi_ready()
        is_competitor_search = (payload.mode or "").strip() == "competitor"
        resolved_competitor_name = ""
        if is_competitor_search and (payload.query or "").strip():
            try:
                resolved_competitor_name = await youmi.resolve_competitor_name(
                    payload.query, payload.type
                )
            except Exception as exc:  # noqa: BLE001 - 解析失败交给 find_material 报具体错误
                logger.debug("有米云竞品名解析失败，导入时再解析: %s", exc)
        matched_existing_competitor = (
            await self._competitor_by_youmi_name(resolved_competitor_name)
            if resolved_competitor_name
            else None
        )
        results: list[TeardownYoumiImportResultOut] = []
        for entry in payload.items[:20]:
            ext = entry.external_id.strip()
            if not ext:
                results.append(TeardownYoumiImportResultOut(external_id="", status="failed"))
                continue
            existing = await self._youmi_item_by_external_id(ext)
            if existing:
                if matched_existing_competitor is not None:
                    existing_row = await self.session.get(TeardownItem, existing)
                    if existing_row is not None and not existing_row.ownership_kind:
                        existing_row.ownership_kind = "competitor"
                        existing_row.competitor_id = matched_existing_competitor.id
                        existing_meta = (
                            dict(existing_row.source_meta or {})
                            if isinstance(existing_row.source_meta, dict)
                            else {}
                        )
                        existing_meta["youmiMode"] = "competitor"
                        existing_meta["competitorName"] = resolved_competitor_name
                        existing_row.source_meta = existing_meta
                        await self.session.commit()
                results.append(
                    TeardownYoumiImportResultOut(
                        external_id=ext, status="already", item_id=existing
                    )
                )
                continue
            try:
                material = await youmi.find_material(payload, ext)
                if material is None:
                    raise BadRequest("有米云未找到该素材")
                competitor_name = ""
                matched_competitor_id = ""
                if is_competitor_search:
                    competitor_name = (
                        material.competitor_name
                        or resolved_competitor_name
                        or payload.query
                        or ""
                    ).strip()
                    if competitor_name:
                        matched = (
                            matched_existing_competitor
                            if competitor_name == resolved_competitor_name
                            and matched_existing_competitor is not None
                            else await self._competitor_by_youmi_name(competitor_name)
                        )
                        if matched is not None:
                            matched_competitor_id = matched.id
                with tempfile.TemporaryDirectory(prefix="youmi-") as folder:
                    path = Path(folder) / f"{ext}.mp4"
                    await youmi.download_video_to_path(material, path)
                    created = await self.register_upload(
                        actor,
                        local_path=path,
                        file_name=f"{ext}.mp4",
                        title=(entry.title or material.title)[:MAX_TITLE_LEN],
                        content_type="video/mp4",
                    )
                row = await self.session.get(TeardownItem, created.id)
                if row is not None:
                    row.origin = "youmi_web"
                    row.source_label = "有米云"
                    row.source_url = material.source_url[:2000]
                    row.keyword = (payload.query or "")[:120]
                    row.platform = material.platform
                    row.author_name = material.author_name[:80] or "抖音"
                    meta: dict[str, Any] = {"externalId": ext, "metrics": material.metrics}
                    if competitor_name:
                        meta["youmiMode"] = "competitor"
                        meta["competitorName"] = competitor_name
                    row.source_meta = meta
                    if matched_competitor_id:
                        row.ownership_kind = "competitor"
                        row.competitor_id = matched_competitor_id
                    await self.session.commit()
                results.append(
                    TeardownYoumiImportResultOut(
                        external_id=ext, status="importing", item_id=created.id
                    )
                )
            except Exception as exc:  # noqa: BLE001 - 单条失败不影响其它条
                logger.warning("有米云素材导入失败 id=%s: %s", ext, exc)
                await self.session.rollback()
                results.append(TeardownYoumiImportResultOut(external_id=ext, status="failed"))
        return TeardownYoumiImportOut(results=results)

    def lan_address(self, path: str) -> TeardownLanAddressOut:
        clean = path if path.startswith("/") else "/" + path
        candidates = ["http://" + ip + ":5173" for ip in list_lan_ips()]
        if not candidates:
            candidates.append("http://127.0.0.1:5173")
        return TeardownLanAddressOut(url=candidates[0] + clean, candidates=candidates)

    # ---------------- 拆片对比 ----------------
    async def _comparison_out(self, row: TeardownComparison) -> TeardownComparisonOut:
        conclusion = (
            ComparisonConclusionOut.model_validate(row.conclusion)
            if isinstance(row.conclusion, dict)
            else None
        )
        source_updated = False
        if row.status == "succeeded" and isinstance(row.conclusion, dict):
            for report_id, saved_hash in (
                (row.left_report_id, row.left_snapshot_hash or ""),
                (row.right_report_id, row.right_snapshot_hash or ""),
            ):
                rep = await self.session.get(TeardownReport, report_id)
                if rep is None or not isinstance(rep.result, dict):
                    source_updated = True
                    break
                if saved_hash and result_fingerprint(rep.result) != saved_hash:
                    source_updated = True
                    break
        return TeardownComparisonOut(
            id=row.id,
            left_report_id=row.left_report_id,
            right_report_id=row.right_report_id,
            status=row.status,  # type: ignore[arg-type]
            conclusion=conclusion,
            model=row.model,
            source_updated=source_updated,
            created_at=row.created_at,
            finished_at=row.finished_at,
        )

    async def create_comparison(self, payload: TeardownCompareCreateIn) -> TeardownComparisonOut:
        # 按 id 升序锁两份报告：同对报告的并发创建与刷新串行，避免各建一条付费对比。
        locked_reports = list(
            await self.session.scalars(
                select(TeardownReport)
                .where(TeardownReport.id.in_([payload.left_report_id, payload.right_report_id]))
                .order_by(TeardownReport.id)
                .with_for_update()
            )
        )
        by_id = {report.id: report for report in locked_reports}
        left = by_id.get(payload.left_report_id)
        right = by_id.get(payload.right_report_id)
        if left is None or right is None:
            raise BadRequest("请选择两条已完成的拆解报告")
        if (
            left.status != "succeeded"
            or right.status != "succeeded"
            or not left.result
            or not right.result
        ):
            raise BadRequest("只能选择已完成的拆解报告进行对比")
        if left.item_id == right.item_id:
            raise BadRequest("同一条视频不能作为两侧对比")
        existing = await self.session.scalar(
            select(TeardownComparison)
            .where(
                TeardownComparison.left_report_id == left.id,
                TeardownComparison.right_report_id == right.id,
                TeardownComparison.status == "running",
            )
            .order_by(TeardownComparison.created_at.desc())
            .limit(1)
        )
        if existing is not None:
            return await self._comparison_out(existing)
        row = TeardownComparison(
            id=uuid.uuid4().hex,
            left_report_id=left.id,
            right_report_id=right.id,
            left_snapshot_hash=result_fingerprint(left.result or {}),
            right_snapshot_hash=result_fingerprint(right.result or {}),
            status="running",
            conclusion=None,
            model="",
        )
        self.session.add(row)
        await self.session.commit()
        await self.session.refresh(row)
        try:
            await get_queue().enqueue(
                Job(
                    name="teardown.compare",
                    payload={"comparisonId": row.id},
                    idempotency_key=f"teardown.compare:{row.id}",
                    max_attempts=1,
                    timeout_sec=900,
                )
            )
        except Exception as exc:  # noqa: BLE001 - 入队失败要让记录可见地失败
            logger.warning("拆片对比入队失败 id=%s: %s", row.id, exc)
            row.status = "failed"
            row.error_message = f"任务入队失败：{exc}"[:300]
            row.finished_at = utcnow()
            await self.session.commit()
        return await self._comparison_out(row)

    async def latest_comparison(
        self, left_report_id: str, right_report_id: str
    ) -> TeardownComparisonOut | None:
        if not left_report_id or not right_report_id:
            return None
        row = await self.session.scalar(
            select(TeardownComparison)
            .where(
                TeardownComparison.left_report_id == left_report_id,
                TeardownComparison.right_report_id == right_report_id,
            )
            .order_by(TeardownComparison.created_at.desc(), TeardownComparison.id.desc())
            .limit(1)
        )
        return await self._comparison_out(row) if row is not None else None

    async def list_comparisons(
        self,
        *,
        left_report_id: str = "",
        right_report_id: str = "",
        limit: int = 20,
    ) -> list[TeardownComparisonHistoryOut]:
        size = max(1, min(50, limit))
        stmt = select(TeardownComparison)
        if left_report_id and right_report_id:
            stmt = stmt.where(
                or_(
                    and_(
                        TeardownComparison.left_report_id == left_report_id,
                        TeardownComparison.right_report_id == right_report_id,
                    ),
                    and_(
                        TeardownComparison.left_report_id == right_report_id,
                        TeardownComparison.right_report_id == left_report_id,
                    ),
                )
            )
        elif left_report_id:
            stmt = stmt.where(
                or_(
                    TeardownComparison.left_report_id == left_report_id,
                    TeardownComparison.right_report_id == left_report_id,
                )
            )
        elif right_report_id:
            stmt = stmt.where(
                or_(
                    TeardownComparison.left_report_id == right_report_id,
                    TeardownComparison.right_report_id == right_report_id,
                )
            )
        rows = list(
            await self.session.scalars(
                stmt.order_by(
                    TeardownComparison.created_at.desc(), TeardownComparison.id.desc()
                ).limit(size)
            )
        )
        report_ids = {
            rid for row in rows for rid in (row.left_report_id, row.right_report_id) if rid
        }
        reports: dict[str, TeardownReport] = {}
        items: dict[str, TeardownItem] = {}
        if report_ids:
            report_rows = await self.session.scalars(
                select(TeardownReport).where(TeardownReport.id.in_(list(report_ids)))
            )
            reports = {rep.id: rep for rep in report_rows}
            item_ids = {rep.item_id for rep in reports.values() if rep.item_id}
            if item_ids:
                item_rows = await self.session.scalars(
                    select(TeardownItem).where(TeardownItem.id.in_(list(item_ids)))
                )
                items = {item.id: item for item in item_rows}

        def _title(report_id: str) -> str:
            rep = reports.get(report_id)
            if rep is None:
                return "已删除报告"
            item = items.get(rep.item_id)
            if item is not None and item.title:
                return item.title
            return rep.template_name or "未命名视频"

        return [
            TeardownComparisonHistoryOut(
                id=row.id,
                left_report_id=row.left_report_id,
                right_report_id=row.right_report_id,
                left_title=_title(row.left_report_id),
                right_title=_title(row.right_report_id),
                status=row.status,  # type: ignore[arg-type]
                model=row.model,
                error_message=row.error_message,
                created_at=row.created_at,
                finished_at=row.finished_at,
            )
            for row in rows
        ]

    async def get_comparison(self, comparison_id: str) -> TeardownComparisonOut:
        row = await self.session.get(TeardownComparison, comparison_id)
        if row is None:
            raise NotFound("对照记录不存在")
        return await self._comparison_out(row)

    async def refresh_comparison(self, comparison_id: str) -> TeardownComparisonOut:
        old = await self.session.get(TeardownComparison, comparison_id)
        if old is None:
            raise NotFound("对照记录不存在")
        return await self.create_comparison(
            TeardownCompareCreateIn(
                left_report_id=old.left_report_id, right_report_id=old.right_report_id
            )
        )

    # ---------------- 同款脚本 ----------------
    @staticmethod
    def _script_out(
        row: TeardownScript,
        *,
        selection_stale: bool = False,
        selection_error: str = "",
    ) -> TeardownScriptOut:
        return TeardownScriptOut(
            id=row.id,
            report_id=row.report_id,
            item_id=row.item_id,
            brief=ScriptBriefIn.model_validate(row.brief),
            script=ScriptBodyIn.model_validate(row.script or {}),
            model=row.model,
            status=row.status,
            error_message=row.error_message,
            finished_at=row.finished_at,
            template_key=row.template_key or "",
            template_name=row.template_name or "",
            template_edit_url=_template_edit_url(row.template_key or ""),
            selection_stale=selection_stale,
            selection_error=selection_error,
            updated_at=row.updated_at,
        )

    @staticmethod
    def _is_resplitting_report(report: TeardownReport | None) -> bool:
        return bool(
            report is not None
            and report.status in ("queued", "running")
            and report.stage == "resplit"
            and isinstance(report.result, dict)
        )

    @classmethod
    def _script_selection_for(
        cls, row: TeardownScript, report: TeardownReport | None
    ) -> tuple[bool, str]:
        brief = row.brief if isinstance(row.brief, dict) else {}
        if cls._is_resplitting_report(report):
            return True, "该镜头已重新拆解，请重新选择镜头"
        if (
            report is None
            or report.status != "succeeded"
            or not isinstance(report.result, dict)
        ):
            return True, "拆解报告不存在或未完成，请重新选择镜头"
        return script_selection_state(report.result, brief)

    async def _script_task_out(
        self,
        row: TeardownScript,
        *,
        item: TeardownItem | None = None,
        report: TeardownReport | None = None,
        video_url: str | None = None,
    ) -> TeardownScriptTaskOut:
        if item is None:
            item = await self.session.get(TeardownItem, row.item_id)
        item_title = item.title if item is not None else ""
        if video_url is None:
            video_url = (
                await _presigned(item.playback_key or item.storage_key)
                if item is not None
                else ""
            )
        if report is None:
            report = await self.session.get(TeardownReport, row.report_id)
        brief = ScriptBriefIn.model_validate(row.brief or {})
        result = report.result if report is not None and isinstance(report.result, dict) else {}
        if self._is_resplitting_report(report):
            selection_stale, selection_error = True, "该镜头已重新拆解，请重新选择镜头"
        elif (
            report is None
            or report.status != "succeeded"
            or not isinstance(report.result, dict)
        ):
            selection_stale, selection_error = True, "拆解报告不存在或未完成，请重新选择镜头"
        else:
            selection_stale, selection_error = script_selection_state(result, row.brief or {})
        shots: list[TeardownScriptShotOut] = []
        if not selection_stale:
            try:
                sel_indices, sel_ids, _selected_total = validate_shot_selection(
                    result,
                    shot_ids=brief.shot_ids,
                    shot_indices=brief.shot_indices,
                )
            except ValueError:
                selection_stale = True
                selection_error = "该镜头已重新拆解，请重新选择镜头"
            else:
                brief = brief.model_copy(
                    update={"shot_indices": sel_indices, "shot_ids": sel_ids}
                )
                by_id = {
                    shot_id_or_legacy(shot): shot
                    for shot in result.get("shots") or []
                    if isinstance(shot, dict)
                }
                for sid in sel_ids:
                    shot = by_id.get(sid)
                    if shot is None:
                        continue
                    try:
                        idx = int(shot.get("index") or 0)
                    except (TypeError, ValueError):
                        continue
                    if idx <= 0:
                        continue
                    start = _num_or_none(shot.get("start_sec")) or 0.0
                    end = _num_or_none(shot.get("end_sec")) or 0.0
                    key = str(shot.get("keyframe_key") or "")
                    shots.append(
                        TeardownScriptShotOut(
                            index=idx,
                            start_sec=round(start, 2),
                            end_sec=round(end, 2),
                            duration_sec=round(max(0.0, end - start), 2),
                            transcript=str(
                                shot.get("transcript_zh") or shot.get("transcript_original") or ""
                            )[:200],
                            keyframe_url=await _presigned(key),
                        )
                    )
        return TeardownScriptTaskOut(
            id=row.id,
            report_id=row.report_id,
            item_id=row.item_id,
            item_title=item_title,
            video_url=video_url,
            brief=brief,
            script=ScriptBodyIn.model_validate(row.script or {}),
            model=row.model,
            status=row.status,
            error_message=row.error_message,
            finished_at=row.finished_at,
            template_key=row.template_key or "",
            template_name=row.template_name or "",
            template_edit_url=_template_edit_url(row.template_key or ""),
            selection_stale=selection_stale,
            selection_error=selection_error,
            updated_at=row.updated_at,
            shots=shots,
        )

    async def create_script(self, report_id: str, payload: ScriptBriefIn) -> TeardownScriptOut:
        report = await self.session.scalar(
            select(TeardownReport).where(TeardownReport.id == report_id).with_for_update()
        )
        if report is None:
            raise NotFound("拆解报告不存在")
        if report.status != "succeeded" or not isinstance(report.result, dict):
            raise BadRequest("需要先完成拆解才能生成同款脚本")
        active = await self.session.scalar(
            select(TeardownScript.id)
            .where(
                TeardownScript.report_id == report.id,
                TeardownScript.status.in_(("queued", "running")),
            )
            .limit(1)
        )
        if active:
            raise Conflict("该报告已有脚本正在生成，请稍候")
        points = split_points(payload.selling_points)
        if not points:
            raise BadRequest("请填写核心卖点")
        if not payload.shot_ids:
            stale, stale_error = script_selection_state(
                report.result, {"shot_indices": payload.shot_indices}
            )
            if stale:
                raise BadRequest(stale_error)
        try:
            shot_indices, shot_ids, selected_total = validate_shot_selection(
                report.result,
                shot_ids=payload.shot_ids,
                shot_indices=payload.shot_indices,
            )
        except ValueError as exc:
            raise BadRequest(str(exc)) from exc
        product_name = payload.product_name.strip() or "我们的产品"
        audience = payload.audience.strip() or "目标人群"
        extra = payload.extra.strip()
        raw_duration = float(payload.duration_sec or 0.0)
        if raw_duration <= 0:
            raw_duration = selected_total or MAX_REMAKE_DURATION_SEC
        if raw_duration < 1.0 or raw_duration > MAX_REMAKE_DURATION_SEC:
            raise BadRequest(f"目标时长需在 1～{MAX_REMAKE_DURATION_SEC:g} 秒之间")
        duration = round(raw_duration, 2)
        insight_notes = [
            str(note).strip()[:300] for note in payload.insight_notes if str(note).strip()
        ][:8]
        brief = {
            "product_name": product_name,
            "selling_points": "、".join(points),
            "audience": audience,
            "extra": extra,
            "duration_sec": duration,
            "shot_indices": shot_indices,
            "shot_ids": shot_ids,
            "insight_notes": insight_notes,
        }
        row = TeardownScript(
            id=uuid.uuid4().hex,
            report_id=report.id,
            item_id=report.item_id,
            brief=brief,
            script={},
            model="",
            status="queued",
            error_message="",
        )
        self.session.add(row)
        await self.session.commit()
        await self.session.refresh(row)
        try:
            await get_queue().enqueue(
                Job(
                    name=SCRIPT_JOB_NAME,
                    payload={"scriptId": row.id},
                    idempotency_key=f"teardown.script:{row.id}",
                    max_attempts=1,
                    timeout_sec=600,
                )
            )
        except Exception as exc:  # noqa: BLE001 - 入队失败要让草稿可见地失败
            logger.warning("脚本生成任务入队失败 script=%s: %s", row.id, exc)
            row.status = "failed"
            row.error_message = f"任务入队失败：{exc}"[:300]
            row.finished_at = utcnow()
            await self.session.commit()
        return self._script_out(row)

    async def list_scripts_by_report(self, report_id: str) -> list[TeardownScriptOut]:
        report = await self.session.get(TeardownReport, report_id)
        if report is None:
            raise NotFound("拆解报告不存在")
        rows = list(
            await self.session.scalars(
                select(TeardownScript)
                .where(TeardownScript.report_id == report_id)
                .order_by(
                    TeardownScript.updated_at.desc(),
                    TeardownScript.created_at.desc(),
                    TeardownScript.id.desc(),
                )
            )
        )
        out: list[TeardownScriptOut] = []
        for row in rows:
            stale, error = self._script_selection_for(row, report)
            out.append(
                self._script_out(row, selection_stale=stale, selection_error=error)
            )
        return out

    async def list_scripts(self) -> list[TeardownScriptTaskOut]:
        """翻拍任务列表：新复刻任务在前；无镜头选择的旧草稿不展示。"""
        rows = list(
            await self.session.scalars(
                select(TeardownScript)
                .order_by(
                    TeardownScript.updated_at.desc(),
                    TeardownScript.created_at.desc(),
                    TeardownScript.id.desc(),
                )
                .limit(200)
            )
        )
        def _has_shot_selection(row: TeardownScript) -> bool:
            brief = row.brief if isinstance(row.brief, dict) else {}
            for key in ("shot_indices", "shot_ids"):
                value = brief.get(key)
                if isinstance(value, list) and value:
                    return True
            return False

        rows = [row for row in rows if _has_shot_selection(row)]
        if not rows:
            return []
        item_ids = {row.item_id for row in rows}
        report_ids = {row.report_id for row in rows}
        items = {
            item.id: item
            for item in await self.session.scalars(
                select(TeardownItem).where(TeardownItem.id.in_(item_ids))
            )
        }
        video_urls = {
            item_id: await _presigned(item.playback_key or item.storage_key)
            for item_id, item in items.items()
        }
        reports = {
            report.id: report
            for report in await self.session.scalars(
                select(TeardownReport).where(TeardownReport.id.in_(report_ids))
            )
        }
        out: list[TeardownScriptTaskOut] = []
        for row in rows:
            out.append(
                await self._script_task_out(
                    row,
                    item=items.get(row.item_id),
                    report=reports.get(row.report_id),
                    video_url=video_urls.get(row.item_id, ""),
                )
            )
        return out

    async def retry_script(self, script_id: str) -> TeardownScriptTaskOut:
        """重试失败的复刻任务：沿用原 brief 与所选镜头，原地重新入队。"""
        row = await self.session.get(TeardownScript, script_id)
        if row is None:
            raise NotFound("复刻任务不存在")
        if row.status not in ("failed", "succeeded"):
            raise BadRequest("只有已完成或失败的复刻任务可以重试")
        report = await self.session.get(TeardownReport, row.report_id)
        if self._is_resplitting_report(report):
            raise BadRequest("该镜头已重新拆解，请重新选择镜头")
        if report is None or report.status != "succeeded" or not isinstance(report.result, dict):
            raise BadRequest("需要先完成拆解才能重试复刻")
        active = await self.session.scalar(
            select(TeardownScript.id)
            .where(
                TeardownScript.report_id == row.report_id,
                TeardownScript.status.in_(("queued", "running")),
                TeardownScript.id != row.id,
            )
            .limit(1)
        )
        if active:
            raise Conflict("该报告已有复刻任务正在生成，请稍候")
        brief = dict(row.brief or {})
        stale, stale_error = script_selection_state(report.result, brief)
        if stale:
            raise BadRequest(stale_error)
        raw_indices = brief.get("shot_indices")
        raw_ids = brief.get("shot_ids")
        try:
            shot_indices, shot_ids, selected_total = validate_shot_selection(
                report.result,
                shot_ids=[str(x) for x in raw_ids] if isinstance(raw_ids, list) else [],
                shot_indices=raw_indices if isinstance(raw_indices, list) else [],
            )
        except ValueError as exc:
            raise BadRequest(str(exc)) from exc
        raw_duration = float(brief.get("duration_sec") or 0.0) or selected_total
        if raw_duration < 1.0 or raw_duration > MAX_REMAKE_DURATION_SEC:
            raise BadRequest(f"目标时长需在 1～{MAX_REMAKE_DURATION_SEC:g} 秒之间")
        brief["shot_indices"] = shot_indices
        brief["shot_ids"] = shot_ids
        brief["duration_sec"] = round(raw_duration, 2)
        row.brief = brief
        row.status = "queued"
        row.error_message = ""
        row.finished_at = None
        row.model = ""
        row.updated_at = utcnow()
        await self.session.commit()
        try:
            await get_queue().enqueue(
                Job(
                    name=SCRIPT_JOB_NAME,
                    payload={"scriptId": row.id},
                    idempotency_key=f"teardown.script:{row.id}:retry:{uuid.uuid4().hex[:8]}",
                    max_attempts=1,
                    timeout_sec=600,
                )
            )
        except Exception as exc:  # noqa: BLE001 - 入队失败要让任务可见地失败
            logger.warning("复刻任务重试入队失败 script=%s: %s", row.id, exc)
            row.status = "failed"
            row.error_message = f"任务入队失败：{exc}"[:300]
            row.finished_at = utcnow()
            await self.session.commit()
        return await self._script_task_out(row, report=report)

    async def get_script(self, script_id: str) -> TeardownScriptOut:
        row = await self.session.get(TeardownScript, script_id)
        if row is None:
            raise NotFound("脚本草稿不存在")
        report = await self.session.get(TeardownReport, row.report_id)
        stale, error = self._script_selection_for(row, report)
        return self._script_out(row, selection_stale=stale, selection_error=error)

    async def update_script(
        self, script_id: str, payload: TeardownScriptUpdateIn
    ) -> TeardownScriptOut:
        row = await self.session.get(TeardownScript, script_id)
        if row is None:
            raise NotFound("脚本草稿不存在")
        if row.status != "succeeded":
            raise BadRequest("脚本尚未生成完成，暂不能编辑")
        body = payload.script
        title = body.title.strip()
        if not title:
            raise BadRequest("标题不能为空")
        if not body.shots:
            raise BadRequest("至少需要一条分镜")
        shots: list[dict[str, Any]] = []
        for index, shot in enumerate(body.shots, start=1):
            voiceover = shot.voiceover.strip()
            visual = shot.visual_prompt.strip()
            if not voiceover and not visual:
                raise BadRequest(f"第 {index} 镜的口播和画面不能同时为空")
            if shot.duration_sec <= 0:
                raise BadRequest(f"第 {index} 镜时长必须大于 0")
            speaker = shot.speaker.strip()[:40]
            dialogue: list[dict[str, str]] = []
            for entry in shot.dialogue[:12]:
                text = entry.text.strip()[:500]
                if not text:
                    continue
                dialogue.append({"speaker": entry.speaker.strip()[:40], "text": text})
            if dialogue:
                squashed = re.sub(r"[\s，。！？、；：,.!?;:…\"'“”‘’]+", "", voiceover)
                if not all(
                    re.sub(r"[\s，。！？、；：,.!?;:…\"'“”‘’]+", "", row["text"]) in squashed
                    for row in dialogue
                ):
                    # 用户改过口播原文：旧的逐句归属已对不上，清掉避免下游误用
                    dialogue = []
                elif not speaker:
                    speakers = {row["speaker"] for row in dialogue if row["speaker"]}
                    if len(speakers) == 1:
                        speaker = next(iter(speakers))
            shot_payload: dict[str, Any] = {
                "index": index,
                "duration_sec": round(float(shot.duration_sec), 2),
                "voiceover": voiceover,
                "visual_prompt": visual,
            }
            if speaker:
                shot_payload["speaker"] = speaker
            if dialogue:
                shot_payload["dialogue"] = dialogue
            shots.append(shot_payload)
        slots: list[dict[str, Any]] = []
        for slot in body.reference_slots[:4]:
            role = slot.role.strip()[:40]
            note = slot.note.strip()[:120]
            if not role and not note:
                continue
            index = len(slots) + 1
            slots.append({"index": index, "role": role or f"参考图{index}", "note": note})
        video_prompt = body.video_prompt.strip()[:8000]
        row.script = {
            "title": title,
            "summary": body.summary.strip(),
            "shots": shots,
            "video_prompt": video_prompt,
            "reference_slots": slots,
            # 人工改过之后旧的问题清单就过期了：按新内容重算，审核人看到的永远是当前状态
            "quality_issues": script_quality_issues(
                {"shots": shots, "video_prompt": video_prompt, "reference_slots": slots},
                float((row.brief or {}).get("duration_sec") or 0.0),
            ),
        }
        await self.session.commit()
        await self.session.refresh(row)
        return self._script_out(row)

    async def package_script_template(
        self, script_id: str, payload: TeardownScriptPackageIn, actor: CurrentUser
    ) -> TeardownScriptOut:
        """把复刻脚本的提示词封装为模板草稿（只存草稿，不发布、不生成）。"""
        row = await self.session.get(TeardownScript, script_id)
        if row is None:
            raise NotFound("脚本草稿不存在")
        if row.status != "succeeded":
            raise BadRequest("脚本尚未生成完成，暂不能封装为模板")
        script = row.script or {}
        prompt = str(script.get("video_prompt") or "").strip()
        if not prompt:
            raise BadRequest("这条脚本还没有生成的提示词，不能封装为模板")

        brief = row.brief or {}
        title = str(script.get("title") or "").strip()
        name = (payload.name or title or "未命名模板").strip()[:160]
        default_key = "td-" + str(row.id).replace("-", "").lower()[:16]
        key = (payload.key or default_key).strip()
        model = (payload.model or "").strip()

        duration: float | None = payload.duration_sec
        if duration is None:
            raw = _num_or_none(brief.get("duration_sec"))
            duration = float(int(raw + 0.5)) if raw and raw > 0 else None
        params: dict[str, Any] = {
            "aspectRatio": (payload.aspect_ratio or "9:16").strip() or "9:16",
            "resolution": (payload.resolution or "720P").strip() or "720P",
        }
        if duration is not None and duration > 0:
            params["durationSec"] = duration

        item_title = ""
        item = await self.session.get(TeardownItem, row.item_id)
        if item is not None:
            item_title = item.title
        parts = [f"由拆解复刻脚本封装（脚本 {row.id}）"]
        if item_title:
            parts.append(f"参考视频：{item_title}")
        product_name = str(brief.get("product_name") or "").strip()
        if product_name:
            parts.append(f"产品：{product_name}")
        selling = str(brief.get("selling_points") or "").strip()
        if selling:
            parts.append(f"卖点：{selling}")

        try:
            template_payload = build_prompt_template_payload(
                key=key,
                name=name,
                description="\n".join(parts)[:2000],
                model=model,
                params=params,
                prompt=prompt,
                reference_slots=list(script.get("reference_slots") or []),
                slot_tag_ids=payload.slot_tag_ids,
            )
        except ValueError as exc:
            raise BadRequest(str(exc)) from exc

        base_url = _workbench_base_url()
        if not base_url:
            raise BadRequest(
                "还没有配置 AI 工作台地址：请管理员在运维面板 → 工作台 里填写 AI 工作台地址"
            )
        try:
            config = await user_workbench_config(self.session, actor.id)
        except Exception as exc:  # noqa: BLE001 - 解密失败等统一给可操作提示
            raise BadRequest(
                "读取个人资料里的 AI 工作台账号失败，请重新填写工作台密码后再试"
            ) from exc
        if config is None:
            raise BadRequest(
                "还没有配置 AI 工作台账号：请在头像 → 个人资料 里填写工作台账号和密码"
            )
        try:
            saved = await create_template_draft(
                base_url=base_url,
                username=config.username,
                password=config.password,
                payload=template_payload,
            )
        except WorkbenchError as exc:
            raise _workbench_package_error(exc) from exc
        saved_key = str(saved.get("key") or "").strip()
        saved_name = str(saved.get("name") or name).strip()
        row.template_key = saved_key[:64]
        row.template_name = saved_name[:160]
        await self.session.commit()
        await self.session.refresh(row)
        return self._script_out(row)

    # ---------------- 报告 ----------------
    async def _auto_analyze_item(self, item: TeardownItem, *, template_id: str = "") -> None:
        """视频就绪后自动发起拆解（与来源无关）；失败只记日志，不影响入库。"""
        try:
            await self.create_report(item.id, template_id)
        except Conflict:
            logger.info("自动拆解跳过：该视频已有进行中的拆解 item=%s", item.id)
        except Exception as exc:  # noqa: BLE001 - 自动拆解失败不影响入库本身
            logger.warning("自动拆解发起失败 item=%s: %s", item.id, exc)

    async def create_report(
        self, item_id: str, template_id: str = "", *, allow_reuse: bool = True
    ) -> ReportOut:
        # 先锁创意行：「查在途再插入」需要串行化，否则并发请求会各建一条付费报告。
        item = await self.session.scalar(
            select(TeardownItem).where(TeardownItem.id == item_id).with_for_update()
        )
        if item is None:
            raise NotFound("创意视频不存在")
        if item.import_status != "ready":
            if _awaits_source(item):
                if item.origin == "extension":
                    raise BadRequest("采集条目还没有视频，请先上传视频补片")
                raise BadRequest("链接条目还没有视频，请先上传视频补片")
            raise BadRequest("视频尚未导入完成，暂不能拆解")
        active = await self.session.scalar(
            select(TeardownReport.id)
            .where(
                TeardownReport.item_id == item_id, TeardownReport.status.in_(("queued", "running"))
            )
            .limit(1)
        )
        if active is not None:
            raise Conflict("该视频已有正在进行的拆解，请等待完成")
        resolved_template_id = await self.resolve_template_id(item, template_id)
        template = await self.session.get(TeardownTemplate, resolved_template_id)
        if template is None:
            raise BadRequest("拆解模板不存在")
        template_digest = spec_digest(template.spec)
        reuse_digest = report_reuse_digest(
            template_digest, item.storage_key, item.ownership_kind or ""
        )
        # 同条件复用：同一条目、同一视频文件、同一规则摘要与归属已有成功报告 → 直接返回，
        # 不新建报告也不重新调模型。批次自带复用检查（含商品口径），由它传 allow_reuse=False，
        # 避免两条口径不一致导致批次条目被标成 queued 却指向一份不会再跑的已完成报告。
        if allow_reuse:
            # 同条件复用还要求报告带当前版本的证据包：抽帧 / 证据升级后旧报告不复用，
            # 重新拆一次才能拿到新证据（升级前拆的报告没有证据行 → 不复用）。
            evidence_ready = select(TeardownReportEvidence.report_id).where(
                TeardownReportEvidence.version == EVIDENCE_VERSION
            )
            existing = await self.session.scalar(
                select(TeardownReport)
                .where(
                    TeardownReport.item_id == item_id,
                    TeardownReport.status == "succeeded",
                    TeardownReport.reuse_digest == reuse_digest,
                    TeardownReport.id.in_(evidence_ready),
                )
                .order_by(
                    TeardownReport.finished_at.desc(),
                    TeardownReport.created_at.desc(),
                    TeardownReport.id.desc(),
                )
                .limit(1)
            )
            if existing is not None:
                logger.info(
                    "拆解命中同条件复用 item=%s report=%s", item_id, existing.id
                )
                return await _report_out(existing)
        row = TeardownReport(
            item_id=item_id,
            template_id=template.id,
            template_revision=template.revision,
            template_name=template.name,
            template_snapshot=copy.deepcopy(template.spec),
            template_digest=template_digest,
            reuse_digest=reuse_digest,
            status="queued",
            stage="preflight",
            progress_pct=0,
            shots_done=0,
            shots_total=0,
            warnings=[],
        )
        self.session.add(row)
        await self.session.commit()
        await self.session.refresh(row)
        try:
            await get_queue().enqueue(
                Job(
                    name=ANALYZE_JOB_NAME,
                    payload={"reportId": row.id},
                    idempotency_key=f"teardown.analyze:{row.id}",
                    max_attempts=1,
                    timeout_sec=1800,
                )
            )
        except Exception as exc:  # noqa: BLE001 - 入队失败要让报告可见地失败，不留下永远 queued 的行
            logger.warning("拆解任务入队失败 report=%s: %s", row.id, exc)
            row.status = "failed"
            row.stage = "done"
            row.error_message = f"任务入队失败：{exc}"[:300]
            row.finished_at = utcnow()
            await self.session.commit()
        return await _report_out(row)

    async def resume_report(self, report_id: str) -> ReportOut:
        """继续拆解一条失败的报告：复用检查点里已完成的阶段与镜头，原地续跑。"""
        row = await self.session.scalar(
            select(TeardownReport)
            .where(TeardownReport.id == report_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if row is None:
            raise NotFound("拆解报告不存在")
        if row.status in ("queued", "running"):
            raise Conflict("该报告正在拆解中，请等待完成")
        if row.status != "failed":
            raise BadRequest("只有失败的拆解报告可以继续拆解；已完成的报告请重新拆解")
        item = await self.session.get(TeardownItem, row.item_id)
        if item is None or not item.storage_key:
            raise BadRequest("创意视频不存在或没有可读取的源文件")
        row.status = "queued"
        row.stage = "preflight"
        row.progress_pct = 0
        row.shots_done = 0
        row.error_message = ""
        row.finished_at = None
        row.updated_at = utcnow()
        await self.session.commit()
        await self.session.refresh(row)
        try:
            await get_queue().enqueue(
                Job(
                    name=ANALYZE_JOB_NAME,
                    payload={"reportId": row.id, "resume": True},
                    idempotency_key=f"teardown.analyze:{row.id}:resume:{uuid.uuid4().hex[:8]}",
                    max_attempts=1,
                    timeout_sec=1800,
                )
            )
        except Exception as exc:  # noqa: BLE001 - 入队失败要让报告可见地失败
            logger.warning("继续拆解任务入队失败 report=%s: %s", row.id, exc)
            row.status = "failed"
            row.stage = "done"
            row.error_message = f"任务入队失败：{exc}"[:300]
            row.finished_at = utcnow()
            await self.session.commit()
        return await _report_out(row)

    async def retry_failed_shots(self, report_id: str) -> ReportOut:
        """补跑已完成报告里的失败镜头：只重跑 vision_failed 镜头并重算综合，原地更新。"""
        row = await self.session.scalar(
            select(TeardownReport)
            .where(TeardownReport.id == report_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if row is None:
            raise NotFound("拆解报告不存在")
        if row.status in ("queued", "running"):
            raise Conflict("该报告正在拆解中，请等待完成")
        if row.status != "succeeded" or not isinstance(row.result, dict):
            raise BadRequest("只有已完成的拆解报告可以补跑失败镜头")
        shots = row.result.get("shots")
        shot_list = shots if isinstance(shots, list) else []
        failed = [
            shot for shot in shot_list if isinstance(shot, dict) and shot.get("vision_failed")
        ]
        if not failed:
            raise BadRequest("这份报告没有失败的镜头，无需补跑")
        item = await self.session.get(TeardownItem, row.item_id)
        if item is None or not item.storage_key:
            raise BadRequest("创意视频不存在或没有可读取的源文件")
        total_shots = len([shot for shot in shot_list if isinstance(shot, dict)])
        row.status = "queued"
        row.stage = "visual"
        row.progress_pct = 0
        row.shots_done = 0
        row.shots_total = len(failed)
        row.error_message = ""
        row.finished_at = None
        row.updated_at = utcnow()
        await self.session.commit()
        await self.session.refresh(row)
        try:
            await get_queue().enqueue(
                Job(
                    name=ANALYZE_JOB_NAME,
                    payload={"reportId": row.id, "repair": True},
                    idempotency_key=f"teardown.analyze:{row.id}:repair:{uuid.uuid4().hex[:8]}",
                    max_attempts=1,
                    timeout_sec=1800,
                )
            )
        except Exception as exc:  # noqa: BLE001 - 入队失败不能让成功报告卡在 queued
            logger.warning("补跑失败镜头任务入队失败 report=%s: %s", row.id, exc)
            warning = f"补跑失败：任务入队失败：{exc}"[:300]
            result = copy.deepcopy(row.result) if isinstance(row.result, dict) else None
            warnings = [
                str(w) for w in (row.warnings or []) if w and not str(w).startswith("补跑失败：")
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
            await self.session.commit()
        return await _report_out(row)

    async def resplit_report(self, report_id: str, payload: TeardownReportResplitIn) -> ReportOut:
        """单镜头重新拆解：按 1–4 个断点把指定镜头原地拆成 2–5 个新镜头。"""
        row = await self.session.scalar(
            select(TeardownReport)
            .where(TeardownReport.id == report_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if row is None:
            raise NotFound("拆解报告不存在")
        if row.status in ("queued", "running"):
            raise Conflict("该报告正在处理中，请等待完成")
        if row.status != "succeeded" or not isinstance(row.result, dict):
            raise BadRequest("只有已完成的拆解报告可以重新拆解镜头")
        result = copy.deepcopy(row.result)
        ensure_shot_ids(result)
        shot = find_shot_by_id(result, payload.shot_id)
        if shot is None:
            raise BadRequest("该镜头不存在或已重新拆解，请刷新报告")
        target_id = shot_id_of(shot)
        try:
            breakpoints = normalize_breakpoints(shot, payload.breakpoints)
        except ValueError as exc:
            raise BadRequest(str(exc)) from exc
        item = await self.session.get(TeardownItem, row.item_id)
        if item is None or not item.storage_key:
            raise BadRequest("创意视频不存在或没有可读取的源文件")
        total_shots = len([s for s in result.get("shots") or [] if isinstance(s, dict)])
        row.result = result
        row.status = "queued"
        row.stage = "resplit"
        row.progress_pct = 0
        row.shots_done = 0
        row.shots_total = len(breakpoints) + 1
        row.error_message = ""
        row.finished_at = None
        row.updated_at = utcnow()
        await self.session.commit()
        await self.session.refresh(row)
        try:
            await get_queue().enqueue(
                Job(
                    name=ANALYZE_JOB_NAME,
                    payload={
                        "reportId": row.id,
                        "resplit": {"shotId": target_id, "breakpoints": breakpoints},
                    },
                    idempotency_key=f"teardown.analyze:{row.id}:resplit:{uuid.uuid4().hex[:8]}",
                    max_attempts=1,
                    timeout_sec=1800,
                )
            )
        except Exception as exc:  # noqa: BLE001 - 入队失败不能让成功报告卡在 queued
            logger.warning("重新拆解镜头任务入队失败 report=%s: %s", row.id, exc)
            warning = f"重新拆解失败：任务入队失败：{exc}"[:300]
            result = copy.deepcopy(row.result) if isinstance(row.result, dict) else None
            warnings = [
                str(w)
                for w in (row.warnings or [])
                if w and not str(w).startswith("重新拆解失败：")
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
            await self.session.commit()
        return await _report_out(row)

    async def batch_create_reports(self, payload: TeardownBatchReportIn) -> TeardownBatchReportOut:
        """批量开始拆解：逐个跳过不可用视频，其余创建 queued 报告并入队。"""
        item_ids = list(dict.fromkeys(i.strip() for i in payload.item_ids if i and i.strip()))
        if not item_ids:
            raise BadRequest("请选择要拆解的视频")
        if len(item_ids) > MAX_BATCH_REPORTS:
            raise BadRequest(f"单次最多批量拆解 {MAX_BATCH_REPORTS} 条视频")
        requested_template_id = (payload.template_id or "").strip()
        fixed_template: TeardownTemplate | None = None
        if requested_template_id:
            fixed_template = await self.session.get(TeardownTemplate, requested_template_id)
            if fixed_template is None:
                raise BadRequest("拆解模板不存在")
        templates_cache: dict[str, TeardownTemplate | None] = {}
        if fixed_template is not None:
            templates_cache[fixed_template.id] = fixed_template
        # 与 create_report 同一把锁（按 id 升序防死锁）：批量与单条并发不会为同一条视频各建一份。
        item_rows = list(
            await self.session.scalars(
                select(TeardownItem)
                .where(TeardownItem.id.in_(item_ids))
                .order_by(TeardownItem.id)
                .with_for_update()
            )
        )
        items = {item.id: item for item in item_rows}
        active_result = await self.session.scalars(
            select(TeardownReport.item_id).where(
                TeardownReport.item_id.in_(item_ids),
                TeardownReport.status.in_(("queued", "running")),
            )
        )
        active = set(active_result.all())
        skipped: list[TeardownBatchSkippedOut] = []
        rows: list[TeardownReport] = []
        for item_id in item_ids:
            item = items.get(item_id)
            if item is None:
                skipped.append(
                    TeardownBatchSkippedOut(item_id=item_id, title="", reason="视频不存在")
                )
                continue
            if item.import_status != "ready":
                if item.import_status == "failed":
                    reason = "视频导入失败"
                elif _awaits_source(item):
                    reason = (
                        "采集条目需先上传视频补片"
                        if item.origin == "extension"
                        else "链接条目需先上传视频补片"
                    )
                else:
                    reason = "视频尚未导入完成"
                skipped.append(
                    TeardownBatchSkippedOut(item_id=item_id, title=item.title, reason=reason)
                )
                continue
            if item_id in active:
                skipped.append(
                    TeardownBatchSkippedOut(
                        item_id=item_id, title=item.title, reason="已有正在进行的拆解"
                    )
                )
                continue
            template = fixed_template
            if template is None:
                resolved_id = await self.resolve_template_id(item, "")
                if resolved_id not in templates_cache:
                    templates_cache[resolved_id] = await self.session.get(
                        TeardownTemplate, resolved_id
                    )
                template = templates_cache.get(resolved_id)
                if template is None:
                    skipped.append(
                        TeardownBatchSkippedOut(
                            item_id=item_id, title=item.title, reason="拆解模板不存在"
                        )
                    )
                    continue
            row = TeardownReport(
                item_id=item_id,
                template_id=template.id,
                template_revision=template.revision,
                template_name=template.name,
                template_snapshot=copy.deepcopy(template.spec),
                template_digest=spec_digest(template.spec),
                status="queued",
                stage="preflight",
                progress_pct=0,
                shots_done=0,
                shots_total=0,
                warnings=[],
            )
            self.session.add(row)
            rows.append(row)
        if rows:
            await self.session.commit()
            for row in rows:
                await self.session.refresh(row)
            failed: set[str] = set()
            for row in rows:
                try:
                    await get_queue().enqueue(
                        Job(
                            name=ANALYZE_JOB_NAME,
                            payload={"reportId": row.id},
                            idempotency_key=f"teardown.analyze:{row.id}",
                            max_attempts=1,
                            timeout_sec=1800,
                        )
                    )
                except Exception as exc:  # noqa: BLE001 - 入队失败要让记录可见地失败
                    logger.warning("批量拆解任务入队失败 report=%s: %s", row.id, exc)
                    row.status = "failed"
                    row.stage = "done"
                    row.error_message = f"任务入队失败：{exc}"[:300]
                    row.finished_at = utcnow()
                    failed.add(row.id)
            if failed:
                await self.session.commit()
                for row in rows:
                    if row.id in failed:
                        await self.session.refresh(row)
        created = [await _report_out(row) for row in rows]
        return TeardownBatchReportOut(created=created, skipped=skipped)

    async def list_reports(self, item_id: str) -> list[ReportOut]:
        await self._get_item_row(item_id)
        rows = list(
            await self.session.scalars(
                select(TeardownReport)
                .where(TeardownReport.item_id == item_id)
                .order_by(TeardownReport.created_at.desc(), TeardownReport.id.desc())
            )
        )
        return [await _report_out(row) for row in rows]

    async def get_report(self, report_id: str) -> ReportOut:
        row = await self.session.get(TeardownReport, report_id)
        if row is None:
            raise NotFound("拆解报告不存在")
        return await _report_out(row)

    async def get_report_evidence(self, report_id: str) -> TeardownReportEvidenceOut:
        """拆解证据包（只读）：采集层的逐镜头多帧拼图、词级时间、语速与停顿。

        旧报告（证据包上线前拆的）没有该行 → available=false，不臆造；
        拼图对象 key 在返回时签短期可读地址（stripUrl）。
        """
        row = await self.session.get(TeardownReport, report_id)
        if row is None:
            raise NotFound("拆解报告不存在")
        ev = await self.session.get(TeardownReportEvidence, report_id)
        if ev is None or not isinstance(ev.payload, dict):
            return TeardownReportEvidenceOut(report_id=report_id, available=False)
        payload = copy.deepcopy(ev.payload)
        shots_raw = payload.get("shots")
        shots: list[dict[str, Any]] = []
        if isinstance(shots_raw, list):
            for shot in shots_raw:
                if not isinstance(shot, dict):
                    continue
                item_shot = dict(shot)
                frames_raw = item_shot.get("frames")
                frames = dict(frames_raw) if isinstance(frames_raw, dict) else {}
                key = str(frames.get("stripKey") or "")
                frames["stripUrl"] = await _presigned(key) if key else ""
                item_shot["frames"] = frames
                shots.append(item_shot)
        video_raw = payload.get("video")
        asr_raw = payload.get("asr")
        return TeardownReportEvidenceOut(
            report_id=report_id,
            available=True,
            version=int(ev.version or 0),
            video=dict(video_raw) if isinstance(video_raw, dict) else {},
            asr=dict(asr_raw) if isinstance(asr_raw, dict) else {},
            shots=shots,
            updated_at=ev.updated_at,
        )

    async def get_report_raw(self, report_id: str) -> TeardownReportRawOut:
        """报告原始档案：规则快照、当前结果与 AI 原值、来源 / 批次原表、用量明细。

        统一脱敏并限制体积，避免外泄签名链接 / 凭据。
        """
        row = await self.session.get(TeardownReport, report_id)
        if row is None:
            raise NotFound("拆解报告不存在")
        item = await self.session.get(TeardownItem, row.item_id)
        original_rows = await self._originals_rows(report_id)
        originals = [
            TeardownReportRawOriginalOut(
                kind=kind, target_key=target_key, value=orig.value, badge=orig.badge or ""
            )
            for (kind, target_key), orig in sorted(original_rows.items())
        ]
        source_out: TeardownReportRawSourceOut | None = None
        if item is not None:
            source_out = TeardownReportRawSourceOut(
                origin=item.origin or "",
                source_label=item.source_label or "",
                source_url=item.source_url or "",
                source_meta=dict(item.source_meta or {}),
                keyword=item.keyword or "",
                platform=item.platform or "",
                author_name=item.author_name or "",
                product_id=item.product_id or "",
                ownership_kind=item.ownership_kind or "",
                competitor_id=item.competitor_id or "",
                period=item.period or "",
                yyt_video_id=item.yyt_video_id or "",
                match_status=item.match_status or "",
                created_at=item.created_at,
            )
        batch_out: TeardownReportRawBatchOut | None = None
        batch_item = await self.session.scalar(
            select(TeardownBatchItem)
            .where(TeardownBatchItem.report_id == report_id)
            .order_by(TeardownBatchItem.created_at.desc())
            .limit(1)
        )
        if batch_item is None:
            batch_item = await self.session.scalar(
                select(TeardownBatchItem)
                .where(
                    TeardownBatchItem.item_id == row.item_id,
                    TeardownBatchItem.report_id == "",
                )
                .order_by(TeardownBatchItem.created_at.desc())
                .limit(1)
            )
        if batch_item is not None:
            batch_row = await self.session.get(TeardownBatch, batch_item.batch_id)
            if batch_row is not None:
                from modules.teardown.metrics import TeardownMetricsService

                metric_rows = list(
                    await self.session.scalars(
                        select(TeardownMetricSnapshot)
                        .where(
                            TeardownMetricSnapshot.batch_id == batch_row.id,
                            TeardownMetricSnapshot.video_id == batch_item.video_id,
                        )
                        .order_by(
                            TeardownMetricSnapshot.row_no.asc(),
                            TeardownMetricSnapshot.fetched_at.asc(),
                        )
                    )
                )
                record = batch_item.record if isinstance(batch_item.record, dict) else {}
                batch_out = TeardownReportRawBatchOut(
                    batch_id=batch_row.id,
                    batch_name=batch_row.name or "",
                    batch_source=batch_row.source or "",
                    batch_status=batch_row.status or "",
                    plan=dict(batch_row.plan or {}),
                    video_id=batch_item.video_id or "",
                    title=batch_item.title or "",
                    state=batch_item.state or "",
                    error=batch_item.error or "",
                    source_sheet=str(record.get("source_sheet") or ""),
                    source_row=int(record.get("source_row") or 0),
                    record=dict(record),
                    metric_rows=[
                        TeardownMetricsService._snapshot_out(each) for each in metric_rows[:20]
                    ],
                    metric_rows_total=len(metric_rows),
                )
        raw = TeardownReportRawOut(
            report_id=row.id,
            item_id=row.item_id or "",
            item_title=item.title if item is not None else "",
            template_id=row.template_id or "",
            template_revision=row.template_revision or 0,
            template_name=row.template_name or "",
            template_snapshot=copy.deepcopy(row.template_snapshot or {}),
            template_digest=row.template_digest or "",
            contract_digest=row.contract_digest or "",
            status=row.status or "",
            stage=row.stage or "",
            error_message=row.error_message or "",
            models=row.models or "",
            usage=row.usage,
            usage_detail=copy.deepcopy(row.usage_detail),
            warnings=list(row.warnings or []),
            created_at=row.created_at,
            started_at=row.started_at,
            finished_at=row.finished_at,
            result=copy.deepcopy(row.result),
            originals=originals,
            source=source_out,
            batch=batch_out,
            truncated=False,
        )
        clean, _redacted, truncated = redact_data(raw.model_dump(mode="json"))
        encoded = json.dumps(clean, ensure_ascii=False, default=str)
        if len(encoded) > RAW_ARCHIVE_MAX_CHARS:
            truncated = True
            batch_part = clean.get("batch")
            if isinstance(batch_part, dict):
                batch_part["metric_rows"] = []
            clean["usage_detail"] = None
            encoded = json.dumps(clean, ensure_ascii=False, default=str)
        if len(encoded) > RAW_ARCHIVE_MAX_CHARS:
            clean["result"] = {
                "_truncated": True,
                "message": "报告结果正文过大已省略，请在报告页查看",
            }
        clean["truncated"] = truncated
        return TeardownReportRawOut.model_validate(clean)

    async def shot_clip(
        self,
        item_id: str,
        *,
        report_id: str,
        shot_indexes: Sequence[int],
    ) -> tuple[Path, str]:
        """裁出单个镜头或连续多个镜头合并后的 mp4（临时文件 + 下载文件名）。

        调用方负责用完删除临时文件（见 `clips.cleanup_clip`）。
        """
        item = await self._get_item_row(item_id)
        key = item.playback_key or item.storage_key
        if not key:
            raise BadRequest("该视频还没有可用的原片，无法下载镜头")
        report = await self._clip_report(item_id, report_id)
        shots = [s for s in (report.result or {}).get("shots") or [] if isinstance(s, dict)]
        by_index: dict[int, dict[str, Any]] = {}
        for shot in shots:
            raw_index = shot.get("index")
            if raw_index is None:
                continue
            try:
                by_index[int(str(raw_index))] = shot
            except (TypeError, ValueError):
                continue
        wanted = sorted({int(index) for index in shot_indexes})
        if not wanted:
            raise BadRequest("请选择要下载的镜头")
        if wanted[0] <= 0:
            raise BadRequest("镜头编号不合法")
        for index in wanted:
            if index not in by_index:
                raise BadRequest(f"镜头 {index} 不存在")
        if len(wanted) > 1 and wanted[-1] - wanted[0] + 1 != len(wanted):
            raise BadRequest("只能合并连续的镜头")
        try:
            start_sec = float(by_index[wanted[0]].get("start_sec") or 0.0)
            end_sec = float(by_index[wanted[-1]].get("end_sec") or 0.0)
        except (TypeError, ValueError):
            raise BadRequest("镜头时间信息不完整") from None
        if item.duration_sec > 0:
            start_sec = min(max(0.0, start_sec), item.duration_sec)
            end_sec = min(max(0.0, end_sec), item.duration_sec)
        if end_sec - start_sec < 0.05:
            raise BadRequest("镜头时间范围无效")
        try:
            source_bytes = await get_storage().get(key)
        except Exception as exc:  # noqa: BLE001 - 对象存储读取失败统一转为可展示错误
            logger.warning("读取拆解原片失败 item=%s: %s", item_id, exc)
            raise Unavailable("原片读取失败，暂时无法下载镜头") from exc
        folder = Path(tempfile.mkdtemp(prefix="teardown-clip-"))
        source_path = folder / "source.mp4"
        output_path = folder / "clip.mp4"
        try:
            source_path.write_bytes(source_bytes)
            await asyncio.to_thread(
                cut_clip,
                source_path,
                output_path,
                start_sec=start_sec,
                end_sec=end_sec,
            )
        except ClipError as exc:
            shutil.rmtree(folder, ignore_errors=True)
            raise Unavailable(str(exc)) from exc
        except Exception:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        finally:
            source_path.unlink(missing_ok=True)
        first, last = wanted[0], wanted[-1]
        file_name = f"镜头{first}.mp4" if first == last else f"镜头{first}-{last}.mp4"
        return output_path, file_name

    async def _clip_report(self, item_id: str, report_id: str) -> TeardownReport:
        if report_id:
            report = await self.session.get(TeardownReport, report_id)
            if report is None or report.item_id != item_id:
                raise NotFound("拆解报告不存在")
        else:
            report = await self.session.scalar(
                select(TeardownReport)
                .where(
                    TeardownReport.item_id == item_id,
                    TeardownReport.status == "succeeded",
                )
                .order_by(TeardownReport.created_at.desc(), TeardownReport.id.desc())
                .limit(1)
            )
            if report is None:
                raise BadRequest("该视频还没有已完成的拆解报告")
        if report.status != "succeeded" or not isinstance(report.result, dict):
            raise BadRequest("拆解报告尚未完成，暂时无法下载镜头")
        return report

    async def _report_row(self, report_id: str) -> TeardownReport:
        row = await self.session.get(TeardownReport, report_id)
        if row is None:
            raise NotFound("拆解报告不存在")
        return row

    async def list_report_feedback(self, report_id: str) -> ReportFeedbackListOut:
        """某份拆解报告的全部反馈（点赞 + 点踩，所有能看结果的用户可见）。"""
        await self._report_row(report_id)
        rows = list(
            await self.session.scalars(
                select(TeardownReportFeedback)
                .where(TeardownReportFeedback.report_id == report_id)
                .order_by(
                    TeardownReportFeedback.created_at.desc(),
                    TeardownReportFeedback.id.desc(),
                )
            )
        )
        names = await user_names(self.session, [row.user_id for row in rows])
        items = [
            ReportFeedbackOut(
                id=row.id,
                report_id=row.report_id,
                item_id=row.item_id,
                user_id=row.user_id,
                user_name=names.get(row.user_id, "") or "未知用户",
                kind=row.kind,
                comment=row.comment,
                handled=row.handled,
                handled_note=row.handled_note,
                handled_by=row.handled_by,
                handled_at=row.handled_at,
                created_at=row.created_at,
                updated_at=row.updated_at,
            )
            for row in rows
        ]
        dislikes = sum(1 for row in rows if row.kind != "like")
        likes = sum(1 for row in rows if row.kind == "like")
        return ReportFeedbackListOut(items=items, total=dislikes, like_total=likes)

    async def set_report_feedback(
        self, report_id: str, payload: ReportFeedbackIn, actor: CurrentUser
    ) -> ReportFeedbackListOut:
        """点赞或点踩这份拆解报告的整体结果（互斥二选一）；点踩可写评价；再次提交是修改/切换。"""
        report = await self._report_row(report_id)
        kind = (payload.kind or "dislike").strip()
        if kind not in ("like", "dislike"):
            raise BadRequest("反馈类型不合法，只能是 like 或 dislike")
        # 点赞不需要评价：统一清空，避免「点赞还挂着点踩时的评价文字」。
        comment = "" if kind == "like" else (payload.comment or "").strip()
        row = await self.session.scalar(
            select(TeardownReportFeedback).where(
                TeardownReportFeedback.report_id == report_id,
                TeardownReportFeedback.user_id == actor.id,
            )
        )
        if row is None:
            self.session.add(
                TeardownReportFeedback(
                    report_id=report_id,
                    item_id=report.item_id,
                    user_id=actor.id,
                    kind=kind,
                    comment=comment,
                )
            )
        else:
            changed = row.kind != kind or row.comment != comment
            row.kind = kind
            row.comment = comment
            row.item_id = report.item_id
            if changed:
                # 用户改了反馈（切换赞/踩或改了评价）：旧的处理结论作废，重新进入待处理。
                row.handled = False
                row.handled_note = ""
                row.handled_by = ""
                row.handled_at = None
        await self.session.commit()
        return await self.list_report_feedback(report_id)

    async def clear_report_feedback(
        self, report_id: str, actor: CurrentUser
    ) -> ReportFeedbackListOut:
        """取消本人的点赞/点踩与评价（幂等：本来没投过也返回成功）。"""
        await self._report_row(report_id)
        await self.session.execute(
            delete(TeardownReportFeedback).where(
                TeardownReportFeedback.report_id == report_id,
                TeardownReportFeedback.user_id == actor.id,
            )
        )
        await self.session.commit()
        return await self.list_report_feedback(report_id)

    @staticmethod
    def _admin_feedback_item(
        row: TeardownReportFeedback,
        *,
        titles: dict[str, str],
        names: dict[str, str],
    ) -> ReportFeedbackAdminItemOut:
        return ReportFeedbackAdminItemOut(
            id=row.id,
            report_id=row.report_id,
            item_id=row.item_id,
            item_title=titles.get(row.item_id, ""),
            user_id=row.user_id,
            user_name=names.get(row.user_id, "") or "未知用户",
            comment=row.comment,
            created_at=row.created_at,
            updated_at=row.updated_at,
            handled=row.handled,
            handled_note=row.handled_note,
            handled_by=row.handled_by,
            handled_by_name=names.get(row.handled_by, "") if row.handled_by else "",
            handled_at=row.handled_at,
        )

    async def list_feedback_for_ops(
        self, *, status: str = "open", limit: int = 100
    ) -> ReportFeedbackAdminListOut:
        """运维面板闭环：点踩反馈队列（可按待处理/已处理/全部筛选），按时间倒序。"""
        state = (status or "open").strip()
        if state not in ("open", "handled", "all"):
            raise BadRequest("状态筛选不合法，只能是 open / handled / all")
        base = select(TeardownReportFeedback).where(TeardownReportFeedback.kind == "dislike")
        if state == "open":
            base = base.where(TeardownReportFeedback.handled.is_(False))
        elif state == "handled":
            base = base.where(TeardownReportFeedback.handled.is_(True))
        rows = list(
            await self.session.scalars(
                base.order_by(
                    TeardownReportFeedback.created_at.desc(),
                    TeardownReportFeedback.id.desc(),
                ).limit(limit)
            )
        )
        open_total = int(
            await self.session.scalar(
                select(func.count())
                .select_from(TeardownReportFeedback)
                .where(
                    TeardownReportFeedback.kind == "dislike",
                    TeardownReportFeedback.handled.is_(False),
                )
            )
            or 0
        )
        handled_total = int(
            await self.session.scalar(
                select(func.count())
                .select_from(TeardownReportFeedback)
                .where(
                    TeardownReportFeedback.kind == "dislike",
                    TeardownReportFeedback.handled.is_(True),
                )
            )
            or 0
        )
        item_ids = sorted({row.item_id for row in rows if row.item_id})
        titles: dict[str, str] = {}
        if item_ids:
            item_rows = await self.session.execute(
                select(TeardownItem.id, TeardownItem.title).where(TeardownItem.id.in_(item_ids))
            )
            titles = {item_id: title for item_id, title in item_rows.all()}
        names = await user_names(
            self.session,
            [row.user_id for row in rows] + [row.handled_by for row in rows if row.handled_by],
        )
        return ReportFeedbackAdminListOut(
            items=[self._admin_feedback_item(row, titles=titles, names=names) for row in rows],
            open_total=open_total,
            handled_total=handled_total,
        )

    async def handle_report_feedback(
        self,
        feedback_id: str,
        payload: ReportFeedbackHandleIn,
        actor: CurrentUser,
    ) -> ReportFeedbackAdminItemOut:
        """运维面板：标记点踩反馈已处理（可带处理备注）或重新打开。"""
        row = await self.session.get(TeardownReportFeedback, feedback_id)
        if row is None:
            raise NotFound("反馈不存在")
        if row.kind == "like":
            raise BadRequest("点赞记录不需要处理")
        note = (payload.note or "").strip()
        if payload.handled:
            row.handled = True
            row.handled_note = note
            row.handled_by = actor.id
            row.handled_at = utcnow()
        else:
            row.handled = False
            row.handled_note = ""
            row.handled_by = ""
            row.handled_at = None
        await self.session.commit()
        await self.session.refresh(row)
        title_row = await self.session.execute(
            select(TeardownItem.title).where(TeardownItem.id == row.item_id)
        )
        title = str(title_row.scalar() or "")
        names = await user_names(
            self.session, [row.user_id] + ([row.handled_by] if row.handled_by else [])
        )
        return self._admin_feedback_item(row, titles={row.item_id: title}, names=names)

    async def _originals_rows(
        self, report_id: str
    ) -> dict[tuple[str, str], TeardownReportOriginal]:
        rows = await self.session.scalars(
            select(TeardownReportOriginal).where(TeardownReportOriginal.report_id == report_id)
        )
        return {(row.kind, row.target_key): row for row in rows}

    def _remember_original(
        self,
        rows: dict[tuple[str, str], TeardownReportOriginal],
        report_id: str,
        kind: str,
        target_key: str,
        value: Any,
        badge: str = "",
    ) -> None:
        """首次改某目标前记录 AI 原值；已记录过的不覆盖。"""
        key = (kind, target_key)
        if key in rows:
            return
        row = TeardownReportOriginal(
            report_id=report_id,
            kind=kind,
            target_key=target_key,
            value=copy.deepcopy(value),
            badge=badge,
        )
        self.session.add(row)
        rows[key] = row

    async def update_report_tags(self, report_id: str, payload: ReportTagUpdateIn) -> ReportOut:
        # 锁报告行再读改写整份 result：并发改标签/修订不再因「后写覆盖先写」丢修改。
        row = await self.session.scalar(
            select(TeardownReport)
            .where(TeardownReport.id == report_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if row is None:
            raise NotFound("拆解报告不存在")
        if row.status != "succeeded" or not isinstance(row.result, dict):
            raise BadRequest("报告尚未完成，暂不能改标签")

        groups = await self.list_tag_groups()
        group_by_id = {g.id: g for g in groups}
        tags_by_id = {t.id: (g.id, t) for g in groups for t in g.tags}
        result = copy.deepcopy(row.result)
        ensure_shot_ids(result)
        originals = await self._originals_rows(report_id)

        if payload.video_tags is not None:
            seen: set[str] = set()
            current = {g["group_id"]: g for g in result.get("video_tags") or []}
            for selection in payload.video_tags:
                group = group_by_id.get(selection.group_id)
                if group is None or group.purpose != "video":
                    raise BadRequest("整条标签组不存在")
                if group.id in seen:
                    raise BadRequest("标签组重复")
                seen.add(group.id)
                picked = self._pick_tags(
                    group.id, selection.tag_ids, group.selection_mode, tags_by_id, group.name
                )
                existing_group = current.get(group.id) or {}
                old_tags = [
                    {
                        "tag_id": str(t.get("tag_id") or ""),
                        "name": str(t.get("name") or ""),
                    }
                    for t in existing_group.get("tags") or []
                    if isinstance(t, dict) and t.get("tag_id")
                ]
                old_ids = sorted(t["tag_id"] for t in old_tags)
                new_ids = sorted(t.id for t in picked)
                if new_ids != old_ids:
                    self._remember_original(originals, report_id, "video_tags", group.id, old_tags)
                current[group.id] = {
                    "group_id": group.id,
                    "group_name": group.name,
                    "selection_mode": group.selection_mode,
                    "ai_selectable": group.ai_selectable,
                    "tags": [{"tag_id": t.id, "name": t.name} for t in picked],
                }
            result["video_tags"] = sorted(
                current.values(),
                key=lambda g: (
                    group_by_id[g["group_id"]].sort_order if g["group_id"] in group_by_id else 999
                ),
            )

        if payload.shot_function_tags is not None:
            snapshot = TeardownTemplateSpecOut.model_validate(row.template_snapshot)
            group = group_by_id.get(snapshot.shot_tag_group_id)
            if group is None:
                raise BadRequest("模板未启用逐镜头功能标签组")
            shots = result.get("shots") or []
            for update in payload.shot_function_tags:
                target = next(
                    (s for s in shots if int(s.get("index", -1)) == update.shot_index), None
                )
                if target is None:
                    raise BadRequest(f"镜头不存在：{update.shot_index}")
                picked = self._pick_tags(
                    group.id, update.tag_ids, group.selection_mode, tags_by_id, group.name
                )
                old_tags = [
                    {
                        "tag_id": str(t.get("tag_id") or ""),
                        "name": str(t.get("name") or ""),
                    }
                    for t in target.get("function_tags") or []
                    if isinstance(t, dict) and t.get("tag_id")
                ]
                old_ids = sorted(t["tag_id"] for t in old_tags)
                new_ids = sorted(t.id for t in picked)
                if new_ids != old_ids:
                    self._remember_original(
                        originals,
                        report_id,
                        "shot_function_tags",
                        str(update.shot_index),
                        old_tags,
                    )
                target["function_tags"] = [{"tag_id": t.id, "name": t.name} for t in picked]

        if payload.segment_tags is not None:
            structure_group = next((g for g in groups if g.purpose == "structure"), None)
            segments = result.get("structure_segments") or []
            for segment_update in payload.segment_tags:
                target = next(
                    (
                        s
                        for s in segments
                        if int(s.get("index", -1)) == segment_update.segment_index
                    ),
                    None,
                )
                if target is None:
                    raise BadRequest(f"结构段落不存在：{segment_update.segment_index}")
                if segment_update.tag_id is None:
                    if target.get("tag_id") is None:
                        continue
                    self._remember_original(
                        originals,
                        report_id,
                        "segment",
                        str(segment_update.segment_index),
                        {
                            "tag_id": target.get("tag_id"),
                            "label": target.get("label") or "",
                            "stage": target.get("stage"),
                        },
                    )
                    target["tag_id"] = None
                    target["label"] = ""
                    target["stage"] = None
                    continue
                found_tag = tags_by_id.get(segment_update.tag_id)
                if found_tag is None or structure_group is None:
                    raise BadRequest("结构段落标签不在词表内")
                tag_group_id, tag = found_tag
                if tag_group_id != structure_group.id:
                    raise BadRequest("结构段落标签不在词表内")
                if target.get("tag_id") != tag.id:
                    self._remember_original(
                        originals,
                        report_id,
                        "segment",
                        str(segment_update.segment_index),
                        {
                            "tag_id": target.get("tag_id"),
                            "label": target.get("label") or "",
                            "stage": target.get("stage"),
                        },
                    )
                    target["tag_id"] = tag.id
                    target["label"] = tag.name
                    target["stage"] = tag.stage

        sync_warnings(result)
        row.result = result
        row.warnings = list(result.get("warnings") or [])
        await refresh_item_feature_for_report(
            self.session,
            item_id=row.item_id,
            report_id=row.id,
            template_revision=int(row.template_revision or 0),
            result=result,
        )
        await rebuild_report_index(
            self.session, report_id=row.id, item_id=row.item_id, result=result
        )
        await self.session.commit()
        await self.session.refresh(row)
        return await _report_out(row)

    async def revise_report(
        self, report_id: str, payload: TeardownReportRevisionIn, actor: CurrentUser
    ) -> ReportOut:
        """人工修订报告：整条字段 / 逐镜头字段 / 卖点举证 / 画面文字 / 段落归属。

        同时记录人工修订标记与原值。
        """
        # 同 update_report_tags：锁报告行，串行化整份 result 的读改写。
        row = await self.session.scalar(
            select(TeardownReport)
            .where(TeardownReport.id == report_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if row is None:
            raise NotFound("拆解报告不存在")
        if row.status != "succeeded" or not isinstance(row.result, dict):
            raise BadRequest("报告尚未完成，暂不能修订")
        if not payload.video_fields and not payload.shots:
            raise BadRequest("请至少修订一项内容")
        result = copy.deepcopy(row.result)
        ensure_shot_ids(result)
        _ensure_transcript_lines(result)
        originals = await self._originals_rows(report_id)

        video_fields = {
            str(f.get("key")): f
            for f in (result.get("video_fields") or [])
            if isinstance(f, dict) and f.get("key")
        }
        edited_video_keys: list[str] = []
        for update in payload.video_fields:
            field = video_fields.get(update.key)
            if field is None:
                raise BadRequest(f"整条字段不存在：{update.key}")
            label = str(field.get("label") or update.key)
            kind = str(field.get("type") or "text")
            current_value = field.get("value")
            if kind == "list":
                if isinstance(update.value, str):
                    raise BadRequest(f"「{label}」需要列表值")
                new_value: Any = [str(v).strip() for v in update.value if str(v).strip()]
                current_normalized = (
                    [str(v).strip() for v in current_value if str(v).strip()]
                    if isinstance(current_value, list)
                    else []
                )
                if new_value == current_normalized:
                    continue
            else:
                if not isinstance(update.value, str):
                    raise BadRequest(f"「{label}」需要文本值")
                new_value = update.value.strip()
                if str(current_value or "") == new_value:
                    continue
            self._remember_original(
                originals,
                report_id,
                "video_field",
                update.key,
                field.get("value"),
                str(field.get("badge") or ""),
            )
            field["value"] = new_value
            field["badge"] = "manual"
            if update.key not in edited_video_keys:
                edited_video_keys.append(update.key)

        shots = {
            int(s.get("index", -1)): s for s in (result.get("shots") or []) if isinstance(s, dict)
        }
        spec_keys = {
            str(f.get("key"))
            for f in ((row.template_snapshot or {}).get("shot_fields") or [])
            if isinstance(f, dict) and f.get("key")
        }
        edited_shots: dict[int, dict[str, Any]] = {}
        segments: dict[int, dict[str, Any]] = {}
        for raw_segment in result.get("structure_segments") or []:
            if not isinstance(raw_segment, dict):
                continue
            try:
                segments[int(raw_segment.get("index", -1))] = raw_segment
            except (TypeError, ValueError):
                continue
        segment_changed = False
        for shot_update in payload.shots:
            shot = shots.get(shot_update.shot_index)
            if shot is None:
                raise BadRequest(f"镜头不存在：{shot_update.shot_index}")
            entry = edited_shots.setdefault(
                shot_update.shot_index,
                {
                    "index": shot_update.shot_index,
                    "fields": [],
                    "proven_selling_points": False,
                    "on_screen_text": False,
                    "segment_index": False,
                    "transcript_speakers": [],
                },
            )
            if shot_update.fields is not None:
                shot_fields = shot.setdefault("fields", {})
                allowed = spec_keys | {str(k) for k in shot_fields}
                for key, value in shot_update.fields.items():
                    if key not in allowed:
                        raise BadRequest(f"镜头字段不存在：{key}")
                    new_text = str(value).strip()
                    if str(shot_fields.get(key, "")) == new_text:
                        continue
                    self._remember_original(
                        originals,
                        report_id,
                        "shot_field",
                        f"{shot_update.shot_index}:{key}",
                        str(shot_fields.get(key, "")),
                    )
                    shot_fields[key] = new_text
                    if key not in entry["fields"]:
                        entry["fields"].append(key)
            if shot_update.proven_selling_points is not None:
                new_proven = shot_update.proven_selling_points.strip()
                if str(shot.get("proven_selling_points") or "") != new_proven:
                    self._remember_original(
                        originals,
                        report_id,
                        "shot_proven",
                        str(shot_update.shot_index),
                        str(shot.get("proven_selling_points") or ""),
                    )
                    shot["proven_selling_points"] = new_proven
                    entry["proven_selling_points"] = True
            if shot_update.on_screen_text is not None:
                new_on_screen = [
                    str(t).strip() for t in shot_update.on_screen_text if str(t).strip()
                ]
                current_on_screen = [str(t).strip() for t in shot.get("on_screen_text") or []]
                if new_on_screen != current_on_screen:
                    self._remember_original(
                        originals,
                        report_id,
                        "shot_on_screen",
                        str(shot_update.shot_index),
                        list(shot.get("on_screen_text") or []),
                    )
                    shot["on_screen_text"] = new_on_screen
                    entry["on_screen_text"] = True
            if shot_update.segment_index is not None:
                target_segment = int(shot_update.segment_index)
                if target_segment not in segments:
                    raise BadRequest(f"结构段落不存在：{shot_update.segment_index}")
                try:
                    current_segment = int(shot.get("segment_index", 0))
                except (TypeError, ValueError):
                    current_segment = 0
                if target_segment != current_segment:
                    self._remember_original(
                        originals,
                        report_id,
                        "shot_segment",
                        str(shot_update.shot_index),
                        current_segment,
                    )
                    shot["segment_index"] = target_segment
                    entry["segment_index"] = True
                    segment_changed = True
            if shot_update.transcript_speakers is not None:
                lines = shot.get("transcript_lines")
                if not isinstance(lines, list) or not lines:
                    raise BadRequest(f"镜头 {shot_update.shot_index} 没有逐句台词，暂不能改说话人")
                for speaker_update in shot_update.transcript_speakers:
                    line_index = int(speaker_update.line_index)
                    if line_index < 0 or line_index >= len(lines) or not isinstance(
                        lines[line_index], dict
                    ):
                        raise BadRequest(
                            f"台词行不存在：镜 {shot_update.shot_index} 第 {line_index + 1} 句"
                        )
                    new_speaker = speaker_update.speaker.strip()[:40]
                    if not new_speaker:
                        raise BadRequest("说话人不能为空")
                    line = lines[line_index]
                    old_speaker = str(
                        line.get("speaker_label") or line.get("voice") or line.get("speaker") or ""
                    ).strip()
                    if old_speaker == new_speaker:
                        continue
                    self._remember_original(
                        originals,
                        report_id,
                        "shot_transcript_speaker",
                        f"{shot_update.shot_index}:{line_index}",
                        old_speaker,
                    )
                    line["speaker_label"] = new_speaker
                    if line_index not in entry["transcript_speakers"]:
                        entry["transcript_speakers"].append(line_index)
        has_shot_edit = any(
            e["fields"]
            or e["proven_selling_points"]
            or e["on_screen_text"]
            or e.get("segment_index")
            or e.get("transcript_speakers")
            for e in edited_shots.values()
        )
        if not edited_video_keys and not has_shot_edit:
            raise BadRequest("请至少修订一项内容")
        if segment_changed:
            _sync_structure_segment_ranges(result)

        manual_edits = result.get("manual_edits")
        previous = manual_edits if isinstance(manual_edits, dict) else {}
        prev_keys = [str(k) for k in previous.get("video_fields") or []]
        prev_shots = {
            int(e.get("index", -1)): e
            for e in (previous.get("shots") or [])
            if isinstance(e, dict) and e.get("index") is not None
        }
        merged_shots: list[dict[str, Any]] = []
        for index in sorted(set(prev_shots) | set(edited_shots)):
            base = prev_shots.get(index, {})
            fresh = edited_shots.get(index, {})
            fields_list = [str(k) for k in base.get("fields") or []]
            for key in fresh.get("fields", []):
                if key not in fields_list:
                    fields_list.append(key)
            merged_shots.append(
                {
                    "index": index,
                    "fields": fields_list,
                    "proven_selling_points": bool(base.get("proven_selling_points"))
                    or bool(fresh.get("proven_selling_points")),
                    "on_screen_text": bool(base.get("on_screen_text"))
                    or bool(fresh.get("on_screen_text")),
                    "segment_index": bool(base.get("segment_index"))
                    or bool(fresh.get("segment_index")),
                    "transcript_speakers": sorted(
                        {
                            int(idx)
                            for idx in [
                                *(base.get("transcript_speakers") or []),
                                *(fresh.get("transcript_speakers") or []),
                            ]
                        }
                    ),
                }
            )
        result["manual_edits"] = {
            "at": utcnow().isoformat(),
            "by": (actor.name or actor.id)[:60],
            "video_fields": list(dict.fromkeys([*prev_keys, *edited_video_keys])),
            "shots": merged_shots,
        }
        sync_warnings(result)
        row.result = result
        row.warnings = list(result.get("warnings") or [])
        await refresh_item_feature_for_report(
            self.session,
            item_id=row.item_id,
            report_id=row.id,
            template_revision=int(row.template_revision or 0),
            result=result,
        )
        await rebuild_report_index(
            self.session, report_id=row.id, item_id=row.item_id, result=result
        )
        await self.session.commit()
        await self.session.refresh(row)
        return await _report_out(row)

    async def get_report_originals(self, report_id: str) -> TeardownReportOriginalsOut:
        row = await self.session.get(TeardownReport, report_id)
        if row is None:
            raise NotFound("拆解报告不存在")
        originals = await self._originals_rows(report_id)
        video_fields: dict[str, TeardownOriginalVideoFieldOut] = {}
        shots: dict[str, dict[str, Any]] = {}
        video_tags: dict[str, list[TagRefOut]] = {}
        shot_function_tags: dict[str, list[TagRefOut]] = {}
        segments: dict[str, dict[str, Any]] = {}
        for (kind, target_key), orig in originals.items():
            if kind == "video_field":
                video_fields[target_key] = TeardownOriginalVideoFieldOut(
                    value=orig.value, badge=orig.badge or ""
                )
            elif kind == "shot_field":
                shot_key, sep, field_key = target_key.partition(":")
                if not sep or not shot_key or not field_key:
                    continue
                entry = shots.setdefault(shot_key, {})
                fields = entry.setdefault("fields", {})
                if isinstance(fields, dict):
                    fields[field_key] = str(orig.value if orig.value is not None else "")
            elif kind == "shot_proven":
                shots.setdefault(target_key, {})["proven_selling_points"] = str(
                    orig.value if orig.value is not None else ""
                )
            elif kind == "shot_on_screen":
                raw = orig.value if isinstance(orig.value, list) else []
                shots.setdefault(target_key, {})["on_screen_text"] = [str(x) for x in raw]
            elif kind == "shot_segment":
                try:
                    shots.setdefault(target_key, {})["segment_index"] = int(orig.value)
                except (TypeError, ValueError):
                    continue
            elif kind == "shot_transcript_speaker":
                shot_key, sep, line_key = target_key.partition(":")
                if not sep or not shot_key or not line_key:
                    continue
                entry = shots.setdefault(shot_key, {})
                speakers = entry.setdefault("transcript_speakers", {})
                if isinstance(speakers, dict):
                    speakers[line_key] = str(orig.value if orig.value is not None else "")
            elif kind == "video_tags":
                raw = orig.value if isinstance(orig.value, list) else []
                video_tags[target_key] = [
                    TagRefOut(
                        tag_id=str(t.get("tag_id") or ""),
                        name=str(t.get("name") or ""),
                    )
                    for t in raw
                    if isinstance(t, dict) and t.get("tag_id")
                ]
            elif kind == "shot_function_tags":
                raw = orig.value if isinstance(orig.value, list) else []
                shot_function_tags[target_key] = [
                    TagRefOut(
                        tag_id=str(t.get("tag_id") or ""),
                        name=str(t.get("name") or ""),
                    )
                    for t in raw
                    if isinstance(t, dict) and t.get("tag_id")
                ]
            elif kind == "segment":
                raw_seg = orig.value if isinstance(orig.value, dict) else {}
                segments[target_key] = {
                    "tag_id": raw_seg.get("tag_id"),
                    "label": str(raw_seg.get("label") or ""),
                    "stage": raw_seg.get("stage"),
                }
        return TeardownReportOriginalsOut(
            video_fields=video_fields,
            shots={
                key: TeardownOriginalShotOut.model_validate(value) for key, value in shots.items()
            },
            video_tags=video_tags,
            shot_function_tags=shot_function_tags,
            segments={
                key: TeardownOriginalSegmentOut.model_validate(value)
                for key, value in segments.items()
            },
        )

    async def restore_report(
        self, report_id: str, payload: TeardownReportRestoreIn, actor: CurrentUser
    ) -> ReportOut:
        """按目标恢复 AI 原值：还原值/badge/标签、清 manual 标记与对应原值行。"""
        del actor  # 恢复是系统按原值回退，不依赖操作者信息；保留参数与修订接口同签名。
        row = await self.session.scalar(
            select(TeardownReport)
            .where(TeardownReport.id == report_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if row is None:
            raise NotFound("拆解报告不存在")
        if row.status != "succeeded" or not isinstance(row.result, dict):
            raise BadRequest("报告尚未完成，暂不能恢复 AI 原值")
        if not (
            payload.video_fields
            or payload.shots
            or payload.video_tags
            or payload.shot_function_tags
            or payload.segments
        ):
            raise BadRequest("请至少选择一项要恢复的 AI 原值")
        originals = await self._originals_rows(report_id)
        if not originals:
            raise BadRequest("没有可恢复的 AI 原值")
        result = copy.deepcopy(row.result)
        ensure_shot_ids(result)

        def take(kind: str, target_key: str) -> TeardownReportOriginal:
            orig = originals.get((kind, target_key))
            if orig is None:
                raise BadRequest("没有可恢复的 AI 原值：" + kind + ":" + target_key)
            return orig

        manual_raw = result.get("manual_edits")
        manual_dict: dict[str, Any] | None = manual_raw if isinstance(manual_raw, dict) else None
        removed: list[TeardownReportOriginal] = []
        restored_segment = False

        for key in dict.fromkeys(payload.video_fields):
            orig = take("video_field", key)
            field = next(
                (
                    f
                    for f in result.get("video_fields") or []
                    if isinstance(f, dict) and str(f.get("key")) == key
                ),
                None,
            )
            if field is None:
                raise BadRequest(f"整条字段不存在：{key}")
            field["value"] = copy.deepcopy(orig.value)
            field["badge"] = orig.badge or ""
            if manual_dict is not None:
                manual_dict["video_fields"] = [
                    str(k) for k in manual_dict.get("video_fields") or [] if str(k) != key
                ]
            removed.append(orig)

        for shot_update in payload.shots:
            idx = int(shot_update.shot_index)
            shot = next(
                (
                    s
                    for s in result.get("shots") or []
                    if isinstance(s, dict) and int(s.get("index", -1)) == idx
                ),
                None,
            )
            if shot is None:
                raise BadRequest(f"镜头不存在：{idx}")
            shot_fields = shot.setdefault("fields", {})
            if not isinstance(shot_fields, dict):
                shot_fields = {}
                shot["fields"] = shot_fields
            entry: dict[str, Any] | None = None
            if manual_dict is not None:
                entry = next(
                    (
                        e
                        for e in manual_dict.get("shots") or []
                        if isinstance(e, dict) and int(e.get("index", -1)) == idx
                    ),
                    None,
                )
            for key in dict.fromkeys(shot_update.fields):
                orig = take("shot_field", f"{idx}:{key}")
                shot_fields[key] = str(orig.value if orig.value is not None else "")
                removed.append(orig)
                if entry is not None:
                    entry["fields"] = [str(k) for k in entry.get("fields") or [] if str(k) != key]
            if shot_update.proven_selling_points:
                orig = take("shot_proven", str(idx))
                shot["proven_selling_points"] = str(orig.value if orig.value is not None else "")
                removed.append(orig)
                if entry is not None:
                    entry["proven_selling_points"] = False
            if shot_update.on_screen_text:
                orig = take("shot_on_screen", str(idx))
                raw = orig.value if isinstance(orig.value, list) else []
                shot["on_screen_text"] = [str(x) for x in raw]
                removed.append(orig)
                if entry is not None:
                    entry["on_screen_text"] = False
            if shot_update.segment_index:
                orig = take("shot_segment", str(idx))
                try:
                    shot["segment_index"] = int(orig.value)
                except (TypeError, ValueError) as exc:
                    raise BadRequest("AI 原值的段落归属无效") from exc
                removed.append(orig)
                restored_segment = True
                if entry is not None:
                    entry["segment_index"] = False
            for line_index in dict.fromkeys(shot_update.transcript_speakers):
                target_line = int(line_index)
                orig = take("shot_transcript_speaker", f"{idx}:{target_line}")
                lines = shot.get("transcript_lines")
                if (
                    not isinstance(lines, list)
                    or target_line < 0
                    or target_line >= len(lines)
                    or not isinstance(lines[target_line], dict)
                ):
                    raise BadRequest("AI 原值的台词行不存在")
                lines[target_line]["speaker_label"] = str(
                    orig.value if orig.value is not None else ""
                )
                removed.append(orig)
                if entry is not None:
                    entry["transcript_speakers"] = [
                        int(x)
                        for x in entry.get("transcript_speakers") or []
                        if int(x) != target_line
                    ]
            if (
                manual_dict is not None
                and entry is not None
                and not [k for k in entry.get("fields") or [] if str(k)]
                and not entry.get("proven_selling_points")
                and not entry.get("on_screen_text")
                and not entry.get("segment_index")
                and not entry.get("transcript_speakers")
            ):
                manual_dict["shots"] = [e for e in manual_dict.get("shots") or [] if e is not entry]

        for group_id in dict.fromkeys(payload.video_tags):
            orig = take("video_tags", group_id)
            group = next(
                (
                    g
                    for g in result.get("video_tags") or []
                    if isinstance(g, dict) and str(g.get("group_id")) == group_id
                ),
                None,
            )
            if group is None:
                raise BadRequest(f"整条标签组不存在：{group_id}")
            raw = orig.value if isinstance(orig.value, list) else []
            group["tags"] = [
                {"tag_id": str(t.get("tag_id") or ""), "name": str(t.get("name") or "")}
                for t in raw
                if isinstance(t, dict) and t.get("tag_id")
            ]
            removed.append(orig)

        for shot_index in dict.fromkeys(payload.shot_function_tags):
            orig = take("shot_function_tags", str(shot_index))
            shot = next(
                (
                    s
                    for s in result.get("shots") or []
                    if isinstance(s, dict) and int(s.get("index", -1)) == int(shot_index)
                ),
                None,
            )
            if shot is None:
                raise BadRequest(f"镜头不存在：{shot_index}")
            raw = orig.value if isinstance(orig.value, list) else []
            shot["function_tags"] = [
                {"tag_id": str(t.get("tag_id") or ""), "name": str(t.get("name") or "")}
                for t in raw
                if isinstance(t, dict) and t.get("tag_id")
            ]
            removed.append(orig)

        for seg_index in dict.fromkeys(payload.segments):
            orig = take("segment", str(seg_index))
            seg = next(
                (
                    s
                    for s in result.get("structure_segments") or []
                    if isinstance(s, dict) and int(s.get("index", -1)) == int(seg_index)
                ),
                None,
            )
            if seg is None:
                raise BadRequest(f"结构段落不存在：{seg_index}")
            raw_seg = orig.value if isinstance(orig.value, dict) else {}
            seg["tag_id"] = raw_seg.get("tag_id")
            seg["label"] = str(raw_seg.get("label") or "")
            seg["stage"] = raw_seg.get("stage")
            removed.append(orig)

        if restored_segment:
            _sync_structure_segment_ranges(result)
        if manual_dict is not None:
            manual_dict["video_fields"] = [
                str(k) for k in manual_dict.get("video_fields") or [] if str(k)
            ]
            manual_dict["shots"] = [
                e
                for e in manual_dict.get("shots") or []
                if isinstance(e, dict)
                and (
                    [k for k in e.get("fields") or [] if str(k)]
                    or e.get("proven_selling_points")
                    or e.get("on_screen_text")
                    or e.get("segment_index")
                    or e.get("transcript_speakers")
                )
            ]
            if manual_dict["video_fields"] or manual_dict["shots"]:
                result["manual_edits"] = manual_dict
            else:
                result["manual_edits"] = None

        for orig in {id(item): item for item in removed}.values():
            await self.session.delete(orig)
        sync_warnings(result)
        row.result = result
        row.warnings = list(result.get("warnings") or [])
        await refresh_item_feature_for_report(
            self.session,
            item_id=row.item_id,
            report_id=row.id,
            template_revision=int(row.template_revision or 0),
            result=result,
        )
        await rebuild_report_index(
            self.session, report_id=row.id, item_id=row.item_id, result=result
        )
        await self.session.commit()
        await self.session.refresh(row)
        return await _report_out(row)

    @staticmethod
    def _pick_tags(
        group_id: str,
        tag_ids: Sequence[str],
        selection_mode: str,
        tags_by_id: dict[str, tuple[str, TeardownTagOut]],
        group_name: str,
    ) -> list[TeardownTagOut]:
        picked: list[TeardownTagOut] = []
        for tag_id in dict.fromkeys(tag_ids):
            entry = tags_by_id.get(tag_id)
            if entry is None or entry[0] != group_id:
                raise BadRequest(f"标签不在词表内或不属于「{group_name}」")
            picked.append(entry[1])
        if selection_mode == "single" and len(picked) > 1:
            raise BadRequest(f"「{group_name}」只能选 1 个标签")
        return picked

    # ---------------- AI 洞察 ----------------
    async def _insight_snapshot(
        self,
        *,
        product_id: str = "",
        competitor_id: str = "",
        ownership_kind: str = "",
    ) -> tuple[dict[str, Any], str, list[dict[str, Any]], dict[str, Any]]:
        """按产品/竞品/归属筛选，每条创意取最新成功报告，结合当前词表聚合并算数据指纹。"""
        scope = await load_agent_scope(
            self.session,
            product_id=product_id,
            competitor_id=competitor_id,
            ownership_kind=ownership_kind,
        )
        videos = scope.videos
        vocab = scope.vocab
        vocab_tags: dict[str, dict[str, Any]] = vocab["tags"]
        vocab_groups: dict[str, str] = vocab["groups"]
        entries = [
            (
                str(video["report_id"]),
                str(video.get("updated_at") or ""),
                video["result"],
            )
            for video in videos
        ]
        vocab_digest = sorted(
            [
                {"id": group_id, "kind": "group", "name": name}
                for group_id, name in vocab_groups.items()
            ]
            + [
                {
                    "id": tag_id,
                    "kind": "tag",
                    "name": entry["name"],
                    "stage": entry["stage"] or "",
                    "group_id": entry["group_id"],
                }
                for tag_id, entry in vocab_tags.items()
            ],
            key=lambda item: (item["kind"], item["id"]),
        )
        stats = aggregate_insights(videos, vocab)
        scope_digest: dict[str, Any] | None = None
        if product_id or competitor_id or ownership_kind:
            scope_digest = {
                "productId": product_id,
                "competitorId": competitor_id,
                "ownershipKind": ownership_kind,
            }
        fingerprint = insight_fingerprint(entries, vocab_digest, scope_digest)
        return stats, fingerprint, videos, vocab

    @staticmethod
    def _insight_summary_out(row: TeardownInsight) -> TeardownInsightSummaryOut:
        data = row.result if isinstance(row.result, dict) else {}
        patterns = [
            TeardownInsightPatternOut.model_validate(p)
            for p in (data.get("patterns") or [])
            if isinstance(p, dict)
        ]
        learnings = [str(x) for x in (data.get("learnings") or []) if str(x).strip()]
        return TeardownInsightSummaryOut(
            summary=str(data.get("summary") or ""),
            patterns=patterns,
            learnings=learnings,
            model=row.model,
            created_at=row.created_at,
        )

    async def _cached_insight(self, fingerprint: str) -> TeardownInsight | None:
        return await self.session.scalar(
            select(TeardownInsight)
            .where(TeardownInsight.fingerprint == fingerprint)
            .order_by(TeardownInsight.created_at.desc(), TeardownInsight.id.desc())
            .limit(1)
        )

    async def get_insights(
        self,
        *,
        product_id: str = "",
        competitor_id: str = "",
        ownership_kind: str = "",
    ) -> TeardownInsightOverviewOut:
        stats, fingerprint, _videos, _vocab = await self._insight_snapshot(
            product_id=product_id, competitor_id=competitor_id, ownership_kind=ownership_kind
        )
        summary = None
        if stats["total_videos"] > 0:
            row = await self._cached_insight(fingerprint)
            if row is not None:
                summary = self._insight_summary_out(row)
        return TeardownInsightOverviewOut(
            stats=TeardownInsightStatsOut.model_validate(stats),
            summary=summary,
            fingerprint=fingerprint,
        )

    async def generate_insight_summary(
        self,
        *,
        product_id: str = "",
        competitor_id: str = "",
        ownership_kind: str = "",
    ) -> TeardownInsightSummaryOut:
        stats, fingerprint, videos, vocab = await self._insight_snapshot(
            product_id=product_id, competitor_id=competitor_id, ownership_kind=ownership_kind
        )
        if not videos:
            raise BadRequest("暂无可用于洞察的已拆解视频")
        cached = await self._cached_insight(fingerprint)
        if cached is not None:
            return self._insight_summary_out(cached)
        llm_settings = await read_all_feature_states(self.session)
        try:
            body, model = await generate_insight(
                stats,
                videos,
                valid_titles=[str(v["title"]) for v in videos],
                vocab=vocab,
                llm_settings=llm_settings,
            )
        except ValueError as exc:
            raise UpstreamError("生成 AI 洞察失败：" + str(exc)) from exc
        row = TeardownInsight(fingerprint=fingerprint, result=body, model=model[:120])
        self.session.add(row)
        await self.session.commit()
        await self.session.refresh(row)
        return self._insight_summary_out(row)

    # ---------------- AI 洞察 Agent ----------------
    @staticmethod
    def _validate_agent_question(question: str) -> str:
        text = (question or "").strip()
        if not text:
            raise BadRequest("问点什么")
        if len(text) > AGENT_QUESTION_MAX_CHARS:
            raise BadRequest(f"太长了（{len(text)} 字），{AGENT_QUESTION_MAX_CHARS} 字以内")
        return text

    async def _running_agent_count(self) -> int:
        count = await self.session.scalar(
            select(func.count())
            .select_from(TeardownAgentMessage)
            .where(TeardownAgentMessage.status == "running")
        )
        return int(count or 0)

    async def _lock_agent_enqueue(self, thread_id: str = "") -> None:
        """串行化「数 running + 取 max turn + 入队」（审查 P2-10）。

        - PG 事务级 advisory lock：全局串行化「同时答几个问题」的计数与轮次分配；
        - 指定 thread_id 时再锁线程行（`SELECT ... FOR UPDATE`）：同一对话的并发
          追问在这里排队，拿到锁后重新数 running 才能看到前一个已提交的 running 消息。
        - 锁随 `_enqueue_agent_message` 里的 commit 释放；未入队就抛错时由请求会话
          的 rollback 释放。
        """
        bind = self.session.bind
        if bind is not None and bind.dialect.name == "postgresql":
            await self.session.execute(
                text("SELECT pg_advisory_xact_lock(:key)"),
                {"key": 0x4147454E},
            )
        if thread_id:
            locked = await self.session.scalar(
                select(TeardownAgentThread)
                .where(TeardownAgentThread.id == thread_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            if locked is None:
                raise NotFound("对话不存在")

    @staticmethod
    def _agent_message_out(row: TeardownAgentMessage) -> TeardownAgentMessageOut:
        return TeardownAgentMessageOut(
            id=row.id,
            thread_id=row.thread_id,
            turn_index=row.turn_index,
            question=row.question,
            answer=row.answer,
            status=row.status,  # type: ignore[arg-type]
            error_message=row.error_message,
            model=row.model,
            cards=[
                TeardownAgentCiteCardOut.model_validate(card)
                for card in (row.cards or [])
                if isinstance(card, dict)
            ],
            bad_cites=[str(x) for x in (row.bad_cites or []) if str(x).strip()],
            warnings=[str(x) for x in (row.warnings or []) if str(x).strip()],
            steps=[
                TeardownAgentStepOut.model_validate(step)
                for step in (row.steps or [])
                if isinstance(step, dict)
            ],
            llm_calls=row.llm_calls,
            usage=TeardownAgentUsageOut(
                prompt_tokens=row.prompt_tokens,
                completion_tokens=row.completion_tokens,
                total_tokens=row.total_tokens,
            ),
            duration_ms=row.duration_ms,
            created_at=row.created_at,
            finished_at=row.finished_at,
        )

    @staticmethod
    def _agent_thread_out(
        row: TeardownAgentThread, messages: Sequence[TeardownAgentMessage]
    ) -> TeardownAgentThreadOut:
        return TeardownAgentThreadOut(
            id=row.id,
            title=row.title,
            scope_product_id=row.scope_product_id,
            scope_competitor_id=row.scope_competitor_id,
            scope_ownership_kind=row.scope_ownership_kind,
            scope_item_ids=list(row.scope_item_ids or []),
            created_at=row.created_at,
            updated_at=row.updated_at,
            messages=[TeardownService._agent_message_out(m) for m in messages],
        )

    async def _enqueue_agent_message(
        self, thread: TeardownAgentThread, question: str
    ) -> TeardownAgentMessage:
        max_turn = await self.session.scalar(
            select(func.max(TeardownAgentMessage.turn_index)).where(
                TeardownAgentMessage.thread_id == thread.id
            )
        )
        msg = TeardownAgentMessage(
            id=uuid.uuid4().hex,
            thread_id=thread.id,
            turn_index=int(max_turn or 0) + 1,
            question=question,
            answer="",
            status="running",
            error_message="",
            model="",
            cards=[],
            bad_cites=[],
            warnings=[],
            steps=[],
            llm_calls=0,
            prompt_tokens=0,
            completion_tokens=0,
            total_tokens=0,
            duration_ms=0,
        )
        self.session.add(msg)
        if not thread.title:
            thread.title = question[:40]
        thread.updated_at = utcnow()
        try:
            await self.session.commit()
        except IntegrityError as exc:
            # 并发同一线程都抢到同一个 turn_index：唯一约束兜底，转成可读的 400
            await self.session.rollback()
            raise BadRequest("上一个问题还没答完") from exc
        await self.session.refresh(msg)
        try:
            await get_queue().enqueue(
                Job(
                    name="teardown.insight_agent",
                    payload={"messageId": msg.id},
                    idempotency_key=f"teardown.insight_agent:{msg.id}",
                    max_attempts=1,
                    timeout_sec=420,
                )
            )
        except Exception as exc:  # noqa: BLE001 - 入队失败要让轮次可见地失败
            logger.warning("AI 洞察问答入队失败 message=%s: %s", msg.id, exc)
            msg.status = "failed"
            msg.error_message = f"任务入队失败：{exc}"[:300]
            msg.finished_at = utcnow()
            await self.session.commit()
        return msg

    async def list_agent_threads(self, *, limit: int = 30) -> list[TeardownAgentThreadSummaryOut]:
        size = max(1, min(100, limit))
        rows = list(
            await self.session.scalars(
                select(TeardownAgentThread)
                .order_by(TeardownAgentThread.updated_at.desc(), TeardownAgentThread.id.desc())
                .limit(size)
            )
        )
        if not rows:
            return []
        status_rows = (
            await self.session.execute(
                select(TeardownAgentMessage.thread_id, TeardownAgentMessage.status).where(
                    TeardownAgentMessage.thread_id.in_([row.id for row in rows])
                )
            )
        ).all()
        counts: dict[str, int] = {}
        running: set[str] = set()
        for thread_id, status in status_rows:
            counts[str(thread_id)] = counts.get(str(thread_id), 0) + 1
            if status == "running":
                running.add(str(thread_id))
        return [
            TeardownAgentThreadSummaryOut(
                id=row.id,
                title=row.title,
                scope_product_id=row.scope_product_id,
                scope_competitor_id=row.scope_competitor_id,
                scope_ownership_kind=row.scope_ownership_kind,
                scope_item_ids=list(row.scope_item_ids or []),
                turn_count=counts.get(row.id, 0),
                running=row.id in running,
                created_at=row.created_at,
                updated_at=row.updated_at,
            )
            for row in rows
        ]

    async def delete_agent_thread(self, thread_id: str) -> None:
        """删除对话及其消息、已存洞察（线程本身所有人可见，不按创建人隔离）。"""
        thread = await self.session.get(TeardownAgentThread, thread_id)
        if thread is None:
            raise NotFound("对话不存在")
        await self.session.execute(
            delete(TeardownAgentMessage).where(TeardownAgentMessage.thread_id == thread_id)
        )
        await self.session.execute(
            delete(TeardownAgentInsight).where(TeardownAgentInsight.thread_id == thread_id)
        )
        await self.session.delete(thread)
        await self.session.commit()

    async def get_agent_thread(self, thread_id: str) -> TeardownAgentThreadOut:
        thread = await self.session.get(TeardownAgentThread, thread_id)
        if thread is None:
            raise NotFound("对话不存在")
        rows = list(
            await self.session.scalars(
                select(TeardownAgentMessage)
                .where(TeardownAgentMessage.thread_id == thread_id)
                .order_by(TeardownAgentMessage.turn_index, TeardownAgentMessage.created_at)
            )
        )
        return self._agent_thread_out(thread, rows)

    async def create_agent_thread(
        self, payload: TeardownAgentThreadCreateIn
    ) -> TeardownAgentThreadOut:
        product_id = payload.product_id.strip()
        competitor_id = payload.competitor_id.strip()
        ownership_kind = payload.ownership_kind.strip()
        item_ids = list(dict.fromkeys(i.strip() for i in payload.item_ids if i and i.strip()))
        if item_ids:
            if product_id or competitor_id or ownership_kind:
                raise BadRequest("勾选素材与筛选范围只能二选一")
            if len(item_ids) > 30:
                raise BadRequest("一次最多选 30 条素材")
            if len(item_ids) != len(payload.item_ids):
                raise BadRequest("素材列表不合法")
            scope = await load_agent_scope(self.session, item_ids=item_ids)
            found = {str(v["item_id"]) for v in scope.videos}
            missing = [i for i in item_ids if i not in found]
            if missing:
                raise BadRequest(f"所选素材里有 {len(missing)} 条不存在或尚未完成拆解")
        else:
            scope = await load_agent_scope(
                self.session,
                product_id=product_id,
                competitor_id=competitor_id,
                ownership_kind=ownership_kind,
            )
            if not scope.videos:
                raise BadRequest("当前筛选范围内没有已拆解视频")
        question = payload.question.strip()
        if question:
            question = self._validate_agent_question(question)
            await self._lock_agent_enqueue()
            if await self._running_agent_count() >= AGENT_RUNNING_LIMIT:
                raise BadRequest(f"AI 这会儿同时在答 {AGENT_RUNNING_LIMIT} 个问题，等一下再问")
        thread = TeardownAgentThread(
            id=uuid.uuid4().hex,
            title=question[:40] if question else "",
            scope_product_id=product_id,
            scope_competitor_id=competitor_id,
            scope_ownership_kind=ownership_kind,
            scope_item_ids=item_ids,
        )
        self.session.add(thread)
        messages: list[TeardownAgentMessage] = []
        if question:
            msg = await self._enqueue_agent_message(thread, question)
            messages.append(msg)
        else:
            await self.session.commit()
            await self.session.refresh(thread)
        return self._agent_thread_out(thread, messages)

    async def ask_agent_thread(
        self, thread_id: str, payload: TeardownAgentAskIn
    ) -> TeardownAgentMessageOut:
        thread = await self.session.get(TeardownAgentThread, thread_id)
        if thread is None:
            raise NotFound("对话不存在")
        question = self._validate_agent_question(payload.question)
        # 限流检查与入队必须在锁内：否则两个并发追问都会读到 0，同时入队
        # （撞唯一约束 500 或突破限流，2026-12-27 审查 P2-10）。
        await self._lock_agent_enqueue(thread.id)
        running_for_thread = await self.session.scalar(
            select(func.count())
            .select_from(TeardownAgentMessage)
            .where(
                TeardownAgentMessage.thread_id == thread.id,
                TeardownAgentMessage.status == "running",
            )
        )
        if int(running_for_thread or 0) > 0:
            raise BadRequest("上一个问题还没答完")
        if await self._running_agent_count() >= AGENT_RUNNING_LIMIT:
            raise BadRequest(f"AI 这会儿同时在答 {AGENT_RUNNING_LIMIT} 个问题，等一下再问")
        scope = await load_agent_scope(
            self.session,
            product_id=thread.scope_product_id,
            competitor_id=thread.scope_competitor_id,
            ownership_kind=thread.scope_ownership_kind,
            item_ids=list(thread.scope_item_ids or []),
        )
        if not scope.videos:
            raise BadRequest("当前筛选范围内没有已拆解视频")
        msg = await self._enqueue_agent_message(thread, question)
        return self._agent_message_out(msg)

    async def list_agent_insights(self, *, limit: int = 30) -> list[TeardownAgentInsightOut]:
        size = max(1, min(50, limit))
        rows = list(
            await self.session.scalars(
                select(TeardownAgentInsight)
                .order_by(TeardownAgentInsight.created_at.desc(), TeardownAgentInsight.id.desc())
                .limit(size)
            )
        )
        return [
            TeardownAgentInsightOut(
                id=row.id,
                thread_id=row.thread_id,
                message_id=row.message_id,
                title=row.title,
                content=row.content,
                cards=[
                    TeardownAgentCiteCardOut.model_validate(card)
                    for card in (row.cards or [])
                    if isinstance(card, dict)
                ],
                scope_product_id=row.scope_product_id,
                scope_competitor_id=row.scope_competitor_id,
                scope_ownership_kind=row.scope_ownership_kind,
                scope_item_ids=list(row.scope_item_ids or []),
                model=row.model,
                created_at=row.created_at,
            )
            for row in rows
        ]

    async def mixcut_draft_for_report(self, report_id: str) -> TeardownMixcutDraftOut:
        """从已完成拆解报告生成混剪框架草稿（只读，不落库、不改报告）。"""
        row = await self.session.get(TeardownReport, report_id)
        if row is None:
            raise NotFound("拆解报告不存在")
        if row.status != "succeeded" or not isinstance(row.result, dict):
            raise BadRequest("只有已完成的拆解报告可以生成混剪框架草稿")
        item = await self.session.get(TeardownItem, row.item_id)
        title = (
            item.title if item is not None and item.title else (row.template_name or "未命名视频")
        )
        try:
            data = build_mixcut_draft(
                row.result, report_id=row.id, item_id=row.item_id, title=title
            )
        except ValueError as exc:
            raise BadRequest(str(exc)) from exc
        return TeardownMixcutDraftOut.model_validate(data)
