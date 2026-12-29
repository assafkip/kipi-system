"""ASK-5146: close refuses a verified receipt whose tree no longer matches the change.

On chief PR #452, verify last ran at 03ce0739. The round 4 fold then changed
chief/hooks/audio_deny.py, and close at 05a1f17b still carried the 03ce0739
verification: the receipt was wrong about what was verified.

Content, not commits: verify records the working tree it checked (tracked plus
untracked, as a git tree id). Verifying before committing is the normal flow, so a
commit that carries exactly the verified bytes must still close (control below).

Fixtures are the real producers via test_size_class_depth (real prd_split, load,
approve, verify, review, triage) in a tmp git repo. Nothing touches a live ledger.
"""
import importlib.util
import subprocess
from pathlib import Path

DSSE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("_ask5146_fixtures", DSSE / "test_size_class_depth.py")
_sz = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_sz)
_issue, _state, _commit = _sz._issue, _sz._state, _sz._commit
_sized_repo, _close_ready, SMALL_EDIT = _sz._sized_repo, _sz._close_ready, _sz.SMALL_EDIT
_git = _sz._git

_runner_spec = importlib.util.spec_from_file_location("_ask7790_issue_runner", DSSE / "issue_runner.py")
_runner = importlib.util.module_from_spec(_runner_spec)
_runner_spec.loader.exec_module(_runner)

EDITED = SMALL_EDIT + "\n\ndef folded_in_after_verify():\n    return 9\n"


def test_control_a_verified_change_closes(tmp_path):
    repo = _sized_repo(tmp_path, {"scripts/tool.py": SMALL_EDIT})
    _close_ready(repo)
    r = _issue(repo, "close")
    assert r.returncode == 0, r.stdout + r.stderr


def test_verify_records_the_tree_it_checked(tmp_path):
    repo = _sized_repo(tmp_path, {"scripts/tool.py": SMALL_EDIT})
    assert _issue(repo, "verify").returncode == 0
    tree = _state(repo).get("verified_tree")
    assert isinstance(tree, str) and len(tree) == 40, tree


def test_an_allowed_file_committed_after_verify_refuses_close(tmp_path):
    repo = _sized_repo(tmp_path, {"scripts/tool.py": SMALL_EDIT})
    _close_ready(repo)
    _commit(repo, {"scripts/tool.py": EDITED})       # the PR #452 round 4 fold
    r = _issue(repo, "close")
    assert r.returncode == 2, "closed on a verification of older code:\n" + r.stdout + r.stderr
    assert "scripts/tool.py" in r.stderr and "verify" in r.stderr, r.stderr
    assert _state(repo).get("status") != "closed"


MANIFEST = "plugins/p/.claude-plugin/plugin.json"
ALLOWED_WITH_MANIFEST = ("scripts/*.py", "tests/test_tool.py", MANIFEST)


def _manifest(version: str, extra: str = "") -> str:
    return '{\n  "name": "p",\n  "version": "%s"%s\n}\n' % (version, extra)


def test_the_commit_hooks_version_bump_does_not_refuse_close(tmp_path):
    # PR #1171 round 1, major: lefthook's plugin-version-bump --fix rewrites an allowed
    # plugin.json in the commit that follows verify. That is the normal order on every
    # plugin issue, so a version-only change must not count as unverified code.
    repo = _sized_repo(tmp_path, {"scripts/tool.py": SMALL_EDIT, MANIFEST: _manifest("1.0.0")},
                       allowed=ALLOWED_WITH_MANIFEST)
    _close_ready(repo)
    _commit(repo, {MANIFEST: _manifest("1.0.1")})
    r = _issue(repo, "close")
    assert "after the verified receipt" not in r.stderr, r.stderr
    assert r.returncode == 0, r.stdout + r.stderr


def test_a_real_manifest_edit_after_verify_still_refuses_close(tmp_path):
    # The carve-out is the version field only: a new hook in the manifest is code.
    repo = _sized_repo(tmp_path, {"scripts/tool.py": SMALL_EDIT, MANIFEST: _manifest("1.0.0")},
                       allowed=ALLOWED_WITH_MANIFEST)
    _close_ready(repo)
    _commit(repo, {MANIFEST: _manifest("1.0.1", ',\n  "hooks": "./hooks.json"')})
    r = _issue(repo, "close")
    assert r.returncode == 2 and MANIFEST in r.stderr, r.stdout + r.stderr


def test_control_verify_before_commit_then_commit_still_closes(tmp_path):
    # The normal order: edit, verify, commit, close. Same bytes, so no refusal.
    repo = _sized_repo(tmp_path, {"scripts/tool.py": SMALL_EDIT})
    _close_ready(repo)
    (repo / "scripts/tool.py").write_text(EDITED)
    assert _issue(repo, "verify").returncode == 0
    _commit(repo, {})
    r = _issue(repo, "close")
    assert "after the verified receipt" not in r.stderr, r.stderr
    assert r.returncode == 0, r.stdout + r.stderr


def test_worktree_tree_includes_a_new_picture_on_a_hidden_sparse_path(tmp_path):
    # ASK-7790: a plain add refuses this path in a lean tree, which would make
    # every later drift check a silent no-op.
    repo = _sized_repo(tmp_path, {"scripts/tool.py": SMALL_EDIT})
    _git(repo, "sparse-checkout", "set", "--no-cone", "/*", "!/pics/*.png")
    (repo / "pics").mkdir(exist_ok=True)
    (repo / "pics" / "new.png").write_bytes(b"new")

    tree = _runner._worktree_tree(repo)

    assert isinstance(tree, str) and len(tree) == 40, tree
    listed = subprocess.run(["git", "ls-tree", "-r", "--name-only", tree],
                            cwd=repo, capture_output=True, text=True)
    assert listed.returncode == 0, listed.stderr
    assert "pics/new.png" in listed.stdout.splitlines()


def test_throwaway_a_path_with_a_leading_dot_is_the_same_file():
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import issue_runner
    assert issue_runner._match("a/**", "./a/b.py")
