"""Tests for `prd_split.py --from-linear` (ASK-214).

A Linear issue has no parent PRD, so before this mode existed no legitimate
issue spec could be produced for Linear work: `issue_runner.py load` refused
every candidate on provenance, `close` could never run, and the PR receipt gate
therefore blocked 100% of its target population forever.

These tests pin the two halves of the fix:
  1. the generator turns a Definition of Ready into a spec the REAL issue
     runner accepts (no forged marker, no weakened MARKER_RE);
  2. a thin DoR is refused with the issue named, rather than papered over with
     an empty allowed_files that would make `scope` enforce nothing.

Plus the regression pin that matters most: a pre-existing PRD-manifest
invocation still renders byte-identical output.

Runnable two ways -- `pytest` collects it, and `python3 <this file>` shells
pytest on itself so the capability manifest's python3 runner really executes
the suite instead of importing it and passing silently.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest


PLUGIN_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = PLUGIN_ROOT.parents[1]
ISSUE_RUNNER = REPO_ROOT / "plugins/kipi-dsse/scripts/issue_runner.py"

DOR = """Some prose above the DoR.

## Definition of Ready

- **Outcome:** the widget stops dropping frames on resize.
- **Files:** `src/widget.py`, `tests/test_widget.py` (new)
- **Check:** `python3 -m pytest tests/test_widget.py -q`
- **Blast radius:** skeleton-only, no fleet propagation.
- **Not doing:** the renderer rewrite, `src/renderer.py`, `converge.sh`

## Acceptance criteria

