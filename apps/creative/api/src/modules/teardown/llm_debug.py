"""创意拆解 LLM 调试台：配置读取/保存 + 用现有数据或手填样例跑一次真实调用。

边界（与随机改写调试、素材分类测试一致）：

- 调试只读：不创建拆解/对比/脚本任务、不写业务表、不改生产配置；
- 只有显式保存（`save_feature`）才写 `app_meta` 的生产配置；
- 模型回复解析失败是测试结果（HTTP 200 + `ok=false` + 原始输出），不是传输错误。
"""

from __future__ import annotations

import base64
import binascii
import json
import time
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.exceptions import BadRequest
from infra import get_storage
from infra.llm import LlmImagePart, LlmMessage, LlmRequest, LlmTextPart
from infra.llm import complete as llm_complete
from infra.llm.json_fence import strip_json_fence
from infra.llm.providers.openai_compatible import SUPPORTED_IMAGE_MEDIA_TYPES
from modules.teardown.builtin import builtin_template_spec
from modules.teardown.compare import build_blocks, build_compare_messages
from modules.teardown.insights import aggregate_insights, build_insight_messages
from modules.teardown.llm_settings import (
    FEATURES,
    FeatureState,
    defaults_for,
    feature_spec,
    read_all_feature_states,
    render_user_prompt,
    save_feature_state,
    validate_model_for_feature,
    validate_user_prompt_template,
)
from modules.teardown.models import (
    TeardownItem,
    TeardownReport,
    TeardownScript,
    TeardownTag,
    TeardownTagGroup,
    TeardownTemplate,
)
from modules.teardown.pipeline import (
    PipelineError,
    ShotSpan,
    _macro_messages,
    _translate_messages,
    _visual_messages,
    parse_json_object,
    select_models,
)
from modules.teardown.schema import (
    ScriptBriefIn,
    TeardownLlmDebugIn,
    TeardownLlmDebugOptionsOut,
    TeardownLlmDebugOut,
    TeardownLlmDebugSampleReportOut,
    TeardownLlmDebugSampleScriptOut,
    TeardownLlmDebugSampleTemplateOut,
    TeardownLlmDebugUsageOut,
    TeardownLlmFeatureOut,
    TeardownLlmPlaceholderOut,
    TeardownLlmSettingsIn,
)
from modules.teardown.script_gen import (
    MAX_REMAKE_DURATION_SEC,
    build_prompt_messages,
    build_script_messages,
    split_points,
    validate_shot_range,
)

#: 调试图片上限（解码后字节）：关键帧/产品图远小于它，防止大请求把内存打满。
MAX_DEBUG_IMAGE_BYTES = 8 * 1024 * 1024
DEBUG_CALL_TIMEOUT_SEC = 180.0
SAMPLE_REPORT_LIMIT = 60
SAMPLE_SCRIPT_LIMIT = 40


def _feature_out(spec_key: str, state: FeatureState) -> TeardownLlmFeatureOut:
    spec = feature_spec(spec_key)
    return TeardownLlmFeatureOut(
        key=spec.key,
        label=spec.label,
        group=spec.group,
        description=spec.description,
        requires_image=spec.requires_image,
        default_system_prompt=spec.default_system_prompt,
        default_user_prompt_template=spec.default_user_prompt_template,
        placeholders=list(spec.placeholders),
        placeholder_docs=[
            TeardownLlmPlaceholderOut(name=name, description=desc)
            for name, desc in spec.placeholder_docs
        ],
        default_temperature=spec.default_temperature,
        default_max_tokens=spec.default_max_tokens,
        default_concurrency=spec.default_concurrency,
        model=state.settings.model,
        fallback_model=state.settings.fallback_model,
        system_prompt=state.settings.system_prompt,
        user_prompt_template=state.settings.user_prompt_template,
        temperature=state.settings.temperature,
        max_tokens=state.settings.max_tokens,
        concurrency=state.settings.concurrency or spec.default_concurrency,
        customized=state.customized,
    )


