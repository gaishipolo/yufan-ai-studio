"""结构指纹：把成片的内容特征压成「结构要素集合」，用 Jaccard 相似度找同结构对照。

内容人判断一个元素有没有用，靠的是「同样的结构，只换了一个东西」的对照。结构要素集合 =
段落 + 创意形式 + 中段手法 + 结尾手法 + 核心卖点，**不含被交换的变量**（默认开头手法）——
两条成片的结构相似度达到阈值、而变量取值不同，就是一组可比对照。

为什么不用「完全相等的结构键」：实测 200 份真实报告里段落序列有 180 种不同取值，精确相等
只能配出 1 对「同结构不同钩子」（验收要求 ≥5 组）；改用集合 Jaccard（阈值 0.5）后，池内
（消耗 ≥¥500）能配出 7 对。门槛与池子一致（`review.DEFAULT_MIN_COST`），且两边变量取值
必须非空——一边没有开头标签的「对照」是噪声。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from itertools import combinations

from modules.teardown.review_math import ReviewEntry

#: 可被交换的「变量」→ ReviewEntry 上的属性名。
VARIABLE_FIELDS: dict[str, str] = {
    "open": "open_tags",
    "form": "form_tags",
    "end": "end_tags",
}

#: 结构相似度阈值（Jaccard）。实测 0.5 在 200 份抽样池内（58 条）配出 7 对；0.55 只剩 4 对。
DEFAULT_MIN_SIMILARITY = 0.5
#: 最小消耗门槛，与 `review.DEFAULT_MIN_COST` 一致。
DEFAULT_MIN_COST = 500.0


def _norm(values: Sequence[str]) -> tuple[str, ...]:
    return tuple(sorted({str(v).strip() for v in values if str(v).strip()}))


def _norm_segments(segments: Sequence[tuple[str, str]]) -> tuple[tuple[str, str], ...]:
    return tuple((label, stage) for label, stage in segments if str(label).strip())


def fingerprint(entry: ReviewEntry, *, exclude: str = "open") -> frozenset[tuple[str, str]]:
    """结构要素集合（不含被交换的变量那一维）。"""
    out: set[tuple[str, str]] = set()
    for label, _stage in _norm_segments(entry.segments):
        out.add(("seg", label))
    if exclude != "open":
        out.update(("open", t) for t in _norm(entry.open_tags))
    if exclude != "form":
        out.update(("form", t) for t in _norm(entry.form_tags))
    out.update(("mid", t) for t in _norm(entry.mid_tags))
    if exclude != "end":
        out.update(("end", t) for t in _norm(entry.end_tags))
    out.update(("sp", t) for t in _norm(entry.core_selling_points))
    return frozenset(out)


def jaccard(left: frozenset[tuple[str, str]], right: frozenset[tuple[str, str]]) -> float:
    """两个结构要素集合的 Jaccard 相似度；空集合记 0。"""
    if not left or not right:
        return 0.0
    inter = len(left & right)
    if not inter:
        return 0.0
    return inter / len(left | right)


@dataclass(frozen=True, slots=True)
class VariablePair:
    """一组「同结构、变量不同」的成片对。"""

    left: ReviewEntry
    right: ReviewEntry
    variable: str
    left_value: tuple[str, ...]
    right_value: tuple[str, ...]
    similarity: float


def find_variable_pairs(
    entries: Sequence[ReviewEntry],
    *,
    variable: str = "open",
    min_similarity: float = DEFAULT_MIN_SIMILARITY,
    min_cost: float = DEFAULT_MIN_COST,
    limit: int = 50,
) -> list[VariablePair]:
    """在复盘池内找「结构相似度 ≥ 阈值、变量取值不同」的成片对；按相似度降序。"""
    field = VARIABLE_FIELDS.get(variable)
    if field is None:
        raise ValueError(f"不支持的变量：{variable}（可选：{'、'.join(VARIABLE_FIELDS)}）")
    pool = [e for e in entries if e.metrics.cost >= min_cost]
    fps = {id(e): fingerprint(e, exclude=variable) for e in pool}
    values = {id(e): _norm(getattr(e, field)) for e in pool}
    pairs: list[VariablePair] = []
    for left, right in combinations(pool, 2):
        lv, rv = values[id(left)], values[id(right)]
        if not lv or not rv or lv == rv:
            continue
        sim = jaccard(fps[id(left)], fps[id(right)])
        if sim < min_similarity:
            continue
        pairs.append(
            VariablePair(
                left=left,
                right=right,
                variable=variable,
                left_value=lv,
                right_value=rv,
                similarity=round(sim, 4),
            )
        )
    pairs.sort(key=lambda p: (-p.similarity, -(p.left.metrics.cost + p.right.metrics.cost)))
    return pairs[:limit]
