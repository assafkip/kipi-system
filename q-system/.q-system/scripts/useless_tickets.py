#!/usr/bin/env python3
"""Who raises tickets no builder can fix? One ledger, one report (ASK-7789).

Founder, 2026-12-22, by voice: "we need a way to track useless tickets that are
being opened so we can identify what's opening them."

Two doors file tickets. Both log an alert and open nothing for it
(RULE-2026-12-23-ALERTLOG), and refuse a line nobody can fix (RULE-2026-12-21-NOUNBUILDABLE). A refusal alone hides its producer: noise.log held
257 refused lines and named none of the files that raised them. Here every refused
line, and every ticket canceled as unbuildable, is one row with the producer's file.

How rows get in, one way per door so no line is counted twice:
  * Chief's door (chief/linear.py) calls `append` when it refuses.
  * alert-to-linear.py already writes each refusal to noise.log. `ingest` copies the
    new ones and finds the file with that script's own source_emitter(). Only tagged
    rows count: an untagged row is routine progress that was never ticket-shaped.
  * A cleanup pass calls `append` with action="canceled" and the ticket id.

  * exec_ticket_gate.py calls `append` for every other door's alert.

Who reads it: `kipi useless-tickets`, and fleet-health-daily.py's useless-lines detector,
which keeps at most ONE ticket per script or job that keeps failing. `--cleanup` cancels
the open tickets the door would only log today; stall-sweep.py runs it every hour."""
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
ALERT_RULE = "RULE-2026-12-23-ALERTLOG"
# Replayed on the 327 alert tickets of 2026-12-16..23: 184 subjects, 139 seen on one day,
# 45 on two or more, 24 on three or more. A weekly job alerts on three days in 21.
STANDING_DAYS = 3
STANDING_WINDOW_DAYS = 21
_CHIEF_JOB = re.compile(r"^[a-z]+\.[a-z_-]+$")

_NOISE_ROW = re.compile(r"^(\d{9,}) \[(no-consumer|not-a-failure|no-builder|alert)\] (.*)$")
_RAISED = re.compile(r" :: raised by (\S+)$")
_TAG = re.compile(r"^\[([^\]]+)\]\s*")


def _in_test() -> bool:
    """fleet-health-daily.py's own three-part answer: a test-*.py run by plain python3
    has no pytest in it, and test-fleet-health-daily.py runs every shipped detector."""
    argv0 = os.path.basename((getattr(sys, "argv", None) or [""])[0])
    return "_pytest" in sys.modules or os.environ.get("KIPI_TEST") == "1" or argv0.startswith("test")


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
    if "/" in str(row.get("job") or ""):
        # A keyed finding is one row a day: stall-sweep.py finds the same gap every hour.
        return ("key", row["job"], local_day(row["at"]))
    return (row.get("door"), row.get("at"), row.get("line"))


def _parsed(path: Path | None = None) -> list[dict | None]:
    """Every line of the ledger, None for one that cannot be read."""
    try:
        text = (path or ledger_path()).read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    out = []
    for line in filter(str.strip, text.splitlines()):
        try:
            row = json.loads(line)
        except ValueError:
            row = None
        out.append(row if isinstance(row, dict) and row.get("at") else None)
    return out


def read(path: Path | None = None) -> list[dict]:
    """A torn line is one lost row, never a lost report. quiet_subjects() asks for more."""
    return [r for r in _parsed(path) if r]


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


