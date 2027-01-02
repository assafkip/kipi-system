#!/usr/bin/env python3
"""A new Linear ticket is for executing code, never a ticket of a plan (ASK-6861).

Rule-ID: RULE-2026-12-11-EXECTICKET
Founder, 2026-12-11, verbatim: "Ensure that none of the tickets are just a ticket
of a plan. A ticket of a plan makes no sense. It needs to be a ticket for
execution of the code."

ONE CHECK, THREE CALLERS. The same `check()` runs in:
  * the PreToolUse hook on every tool of a Linear connector, whatever the server is
    called (linear_connector.py holds the tool names and the input shapes):
        python3 exec_ticket_gate.py --hook   < hook payload on stdin
    A create, a restore and a move out of a closed state are judged as a new ticket;
    a move to Done meets the close guard; a write no check knows is refused by name.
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
from datetime import datetime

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
# (RULE-2026-12-13-CONSUMER, ASK-7043). RULE-2026-12-24-CONSUMER is the same rule after its
# text changed; copies not yet synced still name the first id, so both stay here (ASK-6093).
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
# (every script create path) and hook() (a Linear connector tool) both call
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
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
Q_SYSTEM_DIR = os.path.dirname(SCRIPT_DIR)
HEARTBEAT_JOBS_FILE = os.path.join(Q_SYSTEM_DIR, "heartbeat-jobs.json")
LAUNCHD_PLIST_DIR = SCRIPT_DIR
_PLIST_SCRIPT = re.compile(r"q-system/\.q-system/scripts/[\w.-]+\.(?:py|sh)\b")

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


def _consumer_script_path(consumer) -> str:
    """The repo-relative script path a consumer names, when it has one."""
    match = _SCRIPT.search(consumer or "")
    if not match:
        return ""
    path = match.group(0).replace("\\", "/")
    marker = "q-system/.q-system/scripts/"
    if marker in path:
        return path[path.index(marker):]
    return path


def _launchd_labels_by_script() -> dict:
    """{script path: launchd labels} from heartbeat-jobs.json and the plists.

    A consumer's script basename is not always its launchd label: the DoR
    drafter runs as com.kipi.linear-dor and fleet-health-daily.py as
    com.kipi.fleet-health. The tree already declares those bindings.
    """
    labels = {}
    try:
        with open(HEARTBEAT_JOBS_FILE, encoding="utf-8") as fh:
            data = json.load(fh)
        jobs = data.get("jobs") or {}
        rows = jobs.values() if isinstance(jobs, dict) else jobs
        for row in rows:
            if not isinstance(row, dict):
                continue
            producer, label = row.get("producer"), row.get("launchd")
            if producer and label:
                labels.setdefault(producer, set()).add(label)
    except (OSError, ValueError):
        pass
    try:
        names = os.listdir(LAUNCHD_PLIST_DIR)
    except OSError:
        names = []
    for name in names:
        if not name.endswith(".plist"):
            continue
        label = name[:-len(".plist")]
        try:
            with open(os.path.join(LAUNCHD_PLIST_DIR, name), encoding="utf-8") as fh:
                text = fh.read()
        except OSError:
            continue
        for match in _PLIST_SCRIPT.finditer(text):
            producer = match.group(0)
            if os.path.basename(producer) in ("install-plist.sh", "kipi-job-pinned.sh",
                                              "heartbeat.py"):
                continue
            labels.setdefault(producer, set()).add(label)
    return labels


def declared_launchd_labels(consumer) -> set:
    """The launchd labels this tree says run `consumer`, else an empty set."""
    path = _consumer_script_path(consumer)
    if not path:
        return set()
    return set(_launchd_labels_by_script().get(path, ()))


def paused_consumer_labels(consumer, paused=None) -> set:
    """The paused launchd labels that make this script consumer dead.

    Uses the declared script->label map first, and keeps the basename-stem
    fallback for consumers whose plist is not in this tree.
    """
    labels = load_paused_labels() if paused is None else set(paused)
    if not labels:
        return set()
    matched = declared_launchd_labels(consumer) & labels
    stem = _script_stem(consumer)
    if stem:
        matched |= {label for label in labels
                    if label == stem or label.rsplit(".", 1)[-1] == stem}
    return matched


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
    mcp:mcp__linear__CreateIssue. None when no row names it: a script that is no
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
           "emitters": row.get("emitters"), "emitter_repos": row.get("emitter_repos")}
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
    # queued alert through the Linear connector) is still a report. Only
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


def consumer_verdict(title: str, description: str, caller: str, path=None) -> dict:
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
            "declared": has_decl and not rewritten, "rewritten": rewritten}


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


def _sibling(name, filename):
    """A module beside this one, loaded by path: callers load exec_ticket_gate.py by
    path, so its directory is not on sys.path."""
    import importlib.util
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), filename)
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def founder_route_problems(title: str, description: str, transcript_path=None) -> list:
    """The founder-route judge lives in founder_route_gate.py (ASK-6247), shared
    with the Stop hook so the two doors read one phrase list. A load failure
    raises: a missing judge must not turn into "nothing routes to the founder"."""
    mod = _sibling("founder_route_gate", "founder_route_gate.py")
    probs = mod.ticket_problems(title, description, transcript_path)
    return [mod.ticket_refusal_text(probs)] if probs else []


def ensure(title: str, description: str, check_hint: str = "", defect: bool = False,
           caller: str | None = None) -> str:
    """For scripts. Returns the description to file, or raises PlanTicketRefused
    (NoConsumerRefused when no consumer or action, RULE-2026-12-13-CONSUMER).

    `caller` defaults to the calling script's file, which names its row in
    ticket-producers.json; every filer already calls ensure() at its create.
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
    cv = consumer_verdict(title, description, caller if caller is not None else _caller_file())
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
    return [m.group(1).strip()[:120] for m in _UNCHECKED.finditer(description or "")
            if not m.group(1).startswith("~~")]   # a line he dropped (ASK-8277)


