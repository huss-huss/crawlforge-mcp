"""An offline fake internet: a host-to-IP table plus a handler that plays every web server."""

from __future__ import annotations

import gzip

import httpx
import pytest

from crawlforge_mcp.fetcher import SafeFetcher

DNS = {
    "site.test": ["93.184.216.34"],
    "www.site.test": ["93.184.216.34"],
    "other.test": ["93.184.216.36"],
    "busy.test": ["93.184.216.37"],
    "slow.test": ["93.184.216.38"],
    "private.test": ["10.0.0.5"],
    "mixed.test": ["93.184.216.34", "127.0.0.1"],
    "127.0.0.1": ["127.0.0.1"],
    "down.test": ["93.184.216.35"],
}
HTML = {"content-type": "text/html"}

SHOP = """<title>Shop</title><body><!-- note --><script>x()</script>
<h1>Our <b>books</b></h1>
<div class="book"><h3><a href="/b/1">Dune</a></h3><p class="price"> $5 </p></div>
<div class="book"><h3><a href="http://[bad">Emma</a></h3></div>
</body>"""


def links(*hrefs: str, title: str = "") -> str:
    return f"<h1>{title}</h1>" + "".join(f'<a href="{href}">x</a>' for href in hrefs)


# A small site to crawl. /a and /b link to each other; /c is two links from the start.
CRAWL = {
    "/crawl": links(
        "/a",
        "/a#top",
        "/b",
        "/to-a",
        "/secret",
        "/missing",
        "/image",
        "/to-private",
        "http://other.test/",
        "mailto:x@y.z",
        "http://[bad",
        "http://site.test:bad/",
        "/to-other",
        title="Start",
    ),
    "/a": links("/b", "/crawl", title="A"),
    "/b": links("/a", "/c", title="B"),
    "/c": links("/d", title="C"),
    "/d": "<p>no title</p>",
}


class FakeWeb:
    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.busy = 0

    async def resolve(self, host: str, port: int) -> list[str]:
        if host not in DNS:
            raise OSError("unknown host")
        return DNS[host]

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.headers["host"] == "down.test":
            return httpx.Response(503)
        if request.headers["host"] == "busy.test" and request.url.path == "/a":
            self.busy += 1
            if self.busy == 1:  # fails once, then works
                return httpx.Response(503, headers={"retry-after": "0"})
        if request.headers["host"] == "slow.test" and request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nCrawl-delay: 60\n")
        if request.url.path in CRAWL:
            return httpx.Response(200, headers=HTML, text=CRAWL[request.url.path])
        match request.url.path:
            case "/robots.txt":
                return httpx.Response(200, text="User-agent: *\nDisallow: /secret\n")
            case "/":
                body = "<title>Hi</title><body><h1>Hello</h1><script>x()</script><p>World</p>"
                return httpx.Response(200, headers=HTML, text=body)
            case "/shop":
                return httpx.Response(200, headers=HTML, text=SHOP)
            case "/to-private":
                return httpx.Response(302, headers={"location": "http://private.test/"})
            case "/to-secret":
                return httpx.Response(302, headers={"location": "/secret"})
            case "/to-a":
                return httpx.Response(302, headers={"location": "http://www.site.test/a"})
            case "/to-other":
                return httpx.Response(302, headers={"location": "http://other.test/"})
            case "/to-file":
                return httpx.Response(302, headers={"location": "file:///etc/passwd"})
            case "/to-home":
                return httpx.Response(302, headers={"location": "/"})
            case "/loop":
                return httpx.Response(302, headers={"location": "/loop"})
            case "/bomb":
                headers = HTML | {"content-encoding": "gzip"}
                return httpx.Response(
                    200, headers=headers, stream=Chunks(gzip.compress(b"a" * 5_000_000))
                )
            case "/image":
                return httpx.Response(200, headers={"content-type": "image/png"}, content=b"x")
        return httpx.Response(404)


class Chunks(httpx.AsyncByteStream):
    """Sends a body unread, so decompression happens in the client as on a real network."""

    def __init__(self, data: bytes) -> None:
        self.data = data

    async def __aiter__(self):
        for start in range(0, len(self.data), 1000):
            yield self.data[start : start + 1000]


@pytest.fixture
def web() -> FakeWeb:
    return FakeWeb()


@pytest.fixture
async def fetcher(web: FakeWeb):
    fetcher = SafeFetcher(transport=httpx.MockTransport(web.handle), resolver=web.resolve)
    yield fetcher
    await fetcher.close()
