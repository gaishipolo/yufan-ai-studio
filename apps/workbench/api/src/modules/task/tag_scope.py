"""任务中心卡片显示哪些标签，以及标签筛选可用哪些一级维度：读全局配置。

配置由运维模块写（`modules/model_driver/tag_dimensions.py`），这里只读。
两个模块各写一份键名迟早会漂，所以键名统一放在 `core/runtime_keys.py`。
"""

from __future__ import annotations

from core.runtime_keys import TASK_CARD_TAG_DIMENSIONS, parse_dimension_ids
from infra.runtime_settings.resolve import get_resolver

__all__ = ["configured_dimension_ids"]


def configured_dimension_ids() -> tuple[str, ...]:
    """当前启用的一级标签 id；空 = 不过滤（显示与筛选都用全部已用标签）。

    读的是进程内快照：保存后由写方显式 refresh 立即生效，其它副本靠周期
    轮询（1–2 秒）收敛。
    """
    value, _ = get_resolver().effective(TASK_CARD_TAG_DIMENSIONS)
    return parse_dimension_ids(value)

