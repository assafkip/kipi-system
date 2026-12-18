"""A pinned checkout that will not advance says WHICH cause fired, with its evidence (ASK-7133).

The scar. com.kipi.checkout-follow filed a ticket reading "its pinned checkout ... could
not advance to origin/main (dirty or diverged), so it is running old code (cb2e46c5). A
job must not write inside its checkout. Run `git -C <tree> status` to see what it wrote."
Measured 2026-12-16 in ~/.config/kipi/job-pinned.log: that refusal fired ONCE in 35 runs
and the next 5-minute tick advanced the tree cleanly, so by the time anyone read the
ticket `git status` printed nothing and the ticket carried no evidence at all. The
worktree reflog agrees: 34 `checkout: moving ... to origin/main` entries, none at the
06:03:20Z tick.

Three faults behind one sentence:
  1. `git status --porcelain` ran with `2>/dev/null` and NO return-code check, so a
     status that FAILED read as a clean tree and the advance went ahead ungraded.
  2. Tracked dirt (a bug in the job) and a refused `git checkout` on a clean tree (a
     lock, a missing ref, the disk) got the same words.
  3. The refusal reached ~/.config/kipi/job-pinned.log only. The job's own
     StandardErrorPath log said nothing.

What this pins. Each cause names itself and carries what was measured at the time, into
both logs and into the page; and a page is filed only once a refusal survives two
consecutive runs, so one self-healing tick does not open a ticket whose consumer has
nothing to do. What it does NOT pin, on purpose: forcing. The wrapper still never runs
`reset --hard`, `checkout -f` or `git clean`, and a refused advance still runs the job on
the head it has (kipi-job-pinned.sh lines 20-25).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
WRAPPER_REL = "q-system/.q-system/scripts/kipi-job-pinned.sh"
LABEL = "com.kipi.example"


def _git(*args, cwd):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t",
                    "-c", "init.defaultBranch=main", *args],
                   cwd=str(cwd), check=True, capture_output=True, text=True)


@pytest.fixture
def pinned(tmp_path):
    """A scratch skeleton with its own bare origin and one pinned worktree, the shape
    install-plist.sh builds (fixture pattern from test_run_checkout_ask_7062.py)."""
    origin = tmp_path / "remote" / "kipi-system.git"
    skel = tmp_path / "skel"
    origin.parent.mkdir(parents=True)
    skel.mkdir()
    _git("init", "-q", "--bare", str(origin), cwd=tmp_path)
    _git("init", "-q", cwd=skel)
    _git("remote", "add", "origin", str(origin), cwd=skel)
    (skel / WRAPPER_REL).parent.mkdir(parents=True)
    shutil.copy(REPO / WRAPPER_REL, skel / WRAPPER_REL)
    (skel / "instance-registry.json").write_text(json.dumps({"instances": []}))
    _git("add", "-A", cwd=skel)
    _git("commit", "-qm", "seed", cwd=skel)
    _git("push", "-q", "origin", "HEAD:main", cwd=skel)
    _git("fetch", "-q", "origin", cwd=skel)
    tree = tmp_path / "jobs" / LABEL / "kipi-system"
    tree.parent.mkdir(parents=True)
    _git("worktree", "add", "-q", "--detach", str(tree), "origin/main", cwd=skel)
    # A second commit on origin/main, so an advance is available to refuse.
    (skel / "moved.txt").write_text("after\n")
    _git("add", "-A", cwd=skel)
    _git("commit", "-qm", "second", cwd=skel)
    _git("push", "-q", "origin", "HEAD:main", cwd=skel)
    (tmp_path / "state").mkdir()
    notify = tmp_path / "notify.sh"
    notify.write_text('#!/bin/sh\nprintf "%s\\n" "$@" >> "$KIPI_TEST_PAGES"\n')
    notify.chmod(0o755)
    return skel, tree, tmp_path


def _run(tree: Path, tmp: Path, *, path_prefix: Path | None = None):
    env = {k: v for k, v in os.environ.items()
           if k not in ("KIPI_INSTANCE_REGISTRY", "KIPI_SKELETON", "KIPI_JOB_READS_PRIMARY")}
    env.update(KIPI_JOB_PIN_LOG=str(tmp / "state" / "job-pinned.log"),
               KIPI_NOTIFY=str(tmp / "notify.sh"),
               KIPI_TEST_PAGES=str(tmp / "state" / "pages.txt"))
    if path_prefix is not None:
        env["PATH"] = f"{path_prefix}{os.pathsep}{env.get('PATH', '')}"
    return subprocess.run(["/bin/bash", str(tree / WRAPPER_REL), "/bin/sh", "-c", "echo ran"],
                          env=env, capture_output=True, text=True, timeout=120)


def _log(tmp: Path) -> str:
    p = tmp / "state" / "job-pinned.log"
    return p.read_text() if p.exists() else ""


def _pages(tmp: Path) -> str:
    p = tmp / "state" / "pages.txt"
    return p.read_text() if p.exists() else ""


def _porcelain(tree: Path) -> str:
    return subprocess.run(["git", "-C", str(tree), "status", "--porcelain"],
                          capture_output=True, text=True, check=True).stdout


def _stub_git(tmp: Path, failing_subcommand: str) -> Path:
    """A `git` on PATH that fails one subcommand and passes everything else through."""
    real = shutil.which("git")
    d = tmp / "stub"
    d.mkdir(exist_ok=True)
    stub = d / "git"
    stub.write_text(
        "#!/bin/sh\n"
        f'for a in "$@"; do if [ "$a" = "{failing_subcommand}" ]; then\n'
        '  echo "fatal: stubbed git failure" >&2; exit 128; fi; done\n'
        f'exec {real} "$@"\n')
    stub.chmod(0o755)
    return d


# --- the job still runs, and the checkout stays clean ---------------------------------

def test_a_clean_tree_advances_and_the_checkout_stays_clean(pinned):
    _skel, tree, tmp = pinned
    p = _run(tree, tmp)
    assert p.returncode == 0, p.stderr
    assert "ran" in p.stdout
    assert "advanced" in _log(tmp)
    # Acceptance criterion 1 of the DoR: the wrapper writes nothing inside the checkout.
    assert _porcelain(tree) == ""
    assert _pages(tmp) == ""


# --- each cause names itself, with its evidence ----------------------------------------

def test_tracked_dirt_names_the_dirty_paths_in_the_log_and_the_page(pinned):
    _skel, tree, tmp = pinned
    (tree / "instance-registry.json").write_text('{"instances": [{"name": "written-by-the-job"}]}')
    first = _run(tree, tmp)
    second = _run(tree, tmp)
    assert first.returncode == 0 and second.returncode == 0
    log = _log(tmp)
    assert "dirty:" in log
    assert "instance-registry.json" in log, "the ticket must name the path at the time it was measured"
    pages = _pages(tmp)
    assert "instance-registry.json" in pages, "a page telling Sana to run git status later is not evidence"
    assert _porcelain(tree).strip().endswith("instance-registry.json"), "the edit is never discarded"


def test_a_clean_tree_that_cannot_advance_says_so_instead_of_blaming_the_job(pinned):
    skel, tree, tmp = pinned
    # Clean tree, unresolvable upstream: a lock, a missing ref or the disk, never a write.
    _git("remote", "set-url", "origin", str(tmp / "gone.git"), cwd=skel)
    _git("update-ref", "-d", "refs/remotes/origin/main", cwd=skel)
    _run(tree, tmp)
    _run(tree, tmp)
    log, pages = _log(tmp), _pages(tmp)
    assert "checkout-refused:" in log
    assert "the tree is clean" in pages
    assert "dirty" not in pages.replace("checkout-refused", "")
    assert _porcelain(tree) == ""


def test_a_failing_git_status_is_not_read_as_a_clean_tree(pinned):
    _skel, tree, tmp = pinned
    stub = _stub_git(tmp, "status")
    _run(tree, tmp, path_prefix=stub)
    _run(tree, tmp, path_prefix=stub)
    log = _log(tmp)
    assert "status-failed:" in log, "an ungraded tree must not be reported as clean"
    assert "stubbed git failure" in log, "git's own reason is the evidence"
    assert "status-failed" in _pages(tmp)


# --- the job's own log, and the page only when it persists ------------------------------

def test_the_refusal_reaches_the_job_s_own_stderr(pinned):
    _skel, tree, tmp = pinned
    (tree / "instance-registry.json").write_text('{"instances": [{"name": "x"}]}')
    p = _run(tree, tmp)
    # launchd points StandardErrorPath at the job's own log; the wrapper's stderr is what
    # lands there. Before ASK-7133 the refusal existed only in job-pinned.log.
    assert "could not advance to origin/main" in p.stderr
    assert "dirty:" in p.stderr


def test_one_refusal_files_nothing_and_two_in_a_row_file_once(pinned):
    _skel, tree, tmp = pinned
    (tree / "instance-registry.json").write_text('{"instances": [{"name": "x"}]}')
    _run(tree, tmp)
    assert _pages(tmp) == "", "one self-healing tick must not open a ticket (ticket-needs-consumer.md)"
    _run(tree, tmp)
    assert _pages(tmp).count("could not advance") == 1
    _run(tree, tmp)
    assert _pages(tmp).count("could not advance") == 1, "the daily page window still holds"


def test_a_successful_advance_clears_the_streak_and_the_paged_mark(pinned):
    _skel, tree, tmp = pinned
    reg = tree / "instance-registry.json"
    original = reg.read_text()
    reg.write_text('{"instances": [{"name": "x"}]}')
    _run(tree, tmp)
    _run(tree, tmp)
    assert _pages(tmp).count("could not advance") == 1
    reg.write_text(original)
    assert _run(tree, tmp).returncode == 0
    assert "advanced" in _log(tmp)
    assert not (tmp / "state" / f"job-pinned-refused-{LABEL}").exists()
    assert not (tmp / "state" / f"job-pinned-paged-{LABEL}").exists()
    # The streak restarts from zero, so the next single refusal is silent again.
    reg.write_text('{"instances": [{"name": "y"}]}')
    _run(tree, tmp)
    assert _pages(tmp).count("could not advance") == 1


# --- the contract this change does NOT touch -------------------------------------------

def test_the_wrapper_still_refuses_and_never_forces():
    # Code only: the header names these words to say it does NOT run them.
    code = "\n".join(l for l in (REPO / WRAPPER_REL).read_text().splitlines()
                     if not l.lstrip().startswith("#"))
    for forbidden in ("reset --hard", "checkout -f", "git clean", "clean -fd"):
        assert forbidden not in code, forbidden
