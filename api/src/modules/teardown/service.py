"""创意拆解业务服务：词表/模板读取、创意视频登记、报告创建/读取/改标签。

所有事务边界都在本层：提交后返回、入队失败时把报告落为 failed。
"""

from __future__ import annotations

import asyncio
import copy
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.context import CurrentUser
from core.exceptions import BadRequest, Conflict, NotFound
from core.logging import get_logger
from db.base import utcnow
from infra import get_queue, get_storage
from infra.queue.base import Job
from modules.teardown.builtin import G_CUSTOM, G_FORM, G_TECH_END, G_TECH_MID, G_TECH_OPEN
from modules.teardown.models import (
    TeardownItem,
    TeardownReport,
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
from modules.teardown.schema import (
    ClassificationIn,
    CreativeItemOut,
    CreativeTagSummaryOut,
    ReportOut,
    ReportResultOut,
    ReportTagUpdateIn,
    TagGroupWithTagsOut,
    TeardownTagOut,
    TeardownTemplateSpecOut,
    TemplateOut,
)

logger = get_logger(__name__)

ANALYZE_JOB_NAME = "teardown.analyze"
MAX_TITLE_LEN = 120


#: 视频/关键帧签名地址有效期（秒）：够一次页面浏览与拖进度条，过期刷新页面即可重签
PRESIGN_TTL_SEC = 6 * 3600


async def _presigned(key: str) -> str:
    if not key:
        return ""
    try:
        return await get_storage().presigned_download_url(key, expires_in=PRESIGN_TTL_SEC)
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


async def _report_out(row: TeardownReport) -> ReportOut:
    result = None
    if row.result is not None:
        payload = copy.deepcopy(row.result)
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
        progress_pct=row.progress_pct,
        shots_done=row.shots_done,
        shots_total=row.shots_total,
        result=result,
        warnings=list(row.warnings or []),
    )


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


