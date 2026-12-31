"""任务单通用服务：任务单 + 有序步骤的状态流转，不写死业务阶段。

流转规则：
- 建单：步骤按 seq 顺序执行；第一步有执行人则自动进入 in_progress 并给执行人开待办；
  没有执行人则停在 pending，等管理端指派（PATCH 步骤）后开始。
- 提交（执行人）：in_progress → waiting_review（有审核人时给审核人开待办）；
  没有审核人则直接完成该步并推进下一步。
- 审核（审核人）：通过 → done + 推进下一步；驳回 → 退回 in_progress 并重新给执行人开待办。
- 最后一步完成 → 任务单 completed，给发起人发一条站内通知。
- 取消（发起人或管理权限）：open → cancelled，关闭所有未完成待办。

状态变化通过 `core.ports.todos` / `core.ports.notifications` 落待办与通知，
本模块不 import inbox。
"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.context import CurrentUser
from core.exceptions import Forbidden, InvalidState, NotFound
from core.ports.notifications import notify_users
from core.ports.todos import close_order_todos, close_step_todos, open_todo
from core.response import Page, PageParams
from db.base import utcnow
from modules.task_order.models import TaskOrder, TaskOrderStep
from modules.task_order.schema import (
    TaskOrderCreateIn,
    TaskOrderOut,
    TaskOrderReviewIn,
    TaskOrderStepOut,
    TaskOrderStepUpdateIn,
    TaskOrderUpdateIn,
)


class TaskOrderService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # ------------------------------------------------------------------ #
    # 内部工具
    # ------------------------------------------------------------------ #
    async def _require_order(self, order_id: str) -> TaskOrder:
        order = await self.session.get(TaskOrder, order_id)
        if order is None:
            raise NotFound("任务单不存在")
        return order

    async def _get_step(self, order_id: str, step_id: str) -> TaskOrderStep:
        step = await self.session.scalar(
            select(TaskOrderStep).where(
                TaskOrderStep.id == step_id,
                TaskOrderStep.task_order_id == order_id,
            )
        )
        if step is None:
            raise NotFound("任务单步骤不存在")
        return step

    async def _steps(self, order_id: str) -> list[TaskOrderStep]:
        rows = await self.session.scalars(
            select(TaskOrderStep)
            .where(TaskOrderStep.task_order_id == order_id)
            .order_by(TaskOrderStep.seq)
        )
        return list(rows.all())

    @staticmethod
    def _active_step(steps: Sequence[TaskOrderStep]) -> TaskOrderStep | None:
        for item in steps:
            if item.status in ("pending", "in_progress", "waiting_review"):
                return item
        return None

    async def _open_assignee_todo(
        self, order_id: str, step_id: str, *, prefix: str = "", body: str | None = None
    ) -> None:
        order = await self.session.get(TaskOrder, order_id)
        step = await self.session.get(TaskOrderStep, step_id)
        if order is None or step is None or not step.assignee_id:
            return
        base = f"{order.title} · {step.name}"
        await open_todo(
            user_id=step.assignee_id,
            title=(f"{prefix}：{base}" if prefix else base)[:200],
            body=body if body is not None else (order.description or ""),
            link_url=f"/task-orders/{order.id}",
            source="task_order",
            task_order_id=order.id,
            step_id=step.id,
        )

    async def _open_reviewer_todo(self, order_id: str, step_id: str) -> None:
        order = await self.session.get(TaskOrder, order_id)
        step = await self.session.get(TaskOrderStep, step_id)
        if order is None or step is None or not step.reviewer_id:
            return
        await open_todo(
            user_id=step.reviewer_id,
            title=f"审核：{order.title} · {step.name}"[:200],
            body=order.description or "",
            link_url=f"/task-orders/{order.id}",
            source="task_order",
            task_order_id=order.id,
            step_id=step.id,
        )

    async def _complete_step(
        self, order: TaskOrder, step: TaskOrderStep, steps: Sequence[TaskOrderStep]
    ) -> tuple[str | None, bool]:
        """完成当前步骤并激活下一步或完成整单（返回 下一待办步骤 ID、整单是否完成）。"""
        step.status = "done"
        step.completed_at = utcnow()
        order.reviewer_id = None
        remaining = [
            item
            for item in steps
            if item.seq > step.seq and item.status not in ("done", "cancelled")
        ]
        if remaining:
            nxt = remaining[0]
            if nxt.assignee_id:
                nxt.status = "in_progress"
                order.assignee_id = nxt.assignee_id
                return nxt.id, False
            nxt.status = "pending"
            order.assignee_id = None
            return None, False
        order.status = "completed"
        order.assignee_id = None
        return None, True

    # ------------------------------------------------------------------ #
    # 读
    # ------------------------------------------------------------------ #
    @staticmethod
    def _step_out(step: TaskOrderStep) -> TaskOrderStepOut:
        return TaskOrderStepOut(
            id=step.id,
            seq=step.seq,
            name=step.name,
            assignee_id=step.assignee_id,
            reviewer_id=step.reviewer_id,
            status=step.status,  # type: ignore[arg-type]
            review_note=step.review_note or "",
            submitted_at=step.submitted_at,
            completed_at=step.completed_at,
        )

    @classmethod
    def _out(cls, order: TaskOrder, steps: Sequence[TaskOrderStep]) -> TaskOrderOut:
        return TaskOrderOut(
            id=order.id,
            title=order.title,
            description=order.description,
            status=order.status,  # type: ignore[arg-type]
            priority=order.priority,  # type: ignore[arg-type]
            creator_id=order.creator_id,
            assignee_id=order.assignee_id,
            reviewer_id=order.reviewer_id,
            due_at=order.due_at,
            created_at=order.created_at,
            updated_at=order.updated_at,
            steps=[cls._step_out(step) for step in steps],
        )

    async def get(self, order_id: str) -> TaskOrderOut:
        order = await self._require_order(order_id)
        steps = await self._steps(order_id)
        return self._out(order, steps)

    async def list_orders(
        self,
        page: PageParams,
        *,
        status: str | None = None,
        assignee_id: str | None = None,
        creator_id: str | None = None,
    ) -> Page[TaskOrderOut]:
        stmt = select(TaskOrder)
        if status:
            stmt = stmt.where(TaskOrder.status == status)
        if assignee_id:
            stmt = stmt.where(TaskOrder.assignee_id == assignee_id)
        if creator_id:
            stmt = stmt.where(TaskOrder.creator_id == creator_id)
        stmt = stmt.order_by(TaskOrder.created_at.desc(), TaskOrder.id.desc())
        total = await self.session.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = (
            await self.session.scalars(stmt.offset(page.offset).limit(page.limit))
        ).all()
        ids = [row.id for row in rows]
        steps_by_order: dict[str, list[TaskOrderStep]] = {oid: [] for oid in ids}
        if ids:
            step_rows = (
                await self.session.scalars(
                    select(TaskOrderStep)
                    .where(TaskOrderStep.task_order_id.in_(ids))
                    .order_by(TaskOrderStep.seq)
                )
            ).all()
            for step in step_rows:
                steps_by_order.setdefault(step.task_order_id, []).append(step)
        items = [self._out(row, steps_by_order.get(row.id, [])) for row in rows]
        return Page.create(items, int(total or 0), page)

    # ------------------------------------------------------------------ #
    # 写
    # ------------------------------------------------------------------ #
    async def create(self, payload: TaskOrderCreateIn, actor: CurrentUser) -> TaskOrderOut:
        order = TaskOrder(
            title=payload.title.strip(),
            description=(payload.description or "").strip(),
            priority=payload.priority,
            creator_id=actor.id,
            due_at=payload.due_at,
            status="open",
        )
        self.session.add(order)
        await self.session.flush()
        steps = [
            TaskOrderStep(
                task_order_id=order.id,
                seq=index,
                name=item.name.strip(),
                assignee_id=(item.assignee_id or "").strip() or None,
                reviewer_id=(item.reviewer_id or "").strip() or None,
                status="pending",
            )
            for index, item in enumerate(payload.steps, start=1)
        ]
        self.session.add_all(steps)
        await self.session.flush()
        first = steps[0]
        first_assigned = bool(first.assignee_id)
        if first_assigned:
            first.status = "in_progress"
            order.assignee_id = first.assignee_id
        order_id = order.id
        first_id = first.id
        await self.session.commit()
        if first_assigned:
            await self._open_assignee_todo(order_id, first_id)
        return await self.get(order_id)

    async def update_order(self, order_id: str, payload: TaskOrderUpdateIn) -> TaskOrderOut:
        order = await self._require_order(order_id)
        if order.status != "open":
            raise InvalidState("任务单已结束，不能再修改")
        fields = payload.model_dump(exclude_unset=True)
        for field in ("title", "description", "priority"):
            if field in fields and fields[field] is not None:
                setattr(order, field, fields[field])
        if "due_at" in fields:
            order.due_at = fields["due_at"]
        await self.session.commit()
        return await self.get(order_id)

    async def update_step(
        self, order_id: str, step_id: str, payload: TaskOrderStepUpdateIn
    ) -> TaskOrderOut:
        order = await self._require_order(order_id)
        step = await self._get_step(order_id, step_id)
        if order.status != "open":
            raise InvalidState("任务单已结束，不能再调整步骤")
        if step.status not in ("pending", "in_progress"):
            raise InvalidState("当前步骤已提交审核或已完成，不能再改指派")
        fields = payload.model_dump(exclude_unset=True)
        steps = await self._steps(order_id)
        active = self._active_step(steps)
        is_active = active is not None and active.id == step.id
        reopen_assignee_todo = False
        if "name" in fields and fields["name"]:
            step.name = fields["name"].strip()
        if "reviewer_id" in fields:
            step.reviewer_id = (fields["reviewer_id"] or "").strip() or None
        if "assignee_id" in fields:
            new_assignee = (fields["assignee_id"] or "").strip() or None
            changed = new_assignee != step.assignee_id
            step.assignee_id = new_assignee
            if is_active:
                if changed:
                    await close_step_todos(step.id)
                if new_assignee:
                    if step.status == "pending":
                        step.status = "in_progress"
                    order.assignee_id = new_assignee
                    if changed or step.status == "in_progress":
                        reopen_assignee_todo = True
                else:
                    if step.status == "in_progress":
                        step.status = "pending"
                    order.assignee_id = None
        await self.session.commit()
        if reopen_assignee_todo:
            await self._open_assignee_todo(order_id, step_id)
        return await self.get(order_id)

    async def submit_step(
        self, order_id: str, step_id: str, actor: CurrentUser
    ) -> TaskOrderOut:
        order = await self._require_order(order_id)
        step = await self._get_step(order_id, step_id)
        if order.status != "open":
            raise InvalidState("任务单已结束")
        if actor.id != step.assignee_id and not actor.has("task_order:manage"):
            raise Forbidden("只有该步骤的执行人可以提交")
        if step.status != "in_progress":
            raise InvalidState("当前步骤不在进行中，不能提交")
        await close_step_todos(step.id)
        step.submitted_at = utcnow()
        if step.reviewer_id:
            step.status = "waiting_review"
            order.reviewer_id = step.reviewer_id
            await self.session.commit()
            await self._open_reviewer_todo(order_id, step_id)
            return await self.get(order_id)
        steps = await self._steps(order_id)
        next_step_id, completed = await self._complete_step(order, step, steps)
        creator_id = order.creator_id
        order_title = order.title
        await self.session.commit()
        if next_step_id:
            await self._open_assignee_todo(order_id, next_step_id)
        if completed:
            await notify_users(
                user_ids=[creator_id],
                title=f"任务单已完成：{order_title}"[:200],
                body=f"任务单「{order_title}」的步骤已全部完成。",
                link_url=f"/task-orders/{order_id}",
                source="task_order",
            )
        return await self.get(order_id)

    async def review_step(
        self,
        order_id: str,
        step_id: str,
        payload: TaskOrderReviewIn,
        actor: CurrentUser,
    ) -> TaskOrderOut:
        order = await self._require_order(order_id)
        step = await self._get_step(order_id, step_id)
        if order.status != "open":
            raise InvalidState("任务单已结束")
        if actor.id != step.reviewer_id and not actor.has("task_order:manage"):
            raise Forbidden("只有该步骤的审核人可以审核")
        if step.status != "waiting_review":
            raise InvalidState("当前步骤不在待审核状态")
        await close_step_todos(step.id)
        note = payload.note.strip()[:500]
        if not payload.approve:
            step.status = "in_progress"
            step.review_note = note
            order.reviewer_id = None
            order.assignee_id = step.assignee_id
            await self.session.commit()
            await self._open_assignee_todo(
                order_id,
                step_id,
                prefix="退回修改",
                body=note or "审核未通过，请修改后重新提交",
            )
            return await self.get(order_id)
        step.review_note = note
        steps = await self._steps(order_id)
        next_step_id, completed = await self._complete_step(order, step, steps)
        creator_id = order.creator_id
        order_title = order.title
        await self.session.commit()
        if next_step_id:
            await self._open_assignee_todo(order_id, next_step_id)
        if completed:
            await notify_users(
                user_ids=[creator_id],
                title=f"任务单已完成：{order_title}"[:200],
                body=f"任务单「{order_title}」的步骤已全部完成。",
                link_url=f"/task-orders/{order_id}",
                source="task_order",
            )
        return await self.get(order_id)

    async def cancel_order(self, order_id: str, actor: CurrentUser) -> TaskOrderOut:
        order = await self._require_order(order_id)
        if actor.id != order.creator_id and not actor.has("task_order:manage"):
            raise Forbidden("只有发起人或任务单管理员可以取消")
        if order.status == "cancelled":
            return await self.get(order_id)
        if order.status != "open":
            raise InvalidState("任务单已完成，不能取消")
        steps = await self._steps(order_id)
        active = self._active_step(steps)
        if active is not None and active.status in ("pending", "in_progress", "waiting_review"):
            active.status = "cancelled"
        order.status = "cancelled"
        order.assignee_id = None
        order.reviewer_id = None
        await self.session.commit()
        await close_order_todos(order_id, cancelled=True)
        return await self.get(order_id)
