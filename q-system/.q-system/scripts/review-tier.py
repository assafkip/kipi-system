#!/usr/bin/env python3
"""review-tier.py -- deterministic ESCALATE/SELF classifier for review routing.

Answers ONE question from a diff: does this change need an independent (Codex)
review, or is self-review sufficient? The answer is derived from the changed
paths and the changed lines. Never from a description, a commit body, or an
agent's opinion of its own work.

WHY THIS EXISTS (founder directive 2026-08-01): the Linear agent was going to
decide for itself when to hand off to Codex. An agent that judges whether it
needs checking will under-call it -- that is self-assessment, which is what a
prompt gives you, not a gate. Measured the same night: ~15 PRs got Codex, one of
them a 13-line comment-only change, several four or five rounds deep. Meanwhile
linear-dor-drafter.py had six layers of one defect, each caught by a fresh pass,
and a seventh caught only by mutation testing inside the fix. Same treatment for
both is wrong in both directions.

THE ASYMMETRY (this is the whole point):
  exit 0  = SELF      -- and exit 0 is the ONLY code that authorizes self-review
  exit 10 = ESCALATE  -- independent review required
  exit 2  = ERROR     -- unclassifiable input

Callers MUST spell the contract `review-tier.py ... || run_independent_review`.
Every non-zero code, including a crash or an unparseable diff, means "do not
self-review". A gate fails closed; a filter fails open. This one is a gate.

An agent may escalate UPWARD on instinct. It may never de-escalate below what
this returns. NOTE: this file is the CLASSIFIER, not the enforcement. Nothing
here stops a caller from ignoring the exit code -- that needs a hook on the
review-dispatch path, which is a separate, not-yet-built step. Do not describe
this script alone as enforcement.

PRECEDENCE: every escalate trigger is evaluated across all files FIRST. Only if
none fire do we ask whether every changed file is self-safe. Anything matching
neither list escalates. Unknown is not safe.
"""
import argparse
import json
import os
import pathlib
import re
import subprocess
import sys

TIER_SELF = "SELF"
TIER_ESCALATE = "ESCALATE"
EXIT_SELF = 0
EXIT_ESCALATE = 10
EXIT_ERROR = 2

# --- escalate: scripts the autonomous loop executes ---------------------------
# Founder-named, 2026-08-01. These run unattended: a defect here is not caught by
# a human noticing odd output, because no human is watching when they run.
#
# ASKED 2026-08-02 (real cost question: PR #60, a 3-line comment-only change, was
# escalated because the comments sat in linear-worker.sh + pr-review-agent.sh):
# is this list too broad -- are some entries here by association?
#
# MEASURED, both halves:
#   (a) Invoker for every entry, traced from the unattended chain. All 8 real.
#       com.kipi.dispatch.plist -> kipi-dispatch.sh -> converge.sh /
#       linear-worker.sh -> pr-review-agent.sh, linear-dor-drafter.py,
#       attempts-ledger.py; slack-notify.sh from dispatch + fleet-health-daily;
#       token-guard.py from .claude/settings.json + .codex/hooks.json.
#       ZERO entries are on the list by association.
#   (b) Does membership change the TIER? Emptied LOOP_CRITICAL and re-classified
#       a synthetic comment-only diff per file. Only TWO entries are load-bearing
#       -- linear-dor-drafter.py and attempts-ledger.py. The five .sh entries are
#       non-binding because shell has no COMMENT_TOKEN (see that block: heredocs
#       make "comment-only" unprovable from a diff), so they can never reach the
#       comment-only class anyway; token-guard.py is already covered by the
#       settings-wired trigger.
#
# SO NARROWING THIS LIST CANNOT FIX PR #60, and that is the point worth keeping:
# with LOOP_CRITICAL emptied ENTIRELY, PR #60 still ESCALATES ("matches no
# self-review category"). The list only changes the REASON string there, not the
# decision. The binding constraint is the shell comment-token exclusion.
# Trimming the six non-binding entries would buy zero review cost, lose the
# specific reason string, and silently open a hole the day shell gains a comment
# token. Kept deliberately, as defence in depth that currently costs nothing.
#
# The lever that WOULD move it: give the classifier the file at the PR head
# instead of only the diff, so heredoc state is resolvable and shell comment-only
# becomes provable. That is a build, not a list edit. Not done here.
LOOP_CRITICAL = {
    "linear-worker.sh", "converge.sh", "kipi-dispatch.sh", "pr-review-agent.sh",
    "linear-dor-drafter.py", "slack-notify.sh", "token-guard.py",
    "attempts-ledger.py",
}

