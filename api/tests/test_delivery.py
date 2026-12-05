"""「可能已受理」的判定：以上游原始状态码为准。

这一条判定的后果是钱：判成「确定没送达」就会允许一次自动重提，
而重提可能就是第二笔账单。驱动把 408 映射成 4xx 类是常见写法
（`status_map={408: BadRequest}`）—— 平台异常类抹平了状态码，
所以必须看 `upstream_status`。
"""

from __future__ import annotations

import ast
from pathlib import Path

import httpx

from core.exceptions import BadRequest, NotImplementedFeature, RateLimited, UpstreamError
from infra.delivery import possibly_delivered

_DRIVERS_DIR = (
    Path(__file__).resolve().parents[1] / "src" / "modules" / "model_driver" / "drivers"
)


def _declared_status_maps() -> list[tuple[int, str]]:
    """各驱动声明的 `status_map={上游状态码: 异常类}`。

    用 AST 读：`status_map` 可能写成模块级常量（`grsai_video` 的
    `_STATUS_MAP` 指的是**生成状态**、不是 HTTP 状态码，那张表不参与本守卫）。
    """
    found: list[tuple[int, str]] = []
    for path in sorted(_DRIVERS_DIR.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            for keyword in node.keywords:
                if keyword.arg != "status_map" or not isinstance(keyword.value, ast.Dict):
                    continue
                # 同一个 dict 的 keys 与 values，长度必然相等 → strict=True 是安全的
                for key, value in zip(
                    keyword.value.keys, keyword.value.values, strict=True
                ):
                    if (
                        isinstance(key, ast.Constant)
                        and isinstance(key.value, int)
                        and isinstance(value, ast.Name)
                    ):
                        found.append((key.value, value.id))
    return found


def _exception_of(class_name: str) -> Exception:
    """按类名造一个异常实例（异常类都从 `core.exceptions` 来）。"""
    import core.exceptions as exceptions

    return getattr(exceptions, class_name)("上游错误")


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


def test_driver_status_maps_never_downgrade_a_5xx_to_a_4xx_class() -> None:
    """驱动把上游状态映射成异常类时，不能把「可能已受理」降级成「确定没送达」。

    P1-1 的判据是「平台异常类带业务语义」——所以一旦某个驱动把**普通 5xx**
    映射成 4xx 类，`.http_status` 就成了 4xx，按类语义判会允许一次自动重提，
    也就是第二笔账单。这条守卫让那个洞在**写下来的时候**就红，而不是等上线。
    """
    import core.exceptions as exceptions

    offenders: list[str] = []
    for status, class_name in _declared_status_maps():
        http_status = int(getattr(exceptions, class_name).http_status)
        if status >= 500 and http_status < 500:
            offenders.append(f"{status} → {class_name}({http_status})")
    assert not offenders, (
        "这些映射把上游 5xx 降级成了 4xx 异常类，等于把「可能已受理」"
        f"变成「确定没送达」：{offenders}"
    )


def test_every_declared_status_map_keeps_possibly_delivered_consistent() -> None:
    """每个声明过的映射，按上游原始状态判出来的「可能已受理」必须与语义一致。

    408 在 agnes / grsai 里都显式映射成 `BadRequest`（按类语义判会变成
    「确定没送达」），是 P1-1 那条规则把它救回来的。这条用例把「救回来」变成
    可回归的事实：将来谁改了 delivery 的判据，它立刻红。
    """
    for status, class_name in _declared_status_maps():
        exc = _exception_of(class_name)
        exc.upstream_status = status  # type: ignore[attr-defined]
        expected = status == 408 or status >= 500
        assert possibly_delivered(exc) is expected, (
            f"{status} → {class_name}：上游状态说「可能已受理」={expected}"
        )
