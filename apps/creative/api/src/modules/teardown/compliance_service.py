"""卡审台服务（V9.2 10）：规则库 K 维护/导入、文案预检（实时 / 正式）、预检记录查询。"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from sqlalchemy import String, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.context import CurrentUser
from core.exceptions import BadRequest, NotFound
from db.base import utcnow
from modules.teardown.compliance_engine import (
    HitDraft,
    ScanTarget,
    build_targets,
    count_applicable_rules,
    hit_sort_key,
    scan_scripts,
    summarize_hits,
)
from modules.teardown.compliance_import import parse_rules_import
from modules.teardown.compliance_schema import (
    ComplianceCheckIn,
    ComplianceCheckListOut,
    ComplianceCheckOut,
    ComplianceCheckSummaryOut,
    ComplianceHitOut,
    ComplianceRuleImportOut,
    ComplianceRuleIn,
    ComplianceRuleListOut,
    ComplianceRuleOut,
    ComplianceRuleSummaryOut,
    ComplianceRuleUpdateIn,
)
from modules.teardown.models import (
    TeardownComplianceCheck,
    TeardownComplianceHit,
    TeardownComplianceRule,
    TeardownContentScript,
    TeardownContentScriptVersion,
)
from modules.teardown.object_code import next_object_code

_ALLOWED_FIELDS = ("voiceover", "subtitle", "title", "visual_prompt")
_RISK_ORDER = {"high": 0, "medium": 1, "low": 2}


def _clean_str_list(
    values: list[Any], *, label: str, max_len: int = 120, max_items: int = 50
) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in values or []:
        if not isinstance(raw, str):
            continue
        item = raw.strip()
        if not item:
            continue
        if len(item) > max_len:
            raise BadRequest(f"{label}单项不能超过 {max_len} 字")
        key = item.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    if len(out) > max_items:
        raise BadRequest(f"{label}最多 {max_items} 项")
    return out


def _clean_terms(values: list[Any], match_type: str) -> list[str]:
    terms = _clean_str_list(values, label="词条", max_len=200, max_items=100)
    if not terms:
        raise BadRequest("规则词条不能为空")
    if match_type == "regex":
        for term in terms:
            try:
                re.compile(term)
            except re.error as exc:
                raise BadRequest(f"正则表达式不合法：{term}") from exc
    return terms


def _clean_fields(values: list[Any]) -> list[str]:
    out: list[str] = []
    for raw in values or []:
        value = str(raw)
        if value not in _ALLOWED_FIELDS:
            raise BadRequest(f"不支持的作用字段：{value}")
        if value not in out:
            out.append(value)
    if not out:
        raise BadRequest("规则作用字段不能为空")
    return out


def _validate_dates(start: date | None, end: date | None) -> None:
    if start is not None and end is not None and start > end:
        raise BadRequest("生效开始日期不能晚于结束日期")


def _list_of_str(raw: Any) -> list[str]:
    if not isinstance(raw, list):
        return []
    return [str(item) for item in raw if isinstance(item, str)]


def _rule_out(row: TeardownComplianceRule) -> ComplianceRuleOut:
    return ComplianceRuleOut(
        id=row.id,
        code=row.code or "",
        violation_type=row.violation_type or "",
        risk_level=row.risk_level or "medium",
        match_type=row.match_type or "literal",
        terms=_list_of_str(row.terms),
        field_scope=_list_of_str(row.field_scope),
        platforms=_list_of_str(row.platforms),
        industries=_list_of_str(row.industries),
        basis_case=row.basis_case or "",
        safe_replacement=row.safe_replacement or "",
        effective_from=row.effective_from,
        effective_to=row.effective_to,
        status=row.status or "active",
        source_channel=row.source_channel or "manual",
        source_ref=row.source_ref or "",
        history_hits=int(row.history_hits or 0),
        maintainer_id=row.maintainer_id or "",
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _prepare_rule_fields(payload: ComplianceRuleIn) -> dict[str, Any]:
    violation_type = (payload.violation_type or "").strip()
    if not violation_type:
        raise BadRequest("违规类型不能为空")
    _validate_dates(payload.effective_from, payload.effective_to)
    return {
        "violation_type": violation_type[:80],
        "risk_level": payload.risk_level,
        "match_type": payload.match_type,
        "terms": _clean_terms(list(payload.terms), payload.match_type),
        "field_scope": _clean_fields(list(payload.field_scope)),
        "platforms": _clean_str_list(
            list(payload.platforms), label="适用平台", max_len=40, max_items=20
        ),
        "industries": _clean_str_list(
            list(payload.industries), label="适用行业", max_len=40, max_items=20
        ),
        "basis_case": (payload.basis_case or "").strip()[:2000],
        "safe_replacement": (payload.safe_replacement or "").strip()[:500],
        "effective_from": payload.effective_from,
        "effective_to": payload.effective_to,
        "status": payload.status,
        "source_channel": (payload.source_channel or "manual").strip()[:32] or "manual",
        "source_ref": (payload.source_ref or "").strip()[:120],
    }


async def list_rules(
    session: AsyncSession,
    *,
    q: str = "",
    risk_level: str = "",
    status: str = "",
    visual: bool = False,
    page: int = 1,
    page_size: int = 20,
) -> ComplianceRuleListOut:
    conditions: list[Any] = []
    keyword = (q or "").strip().lower()
    if risk_level in _RISK_ORDER:
        conditions.append(TeardownComplianceRule.risk_level == risk_level)
    if status in ("active", "inactive"):
        conditions.append(TeardownComplianceRule.status == status)
    if visual:
        conditions.append(
            cast(TeardownComplianceRule.field_scope, String).ilike(
                "%visual_prompt%", escape="\\"
            )
        )
    page = max(1, page)
    page_size = min(max(1, page_size), 100)
    if keyword:
        # 词条 / 依据存 JSON（中文在库里是 \uXXXX 转义），SQL LIKE 搜不到中文词条；
        # 规则库规模小，按关键词在 Python 侧匹配 code / 违规类型 / 词条 / 依据 / 来源。
        all_rows = list(
            await session.scalars(
                select(TeardownComplianceRule)
                .where(*conditions)
                .order_by(TeardownComplianceRule.code.asc())
            )
        )
        matched: list[TeardownComplianceRule] = []
        for row in all_rows:
            haystack = [
                row.code or "",
                row.violation_type or "",
                row.basis_case or "",
                row.source_ref or "",
                *_list_of_str(row.terms),
            ]
            if any(keyword in item.lower() for item in haystack):
                matched.append(row)
        total = len(matched)
        rows = matched[(page - 1) * page_size : page * page_size]
    else:
        total = int(
            await session.scalar(
                select(func.count(TeardownComplianceRule.id)).where(*conditions)
            )
            or 0
        )
        rows = list(
            await session.scalars(
                select(TeardownComplianceRule)
                .where(*conditions)
                .order_by(TeardownComplianceRule.code.asc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
    visual_cond = cast(TeardownComplianceRule.field_scope, String).ilike(
                "%visual_prompt%", escape="\\"
    )
    summary = ComplianceRuleSummaryOut(
        total=int(
            await session.scalar(select(func.count(TeardownComplianceRule.id))) or 0
        ),
        active=int(
            await session.scalar(
                select(func.count(TeardownComplianceRule.id)).where(
                    TeardownComplianceRule.status == "active"
                )
            )
            or 0
        ),
        high=int(
            await session.scalar(
                select(func.count(TeardownComplianceRule.id)).where(
                    TeardownComplianceRule.risk_level == "high"
                )
            )
            or 0
        ),
        visual=int(
            await session.scalar(
                select(func.count(TeardownComplianceRule.id)).where(visual_cond)
            )
            or 0
        ),
    )
    return ComplianceRuleListOut(
        items=[_rule_out(row) for row in rows],
        total=total,
        page=page,
        page_size=page_size,
        summary=summary,
    )


async def create_rule(
    session: AsyncSession, actor: CurrentUser, payload: ComplianceRuleIn
) -> ComplianceRuleOut:
    fields = _prepare_rule_fields(payload)
    code = await next_object_code(session, "K")
    row = TeardownComplianceRule(
        code=code,
        maintainer_id=actor.id,
        history_hits=0,
        **fields,
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return _rule_out(row)


async def update_rule(
    session: AsyncSession, actor: CurrentUser, rule_id: str, payload: ComplianceRuleUpdateIn
) -> ComplianceRuleOut:
    row = await session.get(TeardownComplianceRule, rule_id)
    if row is None:
        raise NotFound("卡审规则不存在")
    updates = payload.model_dump(exclude_unset=True)
    if "violation_type" in updates:
        violation_type = (updates["violation_type"] or "").strip()
        if not violation_type:
            raise BadRequest("违规类型不能为空")
        row.violation_type = violation_type[:80]
    if "risk_level" in updates and updates["risk_level"]:
        row.risk_level = updates["risk_level"]
    if "match_type" in updates or "terms" in updates:
        match_type = updates.get("match_type", row.match_type) or row.match_type
        terms_source = updates.get("terms", row.terms) if "terms" in updates else row.terms
        row.match_type = match_type
        row.terms = _clean_terms(list(terms_source or []), match_type)
    if "field_scope" in updates:
        row.field_scope = _clean_fields(list(updates["field_scope"] or []))
    if "platforms" in updates:
        row.platforms = _clean_str_list(
            list(updates["platforms"] or []), label="适用平台", max_len=40, max_items=20
        )
    if "industries" in updates:
        row.industries = _clean_str_list(
            list(updates["industries"] or []), label="适用行业", max_len=40, max_items=20
        )
    if "basis_case" in updates:
        row.basis_case = (updates["basis_case"] or "").strip()[:2000]
    if "safe_replacement" in updates:
        row.safe_replacement = (updates["safe_replacement"] or "").strip()[:500]
    if "effective_from" in updates:
        row.effective_from = updates["effective_from"]
    if "effective_to" in updates:
        row.effective_to = updates["effective_to"]
    if "status" in updates and updates["status"]:
        row.status = updates["status"]
    _validate_dates(row.effective_from, row.effective_to)
    row.maintainer_id = actor.id
    row.updated_at = utcnow()
    await session.commit()
    await session.refresh(row)
    return _rule_out(row)


async def import_rules(
    session: AsyncSession, actor: CurrentUser, *, file_name: str, data: bytes
) -> ComplianceRuleImportOut:
    parsed = parse_rules_import(file_name, data)
    # 先整批校验，避免导入到一半才因为某行不合法留下半批数据
    prepared = [_prepare_rule_fields(item) for item in parsed]
    codes: list[str] = []
    for fields in prepared:
        code = await next_object_code(session, "K")
        session.add(
            TeardownComplianceRule(
                code=code,
                maintainer_id=actor.id,
                history_hits=0,
                **fields,
            )
        )
        codes.append(code)
    await session.commit()
    return ComplianceRuleImportOut(created=len(codes), codes=codes)


async def _load_all_rules(session: AsyncSession) -> list[TeardownComplianceRule]:
    return list(
        await session.scalars(
            select(TeardownComplianceRule).order_by(TeardownComplianceRule.code.asc())
        )
    )


async def _load_version_context(
    session: AsyncSession, version_id: str
) -> tuple[TeardownContentScript, TeardownContentScriptVersion]:
    version = await session.get(TeardownContentScriptVersion, version_id)
    if version is None:
        raise NotFound("脚本版本不存在")
    script = await session.get(TeardownContentScript, version.script_id)
    if script is None:
        raise NotFound("脚本不存在")
    return script, version


def _targets_from_version(
    script: TeardownContentScript, version: TeardownContentScriptVersion
) -> list[ScanTarget]:
    raw_segments = version.segments if isinstance(version.segments, list) else []
    segments = [item for item in raw_segments if isinstance(item, dict)]
    return build_targets(script.title or "", segments)


def _hit_out(draft: HitDraft) -> ComplianceHitOut:
    return ComplianceHitOut(
        rule_id=draft.rule_id,
        rule_code=draft.rule_code,
        violation_type=draft.violation_type,
        risk_level=draft.risk_level,
        segment_key=draft.segment_key,
        field=draft.field,
        matched_text=draft.matched_text,
        quote=draft.quote,
        suggestion=draft.suggestion,
        status="open",
    )


async def get_check(session: AsyncSession, check_id: str) -> ComplianceCheckOut:
    row = await session.get(TeardownComplianceCheck, check_id)
    if row is None:
        raise NotFound("预检记录不存在")
    hits = list(
        await session.scalars(
            select(TeardownComplianceHit).where(TeardownComplianceHit.check_id == row.id)
        )
    )
    rules = {rule.id: rule for rule in await _load_all_rules(session)}

    def rule_code(rule_id: str | None) -> str:
        matched = rules.get(rule_id or "")
        return matched.code if matched is not None else ""

    hit_rows: list[TeardownComplianceHit] = sorted(
        hits,
        key=lambda hit: hit_sort_key(
            hit.risk_level or "",
            hit.segment_key or "",
            hit.field or "",
            rule_code(hit.rule_id),
            hit.matched_text or "",
        ),
    )
    items: list[ComplianceHitOut] = []
    for hit in hit_rows:
        rule = rules.get(hit.rule_id)
        items.append(
            ComplianceHitOut(
                id=hit.id,
                rule_id=hit.rule_id or "",
                rule_code=rule.code if rule is not None else "",
                violation_type=rule.violation_type if rule is not None else "",
                risk_level=hit.risk_level or "medium",
                segment_key=hit.segment_key or "",
                field=hit.field or "",
                matched_text=hit.matched_text or "",
                quote=hit.quote or "",
                suggestion=hit.suggestion or "",
                status=hit.status or "open",
            )
        )
    return ComplianceCheckOut(
        id=row.id,
        script_id=row.script_id or "",
        version_id=row.version_id or "",
        trigger=row.trigger or "formal",
        passed=bool(row.passed),
        high=int(row.high or 0),
        medium=int(row.medium or 0),
        low=int(row.low or 0),
        rule_count=int(row.rule_count or 0),
        hits=items,
        created_by=row.created_by or "",
        created_at=row.created_at,
    )


async def run_check(
    session: AsyncSession, actor: CurrentUser, payload: ComplianceCheckIn
) -> ComplianceCheckOut:
    rules = await _load_all_rules(session)
    if payload.persist:
        if not payload.version_id:
            raise BadRequest("正式预检必须指定脚本版本")
        script, version = await _load_version_context(session, payload.version_id)
        targets = _targets_from_version(script, version)
        drafts = scan_scripts(rules, targets)
        summary = summarize_hits(drafts)
        check = TeardownComplianceCheck(
            script_id=script.id,
            version_id=version.id,
            target_kind="script_version",
            trigger="formal",
            rule_count=count_applicable_rules(rules),
            high=int(summary["high"]),
            medium=int(summary["medium"]),
            low=int(summary["low"]),
            passed=bool(summary["passed"]),
            created_by=actor.id,
        )
        session.add(check)
        await session.flush()
        for draft in drafts:
            session.add(
                TeardownComplianceHit(
                    check_id=check.id,
                    rule_id=draft.rule_id,
                    risk_level=draft.risk_level,
                    segment_key=draft.segment_key,
                    field=draft.field,
                    matched_text=draft.matched_text,
                    quote=draft.quote,
                    suggestion=draft.suggestion,
                    status="open",
                )
            )
        check_id = check.id
        await session.commit()
        return await get_check(session, check_id)

    # 实时预检（不落库）：优先用前端传来的草稿正文，否则按版本快照或临时文本
    script_id = ""
    version_id = ""
    if payload.segments is not None:
        targets = build_targets(
            payload.title or "",
            [seg.model_dump() for seg in payload.segments],
        )
    elif payload.version_id:
        script, version = await _load_version_context(session, payload.version_id)
        script_id = script.id
        version_id = version.id
        targets = _targets_from_version(script, version)
    elif payload.text.strip():
        targets = [ScanTarget(segment_key="", field="voiceover", text=payload.text.strip())]
    else:
        raise BadRequest("请提供要预检的脚本内容或版本")
    drafts = scan_scripts(rules, targets)
    summary = summarize_hits(drafts)
    return ComplianceCheckOut(
        id="",
        script_id=script_id,
        version_id=version_id,
        trigger="realtime",
        passed=bool(summary["passed"]),
        high=int(summary["high"]),
        medium=int(summary["medium"]),
        low=int(summary["low"]),
        rule_count=count_applicable_rules(rules),
        hits=[_hit_out(draft) for draft in drafts],
        created_by=actor.id,
        created_at=utcnow(),
    )


async def list_checks(
    session: AsyncSession,
    *,
    version_id: str = "",
    script_id: str = "",
    limit: int = 20,
) -> ComplianceCheckListOut:
    conditions = []
    if version_id:
        conditions.append(TeardownComplianceCheck.version_id == version_id)
    if script_id:
        conditions.append(TeardownComplianceCheck.script_id == script_id)
    total = int(
        await session.scalar(
            select(func.count(TeardownComplianceCheck.id)).where(*conditions)
        )
        or 0
    )
    take = min(max(1, limit), 100)
    rows = list(
        await session.scalars(
            select(TeardownComplianceCheck)
            .where(*conditions)
            .order_by(
                TeardownComplianceCheck.created_at.desc(),
                TeardownComplianceCheck.id.desc(),
            )
            .limit(take)
        )
    )
    return ComplianceCheckListOut(
        items=[
            ComplianceCheckSummaryOut(
                id=row.id,
                script_id=row.script_id or "",
                version_id=row.version_id or "",
                trigger=row.trigger or "formal",
                passed=bool(row.passed),
                high=int(row.high or 0),
                medium=int(row.medium or 0),
                low=int(row.low or 0),
                rule_count=int(row.rule_count or 0),
                created_by=row.created_by or "",
                created_at=row.created_at,
            )
            for row in rows
        ],
        total=total,
    )
