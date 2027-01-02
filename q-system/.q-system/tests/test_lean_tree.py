import os
import shutil
import subprocess
from pathlib import Path

import pytest

QSYSTEM = Path(__file__).resolve().parents[1]
SCRIPTS = QSYSTEM / "scripts"
LEAN = SCRIPTS / "lean-tree.sh"
VERIFY = QSYSTEM / "verify.sh"


def run(cmd, *, cwd=None, env=None, check=True):
    p = subprocess.run(cmd, cwd=cwd, env=env, text=True, capture_output=True)
    if check and p.returncode:
        raise AssertionError(f"{cmd} exited {p.returncode}\n{p.stdout}\n{p.stderr}")
    return p


class Repo:
    def __init__(self, root):
        self.root = root
        self.origin = root / "origin.git"
        self.clone = root / "clone"
        self.env = os.environ.copy()
        self.env.pop("DEFAULT_BRANCH", None)  # the worker exports it to the builds it starts
        self.env.update({
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@t",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@t",
        })
        seed = root / "seed"
        run(["git", "init", "-q", "-b", "main", str(seed)], env=self.env)
        self.write(seed, "README.md", "base\n")
        self.write(seed, "pics/old.png", b"old")
        self.write(seed, "pics/keep.png", b"keep")
        self.git(seed, "add", "-A")
        self.git(seed, "commit", "-qm", "base")
        run(["git", "clone", "-q", "--bare", str(seed), str(self.origin)], env=self.env)
        self.git(self.origin, "symbolic-ref", "HEAD", "refs/heads/main")
        run(["git", "clone", "-q", str(self.origin), str(self.clone)], env=self.env)
        self.git(self.clone, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")

    def git(self, repo, *args, check=True, env=None):
        e = self.env.copy()
        if env:
            e.update(env)
        return run(["git", "-C", str(repo), *args], env=e, check=check)

    def write(self, repo, rel, data):
        p = Path(repo) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, bytes):
            p.write_bytes(data)
        else:
            p.write_text(data)
        return p

    def set_rule_on_main(self, text):
        self.write(self.clone, ".kipi-copy-skip", text)
        self.git(self.clone, "add", "-A")
        self.git(self.clone, "commit", "-qm", "copy rule")
        self.git(self.clone, "push", "-q", "origin", "HEAD:main")

    def make_tree(self, name, branch, start="origin/main"):
        tree = self.root / name
        self.git(self.clone, "worktree", "add", "-q", "-B", branch, str(tree), start)
        return tree

    def lean(self, tree, env=None):
        e = self.env.copy()
        if env:
            e.update(env)
        return run(["bash", str(LEAN), str(tree)], env=e, check=False)


@pytest.fixture
def repo(tmp_path):
    return Repo(tmp_path)


def test_no_rule_file_means_no_output_and_all_files_stay(repo):
    tree = repo.make_tree("tree", "topic")
    r = repo.lean(tree)
    assert r.returncode == 0
    assert r.stdout == ""
    assert (tree / "pics/old.png").read_bytes() == b"old"
    assert (tree / "pics/keep.png").read_bytes() == b"keep"


def test_rule_hides_named_picture_keeps_others_and_status_empty(repo):
    repo.set_rule_on_main("pics/old.png\n")
    tree = repo.make_tree("tree", "topic")
    r = repo.lean(tree)
    assert r.returncode == 0
    assert "lean-tree: left out 1 files named in .kipi-copy-skip" in r.stdout
    assert not (tree / "pics/old.png").exists()
    assert (tree / "pics/keep.png").read_bytes() == b"keep"
    assert repo.git(tree, "status", "--porcelain").stdout == ""


@pytest.mark.parametrize("how", ["comment", "deleted"])
def test_no_pattern_left_makes_a_marked_tree_full(repo, how):
    repo.set_rule_on_main("pics/old.png\n")
    tree = repo.make_tree("tree", "topic")
    assert repo.lean(tree).returncode == 0
    assert not (tree / "pics/old.png").exists()

    if how == "comment":
        repo.write(tree, ".kipi-copy-skip", "# no pictures now\n")
        repo.git(tree, "add", "-A")
        repo.git(tree, "commit", "-qm", "empty copy rule")
    else:
        repo.git(tree, "rm", "-q", ".kipi-copy-skip")
        repo.git(tree, "commit", "-qm", "delete copy rule")
        repo.git(repo.clone, "rm", "-q", ".kipi-copy-skip")
        repo.git(repo.clone, "commit", "-qm", "delete copy rule on main")
        repo.git(repo.clone, "push", "-q", "origin", "HEAD:main")
        repo.git(tree, "fetch", "-q", "origin")

    r = repo.lean(tree)
    assert r.returncode == 0
    assert r.stdout == "lean-tree: full copy again, .kipi-copy-skip names nothing now\n"
    assert (tree / "pics/old.png").exists()
    assert repo.git(tree, "config", "--bool", "kipi.leanTree", check=False).stdout.strip() != "true"


