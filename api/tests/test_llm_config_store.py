"""LLM 写路径：密钥加密、环境变量只读、链剪枝、删除、改名与迁移。

这些测试钉死三件事：

- 配置写进 `runtime_settings`（密钥 `v1:` 密文），不写 `.env`；
- 进程环境变量提供的值不在页面改（写了也不生效，不能骗用户）；
- 改名 / 删除 / 剪链是一笔写入：键、模型前缀、链一起动或一起不动。
"""

from __future__ import annotations

import argparse
import json
import os
from collections.abc import Iterator, Mapping
from dataclasses import asdict
from pathlib import Path

import pytest
from sqlalchemy import delete as sa_delete
from sqlalchemy import select

from core.config import get_settings
from db.runtime_settings import RuntimeSetting
from db.session import get_session_factory
from infra.llm.providers import source as provider_source
from infra.runtime_settings.resolve import get_resolver, reset_resolver
from modules.llm_config import cli as llm_cli
from modules.llm_config import migration as llm_migration
from modules.llm_config.migration import (
    _rewrite_chain_for_migration,
    migrate_legacy_default,
    rename_provider,
)
from modules.llm_config.store import (
    ModelMapping,
    ProviderListOut,
    credentials_of,
    delete_provider,
    keys_of,
    list_providers,
    normalize_name,
    read_model_chain,
    save_model_chain,
    save_provider,
    secret_fingerprint,
)

ACTOR = "t"


# --------------------------------------------------------------------------- #
# 夹具：清库、隔离 LLM_* 环境、每例一份独立的 .env（迁移用例才读文件）
# --------------------------------------------------------------------------- #
async def _reset_rows() -> None:
    async with get_session_factory()() as session:
        await session.execute(sa_delete(RuntimeSetting))
        await session.commit()


async def _put_raw(key: str, value: str) -> None:
    """直接插一行明文配置（模拟历史残留键，例如 `_MODEL` / `_TIMEOUT_SEC`）。"""
    async with get_session_factory()() as session:
        session.add(
            RuntimeSetting(key=key, value=value, is_secret=False, updated_by="fixture")
        )
        await session.commit()