# --- escalate: wiring surfaces / required checks ------------------------------
WIRING_FILES = {
    ".claude/settings.json", ".claude/settings.local.json",
    "settings-template.json",
}
# capability-manifest.json holds expected_tests (the fleet's required-test
# roster); gates.jsonl holds registered bypass gates. Editing either adds or
# removes a required check.
REQUIRED_CHECK_FILES = {
    # Kept after the fragment migration on purpose: this file no longer exists,
    # so a diff that re-adds it is a branch resurrecting the monolith, which the
    # gate refuses. That is exactly a change worth escalating, not ignoring.
    "q-system/.q-system/capability-manifest.json",
    ".prd-os/gates.jsonl",
}
# A DIRECTORY of one-file-per-declaration. Basename matching cannot see these
# (a fragment is named after the test it declares), so the prefix is matched
# on the full path -- otherwise the split that killed the conflict class would
# also have silently downgraded every test-adding PR out of the review tier.
REQUIRED_CHECK_PREFIXES = (
    "q-system/.q-system/capability/",
    # ASK-3829: every gate registered since the fragment switch lands as one new file here, not
    # a line in gates.jsonl. Same reason as the capability split above: without the prefix the
    # split would demote every gate-adding PR out of the review tier.
    ".prd-os/gates.d/",
)
REQUIRED_CHECK_KEY = re.compile(r"^\s*(-\s*)?required_checks\s*:|required_checks")

# Prose the runtime LOADS is not documentation. Editing a rule, skill, command
# or plugin manifest changes behaviour exactly as much as editing code.
# Scar (2026-06-20): a gap-class checklist was "wired" into an instance's
# plugins/ dir; the runtime loaded the marketplace clone, so the edit sat inert
# for weeks. Prose-as-code is why a .md suffix alone never proves "just docs".
EXECUTABLE_PROSE = re.compile(
    r"(^|/)(CLAUDE\.md|SKILL\.md|plugin\.json|hooks\.json)$"
    r"|(^|/)\.claude/"
    r"|(^|/)(rules|commands|agents|skills|hooks)/"
    r"|^\.prd-os/"
)

# --- escalate: declared data paths and single-writer stores -------------------
# system-manifest.json + evidence.jsonl are the declared data-path manifest and
# its evidence ledger (.claude/rules/evidence-ledger.md). Any *.jsonl here is an
# append-only ledger, and every real DB suffix is a live store. The lint that
# guards tests uses the same DB-suffix set (fable-discipline-lint _DBPATH).
DATA_PATH = re.compile(
    r"(^|/)canonical/(system-manifest\.json|evidence\.jsonl)$"
    r"|\.jsonl$"
    r"|\.(db|sqlite|sqlite3|duckdb)$"
)
# No machine-readable single-writer registry exists; chokepoints are marked in
# code by this phrase (q-system/lessons/single-writer-chokepoint.md).
SINGLE_WRITER = re.compile(r"single[-\s]writer|chokepoint", re.IGNORECASE)

# --- escalate: scar comments --------------------------------------------------
# No single canonical token. Three real forms in this corpus: the word scar, a
# spillover id, an issue/RCA id.
#
# The id alone is NOT high-signal, measured 2026-08-01: the first draft of this
# script flagged `"identifier": "ASK-901"` -- Linear FIXTURE DATA in a test -- as
# a scar comment. So an id counts only on a comment-leading line. The word
# "scar" survives anywhere in a code file, because the docstring form
# (`Scar (2026-07-02, <instance>): ...`) carries the word but often no id.
# Skipped for prose files, where these ids are ordinary references.
SCAR_ID = re.compile(r"\bsp-[0-9a-f]{8}\b|\bASK-\d+\b"
                     r"|\brca-[a-z0-9-]+-\d{4}-\d{2}-\d{2}\b"
                     r"|\bRULE-\d{4}-\d{2}-\d{2}")
SCAR_WORD = re.compile(r"\bscars?\b", re.IGNORECASE)
COMMENT_LEADING = re.compile(r"^\s*(#|//|\*|--)")

# --- self-safe: tests and docs ------------------------------------------------
TEST_PATH = re.compile(
    r"(^|/)tests?/"
    r"|(^|/)test[_-][^/]*\.(py|sh|bash)$"
    r"|(^|/)[^/]*[_-]test\.(py|sh|bash)$"
)
DOC_SUFFIX = {".md", ".markdown", ".txt", ".rst"}
TEST_INPUT_DIRS = {"test", "tests", "fixtures"}


def is_text_path(path) -> bool:
    """Prose, and not test input. Anything else is code. model_route.py picks the seat by it."""
    p = pathlib.PurePath(path)
    return p.suffix.lower() in DOC_SUFFIX and not TEST_INPUT_DIRS & set(p.parts[:-1])

# --- self-safe: config VALUE allowlist ----------------------------------------
# DELIBERATELY EMPTY. The rule is "a config VALUE inside an explicit allowlist";
# an allowlist nobody has populated must admit nothing, or the category becomes a
# catch-all that swallows real changes. Same contract as prd-os's empty
# allowed_files meaning deny-all. Add a path only with a named reason: every
# addition widens what skips independent review.
CONFIG_VALUE_ALLOWLIST: set = set()

