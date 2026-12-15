"""口播去重 C1b：归一化/切句/窗口判重、池过滤与选材接入。"""

from __future__ import annotations

import asyncio
import uuid
from types import SimpleNamespace
from typing import Any

import pytest
from auth_support import admin_headers
from fastapi.testclient import TestClient
from library_support import insert_asset
from sqlalchemy import delete

from db.session import get_session_factory
from infra import get_queue
from infra.asr import AsrUnavailable, Transcript, TranscriptSegment, get_status
from modules.mixcut import transcripts
from modules.mixcut.models import MixcutAssetTranscript
from modules.mixcut.pools import PoolAsset, SegmentPool

API = "/api/v1"


# --------------------------------------------------------------------------- #
# 纯函数
# --------------------------------------------------------------------------- #


def _transcript(*texts: str) -> Transcript:
    return Transcript(
        text="".join(texts),
        segments=tuple(
            TranscriptSegment(float(index), float(index + 1), text)
            for index, text in enumerate(texts)
        ),
        language="zh",
        model="faster-whisper",
        model_version="v-test",
    )


def test_normalize_applies_t2s_nfkc_lower_and_punctuation() -> None:
    assert transcripts.normalize_sentence("今天天氣很好") == transcripts.normalize_sentence(
        "今天天气很好"
    )
    assert transcripts.normalize_sentence("ＡＢＣ １２３，你好！") == "abc123你好"
    assert transcripts.normalize_sentence("  --，，  ") == ""


def test_missing_opencc_raises_asr_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(_: str) -> str:
        raise AsrUnavailable("opencc 未安装")

    monkeypatch.setattr(transcripts, "_t2s", boom)
    with pytest.raises(AsrUnavailable):
        transcripts.normalize_sentence("今天天气很好")


def test_split_sentences_punctuation_min_and_hard_limit() -> None:
    units = transcripts.split_sentences(
        _transcript("今天天气很好。明天天气也不错！你好。", "今天天气很好，明天也不错；"),
        asset_id="a",
    )
    assert [unit.text for unit in units] == [
        "今天天气很好",
        "明天天气也不错",
        "今天天气很好",
    ]
    assert all(len(unit.norm) >= 6 for unit in units)

    long = "一二三四五六七八九十一二三四五六七八九十一二三四五六七八九十多出来"
    hard = transcripts.split_sentences(_transcript(long), asset_id="a")
    assert hard
    assert all(len(unit.norm) <= 30 for unit in hard)

    only_short = transcripts.split_sentences(_transcript("你好。你好呀。"), asset_id="a")
    assert only_short == []


def test_similarity_threshold_boundary() -> None:
    assert transcripts.voiceover_similarity(
        "abcdefghijklmnopqrst", "abcdefghijklmnopqXYZ"
    ) == pytest.approx(0.85)
    assert transcripts.voiceover_similarity(
        "abcdefghijklmnopqrstuvwxy", "abcdefghijklmnopqrstuVWXY"
    ) == pytest.approx(0.84)


def test_voiceover_conflict_scopes_and_windows() -> None:
    text = "今天我们一起去公园散步吧"
    norm = transcripts.normalize_sentence(text)
    unit_a = transcripts.SentenceUnit("a", 0, 1, text, norm)
    unit_b = transcripts.SentenceUnit("b", 0, 1, text, norm)
    unit_a2 = transcripts.SentenceUnit("a", 2, 3, text, norm)

    # 同一 cut 内同一 asset 自比跳过
    assert not transcripts.voiceover_conflict(
        transcripts.VoiceoverIndex((unit_a, unit_a2), ()), transcripts.VoiceoverIndex()
    )
    # 同一 cut 内跨素材判重
    assert transcripts.voiceover_conflict(
        transcripts.VoiceoverIndex((unit_a, unit_b), ()), transcripts.VoiceoverIndex()
    )
    # 跨 cut 复用同一 asset 仍比较
    assert transcripts.voiceover_conflict(
        transcripts.VoiceoverIndex((unit_a,), ()),
        transcripts.VoiceoverIndex((unit_a,), ()),
    )
    # 2 句窗口单独命中（即使单句单元为空）
    assert transcripts.voiceover_conflict(
        transcripts.VoiceoverIndex((), (unit_a,)),
        transcripts.VoiceoverIndex((), (unit_a,)),
    )


