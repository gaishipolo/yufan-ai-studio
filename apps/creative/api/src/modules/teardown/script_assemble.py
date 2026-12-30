"""拼装生成（任务 11）：选段落模块（可跨成片）+ brief → 整条脚本草稿。

- 模块素材脱敏后进提示词（复用 _sanitize_ref_text：去旧品牌 / 非内衣品类换词 /
  brief 未提价格删旧价格）；
- 模型输出走 normalize_script；语速校验 script_speech_violations（5 字/秒）与合规检查
  script_audit.audit_script_shots（常规违禁词 + 内部卡审表规则 + 竞品品牌词），
  任一不过就带问题与合规建议重试一次，取问题更少的一版；
- 重试后仍不过（语速或合规）不落草稿，400 返回命中问题；
- 整条脚本不受 15 秒限制（brief.duration_sec 可大于 15；0 = 按内容自然定长）。
"""

from __future__ import annotations

import json
import time
from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.context import CurrentUser
from core.exceptions import BadRequest
from core.logging import get_logger
from infra.llm import LlmMessage
from modules.teardown.llm_settings import (
    FeatureState,
    defaults_for,
    read_all_feature_states,
    render_user_prompt,
    runtime_config,
    saved_model,
)
from modules.teardown.models import (
    TeardownCompetitor,
    TeardownCreativeScript,
    TeardownItem,
    TeardownScriptStatusLog,
    TeardownSegmentModule,
)
from modules.teardown.pipeline import _call_json_retry, select_models
from modules.teardown.script_audit import audit_messages, audit_script_shots
from modules.teardown.script_gen import (
    _PROMO_HINT_RE,
    _UNDERWEAR_TEXT_RE,
    _sanitize_ref_text,
    normalize_script,
    script_speech_violations,
)
from modules.teardown.script_library import get_script
from modules.teardown.script_library_schema import (
    CreativeScriptAssembleIn,
    CreativeScriptDetailOut,
)

logger = get_logger(__name__)
MAX_ASSEMBLE_DURATION_SEC = 600.0
MAX_REF_SENTENCES = 6
MAX_REF_FIELDS = 8


def _brief_text(brief: Any) -> str:
    return " ".join(
        [
            str(brief.product_name or ""),
            str(brief.selling_points or ""),
            str(brief.audience or ""),
            str(brief.extra or ""),
        ]
    )


def _brief_payload(brief: Any) -> dict[str, Any]:
    raw_points = str(brief.selling_points or "")
    points = [
        line.strip()
        for line in raw_points.replace("，", "\n").replace(",", "\n").splitlines()
        if line.strip()
    ]
    return {
        "productName": str(brief.product_name or "").strip(),
        "sellingPoints": points,
        "audience": str(brief.audience or "").strip(),
        "extra": str(brief.extra or "").strip(),
        "durationSec": float(brief.duration_sec or 0.0),
        "insightNotes": [
            str(n).strip()[:500] for n in (brief.insight_notes or []) if str(n).strip()
        ],
    }


