"""脚本库写作参考（段落句子索引）出入参：与前端 schema.ts 一一对应（camelCase）。"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from core.schema import CamelModel

SentenceType = Literal["question", "exclamation", "imperative", "statement"]
StageCode = Literal["opening", "middle", "ending"]
ReferenceSort = Literal["cost", "rate3s", "rate5s", "rate10s"]


class ScriptReferenceSentenceOut(CamelModel):
    """一条可引用的口播句子：定位信息 + 话术特征 + 所属成片在区间内的效果。"""

    report_id: str
    item_id: str
    item_title: str = ""
    segment_index: int = 0
    segment_label: str = ""
    #: opening / middle / ending；空 = 未标阶段
    stage: str = ""
    shot_index: int = 0
    shot_id: str = ""
    #: 全报告内序号（0 起）
    sentence_index: int = 0
    #: 镜头内序号（0 起）
    shot_sentence_index: int = 0
    text: str = ""
    chars: int = 0
    sentence_type: str = "statement"
    is_question: bool = False
    has_price: bool = False
    emotion_words: list[str] = Field(default_factory=list)
    techniques: list[str] = Field(default_factory=list)
    function_tags: list[str] = Field(default_factory=list)
    #: 句子功能：pain / selling / proof / price / guide；空 = 未归类
    function: str = ""
    #: 是否匹配到该成片的投放数据；未匹配时效果字段为空 / 0，排序排最后
    matched: bool = False
    cost: float = 0.0
    rate_3s: float | None = None
    rate_5s: float | None = None
    rate_10s: float | None = None
    passed: bool | None = None


class ScriptReferenceSentenceListOut(CamelModel):
    items: list[ScriptReferenceSentenceOut] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    page_size: int = 20
    sort: str = "cost"
    start_date: str = ""
    end_date: str = ""


class ScriptReferencePatternGroupOut(CamelModel):
    function: str
    label: str = ""
    #: 该功能下的句子总数（全库索引，不随 limit 截断）
    total: int = 0
    samples: list[ScriptReferenceSentenceOut] = Field(default_factory=list)


class ScriptReferencePatternsOut(CamelModel):
    """句式样本：按五类功能分组（固定顺序，空组也返回）。"""

    groups: list[ScriptReferencePatternGroupOut] = Field(default_factory=list)
    start_date: str = ""
    end_date: str = ""


class OpeningSampleOut(CamelModel):
    """开头实验室结论里的成片样本：首句 + 首镜画面 + 跳转原报告用。"""

    item_id: str
    report_id: str = ""
    title: str = ""
    first_sentence: str = ""
    first_segment: str = ""
    shot_image_url: str = ""
    cost: float = 0.0


class OpeningConclusionOut(CamelModel):
    """一条显著的开头手法结论：手法 × 指标（rate_3s / rate_5s），带样本量、消耗、计算式。"""

    term: str
    metric: str
    metric_name: str = ""
    n: int = 0
    cost: float = 0.0
    value: float | None = None
    base: float | None = None
    lift: float | None = None
    ci_low: float | None = None
    ci_high: float | None = None
    formula: str = ""
    samples: list[OpeningSampleOut] = Field(default_factory=list)


class OpeningLabOut(CamelModel):
    """开头实验室：只返回显著结论（置信区间不含 1.0）；不显著条目完全不出现。"""

    start_date: str = ""
    end_date: str = ""
    min_cost: float = 0.0
    pool_n: int = 0
    pool_cost: float = 0.0
    conclusions: list[OpeningConclusionOut] = Field(default_factory=list)


class ScriptFormulaSegmentOut(CamelModel):
    """公式里的一段：段落名、阶段、池内平均时长与平均镜头数（套用骨架时用）。"""

    label: str = ""
    stage: str = ""
    avg_duration_sec: float = 0.0
    avg_shot_count: float = 0.0


class ScriptFormulaOut(CamelModel):
    """结构公式：段落序列相同的一组报告，带池内条数与区间内的效果聚合。"""

    formula: str
    segments: list[ScriptFormulaSegmentOut] = Field(default_factory=list)
    #: 池内条数（报告数）
    video_count: int = 0
    matched_count: int = 0
    cost: float = 0.0
    rate_3s: float | None = None
    rate_5s: float | None = None
    rate_10s: float | None = None
    passed: int = 0
    pass_base: int = 0
    #: 已验证：匹配到投放数据且合计消耗达到复盘门槛（¥500）
    verified: bool = False


class ScriptFormulaListOut(CamelModel):
    items: list[ScriptFormulaOut] = Field(default_factory=list)
    total: int = 0
    sort: str = "cost"
    start_date: str = ""
    end_date: str = ""


class ScriptModuleShotOut(CamelModel):
    index: int = 0
    shot_id: str = ""
    start_sec: float = 0.0
    end_sec: float = 0.0
    transcript: str = ""
    on_screen_text: list[str] = Field(default_factory=list)
    fields: dict[str, str] = Field(default_factory=dict)
    function_tags: list[str] = Field(default_factory=list)


class ScriptModuleSentenceOut(CamelModel):
    text: str = ""
    shot_index: int = 0
    sentence_index: int = 0
    function: str = ""
    sentence_type: str = "statement"
    is_question: bool = False
    has_price: bool = False
    chars: int = 0
    emotion_words: list[str] = Field(default_factory=list)


class ScriptModuleFieldOut(CamelModel):
    key: str
    label: str = ""
    value: str | list[str] | None = None


class ScriptSegmentModuleOut(CamelModel):
    """段落模块：段落 + 段内镜头 + 段内句子 + 按阶段引用的整条字段与手法标签 + 所属成片效果。"""

    id: str
    report_id: str
    item_id: str
    item_title: str = ""
    segment_index: int = 0
    #: 段落名；空 = 未标段落（可检索，但不进段落名筛选项）
    label: str = ""
    unlabeled: bool = False
    stage: str = ""
    start_sec: float = 0.0
    end_sec: float = 0.0
    duration_sec: float = 0.0
    shot_count: int = 0
    shots: list[ScriptModuleShotOut] = Field(default_factory=list)
    sentences: list[ScriptModuleSentenceOut] = Field(default_factory=list)
    fields: list[ScriptModuleFieldOut] = Field(default_factory=list)
    techniques: list[str] = Field(default_factory=list)
    matched: bool = False
    cost: float = 0.0
    rate_3s: float | None = None
    rate_5s: float | None = None
    rate_10s: float | None = None
    passed: bool | None = None


class ScriptModuleListOut(CamelModel):
    items: list[ScriptSegmentModuleOut] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    page_size: int = 20
    sort: str = "cost"
    start_date: str = ""
    end_date: str = ""


class ScriptModuleFacetsOut(CamelModel):
    """模块筛选项：段落名不含「未标段落」，阶段 / 手法取自模块内容。"""

    segments: list[str] = Field(default_factory=list)
    stages: list[str] = Field(default_factory=list)
    techniques: list[str] = Field(default_factory=list)


class ScriptReferenceFacetsOut(CamelModel):
    """检索筛选项：全部取自索引当前内容，不写死词表。"""

    segments: list[str] = Field(default_factory=list)
    stages: list[str] = Field(default_factory=list)
    techniques: list[str] = Field(default_factory=list)
    function_tags: list[str] = Field(default_factory=list)
    sentence_types: list[str] = Field(default_factory=list)
    emotions: list[str] = Field(default_factory=list)
