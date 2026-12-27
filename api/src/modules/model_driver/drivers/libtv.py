"""LibTV 驱动：视频模型（自动载入，不写 `AI_PROVIDERS`）。

整体迁移后本模块同时拥有模型声明、Provider **和**执行器：
`modules/model_driver/libtv/` 里是监督进程、状态模型与固定版 Node 适配器，
子进程以 `-m modules.model_driver.libtv.process` 启动，`runtime/vendor`
按模块自身位置定位。

调用方（`modules/task` 的通用链）不许直接 import 业务模块，所以它经
`core/ports/model_generation` 拿 `execute_stage` / `VENDOR` / `RUN_LOCK`；
本文件是唯一直接调执行器的地方。
"""

from __future__ import annotations

import asyncio
import contextlib
import tempfile
from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from core.exceptions import (
    BadRequest,
    Conflict,
    NotImplementedFeature,
    RateLimited,
    UpstreamError,
)
from core.logging import get_logger
from core.ports.billing import BillingSample
from infra import get_queue, get_storage
from infra.ai.base import (
    Capability,
    GenerationProgress,
    GenerationRequest,
    GenerationState,
    ModelSpec,
    ReferenceLimit,
)
from infra.executor_output import executor_output_url
from infra.media_channel import MediaChannel
from infra.queue.base import Job
from modules.model_driver.generic_inputs import materialize
from modules.model_driver.kit.submission_guard import guarded_submit
from modules.model_driver.libtv import account as libtv_account
from modules.model_driver.libtv import executor, process
from modules.model_driver.libtv import worker as libtv_worker
from modules.model_driver.libtv.executor import (  # noqa: F401  暴露给配置巡检
    LibTvSettings,
    free_queue_enabled,
)
from modules.model_driver.libtv.models import (
    DEFAULT_LIBTV_MODEL_ID,
    LIBTV_PROFILES,
    LibTVModelProfile,
    resolve_libtv_profile,
)
from modules.model_driver.libtv.reconcile import reconcile as reconcile_state
from modules.model_driver.libtv.reconcile import release_rejected
from modules.model_driver.libtv.routes import router as libtv_routes
from modules.model_driver.libtv.schema import (
    LibTvAccountOut,
    LibTvAssetOut,
    LibTvBenefitOut,
    LibTvConsumptionItemOut,
    LibTvConsumptionOut,
    LibTvProgressIn,
    LibTvProgressOut,
    LibTvQueueItemOut,
)
from modules.model_driver.libtv.state import LibTVState
from modules.model_driver.spec import DriverMeta, JobSpec

META = DriverMeta(
    label="LibTV",
    description="Wan 3.0 / Seedance 2.x 视频生成与替换（归档输入 + 队列调度）",
    version="1.1.0",
    author="",
)

MODEL_ID = DEFAULT_LIBTV_MODEL_ID

logger = get_logger(__name__)

# --------------------------------------------------------------------- 自描述
# 框架的公共层不认识 LibTV：路由、作业、出参都归供应商自己，公共层只负责
# 收集与装配。registry 扫描 `drivers/` 时读这三个模块级常量，然后：
#   - EXTRA_ROUTES  → 挂到模块 router 上（对外仍是 /model-driver/libtv/...）
#   - EXTRA_JOBS    → 汇总成模块声明的作业清单（核对「声明了就有 handler」）
#   - EXTRA_SCHEMAS → 供应商专属出参（框架公共出参不在这里）
# 于是「加一个供应商」不需要改公共文件一行。
EXTRA_ROUTES = (libtv_routes,)
EXTRA_JOBS = (
    JobSpec(
        name=libtv_worker.JOB_DOWNLOAD,
        description="LibTV 成片下载：把上游成片拉回平台对象存储",
    ),
)
EXTRA_SCHEMAS = (
    LibTvAccountOut,
    LibTvAssetOut,
    LibTvBenefitOut,
    LibTvConsumptionItemOut,
    LibTvConsumptionOut,
    LibTvProgressIn,
    LibTvProgressOut,
    LibTvQueueItemOut,
)

#: 去字幕模型（上游 `volcano-subtitle-eraser`）：源视频来自父任务，不新建档案
DESUBTITLE_MODEL = "libtv-subtitle-eraser"

