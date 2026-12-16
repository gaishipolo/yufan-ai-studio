"""参考素材的硬性限制校验（纯逻辑，两条链共用）。

供应商的限制各不一样（Agnes 收 256-5760 像素的边长，百炼收 240-8000），
但**判据的形状**是同一套，所以只留一份实现：

- 受理期按资产库里的尺寸判一次 —— 早失败、报错说人话；
- 提交前按真实字节再判一次 —— 资产库里的宽高可能是 0（历史行 / 未探测），
  或者与实际文件对不上，两道都过才不会被上游一句英文打回。

音视频参考素材的**兜底**时长（单段 1–15 秒、同类合计 15 秒）也只在
本模块持有；模型/provider 显式声明了 `min_seconds` / `max_seconds` /
`max_total_seconds` 时按声明覆盖（逐字段回退兜底）。

放 `core/`：业务模块之间不许互相 import（架构守卫），而受理期在
`modules/task`、提交前在 `modules/model_driver`，共用逻辑必须落在底层。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from core.exceptions import BadRequest

__all__ = [
    "DEFAULT_MAX_REFERENCE_SECONDS",
    "DEFAULT_MAX_TOTAL_REFERENCE_SECONDS",
    "DEFAULT_MIN_REFERENCE_SECONDS",
    "ReferenceDuration",
    "ReferenceSecondsLike",
    "check_reference_duration",
    "check_side_lengths",
    "reference_duration_bounds",
]

#: 音视频参考素材的**兜底**时长门禁（模型/provider 未声明时使用）：
#: 单段 1–15 秒，同类型合计不超过 15 秒。
DEFAULT_MIN_REFERENCE_SECONDS = 1.0
DEFAULT_MAX_REFERENCE_SECONDS = 15.0
DEFAULT_MAX_TOTAL_REFERENCE_SECONDS = 15.0


class ReferenceSecondsLike(Protocol):
    """任何带这三个秒数字段的限制对象（`ReferenceLimit` / `ReferenceDuration`）。"""

    @property
    def min_seconds(self) -> float: ...

    @property
    def max_seconds(self) -> float: ...

    @property
    def max_total_seconds(self) -> float: ...


@dataclass(frozen=True, slots=True)
class ReferenceDuration:
    """按素材类型声明的参考时长秒数；字段 0 表示未声明（逐字段回退兜底）。"""

    min_seconds: float = 0.0
    max_seconds: float = 0.0
    max_total_seconds: float = 0.0


def reference_duration_bounds(
    limit: ReferenceSecondsLike | None,
) -> tuple[float, float, float]:
    """返回 `(low, high, cap)`：逐字段 0/缺省 → 1 / 15 / 15。"""
    low = (
        limit.min_seconds
        if limit is not None and limit.min_seconds
        else DEFAULT_MIN_REFERENCE_SECONDS
    )
    high = (
        limit.max_seconds
        if limit is not None and limit.max_seconds
        else DEFAULT_MAX_REFERENCE_SECONDS
    )
    cap = (
        limit.max_total_seconds
        if limit is not None and limit.max_total_seconds
        else DEFAULT_MAX_TOTAL_REFERENCE_SECONDS
    )
    return low, high, cap


def check_reference_duration(
    *,
    kind_label: str,
    label: str,
    seconds: float,
    limit: ReferenceSecondsLike | None,
    accumulated: float = 0.0,
    prefix: str = "",
) -> float:
    """视频/音频参考素材单段与同类合计时长校验；返回累加后的合计秒数。

    文案与受理期既有提示逐字一致；`prefix` 用于模板槽位/模型上下文前缀。
    """
    low, high, cap = reference_duration_bounds(limit)
    subject = f"{prefix}{kind_label}参考素材「{label}」"
    if seconds < low:
        raise BadRequest(
            f"{subject}时长不足 {low:g} 秒（实测 {seconds:g} 秒），请换一段更长的素材"
        )
    if seconds > high:
        raise BadRequest(
            f"{subject}时长超过 {high:g} 秒（实测 {seconds:g} 秒），请裁短后再提交"
        )
    total = accumulated + seconds
    if total > cap + 1e-6:
        raise BadRequest(
            f"{prefix}{kind_label}参考素材总时长不能超过 {cap:g} 秒"
            f"（本次合计 {total:g} 秒），请减少素材数量"
        )
    return total


def check_side_lengths(
    *,
    label: str,
    width: int,
    height: int,
    min_side: int,
    max_side: int,
) -> None:
    """图片**单边**必须落在 [min_side, max_side] 之间，否则抛 `BadRequest`。

    判的是单边而不是总像素：上游的原话是
    `input image side length must be between 256 and 5760 pixels` ——
    一张 6000x6000 的图总像素早就超了，但上游说的仍然是边长。
    """
    if min_side > max_side:
        # 声明写反时任何图片都会被拒，而文案还自相矛盾；这是配置错，不是素材错。
        raise ValueError(f"参考图边长声明错误：min_side={min_side} > max_side={max_side}")
    if width < min_side or width > max_side or height < min_side or height > max_side:
        subject = f"参考图「{label}」" if label else "参考图"
        raise BadRequest(
            f"{subject}的边长必须介于 {min_side} 与 {max_side} 像素之间"
            f"（实测 {width}x{height}），请换一张尺寸合适的图"
        )
