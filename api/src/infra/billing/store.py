"""只追加的事件写入：幂等、差额修正、独立事务。

写事件**不能**和任务状态更新共用事务：任务已经成功落库，计费事件写失败
不该把任务回滚成失败。本模块自己只吞一种失败——**并发同键**（唯一约束上的
`IntegrityError` 说明这条已被别的 worker 写下，回滚即可）；其它数据库错误
照常抛出，由调用方决定怎么记日志。
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from core.logging import get_logger
from core.ports.billing import BillingSample
from db.billing_events import GenerationChargeEvent
from db.session import get_session_factory
from infra.billing import rates
from infra.billing.normalize import to_amount_fen

logger = get_logger(__name__)

#: **驱动能上报**的 `stage`。`correction` 刻意不在这里：它只由本模块从「同键异值」的
#: 结算差额合成。让它过关等于把差额语义交给调用方——任何一条 runtime 造出来的
#: `BillingSample(stage="correction")` 都会以基础行的身份落库，谁也不再核对金额。
ALLOWED_STAGES = frozenset({"estimate", "settled", "refund"})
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


def _event_row(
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
    kind: str,
    raw_value: Decimal,
    raw_unit: str,
    rate_snapshot: Decimal | None,
    external_ref: str | None,
    occurred_at: datetime,
    stage: str,
    amount_fen: int | None,
    idempotency_key: str,
) -> GenerationChargeEvent:
    """一条事件行的**唯一**构造点：基础行与差额修正行都从这里出去。

    两处各写一遍这 20 个字段时，将来给事件表加列只会改一处：另一条路径要么静默
    写 NULL（列有默认值），要么撞 NOT NULL（列没有）。共享字段在这里只声明一次，
    两种行的差别只剩 `stage` / `amount_fen` / `idempotency_key` 三个入参。
    """
    return GenerationChargeEvent(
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
        kind=kind,
        stage=stage,
        raw_value=raw_value,
        raw_unit=raw_unit,
        rate_snapshot=rate_snapshot,
        amount_fen=amount_fen,
        external_ref=external_ref,
        occurred_at=occurred_at,
        idempotency_key=idempotency_key,
    )


async def _commit_ignoring_duplicate(session: AsyncSession, *, key: str) -> bool:
    """并发同键撞上唯一约束：回滚并返回 False（成功提交返回 True）。

    另一条事务写的是否「同一份事实」不能在这里假设：同键异值时调用方必须重读并
    按差额修正规则处理（审查 P2-15）；同键同值才是正常重放。别的数据库错误
    （连接断、列宽拒收…）不属于这种情况，照常抛给调用方。

    这张表上一次单行插入能触发的唯一约束只有 `idempotency_key`，其余 NOT NULL
    列都由上面的校验与 dataclass 保证非空，所以把 `IntegrityError` 整体当作
    「重复」不会掩盖别的写失败。
    """
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        logger.info("幂等键已被并发写入，本条事件跳过 key=%s", key[:80])
        return False
    return True


async def _settled_total(session: AsyncSession, *, key: str) -> int | None:
    """同键族（首条结算 + 已落库的修正）的净额；任一条未知则整体未知。

    只对着首条结算值算差额，第三次的修正就会把净额算错（净额是求和，不是覆盖）。

    前缀必须 `autoescape`：`external_ref` 里一个 `_` / `%` 在 LIKE 里就是通配符，
    会把邻居任务的修正行也算进来，净额与差额一起走歪。SQL 这一层仍只是**粗筛**，
    族成员最终由下面的大小写敏感判定定案。
    """
    prefix = f"{key}{_CORRECTION_MARK}"
    rows = (
        await session.execute(
            select(
                GenerationChargeEvent.idempotency_key,
                GenerationChargeEvent.amount_fen,
            ).where(
                or_(
                    GenerationChargeEvent.idempotency_key == key,
                    GenerationChargeEvent.idempotency_key.startswith(prefix, autoescape=True),
                )
            )
        )
    ).all()
    amounts = [
        amount
        for row_key, amount in rows
        # `LIKE` 的 ASCII 大小写折叠是方言相关的（sqlite 折叠 → 查 `E7` 会捞到 `e7`
        # 的行；PostgreSQL 不折叠），测试库与生产库会给出不同的净额。而净额是钱，
        # 所以按 SQL 的结果再用大小写敏感的 `startswith` 筛一遍。
        if row_key == key or row_key.startswith(prefix)
    ]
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

    committed = False
    for attempt in range(2):
        async with get_session_factory()() as session:
            existing = await session.scalar(
                select(GenerationChargeEvent).where(
                    GenerationChargeEvent.idempotency_key == key
                )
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
                # 修正 = 「新值 − 已落库净额」，而**新值必须用当初的比例**：运维在结算与
                # 修正之间改过比例时，拿当前比例算等于把整单按新价重新定价，违反「扣费时
                # 快照比例，历史不重算」。只有基础行没有快照（结算时未配比例、之后才补上）
                # 才退回当前比例 —— 那时没有可沿用的历史值。
                correction_rate = rate if sample.kind == "credits" else None
                correction_amount = amount
                if sample.kind == "credits" and existing.rate_snapshot is not None:
                    correction_rate = existing.rate_snapshot
                    correction_amount = to_amount_fen(sample, correction_rate)
                settled = await _settled_total(session, key=key)
                if settled is None or correction_amount is None:
                    # 金额未知时不能把 `None` 当 0 算差额：那会写出一条看着合理的错数字。
                    logger.warning(
                        "结算差额无法计算（金额未知），未追加 correction "
                        "task=%s provider=%s ref=%s",
                        task_id,
                        provider,
                        sample.external_ref,
                    )
                    return
                delta = correction_amount - settled
                if delta == 0:
                    return
                session.add(
                    _event_row(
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
                        raw_value=sample.value,
                        raw_unit=sample.unit,
                        # 快照记实际定价用的比例，不是「此刻」的比例：这一行日后被审计时，
                        # 差额与比例必须对得上。
                        rate_snapshot=correction_rate,
                        external_ref=sample.external_ref,
                        occurred_at=now,
                        stage="correction",
                        amount_fen=delta,
                        idempotency_key=correction_key,
                    )
                )
                await _commit_ignoring_duplicate(session, key=correction_key)
                return

            session.add(
                _event_row(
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
                    raw_value=sample.value,
                    raw_unit=sample.unit,
                    rate_snapshot=rate,
                    external_ref=sample.external_ref,
                    occurred_at=now,
                    stage=sample.stage,
                    amount_fen=amount,
                    idempotency_key=key,
                )
            )
            committed = await _commit_ignoring_duplicate(session, key=key)
            if committed:
                break
            # 并发同键：另一事务先落了基础行。同键同值是正常重放；同键异值且阶段
            # 为 settled 时必须重读并补差额修正，不能当「重复」吞掉（审查 P2-15）。
            if attempt == 1:
                return
    if committed:
        logger.debug("计费事件已落库 task=%s stage=%s amount=%s", task_id, sample.stage, amount)