async def debug_options(session: AsyncSession) -> TeardownLlmDebugOptionsOut:
    """返回全部功能配置与可选样例（已完成的报告、模板、已生成的脚本草稿）。"""
    states = await read_all_feature_states(session)
    features = [_feature_out(spec.key, states[spec.key]) for spec in FEATURES]

    report_rows = list(
        await session.scalars(
            select(TeardownReport)
            .where(TeardownReport.status == "succeeded")
            .order_by(TeardownReport.created_at.desc(), TeardownReport.id.desc())
            .limit(SAMPLE_REPORT_LIMIT)
        )
    )
    item_ids = list({row.item_id for row in report_rows})
    titles: dict[str, str] = {}
    if item_ids:
        item_rows = list(
            await session.scalars(select(TeardownItem).where(TeardownItem.id.in_(item_ids)))
        )
        titles = {item.id: item.title for item in item_rows}
    reports: list[TeardownLlmDebugSampleReportOut] = []
    for row in report_rows:
        shots = row.result.get("shots") if isinstance(row.result, dict) else None
        reports.append(
            TeardownLlmDebugSampleReportOut(
                id=row.id,
                title=titles.get(row.item_id, "") or "未命名视频",
                template_name=row.template_name or "",
                shots=len(shots) if isinstance(shots, list) else 0,
            )
        )

    template_rows = list(
        await session.scalars(
            select(TeardownTemplate).order_by(
                TeardownTemplate.built_in.desc(), TeardownTemplate.created_at
            )
        )
    )
    templates = [
        TeardownLlmDebugSampleTemplateOut(id=row.id, name=row.name) for row in template_rows
    ]

    script_rows = list(
        await session.scalars(
            select(TeardownScript)
            .where(TeardownScript.status == "succeeded")
            .order_by(TeardownScript.created_at.desc(), TeardownScript.id.desc())
            .limit(SAMPLE_SCRIPT_LIMIT)
        )
    )
    scripts = []
    for script_row in script_rows:
        body = script_row.script if isinstance(script_row.script, dict) else {}
        scripts.append(
            TeardownLlmDebugSampleScriptOut(
                id=script_row.id,
                report_id=script_row.report_id,
                title=str(body.get("title") or "") or "未命名脚本",
            )
        )
    return TeardownLlmDebugOptionsOut(
        features=features, reports=reports, templates=templates, scripts=scripts
    )


async def save_feature(
    session: AsyncSession,
    feature: str,
    payload: TeardownLlmSettingsIn,
    *,
    actor: str,
) -> TeardownLlmFeatureOut:
    """显式保存一项功能的生产配置；校验/冲突与普通配置接口同口径。"""
    state = await save_feature_state(
        session,
        feature,
        model=payload.model,
        system_prompt=payload.system_prompt,
        user_prompt_template=payload.user_prompt_template,
        temperature=payload.temperature,
        max_tokens=payload.max_tokens,
        concurrency=payload.concurrency,
        fallback_model=payload.fallback_model,
        actor=actor,
    )
    return _feature_out(feature, state)


# ---------------- 样例输入解析 ---------------- #


def _json_value(raw: str, label: str) -> Any:
    text = strip_json_fence((raw or "").strip())
    try:
        return json.loads(text)
    except ValueError as exc:
        raise BadRequest(f"{label}不是合法 JSON：{exc}") from exc


def _json_dict(raw: str, label: str) -> dict[str, Any]:
    value = _json_value(raw, label)
    if not isinstance(value, dict):
        raise BadRequest(f"{label}必须是 JSON 对象")
    return value


def _json_list(raw: str, label: str) -> list[Any]:
    value = _json_value(raw, label)
    if not isinstance(value, list):
        raise BadRequest(f"{label}必须是 JSON 数组")
    return value


