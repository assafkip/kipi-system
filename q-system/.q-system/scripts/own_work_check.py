#!/usr/bin/env python3
"""a ticket is not "already done" while a branch of its own holds product changes that never merged.
Scar: ASK-7747, 2026-12-26: the worker closed it from its merged parts while a local branch
sana/ask-7747-unread-clients held the unmerged half."""
import argparse, json, os, re, subprocess, sys
class Error(Exception): pass
def run(cwd, *cmd):
    return subprocess.run(cmd, cwd=cwd, text=True, capture_output=True, timeout=60)
def git(cwd, *args, codes=(0,)):
    p = run(cwd, "git", *args)
    if p.returncode not in codes:
        detail = p.stderr.strip() or p.stdout.strip() or f"exit {p.returncode}"; raise Error(f"git {' '.join(args)}: {detail}")
    return p
def product(path, dirty=False):
    return not any(path == d or path.startswith(d + "/") for d in ((".prd-os", ".claude") if dirty else (".prd-os",)))
def ancestor(tree, a, b): return git(tree, "merge-base", "--is-ancestor", a, b, codes=(0, 1)).returncode == 0
def touches_product(tree, head, pr_head, base):
    commits = git(tree, "rev-list", "--no-merges", head, "^" + pr_head, "^" + base).stdout.split()
    for commit in commits:
        if any(product(n) for n in git(tree, "diff-tree", "--no-commit-id", "--name-only", "-r", "--root", commit).stdout.splitlines()): return True
    return False
def pr_decision(tree, head, base, prs):
    fallback = None
    for pr in prs:
        state, oid, number = pr["state"], pr["headRefOid"], pr["number"]
        if state in ("MERGED", "CLOSED") and oid == head: return None
        label = f"PR #{number} OPEN" if state == "OPEN" else f"commits after PR #{number}"
        if state == "MERGED":
            if run(tree, "git", "cat-file", "-e", oid + "^{commit}").returncode:
                git(tree, "fetch", "-q", "origin", f"pull/{number}/head")
                if run(tree, "git", "cat-file", "-e", oid + "^{commit}").returncode: raise Error(f"PR #{number} head {oid} is not in the local repository")
            if ancestor(tree, head, oid): return None
            if ancestor(tree, oid, head) and not touches_product(tree, head, oid, base): return None
        fallback = fallback or label
    return fallback or ("no pull request" if not prs else None)
def matching(branch, issue):
    return bool(re.fullmatch(re.escape(issue.lower()) + r"(?:[-_].+)?", branch.split("/", 1)[1] if "/" in branch else ""))
def check(a):
    tree = os.path.abspath(a.tree)
    own_head = git(tree, "rev-parse", "--verify", "HEAD").stdout.strip(); base = git(tree, "rev-parse", "--verify", a.base + "^{commit}").stdout.strip()
    refs = git(tree, "for-each-ref", "--format=%(refname)%00%(objectname)",
               "refs/heads", "refs/remotes/origin").stdout.splitlines()
    heads = {}
    for row in refs:
        ref, sha = row.split("\0", 1); branch = re.sub(r"^refs/(?:heads/|remotes/origin/)", "", ref)
        if matching(branch, a.issue): heads.setdefault(sha, branch)
    found = []
    for sha, branch in heads.items():
        if sha == own_head or ancestor(tree, sha, base): continue
        merged = git(tree, "merge-tree", "--write-tree", "--no-messages", base, sha, codes=(0, 1))
        if merged.returncode == 0:
            result = merged.stdout.splitlines()[0]
            names = git(tree, "diff", "--name-only", base, result, "--").stdout.splitlines()
            if not any(product(name) for name in names): continue
        url = git(tree, "remote", "get-url", "origin").stdout.strip().rstrip("/")
        parts = [p for p in re.split(r"[/:]", re.sub(r"\.git$", "", url)) if p]
        if len(parts) < 2: raise Error(f"cannot read owner/repo from origin url {url}")
        gh = run(tree, "gh", "pr", "list", "-R", "/".join(parts[-2:]), "--head", branch,
                 "--state", "all", "--json", "number,state,headRefOid", "--limit", "50")
        if gh.returncode: raise Error(f"gh pr list failed: {gh.stderr.strip() or gh.returncode}")
        try: prs = json.loads(gh.stdout)
        except ValueError as exc: raise Error(f"gh printed no JSON list: {exc}")
        if not isinstance(prs, list): raise Error("gh printed no JSON list")
        decision = pr_decision(tree, sha, base, prs)
        if decision: found.append(f"{branch} {sha[:9]} ({decision})")
    listing = git(tree, "worktree", "list", "--porcelain").stdout
    for block in listing.strip().split("\n\n"):
        fields = dict(line.split(" ", 1) for line in block.splitlines() if " " in line)
        wt, ref = fields.get("worktree"), fields.get("branch", "")
        branch = ref[len("refs/heads/"):] if ref.startswith("refs/heads/") else ""
        if wt and os.path.realpath(wt) != os.path.realpath(tree) and matching(branch, a.issue):
            status = git(wt, "status", "--porcelain").stdout.splitlines()
            paths = [path for line in status for path in line[3:].split(" -> ")]
            if any(product(path, True) for path in paths): found.append(f"{branch} {fields.get('HEAD', '')[:9]} (uncommitted changes)")
    return found
def main():
    ap = argparse.ArgumentParser(); [ap.add_argument(x, required=True) for x in ("--issue", "--tree", "--base")]
    a = ap.parse_args()
    try: found = check(a)
    except Exception as exc:
        reason = " ".join(str(exc).split()) or type(exc).__name__
        print(f"{a.issue}: .sana-already-done refused, could not tell whether this ticket has unmerged work: {reason}"); return 1
    if found:
        print(f"{a.issue}: .sana-already-done refused, unmerged work of this ticket: {'; '.join(found)}"); return 1
    return 0
if __name__ == "__main__": raise SystemExit(main())