# ASK-4617: a DoR part line is the ticket's build order, one PR per part.
_PART_LINE = re.compile(r"^[ \t]*[-*][ \t]+\[(?P<box>[ xX])\][ \t]+Part[ \t]+(?P<num>\d+):"
                        r"[ \t]*(?P<text>\S.*?)[ \t]*$", re.M)


def ticket_parts(desc) -> list:
    return [(m.group("box").lower() == "x", f"Part {m.group('num')}: {m.group('text').strip()}")
            for m in _PART_LINE.finditer(desc or "")]


def land_part(desc):
    for match in _PART_LINE.finditer(desc or ""):
        if match.group("box").lower() == "x":
            continue
        at = match.start("box")
        new = f"{desc[:at]}x{desc[at + 1:]}"
        label = f"Part {match.group('num')}: {match.group('text').strip()}"
        return new, label, sum(1 for landed, _label in ticket_parts(new) if not landed)
    return desc, "", 0


def part_numbers_problem(old, body):
    """Refuse instead of dropping: a landed number under another text is either
    the landed part reworded or new work numbered from 1 again. Kept, the first
    is built twice; dropped, the second is never built (PR #1788)."""
    landed = {int(m.group("num")): m.group("text").strip()
              for m in _PART_LINE.finditer(old or "") if m.group("box").lower() == "x"}
    opened = set()
    for match in _PART_LINE.finditer(body or ""):
        number = int(match.group("num"))
        if match.group("box").lower() == "x":
            if number not in landed:
                return f"draft ticks Part {number}, which has not merged"
            continue
        if number in opened:
            return f"draft has two open parts with the number {number}"
        opened.add(number)
        if number in landed and match.group("text").strip() != landed[number]:
            return f"draft gives the number of landed Part {number} to another text"
    return ""


def carry_parts(old, body):
    """`body` with the landed part lines of `old`. The prompt asks a redraft to keep them, but an
    answer that drops or reopens one would have a merged part built twice (ASK-4617)."""
    landed = [m for m in _PART_LINE.finditer(old or "") if m.group("box").lower() == "x"]
    if not landed:
        return body
    numbers = {int(m.group("num")) for m in landed}
    lines = []
    for line in (body or "").splitlines():
        match = _PART_LINE.match(line)
        if match and (match.group("box").lower() == "x" or int(match.group("num")) in numbers):
            continue
        lines.append(line)
    rows = [m.group(0) for m in landed]
    at = next((i for i, line in enumerate(lines)
               if (m := _PART_LINE.match(line)) and m.group("box") == " "), None)
    if at is not None:
        lines[at:at] = rows
    else:
        at = next((i for i, line in enumerate(lines)
                   if re.match(r"^[ \t]*[-*+][ \t]+\*\*Parts", line)), None)
        if at is None:
            lines.append("- **Parts:**")
            at = len(lines) - 1
        lines[at + 1:at + 1] = rows
    return "\n".join(lines) + ("\n" if body.endswith("\n") else "")


