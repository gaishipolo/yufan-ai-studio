"""拆细 Phase 2：画面文字 OCR、词级时间补齐（本地 whisper 兜底）与证据/提示接入。"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from modules.teardown import pipeline
from modules.teardown.evidence import build_evidence
from modules.teardown.ocr import ocr_prompt_text, recognize_strip


def test_recognize_strip_maps_frames_dedupes_and_filters() -> None:
    class FakeEngine:
        def __call__(self, image_bytes: bytes) -> tuple[list[Any], float]:
            assert image_bytes == b"strip-bytes"
            rows = [
                ([[10, 10], [80, 10], [80, 30], [10, 30]], "字幕A", 0.92),
                ([[350, 10], [420, 10], [420, 30], [350, 30]], "字幕A", 0.98),
                ([[700, 40], [760, 40], [760, 60], [700, 60]], "价格¥99", 0.88),
                ([[30, 80], [90, 80], [90, 100], [30, 100]], "噪点", 0.30),
                ([[330, 80], [390, 80], [390, 100], [330, 100]], "   ", 0.99),
            ]
            return rows, 0.1

    items = recognize_strip(
        b"strip-bytes",
        frame_count=3,
        frame_width=320,
        positions=(0.12, 0.5, 0.88),
        start_sec=10.0,
        end_sec=16.0,
        engine=FakeEngine(),
    )
    assert [it["text"] for it in items] == ["字幕A", "价格¥99"]
    assert items[0] == {
        "text": "字幕A",
        "confidence": 0.98,
        "frameIndex": 0,
        "timeSec": 10.72,
        "frameIndexes": [0, 1],
    }
    assert items[1]["frameIndex"] == 2 and items[1]["timeSec"] == 15.28
    # 参数不合法直接返回空，不调引擎
    bad_kwargs: list[dict[str, Any]] = [
        {"frame_count": 3, "frame_width": 320, "positions": (0.5,), "image": b""},
        {"frame_count": 0, "frame_width": 320, "positions": (0.5,), "image": b"x"},
        {"frame_count": 3, "frame_width": 0, "positions": (0.5,), "image": b"x"},
        {"frame_count": 3, "frame_width": 320, "positions": (), "image": b"x"},
    ]
    for kwargs in bad_kwargs:
        assert (
            recognize_strip(
                kwargs["image"],
                frame_count=kwargs["frame_count"],
                frame_width=kwargs["frame_width"],
                positions=kwargs["positions"],
                start_sec=0,
                end_sec=1,
            )
            == []
        )


def test_ocr_prompt_text_dedupes_in_order() -> None:
    assert ocr_prompt_text([{"text": "A"}, {"text": "B"}, {"text": "A"}, {"text": " "}]) == "A；B"
    assert ocr_prompt_text([]) == ""


def _tag_groups() -> list[dict[str, Any]]:
    return [
        {
            "id": "g-structure",
            "name": "结构段落名",
            "purpose": "structure",
            "selection_mode": "single",
            "ai_selectable": True,
            "tags": [{"id": "t-01", "name": "场景钩子", "stage": "opening", "active": True}],
        },
        {
            "id": "g-function",
            "name": "功能标签",
            "purpose": "shot",
            "selection_mode": "multi",
            "ai_selectable": True,
            "tags": [{"id": "t-34", "name": "产品展示", "stage": None, "active": True}],
        },
        {
            "id": "g-form",
            "name": "创意形式",
            "purpose": "video",
            "selection_mode": "multi",
            "ai_selectable": True,
            "tags": [{"id": "t-14", "name": "口播", "stage": None, "active": True}],
        },
    ]


def _spec() -> dict[str, Any]:
    return {
        "name": "测试模板",
        "analysis_guidance": "",
        "structure_instruction": "",
        "shot_fields": [{"key": "visual", "label": "画面", "type": "text", "instruction": "x"}],
        "video_fields": [
            {
                "key": "hook_5s",
                "label": "5秒钩子",
                "type": "text",
                "source": "text",
                "instruction": "x",
            }
        ],
        "video_tag_group_ids": ["g-form"],
        "shot_tag_group_id": "g-function",
    }


async def _fake_audio_features(video_path: Any, *, has_audio: bool, duration_sec: float) -> Any:
    from modules.teardown.audio_features import build_audio_features

    return build_audio_features(
        has_audio=has_audio,
        duration_sec=duration_sec,
        mean_volume_db=-13.4,
        max_volume_db=0.0,
        silences=[{"startSec": 2.0, "endSec": 2.8}],
    )


def _llm_values() -> dict[str, str]:
    return {
        "LLM_TDTEST_BASE_URL": "https://example.com/v1",
        "LLM_TDTEST_API_KEY": "test-key",
        "LLM_TDTEST_MODELS": json.dumps(
            [
                {"id": "tdtest/text", "upstream": "t", "capabilities": ["text"]},
                {"id": "tdtest/vision", "upstream": "v", "capabilities": ["text", "image"]},
            ]
        ),
        "LLM_MODEL_CHAIN": json.dumps(["tdtest/text"]),
    }


def test_visual_messages_and_macro_payload_include_ocr() -> None:
    messages = pipeline._visual_messages(
        shot=pipeline.ShotSpan(1, 0.0, 3.0),
        image=b"img",
        transcript="",
        spec=_spec(),
        function_tags=[],
        frame_mode="strip",
        frame_count=3,
        screen_text="价格¥99；限时优惠",
    )
    content = messages[1].content
    assert isinstance(content, tuple)
    text = content[0].text
    assert "画面 OCR 文字" in text and "价格¥99；限时优惠" in text

    plain = pipeline._visual_messages(
        shot=pipeline.ShotSpan(1, 0.0, 3.0),
        image=b"img",
        transcript="",
        spec=_spec(),
        function_tags=[],
        frame_mode="strip",
        frame_count=3,
    )
    assert "画面 OCR 文字（机器识别" not in plain[1].content[0].text  # type: ignore[index]

    shots = [{"index": 1, "start_sec": 0.0, "end_sec": 3.0}]
    with_ocr = pipeline._macro_shots_payload(shots, screen_texts={1: ["价格¥99", "限时"]})
    assert with_ocr[0]["ocrText"] == "价格¥99 / 限时"
    without = pipeline._macro_shots_payload(shots)
    assert "ocrText" not in without[0]


def test_evidence_includes_ocr_and_words_source() -> None:
    payload = build_evidence(
        video={"duration_sec": 6.0, "width": 1080, "height": 1920, "fps": 30.0, "has_audio": True},
        asr_info={"status": "ok", "provider": "minimax", "model": "asr-1.0"},
        language="zh",
        translated=True,
        raw_words=[{"text": "第一", "start_sec": 0.2, "end_sec": 0.6}],
        raw_segments=[],
        shots=[{"index": 1, "start_sec": 0.0, "end_sec": 3.0}],
        strip_meta={},
        ocr_by_index={
            1: [
                {
                    "text": "价格¥99",
                    "confidence": 0.88,
                    "frameIndex": 2,
                    "timeSec": 2.6,
                    "frameIndexes": [1, 2],
                }
            ]
        },
        words_source="local_whisper",
    )
    assert payload["asr"]["timingLevel"] == "word"
    assert payload["asr"]["wordsSource"] == "local_whisper"
    assert payload["shots"][0]["ocr"] == [
        {
            "text": "价格¥99",
            "confidence": 0.88,
            "frameIndex": 2,
            "timeSec": 2.6,
            "frameIndexes": [1, 2],
        }
    ]


def test_pipeline_ocr_in_prompt_and_whisper_word_timing_fallback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from modules.teardown import llm_settings
    from modules.teardown.llm_settings import FeatureSettings, FeatureState

    monkeypatch.setattr(
        llm_settings,
        "get_resolver",
        lambda: SimpleNamespace(values=lambda: _llm_values()),
    )
    video = tmp_path / "v.mp4"
    video.write_bytes(b"fake-video")

    def fake_transcribe(path: Any, lang: str) -> Any:
        # 模拟 minimax：只有分段，没有词级时间
        return SimpleNamespace(
            language="zh",
            segments=[
                SimpleNamespace(start=0.0, end=3.0, text="第一句口播"),
                SimpleNamespace(start=3.0, end=6.0, text="第二句"),
            ],
            words=(),
        )

    local_calls: list[Any] = []

    class FakeLocalTranscriber:
        def transcribe(self, path: Any, lang: str) -> Any:
            local_calls.append(path)
            return SimpleNamespace(
                language="zh",
                segments=[],
                words=[
                    SimpleNamespace(start=0.2, end=0.6, text="第一"),
                    SimpleNamespace(start=3.1, end=3.4, text="第二"),
                ],
            )

    monkeypatch.setattr(
        pipeline, "probe_video", lambda path: pipeline.VideoMeta(6.0, 1080, 1920, 30.0, True)
    )
    monkeypatch.setattr(pipeline, "detect_boundaries", lambda path, dur: [3.0])
    monkeypatch.setattr(pipeline, "extract_keyframe", lambda path, t, target: b"img")
    monkeypatch.setattr(
        pipeline, "extract_shot_strip", lambda path, start, end, target, **kwargs: b"strip"
    )
    monkeypatch.setattr(pipeline, "extract_audio", lambda v, a, timeout=0.0: None)
    monkeypatch.setattr(
        pipeline, "get_transcriber", lambda: SimpleNamespace(transcribe=fake_transcribe)
    )
    monkeypatch.setattr(pipeline, "get_local_transcriber", lambda: FakeLocalTranscriber())
    monkeypatch.setattr(pipeline, "ocr_available", lambda: True)
    monkeypatch.setattr(pipeline, "extract_audio_features", _fake_audio_features)
    monkeypatch.setattr(
        pipeline,
        "recognize_strip",
        lambda image, **kwargs: [
            {
                "text": "价格¥99",
                "confidence": 0.9,
                "frameIndex": 1,
                "timeSec": 1.1,
                "frameIndexes": [1],
            }
        ],
    )
    prompts: list[tuple[str, str]] = []

    async def fake_call(model: str, messages: Any, **extra: Any) -> tuple[dict[str, Any], int]:
        content = messages[1].content
        if isinstance(content, tuple):
            prompts.append(("visual", content[0].text))
            return (
                {
                    "fields": {"visual": "画面"},
                    "provenSellingPoints": "",
                    "onScreenText": [],
                    "functionTags": [],
                    "evidenceRefs": [
                        {"claim": "价格卖点", "source": "ocr", "quote": "价格¥99", "frameIndex": 1},
                        {"claim": "编造引用", "source": "ocr", "quote": "不存在", "frameIndex": 0},
                    ],
                },
                5,
            )
        prompts.append(("macro", str(content)))
        return (
            {
                "structureSegments": [{"startSec": 0, "endSec": 6, "tagId": "t-01"}],
                "videoFields": {"hook_5s": "钩子"},
                "videoTags": {"g-form": ["t-14"]},
                "fieldEvidence": {"hook_5s": [1, 2, 99, "x"]},
            },
            3,
        )

    monkeypatch.setattr(pipeline, "_call_json_retry", fake_call)
    states = {
        "visual": FeatureState(
            FeatureSettings(model="tdtest/vision", system_prompt="S", max_tokens=100), True
        ),
        "translate": FeatureState(
            FeatureSettings(model="tdtest/text", system_prompt="TR", max_tokens=100), True
        ),
        "macro": FeatureState(
            FeatureSettings(model="tdtest/text", system_prompt="MA", max_tokens=100), True
        ),
    }
    outcome = asyncio.run(
        pipeline.run_pipeline(
            video,
            template_spec=_spec(),
            tag_groups=_tag_groups(),
            llm_settings=states,
        )
    )
    evidence = outcome.evidence
    assert evidence is not None
    assert evidence["asr"]["timingLevel"] == "word"
    assert evidence["asr"]["wordsSource"] == "local_whisper"
    assert evidence["asr"]["wordCount"] == 2
    assert evidence["shots"][0]["wordCount"] == 1 and evidence["shots"][1]["wordCount"] == 1
    assert evidence["shots"][0]["ocr"][0]["text"] == "价格¥99"
    # OCR 进了视觉提示与综合提示
    visual_prompts = [text for kind, text in prompts if kind == "visual"]
    assert any("画面 OCR 文字" in text and "价格¥99" in text for text in visual_prompts)
    macro_prompts = [text for kind, text in prompts if kind == "macro"]
    assert any("ocrText" in text for text in macro_prompts)
    # 镜头台词仍用主 ASR 文本（不被 whisper 词替换）
    shots = outcome.result["shots"]
    assert shots[0]["transcript_original"] == "第一句口播"
    assert shots[1]["transcript_original"] == "第二句"
    assert len(local_calls) == 1
    # 音频特征进证据包与综合提示
    assert evidence["audio"]["meanVolumeDb"] == -13.4
    assert evidence["audio"]["silenceCount"] == 1
    assert evidence["shots"][0]["audio"]["silenceSec"] == 0.8
    assert any("音频信号" in text and "平均音量 -13.4dB" in text for text in macro_prompts)
    # 结论回指：视觉引用经程序校验（命中保留 / 编造丢弃），整条字段依据镜头过滤有效编号
    assert any("evidenceRefs" in text for text in visual_prompts)
    assert any("fieldEvidence" in text for text in macro_prompts)
    result_shots = outcome.result["shots"]
    refs = result_shots[0]["evidence_refs"]
    assert len(refs) == 1 and refs[0]["verified"] is True and refs[0]["quote"] == "价格¥99"
    assert result_shots[0]["evidence_refs_dropped"] == 1
    hook_field = next(f for f in outcome.result["video_fields"] if f["key"] == "hook_5s")
    assert hook_field["evidence_shots"] == [1, 2]


def test_pipeline_splits_long_shot_at_whisper_sentence_boundary(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """超过 max_seconds 的镜头按本地 whisper 句级分段边界拆，再进入逐镜头视觉分析。"""
    from modules.teardown import llm_settings
    from modules.teardown.llm_settings import FeatureSettings, FeatureState

    monkeypatch.setattr(
        llm_settings,
        "get_resolver",
        lambda: SimpleNamespace(values=lambda: _llm_values()),
    )
    video = tmp_path / "v.mp4"
    video.write_bytes(b"fake-video")

    minimax_text = (
        "二三九有点贵，啊幺九九还是贵，幺四九今天给我降到底。现在你来我直播间拍一瓶两瓶正装百宝瓶"
        "去白精华，再给你送一二三四四瓶正装百宝瓶，拍一发三，拍二发六。现在来直播间还有夏天必备的"
        "小冰箱免费领，叠加大额立减，你看到手才多少钱？心动的姐妹趁活动还在赶紧冲。"
    )

    def fake_transcribe(path: Any, lang: str) -> Any:
        # 模拟 minimax：整条只有一个大分段，没有词级时间
        return SimpleNamespace(
            language="zh",
            segments=[SimpleNamespace(start=0.18, end=21.66, text=minimax_text)],
            words=(),
        )

    local_rows = [
        (0.0, 0.54, "二三九"),
        (1.48, 2.12, "有点贵"),
        (2.12, 2.9, "幺九九"),
        (3.3, 3.94, "还是贵"),
        (3.94, 4.86, "幺四九"),
        (4.86, 6.06, "今天给我降到底"),
        (6.06, 7.28, "现在你来我直播间"),
        (7.28, 9.54, "拍一瓶两瓶正装白宝瓶"),
        (9.54, 10.14, "再给你送"),
        (10.14, 11.24, "一二三四"),
        (11.24, 12.28, "四瓶正装白宝瓶"),
        (12.28, 13.22, "拍一发三"),
        (13.22, 13.86, "拍二发六"),
        (13.86, 14.78, "现在来直播间"),
        (14.78, 16.28, "还有夏天必备的小冰箱"),
        (16.28, 17.04, "免费领"),
        (17.04, 18.1, "叠加大额立减"),
        (18.1, 19.46, "你看到手才多少钱"),
        (19.46, 20.92, "心动的姐妹趁活动还在"),
        (20.92, 21.58, "赶紧冲"),
    ]

    class FakeLocalTranscriber:
        def transcribe(self, path: Any, lang: str) -> Any:
            return SimpleNamespace(
                language="zh",
                segments=[
                    SimpleNamespace(start=a, end=b, text=text) for a, b, text in local_rows
                ],
                words=[SimpleNamespace(start=a, end=b, text=text) for a, b, text in local_rows],
            )

    monkeypatch.setattr(
        pipeline, "probe_video", lambda path: pipeline.VideoMeta(21.73, 1080, 1920, 30.0, True)
    )
    monkeypatch.setattr(pipeline, "detect_boundaries", lambda path, dur: [2.13, 4.1])
    monkeypatch.setattr(pipeline, "extract_keyframe", lambda path, t, target: b"img")
    monkeypatch.setattr(
        pipeline, "extract_shot_strip", lambda path, start, end, target, **kwargs: b"strip"
    )
    monkeypatch.setattr(pipeline, "extract_audio", lambda v, a, timeout=0.0: None)
    monkeypatch.setattr(
        pipeline, "get_transcriber", lambda: SimpleNamespace(transcribe=fake_transcribe)
    )
    monkeypatch.setattr(pipeline, "get_local_transcriber", lambda: FakeLocalTranscriber())
    monkeypatch.setattr(pipeline, "ocr_available", lambda: False)
    monkeypatch.setattr(pipeline, "extract_audio_features", _fake_audio_features)
    call_kinds: list[str] = []

    async def fake_call(model: str, messages: Any, **extra: Any) -> tuple[dict[str, Any], int]:
        content = messages[1].content
        if isinstance(content, tuple):
            call_kinds.append("visual")
            return (
                {
                    "fields": {"visual": "画面"},
                    "provenSellingPoints": "",
                    "onScreenText": [],
                    "functionTags": [],
                },
                5,
            )
        call_kinds.append("macro")
        return (
            {
                "structureSegments": [{"startSec": 0, "endSec": 21.73, "tagId": "t-01"}],
                "videoFields": {"hook_5s": "钩子"},
                "videoTags": {"g-form": ["t-14"]},
            },
            3,
        )

    monkeypatch.setattr(pipeline, "_call_json_retry", fake_call)
    states = {
        "visual": FeatureState(
            FeatureSettings(model="tdtest/vision", system_prompt="S", max_tokens=100), True
        ),
        "translate": FeatureState(
            FeatureSettings(model="tdtest/text", system_prompt="TR", max_tokens=100), True
        ),
        "macro": FeatureState(
            FeatureSettings(model="tdtest/text", system_prompt="MA", max_tokens=100), True
        ),
    }
    outcome = asyncio.run(
        pipeline.run_pipeline(
            video,
            template_spec=_spec(),
            tag_groups=_tag_groups(),
            llm_settings=states,
        )
    )
    spans = [(s["start_sec"], s["end_sec"]) for s in outcome.result["shots"]]
    assert spans == [(0.0, 2.13), (2.13, 4.1), (4.1, 13.22), (13.22, 21.73)]
    assert call_kinds.count("visual") == 4
    # 中文台词：沿用 minimax 原文，用 whisper 词级时间对齐切句并按重叠时长归属（「149」归第三镜）
    lines = [s["transcript_original"] for s in outcome.result["shots"]]
    assert lines == [
        "二三九有点贵",
        "啊幺九九还是贵",
        "幺四九今天给我降到底 现在你来我直播间拍一瓶两瓶正装百宝瓶去白精华 "
        "再给你送一二三四四瓶正装百宝瓶 拍一发三",
        "拍二发六 现在来直播间还有夏天必备的小冰箱免费领 叠加大额立减 你看到手才多少钱 "
        "心动的姐妹趁活动还在赶紧冲",
    ]
    assert "正壮" not in "".join(lines) and "正装" in lines[2]
    assert [s["transcript_zh"] for s in outcome.result["shots"]] == lines
    # 口播原文/中文对照：minimax 原文按标点切成 11 个带时间的短句（不再是整段或 whisper 错字）
    segments = outcome.result["transcript_segments"]
    assert len(segments) == 11
    assert segments[0] == {
        "start_sec": 0.0,
        "end_sec": 2.12,
        "original": "二三九有点贵",
        "zh": "二三九有点贵",
    }
    assert segments[2]["original"] == "幺四九今天给我降到底"
    assert segments[2]["start_sec"] == 3.94 and segments[2]["end_sec"] == 6.06
    assert outcome.evidence is not None
    assert outcome.evidence["asr"]["wordsSource"] == "local_whisper"


def test_pipeline_whisper_fallback_skipped_when_no_primary_segments(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """主转写没有口播分段（纯音乐 / 无口播）时不能补 whisper 词，避免幻听进证据。"""
    from modules.teardown import llm_settings
    from modules.teardown.llm_settings import FeatureSettings, FeatureState

    monkeypatch.setattr(
        llm_settings,
        "get_resolver",
        lambda: SimpleNamespace(values=lambda: _llm_values()),
    )
    video = tmp_path / "v.mp4"
    video.write_bytes(b"fake-video")
    local_calls: list[Any] = []

    class FakeLocalTranscriber:
        def transcribe(self, path: Any, lang: str) -> Any:
            local_calls.append(path)
            return SimpleNamespace(
                language="zh",
                segments=[],
                words=[SimpleNamespace(start=0.1, end=0.4, text="幻听词")],
            )

    def fake_transcribe(path: Any, lang: str) -> Any:
        # 主 ASR：纯音乐 / 无口播
        return SimpleNamespace(language="zh", segments=[], words=())

    monkeypatch.setattr(
        pipeline, "probe_video", lambda path: pipeline.VideoMeta(6.0, 1080, 1920, 30.0, True)
    )
    monkeypatch.setattr(pipeline, "detect_boundaries", lambda path, dur: [3.0])
    monkeypatch.setattr(pipeline, "extract_keyframe", lambda path, t, target: b"img")
    monkeypatch.setattr(
        pipeline, "extract_shot_strip", lambda path, start, end, target, **kwargs: b"strip"
    )
    monkeypatch.setattr(pipeline, "extract_audio", lambda v, a, timeout=0.0: None)
    monkeypatch.setattr(
        pipeline, "get_transcriber", lambda: SimpleNamespace(transcribe=fake_transcribe)
    )
    monkeypatch.setattr(pipeline, "get_local_transcriber", lambda: FakeLocalTranscriber())
    monkeypatch.setattr(pipeline, "recognize_strip", lambda image, **kwargs: [])

    async def fake_call(model: str, messages: Any, **extra: Any) -> tuple[dict[str, Any], int]:
        content = messages[1].content
        if isinstance(content, tuple):
            return (
                {
                    "fields": {"visual": "画面"},
                    "provenSellingPoints": "",
                    "onScreenText": [],
                    "functionTags": [],
                },
                5,
            )
        return (
            {
                "structureSegments": [{"startSec": 0, "endSec": 6, "tagId": "t-01"}],
                "videoFields": {"hook_5s": "钩子"},
                "videoTags": {"g-form": ["t-14"]},
            },
            3,
        )

    monkeypatch.setattr(pipeline, "_call_json_retry", fake_call)
    states = {
        "visual": FeatureState(
            FeatureSettings(model="tdtest/vision", system_prompt="S", max_tokens=100), True
        ),
        "translate": FeatureState(
            FeatureSettings(model="tdtest/text", system_prompt="TR", max_tokens=100), True
        ),
        "macro": FeatureState(
            FeatureSettings(model="tdtest/text", system_prompt="MA", max_tokens=100), True
        ),
    }
    outcome = asyncio.run(
        pipeline.run_pipeline(
            video,
            template_spec=_spec(),
            tag_groups=_tag_groups(),
            llm_settings=states,
        )
    )
    assert local_calls == []
    evidence = outcome.evidence
    assert evidence is not None
    assert evidence["asr"]["timingLevel"] == "none"
    assert evidence["asr"]["wordsSource"] == ""
    assert evidence["asr"]["wordCount"] == 0
    assert all(shot["wordCount"] == 0 for shot in evidence["shots"])
