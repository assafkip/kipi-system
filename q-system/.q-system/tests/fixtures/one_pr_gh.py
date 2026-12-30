#!/usr/bin/env python3
"""A GitHub with one pull request, for tests that run the real reviewer (ASK-3829).

Code lives in $ONE_PR/origin.git, the PR and the commit statuses in $ONE_PR/gh.json. As on GitHub, a head
nobody judged carries the reviewer-floor red. A file named no-status refuses every new status. Every call is logged; an unknown one exits 1 and is logged too.
"""
import fcntl
import json
import os
import subprocess
import sys
from pathlib import Path

D, A = Path(os.environ["ONE_PR"]), sys.argv[1:]
CTX, FLOOR = "kipi/reviewer-approved", "no reviewer verdict at this head (floor: absent is not approved)"
# One call at a time: a call reads the whole file and writes it back, and one beside it took a second reader's approval away.
LOCK = (D / "gh.lock").open("w")
fcntl.flock(LOCK, fcntl.LOCK_EX)
STATE = json.loads((D / "gh.json").read_text())


def opt(*names, default=""):
    return next((A[i + 1] for i, a in enumerate(A[:-1]) if a in names), default)


def answer(value):
    ask = opt("-q", "--jq")
    if not ask:
        print(json.dumps(value))
        return 0
    return subprocess.run(["jq", "-rc", ask], input=json.dumps(value), text=True).returncode


def git(*args):
    return subprocess.run(["git", "-C", str(D / "origin.git"), *args], capture_output=True, text=True).stdout.strip()


def opt_ref():
    return next((a.split("ref=")[1] for a in A if "ref=" in a), "main")


def judged(sha):
    return STATE["statuses"].get(sha, []) + [{"context": CTX, "state": "failure", "description": FLOOR}]


def pr():
    head = git("rev-parse", "--verify", "--quiet", "refs/heads/" + STATE["branch"])
    dirty = subprocess.run(["git", "-C", str(D / "origin.git"), "merge-tree", "--write-tree", "main", STATE["branch"]], capture_output=True).returncode == 1
    return {"number": 7, "title": STATE["title"], "body": "", "state": "OPEN", "headRefName": STATE["branch"], "baseRefName": "main",
            "headRefOid": head, "mergeable": "MERGEABLE", "mergeStateStatus": "DIRTY" if dirty else "BLOCKED", "isDraft": False, "labels": [], "comments": [],
            "autoMergeRequest": {"mergeMethod": "SQUASH"} if STATE.get("armed") else None,
            "url": "https://github.com/o/kipi-system/pull/7",
            "statusCheckRollup": [{"context": s["context"], "state": s["state"].upper()} for s in judged(head)[:1]]}


