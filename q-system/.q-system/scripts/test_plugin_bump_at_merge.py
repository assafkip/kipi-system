#!/usr/bin/env python3
"""Reproducer for ASK-5470: two PRs that each bump the same plugin version.

Hermetic: temp git repos only, no network, no live path.
Run: python3 test_plugin_bump_at_merge.py
"""
import json, os, subprocess, sys, tempfile

TOOL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "plugin-bump-at-merge.py")
PJ = "plugins/p/.claude-plugin/plugin.json"
FAIL = []


def sh(cwd, *a, env=None):
    return subprocess.run(a, cwd=cwd, capture_output=True, text=True, env=env)


def check(name, ok):
    print("[%s] %s" % ("PASS" if ok else "FAIL", name))
    if not ok:
        FAIL.append(name)


def write_pj(d, version, desc="d"):
    os.makedirs(os.path.dirname(os.path.join(d, PJ)), exist_ok=True)
    json.dump({"name": "p", "description": desc, "version": version}, open(os.path.join(d, PJ), "w"), indent=2)


def commit(d, msg):
    sh(d, "git", "add", "-A"); sh(d, "git", "commit", "-q", "-m", msg)


def repo(root):
    d = os.path.join(root, "w")
    sh(root, "git", "init", "-q", "-b", "main", d)
    sh(d, "git", "config", "user.email", "t@t"); sh(d, "git", "config", "user.name", "t")
    write_pj(d, "1.0.0"); open(os.path.join(d, "plugins/p/a.txt"), "w").write("a\n")
    open(os.path.join(d, "plugins/p/b.txt"), "w").write("b\n"); commit(d, "base")
    sh(d, "git", "update-ref", "refs/remotes/origin/main", "main")
    return d


def branch(d, name, fname, version, desc="d"):
    sh(d, "git", "checkout", "-q", "-b", name, "main")
    open(os.path.join(d, "plugins/p/" + fname), "a").write(name + "\n")
    write_pj(d, version, desc); commit(d, name)
    sh(d, "git", "checkout", "-q", "main")


def land(d, name):
    sh(d, "git", "merge", "-q", "--no-edit", name)
    sh(d, "git", "update-ref", "refs/remotes/origin/main", "main")


def ver(d):
    return json.load(open(os.path.join(d, PJ)))["version"]


def install_pre_commit(d):
    hook = os.path.join(d, ".git", "hooks", "pre-commit")
    with open(hook, "w") as fh:
        fh.write("""#!/bin/sh
printf 'pre-commit\n' >> "$PLUGIN_BUMP_HOOK_LOG"
n=$(wc -l < "$PLUGIN_BUMP_HOOK_LOG" | tr -d ' ')
if [ "$n" -eq "${PLUGIN_BUMP_HOOK_FAIL_AT:-0}" ]; then
  echo "pre-commit refuses commit $n" >&2
  exit 1
fi
""")
    os.chmod(hook, 0o755)


def run_with_hook(d, log, fail_at=0):
    install_pre_commit(d)
    env = dict(os.environ, PLUGIN_BUMP_HOOK_LOG=log,
               PLUGIN_BUMP_HOOK_FAIL_AT=str(fail_at))
    return sh(d, "python3", TOOL, "--tree", d, env=env)


def hook_runs(log):
    return len(open(log).readlines()) if os.path.exists(log) else 0


