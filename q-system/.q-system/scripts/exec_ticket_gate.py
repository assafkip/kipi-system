#!/usr/bin/env python3
"""A new Linear ticket is for executing code, never a ticket of a plan (ASK-6861).

Rule-ID: RULE-2026-12-11-EXECTICKET
Founder, 2026-12-11, verbatim: "Ensure that none of the tickets are just a ticket
of a plan. A ticket of a plan makes no sense. It needs to be a ticket for
execution of the code."

ONE CHECK, THREE CALLERS. The same `check()` runs in:
  * the PreToolUse hook on mcp__linear__save_issue (create only):
        python3 exec_ticket_gate.py --hook   < hook payload on stdin
  * every script that files tickets (alert-to-linear.py, prd_runner.py
    spillover add, linear-dor-drafter.py, and every other create path in
    ticket-producers.json; test_exec_ticket_gate.py fails CI when one is missing)
  * the open-board sweep, exec-ticket-sweep.py.
Three copies of a regex drift; one module cannot. That is why the scripts load
this file by path instead of carrying their own.

WHAT IT REFUSES, AND WHY THESE TWO SHAPES
  1. plan:   the title's deliverable is a plan, draft, write-up, review, decision,
             proposal or spec. The ruling names these five words; the rest are
             their spellings on the 2026-12-11 board.
  2. shape:  the text names no code path it changes, or no check that proves it
             done (a test, a script run, an exit code, a parity row).
A defect ticket filed by a machine (spillover, alert) already names its code and
its failure signal, so it passes shape on its own; the scripts that file those
pass a `check_hint` only when they hold a real one (the alert's own repeat
counter), never a made-up line.

HONEST BOUNDARY. It reads words, not intent. A plan dressed in a code path and a
test name passes; a real code ticket whose title opens with "Review" is refused
and has to say what code it changes. The hook is the cheap net; the sweep is the
audit that catches what the net let through.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time

RULE_ID = "RULE-2026-12-11-EXECTICKET"
LOG = os.path.join(os.path.expanduser("~"), ".config", "kipi", "rule-gate", "exec-ticket-gate.jsonl")

# The title's FIRST word names the deliverable ("Plan the X", "Draft: Y",
# "Decide whether Z"). Anchored at the start on purpose: "plan" mid-title is
# often a code noun (gated-plan-builder, plan_runner) and must not trip.
# The verb must take an object or a colon. Measured on the 2026-12-11 board:
# "Review script: the reviewer cannot read..." (ASK-3067) and "Review and
# converge status lines go on..." (ASK-4239) are defects IN the review code;
# a bare leading "Review" refused both.
_OBJ = r"(?:\s*:|\s+(?:the|a|an|how|whether|which|what|our|my|his|its|all|each|every|options|approach|for|on|of|to))\b"
_PLAN_LEAD = re.compile(
    # The optional "subject:" prefix takes no dot: "pr-review-agent.sh: review a PR
    # over 300 files..." (ASK-6292) names a file, so it is a code ticket.
    r"^\W*(?:\[[^\]]{1,40}\]\s*)?(?:[\w-]{1,30}:\s*)?(?:"
    r"(?:plan|draft|review|propose|spec\s+out|scope\s+out|brainstorm|outline)" + _OBJ +
    r"|write[\s-]?up\b|write\s+(?:a|an|the)\s+(?:plan|doc|spec|proposal|memo|note|brief|write-?up)\b"
    r"|decide(?![\w.\-:])|decision\s*:|proposal\s*:|rfc\s*:|design\s+doc\b|think\s+through\b|figure\s+out\b)",
    re.I)
# ...the tail form counts only on a title that names no code: "linear-worker.sh
# ... runs on the plan" (ASK-5593) and "read-first-gate.py ... write an RCA or
# plan" (ASK-4803) end in "plan" and are code defects.
_TITLE_CODE = re.compile(r"[\w\-]+\.(?:py|sh|js|ts|json|md|ya?ml)\b|\w/\w|`")
# ...or its LAST words do ("Rollout plan", "pricing decision", "X: write-up").
# No `)` after the noun: "...(the monday-look half is recorded as plan)" (ASK-4546)
# is a test ticket whose parenthesis happens to end in "plan".
_PLAN_TAIL = re.compile(
    r"\b(?:plan|proposal|write[\s-]?up|memo|decision|design\s+doc|rfc|recommendation)s?"
    r"(?:\s*\([^)]*\))?[\s.!?:]*$",
    re.I)

_URL = re.compile(r"https?://\S+")
_CODE = (
    ("path", re.compile(r"(?<![\w@])(?:~?/)?[\w.\-]+/[\w.\-/]*[\w\-]\.[A-Za-z]{1,5}\b")),
    ("dir", re.compile(r"(?<![\w@/])(?:q-system|plugins|automation|scripts|src|lib|tests?|hooks|pipeline|chief|site|\.q-system)/[\w.\-/]+")),
    ("filename", re.compile(
        r"\b[\w\-]+\.(?:py|sh|js|mjs|ts|tsx|jsx|json|jsonl|ya?ml|toml|html|css|sql|plist|go|rs)\b")),
    ("call", re.compile(r"\b[A-Za-z_]\w*\(\)")),
    # Measured misses on the 2026-12-11 board: "Runner: pipeline.failure_notice"
    # (ASK-5961), "cycle.draft_scheduled" (ASK-3699), and Linear's markdown turning
    # __init__.py into **init**.py (ASK-3344). Each is a code ticket.
    ("module", re.compile(r"\b[a-z][a-z0-9]+\.[a-z][a-z0-9]*_[a-z0-9_]+\b|\*\*init\*\*\.py")),
    ("snake", re.compile(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+){1,}\b")),
    ("symbol", re.compile(r"`[^`\n]*(?:[A-Za-z0-9]_[A-Za-z0-9]|\(\)|/|\.py|\.sh)[^`\n]*`")),
)
_CHECK = (
    ("test file", re.compile(r"\btest[_-][\w\-]+\.(?:py|sh|js|ts)\b|\b[\w\-]+[_.-]test\.(?:py|sh|js|ts)\b|\btests?/[\w.\-/]+")),
    ("test word", re.compile(
        r"\bpytest\b|\bred[/ -]green\b|\bregression test\b|\b(?:unit|integration|e2e|negative|failing|new|a|the)\s+tests?\b"
        r"|\btests?\s+(?:passes|pass|fails|fail|covers|proves|that|for|asserts?)\b|\bself-test\b", re.I)),
    ("exit code", re.compile(r"\bexits?\s+(?:with\s+)?(?:code\s+)?(?:0|1|2|non-?zero)\b|\bexit\s+code\b|\brc\s*[=!]=?\s*\d", re.I)),
    ("parity", re.compile(r"\bparity\s+(?:row|check|test)\b", re.I)),
    ("run", re.compile(
        r"\b(?:run|runs|running|re-?run|ran)\s+`?(?:python3?|bash|sh|pytest|npm|node|make|kipi|\S+\.(?:py|sh))\b"
        r"|`(?:python3?|bash|pytest|npm|make)\s[^`]+`", re.I)),
    ("verify", re.compile(r"^\s*(?:[-*]\s*)?\**(?:verify|verified by|check|proof|evidence)\**\s*:\s*\S", re.I | re.M)),
    ("ci", re.compile(r"\bCI\s+(?:is\s+)?(?:green|passes|fails|red)\b|\bcheck\s+(?:passes|fails|exits|refuses)\b"
                      r"|\b(?:lint|gate|probe|hook)\s+(?:passes|fails|exits|refuses|blocks|denies)\b", re.I)),
)

HOWTO = (
    "A ticket is for executing code, never a ticket of a plan ({rule}). Add:\n"
    "  * the code it changes: a path such as q-system/.q-system/scripts/foo.py or a `function()`\n"
    "  * the check that proves it done: a test (test_foo.py, red/green), a script run that exits 0,\n"
    "    or a parity row.\n"
    "A plan, draft, write-up, review or decision is never the deliverable: name the code the plan\n"
    "would change and file that. If the work is truly not code, it is not a ticket."
)


def _signals(table, text):
    return [name for name, rx in table if rx.search(text)]


def check(title: str, description: str = "") -> dict:
    """Verdict for one ticket text. ok=False carries the reasons and what to add."""
    title = (title or "").strip()
    body = _URL.sub(" ", f"{title}\n{description or ''}")
    reasons = []
    plan = bool(_PLAN_LEAD.search(title)
                or (_PLAN_TAIL.search(title) and not _TITLE_CODE.search(title)))
    if plan:
        reasons.append("plan: the title's deliverable is a plan, draft, write-up, review or decision")
    code = _signals(_CODE, body)
    chk = _signals(_CHECK, body)
    if not code:
        reasons.append("no code path: the text names no file, path or function it changes")
    if not chk:
        reasons.append("no check: the text names no test, script run, exit code or parity row that proves it done")
    return {"ok": not reasons, "plan": plan, "code": code, "check": chk, "reasons": reasons}


def refusal_text(verdict: dict) -> str:
    return "exec-ticket-gate: refused.\n  - " + "\n  - ".join(verdict["reasons"]) + "\n" + HOWTO.format(rule=RULE_ID)


class PlanTicketRefused(ValueError):
    """Raised by ensure(); scripts catch it at the create site and do not file."""


MISSING_CODE_MARK = "<!-- exec-ticket-gate: defect report names no code path -->"

# Markers a machine filer leaves on a defect report (automated-filer-marking.md).
# Owned here so the hook and exec-ticket-sweep.py read one list. PR #1093 round 1
# major: the hook judged a drained alert strictly while ensure(defect=True) had
# filed the same bytes, so /linear-drain could never re-file a queued alert.
MACHINE_MARKERS = ("kipi-alert-fingerprint", "kipi-spillover", "Filed automatically",
                   "spillover sp-", MISSING_CODE_MARK)


def is_machine_report(title: str, description: str) -> bool:
    """A defect report filed by a detector, not a person."""
    d = description or ""
    return any(m in d for m in MACHINE_MARKERS) or (title or "").startswith("chief-bot:")


def ensure(title: str, description: str, check_hint: str = "", defect: bool = False) -> str:
    """For scripts. Returns the description to file, or raises PlanTicketRefused.

    A plan shape always raises: a hint never launders a plan.
    `check_hint` is a check the CALLER actually runs (the alert's repeat
    counter); it is appended only when the text names no check.
    `defect=True` is for machine filers of failures (alerts, spillover). Their
    report must never be dropped, so a missing code path is MARKED on the
    ticket for triage and the sweep to count, not refused. Dropping a real
    failure is worse than filing it thin (automated-filer-marking.md).
    """
    v = check(title, description)
    if v["plan"]:
        raise PlanTicketRefused(refusal_text(v))
    out = description
    if not v["check"] and check_hint:
        # The hint is the caller's declared check, the one its own code runs.
        # Re-judging that sentence by regex refused fleet-health-daily.py's real
        # recheck ("re-runs this finding's check") in its first test run.
        out = f"{out.rstrip()}\n\nDone when: {check_hint}"
        v = {**v, "check": ["caller check"], "reasons": [r for r in v["reasons"]
                                                          if not r.startswith("no check")]}
        v["ok"] = not v["reasons"]
    if v["ok"]:
        return out
    if defect and v["check"]:
        return f"{out.rstrip()}\n\n{MISSING_CODE_MARK}"
    raise PlanTicketRefused(refusal_text(v))


# ---------------------------------------------------------------------------
# The close guard: a ticket does not reach Done on a plan.
#
# Founder, 2026-12-11, on ASK-6013: "an approved plan without actual work is not
# necessary. It's not helpful." ASK-6013 closed Done when its plan PR (#683)
# merged; its own Done-when (G11, deliver the post) never happened. ASK-1195
# closed the same way on a client repo #74, a WIP save holding one plan file,
# while automation/parser_watchdog.py assess() still had no fix.
#
# WHY AN UNCHECKED BOX ALONE DOES NOT REOPEN. Measured 2026-12-11 on the 1,179
# ASK tickets closed in 60 days: 261 carry an unchecked box and almost none a
# ticked one. Nobody ticks boxes when a code PR closes a ticket, so "unchecked"
# alone would reopen real finished work. The after-the-fact reopen
# (linear-not-done-reopen.py) therefore needs BOTH: every merged PR is plan/doc
# only AND an item is unchecked. The hook, where an agent sets Done by hand,
# asks for the boxes to be ticked: ticking is the cheap, honest act there.
# ---------------------------------------------------------------------------

_UNCHECKED = re.compile(r"^\s*(?:[-*+]|\d+\.)\s*\[ \]\s*(\S.*)$", re.M)
_DOC_FILE = re.compile(
    r"(?:^|/)(?:output/(?:plans|rca|research)|plans|rca|docs?|specs?)/"
    r"|(?:^|/)\.prd-os/.*\.md$"
    r"|(?:^|/)[^/]*(?:plan|proposal|rfc|decision|spec)[^/]*\.md$", re.I)


def unchecked_items(description: str) -> list:
    return [m.group(1).strip()[:120] for m in _UNCHECKED.finditer(description or "")]


def doc_only(files) -> bool:
    """True when a PR changed files and every one is a plan, RCA, research or spec doc."""
    return bool(files) and all(_DOC_FILE.search(f) for f in files)


def plan_merge_close(description: str, merged_pr_files: list) -> str:
    """Reason string when a Done ticket closed on plan-only merges with work left, else ''.

    merged_pr_files: one file list per merged PR; None in it means unreadable,
    and an unreadable PR is never read as a doc-only one.
    """
    if not merged_pr_files or any(f is None for f in merged_pr_files):
        return ""
    if not all(doc_only(f) for f in merged_pr_files):
        return ""
    left = unchecked_items(description)
    if not left:
        return ""
    return (f"every merged PR changed only plan or doc files, and {len(left)} Done-when "
            f"item(s) are unchecked, first: {left[0]!r}")


def done_refusal(description: str, merged_pr_files: list) -> str:
    """The hook's rule for an agent setting Done: '' allows, else why not."""
    left = unchecked_items(description)
    if left:
        return (f"{len(left)} Done-when item(s) are unchecked, first: {left[0]!r}. Tick each "
                f"item that is done, with its evidence on the ticket, or move the ticket to "
                f"Canceled with the reason.")
    if merged_pr_files and all(f is not None and doc_only(f) for f in merged_pr_files):
        return ("its only merged PRs changed plan or doc files. A plan merged is not the work "
                "done: ship the code the plan names, or move the ticket to Canceled with the reason.")
    return ""


