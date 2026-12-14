"""分类生产配置的**生效值、默认值与共用校验**。

配置本体存在 `app_meta`（见 `classification_settings`），但「没保存过时用什么
默认」「模型必须标视频能力」「额外参数不能覆盖结构字段」这三件事测试接口与
生产配置页都要用。放在这里是为了让两者只解释一套规则：测试页临时参数不落库，
保存生产配置时才把同一份校验再跑一次。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from infra.llm.providers.source import CAPABILITY_VIDEO, resolve_model_profile
from infra.runtime_settings.resolve import get_resolver

#: 页面留空 system prompt 时的默认角色说明；任务说明与 JSON schema 始终追加在用户消息里。
DEFAULT_SYSTEM_PROMPT = (
    "你是混剪素材分类助手。只根据视频画面与内容做判断，"
    "只从给定的现有类别和标签里选择，不发明新词；只输出 JSON。"
)

#: 生产分类的代码默认值：没有保存过配置时按这一份展示与运行。
DEFAULT_TEMPERATURE = 0.2
DEFAULT_MAX_TOKENS = 1024
DEFAULT_TIMEOUT_SEC = 120.0
DEFAULT_BUDGET_SEC = 180.0

#: 单个 job（一批）最多几条素材。串行调用、逐条计费，所以按「一次能确认多少
#: 调用」来定；与 `MIXCUT_MAX_RENDERING_ORDERS_PER_USER` 不同，它不是运维可调
#: 的并发闸门。一次选择超过这一批时由后端自动拆成多个 job（仍是同一条任务）。
CLASSIFY_BATCH_SIZE = 10

#: 一次选择/发起与应用建议的上限（用户 2026-12-14 拍板 50）。
#: 发起时后端按 `CLASSIFY_BATCH_SIZE` 自动分批；apply 不调用模型，可一次提交 50。
MAX_CLASSIFY_SELECTION_SIZE = 50

#: 分类任务的 job 名（`workers.register_handler` 的 key，也是 `ModuleSpec.jobs` 的声明）。
#: 与 `mixcut.render` 一样：发起方（API）与执行方（worker）都从这里取，改名只改一处。
CLASSIFY_JOB_NAME = "mixcut.classify"

#: 单条建议的 job 超时余量：读盘、拼提示词、落库都算在里面。
#: 逐条预算是任务快照里的 `budget_sec`，单个 job 串行最多 `CLASSIFY_BATCH_SIZE`
#: 条，所以单个 job 最坏耗时就是 `budget_sec × 条数`；多给一分钟收尾，别让任务在
#: 写最后一条时被判超时。
CLASSIFY_JOB_MARGIN_SEC = 60.0

#: system prompt 上限。与模板规格一样取 20000：多行提示词不是无限文本。
MAX_SYSTEM_PROMPT = 20000
MAX_MODEL_ID_LENGTH = 120
MAX_TOKENS_LIMIT = 128000
TIMEOUT_LIMIT_SEC = 600.0

#: 这些参数由服务端结构字段或专用输入决定，额外参数里再传一遍只会制造歧义。
_RESERVED_EXTRA_PARAMS = frozenset(
    {"model", "messages", "stream", "temperature", "max_tokens"}
)


def classify_job_timeout_sec(budget_sec: float, item_count: int) -> float:
    """整批 job 的硬超时：逐条预算 × 条数 + 收尾余量。

    与 `mixcut.render` 的「ffmpeg 超时 + 60 秒」同一口径：job 超时必须覆盖正常
    执行时间，否则 worker 会在 handler 正在正常收尾时把它取消掉。
    """
    items = max(1, int(item_count))
    budget = float(budget_sec) if budget_sec and budget_sec > 0 else DEFAULT_BUDGET_SEC
    return budget * items + CLASSIFY_JOB_MARGIN_SEC


def classify_task_timeout_sec(budget_sec: float, item_count: int) -> float:
    """任务级超时（sweep/巡检阈值）：批数 × 单批 job 超时。

    一次任务最多 `ceil(item_count / CLASSIFY_BATCH_SIZE)` 个 job，顺序执行时最坏
    墙钟就是「批数 × 单批超时」；并发槽位只会更短。不要把总条数直接乘进单批
    公式——那会少算每个批次的 60 秒收尾余量。
    """
    items = max(1, int(item_count))
    batches = -(-items // CLASSIFY_BATCH_SIZE)
    batch_items = min(items, CLASSIFY_BATCH_SIZE)
    return batches * classify_job_timeout_sec(budget_sec, batch_items)


@dataclass(frozen=True, slots=True)
class ClassificationSettings:
    """生产分类的运行配置；测试页可临时覆盖，只有显式保存才落库。"""

    #: 空串 = 还没有保存过视频模型；生产任务在发起前必须另有校验。
    model: str = ""
    system_prompt: str = DEFAULT_SYSTEM_PROMPT
    temperature: float = DEFAULT_TEMPERATURE
    max_tokens: int = DEFAULT_MAX_TOKENS
    #: 单次请求超时 / 整次总预算（秒）。生产配置保证总预算不小于单次超时。
    timeout_sec: float = DEFAULT_TIMEOUT_SEC
    budget_sec: float = DEFAULT_BUDGET_SEC
    extra_params: Mapping[str, Any] = field(default_factory=dict)


def defaults() -> ClassificationSettings:
    """没有保存过配置时的生效值。"""
    return ClassificationSettings()


def normalize_settings(settings: ClassificationSettings) -> ClassificationSettings:
    """把读到的值收敛到可执行范围：预算不小于单次超时，非法值回落默认。

    保存路径会先显式校验；这里主要防「库里是旧版本 / 手改成坏值」时，
    生产任务拿到一份自相矛盾的预算。
    """
    timeout = (
        float(settings.timeout_sec)
        if settings.timeout_sec and settings.timeout_sec > 0
        else DEFAULT_TIMEOUT_SEC
    )
    budget = (
        float(settings.budget_sec)
        if settings.budget_sec and settings.budget_sec > 0
        else DEFAULT_BUDGET_SEC
    )
    return replace(settings, timeout_sec=timeout, budget_sec=max(timeout, budget))


def settings_payload(settings: ClassificationSettings) -> dict[str, Any]:
    """回执 / 页面读取用的字段；只有这里决定「展示什么」。"""
    current = normalize_settings(settings)
    return {
        "model": current.model,
        "system_prompt": current.system_prompt,
        "temperature": current.temperature,
        "max_tokens": current.max_tokens,
        "timeout_sec": current.timeout_sec,
        "budget_sec": current.budget_sec,
        "extra_params": dict(current.extra_params),
    }


def require_video_model(model_id: str, *, purpose: str = "素材分类") -> str:
    """模型必须已在 LLM 配置里标记「视频」能力；返回规范化后的平台模型 id。

    模型 id → 供应商配置 / 规格 / 能力走 `infra.llm` 的 `resolve_model_profile`：
    测试预检与生产配置保存共用这一处口径，不各自重做 model/provider 校验。
    失败一律 `ValueError`，文案可直接展示。
    """
    wanted = (model_id or "").strip()
    if not wanted:
        raise ValueError("请选择用于素材分类的视频模型")
    try:
        profile = resolve_model_profile(wanted, get_resolver().values())
    except ValueError as exc:
        raise ValueError(str(exc)) from exc
    if CAPABILITY_VIDEO not in profile.spec.capabilities:
        raise ValueError(
            f"模型 {profile.model_id} 未标记「视频」能力，不能用于{purpose}；"
            "请先在 LLM 配置页为它勾选视频能力"
        )
    return profile.model_id


def check_extra_params(extra_params: Mapping[str, Any]) -> None:
    """额外参数不能覆盖服务端结构字段与专用字段。"""
    reserved = sorted(_RESERVED_EXTRA_PARAMS.intersection(extra_params))
    if reserved:
        raise ValueError(
            "额外参数不能包含："
            + "、".join(reserved)
            + "（model/messages/stream 由服务端决定；temperature/max_tokens 用专用字段）"
        )


__all__ = [
    "CLASSIFY_BATCH_SIZE",
    "CLASSIFY_JOB_MARGIN_SEC",
    "CLASSIFY_JOB_NAME",
    "DEFAULT_BUDGET_SEC",
    "DEFAULT_MAX_TOKENS",
    "DEFAULT_SYSTEM_PROMPT",
    "DEFAULT_TEMPERATURE",
    "DEFAULT_TIMEOUT_SEC",
    "MAX_CLASSIFY_SELECTION_SIZE",
    "MAX_MODEL_ID_LENGTH",
    "MAX_SYSTEM_PROMPT",
    "MAX_TOKENS_LIMIT",
    "TIMEOUT_LIMIT_SEC",
    "ClassificationSettings",
    "check_extra_params",
    "classify_job_timeout_sec",
    "classify_task_timeout_sec",
    "defaults",
    "normalize_settings",
    "require_video_model",
    "settings_payload",
]
