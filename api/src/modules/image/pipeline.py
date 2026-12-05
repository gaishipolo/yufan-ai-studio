"""生图流水线：把 `image_jobs` 表适配到通用生成框架。

生图供应商有两类形态，这个文件对两者都成立：

- **同步**（Agnes）：`submit` 直接返回终态，框架不轮询，`mark_progress` 不会被调用；
- **异步**：返回任务 ID，框架按节奏轮询并写进度。

所以 Store 的七个方法要按「异步」的完整语义实现——同步供应商只是用不到其中几个。
"""

from __future__ import annotations

import ipaddress
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import ClassVar
from urllib.parse import urljoin, urlparse

import httpx
from sqlalchemy import case, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.library_text import inject_text_refs
from core.logging import get_logger
from core.naming import generated_file_name
from core.ports.library_ingest import IngestRequest
from core.ports.library_lookup import LibraryAssetKind
from core.ports.org_directory import user_names
from db.clock import now_expr
from db.guarded_update import update_unless_terminal, update_with_predicate
from generation.pipeline import register_pipeline
from generation.spec import (
    STATUS_FAILED,
    STATUS_QUEUED,
    STATUS_RUNNING,
    STATUS_SUCCEEDED,
    GenerationRecord,
)
from infra import get_storage
from infra.ai.base import Capability, GenerationRequest, PollCapable
from infra.driver_config import DriverSettings, driver_config
from infra.env_settings import vendor_settings
from infra.media_channel import (
    MediaChannel,
    declared_channels,
    preferred_channels,
    record_channel_fallbacks,
    summarize_channels,
)
from infra.reference_inline import IMAGE_MIME_BY_SUFFIX, prepare_inline_payloads
from modules.image.models import ImageJob

logger = get_logger(__name__)

KIND_IMAGE = "image"

# 一旦记录进入终态，只有业务侧的 `ImageService.retry()` 能复位。
# 框架里任何迟到的提交/轮询回调都不许把它覆盖回去（R11-02 现象 C）。
_TERMINAL = frozenset({STATUS_SUCCEEDED, STATUS_FAILED})

# 成图落盘的下载策略。没配 IMAGE_ASSET_ALLOWED_HOSTS 时只挡**非公网 IP 字面量**
# 与明显的内网域名：任意公网域名（含解析到内网的 nip.io 之类）仍会放行，
# 因为它不解析 DNS。生产环境必须配白名单，`ensure_prod_driver_settings`
# 会在启动期断言（R12-04）。
_ALLOWED_IMAGE_TYPES = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
}
_MAX_REDIRECTS = 2
_CHUNK = 64 * 1024

# 参考图单张上限，与 `ImageService.MAX_REFERENCE_BYTES` 同一数值。
# 受理前已经拦过一次，这里再拦是防「受理后资产被换掉 / 记录被手改」把 worker
# 的内存打爆——读的是整段字节，几十 MB 的图会连 base64 一起翻三倍。
MAX_REFERENCE_BYTES = 6 * 1024 * 1024

# 供应商只认这几种（与 `ImageService` 的白名单一致）。**实现在 `infra/`**：
# 视频链也要把参考素材内联成 data URI，两条链共用同一份白名单与体积上限，
# 各写一份迟早漂移（多一个后缀、少一个上限，用户只在提交时才发现）。
REFERENCE_MIME_BY_SUFFIX = IMAGE_MIME_BY_SUFFIX

# 这条链的**落地能力**：框架侧只有「内联」一种实现（读字节 → base64 data URI）。
#
# 供应商声明了别的通道也没用 —— 没有实现就不能兑现，只能报错，不能静默丢素材。
# （视频链多两条：OSS 与工作区都是「不内联、素材留给物化器」那条路。）
_SUPPORTED_CHANNELS = frozenset({MediaChannel.BASE64})
_BLOCKED_HOSTNAMES = frozenset(
    {"localhost", "metadata", "metadata.google.internal", "instance-data"}
)
_BLOCKED_SUFFIXES = (".localhost", ".internal", ".local", ".localdomain")


