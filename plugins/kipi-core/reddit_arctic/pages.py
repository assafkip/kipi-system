"""The newest posts of Reddit rooms, read together and kept for 20 minutes (ASK-7228).

One headless run costs about 20 seconds whether it reads 1 room or 20, and most callers loop over
a lane one room at a time. So the first room of a lane reads the whole lane and the others are
served from disk. A failure is kept too, as a failure: it is never an empty room.
"""
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import fcntl, json, os, tempfile, time
from . import headless, sources
MIRROR = "scrapecreators"
MAX_PAGES, FRESH_S, FAILED_S = 8, 20 * 60, 5 * 60
MAX_RUNS_A_DAY, MAX_CREDITS_A_DAY = 100, 1500
_TEST_STATE = _TEST_NAME = None
def _state():
    global _TEST_STATE, _TEST_NAME; configured = os.environ.get("KIPI_REDDIT_STATE")
    if configured: return Path(configured)
    test = os.environ.get("PYTEST_CURRENT_TEST")
    if test:
        if _TEST_NAME != test:
            _TEST_NAME, _TEST_STATE = test, Path(tempfile.mkdtemp(prefix="kipi-reddit-"))
        return _TEST_STATE
    return Path.home() / ".local/state/kipi/reddit"
def log_path() -> Path: return _state() / "reads.jsonl"
@contextmanager
def _lock():
    root = _state(); root.mkdir(parents=True, exist_ok=True)
    with (root / "lock").open("a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try: yield
        finally: fcntl.flock(lock, fcntl.LOCK_UN)
def _iso(seconds): return datetime.fromtimestamp(float(seconds), timezone.utc).isoformat()
def _load(room):
    try:
        state = json.loads((_state() / "rooms" / f"{room.lower()}.json").read_text())
        if "failed" in state:
            if not isinstance(state["failed"], str) or "read_at" not in state: return None
        else:
            keys = ("rows", "next", "pages", "read_at", "oldest")
            if not all(key in state for key in keys): return None
            if not isinstance(state["rows"], list) or not isinstance(state["pages"], int): return None
            if not all(isinstance(row, dict) and float(row.get("created_utc")) is not None
                       for row in state["rows"]): return None
        float(state["read_at"])
        if state.get("oldest") is not None: float(state["oldest"])
        return state
    except (OSError, ValueError, TypeError, KeyError): return None
def _save(room, state):
    path = _state() / "rooms" / f"{room.lower()}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp"); tmp.write_text(json.dumps(state)); os.replace(tmp, path)
def _fresh(state, now, lifetime=FRESH_S):
    return bool(state and now - float(state["read_at"]) < lifetime)
def _oldest(rows):
    kept, later = [], float("-inf")
    for row in reversed(rows):
        created = float(row["created_utc"])
        if created >= later: kept.append(created)
        later = max(later, created)
    return min(kept) if kept else None
def _needs(state, limit, since, before, now, capped=True):
    if state is None: return True
    if not state["next"] or capped and state["pages"] >= MAX_PAGES: return False
    oldest = state["oldest"]
    if oldest is None: return False
    if since is not None: return oldest > since
    count = sum(before is None or float(row["created_utc"]) < before for row in state["rows"])
    # 75 quiet-room posts can span months nobody asked for, and every page is a credit.
    return count < limit and oldest > now - 30 * 86400
def _call(room, state):
    options = {"subreddit": room, "sort": "new", "trim": True}
    if state and state["next"]: options["after"] = state["next"]
    return {"provider": MIRROR, "capability": "reddit/subreddit-posts", "options": options}
def _usage(now):
    runs = credits = 0
    try: lines = log_path().read_text().splitlines()
    except OSError: lines = []
    day = datetime.fromtimestamp(now).date()
    for line in lines:
        try:
            entry = json.loads(line); stamp = datetime.fromisoformat(entry["ts"]).timestamp()
            if datetime.fromtimestamp(stamp).date() == day:
                runs += 1; credits += int(entry["credits"])
        except (ValueError, TypeError, KeyError, OSError): pass
    return runs, credits
def _log(now, rooms, calls, credits, seconds, ok, reason):
    entry = {"ts": _iso(now), "rooms": rooms, "calls": calls, "credits": credits,
             "seconds": round(seconds, 3), "ok": ok, "reason": reason}
    log_path().parent.mkdir(parents=True, exist_ok=True)
    with log_path().open("a") as stream: stream.write(json.dumps(entry) + "\n")
def _fail(room, state, reason, now):
    if state and state["pages"]:
        state["next"] = ""
        state["partial"] = f"read back to {_iso(state['oldest'])} only ({reason})"
    else: state = {"failed": reason, "read_at": now}
    _save(room, state); return state
def ask(calls, label, *, _read=None, now=None):
    now = time.time() if now is None else float(now); runs, credits = _usage(now)
    run_bound = int(os.environ.get("KIPI_REDDIT_MAX_RUNS", MAX_RUNS_A_DAY)); credit_bound = int(os.environ.get("KIPI_REDDIT_MAX_CREDITS", MAX_CREDITS_A_DAY))
    if runs >= run_bound or credits >= credit_bound:
        raise headless.ReadFailed(f"the daily bound of Reddit reads is used up: {runs} runs, {credits} credits")
    started = time.monotonic()
    try:
        answers = (headless.read if _read is None else _read)(calls)
        if not isinstance(answers, list) or len(answers) != len(calls):
            raise headless.ReadFailed("the read did not answer every call")
    except headless.ReadFailed as exc:
        _log(now, label, len(calls), 0, time.monotonic() - started, False, str(exc))
        # Only a run that started is remembered as a failure; the daily bound is not a room's fault.
        exc._kipi_logged = True; raise
    answered = sum(isinstance(answer, dict) and "data" in answer for answer in answers)
    _log(now, label, len(calls), answered, time.monotonic() - started, True, "")
    return answers
