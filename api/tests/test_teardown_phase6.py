"""Phase 6：ASR 健壮性、适配器、分享/入口票据与校验横切。"""

from __future__ import annotations

import asyncio
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from auth_support import admin_headers
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from core.config import get_settings
from core.exceptions import BadRequest
from core.redact import redact_text
from db.base import utcnow
from db.session import get_session_factory
from infra import asr as asr_mod
from infra.asr.base import (
    AsrRetryableError,
    Transcript,
    TranscriptSegment,
    audio_cleanup_stats,
    record_audio_cleanup,
)
from infra.asr.http_provider import HttpAsrTranscriber
from infra.asr.registry import AsrHttpConfig
from modules.teardown import adapters as adapters_mod
from modules.teardown import selfcheck
from modules.teardown.builtin import builtin_template_spec
from modules.teardown.capture import fingerprint_for_key
from modules.teardown.contracts import (
    batch_contract_digest,
    report_contract_digest,
    snapshot_contract_digest,
)
from modules.teardown.models import (
    TeardownBatch,
    TeardownBatchEvent,
    TeardownBatchItem,
    TeardownCaptureDevice,
    TeardownEntryTicket,
    TeardownItem,
    TeardownReport,
    TeardownShareEvent,
    TeardownShareLink,
    TeardownTemplate,
)
from modules.teardown.pipeline import _assign_transcripts_to_shots
from modules.teardown.rules import normalize_rule_params, spec_digest


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


def _new_id() -> str:
    return uuid.uuid4().hex


def _wipe() -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            for model in (
                TeardownShareEvent,
                TeardownShareLink,
                TeardownEntryTicket,
                TeardownBatchEvent,
                TeardownBatchItem,
                TeardownBatch,
            ):
                await session.execute(delete(model))
            item_ids = list(
                await session.scalars(
                    select(TeardownItem.id).where(TeardownItem.title.like("p6-%"))
                )
            )
            if item_ids:
                await session.execute(
                    delete(TeardownReport).where(TeardownReport.item_id.in_(item_ids))
                )
                await session.execute(delete(TeardownItem).where(TeardownItem.id.in_(item_ids)))
            await session.execute(
                delete(TeardownTemplate).where(TeardownTemplate.name.like("p6-%"))
            )
            await session.commit()

    _run(run())


@pytest.fixture(autouse=True)
def _clean_phase6():
    _wipe()
    yield
    _wipe()


def _add_item(item_id: str, title: str) -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            session.add(
                TeardownItem(
                    id=item_id,
                    title=title,
                    duration_sec=6.0,
                    storage_key=f"teardown/uploads/{item_id}.mp4",
                    cover_seed=f"up-{item_id[:8]}",
                    import_status="ready",
                    product_id=None,
                    ownership_kind="",
                )
            )
            await session.commit()

    _run(run())


def _add_report(item_id: str, result: dict[str, Any] | None = None) -> str:
    rid = _new_id()

    async def run() -> None:
        async with get_session_factory()() as session:
            session.add(
                TeardownReport(
                    id=rid,
                    item_id=item_id,
                    template_id="builtin",
                    template_revision=1,
                    template_name="p6-模板",
                    template_snapshot=builtin_template_spec(),
                    template_digest="p6digest",
                    status="succeeded",
                    stage="done",
                    progress_pct=100,
                    shots_done=1,
                    shots_total=1,
                    result=result if result is not None else {"shots": []},
                    warnings=[],
                )
            )
            await session.commit()

    _run(run())
    return rid


def _add_device(key: str, owner_id: str) -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            session.add(
                TeardownCaptureDevice(
                    id=_new_id(),
                    fingerprint=fingerprint_for_key(key),
                    name="p6-device",
                    browser="test",
                    status="approved",
                    owner_id=owner_id,
                )
            )
            await session.commit()

    _run(run())


