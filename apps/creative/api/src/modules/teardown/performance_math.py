"""表现分析口径与元素抽取（Phase 3，纯函数，无数据库依赖）。

口径对齐 tang-studio performance.py / metrics.js：
- 九维元素默认选项、卖点 / 口播关键词一律以 tang 默认值为准，可经 app_meta 覆盖；
- 指标口径：ROI = 金额 / 消耗（消耗 > 0 才算有效）；达标：金额 >= 底线 * 消耗。
  本仓库投放快照金额单位是元，底线是 ROI 倍数（2.5 等价 tang 的 250 分位阈值）。
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Iterable, Mapping, Sequence
from decimal import Decimal, InvalidOperation
from typing import Any

#: 九个元素维度（顺序与 tang performance.py NAMES 一致）
DIMENSIONS: tuple[str, ...] = (
    "出镜主体",
    "拍摄场景",
    "展示动作",
    "卖点",
    "口播讲法",
    "景别",
    "运镜",
    "画面文字",
    "人物细分",
)
#: 透视额外派生维度（仅展示 / 交叉用，不参与复核）
DERIVED_DIMENSIONS: tuple[str, ...] = (
    "段落",
    "功能标签",
    "镜头位置",
    "表达形式",
    "相似片段",
    "复用区间",
)
ALL_DIMENSIONS: tuple[str, ...] = DIMENSIONS + DERIVED_DIMENSIONS

UNKNOWN = "待确认"
POINT_OTHER = "其他卖点"
POINT_NONE = "未标卖点"
SPEECH_OTHER = "其他口播"
SPEECH_NONE = "无口播记录"
TEXT_YES = "有画面文字"
TEXT_NO = "未识别字幕"
#: 卖点 / 口播里的「未知 / 其他」：多选时只能单选（对齐 tang review 校验）
UNKNOWN_VALUES = frozenset({UNKNOWN, POINT_OTHER, POINT_NONE, SPEECH_OTHER, SPEECH_NONE})

DEFAULT_POINTS: tuple[tuple[str, str], ...] = (
    ("支撑聚拢", "支撑|承托|聚拢|托举|防下垂|上提"),
    ("胸型修饰", "胸型|显小|显大|塑形|收副乳|包裹"),
    ("舒适贴合", "舒[适服]|亲肤|不勒|柔软|贴合|无钢圈"),
    ("面料弹性", "弹力|弹性|回弹|拉伸"),
    ("透气", "透气|凉爽"),
    ("无痕", "无痕|无缝"),
    ("肩带调节", "肩带|调节扣"),
    ("款式外观", "款式|颜值|好看|蕾丝|美观"),
    ("价格优惠", "优惠|性价比|价格|便宜|划算|实惠|低价"),
)
DEFAULT_SPEECH: tuple[tuple[str, str], ...] = (
    ("提问引入", "吗|怎么|为什么|多少|什么|？"),
    ("价格对比", "千块|价格|贵|便宜|块钱|划算|有钱|元|优惠"),
    ("体验描述", "舒服|舒适|试穿|穿过|上身|感觉|好看"),
    ("痛点描述", "勒|下垂|副乳|外扩|松垮|跑杯"),
    ("功能说明", "聚拢|支撑|塑形|胸型|调节|无痕|弹力|面料"),
    ("品牌提及", "雨范"),
    ("行动引导", "赶紧|下单|直播|点击|链接|抢购|快来"),
)
DEFAULT_OPTIONS: tuple[tuple[str, ...], ...] = (
    ("成人出镜", "商品为主", "环境画面"),
    ("室内展示", "户外", "试衣间", "居家场景"),
    ("真人讲述", "侧面试穿", "静态上身", "手持展示", "肩带调节", "拉伸面料", "细节展示"),
    tuple(label for label, _ in DEFAULT_POINTS) + (POINT_OTHER, POINT_NONE),
    tuple(label for label, _ in DEFAULT_SPEECH) + (SPEECH_OTHER, SPEECH_NONE),
    ("特写", "近景", "中景", "全景", "远景"),
    ("固定", "手持", "跟随", "推近", "拉远"),
    (TEXT_YES, TEXT_NO),
    ("单人", "多人", "手部展示", "未见人物"),
)

MAX_OPTIONS_PER_DIM = 40
MAX_KEYWORDS = 80
MAX_KEYWORD_PATTERN = 120
MAX_OPTION_LEN = 20


def default_vocab() -> dict[str, Any]:
    """返回一份全新的默认词表（调用方可以安全修改）。"""

    return {
        "options": [list(opts) for opts in DEFAULT_OPTIONS],
        "points": [{"label": label, "pattern": rx} for label, rx in DEFAULT_POINTS],
        "speech": [{"label": label, "pattern": rx} for label, rx in DEFAULT_SPEECH],
    }


def _clean_list(values: Any, index: int, *, require: Sequence[str] = ()) -> list[str]:
    if not isinstance(values, list):
        raise ValueError(f"「{DIMENSIONS[index]}」选项必须是数组")
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in values:
        if not isinstance(raw, str):
            raise ValueError(f"「{DIMENSIONS[index]}」选项必须是文本")
        item = raw.strip()
        if not item:
            continue
        if len(item) > MAX_OPTION_LEN:
            raise ValueError(f"「{DIMENSIONS[index]}」选项「{item[:12]}…」超过 {MAX_OPTION_LEN} 字")
        if item in seen:
            raise ValueError(f"「{DIMENSIONS[index]}」选项「{item}」重复")
        seen.add(item)
        cleaned.append(item)
    if not cleaned:
        raise ValueError(f"「{DIMENSIONS[index]}」至少保留一个选项")
    if len(cleaned) > MAX_OPTIONS_PER_DIM:
        raise ValueError(f"「{DIMENSIONS[index]}」选项最多 {MAX_OPTIONS_PER_DIM} 个")
    for need in require:
        if need not in seen:
            raise ValueError(f"「{DIMENSIONS[index]}」必须保留选项「{need}」")
    return cleaned


def _clean_keywords(
    values: Any, *, dim: int, allowed: Iterable[str], label: str
) -> list[dict[str, str]]:
    if not isinstance(values, list):
        raise ValueError(f"「{label}」关键词必须是数组")
    cleaned: list[dict[str, str]] = []
    seen: set[str] = set()
    allowed_set = set(allowed)
    for raw in values:
        if not isinstance(raw, dict):
            raise ValueError(f"「{label}」关键词格式不正确")
        name = str(raw.get("label") or "").strip()
        pattern = str(raw.get("pattern") or "").strip()
        if not name or not pattern:
            raise ValueError(f"「{label}」关键词需要同时填写名称和匹配规则")
        if len(name) > MAX_OPTION_LEN or len(pattern) > MAX_KEYWORD_PATTERN:
            raise ValueError(f"「{label}」关键词「{name[:12]}」过长")
        if name in seen:
            raise ValueError(f"「{label}」关键词「{name}」重复")
        if name not in allowed_set:
            raise ValueError(
                f"「{label}」关键词「{name}」不在「{DIMENSIONS[dim]}」选项里，请先在选项里保留它"
            )
        try:
            re.compile(pattern)
        except re.error as exc:
            raise ValueError(f"「{label}」关键词「{name}」匹配规则不合法：{exc}") from exc
        seen.add(name)
        cleaned.append({"label": name, "pattern": pattern})
    if len(cleaned) > MAX_KEYWORDS:
        raise ValueError(f"「{label}」关键词最多 {MAX_KEYWORDS} 条")
    return cleaned


def normalize_vocab(raw: Any, *, strict: bool = True) -> dict[str, Any]:
    """校验并规范化词表；strict=False 时脏数据回落默认（用于读取时兜底）。"""

    try:
        if not isinstance(raw, dict):
            raise ValueError("词表格式不正确")
        options_raw = raw.get("options")
        if not isinstance(options_raw, list) or len(options_raw) != len(DIMENSIONS):
            raise ValueError(f"词表必须提供 {len(DIMENSIONS)} 个维度的选项")
        requires: dict[int, tuple[str, ...]] = {
            3: (POINT_OTHER, POINT_NONE),
            4: (SPEECH_OTHER, SPEECH_NONE),
            7: (TEXT_YES, TEXT_NO),
        }
        options = [
            _clean_list(opts, i, require=requires.get(i, ()))
            for i, opts in enumerate(options_raw)
        ]
        points = _clean_keywords(
            raw.get("points", []), dim=3, allowed=options[3], label="卖点"
        )
        speech = _clean_keywords(
            raw.get("speech", []), dim=4, allowed=options[4], label="口播"
        )
        return {"options": options, "points": points, "speech": speech}
    except ValueError:
        if strict:
            raise
        return default_vocab()


def vocab_version(vocab: Mapping[str, Any]) -> str:
    payload = json.dumps(vocab, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def is_default_vocab(vocab: Mapping[str, Any]) -> bool:
    return vocab == default_vocab()


def base_terms(vocab: Mapping[str, Any]) -> list[list[str]]:
    """每维的初始选项 + 未知占位（与 tang terms 结构一致）。"""

    terms: list[list[str]] = []
    for opts in vocab["options"]:
        values = [str(v) for v in opts]
        if UNKNOWN not in values:
            values.append(UNKNOWN)
        terms.append(values)
    return terms


def add_terms(terms: list[list[str]], values: Sequence[Any]) -> None:
    """把识别出的新取值插到该维「待确认」占位之前（与 tang 动态词表一致）。"""

    for dim, value in enumerate(values):
        items = value if isinstance(value, list) else [value]
        for item in items:
            if not isinstance(item, str) or not item or item in terms[dim]:
                continue
            if terms[dim] and terms[dim][-1] == UNKNOWN:
                terms[dim].insert(-1, item)
            else:
                terms[dim].append(item)


# --------------------------------------------------------------------------- #
# 元素抽取（结构化 elements 优先，旧报告回退自由文本 + 关键词规则）
# --------------------------------------------------------------------------- #
_FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    "visual": ("visual", "画面", "desc", "description", "shot", "content"),
    "shot_size": ("shot_size", "景别"),
    "camera_move": ("camera_move", "运镜"),
    "scene": ("scene", "场景"),
    "character": ("character", "人物", "出镜人物"),
    "action": ("action", "动作"),
    "props": ("props", "道具"),
}


def _pick_field(fields: Mapping[str, Any], key: str) -> str:
    for alias in _FIELD_ALIASES.get(key, (key,)):
        value = fields.get(alias)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _clean_category(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    item = value.strip()
    if not item or len(item) > MAX_OPTION_LEN or item in {"不确定", "未知", "无"}:
        return ""
    return item


def _matches(entries: Sequence[Mapping[str, str]], value: str, default: str) -> list[str]:
    found = [str(e["label"]) for e in entries if re.search(str(e["pattern"]), value)]
    return found or [default]


def match_speech(vocab: Mapping[str, Any], text: str) -> list[str]:
    """按词表关键词匹配口播讲法（供时间窗内台词重算复用）。"""

    value = (text or "").strip()
    return _matches(vocab["speech"], value, SPEECH_OTHER if value else SPEECH_NONE)


_CAPTION_NONE_RE = re.compile(r"无$|无字幕|未识别|无明显|无文字")
_SPEECH_ACTION_RULES: tuple[tuple[str, str], ...] = (
    ("手机|屏幕", "展示手机"),
    ("手持|手拿|举起", "手持展示"),
    ("特写|细节", "细节展示"),
    ("站立|站姿", "静态上身"),
    ("讲解|讲话|说话", "真人讲述"),
)


def _category(
    key: str,
    attrs: Mapping[str, Any],
    picture: Mapping[str, str],
    desc: str,
) -> str:
    raw = attrs.get(key)
    if raw:
        # 与 tang category() 一致：模型给了值但不合格（未知 / 超长等）直接记待确认，
        # 只有值为空时才走关键词兜底
        return _clean_category(raw) or UNKNOWN
    people_text = desc + picture["人物"]
    if key == "主体" and re.search(r"女子|女性|女士|男子|男性|模特|女生|女人", people_text):
        return "成人出镜"
    if key == "人物细分":
        people = picture["人物"]
        if re.search(r"多人|[二三四五两2-5][人名位]|多位", people):
            return "多人"
        if re.search(r"单人|一名|一位", people):
            return "单人"
    if key == "场景":
        if "室内" in picture["场景"]:
            return "室内展示"
        if "户外" in picture["场景"]:
            return "户外"
    if key == "动作":
        for rx, label in _SPEECH_ACTION_RULES:
            if re.search(rx, desc):
                return label
    return UNKNOWN


def tag_shot(
    shot: Mapping[str, Any],
    vocab: Mapping[str, Any],
    *,
    words: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """把一条报告镜头映射为九维元素值（dims 3/4 为多选数组）。"""

    fields_raw = shot.get("fields")
    fields: Mapping[str, Any] = fields_raw if isinstance(fields_raw, dict) else {}
    visual = _pick_field(fields, "visual")
    desc = visual or " ".join(
        str(v).strip() for v in fields.values() if isinstance(v, str) and v.strip()
    )
    on_screen = shot.get("on_screen_text")
    if isinstance(on_screen, list):
        caption = " ".join(str(s) for s in on_screen if s)
    else:
        caption = str(on_screen or "")
    picture = {
        "画面": visual or desc,
        "画面上的字": caption,
        "场景": _pick_field(fields, "scene"),
        "人物": _pick_field(fields, "character"),
        "景别": _pick_field(fields, "shot_size"),
        "运镜": _pick_field(fields, "camera_move"),
    }
    attrs_raw = shot.get("elements")
    attrs: Mapping[str, Any] = attrs_raw if isinstance(attrs_raw, dict) else {}
    point = str(shot.get("proven_selling_points") or "").strip()
    line = str(shot.get("transcript_zh") or shot.get("transcript_original") or "").strip()
    options = vocab["options"]
    shot_size = next((v for v in options[5] if v in picture["景别"]), UNKNOWN)
    camera = next(
        (v for v in options[6] if v in picture["运镜"] and "无法" not in picture["运镜"]),
        UNKNOWN,
    )
    text_value = (
        TEXT_YES
        if caption and not _CAPTION_NONE_RE.match(caption)
        else TEXT_NO
    )
    values: list[Any] = [
        _category("主体", attrs, picture, desc),
        _category("场景", attrs, picture, desc),
        _category("动作", attrs, picture, desc),
        _matches(vocab["points"], point, POINT_OTHER if point else POINT_NONE),
        _matches(vocab["speech"], line, SPEECH_OTHER if line else SPEECH_NONE),
        shot_size,
        camera,
        text_value,
        _category("人物细分", attrs, picture, desc),
    ]
    return {"v": values, "caption": caption[:150]}


def element_version(
    *, report_id: str, shot: Mapping[str, Any], vocab_digest: str
) -> str:
    payload = {
        "reportId": report_id,
        "index": shot.get("index"),
        "startSec": shot.get("start_sec"),
        "endSec": shot.get("end_sec"),
        "fields": shot.get("fields") or {},
        "elements": shot.get("elements") or {},
        "onScreenText": shot.get("on_screen_text") or [],
        "provenSellingPoints": shot.get("proven_selling_points") or "",
        "transcriptZh": shot.get("transcript_zh") or "",
        "transcriptOriginal": shot.get("transcript_original") or "",
        "vocab": vocab_digest,
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def validate_review_values(
    values: Any, terms: Sequence[Sequence[str]]
) -> list[Any]:
    """复核九维值校验：卖点 / 口播为多选，未知与其他只能单选。"""

    if not isinstance(values, list) or len(values) != len(DIMENSIONS):
        raise ValueError("请重新加载元素（需要 9 个维度）")
    cleaned: list[Any] = []
    for dim, (value, choices) in enumerate(zip(values, terms, strict=True)):
        allowed = set(choices)
        if dim in (3, 4):
            if (
                not isinstance(value, list)
                or not 1 <= len(value) <= len(choices)
                or any(not isinstance(v, str) or v not in allowed for v in value)
                or len(set(value)) != len(value)
                or (len(value) > 1 and set(value) & UNKNOWN_VALUES)
            ):
                raise ValueError("请核对卖点或口播选项，未知或其他需单选")
            cleaned.append(list(value))
        else:
            if not isinstance(value, str) or value not in allowed:
                raise ValueError("请选择词表内的元素")
            cleaned.append(value)
    return cleaned


# --------------------------------------------------------------------------- #
# 口径引擎（metrics.js 等价实现，金额单位：元）
# --------------------------------------------------------------------------- #
def _num(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        return number if math.isfinite(number) else None
    try:
        text = str(value).replace(",", "").strip()
        if not text:
            return None
        number = float(text)
        return number if math.isfinite(number) else None
    except (TypeError, ValueError):
        return None


def _dec(value: float) -> Decimal:
    return Decimal(str(value))


def roi_of(item: Mapping[str, Any], key: str = "pay") -> float | None:
    cost = _num(item.get("cost"))
    value = _num(item.get(key))
    if cost is None or cost <= 0 or value is None:
        return None
    return value / cost


def pass_of(item: Mapping[str, Any], threshold: float, key: str = "pay") -> bool | None:
    cost = _num(item.get("cost"))
    value = _num(item.get(key))
    if cost is None or cost <= 0 or value is None:
        return None
    try:
        return _dec(value) >= _dec(float(threshold)) * _dec(cost)
    except (InvalidOperation, ValueError):
        return None


def status_of(item: Mapping[str, Any], threshold: float, basis: str = "pay") -> str:
    result = pass_of(item, threshold, basis)
    if result is None:
        return "pending"
    return "pass" if result else "fail"


def _sum(rows: Sequence[Mapping[str, Any]], key: str) -> float:
    total = 0.0
    for row in rows:
        value = _num(row.get(key))
        if value is not None:
            total += value
    return total


def _ratio(rows: Sequence[Mapping[str, Any]], numerator: str, denominator: str) -> float | None:
    den = _sum(rows, denominator)
    if den <= 0:
        return None
    return _sum(rows, numerator) / den


def _sort_cost_desc(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    def key(row: Mapping[str, Any]) -> tuple[int, float, str]:
        cost = _num(row.get("cost"))
        return (
            0 if cost is not None else 1,
            -(cost if cost is not None else 0.0),
            str(row.get("task") or ""),
        )

    return sorted(rows, key=key)


def aggregate(
    input_rows: Sequence[Mapping[str, Any]],
    *,
    threshold: float = 2.5,
    basis: str = "pay",
) -> dict[str, Any]:
    """按 metrics.js 的 aggregate 口径聚合；按 task（报告）去重。"""

    dedup: dict[str, Mapping[str, Any]] = {}
    for row in input_rows:
        task = str(row.get("task") or row.get("reportId") or row.get("id") or "")
        if task not in dedup:
            dedup[task] = row
    rows = _sort_cost_desc([dict(r) for r in dedup.values()])
    usable = [r for r in rows if roi_of(r, basis) is not None]
    valid = len(usable)
    ok = [r for r in usable if pass_of(r, threshold, basis)]
    big = ok[0] if ok else None
    top = usable[0] if usable else (rows[0] if rows else None)
    cost = _sum(usable, "cost") if valid else None
    qualified = _sum(ok, "cost") if valid else None
    ctr_rows = [
        r
        for r in rows
        if _num(r.get("clicks")) is not None
        and (_num(r.get("shows")) is not None and float(_num(r.get("shows")) or 0) > 0)
    ]
    costs: list[float] = []
    for r in rows:
        cost_value = _num(r.get("cost"))
        if cost_value is not None:
            costs.append(cost_value)
    prices = sorted(costs)
    median: float | None = None
    if prices:
        middle = len(prices) >> 1
        median = (prices[middle] + prices[(len(prices) - 1) >> 1]) / 2
    net_rows = [r for r in rows if roi_of(r, "net") is not None]
    weighted = _ratio(ok, basis, "cost")
    all_roi = _ratio(usable, basis, "cost")
    trim = _ratio(usable[1:], basis, "cost") if len(usable) > 1 else None
    big_cost = _num(big.get("cost")) if big is not None else None
    ratio = (big_cost / qualified) if big_cost is not None and qualified else None
    after = (
        (qualified - (big_cost or 0.0))
        if valid and qualified is not None
        else None
    )
    return {
        "count": len(rows),
        "valid": valid,
        "hits": len(ok),
        "hit": (len(ok) / valid) if valid else None,
        "cost": cost,
        "qualified": qualified,
        "weighted": weighted,
        "all": all_roi,
        "trim": trim,
        "net": _ratio(net_rows, "net", "cost"),
        "ctr": _ratio(ctr_rows, "clicks", "shows"),
        "ratio": ratio,
        "after": after,
        "median": median,
        "big_id": str(big.get("id") or "") if big is not None else "",
        "big_n": big.get("n") if big is not None else None,
        "big_title": str(big.get("title") or "") if big is not None else "",
        "big_cost": big_cost,
        "top_id": str(top.get("id") or "") if top is not None else "",
    }


def group_keys(item: Mapping[str, Any], by: str) -> list[str]:
    frame = item.get("frame") or ["待标注", "未标实测", "待标注"]
    if by == "start":
        return [str(frame[0])]
    if by == "mid":
        return [str(frame[1])]
    if by == "end":
        return [str(frame[2])]
    return ["|".join(str(v) for v in frame[:3])]
