"""normalize_video_prompt：字面换行还原、负面提示词兜底与 referenceSlots 归一。"""

from modules.teardown.script_gen import normalize_video_prompt


def test_literal_backslash_n_is_restored_to_newline() -> None:
    raw = "【总体描述】\n第一行\\n[0–3秒]\\n画面说明\n【负面提示词】\n无字幕。\n不变脸。"
    expected = "【总体描述】\n第一行\n[0–3秒]\n画面说明\n【负面提示词】\n无字幕。\n不变脸。"
    out = normalize_video_prompt(
        {
            "videoPrompt": raw,
            "referenceSlots": [{"index": 9, "role": "产品正面图", "note": "锁定款式"}],
        }
    )
    assert out["video_prompt"] == expected
    assert out["reference_slots"] == [{"index": 1, "role": "产品正面图", "note": "锁定款式"}]


def test_missing_negative_module_is_appended_as_two_lines() -> None:
    out = normalize_video_prompt(
        {"videoPrompt": "【总体描述】\n【镜头】\n[0–3秒]\n动作描写", "referenceSlots": []}
    )
    prompt = out["video_prompt"]
    assert prompt.endswith(
        "\n\n【负面提示词】\n"
        "无字幕、无文字、无贴纸、无UI或水印；不出现平台文字或竞品品牌字样\n"
        "不变脸、不换装、不改参考产品款色与结构、不增生样品、不畸变、不穿模、不截断对白或生硬收尾；"
    )
    assert prompt.count("【负面提示词】") == 1


def test_existing_negative_module_is_not_duplicated() -> None:
    original = "【总体描述】\n...\n【负面提示词】\n无字幕、无水印。\n不变脸、不换装。"
    out = normalize_video_prompt({"videoPrompt": original, "referenceSlots": []})
    assert out["video_prompt"] == original


def test_empty_prompt_is_not_padded() -> None:
    out = normalize_video_prompt({"videoPrompt": "   ", "referenceSlots": []})
    assert out["video_prompt"] == ""
