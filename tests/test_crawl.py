import asyncio

import pytest
from mcp import Client

from crawlforge_mcp import crawl
from crawlforge_mcp.server import create_server

START = "http://site.test/crawl"


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(crawl, "RATE", 1000.0)


async def call(fetcher, **args):
    async with Client(create_server(fetcher)) as client:
        return await client.call_tool("crawl_site", {"url": START, "fields": {"t": "h1"}} | args)


async def crawled(fetcher, **args):
    result = await call(fetcher, **args)
    assert not result.is_error, result.content
    return result.structured_content


def titles(content):
    return sorted(row["fields"]["t"] for row in content["rows"])


async def test_crawls_the_whole_site_once(fetcher, web):
    content = await crawled(fetcher, max_pages=50)
    assert titles(content) == ["A", "B", "C", "Start"]
    assert content["stopped_by"] is None
    reasons = {page["url"].split("test")[1]: page["reason"] for page in content["failed"]}
    assert reasons.keys() == {"/secret", "/missing", "/to-private", "/to-other"}
    assert "robots.txt" in reasons["/secret"]
    assert "404" in reasons["/missing"]


async def test_never_leaves_the_site(fetcher, web):
    await crawled(fetcher, max_pages=50)
    assert {r.headers["host"] for r in web.requests} <= {"site.test", "www.site.test"}


async def test_max_depth(fetcher):
    content = await crawled(fetcher, follow="a", max_depth=1, max_pages=50)
    assert titles(content) == ["A", "B", "Start"]


@pytest.mark.parametrize("limit", [1, 2])
async def test_max_pages(fetcher, web, limit):
    content = await crawled(fetcher, max_pages=limit)
    assert titles(content) == (["Start"] if limit == 1 else ["A", "Start"])
    assert content["stopped_by"] == "max_pages"
    assert len([r for r in web.requests if r.url.path != "/robots.txt"]) == limit


async def test_reading_exactly_every_page_is_not_a_limit(fetcher):
    content = await crawled(fetcher, url="http://site.test/a", max_pages=1, follow="nav a")
    assert content["stopped_by"] is None


@pytest.mark.parametrize("limit", [1, 2])
async def test_max_items(fetcher, limit):
    content = await crawled(fetcher, max_items=limit, max_pages=50)
    assert len(content["rows"]) == limit
    assert content["stopped_by"] == "max_items"


async def test_size_limit(fetcher, monkeypatch):
    monkeypatch.setattr(crawl, "MAX_TOTAL", 5)
    content = await crawled(fetcher, max_pages=50)
    assert titles(content) == ["Start"]
    assert content["stopped_by"] == "size limit"


async def test_follow_only_chosen_links(fetcher):
    content = await crawled(fetcher, follow="a[href='/a']::attr(href)")
    assert titles(content) == ["A", "Start"]


async def test_pages_without_items_are_normal(fetcher):
    fields = {"t": "h3", "no": ".no"}
    content = await crawled(fetcher, url="http://site.test/shop", fields=fields, item=".book")
    assert titles(content) == ["Dune", "Emma"]
    assert content["unmatched"] == ["no"]
    assert content["rows"][0]["url"] == "http://site.test/shop"


async def test_retries_a_busy_page(fetcher):
    content = await crawled(fetcher, url="http://busy.test/crawl", follow="a[href='/a']")
    assert "A" in titles(content)


async def test_www_and_https_are_the_same_site(fetcher):
    content = await crawled(fetcher, url="https://www.site.test/b", max_pages=50)
    assert titles(content) == ["A", "B", "C", "Start"]


async def test_time_limit_keeps_what_was_found(fetcher, monkeypatch):
    monkeypatch.setattr(crawl, "MAX_SECONDS", 0.3)
    content = await crawled(fetcher, url="http://slow.test/crawl", max_pages=50)  # Crawl-delay: 60
    assert "Start" in titles(content)
    assert content["stopped_by"] == "time limit"


async def test_time_limit_includes_the_start_page(fetcher, monkeypatch):
    fetch = fetcher.fetch

    async def slow(request, timeout):
        await asyncio.sleep(0.2)
        return await fetch(request, timeout)

    monkeypatch.setattr(fetcher, "fetch", slow)
    monkeypatch.setattr(crawl, "MAX_SECONDS", 0.1)
    content = await crawled(fetcher)
    assert content["stopped_by"] == "time limit"


@pytest.mark.parametrize(
    ("args", "message"),
    [
        ({"url": "http://private.test/"}, "private"),
        ({"url": "http://site.test/missing"}, "404"),
        ({"url": "http://site.test/image"}, "not HTML"),
        ({"url": "http://[bad"}, "failed"),
        ({"follow": "a["}, "not a valid CSS selector"),
        ({"max_pages": 51}, "50"),
    ],
)
async def test_errors_reach_the_client(fetcher, args, message):
    result = await call(fetcher, **args)
    assert result.is_error
    assert message in result.content[0].text


async def test_the_shared_fetcher_survives_a_crawl(fetcher):
    async with Client(create_server(fetcher)) as client:
        await client.call_tool("crawl_site", {"url": START, "fields": {"t": "h1"}})
        result = await client.call_tool("fetch_page", {"url": "http://site.test/"})
    assert not result.is_error
