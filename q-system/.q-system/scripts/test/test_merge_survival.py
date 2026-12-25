#!/usr/bin/env python3
"""merge-survival.py tests (ASK-6625). Every git history is a throwaway repo in
tmp_path; every PR list is a --prs-json fixture. Nothing reads gh or the live
repo: under pytest a live gh read is refused by the script itself.

Red before ASK-6625: merge-survival.py did not exist, so every test failed.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent
SCRIPT = SCRIPTS / "merge-survival.py"
RUNNER = SCRIPTS / "weekly-improve.sh"
NOW = "2026-12-13T12:00:00+00:00"  # a Sunday; its ISO week starts 2026-12-07


def _git(repo, *args, when=None):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t.invalid",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t.invalid")
    if when:
        env.update(GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=when)
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _commit(repo, msg, when):
    _git(repo, "commit", "--allow-empty", "-q", "-m", msg, when=when)
    return _git(repo, "rev-parse", "HEAD")


def _repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _commit(repo, "root", "2026-11-01T00:00:00+00:00")
    return repo


def _pr(n, branch, title, sha, when):
    return {"number": n, "headRefName": branch, "title": title, "mergedAt": when,
            "mergeCommit": {"oid": sha} if sha else None}


def _run(tmp_path, repo, prs, *extra):
    pj = tmp_path / "prs.json"
    pj.write_text(json.dumps(prs))
    return subprocess.run([sys.executable, str(SCRIPT), "--repo", str(repo), "--git-ref", "main",
                           "--prs-json", str(pj), "--now", NOW, "--weeks", "2", "--json", *extra],
                          capture_output=True, text=True)


def _week(out, week):
    return next(w for w in json.loads(out)["weeks"] if w["week"] == week)


def test_known_revert_drops_survival_below_100(tmp_path):
    repo = _repo(tmp_path)
    a = _commit(repo, "feat: x (ASK-1) (#1)", "2026-12-08T10:00:00+00:00")
    b = _commit(repo, "fix: y (ASK-2) (#2)", "2026-12-08T11:00:00+00:00")
    r = _commit(repo, f'Revert "feat: x (ASK-1) (#1)" (#3)\n\nThis reverts commit {a}.', "2026-12-09T10:00:00+00:00")
    prs = [_pr(1, "sana/ask-1-x", "feat: x (ASK-1)", a, "2026-12-08T10:00:00Z"),
           _pr(2, "sana/ask-2-y", "fix: y (ASK-2)", b, "2026-12-08T11:00:00Z"),
           _pr(3, "revert-1", 'Revert "feat: x (ASK-1)"', r, "2026-12-09T10:00:00Z")]
    res = _run(tmp_path, repo, prs)
    assert res.returncode == 0, res.stderr
    w = _week(res.stdout, "2026-12-07")
    assert w["merged"] == 2 and w["reverted"] == [1] and w["survived"] == 1 and w["rate"] == 0.5, w
    assert w["no_revert_rate"] == 0.5, w


def test_revert_found_by_sha_alone(tmp_path):
    """GitHub's revert-button body: only the sha names the target."""
    repo = _repo(tmp_path)
    a = _commit(repo, "feat: x (#1)", "2026-12-08T10:00:00+00:00")
    _commit(repo, f"undo the gate\n\nThis reverts commit {a[:10]}.", "2026-12-09T10:00:00+00:00")
    res = _run(tmp_path, repo, [_pr(1, "sana/x", "feat: x", a, "2026-12-08T10:00:00Z")])
    assert _week(res.stdout, "2026-12-07")["reverted"] == [1]


def test_clean_history_is_100_and_empty_week_is_na(tmp_path):
    repo = _repo(tmp_path)
    a = _commit(repo, "feat: x (#1)", "2026-12-08T10:00:00+00:00")
    res = _run(tmp_path, repo, [_pr(1, "sana/x", "feat: x", a, "2026-12-08T10:00:00Z")])
    out = json.loads(res.stdout)
    assert _week(res.stdout, "2026-12-07")["rate"] == 1.0
    prior = _week(res.stdout, "2026-11-30")
    assert prior["merged"] == 0 and prior["rate"] is None, "an empty week is n/a, never 0% or 100%"
    text = subprocess.run([sys.executable, str(SCRIPT), "--repo", str(repo), "--git-ref", "main",
                           "--prs-json", str(tmp_path / "prs.json"), "--now", NOW, "--weeks", "2"],
                          capture_output=True, text=True).stdout
    assert "2026-11-30       0         0        0         0   n/a        n/a" in text, text
    assert "re-fixed is an upper bound" in text, "the caveat travels with the number"
    assert "sources: --prs-json" in text and "git log main @" in text, "the report names its sources"
    assert out["reopened"] == "not measured"