# 这些故障需要修复执行环境，再由「继续」恢复已有 task_id 的查询。
EXECUTOR_BLOCKED = frozenset(
    {
        "STALE_LOCK",
        "LOCK_CLEANUP_FAILED",
        "EXECUTOR_IO_FAILED",
        "EXECUTOR_CRASHED",
        "EXECUTOR_ENVIRONMENT_BLOCKED",
        # 发布物与清单不一致：这是「这台机器上的执行器不是这一版代码」，
        # 修法是刷新清单或停掉那个多余的 checkout，不是重试。
        "EXECUTOR_RELEASE_MISMATCH",
    }
)

def _check_billing_mode(mode: str) -> None:
    """免费队列下线后，任何非 `credits` 的提交都在花钱前拒绝。"""
    if not free_queue_enabled() and mode != "credits":
        raise BadRequest(
            "LibTV 免费队列已下线，请改用积分队列（billingMode=credits）"
        )


def _param_schema(profile: LibTVModelProfile) -> dict[str, object]:
    """按模型能力声明参数 schema（前端据此动态渲染，不写死字段）。"""
    free = free_queue_enabled()
    billing_options = ["free", "credits"] if free else ["credits"]
    billing_default = "free" if free else "credits"
    billing_description = (
        "免费队列（较慢，不扣积分）/ 积分加速（更快，消耗账号积分）。"
        "积分加速要求账号当前有生效的 0 积分权益标签，否则不会提交"
        if free
        else "积分加速（免费队列已下线）；要求账号当前有生效的 0 积分权益标签，否则不会提交"
    )
    return {
        # 键名与 `modules/task/params.py` 对齐：前端按 paramSchema 渲染，不加代码。
        "durationSec": {
            "type": "int",
            "min": profile.min_duration,
            "max": profile.max_duration,
            "step": 1,
            "default": 5,
        },
        "aspectRatio": {
            "type": "enum",
            # 与 `core.enums.AspectRatio` 对齐（`CreateTaskIn.aspectRatio` 强校验这三档）。
            "options": ["9:16", "16:9", "1:1"],
            "default": "9:16",
        },
        "resolution": {
            "type": "enum",
            "options": list(profile.resolutions),
            "default": profile.default_resolution,
            "label": "分辨率",
        },
        # 计费模式。免费队列（free）走 `params.infiniteSwitch = 0`；积分加速
        # （credits）走 `infiniteSwitch = 1` 并在请求体里关掉账号当前的 0 积分
        # 权益标签（顶层与 params 各写一份 `disableBenefitTags`）。
        #
        # 默认 `free` 是保守的那一侧：免费队列慢一点，但不误扣积分。
        #
        # `userSelectable`：这个参数**由使用模板的人选**，不该由模板作者写死。
        # 写死 = 模板作者替每个使用者决定了要不要花积分 —— 而积分是**用的人**的钱。
        # 标记后：封装页不许设它（设了就报错），模板库填表时渲染成选择控件。
        "billingMode": {
            "type": "enum",
            "options": billing_options,
            "default": billing_default,
            "label": "计费模式",
            "userSelectable": True,
            "description": billing_description,
        },
    }


def build_models() -> tuple[ModelSpec, ...]:
    """按**当前**运行时配置构建模型定义。

    不能只在 import 时算一次：`free_queue_enabled` 来自运行时配置库，
    import 发生在 resolver 加载之前，会把开关当成默认的关闭状态；启动后
    由 `refresh_models()` 再重建一次，运维页改开关时也调用它。
    """
    return (
        *(
            ModelSpec(
                id=profile.id,
                label=profile.label,
                provider="libtv",
                capability=Capability.VIDEO,
                description=profile.description,
                param_schema=_param_schema(profile),
                max_references=profile.max_references,
                # LibTV 的混合输入通道吃图片、视频与音频：图片是身份 / 商品 / 场景，
                # 视频是原片或动作参考，音频是音轨 / 口型。三类共用同一条 `mixedList`。
                reference_kinds=("image", "video", "audio"),
                # 替换链的模型：有原片 + 素材包的档案工作区，能按模板做替换。
                replacement=True,
                aliases=profile.aliases,
            )
            for profile in LIBTV_PROFILES
        ),
        ModelSpec(
            id=DESUBTITLE_MODEL,
            label="LibTV · 智能去字幕",
            provider="libtv",
            capability=Capability.VIDEO,
            description="AI 一键去除视频里的字幕（仅中英文），输入是另一条任务的成片",
            # 不给用户任何参数：源视频、宽高、时长都由父任务决定。
            # 暴露出来只会让人以为可以随便传一个 URL 进来。
            param_schema={},
            # 不进货架：它只能由「任务卡 → 智能去字幕」调用（源视频必须是某条任务的成片），
            # 出现在创建页下拉里必然缺参。
            internal=True,
        ),
    )


