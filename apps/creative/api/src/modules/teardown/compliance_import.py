"""卡审规则库批量导入解析：支持 .xlsx（第一张表）与 CSV/TSV 文本。

表头第一行需包含「违规类型」「词条」；其余可选列：
风险等级（高/中/低）、匹配方式（原文/变体/正则）、作用字段（口播/字幕/标题/画面）、
平台、行业、依据案例、安全替代、生效开始、生效结束、状态。
词条多值用分号（; / ；）或换行分隔（正则内部可继续使用 | ）。
"""

from __future__ import annotations

import csv
import io
from datetime import date, datetime
from typing import Any

from openpyxl import load_workbook
from pydantic import ValidationError

from core.exceptions import BadRequest
from modules.teardown.compliance_schema import ComplianceRuleIn

MAX_IMPORT_BYTES = 2 * 1024 * 1024

_HEADER_ALIASES: dict[str, set[str]] = {
    "violation_type": {"违规类型", "规则类型", "violationtype", "violation_type", "type"},
    "risk_level": {"风险等级", "等级", "risklevel", "risk_level", "risk"},
    "match_type": {"匹配方式", "匹配类型", "matchtype", "match_type"},
    "terms": {"词条", "关键词", "匹配词", "terms"},
    "field_scope": {"作用字段", "字段", "fieldscope", "field_scope"},
    "platforms": {"平台", "适用平台", "platforms"},
    "industries": {"行业", "适用行业", "industries"},
    "basis_case": {"依据案例", "风险说明", "依据", "basiscase", "basis_case"},
    "safe_replacement": {
        "安全替代",
        "替代",
        "改写建议",
        "safereplacement",
        "safe_replacement",
    },
    "effective_from": {"生效开始", "开始日期", "effectivefrom", "effective_from"},
    "effective_to": {"生效结束", "结束日期", "effectiveto", "effective_to"},
    "status": {"状态", "status"},
}

_RISK_MAP = {
    "high": "high",
    "高": "high",
    "高风险": "high",
    "medium": "medium",
    "中": "medium",
    "中风险": "medium",
    "low": "low",
    "低": "low",
    "低风险": "low",
}
_MATCH_MAP = {
    "literal": "literal",
    "原文": "literal",
    "词表": "literal",
    "variant": "variant",
    "变体": "variant",
    "regex": "regex",
    "正则": "regex",
}
_FIELD_MAP = {
    "voiceover": "voiceover",
    "口播": "voiceover",
    "subtitle": "subtitle",
    "字幕": "subtitle",
    "title": "title",
    "标题": "title",
    "visual_prompt": "visual_prompt",
    "visual": "visual_prompt",
    "画面": "visual_prompt",
    "画面提示词": "visual_prompt",
}
_STATUS_MAP = {
    "active": "active",
    "生效": "active",
    "上架": "active",
    "启用": "active",
    "inactive": "inactive",
    "下架": "inactive",
    "停用": "inactive",
    "失效": "inactive",
}


def _header_key(raw: Any) -> str:
    text = str(raw or "").strip().lower().replace(" ", "").replace("_", "").replace("-", "")
    for key, aliases in _HEADER_ALIASES.items():
        if text in {alias.lower().replace("_", "").replace("-", "") for alias in aliases}:
            return key
    return ""


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value).strip()


def _split(value: str, *, newline: bool = False) -> list[str]:
    import re

    pattern = r"[;；\n\r]+" if newline else r"[;；,，、]+"
    return [part.strip() for part in re.split(pattern, value or "") if part.strip()]


def _parse_date(value: str, *, row_no: int, label: str) -> date | None:
    text = (value or "").strip()
    if not text:
        return None
    normalized = text.replace("/", "-").replace(".", "-")
    try:
        return date.fromisoformat(normalized[:10])
    except ValueError as exc:
        raise BadRequest(f"第 {row_no} 行：{label} 日期格式应为 YYYY-MM-DD") from exc


