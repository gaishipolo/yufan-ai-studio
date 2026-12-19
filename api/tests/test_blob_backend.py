"""两条物理通路的共享后端：一个 client、可单桶可分桶。

以前 storage/s3.py 与 archive/s3.py 各建一份 boto3 client、各声明一份连接参数，
改一处连接配置要改两个文件；`S3_ARCHIVE_CACHE_DIR` 更因为字段名没带前缀，
实际环境变量是 `S3_CACHE_DIR`，文档与代码长期对不上。这里锁住这两个事实。
"""

from __future__ import annotations

import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from core.exceptions import UpstreamError
from infra.archive.s3 import ArchiveS3Settings, S3ArchiveStorage
from infra.blob import client_cache_info, reset_client_cache, s3_client


def _fake_factory() -> Any:
    def make(*args: Any, **kwargs: Any) -> dict[str, Any]:
        return {"args": args, "kwargs": kwargs}

    return make


def test_same_connection_reuses_one_client() -> None:
    reset_client_cache()
    factory = _fake_factory()
    kwargs = dict(
        endpoint="http://127.0.0.1:9000",
        access_key="key",
        secret_key="secret",
        region="us-east-1",
        use_ssl=False,
        verify=False,
        factory=factory,
    )
    first = s3_client(**kwargs)
    second = s3_client(**kwargs)
    assert first is second
    assert client_cache_info()["currsize"] == 1
    assert client_cache_info()["hits"] >= 1


def test_different_connection_gets_its_own_client() -> None:
    reset_client_cache()
    factory = _fake_factory()
    base = dict(
        endpoint="http://127.0.0.1:9000",
        access_key="key",
        secret_key="secret",
        region="us-east-1",
        use_ssl=False,
        verify=False,
        factory=factory,
    )
    first = s3_client(**base)
    second = s3_client(**{**base, "endpoint": "http://other:9000"})
    assert first is not second
    assert client_cache_info()["currsize"] == 2


def _settings(**overrides: Any) -> ArchiveS3Settings:
    return ArchiveS3Settings(
        endpoint="http://127.0.0.1:9000",
        access_key="key",
        secret_key="secret",
        use_ssl=False,
        **overrides,
    )


def test_separate_mode_requires_its_own_bucket() -> None:
    with pytest.raises(UpstreamError, match="S3_ARCHIVE_BUCKET"):
        S3ArchiveStorage(settings=_settings(bucket_mode="separate", archive_bucket=""))


def test_invalid_bucket_mode_is_rejected() -> None:
    with pytest.raises(UpstreamError, match="S3_BUCKET_MODE"):
        S3ArchiveStorage(settings=_settings(bucket_mode="whatever", archive_bucket="arc"))


def test_shared_mode_uses_material_bucket_with_namespace(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "infra.storage.s3.get_s3_settings", lambda: SimpleNamespace(bucket="media")
    )
    monkeypatch.setattr("infra.archive.s3.boto3.client", _fake_factory())
    reset_client_cache()
    storage = S3ArchiveStorage(settings=_settings(bucket_mode="shared"))
    assert storage._bucket == "media"
    assert storage._prefix.startswith("archive")
    assert storage._client is not None
    reset_client_cache()


def test_cache_dir_setting_matches_documented_env_key() -> None:
    """`S3_ARCHIVE_CACHE_DIR` 必须真能解析，别再出现「文档写了但代码不认」。"""
    from infra.driver_config import driver_config

    prefix = str(ArchiveS3Settings.model_config.get("env_prefix"))
    assert prefix == "S3_"
    assert "archive_cache_dir" in ArchiveS3Settings.model_fields
    assert "cache_dir" not in ArchiveS3Settings.model_fields
    assert driver_config("S3")["env_prefix"] == "S3_"


# --------------------------------------------------------------------------- #
# 物化缓存的并发安全
# --------------------------------------------------------------------------- #
BLOB = "blobs/ab/" + "ab" * 32


