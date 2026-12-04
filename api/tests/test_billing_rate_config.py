"""积分比例配置项：按驱动名派生键，值必须是正十进制，留空 = 删除该行。"""

from __future__ import annotations

from decimal import Decimal

import pytest

from modules.model_driver import runtime_config


def test_rate_fields_exist_for_loaded_drivers() -> None:
    keys = {field.key for field in runtime_config.FIELDS}
    assert any(key.startswith("BILLING_CREDIT_CNY_RATE_") for key in keys)
    rate_fields = [
        field
        for field in runtime_config.FIELDS
        if field.key.startswith("BILLING_CREDIT_CNY_RATE_")
    ]
    assert all(field.group == "计费" for field in rate_fields)
    assert all(field.secret is False for field in rate_fields)
    assert all(field.required is False for field in rate_fields)
    assert all(field.input_type == "text" for field in rate_fields)
    # rates.credit_rate 把 0 当未知，提示必须说清楚，否则运维会以为配了 0 就是免费。
    assert all("填 0 等同未配置" in field.hint for field in rate_fields)


def test_rate_field_keys_follow_loaded_drivers() -> None:
    from modules.model_driver.registry import driver_summaries

    expected = {
        f"BILLING_CREDIT_CNY_RATE_{item.name.upper()}"
        for item in driver_summaries()
        if item.loaded
    }
    actual = {
        field.key
        for field in runtime_config.FIELDS
        if field.key.startswith("BILLING_CREDIT_CNY_RATE_")
    }
    # 清单是 import 期快照：只断言「当前已加载的驱动都在」，不比等齐全集，
    # 否则用例结果会取决于前面有没有人装过示例驱动。
    assert expected <= actual


def test_rate_validator() -> None:
    assert runtime_config._validate_rate("0.05") == "0.05"
    assert runtime_config._validate_rate("  ") == ""
    with pytest.raises(ValueError):
        runtime_config._validate_rate("abc")
    with pytest.raises(ValueError):
        runtime_config._validate_rate("0")
    with pytest.raises(ValueError):
        runtime_config._validate_rate("-1")


def test_rate_validator_rejects_non_finite_and_huge() -> None:
    for bad in ("Infinity", "-Infinity", "NaN", "1e30"):
        with pytest.raises(ValueError):
            runtime_config._validate_rate(bad)


def test_rate_validator_normalizes_to_plain_decimal() -> None:
    assert runtime_config._validate_rate("0.0500") == "0.05"
    text = runtime_config._validate_rate("1E-3")
    assert "E" not in text and "e" not in text
    assert Decimal(text) == Decimal("0.001")
    assert runtime_config._validate_rate("1000") == "1000"