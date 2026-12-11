"""URL safety: stop a model-chosen URL from reaching private networks (SSRF).

The check runs on the IP addresses a hostname resolves to, and the connection is then made to
that exact checked address. Resolving again at connect time would let a hostile DNS server
answer with a public address first and a private one second ("DNS rebinding").
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from collections.abc import Awaitable, Callable

import httpx

from crawlforge_mcp.errors import BlockedURLError, FetchError

Resolver = Callable[[str, int], Awaitable[list[str]]]

# IPv6 ranges that carry an IPv4 address inside them, so could smuggle a private one past us.
_EMBEDDED_IPV4 = [
    ipaddress.ip_network(net)
    for net in ("64:ff9b::/96", "64:ff9b:1::/48", "2002::/16", "2001::/32")
]


def is_public_ip(address: str) -> bool:
    """True only for ordinary internet addresses."""
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped:
            return is_public_ip(str(ip.ipv4_mapped))
        if any(ip in net for net in _EMBEDDED_IPV4):
            return False
    return ip.is_global and not ip.is_multicast


async def resolve(host: str, port: int) -> list[str]:
    """Look up every IP address of a host."""
    loop = asyncio.get_running_loop()
    found = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return [str(entry[4][0]) for entry in found]


async def check_url(url: httpx.URL, resolver: Resolver = resolve) -> str:
    """Return a checked IP address for the URL's host, or raise if the URL is not allowed."""
    if url.scheme not in ("http", "https"):
        raise BlockedURLError("Only http and https URLs are allowed.")
    if url.userinfo:
        raise BlockedURLError("URLs containing a username or password are not allowed.")
    if not url.host:
        raise BlockedURLError("The URL has no host.")
    if url.port is not None and not 0 < url.port < 65536:
        raise BlockedURLError("The URL has an invalid port.")
    # raw_host is the ASCII (punycode) form, with no brackets around IPv6.
    host = url.raw_host.decode("ascii")
    try:
        addresses = await resolver(host, url.port or (443 if url.scheme == "https" else 80))
    except (OSError, UnicodeError) as exc:
        raise FetchError(f"Could not resolve the host {url.host!r}.") from exc
    if not addresses:
        raise FetchError(f"Could not resolve the host {url.host!r}.")
    # One private address is enough to refuse: we never pick around it.
    if not all(is_public_ip(address) for address in addresses):
        raise BlockedURLError(f"{url.host!r} points to a private or reserved network address.")
    return addresses[0]


class SafeTransport(httpx.AsyncBaseTransport):
    """An httpx transport that checks each request, then connects to the checked IP."""

    def __init__(
        self,
        inner: httpx.AsyncBaseTransport | None = None,
        resolver: Resolver = resolve,
    ) -> None:
        # No keep-alive: pooled connections are keyed by IP, and two sites can share one IP.
        # Reusing one site's TLS connection for another would skip the certificate check.
        self._inner = inner or httpx.AsyncHTTPTransport(
            trust_env=False, limits=httpx.Limits(max_keepalive_connections=0)
        )
        self._resolver = resolver

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        host = request.url.raw_host.decode("ascii")
        address = await check_url(request.url, self._resolver)
        # The Host header and TLS name stay the real hostname, so virtual hosts and
        # certificate checks work as normal. Only the connection target changes.
        pinned = httpx.Request(
            request.method,
            request.url.copy_with(host=address),
            headers=request.headers,
            stream=request.stream,
            extensions={**request.extensions, "sni_hostname": host},
        )
        return await self._inner.handle_async_request(pinned)

    async def aclose(self) -> None:
        await self._inner.aclose()