@pytest.fixture(autouse=True)
async def clean(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
    """每个用例：空库、空 LLM_* 环境、指向临时 `.env` 的文件路径。"""
    from infra.env_settings import clear_cache

    monkeypatch.setattr(get_settings(), "config_secret_key", "test-master-key")
    for key in list(os.environ):
        if key.startswith("LLM_"):
            monkeypatch.delenv(key, raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text("", encoding="utf-8")
    monkeypatch.setattr(provider_source, "_ENV_PATH", env_file)
    await _reset_rows()
    reset_resolver()
    clear_cache()
    yield
    await _reset_rows()
    reset_resolver()
    clear_cache()


def _values() -> Mapping[str, str]:
    return get_resolver().values()


async def _raw_row(key: str) -> RuntimeSetting | None:
    async with get_session_factory()() as session:
        return (
            await session.scalars(select(RuntimeSetting).where(RuntimeSetting.key == key))
        ).first()


async def save(
    name: str,
    *,
    base_url: str = "https://x.example/v1",
    api_key: str = "",
    models: tuple[ModelMapping, ...] = (),
):
    async with get_session_factory()() as session:
        return await save_provider(
            session,
            name,
            base_url=base_url,
            api_key=api_key,
            models=models,
            actor=ACTOR,
        )


async def remove(name: str) -> None:
    async with get_session_factory()() as session:
        await delete_provider(session, name, actor=ACTOR)


async def chain(models: list[str]) -> tuple[str, ...]:
    async with get_session_factory()() as session:
        return await save_model_chain(session, models, actor=ACTOR)




async def reload_snapshot() -> None:
    """直接插库的残留键要让页面立刻看见：重新拉一次快照。"""
    reset_resolver()
    await get_resolver().refresh(force=True)


def listed() -> ProviderListOut:
    return list_providers(_values())


# --------------------------------------------------------------------------- #
# 纯语法 / 命名
# --------------------------------------------------------------------------- #
def test_keys_of_按名字生成三个标准键() -> None:
    assert keys_of("minimax") == (
        "LLM_MINIMAX_BASE_URL",
        "LLM_MINIMAX_API_KEY",
        "LLM_MINIMAX_MODELS",
    )


def test_供应商名标准化为小写() -> None:
    assert normalize_name("  MiniMax  ") == "minimax"


@pytest.mark.parametrize("bad", ["", "1x", "a-b", "x" * 31])
def test_供应商名非法直接拒绝(bad: str) -> None:
    with pytest.raises(ValueError):
        normalize_name(bad)


# --------------------------------------------------------------------------- #
# 写入：加密、掩码、留空不改
# --------------------------------------------------------------------------- #
async def test_save_provider_encrypts_key() -> None:
    """密钥落库是 `v1:` 密文；页面只拿到掩码与指纹。"""
    await save(
        "primary",
        base_url="https://llm.example/v1",
        api_key="sk-123456",
        models=(ModelMapping("primary/a", "a"),),
    )
    provider = listed().providers[0]
    assert provider.api_key_configured is True
    assert provider.api_key_masked == "sk***56"
    assert provider.source == "database"

    raw = await _raw_row("LLM_PRIMARY_API_KEY")
    assert raw is not None
    assert raw.is_secret is True
    assert raw.value.startswith("v1:")
    assert "sk-123456" not in raw.value

    # 明文不进任何出参
    assert "sk-123456" not in json.dumps(asdict(provider))


async def test_保存后能列出两供应商且模型映射正确() -> None:
    await save(
        "minimax",
        base_url="https://api.minimaxi.com/v1",
        api_key="sk-minimax-secret",
        models=(ModelMapping("minimax/flash", "MiniMax-M3.1-Flash"),),
    )
    await save(
        "bailian",
        base_url="https://ws.cn-beijing.maas.aliyuncs.com/compatible-mode/v1",
        api_key="sk-bailian-secret",
        models=(ModelMapping("bailian/qwen", "qwen-plus"),),
    )

    result = listed()
    assert [p.name for p in result.providers] == ["bailian", "minimax"]
    by_name = {p.name: p for p in result.providers}
    assert by_name["minimax"].models[0].upstream == "MiniMax-M3.1-Flash"
    assert by_name["bailian"].models[0].upstream == "qwen-plus"


async def test_密钥留空表示不改() -> None:
    await save("x", base_url="https://x.example/v1", api_key="sk-original")
    out = await save("x", base_url="https://x2.example/v1", api_key="")
    assert credentials_of("x", _values())[1] == "sk-original"
    assert out.base_url == "https://x2.example/v1"


async def test_save_response_reports_the_effective_key_source(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """env 注入新密钥时，保存回执要显示生效值，而不是库里的旧指纹。"""
    await save("x", base_url="https://x.example/v1", api_key="file-key")
    monkeypatch.setenv("LLM_X_API_KEY", "env-key")
    out = await save("x", base_url="https://x.example/v1", api_key="")
    assert out.api_key_fingerprint == secret_fingerprint("env-key")


# --------------------------------------------------------------------------- #
# 删除
# --------------------------------------------------------------------------- #
async def test_delete_provider_removes_all_keys() -> None:
    await save(
        "primary",
        base_url="https://llm.example/v1",
        api_key="sk",
        models=(ModelMapping("primary/a", "a"),),
    )
    await remove("primary")
    assert listed().providers == ()


async def test_删除供应商只删自己的键() -> None:
    await save("a", base_url="https://a.example/v1", api_key="k-a")
    await save("b", base_url="https://b.example/v1", api_key="k-b")
    await remove("a")
    assert [p.name for p in listed().providers] == ["b"]
    assert credentials_of("b", _values())[1] == "k-b"


async def test_删除供应商会清掉全部供应商键并保留同前缀兄弟() -> None:
    await save(
        "alpha",
        base_url="https://alpha.example/v1",
        api_key="sk-alpha",
        models=(ModelMapping("alpha/flash", "F"),),
    )
    await save(
        "alpha_two",
        base_url="https://alpha-two.example/v1",
        api_key="sk-alpha-two",
        models=(ModelMapping("alpha_two/flash", "F"),),
    )
    await _put_raw("LLM_ALPHA_MODEL", "legacy-model")
    await _put_raw("LLM_ALPHA_TIMEOUT_SEC", "600")
    await reload_snapshot()

    await remove("alpha")

    for key in (
        "LLM_ALPHA_BASE_URL",
        "LLM_ALPHA_API_KEY",
        "LLM_ALPHA_MODELS",
        "LLM_ALPHA_MODEL",
        "LLM_ALPHA_TIMEOUT_SEC",
    ):
        assert await _raw_row(key) is None
    # 同前缀兄弟不能被误删。
    values = _values()
    assert values["LLM_ALPHA_TWO_BASE_URL"] == "https://alpha-two.example/v1"
    assert credentials_of("alpha_two", values)[1] == "sk-alpha-two"


async def test_同名重建不会继承旧供应商的密钥或超时() -> None:
    await save(
        "x",
        base_url="https://old.example/v1",
        api_key="sk-old",
        models=(ModelMapping("x/flash", "F"),),
    )
    await _put_raw("LLM_X_MODEL", "old-model")
    await _put_raw("LLM_X_TIMEOUT_SEC", "600")
    await remove("x")

    out = await save("x", base_url="https://new.example/v1", api_key="")
    values = _values()
    assert out.api_key_configured is False
    assert "LLM_X_API_KEY" not in values
    assert "LLM_X_MODEL" not in values
    assert "LLM_X_TIMEOUT_SEC" not in values


async def test_删除不存在的供应商是400() -> None:
    with pytest.raises(ValueError, match="不存在"):
        await remove("ghost")


# --------------------------------------------------------------------------- #
# 校验：模型 id / 网关 / 数量
# --------------------------------------------------------------------------- #
async def test_模型id必须带供应商前缀且不重复() -> None:
    with pytest.raises(ValueError, match="x/"):
        await save("x", api_key="k", models=(ModelMapping("qwen-plus", "qwen-plus"),))
    with pytest.raises(ValueError, match="重复"):
        await save(
            "x",
            api_key="k",
            models=(ModelMapping("x/a", "a1"), ModelMapping("x/a", "a2")),
        )


async def test_旧llm模型id不再兼容() -> None:
    with pytest.raises(ValueError, match="已停用"):
        await save(
            "minimax",
            base_url="https://api.minimaxi.com/v1",
            api_key="k",
            models=(ModelMapping("llm/flash", "MiniMax-M3.1-Flash"),),
        )
    with pytest.raises(ValueError, match="minimax/"):
        await save(
            "minimax",
            base_url="https://api.minimaxi.com/v1",
            models=(ModelMapping("other/flash", "x"),),
        )


async def test_网关地址拒绝内网与参数() -> None:
    for bad in ("notaurl", "http://127.0.0.1:8080", "https://x.example/v1?key=1"):
        with pytest.raises(ValueError):
            await save("x", base_url=bad, api_key="k")


async def test_一百个模型可保存且不被长度卡住() -> None:
    models = tuple(ModelMapping(f"x/m{i}", "u" * 80) for i in range(100))
    await save("x", api_key="k", models=models)
    assert len(listed().providers[0].models) == 100

    with pytest.raises(ValueError, match="最多"):
        await save("x", models=models + (ModelMapping("x/extra", "u"),))


# --------------------------------------------------------------------------- #
# 模型能力：默认文本；标了的要落盘并在读写两侧原样保留
# --------------------------------------------------------------------------- #
async def test_模型能力落库并原样读回() -> None:
    await save(
        "primary",
        api_key="k",
        models=(
            ModelMapping("primary/text", "t"),
            ModelMapping("primary/video", "v", ("text", "video")),
        ),
    )
    raw = await _raw_row("LLM_PRIMARY_MODELS")
    assert raw is not None
    assert json.loads(raw.value) == [
        {"id": "primary/text", "upstream": "t"},
        {"id": "primary/video", "upstream": "v", "capabilities": ["text", "video"]},
    ]
    by_id = {model.id: model for model in listed().providers[0].models}
    assert by_id["primary/text"].capabilities == ("text",)
    assert by_id["primary/video"].capabilities == ("text", "video")


async def test_默认文本能力落盘保持历史形状() -> None:
    """没标能力就写历史形状：保存一次不会因为补了默认值产生无意义 diff。"""
    await save("primary", api_key="k", models=(ModelMapping("primary/a", "a"),))
    raw = await _raw_row("LLM_PRIMARY_MODELS")
    assert raw is not None
    assert raw.value == '[{"id":"primary/a","upstream":"a"}]'


async def test_改名会保留模型能力() -> None:
    """改名顺手把视频能力抹成文本，分类任务会在改名后突然找不到视频模型。"""
    await save(
        "minimax",
        api_key="k",
        models=(ModelMapping("minimax/video", "v", ("text", "video")),),
    )

    async with get_session_factory()() as session:
        result = await rename_provider(session, "minimax", "minimax2", actor=ACTOR)

    assert result.provider.models[0].capabilities == ("text", "video")
    (provider,) = listed().providers
    assert (provider.models[0].id, provider.models[0].capabilities) == (
        "minimax2/video",
        ("text", "video"),
    )


async def test_思考开关落库读回并随改名保留() -> None:
    """模型级思考开关：默认开启不写字段，关闭时落盘并在读回/改名后保持。"""
    await save(
        "minimax",
        api_key="k",
        models=(
            ModelMapping("minimax/fast", "qwen3.7-flash", thinking=False),
            ModelMapping("minimax/pro", "qwen3.8-pro"),
        ),
    )
    raw = await _raw_row("LLM_MINIMAX_MODELS")
    assert raw is not None
    assert json.loads(raw.value) == [
        {"id": "minimax/fast", "upstream": "qwen3.7-flash", "thinking": False},
        {"id": "minimax/pro", "upstream": "qwen3.8-pro"},
    ]
    by_id = {model.id: model for model in listed().providers[0].models}
    assert by_id["minimax/fast"].thinking is False
    assert by_id["minimax/pro"].thinking is True

    async with get_session_factory()() as session:
        result = await rename_provider(session, "minimax", "minimax2", actor=ACTOR)
    assert result.provider.models[0].thinking is False
    assert result.provider.models[1].thinking is True


async def test_私网网关需要LLM_ALLOWED_HOSTS(monkeypatch: pytest.MonkeyPatch) -> None:
    from infra.env_settings import clear_cache

    with pytest.raises(ValueError, match="LLM_ALLOWED_HOSTS"):
        await save("local", base_url="http://127.0.0.1:11434/v1", api_key="k")

    monkeypatch.setenv("LLM_ALLOWED_HOSTS", "127.0.0.1")
    clear_cache()
    await save("local", base_url="http://127.0.0.1:11434/v1", api_key="k")
    assert listed().providers[0].base_url == "http://127.0.0.1:11434/v1"

    # 白名单是额外放行，不是替换公网校验：未登记的其他私网仍拒
    with pytest.raises(ValueError, match="LLM_ALLOWED_HOSTS"):
        await save("other", base_url="http://10.0.0.5:8000/v1", api_key="k")

    # 公网主机不受白名单影响
    await save("public", base_url="https://api.example.com/v1", api_key="k")


# --------------------------------------------------------------------------- #
# 环境变量只读
# --------------------------------------------------------------------------- #
async def test_env_provided_base_url_cannot_be_saved(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LLM_PRIMARY_BASE_URL", "https://env")
    with pytest.raises(ValueError, match="环境变量"):
        await save(
            "primary",
            base_url="https://db",
            models=(ModelMapping("primary/a", "a"),),
        )


async def test_进程环境变量提供的密钥不能在页面删(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await save("x", api_key="k")
    monkeypatch.setenv("LLM_X_API_KEY", "from-env")
    with pytest.raises(ValueError, match="环境变量"):
        await remove("x")


async def test_环境变量提供的供应商也能列出(monkeypatch: pytest.MonkeyPatch) -> None:
    """容器部署常把 LLM_* 注入环境；页面不能只扫数据库（2026-11-27 审查）。"""
    monkeypatch.setenv("LLM_ENVONLY_BASE_URL", "https://env-only.example/v1")
    monkeypatch.setenv("LLM_ENVONLY_API_KEY", "sk-env-only")
    monkeypatch.setenv(
        "LLM_ENVONLY_MODELS", '[{"id":"envonly/flash","upstream":"EnvOnly"}]'
    )
    by_name = {provider.name: provider for provider in listed().providers}
    assert set(by_name) == {"envonly"}
    assert by_name["envonly"].source == "environment"
    assert by_name["envonly"].models == (ModelMapping("envonly/flash", "EnvOnly"),)


# --------------------------------------------------------------------------- #
# 模型链：保存、校验、剪枝
# --------------------------------------------------------------------------- #
async def test_默认模型完全由模型链决定() -> None:
    await save(
        "primary",
        base_url="https://api.example/v1",
        api_key="sk-real",
        models=(ModelMapping("primary/flash", "F"), ModelMapping("primary/pro", "P")),
    )
    await chain(["primary/pro", "primary/flash"])

    assert read_model_chain(_values()) == ("primary/pro", "primary/flash")
    # 运行时与页面同源：链从 resolver 快照读（见 test_llm_config_chain_owner）
    assert get_resolver().values()["LLM_MODEL_CHAIN"] == '["primary/pro","primary/flash"]'


async def test_保存或删除供应商会剪掉降级链里的失效模型() -> None:
    await save(
        "minimax",
        base_url="https://api.minimaxi.com/v1",
        api_key="k",
        models=(ModelMapping("minimax/flash", "F"), ModelMapping("minimax/pro", "P")),
    )
    await save(
        "bailian",
        base_url="https://bailian.example/v1",
        api_key="k",
        models=(ModelMapping("bailian/qwen", "Q"),),
    )
    await chain(["minimax/pro", "minimax/flash", "bailian/qwen"])

    # 从供应商里移除 minimax/pro → 链里对应项必须一起消失
    await save(
        "minimax",
        base_url="https://api.minimaxi.com/v1",
        models=(ModelMapping("minimax/flash", "F"),),
    )
    assert read_model_chain(_values()) == ("minimax/flash", "bailian/qwen")

    await remove("minimax")
    assert read_model_chain(_values()) == ("bailian/qwen",)


async def test_模型优先链的校验() -> None:
    await save("primary", api_key="k", models=(ModelMapping("primary/a", "A"),))
    with pytest.raises(ValueError, match="llm/default"):
        await chain(["llm/default"])
    with pytest.raises(ValueError, match="旧 llm/"):
        await chain(["llm/a"])
    with pytest.raises(ValueError, match="不在任何供应商"):
        await chain(["ghost/x"])
    with pytest.raises(ValueError, match="重复"):
        await chain(["primary/a", "primary/a"])
    with pytest.raises(ValueError, match="非空字符串"):
        await chain([""])


async def test_模型优先链被环境变量覆盖时拒绝页面保存(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LLM_MODEL_CHAIN", '["llm/a"]')
    with pytest.raises(ValueError, match="环境变量"):
        await chain([])


def test_migration_rejects_a_chain_over_the_runtime_limit() -> None:
    """迁移不能写出运行时不接受的链：说成功就要保证可用。"""
    from infra.llm.providers.source import MAX_CHAIN

    models = [ModelMapping(f"primary/m{i}", f"M{i}") for i in range(MAX_CHAIN + 1)]
    raw = json.dumps([model.id for model in models])
    with pytest.raises(ValueError, match="最多"):
        _rewrite_chain_for_migration(raw, "primary", models)


# --------------------------------------------------------------------------- #
# 坏配置：只影响自己
# --------------------------------------------------------------------------- #
async def test_坏模型列表只影响该供应商并返回configError() -> None:
    """一个供应商的坏键不能把整个配置页变成 500。"""
    await _put_raw("LLM_BAD_BASE_URL", "https://bad.example/v1")
    await _put_raw("LLM_BAD_MODELS", "not-json")
    await _put_raw("LLM_GOOD_BASE_URL", "https://good.example/v1")
    await _put_raw("LLM_GOOD_MODELS", '[{"id":"good/flash","upstream":"Flash"}]')
    await reload_snapshot()

    by_name = {provider.name: provider for provider in listed().providers}
    assert by_name["bad"].config_error.startswith("LLM_BAD_MODELS")
    assert by_name["bad"].models == ()
    assert by_name["good"].config_error == ""
    assert by_name["good"].models == (ModelMapping("good/flash", "Flash"),)


def test_坏模型列表运行时明确400(monkeypatch: pytest.MonkeyPatch) -> None:
    from core.exceptions import BadRequest
    from infra.llm.providers.openai_compatible import load_provider

    monkeypatch.setenv("LLM_BAD_BASE_URL", "https://bad.example/v1")
    monkeypatch.setenv("LLM_BAD_MODELS", "not-json")
    with pytest.raises(BadRequest, match="LLM_BAD_MODELS"):
        load_provider("bad")


def test_坏降级链不阻断供应商列表() -> None:
    from modules.llm_config.router import _providers_out

    out = _providers_out(ProviderListOut(()), {"LLM_MODEL_CHAIN": "not-json"})
    assert out.model_chain == []
    assert "不是合法 JSON" in out.model_chain_error


def test_供应商超时来自环境变量(monkeypatch: pytest.MonkeyPatch) -> None:
    """连通测试与正式调用共用 LLM_<NAME>_TIMEOUT_SEC，不再写死 30s。"""
    from infra.llm.providers.source import provider_config

    monkeypatch.setenv("LLM_X_BASE_URL", "https://x.example/v1")
    monkeypatch.setenv("LLM_X_TIMEOUT_SEC", "7.5")
    assert provider_config("x", {}).timeout_sec == 7.5

    monkeypatch.setenv("LLM_X_TIMEOUT_SEC", "not-a-number")
    with pytest.raises(ValueError, match="不是数字"):
        provider_config("x", {})


def test_timeout_has_an_upper_bound(monkeypatch: pytest.MonkeyPatch) -> None:
    """配置页不能存一个让单次调用挂一天的 timeout。"""
    from infra.llm.providers.source import provider_config

    monkeypatch.setenv("LLM_X_BASE_URL", "https://x.example/v1")
    monkeypatch.setenv("LLM_X_TIMEOUT_SEC", "86400")
    with pytest.raises(ValueError, match="不能超过"):
        provider_config("x", {})


# --------------------------------------------------------------------------- #
# 改名
# --------------------------------------------------------------------------- #
async def test_供应商改名会迁移键模型前缀和链() -> None:
    await save(
        "minimax",
        base_url="https://api.minimaxi.com/v1",
        api_key="k-minimax",
        models=(ModelMapping("minimax/flash", "F"), ModelMapping("minimax/pro", "P")),
    )
    await save(
        "bailian",
        base_url="https://bailian.example/v1",
        api_key="k-bailian",
        models=(ModelMapping("bailian/qwen", "Q"),),
    )
    await chain(["minimax/pro", "bailian/qwen"])

    async with get_session_factory()() as session:
        result = await rename_provider(session, "minimax", "minimax2", actor=ACTOR)

    assert result.provider.name == "minimax2"
    assert result.model_ids["minimax/flash"] == "minimax2/flash"
    assert read_model_chain(_values()) == ("minimax2/pro", "bailian/qwen")
    by_name = {provider.name: provider for provider in listed().providers}
    assert "minimax" not in by_name
    assert by_name["minimax2"].models[0].id == "minimax2/flash"
    assert credentials_of("minimax2", _values())[1] == "k-minimax"
    assert await _raw_row("LLM_MINIMAX_BASE_URL") is None
    assert await _raw_row("LLM_MINIMAX_API_KEY") is None
    # 新密钥仍是密文
    moved = await _raw_row("LLM_MINIMAX2_API_KEY")
    assert moved is not None and moved.is_secret is True and moved.value.startswith("v1:")


async def test_改名不会搬走同前缀兄弟供应商() -> None:
    await save(
        "alpha",
        base_url="https://alpha.example/v1",
        api_key="sk-alpha",
        models=(ModelMapping("alpha/flash", "F"),),
    )
    await save(
        "alpha_two",
        base_url="https://alpha-two.example/v1",
        api_key="sk-alpha-two",
        models=(ModelMapping("alpha_two/flash", "F"),),
    )
    await _put_raw("LLM_ALPHA_MODEL", "legacy-model")
    await _put_raw("LLM_ALPHA_TIMEOUT_SEC", "600")
    await reload_snapshot()

    async with get_session_factory()() as session:
        await rename_provider(session, "alpha", "beta", actor=ACTOR)

    values = _values()
    assert values["LLM_BETA_BASE_URL"] == "https://alpha.example/v1"
    assert values["LLM_BETA_TIMEOUT_SEC"] == "600"
    assert "LLM_BETA_MODEL" not in values  # 已废弃字段不带到新名字
    assert "LLM_ALPHA_MODEL" not in values
    assert "LLM_ALPHA_BASE_URL" not in values
    assert values["LLM_ALPHA_TWO_BASE_URL"] == "https://alpha-two.example/v1"
    assert credentials_of("alpha_two", values)[1] == "sk-alpha-two"
    assert {p.name for p in listed().providers} == {"alpha_two", "beta"}


async def test_改名到已存在的供应商名会拒绝() -> None:
    await save("a", base_url="https://a.example/v1", api_key="k-a")
    await save("b", base_url="https://b.example/v1", api_key="k-b")
    async with get_session_factory()() as session:
        with pytest.raises(ValueError, match="已存在"):
            await rename_provider(session, "a", "b", actor=ACTOR)
    # 两个都还在，且 b 的配置没被覆盖
    values = _values()
    assert values["LLM_A_BASE_URL"] == "https://a.example/v1"
    assert values["LLM_B_BASE_URL"] == "https://b.example/v1"


async def test_改名只由环境变量提供的供应商报环境变量错误(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """env-only 供应商页面里看得见，改名必须说「环境变量」，不能说「不存在」。"""
    monkeypatch.setenv("LLM_PRIMARY_BASE_URL", "https://env.example/v1")
    assert [provider.name for provider in listed().providers] == ["primary"]

    async with get_session_factory()() as session:
        with pytest.raises(ValueError, match="环境变量") as excinfo:
            await rename_provider(session, "primary", "primary2", actor=ACTOR)
    assert "不存在" not in str(excinfo.value)
    assert "LLM_PRIMARY_BASE_URL" in str(excinfo.value)


# --------------------------------------------------------------------------- #
# 模型单价：落盘、读回、改名保留；未配置不写字段
# --------------------------------------------------------------------------- #
async def test_模型单价落库并原样读回() -> None:
    await save(
        "primary",
        api_key="k",
        models=(
            ModelMapping("primary/priced", "p", ("text", "image"), 1.5, 4.5),
            ModelMapping("primary/plain", "q"),
        ),
    )
    raw = await _raw_row("LLM_PRIMARY_MODELS")
    assert raw is not None
    assert json.loads(raw.value) == [
        {
            "id": "primary/priced",
            "upstream": "p",
            "capabilities": ["text", "image"],
            "input_price_per_mtok": 1.5,
            "output_price_per_mtok": 4.5,
        },
        {"id": "primary/plain", "upstream": "q"},
    ]
    by_id = {model.id: model for model in listed().providers[0].models}
    assert by_id["primary/priced"].input_price_per_mtok == 1.5
    assert by_id["primary/priced"].output_price_per_mtok == 4.5
    assert by_id["primary/plain"].input_price_per_mtok is None
    assert by_id["primary/plain"].output_price_per_mtok is None


async def test_改名会保留模型单价() -> None:
    await save(
        "minimax",
        api_key="k",
        models=(ModelMapping("minimax/flash", "F", ("text", "image"), 1.0, 3.0),),
    )
    async with get_session_factory()() as session:
        result = await rename_provider(session, "minimax", "minimax2", actor=ACTOR)
    (model,) = result.provider.models
    assert model.id == "minimax2/flash"
    assert (model.input_price_per_mtok, model.output_price_per_mtok) == (1.0, 3.0)
    (provider,) = listed().providers
    assert (
        provider.models[0].input_price_per_mtok,
        provider.models[0].output_price_per_mtok,
    ) == (1.0, 3.0)


async def test_非法模型单价保存时报错() -> None:
    with pytest.raises(ValueError, match="不小于 0"):
        await save(
            "primary",
            api_key="k",
            models=(ModelMapping("primary/a", "a", ("text",), -1.0, None),),
        )


# --------------------------------------------------------------------------- #
# 旧 default 迁移（读 .env 文件 → 写库）
# --------------------------------------------------------------------------- #
async def _migrate(target: str = "primary"):
    async with get_session_factory()() as session:
        return await migrate_legacy_default(session, target)


async def test_迁移旧default到具名供应商() -> None:
    provider_source.env_path().write_text(
        "LLM_BASE_URL=https://old.example/v1\n"
        "LLM_API_KEY=sk-old-key\n"
        'LLM_MODELS=[{"id":"llm/flash","upstream":"F"},{"id":"llm/pro","upstream":"P"}]\n'
        'LLM_MODEL_CHAIN=["llm/pro"]\n',
        encoding="utf-8",
    )
    assert listed().providers == ()

    result = await _migrate("primary")

    assert result.provider.name == "primary"
    assert result.model_ids["llm/flash"] == "primary/flash"
    assert read_model_chain(_values()) == ("primary/pro",)
    values = _values()
    assert values["LLM_PRIMARY_BASE_URL"] == "https://old.example/v1"
    assert "primary/flash" in values["LLM_PRIMARY_MODELS"]
    assert credentials_of("primary", values)[1] == "sk-old-key"
    assert [p.name for p in listed().providers] == ["primary"]


async def test_迁移不写回env文件() -> None:
    """迁移只往库里写：`.env` 里的历史键原样留着，由 doctor 提示清理。"""
    content = (
        "LLM_BASE_URL=https://old.example/v1\n"
        "LLM_API_KEY=sk-old-key\n"
        'LLM_MODELS=[{"id":"llm/flash","upstream":"F"}]\n'
    )
    path = provider_source.env_path()
    path.write_text(content, encoding="utf-8")

    await _migrate("primary")

    assert path.read_text(encoding="utf-8") == content


async def test_迁移早期LLM_DEFAULT形状() -> None:
    provider_source.env_path().write_text(
        "LLM_DEFAULT_BASE_URL=https://old.example/v1\n"
        "LLM_DEFAULT_API_KEY=sk-old\n"
        'LLM_DEFAULT_MODELS=[{"id":"llm/x","upstream":"X"}]\n',
        encoding="utf-8",
    )
    result = await _migrate("primary")

    assert result.provider.models[0].id == "primary/x"
    assert read_model_chain(_values()) == ("primary/x",)
    assert credentials_of("primary", _values())[1] == "sk-old"


async def test_迁移只配LLM_MODEL的旧V1配置() -> None:
    provider_source.env_path().write_text(
        "LLM_BASE_URL=https://old.example/v1\nLLM_API_KEY=sk-old\nLLM_MODEL=qwen-plus\n",
        encoding="utf-8",
    )
    result = await _migrate("primary")

    assert result.provider.models[0].id == "primary/qwen-plus"
    assert result.provider.models[0].upstream == "qwen-plus"
    assert read_model_chain(_values()) == ("primary/qwen-plus",)
    # 单值 MODEL 只用于派生映射，迁移后不再写进新供应商（已废弃字段）。
    assert "LLM_PRIMARY_MODEL" not in _values()


async def test_迁移把旧default模型id按上游名派生() -> None:
    """真实生产形状：旧 LLM_MODELS 把 llm/default 当普通模型写进去。

    迁移不能拒绝，也不能留一个叫 primary/default 的模型；按上游名派生，
    并且不要把 llm/default 收窄成具体模型（它表示「走整条链」）。
    """
    provider_source.env_path().write_text(
        "LLM_BASE_URL=https://old.example/v1\n"
        "LLM_API_KEY=sk-old\n"
        'LLM_MODELS=[{"id":"llm/default","upstream":"MiniMax-M3.1-Flash"},'
        '{"id":"llm/minimax-m3","upstream":"MiniMax-M3"}]\n'
        "LLM_MODEL_CHAIN=[]\n",
        encoding="utf-8",
    )

    result = await _migrate("primary")

    assert [m.id for m in result.provider.models] == [
        "primary/minimax-m3.1-flash",
        "primary/minimax-m3",
    ]
    assert "llm/default" not in result.model_ids
    assert result.model_ids["llm/minimax-m3"] == "primary/minimax-m3"
    # 旧的空链 = 没设过默认档：取第一项，不留下空链。
    assert read_model_chain(_values()) == ("primary/minimax-m3.1-flash",)


async def test_旧default迁移不会把同前缀供应商判冲突() -> None:
    provider_source.env_path().write_text(
        "LLM_PRIMARY_BACKUP_BASE_URL=https://backup.example/v1\n"
        "LLM_PRIMARY_BACKUP_API_KEY=sk-backup\n"
        'LLM_PRIMARY_BACKUP_MODELS=[{"id":"primary_backup/flash","upstream":"F"}]\n'
        "LLM_BASE_URL=https://legacy.example/v1\n"
        "LLM_API_KEY=sk-legacy\n"
        'LLM_MODELS=[{"id":"llm/flash","upstream":"F"}]\n',
        encoding="utf-8",
    )
    # 先把兄弟供应商搬进库（它已经在库里，迁移不该把它判成“目标已存在”）
    async with get_session_factory()() as session:
        await save_provider(
            session,
            "primary_backup",
            base_url="https://backup.example/v1",
            api_key="sk-backup",
            models=(ModelMapping("primary_backup/flash", "F"),),
            actor=ACTOR,
        )

    await _migrate("primary")

    values = _values()
    assert values["LLM_PRIMARY_BASE_URL"] == "https://legacy.example/v1"
    assert values["LLM_PRIMARY_BACKUP_BASE_URL"] == "https://backup.example/v1"
    assert credentials_of("primary_backup", values)[1] == "sk-backup"
    assert {p.name for p in listed().providers} == {"primary", "primary_backup"}


async def test_迁移拒绝环境变量提供的旧键(monkeypatch: pytest.MonkeyPatch) -> None:
    provider_source.env_path().write_text(
        "LLM_BASE_URL=https://old.example/v1\nLLM_API_KEY=sk-old\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("LLM_API_KEY", "sk-from-env")
    with pytest.raises(ValueError, match="环境变量"):
        await _migrate("primary")


async def test_迁移没有旧配置时报错() -> None:
    with pytest.raises(ValueError, match="没有可迁移"):
        await _migrate("primary")


# --------------------------------------------------------------------------- #
# 迁移命令：运行期模型引用没同步上时必须非零退出
# --------------------------------------------------------------------------- #
def test_迁移遇到引用写入冲突时非零退出(monkeypatch: pytest.MonkeyPatch) -> None:
    """引用迁移与运行期键同一笔提交；冲突时整笔回滚，命令不能装作成功。"""
    from infra.runtime_settings.store import RuntimeConflict

    async def fake_migrate(session, target_name: str = "primary", *, actor: str = ""):
        raise RuntimeConflict("模型引用配置正在被其它会话保存，迁移未生效，请重试")

    monkeypatch.setattr(llm_migration, "migrate_legacy_default", fake_migrate)
    with pytest.raises(SystemExit) as excinfo:
        llm_cli.cmd_migrate_default(argparse.Namespace(name="primary"))

    assert "迁移失败" in str(excinfo.value)
