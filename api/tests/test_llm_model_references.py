"""供应商改名 / 旧 default 迁移：`app_meta` 里的模型引用要跟着改。

随机改写与素材分类生产配置都存着一个平台模型 id（两处键都在
`core.model_references` 里）。改名只改键、模型前缀和降级链、不改这些引用时，
配置页看起来一切正常，下一次分类/改写才会撞上「模型不存在」——没人会把它和
几周前的那次改名联系起来。所以这里钉住三件事：

- 引用跟着改到新供应商前缀；
- 没自定义过的配置不会因为一次改名凭空多出一个键；
- 迁移失败时一个键都不动（不能留「随机改写改过去了、分类配置还是旧 id」）。
"""

from __future__ import annotations

import os
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import delete as sa_delete

from core.config import get_settings
from core.model_references import (
    CLASSIFICATION_SETTINGS_META_KEY,
    RANDOM_REWRITE_META_KEY,
)
from db.app_meta import AppMeta, AppMetaHistory, get_json, set_json
from db.runtime_settings import RuntimeSetting
from db.session import get_session_factory
from infra.llm.providers import source as provider_source
from infra.runtime_settings.resolve import get_resolver, reset_resolver
from infra.runtime_settings.store import RuntimeConflict
from modules.llm_config import migration
from modules.llm_config.migration import migrate_legacy_default, rename_provider
from modules.llm_config.store import ModelMapping, save_provider
from modules.mixcut.classification_config import DEFAULT_USER_PROMPT_TEMPLATE
from modules.mixcut.classification_settings import save_classification_settings

ACTOR = "t"
PROVIDER = "clsconf"
NEW_PROVIDER = "clsconf2"
VIDEO_MODEL = f"{PROVIDER}/vlm"
TEXT_MODEL = f"{PROVIDER}/text"
PROMPT = "工具流素材分类提示词"

_REFERENCE_KEYS = (RANDOM_REWRITE_META_KEY, CLASSIFICATION_SETTINGS_META_KEY)


# --------------------------------------------------------------------------- #
# 夹具：清掉运行期配置与两份引用；LLM_* 环境隔离，`.env` 指向临时文件
# --------------------------------------------------------------------------- #
async def _reset_rows() -> None:
    async with get_session_factory()() as session:
        await session.execute(sa_delete(RuntimeSetting))
        await session.execute(sa_delete(AppMeta).where(AppMeta.key.in_(_REFERENCE_KEYS)))
        await session.execute(
            sa_delete(AppMetaHistory).where(AppMetaHistory.key.in_(_REFERENCE_KEYS))
        )
        await session.commit()