def _read_rows(file_name: str, data: bytes) -> list[list[Any]]:
    name = (file_name or "").lower()
    is_xlsx = name.endswith((".xlsx", ".xlsm")) or data[:2] == b"PK"
    if is_xlsx:
        try:
            workbook = load_workbook(
                io.BytesIO(data), read_only=True, data_only=True, keep_links=False
            )
        except Exception as exc:  # noqa: BLE001 - openpyxl 抛出的异常类型较杂
            raise BadRequest("无法解析 Excel 文件，请确认是有效的 .xlsx") from exc
        try:
            sheet = workbook.active
            return [list(row) for row in sheet.iter_rows(values_only=True)]
        finally:
            workbook.close()
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = data.decode("gb18030")
        except UnicodeDecodeError as exc:
            raise BadRequest("无法识别文件编码，请另存为 UTF-8 CSV 或 xlsx") from exc
    first_line = text.splitlines()[0] if text.splitlines() else ""
    delimiter = "\t" if "\t" in first_line else ","
    return [list(row) for row in csv.reader(io.StringIO(text), delimiter=delimiter)]


def parse_rules_import(file_name: str, data: bytes) -> list[ComplianceRuleIn]:
    """把上传的 xlsx / csv 规则表解析为校验过的出入参列表（全量校验，失败整批拒绝）。"""
    if not data:
        raise BadRequest("导入文件为空")
    if len(data) > MAX_IMPORT_BYTES:
        raise BadRequest("导入文件超过 2MB 上限，请拆分导入")
    rows = _read_rows(file_name, data)
    if not rows:
        raise BadRequest("导入文件为空")
    columns: dict[int, str] = {}
    for index, header in enumerate(rows[0]):
        key = _header_key(header)
        if key and key not in columns.values():
            columns[index] = key
    present = set(columns.values())
    missing = [
        label
        for key, label in (("violation_type", "违规类型"), ("terms", "词条"))
        if key not in present
    ]
    if missing:
        raise BadRequest(f"导入文件缺少必需列：{'、'.join(missing)}（第一行需为表头）")

    parsed: list[ComplianceRuleIn] = []
    for row_no, row in enumerate(rows[1:], start=2):
        if not any(_cell(value) for value in row):
            continue
        raw: dict[str, Any] = {}
        for index, key in columns.items():
            raw[key] = _cell(row[index]) if index < len(row) else ""
        try:
            risk = (raw.get("risk_level") or "medium").strip().lower()
            risk_level = _RISK_MAP.get(risk)
            if risk_level is None:
                raise BadRequest("风险等级只能是 高/中/低")
            match_raw = (raw.get("match_type") or "literal").strip().lower()
            match_type = _MATCH_MAP.get(match_raw)
            if match_type is None:
                raise BadRequest("匹配方式只能是 原文/变体/正则")
            terms = _split(raw.get("terms") or "", newline=True)
            if not terms:
                raise BadRequest("词条不能为空")
            fields_raw = _split(raw.get("field_scope") or "")
            field_scope: list[str] = []
            for token in fields_raw:
                mapped = _FIELD_MAP.get(token.strip().lower()) or _FIELD_MAP.get(token.strip())
                if mapped is None:
                    raise BadRequest(f"无法识别的作用字段：{token}")
                if mapped not in field_scope:
                    field_scope.append(mapped)
            if not field_scope:
                field_scope = ["voiceover", "subtitle", "title"]
            status_raw = (raw.get("status") or "active").strip().lower()
            status = _STATUS_MAP.get(status_raw)
            if status is None:
                raise BadRequest("状态只能是 生效/下架")
            payload = {
                "violation_type": raw.get("violation_type") or "",
                "risk_level": risk_level,
                "match_type": match_type,
                "terms": terms,
                "field_scope": field_scope,
                "platforms": _split(raw.get("platforms") or ""),
                "industries": _split(raw.get("industries") or ""),
                "basis_case": raw.get("basis_case") or "",
                "safe_replacement": raw.get("safe_replacement") or "",
                "effective_from": _parse_date(
                    raw.get("effective_from") or "", row_no=row_no, label="生效开始"
                ),
                "effective_to": _parse_date(
                    raw.get("effective_to") or "", row_no=row_no, label="生效结束"
                ),
                "status": status,
                "source_channel": "import",
                "source_ref": (file_name or "")[:120],
            }
            parsed.append(ComplianceRuleIn.model_validate(payload))
        except ValidationError as exc:
            errors = exc.errors()
            first = errors[0] if errors else None
            field = ".".join(str(part) for part in first["loc"]) if first is not None else ""
            message = first["msg"] if first is not None else ""
            raise BadRequest(f"第 {row_no} 行：{field or '字段'} 校验失败（{message}）") from exc
    if not parsed:
        raise BadRequest("导入文件没有规则数据")
    return parsed