# --- comment tokens -----------------------------------------------------------
# Shell is deliberately ABSENT. Measured 2026-08-01 on this repo: linear-worker.sh
# carries 34 '#'-leading lines INSIDE heredocs and converge.sh one more. A diff
# hunk does not carry the heredoc state needed to prove a '#' line is a comment
# rather than data (pr-review-agent.sh:676 uses an UNQUOTED `<<EOF`, where such a
# line is expanded and live). Rather than guess, shell files are never eligible
# for the comment-only class. Costs some false escalates; a false SELF is the
# unrecoverable direction.
COMMENT_TOKEN = {
    ".py": "#", ".toml": "#", ".yml": "#", ".yaml": "#", ".cfg": "#", ".ini": "#",
    ".js": "//", ".ts": "//", ".jsx": "//", ".tsx": "//", ".go": "//",
    ".c": "//", ".h": "//", ".java": "//", ".rs": "//",
}

REVERT_SUBJECT = re.compile(r"^\s*revert[:\s\"']", re.IGNORECASE)

# --- risk: who must approve (ASK-7787) ----------------------------------------
# A SECOND QUESTION, kept apart from SELF/ESCALATE above. Tier asks "may the
# author review this himself". Risk asks "is one reviewer approval enough to
# merge". Until this, a launchd plist and a README merged on the same evidence:
# reviewer approval plus green CI.
#
# HIGH needs the reviewer AND one more signal (a second, different reviewer seat
# or a live PASS receipt on this head). NORMAL merges on green CI plus a reviewer
# approval with zero gating findings. Same fail-closed contract as the tier:
# only exit 0 means NORMAL; any error is HIGH.
#
# TUNED ON OUTCOMES, NOT ON REVIEW COMMENTS (plan Job 3 item 2). Measured
# 2026-12-21 over the last 400 merged kipi-system PRs (#787..#1328), outcome =
# reverted, or the first red commit of a CI-red streak on main (flaky/runner reds
# excluded via review-outcome-labels.json), plus RCA cites. Base rate: 12 bad of
# 400 (3.0%), RCA-cited 42 (10.5%). A class stays HIGH when its bad rate or its
# RCA rate is at least 1.5x the base with n >= 5 (`--risk-report` output):
#   billing          n=10 bad 1 (#887, reverted)         3.3x
#   destructive_ops  n=12 bad 1 (#1111, red main)        2.8x
#   linear_writers   n=59 bad 3 (#887 #910 #1297)        1.7x, RCA 1.9x
#   autonomous_loop  n=84 bad 4 (#887 #910 #1041 #1297)  1.6x, RCA 1.9x  <- added by the data
#   launchd          n=31 bad 0, RCA 7 (2.2x)  rca-compounding-problems-umbrella root cause 4
#   credentials      n=5  bad 0, RCA 1 (1.9x)
#   client_data      n=7  bad 0, RCA 3 (4.1x)
# 145 of 400 PRs are HIGH; they hold 5 of the 12 bad PRs.
# Dropped by the same rule: hooks/settings wiring (bad 1.0x, RCA 1.4x) and CI
# workflows (n=4, nothing). 7 of the 12 bad PRs match NO class (#888 a test file,
# #987 fixtures, #976 voice gate...): a path classifier cannot see those, which is
# why NORMAL still needs green CI. `--risk-report` re-measures this table.
#
# Tests, test fixtures, docs and capability fragments never make a change HIGH: a
# fragment is NAMED after the test it declares, and in the measurement a
# `test_secret_reach...json` fragment read as a credential change.
RISK_HIGH = "high"
RISK_NORMAL = "normal"
EXIT_RISK_HIGH = 11
SECOND_NO_TOOLS = "the second seat read code without tools"
EXIT_NO_TOOLS = 12   # the approval on record is of code and came from no run with tools
RISK_CLASSES = {
    "billing": re.compile(
        r"(^|/)(fleet_door|fleet_api_key|fleet_api_spend|plan_usage_gate|budget_check"
        r"|check_budget)\.py$|usage[-_]pacer|plan[-_]billing|billing|stripe|invoice",
        re.IGNORECASE),
    "credentials": re.compile(
        r"credential|secret|keychain|oauth|reviewer-token|capability-token|api[-_]key"
        r"|(^|/)\.env(\.|$)", re.IGNORECASE),
    "client_data": re.compile(
        r"(^|/)(consulting|intel)/projects/|(^|/)instance-registry\.json$"
        r"|client-name|client[-_]data|(^|/)crm[-_/]", re.IGNORECASE),
    "linear_writers": re.compile(
        r"(^|/)(alert-to-linear\.py|linear-sync\.py|linear_registry\.py)$"
        r"|(^|/)linear[-_][^/]*\.(py|sh)$"),
    "launchd": re.compile(
        r"\.plist$|launchd|launchctl|(^|/)install[-_][^/]*\.sh$"),
    # The gate's own files (ASK-7787). Measured 2026-12-21: cap-ladder.py PRs #1413 and
    # #1422 merged on one model's approval, though a wrong edit to any of these lets a
    # HIGH-risk change merge on one signal or never merge at all. Not in LOOP_CRITICAL:
    # that list also moves the review tier, and only the merge rule is meant to change.
    # Second list, 2026-12-22: the files the gate reads its inputs through. repo-slug-lib.sh
    # resolves the verdict record the gate reads (verdict_record_path), review-rounds.py and
    # review-cap-decide.py decide whether a seat may run at all, pr-verdict-lib.sh and
    # receipt-carry-approval.sh carry or derive the verdict, reviewer-floor.sh is the
    # required check over the gate's status, review-redrive.py re-runs a held head. Each was
    # normal risk, so a wrong edit to the gate's input merged on one model.
    "review_gate": re.compile(
        r"(^|/)(review-tier\.py|review-risk-lib\.sh|approved_waits\.py|arm-automerge\.sh"
        r"|cap-ladder\.py|pr-owner\.py"
        r"|repo-slug-lib\.sh|review-rounds\.py|review-redrive\.py|pr-verdict-lib\.sh"
        r"|reviewer-floor\.sh|review-cap-decide\.py|receipt-carry-approval\.sh)$"),
    "destructive_ops": re.compile(
        r"destructive|merge-bypass-gate|rm-guard|force-push", re.IGNORECASE),
}
RISK_EXEMPT = re.compile(
    r"(^|/)tests?/|(^|/)test[_-][^/]*$|[_-]test\.[a-z]+$|(^|/)fixtures?/"
    r"|(^|/)q-system/\.q-system/capability/|\.(md|markdown|txt|rst)$")


