"""拆细 Phase 2.5：音频特征（音量 / 静音段 / 逐镜头静音占比 / 综合提示接入）。"""

from __future__ import annotations

from typing import Any

from modules.teardown import pipeline
from modules.teardown.audio_features import (
    audio_summary_text,
    build_audio_features,
    parse_silencedetect,
    parse_volumedetect,
    shot_silence_stats,
)
from modules.teardown.evidence import build_evidence


def test_parse_volumedetect_extracts_mean_and_peak() -> None:
    text = (
        "[Parsed_volumedetect_0 @ 0x1] mean_volume: -13.4 dB\n"
        "[Parsed_volumedetect_0 @ 0x1] max_volume: 0.0 dB\n"
    )
    assert parse_volumedetect(text) == (-13.4, 0.0)
    assert parse_volumedetect("") == (None, None)


def test_parse_silencedetect_pairs_lines_and_clamps() -> None:
    text = "\n".join(
        [
            "[silencedetect @ 0x1] silence_start: 5.2",
            "[silencedetect @ 0x1] silence_end: 8.1 | silence_duration: 2.9",
            "[silencedetect @ 0x1] silence_start: 12",
            "[silencedetect @ 0x1] silence_end: 12.5 | silence_duration: 0.5",
            "[silencedetect @ 0x1] silence_start: 20",
        ]
    )
    silences = parse_silencedetect(text, duration_sec=22.0)
    assert silences == [
        {"startSec": 5.2, "endSec": 8.1, "durationSec": 2.9},
        {"startSec": 12.0, "endSec": 12.5, "durationSec": 0.5},
        {"startSec": 20.0, "endSec": 22.0, "durationSec": 2.0},
    ]
    # 结束时间超过时长会被裁剪；起止在同一行也支持
    same_line = "[silencedetect] silence_start: 3 silence_end: 30 | silence_duration: 27"
    assert parse_silencedetect(same_line, duration_sec=10.0) == [
        {"startSec": 3.0, "endSec": 10.0, "durationSec": 7.0}
    ]
    assert parse_silencedetect("", duration_sec=10.0) == []


def test_build_audio_features_ratios_and_flags() -> None:
    silences = [
        {"startSec": 5.2, "endSec": 8.1},
        {"startSec": 12.0, "endSec": 12.5},
    ]
    audio = build_audio_features(
        has_audio=True,
        duration_sec=22.0,
        mean_volume_db=-13.4,
        max_volume_db=0.0,
        silences=silences,
    )
    assert audio["hasAudio"] is True and audio["analyzed"] is True
    assert audio["meanVolumeDb"] == -13.4 and audio["maxVolumeDb"] == 0.0
    assert audio["silenceCount"] == 2
    assert audio["silenceSec"] == 3.4
    assert audio["silenceRatio"] == round(3.4 / 22.0, 4)
    assert audio["continuousAudio"] is False

    # 没有静音（连续有声）→ continuousAudio True（只代表几乎没有静音，不臆测 BGM）
    quiet = build_audio_features(
        has_audio=True, duration_sec=20.0, mean_volume_db=-13.4, max_volume_db=0.0
    )
    assert quiet["silenceCount"] == 0 and quiet["continuousAudio"] is True
    # 检测失败 / 无音轨：不臆造音量与连续有声
    failed = build_audio_features(has_audio=True, duration_sec=20.0, analyzed=False)
    assert failed["analyzed"] is False and failed["meanVolumeDb"] is None
    assert failed["continuousAudio"] is False
    none_audio = build_audio_features(has_audio=False, duration_sec=20.0, analyzed=False)
    assert none_audio["hasAudio"] is False and none_audio["continuousAudio"] is False