def part_note(desc) -> str:
    rows = ticket_parts(desc)
    if not rows:
        return ""
    open_parts = [label for done, label in rows if not done]
    out = ["", "", "## THIS RUN BUILDS ONE PART OF THE TICKET (ASK-4617)"]
    if any(done for done, _label in rows):
        out.append("already merged, do not build again:")
        out.extend(f"- [x] {label}" for done, label in rows if done)
    tail = ["If this part does not fit, write why into the file .sana-needs-scope at the top "
            "of this worktree and name smaller parts that each work alone.",
            "If this part already holds on main, write .sana-already-done for this part only."]
    if not open_parts:
        return "\n".join(out + ["No part is open: every listed part has merged; "
                                "build only what the Definition of Ready still scopes beyond them."])
    work = [f"This run's only work: {open_parts[0]}", "Open one new PR within the PR size limit.",
            f'Write "part {len(rows) - len(open_parts) + 1} of {len(rows)}" in the PR title.']
    if len(open_parts) == 1:
        work.append("This is the last part.")
    else:
        work += ["Later parts, not this run's work:"]
        work += [f"- [ ] {label}" for label in open_parts[1:]]
        work.append("The ticket is not done after this PR: linear-not-done-reopen.py "
                    "brings it back for the next part.")
    return "\n".join(out + work + tail)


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


# The finish list and its lock (ASK-8277). Founder, 2026-12-30: "work needs to have an end
# state". That day 24 of 24 Linear projects had never completed and one ticket had 144 PRs:
# a text edit was never judged, so any agent could add a line. This is the one reader of the
# list. LIMIT: only edits through the connector; that a quote fits its line, or that a "Seen"
# is true, is the reviewer's.
_HEADING = re.compile(r"^\s*#{1,6}\s")
_FIELD = re.compile(r"^\s*(?:[-*+]\s+)?\*\*[^*]+(?::\*\*|\*\*:|\*\*\s*$)")
_ITEM = re.compile(r"^\s*(?:[-*+]|\d+\.)\s+(?:\[(?P<box>[ xX])\]\s*)?(?P<text>\S.*)$")
_DONE_WHEN = re.compile(r"^[\s#>*+-]*done[ -]when\b[\s*:]*(?P<text>.*)$", re.I)
_OUTCOME = re.compile(r"^[\s#>*+-]*outcome\b[\s*:]*(?P<text>.*)$", re.I)
_SEEN = re.compile(r"\bSeen \d{4}-\d\d-\d\d:\s*\S")
_HIS_WORDS = re.compile(r'\bFounder (\d{4}-\d\d-\d\d):\s*["\u201c]([^"\u201d]+)["\u201d]')
_STAMP = re.compile(r"\b(?:Seen|Founder) \d{4}-\d\d-\d\d:")
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_HARNESS_TEXT = re.compile(r"<system-reminder>.*?</system-reminder>", re.S)


def _words(text) -> str:
    return " ".join(re.findall(r"\w+", (text or "").replace("\\", "").lower()))


def _finish_row(text, box=None) -> dict:
    wish = _STAMP.split(text, maxsplit=1)[0]
    seen, his, ticked = bool(_SEEN.search(text)), _HIS_WORDS.search(text), box in ("x", "X")
    return {"key": _words(_LINK.sub(r"\1", wish)), "text": text.strip()[:120], "ticked": ticked,
            "seen": seen, "struck": wish.lstrip().startswith("~~"), "his": his and his.groups(),
            "proven": seen and (ticked or box is None), "wish": wish.strip()}


def _whole_lines(text) -> list:
    """The text with each wrapped line joined to the line it goes on from."""
    out, goes_on = [], False
    for line in (text or "").splitlines():
        label, done = _HEADING.match(line), _DONE_WHEN.match(line)
        if goes_on and line.strip() and not (label or done or _FIELD.match(line) or _ITEM.match(line)):
            out[-1] += " " + line.strip()
            continue
        out.append(line)
        goes_on = bool(line.strip()) and not (label or (done and not done["text"].strip()) or (
            _FIELD.match(line) and line.rstrip().endswith((":", "**"))))
    return out


