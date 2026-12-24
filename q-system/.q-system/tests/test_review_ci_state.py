"""review-ci-state.py (ASK-7973): what GitHub says about the tests of ONE commit, for the reader.

`gh` is a stub on PATH that answers from tmp_path. The answers have the shape GitHub gave for
PR 1576 at bb549066f on 2026-12-24 (check-runs, actions/runs, artifacts, and the zip of the
tests-ran record), cut to the fields that exist there. No network, no live path.
"""
import io
import json
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
STATE = SCRIPTS / "review-ci-state.py"
AGENT = SCRIPTS / "pr-review-agent.sh"
SHA, OTHER = "a" * 40, "b" * 40
CHANGED = ["q-system/.q-system/tests/test_one.py", "q-system/.q-system/tests/test_new.py", "README.md"]

# Answers by the start of the path that was asked for; an absent one is an error, as gh gives it.
STUB = """#!/usr/bin/env python3
import os, pathlib, sys
box = pathlib.Path(os.environ["BOX"])
path = [a for a in sys.argv[2:] if a.startswith("repos/")][0]
with open(box / "asked", "a") as f: f.write(path + "\\n")
kind = ("zip" if path.endswith("/zip") else "artifacts" if "/artifacts" in path
        else "runs" if "/actions/runs?" in path else "checks" if "/check-runs" in path else "none")
answer = box / kind
if not answer.exists():
    sys.exit("gh: HTTP 502")
sys.stdout.buffer.write(answer.read_bytes())
"""


def check(name, conclusion="success", status="completed", sha=SHA):
    return {"name": name, "status": status, "conclusion": conclusion if status == "completed" else None,
            "head_sha": sha, "started_at": "2026-12-24T06:38:40Z",
            "completed_at": "2026-12-24T06:48:40Z" if status == "completed" else None}


def run(rid=7, status="completed", sha=SHA, name="Skeleton Validation"):
    return {"id": rid, "name": name, "status": status, "head_sha": sha, "event": "pull_request"}


def row(path, state="ran", seconds=38.0):
    return {"path": path, "seconds": seconds, "limit": 196, "state": state}


