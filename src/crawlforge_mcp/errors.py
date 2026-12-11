"""Errors whose message is safe and useful to show to the MCP client."""


class FetchError(Exception):
    """A page could not be fetched."""


class BlockedURLError(FetchError):
    """The URL was refused by a safety rule."""


class ExtractError(Exception):
    """The requested fields cannot be read; the message is safe to show the client."""


class NoItemsError(ExtractError):
    """Nothing on the page matches the item selector."""
