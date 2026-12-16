"""按模型参考时长声明：共享判定、libtv-seedance-2.5-flash 30s、受理期与物化期。

默认兜底仍是单段 1–15 秒 / 同类合计 15 秒；只有显式声明参考时长的模型才能放宽。
"""

from __future__ import annotations

import asyncio
import subprocess
import uuid
from collections.abc import Iterator
from pathlib import Path

import imageio_ffmpeg
import pytest
from auth_support import admin_headers
from fastapi.testclient import TestClient
from library_support import insert_asset

from core.config import settings
from core.exceptions import BadRequest
from core.reference_limits import (
    DEFAULT_MAX_REFERENCE_SECONDS,
    DEFAULT_MAX_TOTAL_REFERENCE_SECONDS,
    DEFAULT_MIN_REFERENCE_SECONDS,
    ReferenceDuration,
    check_reference_duration,
    reference_duration_bounds,
)
from infra import get_storage
from infra.ai.base import (
    Capability,
    GenerationRequest,
    ReferenceLimit,
    reference_limits_of,
)
from infra.archive import reset_archive_storage
from infra.archive.local import get_archive_settings
from infra.archive.runs import runs_root
from modules.model_driver.generic_inputs import materialize

API = "/api/v1"
FLASH = "libtv-seedance-2.5-flash"
WAN = "libtv-wan3.0"


# --------------------------------------------------------------- T1.1 共享判据


def test_bounds_fall_back_to_1_15_15_when_undeclared() -> None:
    assert (
        DEFAULT_MIN_REFERENCE_SECONDS,
        DEFAULT_MAX_REFERENCE_SECONDS,
        DEFAULT_MAX_TOTAL_REFERENCE_SECONDS,
    ) == (1.0, 15.0, 15.0)
    assert reference_duration_bounds(None) == (1.0, 15.0, 15.0)
    assert reference_duration_bounds(ReferenceDuration()) == (1.0, 15.0, 15.0)
    assert reference_duration_bounds(ReferenceDuration(0.0, 0.0, 0.0)) == (
        1.0,
        15.0,
        15.0,
    )


def test_bounds_use_declared_seconds() -> None:
    assert reference_duration_bounds(ReferenceDuration(1.0, 30.0, 30.0)) == (
        1.0,
        30.0,
        30.0,
    )
    # 逐字段回退：只声明单段上限时，合计上限仍按 15 秒兜底。
    assert reference_duration_bounds(ReferenceDuration(max_seconds=30.0)) == (
        1.0,
        30.0,
        15.0,
    )
    assert reference_duration_bounds(ReferenceLimit(max_seconds=30.0)) == (
        1.0,
        30.0,
        15.0,
    )


def test_check_reference_duration_message_matches_intake_wording() -> None:
    with pytest.raises(BadRequest) as too_long_default:
        check_reference_duration(
            kind_label="视频", label="clip.mp4", seconds=21.55, limit=None
        )
    assert str(too_long_default.value) == (
        "视频参考素材「clip.mp4」时长超过 15 秒（实测 21.55 秒），请裁短后再提交"
    )

    limit30 = ReferenceDuration(1.0, 30.0, 30.0)
    assert (
        check_reference_duration(
            kind_label="视频", label="clip.mp4", seconds=21.55, limit=limit30
        )
        == 21.55
    )

    with pytest.raises(BadRequest) as too_short:
        check_reference_duration(
            kind_label="视频", label="clip.mp4", seconds=0.4, limit=None
        )
    assert str(too_short.value) == (
        "视频参考素材「clip.mp4」时长不足 1 秒（实测 0.4 秒），请换一段更长的素材"
    )

    with pytest.raises(BadRequest) as total_over:
        check_reference_duration(
            kind_label="视频",
            label="second.mp4",
            seconds=16.0,
            limit=limit30,
            accumulated=16.0,
        )
    assert str(total_over.value) == (
        "视频参考素材总时长不能超过 30 秒（本次合计 32 秒），请减少素材数量"
    )

    with pytest.raises(BadRequest) as prefixed:
        check_reference_duration(
            kind_label="音频",
            label="a.mp3",
            seconds=16.0,
            limit=None,
            prefix="模型 X 的槽位「音轨」：",
        )
    assert str(prefixed.value) == (
        "模型 X 的槽位「音轨」：音频参考素材「a.mp3」时长超过 15 秒"
        "（实测 16 秒），请裁短后再提交"
    )


# --------------------------------------------------------------- T1.2 provider 声明读取


