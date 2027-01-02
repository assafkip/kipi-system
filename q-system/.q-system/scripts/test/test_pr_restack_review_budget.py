"""ASK-7649: a merge to main budgets a rebase and re-review for every sibling.

A sibling is an open PR whose own changed files overlap the files changed by the
merge. Merge state does not decide this: a clean PR can still carry an approval
it earned against a different base. Independent PRs cost nothing here.

The check is the decision logic in pr-restack.py, plus the shipped command's
output on a clean sibling. Each decision has a mutant below that must die.
"""
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent
TOOL = SCRIPTS / "pr-restack.py"
REPO = SCRIPTS.parents[2]
LESSON_ID = "budget-a-rebase-and-re-review-after-every-merge-when-sibling-prs-share-files"
LESSON = REPO / "q-system" / "lessons" / f"{LESSON_ID}.md"
SRC = TOOL.read_text()


def load(src, name, tmp_path):
    path = tmp_path / f"{name}.py"
    path.write_text(src)
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture()
def restack(tmp_path):
    return load(SRC, "pr_restack_under_test", tmp_path)


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


def commit(repo, name, text):
    (repo / name).write_text(text)
    git(repo, "add", "-A")
    git(repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", name)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture()
def merged_repo(tmp_path):
    """main has a real two-parent merge whose first parent lacks the branch files."""
    repo = tmp_path / "merge-repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    commit(repo, "base.txt", "base\n")
    git(repo, "checkout", "-q", "-b", "feature")
    commit(repo, "feature.txt", "feature\n")
    git(repo, "checkout", "-q", "main")
    commit(repo, "main.txt", "main\n")
    git(repo, "merge", "-q", "--no-ff", "feature", "-m", "merge feature")
    return repo


@pytest.fixture()
def branch_repo(tmp_path):
    repo = tmp_path / "branch-repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    commit(repo, "base.txt", "base\n")
    git(repo, "branch", "feature")
    git(repo, "checkout", "-q", "feature")
    commit(repo, "feature.txt", "feature\n")
    git(repo, "checkout", "-q", "main")
    commit(repo, "main-only.txt", "main\n")
    return repo


def case_merge_files_are_first_parent_diff(mod, repo):
    assert mod.merge_changed_files(str(repo), "HEAD") == {"feature.txt"}


def test_only_the_merged_branch_files_are_budgeted(restack, merged_repo):
    case_merge_files_are_first_parent_diff(restack, merged_repo)


def case_branch_files_stop_at_the_merge_base(mod, repo):
    assert mod.branch_changed_files(str(repo), "main", "feature") == {"feature.txt"}


def test_main_changes_are_not_mistaken_for_branch_files(restack, branch_repo):
    case_branch_files_stop_at_the_merge_base(restack, branch_repo)


def case_only_overlapping_open_prs_are_budgeted(mod):
    siblings = [
        {"number": 101, "headRefName": "overlap", "files": {"shared.txt", "own.txt"}},
        {"number": 202, "headRefName": "independent", "files": {"other.txt"}},
    ]
    assert mod.review_budget({"shared.txt", "main.txt"}, siblings) == [
        {"number": 101, "headRefName": "overlap", "shared": ["shared.txt"]}
    ]


def test_an_independent_pr_adds_no_re_review_cost(restack):
    case_only_overlapping_open_prs_are_budgeted(restack)


def case_clean_siblings_are_budgeted_too(mod):
    siblings = [{
        "number": 303,
        "headRefName": "clean-sibling",
        "mergeStateStatus": "CLEAN",
        "files": {"shared.txt"},
    }]
    assert mod.review_budget({"shared.txt"}, siblings) == [
        {"number": 303, "headRefName": "clean-sibling", "shared": ["shared.txt"]}
    ]


def test_budget_does_not_depend_on_merge_state(restack):
    case_clean_siblings_are_budgeted_too(restack)


def test_the_lesson_is_held_by_this_check():
    assert LESSON.is_file(), f"missing lesson {LESSON}"
    rel = Path(__file__).resolve().relative_to(REPO).as_posix()
    text = LESSON.read_text()
    assert f"held_by: {rel}" in text
    assert LESSON_ID in text
    assert LESSON_ID in Path(__file__).read_text()


def _bare_origin(root):
    origin = root / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", str(origin)], check=True)
    subprocess.run(["git", "--git-dir", str(origin), "symbolic-ref",
                    "HEAD", "refs/heads/main"], check=True)
    return origin


def _push(repo, ref):
    git(repo, "push", "-q", "origin", ref)


def _budget_fixture(root):
    """A clean overlapping PR and a clean independent PR, both pushed to origin."""
    origin = _bare_origin(root)
    repo = root / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    git(repo, "remote", "add", "origin", str(origin))
    commit(repo, "shared.txt", "base\n")
    commit(repo, "independent.txt", "base\n")
    _push(repo, "main")
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")

    git(repo, "checkout", "-q", "-b", "overlap")
    commit(repo, "shared.txt", "sibling edit\n")
    _push(repo, "overlap")
    git(repo, "update-ref", "refs/remotes/origin/overlap", "HEAD")

    git(repo, "checkout", "-q", "main")
    git(repo, "checkout", "-q", "-b", "independent")
    commit(repo, "independent.txt", "independent edit\n")
    _push(repo, "independent")
    git(repo, "update-ref", "refs/remotes/origin/independent", "HEAD")

    git(repo, "checkout", "-q", "main")
    commit(repo, "shared.txt", "merged sibling edit\n")
    _push(repo, "main")
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    return repo


def _stub_gh(bindir):
    gh = bindir / "gh"
    gh.write_text(
        "#!/usr/bin/env bash\n"
        'if [ "$1" = "pr" ] && [ "$2" = "list" ]; then\n'
        "  cat <<'JSON'\n"
        '[{"number":101,"headRefName":"overlap","mergeStateStatus":"CLEAN","title":"overlap"},'
        '{"number":202,"headRefName":"independent","mergeStateStatus":"CLEAN","title":"independent"}]\n'
        "JSON\n"
        "  exit 0\n"
        "fi\n"
        "exit 0\n"
    )
    gh.chmod(0o755)


def run_budget_fixture(root):
    repo = _budget_fixture(root)
    bindir = root / "bin"
    bindir.mkdir()
    _stub_gh(bindir)
    env = dict(os.environ)
    env["PATH"] = str(bindir) + os.pathsep + env["PATH"]
    env["PR_RESTACK_UNKNOWN_WAIT"] = "0"
    return subprocess.run([sys.executable, str(TOOL), "--dry-run"], cwd=str(repo),
                          capture_output=True, text=True, env=env, timeout=120)


def test_the_shipped_command_budgets_the_clean_overlapping_pr(tmp_path):
    result = run_budget_fixture(tmp_path)
    out = result.stdout + result.stderr
    assert result.returncode == 0, out
    assert "re-review budget" in out, out
    assert "#101" in out and "overlap" in out, out
    assert "#202" not in out and "independent" not in out, out
    assert "15-20" in out, out


MUTANTS = [
    (
        "first-parent diff",
        'run(["git", "-C", root, "diff", "--name-only", f"{sha}^1", sha])',
        'run(["git", "-C", root, "diff", "--name-only", f"{sha}^2", sha])',
        lambda mod, repo: case_merge_files_are_first_parent_diff(mod, repo),
    ),
    (
        "merge-base branch diff",
        'run(["git", "-C", root, "diff", "--name-only", f"{base}...{ref}"])',
        'run(["git", "-C", root, "diff", "--name-only", f"{base}..{ref}"])',
        lambda mod, repo: case_branch_files_stop_at_the_merge_base(mod, repo),
    ),
    (
        "overlap intersection",
        'shared = sorted(set(merge_files) & set(pr.get("files") or set()))',
        'shared = sorted(set(pr.get("files") or set()))',
        lambda mod, _repo: case_only_overlapping_open_prs_are_budgeted(mod),
    ),
    (
        "merge state is not a budget filter",
        'shared = sorted(set(merge_files) & set(pr.get("files") or set()))',
        'if pr.get("mergeStateStatus") != "DIRTY":\n            continue\n        shared = sorted(set(merge_files) & set(pr.get("files") or set()))',
        lambda mod, _repo: case_clean_siblings_are_budgeted_too(mod),
    ),
]


@pytest.mark.parametrize("label,old,new,case", MUTANTS, ids=[m[0] for m in MUTANTS])
def test_every_budget_decision_has_a_mutant_that_dies(label, old, new, case,
                                                      merged_repo, branch_repo, tmp_path):
    assert old in SRC, f"mutant '{label}' no longer matches the shipped source"
    mutant = load(SRC.replace(old, new, 1), "pr_restack_mutant", tmp_path)
    repo = merged_repo if label == "first-parent diff" else branch_repo
    with pytest.raises(AssertionError):
        case(mutant, repo)