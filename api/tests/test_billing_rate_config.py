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


def test_rate_field_keys_follow_credit_billing_drivers() -> None:
    from modules.model_driver.registry import credit_billing_drivers

    expected = {
        f"BILLING_CREDIT_CNY_RATE_{name.upper()}" for name in credit_billing_drivers()
    }
    actual = {
        field.key
        for field in runtime_config.FIELDS
        if field.key.startswith("BILLING_CREDIT_CNY_RATE_")
    }
    assert expected <= actual
    # 按金额计费 / 免费 / 本地占位的驱动不生成换算项：它们永远不读这个比例。
    loaded = {item.name for item in _driver_summaries() if item.loaded}
    for name in loaded - set(credit_billing_drivers()):
        assert f"BILLING_CREDIT_CNY_RATE_{name.upper()}" not in actual


def test_echo_is_not_in_rate_fields() -> None:
    """echo 是本地占位驱动，从不计费；给它摆换算项只会误导运维。"""
    keys = {field.key for field in runtime_config.FIELDS}
    assert "BILLING_CREDIT_CNY_RATE_ECHO" not in keys


def _driver_summaries():
    from modules.model_driver.registry import driver_summaries

    return driver_summaries()


def test_rate_field_key_matches_rates_rate_key() -> None:
    """比例项的键必须与 `infra.billing.rates` 读的键完全同形。

    构键来源只有 `rates.RATE_KEY_PREFIX` 一处；这条断言钉住「前缀 + 大写驱动名」
    这个组合方式 —— 改前缀、改大小写、改分隔都会红，而不是等运维页填了值却
    永远读不到。
    """
    from infra.billing.rates import RATE_KEY_PREFIX, rate_key
    from modules.model_driver.registry import driver_summaries

    rate_fields = [
        field
        for field in runtime_config.FIELDS
        if field.key.startswith(RATE_KEY_PREFIX)
    ]
    assert rate_fields, "至少一个已加载驱动应有比例项"
    for field in rate_fields:
        provider = field.key.removeprefix(RATE_KEY_PREFIX)
        assert rate_key(provider.lower()) == field.key, field.key

    # 真实驱动名与键的等价关系：`rate_key()` 组合出来的键必须真的在清单里。
    loaded = [item.name for item in driver_summaries() if item.loaded]
    field_keys = {field.key for field in rate_fields}
    assert any(rate_key(name) in field_keys for name in loaded)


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


def test_rate_validator_rejects_tiny_values() -> None:
    """下界挡住「合法但荒谬」的指数写法。

    `1e-1000000` 是正的有限十进制，能过「> 0」那道检查，但 `format(..., "f")`
    会把它展开成一百多万字符存进 `runtime_settings`，每个副本解密一遍。
    """
    for bad in ("1e-1000000", "1e-12", "0.0000000001"):
        with pytest.raises(ValueError):
            runtime_config._validate_rate(bad)
    # 下界本身仍然可写，且归一化后是普通定点短串。
    assert runtime_config._validate_rate("1e-9") == "0.000000001"


def test_rate_validator_rejects_absurd_precision() -> None:
    """归一化后长度仍有兜底：误粘贴一长串小数不该原样进库。"""
    with pytest.raises(ValueError):
        runtime_config._validate_rate("0.0000000010000000000000001")
    assert runtime_config._validate_rate("0.000000001") == "0.000000001"


def test_rate_validator_normalizes_to_plain_decimal() -> None:
    assert runtime_config._validate_rate("0.0500") == "0.05"
    text = runtime_config._validate_rate("1E-3")
    assert "E" not in text and "e" not in text
    assert Decimal(text) == Decimal("0.001")
    assert runtime_config._validate_rate("1000") == "1000"
