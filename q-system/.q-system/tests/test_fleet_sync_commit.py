"""ASK-7405: a fleet copy ships main's newest commit whose GitHub tests passed.

Every repository here is made in tmp_path, and GitHub's answers are given by the test.
"""
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
import fleet_sweep_current  # noqa: E402
import fleet_sync_commit as fsc  # noqa: E402


def git(repo, *a):
    r = subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t.invalid",
                        "-c", "core.hooksPath=/dev/null", *a], check=True, capture_output=True, text=True)
    return r.stdout.strip()


class Main:
    def __init__(self, root):
        self.origin, self.job, self.dev, self.history = (root / n for n in ("origin", "job", "dev", "history.jsonl"))
        git(root, "init", "-q", "--bare", "-b", "main", str(self.origin))
        git(root, "clone", "-q", str(self.origin), str(self.dev))
        git(self.dev, "checkout", "-q", "-B", "main")
        self.says = {}
        self.land("green")
        git(root, "clone", "-q", str(self.origin), str(self.job))
        git(self.job, "checkout", "-q", "--detach")

    def land(self, word):
        """One commit on main whose tests say `word`."""
        (self.dev / "f").write_text(str(len(self.says)))
        git(self.dev, "add", "-A")
        git(self.dev, "commit", "-q", "-m", word)
        git(self.dev, "push", "-q", "origin", "HEAD:main")
        sha = git(self.dev, "rev-parse", "HEAD")
        self.says[sha] = word
        return sha

    def copied(self, sha):
        with self.history.open("a") as fh:
            fh.write(json.dumps({"mode": "real", "only": "", "skeleton_sha": sha}) + "\n")

    def pick(self, wait_s=0):
        rc, sha = fsc.pick(self.job, self.history, wait_s, self.says.__getitem__)
        assert git(self.job, "rev-parse", "HEAD") == sha == fsc.picked()
        return rc, sha

    def proof(self):
        return subprocess.run(["bash", str(SCRIPTS / "skeleton-provenance.sh"), str(self.job), str(self.origin), "main"],
                              capture_output=True, text=True)


@pytest.fixture
def main(tmp_path, monkeypatch):
    monkeypatch.setenv("KIPI_FLEET_SYNC_COMMIT", str(tmp_path / "state" / "pick.json"))
    return Main(tmp_path)


def test_the_newest_green_commit_is_picked_and_a_red_tip_is_not(main):
    good = main.land("green")
    main.land("red")
    assert main.pick() == (0, good)


def test_it_never_goes_back_and_says_when_nothing_newer_is_green(main):
    main.land("green")
    shipped = main.land("red")      # an older copy shipped a red commit; the green one is behind it
    main.copied(shipped)
    assert main.pick() == (0, shipped)      # it is main's tip: nothing newer is missing
    main.land("red")
    assert main.pick() == (3, shipped)
    newer = main.land("green")
    assert main.pick() == (0, newer)
    main.copied(shipped)            # the ledger is behind the pick: the newer of the two counts
    main.land("red")
    assert main.pick() == (3, newer)


def test_it_waits_for_a_newer_commit_only_while_that_can_still_turn_green():
    now, asked = [0.0], []
    words = {"new": ["open", "open", "green"], "mid": ["red"], "old": ["green"]}

    def tests(sha):
        asked.append(sha)
        return words[sha].pop(0) if len(words[sha]) > 1 else words[sha][0]

    def sleep(s):
        now[0] += s
    assert fsc.choose(["new", "mid", "old"], tests, 600, sleep, lambda: now[0]) == "new"
    assert now[0] == 2 * fsc.POLL_S and "old" not in asked
    now[0], words["new"] = 0.0, ["open"]
    assert fsc.choose(["new", "mid", "old"], tests, 600, sleep, lambda: now[0]) == "old"
    assert now[0] == 600
    now[0], words["new"] = 0.0, ["red"]
    assert fsc.choose(["new", "mid", "old"], tests, 600, sleep, lambda: now[0]) == "old" and now[0] == 0


def test_the_updaters_proof_takes_the_pick_when_main_moved_and_nothing_else(main, tmp_path):
    _, sha = main.pick()
    main.land("green")
    r = main.proof()
    assert r.returncode == 0 and f"provenance: OK {sha}" in r.stdout, r.stdout + r.stderr
    old = json.loads(fsc.record_path().read_text())
    for row in (dict(old, sha="0" * 40), dict(old, at="2026-12-01T08:00:00+0000")):   # another commit; an old pick
        fsc.record_path().write_text(json.dumps(row))
        assert main.proof().returncode == 1
    git(main.job, "commit", "-q", "--allow-empty", "-m", "never on main")
    fsc.write(git(main.job, "rev-parse", "HEAD"))
    assert main.proof().returncode == 1


def test_a_fleet_that_has_the_pick_is_current_although_main_moved(main):
    _, sha = main.pick()
    row = dict(mode="real", only="", skeleton_sha=sha, failed=0, skipped=0, gate_failed=[],
               ts=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    main.history.write_text(json.dumps(row) + "\n")
    main.land("green")
    assert fleet_sweep_current.verdict(str(main.job), main.history, 20)[0]
    fsc.record_path().unlink()
    assert not fleet_sweep_current.verdict(str(main.job), main.history, 20)[0]


def test_a_tree_with_changes_is_left_alone(main):
    (main.job / "f").write_text("mine")
    with pytest.raises(RuntimeError, match="tracked changes"):
        main.pick()
    assert (main.job / "f").read_text() == "mine" and fsc.picked() == ""


def test_githubs_answer_is_read_and_no_answer_is_never_green(monkeypatch):
    def says(out):
        monkeypatch.setattr(fsc.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, out, ""))
        return fsc.tests_of("o/r", "s")
    done = {"status": "completed", "conclusion": "success"}
    assert says(json.dumps({"check_runs": [done]})) == "green"
    assert says(json.dumps({"check_runs": [done, dict(done, conclusion="failure")]})) == "red"
    assert says(json.dumps({"check_runs": [dict(done, status="in_progress", conclusion=None)]})) == "open"
    assert says(json.dumps({"check_runs": []})) == says("") == says('{"message": "rate limit"}') == "open"
