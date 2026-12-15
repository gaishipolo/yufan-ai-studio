"""旧「源区间重合率闸门」已退役（2026-12-14 去重重构）。

原 A 维度（`dedupe.overlap` 六档）按“新成片与任一条 prior 的源区间重合比例”
限制选材。重构后：
- 旧 `overlap` 字段仅保留解析兼容，**不再参与选材**；
- 跨成片复用同一素材是允许的（只要 assetId 集合不同）；
- 单条成片内“同一素材同一源区间”由 `_within_cut_interval_conflict` 禁止；
- 工单内“组合（assetId 集合）唯一”由 `_combo_signature` + 部分唯一索引保证。

新语义的端到端用例在 `test_mixcut_combo_unique.py`；本文件只留一条退役守卫。
"""

from __future__ import annotations

from modules.mixcut import orders
from modules.mixcut.orders import MixcutOrderService


def test_overlap_gate_is_retired() -> None:
    assert not hasattr(orders, "_OVERLAP_LIMIT"), "旧 overlap 阈值表必须删除"
    assert not hasattr(MixcutOrderService, "_overlap_ratio"), "旧重合率算法必须删除"
