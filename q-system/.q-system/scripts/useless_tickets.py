#!/usr/bin/env python3
"""Who raises tickets no builder can fix? One ledger, one report (ASK-7789).

Founder, 2026-12-22, by voice: "we need a way to track useless tickets that are
being opened so we can identify what's opening them."

Two doors file tickets, and both refuse a line nobody can fix
(RULE-2026-12-21-NOUNBUILDABLE). A refusal alone hides its producer: noise.log held
257 refused lines and named none of the files that raised them. Here every refused
line, and every ticket canceled as unbuildable, is one row with the producer's file.

How rows get in, one way per door so no line is counted twice:
  * Chief's door (chief/linear.py) calls `append` when it refuses.
  * alert-to-linear.py already writes each refusal to noise.log. `ingest` copies the
    new ones and finds the file with that script's own source_emitter(). Only tagged
    rows count: an untagged row is routine progress that was never ticket-shaped.
  * `ingest_closed` reads the tickets that did open and were then canceled or marked
    duplicate, whoever closed them (this file's cleanup, triage, a person), and writes
    one action="canceled" row for each the rule refuses. Nothing wrote those rows before
    2026-12-22, so the report could not see a ticket that got through.

Who reads it: `kipi useless-tickets`, and fleet-health-daily.py's useless-lines
detector, which files one ticket per producer that keeps doing it."""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import fcntl
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

LEDGER_ENV = "KIPI_USELESS_TICKETS_LEDGER"
NOISE_ENV = "KIPI_USELESS_TICKETS_NOISE_LOG"
HERE = Path(__file__).resolve().parent

#: A line whose file could not be found. Reported, never ticketed: a ticket that names
#: no file is the thing this module exists to stop.
UNNAMED = "unnamed"

# Chosen on noise.log 2026-12-13..22, lines per producer in 7 days: kipi-dispatch.sh 35,
# pr-review-agent.sh 26, then disk_janitor.py 6 (one a day), findings_writer.py 4 and
# singles. 10 splits the two that repeat from every once-a-day line.
WINDOW_DAYS = 7
MIN_LINES = 10
#: A producer that stopped was fixed, or its cause passed. kipi-dispatch.sh raised 35
#: and then none: a ticket for it would ask for work already done.
STILL_RAISING_DAYS = 1
#: The gate logs a line no `families` entry knows. That default would mute a new
#: emitter's real failure for good, so one seen on two days is told to declare itself.
UNDECLARED = "undeclared: no family"
UNDECLARED_DAYS = 2

_NOISE_ROW = re.compile(r"^(\d{9,}) \[(no-consumer|not-a-failure|no-builder)\] (.*)$")
_TAG = re.compile(r"^\[([^\]]+)\]\s*")


def _in_test() -> bool:
    """fleet-health-daily.py's own three-part answer: a test-*.py run by plain python3
    has no pytest in it, and test-fleet-health-daily.py runs every shipped detector.
    A command a test starts has neither, only pytest's variable: `kipi useless-tickets`
    read the real Linear from its own test until this line (2026-12-22)."""
    argv0 = os.path.basename((getattr(sys, "argv", None) or [""])[0])
    return "_pytest" in sys.modules or bool(os.environ.get("PYTEST_CURRENT_TEST")) or os.environ.get("KIPI_TEST") == "1" or argv0.startswith("test")


def ledger_path() -> Path:
    env = os.environ.get(LEDGER_ENV)
    if env:
        return Path(env)
    if _in_test():
        raise RuntimeError(f"a test must set {LEDGER_ENV}; the default is the live ledger")
    return Path.home() / ".local" / "state" / "kipi" / "useless-tickets.jsonl"


def noise_log_path() -> Path:
    env = os.environ.get(NOISE_ENV)
    if env:
        return Path(env)
    if _in_test():
        raise RuntimeError(f"a test must set {NOISE_ENV}; the default is the live log")
    return Path.home() / ".cache" / "kipi" / "alert-to-linear" / "noise.log"


def _iso(at) -> str:
    if at is None:
        at = dt.datetime.now(dt.timezone.utc)
    elif isinstance(at, (int, float)):
        at = dt.datetime.fromtimestamp(at, dt.timezone.utc)
    elif isinstance(at, str):
        at = dt.datetime.fromisoformat(at.replace("Z", "+00:00"))
    return at.astimezone(dt.timezone.utc).isoformat(timespec="seconds")


