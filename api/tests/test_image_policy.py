"""R12-03 / R12-04：驱动配置「自描述」的机械守卫。

上两轮的教训是：加一道守卫会改变写入顺序（refresh），从配置推导会引入
聚合口径（全局注册表按字段名猜语义）。这里把「谁贡献预算」「谁在生产必填」
变成驱动自己声明的字段，并钉住声明缺失时的行为。
"""

from __future__ import annotations

import importlib
import pkgutil

import pytest

import infra.driver_config as dc
import modules.image.maintenance as maintenance
from infra.http import validate_public_url
from modules.image.maintenance import _stale_after_sec
from modules.image.pipeline import ImageAssetSettings, _validate_asset_url

# 驱动实际所在的包：`infra.<kind>.<name>` 的旧约定，加上自动载入的 `drivers/`。
# 为什么必须带上 drivers/：agnes 从 `infra/ai/agnes.py` 挪进了
# `modules/model_driver/drivers/agnes.py`，它仍然是「声明了 IMAGE 提交预算」的
# 驱动。漏了这个包，巡检就看不到它，`precheck_submit_budgets()` 会安静地少一项。
_DRIVER_PACKAGES = (
    "infra.ai",
    "infra.archive",
    "infra.storage",
    "modules.model_driver.drivers",
)


def _discover_driver_settings() -> None:
    """把各驱动包里的模块**全部** import 一遍，让 `DriverSettings` 注册表齐全。

    这段本来是 `infra.driver_config.discover_driver_settings()`，后来发现线上路径
    只需要「当前启用的驱动」（`_ensure_active_drivers_imported()`），全量扫包只有
    这里两个断言要用，就搬进测试了——src 里不留测试专用函数。

    **刻意不吞异常**：线上那版对单个模块失败只记 warning（缺个驱动不该让服务起不来），
    但测试里漏 import 一个模块 = 巡检范围悄悄变小，而「巡检看起来是绿的」正是要防的事。
    """
    for package_name in _DRIVER_PACKAGES:
        package = importlib.import_module(package_name)
        for info in pkgutil.iter_modules(package.__path__):
            if info.ispkg or info.name.startswith("_"):
                continue
            importlib.import_module(f"{package_name}.{info.name}")


def test_stale_threshold_ignores_unrelated_drivers() -> None:
    """与生图无关的驱动 timeout=3600 不许把阈值拖到 90 分钟（R12-03）。"""
    baseline = _stale_after_sec()
    assert baseline is not None

    class UnrelatedSettings(dc.DriverSettings):
        model_config = dc.driver_config("R12UNRELATED")
        timeout_sec: float = 3600.0

    assert _stale_after_sec() == baseline
    assert baseline < 600