def producer_of(line: str, find=None) -> str:
    """"kipi-system:kipi-dispatch.sh" for the script whose source holds these words."""
    path = (find or _alert_module().source_emitter)(line)
    if path and os.path.isabs(path):
        p = Path(path)
        root = next((d for d in p.parents if (d / ".git").exists()), None)
        # This checkout is kipi-system whatever its folder is called: the job runs from
        # a pinned checkout and a builder from a worktree.
        # A skeleton script is one script in every instance and job checkout that runs it.
        shared = p.as_posix().partition("/q-system/.q-system/")[2]
        if shared:
            return f"kipi-system:q-system/.q-system/{shared}"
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
    if find is None:
        found: dict = {}
        mod = None

        def find(line):
            nonlocal mod
            mod = mod or _alert_module()
            if line not in found:
                found[line] = mod.source_emitter(line)
            return found[line]
    new = []
    for raw in text.splitlines():
        m = _NOISE_ROW.match(raw)
        if not m:
            continue
        text, raised = _RAISED.sub("", m.group(3)), _RAISED.search(m.group(3))
        line, _, why = text.partition(" :: ")
        if line.startswith("spillover sp-"):
            continue  # a real defect the spillover ledger holds; the door only stops a second copy
        job = _TAG.match(line)
        r = row("kipi", UNNAMED, line, f"{m.group(2)}: {why}", job=job.group(1) if job else None, at=int(m.group(1)))
        if _id(r) not in have:
            # The door saw which script called it; the search by words is for older rows.
            r["producer"] = producer_of(line, (lambda _l, p=raised.group(1): p) if raised else find)
            new.append(r)
    return _write(new) if new else 0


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
                    "shapes": collections.Counter(shape(r.get("line") or "") for r in rs),
                    "causes": collections.Counter((r.get("cause") or "")[:90] for r in rs),
                    "jobs": sorted({str(r["job"]) for r in rs if r.get("job")})})
    return sorted(out, key=lambda x: (-x["lines"], x["producer"]))


def local_day(at: str) -> str:
    """The day on the founder's clock. A 21:30 run is the next UTC day, so two runs of
    one evening and morning would count as days they are not."""
    return dt.datetime.fromisoformat(at).astimezone().date().isoformat()


def subject_of(r: dict) -> str:
    """The broken script or job. Chief's Lifeguard raises lines about every bot's job,
    so there the job is the subject and the file that raised the line is not."""
    job = str(r.get("job") or "")
    if r.get("door") == "chief" and _CHIEF_JOB.match(job):
        return f"chief-job:{job}"
    return UNNAMED if (r.get("producer") or UNNAMED).startswith(UNNAMED) else r["producer"]


def days_seen(key: str, rows: list[dict] | None = None, now: dt.datetime | None = None) -> int:
    """On how many different days this kipi-key was found, today included."""
    now = now or dt.datetime.now(dt.timezone.utc)
    since = _iso(now - dt.timedelta(days=STANDING_WINDOW_DAYS))
    return len({local_day(r["at"]) for r in (read() if rows is None else rows)
                if r.get("job") == key and r["at"] >= since} | {local_day(_iso(now))})


def _ago(now: dt.datetime, n: float) -> str:
    return _iso(now - dt.timedelta(days=n))


def _for_a_builder(r: dict) -> bool:
    """A fleet-health finding counts its own days under its own key, and a line only he can
    act on never becomes a builder's standing ticket."""
    return (not str(r.get("job") or "").startswith("fleet-health/")
            and not str(r.get("cause") or "").startswith("founder-only"))


def _lost_a_line(stamps: list[str | None], since: str) -> bool:
    """Whether a log that is only appended to holds a line of the days after `since` that
    cannot be read (None). A torn line may be the very alert whose absence would close a
    ticket. An old line below it dates it as old."""
    lost = False
    for at in stamps:
        lost = at is None or (lost and at >= since)
    return lost


def _noise_stamps() -> list[str | None]:
    """When each line of the kipi door's own log was written; None for one that was cut off."""
    try:
        raws = noise_log_path().read_text(encoding="utf-8", errors="replace").splitlines()
    except FileNotFoundError:
        return []
    out = []
    for raw in raws:
        m = re.match(r"(\d+) \[[^\[\]]+\] \S", raw)
        if not m or (_NOISE_ROW.match(raw) and " :: " not in raw):
            out.append(None)
        elif len(m.group(1)) >= 9:  # "1 [alert] ..." is a test's row, not a time
            out.append(_iso(int(m.group(1))))
    return out


def _heard_every_day(stamps: list[str], now: dt.datetime) -> bool:
    """A door that slept for the week and spoke an hour ago proves nothing about the week."""
    return {(now - dt.datetime.fromisoformat(at)).days for at in stamps} >= set(range(WINDOW_DAYS))