def _id(row: dict) -> tuple:
    """A ticket is canceled once; a refused line is one door, one moment, one text."""
    if row.get("ticket"):
        return ("ticket", row["ticket"])
    return (row.get("door"), row.get("at"), row.get("line"))


def read(path: Path | None = None) -> list[dict]:
    try:
        text = (path or ledger_path()).read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    rows = []
    for line in text.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue  # a torn last line is one lost row, never a lost report
        if isinstance(row, dict) and row.get("at"):
            rows.append(row)
    return rows


def _write(rows: list[dict]) -> int:
    """The only writer. Locked, because Chief's jobs and the daily health run append
    from different processes; a row already there is not written twice."""
    path = ledger_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        have = {_id(r) for r in read(path)}
        new = []
        for r in rows:
            if _id(r) not in have:
                have.add(_id(r))
                new.append(r)
        fh.write("".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in new))
        fh.flush()
    return len(new)


def row(door: str, producer: str, line: str, cause: str, job: str | None = None,
        ticket: str | None = None, action: str = "refused", at=None) -> dict:
    return {"at": _iso(at), "door": door, "producer": producer or UNNAMED, "job": job,
            "line": " ".join((line or "").split())[:300], "cause": " ".join((cause or "").split())[:300],
            "ticket": ticket, "action": action}


def append(**fields) -> int:
    return _write([row(**fields)])