def _run(batch, states, read, now):
    calls = [_call(room, states[room]) for room in batch]
    try: answers = ask(calls, batch, _read=read, now=now)
    except headless.ReadFailed as exc:
        if not getattr(exc, "_kipi_logged", False): raise
        for room in batch: states[room] = _fail(room, states[room], str(exc), now)
        return
    for room, answer in zip(batch, answers):
        state = states[room]
        if isinstance(answer, dict) and "error" in answer:
            error = answer["error"]; detail = error.get("message") if isinstance(error, dict) else error
            states[room] = _fail(room, state, f"r/{room}: {detail or error}", now); continue
        data = answer.get("data") if isinstance(answer, dict) else None
        rows = data.get("posts") if isinstance(data, dict) else None
        if not isinstance(rows, list):
            states[room] = _fail(room, state, f"r/{room}: the answer holds no posts list", now); continue
        if state is None:
            state = {"rows": [], "next": "", "pages": 0, "read_at": now, "oldest": None}
        page = [row for row in rows if isinstance(row, dict)
                and str(row.get("subreddit", "")).lower() == room.lower()
                and isinstance(row.get("created_utc"), (int, float))]
        # A renamed field would drop every row, and the room would look quiet.
        if rows and not page:
            states[room] = _fail(room, state, f"r/{room}: no post of the answer has this room and a date", now); continue
        # A trimmed row has no permalink, and its url is the picture, the article or, for a crosspost,
        # another thread. Raw readers take the permalink first, so it is written here, once.
        for row in page: row["permalink"] = row.get("permalink") or f"/r/{row['subreddit']}/comments/{row.get('id')}/"
        seen = {row.get("id") for row in state["rows"]}
        for row in page:
            if row.get("id") not in seen: state["rows"].append(row); seen.add(row.get("id"))
        state["oldest"] = _oldest(page) if page else state["oldest"]
        state["pages"] += 1; state["next"] = (data.get("after") or "") if rows else ""
        _save(room, state); states[room] = state
def _prefetch(rooms, limit, since, before, read, now):
    queue, states = [], {}
    for room in {room.lower(): room for room in rooms}.values():
        state = _load(room)
        # A lane loop must not start 26 runs against the same dead connection.
        if state and "failed" in state and _fresh(state, now, FAILED_S):
            states[room] = state; continue
        if not _fresh(state, now) or "failed" in state: state = None
        states[room] = state
        if state is None or _needs(state, limit, since, before, now): queue.append(room)
    while queue:
        batch, queue = queue[:20], queue[20:]
        try: _run(batch, states, read, now)
        except headless.ReadFailed as exc:
            for room in batch + queue:
                if (states[room] or {}).get("pages"): _fail(room, states[room], str(exc), now)
            raise
        for room in batch:
            state = states[room]
            if "failed" not in state and _needs(state, limit, since, before, now): queue.append(room)
def _result(room, state, limit, since, before, now):
    rows, seen = [], set()
    for row in sorted(state["rows"], key=lambda row: float(row["created_utc"]), reverse=True):
        created, identity = float(row["created_utc"]), row.get("id")
        if identity in seen or str(row.get("subreddit", "")).lower() != room.lower(): continue
        seen.add(identity)
        if (since is None or created >= since) and (before is None or created < before): rows.append(row)
    partial = state.get("partial", "")
    if not partial and state["pages"] >= MAX_PAGES and _needs(state, limit, since, before, now, False):
        partial = f"read back to {_iso(state['oldest'])} only ({state['pages']} pages)"
    return rows[:max(0, limit)], partial
def prefetch(subreddits, *, limit=25, since=None, _read=None, now=None) -> None:
    now = time.time() if now is None else float(now)
    with _lock(): _prefetch(subreddits, limit, since, None, _read or headless.read, now)
def _lane(room):
    lanes = [names for name, names in sources.LANES.items() if name != "all"
             and room.lower() in {item.lower() for item in names}]
    if not lanes: return [room]
    lane = min(lanes, key=len)
    return [room] + [item for item in lane if item.lower() != room.lower()]
def posts(subreddit, *, limit=25, since=None, before=None, _read=None, now=None):
    room, now = str(subreddit), time.time() if now is None else float(now)
    read = _read or headless.read
    with _lock():
        state = _load(room)
        fresh = _fresh(state, now) and "failed" not in state
        try:
            if not fresh or _needs(state, limit, since, before, now):
                _prefetch(_lane(room) if not fresh and 10 <= limit <= 25 else [room], limit, since, before, read, now)
        except headless.ReadFailed:
            state = _load(room)
            if not _fresh(state, now) or "failed" in state or not state.get("pages"): raise
            return _result(room, state, limit, since, before, now)
        state = _load(room)
        if state and "failed" in state: raise headless.ReadFailed(state["failed"])
        return _result(room, state, limit, since, before, now)
