"""拆解启动校验（Phase 6.4）：模板参数 / 词表 / 适配器 / yyt 配置。

- 启动时调用并写日志 + app_meta（teardown.selfcheck），医生自检（ModuleSpec.doctor）读取；
- 只做只读静态校验，不访问网络；yyt 只检查 CLI 是否在 PATH。
"""

from __future__ import annotations

import shutil
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.module import DoctorReportLike
from core.exceptions import BadRequest
from core.logging import get_logger
from db.app_meta import get_json, set_json
from db.base import utcnow
from db.session import get_session_factory
from modules.teardown import adapters as adapters_mod
from modules.teardown.contracts import DATA_CONTRACT_VERSION
from modules.teardown.models import TeardownTag, TeardownTagGroup, TeardownTemplate
from modules.teardown.rules import normalize_rule_params, stored_template_problems

logger = get_logger(__name__)

SELFCHECK_KEY = "teardown.selfcheck"
_LAST_RESULT: dict[str, Any] | None = None


def last_result() -> dict[str, Any]:
    return dict(_LAST_RESULT or {})


def _issue(area: str, ref: str, message: str) -> dict[str, str]:
    return {"area": area, "ref": ref, "message": message[:300]}


async def run_checks(session: AsyncSession) -> dict[str, Any]:
    """执行启动校验并持久化结果；返回 {ok, checkedAt, version, issues}。"""
    global _LAST_RESULT
    issues: list[dict[str, str]] = []

    templates = list(await session.scalars(select(TeardownTemplate)))
    groups = list(await session.scalars(select(TeardownTagGroup)))
    tags = list(await session.scalars(select(TeardownTag)))
    group_ids = {g.id for g in groups}
    active_tags = [t for t in tags if t.active]

    # ---- 词表 ----
    if not groups:
        issues.append(_issue("vocabulary", "tag_groups", "没有任何标签组"))
    if not active_tags:
        issues.append(_issue("vocabulary", "tags", "没有任何启用的标签"))
    if not any(g.purpose == "structure" for g in groups):
        issues.append(_issue("vocabulary", "structure", "缺少结构段落标签组（purpose=structure）"))
    seen_names: dict[tuple[str, str], str] = {}
    for tag in active_tags:
        name = str(tag.name or "").strip()
        if not name:
            issues.append(_issue("vocabulary", tag.id, "存在空名称的启用标签"))
            continue
        key = (tag.group_id or "", name)
        if key in seen_names:
            issues.append(_issue("vocabulary", tag.id, f"同组标签重名：{name}"))
        else:
            seen_names[key] = tag.id

    # ---- 模板参数 / 引用 / 适配器 ----
    for tpl in templates:
        ref = f"{tpl.name or tpl.id}"
        spec = tpl.spec if isinstance(tpl.spec, dict) else {}
        for msg in stored_template_problems(tpl.spec):
            issues.append(_issue("template", ref, msg))
        try:
            params = normalize_rule_params(
                spec.get("params") if isinstance(spec.get("params"), dict) else None
            )
        except BadRequest as exc:
            issues.append(_issue("template", ref, str(exc)))
            continue
        adapter_name = str(params.get("adapter") or "").strip()
        if adapter_name:
            ok, reason = adapters_mod.adapter_ready(adapter_name)
            if not ok:
                issues.append(_issue("template", ref, f"适配器「{adapter_name}」不可用：{reason}"))
        for gid in spec.get("video_tag_group_ids") or []:
            if str(gid) not in group_ids:
                issues.append(_issue("template", ref, f"引用了不存在的整条标签组：{gid}"))
        shot_gid = str(spec.get("shot_tag_group_id") or "").strip()
        if shot_gid and shot_gid not in group_ids:
            issues.append(_issue("template", ref, f"引用了不存在的镜头标签组：{shot_gid}"))

    # ---- 适配器注册表 ----
    for info in adapters_mod.list_adapters():
        if not info.ready:
            issues.append(_issue("adapter", info.name, info.reason or "适配器未就绪"))

    # ---- yyt 配置（只检查 CLI 是否可用） ----
    if shutil.which("yyt-cli") is None:
        issues.append(_issue("yyt", "yyt-cli", "yyt-cli 不在 PATH，柚柚兔报表接口可能不可用"))

    result: dict[str, Any] = {
        "ok": not issues,
        "checkedAt": utcnow().isoformat(),
        "version": DATA_CONTRACT_VERSION,
        "issues": issues,
    }
    _LAST_RESULT = result
    for issue in issues:
        logger.warning("拆解启动校验 [%s] %s：%s", issue["area"], issue["ref"], issue["message"])
    if not issues:
        logger.info("拆解启动校验通过（模板 %d 个 / 标签 %d 个）", len(templates), len(active_tags))
    try:
        await set_json(session, SELFCHECK_KEY, result)
        await session.commit()
    except Exception as exc:  # noqa: BLE001 - 写 app_meta 失败不阻断启动
        logger.warning("拆解启动校验结果写入 app_meta 失败：%s", type(exc).__name__)
    return result


async def doctor_check(report: DoctorReportLike) -> None:
    """ModuleSpec.doctor：把最近一次启动校验结果报给 app doctor。"""
    result: Any = _LAST_RESULT
    if not isinstance(result, dict):
        try:
            async with get_session_factory()() as session:
                result = await get_json(session, SELFCHECK_KEY)
        except Exception:  # noqa: BLE001 - 诊断不抛
            result = None
    if not isinstance(result, dict):
        report.add("teardown.selfcheck", "INFO", "尚未运行拆解启动校验")
        return
    issues = result.get("issues") if isinstance(result.get("issues"), list) else []
    if not issues:
        report.add("teardown.selfcheck", "PASS", "模板参数 / 词表 / 适配器 / yyt 配置校验通过")
        return
    for idx, issue in enumerate(issues[:10]):
        if not isinstance(issue, dict):
            continue
        report.add(
            f"teardown.selfcheck.{issue.get('area', 'general')}.{idx}",
            "WARN",
            f"{issue.get('ref', '')}：{issue.get('message', '')}",
        )
    if len(issues) > 10:
        report.add(
            "teardown.selfcheck.more",
            "WARN",
            f"另有 {len(issues) - 10} 条校验问题，见启动日志 / app_meta：{SELFCHECK_KEY}",
        )