class ImageAssetSettings(DriverSettings):
    """成图落盘的部署参数（前缀 `IMAGE_ASSET_`）。

    这些是「换部署才变」的驱动参数，按约定放 DriverSettings 而不是 core/config.py
    （手册 §3：驱动自己的配置写在驱动自己的文件里）。
    """

    model_config = driver_config("IMAGE_ASSET")

    # 生产环境必须显式给出供应商 CDN 域名，不许依赖黑名单兜底
    prod_required_fields: ClassVar[tuple[str, ...]] = ("allowed_hosts",)

    # 逗号分隔的域名白名单；留空时只拒绝非公网 IP 字面量与明显的内网域名
    allowed_hosts: str = ""
    max_bytes: int = 20 * 1024 * 1024
    # 这是**下载**超时，不是提交耗时，所以不声明 submit_budget_for
    timeout_sec: float = 60.0


# 与入库白名单、供应商配置共用同一套 revision 缓存：三处口径一致，
# 经配置接口改一次就全链路生效，不存在「这里改了那里没改」。
get_image_asset_settings = vendor_settings(ImageAssetSettings, env_prefix="IMAGE_ASSET")


class ImageJobStore:
    """`image_jobs` ↔ `GenerationRecord` 的映射。不负责 commit，由框架统一提交。"""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def _get(self, record_id: str) -> ImageJob | None:
        return await self.session.get(ImageJob, record_id)

    @staticmethod
    def _to_record(job: ImageJob) -> GenerationRecord:
        return GenerationRecord(
            id=job.id,
            kind=KIND_IMAGE,
            model=job.model_id or job.model,
            # `{{Text N}}` 在这里一次性展开成正文，用的是受理期冻结的快照。
            # 重试 / 启动恢复都从本方法重建记录，拿到的是同一段文字；
            # `job.prompt` 本身仍保留用户写的占位符，历史页才能原样展示。
            prompt=inject_text_refs(job.prompt, job.text_refs),
            status=job.status,
            owner_id=job.owner_id,
            params={**job.params, "size": job.size, "count": job.count},
            # 装的是**对象 key**，由 `build_request` 读字节转成 Data URI；
            # 别把它当成能直接交给供应商的地址（我们的取件链接是私签的）
            reference_urls=tuple(
                item["storageKey"] for item in job.references if item.get("storageKey")
            ),
            # 快照里声明了参考图、却解析不出可用的存储键：提交必须拒绝。
            # 静默丢成纯文生图，用户会付费拿到一张与素材无关的图。
            input_error=_reference_snapshot_error(job),
            external_id=job.external_id,
            progress=job.progress,
            output_url=job.output_url,
            cover_url=job.cover_url or None,
            error=job.error_message,
            created_at=job.created_at,
            # 模板快照原样带出：计费事件按 `(key, version)` 归并，缺了只能算「无模板」。
            # 版本列是整数，计费契约里版本一律是字符串，在这里统一转换一次。
            template_key=job.template_key,
            template_version=(
                None if job.template_version is None else str(job.template_version)
            ),
            template_name=job.template_name,
            # 与 task 同口径：本轮起点由 `started_at` 决定，不由创建时间决定
            timeout_started_at=job.started_at,
            submit_attempts=job.submit_attempts,
            submit_mode=job.submit_mode,
        )

    async def load(self, record_id: str) -> GenerationRecord | None:
        job = await self._get(record_id)
        return None if job is None else self._to_record(job)

    async def list_unfinished(
        self,
        session: AsyncSession,
        limit: int | None = None,
        *,
        stale_after_sec: int | None = None,
    ) -> Sequence[GenerationRecord]:
        """框架恢复器用的可选钩子：捞未终态记录（`generation/recovery.py`）。

        按创建时间排序并以主键收尾，分页边界才稳定；`limit` 下推到 SQL，
        供应商故障后不会因为堆积把整张表读进内存。`stale_after_sec` 用于
        周期巡检：只捞超过该秒数没有写入的记录。启动恢复传 `limit=None`
        （不截断），周期巡检传批次上限。
        """
        stmt = select(ImageJob).where(
            ImageJob.status.in_((STATUS_QUEUED, STATUS_RUNNING))
        )
        if stale_after_sec is not None:
            cutoff = datetime.now(tz=UTC) - timedelta(seconds=max(0, stale_after_sec))
            stmt = stmt.where(ImageJob.updated_at < cutoff)
        stmt = stmt.order_by(ImageJob.created_at, ImageJob.id)
        if limit is not None:
            stmt = stmt.limit(limit)
        rows = (await session.scalars(stmt)).all()
        return [self._to_record(row) for row in rows]

    async def mark_submitting(self, record_id: str) -> bool:
        """调用供应商前落一次「提交意图」，崩在中途时重启能识别出来。

        同时记下 `started_at`：巡检按「什么时候开始提交」判陈旧，
        才不会把排队很久、其实刚开始干活的任务当成孤儿（见 maintenance）。

        **CAS：`submit_attempts` 必须是 0 才写**。租约过期后两个 worker 会同时
        接手同一行；没有这个谓词，两边都能抢到提交权 → 各调一次
        `provider.submit()` → 双计费。
        """
        return await update_with_predicate(
            self.session,
            ImageJob,
            record_id,
            {
                "submit_attempts": ImageJob.submit_attempts + 1,
                "started_at": datetime.now(tz=UTC),
            },
            ImageJob.status.not_in(tuple(_TERMINAL)),
            ImageJob.submit_attempts == 0,
        )

    async def clear_submit_attempt(self, record_id: str) -> bool:
        return await update_unless_terminal(
            self.session,
            ImageJob,
            record_id,
            _TERMINAL,
            {"submit_attempts": 0},
        )

    @staticmethod
    def _snapshot_submit_mode(job: ImageJob) -> str | None:
        """提交成功时把供应商形态写进记录，恢复时不必再解释当前模型目录。

        取不到就留 NULL：恢复器对无快照的老记录按「不能续查」处理，
        宁可让人核对，也不猜一个可能把记录判死的答案。
        """
        from infra import get_model_router

        model = job.model_id or job.model
        try:
            router = get_model_router()
            if router.resolve(model) is None:
                return None
            provider = router.provider_for(model)
        except Exception:  # noqa: BLE001 - 快照是增强，不能让一次成功提交失败
            return None
        return "async" if isinstance(provider, PollCapable) and provider.supports_poll else "sync"

    async def mark_submitted(self, record_id: str, external_id: str) -> bool:
        job = await self.session.get(ImageJob, record_id)
        if job is None:
            return False
        return await update_unless_terminal(
            self.session,
            ImageJob,
            record_id,
            _TERMINAL,
            {
                "external_id": external_id,
                "status": STATUS_RUNNING,
                # 本轮起点由**数据库时钟**写（见 `db/clock.py`）。
                "started_at": now_expr(),
                "progress": case(
                    (ImageJob.progress < 1, 1),
                    else_=ImageJob.progress,
                ),
                # 提交意图已完成使命，必须复位：否则后续任何失败后的重试
                # 都会被误判成「提交结果未知」而拒绝重提
                "submit_attempts": 0,
                "submit_mode": self._snapshot_submit_mode(job),
            },
        )

    async def set_external_id(self, record_id: str, external_id: str) -> bool:
        """回填提交凭证（崩溃恢复用；语义见 `generation/store.py::ExternalIdRecoverable`）。

        与 `mark_submitted` 只差一处，**但很关键**：这里**不复位**
        `submit_attempts` —— 回填说明「上游可能真的已经受理并计费」，复位就等于
        把这次提交当成没发生过，后续失败会重新提交（重复计费）。

        顺带落 `submit_mode` 快照（**仅当还没有快照时**）：否则「能不能续查」只能靠
        当前模型目录反推，模型下线时结论会翻转。

        落的是 `"async"` 而不是目录解析结果 —— 台账能给出凭证的前提就是「这次提交有
        独立任务号」，即异步形态（`kit/submission_guard.py::
        find_recoverable_external_id` 只回填这种行）→ 这里的信息比目录权威。
        已有快照不动：它说明「这条记录提交时的形态」已定，不能被今天的目录覆盖。
        """
        return await update_unless_terminal(
            self.session,
            ImageJob,
            record_id,
            _TERMINAL,
            {
                "external_id": external_id,
                "status": STATUS_RUNNING,
                # 本轮起点由**数据库时钟**写（见 `db/clock.py`）。
                "started_at": now_expr(),
                "progress": case(
                    (ImageJob.progress < 1, 1),
                    else_=ImageJob.progress,
                ),
                "submit_mode": case(
                    (ImageJob.submit_mode.is_(None), "async"),
                    else_=ImageJob.submit_mode,
                ),
            },
        )

    async def mark_progress(self, record_id: str, progress: int) -> bool:
        next_progress = case(
            (ImageJob.progress < progress, progress),
            else_=ImageJob.progress,
        )
        return await update_unless_terminal(
            self.session,
            ImageJob,
            record_id,
            _TERMINAL,
            {
                "progress": case((next_progress > 99, 99), else_=next_progress),
                "status": STATUS_RUNNING,
            },
        )

    async def extend_deadline(self, record_id: str) -> bool:
        """上游还在排队：把墙钟起点挪到现在（与 task / model_driver 同口径）。

        图片供应商目前不回报 queued，但一旦某家开始回报，没有这个能力就会
        把正常排队的任务误判成「生成超时」。
        """
        return await update_unless_terminal(
            self.session,
            ImageJob,
            record_id,
            _TERMINAL,
            {"started_at": now_expr()},
        )

    async def mark_succeeded(
        self,
        record_id: str,
        *,
        output_url: str | None,
        cover_url: str | None,
        progress: int = 100,
    ) -> bool:
        values: dict[str, object] = {
            "status": STATUS_SUCCEEDED,
            "progress": 100,
            "output_url": output_url,
            "error_message": None,
            "finished_at": datetime.now(tz=UTC),
        }
        # 图片的封面就是它自己；供应商没给 cover 时不要用旧的空串覆盖
        if cover_url:
            values["cover_url"] = cover_url
        return await update_unless_terminal(
            self.session, ImageJob, record_id, _TERMINAL, values
        )

    async def mark_failed(self, record_id: str, error: str) -> bool:
        return await update_unless_terminal(
            self.session,
            ImageJob,
            record_id,
            _TERMINAL,
            {
                "status": STATUS_FAILED,
                "error_message": error,
                "finished_at": datetime.now(tz=UTC),
            },
        )


