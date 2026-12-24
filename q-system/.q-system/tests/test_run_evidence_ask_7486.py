#!/usr/bin/env python3
"""A run that ends without a PR leaves its repo, branch, tree and output (ASK-7486, ASK-7536).

The worker's side, a real run with a stub agent, is RUN 3 of
scripts/test/test-linear-worker-already-done.sh."""
import json
import pathlib
import subprocess
import sys

LEDGER = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "attempts-ledger.py"


def record(tmp_path, output, status="## sana/ask-1\n"):
    ledger, out, st = tmp_path / "ledger.json", tmp_path / "run.out", tmp_path / "run.status"
    if output is not None:
        out.write_text(output, encoding="utf-8")
    st.write_text(status, encoding="utf-8")
    subprocess.run([sys.executable, str(LEDGER), str(ledger), "record-run", "ASK-1", "/repos/one", "sana/ask-1",
                    str(st), str(out)], check=True, capture_output=True, text=True)
    out.unlink(missing_ok=True)
    return json.loads(ledger.read_text())["ASK-1"]


def test_the_row_names_the_repo_the_branch_the_tree_and_the_output(tmp_path):
    row = record(tmp_path, "I edited the file but could not open a PR.\n")
    assert (row["repo"], row["branch"]) == ("/repos/one", "sana/ask-1")
    assert (row["git_status"], row["transcript"]) == ("## sana/ask-1\n", "I edited the file but could not open a PR.\n")
    assert row["run_recorded_at"]


def test_a_retry_replaces_the_evidence_and_keeps_the_rest_of_the_row(tmp_path):
    (tmp_path / "ledger.json").write_text(json.dumps({"ASK-1": {"count": 2, "why": "w"}}))
    record(tmp_path, "first\n")
    row = record(tmp_path, "second\n")
    assert (row["transcript"], row["count"], row["why"]) == ("second\n", 2, "w")


def test_only_the_end_of_a_long_output_is_kept(tmp_path):
    row = record(tmp_path, "START" + "x" * 50_000 + "why it stopped")
    assert row["transcript"].endswith("why it stopped") and "START" not in row["transcript"]
    assert len(row["transcript"]) == 4000


def test_an_output_that_cannot_be_read_does_not_cost_the_branch(tmp_path):
    row = record(tmp_path, None)
    assert (row["branch"], row["transcript"]) == ("sana/ask-1", "")
