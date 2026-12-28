"""多人对白说话人归属：ASR 标签/声线标注、逐镜台词行与脚本/提示词透传。"""

from __future__ import annotations

import json

from modules.teardown import pipeline, script_gen
from modules.teardown.voice_gender import annotate_segment_speakers, classify_voice, voice_for_range


def test_voice_gender_thresholds_and_range() -> None:
    assert classify_voice(150.0) == "男声"
    assert classify_voice(163.0) == ""  # 低音女声/高音男声的模糊区不硬判
    assert classify_voice(187.0) == ""
    assert classify_voice(240.0) == "女声"
    assert classify_voice(None) == ""

    frames = [
        (0.0, 140.0),
        (0.4, 148.0),
        (0.8, 152.0),
        (2.0, 240.0),
        (2.2, 250.0),
        (2.4, 255.0),
    ]
    assert voice_for_range(frames, 0.0, 1.0) == "男声"
    assert voice_for_range(frames, 1.8, 2.5) == "女声"
    assert voice_for_range(frames, 1.2, 1.8) == ""
    assert voice_for_range(frames[:2], 0.0, 1.0) == ""  # 帧数不足不硬判


def test_annotate_segment_speakers_combines_speaker_and_voice() -> None:
    frames: list[tuple[float, float]] = []
    for t in (0.1, 0.3, 0.5):
        frames.append((t, 145.0))  # S1：男声
    for t in (1.1, 1.3, 1.5):
        frames.append((t, 250.0))  # S1 的下一句却判成女声：标签跨声线
    for t in (2.1, 2.3, 2.5):
        frames.append((t, 260.0))  # S2：女声
    segments = [
        {"start_sec": 0.0, "end_sec": 0.8, "original": "男声台词"},
        {"start_sec": 1.0, "end_sec": 1.8, "original": "女声台词"},
        {"start_sec": 2.0, "end_sec": 2.8, "original": "女声台词二"},
        {"start_sec": 3.0, "end_sec": 3.2, "original": "好"},
    ]
    provider = [
        {"start_sec": 0.0, "end_sec": 0.8, "speaker": "S1"},
        {"start_sec": 1.0, "end_sec": 1.8, "speaker": "S1"},
        {"start_sec": 2.0, "end_sec": 2.8, "speaker": "S2"},
        {"start_sec": 3.0, "end_sec": 3.2, "speaker": "S2"},
    ]
    annotate_segment_speakers(segments, frames=frames, provider_segments=provider)
    assert segments[0]["speaker"] == "S1" and segments[0]["voice"] == "男声"
    # S1 同时出现男声与女声：标签不一致时只保留真实声线，避免下游当成同一人
    assert segments[0]["speaker_label"] == "男声"
    assert segments[1]["speaker_label"] == "女声"
    assert segments[2]["speaker"] == "S2" and segments[2]["speaker_label"] == "S2·女声"
    # 过短片段沿用同标签已确定的唯一声线（S2 是女声）
    assert segments[3]["voice"] == "女声" and segments[3]["speaker_label"] == "S2·女声"


def test_transcript_lines_follow_shot_assignment() -> None:
    shots = [
        {"index": 1, "start_sec": 0.0, "end_sec": 2.0},
        {"index": 2, "start_sec": 2.0, "end_sec": 4.0},
    ]
    segments = [
        {
            "start_sec": 0.0,
            "end_sec": 1.5,
            "original": "男声一",
            "zh": "男声一",
            "speaker": "S1",
            "voice": "男声",
            "speaker_label": "男声",
        },
        {
            "start_sec": 2.2,
            "end_sec": 3.6,
            "original": "女声一",
            "zh": "女声一",
            "speaker": "S2",
            "voice": "女声",
            "speaker_label": "S2·女声",
        },
    ]
    pipeline._assign_transcripts_by_overlap(shots, segments)
    assert [s["transcript_original"] for s in shots] == ["男声一", "女声一"]
    assert shots[0]["transcript_lines"][0]["speaker_label"] == "男声"
    assert shots[1]["transcript_lines"][0]["speaker"] == "S2"
    assert shots[1]["transcript_lines"][0]["voice"] == "女声"


def _result_with_dialogue() -> dict:
    return {
        "shots": [
            {
                "index": 1,
                "start_sec": 0.0,
                "end_sec": 4.0,
                "transcript_zh": "你好呀 亲爱的",
                "transcript_original": "你好呀 亲爱的",
                "transcript_lines": [
                    {
                        "start_sec": 0.0,
                        "end_sec": 1.5,
                        "original": "你好呀",
                        "zh": "你好呀",
                        "speaker_label": "男声",
                    },
                    {
                        "start_sec": 1.8,
                        "end_sec": 3.6,
                        "original": "亲爱的",
                        "zh": "亲爱的",
                        "speaker_label": "S1·女声",
                    },
                ],
                "fields": {},
                "function_tags": [],
                "on_screen_text": [],
            }
        ],
        "structure_segments": [],
        "video_fields": [],
        "video_tags": [],
    }


def test_script_messages_pass_reference_dialogue_speakers() -> None:
    msgs = script_gen.build_script_messages(
        item_title="参考视频",
        result=_result_with_dialogue(),
        product_name="产品",
        points=["卖点"],
        audience="人群",
        extra="",
        duration_sec=5,
        shot_indices=[1],
    )
    payload = json.loads(msgs[1].content.splitlines()[1])
    dialogue = payload["reference"]["shots"][0]["dialogue"]
    assert [row["speaker"] for row in dialogue] == ["男声", "S1·女声"]
    assert "对白归属" in msgs[1].content
    assert "多人对话必须保留每个说话人的归属" in msgs[0].content


