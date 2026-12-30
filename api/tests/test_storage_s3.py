"""S3 驱动的协议行为测试：不连真实对象存储，避免 CI 依赖容器。

真实 S3/MinIO 的连通性由部署后冒烟覆盖；这里只守「调用形状、key 规范化、
异常包装、摘要计算」这些改驱动时最容易写错的地方。
"""

from __future__ import annotations

import hashlib
import io
from pathlib import Path
from typing import Any

import pytest

from infra.storage.base import StorageError
from infra.storage.s3 import S3Settings, S3Storage


class _FakeClient:
    """只实现驱动实际用到的方法，签名与 boto3 保持一致（关键字参数）。"""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.presigned: list[str] = []

    def put_object(self, *, Bucket: str, Key: str, Body: bytes, ContentType: str) -> None:
        self.objects[Key] = Body

    def head_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:
        if Key not in self.objects:
            from botocore.exceptions import ClientError

            raise ClientError(
                {"Error": {"Code": "404"}, "ResponseMetadata": {"HTTPStatusCode": 404}},
                "HeadObject",
            )
        return {"ContentLength": len(self.objects[Key])}

    def get_object(self, *, Bucket: str, Key: str, Range: str | None = None) -> dict[str, Any]:
        data = self.objects[Key]
        if Range:
            _unit, _, spec = Range.partition("=")
            start_text, _, end_text = spec.partition("-")
            start = int(start_text) if start_text else 0
            end = int(end_text) if end_text else len(data) - 1
            data = data[start : end + 1]
        return {"Body": io.BytesIO(data)}

    def delete_object(self, *, Bucket: str, Key: str) -> None:
        self.objects.pop(Key, None)

    def upload_file(
        self, path: str, bucket: str, key: str, ExtraArgs: dict[str, str] | None = None
    ) -> None:
        self.objects[key] = Path(path).read_bytes()

    def generate_presigned_url(self, operation: str, *, Params: dict, ExpiresIn: int) -> str:
        url = f"http://minio/{Params['Bucket']}/{Params['Key']}?op={operation}&t={ExpiresIn}"
        self.presigned.append(url)
        return url


def _build(monkeypatch: pytest.MonkeyPatch, bucket: str = "media") -> tuple[S3Storage, _FakeClient]:
    fake = _FakeClient()
    monkeypatch.setattr("infra.storage.s3.boto3.client", lambda *a, **k: fake)
    settings = S3Settings(
        bucket=bucket,
        endpoint="http://127.0.0.1:9000",
        access_key="ak",
        secret_key="sk",
    )
    return S3Storage(settings), fake


def test_put_and_get_roundtrip(monkeypatch: pytest.MonkeyPatch) -> None:
    storage, fake = _build(monkeypatch)

    url = asyncio_run(storage.put("assets/a.png", b"hello", "image/png"))

    assert url == "http://127.0.0.1:9000/media/assets/a.png"
    assert fake.objects["assets/a.png"] == b"hello"
    assert asyncio_run(storage.get("assets/a.png")) == b"hello"


def test_put_file_returns_sha256(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    storage, fake = _build(monkeypatch)
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"binary-body")

    digest = asyncio_run(storage.put_file("library/clip.mp4", source, "video/mp4"))

    assert digest == hashlib.sha256(b"binary-body").hexdigest()
    assert fake.objects["library/clip.mp4"] == b"binary-body"


def test_delete_is_idempotent(monkeypatch: pytest.MonkeyPatch) -> None:
    storage, fake = _build(monkeypatch)
    asyncio_run(storage.put("assets/b.png", b"x"))
    asyncio_run(storage.delete("assets/b.png"))
    asyncio_run(storage.delete("assets/b.png"))
    assert "assets/b.png" not in fake.objects


def test_presigned_urls_carry_bucket_and_key(monkeypatch: pytest.MonkeyPatch) -> None:
    storage, fake = _build(monkeypatch)

    upload = asyncio_run(storage.presigned_upload_url("assets/c.png", expires_in=60))
    download = asyncio_run(storage.presigned_download_url("assets/c.png"))

    assert "media/assets/c.png" in upload
    assert "op=put_object" in upload
    assert "op=get_object" in download
    assert len(fake.presigned) == 2


@pytest.mark.parametrize("key", ["", "../etc/passwd", "/./x"])
def test_rejects_illegal_keys(monkeypatch: pytest.MonkeyPatch, key: str) -> None:
    storage, _ = _build(monkeypatch)
    with pytest.raises(StorageError):
        asyncio_run(storage.get(key))


def test_requires_bucket() -> None:
    with pytest.raises(StorageError, match="S3_BUCKET"):
        S3Storage(S3Settings(bucket="", endpoint="http://x", access_key="a", secret_key="b"))


def asyncio_run(coroutine: Any) -> Any:
    """测试内同步执行协程；pytest 用 asyncio_mode=auto，这里只是想少写 async 关键字。"""
    import asyncio

    return asyncio.run(coroutine)


