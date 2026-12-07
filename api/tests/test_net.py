"""客户端地址解析：只有直连对端是可信代理时才读 X-Forwarded-For。

这条决定限流键的取值，而限流键是「未认证请求」唯一能影响的服务端状态：
读错头就等于把限流开关交给攻击者（每请求换一个 IP 即可绕过），
完全不读头则所有请求共用一个键（一个人能拖垮全站）。

第二层容易错的是**取哪一段**：XFF 是追加语义，右侧才是我方代理写下的，
左侧由客户端自报。从右往左取第一个不可信地址才是「真实来源」（R6-01）。
"""

from __future__ import annotations

import ipaddress

import pytest
from starlette.requests import Request

from core import net
from core.config import Settings, settings
from infra.http import validate_public_url


def _request(peer: str, forwarded: str | None = None) -> Request:
    headers = [(b"x-forwarded-for", forwarded.encode())] if forwarded else []
    return Request({"type": "http", "client": (peer, 12345), "headers": headers})


@pytest.fixture(autouse=True)
def _clear_parse_cache() -> None:
    net._parse.cache_clear()
    yield
    net._parse.cache_clear()


def test_forwarded_header_is_ignored_when_no_proxy_trusted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """默认不信任任何代理：伪造的 `X-Forwarded-For` 不改变限流键。"""
    monkeypatch.setattr(settings, "trusted_proxies", "")
    assert net.client_ip(_request("203.0.113.9", "1.2.3.4")) == "203.0.113.9"


def test_trusted_proxy_takes_the_rightmost_untrusted_hop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """对端可信时，右起第一个不可信地址才是真实客户端（追加语义）。"""
    monkeypatch.setattr(settings, "trusted_proxies", "127.0.0.1")
    assert (
        net.client_ip(_request("127.0.0.1", "198.51.100.7, 203.0.113.7"))
        == "203.0.113.7"
    )


def test_client_supplied_prefix_is_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    """回归（R6-01）：客户端自带的伪造段不能被当成客户端地址。

    修之前取最左，攻击者每个请求换一个前缀就能让限流计数全是新键，
    于是「锁」形同虚设——这一条就是那次绕过的最小复现。
    """
    monkeypatch.setattr(settings, "trusted_proxies", "127.0.0.1")
    forged = "9.9.9.9, 198.51.100.7"  # 左边是客户端自己写的，右边是代理追加的
    assert net.client_ip(_request("127.0.0.1", forged)) == "198.51.100.7"


def test_inner_proxy_hops_are_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    """多级代理：跳过所有可信跳，取第一个不在名单里的地址。"""
    monkeypatch.setattr(settings, "trusted_proxies", "127.0.0.1,10.0.0.0/8")
    chain = "198.51.100.7, 10.0.0.5, 10.0.0.6"
    assert net.client_ip(_request("127.0.0.1", chain)) == "198.51.100.7"


