#!/usr/bin/env python3
"""covers-trace.py -- which files a test really opens, for the `covers` of its declaration (ASK-7719).

WHY. change-size.py runs a test on EVERY change when the test's text looks like it scans
the tree. That set was 72 tests on 2026-09-20 and 288 on 2026-12-23, 3,108 of the suite's
7,207 test-seconds. A declaration could take a test off it (`covers`, ASK-1918), but it was
written by hand and required by nothing: 19 more tests had one, and 13 of those 19 opened
files whose change would not pick them. File traces showed that most of the 288 open a
small, nameable part of this repo. So the text guess is mostly wrong, and it only grew.

NOW every scanning test says one of two things in its declaration, and
test_every_test_is_selectable.py is red when it says neither:
  covers: [...]   the globs whose change can reach it
  always: "why"   it runs on every change, with the reason

  trace <shard> <of> <out.json>   Linux with strace: run the tests that have `covers`, or
                                  every scanning test with --all, and record what each opens
  write <trace.json>...           write covers/always for each scanning test from its trace
  check <trace.json>...           red when a test opened a file whose change would not pick it,
                                  or when more than MAX_LEFT `always` tests could have covers

`check` is the proof that a `covers` is true. .github/workflows/covers-trace.yml runs it every night.

WHAT A TRACE CANNOT SHOW, so such a test keeps `always`: a read of this repo through git
(one pack file holds every path), a run that was red or cut off, more globs than MAX_GLOBS.
A test whose git read decides nothing says so by hand: "git_reason": "why".
"""
import importlib.util
import functools
import json
import os
import re
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
import capability_manifest  # noqa: E402

CAPABILITY = ROOT / capability_manifest.FRAGMENT_DIR
# Globs, not files: a test that copies a whole folder opens 356 files and needs one glob.
MAX_GLOBS = 120
# A new scanning test starts with `always`. Past this many that a trace could take off, the
# nightly run is red and asks for `write`; with no such line the set grew from 72 to 288.
MAX_LEFT = 10
# A folder counts when the test opened nearly every file of one kind in it: it reads that
# folder, so a new file there reaches it too. That a folder was LISTED proves nothing,
# because Python lists every folder it imports from.
FOLDER_SHARE = 0.9


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def tracked():
    out = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], check=True, capture_output=True, text=True)
    return set(out.stdout.split("\0")) - {""}


def scanning(cs):
    """{test: its globs or None} for every test change-size.py calls a scanner."""
    declared, _, covers = cs.read_declared(ROOT)
    return {t: covers.get(t) for t, text in declared.items() if cs.scans_the_tree(text)}


def reads_git(row):
    return any(p == ".git/index" or p.startswith(".git/objects") for p in row["open"])


def verdict(row, files, kinds, git_reason=None):
    """(globs, None) or (None, why the test always runs)."""
    if row is None or row["rc"] or row["to"]:
        return None, "no complete file trace of it exists"
    opened = set(row["open"])
    if reads_git(row) and not git_reason:
        return None, "reads this repo through git, which a file trace cannot see"
    mine = opened & files
    if not mine:
        return None, "its trace shows no file of this repo"
    here = Counter((str(Path(p).parent), Path(p).suffix) for p in mine)
    whole = {k for k, n in here.items() if n >= 2 and k[1] and n >= FOLDER_SHARE * kinds[k]}
    globs = {p for p in mine if (str(Path(p).parent), Path(p).suffix) not in whole}
    globs |= {(f"{d}/" if d != "." else "") + "*" + suffix for d, suffix in whole}
    if len(globs) > MAX_GLOBS:
        return None, f"opens files of this repo that take more than {MAX_GLOBS} globs to name"
    return sorted(globs), None


def read_rows(paths):
    rows = {}
    for p in paths:
        rows.update(json.loads(Path(p).read_text())["tests"])
    return rows


def write(rows):
    cs, files = load("change-size"), tracked()
    kinds = Counter((str(Path(p).parent), Path(p).suffix) for p in files)
    data = capability_manifest.load(ROOT, [])
    entries = {e["path"]: e for e in data["expected_tests"]}
    n = Counter()
    for test, globs in sorted(scanning(cs).items()):
        entry = entries.get(test)
        if test not in rows and (globs or (entry or {}).get("always")):
            continue        # nothing new is known about it
        if entry is None:
            entry = {"path": test, "runner": capability_manifest.runner_for(
                test, (ROOT / test).read_text(errors="replace"))}
            # A declaration ships to every instance; this test, or the run of it, does not.
            put("skeleton_only", test)
        found, why = verdict(rows.get(test), files - {test}, kinds, entry.get("git_reason"))
        entry.pop("covers", None), entry.pop("always", None)
        entry.update({"covers": sorted({*found, *(globs or [])})} if found else {"always": why})
        put("expected_tests", entry)
        n[why or "covers"] += 1
    for why, count in n.most_common():
        print(f"{count:4} {why}")


def put(section, entry):
    path = CAPABILITY / section / capability_manifest.fragment_name(section, entry)
    path.write_text(json.dumps(entry, indent=1) + "\n")