# ---------------------------------------------------------------- 6.1 错误脱敏 / ASR
def test_redact_text_strips_urls_and_tokens() -> None:
    raw = (
        "HTTP 429 https://api.example.com/v1/asr?Signature=abc&X-Amz-Credential=xyz "
        "Authorization: Bearer sk-secret-1234567890 api_key=topsecret " + "x" * 500
    )
    cleaned = redact_text(raw, 60)
    assert "http" not in cleaned
    assert "Signature" not in cleaned
    assert "secret" not in cleaned
    assert "sk-secret" not in cleaned
    assert len(cleaned) <= 60


def test_audio_cleanup_accounting() -> None:
    record_audio_cleanup(True)
    record_audio_cleanup(False, "disk full")
    stats = audio_cleanup_stats()
    assert stats["ok"] >= 1
    assert stats["failed"] >= 1
    assert stats["last_error"] == "disk full"


def test_asr_chain_retries_cloud_then_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    attempts: list[int] = []
    sleeps: list[float] = []

    class Cloud:
        def transcribe(self, path: Path, language: str) -> Transcript:
            attempts.append(1)
            if len(attempts) < 3:
                raise AsrRetryableError("HTTP 429 https://x.example/asr?signature=abc")
            return Transcript(
                text="好",
                segments=(TranscriptSegment(0.0, 1.0, "好"),),
                language="zh",
                model="m",
                model_version="v",
                provider="cloud",
            )

    monkeypatch.setattr(asr_mod, "resolve_chain", lambda values, settings: (("cloud", "local"), ""))
    monkeypatch.setattr(
        asr_mod,
        "provider_status",
        lambda name, values, settings: SimpleNamespace(available=True, reason=""),
    )
    monkeypatch.setattr(asr_mod, "_provider_transcriber", lambda name, values, settings: Cloud())
    monkeypatch.setattr(asr_mod, "get_resolver", lambda: SimpleNamespace(values=lambda: {}))
    monkeypatch.setattr(asr_mod.time, "sleep", lambda sec: sleeps.append(sec))
    settings = get_settings()
    monkeypatch.setattr(settings, "asr_retry_attempts", 3)
    monkeypatch.setattr(settings, "asr_retry_backoff_sec", 5.0)

    result = asr_mod.ChainTranscriber().transcribe(Path("dummy.wav"), "zh")
    assert len(attempts) == 3
    assert sleeps == [5.0, 10.0]
    assert result.provider == "cloud"
    assert result.degraded is False