def main():
    with tempfile.TemporaryDirectory() as root:
        # Hardest case: refuse each explicit commit in the conflicting-version path.
        # The second refusal happens after the resolution commit moved HEAD.
        for fail_at in (1, 2):
            dn = os.path.join(root, "refuse%d" % fail_at); os.makedirs(dn)
            dn = repo(dn)
            branch(dn, "A", "a.txt", "1.0.1"); branch(dn, "C", "b.txt", "1.0.2")
            land(dn, "A"); sh(dn, "git", "checkout", "-q", "C")
            start = sh(dn, "git", "rev-parse", "HEAD").stdout.strip()
            log = os.path.join(root, "refuse%d-hooks.log" % fail_at)
            r = run_with_hook(dn, log, fail_at=fail_at)
            label = "hook refusal %d" % fail_at
            check(label + ": the installed hook fired", hook_runs(log) == fail_at)
            check(label + ": tool refuses with exit 2", r.returncode == 2)
            check(label + ": branch ref did not move",
                  sh(dn, "git", "rev-parse", "HEAD").stdout.strip() == start)
            check(label + ": working tree restored",
                  sh(dn, "git", "status", "--porcelain").stdout.strip() == "")
            check(label + ": no merge left in progress",
                  not os.path.exists(os.path.join(dn, ".git", "MERGE_HEAD")))
        # Equal versions: the explicit version commit runs the normal pre-commit hook.
        d = repo(root)
        branch(d, "A", "a.txt", "1.0.1"); branch(d, "B", "b.txt", "1.0.1")
        land(d, "A")
        sh(d, "git", "checkout", "-q", "B")
        # Control: the same state without the tool is EQUAL to main (the validate failure).
        check("control: B's version equals main's after A lands (what validate refuses)", ver(d) == "1.0.1")
        equal_log = os.path.join(root, "equal-hooks.log")
        r = run_with_hook(d, equal_log)
        check("equal-version PR: tool exits 0", r.returncode == 0)
        check("equal-version PR: ends strictly above main (1.0.2)", ver(d) == "1.0.2")
        check("equal-version PR: version commit runs the pre-commit hook", hook_runs(equal_log) == 1)
        # Case 2: conflict on the version line only (A bumps 1.0.1, C bumps 1.0.2 on a stale base).
        d2 = os.path.join(root, "w2"); os.makedirs(d2)
        d2 = repo(d2)
        branch(d2, "A", "a.txt", "1.0.1"); branch(d2, "C", "b.txt", "1.0.2")
        land(d2, "A")
        sh(d2, "git", "checkout", "-q", "C")
        ctl = sh(d2, "git", "merge", "--no-edit", "origin/main")
        check("control: plain merge of main into C conflicts", ctl.returncode != 0)
        sh(d2, "git", "merge", "--abort")
        conflict_log = os.path.join(root, "conflict-hooks.log")
        r = run_with_hook(d2, conflict_log)
        check("version-line conflict: tool exits 0", r.returncode == 0)
        check("version-line conflict: C keeps its own higher version (1.0.2)", ver(d2) == "1.0.2")
        check("version-line conflict: resolution and version commits run the pre-commit hook",
              hook_runs(conflict_log) == 2)
        # Case 3: conflict on the description too is refused and the tree is left clean.
        d3 = os.path.join(root, "w3"); os.makedirs(d3)
        d3 = repo(d3)
        branch(d3, "A", "a.txt", "1.0.1", desc="from A"); branch(d3, "E", "b.txt", "1.0.1", desc="from E")
        land(d3, "A")
        sh(d3, "git", "checkout", "-q", "E")
        r = sh(d3, "python3", TOOL, "--tree", d3)
        check("non-version conflict: tool exits 2", r.returncode == 2)
        check("non-version conflict: tree left clean", sh(d3, "git", "status", "--porcelain").stdout.strip() == "")
        # Case 4: dirty tree refused (unstaged manifest edit must not ride a version commit).
        d4 = os.path.join(root, "w4"); os.makedirs(d4)
        d4 = repo(d4)
        branch(d4, "G", "b.txt", "1.0.1"); land(d4, "G")
        branch(d4, "H", "a.txt", "1.0.1"); sh(d4, "git", "checkout", "-q", "H")
        write_pj(d4, "1.0.1", desc="WIP")
        r = sh(d4, "python3", TOOL, "--tree", d4)
        check("dirty tree: tool exits 2", r.returncode == 2)
        # Case 5: main deletes the manifest the branch edits (delete/modify): refuse, no merge left open.
        d5 = os.path.join(root, "w5"); os.makedirs(d5)
        d5 = repo(d5)
        branch(d5, "K", "a.txt", "1.0.1")
        sh(d5, "git", "rm", "-q", PJ); commit(d5, "retire"); sh(d5, "git", "update-ref", "refs/remotes/origin/main", "main")
        sh(d5, "git", "checkout", "-q", "K")
        r = sh(d5, "python3", TOOL, "--tree", d5)
        check("delete/modify conflict: tool exits 2", r.returncode == 2)
        check("delete/modify conflict: no merge left in progress", not os.path.exists(os.path.join(d5, ".git", "MERGE_HEAD")))
    print("FAILED: %s" % FAIL if FAIL else "all checks passed")
    sys.exit(1 if FAIL else 0)


def test_plugin_bump_at_merge():
    try:
        main()
    except SystemExit as e:
        assert e.code == 0, FAIL


if __name__ == "__main__":
    main()
