"""口播转写缓存：复合键、只读成功、版本隔离与幂等 upsert。"""

from __future__ import annotations

import asyncio
import uuid

import pytest
from sqlalchemy import delete, func, select

from db.session import get_session_factory
from infra.asr.base import TranscriptSegment
from modules.mixcut import transcripts
from modules.mixcut.models import MixcutAssetTranscript

MODEL = "faster-whisper"
VERSION = "fw-test-v1"
LANG = "zh"


def _asset_id() -> str:
    return f"tr_{uuid.uuid4().hex[:12]}"


async def _wipe(asset_ids: list[str]) -> None:
    async with get_session_factory()() as session:
        await session.execute(
            delete(MixcutAssetTranscript).where(
                MixcutAssetTranscript.library_asset_id.in_(asset_ids)
            )
        )
        await session.commit()


def test_write_read_success_and_version_isolation() -> None:
    asset_id = _asset_id()

    async def run() -> None:
        async with get_session_factory()() as session:
            row = await transcripts.write_transcript(
                session,
                asset_id=asset_id,
                model=MODEL,
                model_version=VERSION,
                language=LANG,
                status="succeeded",
                text="你好。世界。",
                segments=(
                    {"start": 0.0, "end": 1.0, "text": "你好。"},
                    {"start": 1.0, "end": 2.0, "text": "世界。"},
                ),
            )
            assert row.computed_at is not None
            await session.commit()

            found = await transcripts.read_transcripts(
                session, [asset_id], VERSION, LANG, model=MODEL
            )
            assert set(found) == {asset_id}
            transcript = found[asset_id]
            assert transcript.text == "你好。世界。"
            assert transcript.segments[0] == TranscriptSegment(0.0, 1.0, "你好。")
            assert transcript.model == MODEL
            assert transcript.model_version == VERSION
            assert transcript.language == LANG

            assert (
                await transcripts.read_transcripts(
                    session, [asset_id], "another-version", LANG, model=MODEL
                )
                == {}
            )
            assert (
                await transcripts.read_transcripts(
                    session, [asset_id], VERSION, "en", model=MODEL
                )
                == {}
            )

    try:
        asyncio.run(run())
    finally:
        asyncio.run(_wipe([asset_id]))


def test_only_succeeded_is_readable() -> None:
    asset_ids = [_asset_id() for _ in range(3)]

    async def run() -> None:
        async with get_session_factory()() as session:
            for asset_id, status in zip(
                asset_ids, ("pending", "running", "failed"), strict=True
            ):
                await transcripts.write_transcript(
                    session,
                    asset_id=asset_id,
                    model=MODEL,
                    model_version=VERSION,
                    language=LANG,
                    status=status,
                    text="不应被读到",
                    error="失败" if status == "failed" else "",
                )
            await session.commit()

            assert (
                await transcripts.read_transcripts(
                    session, asset_ids, VERSION, LANG, model=MODEL
                )
                == {}
            )
            statuses = await transcripts.read_transcript_status(
                session, asset_ids, VERSION, LANG, model=MODEL
            )
            assert statuses == {
                asset_ids[0]: "pending",
                asset_ids[1]: "running",
                asset_ids[2]: "failed",
            }

    try:
        asyncio.run(run())
    finally:
        asyncio.run(_wipe(asset_ids))


def test_upsert_is_idempotent_and_composite_key_is_distinct() -> None:
    asset_id = _asset_id()

    async def run() -> None:
        async with get_session_factory()() as session:
            for text, status in (("第一版", "pending"), ("第二版", "succeeded")):
                await transcripts.write_transcript(
                    session,
                    asset_id=asset_id,
                    model=MODEL,
                    model_version=VERSION,
                    language=LANG,
                    status=status,
                    text=text,
                )
            await transcripts.write_transcript(
                session,
                asset_id=asset_id,
                model=MODEL,
                model_version="fw-test-v2",
                language=LANG,
                status="succeeded",
                text="另一个版本",
            )
            await session.commit()

            count = int(
                await session.scalar(
                    select(func.count()).select_from(MixcutAssetTranscript).where(
                        MixcutAssetTranscript.library_asset_id == asset_id
                    )
                )
                or 0
            )
            assert count == 2, "同一版本应 upsert 成一行，不同版本各一行"

            found = await transcripts.read_transcripts(
                session, [asset_id], VERSION, LANG, model=MODEL
            )
            assert found[asset_id].text == "第二版"

    try:
        asyncio.run(run())
    finally:
        asyncio.run(_wipe([asset_id]))

def test_voiceover_defaults_to_off_and_normalizes_legacy_values() -> None:
    from pydantic import ValidationError

    from modules.mixcut.frameworks import MixcutDedupe

    assert MixcutDedupe().voiceover == "off"
    assert MixcutDedupe(voiceover=True).voiceover == "standard"
    assert MixcutDedupe(voiceover=False).voiceover == "off"
    assert MixcutDedupe(voiceover=None).voiceover == "off"
    assert MixcutDedupe(voiceover="standard").voiceover == "standard"
    assert MixcutDedupe(voiceover="strict").voiceover == "strict"
    with pytest.raises(ValidationError):
        MixcutDedupe(voiceover="loose")
    with pytest.raises(ValidationError):
        MixcutDedupe(voiceover=1)


def test_legacy_json_normalizes_through_order_and_framework_configs() -> None:
    from modules.mixcut.frameworks import (
        MixcutOrderConfig,
        load_framework_config,
        load_order_config,
    )

    base = {
        "schemaVersion": 2,
        "segments": [{"key": "s1", "categoryId": "cat_front"}],
    }
    missing = MixcutOrderConfig.model_validate(base)
    assert missing.dedupe.voiceover == "off"

    legacy_true = MixcutOrderConfig.model_validate(
        {**base, "dedupe": {"voiceover": True}}
    )
    assert legacy_true.dedupe.voiceover == "standard"

    legacy_false = MixcutOrderConfig.model_validate(
        {**base, "dedupe": {"voiceover": False}}
    )
    assert legacy_false.dedupe.voiceover == "off"

    assert load_framework_config(
        {**base, "dedupe": {"voiceover": True}}
    ).dedupe.voiceover == "standard"
    assert load_order_config(base).dedupe.voiceover == "off"


def test_voiceover_enum_travels_through_as_order_and_as_framework_config() -> None:
    from modules.mixcut.frameworks import (
        MixcutDedupe,
        MixcutFrameworkConfig,
        MixcutOrderSegment,
        as_framework_config,
        as_order_config,
    )

    framework = MixcutFrameworkConfig(
        segments=[MixcutOrderSegment(key="s1", category_id="cat_front")],
        dedupe=MixcutDedupe(voiceover="strict"),
    )
    order = as_order_config(framework)
    assert order.dedupe.voiceover == "strict"
    assert as_framework_config(order).dedupe.voiceover == "strict"

    legacy = MixcutFrameworkConfig(
        segments=[MixcutOrderSegment(key="s1", category_id="cat_front")],
        dedupe=MixcutDedupe(voiceover=True),
    )
    assert as_order_config(legacy).dedupe.voiceover == "standard"