def risk_classes(paths):
    """{class: [paths]} for every non-exempt path that matches a risk class."""
    out = {}
    for path in sorted(paths):
        if RISK_EXEMPT.search(path):
            continue
        base = os.path.basename(path)
        hits = [name for name, rx in RISK_CLASSES.items() if rx.search(path)]
        # The loop scripts are the tier's own list: one source, not a copy.
        if base in LOOP_CRITICAL:
            hits.append("autonomous_loop")
        for name in hits:
            out.setdefault(name, []).append(path)
    return out


def _load_json(path):
    try:
        return json.loads(pathlib.Path(path).read_text())
    except (OSError, ValueError):
        return None


def read_with_tools(rec):
    """-> (bool, why not). Did this review come from a seat that can run a command, and did it?

    PR 1569 (code) merged on 2026-12-23 on two approvals by Kimi without tools: it had read the
    diff and nothing else, and the merge was undone (PR 1578). Founder, 2026-12-22: "Does this
    need tools? Go to Opus." The record says it (`tools`, `commands`, written by
    pr-review-agent.sh). A record from before those fields is judged by its seat: no Bedrock
    seat had tools then. `commands` null is a count nothing could make (no session store on this
    machine), said by the writer; 0 is a review that ran nothing.
    The light lane is no model's read at all: its own rule (review-light.py) admits it.
    """
    by = str(rec.get("reviewed_by") or "")
    if by == "light-lane":
        return True, ""
    tools = rec.get("tools")
    if tools is None:
        tools = not by.startswith("bedrock:")
    if tools is not True:
        return False, f"{by or 'an unnamed seat'} has no tools"
    if rec.get("commands") == 0:
        return False, f"{by} ran no command"
    return True, ""


def seat_commands(text, prompt_mark="", root="", home=None):
    """-> how many commands the review ran, or None when nothing here can say.

    Codex prints its session, one `exec` line per command. Claude prints only its last message,
    so its session file is read: the one under the review tree's own folder whose prompt names
    this run's context folder (a retry on another login writes a second one, counted too).
    """
    if "OpenAI Codex v" in text[:4000]:
        return len(re.findall(r"^exec$", text, re.M))
    home = pathlib.Path(home or os.path.expanduser("~"))
    stores = [p for p in home.glob(".claude*/projects") if p.is_dir()]
    if not (prompt_mark and root and stores):
        return None
    folder, n = re.sub(r"[^A-Za-z0-9]", "-", root), 0
    for store in stores:
        for f in (store / folder).glob("*.jsonl"):
            body = f.read_text(errors="replace")
            if prompt_mark in body:
                n += len(re.findall(r'"type": ?"tool_use"', body))
    return n


