"""「这次提交有没有可能已被上游受理」的唯一判定。

## 为什么必须有这一份，而不是两处各写一遍

两个地方要用**同一个**结论，否则两边会打架：

- `generation/runner.py`：决定「能不能安全重提」—— 判成「可能已受理」就保留
  `submit_attempts`、把任务置失败等人核对；判成「确定没送达」才允许自动重试。
- `modules/model_driver/kit/submission_guard.py`：决定提交台账把这一轮记成
  `rejected`（明确拒绝 → 可安全重试）还是 `submission_unknown`（可能已受理 →
  禁止自动重提）。

分歧的后果很具体：框架判「可安全重试」而台账判「可能已受理」时，人会同时看到
「任务失败」与「可能已计费」两句矛盾的话；反过来则让人以为重提是安全的，而它
其实可能产生第二份账单。判定只有一份实现，双方都从这里取。

## 判定规则（按 **HTTP 语义**分类，不按异常类）

- 连接都没建立（DNS 解析 / 握手 / 被拒绝）：请求必然没送达 → False。
- `AppError` 4xx（含 429）：供应商明确拒绝，没受理 → False。
- `AppError` 5xx / 408：**可能已受理**。网关 502 的典型成因就是
  「上游已经受理、回程失败」，把它当「确定没送达」等于用一次自动重提去赌
  对方没收到，赌错就是第二份账单。

**408 单独按上游原始状态判**：`http_status` 是「我们把它归成了哪一类错误」，
`upstream_status` 才是「上游回了什么」。驱动把 408 映射成 4xx 类
（`status_map={408: BadRequest}`）时，前者是 400、后者是 408 ——
按前者判会把「可能已受理」静默变成「确定没送达」，重试就产生第二笔账单。

其余状态**以平台异常类为准**（它带的是业务语义，见 `modules/model_driver/kit/errors.py`：
「429 在 agnes 是 `RateLimited(429)`、grsai 是 `BadRequest(400)`……这些差异是业务语义，
不能抹平」）。只有 408 是例外 —— 它的语义不随驱动变。
- `AppError` 501：功能没实现，请求根本没发出去 → False（否则脚手架生成的
  第一条任务会顶着「可能已计费」的文案失败）。
- 读/写超时、连接中途被重置、其它未知异常：按「可能已送达」处理。
  宁可让一条任务失败等人核对，也不能赌它没送达。

注：这里只识别 httpx 的异常类别；用别的 HTTP 客户端的供应商抛出的超时不会被
精确归类，会落到「可能已送达」这个安全默认值。
"""

from __future__ import annotations

import httpx

from core.exceptions import AppError

__all__ = ["possibly_delivered"]


def possibly_delivered(exc: BaseException) -> bool:
    """这次提交失败有没有可能「供应商已经受理」。

    与 `infra/llm/client.py::_should_fallback` **问的不是同一件事**，别合并：
    那一条问的是「能不能换一个模型重试」（LLM 调用不产生订单、换模型没有二次计费问题），
    这一条问的是「这次提交是不是可能已经产生了订单」。两者对 5xx 的答案正好相反。

    408 特例的前提是「408 在各驱动里语义一致」（请求已发出、没拿到确认）。
    若将来某个驱动**有意**把 408 映射成 `RateLimited`（= 明确拒绝、可安全重试），
    这条规则会把它判成「可能已受理」而禁止重试 —— 那时要给该驱动另开一个显式声明，
    而不是回来改这里。
    """
    if isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout)):
        return False
    if isinstance(exc, AppError):
        # 平台异常类带的是**业务语义**，不能被状态码推翻：
        # 429 = 上游明确拒绝（限流、队列满都是它），4xx = 明确拒绝，5xx = 可能已受理。
        # 驱动显式声明的映射是有意为之 —— `503 + code=video_queue_full → RateLimited`
        # 的含义是「没建任务、只是没轮到」，判成「可能已受理」会让 runner
        # 禁止重试并盖成「提交结果未知」（这条是实测踩到的）。
        #
        # **唯一的例外是 408**：它的语义只有一个 —— 「请求已发出、没拿到确认」，
        # 可能已经受理并计费。框架默认也把 408 放在 5xx 那一侧
        # （见 `infra/http_errors.py`），但有些驱动用 `status_map={408: BadRequest}`
        # 把它显式覆盖成 4xx —— 于是「可能已受理」被静默翻成「确定没送达」，
        # 重试就产生第二笔账单。`upstream_status` 留着上游的真实状态，所以以它为准。
        if exc.upstream_status == 408:
            return True
        if exc.http_status == 501:
            return False
        return exc.http_status == 408 or exc.http_status >= 500
    return True