def quiet_subjects(now: dt.datetime | None = None) -> list[str]:
    """The subjects whose standing ticket may close: a yes this module can prove.

    A subject that is only missing from findings() is no proof, because an empty, lost or
    stopped ledger looks the same as a repaired script (PR 1548). So all of this is needed:
    the ledger holds the days that earned the ticket, its last line is WINDOW_DAYS old, the
    door that wrote those lines wrote something on every day since, and no line of those days
    is torn. Kipi's door is heard in its own noise.log: other gates write rows for it here."""
    now = now or dt.datetime.now(dt.timezone.utc)
    ingest()
    rows, week = read(), _ago(now, WINDOW_DAYS)
    noise = _noise_stamps()
    if _lost_a_line(noise, week) or _lost_a_line([r and r["at"] for r in _parsed()], week):
        print("alert ledger: a line of the last days cannot be read, so no quiet ticket closes today", file=sys.stderr)
        return []
    raised, last, spoke = collections.defaultdict(list), {}, collections.defaultdict(list)
    for r in rows:
        spoke[r.get("door")].append(r["at"])
    spoke["kipi"] = [at for at in noise if at]
    for r in sorted(filter(_for_a_builder, rows), key=lambda r: r["at"]):
        subject = subject_of(r)
        last[subject] = r["at"]  # a canceled ticket counts here: its alert may still be coming
        if r.get("action") == "refused":
            raised[subject].append(r)
    out = []
    for subject, rs in sorted(raised.items()):
        if last[subject] >= week or not all(_heard_every_day(spoke[d], now) for d in {r.get("door") for r in rs}):
            continue
        day_ends = {local_day(r["at"]): r["at"] for r in rs}.values()
        if any(findings([r for r in rs if r["at"] <= at], dt.datetime.fromisoformat(at)) for at in day_ends):
            out.append(subject)
    return out


def findings(rows: list[dict] | None = None, now: dt.datetime | None = None) -> list[dict]:
    """The one standing ticket a broken script or job may have (RULE-2026-12-23-ALERTLOG).

    A subject is here when its alerts were logged on STANDING_DAYS different days, or
    when it raises MIN_LINES lines in WINDOW_DAYS that no builder can fix. Its ticket closes
    on quiet_subjects(), never because a subject is missing here.
    `days` is the evidence file_findings() shows the gate.

    The body holds only what stays the same while nothing changes, so the ticket is
    rewritten when the subject raises a NEW kind of line and not each morning."""
    now = now or dt.datetime.now(dt.timezone.utc)
    since = _iso(now - dt.timedelta(days=STANDING_WINDOW_DAYS))
    by = collections.defaultdict(list)
    for r in read() if rows is None else rows:
        # A canceled ticket is dated by its cancel, which is no day the alert was seen.
        if r["at"] >= since and r.get("action") == "refused" and _for_a_builder(r):
            by[subject_of(r)].append(r)
    out = []
    for subject, rs in sorted(by.items()):
        alerts = [r for r in rs if ALERT_RULE in (r.get("cause") or "")]
        alert_days = {local_day(r["at"]) for r in alerts}
        failing = len(alert_days) >= STANDING_DAYS and max(r["at"] for r in alerts) >= _ago(now, WINDOW_DAYS)
        useless = [r for r in rs if r not in alerts and r["at"] >= _ago(now, WINDOW_DAYS)]
        noisy = (subject != UNNAMED and len(useless) >= MIN_LINES
                 and max(r["at"] for r in useless) >= _ago(now, STILL_RAISING_DAYS))
        if not (failing or noisy):
            continue
        told = alerts if failing else useless
        repo, _, path = max(told, key=lambda r: r["at"])["producer"].partition(":")
        name = subject.partition(":")[2] if subject.startswith("chief-job:") else os.path.basename(path)
        kinds = "\n".join(f"- `{s.replace('`', chr(39))}`" for s in sorted({shape(r["line"]) for r in told})[:12])
        if subject == UNNAMED:
            title = "Alerts keep coming from a script the ledger cannot name"
            action = ("Make `raised_by()` in `q-system/.q-system/scripts/alert-to-linear.py` name the script that "
                      "raised these lines, then fix what they report.")
        elif failing:
            title = f"{name} keeps failing: its alerts came back on {STANDING_DAYS} or more days"
            action = (f"Read the log of `{name}` for these days, find why it fails, and fix it in its code. If a line "
                      f"reports something that is no failure, make `{path}` stop raising it.")
        else:
            title = f"{name} keeps raising alerts no builder can fix"
            action = (f"Change `{path}` so it does not raise these lines: write its own log with the cause, and "
                      "raise an alert only when the line names the code to change.")
        out.append({
            "subject": subject, "title": title,
            "body": (f"Raised by `{path or '(not known)'}` in {repo}. Its alerts are only logged ({ALERT_RULE}); this is its "
                     f"one ticket.\n\n## Lines it raised\n{kinds}\n\n## Action\n{action}\n\n"
                     f"## Done when\nA test is red on main and green after. fleet-health-daily.py closes this ticket "
                     f"when no such line has come for {WINDOW_DAYS} days."),
            "days": len({local_day(r["at"]) for r in told}),
            "volatile": f"\nNow: {len(told)} lines on {len({local_day(r['at']) for r in told})} days.\n",
        })
    return out