def second_signal(sha, primary_record=None, second_record=None,
                  receipts=None, issue=""):
    """-> (bool, reason). A second signal on THIS head, from someone other than
    the reviewer who approved it.

    Seat: the advisory engine's record (pr-review-agent.sh --engine codex) on the
    same sha, usable, an approval, from a different model than the primary
    record's reviewed_by. The same seat approving twice is one opinion, not two:
    both engines walk the same chain, so without this check a codex-engine run
    would re-ask the primary seat and call it a second signal.
    Receipt: a PASS row for the issue in the live-check receipts (ASK-7756)
    whose runtime is a prefix of this sha, i.e. the live check ran on this code.
    """
    sha = (sha or "").lower()
    if not sha:
        return False, "no head sha"
    prim = _load_json(primary_record) if primary_record else None
    sec = _load_json(second_record) if second_record else None
    if sec:
        p_by = (prim or {}).get("reviewed_by") or ""
        s_by = sec.get("reviewed_by") or ""
        if (str(sec.get("head_sha", "")).lower() == sha and sec.get("usable") is True
                and str(sec.get("verdict", "")).startswith("APPROVE")
                and s_by and s_by != "light-lane" and s_by != p_by
                and read_with_tools(sec)[0]):
            return True, f"second seat {s_by} approved {sha[:8]}"
    if receipts and issue:
        try:
            lines = pathlib.Path(receipts).read_text().splitlines()
        except OSError:
            lines = []
        for ln in lines:
            try:
                row = json.loads(ln)
            except ValueError:
                continue
            rt = str(row.get("runtime", "")).lower()
            if (row.get("ticket") == issue and row.get("verdict") == "PASS"
                    and len(rt) >= 7 and sha.startswith(rt)):
                return True, f"live PASS receipt for {issue} on {rt}"
    return False, "no second seat on this head and no live PASS receipt"


def risk_verdict(paths, sha="", primary_record=None, second_record=None,
                 receipts=None, issue=""):
    """-> dict. allowed=True only for NORMAL, or HIGH with a second signal."""
    classes = risk_classes(paths)
    risk = RISK_HIGH if classes else RISK_NORMAL
    ok, why = (True, "normal risk: reviewer approval and green CI")
    prim = _load_json(primary_record) if primary_record else None
    code = not all(is_text_path(p) for p in paths)
    if isinstance(prim, dict) and code:
        read, not_read = read_with_tools(prim)
        if not read:
            return {"risk": risk, "classes": classes, "allowed": False, "no_tools": True,
                    "signal": f"code approved without a check: {not_read}"}
    if classes:
        ok, why = second_signal(sha, primary_record, second_record, receipts, issue)
        sec = _load_json(second_record) if second_record else None
        if not ok and code and isinstance(sec, dict) and str(sec.get("head_sha", "")).lower() == (sha or "").lower():
            # The word review-risk-lib.sh reads (SECOND_NO_TOOLS): this seat has not answered.
            no_tools = read_with_tools(sec)[1]
            if no_tools.endswith("has no tools"):
                why = f"{SECOND_NO_TOOLS}: {no_tools}"
    return {"risk": risk, "classes": classes, "allowed": ok, "signal": why}


class DiffError(Exception):
    pass


def parse_diff(text):
    """Unified diff -> {path: {"added": [str], "removed": [str], "status": str}}."""
    files = {}
    cur = None
    for line in text.split("\n"):
        m = re.match(r"^diff --git a/(.+?) b/(.+)$", line)
        if m:
            apath, bpath = m.group(1), m.group(2)
            cur = bpath if bpath != "/dev/null" else apath
            files[cur] = {"added": [], "removed": [], "status": "modified"}
            continue
        if cur is None:
            continue
        if line.startswith("new file mode"):
            files[cur]["status"] = "added"
        elif line.startswith("deleted file mode"):
            files[cur]["status"] = "deleted"
        elif line.startswith("rename from") or line.startswith("rename to"):
            files[cur]["status"] = "renamed"
        elif line.startswith("+++") or line.startswith("---"):
            continue
        elif line.startswith("+"):
            files[cur]["added"].append(line[1:])
        elif line.startswith("-"):
            files[cur]["removed"].append(line[1:])
    if not files:
        raise DiffError("no `diff --git` headers found; not a unified diff")
    return files


def wired_scripts(root):
    """Script basenames referenced from the settings files.

    Read from the repo, never hardcoded: a hook wired tomorrow must escalate
    tomorrow without anyone remembering to edit this list.
    """
    out = set()
    for rel in (".claude/settings.json", "settings-template.json",
                ".claude/settings.local.json"):
        p = root / rel
        if not p.is_file():
            continue
        try:
            text = p.read_text()
        except OSError:
            continue
        for hit in re.findall(r"[\w./${}-]+\.(?:py|sh)", text):
            out.add(os.path.basename(hit))
    return out