def test_shot_silence_stats_overlap() -> None:
    silences = [{"startSec": 5.2, "endSec": 8.1}, {"startSec": 12.0, "endSec": 12.5}]
    first = shot_silence_stats(0.0, 6.0, silences)
    assert first["silenceSec"] == 0.8
    assert first["silenceRatio"] == round(0.8 / 6.0, 4)
    assert first["soundSec"] == 5.2 and first["hasSound"] is True
    second = shot_silence_stats(8.5, 11.0, silences)
    assert second["silenceSec"] == 0.0 and second["hasSound"] is True
    short = shot_silence_stats(12.0, 12.5, silences)
    assert short["silenceSec"] == 0.5 and short["hasSound"] is False
    assert shot_silence_stats(0.0, 3.0, None) == {
        "silenceSec": 0.0,
        "silenceRatio": 0.0,
        "soundSec": 3.0,
        "hasSound": True,
    }


def test_audio_summary_text() -> None:
    audio = build_audio_features(
        has_audio=True,
        duration_sec=28.67,
        mean_volume_db=-13.4,
        max_volume_db=0.0,
        silences=[],
    )
    text = audio_summary_text(audio)
    assert "平均音量 -13.4dB" in text and "峰值 0.0dB" in text
    assert "静音段 0 处" in text and "全程基本连续有声" in text
    assert audio_summary_text({"hasAudio": False}) == "无音轨"
    assert "检测未完成" in audio_summary_text({"hasAudio": True, "analyzed": False})


def test_macro_messages_appends_audio_note() -> None:
    spec: dict[str, Any] = {
        "name": "测试模板",
        "analysis_guidance": "",
        "structure_instruction": "",
        "video_fields": [],
    }
    messages = pipeline._macro_messages(
        duration_sec=6.0,
        shots=[],
        spec=spec,
        structure_tags=[],
        video_groups=[],
        audio_note="平均音量 -13.4dB；静音段 0 处共 0.0s（占比 0%）",
    )
    content = messages[1].content
    assert isinstance(content, str)
    assert "音频信号（ffmpeg 客观统计，不代表内容结论）" in content
    assert "平均音量 -13.4dB" in content
    plain = pipeline._macro_messages(
        duration_sec=6.0, shots=[], spec=spec, structure_tags=[], video_groups=[]
    )
    assert "音频信号" not in str(plain[1].content)


def test_evidence_includes_audio_and_shot_silence() -> None:
    audio = build_audio_features(
        has_audio=True,
        duration_sec=6.0,
        mean_volume_db=-13.4,
        max_volume_db=0.0,
        silences=[{"startSec": 5.2, "endSec": 6.0}],
    )
    payload = build_evidence(
        video={"duration_sec": 6.0, "width": 1080, "height": 1920, "fps": 30.0, "has_audio": True},
        asr_info={"status": "skipped"},
        language="",
        translated=False,
        raw_words=[],
        raw_segments=[],
        shots=[
            {"index": 1, "start_sec": 0.0, "end_sec": 3.0},
            {"index": 2, "start_sec": 3.0, "end_sec": 6.0},
        ],
        strip_meta={},
        audio=audio,
    )
    assert payload["audio"]["meanVolumeDb"] == -13.4
    assert payload["audio"]["silenceCount"] == 1
    assert payload["shots"][0]["audio"]["silenceSec"] == 0.0
    assert payload["shots"][1]["audio"]["silenceSec"] == 0.8
    assert payload["shots"][1]["audio"]["silenceRatio"] == round(0.8 / 3.0, 4)
    # 不传 audio（旧调用）：audio 为空，逐镜头 audio 给零值且 hasSound=False，不臆造
    plain = build_evidence(
        video={"duration_sec": 3.0},
        asr_info={"status": "skipped"},
        language="",
        translated=False,
        raw_words=[],
        raw_segments=[],
        shots=[{"index": 1, "start_sec": 0.0, "end_sec": 3.0}],
        strip_meta={},
    )
    assert plain["audio"] == {}
    assert plain["shots"][0]["audio"] == {
        "silenceSec": 0.0,
        "silenceRatio": 0.0,
        "soundSec": 0.0,
        "hasSound": False,
    }