def _alert_module():
    spec = importlib.util.spec_from_file_location("alert_to_linear_for_ledger", HERE / "alert-to-linear.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _gate():
    return _module("exec_ticket_gate_for_ledger", HERE / "exec_ticket_gate.py")


_CHIEF_KEY = re.compile(r"^chief-bot:\S+?:\s+")


def _finder():
    """source_emitter() over the fleet repos and chief, one search per distinct line."""
    mod, rows = _alert_module(), _gate()._registry().get("producers") or []
    extra = next((r.get("emitter_repos") for r in rows if r.get("id") == "alert-to-linear"), None)
    found: dict = {}

    def find(line):
        if line not in found:
            found[line] = mod.source_emitter(_CHIEF_KEY.sub("", line), extra)
        return found[line]
    return find


def producer_of(line: str, find=None) -> str:
    """"kipi-system:kipi-dispatch.sh" for the script whose source holds these words."""
    path = (find or _finder())(line)
    if path and os.path.isabs(path):
        p = Path(path)
        root = next((d for d in p.parents if (d / ".git").exists()), None)
        # This checkout is kipi-system whatever its folder is called: the job runs from
        # a pinned checkout and a builder from a worktree.
        name = "kipi-system" if root == HERE.parents[2] else root.name if root else ""
        return f"{name}:{p.relative_to(root).as_posix()}" if root else p.as_posix()
    tag = _TAG.match(line)
    return f"{UNNAMED}:{tag.group(1)}" if tag else UNNAMED


def ingest(find=None) -> int:
    """Copy alert-to-linear.py's refusals out of noise.log. Safe to run any time: a
    line already in the ledger is skipped before its (slow) source search."""
    try:
        text = noise_log_path().read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return 0
    have = {_id(r) for r in read()}
    new = []
    for raw in text.splitlines():
        m = _NOISE_ROW.match(raw)
        if not m:
            continue
        line, _, why = m.group(3).partition(" :: ")
        if line.startswith("spillover sp-"):
            continue  # a real defect the spillover ledger holds; the door only stops a second copy
        job = _TAG.match(line)
        r = row("kipi", UNNAMED, line, f"{m.group(2)}: {why}", job=job.group(1) if job else None, at=int(m.group(1)))
        if _id(r) not in have:
            find = find or _finder()
            r["producer"] = producer_of(line, find)
            new.append(r)
    return _write(new) if new else 0


CLOSED_Q = """query($team: String!, $since: DateTimeOrDuration!, $after: String) {
  issues(first: 50, after: $after, filter: { team: { key: { eq: $team } }, canceledAt: { gte: $since } }) {
    pageInfo { hasNextPage endCursor }
    nodes { identifier title description createdAt canceledAt attachments(first: 10) { nodes { url } } } } }"""
OPEN_Q = """query($team: String!, $since: DateTimeOrDuration!, $after: String) {
  issues(first: 50, after: $after, filter: { team: { key: { eq: $team } }, createdAt: { gte: $since },
      state: { type: { in: ["triage", "backlog", "unstarted"] } } }) {
    pageInfo { hasNextPage endCursor }
    nodes { identifier title description createdAt attachments(first: 10) { nodes { url } }
            comments(first: 50) { nodes { user { app } } } } } }"""


def _pull(ln, query: str, days: float) -> list[dict]:
    nodes, after = [], None
    while True:
        page = (ln.graphql(query, {"team": "ASK", "since": f"-P{int(days)}D", "after": after}) or {}).get("issues") or {}
        nodes += page.get("nodes") or []
        info = page.get("pageInfo") or {}
        if not info.get("hasNextPage") or not info.get("endCursor"):
            return nodes
        after = info["endCursor"]


def has_pr(issue: dict) -> bool:
    return any("/pull/" in (a.get("url") or "") for a in ((issue.get("attachments") or {}).get("nodes") or []))


_PRODUCER_LINE = re.compile(r"^producer: (\S+)", re.M)
#: Chief's own work asks: a lesson to build, a build he asked for. Never alerts.
_CHIEF_WORK = ("learned-lesson:", "sana-build")


def door_of(issue: dict) -> str | None:
    """Which alert door opened this ticket; None for work a session or a sweep filed."""
    body = issue.get("description") or ""
    if "Filed automatically by the fleet alert path" in body:
        return "kipi"
    if "Filed by the cloud health check" in body:
        return "chief-cloud"
    pid = _PRODUCER_LINE.search(body)
    return "chief" if pid and not pid.group(1).startswith(_CHIEF_WORK) else None


CHIEF_ROOT_ENV = "KIPI_CHIEF_RUNTIME"


def _chief_rule():
    root = Path(os.environ.get(CHIEF_ROOT_ENV) or Path.home() / ".local/state/chief/runtime/chief")
    return _module("chief_ticket_rule", root / "chief" / "ticket_rule.py")


def judge(issue: dict, gate=None, alerts=None, chief=None) -> dict | None:
    """What the door that opened this ticket says about its line today: {door, line,
    cause, verdict, key}. None when no alert door opened it. Chief's door adds what only
    its run records know, so its own module answers for its lines."""
    door = door_of(issue)
    if not door:
        return None
    gate, title, body = gate or _gate(), issue.get("title") or "", issue.get("description") or ""
    if door == "kipi":
        line = gate.raw_line(title, body)
        if "spillover sp-" in line[:80]:
            return None
        alerts = alerts or _alert_module()
        d = gate.ticket_decision(line, exempt=alerts.budget_class(line) != "budgeted")
        return {"door": door, "line": line, "cause": d["cause"], "verdict": d["verdict"], "key": d["key"]}
    chief = chief or _chief_rule()
    at = dt.datetime.fromisoformat(issue["createdAt"].replace("Z", "+00:00")) if issue.get("createdAt") else None
    why = chief.refusal(gate, title, body, now=at, root=Path.home() / ".config")
    return {"door": door, "line": title, "cause": why, "verdict": "log" if why else "file",
            # The deployed Chief can be a merge behind this file: no key, no fold.
            "key": chief.cause_key(gate, title) if hasattr(chief, "cause_key") else None}


class NotJudged(RuntimeError):
    """Some canceled tickets could not be judged. Raised after every other row is written.
    `tickets` holds only what stays the same tomorrow: a finding's body is hashed."""

    def __init__(self, tickets: list, wrote: int):
        self.tickets = "; ".join(tickets[:5])
        super().__init__(f"{len(tickets)} canceled ticket(s) not judged, {wrote} recorded: {self.tickets}")


def ingest_closed(ln=None, days: float = WINDOW_DAYS, find=None, judged=None) -> int:
    """One row for each ticket that opened, was canceled, carries no PR, and that the rule
    refuses today: a useless ticket that got through, with the file that raised it."""
    alerts = _alert_module()
    ln = ln or alerts._load_linear()
    have = {_id(r) for r in read()}
    todo = [i for i in _pull(ln, CLOSED_Q, days)
            if ("ticket", i["identifier"]) not in have and not has_pr(i) and door_of(i)]
    if not todo:
        return 0
    gate = _gate()
    chief = _chief_rule() if judged is None and any(door_of(i) != "kipi" for i in todo) else None
    new, broken = [], []
    for issue in todo:
        try:
            j = judged(issue) if judged else judge(issue, gate, alerts, chief)
        except Exception as exc:  # one unreadable ticket must not cost every other row
            broken.append(f"{issue['identifier']} ({exc.__class__.__name__}: {str(exc)[:120]})")
            continue
        if j and j["verdict"] != "file":
            find = find or _finder()
            tag = _TAG.match(j["line"])
            new.append(row(j["door"], producer_of(j["line"], find), j["line"], j["cause"],
                           job=tag.group(1) if tag else None, ticket=issue["identifier"],
                           action="canceled", at=issue.get("canceledAt")))
    wrote = _write(new) if new else 0
    if broken:
        raise NotJudged(broken, wrote)
    return wrote


def sync_closed(ingest=None) -> tuple[str, list[dict]]:
    """(note, findings): ingest_closed for the daily run and the report. An outage is a
    note, said and never raised, so the rows already on disk still print. A ticket this
    file cannot judge is a defect in the rule's code, so it is a finding too: without it
    the daily run read clean while that ticket was missing from the count for good."""
    if _in_test() and ingest is None:
        return "", []
    try:
        (ingest or ingest_closed)()
        return "", []
    except NotJudged as exc:
        print(f"useless-tickets: {exc}", file=sys.stderr)
        return str(exc), [{
            "subject": "useless-tickets-not-judged",
            "title": "useless_tickets.py cannot judge a canceled ticket, so its count is short",
            "body": (f"`q-system/.q-system/scripts/useless_tickets.py` `judge()` raised.\n\n{exc.tickets}\n\n"
                     f"## Action\nFix `judge()`, or the `ticket_rule.py` it loads, so each ticket named above is judged.\n\n"
                     f"## Done when\n`kipi useless-tickets` exits 0, and `q-system/.q-system/tests/test_ticket_decision.py` "
                     f"holds the line that raised."),
        }]
    except Exception as exc:
        said = f"canceled tickets not read this time ({exc.__class__.__name__}: {str(exc)[:120]})"
        print(f"useless-tickets: {said}", file=sys.stderr)
        return said, []


# --- cleanup: the open tickets the rule refuses today -----------------------

CLOSED_TYPES = ("canceled", "duplicate", "completed")


def _lanes() -> set[str]:
    mod = _module("lane_mark_for_ledger", HERE / "lane-mark.py")
    return {lane[0] for lane in mod.live_lanes(dt.datetime.now(dt.timezone.utc))}


def cleanup_plan(issues: list[dict], lanes: set[str], judged=judge) -> dict:
    """{cancel: [...], kept: [...]}. A ticket goes when its own door refuses its line
    today, or when an older open ticket holds the same cause. Kept whatever the rule
    says: one with a PR, a live lane, or a comment a person wrote."""
    cancel, kept, first = [], [], {}
    for issue in sorted(issues, key=lambda i: (i.get("createdAt") or "", i["identifier"])):
        j = judged(issue)
        if not j:
            continue
        cause = j["cause"] if j["verdict"] != "file" else ""
        if not cause and j["key"]:
            if j["key"] in first:
                cause = f"same cause as {first[j['key']]}, which is open and holds it ({j['key']})"
            else:
                first[j["key"]] = issue["identifier"]
        if not cause:
            continue
        r = {"ticket": issue["identifier"], "door": j["door"],
             "line": " ".join(j["line"].split())[:300], "cause": cause}
        people = [c for c in ((issue.get("comments") or {}).get("nodes") or [])
                  if not (c.get("user") or {}).get("app", True)]
        hold = ("it has a PR" if has_pr(issue) else "a lane is working it" if issue["identifier"] in lanes
                else "it was commented on by hand" if people
                # No family said no: nobody has judged it. ASK-7177 (a repo's test gates cannot
                # run) is real work and was on the first cancel list (2026-12-22).
                else "no family declares it" if cause.startswith("undeclared") else "")
        if hold:
            kept.append({**r, "kept": hold})
        else:
            cancel.append(r)
    return {"cancel": cancel, "kept": kept}


STATE_Q = "query($id: String!) { issue(id: $id) { identifier state { name type } } }"


def _close(ticket: str, why: str) -> str:
    """linear-sync.py's own close verb: it comments first, refuses work in flight, and
    writes the undo command on the ticket."""
    r = subprocess.run([sys.executable, str(HERE / "linear-sync.py"), "close", ticket,
                        "--source", "the ASK-7789 cleanup", "--reason", why, "--apply"],
                       capture_output=True, text=True)
    return "" if r.returncode == 0 else (r.stderr or r.stdout).strip()[-200:]


def cleanup_apply(plan: dict, ln, close=_close) -> int:
    """Cancel exactly the saved list, then read every one back. Safe to run again: a
    ticket already closed is only read."""
    left = []
    for r in plan["cancel"]:
        def state():
            return (((ln.graphql(STATE_Q, {"id": r["ticket"]}) or {}).get("issue") or {}).get("state") or {})
        now, said = state(), ""
        if now.get("type") not in CLOSED_TYPES:
            said = close(r["ticket"], "No builder can fix this line, so it is not a ticket "
                         "(RULE-2026-12-21-NOUNBUILDABLE, ASK-7789).\n"
                         f"Cause: {r['cause']}\nLine: `{r['line'].replace('`', chr(39))}`")
            now = state()
        print(f"{r['ticket']}  {now.get('name')}  {said}".rstrip())
        if now.get("type") not in CLOSED_TYPES:
            left.append(r["ticket"])
    n = len(plan["cancel"])
    print(f"{n - len(left)} of {n} read back closed" + (f"; still open: {', '.join(left)}" if left else ""))
    return 1 if left else 0


def shape(line: str) -> str:
    """The line with what changes from day to day, and the repo it was about, taken out."""
    line = _TAG.sub("", line)
    return re.sub(r"\d[\d.:,]*", "N", re.sub(r"\bASK-\d+\b", "ASK-N", line))[:160].rstrip()


def rank(rows: list[dict], days: float, now: dt.datetime | None = None) -> list[dict]:
    """[{producer, lines, refused, canceled, last, shapes, causes, jobs}], most first."""
    since = _iso((now or dt.datetime.now(dt.timezone.utc)) - dt.timedelta(days=days))
    until = _iso(now)
    by = collections.defaultdict(list)
    for r in rows:
        if since <= r["at"] <= until:
            by[r.get("producer") or UNNAMED].append(r)
    out = []
    for producer, rs in by.items():
        out.append({"producer": producer, "lines": len(rs),
                    "refused": sum(r.get("action") == "refused" for r in rs),
                    "canceled": sum(r.get("action") == "canceled" for r in rs),
                    "last": max(r["at"] for r in rs),
                    "undeclared_days": len({r["at"][:10] for r in rs if UNDECLARED in (r.get("cause") or "")}),
                    "shapes": collections.Counter(shape(r.get("line") or "") for r in rs),
                    "causes": collections.Counter((r.get("cause") or "")[:90] for r in rs),
                    "jobs": sorted({str(r["job"]) for r in rs if r.get("job")})})
    return sorted(out, key=lambda x: (-x["lines"], x["producer"]))


def findings(rows: list[dict] | None = None, now: dt.datetime | None = None) -> list[dict]:
    """One finding per producer that raised MIN_LINES in WINDOW_DAYS and still does.

    The body holds only what stays the same while nothing changes, so the ticket is
    rewritten when the producer raises a NEW kind of line and not each morning. The
    title leaves the full path out on purpose: fleet-health bundles findings whose
    title names their subject, and here each producer is its own fix."""
    now = now or dt.datetime.now(dt.timezone.utc)
    fresh = _iso(now - dt.timedelta(days=STILL_RAISING_DAYS))
    out = []
    for r in rank(read() if rows is None else rows, WINDOW_DAYS, now):
        declare = r["undeclared_days"] >= UNDECLARED_DAYS
        if r["producer"].startswith(UNNAMED) or r["last"] < fresh or not (declare or r["lines"] >= MIN_LINES):
            continue
        repo, _, path = r["producer"].partition(":")
        kinds = "\n".join(f"- `{s.replace('`', chr(39))}`" for s in sorted(r["shapes"])[:12])
        if declare:
            out.append({
                "subject": r["producer"],
                "title": f"{os.path.basename(path)} raises alerts it never declared, so they are only logged",
                "body": (f"`{path}` in {repo} raises lines on more than one day that no `families` entry in "
                         f"`q-system/.q-system/ticket-producers.json` knows. The door logs them and opens no "
                         f"ticket (RULE-2026-12-21-NOUNBUILDABLE).\n\n"
                         f"## Lines it raised\n{kinds}\n\n"
                         f"## Action\nAdd one `families` entry per kind of line to "
                         f"`q-system/.q-system/ticket-producers.json`: verdict `file` with `builds` naming the "
                         f"file a builder changes, or `log` with why it is not work.\n\n"
                         f"## Done when\n`q-system/.q-system/tests/test_ticket_decision.py` holds each line "
                         f"above and is red without the entry."),
                "volatile": f"\nNow: {r['lines']} lines in {WINDOW_DAYS} days.\n",
            })
            continue
        out.append({
            "subject": r["producer"],
            "title": f"{os.path.basename(path)} keeps raising alerts no builder can fix",
            "body": (f"`{path}` in {repo} raises lines the ticket door refuses, {MIN_LINES} or more in "
                     f"{WINDOW_DAYS} days (RULE-2026-12-21-NOUNBUILDABLE).\n\n"
                     f"## Lines it raised\n{kinds}\n\n"
                     f"## Action\nChange `{path}` so it does not raise these lines: write its own log with the "
                     "cause, and raise an alert only when the line names the code to change.\n\n"
                     f"## Done when\nA test of `{path}` is red on main and green after: the condition above writes a "
                     f"log line and calls no alert. One day after the merge `kipi useless-tickets --days 1` exits 0 "
                     f"and does not list `{path}`."),
            "volatile": f"\nNow: {r['lines']} lines in {WINDOW_DAYS} days ({r['refused']} refused at the door, "
                        f"{r['canceled']} tickets canceled).\n",
        })
    return out


def report(rows: list[dict], days: float, now: dt.datetime | None = None) -> str:
    ranked = rank(rows, days, now)
    out = [f"{sum(r['lines'] for r in ranked)} lines no builder can fix in the last {days:g} days, "
           f"from {len(ranked)} producers", "", "lines  refused  canceled  producer"]
    for r in ranked:
        out.append(f"{r['lines']:5}  {r['refused']:7}  {r['canceled']:8}  {r['producer']}")
        out.append(f"{'':25}  {r['causes'].most_common(1)[0][0]}")
    return "\n".join(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="kipi useless-tickets", description=__doc__.split("\n\n")[0])
    ap.add_argument("--days", type=float, default=WINDOW_DAYS, help=f"window (default {WINDOW_DAYS})")
    ap.add_argument("--json", action="store_true", help="the same ranking as JSON")
    ap.add_argument("--cleanup-dry", metavar="FILE", help="save the open tickets the rule refuses today; change nothing")
    ap.add_argument("--cleanup-apply", metavar="FILE", help="cancel exactly the tickets in FILE, then read each back")
    ap.add_argument("--cleanup-days", type=int, default=60, help="how old an open ticket may be (default 60)")
    args = ap.parse_args(argv)
    if args.cleanup_dry:
        alerts, gate, chief = _alert_module(), _gate(), _chief_rule()
        plan = cleanup_plan(_pull(alerts._load_linear(), OPEN_Q, args.cleanup_days), _lanes(),
                            lambda i: judge(i, gate, alerts, chief))
        Path(args.cleanup_dry).write_text(json.dumps(plan, indent=1, ensure_ascii=False), encoding="utf-8")
        for r in plan["cancel"] + plan["kept"]:
            print(f"{r['ticket']}  {r['door']:11}  {'KEPT, ' + r['kept'] + ': ' if r.get('kept') else ''}{r['cause'][:90]}")
        print(f"{len(plan['cancel'])} to cancel, {len(plan['kept'])} kept, saved to {args.cleanup_dry}")
        return 0
    if args.cleanup_apply:
        return cleanup_apply(json.loads(Path(args.cleanup_apply).read_text(encoding="utf-8")),
                             _alert_module()._load_linear())
    ingest()
    note, _ = sync_closed()
    rows = read()
    if args.json:
        print(json.dumps(rank(rows, args.days), indent=1, ensure_ascii=False))
    else:
        print(report(rows, args.days) + (f"\n{note}" if note else ""))
    return 1 if note else 0


if __name__ == "__main__":
    sys.exit(main())
