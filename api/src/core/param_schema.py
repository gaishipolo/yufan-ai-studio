"""按模型自声明的 `param_schema` 校验并收敛生成参数。

## 为什么在 `core/`

生图接口（`modules/image`）与统一生成门面（`modules/model_driver`）要做的是
同一件事，而模块之间不许互相 import。两份实现一旦漂移，症状是「同一个模型在
两条路径上接受不同的值」——用户照着生图页的提示填参数，换到统一门面就 400，
而两边都自称按 schema 工作。

## 规则全部来自 schema

这里不认识任何具体字段名：模型多声明一个 `quality` 或 `seed`，受理侧自动跟上。
未声明的键**直接拒绝**（打错字 `szie` 被静默忽略的话，用户改的那个值从来没
生效过，页面看起来却一切正常）。

供应商侧兜底不算数：Agnes 对 `1024×1536`（全角乘号）会 400，但那是**异步**
才发生的——用户先看到「生成中」，几秒后只剩一个失败状态，原因藏在
`errorMessage` 里没人看。受理时报错更快，还能把可选值一并告诉他。
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from core.exceptions import BadRequest

_TRUE_STRINGS = {"true", "1", "yes", "on", "是"}
_FALSE_STRINGS = {"false", "0", "no", "off", "否"}

__all__ = ["resolve_params"]


def _options_of(field: dict[str, object]) -> list[object]:
    raw = field.get("options")
    return list(raw) if isinstance(raw, (list, tuple)) else []


def _as_int(value: object) -> int | None:
    """把 schema 里声明的数值收敛成 int；缺失或不是数字时返回 None。

    声明来自模型 META，静态类型上只是 `object`。这里显式 `isinstance` 收窄，
    而不是 `int(value)  # type: ignore`——声明写错（`"min": "small"`）时应当
    退化成「没声明」，不该在受理流程里抛 TypeError 变成 500。
    """
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _as_float(value: object) -> float | None:
    """同 `_as_int`，用于 `float` 类型的区间。"""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _bad(model_id: str, key: str, message: str, **details: object) -> BadRequest:
    return BadRequest(
        f"模型 {model_id!r} 的参数 {key!r} {message}",
        details={"field": key, **details},
    )


def _coerce(
    model_id: str, key: str, field: dict[str, object], raw: object
) -> object:
    """把前端传来的值按 schema 收敛成供应商能吃的类型，非法值直接 400。

    逐类型校验而不是「照原样透传」：`{"count": "4"}`、`{"count": 2.5}` 到了
    供应商侧可能被静默截断（Agnes 的 n 只认 1），用户以为拿到了 4 张。
    """
    kind = str(field.get("type") or "").strip().lower()
    options = _options_of(field)
    low, high = field.get("min"), field.get("max")

    if kind == "enum" or (not kind and options):
        allowed = [str(item) for item in options]
        text = str(raw)
        if text not in allowed:
            hint = "（注意是英文字母 x，不是乘号 ×）" if key == "size" else ""
            raise _bad(model_id, key, f"不支持，可选: {allowed}{hint}", options=allowed)
        # 回填 options 里的原始类型：数字选项不能变成字符串，供应商按数字校验
        for item in options:
            if str(item) == text:
                return item
        return text

    if kind in ("int", "integer") or (not kind and (low is not None or high is not None)):
        if isinstance(raw, bool):
            raise _bad(model_id, key, f"需要整数，收到 {raw!r}")
        # 小数不能静默截断：页面显示 2.9、供应商收到 2，用户以为值生效了。
        if isinstance(raw, float) and not raw.is_integer():
            raise _bad(model_id, key, f"需要整数，收到 {raw!r}")
        try:
            number = int(raw)  # type: ignore[call-overload]
        except (TypeError, ValueError):
            raise _bad(model_id, key, f"需要整数，收到 {raw!r}") from None
        # 没声明 `min` 就不判下界：隐式 `minimum=1` 会让合法的 `seed=0` 恒被拒，
        # 报错还说「超出范围」，用户看不出是默认值在作祟。
        minimum = _as_int(low)
        maximum = _as_int(high)
        too_small = minimum is not None and number < minimum
        too_large = maximum is not None and number > maximum
        if too_small or too_large:
            if minimum is not None and maximum is not None:
                limit = f"{minimum}-{maximum}"
            elif minimum is not None:
                limit = f"≥{minimum}"
            else:
                limit = f"≤{maximum}"
            raise _bad(
                model_id, key, f"超出范围（{limit}），收到 {number}", min=minimum, max=maximum
            )
        step = _as_int(field.get("step"))
        if (
            step is not None
            and step > 1
            and minimum is not None
            and (number - minimum) % step
        ):
            ladder = list(range(minimum, (maximum or number) + 1, step))
            if maximum is not None and (not ladder or ladder[-1] != maximum):
                ladder.append(maximum)
            raise _bad(model_id, key, f"不是支持的档位，可选: {ladder}", options=ladder)
        return number

    if kind in ("float", "number"):
        if isinstance(raw, bool):
            raise _bad(model_id, key, f"需要数字，收到 {raw!r}")
        try:
            number = float(raw)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            raise _bad(model_id, key, f"需要数字，收到 {raw!r}") from None
        if not math.isfinite(number):
            # NaN 与任何边界比较都是 False，会同时绕过 min 与 max（审查 P3-11）。
            raise _bad(model_id, key, f"需要有限数字（不能是 NaN / Infinity），收到 {raw!r}")
        low_value, high_value = _as_float(low), _as_float(high)
        if (low_value is not None and number < low_value) or (
            high_value is not None and number > high_value
        ):
            raise _bad(model_id, key, f"超出范围（{low}-{high}），收到 {number}")
        return number

    if kind in ("bool", "boolean"):
        if isinstance(raw, bool):
            return raw
        text = str(raw).strip().lower()
        if text in _TRUE_STRINGS:
            return True
        if text in _FALSE_STRINGS:
            return False
        raise _bad(model_id, key, f"需要布尔值，收到 {raw!r}")

    if kind in ("string", "text", "str"):
        text = str(raw)
        max_length = _as_int(field.get("maxLength"))
        if max_length is not None and len(text) > max_length:
            raise _bad(model_id, key, f"长度不能超过 {max_length}")
        return text

    # 没声明 type 也没有 options/min/max：供应商自有约定，原样透传
    return raw


def validate_declared_params(
    model_id: str, schema: Mapping[str, Any], values: Mapping[str, Any]
) -> None:
    """校验**作者**在模板里写死的参数值（键已确定在 schema 内）。

    `resolve_params` 是给使用者填参用的；模板发布路径以前只校验键，值要等
    生成提交时才 400/异步失败。作者默认值与使用者参数应同一强度校验。
    `userSelectable` 的键由使用者选，作者值不校验（发布闸已拒绝作者设置它）。
    """
    problems: list[str] = []
    for key, raw in values.items():
        field = schema.get(key)
        if not isinstance(field, dict):
            continue
        if field.get("userSelectable"):
            continue
        if raw is None or raw == "":
            continue
        try:
            _coerce(model_id, key, dict(field), raw)
        except BadRequest as exc:
            problems.append(str(exc))
    if problems:
        raise BadRequest("模板参数有误：" + "；".join(problems))


def reject_unknown_params(
    model_id: str, schema: Mapping[str, Any], values: Mapping[str, Any]
) -> None:
    """有参数不在模型声明的 `param_schema` 里 → 400。

    **口径只有这一份**（core 是唯一事实源）。以前任务链自己抄了一遍，而生图链
    走的是 `resolve_params` 里那段内联检查 —— 两处都在，改一处就会分叉。

    单独抽成函数的原因：`resolve_params` 的调用方有时会传一个**收窄过的**
    schema（只含用户真给了值的键，避免把默认值补进来落库）。那种情况下
    `resolve_params` 内部的检查永远命中不了（values 的键必然都在收窄的 schema
    里），必须由调用方拿**完整 schema** 单独调这一句。
    """
    # `sorted`：错误里的列表要稳定 —— 同一份「打错了哪些键」不该因为用户在
    # 请求里换了书写顺序就换个次序。`availableParams` 仍是**声明顺序**（那是
    # 模型自己排的，有语义）。
    unknown = sorted(key for key in values if key not in schema)
    if unknown:
        raise BadRequest(
            f"模型 {model_id!r} 不接受参数 {unknown}，可用参数: {list(schema) or '无'}",
            details={"unknownParams": unknown, "availableParams": list(schema)},
        )


def resolve_params(
    model_id: str,
    schema: Mapping[str, Any],
    values: Mapping[str, Any] | None = None,
    *,
    top_level: Mapping[str, Any] | None = None,
) -> dict[str, object]:
    """按 schema 校验入参，返回**收敛后**的最终参数。

    `top_level` 是接口上的历史顶层字段（生图接口的 `size` / `count`）：同一份
    请求里两处都写时，顶层非空值优先——语义必须有确定答案，否则重试与首提
    可能用不同的值。值为空（`""` / `0` / `None`）时回退到 `values`。
    """
    values = values or {}
    top_level = top_level or {}

    if not schema:
        # 模型一个参数都没声明 = 没有契约可依。此时「未声明键一律拒绝」会连
        # 下游自己领域的历史参数（视频的 `durationSec` 等）一起打死，而它们
        # 恰恰是这个模型唯一接受的参数。原样透传，交给供应商判断。
        return dict(values)

    reject_unknown_params(model_id, schema, values)

    nulls = sorted(key for key, value in values.items() if value is None)
    if nulls:
        # `null` 不是「没传」：传了 null 的参数被静默丢掉的话，用户以为改了那个值
        # 而它其实没生效，而页面上看起来一切正常。
        #
        # **口径收在这里**（core 是唯一事实源）：生图、任务受理、模型驱动、模板
        # 参数四条链都走这一个函数 —— 早先任务链自己抄了一份，两条链的答案不同。
        raise BadRequest(
            f"参数 {'、'.join(nulls)} 不能为 null",
            details={"field": "params", "nullParams": nulls},
        )

    resolved: dict[str, object] = {}
    for key, raw_field in schema.items():
        field = dict(raw_field) if isinstance(raw_field, dict) else {}
        raw = top_level.get(key) if top_level.get(key) else values.get(key)
        if raw is None:
            if "default" not in field:
                # 没给值也没有默认值：不下发，让供应商用自己的默认，别编一个
                continue
            raw = field["default"]
        resolved[key] = _coerce(model_id, key, field, raw)
    return resolved
