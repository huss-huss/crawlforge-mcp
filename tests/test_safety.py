import asyncio

import httpx
import pytest
from crawlforge.http import Request

from crawlforge_mcp.errors import BlockedURLError, FetchError
from crawlforge_mcp.fetcher import SafeFetcher
from crawlforge_mcp.safety import SafeTransport, check_url, is_public_ip


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1", "10.0.0.1", "172.16.0.1", "192.168.1.1", "100.64.0.1", "0.0.0.0",
        "169.254.169.254", "224.0.0.1", "::1", "::", "fe80::1", "fe80::1%en0", "fc00::1",
        "ff0e::1", "::ffff:127.0.0.1", "64:ff9b::7f00:1", "2002:7f00:1::",
    ],
)  # fmt: skip
def test_non_public_addresses_are_refused(address):
    assert not is_public_ip(address)


@pytest.mark.parametrize("address", ["8.8.8.8", "2606:4700:4700::1111", "::ffff:8.8.8.8"])
def test_public_addresses_are_allowed(address):
    assert is_public_ip(address)


# These use the real resolver: none needs a network, as they are all literal addresses.
@pytest.mark.parametrize(
    "url",
    ["http://127.0.0.1/", "http://2130706433/", "http://0x7f.1/", "http://[::1]/",
     "http://localhost/", "file:///etc/passwd", "ftp://site.test/", "http://me:pw@8.8.8.8/", "/x"],
)  # fmt: skip
async def test_unsafe_urls_are_refused(url):
    with pytest.raises(BlockedURLError):
        await check_url(httpx.URL(url))


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("http://private.test/", "private"),
        ("http://mixed.test/", "private"),
        ("http://site.test/to-private", "private"),
        ("http://site.test/to-file", "Only http"),
        ("http://site.test/secret", "robots.txt"),
        ("http://site.test/to-secret", "robots.txt"),
        ("http://down.test/", "robots.txt"),
    ],
)
async def test_blocked_fetches(fetcher, web, url, message):
    with pytest.raises(BlockedURLError, match=message):
        await fetcher.fetch(Request(url), timeout=5)
    sent = [(r.headers["host"], r.url.path) for r in web.requests]
    assert not any(host in ("private.test", "mixed.test") for host, _ in sent)
    assert ("site.test", "/secret") not in sent


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("http://site.test/loop", "redirects"),
        ("http://site.test/bomb", "larger"),
        ("http://unknown.test/", "resolve"),
        ("http://site.test:99999/", "port"),
        ("http://[bad/", "failed"),
        ("http://site.test:abc/", "failed"),
    ],
)
async def test_failed_fetches(fetcher, url, message):
    with pytest.raises(FetchError, match=message):
        await fetcher.fetch(Request(url), timeout=5)


async def test_connects_to_the_checked_ip_but_keeps_the_hostname(fetcher, web):
    await fetcher.fetch(Request("https://site.test/"), timeout=5)
    sent = web.requests[-1]
    assert sent.url.host == "93.184.216.34"
    assert sent.headers["host"] == "site.test"
    assert sent.extensions["sni_hostname"] == "site.test"


async def test_dns_rebinding_is_caught():
    answers = iter([["93.184.216.34"], ["127.0.0.1"]])

    async def flip(host, port):
        return next(answers)

    await check_url(httpx.URL("http://flip.test/"), flip)
    transport = SafeTransport(httpx.MockTransport(lambda r: httpx.Response(200)), flip)
    with pytest.raises(BlockedURLError):
        await transport.handle_async_request(httpx.Request("GET", "http://flip.test/"))


async def test_total_time_is_capped(web):
    async def stuck(host, port):
        await asyncio.sleep(60)
        return []

    fetcher = SafeFetcher(transport=httpx.MockTransport(web.handle), resolver=stuck)
    with pytest.raises(FetchError, match="longer"):
        await fetcher.fetch(Request("http://site.test/"), timeout=0.05)
    await fetcher.close()
