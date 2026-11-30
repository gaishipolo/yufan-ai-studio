"""槽位引用语法与判据的单一性守卫。

三件事：

1. **形状**：`{{slot:key}}` / `{{Mixed N}}` 的字母表只在 `rules.py` 定义一次；
   编译、发布闸、随机档、文案改写都从那里导入。
2. **判据**：可选 / 视觉 / 可改写 / 缺兜底文案各只有一个函数，
   下游不再自己拼 `ref_mode == "mixed" and min_count == 0 ...`。
3. **跨端**：前端 `promptTokens.ts` 的字母表必须与后端一致 ——
   语言不同只能各写一份，但漂移必须当场变红，而不是等「界面说能引用、后端 400」。
"""

from __future__ import annotations

from pathlib import Path

from core.template_spec import (
    InputSlot,
    TemplateSpec,
    has_single_ref,
    is_optional_slot,
    is_rewritable_slot,
    is_user_slot,
    is_visual_slot,
    optional_slots_missing_fallback,
    single_ref_counts,
)
from core.template_spec.rules import MODIFIER_PATTERN, SLOT_KEY_PATTERN, SLOT_REF


def _slot(key: str, **kw) -> InputSlot:
    values = {"type": "image", "binding": "user", "position": 0}
    values.update(kw)
    return InputSlot(key=key, **values)


def _spec(slots: tuple[InputSlot, ...], prompt: str) -> TemplateSpec:
    return TemplateSpec(
        key="refs-test", name="引用守卫", model="fake/image", slots=slots, prompt=prompt
    )


def test_slot_ref_shape_accepts_spaces_and_modifiers() -> None:
    assert SLOT_REF.findall("{{ slot:hero }}") == [("hero", "")]
    assert SLOT_REF.findall("{{slot:hero*}}") == [("hero", "*")]
    assert SLOT_REF.findall("{{slot:hero.2}}") == [("hero", ".2")]
    assert SLOT_REF.findall("{{ Mixed 3 }}") == []


def test_single_ref_counts_ignore_modifiers() -> None:
    text = "{{slot:hero}} 和 {{slot:hero}} 以及 {{slot:hero.2}}"
    assert single_ref_counts(text) == {"hero": 2}
    assert has_single_ref(text, "hero")
    assert not has_single_ref("{{slot:hero.2}}", "hero")


def test_slot_predicates_have_one_meaning() -> None:
    visual_optional = _slot("hero", min_count=0, empty_text="原文")
    assert is_visual_slot(visual_optional)
    assert is_optional_slot(visual_optional)
    assert is_user_slot(visual_optional)
    assert is_rewritable_slot(visual_optional, {"hero": {""}})
    assert not is_rewritable_slot(visual_optional, {"hero": {".2"}})

    assert not is_rewritable_slot(
        _slot("hero", min_count=0, binding="fixed", asset_id="a1", empty_text="原文"),
        {"hero": {""}},
    )
    assert not is_rewritable_slot(
        _slot("hero", min_count=0, empty_text="   "),
        {"hero": {""}},
    )


def test_optional_slots_missing_fallback_is_gate_truth() -> None:
    spec = _spec(
        (
            _slot("hero", min_count=0, position=0),
            _slot("mood", min_count=0, empty_text="平静", position=1),
            _slot("detail", min_count=0, position=2),
            InputSlot(
                key="brief",
                type="text",
                binding="user",
                ref_mode="attachment",
                min_count=0,
                position=3,
            ),
        ),
        prompt="主体 {{slot:hero}}、{{slot:mood}}、{{slot:brief}}",
    )

    missing = optional_slots_missing_fallback(spec)
    assert [slot.key for slot in missing] == ["hero"]


def test_frontend_token_alphabet_matches_backend() -> None:
    repo = Path(__file__).resolve().parents[2]
    source = (repo / "studio/src/shared/lib/promptTokens.ts").read_text(encoding="utf-8")
    assert f"export const SLOT_KEY_SOURCE = '{SLOT_KEY_PATTERN}';" in source
    assert f"const MODIFIER = String.raw`(?:{MODIFIER_PATTERN})`;" in source