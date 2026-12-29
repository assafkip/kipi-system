import json, sys, pytest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from reddit_arctic import headless, pages as p  # noqa: E402
NOW, DAY = 1_800_000_000, 86400
def row(room, ident, age):
    return {"id": ident, "created_utc": NOW - age, "author": "invented", "subreddit": room,
            "title": "invented " + ident, "selftext": "invented text", "score": 2,
            "num_comments": 1, "url": "invented://" + ident}
def page(room, ages, after=""):
    return {"data": {"posts": [row(room, str(age), age) for age in ages], "after": after}}
class Fake:
    def __init__(self, replies): self.replies, self.calls = replies, []
    def __call__(self, calls):
        self.calls.append(calls)
        if isinstance(self.replies, Exception): raise self.replies
        out = []
        for call in calls:
            values = self.replies[call["options"]["subreddit"]]
            value = values.pop(0) if isinstance(values, list) else values
            if isinstance(value, Exception): raise value
            out.append(value)
        return out
@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("KIPI_REDDIT_STATE", str(tmp_path))
    monkeypatch.setattr(p.sources, "LANES", {"all": ("b",),
        "large": ("a", "b", "c"), "small": ("a", "b")})
def test_lane_read_ahead_and_cached_next_room():
    fake = Fake({"b": [page("b", [1, 2])], "a": [page("a", [3, 4])]})
    assert p.posts("b", limit=10, _read=fake, now=NOW)[1] == ""
    assert p.posts("a", limit=10, _read=fake, now=NOW)[0][0]["subreddit"] == "a"
    assert len(fake.calls) == 1 and len(fake.calls[0]) == 2
    assert [c["options"]["subreddit"] for c in fake.calls[0]] == ["b", "a"]
@pytest.mark.parametrize("kwargs,ages,after", [
    ({"limit": 2}, [1, 2, 3], "next"),
    ({"limit": 25, "since": NOW - 2}, [1, 2], "next"),
    ({"limit": 25}, [1, 30 * DAY], "next"),
    ({"limit": 25}, [1, 2], "")])
def test_paging_stops(kwargs, ages, after):
    fake = Fake({"room": [page("room", ages, after), page("room", [9])]})
    rows, partial = p.posts("room", _read=fake, now=NOW, **kwargs)
    assert len(fake.calls) == 1 and partial == "" and len(rows) <= kwargs["limit"]
    assert all(r["created_utc"] >= kwargs.get("since", 0) for r in rows)
def test_page_bound_is_partial_and_uses_tokens():
    replies = [page("room", [n + 1], str(n + 1)) for n in range(8)]
    fake = Fake({"room": replies})
    rows, partial = p.posts("room", limit=25, _read=fake, now=NOW)
    assert len(rows) == 8 and partial.endswith(f"only ({8} pages)")
    assert len(fake.calls) == 8 and "after" not in fake.calls[0][0]["options"]
    assert fake.calls[1][0]["options"]["after"] == "1"
def test_foreign_duplicate_and_time_window_rows():
    answer = page("Room", [50, 40, 30, 20, 10])
    answer["data"]["posts"] += [row("other", "foreign", 25), row("Room", "30", 30)]
    fake = Fake({"Room": answer})
    rows, _ = p.posts("Room", limit=3, since=NOW - 30, before=NOW - 10, _read=fake, now=NOW)
    assert [r["id"] for r in rows] == ["20", "30"]
def test_bad_room_is_isolated_and_run_log_counts_credits():
    bad = {"error": {"message": "invented refusal"}}
    fake = Fake({"a": bad, "b": page("b", [1])})
    p.prefetch(["a", "b"], _read=fake, now=NOW)
    assert len(p.posts("b", _read=fake, now=NOW)[0]) == 1
    with pytest.raises(headless.ReadFailed, match="r/a: invented refusal"):
        p.posts("a", _read=fake, now=NOW)
    entry = json.loads(p.log_path().read_text())
    assert entry["calls"] == 2 and entry["credits"] == 1 and entry["ok"]