def _decode_image_base64(raw: str) -> tuple[bytes, str]:
    text = (raw or "").strip()
    if not text:
        raise BadRequest("请上传一张图片（jpg / png / webp）")
    media_type = "image/jpeg"
    if text.startswith("data:"):
        header, _, text = text.partition(",")
        if ";base64" not in header:
            raise BadRequest("图片数据格式不支持，请上传 jpg / png / webp 图片")
        declared = header[5:].split(";")[0].strip().lower()
        if declared == "image/jpg":
            declared = "image/jpeg"
        if declared not in SUPPORTED_IMAGE_MEDIA_TYPES:
            raise BadRequest("仅支持 jpg / png / webp 图片")
        media_type = declared
    try:
        data = base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise BadRequest("图片数据不是合法的 base64") from exc
    if not data:
        raise BadRequest("图片内容为空")
    if len(data) > MAX_DEBUG_IMAGE_BYTES:
        raise BadRequest("图片太大（上限 8MB）")
    return data, media_type


async def _load_report(session: AsyncSession, report_id: str) -> tuple[TeardownReport, str]:
    report = await session.get(TeardownReport, report_id)
    if report is None:
        raise BadRequest("拆解报告不存在")
    if report.status != "succeeded" or not isinstance(report.result, dict):
        raise BadRequest("该拆解报告尚未完成或没有结果")
    item = await session.get(TeardownItem, report.item_id)
    title = (item.title if item is not None else "") or "参考视频"
    return report, title


async def _template_spec(session: AsyncSession, template_id: str) -> dict[str, Any]:
    if not template_id:
        return dict(builtin_template_spec())
    row = await session.get(TeardownTemplate, template_id)
    if row is None:
        raise BadRequest("拆解模板不存在")
    return dict(row.spec or {})


async def _load_tag_groups(session: AsyncSession) -> list[dict[str, Any]]:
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


def _brief_values(
    brief: ScriptBriefIn | None, result: dict[str, Any]
) -> tuple[str, list[str], str, str, float, list[str], list[int]]:
    """同款脚本/分镜提示词调试也按所选镜头走：校验连续镜头与 15 秒上限。"""
    data = brief or ScriptBriefIn()
    try:
        shot_indices, selected_total = validate_shot_range(result, data.shot_indices)
    except ValueError as exc:
        raise BadRequest(str(exc)) from exc
    points = split_points(data.selling_points)
    notes = [str(note).strip()[:300] for note in data.insight_notes if str(note).strip()][:8]
    product_name = data.product_name.strip() or "我们的产品"
    audience = data.audience.strip() or "目标人群"
    raw_duration = float(data.duration_sec or 0.0) or selected_total
    if raw_duration < 1.0 or raw_duration > MAX_REMAKE_DURATION_SEC:
        raise BadRequest(f"目标时长需在 1～{MAX_REMAKE_DURATION_SEC:g} 秒之间")
    return (
        product_name,
        points,
        audience,
        str(data.extra or ""),
        round(raw_duration, 2),
        notes,
        shot_indices,
    )


# ---------------- 各功能的消息构建 ---------------- #


async def _translate_debug_messages(
    session: AsyncSession, payload: TeardownLlmDebugIn
) -> list[LlmMessage]:
    lines = [line.strip() for line in payload.lines if line and line.strip()]
    if not lines:
        raise BadRequest("请填写待翻译的台词（一行一句）")
    return _translate_messages(
        lines,
        system_prompt=payload.system_prompt,
        user_prompt_template=payload.user_prompt_template,
    )


