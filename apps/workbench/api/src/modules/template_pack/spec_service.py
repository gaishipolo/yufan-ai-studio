"""模板规格的服务层：草稿保存、发布冻结、编译取请求体。

## 三条约束（都能在测试里找到对应断言）

1. **发布即冻结**：`template_spec_versions` 只插入不更新；同一份草稿重复发布
   返回同一个版本号（幂等），改了草稿才会 +1。
2. **只存 id 不存结构**：槽位记的是 `library_assets.id`，素材的字节与清单都不进
   模板，模板不替素材库描述"这个对象有哪些视图"。
3. **不自己物化**：这里只做 id 与元数据的校验，字节由 task 的
   `generic_inputs.materialize()` 落地。所以本模块**没有**任何写文件/上传代码。

## 为什么不在这里调 `POST /tasks`

业务模块之间禁止互相 import。`compile` 只把「填表结果」编成请求体返回，
转发给 `/tasks` 由前端做——那一步没有业务判断。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any, Literal, cast

from sqlalchemy import ColumnElement, and_, false, func, select, true, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from core.context import CurrentUser
from core.exceptions import BadRequest, Conflict, Forbidden, NotFound, StateChanged
from core.param_schema import resolve_params
from core.ports.frame_candidates import get_frame_reference_resolver
from core.ports.library_lookup import get_library_lookup
from core.ports.model_generation import ModelSummary, get_model_generation
from core.ports.org_directory import user_names
from core.ports.template_usage import template_usage_counts
from core.reference_limits import check_reference_duration
from core.template_spec import (
    FRAME_CANDIDATE_MIN,
    CompiledRequest,
    FilledAsset,
    FilledSlot,
    FrameSpec,
    InputSlot,
    TemplateSpec,
    compile_spec,
    normalize_refs,
    ordered_slots,
    prompt_limit_for_capability,
)
from db.base import utcnow
from modules.template_pack.models import (
    TemplateSpec as SpecRow,
)
from modules.template_pack.models import (
    TemplateSpecSlot,
    TemplateSpecVersion,
)
from modules.template_pack.random_settings import read_random_settings
from modules.template_pack.randomness import rewritable_slot_keys, rewrite_slot_texts
from modules.template_pack.slot_text_overrides import apply_slot_text_overrides
from modules.template_pack.spec_catalog import (
    capability_label,
    effective_model_ids,
    model_capability,
    model_catalog,
)
from modules.template_pack.spec_gate import (
    GateReport,
    publish_fingerprint_of,
    review_draft,
    review_publish,
)
from modules.template_pack.spec_schema import (
    CompiledSlotOut,
    SpecCompileIn,
    SpecCompileOut,
    SpecDateField,
    SpecFrameIn,
    SpecGroupIn,
    SpecPublishOut,
    SpecSlotOut,
    SpecSort,
    SpecValidateOut,
    SpecVersionOut,
    TemplateSpecIn,
    TemplateSpecListOut,
    TemplateSpecOut,
)


# --------------------------------------------------------------------------- #
# 形状转换
# --------------------------------------------------------------------------- #
def _slot_tag_ids(row: TemplateSpecSlot) -> list[str]:
    """读一个槽位的候选集标签。

    新行写在 `tag_ids`（JSON 列表）；老行只有 `tag_id`（一个）—— 读的时候退回
    它，**老模板才能继续用**（迁移不做回填，见 `d9e4f1a83c07`）。

    回退写在**读侧**而不是靠迁移回填：回填要动数据、还要处理 JSON 列的方言
    差异；而"读的时候退回旧的"一次就够 —— 老模板照样能用，只是作者下次保存、
    再发布之后才会写成新形状。
    """
    ids = [item for item in (row.tag_ids or []) if item]
    if ids:
        return ids
    return [row.tag_id] if row.tag_id else []


def _slot_out(row: TemplateSpecSlot) -> SpecSlotOut:
    return SpecSlotOut(
        key=row.slot_key,
        type=row.type,  # type: ignore[arg-type]
        binding=row.binding,  # type: ignore[arg-type]
        ref_mode=row.ref_mode,  # type: ignore[arg-type]
        group=row.group_key or "",
        min_count=row.min_count,
        max_count=row.max_count,
        label=row.label,
        asset_id=row.asset_id,
        tag_ids=_slot_tag_ids(row),
        filled_text=row.filled_text or "",
        empty_text=row.empty_text or "",
        empty_text_from_anchor=row.empty_text_from_anchor,
        position=row.position,
        frame=_frame_in(row.frame),
    )


def _frame_in(data: Mapping[str, Any] | None) -> SpecFrameIn | None:
    """快照 JSON（camelCase 或 snake_case）→ 出参帧元数据；老行为 NULL → None。"""
    if not data:
        return None
    return SpecFrameIn.model_validate(data)


def _frame_data(frame: FrameSpec | None) -> dict[str, Any] | None:
    """core FrameSpec → 快照 JSON（camelCase，与草稿/契约同形）。"""
    if frame is None:
        return None
    return {
        "videoSlotKey": frame.video_slot_key,
        "timeSec": frame.time_sec,
        "targetSlotKeys": list(frame.target_slot_keys),
        "prompt": frame.prompt,
    }


def _frame_core(data: Mapping[str, Any] | None) -> FrameSpec | None:
    frame = _frame_in(data)
    if frame is None:
        return None
    return FrameSpec(
        video_slot_key=frame.video_slot_key,
        time_sec=frame.time_sec,
        target_slot_keys=tuple(frame.target_slot_keys),
        prompt=frame.prompt,
    )


def _group_outs(slots: Sequence[TemplateSpecSlot]) -> list[SpecGroupIn]:
    """从发布快照的槽位行里提炼出「有哪些容器、各叫什么」。

    **顺序 = 首次出现的顺序**（`slots` 已按 `position` 排好），这样模板库
    画出来的容器顺序与槽位顺序一致。名字存组内每一行（冗余），取第一个非空的
    那个：正常写入永远是同值，取首个只是让「被手改过一行」的坏数据有确定行为，
    而不是随机挑一行。

    老版本没有 `group_label`（列是后加的，不回填）→ 这里给出空 label，
    前端按段序回退成「封装槽位 N」。
    """
    labels: dict[str, str] = {}
    for row in slots:
        key = row.group_key or ""
        if not key or key in labels:
            continue
        labels[key] = row.group_label or ""
    return [SpecGroupIn(key=key, label=label) for key, label in labels.items()]


def _spec_out(
    head: SpecRow,
    latest: TemplateSpecVersion | None,
    slots: Sequence[TemplateSpecSlot],
    *,
    include_draft: bool = True,
) -> TemplateSpecOut:
    authored = TemplateSpecIn.model_validate(head.draft) if head.draft else None
    draft = authored if include_draft else None
    frame_candidate_count = (
        authored.frame_candidate_count
        if authored is not None
        else (latest.frame_candidate_count if latest is not None else FRAME_CANDIDATE_MIN)
    )
    frame_image_model = (
        authored.frame_image_model
        if authored is not None
        else (latest.frame_image_model if latest is not None else "")
    )
    return TemplateSpecOut(
        id=head.id,
        key=head.spec_key,
        name=head.name,
        description=head.description,
        owner_id=head.owner_id,
        status=head.status,  # type: ignore[arg-type]
        revision=head.revision,
        fingerprint=head.fingerprint,
        current_version=head.current_version,
        published_at=head.published_at,
        disabled_at=head.disabled_at,
        deleted_at=head.deleted_at,
        created_at=head.created_at,
        updated_at=head.updated_at,
        first_published_at=head.first_published_at,
        draft=draft,
        demo_asset_id=(authored.demo_asset_id if authored is not None else None),
        tag_ids=list(head.tag_ids or ()),
        usage_count=0,
        frame_candidate_count=frame_candidate_count,
        frame_image_model=frame_image_model,
        latest=(
            SpecVersionOut(
                version=latest.version,
                model=latest.model,
                allowed_models=list(latest.allowed_models or []),
                params=dict(latest.params or {}),
                prompt=latest.prompt,
                # 前端判「随机档可不可选」只看这一个字段（`hasRandomPrompt`）。
                # 漏映射时它的表现是**永远空**，于是模板明明配了，档位却置灰。
                random_prompt=latest.random_prompt or "",
                demo_asset_id=latest.demo_asset_id,
                slots=[_slot_out(slot) for slot in slots],
                groups=_group_outs(slots),
                frame_candidate_count=latest.frame_candidate_count,
                frame_image_model=latest.frame_image_model or "",
                fingerprint=latest.fingerprint,
                published_by=latest.published_by,
                published_at=latest.published_at,
            )
            if latest is not None
            else None
        ),
    )


# --------------------------------------------------------------------------- #
# 查库小工具
# --------------------------------------------------------------------------- #
async def _find(session: AsyncSession, key: str) -> SpecRow | None:
    return await session.scalar(
        select(SpecRow).where(SpecRow.spec_key == key, SpecRow.deleted_at.is_(None))
    )


async def _find_any(session: AsyncSession, key: str) -> SpecRow | None:
    """连回收站一起找：恢复入口要能摸到已软删的行。"""
    return await session.scalar(select(SpecRow).where(SpecRow.spec_key == key))


async def _latest(session: AsyncSession, head: SpecRow) -> TemplateSpecVersion | None:
    if head.current_version <= 0:
        return None
    return await session.scalar(
        select(TemplateSpecVersion).where(
            TemplateSpecVersion.spec_id == head.id,
            TemplateSpecVersion.version == head.current_version,
        )
    )


async def _sync_latest_demo(
    session: AsyncSession, version: TemplateSpecVersion, demo_asset_id: str | None
) -> None:
    """展示案例不进发布指纹；重新发布时同步到最新版本，让模板库封面跟着换而不新增版本。"""
    if version.demo_asset_id != demo_asset_id:
        version.demo_asset_id = demo_asset_id
        await session.flush()


async def _slots(session: AsyncSession, version_id: str) -> list[TemplateSpecSlot]:
    """按 `position` 升序 —— 这个顺序就是编号顺序，别在别处再排一次。"""
    rows = await session.scalars(
        select(TemplateSpecSlot)
        .where(TemplateSpecSlot.version_id == version_id)
        .order_by(TemplateSpecSlot.position, TemplateSpecSlot.slot_key)
    )
    return list(rows)


async def _spec_out_of(
    session: AsyncSession, head: SpecRow, *, include_draft: bool = True
) -> TemplateSpecOut:
    latest = await _latest(session, head)
    slots = await _slots(session, latest.id) if latest is not None else []
    out = _spec_out(head, latest, slots, include_draft=include_draft)
    names = await user_names(session, [head.owner_id])
    out.owner_name = names.get(head.owner_id, "")
    return out


async def _spec_outs_of(
    session: AsyncSession, heads: Sequence[SpecRow], *, include_draft: bool = True
) -> list[TemplateSpecOut]:
    """列表用：按页内 id 批量取当前版本与槽位，不再逐行 2N 查询。

    只取「每个 head 的 current_version」对应的版本行；版本表可能有很多历史，
    宁可多取几行再在 Python 里按 (spec_id, current_version) 过滤，也不做
    `(spec_id, version) IN (...)` 这种方言敏感的行值比较。
    """
    wanted = [head for head in heads if head.current_version > 0]
    out: list[TemplateSpecOut] = []
    if not wanted:
        out = [_spec_out(head, None, [], include_draft=include_draft) for head in heads]
    else:
        latest_by_spec: dict[str, TemplateSpecVersion] = {}
        version_rows = await session.scalars(
            select(TemplateSpecVersion).where(
                TemplateSpecVersion.spec_id.in_([head.id for head in wanted])
            )
        )
        current = {head.id: head.current_version for head in wanted}
        for version in version_rows:
            if version.version == current.get(version.spec_id):
                latest_by_spec[version.spec_id] = version

        slots_by_version: dict[str, list[TemplateSpecSlot]] = {}
        version_ids = [row.id for row in latest_by_spec.values()]
        if version_ids:
            slot_rows = await session.scalars(
                select(TemplateSpecSlot)
                .where(TemplateSpecSlot.version_id.in_(version_ids))
                .order_by(
                    TemplateSpecSlot.version_id,
                    TemplateSpecSlot.position,
                    TemplateSpecSlot.slot_key,
                )
            )
            for slot in slot_rows:
                slots_by_version.setdefault(slot.version_id, []).append(slot)

        for head in heads:
            latest = latest_by_spec.get(head.id)
            slots = slots_by_version.get(latest.id, []) if latest is not None else []
            out.append(_spec_out(head, latest, slots, include_draft=include_draft))
    names = await user_names(session, [head.owner_id for head in heads])
    for item in out:
        item.owner_name = names.get(item.owner_id, "")
    return out


async def _hide_testing_content(
    session: AsyncSession,
    actor: CurrentUser,
    items: Sequence[TemplateSpecOut],
) -> None:
    """非作者看 testing 只看卡片。

    测试版本可能含未完成提示词、私有固定素材与私有封面；列表是所有登录用户
    都能调的，不能把 `prompt` / `slots` / `params` 顺手带出去。
    """
    foreign = [
        item
        for item in items
        if item.status == "testing" and item.owner_id != actor.id
    ]
    if not foreign:
        return

    demo_ids = [
        item.latest.demo_asset_id
        for item in foreign
        if item.latest is not None and item.latest.demo_asset_id
    ]
    readable = (
        await get_library_lookup().readable_ids(session, actor, demo_ids)
        if demo_ids
        else set()
    )
    for item in foreign:
        item.draft = None
        item.demo_asset_id = None  # 草稿里的展示案例也不外露
        item.frame_candidate_count = FRAME_CANDIDATE_MIN
        item.frame_image_model = ""
        latest = item.latest
        if latest is None:
            continue
        demo = latest.demo_asset_id if latest.demo_asset_id in readable else None
        item.latest = SpecVersionOut(
            version=latest.version,
            model=latest.model,
            allowed_models=[],
            params={},
            prompt="",
            random_prompt="",
            demo_asset_id=demo,
            slots=[],
            groups=[],
            fingerprint="",
            published_by="",
            published_at=None,
        )


# --------------------------------------------------------------------------- #
# 预检：结构（core） + 现实（模型目录 / 资产库）
# --------------------------------------------------------------------------- #
def _raise_first(report: GateReport) -> None:
    if report.blockers:
        blocker = report.blockers[0]
        raise BadRequest(blocker.message, details=blocker.details)


def _reject_retired_random_prompt(payload: TemplateSpecIn) -> None:
    """读路径允许老数据，写路径明确拒绝：字段已下线，别再假装保存。"""
    if payload.random_prompt:
        raise BadRequest(
            "randomPrompt 已下线：随机文案改为可选槽位的未选时文案，请改槽位"
        )


async def validate(
    session: AsyncSession, actor: CurrentUser, payload: TemplateSpecIn
) -> SpecValidateOut:
    """按发布级检查预演；不落库，只回 valid / fingerprint。"""
    _reject_retired_random_prompt(payload)
    report = await review_publish(session, actor, payload)
    _raise_first(report)
    return SpecValidateOut(valid=True, fingerprint=report.fingerprint)


async def save(
    session: AsyncSession, actor: CurrentUser, payload: TemplateSpecIn
) -> TemplateSpecOut:
    """保存草稿。同 key 同内容幂等；`revision` 不匹配则 409。"""
    _reject_retired_random_prompt(payload)
    report = await review_draft(session, actor, payload)
    _raise_first(report)
    fingerprint = report.fingerprint
    draft = payload.model_dump(mode="json", by_alias=True, exclude={"revision"})
    head = await _find(session, payload.key)

    if head is None:
        trashed = await _find_any(session, payload.key)
        if trashed is not None:
            # 唯一索引仍占着这个 key：不点明原因的话，用户只会拿到一条泛化的
            # 「数据冲突」，重试必然复现，也不知道该先恢复。
            raise Conflict(
                f"模板 {payload.key} 在回收站里，不能直接再用同一个 key 新建；"
                "请先从回收站恢复，或换一个 key"
            )
        head = SpecRow(
            spec_key=payload.key,
            name=payload.name,
            description=payload.description,
            owner_id=actor.id,
            status="draft",
            draft=draft,
            revision=1,
            fingerprint=fingerprint,
            current_version=0,
        )
        session.add(head)
        await session.flush()
    else:
        if head.owner_id != actor.id:
            raise Conflict(f"配置 {payload.key} 属于其他用户")
        expected = payload.revision
        if expected is not None and expected != head.revision:
            raise StateChanged(
                f"配置已被更新（当前第 {head.revision} 次修订），请刷新后重试",
                details={"expectedRevision": expected, "currentRevision": head.revision},
            )
        if head.fingerprint == fingerprint:
            # 幂等：内容没变就不加修订号，也不把已发布状态打回草稿。
            out = await _spec_out_of(session, head)
            await session.commit()
            return out
        # 修订号校验必须和写入是同一条 SQL：读到的 revision 与随后的 UPDATE
        # 之间隔着 await，两个请求带同一个 revision 都能通过旧校验，后写者
        # 覆盖先写者且版本号只 +1（前端无法区分谁覆盖了谁）。
        conditions = [SpecRow.id == head.id]
        if expected is not None:
            conditions.append(SpecRow.revision == expected)
        result = await session.execute(
            update(SpecRow)
            .where(*conditions)
            .values(
                name=payload.name,
                description=payload.description,
                draft=draft,
                fingerprint=fingerprint,
                revision=SpecRow.revision + 1,
            )
        )
        if (cast(CursorResult[Any], result).rowcount or 0) == 0:
            current = await session.scalar(
                select(SpecRow.revision).where(SpecRow.id == head.id)
            )
            raise StateChanged(
                "配置已被更新，请刷新后重试",
                details={
                    "expectedRevision": expected,
                    "currentRevision": current,
                },
            )
        await session.refresh(head)

    out = await _spec_out_of(session, head)
    # `get_session()` 只在异常回滚，提交由 service 显式控制；漏了就是 201 后读 404。
    await session.commit()
    return out


async def publish(
    session: AsyncSession,
    actor: CurrentUser,
    key: str,
    *,
    expected_revision: int | None = None,
    target: Literal["testing", "published"] = "published",
) -> SpecPublishOut:
    """把当前草稿冻结成一个不可变版本。同草稿重复发布返回同一版本（幂等）。

    `target=testing` 只对作者开放测试；`target=published` 才对外公开。

    `expected_revision` 是预检/保存时看到的修订号：不带就按现有语义发布，
    带了就必须命中。否则 A 标签页预检通过、B 标签页覆盖草稿后，A 点发布会
    把 B 的内容发出去 —— 校验不会漏，但「发的是我没看过的版本」。
    """
    head = await _find(session, key)
    if head is None:
        raise NotFound(f"配置不存在：{key}")
    if head.owner_id != actor.id:
        raise Conflict(f"配置 {key} 属于其他用户")
    if expected_revision is not None and head.revision != expected_revision:
        raise StateChanged(
            "草稿已被其他会话修改，请刷新后重新预检",
            details={"expectedRevision": expected_revision, "currentRevision": head.revision},
        )
    if not head.draft:
        raise BadRequest("还没有保存任何内容，无法发布")

    payload = TemplateSpecIn.model_validate(head.draft)
    report = await review_publish(
        session, actor, payload, require_public=target == "published"
    )
    _raise_first(report)
    snapshot = report.snapshot
    assert snapshot is not None

    latest = await _latest(session, head)
    fingerprint = publish_fingerprint_of(payload)
    # 只比指纹不够：作者没改草稿、但文本资产改了正文，内联后的 prompt 也会变，
    # 那时必须发新版本，否则使用者拿到的还是旧文案。
    if (
        latest is not None
        and latest.fingerprint == fingerprint
        and latest.prompt == snapshot.prompt
    ):
        # 同一份草稿重发：版本号不动，也不新增快照行（回执要能重复调）。
        #
        # **但状态要恢复**：停用之后重新发布，语义就是「重新上线」。
        # 这里若只 return 不动 status，接口会给 200 而记录仍是 disabled ——
        # 界面拿到成功、模板却还在下架状态，用户以为启用过了。
        # （真撞过：草稿一个字都没改就想把停用的模板放回去，走了这条幂等分支。）
        #
        # `published_at` 不动：它记的是**这个版本首次发布**的时间，
        # 这次没有新版本，改它会让「发布于何时」说谎。
        await _sync_latest_demo(session, latest, payload.demo_asset_id)
        if head.status != target:
            # 条件里带上「我读到的状态」：并发下架先提交时，这里不能把它改回
            # 上线（两个请求都会 200，但模板仍在库里对外）。
            values: dict[str, Any] = {"status": target, "disabled_at": None}
            # 测试冻结不写 public 时间；正式公开且从未公开过时才落时间。
            if target == "published":
                now = utcnow()
                if head.published_at is None:
                    values["published_at"] = now
                if head.first_published_at is None:
                    values["first_published_at"] = now
            revived = await session.execute(
                update(SpecRow)
                .where(
                    SpecRow.id == head.id,
                    SpecRow.status == head.status,
                    SpecRow.deleted_at.is_(None),
                )
                .values(**values)
            )
            if (cast(CursorResult[Any], revived).rowcount or 0) == 0:
                await session.rollback()
                raise Conflict("模板状态已被改变，请刷新后重试")
            await session.refresh(head)
        out = await _spec_out_of(session, head)
        await session.commit()
        return SpecPublishOut(version=latest.version, spec=out)

    # 版本号抢占也必须是条件 UPDATE：两个并发发布会算出同一个
    # `current_version + 1`，后插入者撞唯一约束 → 500。先原子把 head 推进到
    # 新版本，抢不到的那一方重查：同一份草稿就按幂等返回它，否则明确 409。
    version = head.current_version + 1
    claimed = await session.execute(
        update(SpecRow)
        .where(
            SpecRow.id == head.id,
            SpecRow.current_version == head.current_version,
            SpecRow.status == head.status,
            SpecRow.deleted_at.is_(None),
        )
        .values(current_version=version)
    )
    if (cast(CursorResult[Any], claimed).rowcount or 0) == 0:
        await session.refresh(head)
        latest_now = await _latest(session, head)
        if (
            latest_now is not None
            and latest_now.fingerprint == fingerprint
            and latest_now.prompt == snapshot.prompt
        ):
            await _sync_latest_demo(session, latest_now, payload.demo_asset_id)
            out = await _spec_out_of(session, head)
            await session.commit()
            return SpecPublishOut(version=latest_now.version, spec=out)
        raise Conflict("模板正在被其他请求发布，请刷新后重试")

    row = TemplateSpecVersion(
        spec_id=head.id,
        version=version,
        model=snapshot.model,
        allowed_models=list(snapshot.allowed_models),
        params=dict(snapshot.params),
        prompt=snapshot.prompt,
        # random_prompt 是死字段：历史行保留旧值，新版本不再写（2026-11-28 W5）。
        random_prompt="",
        demo_asset_id=payload.demo_asset_id,
        frame_candidate_count=snapshot.frame_candidate_count,
        frame_image_model=snapshot.frame_image_model,
        fingerprint=fingerprint,
        published_by=actor.id,
    )
    session.add(row)
    await session.flush()  # 主键在 flush 后才有，槽位要用它
    # 容器名存组内每一行（冗余）：发布快照只有槽位行，没有「容器表」。
    # 只写组内第一行会依赖 position 顺序 —— 拖一下顺序就取不到名字了。
    group_labels = {group.key: group.label for group in snapshot.groups}
    for slot in snapshot.slots:
        session.add(
            TemplateSpecSlot(
                version_id=row.id,
                slot_key=slot.key,
                type=slot.type,
                binding=slot.binding,
                ref_mode=slot.ref_mode,
                group_key=slot.group,
                group_label=group_labels.get(slot.group, ""),
                min_count=slot.min_count,
                max_count=slot.max_count,
                label=slot.label,
                asset_id=slot.asset_id,
                tag_ids=list(slot.tag_ids),
                # 老列也填上（记第一个标签）：降级回旧代码时它还能看懂这一行，
                # 代价只是「多标签」退化成「第一个标签」。
                tag_id=slot.tag_ids[0] if slot.tag_ids else "",
                filled_text=slot.filled_text,
                empty_text=slot.empty_text,
                empty_text_from_anchor=slot.empty_text_from_anchor,
                position=slot.position,
                frame=_frame_data(slot.frame),
            )
        )
    head.current_version = version
    values = {"status": target, "disabled_at": None}
    if target == "published":
        now = utcnow()
        values["published_at"] = now
        if head.first_published_at is None:
            values["first_published_at"] = now
    marked = await session.execute(
        update(SpecRow)
        .where(
            SpecRow.id == head.id,
            SpecRow.current_version == version,
            SpecRow.status == head.status,
            SpecRow.deleted_at.is_(None),
        )
        .values(**values)
    )
    if (cast(CursorResult[Any], marked).rowcount or 0) == 0:
        await session.rollback()
        raise Conflict("模板状态已被改变，请刷新后重试")
    await session.refresh(head)
    head.disabled_at = None
    await session.flush()

    out = await _spec_out_of(session, head)
    await session.commit()
    return SpecPublishOut(version=version, spec=out)


async def publish_test(
    session: AsyncSession,
    actor: CurrentUser,
    key: str,
    *,
    expected_revision: int | None = None,
) -> SpecPublishOut:
    """发布测试版：冻结版本，但只有作者能编译/生成。"""
    return await publish(
        session,
        actor,
        key,
        expected_revision=expected_revision,
        target="testing",
    )


async def withdraw(
    session: AsyncSession, actor: CurrentUser, key: str
) -> TemplateSpecOut:
    """已发布 → 测试中：立即取消其他人的使用资格。

    这是**紧急撤回**，不重新发版、不重新校验：模板已经坏了时，
    不应因为素材被删/校验失败而拦住“先撤下来”。
    """
    head = await _find(session, key)
    if head is None:
        raise NotFound(f"配置不存在：{key}")
    if head.owner_id != actor.id:
        raise Conflict(f"配置 {key} 属于其他用户")
    if head.status == "testing":
        out = await _spec_out_of(session, head)
        await session.commit()
        return out
    if head.status != "published":
        raise Conflict("只有已发布模板可以转为测试中")

    updated = await session.execute(
        update(SpecRow)
        .where(
            SpecRow.id == head.id,
            SpecRow.status == "published",
            SpecRow.deleted_at.is_(None),
        )
        .values(status="testing")
    )
    if (cast(CursorResult[Any], updated).rowcount or 0) == 0:
        await session.rollback()
        raise Conflict("模板状态已被改变，请刷新后重试")
    await session.refresh(head)
    out = await _spec_out_of(session, head)
    await session.commit()
    return out


async def set_tags(
    session: AsyncSession, actor: CurrentUser, key: str, tag_ids: Sequence[str]
) -> TemplateSpecOut:
    """给模板打标签（完整替换）。只改 head 的 tag_ids，不动 draft、不发版。

    只接受**叶子**标签：有下级的一级维度是分组，不能打在模板上（与素材库同
    口径）。孤立一级（没有下级的维度）仍可打 —— 删维度后提升上来的取值也
    是这个形状，拦掉会让正在用的词一夜之间选不了。
    """
    from modules.template_pack.tags import all_tags, children_of, write_spec_tag_ids

    head = await _find(session, key)
    if head is None:
        raise NotFound("模板不存在")
    # 与保存 / 发布 / 停用同一口径：模板只有作者能改。分类标签是模板库的
    # 筛选口径，放任 create 权限覆盖他人标签等于越权写。
    if head.owner_id != actor.id:
        raise Conflict(f"配置 {key} 属于其他用户")
    wanted = list(dict.fromkeys(tag_ids))
    rows = await all_tags(session)
    by_id = {row.id: row for row in rows}
    missing = [item for item in wanted if item not in by_id]
    if missing:
        raise BadRequest(f"标签不存在：{'、'.join(missing[:5])}")
    grouped = set(children_of(rows))
    invalid = [item for item in wanted if item in grouped]
    if invalid:
        names = "、".join(by_id[item].name for item in invalid[:5])
        raise BadRequest(f"这些是分组维度，不能打在模板上：{names}")
    # 分类写入统一走 `write_spec_tag_ids`：只改 tag_ids，不推进 `updated_at`
    # （列表按 `updated_at desc` 排，推进它会让卡片跳到第一格、把滚到底部的人
    # 带回顶部）。影响 0 行说明这行在读与写之间被删了，按并发冲突处理。
    if await write_spec_tag_ids(session, head.id, wanted) == 0:
        raise Conflict("模板状态已被改变，请刷新后重试")
    await session.commit()
    # Core UPDATE 不刷新 identity map，而 session 是 `expire_on_commit=False`；
    # 不 refresh 的话返回体会带着旧的 tag_ids。
    await session.refresh(head)
    return await _spec_out_of(session, head)


async def disable(session: AsyncSession, actor: CurrentUser, key: str) -> TemplateSpecOut:
    """下架：不再出现在模板库，但历史版本与已生成任务照旧可查。"""
    head = await _find(session, key)
    if head is None:
        raise NotFound(f"配置不存在：{key}")
    if head.owner_id != actor.id:
        raise Conflict(f"配置 {key} 属于其他用户")
    if head.status != "disabled":
        updated = await session.execute(
            update(SpecRow)
            .where(
                SpecRow.id == head.id,
                SpecRow.status == head.status,
                SpecRow.deleted_at.is_(None),
            )
            .values(status="disabled", disabled_at=utcnow())
        )
        if (cast(CursorResult[Any], updated).rowcount or 0) == 0:
            await session.rollback()
            raise Conflict("模板状态已被改变，请刷新后重试")
        await session.refresh(head)
    out = await _spec_out_of(session, head)
    await session.commit()
    return out


async def delete(session: AsyncSession, actor: CurrentUser, key: str) -> TemplateSpecOut:
    """移进回收站（软删）。历史版本与已生成任务不受影响，可恢复。

    为什么不硬删：`template_spec_versions` 记的是「当时的提示词原文」，硬删等于
    让历史任务的溯源断掉；而模板本身是资产，误删的代价比留一行大得多。
    """
    head = await _find(session, key)
    if head is None:
        raise NotFound(f"配置不存在：{key}")
    if head.owner_id != actor.id:
        raise Conflict(f"配置 {key} 属于其他用户")
    head.deleted_at = utcnow()
    await session.flush()
    out = await _spec_out_of(session, head)
    await session.commit()
    return out


async def restore(session: AsyncSession, actor: CurrentUser, key: str) -> TemplateSpecOut:
    """从回收站恢复。key 是唯一约束，所以不能出现「新行占了旧 key」的情况。"""
    head = await _find_any(session, key)
    if head is None:
        raise NotFound(f"配置不存在：{key}")
    if head.owner_id != actor.id:
        raise Conflict(f"配置 {key} 属于其他用户")
    if head.deleted_at is None:
        raise Conflict(f"配置 {key} 不在回收站里")
    head.deleted_at = None
    await session.flush()
    out = await _spec_out_of(session, head)
    await session.commit()
    return out


# --------------------------------------------------------------------------- #
# 读
# --------------------------------------------------------------------------- #
async def get_out(session: AsyncSession, actor: CurrentUser, key: str) -> TemplateSpecOut:
    """规格详情。

    **已发布的是公开的**（模板库要给所有人用），**草稿与停用是作者私有的**：
    草稿里存的是提示词原文与固定素材 id，不是给外人看的。越权读到别人的草稿
    等于把人家的创作过程与素材清单公开了。

    越权时回 404 而不是 403 —— 403 会确认「这个 key 存在」，等于给 id 空间
    开了个枚举口。
    """
    head = await _find(session, key)
    if head is None:
        raise NotFound(f"配置不存在：{key}")
    if head.status != "published" and head.owner_id != actor.id:
        raise NotFound(f"配置不存在：{key}")
    return await _spec_out_of(session, head, include_draft=head.owner_id == actor.id)


def _spec_order(sort: SpecSort, *, trashed: bool) -> tuple[Any, ...]:
    """列表排序表达式（SQLite / PG 通用）。

    `first_published_at` 升/降序都让 NULL 排在最后：先按 `is_(None)` 升序
    （false < true），再按时间；`id` 兜底保证稳定分页。
    """
    if trashed:
        return (SpecRow.deleted_at.desc(), SpecRow.id)
    if sort is SpecSort.UPDATED_ASC:
        return (SpecRow.updated_at.asc(), SpecRow.id)
    if sort is SpecSort.FIRST_PUBLISHED_DESC:
        return (
            SpecRow.first_published_at.is_(None),
            SpecRow.first_published_at.desc(),
            SpecRow.id,
        )
    if sort is SpecSort.FIRST_PUBLISHED_ASC:
        return (
            SpecRow.first_published_at.is_(None),
            SpecRow.first_published_at.asc(),
            SpecRow.id,
        )
    return (SpecRow.updated_at.desc(), SpecRow.id)


def _spec_date_conditions(
    date_field: SpecDateField | None,
    date_from: datetime | None,
    date_to: datetime | None,
) -> list[ColumnElement[bool]]:
    """日期范围条件：半开区间 `[from, to)`；无时区输入按 UTC 解释。"""
    if date_from is None and date_to is None:
        return []
    field = date_field or SpecDateField.UPDATED_AT
    column = (
        SpecRow.updated_at
        if field is SpecDateField.UPDATED_AT
        else SpecRow.first_published_at
    )
    start = (
        (date_from if date_from.tzinfo else date_from.replace(tzinfo=UTC))
        if date_from
        else None
    )
    end = (
        (date_to if date_to.tzinfo else date_to.replace(tzinfo=UTC))
        if date_to
        else None
    )
    if start is not None and end is not None and start >= end:
        raise BadRequest("日期范围无效：开始时间必须早于结束时间")
    conds: list[ColumnElement[bool]] = []
    if start is not None:
        conds.append(column >= start)
    if end is not None:
        conds.append(column < end)
    return conds


async def list_out(
    session: AsyncSession,
    actor: CurrentUser,
    *,
    status: str = "",
    keyword: str = "",
    published_only: bool = False,
    library_status: str = "published",
    mine: bool = False,
    owner_keyword: str = "",
    target: str = "all",
    trashed: bool = False,
    tag_ids: tuple[str, ...] = (),
    sort: SpecSort = SpecSort.UPDATED_DESC,
    date_field: SpecDateField | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    page: int = 1,
    page_size: int = 20,
) -> TemplateSpecListOut:
    """`target` 按**模型声明**筛：`replacement` 只留能跑替换链的，`generation` 反过来。

    判据来自 `GET /models` 的 `replacement`（驱动声明），**不看槽位组合** ——
    靠"有 fixed video 槽 + 有多图槽"猜，普通多图模板会被误判成可替换模板。

    ## 可见范围

    - `published_only=True`（模板库）：**公开**。已发布是给人用的。
    - `published_only=True` 且 `mine=True`（模板库「只看自己的」）：在公开集合里再按
      `owner_id == actor.id` 过滤，同样落在 SQL 里 —— 前端一次只拉一页（100 条），
      只在前端筛会漏掉排在后面的本人模板。
    - 其余（本人列表 / 回收站）：**只有作者**。草稿里是提示词原文与固定素材
      id，回收站里是作者自己删掉的东西 —— 都不是给别人看的。

    过滤落在 SQL 里：`total` 与 `items` 必须是同一个口径，分开算就会翻出
    「共 12 条、第 2 页空的」这种页。
    """
    alive = SpecRow.deleted_at.is_(None) if not trashed else SpecRow.deleted_at.is_not(None)
    stmt = select(SpecRow).where(alive)
    count_stmt = select(func.count()).select_from(SpecRow).where(alive)
    if not published_only:
        stmt = stmt.where(SpecRow.owner_id == actor.id)
        count_stmt = count_stmt.where(SpecRow.owner_id == actor.id)
    if trashed:
        # 回收站只按删除时间排，不认 status / target：已经删掉的东西再筛状态没有意义。
        pass
    elif published_only:
        stmt = stmt.where(SpecRow.status == library_status)
        count_stmt = count_stmt.where(SpecRow.status == library_status)
        if mine:
            stmt = stmt.where(SpecRow.owner_id == actor.id)
            count_stmt = count_stmt.where(SpecRow.owner_id == actor.id)
    elif status:
        stmt = stmt.where(SpecRow.status == status)
        count_stmt = count_stmt.where(SpecRow.status == status)
    if target != "all" and not trashed:
        replaceable = [
            key
            for item in get_model_generation().models()
            if item.replacement
            for key in (item.id, *item.aliases)
        ]
        condition: ColumnElement[bool]
        if target == "replacement":
            condition = TemplateSpecVersion.model.in_(replaceable) if replaceable else false()
        else:
            condition = TemplateSpecVersion.model.notin_(replaceable) if replaceable else true()
        # 只跟「当前发布版本」 join：草稿里的模型不算数，停用后重新编辑过也一样。
        join_on = and_(
            TemplateSpecVersion.spec_id == SpecRow.id,
            TemplateSpecVersion.version == SpecRow.current_version,
        )
        stmt = stmt.join(TemplateSpecVersion, join_on).where(condition)
        count_stmt = count_stmt.join(TemplateSpecVersion, join_on).where(condition)
    needle = keyword.strip()
    if needle:
        # 名称或 key 命中即可：运营记的是其中一个，不该逼他们想另一个。
        stmt = stmt.where(SpecRow.name.contains(needle) | SpecRow.spec_key.contains(needle))
        count_stmt = count_stmt.where(
            SpecRow.name.contains(needle) | SpecRow.spec_key.contains(needle)
        )
    for condition in _spec_date_conditions(date_field, date_from, date_to):
        stmt = stmt.where(condition)
        count_stmt = count_stmt.where(condition)
    order = _spec_order(sort, trashed=trashed)
    owner_needle = owner_keyword.strip().lower()
    if tag_ids or owner_needle:
        # 标签筛选在 Python 里做：tag_ids 是 JSON 列，跨维度 AND 用 SQL 表达
        # 要写方言相关的 JSON 查询（sqlite/pg 行为不一致），而模板数量本来就少。
        # 封装人显示名来自组织目录（不在本表），同样要先取出候选再过滤。
        # 关键是 total 与 items 走**同一份**过滤后的列表，否则分页会错位。
        rows_all = list((await session.scalars(stmt.order_by(*order))).all())
        matching = rows_all
        if tag_ids:
            from modules.template_pack.tags import all_tags, group_by_dimension, spec_matches_groups

            groups = group_by_dimension(await all_tags(session), list(tag_ids))
            matching = (
                [row for row in matching if spec_matches_groups(row, groups)] if groups else []
            )
        if owner_needle:
            names = await user_names(session, sorted({row.owner_id for row in matching}))
            matching = [
                row
                for row in matching
                if owner_needle in str(row.owner_id or "").lower()
                or owner_needle in str(names.get(row.owner_id) or "").lower()
            ]
        total = len(matching)
        rows = matching[(page - 1) * page_size : page * page_size]
    else:
        total = int(await session.scalar(count_stmt) or 0)
        rows = list(
            (
                await session.scalars(
                    stmt.order_by(*order).limit(page_size).offset((page - 1) * page_size)
                )
            ).all()
        )
    items = await _spec_outs_of(session, rows, include_draft=not published_only)
    counts = await template_usage_counts([item.key for item in items])
    for item in items:
        item.usage_count = counts.get(item.key, 0)
    if published_only:
        await _hide_testing_content(session, actor, items)
    return TemplateSpecListOut(items=items, total=total)


# --------------------------------------------------------------------------- #
# 编译
# --------------------------------------------------------------------------- #
def _check_random_request(spec: TemplateSpec, payload: SpecCompileIn) -> None:
    """随机档的三条冲突，全部在调模型 / 查素材之前拒。

    前端正常不会送前两种（随机档的可选槽位被 `suppressedSlotKeys` 剔除），
    这两条是给其他 API 调用方的最后一道：随机档的语义是「每一个可选槽位都由
    模型写兜底文案」，同时送素材或改写文案就变成「半随机」，而界面看不出来。
    """
    if any(slot.frame is not None for slot in spec.slots):
        raise BadRequest("含帧插槽的模板不支持随机档")
    if payload.slot_text_overrides:
        raise BadRequest(
            "随机档不能同时提交改写的未选时文案：一格只能有一种说法；"
            "想自己写请切「自定义」档"
        )
    with_values = sorted(
        slot.label.strip() or slot.key
        for slot in spec.slots
        if slot.min_count == 0
        and slot.binding != "fixed"
        and any(item for item in payload.slot_values.get(slot.key, ()))
    )
    if with_values:
        raise BadRequest(
            "随机档不传可选槽位素材：" + "、".join(with_values)
            + "；要自己挑素材请切「自定义」档"
        )
    if not rewritable_slot_keys(spec):
        raise BadRequest("该模板没有可随机的槽位：请用均衡档，或给可选槽位写未选时文案")


async def load_version_row(
    session: AsyncSession, head: SpecRow, version_no: int
) -> TemplateSpecVersion:
    """取某个模板的指定发布版本；不存在就是 404。"""
    row = await session.scalar(
        select(TemplateSpecVersion).where(
            TemplateSpecVersion.spec_id == head.id,
            TemplateSpecVersion.version == version_no,
        )
    )
    if row is None:
        raise NotFound(f"配置 {head.spec_key} 没有第 {version_no} 版")
    return row


async def spec_of_version(
    session: AsyncSession,
    head: SpecRow,
    row: TemplateSpecVersion,
    *,
    model: str,
) -> TemplateSpec:
    """把发布版本 + 槽位行组装成 core 规格（未归一）。"""
    slots = await _slots(session, row.id)
    return TemplateSpec(
        key=head.spec_key,
        name=head.name,
        model=model,
        allowed_models=tuple(row.allowed_models or ()),
        params=dict(row.params or {}),
        prompt=row.prompt,
        slots=tuple(_slot_core(item) for item in slots),
        frame_candidate_count=row.frame_candidate_count,
        frame_image_model=row.frame_image_model or "",
    )


async def compile_for(
    session: AsyncSession, actor: CurrentUser, key: str, payload: SpecCompileIn
) -> SpecCompileOut:
    """把「填表结果」编成执行请求。不落库、不调 task。

    随机档会调一次大模型改写兜底文案（不落库）；除此之外是纯映射。
    """
    head = await _find(session, key)
    if head is None:
        raise NotFound(f"配置不存在：{key}")
    # 与 get_out 同一口径：published 是公开的；draft/testing 只有作者能碰。
    # 非作者越权时回 404，避免确认 key 是否存在。
    if head.status != "published" and head.owner_id != actor.id:
        raise NotFound(f"配置不存在：{key}")
    if head.status == "disabled":
        raise Conflict(f"配置 {key} 已停用，不能用于新建任务")
    version_no = payload.version or head.current_version
    if version_no <= 0:
        raise Conflict(f"配置 {key} 还没有发布版本")
    row = await load_version_row(session, head, version_no)
    allowed = tuple(row.allowed_models or ())
    effective = effective_model_ids(row.model, allowed)
    # 使用者挑的模型必须在清单里：静默改成固定模型等于「用户选的东西没生效」，
    # 而页面看起来一切正常（模型名还显示着他选的那款）。
    chosen = (payload.model or row.model).strip()
    if chosen not in effective:
        raise BadRequest(f"模型不在该模板允许的清单里：{chosen}；可选：{'、'.join(effective)}")
    spec = await spec_of_version(session, head, row, model=chosen)
    # 作者写的是 `{{Mixed N}}`，而下面「改文案要查插入点」只认 `{{slot:key}}`。
    # 换算做在入口一次（`rules.normalize_refs`，幂等），`compile_spec` 里还会
    # 再调一次。不换的话，「这一格在提示词里没有插入点」会把**所有**真实模板
    # 误判掉 —— 现存模板清一色写 `{{Mixed 1}}`，它们其实都有插入点。
    spec = normalize_refs(spec)

    random_settings = None
    if payload.use_random_prompt:
        _check_random_request(spec, payload)
        # 已确定超限的模板不再白付一次模型调用；不确定的（当前没超、改写后可能超）
        # 仍按产品口径先调模型，编译后再判——避免上界估算误伤短稿。
        limit = prompt_limit_for_capability(model_capability(chosen))
        if len(spec.prompt) > limit:
            raise BadRequest(
                f"模板当前提示词 {len(spec.prompt)} 字，已超过执行层上限 {limit} 字；"
                "随机档只会更长，请先缩短或改用均衡档"
            )
        # 配置是 app_meta 里的运行期状态：必须在结束只读事务之前读出来。
        random_settings = (await read_random_settings(session)).settings
    else:
        # 使用者改写的「未选时文案」：编译前换进 spec。
        spec = apply_slot_text_overrides(
            spec, payload.slot_text_overrides, payload.slot_values
        )

    # 所有 DB 访问到此为止（模板、版本、槽位、素材都在上面查完）。
    fills = await _fills(
        session,
        actor,
        spec,
        payload.slot_values,
        model=model_catalog().get(chosen),
    )
    frame_slots = [slot for slot in ordered_slots(spec) if slot.frame is not None]
    if frame_slots:
        fills.update(
            await _resolve_frame_fills(
                session,
                actor,
                spec_key=head.spec_key,
                version=version_no,
                frame_slots=frame_slots,
                selections=payload.frame_selections,
            )
        )

    if payload.use_random_prompt:
        # 随机档要等一次外部模型调用（最长 45s）。先结束只读事务，
        # 别让一条 DB 连接在整个请求期间被占着。
        await session.commit()
        overrides = await rewrite_slot_texts(spec, settings=random_settings)
        # 随机档没有可选素材，slot_values 传空；模型稿仍走同一条覆盖闸门。
        spec = apply_slot_text_overrides(spec, overrides, {})

    # 执行期可能编译 2026-11-27 之前发布的历史版本：兼容旧槽位引用形状。
    compiled = compile_spec(spec, fills, compat_legacy=True)
    # 使用者对「运行时参数」的选择（计费模式等）：只在编译结果里生效，
    # **不落进 spec.params** —— 那是作者的部分，模板版本不该被谁用了一次改掉。
    # `CompiledRequest.params` 是 Mapping（不可变），所以整份重建而不是就地改。
    if payload.param_overrides:
        compiled = replace(
            compiled,
            params={
                **compiled.params,
                **_checked_overrides(chosen, payload.param_overrides),
            },
        )
    # 展开后的成品才是真正要发出去的那段，按**使用者选中的模型**所属能力判：
    # 同一模板的允许清单里可能有不同能力，选图就按图片上限。
    capability = model_capability(chosen)
    limit = prompt_limit_for_capability(capability)
    if len(compiled.prompt) > limit:
        raise BadRequest(
            f"编译后的提示词 {len(compiled.prompt)} 字，超过执行层上限 "
            f"{limit} 字（{capability_label(capability)}模型）；"
            "少填几张参考图或缩短描述"
        )
    return _compile_out(version_no, compiled, spec, fills)


async def _resolve_frame_fills(
    session: AsyncSession,
    actor: CurrentUser,
    *,
    spec_key: str,
    version: int,
    frame_slots: Sequence[InputSlot],
    selections: Mapping[str, str],
) -> dict[str, FilledSlot]:
    """校验 `frameSelections`（候选归属/版本/状态/有效期）并合成帧槽 fills。"""
    known = {slot.key for slot in frame_slots}
    unknown = sorted(set(selections) - known)
    if unknown:
        raise BadRequest(f"未知帧槽位：{'、'.join(unknown)}")
    missing = [
        slot.label.strip() or slot.key
        for slot in frame_slots
        if not (selections.get(slot.key) or "").strip()
    ]
    if missing:
        raise BadRequest(f"请为每个帧插槽选择候选帧：{'、'.join(missing)}")
    ids = [str(selections[slot.key]).strip() for slot in frame_slots]
    resolver = get_frame_reference_resolver()
    infos = await resolver.resolve(session, actor.id, ids)
    now = utcnow()
    fills: dict[str, FilledSlot] = {}
    for slot in frame_slots:
        candidate_id = str(selections[slot.key]).strip()
        info = infos.get(candidate_id)
        label = slot.label.strip() or slot.key
        if info is None:
            raise BadRequest(f"帧插槽「{label}」选择的候选帧不存在或已失效")
        if info.owner_id != actor.id:
            raise Forbidden(f"无权使用帧插槽「{label}」选择的候选帧")
        if info.template_key != spec_key or info.template_version != version:
            raise BadRequest(f"帧插槽「{label}」选择的候选帧不属于当前模板版本")
        if info.frame_slot_key != slot.key:
            raise BadRequest(f"帧插槽「{label}」选择的候选帧与该帧槽位不匹配")
        if info.status != "succeeded":
            raise BadRequest(f"帧插槽「{label}」选择的候选帧尚未生成成功")
        if info.batch_status in ("expired", "discarded"):
            raise BadRequest(f"帧插槽「{label}」选择的候选帧批次已失效")
        expires = info.expires_at
        if expires is not None and expires.tzinfo is None:
            expires = expires.replace(tzinfo=UTC)
        if expires is not None and expires <= now:
            raise BadRequest(f"帧插槽「{label}」选择的候选帧已过期")
        fills[slot.key] = FilledSlot(
            slot_key=slot.key,
            assets=(
                FilledAsset(
                    asset_id=info.id,
                    kind="image",
                    name=label,
                ),
            ),
        )
    return fills


def _checked_overrides(model_id: str, overrides: Mapping[str, Any]) -> dict[str, Any]:
    """校验使用者的运行时参数选择。

    只接受模型 schema 里标了 `userSelectable` 的键：其余键要么是作者写死的
    （模板参数），要么模型根本不认 —— 两种都不该由使用者在这里传。
    值按 schema 收敛（枚举必须落在 options 内），非法值当场 400。
    """
    catalog = model_catalog()
    model = catalog.get(model_id)
    if model is None:
        raise BadRequest(f"模型不存在或未启用：{model_id}")
    schema = dict(model.param_schema or {})

    unknown = sorted(key for key in overrides if key not in schema)
    if unknown:
        raise BadRequest(
            f"模型 {model_id} 没有这些参数：{'、'.join(unknown)}",
            details={"unknownParams": unknown},
        )
    locked = sorted(
        key
        for key in overrides
        if not (isinstance(schema.get(key), dict) and schema[key].get("userSelectable"))
    )
    if locked:
        raise BadRequest(
            f"这些参数由模板作者设置，使用时不能改：{'、'.join(locked)}",
            details={"lockedParams": locked},
        )

    # 值的收敛交给 `core.param_schema.resolve_params` —— 与生图、任务受理
    # 那两条链**同一份**代码。两份实现一旦漂移，症状是「同一个参数在两条
    # 路径上接受不同的值」。
    #
    # 只把使用者真选了的键喂进去：schema 里那些**没选**的参数如果也传进去，
    # `resolve_params` 会把它们的默认值补齐 —— 那等于使用者替作者做了决定。
    subset = {key: dict(schema[key]) for key in overrides}  # type: ignore[misc]
    return dict(resolve_params(model_id, subset, overrides))


def _slot_core(row: TemplateSpecSlot) -> InputSlot:
    return InputSlot(
        key=row.slot_key,
        type=row.type,  # type: ignore[arg-type]
        binding=row.binding,  # type: ignore[arg-type]
        ref_mode=row.ref_mode,  # type: ignore[arg-type]
        min_count=row.min_count,
        max_count=row.max_count,
        label=row.label,
        asset_id=row.asset_id,
        tag_ids=tuple(_slot_tag_ids(row)),
        filled_text=row.filled_text or "",
        empty_text=row.empty_text or "",
        # 漏了它读出来恒为 False（2026-11-27 补）。今天编译链不消费这个字段，
        # 但「读出来恒为 false」是埋雷：将来谁在编译路径上判它就会踩坑。
        empty_text_from_anchor=row.empty_text_from_anchor,
        position=row.position,
        frame=_frame_core(row.frame),
    )


async def _fills(
    session: AsyncSession,
    actor: CurrentUser,
    spec: TemplateSpec,
    values: Mapping[str, Sequence[str]],
    *,
    model: ModelSummary | None = None,
) -> dict[str, FilledSlot]:
    """把「用户填的 id」翻译成编译需要的 `FilledSlot`。

    素材事实只从端口取：单资产走 `get_many` / `readable_ids`。这一层不查表、
    不猜类型。
    """
    lookup = get_library_lookup()
    durations = model.reference_durations if model is not None else {}
    duration_totals = {"video": 0.0, "audio": 0.0}
    known = {slot.key for slot in spec.slots}
    unknown = sorted(set(values) - known)
    if unknown:
        # 页面停在旧版本 / 槽位已删 / 调用方拼错 key：静默忽略会让用户挑的素材
        # 完全不生效（可选槽位还会用 empty_text 照常生成）。
        raise BadRequest(
            f"未知槽位：{'、'.join(unknown)}；请刷新模板后再填写"
        )
    planned: list[tuple[InputSlot, list[str]]] = []
    for slot in spec.slots:
        chosen = [item for item in values.get(slot.key, ()) if item]
        # 固定槽位取 spec 里的 id，用户槽位按挑选顺序。
        asset_ids = [slot.asset_id] if slot.binding == "fixed" and slot.asset_id else chosen
        if asset_ids:
            planned.append((slot, asset_ids))
    if not planned:
        return {}
    # 一次取齐：20 个槽位逐个查库是 40 次往返，而素材事实本来就能批量拿。
    all_ids = [item for _, ids in planned for item in ids]
    refs = await lookup.get_many(session, all_ids)
    readable = await lookup.readable_ids(session, actor, all_ids)
    fills: dict[str, FilledSlot] = {}
    for slot, asset_ids in planned:
        missing = [item for item in asset_ids if item not in refs]
        if missing:
            raise BadRequest(f"槽位「{slot.label or slot.key}」的素材不存在：{'、'.join(missing)}")
        denied = [item for item in asset_ids if item not in readable]
        if denied:
            if slot.binding == "fixed" and slot.asset_id in denied:
                # fixed 槽位在编译期必须等于 slot.asset_id（core/template_spec/compile.py
                # 的 _assets_of），复用者**无法**自己换一张 —— 所以这条不是
                # 「你没权限」那种自己能解决的事，得说清该找谁、怎么改。
                raise BadRequest(
                    f"槽位「{slot.label or slot.key}」是模板作者固定好的素材，"
                    f"但它对其他人不可见：{'、'.join(denied)}。"
                    "请让作者把这条素材移进案例池或改成团队可见后再用。"
                )
            raise BadRequest(f"槽位「{slot.label or slot.key}」的素材无权访问：{'、'.join(denied)}")
        for item in asset_ids:
            ref = refs[item]
            kind = str(ref.kind)
            if kind in duration_totals and ref.duration_ms:
                duration_totals[kind] = check_reference_duration(
                    kind_label="视频" if kind == "video" else "音频",
                    label=ref.name or item,
                    seconds=ref.duration_ms / 1000,
                    limit=durations.get(kind),
                    accumulated=duration_totals[kind],
                    prefix=f"槽位「{slot.label or slot.key}」：",
                )
        fills[slot.key] = FilledSlot(
            slot_key=slot.key,
            assets=tuple(
                FilledAsset(
                    asset_id=item,
                    kind=str(refs[item].kind),
                    name=refs[item].name,
                )
                for item in asset_ids
            ),
        )
    return fills


def _compile_out(
    version: int,
    compiled: CompiledRequest,
    spec: TemplateSpec,
    fills: Mapping[str, FilledSlot],
) -> SpecCompileOut:
    slots: list[CompiledSlotOut] = []
    for slot in ordered_slots(spec):
        tokens = compiled.slot_tokens.get(slot.key, ())
        if not tokens:
            continue
        assets = fills.get(slot.key)
        slots.append(
            CompiledSlotOut(
                key=slot.key,
                tokens=list(tokens),
                asset_ids=[asset.asset_id for asset in assets.assets] if assets else [],
            )
        )
    return SpecCompileOut(
        version=version,
        model=compiled.model,
        prompt=compiled.prompt,
        params=dict(compiled.params),
        reference_library_ids=list(compiled.reference_ids),
        text_library_ids=list(compiled.text_ids),
        frame_reference_ids=list(compiled.frame_reference_ids),
        slots=slots,
    )