@pytest.fixture(autouse=True)
async def clean(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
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


async def _save_provider(name: str = PROVIDER) -> None:
    async with get_session_factory()() as session:
        await save_provider(
            session,
            name,
            base_url="https://llm.example.com/v1",
            api_key="sk-test",
            models=(
                ModelMapping(f"{name}/vlm", "vlm", ("text", "video")),
                ModelMapping(f"{name}/text", "text-small"),
            ),
            actor=ACTOR,
        )


async def _save_classification(model: str) -> None:
    """走真实保存入口：引用就是生产配置页写进去的那份。"""
    async with get_session_factory()() as session:
        await save_classification_settings(
            session,
            model=model,
            system_prompt=PROMPT,
            user_prompt_template=DEFAULT_USER_PROMPT_TEMPLATE,
            temperature=0.3,
            max_tokens=512,
            timeout_sec=60,
            budget_sec=90,
            extra_params={"top_p": 0.9},
            actor=ACTOR,
        )


async def _set_reference(key: str, value: dict[str, Any]) -> None:
    async with get_session_factory()() as session:
        assert await set_json(session, key, value, actor=ACTOR, detail="测试写入")
        await session.commit()


async def _reference(key: str) -> Any:
    async with get_session_factory()() as session:
        return await get_json(session, key)


def _values() -> Mapping[str, str]:
    return get_resolver().values()


async def _rename(old: str = PROVIDER, new: str = NEW_PROVIDER):
    async with get_session_factory()() as session:
        return await rename_provider(session, old, new, actor=ACTOR)


# --------------------------------------------------------------------------- #
# 改名：引用跟着走
# --------------------------------------------------------------------------- #
async def test_改名后分类配置的模型id跟随() -> None:
    await _save_provider()
    await _save_classification(VIDEO_MODEL)

    result = await _rename()

    entry = await _reference(CLASSIFICATION_SETTINGS_META_KEY)
    assert entry["model"] == f"{NEW_PROVIDER}/vlm"
    # 只改模型引用：用户填的提示词与参数原样保留（迁移不是重新保存）
    assert entry["system_prompt"] == PROMPT
    assert (entry["temperature"], entry["max_tokens"]) == (0.3, 512)
    assert (entry["timeout_sec"], entry["budget_sec"]) == (60.0, 90.0)
    assert entry["extra_params"] == {"top_p": 0.9}
    assert result.model_references == {
        CLASSIFICATION_SETTINGS_META_KEY: f"{NEW_PROVIDER}/vlm"
    }
    assert f"LLM_{NEW_PROVIDER.upper()}_BASE_URL" in _values()


async def test_随机改写与分类配置在同一笔改名里一起迁移() -> None:
    await _save_provider()
    await _save_classification(VIDEO_MODEL)
    await _set_reference(
        RANDOM_REWRITE_META_KEY,
        {"model": VIDEO_MODEL, "system_prompt": "随机改写提示词", "max_tokens": 256},
    )

    result = await _rename()

    random_entry = await _reference(RANDOM_REWRITE_META_KEY)
    assert random_entry == {
        "model": f"{NEW_PROVIDER}/vlm",
        "system_prompt": "随机改写提示词",
        "max_tokens": 256,
    }
    assert (await _reference(CLASSIFICATION_SETTINGS_META_KEY))["model"] == (
        f"{NEW_PROVIDER}/vlm"
    )
    assert result.model_references == {
        RANDOM_REWRITE_META_KEY: f"{NEW_PROVIDER}/vlm",
        CLASSIFICATION_SETTINGS_META_KEY: f"{NEW_PROVIDER}/vlm",
    }


async def test_没自定义过的配置不会被改名写出一个键() -> None:
    """没有覆盖配置 = 没有键：改名不能顺手造一份「自定义」出来。"""
    await _save_provider()

    result = await _rename()

    assert await _reference(CLASSIFICATION_SETTINGS_META_KEY) is None
    assert await _reference(RANDOM_REWRITE_META_KEY) is None
    assert result.model_references == {}


async def test_别的供应商与整条链的引用不跟着改() -> None:
    await _save_provider()
    await _set_reference(
        CLASSIFICATION_SETTINGS_META_KEY,
        {"model": "other/vlm", "system_prompt": PROMPT},
    )
    await _set_reference(RANDOM_REWRITE_META_KEY, {"model": "llm/default"})

    result = await _rename()

    assert (await _reference(CLASSIFICATION_SETTINGS_META_KEY))["model"] == "other/vlm"
    # `llm/default` 是「走整条链」，不能被收窄成某个具体模型
    assert (await _reference(RANDOM_REWRITE_META_KEY))["model"] == "llm/default"
    assert result.model_references == {}


# --------------------------------------------------------------------------- #
# 迁移失败：一个键都不动
# --------------------------------------------------------------------------- #
async def test_引用迁移失败时改名一个键都不写(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """后半截 CAS 落败 → 前半截已经写进去的引用也必须撤回。

    半迁移比不迁移更难发现：改名失败还看得见，一半引用改了一半没改只能等到
    某次分类调用才炸。
    """
    await _save_provider()
    await _save_classification(VIDEO_MODEL)
    await _set_reference(RANDOM_REWRITE_META_KEY, {"model": VIDEO_MODEL})

    real_set_json = migration.set_json

    async def stale(*args: Any, **kwargs: Any) -> bool:
        if args[1] == CLASSIFICATION_SETTINGS_META_KEY:
            return False
        return await real_set_json(*args, **kwargs)

    monkeypatch.setattr(migration, "set_json", stale)

    with pytest.raises(RuntimeConflict):
        await _rename()

    # 运行期键一个都没动：改名根本没发生
    values = _values()
    assert f"LLM_{PROVIDER.upper()}_BASE_URL" in values
    assert f"LLM_{NEW_PROVIDER.upper()}_BASE_URL" not in values
    # 先写成功的随机改写也撤回了
    assert (await _reference(RANDOM_REWRITE_META_KEY))["model"] == VIDEO_MODEL
    assert (await _reference(CLASSIFICATION_SETTINGS_META_KEY))["model"] == VIDEO_MODEL


# --------------------------------------------------------------------------- #
# 旧 default 迁移走同一份引用规则
# --------------------------------------------------------------------------- #
async def test_旧default迁移同步分类配置的模型id() -> None:
    provider_source.env_path().write_text(
        "LLM_BASE_URL=https://old.example/v1\n"
        "LLM_API_KEY=sk-old\n"
        'LLM_MODELS=[{"id":"llm/vlm","upstream":"VLM"}]\n',
        encoding="utf-8",
    )
    await _set_reference(
        CLASSIFICATION_SETTINGS_META_KEY,
        {"model": "llm/vlm", "system_prompt": PROMPT},
    )

    async with get_session_factory()() as session:
        result = await migrate_legacy_default(session, "primary")

    entry = await _reference(CLASSIFICATION_SETTINGS_META_KEY)
    assert entry["model"] == "primary/vlm"
    assert entry["system_prompt"] == PROMPT
    assert result.model_references == {
        CLASSIFICATION_SETTINGS_META_KEY: "primary/vlm"
    }
