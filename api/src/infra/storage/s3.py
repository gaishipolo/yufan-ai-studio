"""S3 / MinIO 对象存储驱动。

用 `boto3` + `asyncio.to_thread`，不用 `aioboto3`：`archive_service` 里已经是
「同步 IO 丢线程池」的写法，同步 SDK 更成熟；aiobotocore 与 botocore 版本绑定很紧，
升级时容易连带冲突。

key 由调用方决定（`library/**` 归档历史、`assets/**` 新素材），驱动不关心业务分类。
寻址风格与签名版本按部署配置：MinIO 必须 path-style + s3v4；阿里云 OSS 的 S3 兼容
接口只支持 virtual-hosted，且官方文档要求 boto3 用 V2 签名（`s3`）。
`public_endpoint` 用于「服务端走内网 endpoint、预签名地址给浏览器走公网 endpoint」。

已知边界：
- `presigned_upload_url` 直传要求桶配了 CORS PUT；内网 MinIO 默认不带，
  没配之前浏览器会被拦下，退回 `put_file` 走服务端中转。
- `url_for` 假设桶对读公开；私有桶必须用 `presigned_download_url`。
"""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import AsyncIterator
from functools import lru_cache
from pathlib import Path
from typing import Any, ClassVar
from urllib.parse import urlsplit

import boto3
from botocore.exceptions import BotoCoreError, ClientError
from pydantic import field_validator

from core.logging import get_logger
from infra.blob import s3_client
from infra.driver_config import DriverSettings, driver_config
from infra.storage.base import StorageError, StoredObject

logger = get_logger(__name__)


