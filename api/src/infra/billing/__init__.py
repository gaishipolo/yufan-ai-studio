"""生成花费的框架层实现：事件表、比例快照、净额读模型。

import 即注册端口实现（`app.load_extension_points()` 会 import 本包）。
"""

from __future__ import annotations

from core.ports.billing import register_billing
from infra.billing.service import BillingService

register_billing(BillingService())

__all__ = ["BillingService"]
