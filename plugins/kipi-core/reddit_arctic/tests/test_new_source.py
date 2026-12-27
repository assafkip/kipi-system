"""The provider-backed reads, with invented rooms and no process or network."""
import datetime as dt
import json, sys, time
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from reddit_arctic import collector, headless, pages, transport as t  # noqa: E402
NOW = int(time.time()); DAY = "2027-01-02"
STAMP = int(dt.datetime.fromisoformat(DAY).replace(tzinfo=dt.timezone.utc).timestamp())
def row(room, ident, created=NOW, title="alpha beta", body=""):
    return {"id": ident, "created_utc": created, "subreddit": room, "title": title,
            "selftext": body, "permalink": f"/r/{room}/comments/{ident}/invented/", "url": "invented://" + str(ident)}
def ok(room, posts, after=""): return {"data": {"posts": posts, "after": after}}
class Fake:
    def __init__(self, reply): self.reply, self.calls = reply, []
    def __call__(self, calls):
        self.calls.append(calls); value = self.reply(calls, len(self.calls) - 1)
        if isinstance(value, Exception): raise value
        return value
@pytest.fixture(autouse=True)
def fake(tmp_path, monkeypatch):
    monkeypatch.setenv("KIPI_REDDIT_STATE", str(tmp_path))
    for key in ("KIPI_REDDIT_MAX_RUNS", "KIPI_REDDIT_MAX_CREDITS"): monkeypatch.delenv(key, raising=False)
    def refuse(*args, **kwargs): raise AssertionError("the real CLI is refused under pytest")
    monkeypatch.setattr(headless, "read", refuse)
    def install(reply):
        installed = Fake(reply); monkeypatch.setattr(headless, "read", installed); return installed
    return install
def test_fetch_uses_the_new_source_and_an_empty_room_is_empty(fake):
    installed = fake(lambda calls, _: [ok(c["options"]["subreddit"], [] if c["options"]["subreddit"] == "empty" else [row("room", "r1")]) for c in calls])
    rows, mirror = t.fetch_posts("room", limit=10); assert [r["id"] for r in rows] == ["r1"] and mirror == pages.MIRROR == "scrapecreators"
    assert installed.calls[0][0]["capability"] == "reddit/subreddit-posts"; assert t.fetch_posts("empty", limit=10) == ([], pages.MIRROR)
def test_a_failed_read_raises_its_reason_and_never_returns_empty(fake):
    fake(lambda calls, _: headless.ReadFailed("invented outage"))
    with pytest.raises(t.RedditFetchFailed, match="the new source could not read r/room: invented outage"): t.fetch_posts("room")
@pytest.mark.parametrize("value", [DAY, DAY + "T00:00:00Z", str(STAMP), STAMP, "", "  "])
def test_after_and_before_accept_every_date_form(value, monkeypatch):
    seen = {}; monkeypatch.setattr(pages, "posts", lambda room, **kw: seen.update(kw) or ([], ""))
    assert t.fetch_posts("room", after=value, before=value) == ([], pages.MIRROR)
    assert seen["since"] == seen["before"] == (None if not str(value).strip() else STAMP)
    with pytest.raises(ValueError): t.fetch_posts("room", after="not a date")
@pytest.mark.parametrize("rows", [[], [row("room", "kept")]])
def test_partial_is_returned_only_with_rows(rows, monkeypatch, capsys):
    monkeypatch.setattr(pages, "posts", lambda *a, **kw: (rows, "asked days were not reached"))
    if not rows:
        with pytest.raises(t.RedditFetchFailed, match="asked days were not reached"): t.fetch_posts("room")
        return
    assert t.fetch_posts("room") == (rows, pages.MIRROR); assert capsys.readouterr().err == "[reddit] r/room: asked days were not reached\n"
def test_daily_bound_keeps_fresh_rows_but_not_stale_rows(fake, monkeypatch, capsys):
    monkeypatch.setenv("KIPI_REDDIT_MAX_RUNS", "1")
    installed = fake(lambda calls, _: [ok("bound", [row("bound", str(i), NOW - i) for i in range(25)], "next")])
    for _ in range(2):
        rows, mirror = t.fetch_posts("bound", limit=60)
        assert len(rows) == 25 and mirror == pages.MIRROR and "daily bound" in capsys.readouterr().err
    assert len(installed.calls) == 1; state = pages._load("bound"); state["read_at"] = NOW - pages.FRESH_S - 1; pages._save("bound", state)
    with pytest.raises(t.RedditFetchFailed, match="daily bound"): t.fetch_posts("bound", limit=60)
