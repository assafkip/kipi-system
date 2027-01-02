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
import shutil
import subprocess
import sys
import tempfile

# The source files `ruff check .` picks up by itself. A file named on the command line skips the
# repo's exclude list unless --force-exclude is set, so with both the same files are judged as before.
SUFFIXES = (".py", ".pyi", ".ipynb")


def stop(why):
    print(f"ruff could not check: {why}")
    sys.exit(2)


def ruff(paths, cwd):
    r = subprocess.run(["ruff", "check", "--no-cache", "--force-exclude", "--output-format", "json", "--", *paths],
                       cwd=cwd, capture_output=True, check=False)
    # 0 is clean and 1 is findings. Anything else is ruff itself failing.
    if r.returncode not in (0, 1):
        stop(f"exit {r.returncode}: {r.stderr.decode(errors='replace').strip()[:500]}")
    try:
        found = [(os.path.relpath(os.path.realpath(row["filename"]), os.path.realpath(cwd)),
                  row["code"] or "syntax", row["location"]["row"], row["message"]) for row in json.loads(r.stdout)]
    except (ValueError, KeyError, TypeError) as exc:
        stop(f"unreadable output ({type(exc).__name__}: {exc})")
    if bool(found) != (r.returncode == 1):
        stop(f"exit {r.returncode} with {len(found)} findings")
    return found


def git(repo, *args):
    r = subprocess.run(["git", "-C", repo, *args], capture_output=True, check=False)
    if r.returncode != 0:
        stop(f"cannot read {args[-1]}: {r.stderr.decode(errors='replace').strip()[:300]}")
    return r.stdout


def both(tree, repo, base, paths):
    """What ruff finds in the paths now, and what it found in them on the base commit.

    Both are read by path in one copy of the tree's Python files and ruff settings. Read through
    stdin in the checkout, the old version got other settings, and old findings counted as new.
    """
    with tempfile.TemporaryDirectory() as copy:
        for name in {*os.fsdecode(git(repo, "ls-files", "-z")).split("\0"), *paths}:
            src, dst = os.path.join(tree, name), os.path.join(copy, name)
            if name.endswith((*SUFFIXES, ".toml")) and os.path.isfile(src):
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy(src, dst)  # with its mode: ruff's EXE rules look at the right to run
        now = ruff(paths, copy)
        listed = os.fsdecode(git(repo, "ls-tree", "-r", "-z", base)).split("\0")[:-1] if now else []
        modes = {row.split("\t", 1)[1]: row[:6] for row in listed}
        old = sorted({path for path, *_ in now}.intersection(modes))
        for path in old:
            with open(os.path.join(copy, path), "wb") as f:
                f.write(git(repo, "show", f"{base}:{path}"))
            os.chmod(f.name, 0o755 if modes[path] == "100755" else 0o644)
        return now, ruff(old, copy) if old else []


def main(argv):
    if argv[:1] == ["--total"]:
        total = len(ruff(["."], argv[1]))
        print(f"{total} ruff finding(s) in the whole tree. The full run still answers for them; a change "
              "answers for the findings it adds, and --staged and --changed check that (ASK-3828).")
        return 1 if total else 0
    tree, repo, base = argv
    paths = [p for p in sys.stdin.read().splitlines() if p.endswith(SUFFIXES) and os.path.isfile(os.path.join(tree, p))]
    now, old = both(tree, repo, base, paths) if paths else ([], [])
    have, had = (collections.Counter(row[:2] for row in rows) for rows in (now, old))
    added = 0
    for path, code in sorted(have):
        new = have[path, code] - had[path, code]
        if new > 0:
            added += new
            print(f"ERROR {path}: {code} had {had[path, code]}, now {have[path, code]}")
            for p, c, row, message in now:
                if (p, c) == (path, code):
                    print(f"  {path}:{row} {code} {message}")
    print(f"{added} ruff finding(s) added against {base}")
    return 1 if added else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
