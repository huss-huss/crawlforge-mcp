"""Start the server as an MCP client would, and call its tools on a scraping practice site.

Run with: uv run python examples/demo.py
"""

import asyncio
import sys

from mcp import Client, StdioServerParameters

SITE = "https://books.toscrape.com/"
SERVER = StdioServerParameters(command=sys.executable, args=["-m", "crawlforge_mcp.server"])
FIELDS = {"title": "h3 a::attr(title)", "price": ".price_color"}


async def call(client: Client, tool: str, **args: object) -> dict:
    print(f"\n\033[1;36m> {tool}\033[0m", *(f"{k}={v}" for k, v in args.items()), flush=True)
    result = await client.call_tool(tool, args)
    if result.is_error:
        print("\033[31m  refused:\033[0m", result.content[0].text)
        return {}
    return result.structured_content


def show(row: dict) -> None:
    print(f"  {row['price']}  {row['title'][:60]}")


async def main() -> None:
    async with Client(SERVER) as client:
        tools = (await client.list_tools()).tools
        print("Connected. Tools:", ", ".join(tool.name for tool in tools))

        page = await call(client, "fetch_page", url=SITE, max_chars=200)
        if page:
            print(f"  {page['title']}")

        data = await call(
            client, "extract_data", url=SITE, item="article.product_pod", fields=FIELDS, max_items=3
        )
        for row in data.get("rows", []):
            show(row)

        data = await call(
            client,
            "crawl_site",
            url=SITE,
            item="article.product_pod",
            fields=FIELDS,
            follow="li.next a",
            max_pages=3,
        )
        if data:
            print(f"  {len(data['rows'])} books from {data['pages']} pages. The last two:")
            for row in data["rows"][-2:]:
                show(row["fields"])
            print(f"  stopped by: {data['stopped_by']}")

        # A cloud metadata address: a classic target for tricking a server into leaking secrets.
        await call(client, "fetch_page", url="http://169.254.169.254/latest/meta-data/")


asyncio.run(main())
