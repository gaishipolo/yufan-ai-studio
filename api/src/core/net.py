"""客户端地址解析。

**只有直连对端是可信代理时才读 `X-Forwarded-For`**：
这个头由客户端自己就能伪造，无条件信任等于把限流键换成攻击者可控的随机值
（每次换一个 IP，限流就失效）；而完全不读它，部署在 nginx / ingress 后面时
所有请求的 `client.host` 都是代理地址，键退化成「只按用户名」。

所以默认**不信任任何代理**，部署时把反代的地址（或网段）配进 `TRUSTED_PROXIES`：

    TRUSTED_PROXIES=127.0.0.1,10.0.0.0/8,::1

读取方向是**从右往左**（R6-01）：`X-Forwarded-For` 是**追加**语义，每一跳在
已有值后面追加自己看到的对端，所以最右边那一段才是我们的代理亲眼看到的地址，
而左边的任意一段都可能是客户端自己写进来的：

    客户端自报:    X-Forwarded-For: 9.9.9.9          ← 攻击者随手写的
    nginx 追加后:  X-Forwarded-For: 9.9.9.9, 203.0.113.7
    真实来源 = 右起第一个「不可信」地址 = 203.0.113.7

取最左 = 取攻击者可控值，限流键就永远是新值，锁等于不存在。uvicorn 的
`--proxy-headers` 也是同一套逻辑（源码注释：*each proxy appends to the header
list so check it in reverse order*）。

两条部署纪律（写在这里，因为出错时现象都是「限流看起来生效了」）：

1. **不要把 `TRUSTED_PROXIES` 配成 `0.0.0.0/0`**。那样「跳过可信」等于
   「永远取最左」，又回到可伪造。
2. **不要同时开 uvicorn `--proxy-headers`**。它会先把 `request.client` 改写成
   真实客户端，本函数随后看到「对端不可信」而直接用 `peer`——结果碰巧是对的，
   但「到底谁在解析这个头」变得不可推理。两条路径只保留一条：要么用启动参数，
   要么用这份配置。
"""

from __future__ import annotations

import ipaddress
import socket
from functools import lru_cache

from fastapi import Request

from core.config import settings

_Networks = tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]


@lru_cache(maxsize=8)
def _parse(raw: str) -> _Networks:
    nets: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
    for item in raw.replace(";", ",").split(","):
        item = item.strip()
        if not item:
            continue
        # strict=False：允许写 `10.0.0.1/8` 这种「主机位非零」的网段写法
        nets.append(ipaddress.ip_network(item, strict=False))
    return tuple(nets)


def trusted_networks() -> _Networks:
    return _parse(settings.trusted_proxies)


