# crawlforge-mcp

[![CI](https://github.com/huss-huss/crawlforge-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/huss-huss/crawlforge-mcp/actions/workflows/ci.yml)
![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

**An MCP server that lets Claude, or any other MCP client, read and crawl public websites safely.**

Ask for "the title and price of every book on this site" and the assistant gets structured rows
back. The crawling is done by [CrawlForge](https://github.com/huss-huss/crawlforge), my async
Python scraping framework; this project adds the MCP tools and the safety limits a server needs
when a language model chooses the URLs.

![Demo: an MCP client calling each tool](docs/demo.gif)

The recording is [`examples/demo.py`](examples/demo.py), a small MCP client, run against a site made
for scraping practice.

## Tools

| Tool | What it does | Main inputs |
| --- | --- | --- |
| `fetch_page` | Returns one page as readable text, or as cleaned HTML | `url`, `max_chars`, `as_html` |
| `extract_data` | Returns chosen fields from one page, as one row or one per list item | `url`, `fields`, `item`, `max_items` |
| `crawl_site` | Follows links on one site and extracts the same fields from each page | the above, plus `follow`, `max_pages`, `max_depth` |

Fields are CSS selectors. The assistant finds them by reading the page with `as_html=true`, so the
server itself never calls a language model and the same page always gives the same rows.

### Example

A call to `extract_data`:

```json
{
  "url": "https://books.toscrape.com/",
  "item": "article.product_pod",
  "fields": { "title": "h3 a::attr(title)", "price": ".price_color" },
  "max_items": 2
}
```

returns:

```json
{
  "url": "https://books.toscrape.com/",
  "rows": [
    { "title": "A Light in the Attic", "price": "£51.77" },
    { "title": "Tipping the Velvet", "price": "£53.74" }
  ],
  "unmatched": [],
  "truncated": true
}
```

## Install

You need [uv](https://docs.astral.sh/uv/getting-started/installation/) and Git.

```bash
uv tool install git+https://github.com/huss-huss/crawlforge-mcp
```

**Claude Code**

```bash
claude mcp add crawlforge -- crawlforge-mcp
```

**Claude Desktop**: add this to `claude_desktop_config.json` (Settings > Developer > Edit Config),
then restart the app.

```json
{
  "mcpServers": {
    "crawlforge": { "command": "crawlforge-mcp" }
  }
}
```

If the app cannot find the command, use the full path printed by `which crawlforge-mcp`.

Then try: *"Use crawlforge to list the titles and prices on the first three pages of
books.toscrape.com."*

## How it works

```mermaid
flowchart LR
    client["MCP client<br>(Claude)"] <-->|stdio| server["server.py<br>tools"]
    server --> extract["extract.py, text.py<br>HTML to rows or text"]
    server --> crawl["crawl.py<br>links and limits"]
    crawl --> engine["CrawlForge<br>queue, rate limit, retries"]
    server --> fetcher["fetcher.py<br>redirects, caps, robots.txt"]
    engine --> fetcher
    fetcher --> safety["safety.py<br>IP checks"]
    safety --> web(("Web"))
```

Every request, including each page of a crawl, goes through the same fetcher, so no tool can skip
the safety checks.

## Security

The model picks the URLs, and a web page can try to influence the model. The server assumes both can
be hostile.

| Risk | Defence |
| --- | --- |
| Reaching private networks or cloud metadata (SSRF) | Only `http` and `https`. Every IP a host resolves to must be public, and this is checked again on every redirect |
| DNS rebinding (a host changes its IP after the check) | The connection goes to the exact IP that was checked |
| Oversized pages and zip bombs | 2 MB cap, counted after decompression |
| Slow pages and endless crawls | 20 seconds a page, 40 seconds a crawl, at most 50 pages and 500 rows |
| Wandering off to other sites | A crawl stays on its starting host and refuses redirects that leave it |
| Overloading a website | `robots.txt` and its crawl delay are obeyed; about 2 requests a second in a crawl |
| Prompt injection in page content | Results are labelled as untrusted data, which lowers the risk but cannot remove it |

## Limits

- No JavaScript, so pages that build their content in the browser may look empty.
- Public pages only: no logins, cookies you supply, or form submissions.
- A crawl follows any link that matches `follow`. Choose a narrow selector on sites where opening a
  link has side effects.
- Subdomains count as different sites; `www.` does not.

## Development

```bash
git clone https://github.com/huss-huss/crawlforge-mcp
cd crawlforge-mcp
uv sync
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest
```

Tests need no internet: they run against a fake web, and one starts the real server process and talks
to it over stdio. CI runs the same checks on Python 3.12 and 3.13.

## License

[MIT](LICENSE)
