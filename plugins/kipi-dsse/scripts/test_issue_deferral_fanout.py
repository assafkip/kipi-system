"""ASK-429 reproducer: the ISSUE-path deferral fan-out must carry the WHOLE
finding, not a prefix of it.

Scope note, read this before trusting the filename. The four base cases of the
fan-out contract -- a defer opens an item, a reject opens nothing, leaving
`deferred` resolves the item, a second defer is idempotent -- live in
`plugins/kipi-dsse/tests/test_deferred_spillover_dsse.py`, and the Linear
filing + minor-tier refusal live in
`plugins/kipi-dsse/tests/test_deferred_spillover_files_linear.py`. This file
holds the two the DoR of ASK-429 named and neither sibling covered: whole-body
(no truncation) and severity carry-over.

The scar. The fan-out shipped on `sana/scs-validated-event-fold` @ 9feb831e
with an explicit no-truncation comment -- "WHOLE body, never a prefix
(sp-9f11cf69): a 120-char cap on the PRD side made every defer-* row end
mid-sentence, and nobody can triage what they cannot read." That branch never
merged. The version that reached main re-introduced exactly that cap
(`[:120]` on the body, `[:160]` on the rationale), so a deferred finding whose
body runs past 120 characters loses its tail into a row nobody can act on --
the silent-drop class `.claude/rules/no-orphan-findings.md` exists to forbid,
one layer in from where it was fixed.

Observed RED on main (9e4851d6) before the fix: the whole-body cases fail with
the description ending mid-sentence at 120 characters. Severity carry-over was
already green and is pinned here so a mutant that drops it is killed.

Driven through the real CLI, not the function, because a silently-disabled
fan-out is invisible at the function boundary.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent
ISSUE_FINDINGS = SCRIPTS / "issue_findings.py"
ISSUE_ID = "ask429-fanout"
FINDING_ID = "finding-8"

# Longer than the 120-char body cap and the 160-char rationale cap, and the
# tail is what a triager needs: the file and the condition, at the end.
LONG_BODY = (
    "the validated-event fold writes the accepted set before the gate has "
    "re-read the ledger, so a disposition recorded in the same second as a "
    "concurrent append is read back as pending and the fold runs twice, "
    "double-counting every accepted finding in "
    "plugins/prd-os/scripts/findings_writer.py::_fold_validated"
)
LONG_RATIONALE = (
    "deferred because the fix needs the single-writer chokepoint from "
    "sp-5642a835 to land first; re-dispositioning this before that merges "
    "would re-open the torn-write window the standing gate was switched off "
    "for in August, so the order is chokepoint, then this, then the gate"
)


def _run(repo: Path, *args: str) -> subprocess.CompletedProcess:
    # issue_findings resolves its repo from CLAUDE_PROJECT_DIR / cwd walk,
    # not a flag -- drive it the way production does.
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(repo))
    return subprocess.run(
        [sys.executable, str(ISSUE_FINDINGS), *args],
        capture_output=True, text=True, env=env, cwd=str(repo),
    )


def _ledger(repo: Path) -> dict:
    path = repo / ".prd-os" / "spillover.jsonl"
    items: dict = {}
    if not path.exists():
        return items
    for raw in path.read_text().splitlines():
        if raw.strip():
            rec = json.loads(raw)
            if isinstance(rec, dict) and rec.get("id"):
                items[rec["id"]] = rec  # last-write-wins, same as readers
    return items


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """Field set taken from the sibling reproducer's fixture, which was taken
    from a producer-written record. Inventing one cost two red runs that were
    the test rather than the defect (9feb831e commit body)."""
    r = tmp_path / "repo"
    (r / "issues" / "findings").mkdir(parents=True)
    (r / ".git").mkdir()
    rec = {
        "id": FINDING_ID, "issue_id": ISSUE_ID, "source": "codex-adversarial",
        "severity": "major", "disposition": "pending",
        "body": LONG_BODY,
        "affected_path": "plugins/prd-os/scripts/findings_writer.py",
        "out_of_scope": False,
        "created_at": "2026-08-24T00:00:00Z",
    }
    (r / "issues" / "findings" / f"{ISSUE_ID}-findings.jsonl").write_text(
        json.dumps(rec) + "\n")
    return r


def _defer(repo: Path, rationale: str = LONG_RATIONALE) -> subprocess.CompletedProcess:
    return _run(repo, "set-disposition", ISSUE_ID, FINDING_ID, "deferred",
                "--rationale", rationale)


def _row(repo: Path) -> dict:
    items = _ledger(repo)
    sid = f"defer-{ISSUE_ID}-{FINDING_ID}"
    assert sid in items, f"no fan-out row for {sid}; ledger held {sorted(items)}"
    return items[sid]


def test_the_whole_body_reaches_the_row_not_a_prefix(repo):
    out = _defer(repo)
    assert out.returncode == 0, out.stderr
    description = _row(repo)["description"]
    assert LONG_BODY in description, (
        "the body was truncated, so the row ends mid-sentence and the file and "
        "condition a triager needs are gone -- "
        f"description was {description!r}")


def test_the_whole_rationale_reaches_the_row_not_a_prefix(repo):
    out = _defer(repo)
    assert out.returncode == 0, out.stderr
    description = _row(repo)["description"]
    assert LONG_RATIONALE in description, (
        "the rationale was truncated; the ordering constraint that explains "
        "why this is deferred is the part that was cut -- "
        f"description was {description!r}")


def test_severity_carries_over_so_the_gate_sees_the_real_tier(repo):
    out = _defer(repo)
    assert out.returncode == 0, out.stderr
    assert _row(repo)["severity"] == "major", (
        "severity did not carry over; a major defect silently lands in the "
        "standing gate's non-blocking bucket")


def test_a_short_body_is_unchanged_by_the_no_truncation_fix(repo):
    """Control: the fix must not start padding or re-wrapping a body that was
    already whole, which is what a naive `ljust`/format change would do."""
    short = "exporter drops non-ascii slugs on the floor"
    path = repo / "issues" / "findings" / f"{ISSUE_ID}-findings.jsonl"
    rec = json.loads(path.read_text().splitlines()[0])
    rec["body"] = short
    path.write_text(json.dumps(rec) + "\n")

    out = _defer(repo, rationale="later")
    assert out.returncode == 0, out.stderr
    description = _row(repo)["description"]
    assert description == (
        f"deferred finding {FINDING_ID}: {short} | rationale: later")
