"""浏览器采集插件：纯校验与字段归一化（不依赖数据库与请求上下文）。

登录态与媒体地址只在用户浏览器侧使用：服务端只接收白名单字段（平台、页面地址、
视频编号、标题、作者、固定指标），不接收 Cookie、请求头或 CDN 临时签名地址。
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from core.exceptions import BadRequest

#: 扩展本地生成 32 字节随机密钥的十六进制（64 位小写）。服务端只保存它的 SHA-256。
DEVICE_KEY_RE = re.compile(r"^[a-f0-9]{64}$")
FINGERPRINT_RE = DEVICE_KEY_RE
VIDEO_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,100}$")
AWEME_ID_RE = re.compile(r"^\d{10,30}$")

#: 支持的来源平台 →（展示名, 允许的来源页面域名）。
CAPTURE_PLATFORMS: dict[str, tuple[str, tuple[str, ...]]] = {
    "douyin": ("抖音视频", ("douyin.com", "www.douyin.com")),
    "compass": (
        "罗盘榜单",
        ("compass.jinritemai.com", "compass.jinritemai.douyin.com", "compass.douyin.com"),
    ),
    "qianchuan": ("巨量千川", ("qianchuan.jinritemai.com",)),
    "oceanengine": ("巨量创意", ("cc.oceanengine.com",)),
}

CAPTURE_METRIC_LABELS: dict[str, str] = {
    "cost": "消耗",
    "roi": "ROI",
    "impressions": "展示次数",
    "clicks": "点击次数",
    "orders": "订单数",
    "rank": "榜单名次",
    "pay_amount": "支付金额",
    "views": "观看次数",
    "product_clicks": "商品点击",
    "click_rate": "点击率",
    "conversion_rate": "转化率",
    "completion_rate": "完播率",
    "heat": "热度",
    "likes": "点赞",
    "comments": "评论",
    "shares": "分享",
}
CAPTURE_METRICS = tuple(CAPTURE_METRIC_LABELS)

#: 页面地址里只保留能定位到素材的参数，其余查询串（可能包含会话/追踪参数）一律丢弃。
PAGE_ID_KEYS = (
    "modal_id",
    "modalId",
    "aweme_id",
    "awemeId",
    "video_id",
    "videoId",
    "material_id",
    "materialId",
    # 罗盘短视频详情页需要 video_ref / video_shop_id 才能回到同一条视频
    "video_ref",
    "video_shop_id",
)


def fingerprint_for_key(device_key: str) -> str:
    """设备密钥 → SHA-256 十六进制指纹（与通用版/参考实现一致）。"""
    return hashlib.sha256(device_key.encode("utf-8")).hexdigest()


def is_valid_device_key(value: str) -> bool:
    return bool(DEVICE_KEY_RE.fullmatch(value or ""))


def is_valid_fingerprint(value: str) -> bool:
    return bool(FINGERPRINT_RE.fullmatch(value or ""))


def _scalar(value: Any, limit: int) -> str:
    if isinstance(value, bool):
        return ""
    if isinstance(value, str):
        return value.strip()[:limit]
    if isinstance(value, (int, float)):
        return str(value)[:limit]
    return ""


def _clean_page_url(raw: str, platform: str) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise BadRequest("缺少采集页面地址")
    try:
        parts = urlsplit(raw.strip())
    except ValueError as exc:
        raise BadRequest("采集页面地址不合法") from exc
    if parts.scheme != "https" or parts.username or parts.password:
        raise BadRequest("采集页面地址与来源不匹配")
    host = (parts.hostname or "").lower().rstrip(".")
    allowed_hosts = CAPTURE_PLATFORMS[platform][1]
    if host not in allowed_hosts:
        raise BadRequest("采集页面地址与来源不匹配")
    query: list[tuple[str, str]] = []
    for key, value in parse_qsl(parts.query, keep_blank_values=False):
        if key in PAGE_ID_KEYS:
            clean = _scalar(value, 100)
            if clean:
                query.append((key, clean))
    return urlunsplit(("https", host, parts.path, urlencode(query), ""))


@dataclass(frozen=True, slots=True)
class NormalizedCapture:
    platform: str
    platform_label: str
    video_id: str
    aweme_id: str
    page_url: str
    title: str
    author: str
    metrics: dict[str, str]
    captured_at: str


def normalize_capture_payload(raw: Mapping[str, Any]) -> NormalizedCapture:
    """校验扩展提交的采集元数据，返回只含白名单字段的归一化结果。"""
    platform = str(raw.get("platform") or "").strip()
    if platform not in CAPTURE_PLATFORMS:
        raise BadRequest("采集来源不支持")
    video_id = _scalar(raw.get("video_id") or raw.get("videoId"), 100)
    if not VIDEO_ID_RE.fullmatch(video_id):
        raise BadRequest("缺少有效视频编号")
    page_url = _clean_page_url(
        str(raw.get("page_url") or raw.get("pageUrl") or ""), platform
    )
    aweme_raw = _scalar(raw.get("aweme_id") or raw.get("awemeId"), 30)
    if AWEME_ID_RE.fullmatch(aweme_raw):
        aweme_id = aweme_raw
    elif platform == "douyin" and AWEME_ID_RE.fullmatch(video_id):
        aweme_id = video_id
    else:
        aweme_id = ""
    metrics: dict[str, str] = {}
    metrics_raw = raw.get("metrics")
    if isinstance(metrics_raw, Mapping):
        for key in CAPTURE_METRICS:
            if key not in metrics_raw:
                continue
            value = _scalar(metrics_raw.get(key), 80)
            if value:
                metrics[key] = value
    return NormalizedCapture(
        platform=platform,
        platform_label=CAPTURE_PLATFORMS[platform][0],
        video_id=video_id,
        aweme_id=aweme_id,
        page_url=page_url,
        title=_scalar(raw.get("title"), 120),
        author=_scalar(raw.get("author"), 80),
        metrics=metrics,
        captured_at=datetime.now(UTC).isoformat(timespec="seconds"),
    )


def format_metrics_summary(metrics: Mapping[str, str], *, exclude: tuple[str, ...] = ()) -> str:
    parts: list[str] = []
    for key in CAPTURE_METRICS:
        if key in exclude:
            continue
        value = str(metrics.get(key) or "").strip()
        if value:
            parts.append(f"{CAPTURE_METRIC_LABELS[key]} {value}")
    return " · ".join(parts)[:300]


def build_capture_meta(
    capture: NormalizedCapture,
    *,
    device_id: str,
    device_name: str,
    browser: str,
) -> dict[str, str]:
    """构造条目 source_meta（现有 schema 是 dict[str, str]）：摘要给人看，capture 留完整快照。"""
    snapshot = {
        "platform": capture.platform,
        "videoId": capture.video_id,
        "awemeId": capture.aweme_id,
        "pageUrl": capture.page_url,
        "title": capture.title,
        "author": capture.author,
        "metrics": capture.metrics,
        "capturedAt": capture.captured_at,
        "deviceId": device_id,
        "deviceName": device_name,
        "browser": browser,
    }
    return {
        "platform": capture.platform,
        "platformLabel": capture.platform_label,
        "videoId": capture.video_id,
        "awemeId": capture.aweme_id,
        "pageUrl": capture.page_url,
        "capturedAt": capture.captured_at,
        "deviceId": device_id,
        "deviceName": device_name,
        "browser": browser,
        "metrics": format_metrics_summary(capture.metrics, exclude=("rank",)),
        "ranking": (
            f"榜单名次 {capture.metrics['rank']}" if capture.metrics.get("rank") else ""
        ),
        "capture": json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"))[:4000],
    }
