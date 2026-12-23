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


# ---------------------------------------------------------------------------
# A ticket is created only for a named consumer with a concrete action
# (RULE-2026-12-13-CONSUMER, ASK-7043).
#
# Founder, 2026-12-13: "if you can provide a reason to why a ticket should be
# created and then if that reason shows that there isn't an agent that will
# work on it or there isn't anything that they would actually do ... the ticket
# should not have been created at all." ASK-7043, ASK-7045 and ASK-7055 were
# disk-low alerts: filed, labelled owner:sana, and nobody could work them,
# because no code change frees a disk. stall-check and wait-has-consumer
# (ASK-3816, ASK-4306) only look AFTER creation, so the board kept growing.
#
# ONE DEFINITION, TWO DOORS. consumer_problems() is the only judge. ensure()
# (every script create path) and hook() (mcp__linear__save_issue) both call
# consumer_verdict(), which calls it. A script's consumer and action come from
# its row in ticket-producers.json, so the ruling lives in a file code reads;
# a row's `routes` can name a shape with no consumer (disk-low), and a hand
# filed ticket must declare both on its own lines.
# ---------------------------------------------------------------------------

CONSUMER_RULE_ID = "RULE-2026-12-13-CONSUMER"
REGISTRY = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "ticket-producers.json")

# A consumer script is only live while the launchd job that runs it is not paused.
# The pause ledgers are read at call time: `~` is expanded by load_paused_labels(),
# so a test's HOME (or a worker's) is the ledger that decides.
PAUSED_LABEL_FILES = (
    "~/.config/kipi/launchd-paused.txt",
    "~/.config/kipi/cole-pause.state",  # the live cole pause ledger
)
PAUSED_FILE = PAUSED_LABEL_FILES[0]
FLEET_WORKER = "q-system/.q-system/scripts/linear-worker.sh"
FLEET_WORKER_ACTION = "builds the named change and merges the PR"

# "owner: sana" is a label, not a consumer with an action (coordinator,
# 2026-12-13): a consumer must be a fleet agent or a script, and the founder is
# never the next actor (RULE founder-never-the-next-actor).
_NOBODY = re.compile(
    r"^\W*(?:nobody|no\s*one|none|nothing|n/?a|tbd|tba|todo|unknown|unassigned|someone|anyone|"
    r"human|manual(?:ly)?|the\s+founder|founder|assaf|null|owner)?\W*$", re.I)
AGENTS = ("sana", "cole", "sal", "amber", "ryan", "sancho", "juno", "laura", "josh", "saul",
          "codex", "chief")
_SCRIPT = re.compile(r"[\w.\-/~]+\.(?:py|sh)\b")
# An action names something the consumer DOES to code or state. These verbs
# alone are a promise to think later, the shape the disk tickets carried.
_VAGUE = re.compile(
    r"^\W*(?:to\s+)?(?:triage|investigate|look\s+(?:into|at)|monitor|watch|track|review|decide|"
    r"consider|discuss|follow\s+up|check|handle|tbd|todo|fix\s+it|work\s+it|owner\s*:)\b", re.I)
_DECL = re.compile(r"^\s*[-*]?\s*\**(consumer|action)\**\s*:\s*\**\s*(.+?)\s*$", re.I | re.M)


class NoConsumerRefused(PlanTicketRefused):
    """ensure() raises this when a ticket has no consumer or no action."""