def test_build_voiceover_index_adds_two_sentence_windows() -> None:
    index = transcripts.build_voiceover_index(
        {"a": _transcript("今天天气很好。", "明天天气也不错。", "后天也可以。")}
    )
    assert len(index.units) == 2
    assert len(index.windows) == 1
    assert index.windows[0].norm == (
        index.units[0].norm + index.units[1].norm
    )


def test_filter_keeps_no_audio_and_excludes_unready() -> None:
    def asset(asset_id: str, has_audio: bool) -> PoolAsset:
        ref = SimpleNamespace(
            duration_ms=1000, name=asset_id, width=64, height=64, has_audio=has_audio
        )
        return PoolAsset(asset_id, f"ref-{asset_id}", ref)

    pools = {
        "s1": SegmentPool(
            "s1",
            "cat",
            (
                asset("noaudio", False),
                asset("ok", True),
                asset("failed", True),
                asset("pending", True),
                asset("missing", True),
            ),
        )
    }
    result = transcripts.filter_voiceover_pools(
        pools,
        transcripts={"ok": _transcript("今天天气很好。")},
        statuses={"ok": "succeeded", "failed": "failed", "pending": "pending"},
    )
    kept = [item.library_asset_id for item in result.pools["s1"].assets]
    assert kept == ["noaudio", "ok"]
    assert result.no_audio == 1
    assert result.pending == 1
    assert result.running == 0
    assert result.failed == 1
    assert result.missing == 1
    assert "待转写 2 条" in result.reason
    assert "转写失败 1 条" in result.reason


# --------------------------------------------------------------------------- #
# API 选材
# --------------------------------------------------------------------------- #


def _suffix() -> str:
    return uuid.uuid4().hex[:8]