def test_normalize_script_keeps_dialogue_and_rebuilds_voiceover_on_mismatch() -> None:
    body = script_gen.normalize_script(
        {
            "title": "标题",
            "shots": [
                {
                    "index": 1,
                    "durationSec": 4,
                    "voiceover": "你好呀 亲爱的",
                    "speaker": "",
                    "dialogue": [
                        {"speaker": "男声", "text": "你好呀"},
                        {"speaker": "S1·女声", "text": "亲爱的"},
                    ],
                    "visualPrompt": "画面",
                },
                {
                    "index": 2,
                    "durationSec": 3,
                    "voiceover": "旧口播",
                    "dialogue": [
                        {"speaker": "女声", "text": "新台词一"},
                        {"speaker": "男声", "text": "新台词二"},
                    ],
                    "visualPrompt": "画面二",
                },
            ],
        },
        fallback_title="兜底",
        duration_sec=7,
    )
    first, second = body["shots"]
    assert first["dialogue"][0] == {"speaker": "男声", "text": "你好呀"}
    assert first["dialogue"][1] == {"speaker": "S1·女声", "text": "亲爱的"}
    assert first["voiceover"] == "你好呀 亲爱的"
    assert second["voiceover"] == "新台词一\n新台词二"
    assert [row["speaker"] for row in second["dialogue"]] == ["女声", "男声"]

    single = script_gen.normalize_script(
        {
            "title": "单人",
            "shots": [
                {
                    "index": 1,
                    "durationSec": 3,
                    "voiceover": "只有一句",
                    "dialogue": [{"speaker": "女声", "text": "只有一句"}],
                    "visualPrompt": "画面",
                }
            ],
        },
        fallback_title="兜底",
        duration_sec=3,
    )
    assert single["shots"][0]["speaker"] == "女声"


def test_enforce_dialogue_speakers_fixes_raw_labels_and_gender_mismatch() -> None:
    prompt = "\n".join(
        [
            "【总体描述】",
            "规格说明",
            "【人物_A】",
            "女性角色，年轻女子，长发。",
            "【人物_B】",
            "男性角色，短发男子，深色上衣。",
            "【镜头】",
            "人物B｜画内，语气温和：“女声台词”",
            "女声｜画内，语气急促：“男声台词”",
            "S1·女声｜画内，语气肯定：“带标签男声台词”",
            "人物A｜画内，语气平静：“正确的女声台词”",
            "【负面提示词】",
            "无字幕、无文字。",
        ]
    )
    script = {
        "shots": [
            {
                "dialogue": [
                    {"speaker": "女声", "text": "女声台词"},
                    {"speaker": "男声", "text": "男声台词"},
                    {"speaker": "S2·男声", "text": "带标签男声台词"},
                    {"speaker": "女声", "text": "正确的女声台词"},
                ]
            }
        ]
    }
    fixed, count = script_gen.enforce_dialogue_speakers(prompt, script)
    lines = fixed.splitlines()
    assert "人物A｜画内，语气温和：“女声台词”" in lines
    assert "人物B｜画内，语气急促：“男声台词”" in lines
    assert "人物B｜画内，语气肯定：“带标签男声台词”" in lines
    assert "人物A｜画内，语气平静：“正确的女声台词”" in lines
    assert count == 3
    assert "S1·女声｜" not in fixed and "女声｜" not in fixed

    # 没有同性别出镜人物时落成画外男声/画外女声，而不是保留 ASR 标签
    bare_prompt = "S1·男声｜画外，语气平静：“旁白台词”\n女声｜画外，语气平静：“旁白二”"
    bare_script = {
        "shots": [
            {
                "dialogue": [
                    {"speaker": "男声", "text": "旁白台词"},
                    {"speaker": "女声", "text": "旁白二"},
                ]
            }
        ]
    }
    fixed_bare, bare_count = script_gen.enforce_dialogue_speakers(bare_prompt, bare_script)
    assert fixed_bare == "画外男声｜画外，语气平静：“旁白台词”\n画外女声｜画外，语气平静：“旁白二”"
    assert bare_count == 2


def test_prompt_messages_carry_script_dialogue_and_speaker_rules() -> None:
    script = {
        "title": "标题",
        "summary": "",
        "shots": [
            {
                "index": 1,
                "duration_sec": 4.0,
                "voiceover": "你好呀 亲爱的",
                "visual_prompt": "画面",
                "speaker": "男声",
                "dialogue": [
                    {"speaker": "男声", "text": "你好呀"},
                    {"speaker": "S1·女声", "text": "亲爱的"},
                ],
            }
        ],
    }
    msgs = script_gen.build_prompt_messages(
        item_title="参考视频",
        result=_result_with_dialogue(),
        product_name="产品",
        points=["卖点"],
        audience="人群",
        extra="",
        duration_sec=4,
        script=script,
        shot_indices=[1],
    )
    payload = json.loads(msgs[1].content.splitlines()[1])
    shot = payload["script"]["shots"][0]
    assert shot["speaker"] == "男声"
    assert [row["speaker"] for row in shot["dialogue"]] == ["男声", "S1·女声"]
    content = msgs[1].content
    assert "⑧ 对白归属" in content
    assert "男声只能配男性" in content and "女声只能配女性" in content
    assert "男声配男性角色或画外男声" in msgs[0].content
