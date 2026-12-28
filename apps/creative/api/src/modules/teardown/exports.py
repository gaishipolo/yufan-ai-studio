"""Phase 5.5 导出：单报告 / 批次四表工作簿（xlsx）与批次 JSONL 台账。

四张工作表：原表与出处 / 详情与创意指标 / 镜头与口播 / 规则与解读。
导出文件写入对象存储并登记到 teardown_exports。
"""

from __future__ import annotations

import hashlib
import io
import json
import uuid
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.context import CurrentUser
from core.exceptions import BadRequest, NotFound
from infra import get_storage
from modules.teardown.models import (
    TeardownBatch,
    TeardownBatchItem,
    TeardownCompetitor,
    TeardownExport,
    TeardownItem,
    TeardownMetricSnapshot,
    TeardownProduct,
    TeardownReport,
)

XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
JSONL_MEDIA_TYPE = "application/x-ndjson"
SHEET_NAMES = ("原表与出处", "详情与创意指标", "镜头与口播", "规则与解读")


def _iso(value: Any) -> str:
    return value.isoformat() if value is not None and hasattr(value, "isoformat") else ""


def _json_text(value: Any) -> str:
    if value in (None, "", [], {}):
        return ""
    return json.dumps(value, ensure_ascii=False, default=str)


def _joined_lines(pairs: list[tuple[str, Any]]) -> str:
    lines: list[str] = []
    for label, value in pairs:
        if value in (None, "", [], {}):
            continue
        text = _json_text(value) if isinstance(value, (list, dict)) else str(value)
        lines.append(f"{label}: {text}")
    return "\n".join(lines)


def _safe_filename(name: str, fallback: str) -> str:
    cleaned = "".join(ch for ch in (name or "") if ch not in '\\/:*?"<>|\r\n\t').strip()
    return (cleaned or fallback)[:120]


def _add_sheet(workbook: Workbook, title: str, headers: list[str], rows: list[list[Any]]) -> None:
    ws = workbook.create_sheet(title=title)
    ws.append(headers)
    bold = Font(bold=True)
    for cell in ws[1]:
        cell.font = bold
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    for row in rows:
        values = ["" if cell is None else cell for cell in row]
        ws.append(values)
        # 标题 / 台词 / 画面文字都是用户可控文本：以 `=` 开头时 openpyxl 会按公式
        # 写入（data_type='f'），Excel 打开即执行。强制字符串单元格按文本类型落盘；
        # 数值仍保持数值（2026-12-27 审查 P2-11）。
        for cell, value in zip(ws[ws.max_row], values, strict=False):
            if isinstance(value, str):
                cell.data_type = "s"
    widths = []
    for idx in range(1, len(headers) + 1):
        longest = len(str(headers[idx - 1]))
        for row in rows[:200]:
            if idx - 1 < len(row):
                for line in str(row[idx - 1] or "").splitlines() or [""]:
                    longest = max(longest, min(len(line), 60))
        widths.append(max(10, min(48, longest + 2)))
    for idx, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(idx)].width = width
    for row_cells in ws.iter_rows(min_row=2):
        for cell in row_cells:
            cell.alignment = Alignment(vertical="top", wrap_text=True)


def _workbook_bytes(workbook: Workbook) -> bytes:
    buf = io.BytesIO()
    workbook.save(buf)
    return buf.getvalue()


async def _object_sha256(key: str) -> str:
    if not key:
        return ""
    digest = hashlib.sha256()
    try:
        async for chunk in get_storage().iter_chunks(key, chunk_size=1024 * 1024):
            digest.update(chunk)
    except Exception:  # noqa: BLE001 - 对象缺失时不阻断导出
        return ""
    return digest.hexdigest()


def _item_media_sha(item: TeardownItem | None) -> str:
    if item is None:
        return ""
    meta = item.source_meta if isinstance(item.source_meta, dict) else {}
    for key in ("contentSha256", "sha256", "sourceSha256"):
        value = str(meta.get(key) or "").strip()
        if value:
            return value
    return ""


def _rank_snapshot(snap: TeardownMetricSnapshot) -> tuple[str, str, str, int, str]:
    return (
        snap.period_end or "",
        snap.period_start or "",
        _iso(snap.fetched_at),
        int(snap.row_no or 0),
        snap.id,
    )


