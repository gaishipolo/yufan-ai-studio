"""局域网地址候选：手机看片二维码需要一个同网段设备可达的 IPv4。

Windows 上主机名解析会把 VMware / WSL / Meta TUN 等虚拟网卡排在前面
（实测第一项是 VMnet8），直接取第一项会让手机扫到打不开的地址。
这里优先查询网卡信息挑出真实上联的物理网卡（带默认网关的优先），
再退回主机名解析结果；拿不到时返回空列表，由调用方回退 127.0.0.1。
"""

from __future__ import annotations

import ipaddress
import json
import os
import socket
import subprocess
import time
from collections.abc import Sequence
from typing import Any

#: 虚拟 / 隧道网卡的常见关键字（别名或描述命中任意一个就排到备选）
_VIRTUAL_HINTS = (
    "vmware",
    "vmnet",
    "virtualbox",
    "vbox",
    "hyper-v",
    "vethernet",
    "wsl",
    "loopback",
    "meta",
    "clash",
    "tunnel",
    "wintun",
    "tap-windows",
    "tap adapter",
    "zerotier",
    "tailscale",
    "wireguard",
    "vpn",
    "docker",
    "virtual ethernet",
    "virtual adapter",
)

#: 保留 / 基准测试网段（如 Meta TUN 常用 198.18.0.0/15），局域网设备访问不到
_UNUSABLE_NETWORKS = (
    ipaddress.ip_network("198.18.0.0/15"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("224.0.0.0/4"),
    ipaddress.ip_network("240.0.0.0/4"),
)

_CACHE_TTL_SEC = 60.0
_cache: tuple[float, list[str]] = (0.0, [])

_WINDOWS_ADAPTER_SCRIPT = (
    "$ErrorActionPreference='SilentlyContinue';"
    "Get-NetIPConfiguration | Where-Object { $_.NetAdapter.Status -eq 'Up' -and $_.IPv4Address } | "
    "ForEach-Object { [pscustomobject]@{ alias=[string]$_.InterfaceAlias; "
    "description=[string]$_.InterfaceDescription; "
    "ip=[string]($_.IPv4Address | Select-Object -First 1).IPAddress; "
    "gateway=[bool]$_.IPv4DefaultGateway } } | ConvertTo-Json -Compress"
)


def _is_usable_ipv4(raw: str) -> bool:
    try:
        ip = ipaddress.IPv4Address((raw or "").strip())
    except ValueError:
        return False
    if ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast:
        return False
    return not any(ip in net for net in _UNUSABLE_NETWORKS)


def _looks_virtual(alias: str, description: str) -> bool:
    text = f"{alias} {description}".lower()
    return any(hint in text for hint in _VIRTUAL_HINTS)


def rank_lan_ips(adapters: Sequence[dict[str, Any]], fallback_ips: Sequence[str] = ()) -> list[str]:
    """按可达性给 IPv4 排序：物理网卡（带默认网关优先）→ 主机名解析 → 虚拟网卡。"""
    with_gateway: list[str] = []
    physical_others: list[str] = []
    virtuals: list[str] = []
    for adapter in adapters:
        if not isinstance(adapter, dict):
            continue
        ip = str(adapter.get("ip") or "").strip()
        if not _is_usable_ipv4(ip):
            continue
        alias = str(adapter.get("alias") or "")
        description = str(adapter.get("description") or "")
        if _looks_virtual(alias, description):
            virtuals.append(ip)
        elif adapter.get("gateway"):
            with_gateway.append(ip)
        else:
            physical_others.append(ip)
    resolved: list[str] = []
    for ip in fallback_ips:
        if _is_usable_ipv4(str(ip)):
            resolved.append(str(ip).strip())
    ordered: list[str] = []
    for group in (with_gateway, physical_others, resolved, virtuals):
        for ip in group:
            if ip not in ordered:
                ordered.append(ip)
    return ordered


def _windows_adapters() -> list[dict[str, Any]]:
    if os.name != "nt":
        return []
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        completed = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                _WINDOWS_ADAPTER_SCRIPT,
            ],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
            creationflags=creationflags,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    raw = (completed.stdout or "").strip()
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except ValueError:
        return []
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list):
        return []
    return [item for item in data if isinstance(item, dict)]


def _hostname_ips() -> list[str]:
    try:
        return [str(ip) for ip in socket.gethostbyname_ex(socket.gethostname())[2]]
    except OSError:
        return []


def _route_ip() -> str:
    """默认路由出口地址（UDP connect 不发包）；跨平台兜底用。"""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(1.0)
            sock.connect(("10.255.255.255", 1))
            return str(sock.getsockname()[0])
    except OSError:
        return ""


def list_lan_ips(*, force: bool = False) -> list[str]:
    """返回可用于局域网访问的 IPv4 列表（带 60 秒进程内缓存）。"""
    global _cache
    now = time.monotonic()
    cached_at, cached = _cache
    if not force and cached and now - cached_at < _CACHE_TTL_SEC:
        return list(cached)
    fallbacks = _hostname_ips()
    route = _route_ip()
    if route:
        fallbacks.append(route)
    ordered = rank_lan_ips(_windows_adapters(), fallbacks)
    _cache = (now, ordered)
    return list(ordered)
