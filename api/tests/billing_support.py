"""计费端口的复位助手（给 `conftest._restore_billing_port` 与回归用例共用）。

## 为什么需要它

实现是**在 import 期注册**的：`infra/billing/__init__.py` 一被 import 就
`register_billing(BillingService())`，`app.load_extension_points()` 会 import 它。
而 `tests/test_billing_port.py` 的正文里就要 `reset_billing()` 来验「未注册时读接口
返回中性值」——那是用例本身要测的东西，不能在正文之前把实现塞回去。

问题出在**之后**：`reset_billing()` 清掉的是 import 期的那份注册，`import` 早就在
`sys.modules` 里了，不会再跑一次，于是整场会话余下的 `billing()` 都是 `None`。
后续用例（T6/T7）直接调 `billing()` 时拿到的是一份不报错的中性值，
断言读起来像「功能没接上」，而不是「端口没注册」。

所以复位动作只能发生在用例正文**之后**，由 `conftest._restore_billing_port` 负责；
本文件只放那一个函数，方便回归用例直接调它 —— 不依赖「上一个用例跑过没有」。
"""

from __future__ import annotations


def restore_billing_port() -> None:
    """端口空了就把真实的 `BillingService` 注册回去；已经有实现时什么都不做。"""
    from core.ports.billing import has_billing, register_billing

    if has_billing():
        return
    # 先 import 再判定：`infra.billing.service` 的父包 `__init__` 会在 import 时自己
    # 注册一次。注入口只允许一个实现（第二个会抛 `RegistryError`），所以判定必须放在
    # import **之后**，否则「刚 import 完就再注册一次」会撞键。
    from infra.billing.service import BillingService

    if not has_billing():
        register_billing(BillingService())


__all__ = ["restore_billing_port"]