def _allowed_hosts(raw: str) -> frozenset[str]:
    return frozenset(item.strip().lower() for item in raw.split(",") if item.strip())


def _validate_asset_url(url: str, allowed: frozenset[str]) -> None:
    """下载前校验 URL；每一跳重定向都要重新过一遍这个函数。

    URL 完全来自供应商响应体，而 `AGNES_BASE_URL` 本身是运维可配的环境变量——
    配置指错、上游被劫持、响应被篡改都能把它变成 SSRF 入口（手册 §5.6③）。
    """
    parts = urlparse(url)
    if parts.scheme not in ("https", "http"):
        raise ValueError(f"成图地址协议不可用：{parts.scheme!r}")
    host = (parts.hostname or "").lower()
    if not host:
        raise ValueError("成图地址缺少 host")

    if allowed:
        if host not in allowed:
            raise ValueError(f"成图地址 host 不在白名单 IMAGE_ASSET_ALLOWED_HOSTS 里：{host}")
        return

    # 没配白名单时的兜底：只拒绝**非公网** IP 字面量（环回 / 内网 /
    # 链路本地 / 元数据地址）；公网 IP 字面量与任意公网域名仍会放行，
    # 且这里不解析 DNS，域名解析到内网时拦不住。生产必须配白名单。
    try:
        addr = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        addr = None
    if addr is not None and (
        addr.is_private or addr.is_loopback or addr.is_link_local or not addr.is_global
    ):
        raise ValueError(f"成图地址指向非公网 IP：{host}")
    if host in _BLOCKED_HOSTNAMES or host.endswith(_BLOCKED_SUFFIXES):
        raise ValueError(f"成图地址指向内网域名：{host}")


