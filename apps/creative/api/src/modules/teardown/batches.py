"""拆解批次（Phase 2）：状态机（开始 / 暂停 / 重试 / 重拆）、领取租约与同条件复用。

状态：pending（待开始）/ running（进行中）/ paused（已暂停）/
completed（已完成）/ partial_failed（部分失败）。
条目状态：pending（待处理，可被领取）/ claimed（领取中，租约 95 秒）/ queued（已建拆解报告入队）/
reused（同条件复用，指向已有报告）/ failed（失败，可重试）/ completed（保留值）。

领取租约：claim 后 95 秒内必须 fail / transfer 回报，过期自动回收；每轮最多 3 次，失败退避
min(30, 5×attempts) 秒；transfer（插件中转）把期限延长到 600 秒；所有动作写 batch_events。

重拆（rerun）：新建批次并引用原批次的统计区间、原表（raw_key 引用，不复制）、原片（同一个创意条目）
和归类，旧批次 / 旧报告 / 人工修订原样保留。新批次 start 时，同一条目 + 同一规则摘要 + 同商品命中
已完成报告 → 标「已复用」并指向原报告（不新建报告、不调模型）；否则新建报告入队。
"""

from __future__ import annotations

import secrets
import time
import uuid
from typing import Any, cast

from sqlalchemy import select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from core.context import CurrentUser
from core.exceptions import BadRequest, Conflict, NotFound
from core.redact import redact_text
from modules.teardown.contracts import batch_contract_digest
from modules.teardown.metrics import TeardownMetricsService
from modules.teardown.models import (
    TeardownBatch,
    TeardownBatchEvent,
    TeardownBatchItem,
    TeardownItem,
    TeardownReport,
    TeardownRuleBinding,
    TeardownTemplate,
)
from modules.teardown.rules import spec_digest
from modules.teardown.schema import (
    TeardownBatchClaimOut,
    TeardownBatchDetailOut,
    TeardownBatchItemStateOut,
)
from modules.teardown.service import TeardownService

LEASE_SEC = 95
MAX_CLAIM_ATTEMPTS = 3
TRANSFER_EXTEND_SEC = 600
BACKOFF_CAP_SEC = 30.0
#: 与 metrics.LINK_HEADER 同值（避免批次模块反向依赖指标模块的其它符号）
DETAIL_LINK_FIELD = "柚柚兔素材链接（详情页链接）"


def _truncate(text: Any, limit: int = 300) -> str:
    return str(text or "").strip()[:limit]


