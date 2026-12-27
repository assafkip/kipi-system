#!/usr/bin/env python3
"""Red/green for reddit-route-guard.py, run the way Claude Code runs it: a
subprocess with the hook JSON on stdin.

Holds the memory notes reddit-arctic-only and feedback_reddit_use_arctic: every
Reddit read goes through the shared module. RED rows cover direct sources and
side doors. GREEN rows keep the module's own provider call, non-Reddit fetches,
and a host that only contains the word reddit working.

Run: python3 test_reddit_route_guard.py   (exit 0 = all pass), or under pytest.
No network, no live state: the hook reads only stdin.
"""
import json
import subprocess
import sys
from pathlib import Path

HOOK = Path(__file__).with_name("reddit-route-guard.py")

RED = [
    ("mcp__plugin_kipi-core_kipi__kipi_reddit_listing", {"subreddit": "ClaudeAI"}),
    ("mcp__plugin_kipi-core_kipi__kipi_reddit_thread", {"permalink": "/r/x/comments/abc/t/"}),
    ("mcp__reddit__reddit_search", {"query": "agents"}),
    ("WebFetch", {"url": "https://api.pullpush.io/reddit/search/submission/?q=x", "prompt": "p"}),
    ("WebFetch", {"url": "https://www.reddit.com/r/ClaudeAI/new.json", "prompt": "p"}),
    ("WebFetch", {"url": "https://old.reddit.com/r/x/", "prompt": "p"}),
    ("WebFetch", {"url": "https://arctic-shift.photon-reddit.com/api/posts/search?subreddit=x", "prompt": "p"}),
    ("WebFetch", {"url": "https://redd.it/abc123", "prompt": "p"}),
    ("mcp__claude_ai_Firecrawl__firecrawl_scrape", {"url": "https://www.reddit.com/r/x/comments/1/"}),
    ("mcp__claude_ai_Firecrawl__firecrawl_scrape", {"url": "https://arctic-shift.photon-reddit.com/api/posts/search"}),
    ("mcp__claude_ai_Firecrawl__firecrawl_search", {"query": "claude code hooks site:reddit.com"}),
    ("mcp__claude_ai_Firecrawl__firecrawl_search", {"query": "hooks", "includeDomains": ["reddit.com"]}),
]

GREEN = [
    ("WebFetch", {"url": "https://docs.python.org/3/", "prompt": "p"}),
    ("WebFetch", {"url": "https://notreddit.com.example.org/page", "prompt": "p"}),
    ("mcp__claude_ai_Firecrawl__firecrawl_scrape", {"url": "https://example.com/reddit-tips"}),
    ("mcp__claude_ai_Firecrawl__firecrawl_search", {"query": "what reddit users say about hooks"}),
    ("mcp__claude_ai_Firecrawl__alexandria_library_read",
     {"calls": [{"options": {"url": "https://www.reddit.com/r/x/comments/1/t/"}}]}),
    ("Bash", {"command": "python3 -I -c 'from reddit_arctic import transport'"}),
    ("Read", {"file_path": "/tmp/reddit.json"}),
]


def run(payload):
    p = subprocess.run([sys.executable, str(HOOK)], input=payload,
                       capture_output=True, text=True, timeout=30)
    return p.returncode, p.stderr


def call(tool, inp):
    return run(json.dumps({"tool_name": tool, "tool_input": inp}))


def test_every_side_door_is_refused_and_named():
    for tool, inp in RED:
        rc, err = call(tool, inp)
        assert rc == 2, (tool, inp, rc, err)
        assert "from reddit_arctic import transport" in err, err


def test_the_transport_and_other_reads_pass():
    for tool, inp in GREEN:
        rc, err = call(tool, inp)
        assert rc == 0, (tool, inp, rc, err)


def test_malformed_input_allows():
    for raw in ("", "not json", "[]", json.dumps({"tool_name": "WebFetch", "tool_input": "x"})):
        rc, _ = run(raw)
        assert rc == 0, raw


if __name__ == "__main__":
    n = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            n += 1
    print(f"ok: {n} tests")