# ---------------------------------------------------------------------------
# Network half of the hook (Done guard only). Fails open on every error: a
# Linear or GitHub outage must not wedge every ticket update.
# ---------------------------------------------------------------------------

_ISSUE_Q = ("query($id:String!){issue(id:$id){description team{states{nodes{id name type}}}"
            " attachments(first:30){nodes{url metadata}}}}")


def _linear(query, variables):
    import urllib.request
    key = os.environ.get("KIPI_LINEAR_API_KEY", "").strip() or open(
        os.path.expanduser("~/.config/kipi/linear-api-key")).read().strip()
    req = urllib.request.Request("https://api.linear.app/graphql",
                                 data=json.dumps({"query": query, "variables": variables}).encode(),
                                 headers={"Content-Type": "application/json", "Authorization": key})
    with urllib.request.urlopen(req, timeout=8) as r:
        out = json.load(r)
    if out.get("errors"):
        raise RuntimeError(str(out["errors"])[:200])
    return out["data"]


def merged_pr_urls(attachments: list) -> list:
    return [a["url"] for a in attachments
            if "/pull/" in (a.get("url") or "")
            and str((a.get("metadata") or {}).get("status") or "").lower() == "merged"]


def pr_files(url: str):
    """Changed file names of one GitHub PR, or None when unreadable."""
    import subprocess
    m = re.match(r"https://github\.com/([^/]+/[^/]+)/pull/(\d+)", url or "")
    if not m:
        return None
    try:
        out = subprocess.run(["gh", "api", "--paginate", f"repos/{m.group(1)}/pulls/{m.group(2)}/files",
                              "--jq", ".[].filename"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.split() if out.returncode == 0 else None


def _is_done_state(wanted: str, states: list) -> bool:
    w = (wanted or "").strip().lower()
    for s in states:
        if w in ((s.get("id") or "").lower(), (s.get("name") or "").lower()):
            return s.get("type") == "completed"
    return w in ("completed",)


def done_guard(tin: dict):
    """(refusal, detail) for an update that moves a ticket to a completed state."""
    issue = _linear(_ISSUE_Q, {"id": tin["id"]})["issue"]
    if not _is_done_state(str(tin.get("state")), (issue.get("team") or {}).get("states", {}).get("nodes", [])):
        return "", "not a completed state"
    desc = tin.get("description") if isinstance(tin.get("description"), str) else issue.get("description") or ""
    urls = merged_pr_urls((issue.get("attachments") or {}).get("nodes") or [])[:5]
    return done_refusal(desc, [pr_files(u) for u in urls]), f"{len(urls)} merged PR(s)"


def _log(row):
    # A test never writes the live log: it sets KIPI_EXEC_TICKET_LOG, and under
    # pytest without it nothing is written (fable-discipline: no live data path).
    path = os.environ.get("KIPI_EXEC_TICKET_LOG")
    if not path and os.environ.get("PYTEST_CURRENT_TEST"):
        return
    path = path or LOG
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a") as fh:
            fh.write(json.dumps(row) + "\n")
    except OSError:
        pass


def hook(stdin) -> int:
    """PreToolUse contract: print a deny decision on stdout, exit 0. Updates pass."""
    try:
        data = json.load(stdin)
    except ValueError:
        return 0
    if not (data.get("tool_name") or "").endswith("save_issue"):
        return 0
    tin = data.get("tool_input") or {}
    if tin.get("id"):
        # An update. Only a move to a completed state is judged here; every
        # other edit of an existing ticket belongs to the sweep.
        if not tin.get("state"):
            return 0
        why, detail = done_guard(tin)
        _log({"ts": time.time(), "verdict": "deny-done" if why else "allow-done",
              "id": tin.get("id"), "detail": detail, "reason": why})
        if why:
            _deny(f"exec-ticket-gate: {tin.get('id')} cannot move to Done: {why} ({RULE_ID})")
        return 0
    title, desc = tin.get("title") or "", tin.get("description") or ""
    v = check(title, desc)
    # A machine-marked defect report gets ensure(defect=True)'s answer: only a
    # plan shape is refused, a thin report is filed and the sweep counts it.
    lenient = is_machine_report(title, desc) and not v["plan"]
    allowed = v["ok"] or lenient
    _log({"ts": time.time(), "verdict": ("allow-defect" if lenient and not v["ok"] else
                                         "allow" if allowed else "deny"),
          "title": title[:80], "reasons": v["reasons"]})
    if allowed:
        return 0
    _deny(refusal_text(v))
    return 0


def _deny(reason: str) -> None:
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": reason}}))


def main(argv) -> int:
    if "--hook" in argv:
        try:
            return hook(sys.stdin)
        except Exception as exc:  # fail open: a broken hook must not wedge every create
            _log({"ts": time.time(), "error": repr(exc)})
            return 0
    if len(argv) >= 2 and argv[1] == "check":
        # check TITLE [DESCRIPTION|-]: exit 0 ok, 2 refused (prints why)
        title = argv[2] if len(argv) > 2 else ""
        desc = argv[3] if len(argv) > 3 else ""
        if desc == "-":
            desc = sys.stdin.read()
        v = check(title, desc)
        if v["ok"]:
            print("ok: code=" + ",".join(v["code"]) + " check=" + ",".join(v["check"]))
            return 0
        sys.stderr.write(refusal_text(v) + "\n")
        return 2
    sys.stderr.write("usage: exec_ticket_gate.py --hook | check TITLE [DESCRIPTION|-]\n")
    return 64


if __name__ == "__main__":
    sys.exit(main(sys.argv))
