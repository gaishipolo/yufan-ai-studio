"""resolver：优先级、revision 刷新、驱动 Settings 覆盖。"""

from __future__ import annotations

import pytest

from core.config import get_settings
from db.runtime_settings import RuntimeSetting
from db.session import get_session_factory
from infra.runtime_settings.resolve import get_resolver, reset_resolver
from infra.runtime_settings.store import write


@pytest.fixture(autouse=True)
async def clean(monkeypatch: pytest.MonkeyPatch) -> None:
    from sqlalchemy import delete

    monkeypatch.setattr(get_settings(), "config_secret_key", "test-master-key")

    async def wipe() -> None:
        async with get_session_factory()() as session:
            await session.execute(delete(RuntimeSetting))
            await session.commit()

    await wipe()
    reset_resolver()
    yield
    reset_resolver()
    # 收尾也要清：留下按「测试主密钥」加密的行，后面任何一次用真实（空的）
    # 主密钥启动的应用都会在启动加载时炸掉——现场还看不出是这个用例留下的。
    await wipe()


async def test_env_beats_database_and_default(monkeypatch: pytest.MonkeyPatch) -> None:
    async with get_session_factory()() as session:
        await write(
            session,
            {"AGNES_BASE_URL": "https://db"},
            secret_keys=set(),
            actor="t",
        )
    resolver = get_resolver()
    await resolver.refresh(force=True)

    monkeypatch.setenv("AGNES_BASE_URL", "https://env")
    assert resolver.effective("AGNES_BASE_URL") == ("https://env", "environment")
    monkeypatch.delenv("AGNES_BASE_URL")
    assert resolver.effective("AGNES_BASE_URL") == ("https://db", "database")
    assert resolver.effective("MISSING_KEY", "x") == ("x", "default")


async def test_refresh_picks_up_new_revision() -> None:
    resolver = get_resolver()
    await resolver.refresh(force=True)
    assert resolver.effective("AGNES_BASE_URL", "")[0] == ""

    async with get_session_factory()() as session:
        await write(
            session, {"AGNES_BASE_URL": "https://new"}, secret_keys=set(), actor="t"
        )
    await resolver.refresh()
    assert resolver.values()["AGNES_BASE_URL"] == "https://new"


async def test_vendor_settings_takes_database_overrides(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """驱动 Settings 的构造参数来自数据库快照，环境变量仍然压过它。

    这是整条链路的落点：写进库里的值要真的进到 `GrsaiSettings(...)` 这类实例，
    而不只是躺在 resolver 里；反过来，容器注入的环境变量不能被库里的旧值盖住。
    """
    from pydantic_settings import BaseSettings, SettingsConfigDict

    from infra.env_settings import clear_cache, vendor_settings

    class DemoSettings(BaseSettings):
        model_config = SettingsConfigDict(env_prefix="AGNES_", extra="ignore")

        api_key: str = ""
        base_url: str = ""

    for key in ("AGNES_API_KEY", "AGNES_BASE_URL"):
        monkeypatch.delenv(key, raising=False)
    async with get_session_factory()() as session:
        await write(
            session,
            {"AGNES_BASE_URL": "https://db", "AGNES_API_KEY": "sk-db"},
            secret_keys={"AGNES_API_KEY"},
            actor="t",
        )
    resolver = get_resolver()
    await resolver.refresh(force=True)

    clear_cache()
    config = vendor_settings(DemoSettings, env_prefix="AGNES")()
    assert config.base_url == "https://db"
    assert config.api_key == "sk-db"  # 密钥解密后进实例

    monkeypatch.setenv("AGNES_BASE_URL", "https://env")
    clear_cache()
    assert vendor_settings(DemoSettings, env_prefix="AGNES")().base_url == "https://env"