def _module_ref_payload(
    module: TeardownSegmentModule, item: TeardownItem | None, clean: Any
) -> dict[str, Any]:
    """模块 → 提示词里的脱敏参考素材（不含原口播原文 transcript，只给脱敏后的句子与字段）。"""

    def sanitized(value: Any) -> str:
        return str(clean(str(value or "")) or "").strip()

    sentences: list[dict[str, str]] = []
    for row in (module.sentences or [])[:MAX_REF_SENTENCES]:
        if not isinstance(row, Mapping):
            continue
        text = sanitized(row.get("text"))[:200]
        if text:
            sentences.append(
                {
                    "text": text,
                    "function": str(row.get("function") or ""),
                    "sentenceType": str(row.get("sentence_type") or ""),
                }
            )
    fields: list[dict[str, str]] = []
    for field in (module.fields or [])[:MAX_REF_FIELDS]:
        if not isinstance(field, Mapping):
            continue
        raw_value = field.get("value")
        if isinstance(raw_value, list):
            value = "、".join(sanitized(v) for v in raw_value if sanitized(v))
        else:
            value = sanitized(raw_value)
        if value:
            fields.append(
                {
                    "label": str(field.get("label") or field.get("key") or ""),
                    "value": value[:200],
                }
            )
    shots: list[dict[str, Any]] = []
    for shot in (module.shots or [])[:12]:
        if not isinstance(shot, Mapping):
            continue
        try:
            duration = max(
                0.0,
                float(shot.get("end_sec") or 0.0) - float(shot.get("start_sec") or 0.0),
            )
        except (TypeError, ValueError):
            duration = 0.0
        shots.append(
            {
                "durationSec": round(duration, 1),
                "functionTags": [str(t) for t in (shot.get("function_tags") or []) if str(t)],
            }
        )
    try:
        module_duration = max(
            0.0, float(module.end_sec or 0.0) - float(module.start_sec or 0.0)
        )
    except (TypeError, ValueError):
        module_duration = 0.0
    return {
        "label": module.label or "未标段落",
        "stage": module.stage or "",
        "techniques": list(module.techniques or []),
        "from": (item.title if item is not None else "")[:80],
        "durationSec": round(module_duration, 1),
        "shotCount": int(module.shot_count or 0),
        "sentences": sentences,
        "fields": fields,
        "shots": shots,
    }


def build_assemble_messages(
    *,
    modules_payload: Sequence[Mapping[str, Any]],
    brief_payload: Mapping[str, Any],
    system_prompt: str = "",
    user_prompt_template: str = "",
) -> list[LlmMessage]:
    defaults = defaults_for("assemble")
    template = user_prompt_template or defaults.user_prompt_template
    system = system_prompt or defaults.system_prompt
    user = render_user_prompt(
        "assemble",
        template,
        {
            "modules_json": json.dumps(list(modules_payload), ensure_ascii=False),
            "brief_json": json.dumps(dict(brief_payload), ensure_ascii=False),
        },
    )
    return [LlmMessage(role="system", content=system), LlmMessage(role="user", content=user)]


def _creative_body(
    parsed: Any, normalized: Mapping[str, Any], *, allowed_labels: set[str]
) -> dict[str, Any]:
    """normalize_script 的 snake_case 分镜 → 脚本库正文（camelCase + 段落名）。"""
    raw_shots = parsed.get("shots") if isinstance(parsed, Mapping) else None
    raw_list = (
        [s for s in raw_shots if isinstance(s, Mapping)] if isinstance(raw_shots, list) else []
    )
    valid_raw = [
        s
        for s in raw_list
        if str(
            s.get("voiceover") or s.get("voiceOver") or s.get("台词") or ""
        ).strip()
        or str(
            s.get("visualPrompt")
            or s.get("visual_prompt")
            or s.get("visual")
            or s.get("画面")
            or ""
        ).strip()
    ]
    norms = [s for s in (normalized.get("shots") or []) if isinstance(s, Mapping)]
    aligned = len(valid_raw) == len(norms)
    shots: list[dict[str, Any]] = []
    for pos, shot in enumerate(norms):
        segment = str(valid_raw[pos].get("segment") or "").strip()[:40] if aligned else ""
        if segment not in allowed_labels:
            segment = ""
        try:
            duration = float(shot.get("duration_sec") or 3.0)
        except (TypeError, ValueError):
            duration = 3.0
        shots.append(
            {
                "index": pos + 1,
                "segment": segment,
                "durationSec": round(duration, 1),
                "speaker": str(shot.get("speaker") or "")[:40],
                # 与 CreativeScriptShotIn 的上限一致：超长会让 _build_out 的
                # model_validate 抛 ValidationError（提交后又回读失败 = 500）。
                "voiceover": str(shot.get("voiceover") or "")[:2000],
                "visualPrompt": str(shot.get("visual_prompt") or "")[:2000],
            }
        )
    return {"shots": shots}