def check(rows):
    """A test with `covers` that opened a file outside them. A row that proves nothing is
    said by name: silence there would read as "checked"."""
    cs, files = load("change-size"), tracked()
    declared = cs.read_declared(ROOT)[0]
    named = cs.mention_index(declared)
    reasons = {e["path"]: e.get("git_reason") for e in capability_manifest.load(ROOT, [])["expected_tests"]}
    kinds = Counter((str(Path(p).parent), Path(p).suffix) for p in files)
    scan = scanning(cs)
    covers = {t: globs for t, globs in scan.items() if globs}
    live = cs.name_index({p: cs.executable_text(text) for p, text in cs.read_code(ROOT)[0].items()})
    test_index = cs.name_index(declared)

    @functools.lru_cache(None)
    def picked_for(p):
        """The tests a change to <p> runs besides those whose own covers name it."""
        near = cs.callers_tests(p, live, test_index, covers) if cs.is_code(p) else set()
        return cs.tests_mentioning(p, declared, named) | near

    bad = unproven = left = 0
    for test, globs in sorted(scan.items()):
        row = rows.get(test)
        if not globs:
            if verdict(row, files - {test}, kinds, reasons.get(test))[0]:
                left += 1
                print(f"  runs on every change, and its trace gives covers: {test}")
            continue
        if row is None or row["rc"] or row["to"]:
            unproven += 1
            print(f"  NOT PROVEN (no complete trace): {test}")
            continue
        if reads_git(row) and not reasons.get(test):
            bad += 1
            print(f"  RED: {test} has covers and reads this repo through git: give it `always`, or a git_reason")
        out = sorted(p for p in (set(row["open"]) & files) - {test}
                     if not any(cs.covers_matches(g, p) for g in globs)
                     and test not in picked_for(p))
        if out:
            bad += 1
            print(f"  RED: {test} opens {len(out)} file(s) its covers do not name: {', '.join(out[:8])}")
    print(f"covers-trace: {bad} test(s) with covers that are not true, {unproven} not proven, "
          f"{left} that could have covers (limit {MAX_LEFT})")
    return 1 if bad or unproven or left > MAX_LEFT else 0


# The test's own exit ends the trace. strace waits for every process a test leaves behind,
# and 17 worker tests leave one: each ran to its limit and its complete trace was thrown away.
# SIGTERM, and not the gate's SIGKILL, so strace writes out what it still holds.
UNTIL_THE_TEST_ENDS = """
strace=$1 raw=$2 rc=$3; shift 3
"$strace" -I 2 -f -qq -y -s 4096 --seccomp-bpf -z -e trace=open,openat,openat2,execve -o "$raw" \
  sh -c 'rc=$1; shift; "$@"; echo $? > "$rc"' sh "$rc" "$@" &
while kill -0 $! 2>/dev/null && [ ! -s "$rc" ]; do sleep 0.2; done
kill -TERM $! 2>/dev/null; wait $!
exit "$(cat "$rc" 2>/dev/null || echo 99)"
"""

CALL = re.compile(r"^(?:\d+\s+)?\w+\((.*)$")
QUOTED = re.compile(r'"((?:[^"\\]|\\.)*)"')
FOLDER = re.compile(r"(?:AT_FDCWD|\d+)<([^>]*)>")


def opened(raw):
    """The paths under ROOT that a raw strace says were opened."""
    top, out = str(ROOT), set()
    for line in open(raw, errors="replace"):
        call = CALL.match(line)
        name = call and QUOTED.search(call.group(1))
        if not name or "= -1" in line:
            continue
        path = name.group(1)
        if not path.startswith("/"):
            base = FOLDER.search(call.group(1))
            if not base:
                continue
            path = os.path.join(base.group(1), path)
        path = os.path.normpath(path)
        if path.startswith(top + "/"):
            out.add(os.path.relpath(path, top))
    return sorted(out)


def trace(shard, of, out, everything):
    cs, gate = load("change-size"), load("capability-gate")
    errors, notes, rows = [], [], {}
    manifest = gate.load_manifest(ROOT, errors)
    want = {t for t, globs in scanning(cs).items() if globs or everything}
    entries = sorted((e for e in manifest["expected_tests"] if e["path"] in want), key=lambda e: e["path"])
    plain, raw, rc = gate.run_contained, Path(out).with_suffix(".raw"), Path(out).with_suffix(".rc")

    def traced(cmd, cwd, env, timeout):
        test = os.path.relpath(next(c for c in cmd if c.startswith(str(ROOT))), ROOT)
        start = time.monotonic()
        rc.write_text("")
        got = plain(["bash", "-c", UNTIL_THE_TEST_ENDS, "trace", os.environ.get("STRACE", "strace"),
                     str(raw), str(rc), *cmd], cwd, env, timeout * 3)
        rows[test] = {"rc": got.returncode, "to": got.timed_out, "s": round(time.monotonic() - start, 1),
                      "open": opened(raw) if raw.exists() else []}
        print(f"{rows[test]['s']:7.1f} rc={got.returncode} {test}", flush=True)
        return got

    gate.run_contained = traced
    for e in entries[shard::of]:
        # One at a time: the raw file has one name, and a busy machine makes timeouts.
        gate.run_tests(ROOT, {**manifest, "expected_tests": [{**e, "serial": True, "serial_reason": "traced"}]},
                       "skeleton", errors, notes)
    Path(out).write_text(json.dumps({"tests": rows}))
    print(f"traced {len(rows)} test(s)")
    return 0


def main(argv):
    if argv[:1] == ["trace"] and len(argv) >= 4:
        return trace(int(argv[1]), int(argv[2]), argv[3], "--all" in argv)
    if argv[:1] == ["write"] and argv[1:]:
        return write(read_rows(argv[1:]))
    if argv[:1] == ["check"] and argv[1:]:
        return check(read_rows(argv[1:]))
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