def test_reference_limits_of_prefers_per_model_then_driver_then_empty() -> None:
    class BothProviders:
        reference_limits = {"image": ReferenceLimit(max_count=1)}

        def reference_limits_for(self, model_id: str) -> dict[str, ReferenceLimit]:
            return {"video": ReferenceLimit(max_count=5, max_seconds=30.0)}

    class DriverOnly:
        reference_limits = {"image": ReferenceLimit(max_count=3)}

    class Neither:
        pass

    assert reference_limits_of(BothProviders(), "flash") == {
        "video": ReferenceLimit(max_count=5, max_seconds=30.0)
    }
    assert reference_limits_of(DriverOnly(), "any") == {
        "image": ReferenceLimit(max_count=3)
    }
    assert reference_limits_of(Neither(), "any") == {}


# --------------------------------------------------------------- T1.7 受理期：Flash 30s


def _insert_video_asset(owner_id: str, *, duration: float, name: str = "原片.mp4") -> str:
    return insert_asset(
        name=name,
        kind="video",
        mime_type="video/mp4",
        duration=duration,
        width=1080,
        height=1920,
        storage_key=f"tests/{uuid.uuid4().hex}.mp4",
        owner_id=owner_id,
        state="active",
    )


def _admin_and_owner(client: TestClient) -> tuple[dict[str, str], str]:
    headers = admin_headers(client)
    me = client.get(f"{API}/identity/me", headers=headers).json()["data"]
    return headers, str(me["id"])


def _post_task(
    client: TestClient,
    headers: dict[str, str],
    model: str,
    asset_ids: list[str],
):
    return client.post(
        f"{API}/tasks",
        headers=headers,
        json={
            "prompt": "参考视频时长按模型声明",
            "model": model,
            "referenceLibraryIds": asset_ids,
        },
    )


def test_seedance_25_flash_accepts_21_55s_reference_video_at_intake(
    client: TestClient,
) -> None:
    headers, owner_id = _admin_and_owner(client)
    asset_id = _insert_video_asset(owner_id, duration=21.55)

    response = _post_task(client, headers, FLASH, [asset_id])

    assert response.status_code == 201, response.text


def test_seedance_25_flash_accepts_reference_video_at_30s_boundary(
    client: TestClient,
) -> None:
    headers, owner_id = _admin_and_owner(client)
    asset_id = _insert_video_asset(owner_id, duration=30.0)

    response = _post_task(client, headers, FLASH, [asset_id])

    assert response.status_code == 201, response.text


def test_seedance_25_flash_rejects_reference_video_over_30s(
    client: TestClient,
) -> None:
    headers, owner_id = _admin_and_owner(client)
    asset_id = _insert_video_asset(owner_id, duration=30.5)

    response = _post_task(client, headers, FLASH, [asset_id])

    assert response.status_code == 400, response.text
    assert "时长超过 30 秒" in response.json()["message"]
    assert "30.5" in response.json()["message"]


def test_seedance_25_flash_rejects_total_duration_over_30s(
    client: TestClient,
) -> None:
    headers, owner_id = _admin_and_owner(client)
    first = _insert_video_asset(owner_id, duration=16.0, name="甲.mp4")
    second = _insert_video_asset(owner_id, duration=16.0, name="乙.mp4")

    response = _post_task(client, headers, FLASH, [first, second])

    assert response.status_code == 400, response.text
    message = response.json()["message"]
    assert "总时长不能超过 30 秒" in message
    assert "本次合计 32 秒" in message


def test_seedance_25_flash_accepts_total_duration_at_30s(client: TestClient) -> None:
    headers, owner_id = _admin_and_owner(client)
    first = _insert_video_asset(owner_id, duration=15.0, name="甲.mp4")
    second = _insert_video_asset(owner_id, duration=15.0, name="乙.mp4")

    response = _post_task(client, headers, FLASH, [first, second])

    assert response.status_code == 201, response.text


def test_libtv_wan3_keeps_15s_reference_video_default(client: TestClient) -> None:
    headers, owner_id = _admin_and_owner(client)
    asset_id = _insert_video_asset(owner_id, duration=21.55)

    response = _post_task(client, headers, WAN, [asset_id])

    assert response.status_code == 400, response.text
    assert "时长超过 15 秒" in response.json()["message"]


@pytest.mark.parametrize("model_id", ["libtv-seedance-2.5", "libtv-seedance-2.0"])
def test_flash_video_reference_others_unchanged(
    client: TestClient, model_id: str
) -> None:
    headers, owner_id = _admin_and_owner(client)
    asset_id = _insert_video_asset(owner_id, duration=21.55)

    response = _post_task(client, headers, model_id, [asset_id])

    assert response.status_code == 400, response.text
    assert "时长超过 15 秒" in response.json()["message"]


# --------------------------------------------------------------- T1.7 物化期


