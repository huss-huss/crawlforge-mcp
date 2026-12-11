"""Crawl one site: follow links and collect fields from every page, using CrawlForge's engine.

CrawlForge does the queueing, rate limiting and retries. This module decides which links to
follow and when to stop.
"""

from __future__ import annotations

import asyncio
import tempfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from crawlforge import Crawler, Request, Response, Settings, Spider
from crawlforge.sinks import Sink
from crawlforge.url import normalize_url

from crawlforge_mcp.errors import FetchError, NoItemsError
from crawlforge_mcp.extract import MAX_TOTAL, Row, check_selectors, extract_rows, links, row_size
from crawlforge_mcp.fetcher import HTML_TYPES, TIMEOUT, SafeFetcher, content_type, site_of

MAX_SECONDS = 40.0  # many MCP clients give up on a tool call after 60 seconds
RATE = 2.0  # requests per second; a slower Crawl-delay in robots.txt wins


@dataclass
class Plan:
    """What to collect and how far to go."""

    fields: dict[str, str]
    item: str | None
    follow: str
    max_pages: int
    max_depth: int
    max_items: int


@dataclass
class CrawlResult:
    pages: int = 0  # HTML pages read
    rows: list[tuple[str, Row]] = field(default_factory=list)  # (page URL, fields)
    failed: list[tuple[str, str]] = field(default_factory=list)  # (page URL, reason)
    stopped_by: str | None = None  # the first limit reached, or None if the crawl was complete


async def crawl(web: SafeFetcher, url: str, plan: Plan) -> CrawlResult:
    check_selectors([*plan.fields.values(), plan.follow, *([plan.item] if plan.item else [])])
    deadline = asyncio.get_running_loop().time() + MAX_SECONDS
    # The first page is fetched directly, so that if it fails the client gets a clear error.
    start = await web.fetch(Request(url), timeout=TIMEOUT)
    if content_type(start) not in HTML_TYPES:
        raise FetchError("The start page is not HTML, so it has no links to follow.")

    spider = SiteSpider(start, plan)
    failures = _ListSink()
    # CrawlForge always writes a statistics file; keep it out of the user's folders.
    with tempfile.TemporaryDirectory() as folder:
        settings = Settings(
            output_dir=Path(folder),
            obey_robots=False,  # SafeFetcher already does, on every redirect too
            concurrency=2,
            rate_per_domain=RATE,
            timeout=TIMEOUT,
            max_retries=1,
        )
        crawler = Crawler(spider, settings, fetcher=_SharedFetcher(web))
        crawler.dlq.sink = failures
        spider.stop = crawler.stop
        try:
            async with asyncio.timeout_at(deadline) as clock:
                if delay := await web.robots.crawl_delay(start.url):
                    for domain in (spider.site, f"www.{spider.site}"):
                        crawler.throttle.apply_crawl_delay(domain, delay)
                await crawler.run()
        except TimeoutError:
            if not clock.expired():
                raise
            spider.result.stopped_by = spider.result.stopped_by or "time limit"
    spider.result.failed = [_failure(entry) for entry in failures.entries]
    return spider.result


class SiteSpider(Spider):
    """Reads pages of one site, breadth first, until a limit is reached."""

    name = "site"

    def __init__(self, start: Response, plan: Plan) -> None:
        self.start = start
        self.plan = plan
        self.site = site_of(start.url)
        self.result = CrawlResult()
        self.stop: Callable[[str], None] = lambda reason: None
        self._queued = {_key(start.request.url), _key(start.url)}
        self._budget = plan.max_pages - 1  # the start page is already fetched
        self._read: set[str | None] = set()
        self._size = 0

    def start_requests(self) -> Iterator[Request]:
        yield from self.parse(self.start)

    def parse(self, response: Response) -> Iterator[Request]:
        """Read one page; CrawlForge calls this and queues the requests it yields."""
        key = _key(response.url)
        # Two links can redirect to the same page.
        if self._full() or key in self._read or content_type(response) not in HTML_TYPES:
            return
        self._read.add(key)
        self.result.pages += 1
        self._collect(response)
        if not self._full():
            yield from self._follow(response)

    def _collect(self, response: Response) -> None:
        limit = self.plan.max_items
        try:
            # One row more than allowed, to learn whether any were left out.
            rows, cut = extract_rows(
                response.selector, response.url, self.plan.fields, self.plan.item, limit + 1
            )
        except NoItemsError:  # normal in a crawl: not every page lists items
            return
        for row in rows:
            if not any(row.values()):
                continue
            self._size += row_size(row)
            if len(self.result.rows) == limit:
                return self._stop("max_items")
            if self.result.rows and self._size > MAX_TOTAL:
                return self._stop("size limit")
            self.result.rows.append((response.url, row))
        if cut:
            self._stop("max_items" if len(rows) > limit else "size limit")

    def _follow(self, response: Response) -> Iterator[Request]:
        depth = response.request.depth + 1
        if depth > self.plan.max_depth:
            return
        for url in links(response.selector, response.url, self.plan.follow):
            key = _key(url)
            if key is None or key in self._queued or site_of(url) != self.site:
                continue
            if self._budget == 0:
                self.result.stopped_by = self.result.stopped_by or "max_pages"
                return
            self._budget -= 1
            self._queued.add(key)
            # SafeFetcher refuses a redirect that leaves the site named in `meta`.
            yield Request(url, depth=depth, meta={"site": self.site})

    def _full(self) -> bool:
        return self.result.stopped_by in ("max_items", "size limit")

    def _stop(self, reason: str) -> None:
        self.result.stopped_by = reason
        self.stop(reason)


class _SharedFetcher:
    """Lends the server's fetcher to one crawl: CrawlForge closes its fetcher when it ends."""

    def __init__(self, web: SafeFetcher) -> None:
        self._web = web

    async def fetch(self, request: Request, timeout: float) -> Response:
        return await self._web.fetch(request, timeout)

    async def close(self) -> None:
        pass


class _ListSink(Sink):
    """Keeps CrawlForge's list of failed requests in memory instead of a file."""

    def __init__(self) -> None:
        self.entries: list[dict[str, Any]] = []

    async def write(self, item: dict[str, Any]) -> None:
        self.entries.append(item)


def _failure(entry: dict[str, Any]) -> tuple[str, str]:
    status = entry["status"]
    reason = f"HTTP status {status}" if status else entry["error"] or entry["reason"]
    return entry["request"]["url"], reason


def _key(url: str) -> str | None:
    """A URL in standard form, to spot duplicates. None if it is not a usable web link.

    Leaves out http/https and "www.", because sites show the same page under both.
    """
    try:
        key = normalize_url(url)
    except ValueError:
        return None
    scheme, _, rest = key.partition("://")
    return rest.removeprefix("www.") if scheme in ("http", "https") else None