def registered_instances(root):
    """-> [(name, absolute path)] from instance-registry.json."""
    p = root / "instance-registry.json"
    if not p.is_file():
        return []
    try:
        reg = json.loads(p.read_text())
    except (OSError, ValueError):
        return []
    out = []
    for entry in reg.get("instances", []) or []:
        if entry.get("path"):
            out.append((entry.get("name") or entry["path"],
                        entry["path"].rstrip("/")))
    return out


def is_prose(path):
    return pathlib.Path(path).suffix.lower() in DOC_SUFFIX


def scar_lines(path, info):
    """Changed lines carrying a scar marker. Code files only."""
    if is_prose(path):
        return []
    hits = []
    for raw in info["added"] + info["removed"]:
        if SCAR_WORD.search(raw):
            hits.append(raw)
        elif COMMENT_LEADING.match(raw) and SCAR_ID.search(raw):
            hits.append(raw)
    return hits


def is_comment_only(path, info):
    """True only if every changed line is provably a comment or blank."""
    token = COMMENT_TOKEN.get(pathlib.Path(path).suffix)
    if token is None:
        return False
    lines = info["added"] + info["removed"]
    if not lines:
        return False
    for raw in lines:
        stripped = raw.strip()
        if stripped and not stripped.startswith(token):
            return False
    return True


def self_safe(path, info):
    """(bool, category). The four self-sufficient categories, in order."""
    if EXECUTABLE_PROSE.search(path):
        return False, None
    if TEST_PATH.search(path):
        return True, "test-only file"
    if is_prose(path):
        return True, "pure docs/markdown"
    if path in CONFIG_VALUE_ALLOWLIST:
        return True, "config value in explicit allowlist"
    if is_comment_only(path, info):
        return True, "comment-only hunks"
    return False, None


# The phase-2 reason: no explicit trigger fired, the path is only not self-safe. The
# light review lane (pr-review-agent.sh, ASK-6245) may take such a change when it is
# tier S; it never takes one with an explicit trigger. The JSON "explicit" key below
# is that split, computed here so no caller string-matches these reasons.
UNKNOWN_NOT_SAFE = "matches no self-review category (unknown is not safe)"


def classify(files, root, subject=""):
    """-> (tier, [reason]). Escalate triggers beat every self-safe category."""
    reasons = []
    wired = wired_scripts(root)
    instances = registered_instances(root)
    root_str = str(root)

    if subject and REVERT_SUBJECT.match(subject):
        reasons.append(f'change is a revert (subject: "{subject.strip()[:60]}")')

    for name, ipath in instances:
        if root_str == ipath or root_str.startswith(ipath + "/"):
            reasons.append(
                f"change lands inside registered client repo {name} ({ipath})")
            break

    for path, info in sorted(files.items()):
        base = os.path.basename(path)
        changed = info["added"] + info["removed"]

        if base in LOOP_CRITICAL:
            reasons.append(f"{path}: script the autonomous loop executes ({base})")

        if path in WIRING_FILES or base in WIRING_FILES:
            reasons.append(f"{path}: settings wiring surface")

        if (path in REQUIRED_CHECK_FILES or base in REQUIRED_CHECK_FILES
                or path.startswith(REQUIRED_CHECK_PREFIXES)):
            reasons.append(f"{path}: adds or removes a required check")
        elif path.startswith(".prd-os/issues/") and any(
                REQUIRED_CHECK_KEY.search(ln) for ln in changed):
            reasons.append(f"{path}: edits required_checks on an issue spec")

        if base in wired and base not in LOOP_CRITICAL:
            reasons.append(
                f"{path}: gate/hook/validator wired from settings.json "
                f"or settings-template.json")

        if DATA_PATH.search(path):
            reasons.append(f"{path}: declared data path or append-only ledger")
        elif (not TEST_PATH.search(path) and not is_prose(path)
                and any(SINGLE_WRITER.search(ln) for ln in changed)):
            # Tests and docs are excluded on purpose: a test that only NAMES the
            # chokepoint does not write to the store, and the founder's own list
            # makes a test-only file self-sufficient. Measured 2026-08-01: the
            # first draft escalated a 1177-line test purely for the phrase.
            reasons.append(f"{path}: touches a single-writer chokepoint")

        for name, ipath in instances:
            if path.startswith(ipath.lstrip("/")) or ipath in path:
                reasons.append(f"{path}: registered client-repo path ({name})")
                break

        scars = scar_lines(path, info)
        if scars:
            reasons.append(
                f"{path}: hunk carries a scar comment ({scars[0].strip()[:60]})")

    if reasons:
        return TIER_ESCALATE, reasons

    unsafe, safe_notes = [], []
    for path, info in sorted(files.items()):
        ok, category = self_safe(path, info)
        (safe_notes if ok else unsafe).append(
            f"{path}: {category}" if ok else path)

    if unsafe:
        return TIER_ESCALATE, [
            f"{p}: {UNKNOWN_NOT_SAFE}"
            for p in unsafe]
    return TIER_SELF, safe_notes