def test_foreign_sparse_rule_is_left_as_it_is(repo):
    repo.set_rule_on_main("pics/old.png\n")
    tree = repo.make_tree("tree", "topic")
    repo.git(tree, "sparse-checkout", "set", "--no-cone", "/*", "!/pics/keep.png")
    assert not (tree / "pics/keep.png").exists()

    r = repo.lean(tree)
    assert r.returncode == 0
    assert r.stdout == f"lean-tree: {tree} has a sparse rule of its own; left as it is\n"
    assert not (tree / "pics/keep.png").exists()
    assert repo.git(tree, "config", "--bool", "kipi.leanTree", check=False).stdout.strip() != "true"

    repo.git(tree, "rm", "-q", ".kipi-copy-skip")
    repo.git(tree, "commit", "-qm", "delete copy rule")
    repo.git(repo.clone, "rm", "-q", ".kipi-copy-skip")
    repo.git(repo.clone, "commit", "-qm", "delete copy rule on main")
    repo.git(repo.clone, "push", "-q", "origin", "HEAD:main")
    repo.git(tree, "fetch", "-q", "origin")

    r = repo.lean(tree)
    assert r.returncode == 0
    assert r.stdout == ""
    assert not (tree / "pics/keep.png").exists()


def test_hand_thinned_tree_with_wanted_list_gets_mark_then_goes_full(repo):
    repo.set_rule_on_main("pics/*.png\n")
    tree = repo.make_tree("tree", "topic")
    repo.git(tree, "sparse-checkout", "set", "--no-cone", "/*", "!pics/*.png")

    r = repo.lean(tree)
    assert r.returncode == 0
    assert r.stdout == ""
    assert repo.git(tree, "config", "--bool", "kipi.leanTree").stdout.strip() == "true"

    repo.write(tree, "pics/new.png", b"new")
    repo.git(tree, "add", "-A", "--sparse")
    repo.git(tree, "commit", "-qm", "new picture")
    # git leaves the committed picture on disk, so nothing of this branch is hidden yet.
    r = repo.lean(tree)
    assert (r.returncode, r.stdout) == (0, "")
    assert (tree / "pics/new.png").exists()

    # A merge does this too: git applies its rule again and the picture goes.
    repo.git(tree, "sparse-checkout", "reapply")
    assert not (tree / "pics/new.png").exists()
    r = repo.lean(tree)
    assert r.returncode == 0
    assert "lean-tree: full copy, this branch changes pics/new.png (1 in all)" in r.stdout
    assert (tree / "pics/new.png").read_bytes() == b"new"
    assert repo.git(tree, "config", "--bool", "kipi.leanTree", check=False).stdout.strip() != "true"


@pytest.mark.parametrize("pattern", ["*", "/*", "**", "*.*"])
def test_rule_hiding_everything_or_itself_is_refused(repo, pattern):
    repo.set_rule_on_main(pattern + "\n")
    tree = repo.make_tree("tree", "topic")
    r = repo.lean(tree)
    assert r.returncode == 1
    assert r.stdout == "lean-tree: stays full: .kipi-copy-skip hides every file, or itself\n"
    assert (tree / ".kipi-copy-skip").exists()
    assert (tree / "README.md").exists()
    assert (tree / "pics/old.png").exists()
    assert (tree / "pics/keep.png").exists()


def test_staged_new_picture_stays_full_and_names_it(repo):
    repo.set_rule_on_main("pics/*.png\n")
    tree = repo.make_tree("tree", "topic")
    repo.write(tree, "pics/staged.png", b"staged")
    repo.git(tree, "add", "pics/staged.png")

    r = repo.lean(tree)
    assert r.returncode == 0
    assert "lean-tree: full copy, this branch changes pics/staged.png (1 in all)" in r.stdout
    assert (tree / "pics/staged.png").exists()
    assert (tree / "pics/old.png").exists()


