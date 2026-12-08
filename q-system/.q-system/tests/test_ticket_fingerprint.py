"""ticket_fingerprint.py: capture-time blob hashes and the $0 bucket (ASK-6650).

Every test builds its own git repo under tmp_path. None reads a live ledger,
a live Linear board, or a real checkout.
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def _load():
    spec = importlib.util.spec_from_file_location(
        "ticket_fingerprint", SCRIPTS / "ticket_fingerprint.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


tf = _load()


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          capture_output=True, text=True).stdout


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    (r / "pkg").mkdir(parents=True)
    (r / "other").mkdir()
    _git(r.parent, "init", "-q", str(r))
    _git(r, "config", "user.email", "t@example.invalid")
    _git(r, "config", "user.name", "t")
    (r / "pkg" / "alpha.py").write_text("A = 1\n")
    (r / "pkg" / "config.py").write_text("C = 1\n")
    (r / "other" / "config.py").write_text("C = 2\n")
    (r / "README.md").write_text("hi\n")
    _git(r, "add", "-A")
    _git(r, "commit", "-qm", "init")
    return r


def test_stamp_hashes_named_files_as_git_blobs(repo):
    fp = tf.stamp("bug in pkg/alpha.py:12 and README.md", repo)
    assert fp == {"pkg/alpha.py": _git(repo, "rev-parse", "HEAD:pkg/alpha.py").strip(),
                  "README.md": _git(repo, "rev-parse", "HEAD:README.md").strip()}


def test_bare_name_resolves_only_when_unique(repo):
    # alpha.py is unique; config.py exists twice and must name nothing.
    assert list(tf.stamp("see alpha.py and config.py", repo)) == ["pkg/alpha.py"]


def test_stamp_never_raises_outside_a_repo(tmp_path):
    assert tf.stamp("pkg/alpha.py", tmp_path / "nowhere") == {}


def test_stamp_reads_working_tree_not_head(repo):
    (repo / "pkg" / "alpha.py").write_text("A = 2\n")
    fp = tf.stamp("pkg/alpha.py", repo)
    assert fp["pkg/alpha.py"] != _git(repo, "rev-parse", "HEAD:pkg/alpha.py").strip()


def test_marker_round_trips():
    fp = {"a/b.py": "1" * 40}
    body = "text\n\n" + tf.marker(fp) + "\n"
    assert tf.parse_marker(body) == fp
    assert tf.marker({}) == ""
    assert tf.parse_marker("no marker here") is None


def test_classify_buckets(repo):
    fp = tf.stamp("pkg/alpha.py README.md", repo)
    head = tf.tree_blobs(repo)
    assert tf.classify(fp, head) == "unchanged"
    assert tf.classify({}, head) == "unknown"
    assert tf.classify(None, head) == "unknown"

    (repo / "pkg" / "alpha.py").write_text("A = 3\n")
    _git(repo, "commit", "-qam", "edit")
    assert tf.classify(fp, tf.tree_blobs(repo)) == "changed"

    _git(repo, "rm", "-q", "pkg/alpha.py", "README.md")
    _git(repo, "commit", "-qm", "rm")
    assert tf.classify(fp, tf.tree_blobs(repo)) == "gone"


def test_one_gone_one_unchanged_is_changed_not_gone(repo):
    # The negative control for the "gone" rule: a partial delete must not
    # close the ticket. A mutant that uses any() instead of all() fails here.
    fp = tf.stamp("pkg/alpha.py README.md", repo)
    _git(repo, "rm", "-q", "README.md")
    _git(repo, "commit", "-qm", "rm one")
    assert tf.classify(fp, tf.tree_blobs(repo)) == "changed"


def test_backfill_none_path_is_never_unchanged(repo):
    # A path the filing ref did not have cannot be vouched for.
    head = tf.tree_blobs(repo)
    assert tf.classify({"pkg/alpha.py": None}, {**head}) == "changed"
    # The case that killed mutant M3: a None-hash path ALSO absent at HEAD
    # compares None == None. Beside an unchanged file it must still be changed.
    real = head["pkg/alpha.py"]
    assert tf.classify({"pkg/alpha.py": real, "pkg/new.py": None}, head) == "changed"


def test_backfill_from_filing_ref(repo):
    first = _git(repo, "rev-parse", "HEAD").strip()
    filed = _git(repo, "log", "-1", "--format=%cI").strip()
    (repo / "pkg" / "alpha.py").write_text("A = 9\n")
    _git(repo, "commit", "-qam", "later",
         "--date=2099-01-01T00:00:00Z")
    subprocess.run(["git", "-C", str(repo), "commit", "--amend", "-q", "--no-edit"],
                   check=True, env={"GIT_COMMITTER_DATE": "2099-01-01T00:00:00Z",
                                    "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
                                    "HOME": str(repo.parent)})
    assert tf.filing_ref(repo, filed) == first
    fp = tf.backfill(["pkg/alpha.py", "pkg/new.py"], tf.tree_blobs(repo, first))
    assert fp["pkg/new.py"] is None
    assert tf.classify(fp, tf.tree_blobs(repo)) == "changed"


# --- wiring: alert-to-linear.py stamps the Linear description (ASK-6650) ------

def _load_alert():
    spec = importlib.util.spec_from_file_location(
        "alert_to_linear_fp", SCRIPTS / "alert-to-linear.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _FakeLinear:
    def __init__(self):
        self.create_input = None

    def linear_api_key(self):
        return "fake"

    def graphql(self, query, variables):
        if "teams(" in query:
            return {"teams": {"nodes": [{"id": "team-1"}]}}
        if "issueCreate" in query:
            self.create_input = variables["input"]
            return {"issueCreate": {"success": True, "issue": {
                "id": "iss-1", "identifier": "ASK-101", "url": "https://linear.app/x"}}}
        return {}


@pytest.fixture
def alert(tmp_path, monkeypatch):
    mod = _load_alert()
    monkeypatch.setattr(mod, "_state_dir", lambda: str(tmp_path / "state"))
    (tmp_path / "state").mkdir()
    monkeypatch.setenv("KIPI_LINEAR_QUEUE", str(tmp_path / "queue.jsonl"))
    monkeypatch.delenv(tf.ENV_KEY, raising=False)
    fake = _FakeLinear()
    monkeypatch.setattr(mod, "_load_linear", lambda: fake)
    return mod, fake


def test_alert_description_carries_the_stamp(alert, repo, monkeypatch):
    mod, fake = alert
    monkeypatch.setenv("KIPI_ALERT_REPO_PATH", str(repo))
    code, _ = mod.file_alert("[repo] crash at pkg/alpha.py:3", now=1000.0)
    assert code == mod.EXIT_OK
    got = tf.parse_marker(fake.create_input["description"])
    assert got == {"pkg/alpha.py": _git(repo, "rev-parse", "HEAD:pkg/alpha.py").strip()}


def test_alert_prefers_the_capture_time_map_from_env(alert, repo, monkeypatch):
    mod, fake = alert
    monkeypatch.setenv("KIPI_ALERT_REPO_PATH", str(repo))
    monkeypatch.setenv(tf.ENV_KEY, '{"pkg/alpha.py": "' + "e" * 40 + '"}')
    mod.take_handoff("[repo] crash in pkg/alpha.py line 3")
    mod.file_alert("[repo] crash in pkg/alpha.py line 3", now=1000.0)
    assert tf.parse_marker(fake.create_input["description"]) == {"pkg/alpha.py": "e" * 40}


def test_handoff_map_never_reaches_a_drained_alert(alert, repo, monkeypatch):
    # PR #1038 review round 1, major: the env map was re-read for every ticket
    # the same process created while draining the offline queue.
    mod, fake = alert
    monkeypatch.setenv("KIPI_ALERT_REPO_PATH", str(repo))
    monkeypatch.setenv(tf.ENV_KEY, '{"pkg/alpha.py": "' + "e" * 40 + '"}')
    mod.take_handoff("spillover sp-1 (major) from X: pkg/alpha.py:1 is wrong")
    assert tf.ENV_KEY not in os.environ          # consumed once
    mod.file_alert("[repo] notion sync job dead, see pkg/alpha.py:9", now=1000.0)
    assert tf.parse_marker(fake.create_input["description"]) is None


def test_direct_alert_stamps_only_cited_files(alert, repo, monkeypatch):
    # Review round 1, minor: a file list a detector's dedup strips is volatile.
    mod, fake = alert
    monkeypatch.setenv("KIPI_ALERT_REPO_PATH", str(repo))
    mod.file_alert("[repo] auto-commit left pkg/alpha.py README.md uncommitted", now=1000.0)
    assert tf.parse_marker(fake.create_input["description"]) is None


def test_empty_head_is_unknown_not_gone(repo):
    fp = tf.stamp("pkg/alpha.py", repo)
    assert tf.classify(fp, {}) == "unknown"
    assert tf.classify(fp, tf.tree_blobs(repo, "no-such-branch")) == "unknown"


def test_stamp_caps_paths(repo):
    for i in range(25):
        (repo / "pkg" / f"m{i:02d}.py").write_text(f"{i}\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "many")
    text = " ".join(f"pkg/m{i:02d}.py" for i in range(25))
    assert len(tf.stamp(text, repo)) == tf.MAX_PATHS == 20


def test_a_deleted_tracked_file_does_not_lose_the_rest(repo):
    (repo / "pkg" / "alpha.py").unlink()            # tracked, gone from the worktree
    assert list(tf.stamp("pkg/alpha.py README.md", repo)) == ["README.md"]


def test_a_file_not_in_head_is_not_stamped(repo):
    # Review round 2: a staged, never-committed file read "gone" the next night.
    (repo / "pkg" / "new.py").write_text("N = 1\n")
    _git(repo, "add", "pkg/new.py")
    assert list(tf.stamp("pkg/new.py:1 and pkg/alpha.py:1", repo)) == ["pkg/alpha.py"]