# --- cleanup: open tickets the door would only log today ----------------------
#
# WHY IT RUNS EVERY HOUR (stall-sweep.py) AND NOT ONCE. An instance keeps its own copy of
# the alert door until its next sync: on 2026-12-23 the content runners' copy was 10 days
# old and opened 8 of the day's 38 tickets under rules main had already replaced. The rule
# is asked again here from the pinned checkout, so an old copy costs an hour, not a queue.

OPEN_Q = """query($after: String) { issues(first: 100, after: $after, filter: {
  team: { key: { eq: "ASK" } }, state: { type: { nin: ["completed", "canceled", "duplicate"] } } }) {
  pageInfo { hasNextPage endCursor }
  nodes { identifier title description createdAt state { type } labels { nodes { name } }
    attachments { nodes { url } } comments(first: 50) { nodes { body user { name } botActor { name } } } } } }"""
SCRIPT_USER = "Sana"
# What the fleet writes under the founder's account: markers, signed notes, counters.
# linear-alert-triage.py promote_body() writes this line when it hands an alert to the worker.
# The promoted body keeps the alert text, so the rule still reads it as an alert. The script's
# name stays out: Linear stores it as a link (`[linear-alert-triage.py](<http://...>)`).
_PROMOTED = re.compile(r"^(?:Promoted from a fleet alert by |<!-- kipi-alert-promoted:)", re.M)
_MACHINE_COMMENT = re.compile(r"^\s*(?:<!--|\*\*[\w-]+\*\* ·|Still firing\.|Closed by |Over budget |Recovered\.)")


