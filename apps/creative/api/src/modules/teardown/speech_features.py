"""话术特征：把镜头口播拆成句子，抽句子级特征。

五项：句式 / 字数 / 是否提问 / 是否含价格数字 / 情绪词。全部由**确定性规则**给出
（不调 LLM）：可复现、零成本，且这五项都能用规则判准——「句式 / 提问 / 价格数字」
是标点与词法问题，「情绪词」走小词表。需要用语义模型的地方（反讽、隐晦卖点）不在这
五项之内，留作后续扩展。
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

#: 句子切分：按中文句末标点 / 分号 / 换行，保留标点（句式判断要用）
_SPLIT_RE = re.compile(r"[^。！？!?；;\n]+[。！？!?；;]?")
_PUNCT_RE = re.compile(r"[\s，,。！？!?；;：:、\u3000“”\"'（）()《》<>…—\-~～]+")

#: 疑问词（不是问号结尾但语义是提问的句子）
_QUESTION_WORDS = (
    "怎么", "为什么", "为啥", "是不是", "多少", "能不能", "要不要", "有没有", "好不好", "值不值",
)
#: 句末疑问语气词（只认句末，避免「我们女人呢挑内衣」这种句中语气词误判）
_QUESTION_PARTICLES = ("吗", "呢", "么")

#: 价格 / 优惠：数字+金额单位，货币符号，折扣，或促销词
_PRICE_RE = re.compile(r"(\d+(?:\.\d+)?\s*(?:元|块|毛|折|万))|([¥￥$])|买[^，。！？!?]{0,6}送")
_PROMO_WORDS = (
    "买一送一", "半价", "包邮", "优惠券", "领券", "到手价", "原价", "促销", "特价", "秒杀",
    "大降", "降价",
)

#: 情绪词分组词表（小词表，可扩展）
EMOTION_LEXICON: dict[str, tuple[str, ...]] = {
    "强断言": ("一定", "必须", "绝对", "真的", "谁懂", "闭眼入", "必入", "必买", "无脑入"),
    "紧迫": ("赶紧", "马上", "限时", "最后", "抓紧", "仅剩", "手慢无", "不要错过"),
    "褒义评价": (
        "绝了", "好穿", "舒服", "显瘦", "好看", "喜欢", "高级", "宝藏", "惊艳", "爱了",
        "柔软", "亲肤",
    ),
    "痛点": (
        "下垂", "外扩", "勒", "闷", "尴尬", "难看", "松垮", "起球", "显胖", "副乳",
        "空杯", "跑杯",
    ),
}

#: 祈使 / 行动引导词（不要单字「别」：会把「特别喜欢」误判成祈使）
_IMPERATIVE_WORDS = (
    "赶紧", "点个关注", "关注", "下单", "购买", "点击", "进入", "去买", "试试",
    "请", "记得", "千万别", "别错过", "不要错过", "去看看", "抢购",
)

#: 感叹词（不含「真的」：「薄是真的薄」是陈述不是感叹）
_EXCLAIM_WORDS = ("太", "绝了", "哇", "天哪", "简直")

#: 句子功能五类（写作台句式样本分组用）；空串 = 未归类（宁可不归类，不硬塞）
SENTENCE_FUNCTIONS: tuple[str, ...] = ("pain", "selling", "proof", "price", "guide")
FUNCTION_LABELS: dict[str, str] = {
    "pain": "痛点",
    "selling": "卖点",
    "proof": "证据",
    "price": "价格",
    "guide": "引导",
}
#: 行动引导词
_GUIDE_WORDS = (
    "下单", "购买", "点击", "进入", "直播间", "购物车", "小黄车", "链接", "抢购", "入手",
    "去买", "去看看", "试试", "关注", "领券", "加购", "秒杀",
)
#: 证据词（实测 / 检测 / 数据）
_PROOF_WORDS = (
    "实测", "亲测", "实验", "检测", "认证", "报告", "数据", "对比", "权威", "测试", "证明",
    "成分", "专利",
)
#: 卖点 / 产品描述词
_SELLING_WORDS = (
    "采用", "设计", "材质", "面料", "工艺", "功能", "升级", "科技", "无钢圈", "聚拢", "透气",
    "支撑", "版型", "显瘦", "好穿", "舒服", "亲肤", "柔软", "高级",
)
#: 痛点词（复用情绪词表的痛点组，补几个常见说法）
_PAIN_WORDS = (*EMOTION_LEXICON["痛点"], "烦恼", "怎么办", "困扰", "难受", "崩溃")
#: 段落名提示 → 功能（段落名包含关键词即映射到该功能）
_SEGMENT_HINTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("price", ("价格", "福利", "优惠", "促销")),
    ("guide", ("引导", "直播", "下单", "转化")),
    ("proof", ("背书", "信任", "证据", "实测", "演示")),
    ("pain", ("痛点",)),
    ("selling", ("卖点", "产品介绍", "引出产品")),
)


@dataclass(frozen=True, slots=True)
class SentenceFeature:
    """一句口播的话术特征。"""

    shot_index: int
    sentence_index: int
    text: str
    chars: int
    sentence_type: str  # question | exclamation | imperative | statement
    is_question: bool
    has_price: bool
    emotion_words: tuple[str, ...]


def split_sentences(text: str) -> list[str]:
    """按句末标点切句；空句与纯标点丢掉。"""
    out: list[str] = []
    for match in _SPLIT_RE.finditer(text or ""):
        piece = match.group(0).strip()
        if piece and _PUNCT_RE.sub("", piece):
            out.append(piece)
    return out


def _chars(text: str) -> int:
    return len(_PUNCT_RE.sub("", text))


def _find_emotions(text: str) -> tuple[str, ...]:
    words: list[str] = []
    for group in EMOTION_LEXICON.values():
        for word in group:
            if word in text and word not in words:
                words.append(word)
    return tuple(words)


#: 句末标点（切句保留标点，判「句末语气词」前要先剥掉它们）
_TRAILING_PUNCT = "。！？!?；;，,、.…~～ 	　"


def is_question(text: str) -> bool:
    stripped = text.strip()
    if stripped.endswith(("？", "?")):
        return True
    if stripped.rstrip(_TRAILING_PUNCT).endswith(_QUESTION_PARTICLES):
        return True
    return any(word in stripped for word in _QUESTION_WORDS)


def has_price(text: str) -> bool:
    return bool(_PRICE_RE.search(text)) or any(word in text for word in _PROMO_WORDS)


def sentence_type(text: str) -> str:
    """句式：疑问 > 感叹 > 祈使 > 陈述。"""
    stripped = text.strip()
    if is_question(stripped):
        return "question"
    if stripped.endswith(("！", "!")) or any(word in stripped for word in _EXCLAIM_WORDS):
        return "exclamation"
    if any(word in stripped for word in _IMPERATIVE_WORDS):
        return "imperative"
    return "statement"


def sentence_feature(shot_index: int, sentence_index: int, text: str) -> SentenceFeature:
    return SentenceFeature(
        shot_index=shot_index,
        sentence_index=sentence_index,
        text=text,
        chars=_chars(text),
        sentence_type=sentence_type(text),
        is_question=is_question(text),
        has_price=has_price(text),
        emotion_words=_find_emotions(text),
    )


def segment_function(segment_label: str) -> str:
    """段落名 → 句子功能提示；对不上返回空串。"""
    label = (segment_label or "").strip()
    if not label:
        return ""
    for function, keywords in _SEGMENT_HINTS:
        if any(word in label for word in keywords):
            return function
    return ""


def sentence_function(
    text: str,
    *,
    has_price_value: bool,
    sentence_type_value: str,
    segment_label: str = "",
) -> str:
    """句子功能（确定性规则，不调模型）：价格 > 引导 > 段落名提示 > 证据 > 卖点 > 痛点 > 空。

    拿不准就不归类（返回空串），不硬塞 —— 句式样本宁可少一条，不要错一条。
    """
    stripped = (text or "").strip()
    if not stripped:
        return ""
    if has_price_value:
        return "price"
    if sentence_type_value == "imperative" or any(word in stripped for word in _GUIDE_WORDS):
        return "guide"
    hinted = segment_function(segment_label)
    if hinted:
        return hinted
    if any(word in stripped for word in _PROOF_WORDS):
        return "proof"
    if any(word in stripped for word in _SELLING_WORDS) or any(
        word in stripped for word in EMOTION_LEXICON["褒义评价"]
    ):
        return "selling"
    if any(word in stripped for word in _PAIN_WORDS):
        return "pain"
    return ""


def extract_speech_features(result: Mapping[str, Any] | None) -> list[SentenceFeature]:
    """从报告 result 的镜头口播（transcript_zh）抽句子级话术特征。"""
    if not isinstance(result, Mapping):
        return []
    out: list[SentenceFeature] = []
    index = 0
    for shot in result.get("shots") or []:
        if not isinstance(shot, Mapping):
            continue
        try:
            shot_index = int(shot.get("index") or 0)
        except (TypeError, ValueError):
            shot_index = 0
        text = shot.get("transcript_zh") or shot.get("transcript_original") or ""
        if not isinstance(text, str) or not text.strip():
            continue
        for sentence in split_sentences(text):
            out.append(sentence_feature(shot_index, index, sentence))
            index += 1
    return out


def summarize_features(features: Sequence[SentenceFeature]) -> dict[str, Any]:
    """聚合到成片级：句数、问句数、含价格句数、情绪词分布、首句（开场白）。"""
    if not features:
        return {
            "sentences": 0,
            "questions": 0,
            "price_sentences": 0,
            "emotion_words": [],
            "first_sentence": "",
            "first_sentence_type": "",
        }
    emotions: list[str] = []
    for feature in features:
        for word in feature.emotion_words:
            if word not in emotions:
                emotions.append(word)
    first = features[0]
    return {
        "sentences": len(features),
        "questions": sum(1 for f in features if f.is_question),
        "price_sentences": sum(1 for f in features if f.has_price),
        "emotion_words": emotions,
        "first_sentence": first.text,
        "first_sentence_type": first.sentence_type,
    }