def _serialize_item(
    row: TeardownItem,
    reports: Sequence[TeardownReport],
    video_url: str = "",
    cover_url: str = "",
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
        form: list[str] = []
        technique: list[str] = []
        custom: list[str] = []
        for group in result.get("video_tags") or []:
            names = [str(t.get("name") or "") for t in group.get("tags") or [] if t.get("name")]
            gid = group.get("group_id")
            if gid == G_FORM:
                form = names
            elif gid in (G_TECH_OPEN, G_TECH_MID, G_TECH_END):
                technique.extend(names)
            elif gid == G_CUSTOM:
                custom = names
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
        competitor_name = "我方"
    elif row.ownership_kind == "competitor" and row.competitor_id:
        competitor_name = "竞品"
    else:
        competitor_name = "未归属"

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
        competitor_name=competitor_name,
        status=status,
        import_error=row.import_error,
        created_at=row.created_at,
        video_url=video_url,
        cover_url=cover_url,
        language=language,
        translated=translated,
        latest_report_id=latest.id if latest else None,
        report_count=len(reports),
        latest_report_status=latest.status if latest else None,  # type: ignore[arg-type]
        tags=tags,
        structure_formula=_structure_formula(result) if result else "",
    )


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
        return TemplateOut(
            id=row.id,
            name=row.name,
            description=row.description,
            spec=TeardownTemplateSpecOut.model_validate(row.spec),
            built_in=row.built_in,
            revision=row.revision,
        )

    async def get_template(self, template_id: str) -> TemplateOut:
        row = await self.session.get(TeardownTemplate, template_id)
        if row is None:
            raise NotFound("拆解模板不存在")
        return self._template_out(row)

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

    async def list_items(self) -> list[CreativeItemOut]:
        items = list(
            await self.session.scalars(
                select(TeardownItem).order_by(
                    TeardownItem.created_at.desc(), TeardownItem.id.desc()
                )
            )
        )
        reports = await self._reports_by_item([i.id for i in items])
        serialized: list[CreativeItemOut] = []
        for item in items:
            serialized.append(
                _serialize_item(
                    item,
                    reports.get(item.id, []),
                    await _presigned(item.storage_key),
                    await _cover_url(item.id, item.storage_key),
                )
            )
        return serialized

    async def _get_item_row(self, item_id: str) -> TeardownItem:
        row = await self.session.get(TeardownItem, item_id)
        if row is None:
            raise NotFound("创意视频不存在")
        return row

    async def get_item(self, item_id: str) -> CreativeItemOut:
        row = await self._get_item_row(item_id)
        reports = (await self._reports_by_item([row.id])).get(row.id, [])
        return _serialize_item(
            row,
            reports,
            await _presigned(row.storage_key),
            await _cover_url(row.id, row.storage_key),
        )

    async def register_upload(
        self,
        actor: CurrentUser,
        *,
        local_path: Path,
        file_name: str,
        title: str,
        content_type: str,
    ) -> CreativeItemOut:
        stem = Path(file_name).stem if file_name else ""
        clean_title = (title or stem or "未命名视频").strip()[:MAX_TITLE_LEN] or "未命名视频"
        try:
            meta = await asyncio.to_thread(probe_video, local_path)
        except PipelineError as exc:
            raise BadRequest(f"视频无法解析：{exc}") from exc
        if meta.duration_sec < MIN_DURATION_SEC:
            raise BadRequest("视频时长过短，无法拆解")
        if meta.duration_sec > MAX_DURATION_SEC:
            raise BadRequest(
                f"视频时长 {meta.duration_sec:.0f} 秒超过当前上限 {MAX_DURATION_SEC:.0f} 秒"
            )

        suffix = Path(file_name).suffix.lower()
        if suffix not in (".mp4", ".mov", ".m4v", ".webm", ".mkv"):
            suffix = ".mp4"
        item_id = uuid.uuid4().hex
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

        row = TeardownItem(
            id=item_id,
            owner_id=actor.id,
            title=clean_title,
            origin="upload",
            source_label="上传",
            file_name=file_name[:255],
            content_type=mime,
            storage_key=key,
            duration_sec=round(meta.duration_sec, 2),
            cover_seed=f"up-{item_id[:8]}",
            author_name=actor.name or "我方账号",
            import_status="ready",
        )
        self.session.add(row)
        await self.session.commit()
        await self.session.refresh(row)
        return _serialize_item(
            row, [], await _presigned(row.storage_key), await _cover_url(row.id, row.storage_key)
        )

    async def delete_item(self, item_id: str) -> None:
        row = await self._get_item_row(item_id)
        active = await self.session.scalar(
            select(TeardownReport.id)
            .where(
                TeardownReport.item_id == item_id, TeardownReport.status.in_(("queued", "running"))
            )
            .limit(1)
        )
        if active is not None:
            raise Conflict("该视频正在拆解中，暂不能删除")
        keys_to_delete: list[str] = []
        if row.storage_key:
            keys_to_delete.append(row.storage_key)
            keys_to_delete.append(_cover_key(item_id))
        reports = list(
            await self.session.scalars(
                select(TeardownReport).where(TeardownReport.item_id == item_id)
            )
        )
        for rep in reports:
            if isinstance(rep.result, dict):
                for shot in rep.result.get("shots") or []:
                    key = str(shot.get("keyframe_key") or "") if isinstance(shot, dict) else ""
                    if key:
                        keys_to_delete.append(key)
        await self.session.execute(delete(TeardownReport).where(TeardownReport.item_id == item_id))
        await self.session.delete(row)
        await self.session.commit()
        for key in dict.fromkeys(keys_to_delete):
            try:
                await get_storage().delete(key)
            except Exception as exc:  # noqa: BLE001 - 删记录已成功，孤儿文件交给后续清理
                logger.warning("删除创意视频文件失败 key=%s: %s", key, exc)

    async def classify_item(self, item_id: str, payload: ClassificationIn) -> CreativeItemOut:
        row = await self._get_item_row(item_id)
        kind = payload.ownership_kind.strip()
        if kind not in ("", "self", "competitor"):
            raise BadRequest("归属类型不合法")
        if kind == "competitor" and not (payload.competitor_id or "").strip():
            raise BadRequest("请选择归属竞品")
        row.product_id = (payload.product_id or "").strip() or None
        row.ownership_kind = kind
        row.competitor_id = (payload.competitor_id or "").strip() if kind == "competitor" else None
        await self.session.commit()
        await self.session.refresh(row)
        reports = (await self._reports_by_item([row.id])).get(row.id, [])
        return _serialize_item(
            row,
            reports,
            await _presigned(row.storage_key),
            await _cover_url(row.id, row.storage_key),
        )

    # ---------------- 报告 ----------------
    async def create_report(self, item_id: str, template_id: str) -> ReportOut:
        item = await self._get_item_row(item_id)
        if item.import_status != "ready":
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
        template = await self.session.get(TeardownTemplate, template_id)
        if template is None:
            raise BadRequest("拆解模板不存在")
        row = TeardownReport(
            item_id=item_id,
            template_id=template.id,
            template_revision=template.revision,
            template_name=template.name,
            template_snapshot=copy.deepcopy(template.spec),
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

    async def update_report_tags(self, report_id: str, payload: ReportTagUpdateIn) -> ReportOut:
        row = await self.session.get(TeardownReport, report_id)
        if row is None:
            raise NotFound("拆解报告不存在")
        if row.status != "succeeded" or not isinstance(row.result, dict):
            raise BadRequest("报告尚未完成，暂不能改标签")

        groups = await self.list_tag_groups()
        group_by_id = {g.id: g for g in groups}
        tags_by_id = {t.id: (g.id, t) for g in groups for t in g.tags}
        result = copy.deepcopy(row.result)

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
                target["function_tags"] = [{"tag_id": t.id, "name": t.name} for t in picked]

        if payload.segment_tags is not None:
            structure_group = next((g for g in groups if g.purpose == "structure"), None)
            segments = result.get("structure_segments") or []
            for update in payload.segment_tags:
                target = next(
                    (s for s in segments if int(s.get("index", -1)) == update.segment_index), None
                )
                if target is None:
                    raise BadRequest(f"结构段落不存在：{update.segment_index}")
                if update.tag_id is None:
                    target["tag_id"] = None
                    target["label"] = ""
                    target["stage"] = None
                    continue
                tag_group_id, tag = tags_by_id.get(update.tag_id, ("", None))  # type: ignore[assignment]
                if tag is None or structure_group is None or tag_group_id != structure_group.id:
                    raise BadRequest("结构段落标签不在词表内")
                target["tag_id"] = tag.id
                target["label"] = tag.name
                target["stage"] = tag.stage

        sync_warnings(result)
        row.result = result
        row.warnings = list(result.get("warnings") or [])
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