def test_kept_lean_tree_moved_to_picture_branch_gets_the_picture(repo):
    repo.set_rule_on_main("pics/*.png\n")
    source = repo.make_tree("source", "source-topic")
    repo.write(source, "pics/new.png", b"new")
    repo.git(source, "add", "-A")
    repo.git(source, "commit", "-qm", "new picture")
    repo.git(source, "push", "-q", "origin", "HEAD:topic")
    repo.git(repo.clone, "fetch", "-q", "origin", "topic")

    tree = repo.make_tree("tree", "topic")
    assert repo.lean(tree).returncode == 0
    assert not (tree / "pics/old.png").exists()

    repo.git(tree, "checkout", "-q", "-B", "topic", "origin/topic")
    r = repo.lean(tree)
    assert r.returncode == 0
    assert "this branch changes pics/new.png" in r.stdout
    assert (tree / "pics/new.png").read_bytes() == b"new"


def test_second_run_on_a_lean_tree_prints_nothing(repo):
    repo.set_rule_on_main("pics/old.png\n")
    tree = repo.make_tree("tree", "topic")
    assert repo.lean(tree).returncode == 0
    r = repo.lean(tree)
    assert r.returncode == 0
    assert r.stdout == ""


def test_rule_only_on_origin_main_works_for_older_branch(repo):
    repo.git(repo.clone, "branch", "older", "origin/main")
    repo.set_rule_on_main("pics/old.png\n")
    tree = repo.make_tree("tree", "older-topic", "older")
    missing = repo.git(tree, "show", "HEAD:.kipi-copy-skip", check=False)
    assert missing.returncode != 0
    r = repo.lean(tree)
    assert r.returncode == 0
    assert not (tree / "pics/old.png").exists()
    assert (tree / "pics/keep.png").exists()


def test_branch_adding_picture_under_rule_stays_full_and_names_it(repo):
    repo.set_rule_on_main("pics/*.png\n")
    tree = repo.make_tree("tree", "topic")
    repo.write(tree, "pics/new.png", b"new")
    repo.git(tree, "add", "-A")
    repo.git(tree, "commit", "-qm", "new picture")
    r = repo.lean(tree)
    assert r.returncode == 0
    assert "lean-tree: full copy, this branch changes pics/new.png (1 in all)" in r.stdout
    assert (tree / "pics/new.png").read_bytes() == b"new"
    assert (tree / "pics/old.png").exists()


def test_lean_tree_moved_to_picture_branch_becomes_full_and_back_lean(repo):
    repo.set_rule_on_main("pics/*.png\n")
    feature = repo.make_tree("feature", "feature")
    repo.write(feature, "pics/new.png", b"new")
    repo.git(feature, "add", "-A")
    repo.git(feature, "commit", "-qm", "new picture")

    tree = repo.make_tree("tree", "topic")
    r = repo.lean(tree)
    assert r.returncode == 0
    assert not (tree / "pics/old.png").exists()

    repo.git(tree, "checkout", "--detach", "--force", "feature")
    r = repo.lean(tree)
    assert r.returncode == 0
    assert "this branch changes pics/new.png" in r.stdout
    assert (tree / "pics/old.png").exists()

    repo.git(tree, "checkout", "--detach", "--force", "origin/main")
    r = repo.lean(tree)
    assert r.returncode == 0
    assert not (tree / "pics/old.png").exists()


def test_tree_cut_from_lean_tree_is_lean_and_child_full_leaves_parent_lean(repo):
    repo.set_rule_on_main("pics/old.png\n")
    parent = repo.make_tree("parent", "parent")
    assert repo.lean(parent).returncode == 0
    assert not (parent / "pics/old.png").exists()

    child = repo.root / "child"
    repo.git(parent, "worktree", "add", "-q", "--detach", str(child), "HEAD")
    r = repo.lean(child)
    assert r.returncode == 0
    assert not (child / "pics/old.png").exists()

    repo.git(child, "sparse-checkout", "disable")
    assert (child / "pics/old.png").exists()
    assert not (parent / "pics/old.png").exists()


def test_main_checkout_is_refused_and_unchanged(repo):
    repo.set_rule_on_main("pics/old.png\n")
    before = (repo.clone / "pics/old.png").read_bytes()
    r = repo.lean(repo.clone)
    assert r.returncode == 1
    assert "is not a linked worktree; left as it is" in r.stdout
    assert (repo.clone / "pics/old.png").read_bytes() == before
    assert repo.git(repo.clone, "status", "--porcelain").stdout == ""