async def _visual_debug_messages(
    session: AsyncSession, payload: TeardownLlmDebugIn
) -> list[LlmMessage]:
    image: bytes | None = None
    media_type = "image/jpeg"
    if payload.report_id:
        report, _title = await _load_report(session, payload.report_id)
        result = report.result or {}
        shots = [s for s in (result.get("shots") or []) if isinstance(s, dict)]
        if not shots:
            raise BadRequest("该拆解报告没有镜头数据")
        wanted = payload.shot_index
        if wanted is None:
            wanted = int(shots[0].get("index") or 1)
        shot = next((s for s in shots if int(s.get("index") or 0) == wanted), None)
        if shot is None:
            raise BadRequest(f"报告里没有第 {wanted} 个镜头")
        spec = dict(report.template_snapshot or {}) or dict(builtin_template_spec())
        key = str(shot.get("keyframe_key") or "")
        if key:
            try:
                image = await get_storage().get(key)
            except Exception:  # noqa: BLE001 - 关键帧缺失时回退手动上传/提示
                image = None
        if not image and payload.image_base64.strip():
            image, media_type = _decode_image_base64(payload.image_base64)
        if not image:
            raise BadRequest("该镜头没有可用关键帧，请上传一张图片作为样例")
        transcript = payload.transcript.strip() or str(
            shot.get("transcript_zh") or shot.get("transcript_original") or ""
        )
        span = ShotSpan(
            index=int(shot.get("index") or wanted),
            start_sec=float(shot.get("start_sec") or 0.0),
            end_sec=float(shot.get("end_sec") or 0.0),
        )
    else:
        image, media_type = _decode_image_base64(payload.image_base64)
        spec = await _template_spec(session, payload.template_id)
        transcript = payload.transcript.strip()
        span = ShotSpan(
            index=payload.shot_index or 1,
            start_sec=0.0,
            end_sec=float(payload.duration_sec or 3.0),
        )
    groups = await _load_tag_groups(session)
    groups_by_id = {g["id"]: g for g in groups}
    shot_group = groups_by_id.get(str(spec.get("shot_tag_group_id") or ""))
    function_tags = [t for t in (shot_group or {}).get("tags", []) if t.get("active", True)]
    return _visual_messages(
        shot=span,
        image=image,
        transcript=transcript,
        spec=spec,
        function_tags=function_tags,
        system_prompt=payload.system_prompt,
        user_prompt_template=payload.user_prompt_template,
        image_media_type=media_type,
    )


def _macro_shots_from(raw_shots: list[Any]) -> list[dict[str, Any]]:
    shots: list[dict[str, Any]] = []
    for raw in raw_shots:
        if not isinstance(raw, dict):
            continue
        raw_tags = raw.get("function_tags")
        tags: list[Any] = raw_tags if isinstance(raw_tags, list) else []
        shots.append(
            {
                "index": raw.get("index"),
                "time": (
                    f"{float(raw.get('start_sec') or 0):.1f}-"
                    f"{float(raw.get('end_sec') or 0):.1f}s"
                ),
                "transcript": raw.get("transcript_original") or "",
                "transcriptZh": raw.get("transcript_zh") or "",
                "fields": raw.get("fields") if isinstance(raw.get("fields"), dict) else {},
                "provenSellingPoints": raw.get("proven_selling_points") or "",
                "onScreenText": (
                    raw.get("on_screen_text")
                    if isinstance(raw.get("on_screen_text"), list)
                    else []
                ),
                "functionTags": [
                    t.get("name")
                    for t in tags
                    if isinstance(t, dict) and t.get("name")
                ],
            }
        )
    return shots


async def _macro_debug_messages(
    session: AsyncSession, payload: TeardownLlmDebugIn
) -> list[LlmMessage]:
    if payload.report_id:
        report, _title = await _load_report(session, payload.report_id)
        result = report.result or {}
        spec = dict(report.template_snapshot or {}) or dict(builtin_template_spec())
        raw_shots = [s for s in (result.get("shots") or []) if isinstance(s, dict)]
        auto_duration = max((float(s.get("end_sec") or 0) for s in raw_shots), default=0.0)
        duration = float(payload.duration_sec or auto_duration or 10.0)
    else:
        if not payload.shots_json.strip():
            raise BadRequest("请选择拆解报告，或填写逐镜头结果 JSON")
        raw_shots = _json_list(payload.shots_json, "逐镜头结果 JSON")
        spec = await _template_spec(session, payload.template_id)
        if not payload.duration_sec:
            raise BadRequest("手填逐镜头结果时请填写视频总时长（durationSec）")
        duration = float(payload.duration_sec)
    macro_shots = _macro_shots_from(raw_shots)
    if not macro_shots:
        raise BadRequest("没有可用于整条综合的镜头数据")
    groups = await _load_tag_groups(session)
    groups_by_id = {g["id"]: g for g in groups}
    structure_group = next((g for g in groups if g.get("purpose") == "structure"), None)
    structure_tags = [t for t in (structure_group or {}).get("tags", []) if t.get("active", True)]
    video_group_ids = [str(g) for g in (spec.get("video_tag_group_ids") or [])]
    video_groups = [
        {
            **groups_by_id[gid],
            "tags": [t for t in groups_by_id[gid].get("tags", []) if t.get("active", True)],
        }
        for gid in video_group_ids
        if gid in groups_by_id and groups_by_id[gid].get("ai_selectable", True)
    ]
    return _macro_messages(
        duration_sec=duration,
        shots=macro_shots,
        spec=spec,
        structure_tags=structure_tags,
        video_groups=video_groups,
        system_prompt=payload.system_prompt,
        user_prompt_template=payload.user_prompt_template,
    )


