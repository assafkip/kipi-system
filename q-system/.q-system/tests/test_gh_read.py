"""gh_read.py: a read GitHub refused says so, and an unchanged answer costs nothing (ASK-7444).

The stub answers in the shapes recorded from GitHub on 2026-12-23: a refused GraphQL read is HTTP
200, exit 1, "GraphQL: API rate limit already exceeded" on stderr, and with GH_DEBUG=api the same
stderr carries the refusing counter's reset time.
"""
import importlib.util
import os
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
import sys
import time
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"

STUB = r'''#!/usr/bin/env python3
import os, sys
w, a = os.environ["STUB"], sys.argv[1:]
open(w + "/log", "a").write(" ".join(a) + "\n")
if a[:2] == ["pr", "merge"]:
    print("merged"); sys.exit(0)
if a[:1] == ["api"] and "rate_limit" in a:
    print("3505"); sys.exit(0)
if a[:1] == ["api"]:
    if any(x == 'If-None-Match: W/"one"' for x in a):
        print('HTTP/2.0 304 Not Modified\r\nEtag: W/"one"\r\n\r'); sys.stderr.write("gh: HTTP 304\n"); sys.exit(1)
    print('HTTP/2.0 200 OK\r\nEtag: W/"one"\r\n\r\nmain'); sys.exit(0)
if a[2] == "999":
    sys.stderr.write("GraphQL: Could not resolve to a PullRequest with the number of 999. (repository.pullRequest)\n"); sys.exit(1)
if os.path.exists(w + "/first-answer"):
    os.unlink(w + "/first-answer"); print('{"state":"OPEN","updatedAt":"2026-12-24T01:00:00Z"}'); sys.exit(0)
words = open(w + "/words").read() if os.path.exists(w + "/words") else "GraphQL: API rate limit already exceeded for user ID 1."
left = int(open(w + "/refusals").read())
if left:
    open(w + "/refusals", "w").write(str(left - 1))
    if os.environ.get("GH_DEBUG") == "api":
        sys.stderr.write("< HTTP/2.0 200 OK\n< X-Ratelimit-Remaining: 0\n< X-Ratelimit-Reset: 1798081115\n")
    sys.stderr.write(words + "\n"); sys.exit(1)
print(open(w + "/pr.json").read() if os.path.exists(w + "/pr.json") else '{"state":"OPEN"}')
'''


@pytest.fixture
def env(tmp_path, monkeypatch):
    """A PATH where the next gh is the stub, and every state file is under tmp_path."""
    stub = tmp_path / "bin" / "gh"
    stub.parent.mkdir()
    stub.write_text(STUB)
    stub.chmod(0o755)
    for key, value in {"STUB": tmp_path, "KIPI_GH_READS_DIR": tmp_path / "state", "HOME": tmp_path,
                       "KIPI_STATE_DIR": tmp_path / "kipi",
                       "PATH": f"{stub.parent}{os.pathsep}{os.environ['PATH']}"}.items():
        monkeypatch.setenv(key, str(value))
    (tmp_path / "refusals").write_text("0")
    return tmp_path


def run(env, *cmd, refusals=0, **extra):
    (env / "refusals").write_text(str(refusals))
    return subprocess.run([str(c) for c in cmd], capture_output=True, text=True, cwd=env, timeout=120,
                          env=dict(os.environ, **{k: str(v) for k, v in extra.items()}))


def gh(env, *args, refusals=0):
    return run(env, SCRIPTS / "ghbin" / "gh", *args, refusals=refusals)


def log(env):
    return (env / "log").read_text().splitlines()


def test_refused_read_is_not_an_answer(env):
    p = gh(env, "pr", "view", "7", "--json", "state", refusals=2)
    assert (p.returncode, p.stdout) == (75, "")
    assert p.stderr == ("could not read GitHub: GraphQL: API rate limit already exceeded for user ID 1.; "
                        "the hourly limit resets at 6:58:35 PM PT (in 5s)\n")


