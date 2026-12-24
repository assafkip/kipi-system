#!/usr/bin/env python3
"""ASK-1873: prove each merge-line decision with a test that can fail.

The seven mutants named by the issue each have one case here: another tree,
a red answer, an unreadable answer, a random red, a moved main, a report that
writes, and a revert that is pushed or tried in the working repository.
"""
from __future__ import annotations

import importlib.util
import io
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("merge_line", SCRIPTS / "merge_line.py")
merge_line = importlib.util.module_from_spec(spec)
sys.modules["merge_line"] = merge_line
spec.loader.exec_module(merge_line)

NOW = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)


def _run(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, check=True, text=True,
                          capture_output=True).stdout.strip()


def _git_repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _run(repo, "init", "-q", "-b", "main")
    _run(repo, "config", "user.name", "t")
    _run(repo, "config", "user.email", "t@t.invalid")
    (repo / "base.txt").write_text("base\n")
    _run(repo, "add", "-A")
    _run(repo, "commit", "-q", "-m", "base")
    _run(repo, "checkout", "-q", "-b", "change")
    (repo / "change.txt").write_text("change\n")
    _run(repo, "add", "-A")
    _run(repo, "commit", "-q", "-m", "change")
    _run(repo, "checkout", "-q", "main")
    _run(repo, "merge", "-q", "--no-ff", "change", "-m", "merge change")
    return repo, _run(repo, "rev-parse", "HEAD")


def _green(tree="abc", **extra):
    run = {
        "tree": tree,
        "conclusion": "success",
        "completed_at": NOW.isoformat(),
        "databaseId": 42,
        "url": "https://example.invalid/runs/42",
    }
    run.update(extra)
    return run


def test_another_tree_is_not_already_tested():
    assert merge_line.already_tested("the-tree-on-main", [_green("another-tree")], now=NOW) is None


def test_a_red_check_is_not_reused_even_with_the_same_tree():
    red = _green("same-tree", conclusion="failure")
    assert merge_line.already_tested("same-tree", [red], now=NOW) is None


def test_an_unreadable_answer_gets_the_full_check():
    assert merge_line.already_tested("tree", [{"tree": "tree", "conclusion": "success"}], now=NOW) is None
    assert merge_line.already_tested("tree", [{"conclusion": "success", "completed_at": NOW.isoformat()}], now=NOW) is None
    assert merge_line.read_tested_tree_answer({"not": "a tree"}) is None


def test_a_green_older_than_seven_days_gets_the_full_check():
    old = _green("tree", completed_at=(NOW - timedelta(days=8)).isoformat())
    assert merge_line.already_tested("tree", [old], now=NOW) is None
    recent = _green("tree", completed_at=(NOW - timedelta(days=6)).isoformat())
    assert merge_line.already_tested("tree", [recent], now=NOW) is recent


def test_the_newest_readable_green_run_is_named():
    older = _green("tree", databaseId=1, url="https://example.invalid/runs/1",
                   completed_at=(NOW - timedelta(hours=2)).isoformat())
    newer = _green("tree", databaseId=2, url="https://example.invalid/runs/2",
                   completed_at=(NOW - timedelta(hours=1)).isoformat())
    # Input order is the API's newest-first order; the caller owns that order.
    found = merge_line.already_tested("tree", [newer, older], now=NOW)
    assert merge_line.run_id(found) == "2"
    assert merge_line.run_url(found).endswith("/2")


def test_a_random_red_counts_for_neither_road():
    verdict = merge_line.classify_red("failure", "success")
    assert verdict == {"red": True, "random_red": True, "break": False, "would_catch": False}
    record = merge_line.build_record(
        repo="assafkip/kipi-system", merge_sha="abc", merged_at=NOW.isoformat(),
        base_sha="base", parent_sha="new-main",
        validate_run=_green("tree", conclusion="failure"),
        rerun=_green("tree", conclusion="success"),
        check_minutes=10, changes_together=2, changes_on_broken_main=4,
        minutes_to_green=3,
    )
    summary = merge_line.summarize([record], now=NOW)
    assert summary["breaks"] == 0
    assert summary["breaks_line_would_have_caught"] == 0
    assert summary["red_main_minutes"] == 0
    assert summary["changes_hit"] == 0
    assert summary["line_wait_minutes"] == 0
    assert len(summary["random_reds"]) == 1


def test_red_twice_is_a_break_the_line_would_have_caught():
    verdict = merge_line.classify_red("failure", "failure")
    assert verdict["break"] is True
    assert verdict["would_catch"] is True
    assert verdict["random_red"] is False