def test_non_fleet_pr_is_not_in_the_denominator(tmp_path):
    repo = _repo(tmp_path)
    a = _commit(repo, "x (#1)", "2026-12-08T10:00:00+00:00")
    _commit(repo, f"Revert x\n\nThis reverts commit {a}.", "2026-12-09T10:00:00+00:00")
    res = _run(tmp_path, repo, [_pr(1, "dependabot/x", "x", a, "2026-12-08T10:00:00Z")])
    assert _week(res.stdout, "2026-12-07")["merged"] == 0


def test_refix_within_window_counts_and_outside_does_not(tmp_path):
    repo = _repo(tmp_path)
    prs = [_pr(1, "sana/ask-7-a", "a (ASK-7)", "a" * 40, "2026-12-01T10:00:00Z"),
           _pr(2, "sana/ask-7-b", "b (ASK-7)", "b" * 40, "2026-12-08T10:00:00Z"),
           _pr(3, "sana/ask-8-c", "c (ASK-8)", "c" * 40, "2026-12-01T10:00:00Z"),
           _pr(4, "sana/ask-8-d", "d", "d" * 40, "2026-12-20T10:00:00Z")]
    res = _run(tmp_path, repo, prs)
    w = _week(res.stdout, "2026-11-30")
    assert w["refixed"] == [1], f"#1 re-fixed by #2 (7 days); #3's follow-up is 19 days out: {w}"
    assert w["rate"] == 0.5 and w["no_revert_rate"] == 1.0, "a re-fix lowers rate, never no-revert"


def test_revert_dated_before_the_merge_is_ignored(tmp_path):
    repo = _repo(tmp_path)
    _commit(repo, 'Revert "x (#1)"', "2026-12-07T10:00:00+00:00")
    res = _run(tmp_path, repo, [_pr(1, "sana/x", "x", "e" * 40, "2026-12-08T10:00:00Z")])
    w = _week(res.stdout, "2026-12-07")
    assert w["reverted"] == [] and w["rate"] == 1.0
    assert json.loads(res.stdout)["unattributed_reverts"] == ['Revert "x (#1)"']


def test_unattributed_revert_is_listed_not_dropped(tmp_path):
    repo = _repo(tmp_path)
    _commit(repo, 'Revert "an old change (#99)" (#5)', "2026-12-09T10:00:00+00:00")
    _commit(repo, "undo\n\nThis reverts commit 0123456789abcdef.", "2026-12-09T11:00:00+00:00")
    _commit(repo, "revert the second gate (ASK-9) (#6)", "2026-12-09T12:00:00+00:00")
    res = _run(tmp_path, repo, [])
    assert json.loads(res.stdout)["unattributed_reverts"] == ["undo", 'Revert "an old change (#99)" (#5)'], \
        "real revert shapes are listed; a subject that only begins with 'revert' is prose (#947)"


def test_unreadable_git_exits_3_with_no_rate(tmp_path):
    res = _run(tmp_path, tmp_path / "not-a-repo", [])
    assert res.returncode == 3 and "COULD NOT READ" in res.stderr
    assert res.stdout == "", "no rate may be printed when a source failed"


def test_unreadable_pr_list_exits_3(tmp_path):
    repo = _repo(tmp_path)
    (tmp_path / "bad.json").write_text("{not json")
    res = subprocess.run([sys.executable, str(SCRIPT), "--repo", str(repo), "--git-ref", "main",
                          "--prs-json", str(tmp_path / "bad.json"), "--now", NOW], capture_output=True, text=True)
    assert res.returncode == 3 and res.stdout == ""