async def _compare_debug_messages(
    session: AsyncSession, payload: TeardownLlmDebugIn
) -> list[LlmMessage]:
    if payload.left_report_id and payload.right_report_id:
        left_report, left_fallback = await _load_report(session, payload.left_report_id)
        right_report, right_fallback = await _load_report(session, payload.right_report_id)
        left_result = dict(left_report.result or {})
        right_result = dict(right_report.result or {})
        left_title = payload.left_title.strip() or left_fallback
        right_title = payload.right_title.strip() or right_fallback
    else:
        if not payload.left_result_json.strip() or not payload.right_result_json.strip():
            raise BadRequest("请选择两份拆解报告，或分别填写左右两份拆解结果 JSON")
        left_result = _json_dict(payload.left_result_json, "左侧拆解结果 JSON")
        right_result = _json_dict(payload.right_result_json, "右侧拆解结果 JSON")
        left_title = payload.left_title.strip() or "视频 A"
        right_title = payload.right_title.strip() or "视频 B"
    blocks_a, stats_a = build_blocks(left_result, "a")
    blocks_b, stats_b = build_blocks(right_result, "b")
    return build_compare_messages(
        left_title=left_title,
        left_result=left_result,
        right_title=right_title,
        right_result=right_result,
        blocks_a=blocks_a,
        stats_a=stats_a,
        blocks_b=blocks_b,
        stats_b=stats_b,
        system_prompt=payload.system_prompt,
        user_prompt_template=payload.user_prompt_template,
    )


async def _insight_debug_messages(
    session: AsyncSession, payload: TeardownLlmDebugIn
) -> list[LlmMessage]:
    report_ids = list(dict.fromkeys([rid.strip() for rid in payload.report_ids if rid.strip()]))
    if not report_ids and payload.report_id.strip():
        report_ids = [payload.report_id.strip()]
    if report_ids:
        videos: list[dict[str, Any]] = []
        for report_id in report_ids[:20]:
            report, title = await _load_report(session, report_id)
            item = await session.get(TeardownItem, report.item_id)
            videos.append(
                {
                    "item_id": report.item_id,
                    "report_id": report.id,
                    "title": title,
                    "duration_sec": float(item.duration_sec or 0.0) if item is not None else 0.0,
                    "result": dict(report.result or {}),
                }
            )
        groups = await _load_tag_groups(session)
        vocab_tags: dict[str, dict[str, Any]] = {}
        vocab_groups: dict[str, str] = {}
        for group in groups:
            vocab_groups[group["id"]] = group["name"]
            for tag in group.get("tags", []):
                vocab_tags[tag["id"]] = {
                    "name": tag["name"],
                    "stage": tag.get("stage"),
                    "group_id": tag["group_id"],
                }
        vocab: dict[str, Any] = {"tags": vocab_tags, "groups": vocab_groups}
        stats = aggregate_insights(videos, vocab)
        return build_insight_messages(
            stats,
            videos,
            vocab,
            system_prompt=payload.system_prompt,
            user_prompt_template=payload.user_prompt_template,
        )
    if not payload.videos_json.strip():
        raise BadRequest("请选择已有拆解报告，或填写视频要点 JSON")
    videos = [v for v in _json_list(payload.videos_json, "视频要点 JSON") if isinstance(v, dict)]
    if not videos:
        raise BadRequest("视频要点 JSON 不能为空")
    stats = (
        _json_dict(payload.stats_json, "统计 JSON")
        if payload.stats_json.strip()
        else aggregate_insights(videos, None)
    )
    return build_insight_messages(
        stats,
        videos,
        None,
        system_prompt=payload.system_prompt,
        user_prompt_template=payload.user_prompt_template,
    )


