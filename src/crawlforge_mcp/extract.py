"""Pull named fields out of an HTML page with CSS selectors."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from contextlib import suppress
from urllib.parse import urljoin

from cssselect import SelectorError
from parsel import Selector, SelectorList

from crawlforge_mcp.errors import ExtractError, NoItemsError
from crawlforge_mcp.text import element_text

MAX_VALUE = 2_000  # characters in one value
MAX_TOTAL = 100_000  # characters in all values together
_LINK = re.compile(r"::attr\(\s*(href|src)\s*\)\s*$")

Row = dict[str, str | None]


def extract_rows(
    page: Selector, url: str, fields: dict[str, str], item: str | None, max_items: int
) -> tuple[list[Row], bool]:
    """One row per element matching `item` (or one for the whole page), and whether rows were cut.

    A field that matches nothing becomes None.
    """
    nodes = list(_select(page, item)) if item else [page]
    if not nodes:
        raise NoItemsError(f"Nothing on the page matches the item selector {item!r}.")
    rows: list[Row] = []
    total = 0
    for node in nodes[:max_items]:
        row = {name: _value(node, selector, url) for name, selector in fields.items()}
        total += row_size(row)
        if rows and total > MAX_TOTAL:
            return rows, True
        rows.append(row)
    return rows, len(nodes) > max_items


def row_size(row: Row) -> int:
    return sum(len(value or "") for value in row.values())


def links(page: Selector, url: str, selector: str) -> Iterator[str]:
    """Absolute URLs of the links that match, or that sit inside an element that matches."""
    for node in _select(page, selector):
        if isinstance(node.root, str):  # the selector ended in ::attr(href)
            hrefs = [node.root]
        else:
            hrefs = node.xpath("descendant-or-self::a/@href").getall()
        for href in hrefs:
            with suppress(ValueError):  # a malformed link
                yield urljoin(url, href.strip())


def check_selectors(selectors: Iterable[str]) -> None:
    """Raise if any selector is invalid, before a crawl starts."""
    empty = Selector(text="<html></html>")
    for selector in selectors:
        _select(empty, selector)


def _value(node: Selector, selector: str, url: str) -> str | None:
    """The first match: an element's visible text, or the ::text / ::attr() it asks for."""
    matches = _select(node, selector)
    if not matches:
        return None
    root = matches[0].root
    value = root.strip() if isinstance(root, str) else element_text(root)
    if _LINK.search(selector):
        with suppress(ValueError):  # a malformed link is returned as written
            value = urljoin(url, value)
    return value[:MAX_VALUE]


def _select(node: Selector, selector: str) -> SelectorList[Selector]:
    try:
        return node.css(selector)
    except (SelectorError, ValueError) as exc:
        raise ExtractError(f"{selector!r} is not a valid CSS selector: {exc}") from exc