def main():
    path = next((a for a in A[1:] if "/" in a and " " not in a and not a.startswith("-")), "").split("?")[0]
    parts = path.split("/")
    if A[:2] == ["pr", "create"]:
        if not git("rev-parse", "--verify", "--quiet", "refs/heads/" + STATE["branch"]):
            return 1   # GitHub opens no PR for a branch nobody pushed
        STATE.update(opened=True, title=opt("--title"))
        print("https://github.com/o/kipi-system/pull/7")
    elif A[:2] == ["repo", "view"]:
        return answer({"nameWithOwner": "o/kipi-system", "defaultBranchRef": {"name": "main"}, "visibility": "PRIVATE"})
    elif A[0] == "api" and parts[-3:-2] in (["branches"], ["commits"]) and "/".join(parts[-2:]) == STATE["branch"]:
        head = git("rev-parse", "--verify", "--quiet", "refs/heads/" + STATE["branch"])
        return answer({"name": STATE["branch"], "sha": head}) if head else print("gh: Branch not found (HTTP 404)", file=sys.stderr) or 1
    elif A[0] == "api" and "/git/matching-refs/" in path:
        return answer([{"ref": "refs/heads/" + STATE["branch"]}])
    elif not STATE.get("opened", True):
        return 0 if A[:2] == ["pr", "list"] else 1
    elif A[:2] == ["pr", "close"]:
        STATE.update(opened=False, closed=True)
    elif A[:2] == ["pr", "merge"]:
        STATE["armed"] = "--disable-auto" not in A
    elif A[:2] == ["pr", "view"]:
        return answer(pr())
    elif A[:2] == ["pr", "checks"]:
        head = pr()["headRefOid"]
        checks = STATE.get("checks", {"validate": "pass"})
        if STATE.get("red_head") and STATE["red_head"] != head:
            checks = {"validate": "pass"}
        return answer([*({"name": n, "bucket": b} for n, b in checks.items()), {"name": CTX, "bucket": "pass"}])
    elif A[:2] == ["pr", "list"]:
        mine = opt("--head", default=STATE["branch"]) == STATE["branch"] and opt("--state", default="open") in ("open", "all")
        return answer([pr()] if mine else [])
    elif A[:2] == ["pr", "diff"]:
        print(git("diff", *(a for a in A if a == "--name-only"), f"main...{pr()['headRefOid']}"))
        return 0
    elif A[0] == "api" and "/statuses/" in path:
        if (D / "no-status").exists():
            return 1
        row = dict(a.split("=", 1) for f, a in zip(A, A[1:]) if f == "-f")
        STATE["statuses"].setdefault(parts[-1], []).insert(0, {"creator": {"login": "bot"}, **row})
    elif A[0] == "api" and "/issues/comments/" in path:   # the verdict comment that an approving status links
        return answer({"id": int(parts[-1]), "user": {"login": "bot"}, "body": "## Verdict: APPROVE", "created_at": "2026-12-29T00:00:00Z",
                       "html_url": pr()["url"] + "#issuecomment-1", "issue_url": "https://api.github.com/repos/o/kipi-system/issues/7"})
    elif A[0] == "api" and path.endswith("/pulls/7/files"):
        rows = [r.split("\t") for r in git("diff", "--name-status", "--no-renames", f"main...{pr()['headRefOid']}").splitlines()]
        return answer([{"status": {"A": "added", "D": "removed"}.get(r[0], "modified"), "filename": r[1]} for r in rows])
    elif A[0] == "api" and path.endswith("/pulls/7/commits"):
        rows = [r.split() for r in git("rev-list", "--parents", "--reverse", f"main..{pr()['headRefOid']}").splitlines()]
        return answer([{"sha": r[0], "parents": [{"sha": x} for x in r[1:]]} for r in rows])
    elif A[0] == "api" and path.endswith("/issues/7/comments"):
        return answer([{"id": int(f.name[8:]), "user": {"login": "bot"}, "body": f.read_text()} for f in sorted(D.glob("comment-*"))])
    elif A[0] == "api" and "/contents/" in path:
        ref, name = opt_ref(), path.split("/contents/")[1]
        if git("cat-file", "-t", f"{ref}:{name}") == "blob":
            print(git("show", f"{ref}:{name}"))
            return 0
        names = git("ls-tree", "--name-only", ref, name.rstrip("/") + "/").split()
        if not names:
            print("gh: Not Found (HTTP 404)", file=sys.stderr)
            return 1
        return answer([{"name": n.rsplit("/", 1)[1], "path": n} for n in names])
    elif A[0] == "api" and parts[-1] == "statuses":
        return answer(judged(parts[-2]))
    elif A[0] == "api" and parts[-1] == "status":
        return answer({"statuses": judged(parts[-2])[:1]})
    elif A[0] == "api" and parts[-1] == "check-runs":
        return answer({"check_runs": []})
    else:
        return 1
    (D / "gh.json").write_text(json.dumps(STATE))
    return 0


code = main()
with (D / "gh.calls").open("a") as log:
    log.write(f"{code} {' '.join(A)}\n".replace("\n", " ") + "\n")
sys.exit(code)