async def _script_debug_messages(
    session: AsyncSession, payload: TeardownLlmDebugIn
) -> list[LlmMessage]:
    if payload.report_id:
        report, item_title = await _load_report(session, payload.report_id)
        result = dict(report.result or {})
    else:
        if not payload.result_json.strip():
            raise BadRequest("请选择参考拆解报告，或填写拆解结果 JSON")
        result = _json_dict(payload.result_json, "拆解结果 JSON")
        item_title = payload.item_title.strip() or "参考视频"
    product_name, points, audience, extra, duration, notes, shot_indices = _brief_values(
        payload.brief, result
    )
    if not points:
        raise BadRequest("请在 brief 里填写核心卖点（sellingPoints）")
    return build_script_messages(
        item_title=item_title,
        result=result,
        product_name=product_name,
        points=points,
        audience=audience,
        extra=extra,
        duration_sec=duration,
        insight_notes=notes,
        shot_indices=shot_indices,
        system_prompt=payload.system_prompt,
        user_prompt_template=payload.user_prompt_template,
    )


async def _prompt_debug_messages(
    session: AsyncSession, payload: TeardownLlmDebugIn
) -> list[LlmMessage]:
    brief: ScriptBriefIn | None
    if payload.script_id.strip():
        row = await session.get(TeardownScript, payload.script_id.strip())
        if row is None:
            raise BadRequest("脚本草稿不存在")
        script_body = dict(row.script or {})
        brief = ScriptBriefIn.model_validate(row.brief or {})
        report, item_title = await _load_report(session, row.report_id)
        result = dict(report.result or {})
    else:
        if not payload.script_json.strip():
            raise BadRequest("请选择已有脚本草稿，或填写脚本分镜 JSON")
        script_body = _json_dict(payload.script_json, "脚本分镜 JSON")
        brief = payload.brief
        if payload.report_id:
            report, item_title = await _load_report(session, payload.report_id)
            result = dict(report.result or {})
        else:
            if not payload.result_json.strip():
                raise BadRequest("请选择参考拆解报告，或填写拆解结果 JSON")
            result = _json_dict(payload.result_json, "拆解结果 JSON")
            item_title = payload.item_title.strip() or "参考视频"
    product_name, points, audience, extra, duration, notes, shot_indices = _brief_values(
        brief, result
    )
    return build_prompt_messages(
        item_title=item_title,
        result=result,
        product_name=product_name,
        points=points,
        audience=audience,
        extra=extra,
        duration_sec=duration,
        script=script_body,
        insight_notes=notes,
        shot_indices=shot_indices,
        system_prompt=payload.system_prompt,
        user_prompt_template=payload.user_prompt_template,
    )


async def _insight_agent_debug_messages(
    session: AsyncSession, payload: TeardownLlmDebugIn
) -> list[LlmMessage]:
    """调试台只跑单轮无工具调用；真实生产走 run_agent_turn（带只读工具回路）。"""
    defaults = defaults_for("insight_agent")
    template = payload.user_prompt_template or defaults.user_prompt_template
    system = payload.system_prompt or defaults.system_prompt
    user = render_user_prompt(
        "insight_agent",
        template,
        {
            "today": datetime.now(UTC).date().isoformat(),
            "scope_json": payload.stats_json.strip() or "{}",
            "question": payload.transcript.strip() or "请概括当前范围内的共性打法",
        },
    )
    return [LlmMessage(role="system", content=system), LlmMessage(role="user", content=user)]


_BUILDERS = {
    "translate": _translate_debug_messages,
    "visual": _visual_debug_messages,
    "macro": _macro_debug_messages,
    "compare": _compare_debug_messages,
    "insight": _insight_debug_messages,
    "insight_agent": _insight_agent_debug_messages,
    "script": _script_debug_messages,
    "prompt": _prompt_debug_messages,
}