- [ ] frames hold at 60fps
"""


def _bootstrap(repo: Path, write_config) -> None:
    write_config(
        repo,
        {
            "config_schema_version": 1,
            "prds_dir": ".prd-os/prds",
            "issues_dir": ".prd-os/issues",
            "findings_dir": ".prd-os/findings",
            "state_dir": ".claude/state",
        },
    )


def _payload(repo: Path, *, description: str, title: str = "Fix the widget") -> str:
    path = repo / "linear-payload.json"
    path.write_text(json.dumps({
        "identifier": "ASK-999",
        "title": title,
        "description": description,
    }))
    return str(path)


def _run_issue_runner(repo: Path, *args: str) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["CLAUDE_PROJECT_DIR"] = str(repo)
    return subprocess.run(
        [sys.executable, str(ISSUE_RUNNER), *args],
        cwd=str(repo), capture_output=True, text=True, env=env,
    )


# ---------------------------------------------------------------------------
# happy path: the generated spec is accepted by the real issue runner
# ---------------------------------------------------------------------------


def test_from_linear_creates_spec_named_for_the_issue(
    fake_repo, write_config, run_prd_split
):
    _bootstrap(fake_repo, write_config)
    result = run_prd_split(
        fake_repo, "--from-linear", "ASK-999",
        "--linear-json", _payload(fake_repo, description=DOR),
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["prd_id"] == "linear:ASK-999"
    spec = fake_repo / ".prd-os/issues/ASK-999.md"
    assert spec.is_file()
    assert payload["created"] == [".prd-os/issues/ASK-999.md"]


def test_generated_spec_maps_every_dor_field(fake_repo, write_config, run_prd_split):
    _bootstrap(fake_repo, write_config)
    run_prd_split(
        fake_repo, "--from-linear", "ASK-999",
        "--linear-json", _payload(fake_repo, description=DOR),
    )
    text = (fake_repo / ".prd-os/issues/ASK-999.md").read_text()
    assert "id: ASK-999" in text
    assert "title: Fix the widget" in text
    assert "  - src/widget.py" in text
    assert "  - tests/test_widget.py" in text
    assert "  - python3 -m pytest tests/test_widget.py -q" in text
    # Not doing -> disallowed. A basename is widened so the deny can bite;
    # `scope` fnmatches repo-relative paths, so bare `converge.sh` would only
    # ever match a repo-root file.
    assert "  - src/renderer.py" in text
    assert "  - **/converge.sh" in text
    # Outcome -> the Acceptance body.
    assert "the widget stops dropping frames on resize." in text
    # Prose in the Not-doing bullet must not become a path.
    assert "renderer rewrite" not in text


@pytest.mark.parametrize("with_commits", [False, True])
def test_a_ready_ticket_keeps_the_deliverables_lock(fake_repo, write_config, run_prd_split,
                                                    with_commits):
    # The count went missing here, and close then took a spec with no box ticked (PR #1511,
    # second seat). A branch that already has commits takes the diff path and keeps it too.
    _bootstrap(fake_repo, write_config)
    if with_commits:
        _git_repo(fake_repo)
    result = run_prd_split(fake_repo, "--from-linear", "ASK-999", "--linear-json",
                           _payload(fake_repo, description=DOR))
    assert result.returncode == 0, result.stderr
    spec = (fake_repo / ".prd-os/issues/ASK-999.md").read_text()
    assert ("work_order: diff" in spec) == with_commits
    assert "\ndeliverables_count: 1\n" in spec and spec.count("- [ ]") == 1


def test_marker_is_honest_and_conforming(fake_repo, write_config, run_prd_split):
    """The emitter really is prd_split.py, so the marker keeps saying so.

    Pinned against issue_runner's OWN MARKER_RE, imported rather than copied:
    a private copy here is how a gate and its producer drift apart.
    """
    _bootstrap(fake_repo, write_config)
    run_prd_split(
        fake_repo, "--from-linear", "ASK-999",
        "--linear-json", _payload(fake_repo, description=DOR),
    )
    text = (fake_repo / ".prd-os/issues/ASK-999.md").read_text()
    marker = next(
        line.strip() for line in text.splitlines()
        if line.strip().startswith("<!-- generated-by:")
    )
    sys.path.insert(0, str(ISSUE_RUNNER.parent))
    import importlib.util

    spec = importlib.util.spec_from_file_location("dsse_issue_runner", ISSUE_RUNNER)
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    matched = runner.MARKER_RE.fullmatch(marker)
    assert matched, marker
    assert matched.group("prd") == "linear:ASK-999"
    assert matched.group("finding") == "linear-dor"
    assert runner._require_marker(text) is None


@pytest.mark.skipif(not ISSUE_RUNNER.is_file(), reason="kipi-dsse not present")
def test_issue_runner_load_accepts_the_generated_spec(
    fake_repo, write_config, run_prd_split
):
    """The blocker, proven gone: `load` refused every Linear spec on provenance."""
    _bootstrap(fake_repo, write_config)
    gen = run_prd_split(
        fake_repo, "--from-linear", "ASK-999",
        "--linear-json", _payload(fake_repo, description=DOR),
    )
    assert gen.returncode == 0, gen.stderr
    loaded = _run_issue_runner(fake_repo, "load", "ASK-999")
    assert loaded.returncode == 0, loaded.stderr
    state = json.loads(loaded.stdout)
    assert state["loaded"] == "ASK-999"
    assert state["allowed_files"] == ["src/widget.py", "tests/test_widget.py"]
    assert state["required_checks"] == ["python3 -m pytest tests/test_widget.py -q"]


@pytest.mark.skipif(not ISSUE_RUNNER.is_file(), reason="kipi-dsse not present")
def test_scope_enforcement_comes_free_with_the_spec(
    fake_repo, write_config, run_prd_split
):
    _bootstrap(fake_repo, write_config)
    run_prd_split(
        fake_repo, "--from-linear", "ASK-999",
        "--linear-json", _payload(fake_repo, description=DOR),
    )
    _run_issue_runner(fake_repo, "load", "ASK-999")
    assert _run_issue_runner(fake_repo, "scope", "src/widget.py").returncode == 0
    denied = _run_issue_runner(fake_repo, "scope", "src/renderer.py")
    assert denied.returncode == 2
    assert "disallowed" in denied.stderr
    outside = _run_issue_runner(fake_repo, "scope", "src/other.py")
    assert outside.returncode == 2


def test_rerun_is_byte_identical(fake_repo, write_config, run_prd_split):
    _bootstrap(fake_repo, write_config)
    args = (
        "--from-linear", "ASK-999",
        "--linear-json", _payload(fake_repo, description=DOR),
    )
    run_prd_split(fake_repo, *args)
    first = (fake_repo / ".prd-os/issues/ASK-999.md").read_text()
    second_run = run_prd_split(fake_repo, *args)
    assert second_run.returncode == 0, second_run.stderr
    assert json.loads(second_run.stdout)["created"] == []
    assert (fake_repo / ".prd-os/issues/ASK-999.md").read_text() == first


def test_refuses_to_clobber_a_differing_spec(fake_repo, write_config, run_prd_split):
    _bootstrap(fake_repo, write_config)
    spec = fake_repo / ".prd-os/issues/ASK-999.md"
    spec.parent.mkdir(parents=True, exist_ok=True)
    spec.write_text("hand-written, do not lose me\n")
    result = run_prd_split(
        fake_repo, "--from-linear", "ASK-999",
        "--linear-json", _payload(fake_repo, description=DOR),
    )
    assert result.returncode == 2
    assert "refusing to clobber" in result.stderr
    assert spec.read_text() == "hand-written, do not lose me\n"


def test_dry_run_writes_nothing(fake_repo, write_config, run_prd_split):
    _bootstrap(fake_repo, write_config)
    result = run_prd_split(
        fake_repo, "--from-linear", "ASK-999", "--dry-run",
        "--linear-json", _payload(fake_repo, description=DOR),
    )
    assert result.returncode == 0, result.stderr
    assert not (fake_repo / ".prd-os/issues/ASK-999.md").exists()


# ---------------------------------------------------------------------------
# a thin DoR is refused, with the issue named
# ---------------------------------------------------------------------------


def test_missing_files_line_is_refused_and_names_the_issue(
    fake_repo, write_config, run_prd_split
):
    """13 of 56 worker-READY issues carry no `**Files:**`; they cannot produce a
    diff, so converge exits on an empty PR. Refusing here makes that readable."""
    _bootstrap(fake_repo, write_config)
    dor = DOR.replace("- **Files:** `src/widget.py`, `tests/test_widget.py` (new)\n", "")
    result = run_prd_split(
        fake_repo, "--from-linear", "ASK-999",
        "--linear-json", _payload(fake_repo, description=dor),
    )
    assert result.returncode != 0
    assert "ASK-999" in result.stderr
    assert "**Files:**" in result.stderr
    assert not (fake_repo / ".prd-os/issues/ASK-999.md").exists()


@pytest.mark.parametrize("value", [
    "unknown - needs a recon pass",
    "TBD",
    "n/a until the recon pass lands",
])
def test_unknown_files_is_refused(fake_repo, write_config, run_prd_split, value):
    _bootstrap(fake_repo, write_config)
    dor = DOR.replace(
        "- **Files:** `src/widget.py`, `tests/test_widget.py` (new)",
        f"- **Files:** {value}",
    )
    result = run_prd_split(
        fake_repo, "--from-linear", "ASK-999",
        "--linear-json", _payload(fake_repo, description=dor),
    )
    assert result.returncode != 0
    assert "ASK-999" in result.stderr
    assert not (fake_repo / ".prd-os/issues/ASK-999.md").exists()


def test_prose_only_files_line_is_refused(fake_repo, write_config, run_prd_split):
    _bootstrap(fake_repo, write_config)
    dor = DOR.replace(
        "- **Files:** `src/widget.py`, `tests/test_widget.py` (new)",
        "- **Files:** wherever the resize handler lives",
    )
    result = run_prd_split(
        fake_repo, "--from-linear", "ASK-999",
        "--linear-json", _payload(fake_repo, description=dor),
    )
    assert result.returncode != 0
    assert "ASK-999" in result.stderr


def test_missing_check_line_is_refused(fake_repo, write_config, run_prd_split):
    """An empty required_checks would let an issue be 'verified' against
    nothing -- the same silent bypass the PRD path already refuses."""
    _bootstrap(fake_repo, write_config)
    dor = DOR.replace("- **Check:** `python3 -m pytest tests/test_widget.py -q`\n", "")
    result = run_prd_split(
        fake_repo, "--from-linear", "ASK-999",
        "--linear-json", _payload(fake_repo, description=dor),
    )
    assert result.returncode != 0
    assert "ASK-999" in result.stderr
    assert "Check" in result.stderr


def test_missing_dor_section_is_refused(fake_repo, write_config, run_prd_split):
    _bootstrap(fake_repo, write_config)
    result = run_prd_split(
        fake_repo, "--from-linear", "ASK-999",
        "--linear-json", _payload(fake_repo, description="just a title, no DoR"),
    )
    assert result.returncode != 0
    assert "ASK-999" in result.stderr
    assert "Definition of Ready" in result.stderr


def test_path_in_both_files_and_not_doing_is_refused(
    fake_repo, write_config, run_prd_split
):
    """`scope` denies before it allows, so such a spec would block its own work."""
    _bootstrap(fake_repo, write_config)
    dor = DOR.replace(
        "- **Not doing:** the renderer rewrite, `src/renderer.py`, `converge.sh`",
        "- **Not doing:** `src/widget.py`",
    )
    result = run_prd_split(
        fake_repo, "--from-linear", "ASK-999",
        "--linear-json", _payload(fake_repo, description=dor),
    )
    assert result.returncode != 0
    assert "ASK-999" in result.stderr
    assert "src/widget.py" in result.stderr


def test_bad_issue_id_is_refused_before_any_fetch(
    fake_repo, write_config, run_prd_split
):
    """The id is also the spec filename, so its pattern is the traversal guard."""
    _bootstrap(fake_repo, write_config)
    for bad in ("../../etc/passwd", "ask-999", "ASK999", ""):
        result = run_prd_split(fake_repo, "--from-linear", bad)
        assert result.returncode == 2, bad
        assert "Linear issue id" in result.stderr, bad


def test_linear_json_without_from_linear_is_refused(
    fake_repo, write_config, run_prd_split
):
    _bootstrap(fake_repo, write_config)
    result = run_prd_split(fake_repo, "--linear-json", "whatever.json")
    assert result.returncode == 2
    assert "--from-linear" in result.stderr


def test_from_linear_and_prd_id_are_mutually_exclusive(
    fake_repo, write_config, run_prd_split
):
    _bootstrap(fake_repo, write_config)
    result = run_prd_split(
        fake_repo, "--from-linear", "ASK-999", "--prd-id", "prd-x"
    )
    assert result.returncode == 2
    assert "mutually exclusive" in result.stderr


# ---------------------------------------------------------------------------
# regression pin: the pre-existing PRD path is untouched
# ---------------------------------------------------------------------------


LEGACY_GOLDEN = """---
id: issue-a
title: Issue A
status: open
priority: p1
parent_prd: prd-legacy
allowed_files:
  - src/a.py