def _has_magic(data: bytes, suffix: str) -> bool:
    """按文件魔数确认内容，别把一段 HTML / 内部文本当图片存进自己的盘。"""
    if suffix == ".png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if suffix == ".jpg":
        return data.startswith(b"\xff\xd8\xff")
    if suffix == ".webp":
        return len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    return False


_REFERENCE_SNAPSHOT_BROKEN = (
    "参考图快照损坏（缺少存储键），无法按参考图生成；"
    "请移除参考图后重试。本次未提交供应商，不产生费用"
)


def _reference_snapshot_error(job: ImageJob) -> str | None:
    """快照里声明了参考图、却没有一条能用的存储键 → 拒绝提交。

    读路径（列表出参）继续宽容：`parse_references_json` 仍按空处理，历史页
    不该因为一条脏行 500。但提交输入不能静默降级成纯文生图。
    """
    if not job.reference_json:
        return None
    items = job.references
    if not items or any(not item.get("storageKey") for item in items):
        return _REFERENCE_SNAPSHOT_BROKEN
    return None


async def _reference_data_uris(record: GenerationRecord) -> tuple[tuple[str, ...], str]:
    """按**供应商声明的通道**把参考图交给上游。

    为什么不直接把素材的取件链接交给供应商：那是**私签**地址，几分钟就过期，
    本机的存储供应商根本访问不到。模板链（百炼）能让供应商自己去拉，是因为
    供应商**签发**了上传凭据（见 `drivers/bailian.py`）；Agnes 只有
    `extra_body.image` 一个入口，接受公网 URL 或 Data URI，于是只剩内联一条路。

    `record.reference_urls` 里装的是我们存储上的**对象 key**（见
    `ImageJobStore._to_record`），不是可直接交出去的地址——名字沿用框架的
    `reference_urls` 是因为「参考素材的位置」这个概念两条链一致，别被名字骗了。

    读失败就抛：参考图是提交输入，静默退化成纯文生图会让用户拿到一张
    完全不相关的图，而记录里写着「用过参考图」。

    ## 为什么现在按声明分流

    以前这条链把参考图**写死**成无条件内联，供应商声明的通道在这条链上完全
    不生效 —— 声明形同虚设，而且一旦驱动声明了别的通道，它会静默走错通道
    （参考图被悄悄丢掉，用户看到的是「图没生效」）。现在改成：驱动说清走哪条
    通道，这条链按声明走；这条链没有该通道的落地实现就直接报错，不静默丢素材。
    """
    from infra import get_model_router

    provider = get_model_router().provider_for(record.model)
    references, plans = await prepare_inline_payloads(
        record.reference_urls,
        accepted=declared_channels(provider),
        preferred=preferred_channels(provider),
        supported=_SUPPORTED_CHANNELS,
        mime_by_suffix=REFERENCE_MIME_BY_SUFFIX,
        max_bytes=MAX_REFERENCE_BYTES,
    )
    await record_channel_fallbacks(plans, target_id=record.id, actor_id=record.owner_id)
    # 第二个返回值是**本次实际走的通道**（逐素材选路结果的汇总）—— 提交台账要落它。
    return references, summarize_channels(plans)


