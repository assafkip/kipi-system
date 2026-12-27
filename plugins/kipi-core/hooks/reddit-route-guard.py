#!/usr/bin/env python3
"""reddit-route-guard: every Reddit read goes through the shared reddit_arctic module.

PreToolUse hook. It refuses the side doors an agent reaches for when it needs
Reddit data, and names the one door that works:

  * the kipi Reddit MCP tools and any tool of a separate `reddit` MCP server,
  * WebFetch on a Reddit host, pullpush.io, or the direct Arctic Shift host,
  * Firecrawl on one of those hosts, or Firecrawl search scoped to Reddit.

WHY (memory notes reddit-arctic-only and feedback_reddit_use_arctic, founder
rulings of 2026-10-05, 2026-12-12 and 2026-12-27, "make sure that is switcheed
eveywhere so we can query and scrape reddit"): agents took side doors and came
back with no Reddit data; the notes lived in memory and reached neither agent. The old archive redirects every address
to itself, and a second provider caller would bypass the module's cache, bound
and log. The module's own headless provider call stays allowed, including a
Reddit permalink inside its options.

Blind spots: Reddit fetches inside code files (reddit-transport-audit.py scans
those with ast) and a Bash curl (shell text is not parsed here).

Exit codes: 2 on a match, with the reason on stderr; 0 otherwise, including on
malformed hook input, so a harness bug cannot stop every tool call.
Pinned by test_reddit_route_guard.py in this directory.
"""
from __future__ import annotations

import json
import re
import sys
from urllib.parse import urlparse

# The direct archive is a dead read, and every source call outside the shared
# module bypasses its cache, bound and log.
BLOCKED_HOSTS = ("reddit.com", "redd.it", "redditmedia.com", "pullpush.io",
                 "arctic-shift.photon-reddit.com")
MCP_REDDIT = re.compile(r"^mcp__(?:plugin_kipi-core_kipi__kipi_reddit_\w+|reddit__\w+)$")
FIRECRAWL = re.compile(r"^mcp__.*firecrawl", re.I)
SITE_SCOPE = re.compile(r"\bsite:\s*(?:[\w-]+\.)*(?:reddit\.com|redd\.it)\b", re.I)

HOWTO = (
    "reddit-route-guard: refused. Every Reddit read goes through the shared "
    "reddit_arctic module, never a direct source, Reddit MCP, WebFetch, pullpush "
    "or Firecrawl side door.\n"
    "Use it from Python (python3 -I, the kipi-core plugin dir on sys.path):\n"
    "  from reddit_arctic import transport as t\n"
    "  t.search(subreddit, term, max_items=N); t.recent(subreddit); t.thread(link_id)\n"
    "Put that import in every research brief that touches Reddit."
)


def _host_blocked(url: str) -> bool:
    try:
        host = (urlparse(url if "//" in url else "//" + url).hostname or "").lower()
    except ValueError:
        return False
    return any(host == h or host.endswith("." + h) for h in BLOCKED_HOSTS)


def verdict(tool: str, inp: dict) -> str:
    """'' to allow, else the reason the call is refused."""
    if MCP_REDDIT.match(tool or ""):
        return f"{tool} is a Reddit MCP tool"
    if tool == "WebFetch":
        url = str(inp.get("url") or "")
        return f"WebFetch on {url}" if _host_blocked(url) else ""
    if FIRECRAWL.search(tool or ""):
        url = str(inp.get("url") or "")
        if url and _host_blocked(url):
            return f"Firecrawl on {url}"
        query = str(inp.get("query") or "")
        if SITE_SCOPE.search(query):
            return f"Firecrawl search scoped to Reddit: {query[:80]}"
        domains = inp.get("includeDomains") or []
        if isinstance(domains, list) and any(_host_blocked(str(d)) for d in domains):
            return "Firecrawl search restricted to a Reddit domain"
    return ""


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except Exception:
        return 0
    if not isinstance(payload, dict):
        return 0
    inp = payload.get("tool_input")
    why = verdict(str(payload.get("tool_name") or ""), inp if isinstance(inp, dict) else {})
    if not why:
        return 0
    print(f"{HOWTO}\nThis call: {why}.", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