def test_all_hops_trusted_falls_back_to_leftmost(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """整条链都在可信网段内（客户端本身是内网服务）：取最左，不返回代理自己。"""
    monkeypatch.setattr(settings, "trusted_proxies", "127.0.0.1,10.0.0.0/8")
    assert net.client_ip(_request("127.0.0.1", "10.0.0.5, 10.0.0.6")) == "10.0.0.5"


def test_garbage_hop_falls_back_to_peer(monkeypatch: pytest.MonkeyPatch) -> None:
    """链里出现非法段：退回直连对端，而不是拿一个字符串当限流键。"""
    monkeypatch.setattr(settings, "trusted_proxies", "127.0.0.1")
    assert net.client_ip(_request("127.0.0.1", "unknown")) == "127.0.0.1"


def test_untrusted_peer_still_ignored_when_proxy_list_exists(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """名单只对名单内的地址生效——外网直连伪造头依然无效。"""
    monkeypatch.setattr(settings, "trusted_proxies", "10.0.0.0/8")
    assert net.client_ip(_request("203.0.113.9", "1.2.3.4")) == "203.0.113.9"


def test_malformed_trusted_proxies_fails_fast() -> None:
    """写错一个网段就启动失败，而不是静默退回「不信任」（那种错上线后查不出来）。"""
    with pytest.raises(ValueError, match="TRUSTED_PROXIES"):
        Settings(trusted_proxies="not-an-ip")


def test_ipv4_mapped_ipv6_peer_is_treated_as_ipv4(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """dual-stack 监听（`--host ::`）下对端就是 `::ffff:127.0.0.1`。

    IPv4 网段与 IPv6 地址比较**直接返回 False（不抛错）** → 可信代理认不出来
    → 完全不读 XFF → 限流全站共用一个桶、审计来源 IP 全是代理。
    """
    monkeypatch.setattr(settings, "trusted_proxies", "127.0.0.1")
    assert (
        net.client_ip(_request("::ffff:127.0.0.1", "198.51.100.7")) == "198.51.100.7"
    )


def test_ipv4_mapped_ipv6_peer_matches_an_ipv4_network(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """同一件事的另一种写法：网段写 `10.0.0.0/8`，对端是 `::ffff:10.0.0.5`。"""
    monkeypatch.setattr(settings, "trusted_proxies", "10.0.0.0/8")
    assert (
        net.client_ip(_request("::ffff:10.0.0.5", "198.51.100.7")) == "198.51.100.7"
    )


def test_client_ip_is_normalized_not_only_the_trust_decision(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """归一不只用于「判可信」，**限流键本身也要归一**。

    不归一的话，同一台机器用 `203.0.113.9` 与 `::ffff:203.0.113.9` 两种形态
    连进来就是两个桶 —— 等于白送一份额度，而且没有任何异常信号。
    """
    monkeypatch.setattr(settings, "trusted_proxies", "")
    assert net.client_ip(_request("::ffff:203.0.113.9")) == "203.0.113.9"
    assert net.client_ip(_request("203.0.113.9")) == "203.0.113.9"

def test_numeric_host_forms_normalize_to_one_rate_limit_key() -> None:
    """同一台机器的几种写法必须是**同一个限流键**。

    `ipaddress.ip_address()` 只认严格点分十进制，于是 `0177.0.0.1`、`127.1`、
    `127.000.000.001`、`2130706433`、`0x7f000001` 在平台解析器眼里全是 127.0.0.1，
    却会落进五个不同的桶 —— 换一种写法就换一份额度，锁等于不存在。
    """
    for spelling in (
        "0177.0.0.1",
        "127.1",
        "127.000.000.001",
        "2130706433",
        "0x7f000001",
    ):
        assert net._normalized_host(spelling) == "127.0.0.1"


def test_numeric_peer_is_recognized_as_a_trusted_proxy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """数值写法的对端就是回环：可信代理名单必须认得出来。

    认不出来 → 完全不读 XFF → 限流全站共用一个桶、审计来源 IP 全是代理。
    """
    monkeypatch.setattr(settings, "trusted_proxies", "127.0.0.1")
    assert net.client_ip(_request("0177.0.0.1", "198.51.100.7")) == "198.51.100.7"


def test_forwarded_numeric_form_lands_in_the_same_bucket(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """XFF 段写成数值形式时，限流键必须与写成 `127.0.0.1` 是同一个。

    这一条是限流键绕过的那一格：写法不同 ≠ 桶不同。
    """
    monkeypatch.setattr(settings, "trusted_proxies", "10.0.0.0/8")
    assert net.client_ip(_request("10.0.0.1", "0177.0.0.1")) == "127.0.0.1"
    assert net.client_ip(_request("10.0.0.1", "127.0.0.1")) == "127.0.0.1"


def test_outbound_guard_and_rate_limit_share_one_host_parser() -> None:
    """出网校验与限流键必须是同一份「主机 → IP」判定。

    两边各写一套的后果是**两套口径**：换一种写法就可能换一个限流桶（绕过），
    或者被当成域名放行（SSRF）。判定只放在 `core.net.host_ip_literal` 一处，
    这条用例就是防止它再分叉。
    """
    assert net.host_ip_literal("0177.0.0.1") == ipaddress.IPv4Address("127.0.0.1")
    assert net.host_ip_literal("cdn.example.com") is None
    assert net.host_ip_literal("") is None
    with pytest.raises(ValueError, match="非公网 IP"):
        validate_public_url("http://0177.0.0.1/x")