def _fields_text(fields: Any) -> str:
    if not isinstance(fields, dict):
        return ""
    return "\n".join(f"{k}: {v}" for k, v in fields.items() if v not in (None, ""))


def _report_fields_text(result: dict[str, Any]) -> str:
    pairs: list[tuple[str, Any]] = []
    for field in result.get("video_fields") or []:
        if isinstance(field, dict):
            label = str(field.get("label") or field.get("key") or "")
            pairs.append((label, field.get("value")))
    return _joined_lines(pairs)


def _report_tags_text(result: dict[str, Any]) -> str:
    lines: list[str] = []
    for group in result.get("video_tags") or []:
        if not isinstance(group, dict):
            continue
        names = [
            str(t.get("name") or "")
            for t in group.get("tags") or []
            if isinstance(t, dict) and t.get("name")
        ]
        if names:
            lines.append(
                f"{group.get('group_id') or group.get('name') or '标签'}: {'、'.join(names)}"
            )
    return "\n".join(lines)


def _segments_text(result: dict[str, Any]) -> str:
    segments = [s for s in (result.get("structure_segments") or []) if isinstance(s, dict)]
    segments.sort(key=lambda s: int(s.get("index") or 0))
    return " → ".join(
        f"{s.get('label') or '未命名'}"
        f"({float(s.get('start_sec') or 0):.1f}-{float(s.get('end_sec') or 0):.1f}s)"
        for s in segments
    )


def _shot_pairs(shot: dict[str, Any], template: dict[str, Any]) -> str:
    raw_fields = shot.get("fields")
    fields = raw_fields if isinstance(raw_fields, dict) else {}
    labels = {
        str(f.get("key")): str(f.get("label") or f.get("key"))
        for f in (template.get("shot_fields") or [])
        if isinstance(f, dict)
    }
    for key in fields:
        labels.setdefault(key, key)
    return _joined_lines([(str(labels.get(key, key)), value) for key, value in fields.items()])


def _template_fields_text(items: Any) -> str:
    pairs: list[tuple[str, Any]] = []
    for field in items or []:
        if not isinstance(field, dict):
            continue
        label = str(field.get("label") or field.get("key") or "")
        bits = [str(field.get("key") or ""), str(field.get("type") or "")]
        instruction = str(field.get("instruction") or "").strip()
        if instruction:
            bits.append(instruction)
        pairs.append((label, " / ".join(b for b in bits if b)))
    return _joined_lines(pairs)