disallowed_files: []
required_checks:
  - pytest -q
required_reviews: []
deliverables_count: 1
---
<!-- generated-by: prd_split.py prd=prd-legacy finding=finding-a at=AT -->

# Issue A

## Context

Parent PRD: `.prd-os/prds/prd-legacy.md`

## Acceptance

<!-- fill in -->

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals \
deliverables_count (locked at issue-start). -->
- [ ] Issue A
"""


def test_legacy_prd_invocation_is_byte_identical(
    fake_repo, write_config, run_prd_split
):
    """An additive flag must not move one byte of the PRD path's output."""
    _bootstrap(fake_repo, write_config)
    prds = fake_repo / ".prd-os/prds"
    prds.mkdir(parents=True, exist_ok=True)
    manifest = [{
        "id": "issue-a",
        "title": "Issue A",
        "finding_id": "finding-a",
        "allowed_files": ["src/a.py"],
        "required_checks": ["pytest -q"],
    }]
    (prds / "prd-legacy.md").write_text(
        "---\nid: prd-legacy\ntitle: legacy\nstatus: approved\n---\n\n"
        "## Issues\n\n```json\n" + json.dumps(manifest, indent=2) + "\n```\n"
    )
    result = run_prd_split(fake_repo, "--prd-id", "prd-legacy")
    assert result.returncode == 0, result.stderr
    produced = (fake_repo / ".prd-os/issues/issue-a.md").read_text()
    normalized = re.sub(r"at=\S+ -->", "at=AT -->", produced)
    assert normalized == LEGACY_GOLDEN