def test_daily_bound_leaves_an_unread_room_without_a_failure(fake, monkeypatch):
    monkeypatch.setenv("KIPI_REDDIT_MAX_RUNS", "1")
    installed = fake(lambda calls, _: [ok(calls[0]["options"]["subreddit"], [row(calls[0]["options"]["subreddit"], "one")])])
    t.fetch_posts("first")
    with pytest.raises(t.RedditFetchFailed, match="daily bound"): t.fetch_posts("unread")
    assert not (pages._state() / "rooms/unread.json").exists()
    monkeypatch.setenv("KIPI_REDDIT_MAX_RUNS", "2"); assert t.fetch_posts("unread")[0][0]["id"] == "one" and len(installed.calls) == 2
def test_recent_pages_above_twenty_five_and_empty_search_is_recent(fake):
    def replies(calls, n):
        room = calls[0]["options"]["subreddit"]
        return [ok(room, [row(room, f"{n}-{i}", NOW - n * 25 - i) for i in range(25)], "next" if n < 4 else "")]
    reads = fake(replies); out = t.recent("room", max_items=120); assert len(out) == 120 and {r["mirror"] for r in out} == {pages.MIRROR}
    assert len(reads.calls) == 5 and reads.calls[1][0]["options"]["after"] == "next"
    assert len(t.search("room", " ", max_items=2)) == 2 and len(reads.calls) == 5
def test_search_filters_room_words_and_duplicates_and_pages_by_token(fake):
    first = [row("Room", "one"), row("other", "foreign"), row("Room", "weak", title="alpha")]
    second = [row("room", "one"), row("ROOM", "two", title="BETA", body="ALPHA")]
    reads = fake(lambda calls, n: [ok("all", first if n == 0 else second, "next" if n == 0 else "unused")]); out = t.search("Room", "alpha beta", max_items=2)
    assert [r["id"] for r in out] == ["one", "two"] and {r["mirror"] for r in out} == {pages.MIRROR}
    assert reads.calls[0][0] == {"provider": "scrapecreators", "capability": "reddit/search-posts",
        "options": {"query": "alpha beta subreddit:Room", "sort": "new", "trim": True}}
    assert reads.calls[1][0]["options"]["after"] == "next" and len(reads.calls) == 2
@pytest.mark.parametrize("answer", [{"error": {"message": "invented refusal"}},
    {"data": {"posts": None}}, {"data": {"posts": [{"subreddit": "room", "title": "alpha beta"}]}}])
def test_search_bad_answers_are_failures(answer, fake):
    fake(lambda calls, _: [answer])
    with pytest.raises(t.RedditFetchFailed) as error: t.search("room", "alpha beta")
    if "error" in answer: assert "invented refusal" in str(error.value)
@pytest.mark.parametrize("failure", [headless.ReadFailed("late outage"), {"error": {"message": "late refusal"}},
    {"data": {"posts": None}}, {"data": {"posts": [{"subreddit": "room", "title": "alpha"}]}}])
def test_search_returns_hits_when_a_later_page_fails(failure, fake, capsys):
    installed = fake(lambda calls, n: [ok("all", [row("room", "kept")], "next")] if n == 0 else failure if isinstance(failure, Exception) else [failure])
    out = t.search("room", "alpha beta", max_items=5); assert [r["id"] for r in out] == ["kept"] and len(installed.calls) == 2
    assert capsys.readouterr().err.startswith("[reddit] r/room: search stopped early (")
@pytest.mark.parametrize("ident,url", [("gallery", "https://www.reddit.com/gallery/gallery"),
    ("cross", "https://www.reddit.com/r/other/comments/another/thread/"),
    ("self", "https://www.reddit.com/r/room/comments/self/invented/")])
def test_thread_links_belong_to_the_row(ident, url):
    record = row("room", ident); record["url"] = url; assert t.normalize(record)["url"] == f"https://www.reddit.com/r/room/comments/{ident}/invented/"