def _module(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, HERE / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def open_issues(ln) -> list[dict]:
    out, after = [], None
    while True:
        page = ln.graphql(OPEN_Q, {"after": after})["issues"]
        out += page["nodes"]
        if not page["pageInfo"]["hasNextPage"]:
            return out
        after = page["pageInfo"]["endCursor"]


def hold_on(issue: dict, lanes: set[str]) -> str:
    """Why an open ticket is listed and not canceled, or ""."""
    if any("/pull/" in (a.get("url") or "") for a in (issue.get("attachments") or {}).get("nodes") or []):
        return "it has a pull request"
    if issue["identifier"] in lanes or (issue.get("state") or {}).get("type") == "started":
        return "it is being worked"
    if _PROMOTED.search(issue.get("description") or ""):
        return "triage handed it to the worker"
    for c in (issue.get("comments") or {}).get("nodes") or []:
        who = (c.get("user") or {}).get("name")
        if who and who != SCRIPT_USER and not _MACHINE_COMMENT.match(c.get("body") or ""):
            return "it has a comment no script wrote"
    return ""


def cleanup_plan(issues: list[dict], lanes: set[str], gate, now: dt.datetime | None = None) -> dict:
    """{cancel, kept}: the open tickets the rule would only log today. A standing ticket is
    judged on its age, which is how long its finding has been open.

    The rule is the only reason to cancel. A 7-day limit on `triage:held` stood here as a
    second one. On 2026-12-24 the only held ticket the rule kept was a security alert, so the
    limit could cancel must-file tickets and nothing else (PR 1548)."""
    now = now or dt.datetime.now(dt.timezone.utc)
    plan: dict = {"cancel": [], "kept": []}
    for i in issues:
        title, body = i.get("title") or "", i.get("description") or ""
        opened = (now - dt.datetime.fromisoformat(i["createdAt"].replace("Z", "+00:00"))).days
        cause = gate.ticket_decision(title, body, days=opened + 1)["cause"] if gate.is_alert_ticket(title, body) else ""
        if not cause:
            continue
        why = hold_on(i, lanes)
        plan["kept" if why else "cancel"].append(
            {"ticket": i["identifier"], "line": title, "cause": cause, "why": why})
    return plan


def live_lane_ids(now: dt.datetime) -> set[str]:
    """Tickets a session holds now. No lanes dir means no lanes, as critical-stall-alarm.py
    reads it. Any other failure raises: a lane this cannot see may be live."""
    try:
        return {lane[0] for lane in _module("lane_mark_for_cleanup", "lane-mark.py").live_lanes(now)}
    except FileNotFoundError:
        return set()


def _close(ticket: str, why: str) -> str:
    """linear-sync.py's own close verb: it comments first and writes the undo command."""
    r = subprocess.run([sys.executable, str(HERE / "linear-sync.py"), "close", ticket, "--source",
                        "the alert rule (ASK-7789)", "--reason", why, "--apply"], capture_output=True, text=True)
    return "" if r.returncode == 0 else (r.stderr or r.stdout).strip()[-200:]


def cleanup(ln, lanes: set[str], apply: bool, gate=None, close=None) -> int:
    """Print the plan; with `apply` cancel it, one ledger row each. 1 when a close failed."""
    issues = open_issues(ln)
    plan = cleanup_plan(issues, lanes, gate or _module("exec_ticket_gate_for_cleanup", "exec_ticket_gate.py"))
    failed = 0
    for r in plan["cancel"]:
        said = (close or _close)(r["ticket"], r["cause"]) if apply else "dry"
        if apply and not said:
            append(door="cleanup", producer=producer_of(r["line"]), line=r["line"], cause=r["cause"],
                   ticket=r["ticket"], action="canceled")
        failed += bool(apply and said)
        print(f"{'canceled' if apply and not said else 'FAILED' if apply else 'would cancel'} {r['ticket']} "
              f"{r['line'][:110]} :: {said if apply and said else r['cause'][:120]}")
    for r in plan["kept"]:
        print(f"kept {r['ticket']} ({r['why']}) {r['line'][:110]}")
    print(f"alert cleanup: {len(issues)} open, {len(plan['cancel'])} to cancel, "
          f"{failed} failed, {len(plan['kept'])} kept")
    return 1 if failed else 0


def report(rows: list[dict], days: float, now: dt.datetime | None = None) -> str:
    ranked = rank(rows, days, now)
    out = [f"{sum(r['lines'] for r in ranked)} alert lines logged and not filed in the last {days:g} days, "
           f"from {len(ranked)} producers", "", "lines  refused  canceled  producer"]
    for r in ranked:
        out.append(f"{r['lines']:5}  {r['refused']:7}  {r['canceled']:8}  {r['producer']}")
        out.append(f"{'':25}  {r['causes'].most_common(1)[0][0]}")
    return "\n".join(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="kipi useless-tickets", description=__doc__.split("\n\n")[0])
    ap.add_argument("--days", type=float, default=WINDOW_DAYS, help=f"window (default {WINDOW_DAYS})")
    ap.add_argument("--json", action="store_true", help="the same ranking as JSON")
    ap.add_argument("--cleanup", action="store_true", help="list the open tickets the door would only log today")
    ap.add_argument("--apply", action="store_true", help="with --cleanup: cancel them, cause in a comment")
    args = ap.parse_args(argv)
    if args.cleanup:
        return cleanup(_alert_module()._load_linear(), live_lane_ids(dt.datetime.now(dt.timezone.utc)), args.apply)
    ingest()
    rows = read()
    if args.json:
        print(json.dumps(rank(rows, args.days), indent=1, ensure_ascii=False))
    else:
        print(report(rows, args.days))
    return 0


if __name__ == "__main__":
    sys.exit(main())