def test_asr_chain_falls_back_to_local_with_degraded(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    class Cloud:
        def transcribe(self, path: Path, language: str) -> Transcript:
            calls.append("cloud")
            raise AsrRetryableError("HTTP 503 https://cdn.example/a?Signature=leak")

    class Local:
        def transcribe(self, path: Path, language: str) -> Transcript:
            calls.append("local")
            return Transcript(
                text="本地",
                segments=(TranscriptSegment(0.0, 1.0, "本地"),),
                language="zh",
                model="local-model",
                model_version="v",
                provider="local",
            )

    asr_mod._FALLBACKS.clear()
    monkeypatch.setattr(asr_mod, "resolve_chain", lambda values, settings: (("cloud", "local"), ""))
    monkeypatch.setattr(
        asr_mod,
        "provider_status",
        lambda name, values, settings: SimpleNamespace(available=True, reason=""),
    )
    monkeypatch.setattr(
        asr_mod,
        "_provider_transcriber",
        lambda name, values, settings: Cloud() if name == "cloud" else Local(),
    )
    monkeypatch.setattr(asr_mod, "get_resolver", lambda: SimpleNamespace(values=lambda: {}))
    monkeypatch.setattr(asr_mod.time, "sleep", lambda sec: None)
    settings = get_settings()
    monkeypatch.setattr(settings, "asr_retry_attempts", 2)
    monkeypatch.setattr(settings, "asr_retry_backoff_sec", 0.0)

    result = asr_mod.ChainTranscriber().transcribe(Path("dummy.wav"), "zh")
    assert calls == ["cloud", "cloud", "local"]
    assert result.provider == "local"
    assert result.degraded is True
    fallback = asr_mod.recent_fallbacks()[-1]
    assert "https://" not in fallback["error"]
    assert "Signature" not in fallback["error"]


def test_http_provider_parses_word_timestamps() -> None:
    cfg = AsrHttpConfig(name="fake", model="m", segments_path="segments", time_unit="sec")
    transcriber = HttpAsrTranscriber(cfg, "key", get_settings())
    out = transcriber._map_result(
        {
            "segments": [
                {
                    "text": "你好世界",
                    "start": 0,
                    "end": 2,
                    "words": [
                        {"word": "你好", "start": 0.1, "end": 0.5},
                        {"word": "世界", "start": 1.2, "end": 1.6},
                    ],
                }
            ]
        },
        2.0,
        "zh",
    )
    assert [w.text for w in out.words] == ["你好", "世界"]
    assert out.segments[0].words[1].start == 1.2


def test_word_timestamps_assign_shots_by_words_and_keep_foreign_untranslated() -> None:
    shots = [
        {"start_sec": 0.0, "end_sec": 2.0, "transcript_original": "", "transcript_zh": ""},
        {"start_sec": 2.0, "end_sec": 4.0, "transcript_original": "", "transcript_zh": ""},
    ]
    words = [
        {"start_sec": 0.2, "end_sec": 0.8, "text": "你好"},
        {"start_sec": 2.2, "end_sec": 2.8, "text": "世界"},
    ]
    # 中文：zh == original，按词填两列
    _assign_transcripts_to_shots(
        shots, [{"start_sec": 0.0, "end_sec": 4.0, "original": "你好世界", "zh": "你好世界"}], words
    )
    assert shots[0]["transcript_original"] == "你好"
    assert shots[0]["transcript_zh"] == "你好"
    assert shots[1]["transcript_original"] == "世界"
    assert shots[1]["transcript_zh"] == "世界"

    # 外文未翻译：只填原文，中文台词必须为空
    foreign_shots = [
        {"start_sec": 0.0, "end_sec": 2.0, "transcript_original": "", "transcript_zh": ""},
        {"start_sec": 2.0, "end_sec": 4.0, "transcript_original": "", "transcript_zh": ""},
    ]
    foreign_words = [
        {"start_sec": 0.3, "end_sec": 0.7, "text": "hello"},
        {"start_sec": 2.3, "end_sec": 2.7, "text": "world"},
    ]
    _assign_transcripts_to_shots(
        foreign_shots,
        [{"start_sec": 0.0, "end_sec": 4.0, "original": "hello world"}],
        foreign_words,
    )
    assert foreign_shots[0]["transcript_original"] == "hello"
    assert foreign_shots[0]["transcript_zh"] == ""
    assert foreign_shots[1]["transcript_original"] == "world"
    assert foreign_shots[1]["transcript_zh"] == ""

    # 已翻译：原文按词切，中文按段中点归属
    translated_shots = [
        {"start_sec": 0.0, "end_sec": 2.0, "transcript_original": "", "transcript_zh": ""},
        {"start_sec": 2.0, "end_sec": 4.0, "transcript_original": "", "transcript_zh": ""},
    ]
    _assign_transcripts_to_shots(
        translated_shots,
        [
            {"start_sec": 0.0, "end_sec": 1.5, "original": "hello", "zh": "你好"},
            {"start_sec": 2.0, "end_sec": 3.5, "original": "world", "zh": "世界"},
        ],
        foreign_words,
    )
    assert translated_shots[0]["transcript_original"] == "hello"
    assert translated_shots[0]["transcript_zh"] == "你好"
    assert translated_shots[1]["transcript_zh"] == "世界"


# ---------------------------------------------------------------- 6.4 契约摘要 / 启动校验
def test_contract_digests_change_with_shape() -> None:
    base = {"shots": [{"index": 1, "transcript_zh": "a"}], "warnings": []}
    extra = {"shots": [{"index": 1, "transcript_zh": "a", "elements": {}}], "warnings": []}
    assert report_contract_digest(base) != report_contract_digest(extra)
    assert len(report_contract_digest(base)) == 32
    assert batch_contract_digest({"a": 1}) != batch_contract_digest({"a": 1, "b": 2})
    assert snapshot_contract_digest(
        "excel", {"视频id": "1"}, {"cost": 1}
    ) != snapshot_contract_digest("excel", {"视频id": "1", "消耗": "1"}, {"cost": 1})


def test_startup_selfcheck_reports_config_errors_and_doctor(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "teardown_adapter_dir", str(tmp_path / "adapters"))
    adapters_mod.seed_sample_adapters()

    async def setup_and_check() -> tuple[dict[str, Any], list[tuple[str, str, str]]]:
        async with get_session_factory()() as session:
            session.add(
                TeardownTemplate(
                    id=_new_id(),
                    name="p6-坏模板",
                    description="",
                    spec={
                        **builtin_template_spec(),
                        "name": "p6-坏模板",
                        "params": {"min_seconds": 5, "max_seconds": 1},
                    },
                    built_in=False,
                    revision=1,
                )
            )
            session.add(
                TeardownTemplate(
                    id=_new_id(),
                    name="p6-适配器模板",
                    description="",
                    spec={
                        **builtin_template_spec(),
                        "name": "p6-适配器模板",
                        "params": {"adapter": "structure"},
                    },
                    built_in=False,
                    revision=1,
                )
            )
            await session.commit()
            result = await selfcheck.run_checks(session)
        entries: list[tuple[str, str, str]] = []

        class Report:
            def add(self, name: str, level: str, message: str) -> None:
                entries.append((name, level, message))

        await selfcheck.doctor_check(Report())  # type: ignore[arg-type]
        return result, entries

    result, entries = _run(setup_and_check())
    issues = result["issues"]
    assert any(i["area"] == "template" and "最短镜头" in i["message"] for i in issues)
    assert any(i["area"] == "template" and "适配器" in i["message"] for i in issues)
    assert any(name.startswith("teardown.selfcheck.") for name, _lvl, _msg in entries)


def test_youyou_link_batch_sets_batch_contract_digest(client: TestClient, api: str) -> None:
    headers = admin_headers(client)
    resp = client.post(
        api + "/teardown/youyou/links",
        headers=headers,
        json={"detailUrl": "https://yf12231424.douyoyo.com/videoDetails?key=777000301"},
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["data"]["contractDigest"]


# ---------------------------------------------------------------- 6.3 分享链接 / 入口票据
def test_share_links_scope_revoke_expiry_and_audit(client: TestClient, api: str) -> None:
    headers = admin_headers(client)
    item_ok = _new_id()
    item_hidden = _new_id()
    _add_item(item_ok, "p6-分享可见")
    _add_item(item_hidden, "p6-分享未拆")
    _add_report(item_ok)

    created = client.post(
        api + "/teardown/share-links",
        headers=headers,
        json={
            "scopeType": "items",
            "itemIds": [item_ok],
            "writable": True,
            "expiresInHours": 24,
            "label": "p6-单条分享",
        },
    )
    assert created.status_code == 201, created.text
    link = created.json()["data"]
    token = link["token"]
    assert token and link["accessUrl"].endswith("/teardown/shared?token=" + token)
    link_id = link["id"]

    async def check_hash() -> TeardownShareLink:
        async with get_session_factory()() as session:
            row = await session.get(TeardownShareLink, link_id)
            assert row is not None
            return row

    stored = _run(check_hash())
    assert stored.token_hash != token
    assert token not in stored.token_hash

    view = client.get(api + "/teardown/shared?token=" + token)
    assert view.status_code == 200, view.text
    data = view.json()["data"]
    assert data["writable"] is True
    assert [i["id"] for i in data["items"]] == [item_ok]

    detail = client.get(api + f"/teardown/shared/items/{item_ok}?token={token}")
    assert detail.status_code == 200
    assert token not in detail.request.url.path
    assert token not in view.request.url.path
    hidden = client.get(api + f"/teardown/shared/items/{item_hidden}?token={token}")
    assert hidden.status_code == 403

    # 可写链接在范围内可改归类
    write = client.put(
        api + f"/teardown/shared/items/{item_ok}/classification?token={token}",
        json={"productId": None, "ownershipKind": "self"},
    )
    assert write.status_code == 200, write.text
    assert write.json()["data"]["item"]["ownershipKind"] == "self"
    frozen = client.put(
        api + f"/teardown/shared/items/{item_hidden}/classification?token={token}",
        json={"ownershipKind": "self"},
    )
    assert frozen.status_code == 403

    # 全部范围只包含已拆解素材，未拆解条目详情也必须越权拒绝
    all_link = client.post(
        api + "/teardown/share-links",
        headers=headers,
        json={"scopeType": "all", "writable": False},
    )
    assert all_link.status_code == 201, all_link.text
    all_token = all_link.json()["data"]["token"]
    all_view = client.get(api + "/teardown/shared?token=" + all_token).json()["data"]
    all_ids = {i["id"] for i in all_view["items"]}
    assert item_ok in all_ids
    assert item_hidden not in all_ids
    assert (
        client.get(api + f"/teardown/shared/items/{item_hidden}?token={all_token}").status_code
        == 403
    )
    ro_write = client.put(
        api + f"/teardown/shared/items/{item_ok}/classification?token={all_token}",
        json={"ownershipKind": "self"},
    )
    assert ro_write.status_code == 403

    # 撤销立即失效并留审计
    revoked = client.post(api + f"/teardown/share-links/{link_id}/revoke", headers=headers)
    assert revoked.status_code == 200
    rejected = client.get(api + "/teardown/shared?token=" + token)
    assert rejected.status_code == 403
    detail_link = client.get(api + f"/teardown/share-links/{link_id}", headers=headers)
    assert detail_link.status_code == 200
    events = [e["event"] for e in detail_link.json()["data"]["events"]]
    assert "created" in events and "used" in events and "write" in events
    assert "revoked" in events and "rejected" in events
    used = detail_link.json()["data"]
    assert used["useCount"] >= 1
    assert used["lastUsedAt"]

    # 过期立即失效
    expired = client.post(
        api + "/teardown/share-links",
        headers=headers,
        json={"scopeType": "all", "writable": False, "expiresInHours": 1},
    ).json()["data"]

    async def expire() -> None:
        async with get_session_factory()() as session:
            row = await session.get(TeardownShareLink, expired["id"])
            assert row is not None
            row.expires_at = utcnow().replace(year=2020)
            await session.commit()

    _run(expire())
    gone = client.get(api + "/teardown/shared?token=" + expired["token"])
    assert gone.status_code == 403
    listed = client.get(api + "/teardown/share-links", headers=headers).json()["data"]
    row_out = next(r for r in listed if r["id"] == expired["id"])
    assert row_out["expired"] is True


def test_entry_ticket_single_use_owner_and_device(client: TestClient, api: str) -> None:
    headers = admin_headers(client)
    item_id = _new_id()
    _add_item(item_id, "p6-入口")
    ticket = client.post(
        api + "/teardown/entry-tickets",
        headers=headers,
        json={"scopeType": "items", "itemIds": [item_id]},
    )
    assert ticket.status_code == 201, ticket.text
    token = ticket.json()["data"]["ticket"]

    first = client.post(
        api + "/teardown/entry-tickets/exchange", headers=headers, json={"ticket": token}
    )
    assert token not in first.request.url.path
    assert first.status_code == 200, first.text
    assert item_id in first.json()["data"]["redirect"]
    second = client.post(
        api + "/teardown/entry-tickets/exchange", headers=headers, json={"ticket": token}
    )
    assert second.status_code == 409

    # 已配对设备（同账号）可兑换
    device_key = uuid.uuid4().hex + uuid.uuid4().hex
    _add_device(device_key, get_settings().demo_user_id)
    t2 = client.post(api + "/teardown/entry-tickets", headers=headers, json={}).json()["data"][
        "ticket"
    ]
    via_device = client.post(
        api + "/teardown/entry-tickets/exchange",
        headers={"Authorization": "Bearer " + device_key},
        json={"ticket": t2},
    )
    assert via_device.status_code == 200, via_device.text

    # 其他账号的设备不能兑换
    other_key = uuid.uuid4().hex + uuid.uuid4().hex
    _add_device(other_key, "u_002")
    t3 = client.post(api + "/teardown/entry-tickets", headers=headers, json={}).json()["data"][
        "ticket"
    ]
    wrong = client.post(
        api + "/teardown/entry-tickets/exchange",
        headers={"Authorization": "Bearer " + other_key},
        json={"ticket": t3},
    )
    assert wrong.status_code == 403

    # 超过 60 秒过期
    t4 = client.post(api + "/teardown/entry-tickets", headers=headers, json={}).json()["data"][
        "ticket"
    ]
    t4_id = None

    async def expire() -> str:
        async with get_session_factory()() as session:
            row = await session.scalar(
                select(TeardownEntryTicket).where(
                    TeardownEntryTicket.ticket_hash
                    == __import__("hashlib").sha256(t4.encode()).hexdigest()
                )
            )
            assert row is not None
            row.expires_at = utcnow().replace(year=2020)
            await session.commit()
            return row.id

    t4_id = _run(expire())
    assert t4_id
    stale = client.post(
        api + "/teardown/entry-tickets/exchange", headers=headers, json={"ticket": t4}
    )
    assert stale.status_code == 403


# ---------------------------------------------------------------- 6.2 适配器
def test_adapter_registry_run_digest_and_toggle(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    headers = admin_headers(client)
    settings = get_settings()
    monkeypatch.setattr(settings, "teardown_adapter_dir", str(tmp_path / "adapters"))
    created = adapters_mod.seed_sample_adapters()
    assert set(created) == {"structure", "vision"}
    infos = {i.name: i for i in adapters_mod.list_adapters()}
    assert set(infos) == {"structure", "vision"}
    assert all(i.ready and not i.enabled for i in infos.values())

    listed = client.get(api + "/teardown/adapters", headers=headers)
    assert listed.status_code == 200, listed.text
    names = [a["name"] for a in listed.json()["data"]]
    assert "structure" in names and "vision" in names

    # 未启用不能运行
    disabled = client.post(
        api + "/teardown/adapters/structure/run",
        headers=headers,
        json={"base": {"duration_sec": 10}, "input": {"anchors": [3, 7]}},
    )
    assert disabled.status_code == 400

    enabled = client.put(
        api + "/teardown/adapters/structure/enabled", headers=headers, json={"enabled": True}
    )
    assert enabled.status_code == 200, enabled.text
    sha = enabled.json()["data"]["sha256"]
    assert sha

    ran = client.post(
        api + "/teardown/adapters/structure/run",
        headers=headers,
        json={
            "base": {"duration_sec": 10},
            "input": {"anchors": [3, 7]},
            "expectedDigest": sha,
        },
    )
    assert ran.status_code == 200, ran.text
    out = ran.json()["data"]
    assert out["kind"] == "segment"
    segments = out["output"]["segments"]
    assert [(s["start_sec"], s["end_sec"]) for s in segments] == [
        (0.0, 3.0),
        (3.0, 7.0),
        (7.0, 10.0),
    ]
    assert "2 个锚点" in out["output"]["summary"]

    mismatch = client.post(
        api + "/teardown/adapters/structure/run",
        headers=headers,
        json={
            "base": {"duration_sec": 10},
            "input": {"anchors": [3]},
            "expectedDigest": "deadbeef",
        },
    )
    assert mismatch.status_code == 409

    # 脚本变化 → sha 变化、旧摘要被拒、模板摘要随之变化
    script = Path(infos["structure"].path) / "adapter.py"
    spec = {**builtin_template_spec(), "params": {"adapter": "structure"}}
    digest_before = spec_digest(spec)
    script.write_text(script.read_text(encoding="utf-8") + "\n# changed\n", encoding="utf-8")
    changed = adapters_mod.get_adapter("structure")
    assert changed is not None and changed.sha256 != sha
    assert spec_digest(spec) != digest_before
    refused = client.post(
        api + "/teardown/adapters/structure/run",
        headers=headers,
        json={"base": {"duration_sec": 10}, "input": {"anchors": [3]}, "expectedDigest": sha},
    )
    assert refused.status_code == 409

    # vision 示例（6 帧）
    client.put(api + "/teardown/adapters/vision/enabled", headers=headers, json={"enabled": True})
    vision = client.post(
        api + "/teardown/adapters/vision/run",
        headers=headers,
        json={
            "base": {},
            "input": {"frames_per_shot": 6, "shots": [{"index": 1}, {"index": 2}]},
        },
    )
    assert vision.status_code == 200, vision.text
    vout = vision.json()["data"]["output"]
    assert len(vout["shots"]) == 2
    assert vout["shots"][0]["fields"]["frame_count"] == 6

    # 模板参数校验
    assert normalize_rule_params({"adapter": "structure"})["adapter"] == "structure"
    with pytest.raises(BadRequest):
        normalize_rule_params({"adapter": "Bad Name!"})


def test_adapter_invalid_output_and_timeout(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    headers = admin_headers(client)
    settings = get_settings()
    monkeypatch.setattr(settings, "teardown_adapter_dir", str(tmp_path / "adapters2"))
    root = adapters_mod.adapter_root()
    bad = root / "broken"
    bad.mkdir(parents=True, exist_ok=True)
    (bad / "adapter.json").write_text(
        '{"name":"broken","version":"1.0.0","kind":"summary","entry":"adapter.py","timeout_sec":5}',
        encoding="utf-8",
    )
    (bad / "adapter.py").write_text(
        "import sys\nfrom pathlib import Path\n"
        "Path(sys.argv[2]).write_text('{}', encoding='utf-8')\n",
        encoding="utf-8",
    )
    adapters_mod.set_adapter_enabled("broken", True)
    invalid = client.post(api + "/teardown/adapters/broken/run", headers=headers, json={})
    assert invalid.status_code == 400
    assert "summary" in invalid.json()["message"]

    slow = root / "slow"
    slow.mkdir(parents=True, exist_ok=True)
    (slow / "adapter.json").write_text(
        '{"name":"slow","version":"1.0.0","kind":"summary","entry":"adapter.py","timeout_sec":1}',
        encoding="utf-8",
    )
    (slow / "adapter.py").write_text(
        "import sys, time\nfrom pathlib import Path\ntime.sleep(3)\n"
        "Path(sys.argv[2]).write_text('{\"summary\":\"late\"}', encoding='utf-8')\n",
        encoding="utf-8",
    )
    adapters_mod.set_adapter_enabled("slow", True)
    timed_out = client.post(api + "/teardown/adapters/slow/run", headers=headers, json={})
    assert timed_out.status_code == 400
    assert "超时" in timed_out.json()["message"]



def test_template_ready_reflects_adapter_state(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from modules.teardown import pipeline, rules

    settings = get_settings()
    monkeypatch.setattr(settings, "teardown_adapter_dir", str(tmp_path / "adapters3"))
    adapters_mod.seed_sample_adapters()
    monkeypatch.setattr(pipeline, "select_models", lambda require_image=True: ("vision", "macro"))
    spec = {"params": {"adapter": "structure", "asr": False}}

    ok, reason = rules.template_ready(spec)
    assert ok is False
    assert "适配器" in reason

    adapters_mod.set_adapter_enabled("structure", True)
    ok, reason = rules.template_ready(spec)
    assert ok is True, reason
