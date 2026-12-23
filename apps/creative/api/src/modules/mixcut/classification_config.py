"""分类生产配置的**生效值、默认值与共用校验**。

配置本体存在 `app_meta`（见 `classification_settings`），但「没保存过时用什么
默认」「模型必须标视频能力」「额外参数不能覆盖结构字段」这三件事测试接口与
生产配置页都要用。放在这里是为了让两者只解释一套规则：测试页临时参数不落库，
保存生产配置时才把同一份校验再跑一次。
"""

from __future__ import annotations

import re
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

#: 页面留空「用户指令模板」时的默认模板；占位符由服务端在每次调用前注入。
DEFAULT_USER_PROMPT_TEMPLATE = (
    "任务：判断这条短视频最适合的混剪素材类别，并从该类别下的现有标签中挑选。\n"
    "规则：\n"
    "1. 只能从下面列出的现有类别和标签中选择，不能发明新类别或新标签；\n"
    "2. tagIds 里的每个标签都必须属于所选 categoryId；不确定标签时可以是空数组；\n"
    "3. categoryId 必须从上面列出的现有类别中选择一个非空 id；只有类别列表为空时才允许空。\n"
    "   即使画面是测试条、纯色、空镜、转场或信息不足，也必须选一个最接近的类别，\n"
    "   并把 confidence 设为 ≤0.3；不得用空 categoryId 逃避选择。\n"
    "4. tagIds 只能从所选 categoryId 下的标签里选；不确定时为空；不得跨类别。\n"
    "5. 类别名称表示素材在成片中的时间段：前段用于开场/引入/转场，中段用于主体内容，\n"
    "   后段用于收尾/结尾；名称不能直接表达时，按列表顺序选择最靠前的合理类别。\n"
    "6. 不要输出 思考/推理过程、Markdown 代码块或额外解释；只输出一个 JSON 对象。\n"
    '输出 JSON 结构：{"categoryId": "...", "tagIds": ["..."], '
    '"confidence": 0.0, "reason": "..."}\n'
    "confidence 是 0 到 1 的小数；reason 用一句简短中文说明判断依据。\n\n"
    "现有类别与标签：\n{{taxonomy}}\n\n"
    "素材文件名：{{asset_name}}\n"
    "素材时长：{{duration_sec}} 秒"
)

#: 用户指令模板可用的数据占位符（校验与页面说明共用一份）。
USER_PROMPT_PLACEHOLDERS: tuple[tuple[str, str], ...] = (
    ("taxonomy", "现有类别与标签列表"),
    ("asset_name", "素材文件名"),
    ("duration_sec", "素材时长（秒，保留 1 位小数）"),
)
_PLACEHOLDER_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}")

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
    #: 备用模型（可选）：主模型这一轮失败后再试一次；空串表示不配置
    fallback_model: str = ""
    system_prompt: str = DEFAULT_SYSTEM_PROMPT
    user_prompt_template: str = DEFAULT_USER_PROMPT_TEMPLATE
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
        "fallback_model": current.fallback_model,
        "system_prompt": current.system_prompt,
        "user_prompt_template": current.user_prompt_template,
        "temperature": current.temperature,
        "max_tokens": current.max_tokens,
        "timeout_sec": current.timeout_sec,
        "budget_sec": current.budget_sec,
        "extra_params": dict(current.extra_params),
    }


def validate_user_prompt_template(template: str) -> None:
    """校验用户指令模板非空、长度合规，且占位符都是受支持的。"""
    if not template.strip():
        raise ValueError("用户指令模板不能为空或只有空白")
    if len(template) > MAX_SYSTEM_PROMPT:
        raise ValueError(f"用户指令模板不能超过 {MAX_SYSTEM_PROMPT} 字")
    allowed = {name for name, _desc in USER_PROMPT_PLACEHOLDERS}
    unknown = sorted(
        {m.group(1) for m in _PLACEHOLDER_RE.finditer(template) if m.group(1) not in allowed}
    )
    if unknown:
        listed = "、".join("{{" + name + "}}" for name in unknown)
        usable = "、".join("{{" + name + "}}" for name, _desc in USER_PROMPT_PLACEHOLDERS)
        raise ValueError(f"用户指令模板包含未知占位符：{listed}；可用占位符：{usable}")


def render_user_prompt_template(template: str, values: Mapping[str, str]) -> str:
    """把 {{占位符}} 替换成注入值；缺少注入值说明调用方与模板定义不一致，直接报错。"""

    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in values:
            raise ValueError(f"用户指令模板占位符缺少注入值：{name}")
        return str(values[name])

    return _PLACEHOLDER_RE.sub(replace, template)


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
    "DEFAULT_USER_PROMPT_TEMPLATE",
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
    "USER_PROMPT_PLACEHOLDERS",
    "render_user_prompt_template",
    "require_video_model",
    "settings_payload",
    "validate_user_prompt_template",
]
