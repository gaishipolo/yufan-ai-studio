"""创意拆解工作台的 LLM 功能配置：每项功能独立配置模型、提示词与参数。

每项功能的配置包含：

- model：留空 = 自动（沿用全局模型链按能力挑选）；非空必须是已存在且具备所需能力的模型；
- system_prompt：角色说明（system 消息）；
- user_prompt_template：用户指令模板（user 消息），用 {{占位符}} 注入镜头/标签/报告等数据。
  默认模板就是各功能原本写在代码里的完整指令；未识别的占位符在保存/调试前会被拒绝；
- temperature / max_tokens。

配置本体存在 app_meta，每项功能一个键（teardown.llm.<feature>）：
多行提示词不适合放 .env / runtime_settings；每项一个键，也方便供应商改名时
按 core.model_references.MODEL_REFERENCE_FIELDS 逐个迁移 model 字段。

语义（与素材分类生产配置同一套「显式保存才生效」）：
没保存过 → 代码默认值（customized=False）；显式保存 → 下一次生产任务调用生效；
调试台的临时运行不经过这里，只有显式保存才写库。
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.exceptions import BadRequest, Conflict
from core.model_references import TEARDOWN_LLM_META_KEYS
from db.app_meta import AppMeta, read_entry, set_json
from infra.llm.providers.source import (
    CAPABILITY_IMAGE,
    CAPABILITY_TEXT,
    resolve_model_profile,
)
from infra.runtime_settings.resolve import get_resolver

#: system prompt / 用户指令模板的长度上限：与模板规格 / 素材分类一致。
MAX_SYSTEM_PROMPT = 20_000
MAX_TOKENS_LIMIT = 128_000
MAX_MODEL_ID_LENGTH = 120
DEFAULT_TEMPERATURE = 0.2
#: 逐镜头视觉分析的并发数上限与默认值（主要提速这一段：24 个镜头不再串行调用）
MAX_CONCURRENCY = 8
DEFAULT_VISUAL_CONCURRENCY = 4

#: 用户指令模板里的数据占位符写法：{{placeholder_name}}
_PLACEHOLDER_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}")

VISUAL_OUTPUT_SHAPE = (
    '{"fields":{"visual":"...","scene":"...","character":"..."},'
    '"provenSellingPoints":"...","onScreenText":["..."],"functionTags":["t-34"]}'
)
MACRO_OUTPUT_SHAPE = (
    '{"structureSegments":[{"startSec":0,"endSec":3.2,"tagId":"t-02"}],'
    '"videoFields":{"hook_5s":"..."},"videoTags":{"g-form":["t-14"]}}'
)
COMPARE_OUTPUT_SHAPE = (
    '{"summary":"...","stageDiffs":[{"stage":"opening","diff":"..."}],'
    '"learnings":["..."],"suggestions":["..."]}'
)
INSIGHT_OUTPUT_SHAPE = (
    '{"summary":"...","patterns":[{"title":"...","detail":"...",'
    '"evidence":["视频标题"]}],"learnings":["..."]}'
)

_TRANSLATE_USER_TEMPLATE = "\n".join(
    (
        '把下面 JSON 数组的每一句翻译成中文，保持顺序与句数，只输出：'
        '{"translations":["..."]}',
        "{{lines_json}}",
    )
)

_VISUAL_USER_TEMPLATE = "\n".join(
    (
        "这是视频的第 {{shot_index}} 个镜头（{{start_sec}}s - {{end_sec}}s）的关键帧。",
        "模板分析指导：{{analysis_guidance}}",
        "本镜头口播（可能为空，仅作参考）：{{transcript}}",
        "",
        "请严格按模板字段输出 JSON：",
        "1. fields：逐镜头字段，键必须来自下面定义，值为中文字符串：",
        "{{shot_fields}}",
        "2. provenSellingPoints：画面/台词能证明的卖点（一句话；"
        "没有证据就写「无明确卖点证明」）",
        "3. onScreenText：画面中真实可见的文字/字幕/贴纸，字符串数组；"
        "没有就给 []，不要臆造",
        "4. functionTags：从下列功能标签里选 1-3 个最贴切的标签 id，数组："
        "{{function_tags}}",
        "",
        "输出形状：{{output_shape}}",
    )
)

_MACRO_USER_TEMPLATE = "\n".join(
    (
        "视频总时长：{{duration_sec}} 秒，共 {{shot_count}} 个镜头。",
        "整体拆解指导：{{analysis_guidance}}",
        "结构分段说明：{{structure_instruction}}",
        "",
        "逐镜头分析（JSON）：",
        "{{shots_json}}",
        "",
        "1. structureSegments：按叙事功能把全片切成若干连续段落（可跨镜头，覆盖 0 到 "
        "{{duration_sec}} 秒），每段给出 startSec/endSec，并从下列结构标签里选一个 "
        "tagId；没有合适标签就填 null：",
        "{{structure_tags}}",
        "2. videoFields：整条字段，键必须来自下面定义：",
        "{{video_fields}}",
        "3. videoTags：从下列整条标签组里选择，键为标签组 id，值为标签 id 数组"
        "（只能选给定标签；没有合适的给 []）：",
        "{{video_groups}}",
        "",
        "输出形状：{{output_shape}}",
    )
)

_COMPARE_USER_TEMPLATE = "\n".join(
    (
        "下面是两条视频的拆解报告摘要（JSON）以及按阶段（opening 开头 / middle 中段 / "
        "ending 结尾 / unmarked 未标阶段）整理好的阶段摘要：",
        "{{payload_json}}",
        "",
        "请输出 JSON 对象，包含：",
        "1. summary：总体对比总结（150 字以内，说明两条在结构链路、钩子、"
        "卖点举证与引导上的核心异同）",
        "2. stageDiffs：数组，4 项，分别对应 opening / middle / ending / unmarked，每项 "
        '{"stage":"opening","diff":"该阶段两条的具体差异"}；没有该阶段就说明哪边缺失',
        "3. learnings：2-4 条可复用的共性打法",
        "4. suggestions：2-4 条可执行的借鉴建议（说明 A 可借鉴 B 什么、B 可借鉴 A 什么）",
        "输出形状：{{output_shape}}",
    )
)

_INSIGHT_USER_TEMPLATE = "\n".join(
    (
        "下面是一批已拆解短视频的确定性统计与逐条要点（JSON）：",
        "{{payload_json}}",
        "",
        "请输出 JSON 对象，包含：",
        "1. summary：总体归纳（200 字以内，说明这批视频在结构、开头钩子、"
        "卖点举证与标签上的共性）",
        "2. patterns：2-5 条常见打法，每条 "
        '{"title":"打法名","detail":"具体怎么做、为何有效","evidence":["视频标题"]}；'
        "evidence 每条至少 1 个，且只能从下列视频标题里原样复制：{{titles_json}}",
        "3. learnings：2-4 条可提炼建议，具体可执行、不要空话",
        "输出形状：{{output_shape}}",
    )
)

_SCRIPT_USER_TEMPLATE = "\n".join(
    (
        "参考拆解报告与用户需求（JSON）：",
        "{{payload_json}}",
        "",
        "请输出 JSON 对象：",
        '{"title":"脚本标题","summary":"一句话说明如何借鉴参考结构","shots":['
        '{"index":1,"durationSec":4.0,"voiceover":"口播文案","visualPrompt":"画面/镜头提示"}]}',
        "要求：分镜数量与参考视频基本一致（原视频 {{shot_count}} 个镜头），"
        "所有分镜 durationSec 之和约等于 {{duration_sec}} 秒；"
        "分镜时长按参考视频各镜头时长比例缩放到目标时长；"
        "每个分镜的 visualPrompt 必须沿用参考报告对应镜头的场景、机位、人物站位、动作与画面质感，"
        "只把原产品替换成 brief 产品（款式与配色以 brief 为准）；"
        "除非 brief.extra 明确要求更换场景或风格，不要新增参考视频没有的场景、新机位、"
        "上身穿着演示、新人物或新镜头；口播换成新卖点与人群文案，开头沿用参考视频的留人钩子；"
        "brief.insightNotes 是可借鉴打法与建议，在不改变画面结构的前提下落实；"
        "产品、卖点与人群以 brief 其余字段为准。",
    )
)

_PROMPT_USER_TEMPLATE = "\n".join(
    (
        "产品需求、分镜脚本与参考视频拆解报告（JSON）：",
        "{{payload_json}}",
        "",
        "请输出 JSON 对象：",
        '{"videoPrompt":"详细视频生成提示词（分段格式）",'
        '"referenceSlots":[{"index":1,"role":"产品正面图","note":"锁定什么"}]}',
        "",
        "videoPrompt（详细视频生成提示词）必须遵守：",
        "1) 用简体中文，按以下分段顺序书写，每段以【标题】开头，内容具体且有画面密度：",
        "【总体描述】写明时长（与目标时长一致）、9:16竖屏、720P、开启声音；",
        "拍摄风格、机位与运镜必须按参考视频实际形式复刻（参考视频是固定机位棚拍/桌面讲解，"
        "就写固定机位棚拍/桌面讲解，不要套用第一人称 POV 手持跟拍等与参考不符的风格）。",
        "【产品】锁定 brief 产品的真实款式、配色与结构：如需产品参考图，"
        "写「参考图1（产品正面图）为产品正面主参考」，只按参考图可见内容呈现、不自行增改；"
        "没有产品参考图时用文字准确描述产品外观。",
        "【场景】严格复刻参考视频的实际场景（环境、背景墙面/陈设、灯光、桌面与道具、色调），"
        "只把原产品相关道具替换为 brief 产品，不自行换到新地点或新风格。",
        "【人物_A】【人物_B】沿用参考视频的人物数量、角色分工、站位/坐姿、服装、妆发与动作职责"
        "（原视频是谁口播、谁展示产品就保持一致），只替换口播内容；原视频只有一个人物就写一个人物。",
        "【服装_B】沿用参考视频人物的实际服装与配饰，不虚构与原视频不同的穿搭；"
        "如需服装参考图写「参考图2（人物服装参考图）」。",
        "【镜头】逐镜对齐参考视频：镜头数量、顺序、时长边界、景别/机位/运镜、人物动作、"
        "产品持物/展示方式与参考视频一致，只把原产品换成 brief 产品；"
        "不得新增原视频没有的上身穿着演示、新场景、新机位、新人物或新道具，"
        "除非 brief.extra 明确要求。",
        "2) 按参考视频与 script.shots 的镜头/时间边界逐段写镜头（以 payload 的 reference.shots "
        "与 script.shots 为准：参考视频有几个镜头就写几段，保持相同顺序与时间段，不合并、不重排）；"
        "每段以 [起–止秒] 起行，可带小标题；每段画面描述对应参考视频该镜头的场景/人物/机位/动作"
        "（只换产品与卖点），精简为 1-2 句 + 对白；有对话时每句写 "
        "对白｜人物A（画外/画内，语气）：“台词”，结尾留自然气口。",
        "3) 最后写「声音：…」与「【负面提示词】…」"
        "（无字幕、无水印、无贴纸、无平台文字、无竞品品牌字样、不换装、不畸变穿模、"
        "不截断对白或生硬收尾，以及该产品专属禁忌）。",
        "4) 产品适配：产品品类词与专属展示细节按 brief 替换，但画面场景、机位、人物与镜头结构"
        "仍按参考视频复刻，不要因为换品类另编场景或展示形式（除非 brief.extra 要求）；"
        "非内衣/贴身服饰产品时，视频提示词全文（包括【负面提示词】）都不得出现内衣、文胸、胸型、"
        "罩杯、聚拢、副乳等词；若为内衣/服饰类，可保留产品结构展示与身材气质描述（不低俗、不露点），"
        "但展示方式仍按参考视频实际镜头。",
        "5) 参考图规则：videoPrompt 里统一用「参考图1（产品正面图）」「参考图2（人物服装参考图）」"
        "这类带序号的称呼，不写具体文件名；referenceSlots 只列 videoPrompt 实际引用的参考图，"
        "index 从 1 连续编号，role 简短，note 用 1 句话（40 字以内）写清锁定什么；"
        "不需要参考图时 referenceSlots 为 []。",
        "6) videoPrompt 总长控制在 2200 字以内（建议 1200–2000 字），各段与时间块不要重复相同信息；"
        "只输出 JSON，确保闭合完整。",
    )
)


@dataclass(frozen=True, slots=True)
class FeatureSpec:
    """一项 LLM 功能的静态元数据、默认提示词与允许的数据占位符。"""

    key: str
    label: str
    group: str
    description: str
    #: 该功能的消息里带图片，模型必须同时声明 text + image 能力
    requires_image: bool
    default_system_prompt: str
    default_user_prompt_template: str
    #: 用户指令模板里允许出现的占位符与注入数据说明（校验 + 调试页说明共用一份）
    placeholder_docs: tuple[tuple[str, str], ...]
    default_max_tokens: int
    default_temperature: float = DEFAULT_TEMPERATURE
    #: 该功能并发调用模型的默认数量（目前只有逐镜头视觉分析会用 >1）
    default_concurrency: int = 1

    @property
    def placeholders(self) -> tuple[str, ...]:
        return tuple(name for name, _desc in self.placeholder_docs)


FEATURES: tuple[FeatureSpec, ...] = (
    FeatureSpec(
        key="translate",
        label="外文翻译",
        group="拆解流水线",
        description="把外文口播逐句翻译成中文（仅非中文口播时调用）",
        requires_image=False,
        default_system_prompt="你是翻译助手。把每句口播翻译成自然、准确的中文；只输出 JSON 对象。",
        default_user_prompt_template=_TRANSLATE_USER_TEMPLATE,
        placeholder_docs=(
            (
                "lines_json",
                '待翻译的台词数组 JSON，如 ["Hello world","Buy now"]；调试时取文本框每行一句',
            ),
        ),
        default_max_tokens=3000,
    ),
    FeatureSpec(
        key="visual",
        label="逐镜头视觉分析",
        group="拆解流水线",
        description="看每个镜头的关键帧与台词，提取逐镜头字段、卖点举证、画面文字与功能标签",
        requires_image=True,
        default_system_prompt=(
            "你是短视频拆解助手，只根据这一镜头的关键帧画面与给定台词做判断。"
            "不要编造画面里看不到的品牌、销量、功效或价格。只输出 JSON。"
        ),
        default_user_prompt_template=_VISUAL_USER_TEMPLATE,
        placeholder_docs=(
            ("shot_index", "镜头序号（从 1 开始）"),
            ("start_sec", "该镜头的开始时间（秒，两位小数）"),
            ("end_sec", "该镜头的结束时间（秒，两位小数）"),
            ("analysis_guidance", "所选拆解模板的「分析指导」文本（可为空）"),
            ("transcript", "该镜头口播（中文译文优先，其次原文；为空时注入「（无）」）"),
            ("shot_fields", "模板的逐镜头字段定义，每行「- key（字段名）：填写说明」"),
            ("function_tags", "当前词表「功能标签」组，id=名称 用顿号连接；空时为「（无）」"),
            ("output_shape", "期望输出 JSON 的示例字符串"),
        ),
        default_max_tokens=2400,
        default_concurrency=DEFAULT_VISUAL_CONCURRENCY,
    ),
    FeatureSpec(
        key="macro",
        label="整条综合",
        group="拆解流水线",
        description="根据逐镜头结果归纳结构段落、整条字段与视频标签",
        requires_image=False,
        default_system_prompt=(
            "你是短视频创意拆解助手。只根据逐镜头分析结果归纳整条视频的结构、打法与标签；"
            "推断内容要标明是推测，不要编造数据。只输出 JSON。"
        ),
        default_user_prompt_template=_MACRO_USER_TEMPLATE,
        placeholder_docs=(
            ("duration_sec", "视频总时长（秒，两位小数）"),
            ("shot_count", "镜头数量（整数）"),
            ("analysis_guidance", "模板的「分析指导」文本"),
            ("structure_instruction", "模板的「结构分段说明」文本"),
            (
                "shots_json",
                "逐镜头分析结果数组 JSON：每项含 index、time、台词原文/中文、fields、"
                "卖点举证、画面文字与功能标签名称",
            ),
            (
                "structure_tags",
                "词表「结构段落名」标签组：id=名称（阶段）用顿号连接；空时为「（无）」",
            ),
            (
                "video_fields",
                "模板的整条字段定义，每行「- key（字段名，字符串/字符串数组）：填写说明」",
            ),
            (
                "video_groups",
                "模板选中的整条标签组，每行「- 组id（组名，单选/多选）：id=名称、…」",
            ),
            ("output_shape", "期望输出 JSON 示例（structureSegments / videoFields / videoTags）"),
        ),
        # 整条综合要汇总全部镜头的结构、整条字段与标签；镜头多时 4000 容易被截断
        default_max_tokens=8000,
    ),
    FeatureSpec(
        key="compare",
        label="拆片对比",
        group="拆片对比",
        description="对比两份拆解报告，生成阶段差异、可借鉴点与建议",
        requires_image=False,
        default_system_prompt=(
            "你是短视频拆解对比助手。只根据给定的两条拆解报告做对照分析，"
            "不要编造报告里没有的信息。只输出 JSON。"
        ),
        default_user_prompt_template=_COMPARE_USER_TEMPLATE,
        placeholder_docs=(
            (
                "payload_json",
                "JSON 对象：A/B 两份报告摘要（段落、整条字段、视频标签、逐镜头台词/卖点/标签，"
                "最多 20 镜）与 stageSummaries 阶段摘要",
            ),
            (
                "output_shape",
                "期望输出 JSON 示例（summary / stageDiffs / learnings / suggestions）",
            ),
        ),
        default_max_tokens=5000,
    ),
    FeatureSpec(
        key="insight",
        label="AI 洞察归纳",
        group="AI 洞察",
        description="根据已拆解视频的统计与要点归纳常见打法和建议",
        requires_image=False,
        default_system_prompt=(
            "你是短视频创意拆解顾问。只根据给定的拆解统计与视频要点归纳常见打法、可提炼建议；"
            "不要编造未出现的数据、价格、功效或销量。只输出 JSON。"
        ),
        default_user_prompt_template=_INSIGHT_USER_TEMPLATE,
        placeholder_docs=(
            (
                "payload_json",
                "JSON 对象 {stats, videos}：确定性聚合统计 + 每条视频要点"
                "（结构段落、标签、字段、台词摘要）",
            ),
            ("titles_json", "视频标题数组 JSON（evidence 只能原样引用这些标题）"),
            ("output_shape", "期望输出 JSON 示例（summary / patterns / learnings）"),
        ),
        default_max_tokens=4000,
    ),
    FeatureSpec(
        key="script",
        label="同款脚本 · 脚本正文",
        group="同款脚本",
        description="根据参考拆解报告与产品 brief 生成同款分镜脚本正文",
        requires_image=False,
        default_system_prompt=(
            "你是短视频脚本策划。根据参考视频的拆解报告，为用户的产品写一条同款结构的新视频脚本；"
            "忠实沿用参考视频的场景、机位、人物与镜头设计，只替换产品、卖点、人群与口播文案；"
            "不要编造未提供的价格、销量或功效数据。只输出 JSON。"
        ),
        default_user_prompt_template=_SCRIPT_USER_TEMPLATE,
        placeholder_docs=(
            (
                "payload_json",
                "JSON 对象：参考视频标题、参考报告摘要（段落、字段、标签、逐镜头摘要）"
                "与产品 brief",
            ),
            ("shot_count", "参考视频的镜头数（整数）"),
            ("duration_sec", "目标时长（秒，取整）"),
        ),
        default_max_tokens=8000,
    ),
    FeatureSpec(
        key="prompt",
        label="同款脚本 · 分镜提示词",
        group="同款脚本",
        description="根据参考报告、脚本与产品 brief 生成详细视频生成提示词与参考图清单",
        requires_image=False,
        default_system_prompt=(
            "你是视频生成提示词策划。根据给定的产品需求、分镜脚本与参考视频拆解报告，"
            "产出可直接给视频生成模型使用的中文详细提示词与参考图清单；"
            "画面必须忠实复刻参考视频，只替换产品、卖点与口播文案；"
            "不要编造未提供的价格、销量、功效数据或具体品牌。只输出 JSON。"
        ),
        default_user_prompt_template=_PROMPT_USER_TEMPLATE,
        placeholder_docs=(
            (
                "payload_json",
                "JSON 对象：参考视频标题、参考报告摘要、产品 brief 与脚本正文"
                "（分镜及每镜起止秒）",
            ),
        ),
        default_max_tokens=8000,
    ),
)

_FEATURE_BY_KEY: dict[str, FeatureSpec] = {spec.key: spec for spec in FEATURES}
#: 与 core.model_references.TEARDOWN_LLM_META_KEYS 一一对应（同序）。
_META_KEY_BY_FEATURE: dict[str, str] = {
    spec.key: meta for spec, meta in zip(FEATURES, TEARDOWN_LLM_META_KEYS, strict=True)
}


def feature_keys() -> tuple[str, ...]:
    return tuple(spec.key for spec in FEATURES)


def feature_spec(key: str) -> FeatureSpec:
    spec = _FEATURE_BY_KEY.get(key)
    if spec is None:
        raise BadRequest(f"未知的创意拆解 LLM 功能：{key}")
    return spec


def feature_meta_key(key: str) -> str:
    feature_spec(key)
    return _META_KEY_BY_FEATURE[key]


@dataclass(frozen=True, slots=True)
class FeatureSettings:
    """一项功能的生效配置；model="" 表示自动（全局模型链按能力挑）。"""

    model: str = ""
    system_prompt: str = ""
    user_prompt_template: str = ""
    temperature: float = DEFAULT_TEMPERATURE
    max_tokens: int = 0
    #: 并发调用模型的镜头数（目前只有逐镜头视觉分析使用；0/缺省按功能默认值）
    concurrency: int = 0


@dataclass(frozen=True, slots=True)
class FeatureState:
    settings: FeatureSettings
    #: 库里是否保存过覆盖配置；False = 代码默认值。
    customized: bool
    version: int | None = None


@dataclass(frozen=True, slots=True)
class FeatureRuntime:
    """调用模型时用的最终参数：模型、两段提示词、temperature 与 max_tokens。"""

    key: str
    model: str
    system_prompt: str
    user_prompt_template: str
    temperature: float
    max_tokens: int
    concurrency: int = 1


def defaults_for(key: str) -> FeatureSettings:
    spec = feature_spec(key)
    return FeatureSettings(
        model="",
        system_prompt=spec.default_system_prompt,
        user_prompt_template=spec.default_user_prompt_template,
        temperature=spec.default_temperature,
        max_tokens=spec.default_max_tokens,
        concurrency=spec.default_concurrency,
    )


def _concurrency(raw: Any, default: int) -> int:
    if isinstance(raw, int) and not isinstance(raw, bool) and 1 <= raw <= MAX_CONCURRENCY:
        return raw
    return default


def _temperature(raw: Any, default: float) -> float:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    return value if 0 <= value <= 2 else default


def _max_tokens(raw: Any, default: int) -> int:
    if isinstance(raw, int) and not isinstance(raw, bool) and 1 <= raw <= MAX_TOKENS_LIMIT:
        return raw
    return default


def _parse_state(key: str, raw: Any, version: int | None = None) -> FeatureState:
    spec = feature_spec(key)
    if not isinstance(raw, dict):
        return FeatureState(defaults_for(key), False, version)
    model = raw.get("model")
    prompt = raw.get("system_prompt")
    template = raw.get("user_prompt_template")
    settings = FeatureSettings(
        model=model.strip() if isinstance(model, str) else "",
        system_prompt=(
            prompt[:MAX_SYSTEM_PROMPT]
            if isinstance(prompt, str) and prompt.strip()
            else spec.default_system_prompt
        ),
        user_prompt_template=(
            template[:MAX_SYSTEM_PROMPT]
            if isinstance(template, str) and template.strip()
            else spec.default_user_prompt_template
        ),
        temperature=_temperature(
            raw.get("temperature", spec.default_temperature),
            spec.default_temperature,
        ),
        max_tokens=_max_tokens(
            raw.get("max_tokens", spec.default_max_tokens),
            spec.default_max_tokens,
        ),
        concurrency=_concurrency(
            raw.get("concurrency", spec.default_concurrency),
            spec.default_concurrency,
        ),
    )
    return FeatureState(settings, True, version)


async def read_feature_state(session: AsyncSession, key: str) -> FeatureState:
    entry = await read_entry(session, feature_meta_key(key))
    if entry is None:
        return FeatureState(defaults_for(key), False, None)
    return _parse_state(key, entry.value, entry.version)


async def read_all_feature_states(session: AsyncSession) -> dict[str, FeatureState]:
    """一次取回全部功能配置（app_meta 主键 IN 查询）；缺键 = 代码默认。"""
    keys = [_META_KEY_BY_FEATURE[spec.key] for spec in FEATURES]
    rows = (
        await session.execute(
            select(AppMeta.key, AppMeta.value, AppMeta.version).where(AppMeta.key.in_(keys))
        )
    ).all()
    stored: dict[str, tuple[Any, int]] = {}
    for key, raw, version in rows:
        try:
            value = json.loads(raw)
        except (TypeError, ValueError):
            value = None
        stored[str(key)] = (value, int(version))
    states: dict[str, FeatureState] = {}
    for spec in FEATURES:
        value, version = stored.get(_META_KEY_BY_FEATURE[spec.key], (None, None))
        if version is None:
            states[spec.key] = FeatureState(defaults_for(spec.key), False, None)
        else:
            states[spec.key] = _parse_state(spec.key, value, version)
    return states


def validate_model_for_feature(key: str, model: str) -> str:
    """校验模型存在且具备该功能所需能力；空串表示自动（允许），返回规范化 id。"""
    spec = feature_spec(key)
    wanted = (model or "").strip()
    if not wanted:
        return ""
    if len(wanted) > MAX_MODEL_ID_LENGTH:
        raise ValueError("模型 id 过长")
    try:
        profile = resolve_model_profile(wanted, get_resolver().values())
    except ValueError as exc:
        raise ValueError(f"模型不可用：{exc}") from exc
    caps = profile.spec.capabilities
    if CAPABILITY_TEXT not in caps or (
        spec.requires_image and CAPABILITY_IMAGE not in caps
    ):
        need = "文本 + 图片" if spec.requires_image else "文本"
        raise ValueError(f"模型 {profile.model_id} 缺少「{spec.label}」所需的{need}能力")
    return profile.model_id


def validate_user_prompt_template(key: str, template: str) -> None:
    """校验用户指令模板非空、长度合规，且占位符都属于当前功能。"""
    spec = feature_spec(key)
    if not template.strip():
        raise ValueError("用户指令模板不能为空或只有空白")
    if len(template) > MAX_SYSTEM_PROMPT:
        raise ValueError(f"用户指令模板不能超过 {MAX_SYSTEM_PROMPT} 字")
    allowed = set(spec.placeholders)
    unknown = sorted(
        {m.group(1) for m in _PLACEHOLDER_RE.finditer(template) if m.group(1) not in allowed}
    )
    if unknown:
        listed = "、".join("{{" + name + "}}" for name in unknown)
        usable = "、".join("{{" + name + "}}" for name in spec.placeholders) or "（无）"
        raise ValueError(f"用户指令模板包含未知占位符：{listed}；本功能可用占位符：{usable}")


def render_user_prompt(key: str, template: str, values: Mapping[str, str]) -> str:
    """把文本占位符替换成注入值；缺少注入值说明调用方与模板定义不一致，直接报错。"""
    feature_spec(key)

    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in values:
            raise ValueError(f"用户指令模板占位符缺少注入值：{name}")
        return str(values[name])

    return _PLACEHOLDER_RE.sub(replace, template)


async def save_feature_state(
    session: AsyncSession,
    key: str,
    *,
    model: str,
    system_prompt: str,
    user_prompt_template: str,
    temperature: float,
    max_tokens: int,
    actor: str,
    concurrency: int | None = None,
) -> FeatureState:
    """校验并保存一项功能的生产配置；CAS 落败 409，成功返回保存后的生效值。"""
    spec = feature_spec(key)
    if not system_prompt.strip():
        raise BadRequest("system prompt 不能为空或只有空白")
    if len(system_prompt) > MAX_SYSTEM_PROMPT:
        raise BadRequest(f"system prompt 不能超过 {MAX_SYSTEM_PROMPT} 字")
    if not 0 <= temperature <= 2:
        raise BadRequest("temperature 必须在 0 到 2 之间")
    if not 1 <= max_tokens <= MAX_TOKENS_LIMIT:
        raise BadRequest(f"max tokens 必须在 1 到 {MAX_TOKENS_LIMIT} 之间")
    effective_concurrency = spec.default_concurrency if concurrency is None else concurrency
    if (
        not isinstance(effective_concurrency, int)
        or isinstance(effective_concurrency, bool)
        or not 1 <= effective_concurrency <= MAX_CONCURRENCY
    ):
        raise BadRequest(f"并发数必须在 1 到 {MAX_CONCURRENCY} 之间")
    try:
        validate_user_prompt_template(key, user_prompt_template)
        canonical = validate_model_for_feature(key, model)
    except ValueError as exc:
        raise BadRequest(str(exc)) from exc
    settings = FeatureSettings(
        model=canonical,
        system_prompt=system_prompt,
        user_prompt_template=user_prompt_template,
        temperature=float(temperature),
        max_tokens=int(max_tokens),
        concurrency=int(effective_concurrency),
    )
    meta_key = feature_meta_key(key)
    entry = await read_entry(session, meta_key)
    written = await set_json(
        session,
        meta_key,
        {
            "model": canonical,
            "system_prompt": system_prompt,
            "user_prompt_template": user_prompt_template,
            "temperature": settings.temperature,
            "max_tokens": settings.max_tokens,
            "concurrency": settings.concurrency,
        },
        expected_version=0 if entry is None else entry.version,
        actor=actor,
        detail=f"创意拆解 LLM 配置：{spec.label}",
    )
    if not written:
        await session.rollback()
        raise Conflict(f"「{spec.label}」配置已被其他会话修改，请刷新后重试")
    await session.commit()
    return FeatureState(settings, True, None)


def saved_model(states: Mapping[str, FeatureState] | None, key: str) -> str:
    state = (states or {}).get(key)
    return state.settings.model if state is not None else ""


def runtime_config(
    key: str,
    states: Mapping[str, FeatureState] | None,
    *,
    auto_model: str,
) -> FeatureRuntime:
    """把功能配置解析成实际调用参数；配置的模型不可用时抛 ValueError（文案可展示）。"""
    spec = feature_spec(key)
    state = (states or {}).get(key)
    settings = state.settings if state is not None else defaults_for(key)
    model = validate_model_for_feature(key, settings.model) if settings.model else auto_model
    if not model:
        raise ValueError(f"没有可用于「{spec.label}」的模型，请先在 LLM 配置中选择模型")
    template = settings.user_prompt_template or spec.default_user_prompt_template
    try:
        validate_user_prompt_template(key, template)
    except ValueError as exc:
        raise ValueError(f"「{spec.label}」用户指令模板无效：{exc}") from exc
    return FeatureRuntime(
        key=key,
        model=model,
        system_prompt=settings.system_prompt or spec.default_system_prompt,
        user_prompt_template=template,
        temperature=settings.temperature,
        max_tokens=settings.max_tokens or spec.default_max_tokens,
        concurrency=_concurrency(settings.concurrency, spec.default_concurrency),
    )


__all__ = [
    "COMPARE_OUTPUT_SHAPE",
    "DEFAULT_TEMPERATURE",
    "DEFAULT_VISUAL_CONCURRENCY",
    "FEATURES",
    "MAX_CONCURRENCY",
    "INSIGHT_OUTPUT_SHAPE",
    "MACRO_OUTPUT_SHAPE",
    "MAX_MODEL_ID_LENGTH",
    "MAX_SYSTEM_PROMPT",
    "MAX_TOKENS_LIMIT",
    "VISUAL_OUTPUT_SHAPE",
    "FeatureRuntime",
    "FeatureSettings",
    "FeatureSpec",
    "FeatureState",
    "defaults_for",
    "feature_keys",
    "feature_meta_key",
    "feature_spec",
    "read_all_feature_states",
    "read_feature_state",
    "render_user_prompt",
    "runtime_config",
    "save_feature_state",
    "saved_model",
    "validate_model_for_feature",
    "validate_user_prompt_template",
]
