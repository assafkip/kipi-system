#!/usr/bin/env python3
"""setup_parts.py: the parts of the ticket setup a project needs, in one list (ASK-7405).

WHY. Founder, 2026-12-23: "the other running projects that I have are not running the same
lean and efficient ticket setup that we're running here." The setup reached kipi-system and
nothing compared the other projects with it, so nobody knew which part was missing where.
Both readers use this one list, so a new part cannot reach one of them only:
  new-setup-check.py   the daily job: report() measures every registered project
  kipi-new-instance.sh `setup_parts.py seed <project>` gives a new project the parts

report() only reads the projects. Every missing part names what puts it there (`next`) and
goes into STATE_REL with the day it was first seen missing; the next run reads that file
again. No part opens a ticket or sends an alert.

  seed <project>      write the parts that are absent; a file the project has stays as it is
  install <project>   turn the declared commit check on
  pr <project>        one draft PR in that project with the parts it lacks, made in a
                      throwaway worktree of its own GitHub main; its checkout is not touched
Exit 0 done, 1 a part could not be put there; the line on stderr says which and why.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fleet_sync_commit  # noqa: E402
import skeleton_bytes  # noqa: E402

ROOT = Path(skeleton_bytes.SKELETON)
STATE_REL = ".local/state/kipi/new-setup-parts/latest.json"
_S = "q-system/.q-system/scripts/"
# The files that carry the way of working: the commit check, the tests left to GitHub, the
# small copies, the push check, the automatic commit and the PRD OS and issue runners.
SHARED = ("q-system/.q-system/verify.sh", _S + "tests_on_github.py", _S + "lean-tree.sh",
          _S + "prepush-capability-gate.sh", "q-system/hooks/auto-commit.py",
          "plugins/prd-os/scripts/prd_runner.py", "plugins/kipi-dsse/scripts/issue_runner.py")
COMMIT_CHECK = "verify.sh --staged"
REVIEW_CHECK = "kipi/reviewer-approved"
BRANCH = "kipi-setup/parts"
SEEDED = ("lefthook.yml", ".verify-suites", ".prd-os/config.json", ".gitignore")
_TEST = re.compile(r"(^|/)(test[-_][^/]*\.(py|sh)|[^/]*_test\.py|[^/]*\.test\.[jt]sx?)$")
SYNC = "the daily sync"
SYNC_PR = "the project's sync PR, merged by pr-owner.py"
PROJECT_PR = "setup_parts.py pr <project>"
INSTALL = "setup_parts.py install <project>"
# What this script leaves alone on purpose: a file or hook the project wrote itself. Naming
# `pr` there sent whoever read the list to a command that changes nothing (4 projects of 13).
OWN_CONFIG = f"a PR written by hand under ASK-7405: add `{COMMIT_CHECK}` to the project's own lefthook.yml"
OWN_HOOK = "a PR written by hand under ASK-7405: move the project's own pre-commit hook into lefthook.yml"

LEFTHOOK = """\
# The commit check of this project, written by kipi new (ASK-7405). `lefthook install` turns it on.
pre-commit:
  parallel: true
  commands:
    verify:
      run: bash q-system/.q-system/verify.sh --staged
      fail_text: "verify.sh failed on the staged files. The lines above name the check."

    gitleaks:
      run: gitleaks protect --staged --redact --no-banner
      fail_text: "Secret detected. Run 'gitleaks protect --staged -v' for details."