@pytest.fixture
def archive_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    root = tmp_path / "archive"
    root.mkdir()
    monkeypatch.setattr(get_archive_settings(), "root", str(root))
    monkeypatch.setattr(settings, "archive_driver", "local")
    monkeypatch.setattr(settings, "task_runs_root", "")
    reset_archive_storage()
    try:
        yield root
    finally:
        reset_archive_storage()


def _put_mp4(tmp_path: Path, seconds: float, name: str) -> str:
    source = tmp_path / name
    subprocess.run(
        [
            imageio_ffmpeg.get_ffmpeg_exe(),
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"color=c=blue:s=64x64:d={seconds}",
            "-pix_fmt",
            "yuv420p",
            str(source),
        ],
        check=True,
        timeout=120,
    )
    key = f"tests/ref-{uuid.uuid4().hex}.mp4"
    asyncio.run(get_storage().put(key, source.read_bytes(), "video/mp4"))
    return key


def _materialize_request(
    model: str, key: str, *, name: str = "ref.mp4", run_id: str | None = None
) -> GenerationRequest:
    return GenerationRequest(
        capability=Capability.VIDEO,
        model=model,
        prompt="参考视频",
        params={
            "durationSec": 5,
            "aspectRatio": "9:16",
            "referenceKeys": [
                {"id": uuid.uuid4().hex, "key": key, "kind": "video", "name": name}
            ],
        },
        request_id=run_id or uuid.uuid4().hex,
    )


def test_materialize_accepts_21_55s_reference_video_for_flash(
    archive_root: Path, tmp_path: Path
) -> None:
    key = _put_mp4(tmp_path, 21.55, "flash-21.mp4")
    run_id = uuid.uuid4().hex

    asyncio.run(materialize(_materialize_request(FLASH, key, run_id=run_id)))

    assert (runs_root() / run_id / "run.json").is_file()


def test_materialize_rejects_31s_reference_video_for_flash(
    archive_root: Path, tmp_path: Path
) -> None:
    key = _put_mp4(tmp_path, 31.0, "flash-31.mp4")
    run_id = uuid.uuid4().hex

    with pytest.raises(BadRequest, match="时长超过 30 秒"):
        asyncio.run(materialize(_materialize_request(FLASH, key, run_id=run_id)))

    assert not (runs_root() / run_id / "run.json").is_file()


def test_materialize_keeps_15s_for_wan3(archive_root: Path, tmp_path: Path) -> None:
    key = _put_mp4(tmp_path, 21.55, "wan-21.mp4")
    run_id = uuid.uuid4().hex

    with pytest.raises(BadRequest, match="时长超过 15 秒"):
        asyncio.run(materialize(_materialize_request(WAN, key, run_id=run_id)))

    assert not (runs_root() / run_id / "run.json").is_file()


def test_materialize_bailian_falls_back_to_15s(
    archive_root: Path, tmp_path: Path
) -> None:
    key = _put_mp4(tmp_path, 21.55, "bailian-21.mp4")
    run_id = uuid.uuid4().hex

    with pytest.raises(BadRequest, match="时长超过 15 秒"):
        asyncio.run(
            materialize(
                _materialize_request(
                    "bailian-wan3-replacement", key, run_id=run_id
                )
            )
        )

    assert not (runs_root() / run_id / "run.json").is_file()


def test_materialize_provider_resolution_failure_falls_back_to_15s(
    archive_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import modules.model_driver.generic_inputs as generic_inputs

    class BrokenRouter:
        def provider_for(self, model_id: str, *, allow_fallback: bool = True):
            raise RuntimeError("driver missing")

    monkeypatch.setattr(generic_inputs, "get_model_router", lambda: BrokenRouter())
    key = _put_mp4(tmp_path, 21.55, "broken-21.mp4")
    run_id = uuid.uuid4().hex

    with pytest.raises(BadRequest, match="时长超过 15 秒"):
        asyncio.run(materialize(_materialize_request(FLASH, key, run_id=run_id)))

    assert not (runs_root() / run_id / "run.json").is_file()


# --------------------------------------------------------------- T2.2 ModelSummary


def test_model_summary_defaults_to_no_reference_durations() -> None:
    from core.ports.model_generation import ModelSummary

    summary = ModelSummary(id="x", label="X", capability="video", provider="p")
    assert dict(summary.reference_durations) == {}


def test_model_generation_facade_exposes_reference_durations(
    client: TestClient,
) -> None:
    from core.ports.model_generation import get_model_generation

    models = {item.id: item for item in get_model_generation().models("video")}
    flash = models[FLASH]
    assert dict(flash.reference_durations) == {
        "video": ReferenceDuration(1.0, 30.0, 30.0)
    }
    assert dict(models[WAN].reference_durations) == {}