class _BarrierClient:
    """两个下载线程都能「写同一个临时文件」，然后各自 rename —— 真实竞态的交织点。

    取件走 `asyncio.to_thread(self._materialized, key)`，所以同一个进程里的两个
    并发请求是真的在**两个线程**里跑 `materialize`。临时文件名如果只带 pid，
    两个线程会写同一个路径：先完成的那次 rename 把文件搬走，后一个 rename
    找不到自己的临时文件 → FileNotFoundError。症状是「并发取同一张图时偶发 500」。
    """

    def __init__(self, payload: bytes) -> None:
        self.payload = payload
        self.barrier = threading.Barrier(2, timeout=5)

    def head_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:
        return {"Metadata": {}, "ContentLength": len(self.payload)}

    def download_file(self, bucket: str, key: str, path: str) -> None:
        with open(path, "wb") as stream:
            stream.write(self.payload)
        self.barrier.wait()


def _s3_archive(tmp_path: Path, client: Any) -> S3ArchiveStorage:
    reset_client_cache()
    storage = S3ArchiveStorage(
        settings=_settings(archive_bucket="arc", archive_cache_dir=str(tmp_path))
    )
    storage._client = client
    return storage


def test_two_threads_materializing_the_same_key_do_not_clobber_each_other(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("infra.archive.s3.boto3.client", lambda *a, **k: object())
    storage = _s3_archive(tmp_path, _BarrierClient(b"frames"))

    errors: list[BaseException] = []
    contents: list[bytes] = []

    def work() -> None:
        try:
            with storage.materialize(BLOB) as path:
                contents.append(path.read_bytes())
        except BaseException as exc:  # noqa: BLE001 - 就是要看它抛什么
            errors.append(exc)

    threads = [threading.Thread(target=work) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    reset_client_cache()

    assert errors == [], f"并发物化同一份字节时失败：{errors!r}"
    assert contents == [b"frames", b"frames"]


def test_cache_eviction_tolerates_files_that_cannot_be_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Windows 上删不掉「正在被读」的文件（ffmpeg / FileResponse 都持有句柄）。

    淘汰是**尽力而为**：删不掉就跳过，绝不能因此让这次取件失败——缓存的意义是
    省一次下载，不是成为新的故障点。
    """
    from infra.archive import s3 as s3_module

    monkeypatch.setattr("infra.archive.s3.boto3.client", lambda *a, **k: object())
    storage = _s3_archive(tmp_path, _BarrierClient(b"x"))
    (tmp_path / "busy.jpg").write_bytes(b"0" * 8)
    (tmp_path / "idle.jpg").write_bytes(b"0" * 8)
    monkeypatch.setattr(s3_module, "CACHE_LIMIT_BYTES", 4)

    def refuse(self: Path, missing_ok: bool = False) -> None:  # noqa: ARG001
        raise PermissionError(13, "另一个进程正在使用这个文件")

    monkeypatch.setattr(Path, "unlink", refuse)
    storage._evict()  # 不该抛

    # 「删不掉就跳过」是淘汰的语义：文件还在，而不是被硬删。
    # 只断言「不抛」的话，把淘汰整个改成空实现这条用例照样绿。
    assert (tmp_path / "busy.jpg").exists()
    assert (tmp_path / "idle.jpg").exists()


class _RecordingClient:
    """只记 key 的假客户端：head 一律 404，upload 只记账。"""

    def __init__(self) -> None:
        self.heads: list[str] = []
        self.uploads: list[str] = []

    def head_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:
        from botocore.exceptions import ClientError

        self.heads.append(Key)
        raise ClientError({"Error": {"Code": "404", "Message": "Not Found"}}, "HeadObject")

    def upload_file(
        self, source: str, bucket: str, key: str, ExtraArgs: dict[str, Any] | None = None
    ) -> None:
        self.uploads.append(key)


def test_copy_does_not_prefix_the_key_twice(tmp_path: Path) -> None:
    """`copy()` 里 key 已经归一化过，别再交给会二次加前缀的 `exists()`。

    配了 `S3_ARCHIVE_PREFIX`（或 shared 模式带命名空间）时，旧写法 head 查的是
    `archive/archive/...` → 恒不存在，「已存在且摘要不符则拒绝覆盖」那条协议
    在这类部署下直接失效，而且是静默的。
    """
    client = _RecordingClient()
    storage = S3ArchiveStorage(
        settings=_settings(archive_bucket="arc", archive_prefix="archive")
    )
    storage._client = client
    source = tmp_path / "video.mp4"
    source.write_bytes(b"x" * 1024)

    storage.copy(source, "catalog/blobs/a.mp4")

    assert client.heads == ["archive/catalog/blobs/a.mp4"]
    assert client.uploads == ["archive/catalog/blobs/a.mp4"]


def test_s3_client_passes_signature_and_addressing_to_botocore() -> None:
    """OSS 兼容：签名版本与寻址风格必须传到 botocore Config，不再写死 s3v4+path。"""
    reset_client_cache()
    seen: dict[str, Any] = {}

    def factory(*args: Any, **kwargs: Any) -> dict[str, Any]:
        seen.update(kwargs)
        return {"args": args}

    s3_client(
        endpoint="https://s3.oss-cn-guangzhou.aliyuncs.com",
        access_key="key",
        secret_key="secret",
        region="cn-guangzhou",
        use_ssl=True,
        verify=True,
        signature_version="s3",
        addressing_style="virtual",
        factory=factory,
    )
    config = seen["config"]
    assert config.signature_version == "s3"
    assert config.s3 == {"addressing_style": "virtual"}
    reset_client_cache()


def test_forbid_overwrite_client_injects_oss_header() -> None:
    """条件写专用 client 在 PutObject 发出前注入 OSS 原生禁止覆盖头。"""
    reset_client_cache()
    registered: dict[str, Any] = {}

    class _Events:
        def register(self, name: str, handler: Any) -> None:
            registered[name] = handler

    class _Client:
        meta = SimpleNamespace(events=_Events())

    client = s3_client(
        endpoint="https://s3.oss-cn-guangzhou.aliyuncs.com",
        access_key="key",
        secret_key="secret",
        region="cn-guangzhou",
        use_ssl=True,
        verify=True,
        signature_version="s3",
        addressing_style="virtual",
        forbid_overwrite=True,
        factory=lambda *a, **k: _Client(),
    )
    assert isinstance(client, _Client)
    request = SimpleNamespace(headers={})
    registered["before-sign.s3.PutObject"](request)
    assert request.headers["x-oss-forbid-overwrite"] == "true"
    reset_client_cache()


class _CasClient:
    """只记调用参数的假 CAS client。"""

    def __init__(self, error: Exception | None = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self.error = error

    def put_object(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return {}


def test_archive_create_uses_if_none_match_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("infra.archive.s3.boto3.client", lambda *a, **k: object())
    storage = S3ArchiveStorage(settings=_settings(archive_bucket="arc"))
    cas = _CasClient()
    storage._cas_client = cas
    assert storage.create("catalog/v1.json", {"v": 1}) is True
    assert cas.calls[0]["IfNoneMatch"] == "*"
    reset_client_cache()


def test_archive_create_forbid_overwrite_mode_omits_if_none_match(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from botocore.exceptions import ClientError

    monkeypatch.setattr("infra.archive.s3.boto3.client", lambda *a, **k: object())
    storage = S3ArchiveStorage(
        settings=_settings(archive_bucket="arc", conditional_write="oss-forbid-overwrite")
    )
    cas = _CasClient()
    storage._cas_client = cas
    assert storage.create("catalog/v1.json", {"v": 1}) is True
    assert "IfNoneMatch" not in cas.calls[0]

    exists = ClientError(
        {
            "Error": {"Code": "FileAlreadyExists", "Message": "exists"},
            "ResponseMetadata": {"HTTPStatusCode": 409},
        },
        "PutObject",
    )
    storage._cas_client = _CasClient(error=exists)
    assert storage.create("catalog/v1.json", {"v": 1}) is False
    reset_client_cache()


def test_archive_create_default_mode_does_not_treat_generic_409_as_exists(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """默认 if-none-match 模式：无关的 409 不能被静默当成「已存在」。"""
    from botocore.exceptions import ClientError

    monkeypatch.setattr("infra.archive.s3.boto3.client", lambda *a, **k: object())
    storage = S3ArchiveStorage(settings=_settings(archive_bucket="arc"))
    conflict = ClientError(
        {
            "Error": {"Code": "OperationAborted", "Message": "busy"},
            "ResponseMetadata": {"HTTPStatusCode": 409},
        },
        "PutObject",
    )
    storage._cas_client = _CasClient(error=conflict)
    with pytest.raises(UpstreamError):
        storage.create("catalog/v1.json", {"v": 1})
    reset_client_cache()