def _items_below(top, lines) -> list:
    """The lines of the section `top` opens. A smaller heading or a bold group is part of it."""
    out, depth = [], top.split()[0].count("#")
    for line in lines:
        if (_HEADING.match(line) and not 0 < depth < line.split()[0].count("#")
                or _FIELD.match(line) and (not depth or ":**" in line or "**:" in line)):
            break
        out.append(line)
    # useless_tickets.py writes its Done when as a paragraph, so prose is a line too.
    return _finish_rows(out) or [_finish_row(line) for line in out if line.strip()
                                 and not _PART_LINE.match(line) and not _words(line).startswith("no finish line known")]


def _finish_rows(lines) -> list:
    hits = [_ITEM.match(line) for line in lines if not _PART_LINE.match(line)]
    return [_finish_row(m["text"], m["box"]) for m in hits if m]


def finish_list(text) -> tuple:
    """(own, rows): the section "The work is finished when", else (False, what an older
    ticket says with Done when and its boxes). Part lines are a build order, never rows."""
    lines, rows = _whole_lines(text), []
    for i, line in enumerate(lines):
        if "the work is finished when" in line.lower() and (_HEADING.match(line) or _FIELD.match(line)):
            return True, _items_below(line, lines[i + 1:])
    for i, line in enumerate(lines):
        if m := _DONE_WHEN.match(line):
            # With its text on the line, the bullets below are other fields (ASK-8240).
            rows += [_finish_row(m["text"])] if m["text"].strip() else _items_below(line, lines[i + 1:])
    rows += _finish_rows([line for line in lines if (m := _ITEM.match(line)) and m["box"]])
    return False, list({r["key"]: r for r in reversed(rows)}.values())[::-1]


def open_lines(text) -> list:
    own, rows = finish_list(text)
    return [r["text"] for r in rows if not (r["struck"] or r["proven"])] if own and rows else unchecked_items(text)


def land_seen(text, ran, day) -> str:
    """`text` with each `Line N: <what it saw>` of a run behind line N of its own list. A run that
    finds the work done opens no PR, so this is how its proof reaches the line."""
    lines = text.split("\n")
    top = next((i for i, ln in enumerate(lines) if "the work is finished when" in ln.lower()), 0) + 1
    for number, saw in re.findall(r"^\s*Line (\d+): *(\S.*)$", ran or "", re.M):
        own, rows = finish_list("\n".join(lines))
        row = rows[int(number) - 1] if own and 0 < int(number) <= len(rows) else None
        if not row or row["struck"] or row["proven"]:
            continue
        for first, last in ((i, j) for i in range(top, len(lines)) for j in range(i, min(i + 9, len(lines)))):
            whole = " ".join(ln.strip() for ln in lines[first:last + 1])
            if lines[first].strip() and _finish_row((_ITEM.match(whole) or {"text": whole})["text"])["key"] == row["key"]:
                lines[first] = lines[first].replace("[ ]", "[x]", 1)
                lines[last] += f" Seen {day}: {saw}"
                break
    return "\n".join(lines)


def project_end_problem(content) -> str:
    """'' when a project says how its work ends and some of it is left, else why nothing starts in
    it (ASK-8352). Founder, 2027-01-01: "it is not allowed to start a project that does not have a
    clear and defined finish line". An outcome line is enough for a ticket, not for a project."""
    own, rows = finish_list(content)
    rows = [row for row in rows if own and not row["struck"]]
    if not rows:
        return "it has no finish line"
    return "" if any(not row["proven"] for row in rows) else "every line of its finish list is proven"


def served_lines(text) -> list:
    """Rows an order may name, so older Outcome-only tickets still have one finish line."""
    own, rows = finish_list(text)
    if not own and not rows:
        for line in (text or "").splitlines():
            match = _OUTCOME.match(line)
            if match and match["text"].strip():
                rows = [_finish_row(match["text"])]
                break
    # A ticket cut into parts says its end in them (test-linear-worker-already-done.sh, run 14).
    rows = rows or [{**_finish_row(name), "proven": landed} for landed, name in ticket_parts(text)]
    return [row for row in rows if not row["struck"]]


