"""ScrapeCreators, through the CLI's Firecrawl connection, is the source for Reddit rooms and searches. Arctic Shift stays only for an author's history, which the new source cannot read, and fails with its own reason while it is down; nothing else reads Reddit. Import from here.
Founder-directed 2026-12-27: "make sure that is switcheed eveywhere so we can query and scrape reddit".

    import sys
    from pathlib import Path
    sys.path.insert(0, str(<repo root> / "plugins" / "kipi-core"))
    from reddit_arctic import transport

`bootstrap.locate()` finds that path for a caller that does not want to hardcode
it. The module lives beside `voiceloop` for the reason recorded in
`voiceloop/voice_ref.py`: a caller that does not travel with its engine is not
wired, it is wired on one machine.
"""
from reddit_arctic.transport import (  # noqa: F401
    ARCTIC_BASE,
    DEFAULT_MAX_ITEMS,
    DEFAULT_TIMEOUT,
    MAX_LIMIT,
    RETIRED_ACTOR,
    USER_AGENT,
    RedditFetchFailed,
    arctic_url,
    author_items,
    author_url,
    comments,
    comments_url,
    coverage,
    fetch_posts,
    normalize,
    recent,
    search,
    thread,
)

__all__ = [
    "ARCTIC_BASE", "USER_AGENT", "RETIRED_ACTOR",
    "DEFAULT_TIMEOUT", "DEFAULT_MAX_ITEMS", "MAX_LIMIT",
    "RedditFetchFailed",
    "arctic_url", "fetch_posts",
    "comments_url", "comments", "author_url", "author_items",
    "normalize", "recent", "search", "thread", "coverage",
]
