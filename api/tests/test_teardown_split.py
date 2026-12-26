"""镜头切分改进：切点双向间距、候选段数保护、超长镜头按口播句子边界拆分（无口播均分兜底）。"""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from modules.teardown import pipeline


def test_build_shots_filters_cuts_with_two_sided_gap_and_anchors() -> None:
    # 距上一个保留切点太近：丢弃后一个（保留较早的 1.0）
    assert [s.start_sec for s in pipeline.build_shots([1.0, 1.5], 4.0, min_seconds=0.8)] == [
        0.0,
        1.0,
    ]
    # 距下一个锚点太近的切点丢弃；锚点本身始终保留
    near = pipeline.build_shots([3.5, 3.8], 5.0, min_seconds=0.8, anchors=[4.0])
    assert [(s.start_sec, s.end_sec) for s in near] == [(0.0, 4.0), (4.0, 5.0)]
    # 锚点区间两侧都按 min_seconds 检查
    both = pipeline.build_shots([1.4, 2.0], 6.0, min_seconds=0.8, anchors=[1.0, 5.6])
    assert [s.start_sec for s in both] == [0.0, 1.0, 2.0, 5.6]


def test_build_shots_rejects_excessive_segments() -> None:
    boundaries = [float(i) for i in range(1, 1002)]
    with pytest.raises(pipeline.PipelineError, match="1000"):
        pipeline.build_shots(boundaries, 1002.0, min_seconds=0.1)


def test_split_long_shots_uses_sentence_marks_then_even_fallback() -> None:
    spans = [
        pipeline.ShotSpan(1, 0.0, 2.13),
        pipeline.ShotSpan(2, 2.13, 4.1),
        pipeline.ShotSpan(3, 4.1, 21.73),
    ]
    marks = [4.86, 6.06, 7.28, 9.54, 10.14, 11.24, 12.28, 13.22, 13.86, 16.28, 18.1]
    split = pipeline.split_long_shots(spans, max_seconds=15.0, sentence_marks=marks)
    assert [(s.index, s.start_sec, s.end_sec) for s in split] == [
        (1, 0.0, 2.13),
        (2, 2.13, 4.1),
        (3, 4.1, 13.22),
        (4, 13.22, 21.73),
    ]
    # 无句子边界：按均分兜底，每段 ≤ 上限且首尾相接覆盖全片
    even = pipeline.split_long_shots([pipeline.ShotSpan(1, 0.0, 32.0)], max_seconds=15.0)
    assert len(even) == 3
    assert even[0].start_sec == 0.0 and even[-1].end_sec == 32.0
    assert all(a.end_sec == b.start_sec for a, b in zip(even, even[1:], strict=False))
    assert all(s.end_sec - s.start_sec <= 15.0 for s in even)
    # 句子边界离边缘太近不选（避免碎段），仍保证每段 ≤ 上限
    edge = pipeline.split_long_shots(
        [pipeline.ShotSpan(1, 0.0, 16.0)], max_seconds=15.0, sentence_marks=[0.2, 15.9]
    )
    assert all(0.8 < s.end_sec - s.start_sec <= 15.0 for s in edge)
    # 超长段可连续多次拆分，每段 ≤ 上限
    many = pipeline.split_long_shots(
        [pipeline.ShotSpan(1, 0.0, 44.0)], max_seconds=15.0, sentence_marks=[12.0, 24.0, 36.0]
    )
    assert [s.start_sec for s in many] == [0.0, 12.0, 24.0, 36.0]
    assert all(s.end_sec - s.start_sec <= 15.0 for s in many)
    # 没有超过上限时原样返回（只重排编号）
    same = pipeline.split_long_shots([pipeline.ShotSpan(5, 0.0, 10.0)])
    assert [(s.index, s.start_sec, s.end_sec) for s in same] == [(1, 0.0, 10.0)]


def test_sentence_boundaries_from_segments() -> None:
    marks = pipeline.sentence_boundaries(
        [
            {"start_sec": 0.0, "end_sec": 2.12},
            {"start_sec": 2.12, "end_sec": 3.94},
            {"start_sec": "bad", "end_sec": 5.0},
            {"start_sec": 6.0, "end_sec": 5.0},
            "x",
        ]
    )
    assert marks == [0.0, 2.12, 3.94]


