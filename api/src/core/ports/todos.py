"""待办写入注入点：任务单等业务模块产生 / 关闭待办，不 import inbox 模块。

- 实现方：云端 apps/workbench/api/src/modules/inbox（写 inbox_todos 表，import 期注册），
  创意服 apps/creative/api/src/modules/teardown（配置 INBOX_REMOTE_BASE_URL 时注册远端实现，
  调云端 /inbox/service/todos）。
- 未注册时返回中性值：open_todo 返回 None；close_* 返回 0 —— 业务流程照常，
  只是不落待办。
- `ref_key` 是跨端业务事件的幂等/关闭键（同 source + ref_key + user_id 即同一条待办）；
  任务单旧调用不传 ref_key，语义不变。
"""

from __future__ import annotations

from typing import Protocol

from core.ports.host import Port

__all__ = [
    "TodoWriter",
    "close_order_todos",
    "close_ref_todos",
    "close_step_todos",
    "close_todo",
    "has_todo_writer",
    "open_todo",
    "register_todo_writer",
    "reset_todo_writer",
]


class TodoWriter(Protocol):
    """待办写入协议：开一条待办 / 关闭某步骤、某任务单或业务事件下未完成的待办。"""

    async def open_todo(
        self,
        *,
        user_id: str,
        title: str,
        body: str = "",
        link_url: str | None = None,
        source: str = "",
        task_order_id: str | None = None,
        step_id: str | None = None,
        ref_key: str | None = None,
    ) -> str | None: ...

    async def close_step_todos(self, step_id: str, *, cancelled: bool = False) -> int: ...

    async def close_order_todos(
        self, task_order_id: str, *, cancelled: bool = False
    ) -> int: ...

    async def close_ref_todos(
        self,
        source: str,
        ref_key: str,
        *,
        user_id: str | None = None,
        cancelled: bool = False,
    ) -> int: ...

    async def close_todo(self, todo_id: str, *, cancelled: bool = False) -> int: ...


#: 待办写入注入口。单例：待办的权威落库只能有一处。
_writer: Port[TodoWriter] = Port("todo-writer", multi=False)


def register_todo_writer(writer: TodoWriter) -> None:
    """注册实现（由拥有待办主库的模块在 import 期调用）。"""
    _writer.provide(writer)


def reset_todo_writer() -> None:
    """仅测试使用：清掉注册，验证「无实现时返回中性值」。"""
    _writer.reset()


def has_todo_writer() -> bool:
    return _writer.has()


async def open_todo(
    *,
    user_id: str,
    title: str,
    body: str = "",
    link_url: str | None = None,
    source: str = "",
    task_order_id: str | None = None,
    step_id: str | None = None,
    ref_key: str | None = None,
) -> str | None:
    """给某个用户开一条待办（有 ref_key 时按 source + ref_key + user_id 幂等更新）。"""
    writer = _writer.single()
    if writer is None:
        return None
    return await writer.open_todo(
        user_id=user_id,
        title=title,
        body=body,
        link_url=link_url,
        source=source,
        task_order_id=task_order_id,
        step_id=step_id,
        ref_key=ref_key,
    )


async def close_step_todos(step_id: str, *, cancelled: bool = False) -> int:
    """关闭某个步骤下所有未完成待办；没有注册实现时返回 0。"""
    writer = _writer.single()
    if writer is None:
        return 0
    return await writer.close_step_todos(step_id, cancelled=cancelled)


async def close_order_todos(task_order_id: str, *, cancelled: bool = False) -> int:
    """关闭某张任务单下所有未完成待办；没有注册实现时返回 0。"""
    writer = _writer.single()
    if writer is None:
        return 0
    return await writer.close_order_todos(task_order_id, cancelled=cancelled)


async def close_ref_todos(
    source: str,
    ref_key: str,
    *,
    user_id: str | None = None,
    cancelled: bool = False,
) -> int:
    """关闭某业务事件（source + ref_key，可选限定 user_id）下未完成待办；无实现返回 0。"""
    writer = _writer.single()
    if writer is None:
        return 0
    return await writer.close_ref_todos(
        source, ref_key, user_id=user_id, cancelled=cancelled
    )


async def close_todo(todo_id: str, *, cancelled: bool = False) -> int:
    """按待办 ID 关闭；没有注册实现时返回 0。"""
    writer = _writer.single()
    if writer is None:
        return 0
    return await writer.close_todo(todo_id, cancelled=cancelled)
