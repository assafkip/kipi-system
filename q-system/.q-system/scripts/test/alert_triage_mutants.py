#!/usr/bin/env python3
"""Show every ASK-1133 and ASK-3823 defect pin going RED against a build without its fix.

ASK-1133's first acceptance line: "Each of the 10 defects has a test that is
shown RED against a build without its fix". A green suite proves only that the
fix and the test agree today. This reverts ONE fix at a time in a temporary copy
of linear-alert-triage.py, runs the test class that pins that defect against the
copy, and requires it to FAIL. A mutant whose tests stay green means that pin is
decoration, and this script exits 1.

Never touches the shipped script: the mutant is a copy in a temp directory,
handed to the suite through KIPI_ALERT_TRIAGE_UNDER_TEST.

Every replacement must match EXACTLY ONCE. A mutant that no longer applies,
because the code it reverts was reworded, is reported as an error rather than
counted as killed: a reversion that changed nothing would fail no test and read
as a pin that works.

    python3 q-system/.q-system/scripts/test/alert_triage_mutants.py
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

TEST_DIR = Path(__file__).resolve().parent
SCRIPT = TEST_DIR.parent / "linear-alert-triage.py"
SUITE = TEST_DIR / "test_linear_alert_triage.py"

# (defect, what is reverted, [(shipped text, reverted text)], extra env, test class)
MUTANTS = [
    ("Q1", "the quiet rule closes an unheld alert too",
     [("    if not is_held(issue):\n        return None\n    last = ", "    last = ")],
     {}, "TestQ1AHeldAlertThatStoppedFiringCloses"),
    ("Q1", "the quiet rule ignores how long ago the alert was seen",
     [("    if hours < QUIET_HOURS:\n", "    if hours < 0:\n")],
     {}, "TestQ1AHeldAlertThatStoppedFiringCloses"),
    ("Q3", "the count keeps held alerts in the per-project numbers",
     [("            held += 1\n            continue\n", "            held += 1\n")],
     {}, "TestHeldAlertsAreLeftOut"),
    ("Q2", "fetch_open reads the duplicate state type as open",
     [('"nin": ["completed", "canceled", "duplicate"]', '"nin": ["completed", "canceled"]')],
     {}, "TestQ2DuplicateStateIsNotOpen"),
    ("D1", "no scheduled caller: the lane template is absent", [],
     {"KIPI_ALERT_TRIAGE_PLIST_DIR": "<empty>"}, "TestD1LaneHasAScheduledCaller"),
    ("D1", "no run verb on the CLI",
     [('choices=["list", "promote", "close", "run", "count"]', 'choices=["list", "promote", "close", "count"]')],
     {}, "TestD1LaneHasAScheduledCaller"),
    ("D2", "hold does not re-check that the issue is still an alert",
     [("    if not is_alert_ticket(fresh.get(\"description\") or \"\"):\n"
       "        return Outcome(False, f\"{ident}: SKIPPED (no longer an alert; promoted while this ran)\")",
       "    if False:\n        pass")],
     {}, "TestD2HoldHasNoneOfClosesOldDefects"),
    ("D2", "hold ignores the rationale comment's result",
     [("        raise RuntimeError(f\"{ident}: refusing to hold", "        print(f\"{ident}: refusing to hold")],
     {}, "TestD2HoldHasNoneOfClosesOldDefects"),
    ("D3", "hold rewrites the description from its stale read",
     [('{"id": ident, "input": {"addedLabelIds": [label_id]}}',
       '{"id": ident, "input": {"addedLabelIds": [label_id], "description": fresh.get("description")}}')],
     {}, "TestD3HoldCannotClobberAPromotion"),
    ("D4", "the pass always exits 0",
     [("    if not batch:\n        return 0", "    if True:\n        return 0")],
     {}, "TestD4TotalModelFailureIsNotAQuietNight"),
    ("D4", "a tied failed/written split on an apply pass exits 0",
     [('tally["failed"] >= tally["written"]', 'tally["failed"] > tally["written"]')],
     {}, "TestD4TotalModelFailureIsNotAQuietNight"),
    ("D5", "a skipped write is counted as written",
     [("    if out.wrote:\n        return \"written\"", "    if out is not None:\n        return \"written\"")],
     {}, "TestD5SkippedWritesAreNotSuccesses"),
    ("D6", "the pool is pinned to one project",
     [("    for i in fetch_open(ls, None):", "    for i in fetch_open(ls, \"kipi-system\"):")],
     {}, "TestD6TheLaneIsFleetWide"),
    ("D7", "the model call is granted edit permission",
     [('"--strict-mcp-config", "--tools", ""]', '"--permission-mode", "acceptEdits"]')],
     {}, "TestD7TheModelGetsNoTools"),
    ("D7", "MCP servers still load (built-in tools only removed)",
     [('"--strict-mcp-config", "--tools", ""]', '"--tools", ""]')],
     {}, "TestD7TheModelGetsNoTools"),
    ("D8", "a missing hold label raises instead of being created",
     [("    teams = ((ls.graphql(TEAM_ID_Q",
       "    raise RuntimeError('create the label by hand')\n    teams = ((ls.graphql(TEAM_ID_Q")],
     {}, "TestD8FreshWorkspaceNeedsNoHandMadeLabel"),
    ("D9", "a bodyless verdict parses and falls through into HOLD",
     [("    if verdict not in VERDICTS or not body:", "    if verdict not in VERDICTS:"),
      ("        if kind == \"PROMOTE\":", "        if kind == \"PROMOTE\" and body:"),
      ("        elif kind == \"HOLD\":", "        elif True:")],
     {}, "TestD9ABodylessPromoteIsNeverAHold"),
    ("D10", "promotion does not require owner:sana",
     [("    if OWNER_LABEL not in labels:", "    if False:")],
     {}, "TestD10TheLaneNeverPromotesAnUnroutableAlert"),
    ("B1", "~/.local/bin/claude is not a candidate",
     [('CLAUDE_CANDIDATES = ("claude", "~/.local/bin/claude", ', 'CLAUDE_CANDIDATES = ("claude", ')],
     {}, "TestB1ClaudeIsFoundUnderLaunchd"),
    ("B1", "the login shell is not interactive, so ~/.zshrc never runs",
     [('[_login_shell(), "-ilc", LOGIN_SHELL_PROBE]', '[_login_shell(), "-lc", LOGIN_SHELL_PROBE]')],
     {}, "TestB1ClaudeIsFoundUnderLaunchd"),
    ("B2", "an open or unreadable subject counts as ended",
     [('    if state.get("type") in SUBJECT_CLOSED_TYPES:', '    if True:')],
     {}, "TestB2PrepassClosesOnlyEndedSubjects"),
    ("B2", "a PR number is trusted without its URL",
     [('        if url:\n            subject["pr"], subject["repo"] = int(pr), url.group(1)',
       '        if pr:\n            subject["pr"], subject["repo"] = int(pr), "o/r"')],
     {}, "TestB2PrepassClosesOnlyEndedSubjects"),
    ("B2", "the pre-pass ignores its read bound",
     [("        if len(self.cache) >= self.max_reads or self.clock() >= self.stop_at:",
       "        if self.clock() >= self.stop_at:")],
     {}, "TestB2PrepassClosesOnlyEndedSubjects"),
    ("B2", "converge is listed as its bare prefix again",
     [('    ("converge-no-pr", "q-system/.q-system/scripts/converge.sh",\n'
       '     "converge $ISSUE: stopped, no PR after round",\n'
       '     re.compile(rf"^converge {_SUBJECT_ISSUE}: stopped, no PR after round \\d+")),',
       '    ("converge-no-pr", "q-system/.q-system/scripts/converge.sh",\n'
       '     "converge $ISSUE: stopped, no PR after round",\n'
       '     re.compile(rf"^converge {_SUBJECT_ISSUE}: ")),')],
     {}, "TestB2PrepassClosesOnlyEndedSubjects"),
    ("B2", "the converge shape matches anywhere in the message, not at its start",
     [("        m = pattern.match(msg)", "        m = pattern.search(msg)"),
      ('re.compile(rf"^converge {_SUBJECT_ISSUE}: hit \\d+-round cap")',
       're.compile(rf"converge {_SUBJECT_ISSUE}: hit \\d+-round cap")')],
     {}, "TestB2PrepassClosesOnlyEndedSubjects"),
    ("B3", "the repeats a standing ticket counted are not checked (#606 r3 blocker)",
     [("    for msg in msgs[1:]:", "    for msg in []:")],
     {}, "TestB3AStandingTicketClosesOnlyWhenEverySubjectEnded"),
    ("B3", "a standing ticket's written occurrences are not held to its counter",
     [('    if not _count_is(standing, len(msgs)):\n        return None, ""',
       '    if False:\n        return None, ""')],
     {}, "TestB3AStandingTicketClosesOnlyWhenEverySubjectEnded"),
    ("B3", "a full comment page counts as complete",
     [("    if bodies is None or len(bodies) >= COMMENTS_PAGE:", "    if bodies is None:")],
     {}, "TestB3AStandingTicketClosesOnlyWhenEverySubjectEnded"),
    ("B4", "the duplicate key drops the project",
     [('    return (project, " ".join(untag(msg).split())) if msg and project else None',
       '    return ("", " ".join(untag(msg).split())) if msg and project else None')],
     {}, "TestB4ExactDuplicatesCloseIntoTheNewest"),
    ("B4", "the oldest is kept instead of the newest",
     [("        kept = max(members, ", "        kept = min(members, ")],
     {}, "TestB4ExactDuplicatesCloseIntoTheNewest"),
    ("B4", "repeats on the older ticket are not compared to the kept message",
     [(' != _dup_key(kept)[1] for m in msgs):', ' != _dup_key(kept)[1] for m in msgs[:1]):')],
     {}, "TestB4ExactDuplicatesCloseIntoTheNewest"),
    ("B4", "a standing older ticket is not held to its counter",
     [('    if not _count_is(standing, len(msgs)):\n        return None, ""',
       '    if False:\n        return None, ""')],
     {}, "TestB4ExactDuplicatesCloseIntoTheNewest"),
    ("B4", "the kept ticket is not re-read before its duplicates close",
     [('    if not now or ((now.get("state") or {}).get("type") or "") in SUBJECT_CLOSED_TYPES:',
       '    if not now:')],
     {}, "TestB4ExactDuplicatesCloseIntoTheNewest"),
    ("B6", "a PR shape ends on its issue alone (#630 r1 major 1)",
     [('    if not subject["carries_pr"]:\n        return _issue_over(ls, subject["issue"], reads)',
       '    if True:\n        return _issue_over(ls, subject["issue"], reads)')],
     {}, "TestB6APrShapeEndsWithItsPr"),
    ("B6", "a closed unmerged PR ends the page while its issue is still open",
     [('        return f"{key} is closed unmerged and {issue}" if issue else None',
       '        return f"{key} is closed unmerged"')],
     {}, "TestB2PrepassClosesOnlyEndedSubjects"),
    ("B7", "the pass never saves where it stopped (#630 r1 major 2)",
     [('        write_cursor(last_examined if tally["unchecked"] else None)', '        pass')],
     {}, "TestB7TheReadBoundResumesWhereItStopped"),
    ("B7", "the cursor moves past an alert skipped before it",
     [('        if bucket != "unchecked" and not tally["unchecked"]:',
       '        if bucket != "unchecked":')],
     {}, "TestB7TheReadBoundResumesWhereItStopped"),
    ("B5", "--prepass-only still runs the model batch",
     [("    batch = [] if prepass_only else pool[:max(limit, 0)]",
       "    batch = pool[:max(limit, 0)]")],
     {}, "TestB5PrepassOnlyCallsNoModel"),
    # ASK-4014: the hold's exit.
    ("H1", "a held alert re-enters by age, not on an event",
     [("    if repeats or counted:", "    if True:")],
     {}, "TestH1AHeldAlertReentersOnlyOnAnEvent"),
    ("H2", "the baseline is the FIRST hold note, so a re-held alert loops",
     [("    baseline = notes[-1][0]", "    baseline = notes[0][0]")],
     {}, "TestH2AReheldAlertDoesNotLoop"),
    ("H3", "held alerts skip the pre-pass, so an ended subject never closes them",
     [("run_prepass(ls, sorted(pool + held, key=by_age), apply, pr_state)",
       "run_prepass(ls, sorted(pool, key=by_age), apply, pr_state)")],
     {}, "TestH3AHeldAlertWhoseSubjectEndedIsClosed"),
    ("H4", "re-entry ignores its note's result and removes the label anyway",
     [('        raise RuntimeError(f"{ident}: re-entry note did not post; the hold stays")',
       '        pass')],
     {}, "TestH4AReentryNeverRemovesTheLabelWithoutItsNote"),
    ("H5", "the hold note still asks for a hand edit",
     [('"nightly lane re-tests this hold every pass: it returns the alert to the "',
       '"Remove the label to return it. nightly lane: it returns the alert to the "')],
     {}, "TestH5TheHoldNoteNamesItsConsumer"),
]


def run_class(module: Path, test_class: str, env_extra: dict, empty_dir: str) -> int:
    env = {**os.environ, "KIPI_ALERT_TRIAGE_UNDER_TEST": str(module)}
    env.update({k: (empty_dir if v == "<empty>" else v) for k, v in env_extra.items()})
    res = subprocess.run([sys.executable, "-m", "pytest", str(SUITE), "-q",
                          "-p", "no:cacheprovider", "-k", test_class],
                         capture_output=True, text=True, env=env)
    return res.returncode


def build_mutant(shipped: str, edits: list) -> str | None:
    """The shipped text with every edit applied, or None if any edit misses."""
    out = shipped
    for old, new in edits:
        if out.count(old) != 1:
            return None
        out = out.replace(old, new)
    return out


def main() -> int:
    shipped = SCRIPT.read_text(encoding="utf-8")
    bad = 0
    with tempfile.TemporaryDirectory(prefix="alert-triage-mutants-") as tmp:
        empty = Path(tmp) / "no-plists"
        empty.mkdir()
        for n, (defect, what, edits, env, test_class) in enumerate(MUTANTS):
            if run_class(SCRIPT, test_class, {}, str(empty)) != 0:
                print(f"BASELINE RED  {defect} {test_class}: fix the suite first")
                bad += 1
                continue
            text = build_mutant(shipped, edits)
            if text is None:
                print(f"NOT APPLIED   {defect} {what}: the reverted text moved")
                bad += 1
                continue
            module = Path(tmp) / f"mutant_{n}.py"
            module.write_text(text, encoding="utf-8")
            rc = run_class(module, test_class, env, str(empty))
            verdict = "KILLED  (RED)" if rc != 0 else "SURVIVED"
            bad += rc == 0
            print(f"{verdict:13} {defect:3} {what}  [{test_class}]")
    print(f"{len(MUTANTS) - bad}/{len(MUTANTS)} mutants killed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