MODELS: tuple[ModelSpec, ...] = build_models()


def _request_ready(path: Path) -> bool:
    """`inputs/request.json` 是 upload 阶段的产物，submit 阶段必须读它。"""
    return (path / "inputs/request.json").is_file()


def _uncertain_hint(run_id: str, account: str) -> str:
    """「回执未知」时用户真正能做的事 —— 不是再点一次重试。

    文案要同时给全三样：为什么不能自动重试（可能已扣费）、去哪核对（哪个账号）、
    核对完的两个出口（解封 / 接回）。此前这里只有一句「请核对后手动重试」，
    而重试必然再撞上同一道闸门 —— 用户点十次也是同一句。
    """
    return (
        f"上游提交回执未知（账号 {account}）：请求已发出但没拿到 task_id，"
        "可能已经扣费，所以不会自动重提。请到该账号的 LibTV 记录核对后再二选一："
        f"没有这笔任务 → app libtv-reconcile {run_id} --not-submitted 解封后重试；"
        f"已有任务在跑 → app libtv-reconcile {run_id} --adopt-task <上游 task_id> 接回查询；"
        f"查结算账单自动接回 → app libtv-reconcile {run_id} --auto"
    )


async def _resolve_unknown(
    path: Path, previous: object, account: str
) -> tuple[str, str]:
    """「回执未知」时查一次消费明细：若已结算命中，直接接回查询，不再重提。

    消费流水只在成片结算后入账，排队/生成中的在途任务不会出现——因此未命中时
    一律回 `("unknown", "")` 交回人工核对，绝不自动解封重提（避免重复排队/扣费）。
    """
    from modules.model_driver.libtv import account as libtv_account

    created = getattr(previous, "created_at", None)
    try:
        verdict = await libtv_account.auto_reconcile_verdict(path, created, account)
    except UpstreamError as exc:
        logger.warning("回执未知，自动查询消费明细失败：%s", exc)
        return ("unknown", "")
    if verdict.action == "adopt":
        logger.info("回执未知，但消费明细命中上游任务 id=%s", verdict.task_id)
        return ("adopt", verdict.task_id)
    logger.warning("回执未知且无法自动判断（%s）", verdict.describe())
    return ("unknown", "")


def _waiting_free_error(state: LibTVState) -> BadRequest:
    """默认免费队列拿不到 0 积分报价时，给足价钱与「改用积分队列」出口。"""
    cost = state.estimated_credits
    price = f"{cost:g} 积分" if isinstance(cost, (int, float)) else "非零"
    return BadRequest(
        f"当前没有 0 积分畅用权益，免费队列报价 {price}，未提交；"
        "改用积分队列（billingMode=credits）或等权益恢复后再提交"
    )


def _failed_message(meta: LibTVState, live_reason: str = "") -> str:
    """把上游失败原因原样透出到工作台，不再只回一句「请查看调用档案」。"""
    reason = (meta.failed_reason or meta.last_error or live_reason).strip()
    return f"LibTV 生成失败：{reason}" if reason else "LibTV 生成失败，请查看调用档案"


async def _poll_live(task_id: str, account: str):  # noqa: ANN202 - 轻量 HTTP 轮询
    """进行中走纯 Python HTTP 查进度，避免每次轮询起 Node 子进程并全盘算 SHA256。"""
    from modules.model_driver.libtv import account as libtv_account

    try:
        items = await libtv_account.progress([task_id], account)
    except UpstreamError:
        return None
    return next((item for item in items if item.task_id == task_id), None)


def _stage_failure(result: executor.ExecutorResult, run_id: str, account: str) -> Exception:
    """把执行器回执翻译成「下一步该做什么」，而不是一句笼统的失败。

    `EXECUTOR_BUSY` 是**排队**信号：同一个账号同一时刻只允许一个任务上传/提交，
    而上传素材本身可能占几分钟。抛 `RateLimited` 让框架按
    `GENERATION_THROTTLE_DELAYS` 把它重新排队（任务保持 queued），
    而不是判死 —— 否则用户连点三个任务，第二个就得到「提交生成失败」。

    `STALE_LOCK` 是上一轮留下的锁，要人核对档案，不能自动重来；
    发布物不一致（`EXECUTOR_RELEASE_MISMATCH`）同理，重试只会重复同一条错。
    """
    if result.code == "EXECUTOR_BUSY":
        return RateLimited(f"账号 {account} 正在执行其他任务，已转入排队，稍后自动重试")
    return BadRequest(f"{result.message or result.code}；未提交生成")


