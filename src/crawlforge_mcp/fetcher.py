"""A fetcher with safety limits. It implements CrawlForge's ``Fetcher`` interface."""

from __future__ import annotations

import asyncio
import time
from urllib.parse import urlsplit

import httpx
from crawlforge.http import Request, Response
from crawlforge.robots import RobotsCache
from crawlforge.url import domain_of

from crawlforge_mcp import __version__
from crawlforge_mcp.errors import BlockedURLError, FetchError
from crawlforge_mcp.safety import Resolver, SafeTransport, check_url, resolve

USER_AGENT = f"crawlforge-mcp/{__version__} (+https://github.com/huss-huss/crawlforge-mcp)"
MAX_BYTES = 2_000_000
MAX_REDIRECTS = 5
TIMEOUT = 20.0  # seconds for one page
HTML_TYPES = ("text/html", "application/xhtml+xml")


def content_type(response: Response) -> str:
    """The media type of a successful response."""
    if not 200 <= response.status < 300:
        raise FetchError(f"The site answered with HTTP status {response.status}.")
    return response.headers.get("content-type", "text/html").split(";")[0].strip().lower()


def site_of(url: str) -> str:
    """The site a URL belongs to: its host (and unusual port), with or without "www."."""
    return domain_of(url).removeprefix("www.")


class SafeFetcher:
    """Fetches public pages only, within size, time and redirect limits, obeying robots.txt."""

    def __init__(
        self,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        resolver: Resolver = resolve,
        max_bytes: int = MAX_BYTES,
    ) -> None:
        self._resolver = resolver
        self._max_bytes = max_bytes
        self._client = httpx.AsyncClient(
            # gzip only: httpx unpacks it in small pieces, so the size cap can stop a "zip bomb".
            headers={"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"},
            transport=SafeTransport(transport, resolver),
            follow_redirects=False,  # followed by hand below, so every hop is checked
            trust_env=False,  # ignore proxy settings, which would bypass the IP check
        )
        self.robots = RobotsCache(self, USER_AGENT)

    async def fetch(self, request: Request, timeout: float) -> Response:
        started = time.perf_counter()
        try:
            # robots.txt itself is always allowed; checking it would wait on itself forever.
            obey_robots = urlsplit(request.url).path != "/robots.txt"
            async with asyncio.timeout(timeout):  # total time, across all redirects
                response = await self._follow(request, obey_robots)
        except (TimeoutError, httpx.TimeoutException) as exc:
            raise FetchError(f"The request took longer than {timeout:g} seconds.") from exc
        except (httpx.HTTPError, httpx.InvalidURL, ValueError) as exc:
            raise FetchError(f"The request failed: {exc}") from exc
        response.elapsed = time.perf_counter() - started
        return response

    async def _follow(self, request: Request, obey_robots: bool) -> Response:
        first = self._client.build_request(
            request.method, request.url, headers=request.headers, content=request.body
        )
        first.extensions["timeout"] = {}  # no per-read limits: fetch() caps the total time
        hop: httpx.Request | None = first
        for _ in range(MAX_REDIRECTS + 1):
            assert hop is not None  # noqa: S101  (the loop only continues on a redirect)
            site = request.meta.get("site")  # set by a crawl, which must stay on one site
            if site and site_of(str(hop.url)) != site:
                raise BlockedURLError("The link redirects to another site.")
            # Checked here as well as in the transport, so that a blocked address is reported
            # as blocked rather than as a robots.txt failure.
            await check_url(hop.url, self._resolver)
            if obey_robots and not await self.robots.allowed(str(hop.url)):
                raise BlockedURLError(f"robots.txt does not allow fetching {hop.url}.")
            reply = await self._client.send(hop, stream=True)
            try:
                if not reply.has_redirect_location:
                    return Response(
                        url=str(reply.url),
                        status=reply.status_code,
                        headers={k.lower(): v for k, v in reply.headers.items()},
                        body=await self._read_capped(reply),
                        request=request,
                    )
                hop = reply.next_request
            finally:
                await reply.aclose()
        raise FetchError(f"Too many redirects (the limit is {MAX_REDIRECTS}).")

    async def _read_capped(self, reply: httpx.Response) -> bytes:
        body = bytearray()
        async for chunk in reply.aiter_bytes():
            body += chunk
            if len(body) > self._max_bytes:
                raise FetchError(f"The page is larger than {self._max_bytes:,} bytes.")
        return bytes(body)

    async def close(self) -> None:
        await self._client.aclose()
