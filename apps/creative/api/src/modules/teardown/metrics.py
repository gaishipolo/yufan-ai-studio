"""投放数据底座（Phase 1）：柚柚兔素材表现快照、Excel 兜底导入、视频匹配。

来源：
- 主路：调用当前 yyt 模块的素材表现接口（/yyt/materials），按团队 / 小组 / 成员 + 日期区间拉取，
  写入素材表现快照表并按（来源、视频、区间、维度）刷新覆盖；
- 兜底：导入柚柚兔导出的 Excel（模板可下载，字段校验与限制见 parse_excel_workbook），
  原始表存对象存储，同一视频的多条观察行分别保留、不累加。

本期只做支付口径（消耗 / 成交金额 / ROI 等）。「净成交 ROI」暂缓：原因与计划见 DEFERRED_METRICS，
同一份说明通过 GET /teardown/performance/metrics/methodology 与 Excel 模板「填写说明」露出。
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile
from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import parse_qs, urlsplit
from xml.etree.ElementTree import ParseError

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils.exceptions import InvalidFileException
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.context import CurrentUser
from core.exceptions import BadRequest, NotFound
from core.ports.yyt_materials import get_yyt_materials_source
from db.base import utcnow
from infra import get_storage
from modules.teardown.contracts import batch_contract_digest, snapshot_contract_digest
from modules.teardown.features import sync_item_feature_video_ids
from modules.teardown.models import (
    TeardownBatch,
    TeardownBatchEvent,
    TeardownBatchItem,
    TeardownItem,
    TeardownMetricSnapshot,
    TeardownReport,
)
from modules.teardown.schema import (
    TeardownBatchDetailOut,
    TeardownBatchEventOut,
    TeardownBatchOut,
    TeardownDeferredMetricOut,
    TeardownItemMetricOut,
    TeardownMetricBatchItemOut,
    TeardownMetricDefinitionOut,
    TeardownMetricLinkIn,
    TeardownMetricMatchOut,
    TeardownMetricMethodologyOut,
    TeardownMetricPullYytIn,
    TeardownMetricPullYytOut,
    TeardownMetricSnapshotListOut,
    TeardownMetricSnapshotOut,
)

LINK_HEADER = "柚柚兔素材链接（详情页链接）"
EXCEL_MAX_BYTES = 8 * 1024 * 1024
EXCEL_MAX_ROWS = 12000
EXCEL_MAX_COLS = 160
EXCEL_MAX_ZIP_ENTRIES = 2000
EXCEL_MAX_UNCOMPRESSED = 64 * 1024 * 1024
EXCEL_TEMPLATE_FILENAME = "柚柚兔投放数据导入模板.xlsx"
EXCEL_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
YTT_PAGE_SIZE = 100
YTT_MAX_PAGES = 200

TENANT_RE = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.douyoyo\.com", re.ASCII)
_VID_RE = re.compile(r"[0-9]{1,20}")
_TITLE_PUNCT = re.compile(r"[\s\W_]+", re.UNICODE)

#: 表头别名（先做全角括号归一化，再按本表映射）。
HEADER_ALIASES = {
    "视频ID": "视频id",
    "视频Id": "视频id",
    "视频id": "视频id",
    "悠悠兔素材链接（详情页链接）": LINK_HEADER,
    "优优兔素材链接（详情页链接）": LINK_HEADER,
    "素材详情链接": LINK_HEADER,
    "详情页链接": LINK_HEADER,
}

EXCEL_METRIC_COLUMNS: dict[str, tuple[str, ...]] = {
    "pay": ("整体成交金额", "成交金额", "支付金额"),
    "orders": ("整体成交订单数", "成交订单数"),
    "shows": ("整体展现次数", "展现次数", "展示次数"),
    "clicks": ("整体点击次数", "点击次数"),
}

#: 归一化指标口径（支付口径）。净成交 ROI 暂缓，见 DEFERRED_METRICS。
METRIC_DEFINITIONS: tuple[dict[str, str], ...] = (
    {
        "key": "cost",
        "label": "消耗",
        "unit": "元",
        "note": "Excel 取「消耗 / 总消耗 / 整体消耗」列；yyt 取 stat_cost",
    },
    {
        "key": "pay",
        "label": "成交金额",
        "unit": "元",
        "note": (
            "支付口径：Excel 可选列「成交金额 / 整体成交金额 / 支付金额」；yyt 取 pay_order_amount"
        ),
    },
    {"key": "orders", "label": "成交订单数", "unit": "单", "note": "yyt 取 pay_order_count"},
    {
        "key": "roi",
        "label": "支付 ROI",
        "unit": "倍",
        "note": "成交金额 ÷ 消耗；仅当消耗 > 0 且成交金额存在时计算",
    },
    {"key": "shows", "label": "展示次数", "unit": "次", "note": "yyt 取 show_count"},
    {"key": "clicks", "label": "点击次数", "unit": "次", "note": "yyt 取 click_count"},
    {"key": "click_rate", "label": "点击率", "unit": "%", "note": "yyt 取 click_rate"},
    {"key": "converts", "label": "转化数", "unit": "次", "note": "yyt 取 convert_count"},
    {"key": "convert_rate", "label": "转化率", "unit": "%", "note": "yyt 取 convert_rate"},
    {"key": "convert_cost", "label": "转化成本", "unit": "元", "note": "yyt 取 convert_cost"},
    {"key": "pay_order_cost", "label": "成交成本", "unit": "元", "note": "yyt 取 pay_order_cost"},
    {"key": "play", "label": "播放量", "unit": "次", "note": "yyt 取 total_play"},
    {"key": "play_over_rate", "label": "完播率", "unit": "%", "note": "yyt 取 play_over_rate"},
    {"key": "likes", "label": "点赞", "unit": "次", "note": "yyt 取 like_count"},
    {"key": "comments", "label": "评论", "unit": "次", "note": "yyt 取 comment_count"},
)

#: 本期暂缓的口径：留痕（接口 + 模板 + 方案文档 D-2）。
DEFERRED_METRICS: tuple[dict[str, str], ...] = (
    {
        "key": "netRoi",
        "label": "净成交 ROI",
        "status": "deferred",
        "reason": (
            "柚柚兔素材接口目前只返回支付口径（消耗 / 成交金额 / ROI），没有净成交金额字段；"
            "Excel 模板也暂不要求该列。本期不臆造净成交数据，只提供支付 ROI，字段位置预留。"
        ),
        "planned": (
            "Phase 3 表现分析看板接入前再评估：若 yyt 素材接口或 Excel 导入能提供「净成交金额」，"
            "再启用净成交 ROI 与支付 / 净成交口径切换；否则看板只提供支付 ROI，并在数据口径页标注。"
        ),
        "decided_at": "2026-12-24",
    },
)

METHODOLOGY_NOTES: tuple[str, ...] = (
    "统计区间（period）以拉取 / 导入时填写的起止日期为准，同一批快照共用；"
    "页面快照来源的区间可为空。",
    "同一视频的多条观察行分别保留、不累加（例如同一视频投了多个计划或日期）。",
    "未匹配到投放数据的素材，之后不进入达标率分母（Phase 3 看板口径）。",
    "本期仅支付口径：支付 ROI = 成交金额 ÷ 消耗；净成交 ROI 暂缓（见 deferred）。",
    "Excel 导入默认只保留消耗 > 0 的行；勾选「也采集未投放素材」时"
    "零消耗 / 空消耗的行也会保留（excluded 为空）。",
)

SOURCE_OPTIONS: tuple[dict[str, str], ...] = (
    {"key": "yyt", "label": "柚柚兔素材接口"},
    {"key": "excel", "label": "柚柚兔报表 Excel"},
    {"key": "page", "label": "页面快照"},
)


# ---------------------------------------------------------------- helpers
def _iso(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return value


def _num(value: Any) -> float | None:
    if value in (None, "", "-", "—"):
        return None
    try:
        parsed = Decimal(str(value).strip().replace(",", "").lstrip("¥￥"))
    except (InvalidOperation, ValueError):
        return None
    if not parsed.is_finite():
        return None
    return float(parsed)


def _first(fields: dict[str, Any], names: tuple[str, ...]) -> Any:
    for name in names:
        if name in fields:
            return fields.get(name)
    return None


def validate_period(start: str, end: str) -> tuple[str, str]:
    """校验统计区间（YYYY-MM-DD，可都为空）；返回去空白后的起止。"""
    start = (start or "").strip()
    end = (end or "").strip()
    parsed: list[date | None] = []
    for value, label in ((start, "开始日期"), (end, "结束日期")):
        if not value:
            parsed.append(None)
            continue
        try:
            parsed.append(datetime.strptime(value, "%Y-%m-%d").date())
        except ValueError:
            raise BadRequest(f"{label}格式应为 YYYY-MM-DD") from None
    if parsed[0] and parsed[1] and parsed[0] > parsed[1]:
        raise BadRequest("开始日期不能晚于结束日期")
    return start, end


def period_display(start: str, end: str) -> str:
    if start and end:
        return f"{start} ~ {end}"
    if start:
        return f"{start} 起"
    if end:
        return f"截至 {end}"
    return ""


def normalize_detail_link(value: Any, vid: str) -> str:
    """校验并规范化柚柚兔素材详情链接；不合法返回空串（与 tang youyou.detail 同口径）。"""
    if not isinstance(value, str) or not _VID_RE.fullmatch(vid):
        return ""
    try:
        parts = urlsplit(value.strip())
    except ValueError:
        return ""
    if (
        parts.scheme != "https"
        or parts.path != "/videoDetails"
        or parse_qs(parts.query, keep_blank_values=True).get("key") != [vid]
        or parts.username is not None
        or parts.password is not None
    ):
        return ""
    host = parts.netloc.lower()
    if not TENANT_RE.fullmatch(host):
        return ""
    return "https://" + host + "/videoDetails?key=" + vid


def _norm_title(value: str) -> str:
    return _TITLE_PUNCT.sub("", (value or "").lower())[:120]


# ---------------------------------------------------------------- excel parse / template
def parse_excel_workbook(
    data: bytes, include_unspent: bool
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """解析柚柚兔导出表。规则与 tang batch.parse 对齐：

    - 表头别名、缺表头的表跳过；至少一张表命中表头才算有效；
    - 消耗无法识别直接报错（带表名与行号）；消耗 <= 0 且未勾选 include_unspent 标「无正消耗」；
    - 视频 id 必须是 1–20 位数字，且与详情链接 key 一致、站点为 *.douyoyo.com；
    - 整表只允许一个站点；每批最多 12000 行、160 列，zip 与未压缩体积有上限；
    - 返回全部行 rows 与按视频去重的有效行 items（同一视频只取第一条有效行）。
    """
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            infos = archive.infolist()
            if (
                len(infos) > EXCEL_MAX_ZIP_ENTRIES
                or sum(item.file_size for item in infos) > EXCEL_MAX_UNCOMPRESSED
            ):
                raise BadRequest("工作簿过大，请拆分导出")
    except zipfile.BadZipFile:
        raise BadRequest("文件不是有效的 .xlsx 工作簿") from None

    try:
        workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True, keep_links=False)
    except (InvalidFileException, zipfile.BadZipFile, KeyError, OSError, ParseError, ValueError):
        raise BadRequest("文件不是有效的 .xlsx 工作簿") from None

    rows: list[dict[str, Any]] = []
    items: dict[str, dict[str, Any]] = {}
    sites: set[str] = set()
    matched = False
    try:
        for ws in workbook:
            if (ws.max_row or 0) > EXCEL_MAX_ROWS + 1 or (ws.max_column or 0) > EXCEL_MAX_COLS:
                raise BadRequest("表格范围过大，请拆分导出")
            it = iter(ws.values)
            raw_headers = list(next(it, ()))
            headers: list[str] = []
            for raw in raw_headers:
                if not isinstance(raw, str):
                    headers.append("")
                    continue
                normalized = raw.strip().replace("(", "（").replace(")", "）")
                headers.append(HEADER_ALIASES.get(normalized, normalized))
            if "消耗" not in headers:
                for alias in ("总消耗", "整体消耗"):
                    if alias in headers:
                        headers[headers.index(alias)] = "消耗"
                        break
            if not {"视频id", LINK_HEADER}.issubset(headers) or (
                "消耗" not in headers and not include_unspent
            ):
                continue
            matched = True
            if (
                len(headers) > EXCEL_MAX_COLS
                or len(headers) != len(set(headers))
                or not all(headers)
            ):
                raise BadRequest("表头为空或重复")
            for n, values in enumerate(it, 2):
                if all(value is None or value == "" for value in values):
                    continue
                if len(rows) >= EXCEL_MAX_ROWS:
                    raise BadRequest("每批最多 12000 行")
                fields = {key: _iso(value) for key, value in zip(headers, values, strict=False)}
                raw_vid = fields.get("视频id")
                if isinstance(raw_vid, float) and raw_vid.is_integer():
                    vid = str(int(raw_vid))
                elif isinstance(raw_vid, int):
                    vid = str(raw_vid)
                else:
                    vid = str(raw_vid or "").strip()
                if vid.endswith(".0"):
                    vid = vid[:-2]
                raw_cost = fields.get("消耗")
                try:
                    if raw_cost in (None, "", "-", "—"):
                        cost = Decimal(0)
                    else:
                        cost = Decimal(str(raw_cost).strip().replace(",", ""))
                    if not cost.is_finite():
                        raise ValueError
                except (InvalidOperation, ValueError):
                    raise BadRequest(f"「{ws.title}」第 {n} 行的消耗无法识别") from None
                page = normalize_detail_link(fields.get(LINK_HEADER), vid)
                if page:
                    fields[LINK_HEADER] = page
                    sites.add(page.split("/videoDetails")[0])
                    if len(sites) > 1:
                        raise BadRequest("表中有多个柚柚兔站点，请按公司分别导入")
                reason = ""
                if cost <= 0 and not include_unspent:
                    reason = "无正消耗"
                elif not _VID_RE.fullmatch(vid) or not page:
                    reason = "视频 ID 与详情链接不匹配"
                row = {
                    "video_id": vid,
                    "source_sheet": str(ws.title)[:80],
                    "source_row": n,
                    "fields": fields,
                    "excluded": reason,
                }
                rows.append(row)
                if not reason:
                    items.setdefault(vid, row)
        if not matched:
            raise BadRequest(
                "请检查首行的「视频id」「柚柚兔素材链接（详情页链接）」和「消耗」列；"
                "没有消耗列时请勾选「也采集未投放素材」"
            )
    finally:
        workbook.close()
    if not rows:
        raise BadRequest("表格里没有可读取的数据行")
    return rows, items


def excel_metrics(fields: dict[str, Any]) -> dict[str, Any]:
    """从 Excel 原行抽归一化指标（支付口径；缺列记为 None）。"""
    cost = _num(fields.get("消耗"))
    pay = _num(_first(fields, EXCEL_METRIC_COLUMNS["pay"]))
    return {
        "cost": cost,
        "pay": pay,
        "orders": _num(_first(fields, EXCEL_METRIC_COLUMNS["orders"])),
        "roi": round(pay / cost, 6) if pay is not None and cost and cost > 0 else None,
        "shows": _num(_first(fields, EXCEL_METRIC_COLUMNS["shows"])),
        "clicks": _num(_first(fields, EXCEL_METRIC_COLUMNS["clicks"])),
    }


def yyt_metrics(row: Mapping[str, Any]) -> dict[str, Any]:
    """把 yyt 素材行（camelCase 字段字典）归一化为与 Excel 同一套指标键（支付口径）。"""
    return {
        "cost": row.get("statCost"),
        "pay": row.get("payOrderAmount"),
        "orders": row.get("payOrderCount"),
        "roi": row.get("roi"),
        "shows": row.get("showCount"),
        "clicks": row.get("clickCount"),
        "click_rate": row.get("clickRate"),
        "converts": row.get("convertCount"),
        "convert_rate": row.get("convertRate"),
        "convert_cost": row.get("convertCost"),
        "pay_order_cost": row.get("payOrderCost"),
        "play": row.get("totalPlay"),
        "play_over_rate": row.get("playOverRate"),
        "likes": row.get("likeCount"),
        "comments": row.get("commentCount"),
    }


def build_template_xlsx() -> bytes:
    """可下载的柚柚兔投放数据导入模板：一张表头 + 一张填写说明（含净成交 ROI 暂缓说明）。"""
    wb = Workbook()
    ws = wb.active
    ws.title = "投放数据"
    headers = ["视频id", LINK_HEADER, "消耗", "视频名称"]
    ws.append(headers)
    header_fill = PatternFill("solid", fgColor="E7EEF4")
    for col, width in zip("ABCD", (24, 78, 12, 36), strict=True):
        cell = ws[f"{col}1"]
        cell.font = Font(bold=True)
        cell.fill = header_fill
        cell.alignment = Alignment(vertical="center")
        ws.column_dimensions[col].width = width
    ws.freeze_panes = "A2"

    notes = wb.create_sheet("填写说明")
    notes.column_dimensions["A"].width = 118
    rows: list[str] = [
        "柚柚兔投放数据导入模板 · 填写说明",
        "",
        "1. 「投放数据」表首行不要改名、不要删列；从第 2 行开始逐行填写。",
        "2. 必填列：视频id（1–20 位数字）；柚柚兔素材链接（详情页链接）必须是 "
        "https://<客户站点>.douyoyo.com/videoDetails?key=视频id，key 与视频id 一致；"
        "消耗填数字（元）。",
        "3. 可选列：视频名称；另支持可选指标列「成交金额 / 整体成交金额 / 支付金额」"
        "「成交订单数 / 整体成交订单数」「展示次数 / 整体展示次数」"
        "「点击次数 / 整体点击次数」，用于支付口径计算。",
        "4. 一个工作簿可以有多张表，但只有带齐「视频id + 柚柚兔素材链接（详情页链接）+ 消耗」"
        "表头的表会被读取；整表只允许一个柚柚兔站点。",
        "5. 同一视频可以有多行（不同计划 / 日期），都会保留为多条观察行，不会相加；"
        "按视频去重只影响后续任务条数。",
        "6. 默认只导入消耗 > 0 的行；零消耗 / 空消耗的行会记为「无正消耗」不参与统计。"
        "导入时勾选「也采集未投放素材」可一并保留。",
        "7. 视频id 与链接不匹配的行记为「视频 ID 与详情链接不匹配」，仍保留原行供核对。",
        "8. 限制：每批最多 12000 行、每表 160 列；文件不超过 8 MiB；"
        "消耗无法识别的行会直接报错（含表名与行号）。",
        "9. 统计区间在导入时填写（开始 / 结束日期 YYYY-MM-DD，可留空），同一批共用。",
        "",
        "示例（仅供参考，不要直接导入）：",
        "视频id：7123456789012345678    柚柚兔素材链接（详情页链接）："
        "https://example.douyoyo.com/videoDetails?key=7123456789012345678    "
        "消耗：128.50    视频名称：示例视频",
        "",
        "指标口径说明：",
        "· 本期只支持支付口径：支付 ROI = 成交金额 ÷ 消耗（仅当消耗 > 0 且成交金额存在）。",
        "· 净成交 ROI 本期暂缓：柚柚兔素材接口目前只返回支付口径，没有净成交金额字段，不臆造数据；",
        "  计划在 Phase 3 表现分析看板接入前评估数据源（yyt 接口或 Excel 增加净成交金额列）"
        "后再启用。详见导入接口同级的 methodology 接口。",
    ]
    for index, text in enumerate(rows, 1):
        cell = notes.cell(row=index, column=1, value=text)
        cell.alignment = Alignment(wrap_text=True, vertical="top")
        if index == 1:
            cell.font = Font(bold=True, size=12)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_methodology() -> TeardownMetricMethodologyOut:
    return TeardownMetricMethodologyOut(
        version="2026-12-24",
        sources=[dict(item) for item in SOURCE_OPTIONS],
        metrics=[TeardownMetricDefinitionOut(**item) for item in METRIC_DEFINITIONS],
        deferred=[TeardownDeferredMetricOut(**item) for item in DEFERRED_METRICS],
        notes=list(METHODOLOGY_NOTES),
    )


# ---------------------------------------------------------------- service
class TeardownMetricsService:
    """投放数据底座服务（快照、导入批次、视频匹配、手动关联）。"""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # ---- 出参组装
    @staticmethod
    def _snapshot_out(row: TeardownMetricSnapshot) -> TeardownMetricSnapshotOut:
        return TeardownMetricSnapshotOut(
            id=row.id,
            source=row.source,
            video_id=row.video_id,
            title=row.title or "",
            period_start=row.period_start or "",
            period_end=row.period_end or "",
            author_type=row.author_type or 0,
            author_id=row.author_id or "",
            author_name=row.author_name or "",
            batch_id=row.batch_id or "",
            row_no=row.row_no or 0,
            source_sheet=row.source_sheet or "",
            excluded=row.excluded or "",
            contract_digest=row.contract_digest or "",
            fields=dict(row.fields or {}),
            metrics=dict(row.metrics or {}),
            fetched_at=row.fetched_at,
            created_by=row.created_by or "",
        )

    @staticmethod
    def _batch_out(row: TeardownBatch) -> TeardownBatchOut:
        return TeardownBatchOut(
            id=row.id,
            name=row.name or "",
            source=row.source or "excel",
            status=row.status or "imported",
            parent_batch_id=row.parent_batch_id or "",
            plan=dict(row.plan or {}),
            source_rows=row.source_rows or 0,
            excluded_count=row.excluded_count or 0,
            invalid_count=row.invalid_count or 0,
            item_count=row.item_count or 0,
            file_name=row.file_name or "",
            raw_key=row.raw_key or "",
            source_sha256=row.source_sha256 or "",
            contract_digest=row.contract_digest or "",
            created_by=row.created_by or "",
            created_at=row.created_at,
        )

    @staticmethod
    def _latest_period(snapshots: list[TeardownMetricSnapshot]) -> str:
        if not snapshots:
            return ""
        ordered = sorted(
            snapshots,
            key=lambda s: (
                s.period_end or "",
                s.period_start or "",
                s.fetched_at.isoformat() if s.fetched_at else "",
            ),
            reverse=True,
        )
        best = ordered[0]
        return period_display(best.period_start or "", best.period_end or "")

    # ---- 查询
    async def list_snapshots(
        self,
        *,
        video_id: str = "",
        source: str = "",
        period_start: str = "",
        period_end: str = "",
        batch_id: str = "",
        page: int = 1,
        page_size: int = 20,
    ) -> TeardownMetricSnapshotListOut:
        conditions = []
        if video_id.strip():
            conditions.append(TeardownMetricSnapshot.video_id == video_id.strip())
        if source.strip():
            conditions.append(TeardownMetricSnapshot.source == source.strip())
        if period_start.strip():
            conditions.append(TeardownMetricSnapshot.period_start == period_start.strip())
        if period_end.strip():
            conditions.append(TeardownMetricSnapshot.period_end == period_end.strip())
        if batch_id.strip():
            conditions.append(TeardownMetricSnapshot.batch_id == batch_id.strip())
        total = int(
            await self.session.scalar(
                select(func.count()).select_from(TeardownMetricSnapshot).where(*conditions)
            )
            or 0
        )
        rows = list(
            await self.session.scalars(
                select(TeardownMetricSnapshot)
                .where(*conditions)
                .order_by(
                    TeardownMetricSnapshot.fetched_at.desc(),
                    TeardownMetricSnapshot.source_sheet.asc(),
                    TeardownMetricSnapshot.row_no.asc(),
                )
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        return TeardownMetricSnapshotListOut(
            items=[self._snapshot_out(row) for row in rows],
            total=total,
            page=page,
            page_size=page_size,
        )

    @staticmethod
    def _item_stage(item: TeardownBatchItem, report_status: str) -> str:
        """条目进度桶：failed / done / running / queued / downloading / pending。"""
        state = item.state or ""
        info = item.info if isinstance(item.info, dict) else {}
        download = str(info.get("download") or "")
        if state == "failed" or report_status == "failed" or download == "failed":
            return "failed"
        if state in ("reused", "done", "succeeded") or report_status == "succeeded":
            return "done"
        if report_status == "running":
            return "running"
        if report_status == "queued" or state == "queued":
            return "queued"
        if download == "downloading":
            return "downloading"
        return "pending"

    @staticmethod
    def _match_stage(stage: str, wanted: str) -> bool:
        key = (wanted or "").strip()
        if not key or key == "all":
            return True
        if key == "processing":
            return stage in ("queued", "running", "downloading")
        return stage == key

    @staticmethod
    def _empty_summary() -> dict[str, int]:
        return {
            "total": 0,
            "pending": 0,
            "queued": 0,
            "running": 0,
            "downloading": 0,
            "done": 0,
            "failed": 0,
        }

    async def _report_statuses(self, items: list[TeardownBatchItem]) -> dict[str, str]:
        ids = [it.report_id for it in items if it.report_id]
        if not ids:
            return {}
        rows = await self.session.execute(
            select(TeardownReport.id, TeardownReport.status).where(TeardownReport.id.in_(ids))
        )
        return {str(report_id): str(status or "") for report_id, status in rows.all()}

    async def list_batches(self, q: str = "", limit: int = 100) -> list[TeardownBatchOut]:
        keyword = (q or "").strip()
        stmt = select(TeardownBatch).order_by(
            TeardownBatch.created_at.desc(), TeardownBatch.id.desc()
        )
        if keyword:
            like = f"%{keyword}%"
            stmt = stmt.where(
                or_(
                    TeardownBatch.id.ilike(like),
                    TeardownBatch.name.ilike(like),
                    TeardownBatch.file_name.ilike(like),
                )
            )
        rows = list(
            await self.session.scalars(stmt.limit(max(1, min(200, int(limit or 100)))))
        )
        items_by_batch: dict[str, list[TeardownBatchItem]] = {row.id: [] for row in rows}
        all_items: list[TeardownBatchItem] = []
        if rows:
            all_items = list(
                await self.session.scalars(
                    select(TeardownBatchItem).where(
                        TeardownBatchItem.batch_id.in_(list(items_by_batch.keys()))
                    )
                )
            )
            for item in all_items:
                items_by_batch.setdefault(item.batch_id, []).append(item)
        statuses = await self._report_statuses(all_items)
        out: list[TeardownBatchOut] = []
        for row in rows:
            summary = self._empty_summary()
            for item in items_by_batch.get(row.id, []):
                stage = self._item_stage(item, statuses.get(item.report_id or "", ""))
                summary["total"] += 1
                summary[stage] = summary.get(stage, 0) + 1
            base = self._batch_out(row)
            base.summary = summary
            base.updated_at = row.updated_at
            out.append(base)
        return out

    async def get_batch(
        self, batch_id: str, *, state: str = "", q: str = ""
    ) -> TeardownBatchDetailOut:
        batch = await self.session.get(TeardownBatch, batch_id)
        if batch is None:
            raise NotFound("批次不存在")
        items = list(
            await self.session.scalars(
                select(TeardownBatchItem)
                .where(TeardownBatchItem.batch_id == batch_id)
                .order_by(TeardownBatchItem.video_id.asc())
            )
        )
        statuses = await self._report_statuses(items)
        summary = self._empty_summary()
        keyword = (q or "").strip().lower()
        excluded_conditions = [
            TeardownMetricSnapshot.batch_id == batch_id,
            TeardownMetricSnapshot.excluded != "",
        ]
        excluded_total = int(
            await self.session.scalar(
                select(func.count()).select_from(TeardownMetricSnapshot).where(*excluded_conditions)
            )
            or 0
        )
        excluded_rows = list(
            await self.session.scalars(
                select(TeardownMetricSnapshot)
                .where(*excluded_conditions)
                .order_by(
                    TeardownMetricSnapshot.source_sheet.asc(),
                    TeardownMetricSnapshot.row_no.asc(),
                )
                .limit(200)
            )
        )
        item_outs: list[TeardownMetricBatchItemOut] = []
        for item in items:
            report_status = statuses.get(item.report_id or "", "")
            info = item.info if isinstance(item.info, dict) else {}
            download_state = str(info.get("download") or "")
            stage = self._item_stage(item, report_status)
            summary["total"] += 1
            summary[stage] = summary.get(stage, 0) + 1
            if keyword and keyword not in (item.title or "").lower() and (
                keyword not in (item.video_id or "").lower()
            ):
                continue
            if not self._match_stage(stage, state):
                continue
            record = item.record if isinstance(item.record, dict) else {}
            item_outs.append(
                TeardownMetricBatchItemOut(
                    video_id=item.video_id,
                    title=item.title or "",
                    state=item.state or "",
                    error=item.error or "",
                    source_row=int(record.get("source_row") or 0),
                    source_sheet=str(record.get("source_sheet") or ""),
                    item_id=item.item_id or "",
                    report_id=item.report_id or "",
                    report_status=report_status,
                    download_state=download_state,
                    stage=stage,
                    attempts=int(item.attempts or 0),
                    updated_at=item.updated_at,
                )
            )
        events = list(
            await self.session.scalars(
                select(TeardownBatchEvent)
                .where(TeardownBatchEvent.batch_id == batch_id)
                .order_by(TeardownBatchEvent.created_at.asc())
                .limit(200)
            )
        )
        base = self._batch_out(batch)
        base_data = base.model_dump()
        base_data["summary"] = summary
        base_data["updated_at"] = batch.updated_at
        return TeardownBatchDetailOut(
            **base_data,
            items=item_outs,
            excluded_rows=[self._snapshot_out(row) for row in excluded_rows],
            excluded_total=excluded_total,
            events=[
                TeardownBatchEventOut(
                    video_id=event.video_id or "",
                    event=event.event,
                    note=event.note or "",
                    created_at=event.created_at,
                )
                for event in events
            ],
        )

    async def item_metrics(self, item_id: str) -> TeardownItemMetricOut:
        item = await self.session.get(TeardownItem, item_id)
        if item is None:
            raise NotFound("创意视频不存在")
        video_id = (item.yyt_video_id or "").strip()
        snapshots: list[TeardownMetricSnapshot] = []
        if video_id:
            snapshots = list(
                await self.session.scalars(
                    select(TeardownMetricSnapshot)
                    .where(
                        TeardownMetricSnapshot.video_id == video_id,
                        TeardownMetricSnapshot.excluded == "",
                    )
                    .order_by(
                        TeardownMetricSnapshot.period_start.desc(),
                        TeardownMetricSnapshot.fetched_at.desc(),
                    )
                    .limit(100)
                )
            )
        return TeardownItemMetricOut(
            item_id=item.id,
            match_status=item.match_status or "",
            yyt_video_id=video_id,
            period=item.period or "",
            snapshots=[self._snapshot_out(row) for row in snapshots],
        )

    # ---- yyt 主路：按维度 + 区间拉取快照
    async def pull_yyt(
        self, actor: CurrentUser, payload: TeardownMetricPullYytIn
    ) -> TeardownMetricPullYytOut:
        start, end = validate_period(payload.start_date, payload.end_date)
        if not start or not end:
            raise BadRequest("从柚柚兔接口拉取时必须填写开始日期和结束日期")
        collected: dict[str, Mapping[str, Any]] = {}
        author_name = ""
        source = get_yyt_materials_source()
        page = 1
        while page <= YTT_MAX_PAGES:
            result = await source.get_materials(
                author_type=payload.author_type,
                author_id=payload.author_id,
                start_date=start,
                end_date=end,
                page=page,
                page_size=YTT_PAGE_SIZE,
                refresh=payload.refresh,
            )
            for row in result.rows:
                video_id = str(row.get("videoId") or "")
                if not video_id:
                    continue
                collected[video_id] = row
                if not author_name and row.get("authorName"):
                    author_name = str(row["authorName"])
            if not result.rows or page >= (result.total_pages or 1):
                break
            page += 1

        existing = list(
            await self.session.scalars(
                select(TeardownMetricSnapshot).where(
                    TeardownMetricSnapshot.source == "yyt",
                    TeardownMetricSnapshot.author_type == payload.author_type,
                    TeardownMetricSnapshot.author_id == payload.author_id,
                    TeardownMetricSnapshot.period_start == start,
                    TeardownMetricSnapshot.period_end == end,
                )
            )
        )
        by_video = {row.video_id: row for row in existing}
        created = updated = removed = 0
        now = utcnow()
        seen: set[str] = set()
        for video_id, material in collected.items():
            seen.add(video_id)
            snapshot = by_video.get(video_id)
            if snapshot is None:
                snapshot = TeardownMetricSnapshot(
                    source="yyt",
                    batch_id="",
                    video_id=video_id,
                    period_start=start,
                    period_end=end,
                    author_type=payload.author_type,
                    author_id=payload.author_id,
                    row_no=0,
                    source_sheet="",
                    excluded="",
                    created_by=actor.id,
                )
                self.session.add(snapshot)
                created += 1
            else:
                updated += 1
            snapshot.title = str(material.get("fileName") or f"柚柚兔 {video_id}")[:255]
            snapshot.author_name = str(material.get("authorName") or author_name)[:80]
            snapshot.fields = dict(material)
            snapshot.metrics = yyt_metrics(material)
            snapshot.contract_digest = snapshot_contract_digest(
                "yyt", snapshot.fields, snapshot.metrics
            )
            snapshot.fetched_at = now
        for snapshot in existing:
            if snapshot.video_id not in seen:
                await self.session.delete(snapshot)
                removed += 1
        await self.session.commit()
        match = await self.match_items()
        return TeardownMetricPullYytOut(
            pulled=len(collected),
            created=created,
            updated=updated,
            removed=removed,
            author_type=payload.author_type,
            author_id=payload.author_id,
            author_name=author_name[:80],
            period_start=start,
            period_end=end,
            matched=match.matched,
            manual=match.manual,
            unmatched=match.unmatched,
        )

    # ---- Excel 兜底导入
    async def import_excel(
        self,
        actor: CurrentUser,
        *,
        file_name: str,
        data: bytes,
        period_start: str = "",
        period_end: str = "",
        period_text: str = "",
        include_unspent: bool = False,
    ) -> TeardownBatchDetailOut:
        if not data:
            raise BadRequest("上传内容为空，请选择 Excel 文件")
        if len(data) > EXCEL_MAX_BYTES:
            raise BadRequest("Excel 文件超过 8MB 上限，请拆分导出")
        start, end = validate_period(period_start, period_end)
        display = (period_text or "").strip()[:80] or period_display(start, end)
        file_name = (file_name or "").strip()[:255] or "投放数据.xlsx"
        source_sha = hashlib.sha256(data).hexdigest()
        plan = {
            "periodStart": start,
            "periodEnd": end,
            "period": display,
            "includeUnspent": bool(include_unspent),
            "source": "excel",
        }
        digest_input = json.dumps(
            {"user": actor.id, "sha256": source_sha, "plan": plan},
            ensure_ascii=False,
            sort_keys=True,
        )
        batch_id = hashlib.sha256(digest_input.encode("utf-8")).hexdigest()[:32]
        existing = await self.session.get(TeardownBatch, batch_id)
        if existing is not None:
            return await self.get_batch(batch_id)

        rows, items = parse_excel_workbook(data, include_unspent)
        excluded_count = sum(1 for row in rows if row["excluded"] == "无正消耗")
        invalid_count = sum(1 for row in rows if row["excluded"] not in ("", "无正消耗"))
        raw_key = f"teardown/metric-imports/{batch_id}/source.xlsx"
        await get_storage().put(raw_key, data, content_type=EXCEL_CONTENT_TYPE)
        batch = TeardownBatch(
            id=batch_id,
            name=file_name[:180],
            source="excel",
            status="pending",
            created_by=actor.id,
            plan=plan,
            source_rows=len(rows),
            excluded_count=excluded_count,
            invalid_count=invalid_count,
            item_count=len(items),
            source_sha256=source_sha,
            raw_key=raw_key,
            file_name=file_name,
            contract_digest=batch_contract_digest(plan),
        )
        self.session.add(batch)
        self.session.add(
            TeardownBatchEvent(
                batch_id=batch_id,
                video_id="",
                event="import_excel",
                note=f"导入 {len(rows)} 行，有效视频 {len(items)} 条",
                created_by=actor.id,
            )
        )
        now = utcnow()
        for row in rows:
            fields = row["fields"]
            title = str(fields.get("视频名称") or "").strip() or (
                f"柚柚兔 {row['video_id']}" if row["video_id"] else ""
            )
            metrics_value = excel_metrics(fields)
            self.session.add(
                TeardownMetricSnapshot(
                    source="excel",
                    batch_id=batch_id,
                    video_id=row["video_id"][:100],
                    title=title[:255],
                    period_start=start,
                    period_end=end,
                    author_type=0,
                    author_id="",
                    author_name="",
                    row_no=int(row["source_row"]),
                    source_sheet=row["source_sheet"],
                    excluded=row["excluded"],
                    contract_digest=snapshot_contract_digest("excel", fields, metrics_value),
                    fields=fields,
                    metrics=metrics_value,
                    fetched_at=now,
                    created_by=actor.id,
                )
            )
        for video_id, row in items.items():
            fields = row["fields"]
            title = str(fields.get("视频名称") or "").strip() or f"柚柚兔 {video_id}"
            self.session.add(
                TeardownBatchItem(
                    batch_id=batch_id,
                    video_id=video_id[:100],
                    title=title[:255],
                    state="pending",
                    record={
                        "video_id": video_id,
                        "source_sheet": row["source_sheet"],
                        "source_row": row["source_row"],
                        "fields": fields,
                        "excluded": "",
                    },
                )
            )
        await self.session.commit()
        await self.match_items()
        return await self.get_batch(batch_id)

    # ---- 视频匹配
    async def match_items(self) -> TeardownMetricMatchOut:
        """把创意条目和投放快照对起来：

        1. 手动关联（match_status == manual）保持不动；
        2. 自动匹配：先比视频编号（source_meta 里的 videoId / awemeId / materialId 等
           与快照 video_id），
           再退到规范化标题完全相等且唯一；
        3. 其余记 unmatched，清空自动带出的 yyt_video_id / period。
        命中后把 item.period 设为最新匹配快照的统计区间（展示文本）。
        """
        snapshots = list(
            await self.session.scalars(
                select(TeardownMetricSnapshot).where(TeardownMetricSnapshot.excluded == "")
            )
        )
        by_video: dict[str, list[TeardownMetricSnapshot]] = {}
        title_videos: dict[str, set[str]] = {}
        for snap in snapshots:
            by_video.setdefault(snap.video_id, []).append(snap)
            normalized = _norm_title(snap.title)
            if len(normalized) >= 4:
                title_videos.setdefault(normalized, set()).add(snap.video_id)
        items = list(await self.session.scalars(select(TeardownItem)))
        matched = manual = unmatched = 0
        feature_sync: dict[str, str] = {}
        id_keys = ("videoId", "video_id", "awemeId", "aweme_id", "materialId", "material_id")
        for item in items:
            if item.match_status == "manual" and item.yyt_video_id:
                manual += 1
                continue
            meta = item.source_meta if isinstance(item.source_meta, dict) else {}
            candidates = [str(meta[key]).strip() for key in id_keys if meta.get(key)]
            target = next((cand for cand in candidates if cand in by_video), "")
            if not target:
                normalized = _norm_title(item.title)
                hits = title_videos.get(normalized) if normalized else None
                if hits and len(hits) == 1:
                    target = next(iter(hits))
            if target:
                new_video_id = target[:100]
                if item.yyt_video_id != new_video_id:
                    feature_sync[item.id] = new_video_id
                item.yyt_video_id = new_video_id
                item.match_status = "matched"
                item.period = self._latest_period(by_video.get(target, []))[:80]
                matched += 1
            else:
                if item.yyt_video_id:
                    feature_sync[item.id] = ""
                item.yyt_video_id = ""
                item.match_status = "unmatched"
                item.period = ""
                unmatched += 1
        if feature_sync:
            await sync_item_feature_video_ids(self.session, feature_sync)
        await self.session.commit()
        return TeardownMetricMatchOut(
            total=len(items), matched=matched, manual=manual, unmatched=unmatched
        )

    async def link_item(
        self, actor: CurrentUser, item_id: str, payload: TeardownMetricLinkIn | None
    ) -> TeardownItemMetricOut:
        """手动关联 / 取消关联（payload 为空 = 取消关联并重新自动匹配）。"""
        item = await self.session.get(TeardownItem, item_id)
        if item is None:
            raise NotFound("创意视频不存在")
        if payload is not None:
            video_id = payload.video_id.strip()
            snapshots = list(
                await self.session.scalars(
                    select(TeardownMetricSnapshot)
                    .where(
                        TeardownMetricSnapshot.video_id == video_id,
                        TeardownMetricSnapshot.excluded == "",
                    )
                    .order_by(
                        TeardownMetricSnapshot.period_end.desc(),
                        TeardownMetricSnapshot.period_start.desc(),
                        TeardownMetricSnapshot.fetched_at.desc(),
                    )
                    .limit(50)
                )
            )
            if not snapshots:
                raise NotFound("投放数据里没有这个视频编号")
            item.yyt_video_id = video_id[:100]
            item.match_status = "manual"
            item.period = self._latest_period(snapshots)[:80]
            await sync_item_feature_video_ids(self.session, {item.id: item.yyt_video_id})
            await self.session.commit()
        else:
            item.yyt_video_id = ""
            item.match_status = ""
            item.period = ""
            await sync_item_feature_video_ids(self.session, {item.id: ""})
            await self.session.commit()
            await self.match_items()
        return await self.item_metrics(item_id)

    # ---- 口径
    @staticmethod
    def methodology() -> TeardownMetricMethodologyOut:
        return build_methodology()

    @staticmethod
    def template_xlsx() -> bytes:
        return build_template_xlsx()
