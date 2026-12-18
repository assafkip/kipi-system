"""The shared collector's contract, against a fake transport. No network."""
from __future__ import annotations

import datetime as dt
import os
import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PLUGIN_ROOT))

from reddit_arctic import collector  # noqa: E402


class FakeTransport:
    def __init__(self, *, recent=None, pages=None, fail=()):
        self.recent_rows = recent or {}
        self.pages = pages or {}
        self.fail = set(fail)
        self.recent_calls = []
        self.page_calls = []

    def recent(self, subreddit, *, max_items=60, **_ignored):
        self.recent_calls.append((subreddit, max_items))
        if subreddit in self.fail:
            raise RuntimeError("mirror down")
        return list(self.recent_rows.get(subreddit, []))[:max_items]

    def fetch_posts(self, subreddit, *, limit=100, after="", before=""):
        self.page_calls.append((subreddit, limit, after, before))
        if subreddit in self.fail:
            raise RuntimeError("mirror down")
        rows = list(self.pages.get(subreddit, []))
        if before.isdigit():
            rows = [r for r in rows if int(r["created_utc"]) < int(before)]
        return rows[:limit], "arctic"

    @staticmethod
    def normalize(row, subreddit):
        return {
            "title": row.get("title", ""),
            "body": row.get("selftext", ""),
            "subreddit": row.get("subreddit") or subreddit,
            "id": row.get("id", ""),
            "permalink": row.get("permalink", ""),
            "url": "https://www.reddit.com" + (row.get("permalink") or ""),
            "created": "",
            "score": row.get("score", 0),
            "num_comments": row.get("num_comments", 0),
        }


def _row(pid, title="a post", created=0, **extra):
    row = {"id": pid, "title": title, "selftext": "body", "subreddit": "x",
           "created_utc": created, "permalink": "/r/x/comments/%s/" % pid,
           "score": 2, "num_comments": 3}
    row.update(extra)
    return row


def test_collect_returns_normalized_items_and_per_room_status():
    fake = FakeTransport(recent={"threatintel": [_row("a")]})
    report = collector.collect(["threatintel"], transport_module=fake)
    assert [item["id"] for item in report["items"]] == ["a"]
    assert report["items"][0]["body"] == "body"
    assert report["items"][0]["where"] == "r/threatintel"
    assert report["sources"]["r/threatintel"] == {
        "ok": True, "via": "arctic", "n": 1, "pages": 1}
    assert report["breaks"] == []


def test_a_zero_room_is_reported_in_plain_words_not_silently_empty():
    fake = FakeTransport(recent={"threatintel": [_row("a")], "Scams": []})
    report = collector.collect(["threatintel", "Scams"], transport_module=fake)
    status = report["sources"]["r/Scams"]
    assert status["ok"] is True and status["n"] == 0
    assert "r/Scams returned 0 posts" in status["break"]
    assert report["breaks"] == [
        {"source": "r/Scams", "kind": "empty", "reason": status["break"]}]


def test_a_failed_room_is_a_break_and_does_not_erase_the_other_rooms():
    fake = FakeTransport(recent={"threatintel": [_row("a")]}, fail={"phishing"})
    report = collector.collect(["threatintel", "phishing"], transport_module=fake)
    assert [item["id"] for item in report["items"]] == ["a"]
    status = report["sources"]["r/phishing"]
    assert status["ok"] is False
    assert "r/phishing could not be read: RuntimeError: mirror down" == status["break"]
    assert report["breaks"][0]["kind"] == "fetch"


def test_a_day_is_filtered_locally_so_the_fallback_cannot_widen_it():
    day = "2026-12-18"
    lo = int(dt.datetime.fromisoformat(day).replace(tzinfo=dt.timezone.utc).timestamp())
    fake = FakeTransport(pages={"OSINT": [
        _row("in", created=lo + 10),
        _row("old", created=lo - 10),
        _row("tomorrow", created=lo + 86400),
    ]})
    report = collector.collect(["OSINT"], day=day, transport_module=fake)
    assert [item["id"] for item in report["items"]] == ["in"]
    assert report["sources"]["r/OSINT"]["n"] == 1
    sub, limit, after, before = fake.page_calls[0]
    assert (sub, after, before) == ("OSINT", day, "2026-12-19")
    assert limit == 100


def test_a_lane_is_the_shared_list_not_a_caller_tuple():
    fake = FakeTransport()
    report = collector.collect(lane="podcast", transport_module=fake)
    assert set(report["sources"]) == {
        "r/ClaudeCode", "r/mcp", "r/ClaudeAI", "r/LocalLLaMA"}
    assert [call[0] for call in fake.recent_calls] == [
        "ClaudeCode", "mcp", "ClaudeAI", "LocalLLaMA"]


@pytest.mark.skipif(os.environ.get("ASK_7228_LIVE") != "1",
                    reason="live Arctic Shift check, set ASK_7228_LIVE=1")
def test_live_the_required_rooms_return_more_than_zero():
    report = collector.collect(
        ["threatintel", "OSINT", "Scams", "phishing"], max_items=5)
    empty = {name: status for name, status in report["sources"].items()
             if status.get("n", 0) <= 0}
    assert not empty, report["sources"]