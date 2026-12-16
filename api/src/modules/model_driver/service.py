"""统一生成门面：`core/ports/model_generation` 的实现。

下游模块通过这里提交 / 查询 / 取消 / 挑模型，不需要知道驱动文件、模型路由、
任务表，也不需要自己实现 `GenerationStore`。每次提交落一行 `driver_jobs` 后
交给 `generation.runner` 编排，所以队列、轮询、退避重试、墙钟超时、启动恢复
与 `generation` 现有能力完全一致。
"""

from __future__ import annotations

from datetime import UTC, datetime

from core.audit import record as audit
from core.context import CurrentUser
from core.exceptions import (
    BadRequest,
    Conflict,
    Forbidden,
    InvalidState,
    NotFound,
    NotImplementedFeature,
    UpstreamError,
)
from core.logging import get_logger
from core.param_schema import resolve_params
from core.ports.model_generation import (
    DriverSummary,
    GenerationTicket,
    ModelSummary,
    SubmitSpec,
)
from core.reference_limits import ReferenceDuration
from db.session import get_session_factory
from generation.runner import get_runner
from infra import get_model_router
from infra.ai.base import Capability, reference_limits_of
from modules.model_driver.kit.submission_guard import abandon_receipt
from modules.model_driver.models import (
    KIND_MODEL_DRIVER,
    STATUS_CANCELLED,
    TERMINAL_STATUSES,
    DriverJob,
    encode_request,
)
from modules.model_driver.permissions import (
    PERM_CANCEL_ANY,
    PERM_READ_ALL,
    PERM_RETRY_ANY,
)
from modules.model_driver.registry import driver_summaries, ensure_drivers_registered

logger = get_logger(__name__)

STATUS_FAILED = "failed"
#: 参考素材（内联 data URI）合计上限。多图合成一次发四张，
#: 单张 2MB 左右就接近这个数了；再大应该先压图，而不是把请求体撑到几十 MB。
MAX_INLINE_REFERENCES_BYTES = 12 * 1024 * 1024
STATUS_QUEUED = "queued"


#: 框架/驱动侧读取、但不由模型 `param_schema` 声明的键：统一门面必须原样保留。
#: 静默丢弃会让 libtv 走「全新空素材工作区」，用户素材被忽略而照常计费。
_FRAMEWORK_PARAM_KEYS = frozenset(
    {"archiveRunId", "referenceKeys", "sourceUrl", "width", "height"}
)