def test_local_word_timing_returns_words_and_segments(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(pipeline, "extract_audio", lambda video, audio, timeout=0.0: None)

    class FakeLocal:
        def transcribe(self, path: Any, language: str) -> Any:
            return SimpleNamespace(
                words=[
                    SimpleNamespace(start=0.2, end=0.6, text="你"),
                    SimpleNamespace(start=0.6, end=0.8, text=" "),
                ],
                segments=[
                    SimpleNamespace(start=0.0, end=1.2, text="第一句"),
                    SimpleNamespace(start=1.4, end=2.0, text="[音乐]"),
                ],
            )

    monkeypatch.setattr(pipeline, "get_local_transcriber", lambda: FakeLocal())
    words, segments = asyncio.run(pipeline._local_word_timing(tmp_path / "v.mp4", "zh"))
    assert words == [{"start_sec": 0.2, "end_sec": 0.6, "text": "你"}]
    assert segments == [{"start_sec": 0.0, "end_sec": 1.2, "text": "第一句"}]

    def boom() -> Any:
        raise RuntimeError("no model")

    monkeypatch.setattr(pipeline, "get_local_transcriber", boom)
    assert asyncio.run(pipeline._local_word_timing(tmp_path / "v.mp4", "zh")) == ([], [])


def test_assign_whisper_transcripts_uses_max_overlap() -> None:
    shots = [
        {"index": 1, "start_sec": 0.0, "end_sec": 2.13},
        {"index": 2, "start_sec": 2.13, "end_sec": 4.1},
        {"index": 3, "start_sec": 4.1, "end_sec": 21.73},
    ]
    segments = [
        {"start_sec": 0.0, "end_sec": 0.54, "original": "239"},
        {"start_sec": 1.48, "end_sec": 2.12, "original": "有点贵"},
        {"start_sec": 2.12, "end_sec": 2.9, "original": "199"},
        {"start_sec": 3.3, "end_sec": 3.94, "original": "还是贵"},
        {"start_sec": 3.94, "end_sec": 4.86, "original": "149"},
        {"start_sec": 4.86, "end_sec": 6.06, "original": "今天给我降到底"},
    ]
    pipeline._assign_transcripts_by_overlap(shots, segments)
    # 跨 4.1s 切点的「149」（3.94–4.86）与第三镜重叠 0.76s，大于第二镜的 0.16s → 归第三镜
    assert [s["transcript_original"] for s in shots] == [
        "239 有点贵",
        "199 还是贵",
        "149 今天给我降到底",
    ]
    # 零长度句子（无重叠）按句中点兜底
    shots2 = [{"index": 1, "start_sec": 0.0, "end_sec": 5.0}]
    pipeline._assign_transcripts_by_overlap(
        shots2, [{"start_sec": 2.0, "end_sec": 2.0, "original": "点"}]
    )
    assert shots2[0]["transcript_original"] == "点"


def test_split_timed_clauses_aligns_primary_text_to_whisper_words() -> None:
    text = (
        "二三九有点贵，啊幺九九还是贵，幺四九今天给我降到底。现在你来我直播间拍一瓶两瓶正装百宝瓶"
        "去白精华，再给你送一二三四四瓶正装百宝瓶，拍一发三，拍二发六。现在来直播间还有夏天必备的"
        "小冰箱免费领，叠加大额立减，你看到手才多少钱？心动的姐妹趁活动还在赶紧冲。"
    )
    words = [
        {"start_sec": 0.0, "end_sec": 0.54, "text": "239"},
        {"start_sec": 1.48, "end_sec": 2.12, "text": "有點貴"},
        {"start_sec": 2.12, "end_sec": 2.9, "text": "199"},
        {"start_sec": 3.3, "end_sec": 3.94, "text": "還是貴"},
        {"start_sec": 3.94, "end_sec": 4.86, "text": "149"},
        {"start_sec": 4.86, "end_sec": 6.06, "text": "今天給我降到底"},
        {
            "start_sec": 6.06,
            "end_sec": 9.54,
            "text": "現在你來我直播間拍一瓶兩瓶正壯白寶瓶去白瓶華",
        },
        {"start_sec": 9.54, "end_sec": 12.28, "text": "再給你送1234四瓶正壯白寶瓶"},
        {"start_sec": 12.28, "end_sec": 13.22, "text": "拍一發三"},
        {"start_sec": 13.22, "end_sec": 13.86, "text": "拍二發六"},
        {"start_sec": 13.86, "end_sec": 17.04, "text": "現在來直播間還有夏天第一輩的小兵校免費領"},
        {"start_sec": 17.04, "end_sec": 18.1, "text": "別加大額歷劍"},
        {"start_sec": 18.1, "end_sec": 19.46, "text": "你看看到時候才多少錢"},
        {"start_sec": 19.46, "end_sec": 21.58, "text": "心動的姐妹趁活動還在趕緊衝"},
    ]
    clauses = pipeline._split_timed_clauses(text, words, duration=21.73)
    assert [(c["start_sec"], c["end_sec"], c["original"]) for c in clauses] == [
        (0.0, 2.12, "二三九有点贵"),
        (2.12, 3.94, "啊幺九九还是贵"),
        (3.94, 6.06, "幺四九今天给我降到底"),
        (6.06, 9.54, "现在你来我直播间拍一瓶两瓶正装百宝瓶" "去白精华"),
        (9.54, 12.28, "再给你送一二三四四瓶正装百宝瓶"),
        (12.28, 13.22, "拍一发三"),
        (13.22, 13.86, "拍二发六"),
        (13.86, 17.04, "现在来直播间还有夏天必备的小冰箱免费领"),
        (17.04, 18.1, "叠加大额立减"),
        (18.1, 19.46, "你看到手才多少钱"),
        (19.46, 21.58, "心动的姐妹趁活动还在赶紧冲"),
    ]
    assert "正装" in clauses[3]["original"] and "小冰箱" in clauses[7]["original"]
    assert pipeline._split_timed_clauses(text, []) == []


def test_split_timed_clauses_cuts_punctuationless_long_clause() -> None:
    """主 ASR 整段不带标点时按字数切成小段，避免整段挂到一个镜头、其它镜头没台词。"""
    text = (
        "哎呀莫师你看我麻烦大了哇塞你这穿了多久啊我每天都在穿不对啊我记得我只给的你一件呐"
        "哎呀我那口子喜欢嘛又去直播间买了四件哇塞好香啊女人的味道高端女人的味道"
    )
    words = [
        {"start_sec": float(i), "end_sec": float(i + 1), "text": ch}
        for i, ch in enumerate(text)
    ]
    clauses = pipeline._split_timed_clauses(text, words, duration=float(len(text)))
    assert len(clauses) >= 3
    assert all(len(pipeline._align_chars(c["original"])) <= 28 for c in clauses)
    assert "".join(c["original"] for c in clauses) == text
    assert clauses[0]["start_sec"] == 0.0
    assert clauses[-1]["end_sec"] == float(len(text))
    for prev, nxt in zip(clauses, clauses[1:], strict=False):
        assert nxt["start_sec"] >= prev["end_sec"] - 1e-6

