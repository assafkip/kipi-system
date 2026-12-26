#!/usr/bin/env python3
"""ruff_added.py: fail on the ruff findings a change adds, never on the ones a file already had (ASK-8083).

  ruff_added.py <tree> <repo> <base commit>   changed paths on stdin, one per line
  ruff_added.py --total <tree>                print the whole tree's count; findings still fail

WHY. verify.sh ran `ruff check .` wherever ruff was installed. Neither the Mac nor GitHub had it,
so nothing judged main. The cloud image ships ruff, and there every commit was refused for the
7,767 findings main already had (2026-12-24). A change answers for what it adds (ASK-3828).

Counted per file and per rule code, so a finding that only moved is not new. The limit of that:
a change that fixes one finding and adds another of the same code in the same file passes.
The strict side: a renamed file counts as new, so it answers for all its findings.
Exit 0 nothing added, 1 something added, 2 ruff crashed or its output could not be read.
"""
import collections
import json
import os
import subprocess
import sys

# The source files `ruff check .` picks up by itself. A file named on the command line skips the
# repo's exclude list unless --force-exclude is set, so with both the same files are judged as before.
SUFFIXES = (".py", ".pyi", ".ipynb")


def stop(why):
    print(f"ruff could not check: {why}")
    sys.exit(2)


def ruff(args, cwd, text=None):
    r = subprocess.run(["ruff", "check", "--no-cache", "--force-exclude", "--output-format", "json", *args], cwd=cwd,
                       input=text, capture_output=True, check=False)
    # 0 is clean and 1 is findings. Anything else is ruff itself failing.
    if r.returncode not in (0, 1):
        stop(f"exit {r.returncode}: {r.stderr.decode(errors='replace').strip()[:500]}")
    try:
        rows = json.loads(r.stdout)
        found = [(row["code"] or "syntax", row["location"]["row"], row["message"]) for row in rows]
    except (ValueError, KeyError, TypeError) as exc:
        stop(f"unreadable output ({type(exc).__name__}: {exc})")
    if bool(found) != (r.returncode == 1):
        stop(f"exit {r.returncode} with {len(found)} findings")
    return found


def before(repo, base, path):
    """The findings the file had on the base commit. A file that was not there had none."""
    listed = subprocess.run(["git", "-C", repo, "ls-tree", "-z", "--name-only", base, "--", path],
                            capture_output=True, check=False)
    if listed.returncode != 0:
        stop(f"cannot read {base}: {listed.stderr.decode(errors='replace').strip()[:300]}")
    if not listed.stdout:
        return []
    old = subprocess.run(["git", "-C", repo, "show", f"{base}:{path}"], capture_output=True, check=False)
    if old.returncode != 0:
        stop(f"cannot read {path} at {base}")
    return ruff(["--stdin-filename", path, "-"], repo, old.stdout)


def main(argv):
    if argv[:1] == ["--total"]:
        total = len(ruff(["."], argv[1]))
        print(f"{total} ruff finding(s) in the whole tree. The full run still answers for them; a change "
              "answers for the findings it adds, and --staged and --changed check that (ASK-3828).")
        return 1 if total else 0
    tree, repo, base = argv
    added = 0
    for path in sys.stdin.read().splitlines():
        if not path.endswith(SUFFIXES) or not os.path.isfile(os.path.join(tree, path)):
            continue
        now = ruff(["--", path], tree)
        had = collections.Counter(code for code, _, _ in before(repo, base, path)) if now else {}
        have = collections.Counter(code for code, _, _ in now)
        for code in sorted(have):
            if have[code] > had.get(code, 0):
                added += have[code] - had.get(code, 0)
                print(f"ERROR {path}: {code} had {had.get(code, 0)}, now {have[code]}")
                for c, row, message in now:
                    if c == code:
                        print(f"  {path}:{row} {code} {message}")
    print(f"{added} ruff finding(s) added against {base}")
    return 1 if added else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