def test_second_ask_served_by_the_counter_with_room(env):
    p = gh(env, "pr", "view", "7", "--json", "state", refusals=1)
    assert (p.returncode, p.stdout, p.stderr) == (0, '{"state":"OPEN"}\n', "")


def test_a_network_fault_is_not_an_answer_either(env):
    (env / "words").write_text("error connecting to api.github.com")
    p = gh(env, "pr", "view", "7", "--json", "state", refusals=2)
    assert (p.returncode, p.stderr) == (75, "could not read GitHub: error connecting to api.github.com\n")


def test_a_missing_pr_stays_a_missing_pr(env):
    p = gh(env, "pr", "view", "999", "--json", "state")
    assert p.returncode == 1 and "Could not resolve" in p.stderr
    assert len(log(env)) == 1


def test_unchanged_rest_answer_comes_from_the_last_one(env):
    for _ in range(2):
        p = gh(env, "api", "repos/o/r", "--jq", ".default_branch")
        assert (p.returncode, p.stdout) == (0, "main\n")
    assert "If-None-Match" not in log(env)[0] and 'If-None-Match: W/"one"' in log(env)[1]


def test_a_write_goes_straight_to_gh(env):
    assert gh(env, "pr", "merge", "7").stdout == "merged\n"
    assert log(env) == ["pr merge 7"]


def test_a_refused_write_is_sent_once(env):
    """A refused read is asked again. A comment asked again could be posted twice."""
    p = gh(env, "pr", "comment", "7", "--body", "x", refusals=1)
    assert p.returncode == 1 and "rate limit" in p.stderr
    assert log(env) == ["pr comment 7 --body x"]


def test_report_removes_saved_answers_after_two_days(env):
    etag = env / "state" / "etag"
    etag.mkdir(parents=True)
    for name, age in (("old", 3 * 86400), ("new", 3600)):
        (etag / name).write_text("{}")
        os.utime(etag / name, (time.time() - age,) * 2)
    run(env, sys.executable, SCRIPTS / "gh_read.py", "--report")
    assert [f.name for f in etag.iterdir()] == ["new"]


def test_report_names_the_biggest_caller(env):
    (env / "asker.sh").write_text(f"PATH={SCRIPTS}/ghbin:$PATH\n" + "gh pr view 7 --json state\n" * 2 + ":\n")
    run(env, "bash", env / "asker.sh")
    gh(env, "pr", "view", "7", "--json", "state", refusals=2)
    p = run(env, sys.executable, SCRIPTS / "gh_read.py", "--report")
    assert p.stdout.startswith("github: 3505 of 5000 points left")
    assert "3 counted calls, 1 refused; biggest: asker.sh 2" in p.stdout


def test_a_stand_in_gh_leaves_no_trace_in_the_live_counts(env, monkeypatch):
    monkeypatch.delenv("KIPI_GH_READS_DIR")
    assert gh(env, "api", "repos/o/r", "--jq", ".default_branch").stdout.endswith("main\n")
    assert gh(env, "pr", "view", "7", "--json", "state").returncode == 0
    assert not list(env.rglob("github-reads"))


# --- the callers: each one took a refused read for an answer on 2026-12-23 ---


def test_watcher_does_not_call_a_refused_hour_a_stall(env):
    (env / "pr.json").write_text('{"state": "MERGED", "mergeCommit": {"oid": "abc"}}')
    p = run(env, "bash", SCRIPTS / "pr-progress-watch.sh", "7", "--stall-min", "2", refusals=10,
            PR_WATCH_POLL_SEC="1", PR_WATCH_MIN_SEC="1")
    assert (p.returncode, p.stdout) == (0, "PR7 MERGED abc\n")
    assert {row.split("\t")[2] for f in (env / "state").glob("calls-*") for row in f.read_text().splitlines()} \
        == {"pr-progress-watch.sh"}


