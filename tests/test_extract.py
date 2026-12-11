import pytest
from mcp import Client

from crawlforge_mcp import extract
from crawlforge_mcp.server import create_server

SHOP = "http://site.test/shop"
BOOK = {"title": "h3", "link": "a::attr(href)", "price": ".price::text", "stock": ".stock"}


async def call(fetcher, tool="extract_data", **args):
    async with Client(create_server(fetcher)) as client:
        return await client.call_tool(tool, {"url": SHOP} | args)


async def test_one_row_per_item(fetcher):
    result = await call(fetcher, fields=BOOK, item=".book")
    assert not result.is_error
    assert result.structured_content == {
        "url": SHOP,
        "rows": [
            {"title": "Dune", "link": "http://site.test/b/1", "price": "$5", "stock": None},
            {"title": "Emma", "link": "http://[bad", "price": None, "stock": None},
        ],
        "unmatched": ["stock"],
        "truncated": False,
    }


async def test_one_row_for_the_whole_page(fetcher):
    result = await call(fetcher, fields={"heading": "h1", "page": "title"})
    assert result.structured_content["rows"] == [{"heading": "Our books", "page": "Shop"}]


async def test_rows_are_cut_at_max_items(fetcher):
    result = await call(fetcher, fields={"title": "h3"}, item=".book", max_items=1)
    assert result.structured_content["rows"] == [{"title": "Dune"}]
    assert result.structured_content["truncated"]


async def test_size_is_capped(fetcher, monkeypatch):
    monkeypatch.setattr(extract, "MAX_VALUE", 3)
    monkeypatch.setattr(extract, "MAX_TOTAL", 5)
    result = await call(fetcher, fields={"title": "h3"}, item=".book")
    assert result.structured_content["rows"] == [{"title": "Dun"}]
    assert result.structured_content["truncated"]


@pytest.mark.parametrize(
    ("args", "message"),
    [
        ({"fields": {"x": "p["}}, "not a valid CSS selector"),
        ({"fields": {"x": "p::nope"}}, "not a valid CSS selector"),
        ({"fields": {"x": "p"}, "item": ".none"}, "item selector '.none'"),
        ({"fields": {}}, "fields"),
        ({"fields": {"x": "p"}, "url": "http://site.test/image"}, "not HTML"),
        ({"fields": {"x": "p"}, "url": "http://site.test/missing"}, "404"),
        ({"fields": {"x": "p"}, "url": "http://private.test/"}, "private"),
    ],
)
async def test_errors_reach_the_client(fetcher, args, message):
    result = await call(fetcher, **args)
    assert result.is_error
    assert message in result.content[0].text


async def test_fetch_page_can_return_html(fetcher):
    result = await call(fetcher, tool="fetch_page", as_html=True)
    html = result.structured_content["text"]
    assert '<div class="book">' in html
    assert "script" not in html
    assert "note" not in html