def founder_said(day, words, transcript_path) -> bool:
    """True when he typed these words that day in this session. The brief one agent writes for
    another is a `user` record too; only a typed one has origin.kind "human" (2026-12-30)."""
    want = _words(words)
    if not transcript_path or len(want.split()) < 4:
        return False
    route = _sibling("founder_route_gate", "founder_route_gate.py")
    for rec in route.load_records(transcript_path):
        if (rec.get("origin") or {}).get("kind") != "human" or not route._is_human_prompt(rec):
            continue
        said = route._content(rec)
        if isinstance(said, list):
            said = " ".join(b.get("text", "") for b in said if isinstance(b, dict))
        try:
            at = datetime.fromisoformat(str(rec.get("timestamp")).replace("Z", "+00:00"))
        except ValueError:
            continue   # an error here would let the call through
        if (day in (str(at.date()), str(at.astimezone().date()))
                and f" {want} " in f" {_words(_HARNESS_TEXT.sub(' ', said))} "):
            return True
    return False


def list_refusal(name, old, new, transcript_path=None) -> str:
    """'' when the finish list of `name` may go from `old` to `new`, else why not."""
    had, has = ({r["key"]: r for r in finish_list(t)[1]} for t in (old, new))
    changed = [r for k, r in had.items() if k not in has]
    for key, row in has.items():
        was = had.get(key)
        if row["ticked"] and not row["seen"] and not (was and was["ticked"]):
            return (f"exec-ticket-gate: {name}: a line is ticked with what was seen, not with a merge. "
                    f"Write `Seen YYYY-MM-DD: <the run, query or page>` behind it: {row['text']!r} (ASK-8277)")
        if had and (not was or was["struck"] != row["struck"]) and not (
                row["his"] and founder_said(*row["his"], transcript_path)):
            changed.append(row)
    if not changed:
        return ""
    return (f"exec-ticket-gate: {name}: only the founder changes the list of when the work is finished, so "
            f"this goes into a fleet ticket, or nowhere: {changed[0]['text']!r}. If he said it in this session, put "
            f"`Founder YYYY-MM-DD: \"his words\"` behind the line; a line he drops or rewords stays, in ~~ ~~ (ASK-8277)")


def edit_refusal(lc, name, old, change, transcript_path=None) -> str:
    if finish_list(old)[1] and not lc.can_place(old, change):
        return (f"exec-ticket-gate: {name} has a finish list, and this patch names lines its text does not "
                f"have. Send the whole text with a `replace` (ASK-8277)")
    return list_refusal(name, old, lc.edited(old, change), transcript_path)


_PROJECT_Q = "query($f:ProjectFilter){projects(first:1,filter:$f){nodes{name content status{type}}}}"


def _project(lc, ident) -> dict:
    """By id or by name: the connector takes both, and a name in an id query fails (PR 1957)."""
    key = "id" if lc.UUID.match(ident) else "name"
    return _linear(_PROJECT_Q, {"f": {key: {"eq": ident}}})["projects"]["nodes"][0]


def finished_project(lc, ident) -> str:
    """Why no ticket goes into this project, or ''. An unread project does not stop a ticket."""
    if not ident:
        return ""
    try:
        project = _project(lc, ident)
    except Exception as exc:  # noqa: BLE001 - said in the log, as main() does
        _log({"ts": time.time(), "verdict": "project-unread", "id": ident, "why": repr(exc)})
        return ""
    if project["status"]["type"] not in ("completed", "canceled"):
        return ""
    return (f"exec-ticket-gate: the project {project['name']} is finished and takes nothing more. "
            f"New work is a new ticket in an open project (ASK-8277)")


def project_refusal(lc, shape, tin, transcript_path=None) -> str:
    change = tin.get("content") if tin.get("content") is not None else (
        tin.get("description") if shape == "project-legacy" else None)
    ident = lc.ref(tin.get("project")) or lc.ref(tin.get("id"))
    if not ident:
        return "" if finish_list(lc.edited("", change))[0] else (
            "exec-ticket-gate: a new project says when it ends. Add `## The work is finished when` with "
            "its lines to the content, or `No finish line known.` under it (ASK-8277)")
    if change is None and not tin.get("status"):
        return ""
    project = _project(lc, ident)
    name, old = project["name"], project.get("content") or ""
    why = edit_refusal(lc, name, old, change, transcript_path)
    if why or not tin.get("status"):
        return why
    states = _linear("query{projectStatuses{nodes{id name type}}}", {})["projectStatuses"]["nodes"]
    if not any(s["type"] == "completed" and lc.ref(tin["status"]).lower() in map(str.lower, s.values()) for s in states):
        return ""
    text = lc.edited(old, change)
    own, rows = finish_list(text)
    left = open_lines(text) if own and rows else ["it has no list to prove"]
    return (f"exec-ticket-gate: {name} cannot be completed, {len(left)} line(s) without proof, first: "
            f"{left[0]!r} (ASK-8277)") if left else ""