def test_watcher_still_calls_a_dead_network_a_stall(env):
    (env / "words").write_text("error connecting to api.github.com")
    p = run(env, "bash", SCRIPTS / "pr-progress-watch.sh", "7", "--stall-min", "2", "--deadline-min", "20",
            refusals=999, PR_WATCH_POLL_SEC="1", PR_WATCH_MIN_SEC="1")
    assert p.returncode == 3 and "STALLED no change for 2min" in p.stdout


def test_reviewer_says_could_not_read_and_claims_no_round(env):
    # A registry of its own, as in test-severity-floor.sh: the reviewer's setup check reads the live
    # one, refuses under this empty HOME, and skips on GitHub. So this was red on the Mac only.
    (env / "skel").mkdir()
    (env / "skel" / "instance-registry.json").write_text('{"instances": []}')
    p = run(env, "bash", SCRIPTS / "pr-review-agent.sh", "7", "--post", refusals=99, KIPI_REVIEW_REFUSED_WAIT_S="0",
            KIPI_SKELETON=env / "skel", KIPI_NEW_SETUP_HOME=env)
    assert p.returncode == 9, p.stderr
    assert "could not read GitHub" in p.stderr and "6:58:35 PM PT" in p.stderr and "no PR #7" not in p.stderr
    assert not list(env.rglob("*__pr-7*"))


def test_the_launcher_does_not_hide_a_missing_gh(env):
    src = (SCRIPTS.parents[2] / "kipi-dispatch-pinned.sh").read_text()
    block = src[src.index("# EVERY gh UNDER A TICK"):src.index("pass=0; rc=0; started=0")]
    only = env / "only"
    only.mkdir()
    for tool in ("python3", "tail", "ps"):
        (only / tool).symlink_to(shutil.which(tool))
    (env / "t.sh").write_text(f"PINNED={SCRIPTS.parents[2]}\nsay() {{ :; }}\n{block}\ncommand -v gh || echo none\n")
    assert run(env, "/bin/bash", env / "t.sh", PATH=only).stdout == "none\n"
    assert run(env, "/bin/bash", env / "t.sh", PATH=f"{env / 'bin'}:{only}").stdout.endswith("/ghbin/gh\n")


def test_a_fault_seen_in_an_unread_pass_keeps_its_clock():
    ledger = load("dispatch-refusals")
    rows = [("acme", "credentials", 0, 0), ("acme", "remote", 0, 0)]
    kept, out = ledger.apply(rows, "refused", "acme", ["remote", "could-not-read"], 13 * 3600, 12 * 3600)
    assert out == ["DUE remote"]
    assert sorted(kept) == [("acme", "credentials", 0, 0), ("acme", "remote", 0, 13 * 3600)]
    assert ledger.apply([], "refused", "acme", ["could-not-read"], 0, 12 * 3600) == ([], [])


def test_the_queue_watcher_calls_an_unread_repo_a_pause():
    watch = load("queue-throughput-watch")
    now = datetime(2026, 12, 24, 12, tzinfo=timezone.utc)
    said = "preflight REFUSED acme (/tmp/acme); not entering it -- FAIL could-not-read: o/acme: could not read GitHub"
    seen = [(now - timedelta(minutes=15 * n), said) for n in range(30, 0, -1)]   # 7.5 hours
    got = watch.evaluate(seen, [], now, watch.deliberate_checks())
    assert [p["check"] for p in got["pauses"]] == ["could-not-read"]
    assert not [r for r in got["red"] if r["item"].startswith("repo:")]


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_") + "_under_test", SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_sweep_calls_a_refused_search_unknown(env):
    (env / "refusals").write_text("99")
    assert load("exec-ticket-sweep").merged_prs_naming("ASK-1") is None


def test_lane_watchdog_calls_a_refused_checks_read_unknown(env):
    (env / "refusals").write_text("99")
    (env / "first-answer").write_text("")
    assert load("lane-watchdog").pr_signals("o/r#7") == ("UNKNOWN", 0, 0.0)
