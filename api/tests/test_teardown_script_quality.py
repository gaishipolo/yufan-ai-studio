"""同款脚本/成片提示词的生成后硬性校验与重试（口播语速、空词、对白、产品颜色等）。"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from modules.teardown import script_gen

SLOTS = [{"index": 1, "role": "产品正面图", "note": "锁定款式"}]
GOOD_VO = "轻薄贴身很自在"


def _report_result() -> dict[str, Any]:
    return {
        "shots": [
            {
                "index": 1,
                "shot_id": "s1",
                "start_sec": 0.0,
                "end_sec": 3.0,
                "fields": {"visual": "室内桌面展示产品，固定机位中景。"},
                "transcript_lines": [],
            }
        ],
        "structure_segments": [],
    }


def _script_payload(voiceover: str) -> dict[str, Any]:
    return {
        "title": "测试脚本",
        "summary": "说明",
        "shots": [
            {
                "index": 1,
                "durationSec": 3,
                "voiceover": voiceover,
                "visualPrompt": "画面",
            }
        ],
    }


def _valid_prompt(*, pad: str = "", scene_extra: str = "") -> str:
    return (
        "【总体描述】\n"
        "Wan 3.0，图文参考模式，3秒，9:16竖屏，720P，开启声音。\n"
        f"实拍写实风格，固定机位中景。{pad}\n\n"
        "【产品】\n"
        "参考图1（产品正面图）为产品正面主参考，锁定目标产品的真实款式、配色与结构，"
        "仅按参考图实际可见内容呈现，不自行增加或改造。\n"
        "该产品为女士内衣，轻薄贴身。\n\n"
        "【场景】\n"
        f"室内居家环境，背景墙面与桌面干净，光线柔和。{scene_extra}\n\n"
        "【人物_A】\n"
        "成年女性，长发，面带微笑。\n\n"
        "【服装_A】\n"
        "身穿浅色长袖上衣。\n\n"
        "【镜头】\n"
        "构图与机位总则：固定机位中景，人物位于画面中央。\n\n"
        "[0–3秒]\n"
        "人物A面向镜头展示产品，动作自然。\n"
        f"人物A｜画内，语气亲切：“{GOOD_VO}”\n"
        "声音：女声清晰，环境安静，无背景音乐。\n\n"
        "【负面提示词】\n"
        "无字幕、无文字、无贴纸、无UI或水印；不出现平台文字或竞品品牌字样\n"
        "不变脸、不换装、不改参考产品款色与结构、不增生样品、不畸变、不穿模、不截断对白或生硬收尾；\n"
    )


def test_script_speech_violations_uses_punctuation_free_budget() -> None:
    over = _script_payload("稳稳定定托举提拉，显小显瘦的同时还很舒服")
    assert script_gen.script_speech_violations(over)
    exact = _script_payload("轻薄贴身舒适自在稳稳定定托举")  # 14 字 ≤ 3 秒×5=15 字上限
    assert script_gen.script_speech_violations(exact) == []


def test_script_speech_violations_counts_dialogue_text() -> None:
    payload = {
        "shots": [
            {
                "index": 2,
                "duration_sec": 2.0,
                "voiceover": "",
                "dialogue": [
                    {"speaker": "女声", "text": "这句话一共有十二个字"},
                    {"speaker": "女声", "text": "再来一句就超"},
                ],
            }
        ]
    }
    issues = script_gen.script_speech_violations(payload)
    assert issues and "第2镜" in issues[0] and "上限10字" in issues[0]


def test_video_prompt_violations_passes_valid_prompt_and_flags_breaks() -> None:
    script = {"shots": [{"index": 1, "duration_sec": 3.0, "voiceover": GOOD_VO}]}
    base = _valid_prompt()
    assert script_gen.video_prompt_violations(base, script, SLOTS, 3.0) == []

    banned = _valid_prompt(scene_extra="整体很有高级感。")
    assert any(
        "空词" in item for item in script_gen.video_prompt_violations(banned, script, SLOTS, 3.0)
    )

    colored = base.replace("该产品为女士内衣，轻薄贴身。", "该产品为黑色女士内衣，轻薄贴身。")
    assert any(
        "颜色" in item
        for item in script_gen.video_prompt_violations(colored, script, SLOTS, 3.0)
    )

    extra_line = base.replace(
        f"人物A｜画内，语气亲切：“{GOOD_VO}”",
        f"人物A｜画内，语气亲切：“{GOOD_VO}”\n人物A｜画内，语气亲切：“脚本外的台词”",
    )
    assert any(
        "脚本外对白" in item
        for item in script_gen.video_prompt_violations(extra_line, script, SLOTS, 3.0)
    )

    colored_block = base.replace(
        "人物A面向镜头展示产品，动作自然。",
        "人物A面向镜头展示粉色蕾丝内衣，动作自然。",
    )
    assert any(
        "产品颜色" in item
        for item in script_gen.video_prompt_violations(colored_block, script, SLOTS, 3.0)
    )

    paren_color = base.replace(
        "人物A面向镜头展示产品，动作自然。",
        "人物A面向镜头展示内衣（一件黑色、一件肤色）。",
    )
    assert any(
        "产品颜色" in item
        for item in script_gen.video_prompt_violations(paren_color, script, SLOTS, 3.0)
    )
    cloth_scene = base.replace(
        "身穿浅色长袖上衣。", "身穿米色长袖上衣，搭配棕色长裤，背景灰色墙面。"
    )
    assert not any(
        "产品颜色" in item
        for item in script_gen.video_prompt_violations(cloth_scene, script, SLOTS, 3.0)
    )

    meta = base.replace("人物位于画面中央。", "首块从0起，连续无缝。人物位于画面中央。")
    assert any(
        "元指令" in item
        for item in script_gen.video_prompt_violations(meta, script, SLOTS, 3.0)
    )

    neg_bad = base.replace(
        "不变脸、不换装、不改参考产品款色与结构、不增生样品、不畸变、不穿模、不截断对白或生硬收尾；",
        "不变脸、不换装、不改参考产品款色与结构；禁止出现内衣、文胸、胸型等词汇。",
    )
    assert any(
        "负面提示词" in item
        for item in script_gen.video_prompt_violations(neg_bad, script, SLOTS, 3.0)
    )

    wrong_block = base.replace("[0–3秒]", "[0–2.5秒]")
    assert any(
        "时间块" in item
        for item in script_gen.video_prompt_violations(wrong_block, script, SLOTS, 3.0)
    )


def test_video_prompt_violations_flags_dangling_reference_video() -> None:
    script = {"shots": [{"index": 1, "duration_sec": 3.0, "voiceover": GOOD_VO}]}
    scene_ref = _valid_prompt(
        scene_extra="严格复刻参考视频中的欧式复古风格室内场景，类似图书馆或古堡的一角。"
    )
    issues = script_gen.video_prompt_violations(scene_ref, script, SLOTS, 3.0)
    assert any("参考视频" in item for item in issues)
    char_ref = _valid_prompt().replace(
        "成年女性，长发，面带微笑。", "沿用参考视频人物形象，成年女性。"
    )
    assert any(
        "参考视频" in item
        for item in script_gen.video_prompt_violations(char_ref, script, SLOTS, 3.0)
    )
    # 对白引号内的台词不算提示词指代（不误报这类来源提示）
    quoted = _valid_prompt().replace(
        f"人物A｜画内，语气亲切：“{GOOD_VO}”",
        "人物A｜画内，语气亲切：“原片直出”",
    )
    assert not any(
        "看不到的内容来源" in item
        for item in script_gen.video_prompt_violations(quoted, script, SLOTS, 3.0)
    )


def test_generate_script_retries_when_voiceover_too_fast(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        script_gen, "select_models", lambda **kwargs: SimpleNamespace(text="fake/text")
    )
    bad_script = _script_payload("稳稳定定托举提拉显小显瘦的同时还能把胸型衬托得圆润又好看")
    good_script = _script_payload(GOOD_VO)
    good_prompt = {"videoPrompt": _valid_prompt(pad="细节" * 220), "referenceSlots": SLOTS}
    responses = [bad_script, good_script, good_prompt]
    hints: list[str] = []

    async def fake_call(model: str, messages: Any, **kwargs: Any):
        if len(messages) > 2:
            hints.append(str(messages[-1].content))
        return responses.pop(0), 1

    monkeypatch.setattr(script_gen, "_call_json_retry", fake_call)
    body, _ = asyncio.run(
        script_gen.generate_script(
            item_title="参考",
            result=_report_result(),
            product_name="女士内衣",
            points=["轻薄贴身"],
            audience="成年女性",
            extra="",
            duration_sec=3.0,
            shot_indices=[1],
        )
    )
    assert body["shots"][0]["voiceover"] == GOOD_VO
    assert any("超出正常语速" in hint for hint in hints)
    assert body["video_prompt"].startswith("【总体描述】")


def test_generate_script_retries_prompt_violations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        script_gen, "select_models", lambda **kwargs: SimpleNamespace(text="fake/text")
    )
    pad = "画面细节丰富，镜头稳定。" * 70
    bad_prompt = {
        "videoPrompt": _valid_prompt(
            pad=pad, scene_extra="很有高级感。严格复刻参考视频中的欧式复古风格室内场景。"
        ),
        "referenceSlots": SLOTS,
    }
    good_prompt = {"videoPrompt": _valid_prompt(pad=pad), "referenceSlots": SLOTS}
    responses = [_script_payload(GOOD_VO), bad_prompt, good_prompt]
    calls = 0
    hints: list[str] = []

    async def fake_call(model: str, messages: Any, **kwargs: Any):
        nonlocal calls
        calls += 1
        if len(messages) > 2:
            hints.append(str(messages[-1].content))
        return responses.pop(0), 1

    monkeypatch.setattr(script_gen, "_call_json_retry", fake_call)
    body, _ = asyncio.run(
        script_gen.generate_script(
            item_title="参考",
            result=_report_result(),
            product_name="女士内衣",
            points=["轻薄贴身"],
            audience="成年女性",
            extra="",
            duration_sec=3.0,
            shot_indices=[1],
        )
    )
    assert calls == 3
    assert any("高级感" in hint for hint in hints)
    assert any("参考视频" in hint for hint in hints)
    assert "高级感" not in body["video_prompt"]
    assert "参考视频" not in body["video_prompt"]
    assert body["video_prompt"].startswith("【总体描述】")
