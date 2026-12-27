"""ScrapeCreators, through the CLI's Firecrawl connection, is the source for Reddit rooms and searches. Arctic Shift stays only for an author's history, which the new source cannot read, and fails with its own reason while it is down; nothing else reads Reddit.
Founder-directed 2026-12-27: "make sure that is switcheed eveywhere so we can query and scrape reddit".

The source list lives in `reddit_arctic.sources`. The fetch lives here. The
transport lives in `reddit_arctic.transport`. A consumer picks a lane or passes
rooms, and gets normalized posts plus a per-room status:

    from reddit_arctic import collector
    report = collector.collect(lane="threat_signals", day="2026-12-18")
    report["items"]    # normalized posts, each with its subreddit and mirror
    report["sources"]  # {"r/Scams": {"ok": True, "n": 12, ...}}
    report["breaks"]   # plain-word records for a failed or empty room

WHY BREAKS ARE IN THE RETURN VALUE. r/Scams, r/phishing and r/antivirus
returned zero rows on 2026-12-09, through a second mirror since removed, and the
threat feed read that as a quiet day. A mirror that answers with zero rows is not proof the
room is quiet, and a mirror that refuses is not an empty room either. Both now
carry a `break` sentence a caller can print or file, instead of silently
becoming `n: 0` with no explanation.

THE DAY WINDOW IS RE-APPLIED HERE. A window enforced only in the URL is one the
server may ignore, and a retired mirror did exactly that. When `day` is given,
the collector pages Arctic with the window in the URL and then filters the rows
locally, so a row outside the day never counts as that day.
"""
from __future__ import annotations

import datetime as dt
import sys

from reddit_arctic import headless, pages, sources, transport

MAX_LIMIT = 100


def _clean(subreddit: str) -> str:
    return (subreddit or "").lstrip("/").removeprefix("r/").strip().rstrip("/")


def resolve(subreddits=None, lane=None) -> tuple[str, ...]:
    """The rooms to read, cleaned and deduped, from an explicit list or a lane."""
    if subreddits is None:
        chosen = sources.for_lane(lane or "all")
    elif isinstance(subreddits, str):
        chosen = (subreddits,)
    else:
        chosen = tuple(subreddits)
    seen: set[str] = set()
    out: list[str] = []
    for name in chosen:
        clean = _clean(name)
        if clean and clean.lower() not in seen:
            seen.add(clean.lower())
            out.append(clean)
    return tuple(out)


def _epoch(value) -> int | None:
    if isinstance(value, (int, float)):
        return int(value)
    if not value:
        return None
    try:
        return int(dt.datetime.fromisoformat(
            str(value).replace("Z", "+00:00")).timestamp())
    except ValueError:
        return None


def _normalise(row: dict, subreddit: str, transport_module) -> dict:
    """Transport normalization, with raw fields preserved as a fallback.

    A test double may implement only the fields its caller reads. Merging the
    raw row first keeps ids, permalinks, scores and comment counts available,
    while the transport's normalized fields win where they exist.
    """
    normalize = getattr(transport_module, "normalize", None)
    normalized = normalize(row, subreddit) if callable(normalize) else {}
    if not isinstance(normalized, dict):
        normalized = {}
    out = dict(row)
    out.update(normalized)
    out["title"] = (out.get("title") or "").strip()
    out["body"] = out.get("body") or row.get("selftext") or row.get("text") or ""
    out["subreddit"] = out.get("subreddit") or subreddit
    out["id"] = out.get("id") or row.get("id") or ""
    out["permalink"] = out.get("permalink") or row.get("permalink") or ""
    if not out.get("url"):
        out["url"] = row.get("url") or ""
    out["score"] = out.get("score") if out.get("score") is not None else 0
    out["num_comments"] = (out.get("num_comments")
                           if out.get("num_comments") is not None else 0)
    if not out.get("created"):
        created = row.get("created") or row.get("created_utc")
        if isinstance(created, (int, float)):
            created = dt.datetime.fromtimestamp(
                created, dt.timezone.utc).isoformat()
        out["created"] = created or ""
    return out


