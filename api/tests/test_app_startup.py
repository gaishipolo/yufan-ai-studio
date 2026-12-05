"""启动期的配置加载：先后顺序与失败原因。

两条都是发布时会踩到的：

- **顺序**：resolver 先加载快照，生产守卫再按「生效值」断言。反过来（或漏了加载）
  时，库里配好的必填项会被判成缺失 —— 清理 `.env` 之后生产直接起不来；
- **失败原因**：`ConfigUnavailable` 把真实原因藏在 `__cause__` 里。只打印外层
  那句话，现场会去翻数据库连接，而真正要做的是 `app config gen-key` /
  `alembic upgrade head`。
"""

from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

from app import _load_runtime_config, create_app
from db.runtime_settings import RuntimeSetting
from db.session import get_session_factory
from infra.runtime_settings.resolve import ConfigUnavailable, get_resolver, reset_resolver


def test_resolver_is_loaded_before_the_prod_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    """守卫跑起来时快照必须已经加载过（`revision() > 0`）。

    真起一次 `create_app()` + `TestClient`：顺序是 lifespan 里的**代码顺序**，
    只有真跑一遍才能证明。守卫被打桩成「看一眼 resolver 再抛」，于是整个启动在
    守卫处就断了 —— 后面的启动恢复 / worker / 调度器一概不执行，用例很轻。
    """
    async def seed() -> None:
        async with get_session_factory()() as session:
            from infra.runtime_settings import store

            await store.write(
                session,
                {"IMAGE_ASSET_ALLOWED_HOSTS": "cos.example.com"},
                secret_keys=set(),
                actor="tester",
            )

    async def wipe() -> None:
        from sqlalchemy import delete

        async with get_session_factory()() as session:
            await session.execute(delete(RuntimeSetting))
            await session.commit()

    reset_resolver()
    asyncio.run(seed())
    try:
        seen: dict[str, object] = {}
        from infra import driver_config

        def _guard(app_env: str) -> None:
            seen["revision"] = get_resolver().revision()
            seen["values"] = dict(get_resolver().values())
            raise RuntimeError("停在守卫这里")

        monkeypatch.setattr(driver_config, "ensure_prod_driver_settings", _guard)

        with pytest.raises(RuntimeError, match="停在守卫这里"), TestClient(create_app()):
            pass  # pragma: no cover - 启动就断了
    finally:
        asyncio.run(wipe())
        reset_resolver()

    assert seen["revision"] and int(seen["revision"]) > 0, (
        "守卫看到的是空快照：resolver 必须在它之前 refresh，"
        "否则库里配好的必填项会被判成缺失"
    )
    assert "IMAGE_ASSET_ALLOWED_HOSTS" in seen["values"]


class _BrokenResolver:
    """复刻 `RuntimeSettingsResolver.refresh` 的包装方式（`from exc`）。"""

    def __init__(self, cause: BaseException) -> None:
        self._cause = cause

    async def refresh(self, *, force: bool = False) -> None:
        raise ConfigUnavailable("运行时配置暂不可用") from self._cause


def test_missing_master_key_points_at_gen_key() -> None:
    """缺主密钥要说「去跑 gen-key」，而不是「检查数据库连接」。

    这是滚动上线最容易踩的一步：新镜像先起、`CONFIG_SECRET_KEY` 还没注入。
    `ConfigUnavailable` 只说了「暂不可用」，真正的原因在 `__cause__` 里。
    """
    from infra.runtime_settings.crypto import SecretKeyMissing

    cause = SecretKeyMissing("未配置 CONFIG_SECRET_KEY，无法加解密密钥类配置")
    with pytest.raises(RuntimeError) as excinfo:
        asyncio.run(_load_runtime_config(_BrokenResolver(cause)))  # type: ignore[arg-type]

    message = str(excinfo.value)
    assert "CONFIG_SECRET_KEY" in message
    assert "app config gen-key" in message
    # 原始异常仍挂在链上（日志里要能看到完整 traceback）
    assert isinstance(excinfo.value.__cause__, ConfigUnavailable)


def test_missing_runtime_settings_table_points_at_alembic() -> None:
    """表没建 / 迁移没跑要说「去跑 alembic upgrade head」。

    开发环境会自动建表，所以这条只会在生产或「库还停在旧 schema」时出现，
    而那时最容易被误判成数据库连不上。
    """
    from sqlalchemy.exc import OperationalError

    cause = OperationalError(
        "SELECT ... FROM runtime_settings", {}, Exception("no such table: runtime_settings")
    )
    with pytest.raises(RuntimeError) as excinfo:
        asyncio.run(_load_runtime_config(_BrokenResolver(cause)))  # type: ignore[arg-type]

    message = str(excinfo.value)
    assert "alembic upgrade head" in message
    assert "runtime_settings" in message


def test_unknown_config_failure_names_the_exception_type() -> None:
    """其它原因至少要说清是哪种异常 —— 不然只剩一句「暂不可用」。"""
    with pytest.raises(RuntimeError) as excinfo:
        asyncio.run(
            _load_runtime_config(_BrokenResolver(ValueError("AGNES_API_KEY 解密失败")))  # type: ignore[arg-type]
        )

    message = str(excinfo.value)
    assert "ValueError" in message
    assert "AGNES_API_KEY" in message