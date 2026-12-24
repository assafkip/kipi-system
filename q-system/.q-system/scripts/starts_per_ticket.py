#!/usr/bin/env python3
"""Starts per ticket for any window, from the worker's own log (ASK-7444-no-repeat).

  starts_per_ticket.py --since 2026-12-24T06:00Z --until 2026-12-24T16:00Z [--detail] [--rule]

--rule replays the window through pick_reason.py, the rule the worker's pick asks, and says
for each start whether it would have been made, and why.

A START is the worker's line "start ASK-n on <branch>": a builder was launched. A round 2
inside one converge run is a start too, because it costs the same builder run.

For each start: how it ended, and what changed between it and the next one.
Read-only: this file opens the logs for reading and writes nothing.
"""
import argparse
import datetime
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pick_reason  # noqa: E402  (the rule itself, so the replay cannot drift from it)

HOME = os.path.expanduser("~")
WORKER_LOG = os.path.join(HOME, ".config/kipi/linear-worker.log")
DISPATCH_LOG = os.path.join(HOME, ".config/kipi/dispatch.log")
REVIEWS = os.path.join(HOME, ".config/kipi/pr-reviews")
REVIEW_FILE = re.compile(r"^[^_]+_(.+)__pr-(\d+)-\d{8}-\d{6}\.md$")
VERDICT_WORD = re.compile(r"VERDICT[:*\s]*(REQUEST CHANGES|BLOCK|APPROVE WITH NITS|APPROVE)")
LIVES_IN = re.compile(r"target: (ASK-\d+) lives in (\S+)")
STAMP = re.compile(rb"^\[?(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ)")
TICKET = re.compile(r"\bASK-\d+\b")
START = re.compile(r"^start (ASK-\d+) on ")

# First match wins; the order is from the most to the least specific end.
ENDS = [
    ("done", re.compile(r"already-done$|converged: ")),
    ("refused", re.compile(r"refused \((\w[\w-]*)\)")),
    ("machine halt", re.compile(r"NOT ATTEMPTED")),
    ("timeout", re.compile(r"the run timed out|wall clock ended this run")),
    ("runner failed", re.compile(r"^fail ASK-\d+ rc=")),
    ("no verdict", re.compile(r"the reviewer wrote no verdict|this run wrote no verdict")),
    ("request changes", re.compile(r"REQUEST CHANGES")),
    ("approved", re.compile(r"APPROVE")),
    ("returned to pool", re.compile(r"NOT done and is NOT held")),
    ("no PR", re.compile(r"no PR on ")),
]
# What can have changed between two starts, read from the lines between them.
CHANGES = [
    ("push", re.compile(r"pushed \S+ to origin \(([0-9a-f]{8})")),
    ("wip commit", re.compile(r"the worker committed the runner's edits")),
    ("verdict", re.compile(r"round \d+ -> (REQUEST CHANGES|APPROVE) \(head [0-9a-f]{8}")),
    ("red check", re.compile(r"PR #\d+ red on (\S+)")),
    ("ladder rung", re.compile(r"cap-ladder rung (\d)")),
    ("conflict", re.compile(r"but (DIRTY|CONFLICTING): a rebase round")),
]


def window(path, since, until):
    """The stamped lines of [since, until). The whole file is read: a search by halves went
    wrong on the real log, because a builder's output quotes older stamped lines. A full read
    of 260 MB is about 10 seconds."""
    lo, hi = since.encode(), until.encode()
    try:
        fh = open(path, "rb")
    except OSError:
        return
    with fh:
        for raw in fh:
            if raw[:1] not in (b"2", b"["):
                continue
            m = STAMP.match(raw)
            if m and lo <= m.group(1) < hi:
                yield m.group(1).decode(), raw.decode("utf-8", "replace").rstrip("\n").split(" ", 1)[-1]


