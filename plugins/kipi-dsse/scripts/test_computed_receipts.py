"""A receipt is written ONLY by the code that computed it.

The class, named by the founder 2026-08-05 after `mark verified` was shown to
succeed with zero checks run: **code that RECORDS a claim it never COMPUTED.**
Three instances lived in this repo while the system's own core rule says
enforcement requires executable code, never prose.

The rule these tests pin:

    There is no standalone "mark it done" verb. Whoever does the work writes
    the receipt, and the receipt carries the evidence that the work happened.

  verified          <- `verify` RUNS required_checks and records rc per command
  findings_triaged  <- `triage` COMPUTES pending==0 from the findings ledger
  reviewed          <- `complete-review` writes it AFTER a review returns a verdict
                       (`record-review` only claims the slot; the review has not run yet)

The counter-examples that prove this was always achievable, all pre-existing:
`prd_runner.py gates run` subprocesses each bypass_check and reads the return
code; the judgment compiler's evidence gate resolves refs against real records;
this file's own scope check subprocesses git.

Fixtures come from producers: the issue spec under test is rendered by
`prd_split.py` from a real PRD, never hand-written.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

DSSE = Path(__file__).resolve().parent
PRDOS = DSSE.parents[1] / "prd-os/scripts"  # plugins/prd-os/scripts


def _run(repo: Path, script: Path, *args: str, env_extra=None, stdin=None):
    env = dict(os.environ)
    for leak in ("CLAUDE_PROJECT_DIR", "KIPI_HOME", "QROOT"):
        env.pop(leak, None)
    # prepend, never setdefault: under verify contract 2 the observer is already on
    # PYTHONPATH, and setdefault then dropped PRDOS ("No module named 'prd_runner'", ASK-1810)
    env["PYTHONPATH"] = os.pathsep.join(p for p in (str(PRDOS), env.get("PYTHONPATH")) if p)
    if env_extra:
        env.update(env_extra)
    return subprocess.run([sys.executable, str(script), *args], input=stdin,
                          cwd=repo, capture_output=True, text=True, env=env)


def _issue(repo: Path, *args, **kw):
    return _run(repo, DSSE / "issue_runner.py", *args, **kw)


@pytest.fixture()
def loaded_issue(tmp_path: Path) -> Path:
    """A virgin repo with one approved PRD split into one in-progress issue.

    The required_check is chosen to PASS so the honest path is exercised; the
    failing-check case gets its own repo inside its test.
    """
    return _make_repo(tmp_path, check="python3 -c \"print('ok')\"")


def _make_repo(tmp_path: Path, check: str) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    for cmd in (["init", "-q"], ["config", "user.email", "t@t.co"],
                ["config", "user.name", "t"]):
        subprocess.run(["git", *cmd], cwd=repo, capture_output=True)
    (repo / "README.md").write_text("# t\n")
    subprocess.run(["git", "add", "-A"], cwd=repo, capture_output=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=repo, capture_output=True)

    assert _run(repo, PRDOS / "prd_os_init.py").returncode == 0
    created = _run(repo, PRDOS / "prd_runner.py", "new", "probe", "--title", "T")
    assert created.returncode == 0, f"prd new failed: {created.stderr}"
    prd_id = json.loads(created.stdout)["created"]
    spec = repo / ".prd-os/prds" / f"{prd_id}.md"

    manifest = json.dumps([{
        "id": "probe-1", "title": "Probe", "allowed_files": ["README.md"],
        "required_checks": [check], "acceptance": "a",
        "finding_id": "finding-1",
        "bypass_check": "python3 -c \"print('no bypass')\"",
    }], indent=2)
    body = spec.read_text()
    marker = "\n## Issues"
    at = body.index(marker) + len(marker)
    spec.write_text(body[:at] + "\n\n```json\n" + manifest + "\n```\n" + body[at:])

    assert _run(repo, PRDOS / "prd_runner.py", "advance", "draft").returncode == 0
    # Through _run, which strips CLAUDE_PROJECT_DIR. A bare subprocess.run here inherited it,
    # so under `issue_runner.py verify` (which always runs with it set) this child wrote to the
    # REAL repo's .prd-os and every fixture below failed: 44 pass unset, 31 errors set (ASK-1810).
    add = _run(repo, PRDOS / "findings_writer.py", "add", prd_id, "--source", "claude-review",
               stdin='[{"severity":"major","body":"probe"}]')
    assert add.returncode == 0, add.stderr
    assert _run(repo, PRDOS / "findings_writer.py", "set-disposition", prd_id,
                "finding-1", "accepted", "--reason-code", "valid-fix-now",
                "--actor", "t").returncode == 0
    assert _run(repo, PRDOS / "prd_runner.py", "advance", "in-review").returncode == 0
    assert _run(repo, PRDOS / "prd_runner.py", "advance", "approved").returncode == 0
    assert _run(repo, PRDOS / "prd_split.py").returncode == 0
    assert _run(repo, PRDOS / "prd_runner.py", "clear").returncode == 0
    assert _issue(repo, "load", "probe-1").returncode == 0
    assert _issue(repo, "approve").returncode == 0
    return repo


def _receipts(repo: Path) -> dict:
    return json.loads(_issue(repo, "status").stdout).get("receipts", {})


def _check_off_deliverables(repo: Path) -> None:
    """Tick the spec's deliverable boxes.

    `close` enforces a deliverables lock: the count snapshotted at approve must
    match the boxes checked under `## Deliverables`. That is a real gate, and a
    fixture that skips it makes an honest close look refused -- which is how
    this helper was found.
    """
    spec = repo / ".prd-os/issues/probe-1.md"
    spec.write_text(spec.read_text().replace("- [ ]", "- [x]"))


# ---------------------------------------------------------------------------
# The rule: no standalone mark verb
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("receipt", ["verified", "reviewed", "findings_triaged"])
def test_mark_refuses_every_receipt_field(loaded_issue: Path, receipt: str):
    """Proven 2026-08-05 against the shipped runner: all three stamped with
    zero work done, exit 0 each. A receipt that can be asserted is not a
    receipt."""
    proc = _issue(loaded_issue, "mark", receipt)
    assert proc.returncode != 0, (
        f"`mark {receipt}` still writes a receipt on the caller's word"
    )
    assert not _receipts(loaded_issue).get(receipt), "receipt was written anyway"


@pytest.mark.parametrize("receipt,verb", [
    ("verified", "verify"),
    ("findings_triaged", "triage"),
    ("reviewed", "complete-review"),
])
def test_mark_names_the_verb_that_computes_it(loaded_issue: Path, receipt, verb):
    """A refusal that does not teach the replacement gets routed around."""
    proc = _issue(loaded_issue, "mark", receipt)
    assert verb in (proc.stderr + proc.stdout), (
        f"refusal for {receipt} does not name `{verb}`: {proc.stderr!r}"
    )


# ---------------------------------------------------------------------------
# verified <- the checks actually run
# ---------------------------------------------------------------------------

def test_verify_runs_the_checks_and_records_the_evidence(loaded_issue: Path):
    proc = _issue(loaded_issue, "verify")
    assert proc.returncode == 0, proc.stderr
    state = json.loads(_issue(loaded_issue, "status").stdout)
    assert state["receipts"]["verified"], "verify did not write the receipt"
    ev = state.get("verified_evidence")
    assert ev, "no evidence recorded; the receipt is still an assertion"
    assert len(ev) == 1
    assert ev[0]["returncode"] == 0
    assert ev[0]["command"]
    assert ev[0].get("output_sha256"), "no output hash; the run is unreproducible"


def test_verify_refuses_and_writes_nothing_when_a_check_fails(tmp_path: Path):
    repo = _make_repo(tmp_path, check="python3 -c \"import sys; sys.exit(3)\"")
    proc = _issue(repo, "verify")
    assert proc.returncode != 0, "verify passed while its required_check exited 3"
    assert not _receipts(repo).get("verified"), (
        "verify wrote the receipt for a failing check"
    )


def test_verify_records_the_failing_returncode_not_just_a_refusal(tmp_path: Path):
    """The evidence must survive the failure, or a red run teaches nothing."""
    repo = _make_repo(tmp_path, check="python3 -c \"import sys; sys.exit(3)\"")
    _issue(repo, "verify")
    ev = json.loads(_issue(repo, "status").stdout).get("verified_evidence") or []
    assert ev and ev[0]["returncode"] == 3, f"failing rc not recorded: {ev}"


# ---------------------------------------------------------------------------
# findings_triaged <- computed from the ledger
# ---------------------------------------------------------------------------

def _add_pending_finding(repo: Path) -> Path:
    """Put one pending in-scope finding in the ISSUE's findings ledger.

    The path is DERIVED from the runner, not guessed: when config sets
    `findings_dir`, `Paths` appends an `issue/` subdir, so the ledger is
    `.prd-os/findings/issue/`. An earlier draft hardcoded a guess one directory
    up (and had a `or next(glob("*.jsonl"))` fallback that silently picked the
    PRD's findings file instead), so the test passed while "a pending finding"
    sat somewhere nobody read. No fallback: a wrong path now fails loudly.
    """
    sys.path.insert(0, str(DSSE))
    try:
        import issue_runner
        target = issue_runner.Paths(repo).findings_dir / "probe-1-findings.jsonl"
    finally:
        sys.path.pop(0)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps({
        "id": "finding-99", "severity": "major", "body": "still pending",
        "disposition": "pending", "source": "claude-review",
    }) + "\n")
    return target


def test_gate_refuses_while_an_in_scope_finding_is_pending(loaded_issue: Path):
    """`cmd_gate`'s pending branch had NO coverage until this test.

    Found by accident: a mutation aimed at `cmd_triage` hit `cmd_gate`'s
    identical `if pending or bad:` first (replace with count=1) and survived
    all 58 kipi-dsse tests. The stop gate could stop refusing on pending
    findings and nothing would notice.

    All three receipts are earned FIRST so the refusal can only come from the
    pending branch -- otherwise the missing-receipts branch would refuse and
    this test would pass without ever reaching the line it exists to cover.
    """
    assert _issue(loaded_issue, "verify").returncode == 0
    assert _issue(loaded_issue, "triage").returncode == 0
    assert _issue(loaded_issue, "record-review", "standard").returncode == 0
    assert _issue(loaded_issue, "complete-review", "standard",
                  "--verdict", "approve",
                  "--evidence-file", _review_artifact(loaded_issue, "standard")).returncode == 0
    assert _issue(loaded_issue, "record-review", "adversarial").returncode == 0
    assert _issue(loaded_issue, "complete-review", "adversarial",
                  "--verdict", "approve",
                  "--evidence-file", _review_artifact(loaded_issue, "adversarial")).returncode == 0
    assert _issue(loaded_issue, "gate").returncode == 0, "precondition: gate green"

    _add_pending_finding(loaded_issue)

    proc = _issue(loaded_issue, "gate")
    assert proc.returncode != 0, (
        "stop gate allowed the session to end with an in-scope finding pending"
    )
    assert "pending" in (proc.stderr + proc.stdout).lower(), (
        f"gate refused but did not name the pending findings: {proc.stderr!r}"
    )


def test_triage_refuses_while_an_in_scope_finding_is_pending(loaded_issue: Path):
    """`_count_in_scope_pending` already existed and was used as a close-time
    gate while the receipt stayed hand-stamped. Same computation, now the
    writer."""
    _add_pending_finding(loaded_issue)

    proc = _issue(loaded_issue, "triage")
    assert proc.returncode != 0, "triage wrote the receipt with a pending finding"
    assert not _receipts(loaded_issue).get("findings_triaged")


def test_triage_writes_the_receipt_when_nothing_is_pending(loaded_issue: Path):
    proc = _issue(loaded_issue, "triage")
    assert proc.returncode == 0, proc.stderr
    assert _receipts(loaded_issue)["findings_triaged"]


# ---------------------------------------------------------------------------
# reviewed <- written by the verb that records the review
# ---------------------------------------------------------------------------

def test_record_review_claims_the_slot_without_writing_the_receipt(loaded_issue: Path):
    """Claiming a slot is not completing a review.

    Codex found the inverse shipped (PR #110 round 2, with a reproducer):
    `record-review` wrote `reviewed` while /issue-review calls it BEFORE the
    reviewer runs. An interrupted review then left a valid-looking receipt and
    `close` accepted it -- the exact defect this module exists to prevent,
    reintroduced by its own fix.
    """
    assert not _receipts(loaded_issue).get("reviewed")
    proc = _issue(loaded_issue, "record-review", "standard")
    assert proc.returncode == 0, proc.stderr
    assert not _receipts(loaded_issue).get("reviewed"), (
        "claiming a review slot wrote the receipt; the reviewer has not run yet"
    )


def test_one_completed_kind_does_not_earn_the_reviewed_receipt(loaded_issue: Path):
    """/issue-review requires TWO kinds, so one completion is half a review.

    Codex round 3, with a reproducer: writing the receipt on the first
    completion let `close` report reviewed work while the adversarial pass had
    never run. An interrupted adversarial review left a green receipt.
    """
    assert _issue(loaded_issue, "record-review", "standard").returncode == 0
    proc = _issue(loaded_issue, "complete-review", "standard",
                  "--verdict", "REQUEST CHANGES",
                  "--evidence-file", _review_artifact(loaded_issue, "standard"))
    assert proc.returncode == 0, proc.stderr
    assert not _receipts(loaded_issue).get("reviewed"), (
        "one completed review kind earned the receipt; adversarial never ran"
    )
    assert "adversarial" in proc.stdout, "did not name the kind still awaited"


def test_completing_every_kind_writes_the_receipt(loaded_issue: Path):
    """The negative half: without this the fix could pass by never writing."""
    for kind in ("standard", "adversarial"):
        assert _issue(loaded_issue, "record-review", kind).returncode == 0
        assert _issue(loaded_issue, "complete-review", kind,
                      "--verdict", "approve",
                      "--evidence-file", _review_artifact(loaded_issue, kind)).returncode == 0
    assert _receipts(loaded_issue)["reviewed"], (
        "every review kind completed and the receipt was still withheld"
    )


def test_complete_review_refuses_an_empty_verdict(loaded_issue: Path):
    assert _issue(loaded_issue, "record-review", "standard").returncode == 0
    proc = _issue(loaded_issue, "complete-review", "standard",
                  "--verdict", "   ",
                  "--evidence-file", _review_artifact(loaded_issue, "standard"))
    assert proc.returncode != 0, "accepted a blank verdict as a completed review"


def test_complete_review_refuses_when_no_slot_was_claimed(loaded_issue: Path):
    """A completion cannot precede the round it belongs to."""
    proc = _issue(loaded_issue, "complete-review", "standard",
                  "--verdict", "approve",
                  "--evidence-file", _review_artifact(loaded_issue, "standard"))
    assert proc.returncode != 0, "completed a review round that was never claimed"
    assert not _receipts(loaded_issue).get("reviewed")


# ---------------------------------------------------------------------------
# Env bypasses must be counted, not silent
# ---------------------------------------------------------------------------

def test_gate_off_is_recorded_not_silent(loaded_issue: Path):
    """`ISSUE_GATE_OFF=1` is agent-settable, which breaks the fleet's own
    "an agent cannot set it for itself" principle. Making it un-settable is not
    possible from inside the process, so the fallback is the linear-bypass
    pattern: every use leaves a countable row."""
    proc = _issue(loaded_issue, "gate", env_extra={"ISSUE_GATE_OFF": "1"})
    assert proc.returncode == 0
    ledger = loaded_issue / ".prd-os/gate-bypasses.jsonl"
    assert ledger.is_file(), "gate bypass left no trace"
    rows = [json.loads(l) for l in ledger.read_text().splitlines() if l.strip()]
    assert rows and rows[-1]["env"] == "ISSUE_GATE_OFF"
    assert rows[-1].get("issue_id") == "probe-1"


def test_gate_without_the_override_writes_no_bypass_row(loaded_issue: Path):
    """Negative-fire: the ledger must count real bypasses only."""
    _issue(loaded_issue, "gate")
    assert not (loaded_issue / ".prd-os/gate-bypasses.jsonl").exists()


# ---------------------------------------------------------------------------
# A receipt must be bound to the evidence that produced it
# ---------------------------------------------------------------------------
#
# The computed-receipt work made the WRITE PATH honest: `mark` refuses, and
# verify/triage/record-review each compute before they record. The STORE stayed
# plain mutable JSON. Proven 2026-08-05 by hand-writing
# `.claude/state/active-issue.json` -- receipts.verified set to a timestamp,
# read straight back through `status`, issue closeable.
#
# issue_runner already knew: _workflow_control_plane_paths excludes the state
# file from agent-editable paths precisely because it "would allow synthetic
# receipts". But that only blocks the Edit/Write TOOLS -- the scope hook's
# matcher is Edit|Write|NotebookEdit, so a Bash heredoc writes it unimpeded.
#
# The binding uses the evidence `verify` already records (command + returncode
# + output_sha256). A receipt whose evidence does not hash to its seal is not a
# receipt.

class TestReceiptEvidenceBinding:
    def test_close_refuses_a_hand_written_verified_receipt(self, loaded_issue):
        _issue(loaded_issue, "triage")
        _issue(loaded_issue, "record-review", "standard")
        _issue(loaded_issue, "complete-review", "standard",
                  "--verdict", "approve",
                  "--evidence-file", _review_artifact(loaded_issue, "standard"))
        _issue(loaded_issue, "record-review", "adversarial")
        _issue(loaded_issue, "complete-review", "adversarial",
                  "--verdict", "approve",
                  "--evidence-file", _review_artifact(loaded_issue, "adversarial"))
        _check_off_deliverables(loaded_issue)
        state_path = loaded_issue / ".claude/state/active-issue.json"
        d = json.loads(state_path.read_text())
        d["receipts"]["verified"] = "2026-01-01T00:00:00Z"   # never ran a check
        state_path.write_text(json.dumps(d))

        proc = _issue(loaded_issue, "close")
        assert proc.returncode != 0, (
            "closed on a receipt that was typed into the state file"
        )
        assert "evidence" in (proc.stderr + proc.stdout).lower()

    def test_close_refuses_when_the_evidence_is_edited_after_the_fact(self, loaded_issue):
        """The seal must cover the evidence CONTENT, not merely its presence."""
        assert _issue(loaded_issue, "verify").returncode == 0
        _issue(loaded_issue, "triage")
        _issue(loaded_issue, "record-review", "standard")
        _issue(loaded_issue, "complete-review", "standard",
                  "--verdict", "approve",
                  "--evidence-file", _review_artifact(loaded_issue, "standard"))
        _issue(loaded_issue, "record-review", "adversarial")
        _issue(loaded_issue, "complete-review", "adversarial",
                  "--verdict", "approve",
                  "--evidence-file", _review_artifact(loaded_issue, "adversarial"))
        _check_off_deliverables(loaded_issue)
        state_path = loaded_issue / ".claude/state/active-issue.json"
        d = json.loads(state_path.read_text())
        d["verified_evidence"][0]["returncode"] = 0
        d["verified_evidence"][0]["command"] = "echo pretend-this-ran"
        state_path.write_text(json.dumps(d))

        assert _issue(loaded_issue, "close").returncode != 0

    def test_an_honestly_earned_receipt_still_closes(self, loaded_issue):
        """Negative-fire. Without this, refusing every close satisfies both
        assertions above and breaks the workflow for everyone."""
        assert _issue(loaded_issue, "verify").returncode == 0
        assert _issue(loaded_issue, "triage").returncode == 0
        assert _issue(loaded_issue, "record-review", "standard").returncode == 0
        assert _issue(loaded_issue, "complete-review", "standard",
                  "--verdict", "approve",
                  "--evidence-file", _review_artifact(loaded_issue, "standard")).returncode == 0
        assert _issue(loaded_issue, "record-review", "adversarial").returncode == 0
        assert _issue(loaded_issue, "complete-review", "adversarial",
                  "--verdict", "approve",
                  "--evidence-file", _review_artifact(loaded_issue, "adversarial")).returncode == 0
        _check_off_deliverables(loaded_issue)
        proc = _issue(loaded_issue, "close")
        assert proc.returncode == 0, (
            f"honest close refused rc={proc.returncode}\n"
            f"STDOUT: {proc.stdout}\nSTDERR: {proc.stderr}")

    def test_editing_only_the_output_hash_is_caught(self, loaded_issue):
        """Mutation found this gap: the evidence-edit test above changed
        `command` and `returncode`, so a seal covering only those two would
        have passed it. The output hash is what ties the receipt to what the
        check actually PRINTED."""
        assert _issue(loaded_issue, "verify").returncode == 0
        _issue(loaded_issue, "triage")
        _issue(loaded_issue, "record-review", "standard")
        _issue(loaded_issue, "complete-review", "standard",
                  "--verdict", "approve",
                  "--evidence-file", _review_artifact(loaded_issue, "standard"))
        _issue(loaded_issue, "record-review", "adversarial")
        _issue(loaded_issue, "complete-review", "adversarial",
                  "--verdict", "approve",
                  "--evidence-file", _review_artifact(loaded_issue, "adversarial"))
        _check_off_deliverables(loaded_issue)
        sp = loaded_issue / ".claude/state/active-issue.json"
        d = json.loads(sp.read_text())
        d["verified_evidence"][0]["output_sha256"] = "0" * 64
        sp.write_text(json.dumps(d))
        assert _issue(loaded_issue, "close").returncode != 0

    def test_a_seal_cannot_be_lifted_from_another_issue(self, loaded_issue):
        """Mutation found this too. Without the issue id in the payload, a seal
        earned on issue A validates identical evidence on issue B -- and
        `required_checks` are often identical across issues in one PRD, which
        is exactly when it would matter."""
        assert _issue(loaded_issue, "verify").returncode == 0
        sp = loaded_issue / ".claude/state/active-issue.json"
        d = json.loads(sp.read_text())
        seal, evidence = d["verified_seal"], d["verified_evidence"]

        sys.path.insert(0, str(DSSE))
        try:
            import issue_runner
            other = issue_runner._evidence_seal("some-other-issue", evidence)
        finally:
            sys.path.pop(0)
        assert other != seal, (
            "identical evidence seals identically across issues; a seal earned "
            "on one issue would validate another"
        )


# ---------------------------------------------------------------------------
# The shipped command markdown IS the production caller.
# ---------------------------------------------------------------------------


class TestCommandFilesMatchTheCLI:
    """The suite can be green while the shipped workflow is broken.

    Found in review of PR #110 (ASK-402). Making `mark` refuse was correct, and
    every test above was migrated to the computing verbs -- so the suite went
    green. But `commands/*.md` is what an agent actually executes, and all three
    lifecycle commands still said `mark`. `/issue-verify` and `/issue-closeout`
    had NO path to their receipt at all: neither called `verify` or `triage`.

    Tests that call the CLI directly can never see this. Nothing read the
    command files, so the contract change was proven in Python and shipped
    broken in markdown. This class is the missing reader.
    """

    COMMANDS = sorted((DSSE.parent / "commands").glob("*.md"))
    # An INVOCATION, not a mention: prose explaining that `mark verified`
    # refuses is correct and must stay legal. Only `issue_runner.py mark`
    # is a call.
    INVOKES_MARK = re.compile(r'issue_runner\.py"?\s+mark\b')

    def test_the_command_directory_was_actually_found(self):
        """Guard the guard: a bad glob makes every test below vacuously pass."""
        assert self.COMMANDS, f"no command files under {DSSE.parent / 'commands'}"
        names = {p.name for p in self.COMMANDS}
        assert {"issue-verify.md", "issue-review.md", "issue-closeout.md"} <= names

    @pytest.mark.parametrize("path", COMMANDS, ids=lambda p: p.name)
    def test_command_files_do_not_call_refused_verbs(self, path):
        offenders = [
            f"{path.name}:{n}: {line.strip()}"
            for n, line in enumerate(path.read_text().splitlines(), 1)
            if self.INVOKES_MARK.search(line)
        ]
        assert not offenders, (
            "command markdown invokes `mark`, which exits 2 by design:\n  "
            + "\n  ".join(offenders)
        )

    @pytest.mark.parametrize("name,verb", [
        ("issue-verify.md", "verify"),
        ("issue-closeout.md", "triage"),
        ("issue-review.md", "complete-review"),
    ])
    def test_each_command_calls_the_verb_that_writes_its_receipt(self, name, verb):
        """Removing the broken call is not enough; the receipt must still be
        reachable. Without this, deleting `mark findings_triaged` would leave
        `/issue-closeout` unable to ever close an issue."""
        text = (DSSE.parent / "commands" / name).read_text()
        assert re.search(rf'issue_runner\.py"?\s+{re.escape(verb)}\b', text), (
            f"{name} never calls `{verb}`, so its receipt cannot be produced"
        )

    def test_every_refused_receipt_field_has_a_computing_verb(self):
        """Derived from the code, not restated: if a field is added to
        RECEIPT_FIELDS without a computing verb, the refusal message would
        KeyError instead of teaching."""
        sys.path.insert(0, str(DSSE))
        try:
            import issue_runner
            missing = [f for f in issue_runner.RECEIPT_FIELDS
                       if f not in issue_runner.COMPUTING_VERB]
        finally:
            sys.path.pop(0)
        assert not missing, f"receipt fields with no computing verb: {missing}"

def _review_artifact(repo, kind: str = "standard") -> str:
    """A stand-in for the reviewer's own output.

    Fixtures come from producers, and the producer here is "whatever the
    reviewer printed" -- an opaque blob. What the runner asserts about it is
    only that it exists, is non-empty, and hashes stably, so a representative
    blob is the honest fixture rather than a fabricated verdict schema.
    """
    d = Path(repo) / ".prd-os/reviews"
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"{kind}.md"
    f.write_text(f"# {kind} review\nVERDICT: APPROVE\nno findings\n")
    return str(f)



def test_amend_clears_review_completions_not_only_the_receipt(loaded_issue: Path):
    """Codex round 4, with a repro. Clearing `reviewed` while leaving the
    per-kind completions in place is not a reset: the next single
    `complete-review` sees the OTHER kind still marked complete from the
    pre-amend scope and re-earns a two-review receipt for one review."""
    for kind in ("standard", "adversarial"):
        assert _issue(loaded_issue, "record-review", kind).returncode == 0
        if kind == "standard":
            # A second standard round is earned only by a recorded blocker or major
            # (ASK-6627), and the amend below re-runs the standard pass on an L issue.
            added = _run(loaded_issue, DSSE / "issue_findings.py", "add", "probe-1",
                         "--source", "codex-review",
                         stdin=json.dumps([{"severity": "major", "body": "a real defect",
                                            "affected_path": "README.md:1"}]))
            assert added.returncode == 0, added.stderr
        assert _issue(loaded_issue, "complete-review", kind,
                      "--verdict", "approve",
                      "--evidence-file", _review_artifact(loaded_issue, kind)).returncode == 0
    assert _receipts(loaded_issue)["reviewed"], "precondition: receipt earned"

    spec = loaded_issue / ".prd-os/issues/probe-1.md"
    spec.write_text(spec.read_text().replace(
        'allowed_files:\n  - README.md', 'allowed_files:\n  - README.md\n  - extra.md'))
    assert _issue(loaded_issue, "amend", "--reason", "scope changed").returncode == 0
    assert not _receipts(loaded_issue).get("reviewed"), "amend left the receipt"

    assert _issue(loaded_issue, "record-review", "standard").returncode == 0
    proc = _issue(loaded_issue, "complete-review", "standard",
                  "--verdict", "ok",
                  "--evidence-file", _review_artifact(loaded_issue, "standard"))
    assert proc.returncode == 0, proc.stderr
    assert not _receipts(loaded_issue).get("reviewed"), (
        "one review after an amend re-earned the receipt; the adversarial pass "
        "never ran against the amended scope"
    )


class TestReviewedIsSealedToTheReviewerArtifact:
    """`reviewed` was the last receipt taking the caller's word for it.

    Codex round 6, with a repro: `complete-review --verdict APPROVE` minted a
    valid receipt from a typed string and `close` accepted it. `verified` had
    already solved this exact problem -- run the work, hash what it emitted,
    seal it to the issue, re-check the seal at close. This is that, for reviews.

    The boundary is stated in `_review_seal` and is NOT "a reviewer provably
    ran": this command shares a trust boundary with the agent invoking it.
    What it buys is that an interrupted review, a partial workflow, or a
    summary-from-memory yield NO receipt instead of a green one.
    """

    def test_a_typed_verdict_with_no_artifact_is_refused(self, loaded_issue):
        """The exact round-6 reproducer."""
        assert _issue(loaded_issue, "record-review", "standard").returncode == 0
        proc = _issue(loaded_issue, "complete-review", "standard",
                      "--verdict", "APPROVE",
                      "--evidence-file", "does/not/exist.md")
        assert proc.returncode != 0, "a fabricated verdict minted a receipt"
        assert not _receipts(loaded_issue).get("reviewed")
        # A CLEAN refusal, not a crash. Deleting the is_file() guard makes
        # read_bytes raise, which is also non-zero -- so rc alone cannot tell
        # "refused" from "blew up", and the mutant survived on exactly that.
        assert "--evidence-file does not exist" in proc.stderr, proc.stderr
        assert "Traceback" not in proc.stderr, proc.stderr

    def test_an_empty_artifact_is_refused(self, loaded_issue):
        """A clean review must write 'ran, found nothing' -- an ABSENCE and a
        clean pass must not look the same."""
        blank = Path(loaded_issue) / ".prd-os/reviews/blank.md"
        blank.parent.mkdir(parents=True, exist_ok=True)
        blank.write_text("\n   \n")
        assert _issue(loaded_issue, "record-review", "standard").returncode == 0
        proc = _issue(loaded_issue, "complete-review", "standard",
                      "--verdict", "APPROVE", "--evidence-file", str(blank))
        assert proc.returncode != 0, "an empty artifact counted as a review"

    def _earn(self, repo):
        for kind in ("standard", "adversarial"):
            assert _issue(repo, "record-review", kind).returncode == 0
            assert _issue(repo, "complete-review", kind, "--verdict", "approve",
                          "--evidence-file", _review_artifact(repo, kind)
                          ).returncode == 0

    def test_close_refuses_a_reviewed_receipt_whose_evidence_was_edited(self, loaded_issue):
        """Same bar as the verified seal: the STORE is mutable JSON, and the
        scope hook only matches Edit|Write|NotebookEdit, so a Bash heredoc
        writes it unimpeded."""
        assert _issue(loaded_issue, "verify").returncode == 0
        assert _issue(loaded_issue, "triage").returncode == 0
        self._earn(loaded_issue)
        _check_off_deliverables(loaded_issue)

        sp = Path(loaded_issue) / ".claude/state/active-issue.json"
        d = json.loads(sp.read_text())
        d["review_completions"]["standard"]["artifact_sha256"] = "0" * 64
        sp.write_text(json.dumps(d))
        proc = _issue(loaded_issue, "close")
        assert proc.returncode != 0, "close accepted a reviewed receipt whose evidence changed"

    def test_close_refuses_when_a_review_kind_never_completed(self, loaded_issue):
        assert _issue(loaded_issue, "verify").returncode == 0
        assert _issue(loaded_issue, "triage").returncode == 0
        self._earn(loaded_issue)
        _check_off_deliverables(loaded_issue)

        sp = Path(loaded_issue) / ".claude/state/active-issue.json"
        d = json.loads(sp.read_text())
        del d["review_completions"]["adversarial"]
        # Re-seal over the REMAINING completion, so the seal check passes and
        # only the missing-kind check can refuse. Without this the seal caught
        # it and the missing-kind mutant survived -- the test passed, for the
        # wrong reason.
        sys.path.insert(0, str(DSSE))
        try:
            import issue_runner
            d["reviewed_seal"] = issue_runner._review_seal(
                d["issue_id"], d["review_completions"])
        finally:
            sys.path.pop(0)
        sp.write_text(json.dumps(d))
        proc = _issue(loaded_issue, "close")
        assert proc.returncode != 0, "close accepted a receipt with a kind missing"
        assert "adversarial" in proc.stderr, proc.stderr

    def test_an_honestly_earned_reviewed_receipt_still_closes(self, loaded_issue):
        """The negative half. Without it every assertion above passes by making
        close refuse unconditionally, which breaks the workflow for everyone."""
        assert _issue(loaded_issue, "verify").returncode == 0
        assert _issue(loaded_issue, "triage").returncode == 0
        self._earn(loaded_issue)
        _check_off_deliverables(loaded_issue)
        proc = _issue(loaded_issue, "close")
        assert proc.returncode == 0, (
            f"honest close refused\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}")

    def test_close_refuses_when_the_artifact_was_deleted(self, loaded_issue):
        """Codex round 7, with a repro. The seal proves the stored RECORD is
        self-consistent; it says nothing about the file still existing. Both
        sides of the comparison came from the same cached metadata, so a
        checksum of your own memory always matches."""
        assert _issue(loaded_issue, "verify").returncode == 0
        assert _issue(loaded_issue, "triage").returncode == 0
        self._earn(loaded_issue)
        _check_off_deliverables(loaded_issue)

        art = Path(loaded_issue) / ".prd-os/reviews/standard.md"
        assert art.is_file(), "precondition: the artifact was recorded"
        art.unlink()
        proc = _issue(loaded_issue, "close")
        assert proc.returncode != 0, "close accepted a receipt whose artifact is gone"
        assert "gone" in proc.stderr, proc.stderr

    def test_close_refuses_when_the_artifact_was_edited(self, loaded_issue):
        assert _issue(loaded_issue, "verify").returncode == 0
        assert _issue(loaded_issue, "triage").returncode == 0
        self._earn(loaded_issue)
        _check_off_deliverables(loaded_issue)

        art = Path(loaded_issue) / ".prd-os/reviews/adversarial.md"
        original = art.read_bytes()
        # SAME LENGTH, different bytes. The check is `hash != stored OR bytes
        # != stored`, and a rewrite that also changes the length is caught by
        # the byte-count half -- so disabling the HASH half still passed and
        # the mutant survived. Length-preserving isolates the hash.
        tampered = original.replace(b"APPROVE", b"REJECT!")
        assert len(tampered) == len(original) and tampered != original, (
            "the tamper must preserve length to isolate the hash check")
        art.write_bytes(tampered)
        proc = _issue(loaded_issue, "close")
        assert proc.returncode != 0, "close accepted a rewritten artifact"
        assert "changed after it was recorded" in proc.stderr, proc.stderr

    def test_verify_emits_the_checks_it_ran_not_only_a_count(self, loaded_issue):
        """issue-verify.md tells the agent to list the checks that ran. An
        integer cannot be listed (Codex r7, minor)."""
        proc = _issue(loaded_issue, "verify")
        assert proc.returncode == 0, proc.stderr
        out = json.loads(proc.stdout)
        assert isinstance(out.get("checks"), list) and out["checks"], out
        assert len(out["checks"]) == out["checks_run"]