def risk_report(prs_json, runs_json, checkout, rca_dir, labels):
    """Per risk class: merged PRs, bad outcomes (reverted or first red on main),
    RCA cites, and the lift over the base rate. The outcome labels come from
    review-outcome-watch.py's own functions (ASK-7785): one matcher, imported."""
    import importlib.util
    from datetime import datetime, timedelta, timezone
    spec = importlib.util.spec_from_file_location(
        "review_outcome_watch",
        pathlib.Path(__file__).resolve().parent / "review-outcome-watch.py")
    row = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(row)
    ms = row.MS
    raw = json.loads(pathlib.Path(prs_json).read_text())
    prs = ms.load_prs(None, "main", datetime(1970, 1, 1, tzinfo=timezone.utc),
                      10 ** 6, prs_json)
    if not prs:
        raise DiffError(f"{prs_json}: no merged PRs")
    paths = {p["number"]: [f.get("path", "") for f in (p.get("files") or [])]
             for p in raw}
    since = min(p["merged_at"] for p in prs) - timedelta(days=1)
    commits, _ = ms.load_commits(checkout, "origin/main", since)
    reverted, _ = ms.find_reverts(prs, commits)
    by_oid = {p["oid"]: p["number"] for p in prs if p.get("oid")}
    lab = row.load_labels(pathlib.Path(labels))
    bad = set(reverted)
    runs = json.loads(pathlib.Path(runs_json).read_text())
    for r in row.attribute_red(runs):
        hit = row.label_for(r["first_red"], lab)
        if hit and hit.get("class") in row.EXCLUDED_CLASSES:
            continue
        if r["first_red"] in by_oid:
            bad.add(by_oid[r["first_red"]])
    end = max(p["merged_at"] for p in prs) + timedelta(days=30)
    rca = {p["number"] for p in prs
           if row.rca_cites(pathlib.Path(rca_dir), {p["number"]: p["merged_at"]},
                            since, end)}
    numbers = [p["number"] for p in prs if p["number"] in paths]
    n = len(numbers)
    base_bad = len(bad & set(numbers)) / n
    base_rca = len(rca & set(numbers)) / n
    out = {"prs": n, "bad": sorted(bad & set(numbers)), "rca_cited": len(rca & set(numbers)),
           "base_bad_rate": round(base_bad, 3), "base_rca_rate": round(base_rca, 3),
           "classes": {}, "high_prs": 0}
    cls_of = {num: risk_classes(paths[num]) for num in numbers}
    out["high_prs"] = sum(1 for c in cls_of.values() if c)
    out["bad_in_no_class"] = sorted(num for num in out["bad"] if not cls_of[num])
    for name in list(RISK_CLASSES) + ["autonomous_loop"]:
        members = [num for num in numbers if name in cls_of[num]]
        m = len(members) or 1
        b = sorted(set(members) & bad)
        c = len(set(members) & rca)
        out["classes"][name] = {
            "n": len(members), "bad": b, "bad_rate": round(len(b) / m, 3),
            "bad_lift": round(len(b) / m / base_bad, 1) if base_bad else None,
            "rca": c, "rca_lift": round(c / m / base_rca, 1) if base_rca else None}
    return out


def load_diff(args):
    if args.diff_file:
        return pathlib.Path(args.diff_file).read_text(), args.subject or ""
    env = dict(os.environ)
    env.setdefault("KIPI_NOTIFY", "/usr/bin/true")
    if args.pr:
        diff = subprocess.run(["gh", "pr", "diff", str(args.pr)],
                              capture_output=True, text=True, env=env)
        if diff.returncode != 0:
            raise DiffError(f"gh pr diff {args.pr} failed: "
                            f"{diff.stderr.strip()[:200]}")
        subject = args.subject
        if not subject:
            meta = subprocess.run(
                ["gh", "pr", "view", str(args.pr), "--json", "title"],
                capture_output=True, text=True, env=env)
            if meta.returncode == 0:
                try:
                    subject = json.loads(meta.stdout).get("title", "")
                except ValueError:
                    subject = ""
        return diff.stdout, subject or ""
    if args.range:
        diff = subprocess.run(["git", "diff", args.range], capture_output=True,
                              text=True, cwd=args.root, env=env)
        if diff.returncode != 0:
            raise DiffError(f"git diff {args.range} failed: "
                            f"{diff.stderr.strip()[:200]}")
        subject = args.subject
        if not subject:
            log = subprocess.run(["git", "log", "--format=%s", args.range],
                                 capture_output=True, text=True, cwd=args.root,
                                 env=env)
            subject = log.stdout.strip().split("\n")[0] if log.returncode == 0 else ""
        return diff.stdout, subject or ""
    raise DiffError("one of --pr, --range or --diff-file is required")