def test_collect_reads_twenty_one_rooms_in_two_runs_and_isolates_failure(fake):
    installed = fake(lambda calls, _: [{"error": {"message": "invented refusal"}} if c["options"]["subreddit"] == "room7"
                else ok(c["options"]["subreddit"], [row(c["options"]["subreddit"], c["options"]["subreddit"])]) for c in calls])
    rooms = [f"room{i}" for i in range(21)]; report = collector.collect(rooms, max_items=10)
    assert [len(calls) for calls in installed.calls] == [20, 1]; assert len(report["items"]) == 20 and not report["sources"]["r/room7"]["ok"]
    assert report["sources"]["r/room8"]["ok"] and {r["mirror"] for r in report["items"]} == {pages.MIRROR}
def test_collect_day_keeps_its_window_and_reports_partial(fake, monkeypatch, capsys):
    monkeypatch.setattr(pages, "MAX_PAGES", 1); read_posts = pages.posts
    fake(lambda calls, _: [ok("dayroom", [row("dayroom", "in", STAMP + 10), row("dayroom", "tomorrow", STAMP + 86400)], "more")])
    monkeypatch.setattr(pages, "posts", lambda *a, **kw: (lambda answer: (
        answer[0] + [row("dayroom", "tomorrow", STAMP + 86400)], answer[1]))(read_posts(*a, **kw)))
    report = collector.collect(["dayroom"], day=DAY, max_items=2, max_pages=3); status = report["sources"]["r/dayroom"]
    assert [r["id"] for r in report["items"]] == ["in"] and status["ok"] and status["via"] == pages.MIRROR
    assert "asked" not in status["partial"] and "1 pages" in status["partial"]; assert capsys.readouterr().err == f"[reddit] r/dayroom: {status['partial']}\n"
def test_ask_rejects_a_short_answer_and_logs_zero_credits():
    with pytest.raises(headless.ReadFailed, match="did not answer every call"): pages.ask([{"invented": "call"}], ["invented label"], _read=lambda calls: [])
    entry = json.loads(pages.log_path().read_text()); assert entry["rooms"] == ["invented label"] and entry["credits"] == 0 and not entry["ok"]
def test_search_stops_at_three_pages_or_when_the_token_ends(fake):
    reads = fake(lambda calls, n: [ok("all", [row("other", str(n))], "next")]); assert t.search("room", "alpha", max_items=5) == [] and len(reads.calls) == 3
    reads = fake(lambda calls, _: [ok("all", [row("room", "one")])]); assert len(t.search("room", "alpha", max_items=5)) == 1 and len(reads.calls) == 1
def test_prefetch_failure_is_swallowed_and_empty_real_rooms_name_the_mirror(monkeypatch):
    calls = []
    def prefetch(rooms, **kw): calls.append((rooms, kw)); raise headless.ReadFailed("invented outage")
    monkeypatch.setattr(pages, "prefetch", prefetch); monkeypatch.setattr(t, "recent", lambda *a, **kw: [])
    report = collector.collect(["room"], max_items=7); assert calls == [(('room',), {"limit": 7, "since": None})]
    assert report["sources"]["r/room"]["via"] == pages.MIRROR
def test_a_raw_row_carries_its_own_thread_link(fake):
    crosspost = {**row("roomx", "abc1"), "url": "https://www.reddit.com/r/other/comments/zzz9/x/"}; del crosspost["permalink"]
    fake(lambda calls, _: [ok("roomx", [crosspost])]); raw, _ = t.fetch_posts("roomx", limit=1)
    assert raw[0]["permalink"] == "/r/roomx/comments/abc1/"; assert t.normalize(raw[0])["url"] == "https://www.reddit.com/r/roomx/comments/abc1/"
def test_a_day_the_read_never_reached_is_a_failed_room_not_a_quiet_one(monkeypatch):
    monkeypatch.setattr(pages, "prefetch", lambda *a, **k: None); monkeypatch.setattr(pages, "posts", lambda *a, **k: ([], "read back to 2026-12-20 only"))
    report = collector.collect(["roomx"], day="2026-12-01")
    assert report["sources"]["r/roomx"]["ok"] is False and "read back to 2026-12-20 only" in report["breaks"][0]["reason"]