def review_events(since, until, evts, reviews):
    """One line per review file written in the window: "review landed ASK-n PR #m: <verdict>".

    The worker's log names only the reviews its own run started. A redrive's or the ladder's
    review of ASK-7913 at 12:32Z was in no line of it, so the first replay held a start that
    had a new REQUEST CHANGES to answer.
    """
    repo, pr_of = {}, {}
    for _, _, text in evts:
        m = LIVES_IN.search(text)
        if m:
            name = os.path.basename(m.group(2).rstrip("/"))
            repo[m.group(1)] = {"consulting": "ASK_AI_consultant"}.get(name, name)
        m, t = PR_OF.search(text), of_ticket(text)
        if m and t:
            pr_of[(repo.get(t, ""), m.group(1))] = t
    out = []
    try:
        names = os.listdir(reviews)
    except OSError:
        return out
    for name in names:
        m = REVIEW_FILE.match(name)
        t = pr_of.get((m.group(1), m.group(2))) if m else None
        if not t:
            continue
        path = os.path.join(reviews, name)
        at = datetime.datetime.fromtimestamp(os.path.getmtime(path), datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        if since <= at < until:
            with open(path, encoding="utf-8", errors="replace") as fh:
                said = VERDICT_WORD.findall(fh.read())
            if said:
                out.append((at, "review", "review landed %s PR #%s: %s" % (t, m.group(2), said[-1])))
    return out


def events(since, until, worker_log=WORKER_LOG, dispatch_log=DISPATCH_LOG, reviews=None):
    seen, out = set(), []
    for src, path in (("worker", worker_log), ("dispatch", dispatch_log)):
        for at, text in window(path, since, until):
            if (at, text) in seen:   # the worker's lines are teed, so each stands there twice
                continue
            seen.add((at, text))
            out.append((at, src, text))
    out.sort(key=lambda e: e[0])
    if reviews:
        out += review_events(since, until, out, reviews)
        out.sort(key=lambda e: e[0])
    return out


def of_ticket(text):
    """The one ticket a line is about, or None for a list of held tickets."""
    ids = set(TICKET.findall(text))
    return ids.pop() if len(ids) == 1 else None


def runs(evts):
    """{ticket: [run]}; a run is {"at", "end", "ends", "changed", "lines"}."""
    out = {}
    for at, src, text in evts:
        if "[dry]" in text or text.startswith(("open PRs:", "worker: started ticket(s) held")):
            continue
        t = of_ticket(text)
        if not t:
            continue
        m = START.match(text) if src == "worker" else None
        if m:
            out.setdefault(t, []).append({"at": at, "ends": [], "changed": [], "lines": []})
            continue
        if t not in out:
            continue
        run = out[t][-1]
        run["lines"].append((at, text))
        for name, rx in ENDS:
            m = rx.search(text)
            if m:
                word = name if not m.groups() or not m.group(1) else "%s (%s)" % (name, m.group(1))
                if word not in run["ends"]:
                    run["ends"].append(word)
        for name, rx in CHANGES:
            m = rx.search(text)
            if m:
                word = " ".join([name] + [g for g in m.groups() if g])
                if word not in run["changed"]:
                    run["changed"].append(word)
    order = [n for n, _ in ENDS]
    for rows in out.values():
        for run in rows:
            run["ends"].sort(key=lambda w: order.index(w.split(" (")[0]))
            run["end"] = run["ends"][0] if run["ends"] else "no end line"
    return out


PUSHED = re.compile(r"pushed \S+ to origin \(([0-9a-f]{8})")
PR_OF = re.compile(r"(?:opened PR #|review PR #|run-result ASK-\d+ session=\S+ pr=)(\d+)")
NEW_VERDICT = re.compile(r"^(?:ASK-\d+: |review landed ASK-\d+ PR #\d+: )(REQUEST CHANGES|BLOCK|APPROVE[A-Z ]*?)(?: \(round \d+\)|$)")
AT_HEAD = re.compile(r"^next actor \S+ worker -- PR #(\d+) has (REQUEST CHANGES|BLOCK) at its head ([0-9a-f]{8})")
REBASE = re.compile(r"^next actor \S+ worker -- PR #\d+ is approved at its head ([0-9a-f]{8}) but ")
RED = re.compile(r"^red-CI redrive: handing (ASK-\d+) back")


def epoch(at):
    return datetime.datetime.fromisoformat(at.replace("Z", "+00:00")).timestamp()


def replay(evts):
    """[(ticket, at, answer, why)], one per start of the log, by the rule the pick asks.

    The state is what the log says it was. A start the rule refuses does not become "the last
    start": the next one is compared with the last start the rule let through. What the
    refused run did in the log (a push, a halt) still happened there, so a halt of a refused
    run is left out and its pushes are kept: that can only let MORE starts through.
    """
    states, last, open_run, rows = {}, {}, {}, []
    for at, src, text in evts:
        red = RED.match(text)
        t = red.group(1) if red else of_ticket(text)
        if not t or "[dry]" in text:
            continue
        now = states.setdefault(t, {"pr": "", "head": "", "verdict": "", "conflict": "", "text": "log",
                                    "handoff": ""})
        if START.match(text) and src == "worker":
            seen = dict(now, at=epoch(at))
            answer, why = pick_reason.decide(last.get(t), seen)
            rows.append((t, at, answer, why))
            open_run[t] = answer == "go"
            if answer == "go":
                last[t] = dict(seen, retried=True) if why == pick_reason.WAITED else seen
            continue
        m = PUSHED.search(text)
        if m:
            now["head"] = m.group(1)
        m = PR_OF.search(text)
        if m:
            now["pr"] = m.group(1)
        m = NEW_VERDICT.match(text)
        if m:
            now["verdict"] = "%s@%s@%s" % (m.group(1), now["head"], at)
        m = AT_HEAD.match(text)
        if m:
            now["pr"], now["head"] = m.group(1), m.group(3)
            if "@%s@" % m.group(3) not in now["verdict"]:
                now["verdict"] = "%s@%s@%s" % (m.group(2), m.group(3), at)
        m = REBASE.match(text)
        if m:
            now["head"] = now["conflict"] = m.group(1)
        if red:
            now["handoff"] = "a red check (%s)" % at
        if t in last and open_run.get(t):
            if "NOT ATTEMPTED --" in text:
                last[t]["halted"] = True
            elif "the second runner is unavailable" in text:
                last[t]["waited"] = True
            elif "labelled needs-scope" in text or "labelled blocked:capability" in text:
                last[t] = {"parked": "its label", "at": last[t]["at"]}
    return rows


def print_replay(evts, detail):
    rows = replay(evts)
    tickets = max(1, len({r[0] for r in rows}))
    made = [r for r in rows if r[2] == "go"]
    # A held or handed-over ticket is not gone. Its next start comes from an event the log
    # cannot show, so each such ticket is counted once more in the upper figure.
    late = {}
    for t, at, answer, _ in rows:
        late[t] = answer != "go"
    print("real:      %d starts on %d tickets, %.2f per ticket" % (len(rows), tickets, len(rows) / tickets))
    print("this rule: %d starts, %.2f per ticket; at most %d (%.2f) with one later start for each "
          "ticket still held at the end" % (len(made), len(made) / tickets, len(made) + sum(late.values()),
                                            (len(made) + sum(late.values())) / tickets))
    unnamed = [r for r in made if not r[3]]
    print("repeats let through without a named reason: %d" % len(unnamed))
    groups = {}
    for _, _, answer, why in rows:
        key = (answer, re.sub(r"#\d+|\b[0-9a-f]{8}\b|\(.*?\)", "..", why))
        groups[key] = groups.get(key, 0) + 1
    for (answer, why), n in sorted(groups.items(), key=lambda kv: -kv[1]):
        print("%4d %-6s %s" % (n, answer, why))
    if detail:
        for t, at, answer, why in rows:
            if answer != "go":
                print("  %s %s %s: %s" % (t, at[11:16], answer, why))


def iso(value):
    at = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if at.tzinfo is None:
        at = at.astimezone()
    return at.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Starts per ticket in a window")
    ap.add_argument("--since", required=True)
    ap.add_argument("--until", default=datetime.datetime.now(datetime.timezone.utc).isoformat())
    ap.add_argument("--worker-log", default=WORKER_LOG)
    ap.add_argument("--dispatch-log", default=DISPATCH_LOG)
    ap.add_argument("--reviews", default=REVIEWS, help="the review files, read with --rule")
    ap.add_argument("--detail", action="store_true", help="each start, its end, and what changed after it")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--rule", action="store_true", help="replay the window through pick_reason.py")
    a = ap.parse_args(argv)
    if not os.path.exists(a.worker_log):
        print("no worker log at %s" % a.worker_log, file=sys.stderr)
        return 2
    evts = events(iso(a.since), iso(a.until), a.worker_log, a.dispatch_log, a.reviews if a.rule else None)
    if a.rule:
        print_replay(evts, a.detail)
        return 0
    table = runs(evts)
    starts = sum(len(r) for r in table.values())
    if a.json:
        print(json.dumps({"starts": starts, "tickets": len(table),
                          "runs": {t: [{k: r[k] for k in ("at", "end", "ends", "changed")} for r in rows]
                                   for t, rows in table.items()}}, indent=1))
        return 0
    print("%d starts on %d tickets, %.2f per ticket" % (starts, len(table), starts / max(1, len(table))))
    for t, rows in sorted(table.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        if a.detail:
            print("%s: %d" % (t, len(rows)))
            for r in rows:
                print("  %s  %s  | then: %s" % (r["at"][5:16], ", ".join(r["ends"]) or "no end line",
                                               ", ".join(r["changed"]) or "NOTHING CHANGED"))
        else:
            print("  %-9s %d  %s" % (t, len(rows), " > ".join(r["end"] for r in rows)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
