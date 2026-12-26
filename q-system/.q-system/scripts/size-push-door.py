#!/usr/bin/env python3
"""The size door at the push (ASK-4617): a push that makes a PR over the limit is refused here.

A git pre-push hook. The limit and the count are change-size.py's. A branch that is over the limit already
may be pushed as long as it does not grow: closing records, a merge of main and a cut have to get through.
What cannot be counted goes on and says so; the review's own door counts it again.
`install REPO...` sets it as a git config hook: beside the repo's own hooks, in every worktree, no file added.
REPO is a path, or the folder name of a line in ~/.config/kipi/size-door-repos.txt.
"""
from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

HOOK_SCRIPT = ".local/state/kipi/dispatch/kipi-system/q-system/.q-system/scripts/size-push-door.py"
HOOK = {"hook.kipi-size-door.event": "pre-push", "hook.kipi-size-door.command":
        # Git puts the remote's name and address behind the last word, so the script call has to stand last.
        f'f="$HOME/{HOOK_SCRIPT}"; [ -f "$f" ] || {{ echo "size door: its script is missing, '
        'this push was not counted" >&2; exit 0; }; python3 "$f"'}


def git(root, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=30)
    if r.returncode:
        raise RuntimeError(" ".join(r.stderr.split())[:200] or f"git {args[0]} exited {r.returncode}")
    return r.stdout.strip()


def open_pr_base(url: str, branch: str) -> str | None:
    slug = re.sub(r"^.*github\.com[:/]([^/]+/[^/]+?)(\.git)?/?$", r"\1", url)
    try:
        r = subprocess.run(["gh", "pr", "list", "-R", slug, "--head", branch, "--state", "open", "--limit", "1",
                            "--json", "baseRefName"], capture_output=True, text=True, timeout=15)
        if r.returncode:
            raise ValueError("gh pr list failed")
        rows = json.loads(r.stdout)
        return rows[0]["baseRefName"] if rows else None
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, IndexError, TypeError) as exc:
        raise RuntimeError("GitHub did not say which base the PR has") from exc


def say(text: str) -> None:
    print(f"size door: {text}", file=sys.stderr)


def hook(remote: str, url: str) -> int:
    root, refused = git(".", "rev-parse", "--show-toplevel"), 0
    for line in sys.stdin.read().splitlines():
        _, sha, target, old = line.split()
        branch = target.removeprefix("refs/heads/")
        # kipi-sync/ is the updater's copy of files that were reviewed in the skeleton.
        if branch == target or not sha.strip("0") or branch in ("main", "master") or branch.startswith("kipi-sync/"):
            continue
        try:
            default = git(root, "for-each-ref", "--format=%(if)%(symref)%(then)%(symref:short)%(else)%(refname:short)%(end)",
                          *(f"refs/remotes/{remote}/{name}" for name in ("HEAD", "main", "master"))).split()[0]
            if default == f"{remote}/{branch}":
                continue
            spec = importlib.util.spec_from_file_location(
                "change_size", Path(__file__).resolve().with_name("change-size.py"))
            counter = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(counter)
            under = git(root, "for-each-ref", f"--merged={sha}", f"--no-merged={default}", "--count=20",
                        "--sort=-committerdate", "--format=%(refname)", f"refs/remotes/{remote}").split()
            counts = sorted((counter.pr_size(root, base, sha)["lines"], base)
                            for base in [default, *under] if base != f"refs/remotes/{remote}/{branch}")
            if counts[-1][0] <= counter.PR_MAX_LINES:
                continue
            base = counts[0][1]
            if counts[0][0] <= counter.PR_MAX_LINES:
                named = open_pr_base(url, branch)
                if named:
                    base = f"refs/remotes/{remote}/{named}"
            size = counter.pr_size(root, base, sha)
            if size["lines"] <= counter.PR_MAX_LINES:
                continue
            if old.strip("0") and counter.pr_size(root, base, old)["lines"] >= size["lines"]:
                say(f"{branch} has {size['lines']} changed lines, over {counter.PR_MAX_LINES}. This push does not grow it, "
                    "so it goes. No model reads it until it is cut.")
                continue
        except Exception as exc:
            say(f"{branch} was not counted ({type(exc).__name__}: {exc}), the push goes on")
            continue
        refused = 1
        files = ", ".join(f"{path} ({n})" for path, n in size["files"][:3])
        say(f"{branch} has {size['lines']} changed lines from {base}, over {counter.PR_MAX_LINES}: {files}")
        say(f"whoever pushes cuts it now, the work stays in {sha[:12]}. For each part that works alone, with its tests:")
        say(f"  git checkout -b <part> {default}; git checkout {sha[:12]} -- <its files>; commit, push, open its PR")
        say("a part that stands on another part: push that one first")
    return refused


def install(paths) -> int:
    failed = not paths
    if not paths:
        print("install needs at least one repo", file=sys.stderr)
    listing = Path.home() / ".config/kipi/size-door-repos.txt"
    lines = listing.read_text().split("\n") if listing.is_file() else []
    listed = {Path(line).name: line for line in map(str.strip, lines) if line and not line.startswith("#")}
    for name in paths:
        path = Path(listed.get(name, name)).expanduser().resolve()
        try:
            if not (Path.home() / HOOK_SCRIPT).is_file():
                raise RuntimeError("the hook's script is missing")
            if Path(git(path, "rev-parse", "--show-toplevel")).resolve() != path:
                raise RuntimeError("a folder inside another repo")
            for key, value in HOOK.items():
                git(path, "config", "--local", "--replace-all", key, value)
            if "kipi-size-door" not in git(path, "hook", "list", "pre-push").splitlines():
                raise RuntimeError("git does not run the hook here")
        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
            failed = True
            print(f"NOT covered: {name} ({exc})")
        else:
            print(f"covered: {name}")
    return int(failed)


if __name__ == "__main__":
    if sys.argv[1:2] == ["install"]:
        sys.exit(install(sys.argv[2:]))
    try:
        sys.exit(hook(*(sys.argv[1:] + ["origin", ""])[:2]))
    except Exception as exc:
        say(f"could not run ({type(exc).__name__}: {exc}), the push goes on")