def _product(client: TestClient, headers: dict[str, str]) -> str:
    response = client.post(
        f"{API}/mixcut/products",
        json={"name": f"口播产品-{_suffix()}", "sortOrder": 0},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return str(response.json()["data"]["id"])


def _asset(*, has_audio: bool = True) -> str:
    return insert_asset(
        name=f"voice-{_suffix()}.mp4",
        kind="video",
        mime_type="video/mp4",
        owner_id="u_001",
        state="active",
        visibility="personal",
        size_bytes=1024,
        duration=10.0,
        width=64,
        height=64,
        has_audio=has_audio,
    )


def _add(
    client: TestClient,
    headers: dict[str, str],
    product: str,
    asset_ids: list[str],
    *,
    category: str = "cat_front",
) -> None:
    response = client.post(
        f"{API}/mixcut/assets",
        json={
            "libraryAssetIds": asset_ids,
            "categoryId": category,
            "productId": product,
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text


def _segment(key: str, category: str = "cat_front") -> dict[str, Any]:
    return {
        "key": key,
        "categoryId": category,
        "tagIds": [],
        "folderIds": [],
        "includeAssetIds": [],
        "excludeAssetIds": [],
    }


def _config(
    *,
    voiceover: str | bool = "standard",
    overlap: str = "none",
    segments: list[dict[str, Any]] | None = None,
    cap: int = 1,
) -> dict[str, Any]:
    return {
        "segments": segments or [_segment("s1")],
        "limits": {"assetMaxUsesPerOrder": cap},
        "dedupe": {"overlap": overlap, "visual": False, "voiceover": voiceover},
    }


def _body(
    product: str,
    *,
    voiceover: str | bool = "standard",
    overlap: str = "none",
    segments: list[dict[str, Any]] | None = None,
    cap: int = 1,
    cut_count: int = 1,
    preview_seed: str = "voice-seed",
    submit: bool = False,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "productId": product,
        "config": _config(
            voiceover=voiceover, overlap=overlap, segments=segments, cap=cap
        ),
        "cutCount": cut_count,
        "previewSeed": preview_seed,
    }
    if submit:
        body["submit"] = True
    return body


def _asr_version() -> tuple[str, str]:
    status = get_status()
    return status.model_version, status.language


async def _write_success(asset_id: str, text: str) -> None:
    version, language = _asr_version()
    async with get_session_factory()() as session:
        await transcripts.write_transcript(
            session,
            asset_id=asset_id,
            model_version=version,
            language=language,
            status="succeeded",
            text=text,
            segments=(TranscriptSegment(0.0, 1.0, text),),
        )
        await session.commit()


def _create(client: TestClient, headers: dict[str, str], body: dict[str, Any]):
    return client.post(f"{API}/mixcut/orders", json=body, headers=headers)


def test_same_asset_reuse_is_blocked_by_voiceover(client: TestClient) -> None:
    headers = admin_headers(client)
    product = _product(client, headers)
    asset_id = _asset()
    _add(client, headers, product, [asset_id])
    asyncio.run(_write_success(asset_id, "今天天气很好我们一起去公园散步吧"))

    response = _create(
        client,
        headers,
        _body(product, cut_count=2, cap=2),
    )

    assert response.status_code == 409, response.text
    details = response.json()["details"]
    assert details["maxCuts"] == 1
    assert "口播去重" in details["reason"]


def test_same_cut_cross_asset_voiceover_conflict(client: TestClient) -> None:
    headers = admin_headers(client)
    product = _product(client, headers)
    a, b = _asset(), _asset()
    _add(client, headers, product, [a, b])
    for asset_id in (a, b):
        asyncio.run(_write_success(asset_id, "今天我们一起去公园散步吧"))

    response = _create(
        client,
        headers,
        _body(product, segments=[_segment("s1"), _segment("s2")], cap=1),
    )

    assert response.status_code == 409, response.text
    assert "口播去重" in response.json()["details"]["reason"]


def test_strict_mode_blocks_pair_that_standard_allows(client: TestClient) -> None:
    """相似度正好 0.80：standard 放行，strict 判冲突。"""
    headers = admin_headers(client)
    product = _product(client, headers)
    a, b = _asset(), _asset()
    _add(client, headers, product, [a, b])
    asyncio.run(_write_success(a, "abcdefghijklmnopqrst"))
    asyncio.run(_write_success(b, "abcdefghijklmnopwxyz"))
    segments = [_segment("s1"), _segment("s2")]

    standard = _create(
        client, headers, _body(product, voiceover="standard", segments=segments)
    )
    assert standard.status_code == 201, standard.text

    strict = _create(
        client, headers, _body(product, voiceover="strict", segments=segments)
    )
    assert strict.status_code == 409, strict.text
    assert "口播去重" in strict.json()["details"]["reason"]


def test_legacy_bool_voiceover_input_maps_to_standard(client: TestClient) -> None:
    headers = admin_headers(client)
    product = _product(client, headers)
    asset_id = _asset()
    _add(client, headers, product, [asset_id])
    asyncio.run(_write_success(asset_id, "今天天气很好我们一起去公园散步吧"))

    legacy_true = client.post(
        f"{API}/mixcut/orders/estimate",
        json=_body(product, voiceover=True),
        headers=headers,
    )
    assert legacy_true.status_code == 200, legacy_true.text
    assert legacy_true.json()["data"]["voiceover"]["enabled"] is True

    created = _create(client, headers, _body(product, voiceover=True))
    assert created.status_code == 201, created.text
    assert len(created.json()["data"]["cuts"]) == 1

    legacy_false = client.post(
        f"{API}/mixcut/orders/estimate",
        json=_body(product, voiceover=False),
        headers=headers,
    )
    assert legacy_false.status_code == 200, legacy_false.text
    assert legacy_false.json()["data"]["voiceover"] is None


def test_no_audio_is_allowed_and_not_judged(client: TestClient) -> None:
    headers = admin_headers(client)
    product = _product(client, headers)
    asset_id = _asset(has_audio=False)
    _add(client, headers, product, [asset_id])

    response = _create(client, headers, _body(product))

    assert response.status_code == 201, response.text
    assert len(response.json()["data"]["cuts"]) == 1


def test_missing_transcript_fails_closed_with_reason(client: TestClient) -> None:
    headers = admin_headers(client)
    product = _product(client, headers)
    asset_id = _asset()
    _add(client, headers, product, [asset_id])

    response = _create(client, headers, _body(product))

    assert response.status_code == 409, response.text
    assert "待转写" in response.json()["details"]["reason"]


@pytest.mark.parametrize("voiceover", ["off", False])
def test_voiceover_off_does_not_query_transcripts(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, voiceover: str | bool
) -> None:
    headers = admin_headers(client)
    product = _product(client, headers)
    asset_id = _asset()
    _add(client, headers, product, [asset_id])

    def boom(*_: object, **__: object) -> None:
        raise AssertionError("voiceover=off 不应查转写")

    monkeypatch.setattr(transcripts, "read_transcript_status", boom)
    monkeypatch.setattr(transcripts, "read_transcripts", boom)

    response = _create(client, headers, _body(product, voiceover=voiceover))
    estimate = client.post(
        f"{API}/mixcut/orders/estimate",
        json=_body(product, voiceover=voiceover),
        headers=headers,
    )

    assert response.status_code == 201, response.text
    assert estimate.status_code == 200, estimate.text
    assert estimate.json()["data"]["voiceover"] is None


def test_combo_and_voiceover_share_attempts_and_reason_mentions_both(
    client: TestClient,
) -> None:
    """同一素材的第二个 cut：组合唯一与口播判重都用尽 20 次重试，原因要同时说清。"""
    headers = admin_headers(client)
    product = _product(client, headers)
    asset_id = _asset()
    _add(client, headers, product, [asset_id])
    asyncio.run(_write_success(asset_id, "今天天气很好我们一起去公园散步吧"))

    response = _create(
        client,
        headers,
        _body(product, overlap="strongest", cut_count=2, cap=2),
    )

    assert response.status_code == 409, response.text
    reason = response.json()["details"]["reason"]
    # 旧 overlap 已退役：改为「组合唯一 + 口播去重」共同生效。
    assert "组合" in reason
    assert "口播去重" in reason


def test_estimate_reads_cache_without_enqueue_and_reports_voiceover(
    client: TestClient,
) -> None:
    headers = admin_headers(client)
    product = _product(client, headers)
    asset_id = _asset()
    _add(client, headers, product, [asset_id])
    asyncio.run(_write_success(asset_id, "今天天气很好我们一起去公园散步吧"))

    async def size() -> int:
        return await get_queue().size()

    before = asyncio.run(size())
    response = client.post(
        f"{API}/mixcut/orders/estimate",
        json=_body(product, cut_count=2, cap=2),
        headers=headers,
    )
    after = asyncio.run(size())

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["maxCuts"] == 1
    assert data["voiceover"]["enabled"] is True
    assert data["voiceover"]["succeeded"] == 1
    assert data["voiceover"]["pending"] == 0
    assert after == before, "estimate 不得入队"


def test_estimate_missing_transcript_reports_pending_and_zero(
    client: TestClient,
) -> None:
    headers = admin_headers(client)
    product = _product(client, headers)
    asset_id = _asset()
    _add(client, headers, product, [asset_id])

    response = client.post(
        f"{API}/mixcut/orders/estimate",
        json=_body(product),
        headers=headers,
    )

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["maxCuts"] == 0
    assert data["voiceover"]["pending"] == 1
    assert data["shortages"][0]["reason"] and "待转写" in data["shortages"][0]["reason"]

def _mark_pending_review(client: TestClient, order_id: str, cut_ids: list[str]) -> None:
    from modules.mixcut.models import MixcutCut, MixcutOrder

    async def run() -> None:
        async with get_session_factory()() as session:
            for cut_id in cut_ids:
                cut = await session.get(MixcutCut, cut_id)
                assert cut is not None
                cut.status = "pending_review"
            order = await session.get(MixcutOrder, order_id)
            assert order is not None
            order.status = "pending_review"
            await session.commit()

    asyncio.run(run())


def test_remake_fails_closed_when_prior_transcript_is_missing(
    client: TestClient,
) -> None:
    headers = admin_headers(client)
    product = _product(client, headers)
    a, b = _asset(), _asset()
    _add(client, headers, product, [a, b])
    asyncio.run(_write_success(a, "今天天气很好我们一起去公园散步吧"))
    asyncio.run(_write_success(b, "明天我们去山上露营看日出吧"))
    created = _create(
        client,
        headers,
        _body(product, cut_count=2, cap=1),
    )
    assert created.status_code == 201, created.text
    order = created.json()["data"]
    cut_ids = [cut["id"] for cut in order["cuts"]]
    other_asset = order["cuts"][1]["picks"][0]["assetId"]
    _mark_pending_review(client, order["id"], cut_ids)

    version, language = _asr_version()

    async def drop_transcript() -> None:
        async with get_session_factory()() as session:
            await session.execute(
                delete(MixcutAssetTranscript).where(
                    MixcutAssetTranscript.library_asset_id == other_asset,
                    MixcutAssetTranscript.model_version == version,
                    MixcutAssetTranscript.language == language,
                )
            )
            await session.commit()

    asyncio.run(drop_transcript())

    remade = client.post(
        f"{API}/mixcut/cuts/{cut_ids[0]}/review",
        json={"decision": "reject", "reason": "换一条", "onReject": "remake"},
        headers=headers,
    )

    assert remade.status_code == 409, remade.text
    reason = remade.json()["details"]["reason"]
    assert "prior" in reason
    assert "口播" in reason


def test_retry_does_not_reselect_or_read_transcripts(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = admin_headers(client)
    product = _product(client, headers)
    asset_id = _asset()
    _add(client, headers, product, [asset_id])
    asyncio.run(_write_success(asset_id, "今天天气很好我们一起去公园散步吧"))
    created = _create(
        client,
        headers,
        _body(product, submit=True),
    )
    assert created.status_code == 201, created.text
    order = created.json()["data"]
    cut = order["cuts"][0]
    before = cut["picks"]

    async def mark_failed() -> None:
        from modules.mixcut.models import MixcutCut

        async with get_session_factory()() as session:
            current = await session.get(MixcutCut, cut["id"])
            assert current is not None
            current.status = "failed"
            await session.commit()

    asyncio.run(mark_failed())

    def boom(*_: object, **__: object) -> None:
        raise AssertionError("retry 不应读取转写")

    monkeypatch.setattr(transcripts, "read_transcripts", boom)
    retried = client.post(f"{API}/mixcut/cuts/{cut['id']}/retry", headers=headers)

    assert retried.status_code == 200, retried.text
    assert retried.json()["data"]["cuts"][0]["picks"] == before


def test_conflict_uses_the_085_boundary_for_units_and_windows() -> None:
    at_85 = transcripts.SentenceUnit(
        "a", 0, 1, "", "abcdefghijklmnopqrst"
    )
    other_85 = transcripts.SentenceUnit(
        "b", 0, 1, "", "abcdefghijklmnopqXYZ"
    )
    below_85 = transcripts.SentenceUnit(
        "b", 0, 1, "", "abcdefghijklmnopqrstuVWXY"
    )
    long_base = transcripts.SentenceUnit(
        "a", 0, 1, "", "abcdefghijklmnopqrstuvwxy"
    )

    assert transcripts.voiceover_conflict(
        transcripts.VoiceoverIndex((at_85,), ()),
        transcripts.VoiceoverIndex((other_85,), ()),
    )
    assert not transcripts.voiceover_conflict(
        transcripts.VoiceoverIndex((long_base,), ()),
        transcripts.VoiceoverIndex((below_85,), ()),
    )
    # 2 句窗口同样按 0.85 判断（单句 unit 留空，只测窗口）
    assert transcripts.voiceover_conflict(
        transcripts.VoiceoverIndex((), (at_85,)),
        transcripts.VoiceoverIndex((), (other_85,)),
    )


def test_two_sentence_window_can_rescue_below_threshold_units() -> None:
    unit_new = transcripts.SentenceUnit(
        "new", 0, 1, "", "abcdefghijklmnopqrstuvwxy"
    )
    unit_prior = transcripts.SentenceUnit(
        "prior", 0, 1, "", "abcdefghijklmnopqrstuVWXY"
    )
    window_new = transcripts.SentenceUnit(
        "new", 0, 2, "", "abcdefghijklmnopqrst"
    )
    window_prior = transcripts.SentenceUnit(
        "prior", 0, 2, "", "abcdefghijklmnopqXYZ"
    )

    assert not transcripts.voiceover_conflict(
        transcripts.VoiceoverIndex((unit_new,), ()),
        transcripts.VoiceoverIndex((unit_prior,), ()),
    )
    assert transcripts.voiceover_conflict(
        transcripts.VoiceoverIndex((unit_new,), (window_new,)),
        transcripts.VoiceoverIndex((unit_prior,), (window_prior,)),
    )


# --------------------------------------------------------------------------- #
# 三档 policy（standard 0.85/6 字，strict 0.80/5 字）
# --------------------------------------------------------------------------- #


def test_voiceover_policy_values_and_off_has_no_policy() -> None:
    standard = transcripts.voiceover_policy("standard")
    strict = transcripts.voiceover_policy("strict")
    assert (standard.threshold, standard.min_chars) == (0.85, 6)
    assert (strict.threshold, strict.min_chars) == (0.80, 5)
    with pytest.raises(ValueError):
        transcripts.voiceover_policy("off")


def test_policies_are_request_scoped_and_do_not_mutate_defaults() -> None:
    # 连续取两个档位不串档，模块全局常量保持 standard 默认值
    assert transcripts.voiceover_policy("standard").threshold == 0.85
    assert transcripts.voiceover_policy("strict").threshold == 0.80
    assert transcripts.voiceover_policy("standard") == (
        transcripts.VOICEOVER_STANDARD_POLICY
    )
    assert transcripts.voiceover_policy("strict") == (
        transcripts.VOICEOVER_STRICT_POLICY
    )
    assert transcripts.VOICEOVER_SIMILARITY_THRESHOLD == 0.85
    assert transcripts.VOICEOVER_MIN_NORMALIZED_CHARS == 6


def test_split_sentences_min_chars_defaults_to_six_and_strict_keeps_five() -> None:
    transcript = _transcript("五个字的句。", "六个字的句子。")
    default_units = transcripts.split_sentences(transcript, asset_id="a")
    assert [unit.text for unit in default_units] == ["六个字的句子"]

    strict_units = transcripts.split_sentences(transcript, asset_id="a", min_chars=5)
    assert [unit.text for unit in strict_units] == ["五个字的句", "六个字的句子"]


def test_build_voiceover_index_applies_policy_to_units_windows_and_threshold() -> None:
    # 两句都是 5 字：standard 丢弃，strict 保留并组成一个 2 句窗口
    transcript = _transcript("五个字的句。", "另一五个字。")
    standard = transcripts.build_voiceover_index({"a": transcript})
    strict = transcripts.build_voiceover_index(
        {"a": transcript}, policy=transcripts.VOICEOVER_STRICT_POLICY
    )

    assert standard.units == ()
    assert standard.windows == ()
    assert standard.threshold == 0.85
    assert [unit.norm for unit in strict.units] == ["五个字的句", "另一五个字"]
    assert len(strict.windows) == 1
    assert strict.threshold == 0.80


def test_strict_conflicts_at_080_where_standard_does_not() -> None:
    left = transcripts.SentenceUnit("a", 0, 1, "", "abcdefghijklmnopqrst")
    right = transcripts.SentenceUnit("b", 0, 1, "", "abcdefghijklmnopwxyz")
    assert transcripts.voiceover_similarity(left.norm, right.norm) == pytest.approx(0.80)

    strict = transcripts.VoiceoverIndex((left,), (), threshold=0.80)
    # prior 用默认阈值（0.85）构建：比较应取 candidate 的 0.80，而不是 prior 的 0.85
    assert transcripts.voiceover_conflict(
        strict, transcripts.VoiceoverIndex((right,), ())
    )
    assert not transcripts.voiceover_conflict(
        transcripts.VoiceoverIndex((left,), ()),
        transcripts.VoiceoverIndex((right,), ()),
    )


def test_strict_window_conflicts_at_080_where_standard_does_not() -> None:
    left = transcripts.SentenceUnit("a", 0, 2, "", "abcdefghijklmnopqrst")
    right = transcripts.SentenceUnit("b", 0, 2, "", "abcdefghijklmnopwxyz")

    strict = transcripts.VoiceoverIndex((), (left,), threshold=0.80)
    assert transcripts.voiceover_conflict(
        strict, transcripts.VoiceoverIndex((), (right,))
    )
    assert not transcripts.voiceover_conflict(
        transcripts.VoiceoverIndex((), (left,)),
        transcripts.VoiceoverIndex((), (right,)),
    )


def test_voiceover_index_subset_and_merge_keep_the_policy_threshold() -> None:
    unit = transcripts.SentenceUnit("a", 0, 1, "", "abcdefghijklmnopqrst")
    strict = transcripts.VoiceoverIndex((unit,), (), threshold=0.80)
    assert strict.subset({"a"}).threshold == 0.80
    assert strict.merge(transcripts.VoiceoverIndex()).threshold == 0.80


def test_opencc_missing_fails_closed_on_create(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = admin_headers(client)
    product = _product(client, headers)
    asset_id = _asset()
    _add(client, headers, product, [asset_id])
    asyncio.run(_write_success(asset_id, "今天天气很好我们一起去公园散步吧"))

    def boom(*_: object, **__: object) -> None:
        raise AsrUnavailable("opencc 未安装")

    monkeypatch.setattr(transcripts, "build_voiceover_index", boom)
    response = _create(client, headers, _body(product))

    assert response.status_code == 503, response.text
    assert "opencc" in response.json()["details"]["reason"]
