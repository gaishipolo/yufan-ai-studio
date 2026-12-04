"""只追加的事件写入：幂等、差额修正、独立事务。

写事件**不能**和任务状态更新共用事务：任务已经成功落库，计费事件写失败
只该记日志，不该把任务回滚成失败。
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.logging import get_logger
from core.ports.billing import BillingSample
from db.billing_events import GenerationChargeEvent
from db.session import get_session_factory
from infra.billing import rates
from infra.billing.normalize import to_amount_fen

logger = get_logger(__name__)

#: 事件表 `stage` 列的合法取值。`correction` 只由本模块从「同键异值」的结算差额合成，
#: 驱动永远不该直接上报它——所以白名单在这里守，而不是放宽 `BillingStage`。
ALLOWED_STAGES = frozenset({"estimate", "settled", "refund", "correction"})
#: 事件表 `kind` 列的合法取值。
ALLOWED_KINDS = frozenset({"credits", "money"})
#: 幂等键列宽（`db.billing_events.idempotency_key` 是 `String(255)`）。
IDEMPOTENCY_KEY_MAX = 255
#: `external_ref` 列宽（`db.billing_events.external_ref` 是 `String(128)`）。
EXTERNAL_REF_MAX = 128

_CORRECTION_MARK = ":correction:"


def _validate(*, stage: str, kind: str) -> None:
    """拼错的 `stage` 会让事件静默掉出「净额」公式，比抛异常危险得多。"""
    if stage not in ALLOWED_STAGES:
        raise ValueError(f"非法的计费事件 stage={stage!r}，允许值：{sorted(ALLOWED_STAGES)}")
    if kind not in ALLOWED_KINDS:
        raise ValueError(f"非法的计费事件 kind={kind!r}，允许值：{sorted(ALLOWED_KINDS)}")


def _guard_key(key: str) -> str:
    """超长**必须报错**：截断会把两条不同的事件压成同一个键，幂等就变成了重复扣减。"""
    if len(key) > IDEMPOTENCY_KEY_MAX:
        raise ValueError(
            f"幂等键长度 {len(key)} 超过列宽 {IDEMPOTENCY_KEY_MAX}，拒绝截断：{key!r}"
        )
    return key


def _guard_ref(ref: str | None) -> None:
    """`external_ref` 超长**必须报错**：它直接落列，截断会把两个供应商任务并成一个。

    键长校验守不住这段：129–255 字符的引用拼出的幂等键并没超 255，于是 sqlite
    默默收下、PostgreSQL 整条拒收（`String(128)`）。那个空隙由这里补。
    """
    if ref is not None and len(ref) > EXTERNAL_REF_MAX:
        raise ValueError(
            f"external_ref 长度 {len(ref)} 超过列宽 {EXTERNAL_REF_MAX}，拒绝截断：{ref[:32]!r}…"
        )


def _idempotency_key(*, provider: str, task_id: str, sample: BillingSample) -> str:
    ref = sample.external_ref or task_id
    key = f"{provider}:{ref}:{sample.kind}:{sample.stage}"
    # 同一 `external_ref` 下可能有多笔退款，只靠上面四项会撞键，必须再拼事件序号。
    if sample.event_seq:
        key = f"{key}:{sample.event_seq}"
    return key


def _correction_key(*, key: str, sample: BillingSample) -> str:
    """确定性后缀：同值重放被忽略、异值再追加一条差额。

    随机后缀等于没有幂等——同一条修正重放会再冲减一次。
    """
    return f"{key}{_CORRECTION_MARK}{sample.value}:{sample.unit}"


async def _settled_total(session: AsyncSession, *, key: str) -> int | None:
    """同键族（首条结算 + 已落库的修正）的净额；任一条未知则整体未知。

    只对着首条结算值算差额，第三次的修正就会把净额算错（净额是求和，不是覆盖）。

    前缀必须 `autoescape`：`external_ref` 里一个 `_` / `%` 在 LIKE 里就是通配符，
    会把邻居任务的修正行也算进来，净额与差额一起走歪。
    """
    amounts = (
        await session.scalars(
            select(GenerationChargeEvent.amount_fen).where(
                or_(
                    GenerationChargeEvent.idempotency_key == key,
                    GenerationChargeEvent.idempotency_key.startswith(
                        f"{key}{_CORRECTION_MARK}", autoescape=True
                    ),
                )
            )
        )
    ).all()
    if any(amount is None for amount in amounts):
        return None
    return sum(amount for amount in amounts if amount is not None)


async def append_event(
    *,
    source: str,
    task_id: str,
    owner_id: str,
    provider: str,
    model: str | None,
    template_key: str | None,
    template_version: str | None,
    template_name: str | None,
    billing_mode: str | None,
    task_state: str | None,
    sample: BillingSample,
    occurred_at: datetime | None = None,
) -> None:
    _validate(stage=sample.stage, kind=sample.kind)
    _guard_ref(sample.external_ref)
    if sample.stage == "refund" and not sample.event_seq:
        # 没有消歧位就分不清「重放」与「第二笔退款」；重复冲减会静默低估花费。
        # 漏记一次退款只会让花费偏高，可由对账任务带流水号补回。
        logger.warning(
            "退款样本缺少 event_seq，未落库 task=%s provider=%s ref=%s",
            task_id,
            provider,
            sample.external_ref,
        )
        return

    rate = rates.credit_rate(provider) if sample.kind == "credits" else None
    amount = to_amount_fen(sample, rate)
    key = _guard_key(_idempotency_key(provider=provider, task_id=task_id, sample=sample))
    now = occurred_at or datetime.now(tz=UTC)

    async with get_session_factory()() as session:
        existing = await session.scalar(
            select(GenerationChargeEvent).where(GenerationChargeEvent.idempotency_key == key)
        )
        if existing is not None:
            if existing.raw_value == sample.value and existing.raw_unit == sample.unit:
                return
            if sample.stage != "settled":
                # 预估 / 退款不覆盖已落库的结算值，避免把净额改乱。
                return
            correction_key = _guard_key(_correction_key(key=key, sample=sample))
            # 已知局限：修正键按「值」去重，表达不了「回到一个见过的值」——A→B→A 时
            # 第三次上报会撞上 `correction:A` 而按重放忽略，净额停在 B。v1 接受；
            # 真要纠偏只能靠对账任务，用供应商的交易流水号重放（那会换一条键）。
            already = await session.scalar(
                select(GenerationChargeEvent.id).where(
                    GenerationChargeEvent.idempotency_key == correction_key
                )
            )
            if already is not None:
                return
            settled = await _settled_total(session, key=key)
            if settled is None or amount is None:
                # 金额未知时不能把 `None` 当 0 算差额：那会写出一条看着合理的错数字。
                logger.warning(
                    "结算差额无法计算（金额未知），未追加 correction task=%s provider=%s ref=%s",
                    task_id,
                    provider,
                    sample.external_ref,
                )
                return
            delta = amount - settled
            if delta == 0:
                return
            _validate(stage="correction", kind=sample.kind)
            session.add(
                GenerationChargeEvent(
                    source=source,
                    task_id=task_id,
                    owner_id=owner_id,
                    provider=provider,
                    model=model,
                    template_key=template_key,
                    template_version=template_version,
                    template_name=template_name,
                    billing_mode=billing_mode,
                    task_state=task_state,
                    kind=sample.kind,
                    stage="correction",
                    raw_value=sample.value,
                    raw_unit=sample.unit,
                    rate_snapshot=rate,
                    amount_fen=delta,
                    external_ref=sample.external_ref,
                    occurred_at=now,
                    idempotency_key=correction_key,
                )
            )
            await session.commit()
            return

        session.add(
            GenerationChargeEvent(
                source=source,
                task_id=task_id,
                owner_id=owner_id,
                provider=provider,
                model=model,
                template_key=template_key,
                template_version=template_version,
                template_name=template_name,
                billing_mode=billing_mode,
                task_state=task_state,
                kind=sample.kind,
                stage=sample.stage,
                raw_value=sample.value,
                raw_unit=sample.unit,
                rate_snapshot=rate,
                amount_fen=amount,
                external_ref=sample.external_ref,
                occurred_at=now,
                idempotency_key=key,
            )
        )
        await session.commit()
    logger.debug("计费事件已落库 task=%s stage=%s amount=%s", task_id, sample.stage, amount)
