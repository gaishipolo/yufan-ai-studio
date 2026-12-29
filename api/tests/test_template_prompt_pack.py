"""提示词 → 模板草稿的纯转换规则（core.template_spec.prompt_pack）。"""

from __future__ import annotations

import pytest

from core.template_spec.prompt_pack import build_prompt_template_payload

BASE_PROMPT = (
    "【总体描述】\n8秒，9:16竖屏，720P，开启声音。\n\n"
    "【产品】\n参考图1（产品正面图）为产品正面主参考，具体外观严格遵循参考图。\n\n"
    "【镜头】\n[0–8秒] 人物展示产品。"
)


def _build(**over):
    kwargs = dict(
        key="td-abc123",
        name="复刻模板",
        description="",
        model="libtv-wan3.0",
        params={"durationSec": 8, "aspectRatio": "9:16", "resolution": "720P"},
        prompt=BASE_PROMPT,
        reference_slots=[{"index": 1, "role": "产品正面图", "note": "锁定款式"}],
        slot_tag_ids={"1": ["tag-product"]},
    )
    kwargs.update(over)
    return build_prompt_template_payload(**kwargs)


def test_single_product_slot_is_required_and_referenced() -> None:
    payload = _build()
    assert payload["slots"] == [
        {
            "key": "product_image",
            "type": "image",
            "binding": "user",
            "refMode": "mixed",
            "minCount": 1,
            "maxCount": 1,
            "label": "产品正面图",
            "position": 0,
            "tagIds": ["tag-product"],
        }
    ]
    prompt = payload["prompt"]
    assert "参考图1" not in prompt
    assert "{{slot:product_image}}为产品正面主参考" in prompt
    assert "具体外观严格遵循参考图。" in prompt
    assert payload["key"] == "td-abc123"
    assert payload["model"] == "libtv-wan3.0"
    assert payload["params"] == {"durationSec": 8, "aspectRatio": "9:16", "resolution": "720P"}


def test_multiple_slots_map_keys_in_position_order() -> None:
    prompt = "参考图1（产品正面图）主图；参考图2（人物服装参考图）服装；参考图3（场景参考图）场景。"
    refs = [
        {"index": 1, "role": "产品正面图"},
        {"index": 2, "role": "人物服装参考图"},
        {"index": 3, "role": "场景参考图"},
    ]
    payload = _build(
        prompt=prompt,
        reference_slots=refs,
        slot_tag_ids={"1": ["t1", "t1", " "], "3": ["t3"]},
    )
    assert [s["key"] for s in payload["slots"]] == ["product_image", "outfit_ref", "scene_ref"]
    assert [s["position"] for s in payload["slots"]] == [0, 1, 2]
    assert payload["slots"][0]["tagIds"] == ["t1"]
    assert payload["slots"][1]["tagIds"] == []
    assert payload["slots"][2]["tagIds"] == ["t3"]
    assert payload["prompt"] == (
        "{{slot:product_image}}主图；{{slot:outfit_ref}}服装；{{slot:scene_ref}}场景。"
    )


def test_extra_product_view_maps_to_product_extra() -> None:
    prompt = "参考图1（产品三视图）辅助结构；参考图2（产品正面图）主参考。"
    refs = [
        {"index": 1, "role": "产品三视图"},
        {"index": 2, "role": "产品正面图"},
    ]
    payload = _build(prompt=prompt, reference_slots=refs)
    assert [s["key"] for s in payload["slots"]] == ["product_extra", "product_image"]


def test_duplicate_roles_get_unique_keys() -> None:
    prompt = "参考图1（产品正面图）和参考图2（产品正面图）"
    refs = [
        {"index": 1, "role": "产品正面图"},
        {"index": 2, "role": "产品正面图"},
    ]
    payload = _build(prompt=prompt, reference_slots=refs)
    assert [s["key"] for s in payload["slots"]] == ["product_image", "product_image_2"]
    assert payload["prompt"] == "{{slot:product_image}}和{{slot:product_image_2}}"


def test_prompt_referencing_reference_video_is_rejected() -> None:
    prompt = BASE_PROMPT.replace(
        "【镜头】", "【场景】\n严格复刻参考视频中的欧式复古风格室内场景。\n\n【镜头】"
    )
    with pytest.raises(ValueError) as err:
        _build(prompt=prompt)
    assert "参考视频" in str(err.value)
    assert "只有参考图槽位" in str(err.value)


def test_unreferenced_reference_slot_is_rejected() -> None:
    refs = [{"index": 1, "role": "产品正面图"}, {"index": 2, "role": "人物服装参考图"}]
    with pytest.raises(ValueError) as err:
        _build(reference_slots=refs)
    assert "参考图2" in str(err.value)
    assert "没有被引用" in str(err.value)


def test_reference_number_without_declared_slot_is_rejected() -> None:
    prompt = BASE_PROMPT + "\n参考图2（场景参考图）用于背景。"
    with pytest.raises(ValueError) as err:
        _build(prompt=prompt)
    assert "参考图2" in str(err.value)


def test_prompt_without_references_builds_pure_template() -> None:
    payload = _build(prompt="【总体描述】纯文字提示词。", reference_slots=[])
    assert payload["slots"] == []
    assert payload["prompt"] == "【总体描述】纯文字提示词。"


def test_invalid_inputs_raise_value_error() -> None:
    with pytest.raises(ValueError, match="key"):
        _build(key="Bad Key")
    with pytest.raises(ValueError, match="名称"):
        _build(name=" ")
    with pytest.raises(ValueError, match="模型"):
        _build(model=" ")
    with pytest.raises(ValueError, match="提示词"):
        _build(prompt=" ")