def test_whole_run_failure_is_cached_five_minutes_then_retried():
    dead = Fake(headless.ReadFailed("invented outage"))
    with pytest.raises(headless.ReadFailed, match="invented outage"):
        p.posts("room", limit=2, _read=dead, now=NOW)
    with pytest.raises(headless.ReadFailed, match="invented outage"):
        p.posts("room", limit=2, _read=dead, now=NOW + p.FAILED_S - 1)
    good = Fake({"room": page("room", [1])}); assert len(p.posts("room", limit=2, _read=good, now=NOW + p.FAILED_S)[0]) == 1
    assert len(dead.calls) == len(good.calls) == 1
def test_stale_state_is_read_again():
    first = Fake({"room": page("room", [1])}); p.posts("room", limit=2, _read=first, now=NOW)
    second = Fake({"room": page("room", [2])}); assert p.posts("room", limit=2, _read=second, now=NOW + p.FRESH_S)[0][0]["id"] == "2"
    assert len(second.calls) == 1
@pytest.mark.parametrize("key", ["KIPI_REDDIT_MAX_RUNS", "KIPI_REDDIT_MAX_CREDITS"])
def test_daily_bound_starts_no_run_and_is_not_cached(monkeypatch, key):
    monkeypatch.setenv(key, "0"); fake = Fake({"room": page("room", [1])})
    with pytest.raises(headless.ReadFailed, match="used up: 0 runs, 0 credits"):
        p.posts("room", _read=fake, now=NOW)
    assert fake.calls == [] and not p.log_path().exists()
    monkeypatch.delenv(key)
    assert len(p.posts("room", _read=fake, now=NOW)[0]) == 1
def test_before_does_not_count_newer_rows_toward_limit():
    fake = Fake({"room": [page("room", [1], "next"), page("room", [10])]})
    rows, _ = p.posts("room", limit=1, before=NOW - 5, _read=fake, now=NOW)
    assert [row["id"] for row in rows] == ["10"] and len(fake.calls) == 2
def test_empty_room_is_not_a_bad_answer():
    empty = Fake({"empty": {"data": {"posts": []}}}); assert p.posts("empty", limit=2, _read=empty, now=NOW) == ([], "")
    bad = Fake({"bad": {"data": {"posts": None}}})
    with pytest.raises(headless.ReadFailed, match="r/bad: the answer holds no posts list"):
        p.posts("bad", limit=2, _read=bad, now=NOW)
def test_later_failure_keeps_rows_and_failed_run_is_logged():
    fake = Fake({"room": [page("room", [1], "next"), headless.ReadFailed("invented later outage")]})
    rows, partial = p.posts("room", limit=25, _read=fake, now=NOW)
    assert len(rows) == 1 and "invented later outage" in partial
    entries = [json.loads(line) for line in p.log_path().read_text().splitlines()]
    assert len(entries) == 2 and entries[-1]["credits"] == 0 and not entries[-1]["ok"]
def test_pinned_old_row_does_not_end_a_page():
    first = page("room", [100 * DAY, DAY, 2 * DAY], "next")
    fake = Fake({"room": [first, page("room", [3 * DAY])]})
    rows, partial = p.posts("room", limit=25, _read=fake, now=NOW); assert len(fake.calls) == 2 and len(rows) == 4 and partial == ""
def test_rows_that_lost_their_date_are_a_failure_not_a_quiet_room():
    renamed = Fake({"room": {"data": {"posts": [{"id": "1", "subreddit": "room", "created_at": NOW}]}}})
    with pytest.raises(headless.ReadFailed, match="r/room: no post of the answer"):
        p.posts("room", limit=2, _read=renamed, now=NOW)
def test_a_lane_over_twenty_rooms_is_two_runs(monkeypatch):
    names = [f"room{n}" for n in range(26)]; monkeypatch.setattr(p.sources, "LANES", {"wide": names})
    fake = Fake({name: page(name, [1]) for name in names})
    for name in names: p.posts(name, limit=10, _read=fake, now=NOW)
    assert [len(calls) for calls in fake.calls] == [20, 6]
