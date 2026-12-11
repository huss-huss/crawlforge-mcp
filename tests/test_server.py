import sys

import pytest
from mcp import Client, StdioServerParameters

from crawlforge_mcp.server import create_server


async def test_fetch_page(fetcher):
    async with Client(create_server(fetcher)) as client:
        result = await client.call_tool("fetch_page", {"url": "http://site.test/to-home"})
    assert not result.is_error
    assert result.structured_content == {
        "url": "http://site.test/",
        "title": "Hi",
        "text": "Hello\nWorld",
        "truncated": False,
    }


async def test_text_is_cut_at_max_chars(fetcher):
    async with Client(create_server(fetcher)) as client:
        result = await client.call_tool("fetch_page", {"url": "http://site.test/", "max_chars": 3})
    assert result.structured_content["text"] == "Hel"
    assert result.structured_content["truncated"]


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("http://site.test/missing", "404"),
        ("http://site.test/image", "not text"),
        ("http://private.test/", "private"),
    ],
)
async def test_errors_reach_the_client(fetcher, url, message):
    async with Client(create_server(fetcher)) as client:
        result = await client.call_tool("fetch_page", {"url": url})
    assert result.is_error
    assert message in result.content[0].text


async def test_real_server_process_over_stdio():
    server = StdioServerParameters(command=sys.executable, args=["-m", "crawlforge_mcp.server"])
    async with Client(server) as client:
        tools = await client.list_tools()
        result = await client.call_tool("fetch_page", {"url": "http://127.0.0.1/"})
    assert [tool.name for tool in tools.tools] == ["fetch_page", "extract_data", "crawl_site"]
    assert result.is_error
    assert "private" in result.content[0].text
