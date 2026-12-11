"""Turn HTML into readable plain text."""

from __future__ import annotations

from typing import Any

from lxml import etree
from parsel import Selector

_SKIP = frozenset("head iframe noscript script style svg template".split())
_INLINE = frozenset(
    "a abbr b bdi bdo cite code data del dfn em font i img input ins kbd label mark q s samp "
    "small span strong sub sup time u var wbr".split()
)
_BREAK = "\x00"  # marks the edge of a block element; cannot appear in parsed HTML


def title_of(page: Selector) -> str:
    return " ".join(page.css("title::text").get(default="").split())


def html_to_text(page: Selector) -> str:
    """Visible text of the whole page."""
    return "\n".join(element_text(body.root) for body in page.xpath("//body"))


def clean_html(page: Selector) -> str:
    """The body's HTML without scripts, styles and comments, for choosing CSS selectors."""
    bodies = page.xpath("//body")
    for body in bodies:
        # with_tail=False keeps the text that follows a removed element.
        etree.strip_elements(
            body.root, etree.Comment, etree.ProcessingInstruction, *_SKIP, with_tail=False
        )
    html = bodies.get(default="")
    lines = (" ".join(line.split()) for line in html.splitlines())
    return "\n".join(line for line in lines if line)


def element_text(element: Any) -> str:
    """Visible text, one line per block element (paragraph, heading, list item...)."""
    parts: list[str] = []
    # A stack rather than recursion, so deeply nested HTML cannot overflow.
    # It holds elements still to visit, and strings to output once reached.
    stack = [element]
    while stack:
        item = stack.pop()
        if isinstance(item, str):
            parts.append(item)
            continue
        if not isinstance(item.tag, str) or item.tag in _SKIP:  # comments have no str tag
            continue
        if item.tag in ("td", "th"):
            edge = " "  # keep a table row on one line
        else:
            edge = "" if item.tag in _INLINE else _BREAK
        children: list[object] = [edge, item.text or ""]
        for child in item:
            children += [child, child.tail or ""]
        children.append(edge)
        stack.extend(reversed(children))
    lines = (" ".join(line.split()) for line in "".join(parts).split(_BREAK))
    return "\n".join(line for line in lines if line)