def main():
    ap = argparse.ArgumentParser(
        description="Decide whether a change needs independent (Codex) review.")
    ap.add_argument("--pr", type=int, help="PR number (uses gh pr diff)")
    ap.add_argument("--range", help="git range, e.g. main..HEAD")
    ap.add_argument("--diff-file", help="read a unified diff from a file")
    ap.add_argument("--subject", default="",
                    help="commit/PR subject, for revert detection")
    ap.add_argument("--root", default=os.environ.get("KIPI_ROOT", "."),
                    help="repo root holding settings.json / instance-registry.json")
    ap.add_argument("--json", action="store_true", help="emit JSON")
    # ASK-7787: the risk question. Exit 0 = may post approval; 11 = HIGH with no
    # second signal; 2 = error, which every caller treats as 11.
    ap.add_argument("--risk", action="store_true",
                    help="answer 'is one reviewer approval enough' instead of the tier")
    ap.add_argument("--paths-file", help="--risk: changed paths, one per line")
    ap.add_argument("--seat-commands", metavar="REVIEW",
                    help="print how many commands this review ran (nothing when it cannot be counted)")
    ap.add_argument("--prompt-mark", default="", help="--seat-commands: this run's context folder")
    ap.add_argument("--review-root", default="", help="--seat-commands: the review tree")
    ap.add_argument("--sha", default="", help="--risk: the head sha being approved")
    ap.add_argument("--primary-record", help="--risk: the gating engine's verdict record")
    ap.add_argument("--second-record", help="--risk: the advisory engine's verdict record")
    ap.add_argument("--receipts", help="--risk: live-check receipts.jsonl (ASK-7756)")
    ap.add_argument("--issue", default="", help="--risk: the ASK id the receipts are keyed on")
    ap.add_argument("--risk-report", action="store_true",
                    help="re-measure every risk class against merged-PR outcomes")
    ap.add_argument("--prs-json", help="--risk-report: gh pr list JSON with files")
    ap.add_argument("--runs-json", help="--risk-report: gh run list JSON for main")
    ap.add_argument("--rca-dir", help="--risk-report: RCA folder")
    ap.add_argument("--labels", help="--risk-report: review-outcome-labels.json")
    args = ap.parse_args()

    if args.risk_report:
        try:
            rep = risk_report(args.prs_json, args.runs_json, args.root, args.rca_dir,
                              args.labels or str(pathlib.Path(__file__).resolve().parents[1]
                                                 / "review-outcome-labels.json"))
        except Exception as exc:  # noqa: BLE001 -- a report that cannot read says so
            print(f"ERROR risk report: {exc}", file=sys.stderr)
            return EXIT_ERROR
        print(json.dumps(rep, indent=2))
        return 0

    if args.seat_commands:
        n = seat_commands(pathlib.Path(args.seat_commands).read_text(errors="replace"),
                          args.prompt_mark, args.review_root)
        print("" if n is None else n)
        return 0

    if args.risk:
        try:
            if args.paths_file:
                paths = [ln.strip() for ln in
                         pathlib.Path(args.paths_file).read_text().splitlines() if ln.strip()]
            else:
                paths = sorted(parse_diff(load_diff(args)[0]))
            if not paths:
                raise DiffError("no changed paths")
            v = risk_verdict(paths, args.sha, args.primary_record, args.second_record,
                             args.receipts, args.issue)
        except (DiffError, OSError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            print("ERROR unclassifiable input -- treat as HIGH risk", file=sys.stderr)
            return EXIT_ERROR
        if args.json:
            print(json.dumps(v, indent=2))
        else:
            print(f"{v['risk']} {','.join(sorted(v['classes'])) or '-'}: {v['signal']}")
        if v.get("no_tools"):
            return EXIT_NO_TOOLS
        return 0 if v["allowed"] else EXIT_RISK_HIGH

    try:
        text, subject = load_diff(args)
        files = parse_diff(text)
        tier, reasons = classify(files, pathlib.Path(args.root).resolve(), subject)
    except (DiffError, OSError) as exc:
        # Fail closed. Input we cannot classify is not a self-review licence.
        print(f"ERROR: {exc}", file=sys.stderr)
        print("ERROR unclassifiable input -- treat as ESCALATE", file=sys.stderr)
        return EXIT_ERROR

    if args.json:
        explicit = tier == TIER_ESCALATE and not all(
            r.endswith(UNKNOWN_NOT_SAFE) for r in reasons)
        print(json.dumps({"tier": tier, "reasons": reasons, "explicit": explicit,
                          "files": sorted(files)}, indent=2))
    else:
        print(tier)
        for r in reasons:
            print(f"  - {r}")
    return EXIT_SELF if tier == TIER_SELF else EXIT_ESCALATE


if __name__ == "__main__":
    sys.exit(main())
