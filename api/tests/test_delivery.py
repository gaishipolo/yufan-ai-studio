"""「可能已受理」的判定：以上游原始状态码为准。

这一条判定的后果是钱：判成「确定没送达」就会允许一次自动重提，
而重提可能就是第二笔账单。驱动把 408 映射成 4xx 类是常见写法
（`status_map={408: BadRequest}`）—— 平台异常类抹平了状态码，
所以必须看 `upstream_status`。
"""

from __future__ import annotations

import httpx

from core.exceptions import BadRequest, NotImplementedFeature, RateLimited, UpstreamError
from infra.delivery import possibly_delivered


def _with_upstream(exc: Exception, status: int) -> Exception:
    exc.upstream_status = status  # type: ignore[attr-defined]
    return exc


def test_408_mapped_to_bad_request_is_still_possibly_delivered() -> None:
    """408 = 请求已发出、没拿到确认：可能已经受理并计费。

    平台异常类把它归成 400（BadRequest），但上游明明回了 408。
    按 `http_status` 判会把「可能已受理」静默变成「确定没送达」——
    自动重提一次就是第二笔账单。
    """
    exc = _with_upstream(BadRequest("上游请求超时"), 408)
    assert possibly_delivered(exc) is True


def test_business_semantic_mapping_is_respected() -> None:
    """驱动的显式映射是业务语义，不能被状态码推翻。

    `503 + code=video_queue_full → RateLimited(429)` 的含义是「没建任务、只是没轮到」，
    所以「可能已受理」必须为 False —— 否则 runner 会判成「提交结果未知」并禁止重试，
    把一个可安全重试的队列满变成失败任务（这条是实测踩到的）。
    """
    exc = _with_upstream(RateLimited("视频队列已满"), 503)
    assert possibly_delivered(exc) is False


def test_408_is_the_only_status_that_outranks_the_platform_class() -> None:
    """除 408 外都按平台异常类判（它带的是业务语义）。

    驱动若把普通 5xx 也映射成 4xx 类，那是它自己声明的语义，框架不替它猜。
    """
    exc = _with_upstream(BadRequest("上游异常"), 502)
    assert possibly_delivered(exc) is False


def test_plain_bad_request_is_not_possibly_delivered() -> None:
    """没有上游状态时按平台异常类判：4xx 是明确拒绝，没受理。"""
    assert possibly_delivered(BadRequest("参数不对")) is False


def test_upstream_error_is_possibly_delivered() -> None:
    assert possibly_delivered(UpstreamError("上游 5xx")) is True


def test_not_implemented_is_not_possibly_delivered() -> None:
    """501：功能没实现，请求根本没发出去。"""
    assert possibly_delivered(NotImplementedFeature("没写")) is False


def test_connection_failure_never_reached_the_upstream() -> None:
    """连接都没建立：必然没送达。"""
    assert possibly_delivered(httpx.ConnectError("connection refused")) is False


def test_unknown_errors_are_treated_as_possibly_delivered() -> None:
    """未知异常按「可能已送达」处理：宁可失败等人核对，也不能赌它没送达。"""
    assert possibly_delivered(RuntimeError("?")) is True