def done_refusal(description: str, merged_pr_files: list) -> str:
    """The hook's rule for an agent setting Done: '' allows, else why not."""
    left = open_lines(description)
    if left:
        return (f"{len(left)} Done-when item(s) are unchecked, first: {left[0]!r}. Tick each "
                f"item that is done, with `Seen YYYY-MM-DD: <what>` behind it, or move the ticket to "
                f"Canceled with the reason.")
    if merged_pr_files and all(f is not None and doc_only(f) for f in merged_pr_files):
        return ("its only merged PRs changed plan or doc files. A plan merged is not the work "
                "done: ship the code the plan names, or move the ticket to Canceled with the reason.")
    return ""


def open_prs(attachments) -> list:
    """A draft is open too (4 on the board, 2026-12-30)."""
    return [a["url"] for a in attachments if "/pull/" in (a.get("url") or "")
            and str((a.get("metadata") or {}).get("status")).lower() not in ("merged", "closed")]


def close_refusal(text, attachments, files, ran="") -> str:
    """'' when Done has its proof, else what is missing. A merge is none by itself: ASK-3829 went to
    Done 8 times in 8 days by merges of one of its parts (ASK-8277). `files`: {PR url: its files}."""
    own, rows = finish_list(text)
    left = [r["text"] for r in rows if not (r["struck"] or r["proven"])]
    if own and left:
        return f"{len(left)} line(s) of the finish list have no proof, first: {left[0]!r}"
    if rows and not left or (ran or "").strip():
        return ""
    merged = merged_pr_urls(attachments)
    if open_prs(attachments) or not merged:
        return f"{open_prs(attachments)[0]} is still open" if open_prs(attachments) else (
            "no proof: no merged PR, no run's output, and no line with `Seen YYYY-MM-DD: <what>`")
    url = merged[0]
    if files.get(url) is None:
        return f"the files of {url} could not be read"
    has = {part for part in ("issues/", "receipts.d/") for f in files[url] if f.startswith(".prd-os/" + part)}
    return f"{url} merged with an order and without its close receipt" if has == {"issues/"} else ""


def done_state(states, proof) -> str:
    """The id of Done, the one place that hands it out, and only for a proof."""
    done = sorted((s.get("position") or 0, s["id"]) for s in states if s.get("type") == "completed")
    return done[0][1] if done and (proof or "").strip() else ""


# ---------------------------------------------------------------------------
# Network half of the hook (Done guard only). Fails open on every error: a
# Linear or GitHub outage must not wedge every ticket update.
# ---------------------------------------------------------------------------