def test_no_merge_base_means_full_and_exit_1(repo):
    repo.set_rule_on_main("pics/*.png\n")
    tree = repo.make_tree("tree", "topic")
    assert repo.lean(tree).returncode == 0
    assert not (tree / "pics/old.png").exists()

    other = repo.root / "other"
    run(["git", "init", "-q", "-b", "other", str(other)], env=repo.env)
    repo.write(other, ".kipi-copy-skip", "pics/*.png\n")
    repo.write(other, "pics/old.png", b"other")
    repo.write(other, "other.txt", "other\n")
    repo.git(other, "add", "-A")
    repo.git(other, "commit", "-qm", "unrelated")
    other_sha = repo.git(other, "rev-parse", "HEAD").stdout.strip()
    repo.git(repo.clone, "fetch", "-q", str(other), other_sha)
    repo.git(repo.clone, "branch", "-f", "unrelated", other_sha)

    repo.git(tree, "checkout", "--detach", "--force", "unrelated")
    r = repo.lean(tree)
    assert r.returncode == 1
    assert "cannot tell what this branch changes" in r.stdout
    assert (tree / "pics/old.png").read_bytes() == b"other"


def test_negated_rule_means_full_and_exit_1(repo):
    repo.set_rule_on_main("pics/old.png\n")
    tree = repo.make_tree("tree", "topic")
    assert repo.lean(tree).returncode == 0
    assert not (tree / "pics/old.png").exists()

    repo.write(tree, ".kipi-copy-skip", "!pics/old.png\n")
    repo.git(tree, "add", "-A")
    repo.git(tree, "commit", "-qm", "bad rule")
    r = repo.lean(tree)
    assert r.returncode == 1
    assert "a line of .kipi-copy-skip starts with !" in r.stdout
    assert (tree / "pics/old.png").exists()


def test_clean_merge_of_main_changing_hidden_picture_keeps_status_empty(repo):
    repo.set_rule_on_main("pics/old.png\n")
    tree = repo.make_tree("tree", "topic")
    repo.write(tree, "feature.txt", "feature\n")
    repo.git(tree, "add", "-A")
    repo.git(tree, "commit", "-qm", "feature")
    assert repo.lean(tree).returncode == 0
    assert not (tree / "pics/old.png").exists()

    repo.write(repo.clone, "pics/old.png", b"new-main")
    repo.git(repo.clone, "add", "-A")
    repo.git(repo.clone, "commit", "-qm", "main picture")
    repo.git(repo.clone, "push", "-q", "origin", "HEAD:main")

    repo.git(tree, "fetch", "-q", "origin")
    repo.git(tree, "merge", "--no-edit", "-q", "origin/main")
    r = repo.lean(tree)
    assert r.returncode == 0
    assert repo.git(tree, "status", "--porcelain").stdout == ""
    assert repo.git(tree, "show", "HEAD:pics/old.png").stdout == "new-main"


def test_git_add_sparse_in_lean_tree_stages_no_deletion(repo):
    repo.set_rule_on_main("pics/old.png\n")
    tree = repo.make_tree("tree", "topic")
    assert repo.lean(tree).returncode == 0
    repo.write(tree, "README.md", "changed\n")
    repo.git(tree, "add", "-A", "--sparse")
    staged = repo.git(tree, "diff", "--cached", "--name-only").stdout.splitlines()
    assert "README.md" in staged
    assert "pics/old.png" not in staged


def test_git_worktree_remove_without_force_removes_lean_tree(repo):
    repo.set_rule_on_main("pics/old.png\n")
    tree = repo.make_tree("tree", "topic")
    assert repo.lean(tree).returncode == 0
    repo.git(repo.clone, "worktree", "remove", str(tree))
    assert not tree.exists()


def test_git_environment_pointing_at_another_repo_is_ignored(repo):
    repo.set_rule_on_main("pics/old.png\n")
    tree = repo.make_tree("tree", "topic")
    other = repo.root / "env-repo"
    run(["git", "init", "-q", "-b", "main", str(other)], env=repo.env)
    repo.write(other, "other.txt", "other\n")
    repo.git(other, "add", "-A")
    repo.git(other, "commit", "-qm", "other")
    env = {"GIT_DIR": str(other / ".git"), "GIT_INDEX_FILE": str(other / ".git" / "index")}
    r = repo.lean(tree, env=env)
    assert r.returncode == 0
    assert "lean-tree: left out" in r.stdout
    assert not (tree / "pics/old.png").exists()