"""
SUITES = """\
# The folders whose tests verify.sh runs, one a line, each run from inside that folder.
# Add this project's own test folder here with its first test. Without this file verify.sh
# would run the shared q-system tests, which kipi-system already runs, at every commit.
"""


def _git(repo: Path, *args: str) -> str:
    return skeleton_bytes.git(str(repo), *args).strip()


def _hook(repo: Path) -> Path:
    return Path(_git(repo, "rev-parse", "--path-format=absolute", "--git-path", "hooks")) / "pre-commit"


def install_commit_check(repo: Path) -> str:
    """"" when the declared check is installed now, else why not. Never replaces a hook:
    one that is there is the project's own, and `lefthook install` would rename it away."""
    if _hook(repo).exists():
        return "the pre-commit hook there is other code"
    tool = os.environ.get("KIPI_LEFTHOOK_BIN") or shutil.which("lefthook")
    if not tool:
        return "lefthook is not on this machine"
    try:
        r = subprocess.run([tool, "install"], cwd=repo, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"lefthook install: {type(exc).__name__}"
    if r.returncode or not _hook(repo).exists():
        return f"lefthook install exit {r.returncode}: {(r.stderr or r.stdout).strip()[:120]}"
    return ""


def _shared(at: dict, main: dict, ever: dict) -> str:
    """"" when every shared file is kipi-system main's, else the ones that are not."""
    out = []
    for f in SHARED:
        if at.get(f) != main.get(f):
            kind = "absent" if f not in at else "older" if at[f] in ever.get(f, ()) else "own edit"
            out.append(f"{Path(f).name} {kind}")
    return ", ".join(out)


def _slug(repo: Path) -> str:
    m = re.search(r"github\.com[:/]([^/]+/.+?)(\.git)?$", _git(repo, "remote", "get-url", "origin"))
    return m.group(1) if m else ""


def _required(repo: Path, branch: str) -> tuple[bool | None, str]:
    slug = _slug(repo)
    if not slug:
        return None, "no GitHub remote"
    r = subprocess.run(["gh", "api", f"repos/{slug}/branches/{branch}/protection/required_status_checks",
                        "-q", '.contexts|join(",")'], capture_output=True, text=True, timeout=30)
    if r.returncode == 0:
        return REVIEW_CHECK in r.stdout.strip().split(","), f"required: {r.stdout.strip() or 'nothing'}"
    # 404 is GitHub's answer for a branch with no protection. Any other failure is no answer,
    # and no answer is never written down as "missing".
    return (False, "no required check") if "404" in r.stderr + r.stdout else (None, "GitHub did not answer")


def parts(repo: Path, skel: Path, own: bool = False) -> dict:
    """part -> (ok, why, next). ok None: it could not be read, or does not apply here.

    A reader whose repair depends on what it found returns that repair as a third value."""
    out: dict = {}

    def part(name: str, fix: str, read) -> None:
        try:
            ok, why, *own_fix = read()
            fix = own_fix[0] if own_fix else fix
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
            ok, why = None, f"could not read: {str(exc)[:120]}"
        out[name] = (ok, why, fix)

    def ref() -> str:
        return _git(repo, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")

    def level(at: str):
        # Against what the last copy shipped: main's newest commit is ahead of every project
        # from the first merge after the copy on, and then each one read as missing.
        shipped = fleet_sync_commit.picked() or fleet_sync_commit.last_shipped(fleet_sync_commit.HISTORY)
        if not fleet_sync_commit.on_main(skel, shipped, skeleton_bytes.main_ref(str(skel))):
            shipped = skeleton_bytes.main_ref(str(skel))
        want = skeleton_bytes.blobs_at(str(skel), shipped)
        why = _shared(skeleton_bytes.blobs_at(str(repo), at), want, skeleton_bytes.shipped(str(skel)))
        return not why, why or "as the last copy shipped them"

    def commit_check():
        f, hook = repo / "lefthook.yml", _hook(repo)
        on = hook.is_file() and "lefthook" in hook.read_text(errors="ignore")
        if hook.exists() and not on:
            return False, "the pre-commit hook is the project's own", OWN_HOOK
        if not f.is_file():
            return False, "no lefthook.yml", f"{PROJECT_PR}, then {INSTALL} once it is merged"
        if COMMIT_CHECK not in f.read_text(errors="ignore"):
            return False, "lefthook.yml does not run verify.sh", OWN_CONFIG
        return (True, "installed") if on else (False, "declared, not installed", INSTALL)

    if not own:   # kipi-system is where these files come from
        part("shared files here", SYNC, lambda: level("HEAD"))
        part("shared files on GitHub", SYNC_PR, lambda: level(ref()))
    part("commit check", PROJECT_PR, commit_check)
    part("test list", PROJECT_PR, lambda: (
        (repo / ".verify-suites").is_file() or (repo / "q-system/.q-system/capability/expected_tests").is_dir() and own,
        ".verify-suites"))
    part("PRD OS", PROJECT_PR, lambda: ((repo / ".prd-os/config.json").is_file(), ".prd-os/config.json"))
    part("review required", "a change of the project's GitHub setting, asked for in ASK-7405",
         lambda: _required(repo, ref().split("/", 1)[1]))
    return out


def report(home: Path, skel: Path, projects: list, today: str = "") -> list[str]:
    """One line per project, and STATE_REL rewritten. `since` is the first day a part was
    missing and stays until it is seen there, so a repair that never comes shows its age."""
    today = today or datetime.date.today().isoformat()
    path = home / STATE_REL
    try:
        old = json.loads(path.read_text()).get("projects") or {}
    except (OSError, ValueError, AttributeError):
        old = {}
    state, lines, whole = {}, [], 0
    for name, repo in projects:
        if not Path(repo).is_dir():
            lines.append(f"  gone {name}: {repo} is not there")
            state[name] = old.get(name) or {}
            continue
        got = parts(Path(repo), skel, own=name == "kipi-system")
        before = old.get(name) or {}
        row = {}
        for k, (ok, why, fix) in got.items():
            row[k] = {"ok": ok, "why": why}
            since = (before.get(k) or {}).get("since")
            if ok is False:
                row[k].update(next=fix, since=since or today)
            elif ok is None and since:   # a day nobody could look is not a day it was there
                row[k]["since"] = since
        state[name] = row
        miss = [k for k, v in row.items() if v["ok"] is False]
        back = [k for k in row if (before.get(k) or {}).get("ok") is False and row[k]["ok"]]
        unread = [k for k, v in row.items() if v["ok"] is None]
        whole += not miss and not unread
        lines.append(
            f"  {'miss' if miss else 'ok  '} {name}: {len(got) - len(miss) - len(unread)} of {len(got)} parts"
            + (", missing: " + ", ".join(k + ("" if row[k]["since"] == today else f" (since {row[k]['since']})")
                                         for k in miss) if miss else "")
            + ("; not read: " + ", ".join(f"{k} ({row[k]['why']})" for k in unread) if unread else "")
            + (f"; there again: {', '.join(back)}" if back else ""))
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps({"day": today, "projects": state}, indent=1) + "\n")
    os.replace(tmp, path)
    return [f"SETUP {whole} of {len(projects)} projects have every part; which files, and what puts "
            f"each part there: {path}", *lines]


def own_test_folders(repo: Path) -> list[str]:
    """Folders with tests kipi-system does not have, so nothing but this project can run them."""
    main = skeleton_bytes.blobs_at(str(ROOT), skeleton_bytes.main_ref(str(ROOT)))
    own = [f for f in _git(repo, "ls-files").splitlines() if _TEST.search(f) and f not in main]
    return sorted({os.path.dirname(f) or "." for f in own})


def seed(repo: Path) -> list[str]:
    """Write the absent parts. Returns what could not be written.

    A project's own test folders go into the list as comments. An empty list would say "no
    tests here" and they would never run at a commit; running them unseen could stop every
    commit there. So they are named, and whoever makes the PR runs each one and opens its line."""
    bad = []
    suites = SUITES + "".join(f"# own tests, not run yet: {d}\n" for d in own_test_folders(repo))
    for name, text in (("lefthook.yml", LEFTHOOK), (".verify-suites", suites)):
        if not (repo / name).exists():
            (repo / name).write_text(text)
            print(f"  setup: wrote {name}")
    init = ROOT / "plugins/prd-os/scripts/prd_os_init.py"
    r = subprocess.run([sys.executable, "-B", str(init), "--repo-root", str(repo)], capture_output=True, text=True)
    if r.returncode or not (repo / ".prd-os/config.json").is_file():
        bad.append(f"PRD OS: {(r.stderr or r.stdout).strip()[:200]}")
    return bad


def open_pr(repo: Path) -> list[str]:
    """One draft PR with the absent parts. Returns why there is none.

    `-R` and `--base` are always given: in a fork, gh would else open the PR in the
    repository it was forked from."""
    if (repo / ".kipi-no-dispatch").exists():
        return ["the project is closed for the fleet (.kipi-no-dispatch)"]
    slug = _slug(repo)
    if not slug:
        return ["no GitHub remote"]
    _git(repo, "fetch", "-q", "origin")
    base = _git(repo, "symbolic-ref", "--short", "refs/remotes/origin/HEAD").split("/", 1)[1]
    if _git(repo, "ls-remote", "--heads", "origin", BRANCH):
        return [f"{BRANCH} is on GitHub already; that PR comes first"]
    tree = Path(tempfile.mkdtemp(prefix="kipi-setup-")) / "tree"
    _git(repo, "worktree", "add", "-q", "--detach", str(tree), f"origin/{base}")
    try:
        bad = seed(tree)
        if bad:
            return bad
        _git(tree, "add", "--", *[f for f in SEEDED if (tree / f).exists()])
        added = _git(tree, "diff", "--cached", "--name-only").splitlines()
        if not added:
            return ["nothing is absent"]
        _git(tree, "commit", "-q", "-m", "The ticket setup's missing parts (ASK-7405)")
        _git(tree, "push", "-q", "origin", f"HEAD:refs/heads/{BRANCH}")
        body = "The parts of the shared ticket setup this project lacked: " + ", ".join(added) + (
            ".\n\nOnly absent files were added. The commit check is on after "
            "`setup_parts.py install` in the project's checkout.")
        r = subprocess.run(["gh", "pr", "create", "-R", slug, "--draft", "--base", base, "--head", BRANCH,
                            "--title", "The ticket setup's missing parts (ASK-7405)", "--body", body],
                           capture_output=True, text=True, timeout=120)
        if r.returncode:
            return [f"pushed, but no PR: {r.stderr.strip()[:200]}"]
        print(f"  setup: {r.stdout.strip()}")
        return []
    finally:
        # --force: a refused seed leaves its own new files there, and nothing else is in it.
        _git(repo, "worktree", "remove", "--force", str(tree))
        tree.parent.rmdir()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("command", choices=("seed", "install", "pr"))
    ap.add_argument("project", type=Path)
    a = ap.parse_args(argv)
    if a.command == "seed":
        bad = seed(a.project.resolve())
    elif a.command == "pr":
        try:
            bad = open_pr(a.project.resolve())
        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
            bad = [str(exc)[:300]]
    else:
        bad = [w for w in [install_commit_check(a.project.resolve())] if w]
    for why in bad:
        print(f"  setup: NOT done: {why}", file=sys.stderr)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