def test_oss_virtual_addressing_and_public_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    """OSS 兼容：virtual 寻址的直链、预签名走对外 endpoint、服务端读写走内网 endpoint。"""
    created: list[tuple[_FakeClient, dict[str, Any]]] = []

    def fake_boto(*args: Any, **kwargs: Any) -> _FakeClient:
        fake = _FakeClient()
        created.append((fake, kwargs))
        return fake

    monkeypatch.setattr("infra.storage.s3.boto3.client", fake_boto)
    settings = S3Settings(
        bucket="media",
        endpoint="https://s3.oss-cn-guangzhou-internal.aliyuncs.com",
        public_endpoint="https://s3.oss-cn-guangzhou.aliyuncs.com",
        access_key="ak",
        secret_key="sk",
        region="cn-guangzhou",
        signature_version="s3",
        addressing_style="virtual",
    )
    storage = S3Storage(settings)

    assert len(created) == 2
    internal_kwargs = created[0][1]
    public_kwargs = created[1][1]
    assert internal_kwargs["endpoint_url"].endswith("-internal.aliyuncs.com")
    assert public_kwargs["endpoint_url"] == "https://s3.oss-cn-guangzhou.aliyuncs.com"
    for kwargs in (internal_kwargs, public_kwargs):
        assert kwargs["config"].signature_version == "s3"
        assert kwargs["config"].s3 == {"addressing_style": "virtual"}

    assert (
        storage.url_for("assets/a.png")
        == "https://media.s3.oss-cn-guangzhou.aliyuncs.com/assets/a.png"
    )

    asyncio_run(storage.presigned_download_url("assets/a.png"))
    assert created[1][0].presigned and not created[0][0].presigned

    asyncio_run(storage.put("assets/a.png", b"x"))
    assert "assets/a.png" in created[0][0].objects
    assert "assets/a.png" not in created[1][0].objects


def test_size_and_iter_range(monkeypatch: pytest.MonkeyPatch) -> None:
    storage, _ = _build(monkeypatch)
    asyncio_run(storage.put("clips/a.mp4", b"0123456789"))

    assert asyncio_run(storage.size("clips/a.mp4")) == 10
    assert asyncio_run(storage.size("clips/missing.mp4")) is None

    async def collect_part() -> bytes:
        chunks = [chunk async for chunk in storage.iter_range("clips/a.mp4", start=2, end=5)]
        return b"".join(chunks)

    assert asyncio_run(collect_part()) == b"2345"

    async def collect_open() -> bytes:
        return b"".join([chunk async for chunk in storage.iter_range("clips/a.mp4", start=7)])

    assert asyncio_run(collect_open()) == b"789"
    # 不带 Range 时仍是完整内容
    assert asyncio_run(storage.get("clips/a.mp4")) == b"0123456789"


def test_rejects_unknown_signature_or_addressing() -> None:
    with pytest.raises(ValueError):
        S3Settings(bucket="b", signature_version="v9")
    with pytest.raises(ValueError):
        S3Settings(bucket="b", addressing_style="weird")


def test_presigned_failures_are_wrapped_as_storage_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """签名失败必须包成 `StorageError`，不能把 botocore 异常放出去。

    `infra/artifacts.py` 的兜底只捕 `StorageError` —— 它要保证「一张图的地址
    算不出来，不该让整个历史列表 500」。botocore 异常穿透过去，这个保证就没了。
    """
    from botocore.exceptions import NoCredentialsError

    storage, fake = _build(monkeypatch)

    def explode(*_args: Any, **_kwargs: Any) -> str:
        raise NoCredentialsError()

    monkeypatch.setattr(fake, "generate_presigned_url", explode)

    import asyncio

    for call in (
        lambda: asyncio.run(storage.presigned_upload_url("a.png")),
        lambda: asyncio.run(storage.presigned_download_url("a.png")),
    ):
        with pytest.raises(StorageError):
            call()


def test_list_objects_uses_v1_marker_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    """列举必须走 v1 `list_objects`（Marker 翻页），不能走 `list_objects_v2`。

    OSS 在 `S3_SIGNATURE_VERSION=s3`（V2 签名）+ virtual 风格下，带
    `continuation-token` 的 ListObjectsV2 请求被拒 `SignatureDoesNotMatch`
    （2026-12-30 生产复现：第一页能过、第二页必败，`library.orphan.gc` 因此
    每小时失败）；同配置 v1 Marker 翻页可读完所有页。
    """
    from datetime import UTC, datetime

    operations: list[str] = []

    class _Paginator:
        def paginate(self, **kwargs: Any) -> Any:
            yield {
                "Contents": [
                    {
                        "Key": "library/blobs/aa/one.png",
                        "Size": 3,
                        "LastModified": datetime(2026, 12, 1, tzinfo=UTC),
                    },
                    {
                        "Key": "library/blobs/bb/two.png",
                        "Size": 4,
                        "LastModified": datetime(2026, 12, 2, tzinfo=UTC),
                    },
                ]
            }

    class _ListClient:
        def get_paginator(self, operation: str) -> _Paginator:
            operations.append(operation)
            return _Paginator()

    monkeypatch.setattr("infra.storage.s3.boto3.client", lambda *a, **k: _ListClient())
    settings = S3Settings(
        bucket="media",
        endpoint="http://127.0.0.1:9000",
        access_key="ak",
        secret_key="sk",
    )
    storage = S3Storage(settings)

    objects = asyncio_run(storage.list_objects("library/blobs/"))

    assert operations == ["list_objects"]
    assert [item.key for item in objects] == [
        "library/blobs/aa/one.png",
        "library/blobs/bb/two.png",
    ]
    assert [item.size for item in objects] == [3, 4]