_ISSUE_Q = ("query($id:String!){issue(id:$id){identifier title state{type} description project{id}"
            " team{states{nodes{id name type}}}"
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
    """The newest merge first."""
    return [a["url"] for a in sorted(attachments, reverse=True, key=lambda a: str(
                (a.get("metadata") or {}).get("mergedAt") or ""))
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


_CLOSED_TYPES = ("completed", "canceled", "duplicate")
_STATE_TYPES = ("triage", "backlog", "unstarted", "started") + _CLOSED_TYPES


def _state_type(wanted: str, states: list) -> str:
    """The type of the state a call names by id, name or type; '' when nothing has it."""
    w = (wanted or "").strip().lower()
    for s in states:
        if w in ((s.get("id") or "").lower(), (s.get("name") or "").lower()):
            return s.get("type") or ""
    return w if w in _STATE_TYPES else ""


def _is_done_state(wanted: str, states: list) -> bool:
    return _state_type(wanted, states) == "completed"


def done_guard(tin: dict, issue: dict | None = None):
    """(refusal, detail) for an update that moves a ticket to a completed state."""
    issue = issue or _linear(_ISSUE_Q, {"id": tin["id"]})["issue"]
    if not _is_done_state(str(tin.get("state")), (issue.get("team") or {}).get("states", {}).get("nodes", [])):
        return "", "not a completed state"
    desc = tin.get("description") if isinstance(tin.get("description"), str) else issue.get("description") or ""
    prs = (issue.get("attachments") or {}).get("nodes") or []
    files = {u: pr_files(u) for u in merged_pr_urls(prs)[:5]}
    why = done_refusal(desc, list(files.values())) or close_refusal(desc, prs, files)
    return "" if why.endswith("could not be read") else why, f"{len(files)} merged PR(s)"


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


def new_ticket_refusal(title: str, desc: str, transcript_path=None) -> str:
    """'' when this text may become an open ticket, else why not. A create, a restore
    and a reopen all ask here, so the three cannot drift apart."""
    v = check(title, desc)
    # A machine-marked defect report gets ensure(defect=True)'s answer: only a
    # plan shape is refused, a thin report is filed and the sweep counts it.
    lenient = is_machine_report(title, desc) and not v["plan"]
    allowed = v["ok"] or lenient
    _log({"ts": time.time(), "verdict": ("allow-defect" if lenient and not v["ok"] else
                                         "allow" if allowed else "deny"),
          "title": title[:80], "reasons": v["reasons"]})
    if not allowed:
        return refusal_text(v)
    cv = consumer_verdict(title, desc, HOOK_CALLER)
    if not cv["ok"]:
        _log({"ts": time.time(), "verdict": "deny-consumer", "title": title[:80],
              "reasons": cv["reasons"]})
        return consumer_refusal_text(cv)
    fr = founder_route_problems(title, desc, transcript_path)
    if fr:
        _log({"ts": time.time(), "verdict": "deny-founder-route", "title": title[:80]})
        return fr[0]
    return ""


# One bulk call is judged ticket by ticket over the network, inside the hook's 60 s. A
# Done move also reads up to five PRs from GitHub, about 3 s a ticket. A hook that runs
# out of time lets the call through, so a longer list is split instead.
BULK_MAX = 10


def update_refusal(lc, shape: str, tin: dict, transcript_path=None) -> str:
    """'' when an update may run, else why not. A new text meets the lock of the finish list.
    Of the states, Done meets the close guard, and leaving a closed one opens the ticket again."""
    wanted, ids = lc.ref(tin.get("state")), lc.issue_ids(shape, tin)
    why = finished_project(lc, lc.ref(tin.get("project")))
    for ident in ids if tin.get("description") is not None and not why else ():
        issue = _linear(_ISSUE_Q, {"id": ident})["issue"]
        why = why or edit_refusal(lc, issue.get("identifier") or ident, issue.get("description") or "",
                                  tin["description"], transcript_path)
    if why:
        _log({"ts": time.time(), "verdict": "deny-finish-list", "id": str(ids)[:80], "reason": why})
        return why
    if shape != "restore" and (not wanted or wanted.lower() in ("canceled", "duplicate")):
        return ""
    if len(ids) > BULK_MAX:
        return (f"exec-ticket-gate: this call changes the state of {len(ids)} tickets and each one "
                f"is checked. Split it into calls of {BULK_MAX} or fewer ({RULE_ID}).")
    for ident in ids:
        issue = _linear(_ISSUE_Q, {"id": ident})["issue"]
        name = issue.get("identifier") or ident
        states = ((issue.get("team") or {}).get("states") or {}).get("nodes") or []
        now = (issue.get("state") or {}).get("type") or ""
        title = lc.edited(issue.get("title"), tin.get("title"))
        desc = lc.edited(issue.get("description"), tin.get("description"))
        to = now if shape == "restore" else _state_type(wanted, states)
        if not to and lc.UUID.match(wanted):
            # A state of another team, or no state at all. A state this check cannot
            # name could be Done, so it is not waved through.
            try:
                to = _linear(_STATE_Q, {"id": wanted})["workflowState"]["type"]
            except RuntimeError:
                return (f"exec-ticket-gate: Linear knows no state with the id {wanted} on {name}. "
                        f"Name the state by its type or its name ({RULE_ID}).")
            states = [{"id": wanted, "type": to}]
        if to == "completed" and shape != "restore":
            why, detail = done_guard({"id": ident, "state": wanted, "description": desc},
                                     {**issue, "team": {"states": {"nodes": states}}})
            _log({"ts": time.time(), "verdict": "deny-done" if why else "allow-done",
                  "id": name, "detail": detail, "reason": why})
            if why:
                return f"exec-ticket-gate: {name} cannot move to Done: {why} ({RULE_ID})"
        elif to and to not in _CLOSED_TYPES and (shape == "restore" or now in _CLOSED_TYPES):
            why = finished_project(lc, "" if tin.get("project") else (issue.get("project") or {}).get("id"))
            why = why or new_ticket_refusal(title, desc, transcript_path)
            if why:
                return (f"{name} would be open again, so it is judged like a new ticket. Put what is "
                        f"missing in its description, in the same call or before it.\n{why}")
    return ""


_STATE_Q = "query($id:String!){workflowState(id:$id){type}}"

UNKNOWN_HOWTO = (
    "exec-ticket-gate: {tool} looks like a write to Linear and no check knows it, so it is refused ({rule}).\n"
    "The connector was renamed or has a new tool. Read the tool's input schema, then add its name to\n"
    "q-system/.q-system/scripts/linear_connector.py: to TICKET_TOOLS when it makes, changes or\n"
    "reopens a ticket, else to the list of other writes. Reading tools are never refused."
)
PROJECT_HOWTO = (
    "exec-ticket-gate: a new ticket needs a `project`. With no project the worker, the DoR drafter\n"
    "and the alert lane skip it (RULE-2026-11-08-PROJECT)."
)
AUTOMATION_HOWTO = (
    "exec-ticket-gate: this automation could file tickets inside Linear, where no check of ours runs\n"
    "({rule}). Set capabilities.allowChangesOutsideTrigger to false, or write a script that files\n"
    "through ensure() in exec_ticket_gate.py."
)


def connector_refusal(tool_name: str, tin: dict, transcript_path=None) -> str:
    """THE Linear door: '' lets the call through, else the text of the refusal."""
    lc = _sibling("linear_connector", "linear_connector.py")
    shape = lc.kind(tool_name)
    if shape in ("", "read"):
        return ""
    # The client names first, and for every write: the text is about to leave this Mac
    # whatever kind of record it lands in. One judge, shared with the gh hook.
    names = _sibling("client_name_pretool", "client-name-pretool.py")
    if names.GUARD.is_file():
        rc, msg = names.check_linear_comment(lc.prose(lc.linear_tool(tool_name), tin))
        if rc:
            _log({"ts": time.time(), "verdict": "deny-client-name", "tool": tool_name})
            return msg
    if shape == "unknown":
        _log({"ts": time.time(), "verdict": "deny-unknown-tool", "tool": tool_name})
        return UNKNOWN_HOWTO.format(tool=tool_name, rule=RULE_ID)
    if shape in ("automation-create", "automation-edit"):
        if lc.automation_can_file(shape, tin):
            _log({"ts": time.time(), "verdict": "deny-automation", "tool": tool_name})
            return AUTOMATION_HOWTO.format(rule=RULE_ID)
        return ""
    if shape == "create" or shape == "legacy" and not tin.get("id"):
        # The project rule's own hook (gate-locked/hooks/linear_gate.py) returns early on
        # every name but save_issue, and that file is root's.
        if shape == "create" and not lc.ref(tin.get("project")):
            _log({"ts": time.time(), "verdict": "deny-project", "title": str(tin.get("title"))[:80]})
            return PROJECT_HOWTO
        return finished_project(lc, lc.ref(tin.get("project"))) or new_ticket_refusal(
            tin.get("title") or "", tin.get("description") or "", transcript_path)
    if shape.startswith("project-"):
        why = project_refusal(lc, shape, tin, transcript_path)
        if why:
            _log({"ts": time.time(), "verdict": "deny-finish-list", "tool": tool_name, "reason": why})
        return why
    if shape in ("legacy", "update", "bulk", "restore"):
        return update_refusal(lc, shape, tin, transcript_path)
    return ""


def hook(stdin) -> int:
    """PreToolUse contract: print a deny decision on stdout, exit 0."""
    try:
        data = json.load(stdin)
    except ValueError:
        return 0
    why = connector_refusal(data.get("tool_name") or "", data.get("tool_input") or {},
                            data.get("transcript_path"))
    if why:
        _deny(why)
    return 0


# The hand-filed door's create path in ticket-producers.json.
HOOK_CALLER = "mcp:mcp__linear__CreateIssue"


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
