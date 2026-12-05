import hashlib
import json
import shutil
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select
from storage_stub import DirStorage

from core.exceptions import BadRequest, Conflict, NotFound, UpstreamError
from db.session import get_session_factory
from infra.ai.base import Capability, GenerationRequest, GenerationState
from infra.storage.base import StorageError
from modules.model_driver.drivers import bailian
from modules.model_driver.kit.submission_guard import (
    ReceiptConflict,
    abandon_receipt,
    find_recoverable_external_id,
)
from modules.model_driver.models import SubmissionReceipt


@pytest.fixture
async def workspace(tmp_path, monkeypatch):
    (tmp_path / "inputs").mkdir()
    (tmp_path / "records").mkdir()
    (tmp_path / "inputs/prompt.txt").write_text(
        "将{{Mixed 1}}的人替换为{{Mixed 2}}，参考{{Mixed 3}}", encoding="utf-8"
    )
    (tmp_path / "inputs/prompt-spec.json").write_text(
        json.dumps({"duration": 5, "aspect_ratio": "9:16"}), encoding="utf-8"
    )
    entries = []
    blobs = tmp_path / "blobs"
    for i, kind in enumerate(("video", "image", "image"), 1):
        file = f"inputs/{i}.mp4" if kind == "video" else f"inputs/{i}.png"
        content = f"media-{i}".encode()
        (tmp_path / file).write_bytes(content)
        key = f"tests/bailian/media-{i}"
        (blobs / key).parent.mkdir(parents=True, exist_ok=True)
        (blobs / key).write_bytes(content)
        entries.append(
            {
                "file": file,
                "type": kind,
                # 归档条目要写明素材在**我们存储**里的对象键：OSS 通道据此从存储
                # 取字节上传，不靠「文件名对得上」去猜。
                "storage_key": key,
                "sha256": hashlib.sha256(content).hexdigest(),
            }
        )
    (tmp_path / "inputs/input-map.json").write_text(json.dumps(entries), encoding="utf-8")
    (tmp_path / "records/media-inputs.json").write_text(
        json.dumps({"inputs/1.mp4": {"duration": 8, "width": 720, "height": 1280,
                                      "fps": 30},
                    "inputs/2.png": {"width": 720, "height": 1280},
                    "inputs/3.png": {"width": 720, "height": 1280}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(bailian, "run_path", lambda _: tmp_path)
    # 素材字节从**我们的存储**读（OSS 通道的要求）→ 给测试一份存储。
    monkeypatch.setattr("infra.get_storage", lambda: DirStorage(blobs))

    # 回执在 DB（全局测试库），不像文件那样随 tmp_path 隔离 —— 每条测试
    # 开跑前清表，否则上一条的回执会污染这一条。
    from sqlalchemy import delete

    async with get_session_factory()() as session:
        await session.execute(delete(SubmissionReceipt))
        await session.commit()
    return tmp_path


def provider(handler):
    return bailian.BailianProvider(
        settings=bailian.BailianSettings(api_key="test-secret", _env_file=None),
        transport=httpx.MockTransport(handler),
    )


def upload_handler(request):
    if request.url.path.endswith("/uploads"):
        return httpx.Response(
            200,
            json={
                "data": {
                    "upload_host": "https://upload.example.com",
                    "upload_dir": "dashscope-instant/test",
                    "oss_access_key_id": "signed-key",
                    "signature": "signed-secret",
                    "policy": "policy",
                    "x_oss_object_acl": "private",
                    "x_oss_forbid_overwrite": "true",
                }
            },
        )
    if request.url.host == "upload.example.com":
        assert "Authorization" not in request.headers
        return httpx.Response(200)
    raise AssertionError(str(request.url))


async def test_prepares_model_bound_media_and_converts_mixed_references(workspace):
    seen = []

    def handle(request):
        seen.append(request)
        return upload_handler(request)

    payload = await provider(handle).prepare_inputs("run", model=bailian.PRIME_MODEL_ID)
    assert payload["parameters"]["resolution"] == "720P"
    assert payload["model"] == "wan3.0-video-prime"
    assert payload["input"]["prompt"] == "将视频1的人替换为图1，参考图2"
    assert [m["type"] for m in payload["input"]["media"]] == [
        "reference_video",
        "reference_image",
        "reference_image",
    ]
    assert all(
        r.url.params["model"] == "wan3.0-video-prime"
        for r in seen
        if r.url.path.endswith("/uploads")
    )
    saved = (workspace / "records/bailian-request.json").read_text(encoding="utf-8")
    assert "test-secret" not in saved and "signed-secret" not in saved


async def test_text_only_request_omits_media_field(workspace):
    (workspace / "inputs/prompt.txt").write_text("一只猫在窗台打哈欠", encoding="utf-8")
    (workspace / "inputs/input-map.json").write_text("[]", encoding="utf-8")
    (workspace / "records/media-inputs.json").write_text("{}", encoding="utf-8")

    payload = await provider(upload_handler).prepare_inputs("run")

    assert payload["input"]["prompt"] == "一只猫在窗台打哈欠"
    assert "media" not in payload["input"]


@pytest.mark.parametrize(
    "change, message",
    [
        ("prompt", "20000"),
        ("duration", "30"),
        ("fps", "16"),
        ("checksum", "校验"),
        ("path", "路径"),
        ("video_duration", "15"),
    ],
)
async def test_rejects_invalid_input_before_upload(workspace, change, message):
    if change == "prompt":
        (workspace / "inputs/prompt.txt").write_text("字" * 20001, encoding="utf-8")
    elif change == "duration":
        (workspace / "inputs/prompt-spec.json").write_text('{"duration": 25}')
    elif change in ("fps", "video_duration"):
        (workspace / "records/media-inputs.json").write_text(
            json.dumps(
                {"inputs/1.mp4": {"duration": 16 if change == "video_duration" else 8,
                                   "fps": 12, "width": 720, "height": 1280}}
            )
        )
    elif change == "checksum":
        (workspace / "inputs/1.mp4").write_bytes(b"changed")
    else:
        entries = json.loads((workspace / "inputs/input-map.json").read_text())
        entries[0]["file"] = "../outside.mp4"
        (workspace / "inputs/input-map.json").write_text(json.dumps(entries))
    with pytest.raises(BadRequest, match=message):
        await provider(lambda _: pytest.fail("must validate before upload")).prepare_inputs("run")


async def test_submit_persists_receipt_and_retry_reuses_task(workspace):
    calls = []

    def handle(request):
        if "video-synthesis" in request.url.path:
            calls.append(request)
            assert request.headers["X-DashScope-Async"] == "enable"
            assert request.headers["X-DashScope-OssResourceResolve"] == "enable"
            return httpx.Response(200, json={"output": {"task_id": "task-123"}})
        return upload_handler(request)

    p = provider(handle)
    req = GenerationRequest(
        Capability.VIDEO, bailian.MODEL_ID, "", params={"archiveRunId": "run"}, request_id="run"
    )
    assert await p.submit(req) == "run:task-123"
    assert await p.submit(req) == "run:task-123"
    assert len(calls) == 1
    # 回执在 DB：工作区删掉也能恢复（2026-11-23 落库）
    async with get_session_factory()() as session:
        result = await session.execute(
            select(SubmissionReceipt).where(
                SubmissionReceipt.provider == "bailian",
                SubmissionReceipt.run_id == "run",
            )
        )
        receipt = result.scalar_one()
    assert receipt.task_id == "task-123"
    assert receipt.status == "submitted"


async def test_manual_retry_sends_a_second_paid_post(workspace):
    """人工重提必须真的再发一次 POST，不能把上一轮任务号当成本轮结果。

    百炼的台账键 = 业务记录 id。人工重提只清了业务表的 `external_id`，
    台账里上一轮的 `submitted` 行还在时，`recover_external_id` 会把旧任务号
    捡回来 —— 用户点了「重新生成」，一次新请求都没发，拿回的还是那条失败的任务。
    业务层重提时调用 `abandon_receipt` 作废旧轮，这里验证驱动侧的结果。
    """
    calls = []

    def handle(request):
        if "video-synthesis" in request.url.path:
            calls.append(request)
            return httpx.Response(
                200, json={"output": {"task_id": f"task-{len(calls)}"}}
            )
        return upload_handler(request)

    p = provider(handle)
    req = GenerationRequest(
        Capability.VIDEO, bailian.MODEL_ID, "", params={"archiveRunId": "run"}, request_id="run"
    )
    assert await p.submit(req) == "run:task-1"
    assert len(calls) == 1

    # 模拟业务层 retry_task 调的那一句（独立事务，见 task/service.py）
    assert await abandon_receipt("run") == 1

    assert await p.submit(req) == "run:task-2"
    assert len(calls) == 2, "人工重提必须发出第二次付费 POST"
    assert await find_recoverable_external_id("run") == "run:task-2"

    # 旧行留作账单历史：改了状态、挪了键，但任务号还在
    async with get_session_factory()() as session:
        rows = (
            await session.execute(
                select(SubmissionReceipt).where(SubmissionReceipt.record_id == "run")
            )
        ).scalars().all()
    assert len(rows) == 2
    assert {r.status for r in rows} == {"submitted", "superseded"}
    old = next(r for r in rows if r.status == "superseded")
    assert old.external_id == "run:task-1"


async def test_ambiguous_submission_never_automatically_resubmits(workspace):
    calls = []

    def handle(request):
        if "video-synthesis" in request.url.path:
            calls.append(request)
            raise httpx.ReadTimeout("secret signed url", request=request)
        return upload_handler(request)

    p = provider(handle)
    req = GenerationRequest(
        Capability.VIDEO, bailian.MODEL_ID, "", params={"archiveRunId": "run"}, request_id="run"
    )
    for _ in range(2):
        # 第一次超时记 unknown；第二次在抢占前就被台账挡住（ReceiptConflict），
        # 两种结局都不允许悄悄再发一次 POST。
        with pytest.raises((UpstreamError, ReceiptConflict), match="禁止自动重提") as error:
            await p.submit(req)
        assert "secret" not in str(error.value)
    assert len(calls) == 1


async def test_submit_records_the_business_record_id_so_recovery_can_find_it(workspace):
    """台账行必须带**业务记录 id** —— 崩溃恢复器靠它把凭证捡回来。

    百炼的 `run_id` 就是 `request.request_id`（任务链里 = VideoTask.id）。少了
    这一列，恢复器查不到凭证 → 崩在「拿到上游任务号之后、写业务表之前」时，
    上游已经在跑的那条视频白丢（§L1.10）。
    """
    def handle(request):
        if "video-synthesis" in request.url.path:
            return httpx.Response(200, json={"output": {"task_id": "task-123"}})
        return upload_handler(request)

    req = GenerationRequest(
        Capability.VIDEO, bailian.MODEL_ID, "", params={"archiveRunId": "run"}, request_id="run"
    )
    assert await provider(handle).submit(req) == "run:task-123"

    async with get_session_factory()() as session:
        result = await session.execute(
            select(SubmissionReceipt).where(SubmissionReceipt.provider == "bailian")
        )
        receipt = result.scalar_one()
    assert receipt.record_id == "run", "台账不带业务记录 id，恢复器就找不到这次提交"
    # 用恢复器的真实判据验（不只是「行里有 record_id」就完事）
    assert await find_recoverable_external_id("run") == "run:task-123"


@pytest.mark.parametrize("channel_used", ["oss", None])
async def test_submit_records_the_real_media_channel(workspace, channel_used):
    """通道落**真实选路结果**，不是硬编码的 `"oss"`。

    硬编码在没有素材时是**假值**（纯文本生成根本没走任何通道）；真实值来自
    框架按媒体的接受通道算出来的选路结果（`request.channel_used`）。
    """
    def handle(request):
        if "video-synthesis" in request.url.path:
            return httpx.Response(200, json={"output": {"task_id": "task-123"}})
        return upload_handler(request)

    req = GenerationRequest(
        Capability.VIDEO,
        bailian.MODEL_ID,
        "",
        params={"archiveRunId": "run"},
        request_id="run",
        channel_used=channel_used,
    )
    await provider(handle).submit(req)

    async with get_session_factory()() as session:
        result = await session.execute(
            select(SubmissionReceipt).where(SubmissionReceipt.provider == "bailian")
        )
        receipt = result.scalar_one()
    assert receipt.channel_used == channel_used


async def test_submit_reuses_a_concurrently_submitted_task_without_a_second_paid_post(
    workspace, monkeypatch
):
    """只读恢复与抢占之间可能被别人抢先提交过 → 复用它的任务号，**绝不再发一次付费 POST**。

    这个窗口在百炼里真实存在：只读恢复之后还要做本地校验与素材上传（秒级），
    这段时间里另一个请求完全可能提交成功。以前驱动把抢占裁决的返回值丢掉了 →
    抢占时发现「已经提交过」也不管，直接又发一次付费 POST（两份账单）。
    """
    calls = []

    def handle(request):
        if "video-synthesis" in request.url.path:
            calls.append(request)
            return httpx.Response(200, json={"output": {"task_id": "task-123"}})
        return upload_handler(request)

    # 模拟「另一个请求已经提交成功」：台账里已有一行 submitted
    async with get_session_factory()() as session:
        session.add(
            SubmissionReceipt(
                provider="bailian",
                run_id="run",
                record_id="run",
                model=bailian.MODEL_ID,
                status="submitted",
                task_id="task-123",
                external_id="run:task-123",
                channel_used="oss",
            )
        )
        await session.commit()

    # 但这一次的只读恢复「看不到」它（两个请求的竞态窗口）
    async def _blind(*args, **kwargs):
        return None

    monkeypatch.setattr(bailian, "recover_external_id", _blind)

    req = GenerationRequest(
        Capability.VIDEO, bailian.MODEL_ID, "", params={"archiveRunId": "run"}, request_id="run"
    )
    assert await provider(handle).submit(req) == "run:task-123"
    assert len(calls) == 0, "已经有人提交过了，绝不能再发一次付费 POST"


async def test_unexpected_upstream_shape_is_settled_as_unknown(workspace):
    """上游回了意料之外的结构 → 记 `submission_unknown`，不是卡在 `submitting`。

    以前只结算 BadRequest / UpstreamError / ValueError / TypeError 四类；别的
    异常（这里 `output` 是个数组）会让这一轮永远卡在 `submitting` → 合法重提
    也被「禁止自动重提」挡在门外，人只能进数据库手工收拾。
    """
    def handle(request):
        if "video-synthesis" in request.url.path:
            return httpx.Response(200, json={"output": []})
        return upload_handler(request)

    req = GenerationRequest(
        Capability.VIDEO, bailian.MODEL_ID, "", params={"archiveRunId": "run"}, request_id="run"
    )
    with pytest.raises(UpstreamError, match="禁止自动重提"):
        await provider(handle).submit(req)

    async with get_session_factory()() as session:
        result = await session.execute(
            select(SubmissionReceipt).where(SubmissionReceipt.provider == "bailian")
        )
        receipt = result.scalar_one()
    assert receipt.status == "submission_unknown", "异常也必须结算，不能把这一轮卡死"
    assert receipt.record_id == "run"


async def test_poll_downloads_before_reporting_success(workspace):
    def handle(request):
        if request.url.path.endswith("/tasks/task-123"):
            return httpx.Response(
                200,
                json={
                    "output": {
                        "task_status": "SUCCEEDED",
                        "video_url": "https://result.example/video.mp4?secret=x",
                    },
                    "usage": {
                        "served_model": "wan3.0-video",
                        "video_count": 1,
                        "duration": 5,
                        "SR": "720",
                        "output_video_duration": 5,
                        "input_video_duration": 8,
                    },
                },
            )
        assert "Authorization" not in request.headers
        return httpx.Response(200, content=b"video-result")

    progress = await provider(handle).poll("run:task-123")
    assert progress.state == GenerationState.SUCCEEDED
    assert progress.output_url == "/api/v1/templates/replacement-runs/run/output"
    assert (workspace / "outputs/generated.mp4").read_bytes() == b"video-result"
    # 5 秒 × 0.60 元/秒（720P 标准版）；参考视频的 8 秒不计费。
    billing = progress.billing
    assert billing is not None
    assert (billing.kind, billing.unit, billing.stage) == ("money", "cny_yuan", "settled")
    assert billing.value == 3
    assert billing.external_ref == "task-123"


async def test_poll_billing_uses_prime_rate_and_video_count(workspace):
    """高速版 1080P 1.80 元/秒；一次多条成片按条数计。"""

    def handle(request):
        if request.url.path.endswith("/tasks/task-9"):
            return httpx.Response(
                200,
                json={
                    "output": {
                        "task_status": "SUCCEEDED",
                        "video_url": "https://result.example/video.mp4",
                    },
                    "usage": {
                        "video_count": 2,
                        "SR": "1080P",
                        "output_video_duration": 6,
                    },
                },
            )
        return httpx.Response(200, content=b"video-result")

    progress = await provider(handle).poll(
        "run:task-9", model="bailian-wan3-prime-replacement"
    )

    assert progress.billing is not None
    assert progress.billing.value == Decimal("21.6")


@pytest.mark.parametrize(
    "usage",
    [
        {"SR": "4k", "output_video_duration": 5},
        {"SR": "", "output_video_duration": 5},
        {"SR": "720", "output_video_duration": 0},
        {"SR": "720"},
        {"served_model": "wan-unknown", "SR": "720", "output_video_duration": 5},
    ],
)
async def test_poll_billing_is_unknown_when_usage_cannot_be_priced(workspace, usage):
    """缺分辨率、缺时长、型号不在价目表：未知，不猜一个金额。"""

    def handle(request):
        if "/tasks/" in request.url.path:
            return httpx.Response(
                200,
                json={
                    "output": {
                        "task_status": "SUCCEEDED",
                        "video_url": "https://result.example/file",
                    },
                    "usage": usage,
                },
            )
        return httpx.Response(200, content=b"video-result")

    progress = await provider(handle).poll("run:task-unknown", model="bailian-wan3-replacement")

    assert progress.billing is None


async def test_poll_billing_falls_back_to_requested_duration(workspace):
    """`output_video_duration` 缺失时才用 `duration`（请求时长）。"""

    def handle(request):
        if "/tasks/" in request.url.path:
            return httpx.Response(
                200,
                json={
                    "output": {
                        "task_status": "SUCCEEDED",
                        "video_url": "https://result.example/file",
                    },
                    "usage": {"served_model": "wan3.0-video", "SR": "480", "duration": 5},
                },
            )
        return httpx.Response(200, content=b"video-result")

    progress = await provider(handle).poll("run:task-fallback")

    assert progress.billing is not None
    assert progress.billing.value == 1.5


@pytest.mark.parametrize(
    "status, state",
    [
        ("PENDING", "queued"),
        ("RUNNING", "running"),
        ("FAILED", "failed"),
        ("CANCELED", "cancelled"),
    ],
)
async def test_poll_normalizes_statuses(workspace, status, state):
    p = provider(
        lambda _: httpx.Response(
            200,
            json={
                "output": {"task_status": status, "message": "test-secret https://signed.example"}
            },
        )
    )
    progress = await p.poll("run:task")
    assert progress.state == state
    assert "test-secret" not in (progress.error or "")


async def test_cancel_posts_to_upstream_cancel_and_accepts_success(workspace):
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        assert request.method == "POST"
        assert request.url.path.endswith("/tasks/task-123/cancel")
        assert request.headers["Authorization"] == "Bearer test-secret"
        return httpx.Response(200, json={"request_id": "req-1"})

    await provider(handle).cancel("run:task-123")

    assert len(seen) == 1


async def test_cancel_rejects_non_pending_with_conflict(workspace):
    def handle(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={"code": "InvalidParameter", "message": "task status is not PENDING"},
        )

    with pytest.raises(Conflict, match="无法取消"):
        await provider(handle).cancel("run:task-123")


async def test_cancel_network_error_is_upstream_error(workspace):
    def handle(_: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    with pytest.raises(UpstreamError, match="结果未知"):
        await provider(handle).cancel("run:task-123")


async def test_submit_revalidates_prepared_payload_limits_before_paid_request(workspace):
    (workspace / "records/bailian-request.json").write_text(
        json.dumps(
            {
                "model": "wan3.0-video",
                "input": {"prompt": "x" * 20001, "media": []},
                "parameters": {"duration": 5},
            }
        )
    )
    req = GenerationRequest(
        Capability.VIDEO, bailian.MODEL_ID, "", params={"archiveRunId": "run"}, request_id="run"
    )
    with pytest.raises(BadRequest, match="20000"):
        await provider(lambda _: pytest.fail("must validate before paid POST")).submit(req)
    # 校验失败不能抢占提交权 —— 否则后续合法重试会被 submitting 回执锁死
    from sqlalchemy import func, select

    async with get_session_factory()() as session:
        count = await session.scalar(
            select(func.count()).select_from(SubmissionReceipt).where(
                SubmissionReceipt.provider == "bailian",
                SubmissionReceipt.run_id == "run",
            )
        )
    assert count == 0


async def test_poll_bounded_download_removes_partial_file_and_keeps_task(workspace, monkeypatch):
    monkeypatch.setattr(bailian, "_MAX_DOWNLOAD", 3)

    def handle(request):
        if "/tasks/" in request.url.path:
            return httpx.Response(
                200,
                json={
                    "output": {
                        "task_status": "SUCCEEDED",
                        "video_url": "https://result.example/file?secret=x",
                    }
                },
            )
        return httpx.Response(200, content=b"too-large")

    with pytest.raises(UpstreamError, match="继续查询") as error:
        await provider(handle).poll("run:task")
    assert "secret" not in str(error.value)
    assert not list((workspace / "outputs").iterdir())


def test_provider_reads_settings_per_request(monkeypatch):
    """与 GRSAI 同一条纪律：实例只认当前配置，不能把启动时的空快照钉死。"""
    first = bailian.BailianSettings(api_key="", _env_file=None)
    second = bailian.BailianSettings(api_key="sk-new", _env_file=None)
    current = {"settings": first}
    monkeypatch.setattr(bailian, "get_bailian_settings", lambda: current["settings"])

    instance = bailian.BailianProvider(
        transport=httpx.MockTransport(lambda _: httpx.Response(500))
    )
    assert instance.settings is first
    current["settings"] = second
    assert instance.settings is second


def test_translate_prompt_is_idempotent_and_rejects_unknown_references():
    entries = [{"type": "image"}, {"type": "video"}, {"type": "audio"}, {"type": "image"}]
    actual = bailian.translate_prompt(
        "{{Mixed 2}}参照{{Mixed 1}}和{{Mixed 4}}，声音{{Mixed 3}}", entries
    )
    assert actual == "视频1参照图1和图2，声音音频1"
    assert bailian.translate_prompt(actual, entries) == actual
    with pytest.raises(BadRequest, match="不存在"):
        bailian.translate_prompt("{{Mixed 5}}", entries)


def test_bare_mixed_is_plain_text_not_a_reference():
    """裸 `Mixed N` 是普通文本：不翻译、越界也不报错。

    同一个裸写提示词，以前"恰好有编号时被改写、越界时突然 400"两种坏结局，
    都跟用户输入无关。现在一律原样透传。
    """
    entries = [{"type": "image"}, {"type": "video"}]
    assert bailian.translate_prompt("这个是 Mixed 1 型号，参照 Mixed 9", entries) == (
        "这个是 Mixed 1 型号，参照 Mixed 9"
    )
    # 正式写法在同一段里照常翻译，两者互不影响。
    assert bailian.translate_prompt("参照 {{Mixed 2}} 与 Mixed 9", entries) == (
        "参照 视频1 与 Mixed 9"
    )


@pytest.mark.parametrize("kind,meta,message", [
    ("image", {"width": 100, "height": 720}, "尺寸"),
    ("image", {"width": 240, "height": 8000}, "8:1"),
    # 归档元数据是外部输入：字符串、乱码不能让校验抛 500
    ("image", {"width": "640", "height": "bad"}, "尺寸"),
    ("video", {"width": 0, "height": 0, "duration": 8, "fps": 30}, "尺寸"),
    ("video", {"width": 720, "height": 1280, "duration": "8s", "fps": 30}, "时长"),
    ("video", {"width": 720, "height": 1280, "duration": 8}, "帧率"),
    ("video", {"width": 720, "height": 1280, "duration": 8, "fps": "fast"}, "帧率"),
])
async def test_rejects_unverified_media_constraints(workspace, monkeypatch, kind, meta, message):
    monkeypatch.setattr(bailian, "_fps", lambda _: None)
    mapping = json.loads((workspace / "records/media-inputs.json").read_text())
    mapping["inputs/2.png" if kind == "image" else "inputs/1.mp4"] = meta
    (workspace / "records/media-inputs.json").write_text(json.dumps(mapping))
    with pytest.raises(BadRequest, match=message):
        await provider(lambda _: pytest.fail("must reject before uploading")).prepare_inputs("run")


async def test_definite_rejection_can_retry_without_unknown_billing(workspace):
    calls = []

    def handle(request):
        if "video-synthesis" in request.url.path:
            calls.append(request)
            if len(calls) == 1:
                return httpx.Response(
                    400,
                    json={"code": "InvalidParameter", "message": "duration too long"},
                )
            return httpx.Response(200, json={"output": {"task_id": "task-ok"}})
        return upload_handler(request)

    p = provider(handle)
    req = GenerationRequest(Capability.VIDEO, bailian.MODEL_ID, "",
                            params={"archiveRunId": "run"}, request_id="run")
    with pytest.raises(BadRequest, match="拒绝") as error:
        await p.submit(req)
    # 供应商明确说了原因，就把它带给用户；否则前端只剩一个 HTTP 400。
    assert "InvalidParameter" in str(error.value)
    assert "duration too long" in str(error.value)
    assert await p.submit(req) == "run:task-ok"
    assert len(calls) == 2


# -------------------------------------------------------------- 标准符合性
def test_driver_passes_contract_validation() -> None:
    from modules.model_driver.spec import validate_driver

    assert validate_driver(bailian.BailianProvider()) == []


def test_declared_models_belong_to_this_provider() -> None:
    ids = [model.id for model in bailian.BailianProvider.models]
    assert ids == [bailian.MODEL_ID, bailian.PRIME_MODEL_ID]
    for model in bailian.BailianProvider.models:
        assert model.provider == "bailian"
        assert model.capability is Capability.VIDEO


def test_driver_is_auto_loaded_without_env_listing(client) -> None:  # noqa: ANN001
    """核心诉求：不进 `AI_PROVIDERS` 也要被发现、校验、接进路由。

    替换链是按 `bailian-wan3-*` 这个模型 id 找供应商的；驱动没被自动载入时，
    症状不是启动失败，而是渠道在选择列表里静默消失。
    """
    from core.config import settings
    from infra import get_model_router
    from modules.model_driver.registry import driver_summaries, load_errors

    assert not hasattr(settings, "ai_provider_list"), "白名单配置已整体下线"
    assert not load_errors(), load_errors()

    infos = {item.name: item for item in driver_summaries()}
    assert infos["bailian"].loaded is True
    assert infos["bailian"].model_count == 2

    assert get_model_router().provider_for(bailian.MODEL_ID).name == "bailian"


def test_channel_reports_missing_key_before_any_upload() -> None:
    """没配密钥要在**选渠道时**就说清楚，不能等用户点了「开始」才在上传阶段炸。"""
    cold = bailian.BailianProvider(
        settings=bailian.BailianSettings(api_key="", _env_file=None)
    )
    assert "密钥" in cold.unavailable_reason()

    ready = bailian.BailianProvider(
        settings=bailian.BailianSettings(api_key="sk-x", _env_file=None)
    )
    assert ready.unavailable_reason() == ""


def test_prompt_translation_is_shared_with_the_replacement_chain() -> None:
    """档案（`inputs/prompt.txt`）与请求体必须用同一套重编号规则。

    两份实现迟早编出「档案里写视频1、实际发出去是视频2」——出图正常、只是
    内容不对，线上极难发现。所以这条钉的是「同一个函数对象」。
    """
    from core import prompt_refs

    assert bailian.translate_prompt is prompt_refs.translate_prompt


def test_submit_budget_covers_the_upload_fallback() -> None:
    """提交里可能兜底跑一次素材上传（单文件上限 100MB）。

    预算停在框架默认的 120 秒时，上传没完就被取消 → 任务变成「有提交意图、
    没有任务号」= 结果未知、禁止重提，而上传本身并不产生费用。
    """
    assert bailian.BailianProvider.submit_timeout_sec >= 300


async def test_generic_entry_materializes_workspace_before_locating_it(monkeypatch):
    """通用入口（params 里没有 `archiveRunId`）必须**先建档案、再取目录**。

    真实故障（2026-11-16，任务 0454d72e）：`submit` 先 `run_path` 后 `materialize`，
    而 `run_path` 读的指针与 `run.json` 恰恰由 `materialize` 创建 —— 于是任务受理
    0.1 秒后以 `NotFound: 调用档案不存在` 失败，一次上游请求都没发。
    这里用调用顺序钉住它，防止再被调回去。
    """
    calls: list[str] = []

    async def fake_materialize(request):
        calls.append("materialize")

    def fake_run_path(run_id: str):
        calls.append("run_path")
        # 真实现：指针/run.json 还没建时就是这样抛的
        raise NotFound("调用档案不存在")

    monkeypatch.setattr(bailian, "materialize", fake_materialize)
    monkeypatch.setattr(bailian, "run_path", fake_run_path)

    req = GenerationRequest(
        Capability.VIDEO, bailian.MODEL_ID, "", params={}, request_id="a" * 32
    )
    with pytest.raises(NotFound):
        await provider(lambda _: pytest.fail("不该打到上游")).submit(req)
    assert calls[:2] == ["materialize", "run_path"]


async def test_archive_run_id_skips_materialize(workspace, monkeypatch):
    """替换链已经把档案建好（带 `archiveRunId`）：不许再物化一次。

    `materialize` 虽然幂等，但真跑起来会重新下载参考素材；替换链每条任务都
    多下一遍几百 MB 的片子，是白花的带宽与延迟。
    """
    materialized: list[object] = []

    async def fake_materialize(request):
        materialized.append(request)

    monkeypatch.setattr(bailian, "materialize", fake_materialize)

    def handle(request):
        if "video-synthesis" in request.url.path:
            return httpx.Response(200, json={"output": {"task_id": "task-9"}})
        return upload_handler(request)

    req = GenerationRequest(
        Capability.VIDEO,
        bailian.MODEL_ID,
        "",
        params={"archiveRunId": "run"},
        request_id="run",
    )
    assert await provider(handle).submit(req) == "run:task-9"
    assert materialized == []


async def test_rejects_media_without_a_storage_key(workspace):
    """条目没写存储键 → 明确报错，不去猜哪个对象是自己的素材。"""
    entries = json.loads((workspace / "inputs/input-map.json").read_text())
    entries[0].pop("storage_key")
    (workspace / "inputs/input-map.json").write_text(json.dumps(entries), encoding="utf-8")

    with pytest.raises(BadRequest, match="存储键"):
        await provider(lambda _: pytest.fail("must fail before upload")).prepare_inputs("run")


async def test_rejects_bytes_that_differ_from_the_archive_digest(workspace):
    """存储里的字节与归档记的 sha256 不符 → 拒绝上传。

    这条是「字节从存储读」带来的新防线：物化之后对象被覆盖过，上游拿到的
    就会是一份和归档对不上的素材。
    """
    key = "tests/bailian/media-1"
    (workspace / "blobs" / key).write_bytes(b"replaced-after-archive")

    with pytest.raises(BadRequest, match="校验失败"):
        await provider(lambda _: pytest.fail("must fail before upload")).prepare_inputs("run")


async def test_reports_a_missing_object_in_our_storage(workspace):
    """我方存储里的对象没了 → 明确说是**我方**的问题，不是百炼拒收。

    两类失败对外都是 502（StorageError 继承 UpstreamError），但文案必须能分开：
    原来这里报「百炼素材上传失败」，运维顺着去查百炼，真实原因在我们自己的
    对象存储里。判别力靠下面那条「供应商拒收」用例对照 —— 只测这一条的话，
    把两类合并成一句通用文案也会绿。
    """
    (workspace / "blobs/tests/bailian/media-1").unlink()

    with pytest.raises(StorageError, match="我方存储") as error:
        await provider(lambda _: pytest.fail("must fail before upload")).prepare_inputs("run")
    assert "百炼素材上传失败" not in str(error.value)
    assert "tests/bailian/media-1" in str(error.value)


async def test_reports_a_rejected_upload_as_an_upstream_failure(workspace):
    """供应商拒收素材 → 仍报「百炼素材上传失败」，与我方存储丢失分得开。"""
    def reject_upload(request):
        if request.url.host == "upload.example.com":
            return httpx.Response(400, json={"message": "invalid media"})
        return upload_handler(request)

    with pytest.raises(UpstreamError, match="百炼素材上传失败") as error:
        await provider(reject_upload).prepare_inputs("run")
    assert "我方存储" not in str(error.value)


async def test_uploads_the_bytes_from_our_storage(workspace):
    """真正传上去的字节来自存储，不是工作区那份快照。"""
    sent: list[bytes] = []

    def handle(request):
        if request.url.host == "upload.example.com":
            sent.append(request.content)
        return upload_handler(request)

    await provider(handle).prepare_inputs("run")

    assert sent, "素材必须真的上传了"
    assert all(b"media-" in body for body in sent)


async def test_retry_after_the_workspace_is_gone_reuses_the_same_task(workspace):
    """工作区被 GC 删掉后重试 → 从 DB 回执恢复，**不再提交**。

    这是「回执只存 DB、不双写」的核心收益：工作区没了也不丢「这个 run 提交过
    没有」这件事 → 不会二次计费。
    """
    calls = []

    def handle(request):
        if "video-synthesis" in request.url.path:
            calls.append(request)
            return httpx.Response(200, json={"output": {"task_id": "task-123"}})
        return upload_handler(request)

    p = provider(handle)
    req = GenerationRequest(
        Capability.VIDEO, bailian.MODEL_ID, "", params={"archiveRunId": "run"}, request_id="run"
    )
    assert await p.submit(req) == "run:task-123"

    shutil.rmtree(workspace)  # 模拟 GC 把整个工作区清掉

    assert await p.submit(req) == "run:task-123"
    assert len(calls) == 1, "回执在 DB：工作区没了也不能再提交一次"


async def test_rejects_a_legacy_archive_without_a_storage_key(workspace):
    """旧归档（条目没有 storage_key）复用旧工作区提交 → 明确报错。

    替换链路径带 `archiveRunId` 且与 run_id 相同 → **不重新物化** → 沿用旧
    工作区的条目。旧条目里没有存储键，就不知道该从存储取哪个对象的字节 ——
    报错，不猜（猜错 = 送错素材给上游）。
    """
    entries = json.loads((workspace / "inputs/input-map.json").read_text())
    for entry in entries:
        entry.pop("storage_key", None)
    (workspace / "inputs/input-map.json").write_text(json.dumps(entries), encoding="utf-8")

    req = GenerationRequest(
        Capability.VIDEO, bailian.MODEL_ID, "", params={"archiveRunId": "run"}, request_id="run"
    )
    with pytest.raises(BadRequest, match="存储键"):
        await provider(lambda _: pytest.fail("must fail before upload")).submit(req)