def test_linear_worker_calls_lean_tree_after_pr_head_move_each_round():
    text = (SCRIPTS / "linear-worker.sh").read_text()
    call = 'bash "$SCRIPT_DIR/lean-tree.sh" "$TREE" 2>&1'
    assert text.count(call) == 1
    assert text.rindex('recut_diverged_tree "$TREE"') < text.index(call)
    assert text.index(call) < text.index("# 3b. THE GUARD SET")


def test_verify_calls_lean_tree():
    text = VERIFY.read_text()
    assert 'bash "$SCRIPT_DIR/scripts/lean-tree.sh" "$WT" || true' in text


def test_verify_staged_really_runs_lean_tree(tmp_path):
    work = tmp_path / "verify-repo"
    seed = tmp_path / "verify-seed"
    origin = tmp_path / "verify-origin.git"
    env = os.environ.copy()
    env.update({
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@t",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@t",
    })
    run(["git", "init", "-q", "-b", "main", str(seed)], env=env)
    q = seed / "q-system" / ".q-system"
    (q / "scripts").mkdir(parents=True)
    shutil.copy(VERIFY, q / "verify.sh")
    shutil.copy(LEAN, q / "scripts" / "lean-tree.sh")
    (seed / "good.py").write_text("print('ok')\n")
    (seed / "good.json").write_text('{"a": 1}\n')
    (seed / "good.sh").write_text("echo hi\n")
    (seed / ".kipi-copy-skip").write_text("pics/old.png\n")
    (seed / "pics").mkdir()
    (seed / "pics" / "old.png").write_bytes(b"old")
    (seed / "pics" / "keep.png").write_bytes(b"keep")
    run(["git", "-C", str(seed), "add", "-A"], env=env)
    run(["git", "-C", str(seed), "commit", "-qm", "base"], env=env)
    run(["git", "clone", "-q", "--bare", str(seed), str(origin)], env=env)
    run(["git", "-C", str(origin), "symbolic-ref", "HEAD", "refs/heads/main"], env=env)
    run(["git", "clone", "-q", str(origin), str(work)], env=env)
    run(["git", "-C", str(work), "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main"], env=env)
    (work / "good.py").write_text("print('changed')\n")
    run(["git", "-C", str(work), "add", "good.py"], env=env)
    r = run(["bash", "q-system/.q-system/verify.sh", "--staged"], cwd=work, env=env, check=False)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "lean-tree: left out" in r.stdout


# Fourth copy of the same defect, rca-snapshot-assumes-full-tree-2026-12-23.
def index_writers_without_sparse(files):
    bad = []
    for name, text in files:
        lines = [line for line in text.splitlines() if not line.lstrip().startswith("#")]
        sets_index = any("GIT_INDEX_FILE=" in line or '"GIT_INDEX_FILE":' in line
                         or '["GIT_INDEX_FILE"] =' in line for line in lines)
        if sets_index and any('"add", "-A"' in line and "--sparse" not in line
                              for line in lines):
            bad.append(name)
            continue
        if name.startswith("q-system/hooks/") and any(
                '"git", "add"' in line and "--sparse" not in line for line in lines):
            bad.append(name)
    return bad


def test_every_index_writer_reads_hidden_paths():
    root = Path(__file__).resolve().parents[3]
    tracked = run(["git", "ls-files", "*.py"], cwd=root).stdout.splitlines()
    files = []
    for name in tracked:
        wrapped = "/" + name
        if (name.rsplit("/", 1)[-1].startswith("test_")
                or "/test/" in wrapped or "/tests/" in wrapped):
            continue
        files.append((name, (root / name).read_text()))
    assert index_writers_without_sparse(files) == []
    looked = [name for name, _ in files]
    assert "q-system/hooks/auto-commit.py" in looked
    assert "q-system/.q-system/scripts/worktree-reaper.py" in looked
    assert "plugins/kipi-dsse/scripts/issue_runner.py" in looked


def test_snapshot_builder_check_names_a_bad_file():
    bad = (
        "import os\n"
        "env = dict(os.environ, GIT_INDEX_FILE='/tmp/index')\n"
        "subprocess.run([\"git\", \"add\", \"-A\"], env=env)\n"
    )
    good = (
        "import os\n"
        "env = dict(os.environ, GIT_INDEX_FILE='/tmp/index')\n"
        "subprocess.run([\"git\", \"add\", \"-A\", \"--sparse\"], env=env)\n"
    )
    hook_bad = 'run(["git", "add", "--"] + files)\n'
    hook_good = 'run(["git", "add", "--sparse", "--"] + files)\n'
    assert index_writers_without_sparse([
        ("bad.py", bad),
        ("good.py", good),
        ("q-system/hooks/bad.py", hook_bad),
        ("q-system/hooks/good.py", hook_good),
        ("scripts/other.py", hook_bad),
    ]) == ["bad.py", "q-system/hooks/bad.py"]


