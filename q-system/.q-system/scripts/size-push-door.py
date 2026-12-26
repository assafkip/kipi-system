#!/usr/bin/env python3
"""The size door at the push (ASK-4617): a branch that would open a PR over the limit stays here.
As a hook: git's pre-push arguments and stdin. The number and the count are change-size.py's. What cannot be
read lets the push go on and is logged; the review's own door counts it again. `install REGISTRY [ONLY]`, called
by kipi-update.sh, sets it as a git config hook in every repo of the registry and of this machine's list: beside
the repo's own hooks, in every worktree, no file added. The list, ~/.config/kipi/size-door-repos.txt, one path a
line, is written by the agent that adds a repo to this machine and read by install only. No list, no hook script,
a repo that is gone or whose git does not run it: exit 1, the updater's 3. No git or a merged row is no failure."""
from __future__ import annotations

import importlib.util, json, os, re, subprocess, sys
from datetime import datetime, timezone
from pathlib import Path

REVIEWS = Path.home() / ".config/kipi/pr-reviews"
HOOK_SCRIPT = ".local/state/kipi/dispatch/kipi-system/q-system/.q-system/scripts/size-push-door.py"
HOOK = {"hook.kipi-size-door.event": "pre-push", "hook.kipi-size-door.command":
        f'f="$HOME/{HOOK_SCRIPT}"; [ -f "$f" ] || exit 0; python3 "$f"'}

def git(root, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=30)
    if r.returncode:
        raise RuntimeError(" ".join(r.stderr.split())[:200] or f"git {args[0]} exited {r.returncode}")
    return r.stdout.strip()