if __name__ == "__main__":
    # The capability manifest runs expected_tests as `python3 <path>`. Importing
    # a pytest module that way collects nothing and exits 0 -- a silent pass is
    # exactly the absence this repo's capability gate exists to catch.
    sys.exit(subprocess.run(
        [sys.executable, "-m", "pytest", str(Path(__file__).resolve()), "-q"],
        cwd=str(PLUGIN_ROOT.parent.parent),
    ).returncode)


# ---------------------------------------------------------------------------
# the work order, and a ticket built from its diff (ASK-3829)
# ---------------------------------------------------------------------------

ONE_LINE = "Why.\n\n* **Done when:** answer() returns 42\n"
THREE = ("## The work is finished when\n\n1. The answer is 42\u2014always.\n2. The door is shut. Seen 2026-12-30: it was\n"
         "3. ~~A dashboard.~~\n4. The report prints it.\n")
ORDER = {
    "outcome": "answer() returns 42",
    "files": ["scripts/tool.py", "tests/test_tool.py"],
    "new_files": ["tests/test_tool.py"],
    "readers": ["scripts/report.py"],
    "writers": [],
    "callers": ["scripts/cli.py"],
    "copies": ["plugins/x/tool.py"],
    "test": ["python3 -m pytest -q tests/test_tool.py"],
    "live_check": "python3 scripts/cli.py --dry",
    "deliberate_break": "make answer() return 41",
}


def _order(repo: Path, **change) -> str:
    order = {**ORDER, **change}
    path = repo.parent / "order.json"
    path.write_text(json.dumps({k: v for k, v in order.items() if v is not None}))
    return str(path)