def test_live_gh_refused_under_pytest(tmp_path):
    repo = _repo(tmp_path)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    marker = tmp_path / "gh-called"
    (bin_dir / "gh").write_text(f"#!/bin/bash\ntouch {marker}\necho '[]'\n")
    (bin_dir / "gh").chmod(0o755)
    env = dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}", PYTEST_CURRENT_TEST="x")
    res = subprocess.run([sys.executable, str(SCRIPT), "--repo", str(repo), "--git-ref", "main", "--now", NOW],
                         capture_output=True, text=True, env=env)
    assert res.returncode == 3 and "refused" in res.stderr and not marker.exists()


def test_full_gh_page_is_truncation_not_a_rate(tmp_path):
    repo = _repo(tmp_path)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    rows = json.dumps([_pr(i, "sana/x", "x", None, "2026-12-08T10:00:00Z") for i in range(1, 3)])
    (bin_dir / "gh").write_text(f"#!/bin/bash\ncat <<'J'\n{rows}\nJ\n")
    (bin_dir / "gh").chmod(0o755)
    env = {k: v for k, v in os.environ.items() if k != "PYTEST_CURRENT_TEST"}
    env["PATH"] = f"{bin_dir}:{os.environ['PATH']}"
    res = subprocess.run([sys.executable, str(SCRIPT), "--repo", str(repo), "--git-ref", "main", "--now", NOW,
                          "--limit", "2"], capture_output=True, text=True, env=env)
    assert res.returncode == 3 and "truncated" in res.stderr and res.stdout == ""
    ok = subprocess.run([sys.executable, str(SCRIPT), "--repo", str(repo), "--git-ref", "main", "--now", NOW,
                         "--limit", "3"], capture_output=True, text=True, env=env)
    assert ok.returncode == 0, "control: the same rows under the limit are read"


def test_weekly_runner_calls_it_after_the_pass_and_keeps_its_exit():
    text = RUNNER.read_text(encoding="utf-8")
    steps = text.split("STEPS=(", 1)[1].split(")", 1)[0]
    assert "merge-survival" not in steps, "a report step must not change the pass's STEPS or exit"
    tail = text.rsplit("\ndone\n", 1)[1]
    assert 'merge-survival.py' in tail and tail.rstrip().endswith('exit "$overall"')
    dry = subprocess.run(["bash", str(RUNNER), "--dry-run"], capture_output=True, text=True)
    assert "would report: merge-survival.py" in dry.stdout


def test_weekly_runner_logs_the_report_rc(tmp_path):
    """Under pytest the live gh read is refused (rc 3); the log must say rc=3,
    not 0. "$(TS) ... rc=$?" logged TS's exit and read 0 every time."""
    stub = tmp_path / "notify.sh"
    stub.write_text("#!/bin/bash\nexit 0\n")
    stub.chmod(0o755)
    env = dict(os.environ, KIPI_WEEKLY_LOG=str(tmp_path / "w.log"), KIPI_PROPOSALS_INBOX=str(tmp_path / "inbox"),
               KIPI_FRICTION_FILE=str(tmp_path / "friction.jsonl"),
               KIPI_STARVATION_LEDGER=str(tmp_path / "starve.jsonl"), KIPI_STARVATION_NOTIFY=f"bash {stub}",
               PYTEST_CURRENT_TEST="x")
    subprocess.run(["bash", str(RUNNER)], capture_output=True, text=True, env=env, timeout=120)
    log = (tmp_path / "w.log").read_text(encoding="utf-8")
    assert "REPORT merge-survival.py begin" in log and "REPORT merge-survival.py rc=3" in log, log[-600:]
    assert "refused: live gh read under pytest" in log


def _verdict(reviews, slug_, n, verdict, rnd, ts, usable=True):
    (reviews / f"{slug_}__pr-{n}.verdict.json").write_text(json.dumps({
        "pr": n, "verdict": verdict, "usable": usable, "usable_round": rnd, "round": rnd, "ts": ts}))