def test_a_moved_main_is_not_read_as_unmoved():
    assert merge_line.main_moved("the-base-at-check-start", "a-later-main") is True
    assert merge_line.main_moved("same-base", "same-base") is False
    assert merge_line.main_moved(None, "main") is True
    assert merge_line.would_have_waited(18.4, moved=True, changes_together=1) == 18.4
    assert merge_line.would_have_waited(18.4, moved=False, changes_together=1) == 0


def test_the_report_writes_nothing_and_only_reads_the_given_records(tmp_path, monkeypatch, capsys):
    record = merge_line.build_record(
        repo="assafkip/kipi-system", merge_sha="abc", merged_at=NOW.isoformat(),
        base_sha="base", parent_sha="base",
        validate_run=_green("tree", conclusion="success"), check_minutes=10,
    )
    source = tmp_path / "records.jsonl"
    merge_line.append_record(source, record)

    def no_process(*args, **kwargs):
        raise AssertionError(f"the report started a process: {args!r}")

    monkeypatch.setattr(merge_line.subprocess, "run", no_process)
    rc = merge_line.main(["report", "--days", "7", "--records", str(source), "--dry-run"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "merges: 1" in out
    assert "breaks: 0" in out
    assert "minutes waited by the line:" in out


def test_revert_is_only_tried_in_a_copy_and_nothing_is_pushed(tmp_path, monkeypatch):
    repo, merge_sha = _git_repo(tmp_path)
    real_run = subprocess.run
    calls = []

    def recording_run(argv, *args, **kwargs):
        calls.append((list(argv), kwargs.get("cwd")))
        return real_run(argv, *args, **kwargs)

    monkeypatch.setattr(merge_line.subprocess, "run", recording_run)
    assert merge_line.probe_revert(repo, merge_sha) is True
    assert calls, "the probe must run git"
    assert not [c for c in calls if "push" in c[0]]
    revert_calls = [c for c in calls if "revert" in c[0]]
    assert revert_calls
    assert all(cwd and Path(cwd) != repo for _, cwd in revert_calls)


def test_a_conflicting_revert_is_not_reported_as_clean(tmp_path):
    repo, merge_sha = _git_repo(tmp_path)
    (repo / "change.txt").write_text("main moved on\n")
    _run(repo, "add", "-A")
    _run(repo, "commit", "-q", "-m", "later change")
    assert merge_line.probe_revert(repo, merge_sha) is False


def test_the_replay_names_three_public_collisions_only():
    replay = merge_line.replay_collisions()
    assert len(replay) == 3
    assert {item["id"] for item in replay} == {"collision-1", "collision-2", "collision-3"}
    text = json.dumps(replay).lower()
    assert "chief" not in text
    assert "consulting" not in text
    assert all(item["caught_by_line"] for item in replay)


def test_the_record_has_the_line_and_the_cheap_road():
    record = merge_line.build_record(
        repo="assafkip/kipi-system", merge_sha="abc", merged_at=NOW.isoformat(),
        base_sha="base", parent_sha="later", tested_tree="tree",
        validate_run=_green("tree", conclusion="failure"),
        rerun=_green("tree", conclusion="failure"),
        check_minutes=20, changes_together=8, changes_on_broken_main=3,
        minutes_to_green=4, revert_is_clean=True,
    )
    assert record["line"]["main_moved"] is True
    assert record["line"]["changes_together"] == 8
    assert record["line"]["would_catch"] is True
    assert record["cheap"]["minutes_to_green"] == 4
    assert record["cheap"]["changes_on_broken_main"] == 3
    assert record["cheap"]["revert_clean"] is True
    assert record["random_red"] is False
    assert record["break"] is True


def test_an_artifact_that_cannot_be_read_does_not_skip_the_check():
    import io
    import zipfile

    run = {"databaseId": 7, "conclusion": "success", "createdAt": NOW.isoformat()}
    calls = []

    def reply(argv, **kwargs):
        calls.append(argv)
        if argv[:3] == ["gh", "run", "list"]:
            return subprocess.CompletedProcess(argv, 0, stdout=json.dumps([run]), stderr="")
        if argv[:2] == ["gh", "api"] and argv[2].endswith("/artifacts"):
            return subprocess.CompletedProcess(
                argv, 0,
                stdout=json.dumps({"artifacts": [{"id": 9, "name": merge_line.TREE_ARTIFACT}]}),
                stderr="")
        if argv[:2] == ["gh", "api"] and argv[2].endswith("/artifacts/9/zip"):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as archive:
                archive.writestr("tested-tree.json", "{not json")
            return subprocess.CompletedProcess(argv, 0, stdout=buf.getvalue(), stderr=b"")
        raise AssertionError(argv)

    assert merge_line.find_tested_green("owner/repo", "tree", now=NOW, runner=reply) is None

    def valid(argv, **kwargs):
        if argv[:3] == ["gh", "run", "list"]:
            return subprocess.CompletedProcess(argv, 0, stdout=json.dumps([run]), stderr="")
        if argv[:2] == ["gh", "api"] and argv[2].endswith("/artifacts"):
            return subprocess.CompletedProcess(
                argv, 0,
                stdout=json.dumps({"artifacts": [{"id": 9, "name": merge_line.TREE_ARTIFACT}]}),
                stderr="")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as archive:
            archive.writestr("tested-tree.json", json.dumps({"tree": "tree"}))
        return subprocess.CompletedProcess(argv, 0, stdout=buf.getvalue(), stderr=b"")

    found = merge_line.find_tested_green("owner/repo", "tree", now=NOW, runner=valid)
    assert found is not None
    assert found["tree"] == "tree"
    assert merge_line.run_id(found) == "7"


def test_the_workflows_skip_only_on_proof_and_never_publish_a_rule_status():
    root = Path(__file__).resolve().parents[4]
    validate = (root / ".github/workflows/validate.yml").read_text()
    merge_line_wf = (root / ".github/workflows/merge-line.yml").read_text()

    assert "merge_line.py already-tested" in validate
    assert "if: github.event_name == 'push'" in validate
    assert "Name the green run that already tested this tree" in validate
    assert "needs.plan.outputs.skip == 'true'" in validate
    assert "merge-line-tested-tree" in validate
    # The PR answer must be recorded even when validate is red.
    assert "if: always() && github.event_name == 'pull_request'" in validate

    assert "workflow_call:" in merge_line_wf
    assert "github.workflow_sha" in merge_line_wf
    assert "statuses: write" not in merge_line_wf
    assert "pull-requests: write" not in merge_line_wf
    assert "contents: write" not in merge_line_wf
    assert "git push" not in merge_line_wf
    assert "gh pr comment" not in merge_line_wf
    assert "gh pr create" not in merge_line_wf


def test_reusable_workflow_uses_the_called_workflow_repository_and_sha():
    root = Path(__file__).resolve().parents[4]
    text = (root / ".github/workflows/merge-line.yml").read_text()
    assert "repository: ${{ github.workflow_repository }}" in text
    assert "ref: ${{ github.workflow_sha }}" in text
    assert "job.workflow_repository" not in text
    assert "job.workflow_sha" not in text


def test_the_revert_checkout_tracks_the_latest_default_branch():
    root = Path(__file__).resolve().parents[4]
    text = (root / ".github/workflows/merge-line.yml").read_text()
    assert "ref: ${{ github.event.repository.default_branch || 'main' }}" in text


def test_pr_merge_answer_names_the_target_parent_as_its_base(tmp_path):
    repo, merge_sha = _git_repo(tmp_path)
    parents = _run(repo, "show", "-s", "--format=%P", merge_sha).split()
    assert len(parents) == 2
    answer = merge_line.tested_tree_record(repo, merge_sha)
    assert answer["base_sha"] == parents[0]
    assert answer["base_sha"] != parents[1]
    assert answer["base_tree"] == merge_line.tree_for_commit(repo, parents[0])


def test_reused_green_wait_uses_the_run_start_not_the_artifact_write(tmp_path, monkeypatch):
    repo, merge_sha = _git_repo(tmp_path)
    started = NOW - timedelta(minutes=20)
    finished = NOW
    monkeypatch.setattr(merge_line, "_github_commit", lambda repo, sha: {
        "commit": {"committer": {"date": finished.isoformat()}},
        "parents": [{"sha": "new-main"}],
    })
    monkeypatch.setattr(merge_line, "_wait_for_validate", lambda *args, **kwargs: None)
    monkeypatch.setattr(merge_line, "find_tested_green", lambda *args, **kwargs: {
        "tree": "tree",
        "base_sha": "old-base",
        "created_at": finished.isoformat(),
        "createdAt": started.isoformat(),
        "updatedAt": finished.isoformat(),
        "conclusion": "success",
        "databaseId": 42,
        "url": "https://example.invalid/runs/42",
    })
    out = tmp_path / "record.jsonl"
    rc = merge_line.main([
        "record", "--repo", "owner/repo", "--repo-dir", str(repo),
        "--sha", merge_sha, "--out", str(out),
    ])
    assert rc == 0
    record = json.loads(out.read_text())
    assert record["line"]["wait_minutes"] == 20.0


def test_report_discovery_reads_past_one_hundred_runs(tmp_path):
    runs = [{"databaseId": number} for number in range(1, 102)]

    def runner(argv, **kwargs):
        if argv[:3] == ["gh", "run", "list"]:
            limit = int(argv[argv.index("--limit") + 1])
            return subprocess.CompletedProcess(
                argv, 0, stdout=json.dumps(runs[:limit]), stderr="")
        if argv[:3] == ["gh", "run", "download"]:
            rid = argv[3]
            target = Path(argv[argv.index("--dir") + 1])
            target.mkdir(parents=True, exist_ok=True)
            (target / f"{rid}.jsonl").write_text(json.dumps({"merge_sha": rid}) + "\n")
            return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")
        raise AssertionError(argv)

    records = merge_line._discover_records("owner/repo", 7, NOW, runner=runner)
    assert len(records) == 101


def test_report_api_failure_is_not_a_clean_empty_report(monkeypatch, capsys):
    monkeypatch.setattr(merge_line, "_gh_json", lambda *args, **kwargs: None)
    rc = merge_line.main(["report", "--days", "7", "--repo", "owner/repo"])
    captured = capsys.readouterr()
    assert rc != 0
    assert "merges:" not in captured.out
    assert "report" in captured.err.lower()


def test_report_download_failure_is_not_a_partial_report(monkeypatch, capsys):
    monkeypatch.setattr(
        merge_line, "_gh_json", lambda *args, **kwargs: [{"databaseId": 1}])
    monkeypatch.setattr(
        merge_line, "_gh",
        lambda args, **kwargs: subprocess.CompletedProcess(
            args, 1, stdout="", stderr="artifact unavailable"))
    rc = merge_line.main(["report", "--days", "7", "--repo", "owner/repo"])
    captured = capsys.readouterr()
    assert rc != 0
    assert "merges:" not in captured.out
    assert "report" in captured.err.lower()


def test_a_failed_recording_run_is_not_a_clean_empty_report(monkeypatch, capsys):
    backend = [{"databaseId": 88, "conclusion": "failure", "status": "completed"}]

    def runner(argv, **kwargs):
        if argv[:3] == ["gh", "run", "list"]:
            status = (argv[argv.index("--status") + 1]
                      if "--status" in argv else "completed")
            if status == "success":
                shown = [run for run in backend
                         if run["conclusion"] == "success"]
            elif status == "completed":
                shown = [run for run in backend if run["status"] == "completed"]
            else:
                shown = list(backend)
            return subprocess.CompletedProcess(
                argv, 0, stdout=json.dumps(shown), stderr="")
        if argv[:3] == ["gh", "run", "download"]:
            return subprocess.CompletedProcess(
                argv, 1, stdout="", stderr="no record artifact on a failed run")
        raise AssertionError(argv)

    monkeypatch.setattr(merge_line.subprocess, "run", runner)
    rc = merge_line.main(["report", "--days", "7", "--repo", "owner/repo"])
    captured = capsys.readouterr()
    assert rc != 0
    assert "merges:" not in captured.out
    assert "report" in captured.err.lower()


def test_revert_probe_uses_latest_main_when_the_checkout_is_historical(tmp_path):
    repo, merge_sha = _git_repo(tmp_path)
    (repo / "change.txt").write_text("main moved on\n")
    _run(repo, "add", "-A")
    _run(repo, "commit", "-q", "-m", "later main change")
    _run(repo, "checkout", "-q", "--detach", merge_sha)
    assert merge_line.probe_revert(repo, merge_sha) is False


def test_overlapping_breaks_share_one_red_interval_and_one_change_count():
    started = NOW - timedelta(minutes=60)
    first = merge_line.build_record(
        repo="owner/repo", merge_sha="first", merged_at=started.isoformat(),
        base_sha="base", parent_sha="base",
        validate_run=_green(conclusion="failure"),
        rerun=_green(conclusion="failure"),
    )
    second = merge_line.build_record(
        repo="owner/repo", merge_sha="second",
        merged_at=(started + timedelta(minutes=10)).isoformat(),
        base_sha="base", parent_sha="base",
        validate_run=_green(conclusion="failure"),
        rerun=_green(conclusion="failure"),
    )
    green = merge_line.build_record(
        repo="owner/repo", merge_sha="green", merged_at=NOW.isoformat(),
        base_sha="base", parent_sha="base",
        validate_run=_green(conclusion="success"),
    )
    summary = merge_line.summarize([first, second, green], now=NOW)
    assert summary["red_main_minutes"] == 60.0
    assert summary["changes_hit"] == 2