def load_counter():
    spec = importlib.util.spec_from_file_location("change_size", Path(__file__).resolve().with_name("change-size.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

def open_pr(slug: str, branch: str) -> dict | None:
    r = subprocess.run(["gh", "pr", "list", "-R", slug, "--head", branch, "--state", "open", "--limit", "1",
                        "--json", "number,createdAt,body,headRefName,baseRefName"],
                       capture_output=True, text=True, timeout=15)
    if r.returncode:   # no answer is not "no PR": an old or reviewed PR would be refused
        raise RuntimeError("GitHub did not say whether the branch has a PR")
    return next(iter(json.loads(r.stdout)), None)

def judge(root, counter, remote: str, slug: str, default: str, branch: str, sha: str) -> dict:
    # A stacked branch is counted from the pushed branch it stands on, an open PR from its own base.
    under = git(root, "for-each-ref", f"--merged={sha}", f"--no-merged={default}", "--count=20",
                "--sort=-committerdate", "--format=%(refname)", f"refs/remotes/{remote}").split()
    counts = sorted((counter.pr_size(root, b, sha)["lines"], b)
                    for b in [default, *under] if b != f"refs/remotes/{remote}/{branch}")
    if counts[-1][0] <= counter.PR_MAX_LINES:
        return {"answer": "fits"}   # from every base, so GitHub is not asked which one the PR has
    pr = open_pr(slug, branch)
    if pr and any(REVIEWS.glob(f"{slug.replace('/', '_')}__pr-{pr['number']}-*.md")):
        return {"answer": "reviewed"}   # a repair may grow a PR that was read
    base = f"refs/remotes/{remote}/{pr['baseRefName']}" if pr else counts[0][1]
    return counter.pr_door(root, base, pr or {"createdAt": datetime.now(timezone.utc).isoformat(), "headRefName": branch}, head=sha)

def say(text: str) -> None:
    print(f"size door: {text}", file=sys.stderr)

def hook(remote: str, url: str) -> int:
    for name in [n for n in os.environ if n.startswith("GIT_")]:
        del os.environ[name]   # from a worktree git sets GIT_DIR, and the counter then read the wrong repo
    root = git(".", "rev-parse", "--show-toplevel")
    slug, refused = re.sub(r"^.*github\.com[:/]([^/]+/[^/]+?)(\.git)?/?$", r"\1", url), 0
    for line in sys.stdin.read().splitlines():
        _, sha, target, _ = line.split()
        branch = target.removeprefix("refs/heads/")
        # Not a tag, a delete or main. kipi-sync/ copies files reviewed in the skeleton, once 1025 lines (2026-12-26).
        if branch == target or not sha.strip("0") or re.match(r"(main|master)$|kipi-sync/", branch):
            continue
        try:
            default = git(root, "for-each-ref", "--format=%(if)%(symref)%(then)%(symref:short)%(else)%(refname:short)%(end)",
                          *(f"refs/remotes/{remote}/{name}" for name in ("HEAD", "main", "master"))).split()[0]
            if default == f"{remote}/{branch}":
                continue
            verdict = judge(root, load_counter(), remote, slug, default, branch, sha)
        except Exception as exc:   # any fault in the door: the push goes on
            verdict = {"answer": "unknown", "lines": None, "why": f"{type(exc).__name__}: {exc}"[:200]}
        if verdict["answer"] in ("fits", "reviewed", "old"):
            continue
        row = {"ts": datetime.now(timezone.utc).isoformat(), "door": "push", "repo": slug, "branch": branch,
               "head": sha, **{k: verdict.get(k) for k in ("answer", "lines", "why")}}
        REVIEWS.mkdir(parents=True, exist_ok=True)
        with (REVIEWS / "size-door.jsonl").open("a") as fh:
            fh.write(json.dumps(row) + "\n")
        if verdict["answer"] == "unknown":
            say(f"{branch} was not counted ({verdict['why']}); the push goes on")
        elif verdict["answer"] == "too-big":
            refused = 1
            say(f"{branch} is too big for a new PR: {verdict['why']}. " + ", ".join(f"{p} ({n})" for p, n in verdict["files"][:3]))
            say(f"whoever pushes cuts it now, the work stays in {sha[:12]}. For each part that works alone, tests with it:")
            say(f"  git checkout -b <part> {default}; git checkout {sha[:12]} -- <its files>; commit, push, open its PR")
            say("a change that cannot be cut: a line 'Size-exception: <why, 30 characters or more>' in a commit message; it is counted")
    return refused

def install(registry: str, only: str = "") -> int:
    paths = [row["path"] for row in json.loads(Path(registry).read_text())["instances"]
             if only in ("", row.get("name")) and not str(row.get("status", "")).startswith("merged")]
    covered, missing, nogit = 0, [], []
    # A registry outside the home folder is a test's: 18 updater suites run with the real HOME.
    ours = Path(registry).resolve().is_relative_to(Path.home().resolve())
    if ours and not (Path.home() / HOOK_SCRIPT).is_file():   # the hook then lets every push go, without a word
        missing.append(f"the hook's script (~/{HOOK_SCRIPT})")
    if ours and not only:
        try:
            listed = (REVIEWS.parent / "size-door-repos.txt").read_text().splitlines()
            paths += [p for row in listed if (p := row.split("#")[0].strip())]
        except OSError as exc:
            missing.append(f"this machine's list ({exc})")
    for path in dict.fromkeys(Path(p).expanduser().resolve() for p in paths):
        try:
            if path.is_dir() and not any((folder / ".git").exists() for folder in (path, *path.parents)):
                nogit.append(path.name)   # nothing can be pushed from it
                continue
            if Path(git(path, "rev-parse", "--show-toplevel")).resolve() != path:
                raise RuntimeError("a folder inside another repo")
            for key, value in HOOK.items():
                git(path, "config", "--local", "--replace-all", key, value)
            if "kipi-size-door" not in git(path, "hook", "list", "pre-push").splitlines():
                raise RuntimeError("git does not run the hook here")   # a git before 2.54 fails one line up
            covered += 1
        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
            missing.append(f"{path.name} ({exc})")
    print(f"{covered} repos covered" + (f", no git: {', '.join(nogit)}" if nogit else "")
          + (f", ERROR, NOT covered: {'; '.join(missing)}" if missing else ""))
    return 1 if missing else 0

if __name__ == "__main__":
    if sys.argv[1:2] == ["install"]:
        sys.exit(install(*sys.argv[2:]))
    try:
        sys.exit(hook(*(sys.argv[1:] + ["origin", ""])[:2]))
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as fault:
        say(f"could not run ({fault}); the push goes on")