class TeardownExportService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def _register(
        self,
        actor: CurrentUser,
        *,
        kind: str,
        ref_id: str,
        file_name: str,
        data: bytes,
        row_count: int,
        content_type: str,
    ) -> str:
        export_id = uuid.uuid4().hex
        ext = "xlsx" if kind.endswith("_xlsx") else "jsonl"
        key = f"teardown/exports/{kind}/{ref_id}/{export_id}.{ext}"
        await get_storage().put(key, data, content_type=content_type)
        self.session.add(
            TeardownExport(
                id=export_id,
                kind=kind,
                ref_id=ref_id,
                file_name=file_name[:255],
                storage_key=key,
                sha256=hashlib.sha256(data).hexdigest(),
                size_bytes=len(data),
                row_count=row_count,
                created_by=actor.id,
            )
        )
        await self.session.commit()
        return key

    async def _name_maps(self) -> tuple[dict[str, str], dict[str, str]]:
        products = {p.id: p.name for p in await self.session.scalars(select(TeardownProduct))}
        competitors = {c.id: c.name for c in await self.session.scalars(select(TeardownCompetitor))}
        return products, competitors

    async def _latest_snapshot_map(self) -> dict[str, TeardownMetricSnapshot]:
        snaps = list(
            await self.session.scalars(
                select(TeardownMetricSnapshot).where(TeardownMetricSnapshot.excluded == "")
            )
        )
        best: dict[str, TeardownMetricSnapshot] = {}
        for snap in snaps:
            prev = best.get(snap.video_id)
            if prev is None or _rank_snapshot(snap) > _rank_snapshot(prev):
                best[snap.video_id] = snap
        return best

    @staticmethod
    def _snapshot_observation(snap: TeardownMetricSnapshot | None) -> str:
        if snap is None:
            return ""
        return _json_text(
            {
                "source": snap.source,
                "videoId": snap.video_id,
                "period": [snap.period_start, snap.period_end],
                "metrics": snap.metrics or {},
                "fields": snap.fields or {},
                "excluded": snap.excluded or "",
            }
        )

    @staticmethod
    def _metric_cells(item: TeardownItem | None, snap: TeardownMetricSnapshot | None) -> list[Any]:
        raw_metrics = snap.metrics if snap is not None else None
        metrics = raw_metrics if isinstance(raw_metrics, dict) else {}
        cost = metrics.get("cost")
        pay = metrics.get("pay")
        roi: Any = ""
        try:
            cost_num = float(cost) if cost is not None and str(cost) != "" else None
            pay_num = float(pay) if pay is not None and str(pay) != "" else None
        except (TypeError, ValueError):
            cost_num = pay_num = None
        if cost_num is not None and cost_num > 0 and pay_num is not None:
            roi = round(pay_num / cost_num, 4)
        period = ""
        if snap is not None:
            period = f"{snap.period_start or ''}~{snap.period_end or ''}".strip("~")
        if not period and item is not None:
            period = item.period or ""
        return [
            period,
            cost_num if cost_num is not None else "",
            pay_num if pay_num is not None else "",
            roi,
            snap.source if snap else "",
            snap.id if snap else "",
        ]

    def _build_sheets(
        self,
        *,
        contexts: list[dict[str, Any]],
        snapshots: list[TeardownMetricSnapshot],
        batches: dict[str, TeardownBatch],
        product_names: dict[str, str],
        competitor_names: dict[str, str],
        latest_snapshots: dict[str, TeardownMetricSnapshot],
        media_sha: dict[str, str],
    ) -> Workbook:
        workbook = Workbook()
        workbook.remove(workbook.active)

        # 1) 原表与出处
        source_rows: list[list[Any]] = []
        if snapshots:
            for snap in snapshots:
                batch = batches.get(snap.batch_id or "")
                source_rows.append(
                    [
                        snap.video_id,
                        snap.title,
                        snap.batch_id,
                        batch.name if batch else "",
                        snap.source_sheet,
                        snap.row_no,
                        snap.period_start,
                        snap.period_end,
                        "排除" if snap.excluded else "有效",
                        snap.excluded,
                        _fields_text(snap.fields),
                        _json_text(snap.metrics),
                        batch.raw_key if batch else "",
                        batch.source_sha256 if batch else "",
                    ]
                )
        if not source_rows:
            for ctx in contexts:
                item = ctx["item"]
                report = ctx["report"]
                if item is None and report is None:
                    continue
                matched_snap = (
                    latest_snapshots.get((item.yyt_video_id or "").strip()) if item else None
                )
                meta = (
                    item.source_meta
                    if item is not None and isinstance(item.source_meta, dict)
                    else {}
                )
                batch = ctx.get("batch")
                source_rows.append(
                    [
                        (item.yyt_video_id if item else "") or str(meta.get("videoId") or ""),
                        item.title if item else "",
                        batch.id if batch else "",
                        batch.name if batch else "",
                        "来源信息",
                        0,
                        "",
                        item.period if item else "",
                        "有效" if matched_snap is not None else "无投放观察",
                        "",
                        _fields_text(meta),
                        self._snapshot_observation(matched_snap),
                        batch.raw_key if batch else "",
                        batch.source_sha256 if batch else "",
                    ]
                )
        _add_sheet(
            workbook,
            SHEET_NAMES[0],
            [
                "视频ID",
                "标题",
                "投放批次ID",
                "投放批次",
                "原表工作表",
                "原表行号",
                "区间起",
                "区间止",
                "观察状态",
                "排除原因",
                "原始字段",
                "来源观察",
                "归档原表路径",
                "原表sha256",
            ],
            source_rows,
        )

        # 2) 详情与创意指标
        detail_rows: list[list[Any]] = []
        for ctx in contexts:
            item = ctx["item"]
            report = ctx["report"]
            if item is None:
                continue
            result = report.result if report is not None and isinstance(report.result, dict) else {}
            matched_snap = latest_snapshots.get((item.yyt_video_id or "").strip())
            product_name = product_names.get(item.product_id or "", "")
            if item.ownership_kind == "self":
                owner_label = "我方"
                comp_name = "我方"
            elif item.ownership_kind == "competitor":
                owner_label = "竞品"
                comp_name = competitor_names.get(item.competitor_id or "", "未归属")
            else:
                owner_label = "未归属"
                comp_name = "未归属"
            metric_cells = self._metric_cells(item, matched_snap)
            item_meta = item.source_meta if isinstance(item.source_meta, dict) else {}
            video_id = item.yyt_video_id or str(item_meta.get("videoId") or "")
            detail_rows.append(
                [
                    video_id,
                    item.id,
                    item.title,
                    item.source_label or item.origin,
                    item.source_url,
                    product_name,
                    owner_label,
                    comp_name,
                    round(float(item.duration_sec or 0), 2),
                    report.status if report is not None else "未拆解",
                    report.id if report is not None else "",
                    (report.template_name if report is not None else "") or "",
                    *metric_cells,
                    _report_fields_text(result),
                    _report_tags_text(result),
                    _segments_text(result),
                    item.storage_key,
                    item.playback_key,
                    media_sha.get(item.id, ""),
                    str(result.get("transcript_language") or item.language or ""),
                    "是" if result.get("translated") or item.translated else "否",
                    _json_text(result.get("manual_edits")) if isinstance(result, dict) else "",
                ]
            )
        _add_sheet(
            workbook,
            SHEET_NAMES[1],
            [
                "视频ID",
                "条目ID",
                "标题",
                "来源",
                "来源地址",
                "产品",
                "归属",
                "竞品",
                "时长(秒)",
                "报告状态",
                "报告ID",
                "规则名",
                "投放区间",
                "消耗",
                "成交额",
                "ROI",
                "投放来源",
                "投放快照ID",
                "整条字段",
                "整条标签",
                "结构段落",
                "原片路径",
                "播放副本路径",
                "原片sha256",
                "字幕语言",
                "已翻译",
                "人工修订",
            ],
            detail_rows,
        )

        # 3) 镜头与口播
        shot_rows: list[list[Any]] = []
        for ctx in contexts:
            item = ctx["item"]
            report = ctx["report"]
            if item is None or report is None or not isinstance(report.result, dict):
                continue
            result = report.result
            template = (
                report.template_snapshot if isinstance(report.template_snapshot, dict) else {}
            )
            segments = {
                int(s.get("index") or 0): str(s.get("label") or "")
                for s in (result.get("structure_segments") or [])
                if isinstance(s, dict)
            }
            for shot in result.get("shots") or []:
                if not isinstance(shot, dict):
                    continue
                tags = [
                    str(t.get("name") or "")
                    for t in shot.get("function_tags") or []
                    if isinstance(t, dict) and t.get("name")
                ]
                on_screen = shot.get("on_screen_text") or []
                elements = shot.get("elements") if isinstance(shot.get("elements"), dict) else {}
                shot_rows.append(
                    [
                        item.yyt_video_id or "",
                        item.id,
                        report.id,
                        shot.get("index", ""),
                        segments.get(int(shot.get("segment_index") or 0), ""),
                        round(float(shot.get("start_sec") or 0), 2),
                        round(float(shot.get("end_sec") or 0), 2),
                        str(shot.get("transcript_zh") or ""),
                        str(shot.get("transcript_original") or ""),
                        " / ".join(str(x) for x in on_screen)
                        if isinstance(on_screen, list)
                        else str(on_screen or ""),
                        str(shot.get("proven_selling_points") or ""),
                        "、".join(tags),
                        _json_text(elements),
                        _shot_pairs(shot, template),
                    ]
                )
        _add_sheet(
            workbook,
            SHEET_NAMES[2],
            [
                "视频ID",
                "条目ID",
                "报告ID",
                "镜号",
                "所属段落",
                "开始(秒)",
                "结束(秒)",
                "中文台词",
                "原台词",
                "画面文字",
                "卖点举证",
                "镜头功能标签",
                "结构化元素",
                "镜头字段",
            ],
            shot_rows,
        )

        # 4) 规则与解读
        rule_rows: list[list[Any]] = []
        for ctx in contexts:
            item = ctx["item"]
            report = ctx["report"]
            if report is None:
                continue
            template = (
                report.template_snapshot if isinstance(report.template_snapshot, dict) else {}
            )
            result = report.result if isinstance(report.result, dict) else {}
            warnings = result.get("warnings") or report.warnings or []
            rule_rows.append(
                [
                    item.yyt_video_id if item is not None else "",
                    item.id if item is not None else "",
                    report.id,
                    report.template_id,
                    report.template_name or str(template.get("name") or ""),
                    report.template_revision,
                    report.template_digest or "",
                    str(template.get("analysis_guidance") or ""),
                    str(template.get("structure_instruction") or ""),
                    _template_fields_text(template.get("shot_fields")),
                    _template_fields_text(template.get("video_fields")),
                    _json_text(template.get("video_tag_group_ids") or []),
                    str(template.get("shot_tag_group_id") or ""),
                    "\n".join(str(w) for w in warnings if w),
                    report.models or "",
                    report.error_message or "",
                    item.storage_key if item is not None else "",
                    _iso(report.finished_at or report.created_at),
                ]
            )
        _add_sheet(
            workbook,
            SHEET_NAMES[3],
            [
                "视频ID",
                "条目ID",
                "报告ID",
                "模板ID",
                "模板名",
                "模板版本",
                "规则摘要",
                "分析指导",
                "结构指导",
                "镜头字段定义",
                "整条字段定义",
                "整条标签组",
                "镜头标签组",
                "警告",
                "模型",
                "错误信息",
                "原片路径",
                "报告完成时间",
            ],
            rule_rows,
        )
        return workbook

    async def report_xlsx(self, actor: CurrentUser, report_id: str) -> tuple[bytes, str]:
        report = await self.session.get(TeardownReport, report_id)
        if report is None:
            raise NotFound("拆解报告不存在")
        if report.status != "succeeded" or not isinstance(report.result, dict):
            raise BadRequest("报告尚未完成，暂不能导出")
        item = await self.session.get(TeardownItem, report.item_id)
        if item is None:
            raise NotFound("创意视频不存在")
        batch_items = list(
            await self.session.scalars(
                select(TeardownBatchItem).where(
                    (TeardownBatchItem.report_id == report.id)
                    | (TeardownBatchItem.item_id == item.id)
                )
            )
        )
        batch_ids = list(dict.fromkeys(bi.batch_id for bi in batch_items))
        batches: dict[str, TeardownBatch] = {}
        snapshots: list[TeardownMetricSnapshot] = []
        if batch_ids:
            for b in await self.session.scalars(
                select(TeardownBatch).where(TeardownBatch.id.in_(batch_ids))
            ):
                batches[b.id] = b
            snapshots = list(
                await self.session.scalars(
                    select(TeardownMetricSnapshot)
                    .where(TeardownMetricSnapshot.batch_id.in_(batch_ids))
                    .order_by(
                        TeardownMetricSnapshot.source_sheet,
                        TeardownMetricSnapshot.row_no,
                        TeardownMetricSnapshot.video_id,
                    )
                )
            )
        product_names, competitor_names = await self._name_maps()
        latest_snapshots = await self._latest_snapshot_map()
        sha = _item_media_sha(item) or await _object_sha256(item.storage_key)
        ctx = {
            "item": item,
            "report": report,
            "batch": batches[batch_ids[0]] if batch_ids else None,
        }
        workbook = self._build_sheets(
            contexts=[ctx],
            snapshots=snapshots,
            batches=batches,
            product_names=product_names,
            competitor_names=competitor_names,
            latest_snapshots=latest_snapshots,
            media_sha={item.id: sha},
        )
        data = _workbook_bytes(workbook)
        file_name = _safe_filename(
            f"{item.title or report.id}-四表.xlsx", f"{report.id}-report.xlsx"
        )
        await self._register(
            actor,
            kind="report_xlsx",
            ref_id=report.id,
            file_name=file_name,
            data=data,
            row_count=1,
            content_type=XLSX_MEDIA_TYPE,
        )
        return data, file_name

    async def _batch_contexts(
        self, batch_id: str
    ) -> tuple[TeardownBatch, list[dict[str, Any]], list[TeardownMetricSnapshot]]:
        batch = await self.session.get(TeardownBatch, batch_id)
        if batch is None:
            raise NotFound("批次不存在")
        batch_items = list(
            await self.session.scalars(
                select(TeardownBatchItem)
                .where(TeardownBatchItem.batch_id == batch_id)
                .order_by(TeardownBatchItem.created_at, TeardownBatchItem.id)
            )
        )
        contexts: list[dict[str, Any]] = []
        for bi in batch_items:
            item = await self.session.get(TeardownItem, bi.item_id) if bi.item_id else None
            report: TeardownReport | None = None
            if bi.report_id:
                report = await self.session.get(TeardownReport, bi.report_id)
            elif item is not None:
                report = await self.session.scalar(
                    select(TeardownReport)
                    .where(
                        TeardownReport.item_id == item.id,
                        TeardownReport.status == "succeeded",
                    )
                    .order_by(TeardownReport.created_at.desc(), TeardownReport.id.desc())
                    .limit(1)
                )
            contexts.append({"batch_item": bi, "item": item, "report": report, "batch": batch})
        snapshots = list(
            await self.session.scalars(
                select(TeardownMetricSnapshot)
                .where(TeardownMetricSnapshot.batch_id == batch_id)
                .order_by(
                    TeardownMetricSnapshot.source_sheet,
                    TeardownMetricSnapshot.row_no,
                    TeardownMetricSnapshot.video_id,
                )
            )
        )
        return batch, contexts, snapshots

    async def batch_xlsx(self, actor: CurrentUser, batch_id: str) -> tuple[bytes, str]:
        batch, contexts, snapshots = await self._batch_contexts(batch_id)
        product_names, competitor_names = await self._name_maps()
        latest_snapshots = await self._latest_snapshot_map()
        media_sha: dict[str, str] = {}
        for ctx in contexts:
            item = ctx["item"]
            if item is None:
                continue
            known = _item_media_sha(item)
            media_sha[item.id] = known
        workbook = self._build_sheets(
            contexts=contexts,
            snapshots=snapshots,
            batches={batch.id: batch},
            product_names=product_names,
            competitor_names=competitor_names,
            latest_snapshots=latest_snapshots,
            media_sha=media_sha,
        )
        data = _workbook_bytes(workbook)
        file_name = _safe_filename(f"{batch.name or batch.id}-四表.xlsx", f"{batch.id}-report.xlsx")
        await self._register(
            actor,
            kind="batch_xlsx",
            ref_id=batch.id,
            file_name=file_name,
            data=data,
            row_count=len(contexts),
            content_type=XLSX_MEDIA_TYPE,
        )
        return data, file_name

    async def batch_jsonl(self, actor: CurrentUser, batch_id: str) -> tuple[bytes, str]:
        batch, contexts, _ = await self._batch_contexts(batch_id)
        lines: list[str] = []
        for ctx in contexts:
            bi: TeardownBatchItem = ctx["batch_item"]
            item: TeardownItem | None = ctx["item"]
            report: TeardownReport | None = ctx["report"]
            meta = (
                item.source_meta if item is not None and isinstance(item.source_meta, dict) else {}
            )
            sha = _item_media_sha(item)
            record = bi.record if isinstance(bi.record, dict) else {}
            lines.append(
                json.dumps(
                    {
                        "batchId": batch.id,
                        "batchName": batch.name,
                        "source": batch.source,
                        "status": batch.status,
                        "videoId": bi.video_id,
                        "title": bi.title or (item.title if item is not None else ""),
                        "state": bi.state,
                        "attempts": bi.attempts,
                        "totalAttempts": bi.total_attempts,
                        "error": bi.error,
                        "sourceObservation": record,
                        "itemId": bi.item_id or (item.id if item is not None else ""),
                        "reportId": bi.report_id or (report.id if report is not None else ""),
                        "reportStatus": report.status if report is not None else "",
                        "archive": {
                            "rawKey": batch.raw_key,
                            "sourceKey": item.storage_key if item is not None else "",
                            "playbackKey": item.playback_key if item is not None else "",
                            "exportDir": f"teardown/exports/batch_xlsx/{batch.id}",
                        },
                        "sha256": sha,
                        "sourceSha256": batch.source_sha256,
                        "mediaVersion": str(meta.get("mediaVersion") or ""),
                        "createdAt": _iso(bi.created_at),
                        "updatedAt": _iso(bi.updated_at),
                    },
                    ensure_ascii=False,
                    default=str,
                )
            )
        data = ("\n".join(lines) + ("\n" if lines else "")).encode("utf-8")
        file_name = _safe_filename(
            f"{batch.name or batch.id}-台账.jsonl", f"{batch.id}-ledger.jsonl"
        )
        await self._register(
            actor,
            kind="batch_jsonl",
            ref_id=batch.id,
            file_name=file_name,
            data=data,
            row_count=len(lines),
            content_type=JSONL_MEDIA_TYPE,
        )
        return data, file_name
