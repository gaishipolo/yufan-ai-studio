"""生成域事件名与发布辅助。

订阅方式（在自己的模块里，不需要改框架）：

    from core.events import get_event_bus
    from generation.events import EVT_GENERATION_SUCCEEDED

    @get_event_bus().subscribe(EVT_GENERATION_SUCCEEDED)
    async def notify(event):
        await send_im(event.payload["record_id"], event.payload["output_url"])
"""

from __future__ import annotations

from typing import Any

from core.events import get_event_bus

EVT_GENERATION_SUBMITTED = "generation.submitted"
EVT_GENERATION_PROGRESS = "generation.progress"
EVT_GENERATION_SUCCEEDED = "generation.succeeded"
EVT_GENERATION_FAILED = "generation.failed"
EVT_GENERATION_CANCELLED = "generation.cancelled"
#: 内部工作项：成功落库后归档/封面等收尾。写进 outbox，进程崩了也会重试。
EVT_GENERATION_FINALIZE = "generation.finalize"
#: 内部工作项：恢复期入队失败后的补偿投递。写进 outbox，由周期投递器重试。
EVT_GENERATION_REDISPATCH = "generation.redispatch"

ALL_GENERATION_EVENTS = (
    EVT_GENERATION_SUBMITTED,
    EVT_GENERATION_PROGRESS,
    EVT_GENERATION_SUCCEEDED,
    EVT_GENERATION_FAILED,
    EVT_GENERATION_CANCELLED,
    EVT_GENERATION_FINALIZE,
    EVT_GENERATION_REDISPATCH,
)


async def emit(name: str, **payload: Any) -> None:
    await get_event_bus().publish(name, **payload)