def host_ip_literal(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    """把主机字面量解析成 IP 地址；不是 IP 字面量就返回 `None`。

    **数值写法按 inet_aton 语义判定**。`ipaddress.ip_address()` 只认严格点分十进制，
    于是同一个地址有好几种写法：`2130706433`（十进制）、`0x7f000001`（十六进制）、
    `0177.0.0.1`（前导 0 是八进制）、`127.1`（缺的段补 0）、`127.000.000.001`。
    在平台解析器（也就是真正建立连接时用的那套）眼里，它们**全是 127.0.0.1**。

    两边各判一套的后果不是「多支持了一种写法」，而是**两套口径**：限流键按一套算、
    出网校验按另一套算 —— 换一种写法就换一个限流桶（绕过），或者被当成域名放行
    （SSRF）。所以判定必须只有一份，这个函数就是那一份：限流键（`core.net`）与
    出网校验（`infra.http`）都走它。

    **用平台的 `socket.inet_aton` 判定**，而不是自己重写点分语义：平台解析器与
    真正建立连接时用的是同一套规则，判据才不会与现实脱节（自己写的那版很容易
    在「几段、补 0 在前还是在后」这种细节上写错）。

    十六进制与十进制另有兜底：不是所有平台的 `inet_aton` 都认这两种写法（本机
    Windows 认，别的平台不保证），平台判不出来时自己解一遍 —— 但只解**没有歧义**
    的写法：带前导 0 的（`0177`）到底是八进制还是十进制由平台说了算（它已经判过
    了），不重复发明。
    """
    text = host.strip().strip("[]").lower()
    try:
        return ipaddress.ip_address(text)
    except ValueError:
        pass
    try:
        packed = socket.inet_aton(text)
    except OSError:
        pass
    else:
        return ipaddress.IPv4Address(packed)
    if text.startswith("0x"):
        try:
            value = int(text, 16)
        except ValueError:
            return None
    elif text.isascii() and text.isdigit() and not text.startswith("0"):
        value = int(text, 10)
    else:
        return None
    if value > 0xFFFFFFFF:
        return None
    return ipaddress.IPv4Address(value)

def _as_ip(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    """解析成地址对象；不是合法 IP 就返回 None（IPv6 带方括号也认）。

    **IPv4-mapped IPv6（`::ffff:127.0.0.1`）归一成 IPv4**：dual-stack 监听
    （`--host ::`）下对端就是这个形态，而 `IPv4Network.__contains__(IPv6Address)`
    直接返回 False（**不抛错**）→ 可信代理认不出来 → 完全不读 XFF →
    限流全站共用一个桶、审计来源 IP 全是代理。归一之后
    `TRUSTED_PROXIES=127.0.0.1` 两种写法等价。

    `ipaddress.IPv6Address.ipv4_mapped` 是 3.13 才有的属性，而 `pyproject` 写的是
    `>=3.11`，所以这里按字节前缀自己判。

    字面量解析（含 `0177.0.0.1` 这类数值写法）走共享的 `host_ip_literal` ——
    限流键与出网校验必须是同一份口径。
    """
    addr = host_ip_literal(host)
    if addr is None:
        return None
    if isinstance(addr, ipaddress.IPv6Address):
        packed = addr.packed
        if packed[:12] == b"\x00" * 10 + b"\xff\xff":
            return ipaddress.IPv4Address(packed[12:])
    return addr


def _normalized_host(host: str) -> str:
    """把 host 归一成可比对的形态（IPv4-mapped IPv6 → IPv4）。

    归一不只用在「判可信」上，**限流键也必须是归一后的**：同一台机器用
    `203.0.113.9` 与 `::ffff:203.0.113.9` 两种形态连进来，不归一就是两个桶，
    等于白送一份额度。审计里记的来源 IP 也用归一后的形态。
    """
    addr = _as_ip(host)
    return str(addr) if addr is not None else host


def _is_trusted(host: str, nets: _Networks) -> bool:
    """`host` 是否落在可信网段内。

    不合法地址一律**不可信**：把 `unknown`、`_hidden` 这类 nginx 占位符当成
    「可信代理」会让整条链的判定歪掉，而它们在数学上也不该是任何网段。
    """
    addr = _as_ip(host)
    return addr is not None and any(addr in net for net in nets)


def client_ip(request: Request) -> str:
    """取请求的真实来源地址（限流键用）。"""
    peer = request.client.host if request.client else ""
    nets = trusted_networks()
    if not peer or not nets or not _is_trusted(peer, nets):
        # 直连对端不可信（或没配代理）：头里的值一个字都不信
        return _normalized_host(peer)

    forwarded = request.headers.get("x-forwarded-for", "")
    if not forwarded:
        return peer

    hops = [hop.strip() for hop in forwarded.split(",") if hop.strip()]
    # 从右往左：跳过可信代理，第一个不可信的地址就是「离我们最近的真实客户端」
    for hop in reversed(hops):
        if _is_trusted(hop, nets):
            continue
        # 取到不可信但格式非法的段：说明链被污染，退回直连对端，
        # 不让一个非法字符串成为限流键（那等于每请求换一个键）
        return _normalized_host(hop) if _as_ip(hop) is not None else _normalized_host(peer)
    # 整条链都是可信代理：说明客户端本身在内网，最左一段就是它
    return _normalized_host(hops[0]) if hops else _normalized_host(peer)


__all__ = ["client_ip", "host_ip_literal", "trusted_networks"]
