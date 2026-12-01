"""运行时配置的加密 KV、存取与解析。"""

from __future__ import annotations

from core.config import get_settings

# 轮询间隔下限（秒）。低于它，各副本打库的频率就接近「每个请求一次」：
# revision 轮询会从收敛手段变成数据库的负载源，而 0.2 秒的收敛延迟对运维页
# 来说和 1 秒没有区别。夹在下限而不是让配置校验器判非法——`0` 的意图是
# 「尽快看到别的副本的改动」，判非法会让服务起不来。
_MIN_POLL_INTERVAL_SECONDS = 0.2


def poll_interval_seconds() -> float:
    """各副本轮询配置 revision 的间隔（秒），已夹到下限。"""
    return max(_MIN_POLL_INTERVAL_SECONDS, float(get_settings().config_cache_ttl_seconds))


__all__ = ["poll_interval_seconds"]
