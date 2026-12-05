"""任务参数解析：模型 schema 是唯一判据。"""

from __future__ import annotations

import pytest


def test_style_preset_follows_the_model_schema() -> None:
    """声明了 `stylePreset` 的模型：按 options 校验；没声明：拒绝；空值：不写。"""
    from core.exceptions import BadRequest
    from infra.ai.base import Capability, ModelSpec
    from modules.task.params import resolve_style_preset

    def spec(param_schema: dict) -> ModelSpec:
        return ModelSpec(
            id="m",
            label="演示",
            provider="probe",
            capability=Capability.VIDEO,
            param_schema=param_schema,
        )

    declaring = spec({"stylePreset": {"type": "enum", "options": ["film", "anime"]}})
    assert resolve_style_preset(declaring, "film") == "film"
    assert resolve_style_preset(declaring, "  ") is None
    assert resolve_style_preset(declaring, None) is None
    with pytest.raises(BadRequest, match="风格"):
        resolve_style_preset(declaring, "cyberpunk")

    silent = spec({})
    with pytest.raises(BadRequest, match="没有声明"):
        resolve_style_preset(silent, "film")


def test_null_参数在两条链上答案一致() -> None:
    """`null` 不是「没传」：生图与任务两条链都必须拒。

    早先生图链把 null 当「没给值」（静默用默认值），任务链 400 —— 同一个模型
    在两条路径上接受不同的值：用户照着生图页的提示填参数，换条路径就 400。

    口径收在 `core.param_schema.resolve_params`（唯一事实源），两条链都调它 ✓。
    """
    from core.exceptions import BadRequest
    from infra.ai.base import Capability, ModelSpec
    from modules.image.schema import GenerateImageIn
    from modules.image.service import _validate_params
    from modules.task.params import resolve_extra_params

    spec = ModelSpec(
        id="m",
        label="演示",
        provider="probe",
        capability=Capability.IMAGE,
        param_schema={"seed": {"type": "integer"}},
    )
    payload = GenerateImageIn(prompt="p", model="m", params={"seed": None})

    with pytest.raises(BadRequest, match="不能为 null"):
        resolve_extra_params(spec, {"seed": None})
    with pytest.raises(BadRequest, match="不能为 null"):
        _validate_params(spec, payload)

    # 没给这个键 = 没给值（用默认值），与 null 不是一回事
    assert resolve_extra_params(spec, {}) == {}