#: 上游已判终态失败的档案状态：`failed`（生成失败/审核未通过，积分已返还）与
#: `timeout`。这两类档案里的 task_id 属于上一轮已经结束的上游任务。
_TERMINAL_FAILED_RUN = frozenset({"failed", "timeout"})


def _rewind_failed_run(path: Path, previous: LibTVState) -> LibTVState:
    """用户重试「上游已失败」的 LibTV 任务：把档案复位成一轮全新的提交。

    旧行为是 `if previous.task_id: return 旧 task_id`，轮询随即读到上一轮的
    `failed` 终态 —— 用户点重试拿回的还是同一条死任务，永远不会新建上游单。
    重试的语义是「重新生成」（接口要求带 confirmCharged=true 确认可能产生的
    费用），必须复位：

    - 清 `task_id` 与上一轮失败现场，status 回到 `uploaded`；
    - 清 `browser_url`：旧账号可能已经耗尽积分（1200000136 算力不足），
      重试要按**当前**账号池重新选号；
    - 删 `records/uploads.json` 与 `inputs/request.json`：素材 URL 与请求体
      都绑定在上传时的那个账号上，且 requestId 必须换新（upload 阶段会重建）。

    输入快照（inputs 下的素材、file_checksums、提示词编译结果）原样保留，
    重新上传的仍是同一份输入。仅通用链（generic）调用：只有它会在提交前
    重跑 upload 阶段；带 archiveRunId 的旧模板链由自己的 prepare 流程负责。
    """
    for relative in ("records/uploads.json", "inputs/request.json"):
        with contextlib.suppress(FileNotFoundError):
            (path / relative).unlink()
    return previous.model_copy(
        update={
            "status": "uploaded",
            "task_id": None,
            "failed_reason": None,
            "error_code": None,
            "last_error": None,
            "progress_percent": 0,
            "estimated_credits": None,
            "credits": None,
            "browser_url": None,
            "submit_attempts": 0,
            "created_at": datetime.now(UTC),
        }
    )