def _with_suffix(name: str, stored: str) -> str:
    """给草稿名补上**文件本身**的后缀。

    界面上显示会剥掉后缀（前端 `displayName`），但库里存的名字要有：打包下载
    拿 `name` 当条目名，缺后缀的文件双击打不开。后缀只认 `stored` 的（那是真实
    产物的格式），用户给的名字里带什么后缀都不算数。
    """
    suffix = Path(stored.split("?", 1)[0]).suffix
    base = Path(name).stem if Path(name).suffix else name
    return f"{base}{suffix}" if suffix else base


@register_pipeline
class ImageGenerationPipeline:
    kind = KIND_IMAGE
    capability = Capability.IMAGE

    # 历史记录必须按**当次那条记录**的模型找回原供应商。模型被下线 / 改名
    # 之后，路由的兜底会把任务悄悄打到另一家：产物风格、单价、合规口径
    # 全变，日志里还看不出异常——用户看到的只是「又出了一张图」。
    # 声明式开关，怎么找供应商仍然只有 `ModelRouter` 一处实现。
    strict_model = True

    # 模型从目录里消失 = 这条记录不可能再有结果 → 当场判失败，
    # 不许退避重试到超时（用户最后只看到「生成超时」，指不出真正原因）。
    fail_on_model_gone = True

    def store(self, session: AsyncSession) -> ImageJobStore:
        return ImageJobStore(session)

    async def list_unfinished(
        self,
        session: AsyncSession,
        limit: int | None = None,
        *,
        stale_after_sec: int | None = None,
    ) -> Sequence[GenerationRecord]:
        """框架恢复器的可选钩子：SQL 仍由 Store 负责，pipeline 只做转发。"""
        return await self.store(session).list_unfinished(
            session, limit, stale_after_sec=stale_after_sec
        )

    async def build_request(self, record: GenerationRecord) -> GenerationRequest:
        if record.input_error:
            # 一个请求都没发出；runner 会清掉提交意图并把原因落到记录上。
            raise RuntimeError(record.input_error)
        references, channel_used = await _reference_data_uris(record)
        return GenerationRequest(
            capability=self.capability,
            model=record.model,
            prompt=record.prompt,
            params=record.params,
            reference_urls=references,
            request_id=record.id,
            channel_used=channel_used,
        )

    async def archive_request(
        self, session: AsyncSession, record: GenerationRecord, stored: str
    ) -> IngestRequest:
        """把一条成功的生图记录翻译成「入草稿箱」的请求（可选钩子）。

        `stored` 是 `persist_output` 的产物：落盘成功时是对象 key，落盘失败时
        仍是供应商的签名地址。两种都照实转交——入库方按 `storageKey` 零拷贝、
        按 `sourceUrl` 现取现存，签名地址因此不会作为「库里的图」留在库里。

        名字取作业名（用户建任务时填的那个），不带参数名进快照：`record.params`
        是直接发给供应商的请求体，往里面塞 `name` 会变成供应商收到的多余字段。
        """
        job = await session.get(ImageJob, record.id)
        # 名字用「作者-生成时间」而不是作业名：作业名是从提示词派生的，模板生成的
        # 那张图会直接叫「{{Text 1}}」（见 `core.naming`）。作者名走组织目录端口，
        # 生图模块不 import 身份模块。
        author = (await user_names(session, [record.owner_id])).get(record.owner_id, "")
        name = generated_file_name(
            author,
            (job.finished_at or job.created_at) if job is not None else None,
        )
        is_url = stored.startswith(("http://", "https://"))
        # 额外参数（quality / seed…）一并留档：资产详情里的「生成参数」要能还原
        # 当时到底怎么出的图，只留 size / count 的话复现不出来
        extra = {key: value for key, value in record.params.items() if key not in ("size", "count")}
        return IngestRequest(
            source_module=KIND_IMAGE,
            source_task_id=record.id,
            # 幂等键要带上**供应商任务号**，不能只用作业 id：
            # 同一个作业可以「重试」出另一张图（重试会清空 external_id 重投），
            # 只用 `image:{id}` 的话重试后新图会被幂等判成「已经入过库」，
            # 草稿箱里永远停着上一版的图。同一跳轮询重复回调时 external_id
            # 不变，仍然是同一行。
            source_key=f"{KIND_IMAGE}:{record.id}:{record.external_id or 'v0'}",
            kind=LibraryAssetKind.IMAGE,
            owner_id=record.owner_id,
            name=_with_suffix(name, stored),
            storage_key="" if is_url else stored.lstrip("/"),
            source_url=stored if is_url else "",
            generation={
                **extra,
                "model": record.model,
                "prompt": record.prompt,
                "size": job.size if job is not None else record.params.get("size"),
                "count": job.count if job is not None else record.params.get("count"),
                # 参考图只记资产 id 与张数：资产详情里的「生成参数」要能说清
                # 「这张图是照着哪几张做的」，但 Data URI 动辄几 MB，不能进参数块
                "referenceLibraryIds": (
                    [item["assetId"] for item in job.references] if job is not None else []
                ),
            },
        )

    async def persist_output(self, record_id: str, url: str) -> str:
        """把成图落到自己的存储上，返回**对象 key**（不是 URL）。

        `generation.runner` 在落结果前会调这个可选的钩子；没有它，
        `output_url` 存的就是供应商签名地址——几小时后前端开始出现裂图，
        而失败表现是「历史页图片加载不出来」，离真正原因很远。

        返回值是 key 而不是 `url_for()` 的产物：落库地址一旦带上网址形态，
        换存储驱动（本地 → s3 → OSS）时存量链接会整批失联。地址在出参时按
        当前驱动现签，见 `infra.artifacts`。

        下载失败由框架兜底（保留原 URL 并记日志），因为**下载失败不该把一次
        成功的生成改成失败**。这里的 host 白名单 / 禁重定向 / 大小上限 / 魔数
        校验都是同一条原则：宁可退回原图，也不要把不可信的外部响应写进自己的盘。
        """
        if url.startswith("/"):
            return url  # 已经是自己的相对地址（重放/演示数据），不重复搬运
        # 其余一律交给 _validate_asset_url：ftp://、file:// 之类不能被当成
        # 「自己的地址」直接返回，那等于跳过协议校验。

        config = get_image_asset_settings()
        allowed = _allowed_hosts(config.allowed_hosts)
        current = url

        async with httpx.AsyncClient(
            timeout=config.timeout_sec, follow_redirects=False
        ) as client:
            for hop in range(_MAX_REDIRECTS + 1):
                _validate_asset_url(current, allowed)
                async with client.stream("GET", current) as response:
                    if response.is_redirect:
                        location = response.headers.get("location", "")
                        if not location:
                            raise ValueError("成图下载地址返回了空的重定向目标")
                        # 每一跳都会重新过一遍 host 校验，不接受「初始可信 → 302 到内网」
                        current = urljoin(current, location)
                        continue

                    response.raise_for_status()
                    raw_type = (
                        response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                    )
                    suffix = _ALLOWED_IMAGE_TYPES.get(raw_type)
                    if suffix is None:
                        raise ValueError(f"成图 content-type 不在白名单：{raw_type!r}")

                    chunks: list[bytes] = []
                    total = 0
                    async for chunk in response.aiter_bytes(chunk_size=_CHUNK):
                        total += len(chunk)
                        if total > config.max_bytes:
                            raise ValueError(
                                f"成图超过 IMAGE_ASSET_MAX_BYTES（{config.max_bytes}）"
                            )
                        chunks.append(chunk)
                    data = b"".join(chunks)
                    if not data or not _has_magic(data, suffix):
                        raise ValueError("成图内容与其 content-type 的魔数不符")

                key = f"images/{record_id}{suffix}"
                await get_storage().put(key, data, raw_type)
                logger.info(
                    "成图已落盘 id=%s key=%s bytes=%d hops=%d", record_id, key, len(data), hop
                )
                return key

        raise ValueError(f"成图下载地址重定向超过 {_MAX_REDIRECTS} 跳")


__all__ = [
    "KIND_IMAGE",
    "ImageAssetSettings",
    "ImageGenerationPipeline",
    "ImageJobStore",
    "get_image_asset_settings",
]
