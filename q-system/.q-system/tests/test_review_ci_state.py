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
    assert f"{CHANGED[1]}: not in this record" in out, "it must not look tested, and not like left out"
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


def test_a_run_that_failed_before_its_first_job_is_red(tmp_path):
    out, _ = ask(tmp_path, [check("verify")], [run(name="Verify"), {**run(8), "conclusion": "startup_failure"}])
    assert state(out) == ["red"]
    assert "Skeleton Validation" in out


@pytest.mark.parametrize("cancelled, says", [(6, "green"), (9, "red")])
def test_only_the_newest_run_of_a_workflow_counts(tmp_path, cancelled, says):
    """An edit of the pull request cancels the run before it. GitHub gives the newest run first."""
    rows = sorted([run(7), {**run(cancelled), "conclusion": "cancelled"}], key=lambda r: -r["id"])
    out, _ = ask(tmp_path, [check("validate")], rows)
    assert state(out) == [says]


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
OLD = ("Run only the test files the PR adds or changes, plus the files that import a changed module "
       "(find them with grep), passed by path. The whole suite runs in CI, not here:")


def order(tmp, context, answer):
    """The "Test runs" part of the order a reader gets, built by the script's own lines."""
    text = AGENT.read_text()
    rule = re.search(r"(?ms)^TEST_RULE=.*?(?=^# The delta round's instructions)", text).group(0)
    prompt = re.search(r'(?ms)^PROMPT="You are reviewing pull request.*?^END FINDINGS"$', text).group(0)
    stub = "import sys\n" + (f"print({answer!r}); print(sys.argv[1:])" if answer else "sys.exit(1)")
    (tmp / "review-ci-state.py").write_text(stub)
    env = {"PATH": os.environ["PATH"], "SCRIPT_DIR": str(tmp), "PR_CONTEXT_DIR": str(tmp), "HEAD_SHA": SHA,
           "REVIEW_SLUG": "o/r", "STATUS_CONTEXT": context}
    whole = subprocess.check_output(["bash", "-c", rule + prompt + '\nprintf "%s|DELTA|%s" "$PROMPT" "$DELTA_TESTS"'],
                                    text=True, env=env)
    head, delta = whole.split("|DELTA|")
    return " ".join(head.split("## Test runs", 1)[1].split("## Output", 1)[0].split()), " ".join(delta.split())


@pytest.mark.parametrize("word", ["green", "running", "red"])
def test_the_second_reader_gets_githubs_results(tmp_path, word):
    said, delta = order(tmp_path, "kipi/codex-approved", f"State: {word}.")
    assert f"State: {word}." in said and f"'--repo', 'o/r', '--sha', '{SHA}'" in said
    assert "do not run it again" in said and "Run only what GitHub cannot" in said
    assert "Judge a time limit" in said and "on GitHub's seconds only" in said
    assert f"{tmp_path}/ci-tests.txt" in said and "The whole suite runs in CI" in said
    assert "Run only the test files" not in said + delta, "two rules that disagree"


@pytest.mark.parametrize("answer", ["State: not known.", None])
def test_without_an_answer_the_second_reader_keeps_the_old_rule(tmp_path, answer):
    said, delta = order(tmp_path, "kipi/codex-approved", answer)
    assert said.startswith(OLD) and delta.startswith("Run only the test files the delta")


def test_the_first_reader_keeps_its_order(tmp_path):
    said, delta = order(tmp_path, "kipi/reviewer-approved", "State: green.")
    assert said.startswith(OLD) and "GitHub" not in said
    assert delta.startswith("Run only the test files the delta")