def test_failed_temp_write_is_not_an_empty_rule(repo, tmp_path):
    # A full disk: the write fails, and an empty rule would bring every picture back.
    repo.set_rule_on_main("pics/old.png\n")
    tree = repo.make_tree("tree", "topic")
    assert repo.lean(tree).returncode == 0
    assert not (tree / "pics/old.png").exists()
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "awk").write_text("#!/bin/sh\necho 'awk: No space left on device' >&2\nexit 2\n")
    (fake / "awk").chmod(0o755)
    r = repo.lean(tree, {"PATH": "%s:%s" % (fake, os.environ["PATH"])})
    assert r.returncode == 1
    assert "could not write a temp file" in r.stdout
    assert not (tree / "pics/old.png").exists()


# --- an older worker tree takes main before its next build (ASK-7719) ---

WORKER = {"DEFAULT_BRANCH": "main"}


def _behind(repo, tree_text, subject="other work (ASK-2) (#9)"):
    """A tree with its own commit, and a main that moved after it was cut."""
    tree = repo.make_tree("tree", "sana/ask-1")
    repo.write(tree, "feature.txt", tree_text)
    repo.git(tree, "add", "-A")
    repo.git(tree, "commit", "-qm", "feature")
    repo.write(repo.clone, "hook.txt", "new hook\n")
    repo.write(repo.clone, "feature.txt", "main\n")
    repo.git(repo.clone, "add", "-A")
    repo.git(repo.clone, "commit", "-qm", subject)
    repo.git(repo.clone, "push", "-q", "origin", "HEAD:main")
    repo.git(tree, "fetch", "-q", "origin")
    return tree


def _state(repo, tree):
    reads = (("rev-parse", "HEAD"), ("status", "--porcelain"), ("diff", "HEAD"))
    return [repo.git(tree, *a).stdout for a in reads] + [(tree / "feature.txt").read_text()]


def test_a_kept_tree_takes_main_and_keeps_its_own_commit(repo):
    tree = _behind(repo, "main\n")
    own = repo.git(tree, "rev-parse", "HEAD").stdout.strip()
    r = repo.lean(tree, WORKER)
    assert r.returncode == 0 and "took main" in r.stdout, r.stdout + r.stderr
    assert (tree / "hook.txt").read_text() == "new hook\n"
    repo.git(tree, "merge-base", "--is-ancestor", own, "HEAD")
    assert repo.git(tree, "status", "--porcelain").stdout == ""
    assert repo.lean(tree, WORKER).stdout == "", "a second run has nothing to take"


def test_a_conflict_leaves_the_tree_as_it_was(repo):
    tree = _behind(repo, "mine\n")
    before = _state(repo, tree)
    r = repo.lean(tree, WORKER)
    assert r.returncode == 0 and "did not take main" in r.stdout, r.stdout + r.stderr
    assert _state(repo, tree) == before
    assert not repo.git(tree, "rev-parse", "-q", "--verify", "MERGE_HEAD", check=False).stdout


@pytest.mark.parametrize("why", ["edited", "staged", "untracked", "detached", "another caller", "merged before"])
def test_a_tree_that_must_not_move_is_left_alone(repo, why):
    tree = _behind(repo, "main\n", *(["the work (ASK-1) (#8)"] if why == "merged before" else []))
    if why == "detached":
        repo.git(tree, "checkout", "-q", "--detach")
    elif why not in ("another caller", "merged before"):
        repo.write(tree, "new.txt" if why == "untracked" else "README.md", "half done\n")
        if why == "staged":
            repo.git(tree, "add", "-A")
    before = _state(repo, tree)
    r = repo.lean(tree, None if why == "another caller" else WORKER)
    assert r.returncode == 0 and r.stdout == "", r.stdout + r.stderr
    assert _state(repo, tree) == before and not (tree / "hook.txt").exists()


def test_the_worker_exports_the_branch_this_reads():
    text = (SCRIPTS / "linear-worker.sh").read_text()
    assert text.index("\nexport DEFAULT_BRANCH\n") < text.index('lean-tree.sh" "$TREE"')