class S3Settings(DriverSettings):
    """S3 部署参数，环境变量前缀 `S3_`。

    `endpoint` 留空表示 AWS 官方；自建 MinIO 填 `http://10.x.x.x:9000`。
    生产必须显式四项，不允许「跑起来才发现写进了某个默认桶」。
    """

    model_config = driver_config("S3")

    # 存储有 local / s3 两个实现：只有 STORAGE_DRIVER=s3 时，下面四项才是必填。
    # 不声明 kind 的话，一个用 local 的生产环境会因为没配 S3_ENDPOINT 而启动失败。
    driver_kind: ClassVar[str] = "storage"
    driver_name: ClassVar[str] = "s3"

    endpoint: str = ""
    bucket: str = ""
    access_key: str = ""
    secret_key: str = ""
    region: str = "us-east-1"
    use_ssl: bool = True
    verify: bool = True
    # MinIO：s3v4 + path；阿里云 OSS：s3（V2 签名）+ virtual
    signature_version: str = "s3v4"
    addressing_style: str = "path"
    # 给浏览器用的对外 endpoint。留空 = 与 endpoint 相同（单 endpoint 部署）。
    # 服务端走内网 endpoint、浏览器走公网 endpoint 时填公网地址：
    # 预签名与 url_for 都用它，服务端读写仍用 endpoint。
    public_endpoint: str = ""

    prod_required_fields: ClassVar[tuple[str, ...]] = (
        "endpoint",
        "bucket",
        "access_key",
        "secret_key",
    )

    @field_validator("signature_version")
    @classmethod
    def _check_signature_version(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in {"s3v4", "s3"}:
            raise ValueError("S3_SIGNATURE_VERSION 只能是 s3v4（MinIO/AWS）或 s3（V2 签名，OSS）")
        return normalized

    @field_validator("addressing_style")
    @classmethod
    def _check_addressing_style(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in {"path", "virtual"}:
            raise ValueError("S3_ADDRESSING_STYLE 只能是 path（MinIO）或 virtual（OSS）")
        return normalized


@lru_cache
def get_s3_settings() -> S3Settings:
    return S3Settings()


def _digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _is_not_found(exc: ClientError) -> bool:
    """S3 / MinIO 的「没有这个 key」。

    按状态码判而不是按 Error.Code 字符串：AWS 回 `NoSuchKey`，有的实现回 `404`，
    老版本 MinIO 对 HEAD 只给 `NotFound`。403 不能算进来——那是权限问题，
    「问不到」与「不存在」混淆过一次就会让对账扫描整批重建。
    """
    response = exc.response or {}
    status = (response.get("ResponseMetadata") or {}).get("HTTPStatusCode")
    code = (response.get("Error") or {}).get("Code")
    return status == 404 or code in {"NoSuchKey", "NotFound", "404"}


class S3Storage:
    def __init__(self, settings: S3Settings | None = None) -> None:
        self.settings = settings or get_s3_settings()
        if not self.settings.bucket:
            raise StorageError("S3_BUCKET 未配置，无法使用 S3 驱动")
        # 与归档通路共用同一个 client：连接参数相同就命中 `infra.blob` 的缓存。
        self._client = s3_client(
            endpoint=self.settings.endpoint,
            access_key=self.settings.access_key,
            secret_key=self.settings.secret_key,
            region=self.settings.region,
            use_ssl=self.settings.use_ssl,
            verify=self.settings.verify,
            signature_version=self.settings.signature_version,
            addressing_style=self.settings.addressing_style,
            factory=boto3.client,
        )
        # 对外（浏览器）endpoint 与对内不同时，预签名要用另一个 client 签，
        # 否则签出来的 Host 是内网地址，浏览器打不开。
        public_endpoint = self.settings.public_endpoint.strip()
        if public_endpoint and public_endpoint.rstrip("/") != self.settings.endpoint.rstrip("/"):
            self._public_client = s3_client(
                endpoint=public_endpoint,
                access_key=self.settings.access_key,
                secret_key=self.settings.secret_key,
                region=self.settings.region,
                use_ssl=self.settings.use_ssl,
                verify=self.settings.verify,
                signature_version=self.settings.signature_version,
                addressing_style=self.settings.addressing_style,
                factory=boto3.client,
            )
        else:
            self._public_client = self._client

    # ------------------------------------------------------------------ 写
    async def put(
        self, key: str, data: bytes, content_type: str = "application/octet-stream"
    ) -> str:
        key = self._key(key)
        try:
            await asyncio.to_thread(
                self._client.put_object,
                Bucket=self.settings.bucket,
                Key=key,
                Body=data,
                ContentType=content_type,
            )
        except (ClientError, BotoCoreError) as exc:
            raise StorageError(f"S3 写入失败（{key}）：{exc}") from exc
        return self.url_for(key)

    async def put_file(
        self, key: str, path: Path, content_type: str = "application/octet-stream"
    ) -> str:
        """分片上传，同时算 sha256；大文件不进内存。"""
        key = self._key(key)
        digest = await asyncio.to_thread(_digest, path)
        try:
            await asyncio.to_thread(
                self._client.upload_file,
                str(path),
                self.settings.bucket,
                key,
                ExtraArgs={"ContentType": content_type},
            )
        except (ClientError, BotoCoreError) as exc:
            raise StorageError(f"S3 写入失败（{key}）：{exc}") from exc
        return digest

    async def delete(self, key: str) -> None:
        """S3 的 delete 对不存在的 key 也返回 204，天然幂等。"""
        key = self._key(key)
        try:
            await asyncio.to_thread(
                self._client.delete_object, Bucket=self.settings.bucket, Key=key
            )
        except (ClientError, BotoCoreError) as exc:
            raise StorageError(f"S3 删除失败（{key}）：{exc}") from exc

    # ------------------------------------------------------------------ 读
    async def exists(self, key: str) -> bool:
        """`head_object`，不读 body。

        只有 `404 / NoSuchKey`（各家实现写法不同，按状态码判最稳）算「不在」；
        403（没权限）、502（网关）必须抛出去——把「问不到」当成「不存在」，
        对账命令会去重建一批其实好好的对象，反而把问题盖住。
        """
        key = self._key(key)

        def _head() -> None:
            self._client.head_object(Bucket=self.settings.bucket, Key=key)

        try:
            await asyncio.to_thread(_head)
        except ClientError as exc:
            if _is_not_found(exc):
                return False
            raise StorageError(f"S3 探测失败（{key}）：{exc}") from exc
        except BotoCoreError as exc:
            raise StorageError(f"S3 探测失败（{key}）：{exc}") from exc
        return True

    async def list_objects(self, prefix: str = "") -> list[StoredObject]:
        """按前缀列出对象；分页交给 boto3 paginator。

        用 v1 `list_objects`（Marker 翻页），**不用** `list_objects_v2`：OSS 在
        `S3_SIGNATURE_VERSION=s3`（V2 签名）+ virtual 风格下，带
        `continuation-token` 的 ListObjectsV2 请求会被拒为 `SignatureDoesNotMatch`
        （2026-12-30 生产复现：直接第一页能过、第二页必败，`library.orphan.gc`
        因此每小时失败；同配置下 v1 的 Marker 翻页可读完全部页）。上层只用到
        `Contents[].Key/Size/LastModified`，v1/v2 同形，返回值不受影响。
        """
        normalized = self._key(prefix) if prefix else ""

        def _list() -> list[StoredObject]:
            paginator = self._client.get_paginator("list_objects")
            found: list[StoredObject] = []
            for page in paginator.paginate(
                Bucket=self.settings.bucket, Prefix=normalized
            ):
                for item in page.get("Contents", []):
                    found.append(
                        StoredObject(
                            key=str(item["Key"]),
                            size=int(item.get("Size") or 0),
                            last_modified=item["LastModified"],
                        )
                    )
            return found

        try:
            return await asyncio.to_thread(_list)
        except (ClientError, BotoCoreError) as exc:
            raise StorageError(f"S3 列举失败（{prefix}）：{exc}") from exc

    async def get(self, key: str) -> bytes:
        key = self._key(key)

        def _read() -> bytes:
            response = self._client.get_object(Bucket=self.settings.bucket, Key=key)
            return response["Body"].read()

        try:
            return await asyncio.to_thread(_read)
        except (ClientError, BotoCoreError) as exc:
            raise StorageError(f"S3 读取失败（{key}）：{exc}") from exc

    def url_for(self, key: str) -> str:
        key = self._key(key)
        base = (self.settings.public_endpoint or self.settings.endpoint).rstrip("/")
        if base:
            if self.settings.addressing_style == "virtual":
                # OSS 只支持虚拟主机风格：https://{bucket}.{endpoint-host}/{key}
                parts = urlsplit(base)
                return f"{parts.scheme}://{self.settings.bucket}.{parts.netloc}/{key}"
            return f"{base}/{self.settings.bucket}/{key}"
        return f"https://{self.settings.bucket}.s3.{self.settings.region}.amazonaws.com/{key}"

    # ------------------------------------------------------------------ 签名
    async def presigned_upload_url(
        self, key: str, *, content_type: str = "application/octet-stream", expires_in: int = 900
    ) -> str:
        key = self._key(key)
        # 与其余五个方法一致：botocore 的异常必须转成 `StorageError`。
        # 不转的话它会穿透到 `infra/artifacts.py` 的 `except StorageError` 之外，
        # 让「这一张图没地址」变成「整个历史列表 500」—— 而那个文件的设计意图
        # 恰恰是「一张图的地址算不出来，不该让整个列表挂掉」。
        try:
            return await asyncio.to_thread(
                self._public_client.generate_presigned_url,
                "put_object",
                Params={
                    "Bucket": self.settings.bucket,
                    "Key": key,
                    "ContentType": content_type,
                },
                ExpiresIn=expires_in,
            )
        except (ClientError, BotoCoreError) as exc:
            raise StorageError(f"S3 上传签名失败（{key}）：{exc}") from exc

    async def presigned_download_url(
        self, key: str, *, expires_in: int = 900, filename: str = ""
    ) -> str:
        key = self._key(key)
        try:
            return await asyncio.to_thread(
                self._public_client.generate_presigned_url,
                "get_object",
                Params={
                    "Bucket": self.settings.bucket,
                    "Key": key,
                    # 远端保存时用这个文件名，而不是 uuid.csv
                    **(
                        {"ResponseContentDisposition": f'attachment; filename="{filename}"'}
                        if filename
                        else {}
                    ),
                },
                ExpiresIn=expires_in,
            )
        except (ClientError, BotoCoreError) as exc:
            raise StorageError(f"S3 下载签名失败（{key}）：{exc}") from exc

    def local_path(self, key: str) -> Path | None:
        """对象在桶里，没有本地路径：调用方应改用 `presigned_download_url` 重定向。

        这也是 S3 版本比本地版本更省的原因——字节不经过应用进程，Range 由对象存储
        自己处理（拖动视频进度条直接命中桶，不需要先下载整个文件）。
        """
        return None

    def iter_chunks(self, key: str, *, chunk_size: int = 1024 * 1024) -> AsyncIterator[bytes]:
        """流式读对象。

        `StreamingBody.read(n)` 是同步阻塞的，所以每一块都要丢线程池；整块 `read()`
        就是 `get()`，那一条已经存在（要全部内容时用它，别用这个）。

        **不额外打 HEAD 做存在性校验**：那要多一次往返，而 key 是我们自己写进去的，
        真丢了属于部署事故。代价是「对象不存在」会在首次迭代时抛——此时 200 已经
        发出去了，前端看到的是连接中断。宁可这样，也不让每次下载都多一跳。
        """
        return self._read_object(self._key(key), chunk_size)

    async def size(self, key: str) -> int | None:
        """HEAD 对象返回字节数；对象不存在（404）返回 None，其他失败抛 StorageError。"""
        key = self._key(key)

        def _head() -> int:
            response = self._client.head_object(Bucket=self.settings.bucket, Key=key)
            return int(response.get("ContentLength") or 0)

        try:
            return await asyncio.to_thread(_head)
        except ClientError as exc:
            if _is_not_found(exc):
                return None
            raise StorageError(f"S3 探测失败（{key}）：{exc}") from exc
        except BotoCoreError as exc:
            raise StorageError(f"S3 探测失败（{key}）：{exc}") from exc

    def iter_range(
        self,
        key: str,
        *,
        start: int = 0,
        end: int | None = None,
        chunk_size: int = 1024 * 1024,
    ) -> AsyncIterator[bytes]:
        """按字节闭区间 [start, end] 流式读对象（HTTP Range 语义）；end=None 读到末尾。"""
        return self._read_object(self._key(key), chunk_size, start=start, end=end)

    async def _read_object(
        self,
        key: str,
        chunk_size: int,
        *,
        start: int = 0,
        end: int | None = None,
    ) -> AsyncIterator[bytes]:
        def _open() -> Any:
            kwargs: dict[str, Any] = {"Bucket": self.settings.bucket, "Key": key}
            if start > 0 or end is not None:
                last = "" if end is None else str(end)
                kwargs["Range"] = f"bytes={start}-{last}"
            return self._client.get_object(**kwargs)["Body"]

        try:
            body = await asyncio.to_thread(_open)
        except (ClientError, BotoCoreError) as exc:
            raise StorageError(f"S3 读取失败（{key}）：{exc}") from exc
        try:
            while True:
                chunk = await asyncio.to_thread(body.read, chunk_size)
                if not chunk:
                    return
                yield chunk
        except (ClientError, BotoCoreError) as exc:
            raise StorageError(f"S3 读取中断（{key}）：{exc}") from exc
        finally:
            # 客户端断开 / 生成器被 close 时都要释放连接，否则连接池会被慢慢耗尽
            await asyncio.to_thread(body.close)

    # ------------------------------------------------------------------ 分块直传（Phase 4.3）
    async def create_multipart_upload(
        self, key: str, *, content_type: str = "application/octet-stream"
    ) -> str:
        key = self._key(key)

        def _create() -> str:
            response = self._client.create_multipart_upload(
                Bucket=self.settings.bucket, Key=key, ContentType=content_type
            )
            return str(response["UploadId"])

        try:
            return await asyncio.to_thread(_create)
        except (ClientError, BotoCoreError) as exc:
            raise StorageError(f"S3 初始化分块上传失败（{key}）：{exc}") from exc

    async def presigned_part_urls(
        self,
        key: str,
        upload_id: str,
        part_numbers: list[int],
        *,
        expires_in: int = 21600,
    ) -> dict[int, str]:
        key = self._key(key)
        out: dict[int, str] = {}
        for number in part_numbers:
            try:
                url = await asyncio.to_thread(
                    self._public_client.generate_presigned_url,
                    "upload_part",
                    Params={
                        "Bucket": self.settings.bucket,
                        "Key": key,
                        "UploadId": upload_id,
                        "PartNumber": int(number),
                    },
                    ExpiresIn=expires_in,
                )
            except (ClientError, BotoCoreError) as exc:
                raise StorageError(f"S3 分块签名失败（{key}#{number}）：{exc}") from exc
            out[int(number)] = str(url)
        return out

    async def list_multipart_parts(self, key: str, upload_id: str) -> list[dict[str, Any]]:
        key = self._key(key)

        def _list() -> list[dict[str, Any]]:
            parts: list[dict[str, Any]] = []
            marker: str | None = None
            while True:
                kwargs: dict[str, Any] = {
                    "Bucket": self.settings.bucket,
                    "Key": key,
                    "UploadId": upload_id,
                }
                if marker:
                    kwargs["PartNumberMarker"] = marker
                response = self._client.list_parts(**kwargs)
                for part in response.get("Parts") or []:
                    parts.append(
                        {
                            "partNumber": int(part["PartNumber"]),
                            "etag": str(part.get("ETag") or ""),
                            "size": int(part.get("Size") or 0),
                        }
                    )
                if not response.get("IsTruncated"):
                    return parts
                marker = str(response.get("NextPartNumberMarker") or "")

        try:
            return await asyncio.to_thread(_list)
        except (ClientError, BotoCoreError) as exc:
            raise StorageError(f"S3 列举分块失败（{key}）：{exc}") from exc

    async def complete_multipart_upload(
        self, key: str, upload_id: str, parts: list[dict[str, Any]]
    ) -> None:
        key = self._key(key)
        payload = [
            {"PartNumber": int(p["partNumber"]), "ETag": str(p["etag"])} for p in parts
        ]

        def _complete() -> None:
            self._client.complete_multipart_upload(
                Bucket=self.settings.bucket,
                Key=key,
                UploadId=upload_id,
                MultipartUpload={"Parts": payload},
            )

        try:
            await asyncio.to_thread(_complete)
        except (ClientError, BotoCoreError) as exc:
            raise StorageError(f"S3 合并分块失败（{key}）：{exc}") from exc

    async def abort_multipart_upload(self, key: str, upload_id: str) -> None:
        key = self._key(key)

        def _abort() -> None:
            self._client.abort_multipart_upload(
                Bucket=self.settings.bucket, Key=key, UploadId=upload_id
            )

        try:
            await asyncio.to_thread(_abort)
        except (ClientError, BotoCoreError) as exc:
            # 已经不存在 / 已完成的中止视为幂等成功，避免清理任务反复失败
            code = str(((exc.response or {}).get("Error") or {}).get("Code") or "")
            if code in {"NoSuchUpload", "InvalidRequest"}:
                return
            raise StorageError(f"S3 取消失败（{key}）：{exc}") from exc

    @staticmethod
    def _key(key: str) -> str:
        normalized = key.strip().lstrip("/")
        if not normalized or any(part in (".", "..") for part in normalized.split("/")):
            raise StorageError(f"非法的对象路径: {key}")
        return normalized


# 驱动解析约定：infra.loader 通过这个名字拿到实现
Driver = S3Storage