def test_cap_rate_per_week_from_the_reviewer_records(tmp_path):
    """ASK-7786: capped PRs / merged PRs per ISO week, every PR of the repo."""
    repo = _repo(tmp_path)
    reviews = tmp_path / "reviews"
    (reviews / "codex").mkdir(parents=True)
    _verdict(reviews, "o_r", 5, "REQUEST CHANGES", 3, "2026-12-08T10:00:00Z")   # at the cap, not approved: capped
    _verdict(reviews, "o_r", 6, "APPROVE", 5, "2026-12-09T10:00:00Z")           # raised past the cap: capped
    _verdict(reviews, "o_r", 7, "APPROVE", 3, "2026-12-09T10:00:00Z")           # approved at round 3: no cap
    _verdict(reviews, "o_r", 8, "REQUEST CHANGES", 2, "2026-12-09T10:00:00Z")   # under the cap: no cap
    _verdict(reviews, "o_r", 9, "REQUEST CHANGES", 3, "2026-12-09T10:00:00Z", usable=False)  # unusable: ignored
    _verdict(reviews, "x_y", 10, "REQUEST CHANGES", 3, "2026-12-09T10:00:00Z")  # another repo: ignored
    marker = reviews / "codex" / ("." + "round-cap-o_r-pr-11")                   # the refusal marker counts
    marker.write_text("")
    when = 1796637600                                                            # 2026-12-07T10:00:00Z
    os.utime(marker, (when, when))
    prs = [_pr(n, "human/x" if n == 4 else f"sana/ask-{n}", f"t{n}", None, "2026-12-08T10:00:00Z")
           for n in (1, 2, 3, 4)]
    res = _run(tmp_path, repo, prs, "--reviews", str(reviews), "--slug", "o/r")
    assert res.returncode == 0, res.stderr
    cap = json.loads(res.stdout)["cap_rate"]
    week = next(w for w in cap["weeks"] if w["week"] == "2026-12-07")
    assert week["capped"] == [5, 6, 11] and week["merged"] == 4 and week["rate"] == 0.75, week
    prior = next(w for w in cap["weeks"] if w["week"] == "2026-11-30")
    assert prior["merged"] == 0 and prior["rate"] is None, "an empty week is n/a, never 0%"
    text = subprocess.run([sys.executable, str(SCRIPT), "--repo", str(repo), "--git-ref", "main",
                           "--prs-json", str(tmp_path / "prs.json"), "--now", NOW, "--weeks", "2",
                           "--reviews", str(reviews), "--slug", "o/r"], capture_output=True, text=True).stdout
    assert "2026-12-07       4       3       75%   capped #5, #6, #11" in text, text


def test_cap_rate_denominator_is_every_base_survival_is_one(tmp_path):
    """PR #1324 review round 1, major: capped PRs are counted on any base, so merged PRs
    are too. The survival table keeps --base."""
    repo = _repo(tmp_path)
    reviews = tmp_path / "reviews"
    reviews.mkdir()
    _verdict(reviews, "o_r", 5, "REQUEST CHANGES", 3, "2026-12-08T10:00:00Z")
    prs = [dict(_pr(n, f"sana/ask-{n}", f"t{n}", None, "2026-12-08T10:00:00Z"),
                baseRefName="main" if n <= 2 else "release") for n in (1, 2, 3, 4)]
    res = _run(tmp_path, repo, prs, "--reviews", str(reviews), "--slug", "o/r")
    out = json.loads(res.stdout)
    cap = next(w for w in out["cap_rate"]["weeks"] if w["week"] == "2026-12-07")
    assert cap["merged"] == 4 and cap["rate"] == 0.25, cap
    assert _week(res.stdout, "2026-12-07")["merged"] == 2, "survival counts --base main only"


def test_cap_rate_unreadable_is_named_not_zero(tmp_path):
    repo = _repo(tmp_path)
    prs = [_pr(1, "sana/ask-1", "t", None, "2026-12-08T10:00:00Z")]
    res = _run(tmp_path, repo, prs, "--reviews", str(tmp_path / "missing"), "--slug", "o/r")
    assert res.returncode == 0, "the survival table stays valid"
    assert "not found" in json.loads(res.stdout)["cap_rate"]["error"]
    res = _run(tmp_path, repo, prs)   # no --reviews under pytest: the live default is refused
    assert "refused: live cap records under pytest" in json.loads(res.stdout)["cap_rate"]["error"]


if __name__ == "__main__":
    import pytest
    sys.exit(pytest.main([__file__, "-q"]))