class LibTVProvider:
    name = "libtv"
    capabilities = frozenset({Capability.VIDEO})
    # 返回任务 ID、由框架续轮询；恢复器按缺省 False 处理，必须显式声明
    supports_poll = True
    # 轻量 HTTP 轮询的基准节奏：5 秒一跳；排队中由 runner 自动退避到 15 秒。
    poll_interval_sec = 5.0
    models = MODELS
    # 通用入口要在本跳里先跑 `upload` 再跑 `submit`（模板库那条链把 upload
    # 排成独立的 prepare job，这里没有）。监督进程给的两个阶段预算是
    # 1500s + 100s；框架会再加 30s 余量。写小了会在上传素材时被队列硬超时
    # 取消，而那时「提交意图」已经落库 → 被判成「可能已计费」。
    submit_timeout_sec = 1650.0
    # 上游积分会在提交后继续修正（进度里的 power 与消费明细可能不同），对账要复查。
    billing_mutable = True
    # 上游按积分计费：运维页需要为这个驱动配「1 积分 = 多少元」。
    billing_credits = True

    # 素材通道：**工作区**（落盘到归档工作区，由本地执行器读文件）。
    #
    # 这里不是「上游收什么格式」，而是「素材要落到哪里执行器才读得到」——
    # libtv 的执行器读工作区里的真实文件并做 sha256 校验（`canvas-run.mjs`），
    # 改成 Base64 或 OSS 它就读不到了。设计文档 A6 说「工作区需求与通道选择
    # 正交」，这一条声明就是那个正交性在代码里的落点。
    #
    # 注意：**不声明** `inline_references` —— 那表示「别把我的素材转成 Base64」。
    accepted_media_formats = {
        "image": frozenset({MediaChannel.WORKSPACE}),
        "video": frozenset({MediaChannel.WORKSPACE}),
        "audio": frozenset({MediaChannel.WORKSPACE}),
    }

    def reference_limits_for(self, model_id: str) -> Mapping[str, ReferenceLimit]:
        """按模型返回参考素材分类上限，供受理期与模型目录复用。"""
        profile = resolve_libtv_profile(model_id)
        if profile is None:
            return {}
        limits = {
            "image": ReferenceLimit(max_count=profile.image_max),
            "video": ReferenceLimit(max_count=profile.video_max),
            "audio": ReferenceLimit(max_count=profile.audio_max),
        }
        for kind, declared in profile.reference_durations.items():
            base = limits.get(kind)
            if base is None:
                continue
            limits[kind] = replace(
                base,
                min_seconds=declared.min_seconds,
                max_seconds=declared.max_seconds,
                max_total_seconds=declared.max_total_seconds,
            )
        return limits

    async def submit(self, request: GenerationRequest) -> str:
        if request.model == DESUBTITLE_MODEL:
            return await self._submit_desubtitle(request)
        # 与百炼同一条台账纪律：抢占 → 调执行器 → 结算。libtv 之前完全不写台账，
        # 崩溃恢复问不到凭证、abandon_receipt 也清不掉任何行。
        return await guarded_submit(
            provider="libtv",
            record_id=request.request_id,
            model=request.model,
            channel_used=request.channel_used or None,
            call=lambda: self._submit_untracked(request),
            # 已有凭证就是 libtv 的返回格式（`run:task`），可直接复用。
            existing_result=lambda external_id: external_id,
        )

    async def _submit_untracked(self, request: GenerationRequest) -> str:
        _check_billing_mode(str(request.params.get("billingMode") or ""))
        # 归档工作区 id 只能是字符串：模板库那条链把它放在 `archiveRunId`，
        # 通用链没有这个键（None → ""），于是用任务 id 当工作区 id。
        value = str(request.params.get("archiveRunId") or "")
        generic = value != request.request_id
        if generic:
            # 通用生成入口没有模板库写的档案：补出同款工作区，后面的提交、
            # 回执、去重与计费纪律全部照旧。模板库带 archiveRunId 时不进这里。
            await materialize(request)
            value = request.request_id
        path = await asyncio.to_thread(executor.run_path, value)
        previous = await asyncio.to_thread(executor.state, path)
        if generic and previous.task_id and previous.status in _TERMINAL_FAILED_RUN:
            # 用户显式重试一条上游已失败（积分已返还/超时）的任务 = 重新生成：
            # 档案里的旧 task_id 属于上一轮已终结的上游任务，不能当本轮回执返回，
            # 否则轮询立刻读到旧失败态，重试永远复用同一条死任务。复位档案
            # （含清账号绑定与旧上传回执）后按当前账号池重新上传、提交新任务。
            previous = await asyncio.to_thread(_rewind_failed_run, path, previous)
            await asyncio.to_thread(executor.save_state, path, previous)
        account = await asyncio.to_thread(executor.browser_for, path)
        # upload 是否完成，唯一权威是 run.json 的 status，不是 request.json 在不在。
        # upload 先写 request.json（bridge.mjs:367）、最后才写 status=uploaded（:378）；
        # 中间失败（SMB 瞬时 EINVAL、素材审核没过）会留下「文件在、status 仍 uploading」
        # 的半完成态。旧判据只看文件 → 跳过 upload → 撞 status 闸门 → 报「输入尚未完成
        # 上传审核」，而重试走同一条路 = 死锁，点多少次都同一句，修好的 EINVAL 重试也
        # 没机会触发。prepared/uploading 一律重跑 upload（幂等：审核通过的素材不重传），
        # 要么走到 uploaded，要么经 _stage_failure 透出真正的失败原因。
        if generic and (
            not await asyncio.to_thread(_request_ready, path)
            or previous.status in ("prepared", "uploading")
        ):
            # 账号沿用本轮选好的 `account`：execute_stage 再选一次会推进积分池游标，
            # 实际执行落到另一个账号上（双账号形同虚设）。
            upload = await executor.execute_stage(value, "upload", browser=account)
            if upload.code != "OK":
                raise _stage_failure(upload, value, account)
            # upload 会改 status（uploading→uploaded/waiting_free/service_error），
            # 后续闸门必须读最新状态，否则又把刚写好的状态误判成半完成。
            previous = await asyncio.to_thread(executor.state, path)
        if previous.task_id:
            return f"{value}:{previous.task_id}"
        if previous.status in ("submission_unknown", "submitting"):
            busy = await asyncio.to_thread(process.executor_busy, path)
            if busy:
                raise RateLimited(
                    f"任务 {value} 的上一轮执行器仍在运行，已转入排队，稍后自动重试"
                )
            # 归档记着「回执未知 / 正在提交」：桥接层会拒绝任何重提（可能已扣费）。
            # 若消费明细已能确认命中未认领单就直接接回；未命中则交回人工核对。
            action, task_id = await _resolve_unknown(path, previous, account)
            if action == "adopt":
                # 必须把接回的 task_id 与状态写回 run.json，否则后续 poll 阶段
                # 桥接层读 run.json 看不到 task_id 会直接抛 No task ID。
                await asyncio.to_thread(
                    executor.save_state,
                    path,
                    reconcile_state(previous, adopt_task=task_id, executor_busy=busy),
                )
                return f"{value}:{task_id}"
            raise Conflict(_uncertain_hint(value, account))
        # upload 阶段可能停在「等免费」或「适配器报错」：这时不许再调 submit，
        # 否则桥接层只会抛 "Refusing duplicate or uncertain submission"。
        if generic and previous.status == "waiting_free":
            raise _waiting_free_error(previous)
        if generic and previous.status == "service_error" and previous.last_error:
            if previous.error_code == "SUBMISSION_REJECTED":
                # 上游明确拒绝（算力不足等业务码）：没建单也没扣费，与「回执未知」
                # 是两回事。这类档案落 service_error 只为透出真实原因，不该被
                # reconcile 的二选一账单核对流程锁死。原因消除后点重试，安全地
                # 复位到 uploaded 再走 submitCredits——那一步会重新读 request.json、
                # 重新取令牌、重新估价、重新 create，不会复用失败请求。
                previous = release_rejected(previous)
                await asyncio.to_thread(executor.save_state, path, previous)
            else:
                # 其它 service_error（积分队列报价为 0、适配器未接入等）仍需
                # 人工核对账号权益，原样透出原因，不自动重提。
                raise BadRequest(f"{previous.last_error}；未提交生成")
        if previous.status != "uploaded":
            raise BadRequest("输入尚未完成上传审核，请先继续准备")
        result = await executor.execute_stage(value, "submit", browser=account)
        latest = await asyncio.to_thread(executor.state, path)
        if latest.task_id:
            return f"{value}:{latest.task_id}"
        if latest.status in ("submitting", "submission_unknown"):
            raise Conflict(_uncertain_hint(value, account))
        if latest.status == "waiting_free":
            raise _waiting_free_error(latest)
        if latest.status == "service_error" and latest.last_error:
            # 适配器给了具体原因（积分队列仍报 0、估价不可用等），原样透出。
            raise BadRequest(f"{latest.last_error}；未提交生成")
        if result.code in ("EXECUTOR_BUSY", "STALE_LOCK"):
            # 两种「没提上去」的原因要分开：账号被别的任务占着是等一等，
            # 遗留锁是要人去核对档案，混成一句话会把人引向错误的动作。
            raise _stage_failure(result, value, account)
        raise BadRequest(f"提交前检查未完成：{result.message or result.code}；未提交生成")

    async def _submit_desubtitle(self, request: GenerationRequest) -> str:
        """去字幕：一条普通生成任务，只是换了模型，**不建运行档案**。

        为什么不走 `upload/submit` 两个阶段：那条路会传素材、编译提示词、写
        `request.json`，而去字幕的输入只有「一个已经存在的 mp4」。没有素材要传，
        再造一套档案只会多一份要对账的状态。

        源视频两种形态：
        - `http(s)` 直链：直接给上游；
        - 对象存储的 key（我们自己的成片）：先取字节落到临时文件，
          由 `desubtitle.mjs` 用 `MediaUploader` 传到上游素材库（含视频审核），
          因为 `create` 只接受上游取得到的 URL。
        """
        source = str(request.params.get("sourceUrl") or "")
        if not source:
            raise BadRequest("去字幕缺少源视频地址（父任务的成片）")

        account = await asyncio.to_thread(executor.select_browser, "free", has_task=False)
        local = source
        temporary: Path | None = None
        try:
            if not source.startswith(("http://", "https://")):
                # 成片在对象存储里是 key（`videos/xxx.mp4`），上游取不到，必须先流式物化到盘，
                # 避免一次性 `get()` 把几百 MB 视频整份读进内存或同步写盘卡住事件循环。
                temporary = Path(tempfile.gettempdir()) / f"desub-{request.request_id}.mp4"
                handle = await asyncio.to_thread(temporary.open, "wb")
                try:
                    async for chunk in get_storage().iter_chunks(source.lstrip("/")):
                        await asyncio.to_thread(handle.write, chunk)
                finally:
                    await asyncio.to_thread(handle.close)
                local = str(temporary)

            result = await executor.submit_desubtitle(
                account=account,
                source=local,
                width=int(request.params.get("width") or 720),
                height=int(request.params.get("height") or 1280),
                duration=float(request.params.get("duration") or 4),
            )
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

        task_id = str(result.get("taskId") or "")
        if not task_id:
            raise UpstreamError("去字幕没有返回 task_id")
        logger.info(
            "去字幕已提交 task=%s account=%s power=%s", task_id, account, result.get("power")
        )
        return f"desub|{account}|{task_id}"

    async def _poll_desubtitle(self, external_id: str) -> GenerationProgress:
        parts = external_id.split("|")
        if len(parts) != 3 or parts[0] != "desub" or not parts[2]:
            # 历史行/手工改库的截断串：BadRequest 直接判死，不当瞬时故障重试。
            raise BadRequest("去字幕任务标识无效（应为 desub|账号|任务号）")
        _, account, task_id = parts
        items = await libtv_account.progress([task_id], account)
        if not items:
            # 刚提交时上游列表里可能还没有它：按「排队中」处理，下一跳再问。
            return GenerationProgress(
                external_id=external_id, state=GenerationState.RUNNING, queued=True
            )
        item = items[0]
        # 上游状态：0=排队 / 1=生成中 / 2=成功 / 3=失败 / 4=超时（见
        # `libtv/account.py::QueueItem` 与 account.py 的 _is_terminal_hint）。
        # 漏判 4 的后果是超时任务永远停在 RUNNING，靠框架墙钟兜底 —— 用户
        # 看到「生成中」直到几分钟后突然失败，且没有上游超时的原因。
        if item.status == 4:
            return GenerationProgress(
                external_id=external_id,
                state=GenerationState.FAILED,
                error=item.failed_reason or "上游去字幕超时，请核对后重试",
                retryable=False,
            )
        if item.status == 2:
            # 成功态却没有产物地址：不能标完成。框架会拿 output_url 去入库，
            # 空地址要么静默产出空任务、要么报「产物无效」；留在 RUNNING
            # 让下一跳再问（上游偶尔要先生成地址），最终由墙钟预算兜底。
            if not item.result_url:
                logger.warning(
                    "去字幕上游报成功但缺少产物地址，继续轮询 task=%s", task_id
                )
                return GenerationProgress(
                    external_id=external_id,
                    state=GenerationState.RUNNING,
                    progress=99,
                )
            return GenerationProgress(
                external_id=external_id,
                state=GenerationState.SUCCEEDED,
                progress=100,
                output_url=item.result_url,
                persist_required=True,
            )
        if item.status == 3:
            return GenerationProgress(
                external_id=external_id,
                state=GenerationState.FAILED,
                error=item.failed_reason or "上游去字幕失败",
            )
        return GenerationProgress(
            external_id=external_id,
            state=GenerationState.RUNNING,
            queued=item.queued,
            progress=min(99, item.percent),
        )

    async def poll(self, external_id: str, *, model: str = "") -> GenerationProgress:
        if external_id.startswith("desub|"):
            return await self._poll_desubtitle(external_id)
        run_id, _, task_id = external_id.partition(":")
        if not task_id:
            raise BadRequest("LibTV 上游任务标识无效")
        path = await asyncio.to_thread(executor.run_path, run_id)
        meta = await asyncio.to_thread(executor.state, path)
        live = None
        if meta.status not in ("success", "failed", "timeout", "generated"):
            account = await asyncio.to_thread(executor.browser_for, path)
            live = await _poll_live(task_id, account)
            if live is not None and live.status in (0, 1):
                return GenerationProgress(
                    external_id=external_id,
                    state=GenerationState.RUNNING,
                    queued=live.queued,
                    progress=min(99, live.percent),
                )
            # 只有终态（成功待下载 / 失败 / 超时）或轻量查询拿不到时才启一次 Node 落盘回执。
            result = await executor.execute_stage(run_id, "poll")
            if result.code != "OK":
                if result.code in EXECUTOR_BLOCKED:
                    return GenerationProgress(
                        external_id=external_id,
                        state=GenerationState.FAILED,
                        error=(
                            f"LibTV 查询中断：{result.message or result.code}；"
                            "上游任务未取消，处理后请点继续查询"
                        ),
                        retryable=False,
                    )
                raise UpstreamError(f"LibTV 查询暂不可用：{result.message or result.code}")
            meta = await asyncio.to_thread(executor.state, path)
        if meta.status == "generated":
            # 下载是独立非计费工作，不占框架每次查询的 60 秒预算。
            #
            # `max_attempts=3`：handler 的注释写着「交给队列重试」，而 1 次就死信
            # 与那句话相反 —— 失败后要等下一跳 poll 重新投递才复活，等于每 5 秒
            # 重试一次。给 3 次（2s/4s 退避）能把浏览器/网络的瞬时抖动挡掉。
            await get_queue().enqueue(
                Job(
                    name="libtv.download",
                    payload={"id": run_id},
                    idempotency_key=f"libtv:download:{run_id}",
                    max_attempts=3,
                    timeout_sec=300,
                )
            )
        status = (
            GenerationState.SUCCEEDED
            if meta.status == "success"
            else GenerationState.FAILED
            if meta.status in ("failed", "timeout")
            else GenerationState.RUNNING
        )
        live_reason = getattr(live, "failed_reason", "") if live is not None else ""
        # 上游 `progress.power` 在排队/生成阶段恒为 0，结算后才回填（见 `bridge.mjs`
        # 的同一段注释），所以这里只报**结算**积分：拿到的一律是已扣的钱。
        #
        # 轻量查询没跑（档案本身就是终态）时退回桥接层落盘的 `credits` —— 那来自提交
        # 回执的 `data.power`，同样是真实扣费。`0` 表示免费队列 / 尚未结算，不落样本：
        # 造一条 0 或「预估」的样本会让账本凭空多出一笔。
        credits = getattr(live, "power", None) or meta.credits
        # 只在**终态**挂样本。running 阶段落 settled 会让账本把 `task_state` 冻在
        # running；任务成功时同值样本被幂等键去重，模板预估永远看不到
        # 「成功结算」那一行 —— 表现为任务中心有花费、模板预估一直样本不足
        # （2026-12-05 生产实测 19 条）。
        billing = (
            BillingSample(
                kind="credits",
                value=Decimal(str(credits)),
                unit="credit",
                stage="settled",
                # `external_ref` 是**上游**任务号（消费明细按 `originalBizNo` 对账），
                # 不是框架侧的 `run_id:task_id`。
                external_ref=task_id,
            )
            if credits and status != GenerationState.RUNNING
            else None
        )
        return GenerationProgress(
            external_id=external_id,
            state=status,
            # 桥接层按 `queueReason` 判定排队：status=0 且没有 reason 说明已经在生成，
            # 与 `QueueItem.queued` 是同一条规则。框架据此顺延墙钟：排队不该算进「生成超时」。
            queued=meta.status == "queued",
            progress=100 if status == GenerationState.SUCCEEDED else min(99, meta.progress_percent),
            output_url=executor_output_url(run_id)
            if status == GenerationState.SUCCEEDED
            else None,
            error=_failed_message(meta, live_reason) if status == GenerationState.FAILED else None,
            billing=billing,
        )

    async def fetch_settled_billing(
        self, *, task_id: str, external_ref: str
    ) -> BillingSample | None:
        """以消费明细为准补拉结算积分（`originalBizNo` 就是上游 task_id）。

        消费流水只在成片结算后入账，所以在途任务查不到 —— 查不到就回 `None`，
        交给账本「结算值未知」，不要拿进度里的值顶替（那正是要对齐的差额）。

        翻页有上限：账单可能几十页，而结算值总会落在最近的几笔里；翻不到就
        当作查不到，下一轮对账还有机会。不设上限的话，一个查不到的任务会为
        每一跳轮询把整份账单翻一遍。
        """
        if not external_ref:
            return None
        # `external_ref` 有两种形状：`submit()` 返回的 `run_id:task_id`（runner 落的
        # `record.external_id` 就是它）与裸上游任务号。消费明细按 `originalBizNo`
        # 记账，那是**裸**上游号，所以比较前先剥掉框架侧前缀 —— 不剥就永远不命中。
        # `rpartition` 在没有冒号时 tail 就是整串，裸号原样使用。
        # 返回值也用剥好的号：`BillingSample.external_ref` 是供应商的原始任务引用，
        # 与 `poll()` 落的样本同键，store 才能把「同键异值」合成修正。
        ref = external_ref.rpartition(":")[2] or external_ref
        for page in range(1, 6):
            result = await libtv_account.consumption(page=page, page_size=20)
            for item in result.items:
                if item.task_id == ref:
                    return BillingSample(
                        kind="credits",
                        value=Decimal(item.amount),
                        unit="credit",
                        stage="settled",
                        external_ref=ref,
                    )
            if page * 20 >= result.total:
                break
        return None

    async def cancel(self, external_id: str) -> None:
        raise NotImplementedFeature("当前适配器不自动取消上游任务，请到 LibTV 核对")

    # 免费队列开关会改变 billingMode 选项：声明动态刷新钩子，由装配层在
    # 启动与配置保存后调用，避免 import 时配置尚未加载。
    def refresh_models(self) -> tuple[ModelSpec, ...]:
        self.models = build_models()
        return self.models


Driver = LibTVProvider