def _git_repo(repo: Path) -> None:
    """Swap the fixture's empty .git marker for a real repository with a main and a change."""
    (repo / ".git").rmdir()

    def git(*args):
        r = subprocess.run(["git", "-c", "user.email=t@t.co", "-c", "user.name=t", *args],
                           cwd=repo, capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
    git("init", "-q")
    (repo / "scripts").mkdir()
    (repo / "scripts/tool.py").write_text("x = 0\n")
    git("add", "-A")
    git("commit", "-qm", "main")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    (repo / "scripts/tool.py").write_text("x = 1\n")
    (repo / "tests").mkdir()
    (repo / "tests/test_tool.py").write_text("def test_x():\n    pass\n")
    (repo / ".prd-os/receipts.jsonl").write_text("{}\n")
    git("add", "-A")
    git("commit", "-qm", "change")


def test_a_work_order_becomes_the_spec(fake_repo, write_config, run_prd_split):
    _bootstrap(fake_repo, write_config)
    (fake_repo / "scripts").mkdir()
    (fake_repo / "scripts/tool.py").write_text("x = 0\n")
    result = run_prd_split(fake_repo, "--from-linear", "ASK-999", "--linear-json",
                           _payload(fake_repo, description=ONE_LINE),
                           "--work-order", _order(fake_repo))
    assert result.returncode == 0, result.stderr
    spec = (fake_repo / ".prd-os/issues/ASK-999.md").read_text()
    front, body = spec.split("\n---\n", 1)
    assert "work_order: stated" in front
    assert "new_files:\n  - tests/test_tool.py" in front
    for line in ORDER["files"] + ORDER["test"]:
        assert f"  - {line}\n" in front
    for line in ("scripts/report.py", "scripts/cli.py", "plugins/x/tool.py", ORDER["live_check"],
                 ORDER["deliberate_break"], ORDER["outcome"]):
        assert line in body, line
    # The live check is what close asks a receipt for, not a line of prose (PR #1511 round 1).
    assert f"run_step: {json.dumps(ORDER['live_check'])}" in front
    assert _run_issue_runner(fake_repo, "load", "ASK-999").returncode == 0
    state = json.loads((fake_repo / ".claude/state/active-issue.json").read_text())
    assert state["run_step_snapshot"] == ORDER["live_check"]


@pytest.mark.parametrize("field", ["outcome", "files", "readers", "writers", "callers", "copies",
                                   "test", "live_check"])
def test_a_work_order_missing_a_field_is_refused_by_its_name(
    fake_repo, write_config, run_prd_split, field
):
    _bootstrap(fake_repo, write_config)
    result = run_prd_split(fake_repo, "--from-linear", "ASK-999", "--linear-json",
                           _payload(fake_repo, description=ONE_LINE),
                           "--work-order", _order(fake_repo, **{field: None}))
    assert result.returncode == 2
    assert f"missing field: {field}" in result.stderr
    assert not (fake_repo / ".prd-os/issues/ASK-999.md").exists()


def test_a_work_order_naming_a_file_that_is_not_there_is_refused(
    fake_repo, write_config, run_prd_split
):
    _bootstrap(fake_repo, write_config)
    result = run_prd_split(fake_repo, "--from-linear", "ASK-999", "--linear-json",
                           _payload(fake_repo, description=ONE_LINE),
                           "--work-order", _order(fake_repo))
    assert result.returncode == 2
    assert "scripts/tool.py" in result.stderr and "new_files" in result.stderr


def _open(repo, run, description, name="ASK-999", **order):
    return run(repo, "--from-linear", "ASK-999", "--order", name, "--linear-json",
               _payload(repo, description=description), "--work-order", _order(repo, **order))


def test_no_order_without_a_line_it_serves(fake_repo, write_config, run_prd_split):
    _bootstrap(fake_repo, write_config)
    (fake_repo / "scripts").mkdir()
    (fake_repo / "scripts/tool.py").write_text("x = 0\n")
    spec = fake_repo / ".prd-os/issues/ASK-999.md"
    refused = _open(fake_repo, run_prd_split, "prose only")
    assert refused.returncode == 2 and "The work is finished when" in refused.stderr and not spec.exists()
    # No line named, one that is not on the list, one that is proven, one he dropped.
    for serves in (None, "A dashboard for all", 9, 2, 3):
        refused = _open(fake_repo, run_prd_split, THREE, serves=serves)
        assert refused.returncode == 2 and "1. The answer is 42" in refused.stderr, serves
        assert "4. The report prints it." in refused.stderr and "The door is shut" not in refused.stderr
    assert _open(fake_repo, run_prd_split, THREE, serves=4).returncode == 0
    assert 'serves: "The report prints it."' in spec.read_text().split("\n---\n", 1)[0]
    assert _run_issue_runner(fake_repo, "load", "ASK-999").returncode == 0


def test_a_second_order_for_a_line_says_what_is_still_not_true(fake_repo, write_config, run_prd_split):
    """PR 1808 repaired two remarks after its line was built; PR 1935 a fault that had stopped two
    tickets. The first has nothing to write here, the second names the run."""
    _bootstrap(fake_repo, write_config)
    (fake_repo / "scripts").mkdir()
    (fake_repo / "scripts/tool.py").write_text("x = 0\n")
    assert _open(fake_repo, run_prd_split, THREE, serves="the answer is 42").returncode == 0
    again = _open(fake_repo, run_prd_split, THREE, "ASK-999-minors", serves=1)
    assert again.returncode == 2 and "still_open" in again.stderr and "ASK-999" in again.stderr
    ran = "tool.py printed 41 on 2026-12-30, so the report stopped"
    assert _open(fake_repo, run_prd_split, THREE, "ASK-999-repair", serves=1, still_open=ran).returncode == 0
    assert f"still_open: {json.dumps(ran)}" in (fake_repo / ".prd-os/issues/ASK-999-repair.md").read_text()
    assert _open(fake_repo, run_prd_split, THREE, "ASK-999-report", serves=4).returncode == 0


def test_an_order_from_a_diff_names_the_list_and_needs_one_on_an_open_ticket(
        fake_repo, write_config, run_prd_split):
    _bootstrap(fake_repo, write_config)
    _git_repo(fake_repo)

    def split(description, name, state):
        path = Path(_payload(fake_repo, description=description))
        path.write_text(json.dumps({**json.loads(path.read_text()), "state": {"type": state}}))
        return run_prd_split(fake_repo, "--from-linear", "ASK-999", "--order", name, "--linear-json", str(path))
    assert split("prose only", "ASK-999-a", "started").returncode == 2
    # A job that runs on a closed ticket (the daily lessons, ASK-2736) goes on.
    assert split("prose only", "ASK-999-b", "completed").returncode == 0
    assert split(THREE, "ASK-999-c", "started").returncode == 0
    assert 'serves: "the whole list"' in (fake_repo / ".prd-os/issues/ASK-999-c.md").read_text()
    assert split(ONE_LINE, "ASK-999-d", "started").returncode == 0
    assert 'serves: "answer() returns 42"' in (fake_repo / ".prd-os/issues/ASK-999-d.md").read_text()


def test_a_ticket_with_no_order_is_built_from_its_diff(fake_repo, write_config, run_prd_split):
    _bootstrap(fake_repo, write_config)
    _git_repo(fake_repo)
    result = run_prd_split(fake_repo, "--from-linear", "ASK-999", "--linear-json",
                           _payload(fake_repo, description="## Definition of Ready\n\n"
                                    "* **Files:** unknown - needs a recon pass\n"
                                    "* **Check:** look at it\n"))
    assert result.returncode == 0, result.stderr
    front = (fake_repo / ".prd-os/issues/ASK-999.md").read_text().split("\n---\n", 1)[0]
    assert "work_order: diff" in front
    assert "allowed_files:\n  - scripts/tool.py\n  - tests/test_tool.py\n" in front
    assert "receipts.jsonl" not in front
    assert "required_checks:\n  - python3 -m pytest -q tests/test_tool.py\n" in front
    assert "new_files:\n  - tests/test_tool.py" in front


def test_a_folder_in_files_covers_what_is_under_it(fake_repo, write_config, run_prd_split):
    _bootstrap(fake_repo, write_config)
    result = run_prd_split(fake_repo, "--from-linear", "ASK-999", "--linear-json",
                           _payload(fake_repo, description="## Definition of Ready\n\n"
                                    "* **Files:** scripts/tool/, tests/test_tool.py\n"
                                    "* **Check:** `python3 -m pytest -q tests/test_tool.py`\n"))
    assert result.returncode == 0, result.stderr
    assert "  - scripts/tool/**\n" in (fake_repo / ".prd-os/issues/ASK-999.md").read_text()


# ---------------------------------------------------------------------------
# the forms ready tickets really have (ASK-3829 R3b, spillover sp-18b63b35)
# ---------------------------------------------------------------------------

# Measured 2026-12-28 on the 245 ready kipi-system tickets. Every text below is one of their
# shapes with made-up names: the repository is public.
RUN = "python3 -m pytest -q tests/test_widget.py"
BOTH = ["src/widget.py", "tests/test_widget.py"]
FILES = "* **Files:** `src/widget.py`, `tests/test_widget.py`\n"
CHECK = f"* **Check:** `{RUN}`\n"


def _open_ticket(repo, write_config, run_prd_split, body):
    _bootstrap(repo, write_config)
    for name in ("src/widget.py", "src/_store.py", "tests/test_widget.py", "a/dup.py", "b/dup.py",
                 "src/deep/er.py", "flat/one.py"):
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text("x = 1\n")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    result = run_prd_split(repo, "--from-linear", "ASK-999", "--linear-json",
                           _payload(repo, description="Words.\n\n## Definition of Ready\n\n" + body))
    spec = repo / ".prd-os/issues/ASK-999.md"
    return result, spec.read_text().split("\n---\n", 1)[0] if spec.exists() else None


def _listed(front, key):
    lines = front.split(f"\n{key}:", 1)[1].splitlines()[1:]
    out = []
    for line in lines:
        if not line.startswith("  - "):
            break
        out.append(line[4:])
    return out


@pytest.mark.parametrize("body,files,checks", [
    ("* **Files:** [widget.py](<http://widget.py>), `tests/test_widget.py`\n" + CHECK, BOTH, [RUN]),
    ("**Files.** src/widget.py (`resize`), tests/test_widget.py\n\n**Check.** `" + RUN + "`\n", BOTH, [RUN]),
    ("**Files**\n\n* src/\\_store.py\n* tests/test_widget.py\n\n" + CHECK,
     ["src/_store.py", "tests/test_widget.py"], [RUN]),
    ("* Files: src/widget.py, tests/test_widget.py\n* Check: `" + RUN + "`\n"
     "* Done when: `bash tests/other.sh` is green\n", BOTH, [RUN]),
    (FILES + "* **Check (red first):** `" + RUN + "`, one row per rule.\n", BOTH, [RUN]),
    ("**Allowed files:** src/widget.py, tests/test_widget.py\n\n**Acceptance:**\n\n"
     "- [ ] `" + RUN + "` passes, red first.\n- [ ] The numbers are kept.\n", BOTH, [RUN]),
    ("* **Files:**\n  * `src/widget.py`: a new row beside `flat/one.py`.\n"
     "  * `tests/test_widget.py`: new, on the harness of `dup.py`.\n" + CHECK, BOTH, [RUN]),
    (FILES + "* **Check:** `--apply`, `grep`, `bash -n`, `src/widget.py`, then `"
     + RUN.replace("python3", "python") + "`\n", BOTH, [RUN]),
    (FILES + "* **Check:**\n```bash\n" + RUN + "\n```\n", BOTH, [RUN]),
    (FILES + "* **Check:** " + RUN + "\n", BOTH, [RUN]),
    (FILES + "* **Check:** `python3 src/widget.py --root .` exits 0\n", BOTH, ["python3 src/widget.py --root ."]),
    # The check's own test file belongs to the order, or the builder cannot write it.
    ("* **Files:** `src/widget.py`\n" + CHECK, BOTH, [RUN]),
    ("* **Files:** `src/widget.py` and its test `tests/test_widget.py`\n" + CHECK, BOTH, [RUN]),
    ("* **Files:** `flat/`, `src/widget.py`\n" + CHECK, ["flat/**", *BOTH], [RUN]),
    ("* **Files:** `src/widget.py`, `tests/test_widget.py` (its test)\n" + CHECK, BOTH, [RUN]),
    ("* **Files:**\n  * Change: src/widget.py\n  * read only: `flat/one.py`\n" + CHECK, BOTH, [RUN]),
    ("* **Files:** `src/widget.py`\n" + CHECK + "* **Not doing:** `tests/test_widget.py` stays.\n",
     ["src/widget.py"], [RUN]),
], ids=["link", "period", "list-under-a-label", "no-bold", "words-after-the-label",
        "allowed-files-and-acceptance", "a-list-that-explains", "words-are-no-checks", "fence",
        "no-backticks", "a-script", "the-test-of-the-check", "its-test-with-a-path",
        "flat-folder", "its-test-after-the-path", "a-label-in-a-list", "a-protected-test"])
def test_a_clear_form_becomes_an_order(fake_repo, write_config, run_prd_split, body, files, checks):
    result, front = _open_ticket(fake_repo, write_config, run_prd_split, body)
    assert result.returncode == 0, result.stderr
    assert _listed(front, "allowed_files") == files
    assert _listed(front, "required_checks") == checks


@pytest.mark.parametrize("body,reason", [
    (FILES + "* **Check:** `--apply`, `grep`, `src/widget.py`\n", "names no command"),
    (FILES + "* **Check:** `python3 src/widget.py --help`\n", "names no command"),
    (FILES + "* **Check:** `bash -n src/widget.sh`\n", "names no command"),
    (FILES + "* **Check:** `grep -n widget src/widget.py`\n", "names no command"),
    (FILES + "* **Check:** a test that fails today and passes after\n", "names no command"),
    (FILES + "* **Check:** " + RUN + " fails today\n", "names no command"),
    (FILES + "\nRun `" + RUN + "` some day.\n", "no '**Check:**' line"),
    ("The fault is in `src/widget.py`.\n\n" + CHECK, "no '**Files:**' line"),
    ("**Files:**\n\nThe fault is in `src/widget.py`.\n\n" + CHECK, "no '**Files:**' line"),
    ("* **Files:** `src/widget.py`, its two new tests\n" + CHECK, "without its path"),
    ("* **Files:** `dup.py`\n" + CHECK, "a/dup.py, b/dup.py"),
    ("* **Files:** `nowhere.py`\n" + CHECK, "nowhere.py"),
    ("* **Files:** `src/`\n" + CHECK, "too wide"),
], ids=["words", "help", "syntax-only", "grep", "prose", "a-sentence", "check-outside-the-line",
        "no-files-line", "empty-files-line", "its-test", "two-places", "no-place", "wide-folder"])
def test_a_ticket_that_is_not_clear_stays_refused(fake_repo, write_config, run_prd_split, body, reason):
    result, front = _open_ticket(fake_repo, write_config, run_prd_split, body)
    assert result.returncode == 2 and front is None
    assert reason in result.stderr
    assert len(result.stderr.strip().splitlines()) == 1


def test_a_command_that_proves_nothing_is_no_check_on_a_changed_branch_either(
    fake_repo, write_config, run_prd_split
):
    # The diff path had its own collector and kept them (PR 1834, first read).
    _bootstrap(fake_repo, write_config)
    _git_repo(fake_repo)
    result = run_prd_split(fake_repo, "--from-linear", "ASK-999", "--linear-json", _payload(
        fake_repo, description="## Definition of Ready\n\n* **Files:** `scripts/tool.py`\n"
                               "* **Check:** `python3 scripts/tool.py --help`, `bash -n scripts/a.sh`\n"))
    assert result.returncode == 0, result.stderr
    front = (fake_repo / ".prd-os/issues/ASK-999.md").read_text().split("\n---\n", 1)[0]
    assert _listed(front, "required_checks") == ["python3 -m pytest -q tests/test_tool.py"]


def test_a_changed_branch_takes_no_wide_folder_and_no_explaining_file(fake_repo, write_config, run_prd_split):
    # PR 1837, first read: the order from a diff read the Files line on its own.
    _bootstrap(fake_repo, write_config)
    for name in ("wide/deep/a.py", "flat/one.py"):
        (fake_repo / name).parent.mkdir(parents=True)
        (fake_repo / name).write_text("x = 1\n")
    _git_repo(fake_repo)
    result = run_prd_split(fake_repo, "--from-linear", "ASK-999", "--linear-json", _payload(
        fake_repo, description="## Definition of Ready\n\n* **Files:**\n  * `wide/`\n"
                               "  * `scripts/tool.py`: like `flat/one.py`\n"))
    assert result.returncode == 0, result.stderr
    front = (fake_repo / ".prd-os/issues/ASK-999.md").read_text().split("\n---\n", 1)[0]
    assert _listed(front, "allowed_files") == ["scripts/tool.py", "tests/test_tool.py"]


PARTS = """## Definition of Ready

- **Outcome:** `scripts/tool.py` reports all three, in three parts.
- **Files:** `scripts/tool.py`, `docs/notes.md`, tests/test_a.py, tests/test_tool.py, tests/test_c.py
- **Check:** `python3 -m pytest -q tests/test_a.py`
- **Not doing:** Deleting any file.
- **Parts:**
{pad}- [x] Part 1: the text output{a}
{pad}- [{two}] Part 2: the same output lists big files, and `python3 -c 'import json'` reads it{b}
{pad}- [ ] Part 3: one JSON object, parsed with `python3 -m json.tool`{c}

**Energy:** Deep Focus
"""
# The two forms the drafter wrote on 2026-12-30 (ASK-3829), and a part that names no test.
FORMS = {
    "own": ("", ". Files: scripts/tool.py, tests/test_{}.py. Check: `python3 -m pytest -q tests/test_{}.py`"),
    "prose": ("  ", "; its files are scripts/tool.py and tests/test_{}.py; its check is `python3 -m pytest -q "
              "tests/test_{}.py`, with cases for a big file (code may be taken from `git show abc:scripts/tool.py`)."),
    "none": ("  ", ""),
}


def _parts(form, two=" "):
    pad, tail = FORMS[form]
    return PARTS.format(pad=pad, two=two, **{k: tail.format(n, n) for k, n in (("a", "a"), ("b", "tool"), ("c", "c"))})


@pytest.mark.parametrize("built", [False, True], ids=["before the build", "from its diff"])
@pytest.mark.parametrize("form,check", [("own", "tool"), ("prose", "tool"), ("none", "a")])
def test_the_order_is_made_from_the_open_part(fake_repo, write_config, run_prd_split, form, check, built):
    """Part 2 got part 1's test, which "stays green with the change undone", or part 3's, which was not there."""
    _bootstrap(fake_repo, write_config)
    (fake_repo / "docs").mkdir()
    (fake_repo / "docs/notes.md").write_text("notes\n")
    _git_repo(fake_repo)
    more = [] if built else ["--from-diff", "HEAD"]
    result = run_prd_split(fake_repo, "--from-linear", "ASK-999", *more, "--linear-json",
                           _payload(fake_repo, description=_parts(form)))
    assert result.returncode == 0, result.stderr
    spec = (fake_repo / ".prd-os/issues/ASK-999.md").read_text()
    front, body = spec.split("\n---\n", 1)
    wanted = [f"python3 -m pytest -q tests/test_{check}.py"]
    if built and form == "none":
        wanted.append("python3 -m pytest -q tests/test_tool.py")   # the diff brings its own test, as before
    assert _listed(front, "required_checks") == wanted
    assert {"scripts/tool.py", "docs/notes.md", "tests/test_tool.py"} <= set(_listed(front, "allowed_files"))
    assert "Part 2: the same output" in body and "all three" not in body


@pytest.mark.parametrize("files,part,check", [
    ("`scripts/tool.py`, tests/test_tool.py", "`tool.py` also lists big files. Check: `{b}`", "tool"),
    ("`scripts/tool.py`, tests/test_tool.py", "the same output lists big files. Check: `{b}`", "tool"),
    ("\n  * Change: scripts/tool.py\n  * Test: tests/test_tool.py", "scripts/tool.py lists files. Check: `{b}`", "tool"),
    ("`scripts/tool.py`", "scripts/tool.py lists files. Check: `{b}` (that check is red today)", "tool"),
], ids=["a bare name", "no file named", "a label in the list", "the word check twice"])
def test_a_part_that_says_less_keeps_its_files_and_its_test(fake_repo, write_config, run_prd_split, files, part, check):
    _bootstrap(fake_repo, write_config)
    _git_repo(fake_repo)
    run = "python3 -m pytest -q tests/test_{}.py"
    text = (f"## Definition of Ready\n\n- **Files:** {files}\n- **Check:** `{run.format('a')}`\n- **Parts:**\n"
            f"- [x] Part 1: scripts/tool.py prints text. Check: `{run.format('a')}`\n"
            f"- [ ] Part 2: {part.format(b=run.format('tool'))}\n")
    result = run_prd_split(fake_repo, "--from-linear", "ASK-999", "--from-diff", "HEAD", "--linear-json",
                           _payload(fake_repo, description=text))
    assert result.returncode == 0, result.stderr
    front = (fake_repo / ".prd-os/issues/ASK-999.md").read_text().split("\n---\n", 1)[0]
    assert _listed(front, "allowed_files") == ["scripts/tool.py", "tests/test_tool.py"]
    assert _listed(front, "required_checks") == [run.format(check)]


# ASK-3829: a ticket for page look, content, data or notes asks for no test.
PAGE_DOR = """## Definition of Ready
- **Outcome:** the page says what it is about.
- **Files:** `site/a.html`, `site/a.css`{more}
- **Check:** {check}
"""


@pytest.mark.parametrize("built", [False, True], ids=["before the build", "from the diff"])
@pytest.mark.parametrize("more, check, fresh, code", [
    ("", "it opens, no test", True, 0),
    ("", "it opens, no test", False, 2),
    ("", "`python3 -m pytest -q site/tests/test_a.py`", True, 0),       # the kind decides, not a test that a model added
    (", `site/js/steps.js`", "it opens, no test", True, 2),        # a script beside the page needs its test
    ("", "`python3 -m pytest -q tests/test_tool.py`", True, "kept"),    # a test that is there guards the page (review of PR 1955)
])
def test_a_page_ticket_gets_no_test(fake_repo, write_config, run_prd_split, monkeypatch, built, more, check, fresh, code):
    script = "q-system/.q-system/scripts/change-size.py"
    monkeypatch.setenv("KIPI_SIZE_CLASSIFIER", str(REPO_ROOT / script))
    (fake_repo / "tests").mkdir(exist_ok=True); (fake_repo / "tests/test_tool.py").write_text("")
    (fake_repo / script).parent.mkdir(parents=True)
    (fake_repo / script).write_text("--opens" if fresh else "an older copy, that cannot run the check")
    _bootstrap(fake_repo, write_config)
    git = lambda *a: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=fake_repo, check=True)
    git("init", "-q"); git("add", "-A"); git("commit", "-qm", "base")
    args = ["--from-linear", "ASK-999"]
    if built:
        for rel in ["site/a.html", "site/a.css"] + ["site/js/steps.js"] * bool(more):
            (fake_repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (fake_repo / rel).write_text("<h1>a</h1>\n")
        git("add", "-A"); git("commit", "-qm", "page")
        args += ["--from-diff", "HEAD~1"]
    r = run_prd_split(fake_repo, *args, "--linear-json",
                      _payload(fake_repo, description=PAGE_DOR.format(more=more, check=check)))
    if code == "kept":
        assert _listed((fake_repo / ".prd-os/issues/ASK-999.md").read_text(), "required_checks") == [check.strip("`")]
        return
    assert r.returncode == code, r.stdout + r.stderr
    if code == 0:
        text = (fake_repo / ".prd-os/issues/ASK-999.md").read_text()
        assert "change-size.py --opens site/a.html site/a.css\n" in text and "pytest" not in text, text
