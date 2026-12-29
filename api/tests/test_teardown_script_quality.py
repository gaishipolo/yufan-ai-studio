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


#: 夹具默认正文：真实成片提示词在 1000 字上下，夹具太短会撞上「总长过短」与「块正文过短」守卫。
_DEFAULT_PAD = (
    "一镜到底无切镜，人物位于画面中央并占据画面约三分之二，背景整洁不抢戏，"
    "光线柔和均匀无明显阴影，画面稳定无抖动，色彩自然不过饱和，"
    "人物上半身与桌面产品同时入画，产品在画面下半部分清晰可见。"
)
_DEFAULT_BLOCK_BODY = (
    "人物A面向镜头展示产品，动作自然。双手托住产品两侧缓慢转动，先展示正面再展示侧面，"
    "眼神始终看向镜头，动作连贯不中断。"
)


def _valid_prompt(
    *, pad: str = _DEFAULT_PAD, scene_extra: str = "", block_body: str = _DEFAULT_BLOCK_BODY
) -> str:
    return (
        "【总体描述】\n"
        "Wan 3.0，图文参考模式，3秒，9:16竖屏，720P，开启声音。\n"
        f"实拍写实风格，固定机位中景。{pad}\n\n"
        "【产品】\n"
        "参考图1（产品正面图）为产品正面主参考，锁定目标产品的真实款式、配色与结构，"
        "仅按参考图实际可见内容呈现，不自行增加或改造。\n"
        "该产品为女士内衣，轻薄贴身。\n\n"
        "【场景】\n"
        "室内居家环境，背景墙面与桌面干净，光线柔和。墙面为浅色乳胶漆，桌面为木质纹理，"
        f"桌面左侧摆放收纳筐，右侧台灯提供暖色辅光，整体色调偏暖。{scene_extra}\n\n"
        "【人物_A】\n"
        "成年女性，长发，面带微笑。脸型圆润，眉眼温和，妆容清淡自然，体态放松。\n\n"
        "【服装_A】\n"
        "身穿浅色长袖上衣。下身搭配深色长裤，版型合身。\n\n"
        "【镜头】\n"
        "构图与机位总则：固定机位中景，人物位于画面中央。\n\n"
        "[0–3秒]\n"
        f"{block_body}\n"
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
    assert body["quality_issues"] == []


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
    assert any("各自另起一行" in hint for hint in hints)
    assert "高级感" not in body["video_prompt"]
    assert "参考视频" not in body["video_prompt"]
    assert body["video_prompt"].startswith("【总体描述】")


def test_expected_time_blocks_accepts_camel_case_duration() -> None:
    """接口回传与存储形状用 durationSec：时间块期望值不能整片算成 0（12-29 回归）。"""
    snake = {"shots": [{"index": 1, "duration_sec": 4.0}, {"index": 2, "duration_sec": 5.0}]}
    camel = {"shots": [{"index": 1, "durationSec": 4.0}, {"index": 2, "durationSec": 5.0}]}
    assert script_gen.expected_time_blocks(snake, 9.0) == [(0.0, 4.0), (4.0, 9.0)]
    assert script_gen.expected_time_blocks(camel, 9.0) == [(0.0, 4.0), (4.0, 9.0)]


def test_video_prompt_violations_flags_offscreen_voice_marked_onscreen() -> None:
    script = {"shots": [{"index": 1, "duration_sec": 3.0, "voiceover": GOOD_VO}]}
    broken = _valid_prompt().replace(
        f"人物A｜画内，语气亲切：“{GOOD_VO}”",
        f"画外女声｜画内，语气亲切：“{GOOD_VO}”",
    )
    issues = script_gen.video_prompt_violations(broken, script, SLOTS, 3.0)
    assert any("画外" in item for item in issues)


def test_enforce_dialogue_speakers_flips_offscreen_token() -> None:
    """画外声线被确定性校正成「画外男/女声」时，画内标记要一起翻成画外。"""
    prompt = _valid_prompt().replace(
        f"人物A｜画内，语气亲切：“{GOOD_VO}”",
        f"画外女声｜画内，语气亲切：“{GOOD_VO}”",
    )
    script = {
        "shots": [
            {"index": 1, "duration_sec": 3.0, "dialogue": [{"speaker": "女声", "text": GOOD_VO}]}
        ]
    }
    fixed, _ = script_gen.enforce_dialogue_speakers(prompt, script)
    assert f"画外女声｜画外，语气亲切：“{GOOD_VO}”" in fixed.splitlines()
    assert "画外女声｜画内" not in fixed


def test_video_prompt_violations_flags_degenerate_prompt() -> None:
    """过短与空时间块：模型只回了骨架或截断时要有确定性问题可供重试。"""
    script = {"shots": [{"index": 1, "duration_sec": 3.0, "voiceover": GOOD_VO}]}
    short = (
        "【总体描述】\nWan 3.0，图文参考模式，3秒，9:16竖屏，720P，开启声音。\n\n"
        "【产品】\n参考图1（产品正面图）为产品正面主参考，锁定目标产品的真实款式、配色与结构，"
        "仅按参考图实际可见内容呈现，不自行增加或改造。\n\n"
        "【场景】\n室内。\n\n"
        "【镜头】\n[0–3秒]\n人物A展示产品。\n"
        f"人物A｜画内，语气亲切：“{GOOD_VO}”\n声音：安静。\n\n"
        "【负面提示词】\n无字幕、无文字、无贴纸、无UI或水印；不出现平台文字或竞品品牌字样\n"
        "不变脸、不换装、不改参考产品款色与结构、不增生样品、不畸变、不穿模、不截断对白或生硬收尾；\n"
    )
    issues = script_gen.video_prompt_violations(short, script, SLOTS, 3.0)
    assert any("过短" in item for item in issues)
    assert any("正文只有" in item for item in issues)


def test_video_prompt_violations_flags_self_note() -> None:
    """脚本 visualPrompt 里的括号批注会原样传到下游，成片提示词里要拦下来。"""
    script = {"shots": [{"index": 1, "duration_sec": 3.0, "voiceover": GOOD_VO}]}
    noted = _valid_prompt(scene_extra="（注：此处沿用参考人物着装以维持视觉一致性）")
    issues = script_gen.video_prompt_violations(noted, script, SLOTS, 3.0)
    assert any("批注" in item for item in issues)


def test_prompt_template_is_single_source_and_within_budget() -> None:
    """提示词模板守卫：总长预算 + 不再出现互相矛盾的字数下限（12-29 重写）。"""
    from modules.teardown import llm_settings

    spec = llm_settings.feature_spec("prompt")
    blob = spec.default_system_prompt + spec.default_user_prompt_template
    assert len(blob) <= 6500, f"提示词模板膨胀到 {len(blob)} 字"
    for gone in ("1550", "2050", "1500–2100", "1100–1500"):
        assert gone not in blob
    assert "2200" in blob
    assert spec.default_user_prompt_template.splitlines()[1] == "{{payload_json}}"


def test_script_quality_issues_lists_speech_and_prompt_problems() -> None:
    """生成或保存后仍未通过的校验项要落成清单，审核人才能看到「这条没过校验」。"""
    script = {
        "shots": [{"index": 1, "duration_sec": 3.0, "voiceover": GOOD_VO}],
        "video_prompt": _valid_prompt(),
        "reference_slots": SLOTS,
    }
    assert script_gen.script_quality_issues(script, 3.0) == []

    fast = dict(script)
    fast["shots"] = [
        {
            "index": 1,
            "duration_sec": 3.0,
            "voiceover": "稳稳定定托举提拉显小显瘦的同时还能把胸型衬托得圆润",
        }
    ]
    fast_issues = script_gen.script_quality_issues(fast, 3.0)
    assert any(item.startswith("口播语速：") for item in fast_issues)

    broken = dict(script)
    broken["video_prompt"] = _valid_prompt(scene_extra="严格复刻参考视频中的欧式复古风格室内场景。")
    issues = script_gen.script_quality_issues(broken, 3.0)
    assert any(item.startswith("成片提示词：") and "参考视频" in item for item in issues)

    missing = {"shots": script["shots"], "video_prompt": ""}
    assert script_gen.script_quality_issues(missing, 3.0) == ["成片提示词未生成"]


def test_parse_json_object_ignores_reasoning_block() -> None:
    """推理模型会在 JSON 前吐 <think>…</think>，解析前要剥掉（12-29 回归）。"""
    from modules.teardown.pipeline import parse_json_object

    raw = (
        '<think>先算时长：10 秒，末块结束 10。</think>\n\n'
        '{"videoPrompt":"【总体描述】","referenceSlots":[]}'
    )
    assert parse_json_object(raw) == {"videoPrompt": "【总体描述】", "referenceSlots": []}

    # 推理段里带花括号时，旧的「取最外层花括号」兜底会截到推理文本上
    tricky = '<think>边界 {0.0,4.9} 与 {4.9,10.0}</think>{"a":1}'
    assert parse_json_object(tricky) == {"a": 1}



def test_video_prompt_violations_allows_forbidding_exposure_in_negative_prompt() -> None:
    """负面提示词禁止「内衣外露/走光」是合理禁令，不能判成与正文矛盾（12-29 放宽）。"""
    script = {"shots": [{"index": 1, "duration_sec": 3.0, "voiceover": GOOD_VO}]}
    tail = (
        "不变脸、不换装、不改参考产品款色与结构、不增生样品、不畸变、不穿模、"
        "不截断对白或生硬收尾；"
    )
    legit = _valid_prompt().replace(
        tail,
        "不变脸、不换装、不改参考产品款色与结构；禁止出现内衣外露、走光、低俗暗示或夸张变形。",
    )
    assert not any(
        "负面提示词" in item
        for item in script_gen.video_prompt_violations(legit, script, SLOTS, 3.0)
    )
    bad = _valid_prompt().replace(
        tail,
        "不变脸、不换装、不改参考产品款色与结构；禁止出现内衣、文胸、胸型等词汇。",
    )
    assert any(
        "负面提示词" in item
        for item in script_gen.video_prompt_violations(bad, script, SLOTS, 3.0)
    )