def load_paused_labels(paths=None) -> set:
    """Labels in the pause ledgers, comments and blanks removed.

    Entries are exact launchd labels. `paths` exists for the callers that pass a
    fixture; the default expands `~` now, not at import, so HOME is honoured.
    """
    if paths is None:
        defaults = ("~/.config/kipi/launchd-paused.txt",
                    "~/.config/kipi/cole-pause.state")
        if PAUSED_LABEL_FILES == defaults and PAUSED_FILE != defaults[0]:
            paths = (PAUSED_FILE,)
        else:
            paths = PAUSED_LABEL_FILES
    if isinstance(paths, (str, bytes, os.PathLike)):
        paths = (paths,)
    paused = set()
    for raw in paths:
        try:
            with open(os.path.expanduser(os.fspath(raw)), encoding="utf-8") as fh:
                lines = fh.read().splitlines()
        except (FileNotFoundError, NotADirectoryError, OSError):
            continue
        for line in lines:
            entry = line.split("#", 1)[0].strip()
            if entry:
                paused.add(entry)
    return paused


def _script_stem(consumer) -> str:
    """The launchd label stem a script consumer names, else "".

    `q-system/.q-system/scripts/linear-route-decide.py` -> `linear-route-decide`,
    which matches the label `com.kipi.linear-route-decide`. Matching on the last
    label component also covers a job whose family is not `com.kipi.`.
    """
    match = _SCRIPT.search(consumer or "")
    if not match:
        return ""
    return re.sub(r"\.(?:py|sh)$", "", os.path.basename(match.group(0)))


def paused_consumer_labels(consumer, paused=None) -> set:
    """The paused launchd labels that make this script consumer dead."""
    stem = _script_stem(consumer)
    if not stem:
        return set()
    labels = load_paused_labels() if paused is None else set(paused)
    return {label for label in labels
            if label == stem or label.rsplit(".", 1)[-1] == stem}


def _paused_consumer(consumer) -> bool:
    return bool(paused_consumer_labels(consumer))


def _paused_reason(consumer) -> str:
    """Why a script consumer is dead at run time, or "" when it is live."""
    paused = sorted(paused_consumer_labels(consumer))
    if not paused:
        return ""
    return f"consumer {(consumer or '')[:60]!r} is paused ({', '.join(paused)} in launchd-paused.txt)"


def consumer_problems(consumer, action) -> list:
    """THE registry-shape check. [] when `consumer` will do `action`; else why not.

    A runtime pause is deliberately not judged here. This function backs the
    registry lint and create-door row check, so reading the host pause ledger
    would make one shipped registry red on a paused Mac and green in CI.
    consumer_verdict() owns pause routing at create time.
    """
    out = []
    c = (consumer or "").strip()
    a = (action or "").strip()
    if _NOBODY.match(c):
        out.append("no consumer: nobody is named to work this ticket")
    elif re.match(r"^\W*owner\s*:", c, re.I):
        out.append(f"consumer {c[:60]!r} is a label, not who works the ticket")
    elif not (_SCRIPT.search(c) or re.search(r"\b(?:%s)\b" % "|".join(AGENTS), c, re.I)):
        out.append(f"consumer {c[:60]!r} is not a fleet agent ({', '.join(AGENTS)}) or a script (*.py, *.sh)")
    if not a or _NOBODY.match(a):
        out.append("no action: the ticket does not say what its consumer will do")
    elif len(a.split()) < 4 or _VAGUE.match(a):
        out.append(f"action {a[:60]!r} is not a concrete change: name what the consumer changes or runs")
    return out


def declared(description: str):
    """(consumer, action) from 'Consumer: ...' and 'Action: ...' lines, else None each."""
    got = {}
    for m in _DECL.finditer(description or ""):
        got.setdefault(m.group(1).lower(), m.group(2))
    return got.get("consumer"), got.get("action")


def _registry(path=None) -> dict:
    with open(path or REGISTRY, encoding="utf-8") as fh:
        return json.load(fh)


def route_regex(rt: dict, reg: dict) -> str:
    """A route's regex: its own `match`, or a shared `pattern` from
    route_patterns. Disk-low is one pattern for every row that refuses it, so
    alert-to-linear and fleet-health-daily cannot drift apart. An unknown
    pattern raises KeyError; the registry lint reports it first."""
    if rt.get("pattern"):
        return reg["route_patterns"][rt["pattern"]]
    return rt["match"]