class TeardownBatchesService:
    """批次状态机、领取租约、同条件复用与重拆。"""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # ---- 基础读取 / 组装
    async def _batch(self, batch_id: str) -> TeardownBatch:
        batch = await self.session.get(TeardownBatch, batch_id)
        if batch is None:
            raise NotFound("批次不存在")
        return batch

    async def _items(self, batch_id: str) -> list[TeardownBatchItem]:
        return list(
            await self.session.scalars(
                select(TeardownBatchItem)
                .where(TeardownBatchItem.batch_id == batch_id)
                .order_by(TeardownBatchItem.created_at.asc(), TeardownBatchItem.video_id.asc())
            )
        )

    async def _item(self, batch_id: str, video_id: str) -> TeardownBatchItem:
        item = await self.session.scalar(
            select(TeardownBatchItem).where(
                TeardownBatchItem.batch_id == batch_id,
                TeardownBatchItem.video_id == video_id,
            )
        )
        if item is None:
            raise NotFound("批次条目不存在")
        return item

    @staticmethod
    def _item_state(item: TeardownBatchItem) -> TeardownBatchItemStateOut:
        return TeardownBatchItemStateOut(
            video_id=item.video_id,
            state=item.state or "",
            attempts=item.attempts or 0,
            total_attempts=item.total_attempts or 0,
            error=item.error or "",
            lease=item.lease or "",
            after=float(item.after or 0.0),
            report_id=item.report_id or "",
        )

    def _event(
        self, batch_id: str, video_id: str, event: str, note: str = "", actor_id: str = ""
    ) -> None:
        self.session.add(
            TeardownBatchEvent(
                batch_id=batch_id,
                video_id=video_id,
                event=event,
                note=_truncate(note),
                created_by=actor_id,
            )
        )

    @staticmethod
    def _recompute_status(batch: TeardownBatch, items: list[TeardownBatchItem]) -> None:
        if batch.status != "running" or not items:
            return
        active = ("pending", "claimed", "queued")
        if any((item.state or "") in active for item in items):
            return
        batch.status = (
            "partial_failed" if any(item.state == "failed" for item in items) else "completed"
        )

    def _fail_item(self, item: TeardownBatchItem, message: str, actor_id: str, event: str) -> None:
        text = _truncate(redact_text(message, 300)) or "处理失败"
        item.state = "failed"
        item.error = text
        item.last_failure = text
        item.lease = ""
        self._event(item.batch_id, item.video_id, event, text, actor_id)

    # ---- 规则解析 / 复用
    async def _resolve_batch_template(
        self, batch: TeardownBatch
    ) -> tuple[TeardownTemplate | None, str]:
        plan = batch.plan if isinstance(batch.plan, dict) else {}
        template_id = str(plan.get("templateId") or "").strip()
        if not template_id:
            product_id = str(plan.get("productId") or "").strip()
            keys = [product_id, ""] if product_id else [""]
            rows = list(
                await self.session.scalars(
                    select(TeardownRuleBinding).where(TeardownRuleBinding.product_id.in_(keys))
                )
            )
            by_product = {row.product_id: row.template_id for row in rows}
            template_id = (by_product.get(product_id, "") if product_id else "") or by_product.get(
                "", ""
            )
        if not template_id:
            builtin = await self.session.get(TeardownTemplate, "builtin")
            if builtin is None:
                return None, ""
            template_id = builtin.id
        template = await self.session.get(TeardownTemplate, template_id)
        if template is None:
            raise BadRequest("拆解模板不存在")
        return template, spec_digest(template.spec)

    async def _find_reusable_report(
        self,
        item_id: str,
        digest: str,
        item: TeardownItem,
        plan: Any,
    ) -> TeardownReport | None:
        """同条件复用：同一条目（同一视频）+ 同一规则摘要 + 同商品（批次指定时）命中已完成报告。

        旧报告没有 template_digest 时按 template_snapshot 现算规则摘要再比。
        """
        plan_dict = plan if isinstance(plan, dict) else {}
        plan_product = str(plan_dict.get("productId") or "").strip()
        if plan_product and (item.product_id or "") != plan_product:
            return None
        rows = list(
            await self.session.scalars(
                select(TeardownReport)
                .where(
                    TeardownReport.item_id == item_id,
                    TeardownReport.status == "succeeded",
                )
                .order_by(
                    TeardownReport.finished_at.desc(),
                    TeardownReport.created_at.desc(),
                    TeardownReport.id.desc(),
                )
                .limit(20)
            )
        )
        for row in rows:
            stored = row.template_digest or ""
            effective = stored or spec_digest(row.template_snapshot or {})
            if effective == digest:
                return row
        return None

    # ---- 租约回收
    async def reclaim_expired(
        self, batch_id: str | None = None, *, now: float | None = None
    ) -> int:
        deadline = time.time() if now is None else now
        conditions = [
            TeardownBatchItem.state == "claimed",
            TeardownBatchItem.after <= deadline,
        ]
        if batch_id:
            conditions.append(TeardownBatchItem.batch_id == batch_id)
        rows = list(await self.session.scalars(select(TeardownBatchItem).where(*conditions)))
        for item in rows:
            if (item.attempts or 0) >= MAX_CLAIM_ATTEMPTS:
                item.state = "failed"
            else:
                item.state = "pending"
            item.lease = ""
            item.after = 0.0
            item.error = "租约已过期，已回收"
            item.last_failure = item.error
            self._event(item.batch_id, item.video_id, "lease_expired", item.error)
        return len(rows)

    # ---- 状态机动作
    async def start(self, batch_id: str, actor: CurrentUser) -> TeardownBatchDetailOut:
        batch = await self._batch(batch_id)
        if batch.status == "imported":
            # 兼容 Phase 1 创建的批次（当时导入后的状态是 imported）
            batch.status = "pending"
        if batch.status == "completed":
            raise BadRequest("批次已完成；如需换规则请使用重拆")
        if batch.status not in ("pending", "paused", "partial_failed", "running"):
            raise BadRequest("当前批次状态不能开始")
        already_running = batch.status == "running"
        await self.reclaim_expired(batch.id)
        await self.session.flush()
        items = await self._items(batch.id)
        batch.status = "running"
        if not already_running:
            self._event(batch.id, "", "start", "", actor.id)
        linkable = [it for it in items if it.item_id and it.state == "pending"]
        template: TeardownTemplate | None = None
        digest = ""
        if linkable:
            template, digest = await self._resolve_batch_template(batch)
            if template is None:
                raise BadRequest(
                    "批次未指定拆解模板：请先为商品 / 公司配置默认规则，或重拆时指定模板"
                )
        service = TeardownService(self.session)
        for it in items:
            if it.state != "pending" or not it.item_id:
                continue
            item = await self.session.get(TeardownItem, it.item_id)
            if item is None:
                self._fail_item(it, "创意条目不存在", actor.id, "item_failed")
                continue
            reused = await self._find_reusable_report(it.item_id, digest, item, batch.plan)
            if reused is not None:
                it.report_id = reused.id
                it.state = "reused"
                it.error = ""
                it.lease = ""
                self._event(batch.id, it.video_id, "reused", f"复用报告 {reused.id}", actor.id)
                continue
            assert template is not None
            # 条目就绪后已自动发起拆解（同规则）：挂接这条在途报告，不重复建；
            # 规则不同的在途报告不挂接，走 create_report 原有的冲突处理。
            active_report = await self.session.scalar(
                select(TeardownReport)
                .where(
                    TeardownReport.item_id == it.item_id,
                    TeardownReport.status.in_(("queued", "running")),
                )
                .order_by(TeardownReport.created_at.desc(), TeardownReport.id.desc())
                .limit(1)
            )
            if active_report is not None:
                active_digest = active_report.template_digest or spec_digest(
                    active_report.template_snapshot or {}
                )
                if active_digest == digest:
                    it.report_id = active_report.id
                    it.state = "queued"
                    it.error = ""
                    it.lease = ""
                    self._event(
                        batch.id,
                        it.video_id,
                        "queued",
                        f"报告 {active_report.id}（接入在途拆解）",
                        actor.id,
                    )
                    continue
            try:
                report = await service.create_report(
                    it.item_id, template.id, allow_reuse=False
                )
            except Exception as exc:  # noqa: BLE001 - 单条失败不拖垮整批
                self._fail_item(it, str(exc) or type(exc).__name__, actor.id, "item_failed")
                continue
            it.report_id = report.id
            it.state = "queued"
            it.error = ""
            self._event(batch.id, it.video_id, "queued", f"报告 {report.id}", actor.id)
        self._recompute_status(batch, items)
        await self.session.commit()
        return await TeardownMetricsService(self.session).get_batch(batch.id)

    async def pause(self, batch_id: str, actor: CurrentUser) -> TeardownBatchDetailOut:
        batch = await self._batch(batch_id)
        if batch.status != "running":
            raise BadRequest("只有进行中的批次可以暂停")
        batch.status = "paused"
        self._event(batch.id, "", "pause", "", actor.id)
        await self.session.commit()
        return await TeardownMetricsService(self.session).get_batch(batch.id)

    async def retry(self, batch_id: str, actor: CurrentUser) -> TeardownBatchDetailOut:
        batch = await self._batch(batch_id)
        if batch.status == "completed":
            raise BadRequest("批次已完成，无需重试")
        items = await self._items(batch.id)
        failed = [it for it in items if it.state == "failed"]
        if not failed:
            raise BadRequest("没有失败的条目需要重试")
        for it in failed:
            it.state = "pending"
            it.attempts = 0
            it.lease = ""
            it.after = 0.0
            it.error = ""
            it.report_id = ""
            info = dict(it.info or {}) if isinstance(it.info, dict) else {}
            info.pop("download", None)
            info.pop("relay", None)
            it.info = info
        self._event(batch.id, "", "retry", f"重试 {len(failed)} 条", actor.id)
        await self.session.commit()
        return await self.start(batch.id, actor)

    async def rerun(
        self, batch_id: str, actor: CurrentUser, template_id: str = ""
    ) -> TeardownBatchDetailOut:
        source = await self._batch(batch_id)
        source_items = await self._items(source.id)
        if not source_items:
            raise BadRequest("原批次没有条目")
        if not any(it.item_id for it in source_items):
            raise BadRequest("原批次还没有关联创意条目，暂时不能重拆")
        report_ids = [it.report_id for it in source_items if it.report_id]
        succeeded = False
        if report_ids:
            found = await self.session.scalar(
                select(TeardownReport.id)
                .where(
                    TeardownReport.id.in_(report_ids),
                    TeardownReport.status == "succeeded",
                )
                .limit(1)
            )
            succeeded = found is not None
        if not succeeded:
            raise BadRequest("原批次还没有已完成的拆解结果，请先完成拆解再重拆")
        requested = (template_id or "").strip()
        template: TeardownTemplate | None
        if requested:
            template = await self.session.get(TeardownTemplate, requested)
            if template is None:
                raise BadRequest("拆解模板不存在")
        else:
            template, _ = await self._resolve_batch_template(source)
            if template is None:
                raise BadRequest("请选择拆解模板")
        plan = dict(source.plan or {})
        plan.update({"templateId": template.id, "templateDigest": spec_digest(template.spec)})
        new_batch = TeardownBatch(
            id=uuid.uuid4().hex,
            name=("重拆 · " + (source.name or "批次"))[:180],
            source="rerun",
            status="pending",
            parent_batch_id=source.id,
            created_by=actor.id,
            plan=plan,
            source_rows=source.source_rows or 0,
            excluded_count=source.excluded_count or 0,
            invalid_count=source.invalid_count or 0,
            item_count=len(source_items),
            # 原表与原片只引用、不复制：raw_key 沿原批次，原片仍挂在同一个创意条目上
            source_sha256=source.source_sha256 or "",
            raw_key=source.raw_key or "",
            file_name=source.file_name or "",
            contract_digest=batch_contract_digest(plan),
        )
        self.session.add(new_batch)
        for it in source_items:
            self.session.add(
                TeardownBatchItem(
                    batch_id=new_batch.id,
                    video_id=it.video_id,
                    title=it.title or "",
                    state="pending",
                    item_id=it.item_id or "",
                    report_id="",
                    record=dict(it.record or {}),
                )
            )
        self._event(new_batch.id, "", "rerun", f"源自批次 {source.id}", actor.id)
        await self.session.commit()
        return await self.start(new_batch.id, actor)

    async def claim(self, batch_id: str) -> TeardownBatchClaimOut | None:
        batch = await self._batch(batch_id)
        if batch.status != "running":
            return None
        # 选候选与领取必须原子：SELECT 出来的 pending 行在并发下可能已经被另一个
        # 请求领走；改 ORM 对象再 commit 会用无条件 UPDATE 覆盖对方的 lease 并
        # 双计 attempts（2026-12-27 审查 P2-7）。改用条件 UPDATE 做 CAS：
        # rowcount=0 就回滚本轮事务、换下一个候选。
        for _ in range(8):
            await self.reclaim_expired(batch_id)
            await self.session.flush()
            now = time.time()
            item = await self.session.scalar(
                select(TeardownBatchItem)
                .where(
                    TeardownBatchItem.batch_id == batch_id,
                    TeardownBatchItem.state == "pending",
                    TeardownBatchItem.item_id == "",
                    TeardownBatchItem.after <= now,
                )
                .order_by(
                    TeardownBatchItem.attempts.asc(),
                    TeardownBatchItem.created_at.asc(),
                    TeardownBatchItem.video_id.asc(),
                )
                .limit(1)
            )
            if item is None:
                await self.session.commit()
                return None
            lease = secrets.token_hex(12)
            claimed = cast(
                "CursorResult[Any]",
                await self.session.execute(
                    update(TeardownBatchItem)
                    .where(
                        TeardownBatchItem.id == item.id,
                        TeardownBatchItem.state == "pending",
                    )
                    .values(
                        state="claimed",
                        lease=lease,
                        attempts=TeardownBatchItem.attempts + 1,
                        total_attempts=TeardownBatchItem.total_attempts + 1,
                        after=now + LEASE_SEC,
                        error="",
                    )
                    .execution_options(synchronize_session=False)
                ),
            )
            if claimed.rowcount != 1:
                # 候选在 SELECT 与 CAS 之间被别的请求领走：不能覆盖对方，回滚后重选
                await self.session.rollback()
                continue
            fresh = await self.session.scalar(
                select(TeardownBatchItem)
                .where(TeardownBatchItem.id == item.id)
                .execution_options(populate_existing=True)
            )
            assert fresh is not None  # pragma: no cover - 刚更新过的行
            video_id = fresh.video_id
            title = fresh.title or ""
            attempts = fresh.attempts or 0
            record: dict[str, Any] = fresh.record if isinstance(fresh.record, dict) else {}
            self._event(batch_id, video_id, "claim", f"第 {attempts} 次")
            await self.session.commit()
            raw_fields = record.get("fields")
            fields: dict[str, Any] = raw_fields if isinstance(raw_fields, dict) else {}
            detail_url = str(fields.get(DETAIL_LINK_FIELD) or "")
            return TeardownBatchClaimOut(
                batch_id=batch_id,
                video_id=video_id,
                title=title,
                lease=lease,
                attempts=attempts,
                expires_in=LEASE_SEC,
                detail_url=detail_url,
                record=dict(record),
            )
        return None

    async def fail(
        self, batch_id: str, video_id: str, lease: str, error: str, actor: CurrentUser
    ) -> TeardownBatchItemStateOut:
        item = await self._item(batch_id, video_id)
        now = time.time()
        self._check_lease(item, lease, now)
        message = _truncate(redact_text(error, 300)) or "解析中断"
        attempts = item.attempts or 0
        item.error = message
        item.last_failure = message
        item.lease = ""
        if attempts >= MAX_CLAIM_ATTEMPTS:
            item.state = "failed"
        else:
            item.state = "pending"
            item.after = now + min(BACKOFF_CAP_SEC, 5.0 * max(1, attempts))
        self._event(batch_id, video_id, "fail", message, actor.id)
        await self.session.flush()
        batch = await self._batch(batch_id)
        self._recompute_status(batch, await self._items(batch_id))
        await self.session.commit()
        return self._item_state(item)

    async def transfer(
        self, batch_id: str, video_id: str, lease: str, actor: CurrentUser
    ) -> TeardownBatchItemStateOut:
        item = await self._item(batch_id, video_id)
        now = time.time()
        self._check_lease(item, lease, now)
        item.after = now + TRANSFER_EXTEND_SEC
        info = dict(item.info or {}) if isinstance(item.info, dict) else {}
        info["relay"] = True
        item.info = info
        self._event(batch_id, video_id, "transfer", "插件中转，延长 600 秒", actor.id)
        await self.session.commit()
        return self._item_state(item)

    async def intake_success(
        self, batch_id: str, video_id: str, item_id: str, actor_id: str = ""
    ) -> None:
        """原片就绪（下载 / 中转 / 详情提交）后把条目挂到创意条目并进入拆解或复用。

        批次待开始 / 进行中 / 部分失败时自动 start；已暂停时只挂条目等用户继续。
        """

        if not batch_id:
            return
        batch = await self._batch(batch_id)
        item = await self._item(batch_id, video_id)
        item.item_id = item_id
        item.state = "pending"
        item.lease = ""
        item.error = ""
        item.attempts = 0
        item.after = 0.0
        info = dict(item.info or {}) if isinstance(item.info, dict) else {}
        info.pop("relay", None)
        info.pop("download", None)
        item.info = info
        self._event(batch.id, video_id, "source_ready", f"条目 {item_id}", actor_id)
        await self.session.commit()
        if batch.status in ("pending", "running", "partial_failed"):
            actor = CurrentUser(
                id=actor_id or batch.created_by,
                name="",
                roles=(),
                permissions=frozenset(),
            )
            try:
                await self.start(batch_id, actor)
            except BadRequest as exc:
                await self.intake_failure(batch_id, video_id, str(exc), actor_id)

    async def intake_failure(
        self, batch_id: str, video_id: str, error: str, actor_id: str = ""
    ) -> None:
        """原片下载 / 中转失败：条目判失败并清空条目关联，重试后可由扩展重新领取。"""

        if not batch_id:
            return
        try:
            batch = await self._batch(batch_id)
            item = await self._item(batch_id, video_id)
        except NotFound:
            return
        message = _truncate(redact_text(error, 300)) or "原片获取失败"
        item.item_id = ""
        item.state = "failed"
        item.error = message
        item.last_failure = message
        item.lease = ""
        info = dict(item.info or {}) if isinstance(item.info, dict) else {}
        had_source_task = bool(info.get("download") or info.get("relay"))
        info.pop("relay", None)
        if had_source_task:
            info["download"] = "failed"
        else:
            info.pop("download", None)
        item.info = info
        self._event(batch.id, video_id, "source_failed", message, actor_id)
        self._recompute_status(batch, await self._items(batch_id))
        await self.session.commit()

    async def mark_downloading(self, batch_id: str, video_id: str) -> None:
        """服务端下载 worker 开始处理：把批次条目来源状态标为下载校验中。"""
        if not batch_id or not video_id:
            return
        try:
            item = await self._item(batch_id, video_id)
        except NotFound:
            return
        info = dict(item.info or {}) if isinstance(item.info, dict) else {}
        if info.get("download") == "failed":
            return
        info["download"] = "downloading"
        item.info = info
        await self.session.commit()

    @staticmethod
    def _check_lease(item: TeardownBatchItem, lease: str, now: float) -> None:
        if (
            item.state != "claimed"
            or (item.lease or "") != (lease or "")
            or float(item.after or 0.0) <= now
        ):
            raise Conflict("领取已过期或租约不匹配，请重新领取")
