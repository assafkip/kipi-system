#!/usr/bin/env python3
"""Self-test: pr-restack.py resolves an append-only ledger conflict, and only that.

THE DEFECT (ASK-7759, measured 2026-12-21). pr-owner ran 4 restacks. All 4 ended
"restacked 0, conflicted 1". 3 of them (assafkip/ASK_AI_consultant #1048, #1051,
#1060) conflicted ONLY on .prd-os/receipts.jsonl, an append-only ledger. That repo
has no .gitattributes; the skeleton declares the path merge=union, and GitHub
never runs a merge driver, so the PRs read CONFLICTING forever.

THE REAL SHAPE, not a plain scratch clone:
  - a bare origin and a clone of it, the clone being the instance's main
    checkout, with a human's uncommitted and untracked files in it;
  - the clone carries NO .gitattributes, as the consulting repo does;
  - pr-restack.py runs from this skeleton checkout (as pr-owner runs it), cwd the
    instance checkout, and pushes to the bare origin.
Only `gh` is stubbed: it lists the fixture's PRs as DIRTY.

Run: python3 test_pr_restack_union.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

TOOL = Path(__file__).resolve().parent / "pr-restack.py"
LEDGER = ".prd-os/receipts.jsonl"

FAILURES: list[str] = []
CHECKS = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global CHECKS
    CHECKS += 1
    if not ok:
        FAILURES.append("%s\n    %s" % (name, detail))


def git(cwd: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(cwd), "-c", "user.email=t@t", "-c", "user.name=t", *args],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("git %s: %s" % (" ".join(args), r.stderr.strip()))
    return r.stdout


def row(i: str) -> str:
    return json.dumps({"issue_id": "ASK-%s" % i, "receipts": {"reviewed": "2026-12-21T00:00:%sZ" % i}}) + "\n"


def build(tmp: Path, prs: "dict[str, dict[str, str | None]]", main_deletes: bool = False) -> Path:
    """A bare origin, its clone, main moved after each PR branch was cut."""
    origin = tmp / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    repo = tmp / "instance"
    subprocess.run(["git", "clone", "-q", str(origin), str(repo)], check=True, capture_output=True)
    (repo / ".prd-os").mkdir()
    (repo / LEDGER).write_text(row("10") + row("11"))
    (repo / "notes.md").write_text("line one\nline two\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")
    git(repo, "push", "-q", "origin", "main")
    for branch, edits in prs.items():
        git(repo, "checkout", "-qb", branch, "main")
        for rel, text in edits.items():
            p = repo / rel
            if text is None:   # the PR deletes the file
                git(repo, "rm", "-q", rel)
                continue
            p.write_text(p.read_text() + text if rel == LEDGER else text)
        git(repo, "commit", "-qam", branch)
        git(repo, "push", "-q", "origin", branch)
    git(repo, "checkout", "-q", "main")
    if main_deletes:   # main removes the ledger the PR appended to (modify/delete, the other way)
        git(repo, "rm", "-q", LEDGER)
    else:
        (repo / LEDGER).write_text((repo / LEDGER).read_text() + row("20"))
    (repo / "notes.md").write_text("line one\nline two, main\n")
    git(repo, "commit", "-qam", "main moves")
    git(repo, "push", "-q", "origin", "main")
    # The human's work in the main checkout: one uncommitted edit, one untracked file.
    (repo / "notes.md").write_text("line one\nhalf-typed\n")
    (repo / "draft.txt").write_text("not committed\n")
    return repo


def stub_gh(bindir: Path, numbers: dict[int, str]) -> None:
    rows = [{"number": n, "headRefName": b, "mergeStateStatus": "DIRTY", "title": b}
            for n, b in numbers.items()]
    bindir.mkdir(exist_ok=True)
    (bindir / "gh").write_text("#!/usr/bin/env bash\n"
                               'if [ "$1" = "pr" ] && [ "$2" = "list" ]; then\n'
                               "  cat <<'JSON'\n%s\nJSON\n  exit 0\nfi\nexit 1\n" % json.dumps(rows))
    (bindir / "gh").chmod(0o755)


def restack(repo: Path, bindir: Path, only: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "PATH": "%s:%s" % (bindir, os.environ["PATH"])}
    return subprocess.run([sys.executable, str(TOOL), "--only", only], cwd=repo, env=env,
                          capture_output=True, text=True, timeout=120)


def main() -> int:
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        repo = build(tmp, {
            "pr-a": {LEDGER: row("30")},                                       # ledger only
            "pr-b": {LEDGER: row("31"), "notes.md": "line one\nline two, b\n"},  # ledger + code
            "pr-c": {"notes.md": "line one\nline two, c\n"},                   # code only
        })
        bindir = tmp / "bin"
        stub_gh(bindir, {1: "pr-a", 2: "pr-b", 3: "pr-c"})
        check("control: the instance carries no .gitattributes, as the consulting repo does",
              not (repo / ".gitattributes").exists() and
              git(repo, "check-attr", "merge", "--", LEDGER).strip().endswith("unspecified"))
        before = {b: git(repo, "rev-parse", "origin/" + b).strip() for b in ("pr-a", "pr-b", "pr-c")}
        human = git(repo, "status", "--porcelain")

        r = restack(repo, bindir, "1,2,3")
        out = r.stdout + r.stderr
        git(repo, "fetch", "-q", "origin")
        check("the run exits 0", r.returncode == 0, out[-400:])
        check("the summary counts one restack through the union ledger and two conflicts",
              "restacked 1 (0 needed the capability fix, 0 a plugin version, 1 a union ledger)" in out
              and "conflicted 2" in out, out[-400:])

        led = git(repo, "show", "origin/pr-a:" + LEDGER)
        want = row("10") + row("11") + row("20") + row("30")
        check("ledger-only conflict: pushed with main's rows then the PR's, in order, none twice",
              led == want, "got:\n" + led)
        check("the pushed branch still has the PR head as an ancestor (a merge, never a rewrite)",
              subprocess.run(["git", "-C", str(repo), "merge-base", "--is-ancestor", before["pr-a"],
                              "origin/pr-a"]).returncode == 0)
        check("the pushed branch has main in it", subprocess.run(
            ["git", "-C", str(repo), "merge-base", "--is-ancestor", "origin/main", "origin/pr-a"]).returncode == 0)
        for b in ("pr-b", "pr-c"):
            check("%s: a conflict outside the union ledger leaves the branch exactly as it was" % b,
                  git(repo, "rev-parse", "origin/" + b).strip() == before[b])
        check("the instance's main checkout is untouched: the human's files, its branch and HEAD",
              git(repo, "status", "--porcelain") == human
              and git(repo, "rev-parse", "--abbrev-ref", "HEAD").strip() == "main", git(repo, "status", "--porcelain"))

        # The repo's own attributes win over the skeleton's: -merge keeps the conflict.
        (tmp / "two").mkdir()
        repo2 = build(tmp / "two", {"pr-a": {LEDGER: row("30")}})
        info = Path(git(repo2, "rev-parse", "--path-format=absolute", "--git-common-dir").strip()) / "info"
        info.mkdir(exist_ok=True)
        (info / "attributes").write_text("%s -merge\n" % LEDGER)
        bindir2 = tmp / "two" / "bin"
        stub_gh(bindir2, {1: "pr-a"})
        b2 = git(repo2, "rev-parse", "origin/pr-a").strip()
        r2 = restack(repo2, bindir2, "1")
        git(repo2, "fetch", "-q", "origin")
        check("a repo that says -merge for the ledger keeps its conflict (repo attributes win)",
              "conflicted 1" in r2.stdout and git(repo2, "rev-parse", "origin/pr-a").strip() == b2,
              (r2.stdout + r2.stderr)[-400:])

        # A DELETE ON EITHER SIDE STAYS A CONFLICT (ASK-7759 wave 4; the wave 3 verifier's
        # mutant set that guard to "if False" and every check stayed green). The PR deletes
        # the ledger while main appends a row: modify/delete, and a union of "nothing" and
        # main would quietly drop the PR's delete.
        (tmp / "three").mkdir()
        repo3 = build(tmp / "three", {"pr-d": {LEDGER: None}})
        bindir3 = tmp / "three" / "bin"
        stub_gh(bindir3, {1: "pr-d"})
        b3 = git(repo3, "rev-parse", "origin/pr-d").strip()
        r3 = restack(repo3, bindir3, "1")
        git(repo3, "fetch", "-q", "origin")
        check("the PR deletes the ledger, main appends a row: conflicted, the branch exactly as it was",
              "conflicted 1" in r3.stdout and "0 a union ledger" in r3.stdout
              and git(repo3, "rev-parse", "origin/pr-d").strip() == b3, (r3.stdout + r3.stderr)[-400:])

        # The other side (wave 4 verifier, mutant px03): MAIN deletes the ledger while the
        # PR appends a row. A union of the PR's rows and an empty main would bring the
        # ledger back and push it, undoing main's delete.
        (tmp / "four").mkdir()
        repo4 = build(tmp / "four", {"pr-e": {LEDGER: row("31")}}, main_deletes=True)
        bindir4 = tmp / "four" / "bin"
        stub_gh(bindir4, {1: "pr-e"})
        b4 = git(repo4, "rev-parse", "origin/pr-e").strip()
        r4 = restack(repo4, bindir4, "1")
        git(repo4, "fetch", "-q", "origin")
        check("main deletes the ledger, the PR appends a row: conflicted, the branch exactly as it was",
              "conflicted 1" in r4.stdout and "0 a union ledger" in r4.stdout
              and git(repo4, "rev-parse", "origin/pr-e").strip() == b4, (r4.stdout + r4.stderr)[-400:])

    if FAILURES:
        print("FAIL  %d/%d checks failed:" % (len(FAILURES), CHECKS))
        for f in FAILURES:
            print("  - " + f)
        return 1
    print("ok  %d/%d checks passed" % (CHECKS, CHECKS))
    return 0


if __name__ == "__main__":
    sys.exit(main())