async def _competitor_terms(session: AsyncSession) -> list[str]:
    """品牌词只取启用中的竞品名（自家产品名不是违禁词，由 allow_terms 放行）。"""
    names = await session.scalars(
        select(TeardownCompetitor.name).where(TeardownCompetitor.status == "active")
    )
    out: list[str] = []
    for name in names:
        text = str(name or "").strip()
        if len(text) >= 2 and text not in out:
            out.append(text)
    return out


async def assemble_script(
    session: AsyncSession,
    actor: CurrentUser,
    payload: CreativeScriptAssembleIn,
    *,
    llm_settings: Mapping[str, FeatureState] | None = None,
) -> CreativeScriptDetailOut:
    module_ids = list(dict.fromkeys(mid.strip() for mid in payload.module_ids if mid.strip()))
    if not module_ids:
        raise BadRequest("请至少选择一个段落模块")
    rows = list(
        await session.scalars(
            select(TeardownSegmentModule).where(TeardownSegmentModule.id.in_(module_ids))
        )
    )
    by_id = {row.id: row for row in rows}
    missing = [mid for mid in module_ids if mid not in by_id]
    if missing:
        raise BadRequest(f"模块不存在：{'、'.join(missing[:3])}")
    modules = [by_id[mid] for mid in module_ids]

    brief = payload.brief
    if brief.duration_sec < 0 or brief.duration_sec > MAX_ASSEMBLE_DURATION_SEC:
        raise BadRequest(f"目标时长需在 0–{MAX_ASSEMBLE_DURATION_SEC:g} 秒之间")
    brief_text = _brief_text(brief)
    keep_underwear = bool(_UNDERWEAR_TEXT_RE.search(brief_text))
    keep_promo = bool(_PROMO_HINT_RE.search(brief_text))

    def clean(text: str) -> str:
        return _sanitize_ref_text(text, keep_underwear=keep_underwear, keep_promo=keep_promo)

    item_ids = {row.item_id for row in modules}
    items: dict[str, TeardownItem] = {}
    if item_ids:
        items = {
            item.id: item
            for item in await session.scalars(
                select(TeardownItem).where(TeardownItem.id.in_(list(item_ids)))
            )
        }
    modules_payload = [
        _module_ref_payload(module, items.get(module.item_id), clean) for module in modules
    ]
    brief_payload = _brief_payload(brief)

    states = (
        llm_settings if llm_settings is not None else await read_all_feature_states(session)
    )
    try:
        auto_text = (
            "" if saved_model(states, "assemble") else select_models(require_image=False).text
        )
        cfg = runtime_config("assemble", states, auto_model=auto_text)
    except ValueError as exc:
        raise BadRequest(str(exc)) from exc
    messages = build_assemble_messages(
        modules_payload=modules_payload,
        brief_payload=brief_payload,
        system_prompt=cfg.system_prompt,
        user_prompt_template=cfg.user_prompt_template,
    )
    brand_terms = await _competitor_terms(session)
    product_name = str(brief.product_name or "").strip()
    allow_terms = [product_name] if product_name else []
    allowed_labels = {module.label for module in modules if module.label} | {""}
    title_seed = product_name or "拼装脚本"
    deadline = time.monotonic() + 300
    retry_hint = "请只输出一个 JSON 对象，不要代码围栏或解释；分镜描述从简，确保 JSON 完整结束。"

    def evaluate(
        parsed: Any,
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None, list[str], list[dict[str, Any]]]:
        try:
            normalized = normalize_script(
                parsed if isinstance(parsed, dict) else {}, fallback_title=title_seed,
                duration_sec=float(brief.duration_sec or 0.0),
            )
        except ValueError:
            return None, None, [], []
        body = _creative_body(parsed, normalized, allowed_labels=allowed_labels)
        speech = script_speech_violations(body)
        audit = audit_script_shots(
            body["shots"], brand_terms=brand_terms, allow_terms=allow_terms
        )
        return normalized, body, speech, audit

    def issue_score(speech: Sequence[str], audit: Sequence[Mapping[str, Any]]) -> int:
        return len(speech) + len(audit)

    try:
        parsed, _tokens = await _call_json_retry(
            cfg.model,
            messages,
            max_tokens=cfg.max_tokens,
            deadline=deadline,
            retry_hint=retry_hint,
            temperature=cfg.temperature,
            fallback_models=cfg.fallbacks,
            backup_model=cfg.fallback_model,
        )
    except Exception as exc:  # noqa: BLE001 - 上游/配置错误统一转 400 文案
        logger.warning("拼装生成调用失败：%s", exc)
        raise BadRequest(f"模型调用失败：{exc}"[:300]) from exc

    normalized, body, speech, audit = evaluate(parsed)
    if (body is None or speech or audit) and time.monotonic() < deadline - 20:
        hint_parts: list[str] = []
        if body is None:
            hint_parts.append("上一版没有有效分镜")
        if speech:
            hint_parts.append("口播语速超出 5 字/秒：" + "；".join(speech[:8]))
        if audit:
            hint_parts.append("合规/卡审风险：" + audit_messages(audit))
        hint = (
            "上一版脚本需要修改："
            + " ".join(hint_parts)
            + "。请按以上问题重写，保留合理的段落与分镜结构，只输出完整 JSON 对象"
            "（不要解释或代码围栏）。"
        )
        retry_parsed: Any = None
        try:
            retry_parsed, _ = await _call_json_retry(
                cfg.model,
                [*messages, LlmMessage(role="user", content=hint)],
                max_tokens=cfg.max_tokens,
                deadline=deadline,
                retry_hint=retry_hint,
                temperature=cfg.temperature,
                fallback_models=cfg.fallbacks,
                backup_model=cfg.fallback_model,
            )
        except Exception as exc:  # noqa: BLE001 - 重试失败保留第一版再判
            logger.warning("拼装生成重试调用失败：%s", exc)
        if retry_parsed is not None:
            r_norm, r_body, r_speech, r_audit = evaluate(retry_parsed)
            if r_body is not None and (
                body is None or issue_score(r_speech, r_audit) < issue_score(speech, audit)
            ):
                normalized, body, speech, audit = r_norm, r_body, r_speech, r_audit

    if body is None or normalized is None:
        raise BadRequest("模型未生成有效分镜，请调整 brief 或所选模块后重试")
    if speech:
        raise BadRequest(
            "生成结果未通过语速校验（每个分镜口播需 ≤ 时长×5 字）："
            + "；".join(speech[:6])
            + "。可调整模块或 brief 后重试。"
        )
    if audit:
        raise BadRequest(
            "生成结果命中合规/卡审风险，未保存草稿：" + audit_messages(audit, limit=5)
        )

    references: list[dict[str, Any]] = []
    for module in modules:
        excerpt = ""
        for row in (module.sentences or [])[:1]:
            if isinstance(row, Mapping):
                excerpt = clean(str(row.get("text") or ""))[:500]
        references.append(
            {
                "reportId": module.report_id,
                "itemId": module.item_id,
                "kind": "segment",
                "segmentIndex": module.segment_index,
                "label": module.label or "未标段落",
                "excerpt": excerpt,
            }
        )
    row = TeardownCreativeScript(
        owner_id=actor.id,
        title=str(normalized.get("title") or title_seed)[:160] or "未命名脚本",
        category="",
        body=body,
        status="draft",
        references=references,
    )
    session.add(row)
    await session.flush()
    session.add(
        TeardownScriptStatusLog(
            script_id=row.id,
            from_status="",
            to_status="draft",
            actor_id=actor.id,
            note="拼装生成",
        )
    )
    await session.commit()
    return await get_script(session, actor, row.id)
