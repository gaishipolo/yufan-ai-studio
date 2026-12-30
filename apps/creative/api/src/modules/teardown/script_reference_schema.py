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


class ScriptReferenceFacetsOut(CamelModel):
    """检索筛选项：全部取自索引当前内容，不写死词表。"""

    segments: list[str] = Field(default_factory=list)
    stages: list[str] = Field(default_factory=list)
    techniques: list[str] = Field(default_factory=list)
    function_tags: list[str] = Field(default_factory=list)
    sentence_types: list[str] = Field(default_factory=list)
    emotions: list[str] = Field(default_factory=list)
