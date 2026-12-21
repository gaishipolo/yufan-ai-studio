"""帧插槽（截帧换元素）的核心语义：校验矩阵 + 编译编号/参考顺序。

纯函数用例，不碰数据库（与 `test_template_spec_compile.py` 同口径）。
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from core.exceptions import BadRequest
from core.template_spec import (
    FRAME_CANDIDATE_MAX,
    FRAME_CANDIDATE_MIN,
    MAX_FRAME_PROMPT,
    MAX_FRAME_SLOTS,
    MAX_FRAME_TARGET_SLOTS,
    MAX_SLOT_REFS,
    FilledAsset,
    FilledSlot,
    FrameSpec,
    InputSlot,
    TemplateSpec,
    compile_spec,
    validate_required_slot_refs,
    validate_spec,
)

VIDEO = FilledAsset("v-src", "video", name="原片.mp4")
HERO = FilledAsset("i-hero", "image", name="主图.png")
BGM = FilledAsset("a-bgm", "audio", name="配乐.mp3")
FRAME_1 = FilledAsset("f-1", "image", name="候选帧1.png")
FRAME_2 = FilledAsset("f-2", "image", name="候选帧2.png")


def _source(position: int = 0) -> InputSlot:
    return InputSlot(
        key="source",
        type="video",
        binding="fixed",
        asset_id="v-src",
        position=position,
        label="原片",
    )


def _image(key: str, position: int, **over: object) -> InputSlot:
    base: dict[str, object] = {
        "key": key,
        "type": "image",
        "binding": "user",
        "position": position,
        "label": key,
        "min_count": 1,
        "max_count": 1,
        "tag_ids": ("tag-1",),
    }
    base.update(over)
    return InputSlot(**base)  # type: ignore[arg-type]


def _frame(
    key: str,
    position: int,
    *,
    video_slot_key: str = "source",
    target_slot_keys: tuple[str, ...] = ("hero",),
    time_sec: float = 1.5,
    prompt: str = "把背景换成海边",
    **over: object,
) -> InputSlot:
    base: dict[str, object] = {
        "key": key,
        "type": "image",
        "binding": "user",
        "ref_mode": "mixed",
        "min_count": 1,
        "max_count": 1,
        "position": position,
        "label": key,
        "tag_ids": (),
        "frame": FrameSpec(
            video_slot_key=video_slot_key,
            time_sec=time_sec,
            target_slot_keys=target_slot_keys,
            prompt=prompt,
        ),
    }
    base.update(over)
    return InputSlot(**base)  # type: ignore[arg-type]


def _spec(
    *slots: InputSlot,
    prompt: str = "原片 {{slot:source}} 主图 {{slot:hero}} 帧 {{slot:frame_1}}",
    **over: object,
) -> TemplateSpec:
    base: dict[str, object] = {
        "key": "frame-demo",
        "name": "帧演示",
        "model": "libtv-wan3-replacement",
        "slots": tuple(slots),
        "prompt": prompt,
    }
    base.update(over)
    return TemplateSpec(**base)  # type: ignore[arg-type]


def _fills(**slots: tuple[FilledAsset, ...]) -> dict[str, FilledSlot]:
    return {key: FilledSlot(slot_key=key, assets=assets) for key, assets in slots.items()}


def test_frame_numbers_follow_library_refs_and_attachments() -> None:
    """帧槽不进库内参考；编号 = 库内 mixed + attachment 之后，按帧顺序。"""
    spec = _spec(
        _source(0),
        _image("hero", 1),
        InputSlot(
            key="bgm",
            type="audio",
            binding="user",
            ref_mode="attachment",
            position=2,
            label="配乐",
        ),
        _frame("frame_1", 3),
        _frame("frame_2", 4),
        prompt=(
            "原片 {{slot:source}} 主图 {{slot:hero}} 帧一 {{slot:frame_1}}"
            " 帧二 {{slot:frame_2}}"
        ),
    )
    out = compile_spec(
        spec,
        _fills(source=(VIDEO,), hero=(HERO,), bgm=(BGM,), frame_1=(FRAME_1,), frame_2=(FRAME_2,)),
    )

    assert out.reference_ids == ("v-src", "i-hero", "a-bgm")
    assert out.frame_reference_ids == ("f-1", "f-2")
    assert out.slot_tokens["source"] == ("{{Mixed 1}}",)
    assert out.slot_tokens["hero"] == ("{{Mixed 2}}",)
    assert out.slot_tokens["frame_1"] == ("{{Mixed 4}}",)
    assert out.slot_tokens["frame_2"] == ("{{Mixed 5}}",)
    assert out.prompt == "原片 {{Mixed 1}} 主图 {{Mixed 2}} 帧一 {{Mixed 4}} 帧二 {{Mixed 5}}"


def test_frame_numbers_without_attachments_follow_library_refs() -> None:
    spec = _spec(
        _source(0),
        _image("hero", 1),
        _frame("frame_1", 2),
        prompt="{{slot:source}} {{slot:hero}} {{slot:frame_1}}",
    )
    out = compile_spec(spec, _fills(source=(VIDEO,), hero=(HERO,), frame_1=(FRAME_1,)))

    assert out.reference_ids == ("v-src", "i-hero")
    assert out.frame_reference_ids == ("f-1",)
    assert out.slot_tokens["frame_1"] == ("{{Mixed 3}}",)
    assert out.prompt == "{{Mixed 1}} {{Mixed 2}} {{Mixed 3}}"


def test_frame_slot_earlier_in_position_still_numbers_after_library_refs() -> None:
    """帧槽位置不敏感：库内参考永远在前、帧永远在后。"""
    spec = _spec(
        _source(0),
        _frame("frame_1", 1),
        _image("hero", 2),
        prompt="{{slot:frame_1}} {{slot:source}} {{slot:hero}}",
    )
    out = compile_spec(spec, _fills(source=(VIDEO,), hero=(HERO,), frame_1=(FRAME_1,)))

    assert out.reference_ids == ("v-src", "i-hero")
    assert out.frame_reference_ids == ("f-1",)
    assert out.slot_tokens["source"] == ("{{Mixed 1}}",)
    assert out.slot_tokens["hero"] == ("{{Mixed 2}}",)
    assert out.slot_tokens["frame_1"] == ("{{Mixed 3}}",)
    assert out.prompt == "{{Mixed 3}} {{Mixed 1}} {{Mixed 2}}"


def test_author_mixed_ref_can_point_at_frame_slot() -> None:
    """作者写 `{{Mixed 3}}` 指向第 3 个视觉槽位（帧槽也占视觉槽位号）。"""
    spec = _spec(
        _source(0),
        _image("hero", 1),
        _frame("frame_1", 2),
        prompt="{{Mixed 1}} 原片，{{Mixed 2}} 主图，{{Mixed 3}} 帧",
    )
    out = compile_spec(spec, _fills(source=(VIDEO,), hero=(HERO,), frame_1=(FRAME_1,)))

    assert out.prompt == "{{Mixed 1}} 原片，{{Mixed 2}} 主图，{{Mixed 3}} 帧"
    assert out.frame_reference_ids == ("f-1",)


def test_frame_refs_count_toward_reference_capacity() -> None:
    """容量口径 = mixed + attachments + frames ≤ MAX_SLOT_REFS。"""
    slots: list[InputSlot] = [_source(0)]
    for index in range(1, 8):
        slots.append(_image(f"img{index}", index))
    slots.append(
        InputSlot(
            key="bgm",
            type="audio",
            binding="user",
            ref_mode="attachment",
            position=8,
            label="配乐",
        )
    )
    slots.append(_frame("frame_1", 9, target_slot_keys=("img1",)))
    slots.append(_frame("frame_2", 10, target_slot_keys=("img1",)))
    prompt = " ".join(
        [f"{{{{slot:img{index}}}}}" for index in range(1, 8)]
        + ["{{slot:source}}", "{{slot:frame_1}}", "{{slot:frame_2}}"]
    )
    spec = _spec(*slots, prompt=prompt)

    fills = _fills(
        source=(VIDEO,),
        bgm=(BGM,),
        frame_1=(FRAME_1,),
        frame_2=(FRAME_2,),
        **{
            f"img{index}": (FilledAsset(f"i-{index}", "image"),)
            for index in range(1, 8)
        },
    )
    # 8 个 mixed（source + 7 图）+ 1 个 attachment + 2 帧 = 11 > MAX_SLOT_REFS(10)
    assert MAX_SLOT_REFS < 8 + 1 + 2
    with pytest.raises(BadRequest, match="超过上限"):
        compile_spec(spec, fills)


@pytest.mark.parametrize(
    "over",
    [
        {"type": "video"},
        {"binding": "fixed", "asset_id": "f-1"},
        {"ref_mode": "attachment"},
        {"min_count": 0},
        {"max_count": 2, "min_count": 1},
        {"group": "pack1"},
        {"filled_text": "替换成"},
    ],
)
def test_frame_slot_must_be_required_image_user_slot(over: dict[str, object]) -> None:
    bad = _frame("frame_1", 2, **over)
    with pytest.raises(BadRequest, match="帧插槽「frame_1」必须是必填的图片用户槽"):
        validate_spec(_spec(_source(0), _image("hero", 1), bad))


def test_frame_slots_are_capped_at_three() -> None:
    spec = _spec(
        _source(0),
        _image("hero", 1),
        _frame("frame_1", 2),
        _frame("frame_2", 3),
        _frame("frame_3", 4),
        _frame("frame_4", 5),
        prompt=(
            "{{slot:source}} {{slot:hero}} {{slot:frame_1}}"
            " {{slot:frame_2}} {{slot:frame_3}} {{slot:frame_4}}"
        ),
    )
    with pytest.raises(BadRequest, match=f"帧插槽最多 {MAX_FRAME_SLOTS} 个"):
        validate_spec(spec)


@pytest.mark.parametrize(
    ("frame_over", "message"),
    [
        ({"video_slot_key": "missing"}, "原视频槽位不存在或不是固定视频"),
        ({"video_slot_key": "hero"}, "原视频槽位不存在或不是固定视频"),
        ({"target_slot_keys": ("missing",)}, "目标参考图槽位无效"),
        (
            {"target_slot_keys": ("frame_1",)},
            "目标参考图槽位无效",
        ),
    ],
)
def test_frame_references_must_point_to_fixed_video_and_user_image(
    frame_over: dict[str, object], message: str
) -> None:
    bad = _frame("frame_1", 2, **frame_over)
    spec = _spec(_source(0), _image("hero", 1), bad)
    with pytest.raises(BadRequest, match=message):
        validate_spec(spec)


def test_frame_reference_to_another_frame_is_rejected() -> None:
    frame_1 = _frame("frame_1", 2)
    frame_2 = _frame("frame_2", 3, target_slot_keys=("frame_1",))
    spec = _spec(
        _source(0),
        _image("hero", 1),
        frame_1,
        frame_2,
        prompt="{{slot:source}} {{slot:hero}} {{slot:frame_1}} {{slot:frame_2}}",
    )
    with pytest.raises(BadRequest, match="目标参考图槽位无效"):
        validate_spec(spec)


def test_frame_target_slots_accept_multiple_and_keep_order() -> None:
    spec = _spec(
        _source(0),
        _image("hero", 1),
        _image("extra", 2),
        _image("bg", 3),
        _frame("frame_1", 4, target_slot_keys=("extra", "hero")),
        prompt="{{slot:source}} {{slot:hero}} {{slot:extra}} {{slot:bg}} {{slot:frame_1}}",
    )
    validate_spec(spec)
    frame_slot = next(slot for slot in spec.slots if slot.key == "frame_1")
    assert frame_slot.frame is not None
    assert frame_slot.frame.target_slot_keys == ("extra", "hero")


def test_frame_target_slots_reject_duplicates_empty_and_overflow() -> None:
    hero = _image("hero", 1)
    with pytest.raises(BadRequest, match="目标参考图槽位不能重复"):
        validate_spec(
            _spec(_source(0), hero, _frame("frame_1", 2, target_slot_keys=("hero", "hero")))
        )
    with pytest.raises(BadRequest, match="至少需要一个目标参考图槽位"):
        validate_spec(_spec(_source(0), hero, _frame("frame_1", 2, target_slot_keys=())))
    total = MAX_FRAME_TARGET_SLOTS + 1
    extra_slots = [_image(f"img{i}", i) for i in range(1, total + 1)]
    keys = tuple(f"img{i}" for i in range(1, total + 1))
    prompt = " ".join(
        [f"{{{{slot:img{i}}}}}" for i in range(1, total + 1)]
        + ["{{slot:source}}", "{{slot:frame_1}}"]
    )
    with pytest.raises(BadRequest, match=f"最多引用 {MAX_FRAME_TARGET_SLOTS} 个目标参考图槽位"):
        validate_spec(
            _spec(
                _source(0),
                *extra_slots,
                _frame("frame_1", total + 1, target_slot_keys=keys),
                prompt=prompt,
            )
        )


def test_frame_target_must_be_required() -> None:
    hero = _image("hero", 1, min_count=0, max_count=1)
    spec = _spec(_source(0), hero, _frame("frame_1", 2))
    with pytest.raises(BadRequest, match="参考图槽位「hero」被帧插槽引用，必须设为必填"):
        validate_spec(spec)


def test_multiple_frames_may_share_the_same_target() -> None:
    spec = _spec(
        _source(0),
        _image("hero", 1),
        _frame("frame_1", 2),
        _frame("frame_2", 3),
        prompt="{{slot:source}} {{slot:hero}} {{slot:frame_1}} {{slot:frame_2}}",
    )
    validate_spec(spec)


@pytest.mark.parametrize("bad_time", [-0.1, float("nan"), float("inf")])
def test_frame_time_must_be_finite_and_non_negative(bad_time: float) -> None:
    spec = _spec(_source(0), _image("hero", 1), _frame("frame_1", 2, time_sec=bad_time))
    with pytest.raises(BadRequest, match="时间点必须是不小于 0 的有限数字"):
        validate_spec(spec)


@pytest.mark.parametrize("bad_prompt", ["   ", "\n\t"])
def test_frame_prompt_must_not_be_blank(bad_prompt: str) -> None:
    spec = _spec(_source(0), _image("hero", 1), _frame("frame_1", 2, prompt=bad_prompt))
    with pytest.raises(BadRequest, match="提示词不能为空"):
        validate_spec(spec)


def test_frame_prompt_length_is_capped() -> None:
    spec = _spec(
        _source(0),
        _image("hero", 1),
        _frame("frame_1", 2, prompt="长" * (MAX_FRAME_PROMPT + 1)),
    )
    with pytest.raises(BadRequest, match=f"提示词不能超过 {MAX_FRAME_PROMPT} 字"):
        validate_spec(spec)


@pytest.mark.parametrize("bad_count", [FRAME_CANDIDATE_MIN - 1, FRAME_CANDIDATE_MAX + 1])
def test_frame_candidate_count_range(bad_count: int) -> None:
    spec = _spec(
        _source(0),
        _image("hero", 1),
        _frame("frame_1", 2),
        frame_candidate_count=bad_count,
    )
    message = f"帧候选数必须在 {FRAME_CANDIDATE_MIN}~{FRAME_CANDIDATE_MAX} 之间"
    with pytest.raises(BadRequest, match=message):
        validate_spec(spec)


def test_frame_image_model_format_is_validated() -> None:
    spec = _spec(
        _source(0),
        _image("hero", 1),
        _frame("frame_1", 2),
        frame_image_model="Bad Model",
    )
    with pytest.raises(BadRequest, match="帧生图模型 id 不合法"):
        validate_spec(spec)


def test_frame_slot_is_not_exempt_from_required_prompt_reference() -> None:
    spec = _spec(
        _source(0),
        _image("hero", 1),
        _frame("frame_1", 2),
        prompt="原片 {{slot:source}} 主图 {{slot:hero}}",
    )
    with pytest.raises(BadRequest, match="没有引用"):
        validate_required_slot_refs(spec)


def test_old_spec_without_frames_still_compiles_the_same() -> None:
    spec = _spec(
        _source(0),
        _image("hero", 1),
        _frame("frame_1", 2),
    )
    # 把帧槽移除就是旧模板
    old = replace(spec, slots=tuple(slot for slot in spec.slots if slot.frame is None),
                  prompt="原片 {{slot:source}} 主图 {{slot:hero}}")
    out = compile_spec(old, _fills(source=(VIDEO,), hero=(HERO,)))
    assert out.reference_ids == ("v-src", "i-hero")
    assert out.frame_reference_ids == ()
    assert out.slot_tokens == {"source": ("{{Mixed 1}}",), "hero": ("{{Mixed 2}}",)}
    assert out.prompt == "原片 {{Mixed 1}} 主图 {{Mixed 2}}"