class ModelGenerationFacade:
    @staticmethod
    def _ticket(job: DriverJob) -> GenerationTicket:
        return GenerationTicket(
            task_id=job.id,
            model=job.model,
            capability=job.capability,
            status=job.status,
            progress=job.progress,
            external_id=job.external_id,
            output_url=job.output_url,
            cover_url=job.cover_url or None,
            error=job.error_message,
            owner_id=job.owner_id,
            source=job.source,
            submit_attempts=job.submit_attempts,
            created_at=job.created_at,
        )

    async def submit(self, request: SubmitSpec) -> GenerationTicket:
        if not request.model.strip() or not request.prompt.strip():
            raise BadRequest("model 与 prompt 不能为空")

        ensure_drivers_registered()
        spec = get_model_router().resolve(request.model)
        if spec is None:
            raise BadRequest(f"未知模型 {request.model!r}，请先查模型目录")

        # 参数校验不能靠驱动自觉：门面是通用入口，不认识任何具体字段，
        # 但**知道**每个模型声明了什么。漏了这道检查，`{"count": 4}` 遇到
        # 只支持 1 张的驱动会被上游静默裁成 1 张（只计费 1 张、也不报错），
        # 未声明的键则被静默丢弃——两种都让用户以为改的值生效了。
        raw_params = dict(request.params)
        params = resolve_params(spec.id, spec.param_schema or {}, raw_params)
        # 保留框架键：它们不在 schema 里，但驱动构建请求时要用。
        for key in _FRAMEWORK_PARAM_KEYS:
            if key in raw_params and key not in params:
                params[key] = raw_params[key]

        # 参考图张数同理：`max_references` 是模型声明的契约，**这条链上没人
        # 校验它**——生图那条链在 `ImageService._resolve_references` 里拦，
        # 统一门面是自己开的口子，绕过去就等于没有上限。
        # 超量的参考图会被驱动静默截断（只算前 N 张），用户以为 5 张都生效了。
        references = tuple(url for url in request.reference_urls if url.strip())
        limit = max(0, spec.max_references)
        if references and limit == 0:
            raise BadRequest(
                f"模型 {spec.label} 不支持参考图（纯文生图），请换一个支持图生图 / 多图合成的模型"
            )
        if len(references) > limit:
            raise BadRequest(
                f"模型 {spec.label} 最多接受 {limit} 张参考图，本次传了 {len(references)} 张"
            )

        # 参考素材只收**内联 data: URI**，不收 http(s) 地址（2026-11-15）。
        #
        # 收地址等于让服务端/供应商替调用方去取一个我们判不了归属的资源：
        # 我们自己的预签名链接一旦被转发（前端日志、聊天记录、工单），
        # 拿到它的人就能让供应商把那件私有素材「复制」成一张新图，
        # 绕开共享审批。而 `task` / `image` 两条链的参考素材都是先按资产 id
        # 校验可读性、再在本地展开成 data URI 发出去的——统一门面没有理由例外。
        #
        # 代价是请求体变大：`image` 那条链一直如此（多图合成就是这么发的），
        # 所以用总量上限兜住，别让一条请求把 `driver_jobs.params_json` 撑爆。
        total_bytes = 0
        for reference in references:
            if not reference.startswith("data:"):
                raise BadRequest(
                    "参考素材只接受 data: URI：地址形态无法校验归属，"
                    "请先用资产库的素材（图生图/多图合成）或自己内联后再提交"
                )
            total_bytes += len(reference)
        if total_bytes > MAX_INLINE_REFERENCES_BYTES:
            raise BadRequest(
                f"参考素材合计 {total_bytes // (1024 * 1024)}MB，"
                f"超过上限 {MAX_INLINE_REFERENCES_BYTES // (1024 * 1024)}MB"
            )

        job = DriverJob(
            name=(request.name.strip() or request.prompt.strip()[:60] or "统一生成"),
            prompt=request.prompt,
            # 落 **id** 而不是调用方传进来的原串：路由支持按 label（中文名）解析，
            # 但原串透传给上游只会 404「不认这个模型」（agnes/bailian 都如此）。
            model=spec.id,
            capability=spec.capability.value,
            params_json=encode_request(params, references),
            source=request.source[:64],
            owner_id=request.owner_id,
        )
        factory = get_session_factory()
        async with factory() as session:
            session.add(job)
            await session.flush()
            ticket = self._ticket(job)
            await session.commit()

        # 落库成功后才入队：进程被杀时恢复器会从 driver_jobs 里把 queued 捞回来。
        await get_runner().dispatch(KIND_MODEL_DRIVER, ticket.task_id)
        return ticket

    async def query(self, task_id: str, actor: CurrentUser) -> GenerationTicket | None:
        """查任务详情。

        归属按 `model_driver:read:all` 判定，与 `task` / `image` 同口径：
        `model_driver:read` 只表示「能进这个模块」，不代表能看别人的任务
        ——详情里带着 `externalId`（供应商任务号）与预签名产物直链，
        能让不相干的人翻到。
        """
        async with get_session_factory()() as session:
            job = await session.get(DriverJob, task_id)
            if job is None:
                return None
            if job.owner_id != actor.id and not actor.has(PERM_READ_ALL):
                raise Forbidden("无权查看他人的生成任务")
            return self._ticket(job)

    async def cancel(
        self, task_id: str, actor: CurrentUser
    ) -> GenerationTicket | None:
        """取消任务。

        已提交到供应商的会真的调驱动 `cancel`，会**影响别人正在跑的任务**，
        所以归属按 `model_driver:cancel:any` 判，不认 `read:all`。
        """
        async with get_session_factory()() as session:
            job = await session.get(DriverJob, task_id)
            if job is None:
                return None
            if job.owner_id != actor.id and not actor.has(PERM_CANCEL_ANY):
                raise Forbidden("无权取消他人的生成任务")
            if job.status in TERMINAL_STATUSES:
                raise Conflict(f"任务已结束（{job.status}），不能取消")
            # 「提交已经发出、任务号还没回来」的窗口里取消是**做不到**的：
            # 供应商可能已受理并计费，而我们手上没有号可以取消、也不能继续轮询。
            # 与其静默把本地置成已取消（远端还在跑），不如让调用方等一下再来。
            if not job.external_id and job.submit_attempts > 0:
                raise Conflict(
                    "任务正在提交中（已发出请求、尚未拿到供应商任务号），"
                    "此刻取消可能造成供应商侧继续计费却无法停止；请稍后重试"
                )

            # 已经提交到供应商的要真的调驱动的 cancel；没提交的只需改本地状态。
            if job.external_id:
                provider = get_model_router().provider_for(job.model)
                try:
                    await provider.cancel(job.external_id)
                except NotImplementedFeature as exc:
                    # 能力缺失不是「这一次失败」：501 让前端别给重试按钮，
                    # 本地保持 running（上游还在跑，假装取消会误导用户）。
                    await self._audit_cancel(
                        actor,
                        job,
                        outcome="unsupported",
                        error=str(exc),
                    )
                    raise
                except Exception as exc:  # noqa: BLE001 - 供应商拒绝取消要报给调用方
                    await self._audit_cancel(
                        actor, job, outcome="failed", error=str(exc)
                    )
                    raise BadRequest(f"供应商取消失败：{exc}") from exc

            job.status = STATUS_CANCELLED
            job.finished_at = datetime.now(tz=UTC)
            ticket = self._ticket(job)
            await session.commit()
            await self._audit_cancel(actor, job, outcome="cancelled")
            return ticket

    async def _audit_cancel(
        self,
        actor: CurrentUser,
        job: DriverJob,
        *,
        outcome: str,
        error: str = "",
    ) -> None:
        """取消直接影响别人正在花的钱：成功、失败、不支持都要留痕。"""
        await audit(
            "model_driver.cancel",
            actor_id=actor.id,
            target_type="driver_job",
            target_id=job.id,
            detail={
                "outcome": outcome,
                "model": job.model,
                "externalId": job.external_id,
                **({"error": error[:200]} if error else {}),
            },
        )

    async def retry(
        self, task_id: str, actor: CurrentUser, *, confirm_charged: bool = False
    ) -> GenerationTicket:
        """人工自救出口：把 failed 复位成 queued 并重新投递。

        与 `modules/image/service.py::retry` 同一口径：带 external_id **或**
        `submit_attempts>0` 的失败都说明供应商可能已受理并计费，默认拒绝，
        必须显式 `confirmCharged=true`。失败也必须清 `submit_attempts`，否则
        `runner` 会把它判成「提交结果未知」再次置死。

        重试是**花钱**的动作，替别人重跑要额外的 `model_driver:retry:any`：
        `model_driver:read` 只表示能进这个模块，不代表能拿别人的额度再跑一次。
        """
        async with get_session_factory()() as session:
            job = await session.get(DriverJob, task_id)
            if job is None:
                raise NotFound("生成任务不存在")
            if job.owner_id != actor.id and not actor.has(PERM_RETRY_ANY):
                raise Forbidden("无权重试他人的生成任务")
            if job.status != STATUS_FAILED:
                raise InvalidState("仅失败的生成任务可以重试")
            previous_external_id = job.external_id
            previous_attempts = job.submit_attempts or 0
            previous_error = job.error_message or ""
            # 两种证据都表示「可能已计费」：任务号，或提交意图已落库但结果未知。
            # 后者被 `abandon_receipt` 覆盖后连证据都不剩，必须先要求确认。
            possibly_charged = bool(previous_external_id) or previous_attempts > 0
            if possibly_charged and not confirm_charged:
                proof = (
                    f"任务号 {previous_external_id}"
                    if previous_external_id
                    else f"已尝试提交 {previous_attempts} 次、结果未知"
                )
                raise InvalidState(
                    f"该任务已提交到供应商（{proof}），可能已产生费用："
                    "请先核对结果；确认要重新生成时带 confirmCharged=true",
                    details={
                        "reason": "confirm_charged_required",
                        "confirmChargedRequired": True,
                        "externalId": previous_external_id or "",
                        "submitAttempts": previous_attempts,
                    },
                )

            # 清号之前先留凭证：记录上留一份，审计里留一份（审计会吞异常，
            # 不能只靠它）。
            job.previous_external_id = previous_external_id
            job.external_id = None
            job.submit_attempts = 0
            job.submit_mode = None
            job.status = STATUS_QUEUED
            job.progress = 0
            job.error_message = None
            job.finished_at = None
            ticket = self._ticket(job)

            # 先作废台账、再提交复位：abandon 是独立事务。失败就回滚，任务
            # 保持 failed 可再次重试；不能在 commit 后才作废，否则一次 DB
            # 抖动会留下「已 queued 但永不派发」的半死任务。
            try:
                await abandon_receipt(task_id)
            except Exception:  # noqa: BLE001 - 台账不可用时拒绝这次重试
                logger.exception("重试前作废提交台账失败 id=%s", task_id)
                await session.rollback()
                raise UpstreamError("提交台账暂时不可用，请稍后重试") from None
            await session.commit()

        await audit(
            "model_driver.retry",
            actor_id=actor.id,
            target_type="model_driver_job",
            target_id=ticket.task_id,
            detail={
                "previousExternalId": previous_external_id,
                "previousSubmitAttempts": previous_attempts,
                "previousError": previous_error,
                "confirmedCharged": confirm_charged,
            },
        )
        await get_runner().dispatch(KIND_MODEL_DRIVER, ticket.task_id)
        return ticket

    def models(self, capability: str = "") -> tuple[ModelSummary, ...]:
        """给下游挑模型用：过滤 `internal=True`。

        统一门面**仍然**接受内部模型 id（替换链可以从这里提交，它自己带
        `archiveRunId`）；只是不主动把它们列进「可选清单」，否则下游按清单
        选一个、提交时被「调用档案标识不匹配」挡回来，错得毫无线索。
        """
        ensure_drivers_registered()
        try:
            wanted = Capability(capability) if capability else None
        except ValueError as exc:
            raise BadRequest(f"未知能力 {capability!r}") from exc
        return tuple(
            ModelSummary(
                id=spec.id,
                label=spec.label,
                capability=spec.capability.value,
                provider=spec.provider,
                param_schema=dict(spec.param_schema),
                description=spec.description,
                max_references=spec.max_references,
                reference_durations=self._reference_durations(spec.id),
                replacement=spec.replacement,
                aliases=spec.aliases,
            )
            for spec in get_model_router().public_models(wanted)
        )

    @staticmethod
    def _reference_durations(model_id: str) -> dict[str, ReferenceDuration]:
        router = get_model_router()
        try:
            provider = router.provider_for(model_id, allow_fallback=False)
        except Exception:  # noqa: BLE001 - 目录不因装配异常整体失败
            return {}
        durations: dict[str, ReferenceDuration] = {}
        for kind, limit in reference_limits_of(provider, model_id).items():
            if limit.min_seconds or limit.max_seconds or limit.max_total_seconds:
                durations[kind] = ReferenceDuration(
                    min_seconds=limit.min_seconds,
                    max_seconds=limit.max_seconds,
                    max_total_seconds=limit.max_total_seconds,
                )
        return durations

    def drivers(self) -> tuple[DriverSummary, ...]:
        return driver_summaries()