# A NAMED DEFECT OUTRANKS MACHINE WORDS (ASK-7789 intake lane, 2026-12-22).
#
# why: a route with no consumer (machine-condition, disk-low) matched on its
# words alone, so a line with machine words AND a failing function was refused.
# Real: the worker's stand-in reason "Edit tool refused by claude-hook-bridge
# token-guard check_edit_spiral on .../test-dispatch-api-key-gate.sh" rides
# inside "Codex unavailable (You've hit your usage limit)" (linear-worker.log,
# 2026-12-21); the PR 1416 verifier's probes have the same shape, one with free
# disk. A route that sets yields_to_defect steps aside when the text names a
# function next to a failure verb (either order, a few words apart) and names a
# script. Replayed on the 294 real alert tickets of 2026-12-08..22: 0 of the 22
# lines those two routes refuse match (2 carry a snake_case word at all, an API
# error code and an emoji name), so no machine-only line becomes a ticket.
# A bare snake_case word that ends like an API status (rate_limit_error,
# insufficient_quota) is the machine condition itself, not a function: a line such
# as "linear-worker.sh failed with rate_limit_error" was admitted (verifier probe,
# 2026-12-22). A function with such a name still counts when written with ().
_STATUS_CODE = r"(?![a-z0-9_]*_(?:errors?|exceeded|quota|limit|limited|unavailable|exhausted|timeout|denied|low)\b)"
_DEFECT_FN = r"(?:[A-Za-z_]\w*\(\)|" + _STATUS_CODE + r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+)(?![\w.\-/(])"
_DEFECT_VERB = (r"(?:refused|refuses|failed|fails|raised|raises|crashed|crashes"
                r"|reads|returns|misreads|drops|skips|hangs|errors)\b")
_DEFECT = re.compile(_DEFECT_FN + r"(?:\s+\S+){0,2}?\s+" + _DEFECT_VERB
                     + r"|\b" + _DEFECT_VERB + r"(?:\s+\S+){0,3}?\s+" + _DEFECT_FN)
_DEFECT_FILE = re.compile(r"\b[\w\-]+\.(?:py|sh|js|ts|mjs)\b")


def names_defect(text: str) -> bool:
    """True when the text names a failing function and a script."""
    return bool(_DEFECT.search(text or "") and _DEFECT_FILE.search(text or ""))


def route(caller: str, text: str, path=None):
    """The producer row that files `text` from `caller`, with routes applied.

    caller: the filing script's path (matched on the create path's file name, so
    a deployed copy resolves the same) or an external ref such as
    mcp:mcp__linear__save_issue. None when no row names it: a script that is no
    create path (prd_runner.py spillover add records a ledger row, not a ticket)
    is judged on shape only; test_ticket_producers.py fails CI for an
    unregistered Linear create call, so that is not a bypass for a new filer.
    """
    try:
        reg = _registry(path)
    except (OSError, ValueError) as exc:
        # Fails closed, like ticket_producers.refusal(): an unreadable registry
        # must not turn every create into "no row names it, shape only".
        return {"producer": None, "consumer": None, "action": None, "route": "registry-unreadable",
                "why": f"{os.path.basename(path or REGISTRY)} is unreadable ({exc.__class__.__name__}); "
                       f"the consumer gate fails closed"}
    rows = []
    for r in reg.get("producers") or []:
        for cp in r.get("create_paths") or []:
            if cp == caller or (":" not in cp and os.path.basename(cp) == os.path.basename(caller or "")):
                rows.append(r)
                break
    if not rows:
        return None
    hit = [r for r in rows if r.get("signature") and re.search(r["signature"], text or "", re.M)]
    # Two rows share alert-to-linear.py. A body neither signature matches (the
    # over-budget digest) belongs to the row that says default_for_path, never
    # to whichever is listed first: that was the stopped spillover row.
    row = (hit or [r for r in rows if r.get("default_for_path")] or rows)[0]
    out = {"producer": row.get("id"), "consumer": row.get("consumer"), "action": row.get("action"),
           "why": row.get("why", ""), "declare": row.get("declare"),
           "admission": row.get("admission"), "builds": row.get("builds"),
           "by_line": row.get("builds") == "named-in-message"}
    for rt in row.get("routes") or []:
        if re.search(route_regex(rt, reg), text or "", re.I | re.M):
            if rt.get("yields_to_defect") and names_defect(text):
                continue
            out.update(consumer=rt.get("consumer"), action=rt.get("action"),
                       why=rt.get("why", ""), route=rt.get("id"), builds=rt.get("builds"))
            break
    return out


# ---------------------------------------------------------------------------
# Per-MESSAGE admission: is this a failure, or only a report? (ASK-2551)
#
# Founder, 2026-12-15: "Are you still opening tickets that report fails and are
# not actionable?" Measured yes: 34 tickets in 24h, among them ASK-7098 "8
# project update(s) posted. Everything on track." and ASK-7091 "Mac ok (was
# warn)". The consumer check above passed them all, because it judges the
# producer's ROW: alert-to-linear's row names a consumer and an action, and
# _with_declaration writes them onto whatever the message says.
#
# WHY THIS SHAPE. A structured field first: a `Status:` line (ok, info,
# recovered, advisory, success refuse; failure, degraded, blocked admit). Most
# producers send free text through 40+ shell sites, so a text fallback is still
# needed, and it is deliberately NARROW. A "must name a failure" word list was
# measured on 1,237 machine-filed tickets (2026-11-15 to 2026-12-15) and refused
# 740, most of them real spillover findings: dropping a real failure is worse
# than filing a thin one. The non-failure shapes below refused 16 of 1,237 on
# the full body, one of them real (ASK-6884, "resumes when" in agent prose), so
# they judge the TITLE only: 0 real tickets refused on the same corpus. The
# shapes live in ticket-producers.json (`admission.non_failure`), each with the
# ticket it came from, and run only on rows that declare `admission: report`.
# ---------------------------------------------------------------------------

_STATUS = re.compile(r"^\s*[-*]?\s*\**status\**\s*:\s*\**\s*([A-Za-z-]+)", re.I | re.M)


def admission_problems(title: str, description: str, row: dict | None, path=None) -> list:
    """[] when the message is a failure or work; else why it is only a report."""
    m = _STATUS.search(description or "")
    try:
        adm = _registry(path).get("admission") or {}
    except (OSError, ValueError):
        adm = {}
    if m:
        s = m.group(1).lower()
        if s in (adm.get("status_admit") or ()):
            return []
        if s in (adm.get("status_refuse") or ()):
            return [f"not a failure: the ticket declares Status: {s}, a report with nothing to fix"]
    # A machine report reaching the hand-filed door (/linear-drain re-filing a
    # queued alert through mcp__linear__save_issue) is still a report. Only
    # there: a registered `work` row (spillover carries a machine marker) keeps
    # its own kind (PR #1201 round 1, minor 2).
    kind = (row or {}).get("admission")
    hand_door = not row or row.get("declare") == "per-ticket"
    if kind != "report" and not (hand_door and is_machine_report(title, description)):
        return []
    for shape in adm.get("non_failure") or []:
        hit = re.search(shape["match"], title or "", re.I)
        if hit:
            return [f"not a failure ({shape['id']}): {hit.group(0)!r} is a report, not something "
                    f"to fix; {shape['why']}"]
    return []


# ---------------------------------------------------------------------------
# CAN A BUILDER FIX THIS LINE? One decision, for every door (ASK-7789).
#
# Founder, 2026-12-21, by voice: "I don't want any tickets. Created that can't
# work. Uh, that no builder can fix. I don't understand why I would have those."
#
# WHY A DECLARED LIST AND NOT A WORD TEST. Three PRs asked "does this line name
# something?", and the last version said yes when any fleet script held the
# line's words. An alert always comes from a script, so on 2026-12-22 it said yes
# to 48 of the 50 kipi lines it admitted, and to all 26 that no builder could
# fix (rca-ask7789-ticket-rule-three-rounds-2026-12-22.md). Which lines ask for a
# change is a fact about the emitter, so ticket-producers.json `families` states
# it, each entry with the real tickets it came from. The default is a log line.
#
# Judged on the RAW line. The founder-route judge reads prose and drops code
# fences, and the alert door puts its line in one: ASK-7882 ("run `nlm login`")
# passed it and sat in the queue as work.
# ---------------------------------------------------------------------------

BUILD_RULE_ID = "RULE-2026-12-21-NOUNBUILDABLE"
ALERT_ROW = "q-system/.q-system/scripts/alert-to-linear.py"
UNDECLARED = "undeclared"
_CRASH = re.compile(r"\bTraceback\b|\b[A-Z]\w*(?:Error|Exception): ")
_MODULE_RUN = re.compile(r"\bpython3?\s+-m\s+[a-z_][\w.]*")
_FENCED = re.compile(r"```\n(.*?)\n```", re.S)


def names_code(text: str) -> bool:
    """The line itself says what to change: a script, a failing function, an
    exception or a python -m command. A log path, a job label, a PR number and a
    commit are where to look, not what to change."""
    text = _URL.sub(" ", text or "")
    return bool(_DEFECT_FILE.search(text) or _DEFECT.search(text) or _CRASH.search(text)
                or _MODULE_RUN.search(text))


def ticket_decision(line: str, body: str = "", exempt: bool = False, path=None) -> dict:
    """{verdict, family, cause, builds, key, say, ref, clears} for one raw line.

    verdict: `file` (open or count on its ticket), `attach` (comment on the open
    ticket `ref`), `founder` (tell him `say` once, no ticket) or `log`.
    `exempt` is the caller's own always-file class (security, data loss, red main):
    it skips the families, never the machine conditions.
    An unreadable registry FILES the line: a broken rule must not mute the fleet.
    """
    out = {"verdict": "file", "family": None, "cause": "", "builds": None, "key": None,
           "say": None, "ref": None, "clears": None}
    try:
        reg = _registry(path)
        families = reg["families"]
    except (OSError, ValueError, KeyError) as exc:
        print(f"exec-ticket-gate: ticket-producers.json families are unreadable "
              f"({exc.__class__.__name__}: {exc}); filing, not judged", file=sys.stderr)
        return {**out, "cause": "registry unreadable"}
    r = route(ALERT_ROW, f"{line or ''}\n{body or ''}", path) or {}
    if r.get("route") and not r.get("consumer"):
        return {**out, "verdict": "log", "family": r["route"],
                "cause": f"{r['route']}: {r.get('why') or 'no consumer works this shape'}"}
    if r.get("route"):
        # A route that sends work names the file its builder changes; the registry lint
        # holds that at CI, and this holds a copy that skipped it.
        return {**out, "family": r["route"], "builds": r.get("builds"), "verdict": "file" if r.get("builds") else "log",
                "cause": f"route {r['route']}" + ("" if r.get("builds") else " names a consumer but no `builds` file")}
    for f in families:
        # An alarm that quotes a ticket's title ("Chief main is red in 30 tests") reads
        # as the exempt class and is not one: 4 of the 12 critical-stall lines did.
        if exempt and not f.get("over_exempt"):
            continue
        if not re.search(f["match"], line or "", re.I | re.M):
            continue
        if f.get("yields_to_defect") and names_defect(line):
            continue
        ref = re.findall(r"\bASK-\d+\b", _TICKET_PAREN.sub(" ", line)) if f["verdict"] == "attach" else []
        if f["verdict"] == "attach" and not ref:
            # stall-sweep on a PR with no ticket names only its own rule, "(ASK-6798)".
            # There is nothing to comment on, so the next family judges the line.
            continue
        return {**out, "verdict": f["verdict"], "family": f["id"], "builds": f.get("builds"),
                "key": f.get("key"), "say": f.get("say"), "clears": f.get("clears"),
                "ref": ref[0] if ref else None,
                "cause": f"{f['id']}: {f.get('why') or 'a builder changes ' + str(f.get('builds'))}"}
    if exempt:
        return {**out, "family": "exempt", "builds": "named-in-line"}
    adm = admission_problems(line, body, {"admission": "report"}, path)
    if adm:
        return {**out, "verdict": "log", "family": "not-a-failure", "cause": adm[0]}
    if names_code(line):
        return {**out, "family": "names-code", "builds": "named-in-line"}
    return {**out, "verdict": "log", "family": UNDECLARED,
            "cause": f"{UNDECLARED}: no family in ticket-producers.json says what a builder "
                     f"changes for this line, and it names no code"}


# "critical-stall (ASK-7452):" is the detector's own ticket, never the subject.
_TICKET_PAREN = re.compile(r"\(ASK-\d+\)")


def raw_line(title: str, description: str) -> str:
    """The line as its emitter wrote it: the alert door keeps it in the ticket's fence."""
    m = _FENCED.search(description or "") if is_machine_report(title, description or "") else None
    return m.group(1) if m else title or ""


def _route_fallbacks(r: dict, text: str, path=None) -> list:
    """The consumers after the route's own, in registry order.

    A route's "next consumer" is the next route in the same producer row whose
    match also fits this ticket, then the row's default consumer. `route()`
    stops at the first match, so the fallback has to walk the rest.
    """
    if not r or not r.get("producer"):
        return []
    try:
        reg = _registry(path)
    except (OSError, ValueError):
        return []
    row = next((p for p in reg.get("producers") or []
                if p.get("id") == r.get("producer")), None)
    if not row:
        return []
    pairs = []
    matched = r.get("route")
    if matched is not None:
        seen_match = False
        for rt in row.get("routes") or []:
            if not isinstance(rt, dict):
                continue
            if not seen_match:
                if rt.get("id") == matched:
                    seen_match = True
                continue
            if not rt.get("consumer"):
                continue
            try:
                hit = re.search(route_regex(rt, reg), text or "", re.I | re.M)
            except (KeyError, re.error):
                continue
            if hit:
                pairs.append((rt.get("consumer"), rt.get("action")))
    if row.get("consumer"):
        pairs.append((row.get("consumer"), row.get("action")))
    return pairs


def _unique_pairs(pairs) -> list:
    seen, out = set(), []
    for c, a in pairs:
        if (c, a) not in seen:
            seen.add((c, a))
            out.append((c, a))
    return out


def consumer_verdict(title: str, description: str, caller: str, path=None,
                     line: str | None = None, exempt: bool = False) -> dict:
    """{ok, consumer, action, reasons, producer, declared}. A per-ticket
    declaration wins over the row's; a row that says declare: per-ticket (the
    hand-filed door) has no default, so the filer must write both lines.
    The message itself is judged too (admission_problems): a row with a
    consumer and an action does not make an on-track report a ticket.

    A paused script consumer is not a live route. The next route consumer, the
    row's default, and finally the fleet worker are tried in that order, and
    `rewritten` tells _with_declaration to replace stale Consumer/Action lines.
    """
    text = f"{title or ''}\n{description or ''}"
    r = route(caller, text, path)
    c, a = declared(description)
    adm = admission_problems(title, description, r, path)
    if adm:
        return {"ok": False, "consumer": None, "action": None, "reasons": adm,
                "producer": (r or {}).get("producer"), "route": "not-a-failure", "declared": False}
    if r is None and c is None and a is None:
        return {"ok": True, "skipped": True, "reasons": []}
    r = r or {}
    if r.get("route") == "registry-unreadable" and os.path.basename(caller or "") == os.path.basename(ALERT_ROW):
        # An alert is a failure someone must see. The other doors still fail closed.
        print("exec-ticket-gate: " + r["why"].replace("the consumer gate fails closed", "alert filed, not judged"),
              file=sys.stderr)
        return {"ok": True, "skipped": True, "reasons": []}
    # A stopped route keeps its own refusal below, with the reason on record there.
    d = None
    if r.get("by_line") and not (r.get("route") and not r.get("consumer")):
        try:
            d = ticket_decision(raw_line(title, description) if line is None else line,
                                description, exempt=exempt, path=path)
        except Exception as exc:
            # A crash in the rule is not a refusal: the alert files, loudly (PR #1405 r1).
            print(f"exec-ticket-gate: the ticket decision failed ({exc.__class__.__name__}: {exc}); "
                  f"filing, not judged", file=sys.stderr)
            d = {"verdict": "file"}
        if d["verdict"] != "file":
            return {"ok": False, "consumer": None, "action": None,
                    "reasons": [f"no builder target ({BUILD_RULE_ID}): {d['cause']}"],
                    "producer": r.get("producer"), "route": d["family"], "declared": False,
                    "decision": d}
    stopped_route = bool(r.get("route") and r.get("consumer") is None)
    if stopped_route:
        # A route that names no consumer is the ruling itself (disk-low): a
        # declaration in the text does not override it.
        c, a = None, None
    has_decl = c is not None or a is not None
    rewritten = False
    if stopped_route:
        pass
    elif has_decl:
        declared_pair = (c, a)
        pairs = [(c, a)]
        if r.get("consumer"):
            pairs.append((r.get("consumer"), r.get("action")))
        if _paused_consumer(c):
            pairs.extend(_route_fallbacks(r, text, path))
            pairs.append((FLEET_WORKER, FLEET_WORKER_ACTION))
            for fc, fa in _unique_pairs(pairs)[1:]:
                if fc and not _paused_consumer(fc):
                    c, a = fc, fa
                    break
        rewritten = (c, a) != declared_pair
    elif r.get("declare") != "per-ticket":
        c, a = r.get("consumer"), r.get("action")
        if _paused_consumer(c):
            pairs = [(c, a)]
            pairs.extend(_route_fallbacks(r, text, path))
            pairs.append((FLEET_WORKER, FLEET_WORKER_ACTION))
            for fc, fa in _unique_pairs(pairs)[1:]:
                if fc and not _paused_consumer(fc):
                    c, a = fc, fa
                    break
    reasons = consumer_problems(c, a)
    paused_reason = _paused_reason(c)
    if paused_reason:
        reasons.append(paused_reason)
    if reasons and r.get("why"):
        reasons.append(f"why ({r.get('route') or r.get('producer')}): {r['why']}")
    return {"ok": not reasons, "consumer": c, "action": a, "reasons": reasons,
            "producer": r.get("producer"), "route": r.get("route"),
            "declared": has_decl and not rewritten, "rewritten": rewritten,
            # On a yes too: the door files by the decision's cause key, and a decision
            # returned only on a refusal opened a ticket per line (PR #1479 round 6).
            "decision": d}


CONSUMER_HOWTO = (
    "A ticket is created only when it names who works it and what they do ({rule}).\n"
    "Add two lines to the description:\n"
    "  Consumer: <fleet agent or script, e.g. sana or q-system/.q-system/scripts/linear-worker.sh>\n"
    "  Action: <the concrete change or run that consumer makes>\n"
    "If nobody will work it, or there is nothing to do, it is not a ticket: log it or comment\n"
    "on the ticket you are working. A script's consumer and action live in its row of\n"
    "q-system/.q-system/ticket-producers.json."
)


def consumer_refusal_text(v: dict) -> str:
    return ("ticket-consumer-gate: refused.\n  - " + "\n  - ".join(v["reasons"]) + "\n"
            + CONSUMER_HOWTO.format(rule=CONSUMER_RULE_ID))


def _with_declaration(description: str, v: dict) -> str:
    if v.get("declared") or v.get("skipped"):
        return description
    if v.get("rewritten"):
        # The description carries the paused Consumer/Action. Leaving either
        # line would let declared() read the dead consumer again on the next
        # pass, so replace both rather than appending a second declaration.
        description = re.sub(
            r"^\s*[-*]?\s*\**(?:consumer|action)\**\s*:\s*\**\s*.+?\s*$",
            "", description, flags=re.I | re.M)
    return f"{description.rstrip()}\n\nConsumer: {v['consumer']}\nAction: {v['action']}"


def _caller_file(depth: int = 2) -> str:
    try:
        return sys._getframe(depth).f_globals.get("__file__") or ""
    except ValueError:
        return ""


class FounderRouteRefused(PlanTicketRefused):
    """ensure() raises this when the ticket's action routes to the founder."""


def founder_route_problems(title: str, description: str, transcript_path=None) -> list:
    """The founder-route judge lives in founder_route_gate.py (ASK-6247), shared
    with the Stop hook so the two doors read one phrase list. Loaded by path,
    like this module is: callers load exec_ticket_gate.py by path, so its
    directory is not on sys.path. A load failure raises: a missing judge must
    not turn into "nothing routes to the founder"."""
    import importlib.util
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "founder_route_gate.py")
    spec = importlib.util.spec_from_file_location("founder_route_gate", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    probs = mod.ticket_problems(title, description, transcript_path)
    return [mod.ticket_refusal_text(probs)] if probs else []


def ensure(title: str, description: str, check_hint: str = "", defect: bool = False,
           caller: str | None = None, line: str | None = None, exempt: bool = False) -> str:
    """For scripts. Returns the description to file, or raises PlanTicketRefused
    (NoConsumerRefused when no consumer or action, RULE-2026-12-13-CONSUMER).

    `caller` defaults to the calling script's file, which names its row in
    ticket-producers.json; every filer already calls ensure() at its create.
    A plan shape always raises: a hint never launders a plan.
    `line` and `exempt` are the alert door's: its raw line, and its always-file class.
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
    cv = consumer_verdict(title, description, caller if caller is not None else _caller_file(),
                          line=line, exempt=exempt)
    if not cv["ok"]:
        raise NoConsumerRefused(consumer_refusal_text(cv))
    fr = founder_route_problems(title, description)
    if fr:
        # Founder, 2026-12-15: "not open useless tickets or reach out to me so I
        # can tell Sana." A script has no session, so no refusal exemption here.
        raise FounderRouteRefused(fr[0])
    out = _with_declaration(description, cv)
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
    key = os.environ.get("KIPI_LINEAR_API_KEY", "").strip()
    if not key:
        path = os.path.expanduser("~/.config/kipi/linear-api-key")
        sana = os.path.expanduser("~/.config/kipi/linear-sana-token")
        if (os.environ.get("KIPI_LINEAR_IDENTITY") != "founder"
                and os.path.isfile(sana)):
            path = sana
        with open(path, encoding="utf-8") as fh:
            key = fh.read().strip()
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
    if not allowed:
        _deny(refusal_text(v))
        return 0
    cv = consumer_verdict(title, desc, HOOK_CALLER)
    if not cv["ok"]:
        _log({"ts": time.time(), "verdict": "deny-consumer", "title": title[:80],
              "reasons": cv["reasons"]})
        _deny(consumer_refusal_text(cv))
        return 0
    fr = founder_route_problems(title, desc, data.get("transcript_path"))
    if fr:
        _log({"ts": time.time(), "verdict": "deny-founder-route", "title": title[:80]})
        _deny(fr[0])
    return 0


# The hand-filed door's create path in ticket-producers.json.
HOOK_CALLER = "mcp:mcp__linear__save_issue"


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