def test_declared_budget_without_timeout_is_loud(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """配置坏了必须响亮地失败，不能 `except: continue` 悄悄退回 90 秒。

    用假类而不是真的 DriverSettings 子类：后者会在类定义时登记进全局
    `_REGISTRY`，把这条用例变成污染后面所有测试的定时炸弹。
    """
    class BadSettings:
        submit_budget_for = frozenset({"image"})

        def __init__(self) -> None:
            pass

    monkeypatch.setattr(dc, "registered_driver_settings", lambda: (BadSettings,))  # type: ignore[arg-type]
    with pytest.raises(RuntimeError, match="timeout_sec"):
        dc.registered_submit_budgets("image")


def test_submit_budget_uses_the_effective_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """提交预算按**生效值**算（env > DB > 默认），不是 `cls()` 一份环境变量配置。

    配置已经搬进数据库，发布收尾会清掉 `.env` 里那些键：只按 env/.env 判，
    清理之后「库里配好了」的超时值会被读成默认值 → 巡检阈值偏小 → 在途提交
    被当成死记录判掉（钱照花、任务判死）。
    """
    from infra import env_settings

    class FakeSettings:
        submit_budget_for = frozenset({"image"})

        def __init__(self, **overrides: str) -> None:
            self.timeout_sec = float(overrides.get("timeout_sec", "90"))

    monkeypatch.setattr(
        env_settings, "driver_overrides", lambda cls: {"timeout_sec": "1650"}
    )
    monkeypatch.setattr(dc, "registered_driver_settings", lambda: (FakeSettings,))  # type: ignore[arg-type]

    assert dc.registered_submit_budgets("image") == [1650.0]


def test_no_budget_returns_none_instead_of_guessing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """一条声明都没有时巡检跳过，而不是用猜出来的阈值判死在途任务。"""
    monkeypatch.setattr(maintenance, "registered_submit_budgets", lambda cap: [])
    assert _stale_after_sec() is None


def test_prod_requires_asset_allowlist(monkeypatch: pytest.MonkeyPatch) -> None:
    """生产环境不许依赖黑名单兜底（R12-04）。"""
    assert ImageAssetSettings.prod_required_fields == ("allowed_hosts",)
    monkeypatch.delenv("IMAGE_ASSET_ALLOWED_HOSTS", raising=False)

    with pytest.raises(RuntimeError, match="驱动配置缺失"):
        dc.ensure_prod_driver_settings("prod")
    assert dc.ensure_prod_driver_settings("test") is None, "非 prod 允许走兜底"

    monkeypatch.setenv("IMAGE_ASSET_ALLOWED_HOSTS", "cdn.example.com")
    # 入库下载（`sourceUrl`）那条链同样要求白名单：2026-11-15 补的，两个都得配
    monkeypatch.delenv("LIBRARY_INGEST_ALLOWED_HOSTS", raising=False)
    with pytest.raises(RuntimeError, match="LIBRARY_INGEST_ALLOWED_HOSTS|IngestDownloadSettings"):
        dc.ensure_prod_driver_settings("prod")

    monkeypatch.setenv("LIBRARY_INGEST_ALLOWED_HOSTS", "cdn.example.com")
    # 成片下载（去字幕成片那条链）同样要求白名单：2026-12-05 补的，三个都得配
    monkeypatch.delenv("TASK_ASSET_ALLOWED_HOSTS", raising=False)
    with pytest.raises(RuntimeError, match="TASK_ASSET_ALLOWED_HOSTS|TaskAssetSettings"):
        dc.ensure_prod_driver_settings("prod")

    monkeypatch.setenv("TASK_ASSET_ALLOWED_HOSTS", "cdn.example.com")
    assert dc.ensure_prod_driver_settings("prod") is None


def test_default_fallback_boundary_is_explicit() -> None:
    """把兜底的真实边界钉住：只挡非公网 IP 字面量，不解析 DNS。

    这不是「修好了 SSRF」的证明，恰恰相反——它提醒后来人生产必须配白名单，
    别把文件头注释当成实现。
    """
    for host in ("8.8.8.8", "attacker.example.com", "169-254-169-254.nip.io"):
        _validate_asset_url(f"http://{host}/x.png", frozenset())  # 放行
    with pytest.raises(ValueError, match="非公网 IP"):
        _validate_asset_url("http://169.254.169.254/latest/", frozenset())

@pytest.mark.parametrize(
    "url",
    [
        "http://2130706433/x.png",
        "http://0x7f000001/x.png",
        "http://0177.0.0.1/x.png",
        "http://127.1/x.png",
        "http://127.000.000.001/x.png",
        "http://[::1]/x.png",
    ],
)
def test_outbound_guard_policy_is_shared_by_the_image_chain(url: str) -> None:
    """成图链与通用出网校验必须是同一口径：同一个 URL，两边要么都拒要么都放行。

    这条链的校验曾经是 `infra.http.validate_public_url` 的一份抄写，而那份抄写
    **完全没有数值主机处理** —— `2130706433`、`0177.0.0.1` 这类按 inet_aton 语义
    就是回环的写法在这条链上全部放行，洞比被修的那处更大。收敛成一份实现后，
    用例把两边的口径钉在一起：以后谁再改，也得两边一起改。
    """
    with pytest.raises(ValueError, match="非公网 IP"):
        _validate_asset_url(url, frozenset())
    with pytest.raises(ValueError, match="非公网 IP"):
        validate_public_url(url)


def test_public_host_and_whitelist_still_pass_after_sharing_the_guard() -> None:
    """共用实现不能变成「一律拒」：公网 IP 字面量与白名单内的域名仍要放行。

    白名单命中与否是另一套判定（只认域名），收敛时不能顺手改掉。
    """
    _validate_asset_url("http://8.8.8.8/x.png", frozenset())
    _validate_asset_url("http://cdn.example.com/x.png", frozenset({"cdn.example.com"}))
    with pytest.raises(ValueError, match="白名单"):
        _validate_asset_url("http://evil.example.net/x.png", frozenset({"cdn.example.com"}))


def test_whitelist_supports_wildcard_subdomains_only() -> None:
    """`*.example.com` 只放行子域名：裸域、仿冒后缀、`*` 本身都不算命中。"""
    allowed = frozenset({"*.aitohumanize.com", "cdn.example.com"})
    validate_public_url("https://file3.aitohumanize.com/file/a.png", allowed_hosts=allowed)
    validate_public_url("https://file8.aitohumanize.com/file/a.png", allowed_hosts=allowed)
    validate_public_url("https://a.b.aitohumanize.com/file/a.png", allowed_hosts=allowed)
    validate_public_url("https://cdn.example.com/a.png", allowed_hosts=allowed)
    for url in (
        "https://aitohumanize.com/a.png",
        "https://evil-aitohumanize.com/a.png",
        "https://file3.aitohumanize.com.evil.com/a.png",
        "https://file3.notaitohumanize.com/a.png",
    ):
        with pytest.raises(ValueError, match="白名单"):
            validate_public_url(url, allowed_hosts=allowed)
    with pytest.raises(ValueError, match="白名单"):
        validate_public_url(
            "https://file3.aitohumanize.com/a.png",
            allowed_hosts=frozenset({"*"}),
        )

def test_discovery_makes_startup_checks_see_every_driver() -> None:
    """注册表只记「被 import 过」的子类，启动自检不能靠谁碰巧 import 了驱动（R13-05）。

    只加载 echo 的部署里 `AgnesSettings` 原本不在册，`ensure_prod_driver_settings()`
    扫不到它；`maintenance._stale_after_sec()` 靠函数内 import 兜住纯属巧合。
    """
    _discover_driver_settings()
    registered = {cls.__name__ for cls in dc.registered_driver_settings()}
    assert "AgnesSettings" in registered
    assert "ImageAssetSettings" in registered


def test_precheck_computes_every_declared_budget() -> None:
    """启动期预检必须能算出 IMAGE 预算，否则巡检阈值无解（R13-06）。"""
    _discover_driver_settings()
    assert dc.precheck_submit_budgets().get("image"), (
        "没有驱动声明 IMAGE 提交预算：巡检会直接跳过，且没人会发现"
    )


def test_precheck_is_loud_on_broken_declaration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """坏配置在启动期就炸，而不是每 300 秒被调度器吞掉一条日志（R13-06）。"""

    class BadSettings:
        submit_budget_for = frozenset({"image"})

        def __init__(self) -> None:
            pass

    monkeypatch.setattr(dc, "registered_driver_settings", lambda: (BadSettings,))  # type: ignore[arg-type]
    with pytest.raises(RuntimeError, match="timeout_sec"):
        dc.precheck_submit_budgets()