def _resolve_debug_model(feature: str, requested: str) -> str:
    spec = feature_spec(feature)
    wanted = (requested or "").strip()
    if not wanted or wanted == "auto":
        try:
            selection = select_models(require_image=spec.requires_image)
        except PipelineError as exc:
            raise BadRequest(str(exc)) from exc
        return selection.vision if spec.requires_image else selection.text
    try:
        return validate_model_for_feature(feature, wanted)
    except ValueError as exc:
        raise BadRequest(str(exc)) from exc


def _render_content(content: Any) -> tuple[str, bool]:
    if isinstance(content, str):
        return content, False
    if isinstance(content, (list, tuple)):
        texts: list[str] = []
        has_image = False
        for part in content:
            if isinstance(part, LlmTextPart):
                texts.append(part.text)
            elif isinstance(part, LlmImagePart):
                has_image = True
                texts.append(f"[图片 {part.media_type} · {len(part.data)} 字节]")
        return "\n".join(texts), has_image
    return str(content), False


def _split_prompts(messages: list[LlmMessage]) -> tuple[str, str, bool]:
    system_prompt = ""
    user_prompt = ""
    has_image = False
    for msg in messages:
        text, image = _render_content(msg.content)
        has_image = has_image or image
        if msg.role == "system" and not system_prompt:
            system_prompt = text
        elif msg.role == "user" and not user_prompt:
            user_prompt = text
    return system_prompt, user_prompt, has_image


async def run_debug(
    session: AsyncSession, payload: TeardownLlmDebugIn
) -> TeardownLlmDebugOut:
    """跑一次真实模型调用并返回提示词/原始输出/解析结果；不写任何业务表。"""
    feature = payload.feature
    feature_spec(feature)
    try:
        validate_user_prompt_template(feature, payload.user_prompt_template)
    except ValueError as exc:
        raise BadRequest(str(exc)) from exc
    model = _resolve_debug_model(feature, payload.model)
    messages = await _BUILDERS[feature](session, payload)
    system_prompt, user_prompt, has_image = _split_prompts(messages)
    base: dict[str, Any] = {
        "feature": feature,
        "requested_model": (payload.model or "").strip(),
        "model": model,
        "system_prompt": system_prompt,
        "user_prompt": user_prompt,
        "has_image": has_image,
    }
    started = time.monotonic()
    debug_params: dict[str, Any] = {
        "temperature": payload.temperature,
        "max_tokens": payload.max_tokens,
    }
    try:
        response = await llm_complete(
            LlmRequest(
                model=model,
                messages=tuple(messages),
                params=debug_params,
            ),
            timeout_sec=DEBUG_CALL_TIMEOUT_SEC,
        )
    except Exception as exc:  # noqa: BLE001 - 调用失败是测试结果，保留已渲染提示词
        return TeardownLlmDebugOut(
            ok=False,
            error=str(exc) or exc.__class__.__name__,
            latency_ms=int((time.monotonic() - started) * 1000),
            **base,
        )
    latency_ms = int((time.monotonic() - started) * 1000)
    raw_output = response.text or ""
    usage = response.usage
    ok = True
    error = ""
    parsed: dict[str, Any] = {}
    try:
        parsed = parse_json_object(raw_output)
    except ValueError as exc:
        ok = False
        error = str(exc)
        if response.finish_reason == "length":
            error += "（输出被截断，finish_reason=length）"
    return TeardownLlmDebugOut(
        ok=ok,
        error=error,
        platform_model=str(getattr(response, "platform_model", "") or response.model or ""),
        raw_output=raw_output,
        parsed=parsed,
        finish_reason=response.finish_reason or "",
        usage=TeardownLlmDebugUsageOut(
            prompt_tokens=int(getattr(usage, "prompt_tokens", 0) or 0),
            completion_tokens=int(getattr(usage, "completion_tokens", 0) or 0),
            total_tokens=int(getattr(usage, "total_tokens", 0) or 0),
        ),
        latency_ms=latency_ms,
        **base,
    )


__all__ = [
    "DEBUG_CALL_TIMEOUT_SEC",
    "MAX_DEBUG_IMAGE_BYTES",
    "debug_options",
    "run_debug",
    "save_feature",
]