def _page_day(subreddit: str, day: str, *, max_items: int, max_pages: int,
              transport_module) -> tuple[list[dict], str | None, int]:
    """One day of a room, paged from Arctic and filtered locally."""
    start = dt.datetime.fromisoformat(day).replace(tzinfo=dt.timezone.utc)
    lo = int(start.timestamp())
    hi = lo + 86400
    next_day = (start.date() + dt.timedelta(days=1)).isoformat()
    limit = min(max_items, MAX_LIMIT)
    raw: list[dict] = []
    seen: set = set()
    mirror = None
    cursor = next_day
    pages = 0
    while pages < max_pages:
        page = None
        for attempt in (1, 2):
            try:
                page, mirror = transport_module.fetch_posts(
                    subreddit, limit=limit, after=day, before=cursor)
                break
            except Exception:
                if attempt == 2:
                    raise
        pages += 1
        fresh = [r for r in page if r.get("id") not in seen]
        seen.update(r.get("id") for r in fresh)
        raw.extend(fresh)
        if mirror != "arctic" or len(page) < limit or not fresh:
            break
        oldest = min(int(r.get("created_utc") or hi) for r in page)
        nxt = str(oldest + 1)
        if nxt == cursor:
            break
        cursor = nxt
    kept = [r for r in raw
            if (lambda stamp: stamp is not None and lo <= stamp < hi)(
                _epoch(r.get("created_utc") or r.get("created")))]
    return kept, mirror, pages


def collect(subreddits=None, *, lane=None, day=None, max_items: int = 100,
            max_pages: int = 8, transport_module=None, subs=None) -> dict:
    """Collect every requested room and report each one, including zero.

    `subreddits` (or its `subs` alias) is an explicit iterable, `lane` names a
    view in `reddit_arctic.sources`, and with neither the flat `SOURCES` list
    is read. `day` adds the local day window. `transport_module` is the test
    seam.
    """
    if subreddits is None and subs is not None:
        subreddits = subs
    t = transport if transport_module is None else transport_module; real = t is transport
    rooms = resolve(subreddits, lane)
    start = dt.datetime.fromisoformat(day).replace(tzinfo=dt.timezone.utc) if day else None
    since = int(start.timestamp()) if start else None
    if real:
        try: pages.prefetch(rooms, limit=max_items, since=since)
        except headless.ReadFailed: pass  # Each room names its own failure below.
    items: list[dict] = []
    statuses: dict[str, dict] = {}
    breaks: list[dict] = []
    for sub in rooms:
        key = "r/" + sub; partial = ""
        try:
            if day and real:
                raw, partial = pages.posts(sub, limit=max_items * max_pages, since=since, before=since + 86400)
                raw = [r for r in raw if (lambda stamp: stamp is not None and since <= stamp < since + 86400)(_epoch(r.get("created_utc") or r.get("created")))]
                mirror, page_count = pages.MIRROR, 1
                rows = [_normalise(r, sub, t) for r in raw]
            elif day:
                raw, mirror, page_count = _page_day(
                    sub, day, max_items=max_items, max_pages=max_pages,
                    transport_module=t)
                rows = [_normalise(r, sub, t) for r in raw]
            else:
                rows = [_normalise(r, sub, t)
                        for r in t.recent(sub, max_items=max_items)]
                mirror = next((r.get("mirror") for r in rows if r.get("mirror")),
                              pages.MIRROR if real else "arctic")
                page_count = 1
            for row in rows:
                row = dict(row)
                row.setdefault("source", "reddit")
                row.setdefault("where", key)
                row.setdefault("mirror", mirror)
                items.append(row)
            status = {"ok": True, "via": mirror, "n": len(rows), "pages": page_count}
            if partial:
                status["partial"] = partial; print(f"[reddit] {key}: {partial}", file=sys.stderr)
            if not rows and partial:
                # Zero rows of a day the read never reached says nothing about that day.
                raise transport.RedditFetchFailed(partial)
            if not rows:
                reason = ("%s returned 0 posts from %s. The mirror answered, "
                          "but the room gave no rows." % (key, mirror))
                status["break"] = reason
                breaks.append({"source": key, "kind": "empty", "reason": reason})
            statuses[key] = status
        except Exception as exc:  # noqa: BLE001 - recorded and reported, never empty
            error = "%s: %s" % (type(exc).__name__, str(exc)[:200])
            reason = "%s could not be read: %s" % (key, error)
            statuses[key] = {"ok": False, "error": error, "break": reason}
            breaks.append({"source": key, "kind": "fetch", "reason": reason})
    return {"items": items, "sources": statuses, "breaks": breaks}


# A name a caller can use when it thinks of this as the Reddit collection step.
collect_reddit = collect


__all__ = ["MAX_LIMIT", "collect", "collect_reddit", "resolve"]