def ask(tmp, checks=None, runs=None, rows=None, files=CHANGED):
    box, stub = tmp / "box", tmp / "stub"
    box.mkdir(), stub.mkdir()
    (stub / "gh").write_text(STUB)
    (stub / "gh").chmod(0o755)
    if checks is not None:
        (box / "checks").write_text(json.dumps({"total_count": len(checks), "check_runs": checks}))
    if runs is not None:
        (box / "runs").write_text(json.dumps({"total_count": len(runs), "workflow_runs": runs}))
    arts = []
    if rows is not None:
        arts = [{"id": 9, "name": "tests-ran", "expired": False}]
        z = io.BytesIO()
        with zipfile.ZipFile(z, "w") as f:
            f.writestr("tests-ran.json", json.dumps({"base": "origin/main", "rows": rows}))
        (box / "zip").write_bytes(z.getvalue())
    (box / "artifacts").write_text(json.dumps({"artifacts": arts}))
    (tmp / "files").write_text("\n".join(files) + "\n")
    r = subprocess.run([sys.executable, str(STATE), "--repo", "o/r", "--sha", SHA, "--files-from", str(tmp / "files"),
                        "--record-out", str(tmp / "record")],
                       env={**os.environ, "PATH": f"{stub}:{os.environ['PATH']}", "BOX": str(box)},
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    asked = (box / "asked").read_text() if (box / "asked").exists() else ""
    return r.stdout, asked


def state(text):
    return re.findall(r"^State: (.*?)(?:\.|$)", text, re.M)


def test_green_names_each_changed_test_with_its_seconds(tmp_path):
    out, asked = ask(tmp_path, [check("validate"), check("verify")], [run()],
                     [row(CHANGED[0]), row("q-system/.q-system/tests/test_far.py", seconds=580.2)])
    assert state(out) == ["green"]
    assert f"{CHANGED[0]}: passed, 38.0 s" in out
    assert f"{CHANGED[1]}: GitHub did not run it on this commit" in out, "a test nobody ran must not look tested"
    assert "README.md" not in out
    assert "test_far.py: passed, 580.2 s" in (tmp_path / "record").read_text()
    assert "test_far.py" not in out, "the whole record belongs in the file, not in the prompt"
    assert SHA in out and "/pulls/" not in asked, "the state is asked by commit, never by change number"


def test_a_running_check_is_running(tmp_path):
    out, _ = ask(tmp_path, [check("plan"), check("tests (1)", status="in_progress")], [run(status="in_progress")])
    assert state(out) == ["running"]


def test_a_run_whose_last_job_has_no_row_yet_is_running(tmp_path):
    """GitHub makes the row of `validate` only when the jobs before it end. In that gap every
    row is a success and nothing is tested yet."""
    out, _ = ask(tmp_path, [check("plan")], [run(status="in_progress")])
    assert state(out) == ["running"]


@pytest.mark.parametrize("how", ["failure", "cancelled", "timed_out", "startup_failure", "action_required"])
def test_a_failed_check_is_red_and_named(tmp_path, how):
    out, _ = ask(tmp_path, [check("verify"), check("validate", how)], [run()], [row(CHANGED[0], "failed")])
    assert state(out) == ["red"]
    assert "validate" in out and f"{CHANGED[0]}: FAILED" in out


@pytest.mark.parametrize("missing", ["checks", "runs", "both", "empty"])
def test_no_answer_is_not_known_and_never_green(tmp_path, missing):
    checks = None if missing in ("checks", "both") else [] if missing == "empty" else [check("validate")]
    runs = None if missing in ("runs", "both") else [] if missing == "empty" else [run()]
    out, _ = ask(tmp_path, checks, runs)
    assert state(out) == ["not known"]


def test_the_rows_of_another_commit_do_not_count(tmp_path):
    out, _ = ask(tmp_path, [check("validate", sha=OTHER)], [run(sha=OTHER)], [row(CHANGED[0])])
    assert state(out) == ["not known"]
    assert "passed" not in out


def test_the_reviewers_own_checks_do_not_count(tmp_path):
    """The hosted reviewer runs this inside GitHub; counted, it would wait on itself."""
    out, _ = ask(tmp_path, [check("validate"), check("reviewer-hosted", status="in_progress")],
                 [run(), run(8, "in_progress", name="Reviewer Hosted")], [row(CHANGED[0])])
    assert state(out) == ["green"]


def test_green_without_a_record_says_that_no_test_is_named(tmp_path):
    out, _ = ask(tmp_path, [check("validate")], [run()])
    assert state(out) == ["green"]
    assert "passed" not in out and "no record" in out


# --- the wiring in pr-review-agent.sh ---

def test_part():
    """The "Test runs" part of the text the reader gets, as bash builds it."""
    block = re.search(r'(?ms)^PROMPT="You are reviewing pull request.*?^END FINDINGS"$', AGENT.read_text()).group(0)
    env = {"PATH": os.environ["PATH"], "CI_STATE_TEXT": "State: THE-STATE-TEXT", "PR_CONTEXT_DIR": "/ctx"}
    whole = subprocess.check_output(["bash", "-c", block + '\nprintf "%s" "$PROMPT"'], text=True, env=env)
    return whole.split("## Test runs", 1)[1].split("## Output", 1)[0]


test_part.__test__ = False


def test_the_reader_gets_the_state_and_the_rule():
    said = " ".join(test_part().split())
    assert "State: THE-STATE-TEXT" in said
    assert "/ctx/ci-tests.txt" in said
    for need in ("do not run it again", "to prove a finding", "90 seconds", "still running", "not known"):
        assert need in said, need


def test_the_state_is_asked_for_the_commit_under_review_before_the_prompt():
    text = AGENT.read_text()
    call = re.search(r'(?s)CI_STATE_TEXT="\$\(python3 "\$SCRIPT_DIR/review-ci-state\.py".*?\)"', text)
    assert call and '--sha "$HEAD_SHA"' in call.group(0) and '--repo "$REVIEW_SLUG"' in call.group(0)
    assert call.start() < text.index('PROMPT="You are reviewing pull request')
    assert re.search(r'CI_STATE_TEXT="State: not known', text), "a script that dies must not leave the state empty"
