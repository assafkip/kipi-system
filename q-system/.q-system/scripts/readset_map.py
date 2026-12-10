#!/usr/bin/env python3
"""Per-test read sets: the map that takes a tree-scanning test off change-size's
always-run floor when a PR cannot reach anything it reads (ASK-6651).

The idea is from google/abfs (Apache-2.0), doc/ARCHITECTURE.md, "Tapping and
Tap" and "Two-Phase Build Caching": record what a step actually read, and rerun
it only when something it read changed. Only the idea is used; no abfs code is
copied. The recorder is readset/sitecustomize.py.

WHY ONLY THE FLOOR. change-size.py already selects a test that NAMES a changed
file. What it cannot see is what a scanner reads (a test that globs, walks or
lists a directory), so every scanner ran on every PR: 162 of 454 declared tests
on 2026-12-08, the floor under every non-escalated PR. The map only ever REMOVES
a scanner from that floor. It never removes a test the name rules selected.

AN ENTRY IS IGNORED (the scanner stays on the floor) when:
  - the test has no entry (a bash runner, which the recorder cannot see into,
    or a test never recorded),
  - the entry is opaque (the test ran a program whose reads the recorder cannot
    see, or the recorder never saw the test open its own file),
  - the test file's blob differs from the one recorded.

THE MAP STAYS TRUE BECAUSE THE PR CHECKS IT, NOT BECAUSE ANYONE TRUSTS IT.
capability-gate.py runs every selected test that has an entry with the recorder
on, and goes RED when the test read something its entry does not hold. That
catches a stale entry in the same PR that made it stale, by this induction:
a test is deterministic over its inputs, so its read set can only change after
the first read whose result changed. That read is in the OLD entry. A PR that
changes it touches the entry, so the test is selected, runs, and is compared.
THE HOLE THAT ARGUMENT HAS TO CLOSE: the set can GROW to a file the old set
never named (a glob that now matches a new file, an import that now resolves to
a new module). Growth is only ever caused by an input that WAS read, and in
git a new path appears inside a directory, so the listing that finds it is the
read that changed. That is why a listed directory touches on ANY changed path
at or under it, not only on a direct child, and why a stat() of a missing path
touches on anything a PR adds at or under it. What the induction cannot see,
stated so nobody assumes otherwise: a read whose PATH comes from outside the
repo (today's date, $HOME, the network). The recorder still records the read;
a PR cannot change those inputs, so they do not change what a PR selects.

ONE WRITER. `refresh` is the only code that writes the map. It runs the tests
through capability-gate.py's own runner, so a recorded run is the gate's run.

    python3 q-system/.q-system/scripts/readset_map.py refresh [--test PATH ...]

With no --test it records every scanner change-size puts on the floor.
"""
from __future__ import annotations

import argparse
import functools
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
MAP_REL = "q-system/.q-system/scripts/readset/readsets.json"
RECORDER_DIR = HERE / "readset"
REFRESH_CMD = "python3 q-system/.q-system/scripts/readset_map.py refresh"
# THE READSET MACHINERY, DEFINED ONCE (PR #1062 review round 2, major). A
# change here alters how EVERY entry is built or applied, so touches() is the
# wrong question: it only sees entries that happen to list the file (the
# recorder dir is never listed; 4 entries list a script below because their
# tests import it, PR #1062 review round 3). invalidates() runs first. A PR
# that edits any of them, or the map, therefore takes nothing off the floor
# (change-size.plan) and gets no stale finding demoted (capability-gate's
# demote_inherited_stale): only a run under the NEW machinery is evidence.
MACHINERY = (
    MAP_REL,
    "q-system/.q-system/scripts/readset/sitecustomize.py",
    "q-system/.q-system/scripts/readset_map.py",
    "q-system/.q-system/scripts/change-size.py",
    "q-system/.q-system/scripts/capability-gate.py",
)


def invalidates(changed) -> bool:
    """Does this change touch the readset machinery or the map?"""
    return any(p in MACHINERY for p in changed)


# The interpreter an entry was recorded under. A recording is only evidence
# about the interpreter that made it: Path.glob was rewritten in 3.13, and the
# same test recorded 7 directories on 3.14 and 28 (opaque) on 3.12, which CI
# pins (PR #1070 review round 2, major). An entry from another major.minor is
# not usable and is not compared, so it can neither take a test off the floor
# nor turn the un-demoted nightly red.
PY_TAG = "%d.%d" % sys.version_info[:2]


class Unreadable(RuntimeError):
    """git could not say what it tracks. The check must fail closed on this."""
# What one log line's kind becomes in an entry. s (an existing path stat()ed)
# folds into files: both touch on an exact match.
_KINDS = {"f": "files", "s": "files", "m": "missing", "d": "dirs", "i": "imports", "n": "names",
          "c": "created"}
_SETS = ("files", "missing", "dirs", "imports", "names")


# ------------------------------------------------------------------- blobs
def blob(data: bytes) -> str:
    """git's blob id, computed here so no git process is needed per test."""
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def blob_of_path(root: Path, rel: str) -> str | None:
    try:
        return blob((Path(root) / rel).read_bytes())
    except OSError:
        return None


# --------------------------------------------------------------- the map
def load(root: Path) -> dict:
    """{test: entry}, or {} when the map is absent or unreadable. An empty map
    is today's rule: every scanner stays on the floor."""
    try:
        data = json.loads((Path(root) / MAP_REL).read_text())
        tests = data.get("tests")
        return tests if isinstance(tests, dict) else {}
    except (OSError, ValueError, AttributeError):
        return {}


def _under(path: str, d: str) -> bool:
    return d == "." or path == d or path.startswith(d.rstrip("/") + "/")


def _import_name(path: str, d: str) -> str | None:
    """The module name a path under import directory `d` could be found as:
    its first component below d, with a file's suffix dropped."""
    rest = path if d == "." else path[len(d.rstrip("/")) + 1:]
    head, sep, _ = rest.partition("/")
    return head if sep else head.split(".")[0]


def touches(entry: dict, changed: list) -> bool:
    """Could this change alter anything the test read?

      files    read or stat()ed: an exact match
      missing  stat()ed and absent: the path itself or anything under it
      dirs     listed by the test: anything at or under the directory (an add,
               delete or rename changes a listing, and a new subdirectory
               appears in its parent's listing)
      imports  listed by the import system: a path under it whose module name
               is one this test imported (names)."""
    files = set(entry.get("files") or ())
    missing = entry.get("missing") or ()
    dirs = entry.get("dirs") or ()
    imports = entry.get("imports") or ()
    names = set(entry.get("names") or ())
    for p in changed:
        if p in files:
            return True
        if any(_under(p, m) for m in missing):
            return True
        if any(_under(p, d) for d in dirs):
            return True
        for d in imports:
            if p != d and _under(p, d) and _import_name(p, d) in names:
                return True
    return False


def usable(entry, blob_now: str | None) -> bool:
    return (isinstance(entry, dict) and not entry.get("opaque")
            and entry.get("py") == PY_TAG
            and entry.get("blob") is not None and entry.get("blob") == blob_now)


def off_the_floor(always: set, changed: list, readmap: dict, blob_of) -> set:
    """The always-run scanners this change cannot reach, by their entries.
    `blob_of(test)` is the test file's blob now (None when unreadable)."""
    if not readmap:
        return set()
    off = set()
    for t in always:
        e = readmap.get(t)
        if usable(e, blob_of(t)) and not touches(e, changed):
            off.add(t)
    return off


# ------------------------------------------------------- recorder logs
def recorder_env(base_env: dict, root: Path, test: str, logdir: Path) -> dict:
    """The environment that turns the recorder on for one test run."""
    logdir.mkdir(parents=True, exist_ok=True)
    (logdir / "pyc").mkdir(exist_ok=True)
    env = dict(base_env)
    env.pop("KIPI_READSET_CHILD", None)
    env["KIPI_READSET_DIR"] = str(logdir)
    env["KIPI_READSET_TEST"] = test
    env["KIPI_READSET_ROOT"] = str(root)
    old = env.get("PYTHONPATH")
    env["PYTHONPATH"] = str(RECORDER_DIR) + (os.pathsep + old if old else "")
    # An empty pyc cache, so an import opens the .py it loads (see the recorder).
    env["PYTHONPYCACHEPREFIX"] = str(logdir / "pyc")
    return env


def read_logs(logdir: Path, test: str) -> dict:
    rec = {k: set() for k in _SETS}
    rec["why"] = set()
    rec["created"] = set()
    for f in sorted(Path(logdir).glob("*.jsonl")):
        for raw in f.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                line = json.loads(raw)
            except ValueError:
                continue  # a torn last line from a killed process
            if line.get("t") != test or not line.get("p"):
                continue
            if line.get("k") == "x":
                rec["why"].add(line["p"])
            elif line.get("k") in _KINDS:
                rec[_KINDS[line["k"]]].add(line["p"])
    return rec


_RECORDER_REL = "q-system/.q-system/scripts/readset"


@functools.lru_cache(maxsize=4)
def _tracked(root: str) -> tuple:
    """(tracked files, directories holding a tracked file), from git once per
    process. Any git failure raises Unreadable, and lru_cache never caches a
    raise. The first cut read an empty stdout as "nothing is tracked", which
    dropped every read and turned a real stale finding into a silent pass
    (PR #1062 review round 2: `git ls-files` rc 128, errors = 0)."""
    try:
        r = subprocess.run(["git", "-C", root, "ls-files", "-z"], capture_output=True,
                           text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as exc:
        raise Unreadable(f"git ls-files: {type(exc).__name__}") from exc
    if r.returncode != 0:
        raise Unreadable(f"git ls-files rc={r.returncode}: {r.stderr.strip()[:120]}")
    out = r.stdout
    files = frozenset(p for p in out.split("\0") if p)
    dirs = {"."}
    for f in files:
        d = os.path.dirname(f)
        while d and d not in dirs:
            dirs.add(d)
            d = os.path.dirname(d)
    return files, frozenset(dirs)


def _ignored(root: str, paths) -> set:
    paths = sorted(paths)
    if not paths:
        return set()
    try:
        r = subprocess.run(["git", "-C", root, "check-ignore", "--stdin", "-z"], input="\0".join(paths),
                           capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return set()
    return {p for p in r.stdout.split("\0") if p}


def inputs(rec: dict, root: Path) -> dict:
    """THE ONE FILTER between a raw recording and an entry. Build (entry_from on
    `refresh`) and check (stale, in the gate) both go through it, so a path one
    side drops can never be a difference between them.

    WHAT A PR CAN TOUCH. change-size's changed paths are paths git tracks on the
    base or on the head. So a read can only ever be touched when it is
      * tracked now, or a directory that holds a tracked file (a listing), or
      * ABSENT now and not git-ignored: a PR may add it (a failed open, a
        stat() of a missing file).
    What that drops: a path the run CREATED (recorder kind c), and a path that
    EXISTS but is untracked. In a checkout those
    are what the run itself made: `.pytest_cache`, the random
    `pytest-cache-files-*` a cold pytest.main() leaves in the root, outputs.
    Recording them made 3 of 13 usable entries stale on a fresh checkout (PR
    #1062 review, major 2), because which job made the cache first decides
    who sees it. Residual, stated so nobody assumes it away: a PR that ADDS a
    path the run also creates is not seen as touching it. The test then reads
    content it wrote itself, not the PR's.

    The recorder's own directory, which holds the map, is never an input: the
    map is the OUTPUT of the runs it records (written after them, so a walker's
    entry could never hold it), and a PR that edits it takes nothing off the
    floor anyway (change-size's map-edit guard), so no touch can hide there.

    names pass through WHOLE: touches() needs every name the test imported,
    because a PR that adds a repo module with that name under an import dir
    shadows it (a stdlib or installed one included). Only the freshness
    comparison narrows them, in stale()."""
    root_s = str(Path(root).resolve())
    files, dirs = _tracked(root_s)

    def own(p):
        return p == _RECORDER_REL or p.startswith(_RECORDER_REL + "/")

    def known(p):
        return p in files or p in dirs

    # What this run made, and is not tracked: never an input, nor anything
    # under it, whether it still exists or was renamed away.
    made = [c for c in rec.get("created") or () if not known(c)]

    def own(p, _own=own):
        return _own(p) or any(_under(p, c) for c in made)

    out = {k: set() for k in _SETS}
    out["why"] = set(rec.get("why") or ())
    absent = set()
    for k in ("files", "missing", "dirs", "imports"):
        for p in rec.get(k) or ():
            if own(p):
                continue
            if known(p):
                out[k].add(p)
            elif not os.path.lexists(os.path.join(root_s, p)):
                absent.add((k, p))
    ignored = _ignored(root_s, {p for _k, p in absent})
    for k, p in absent:
        if p not in ignored:
            out[k].add(p)
    out["names"] = set(rec.get("names") or ())
    return out


def _importable(imports, root: Path) -> set:
    """The module names a tracked path under one of these import dirs gives."""
    files, _dirs = _tracked(str(Path(root).resolve()))
    out = set()
    for d in imports:
        out |= {_import_name(f, d) for f in files if f != d and _under(f, d)}
    return out


def entry_from(rec: dict, test: str, blob_now: str | None, root: Path) -> dict:
    why = sorted(rec.get("why") or ())
    if test not in rec.get("files", ()):
        # No record of the test opening its own file means the recorder was not
        # running in it. An empty read set from a blind recorder is not "reads
        # nothing", it is "unknown".
        why.append("the recorder never saw the test open its own file")
    kept = inputs(rec, root)
    if "." in kept["dirs"]:
        # A listing of the repo root touches on EVERY change, so this entry can
        # never take its test off the floor. Recording it on every PR was cost
        # with no selection (PR #1062 review round 2): opaque runs unrecorded.
        why.append("it lists the repo root, so every change touches it")
    entry = {"blob": blob_now, "py": PY_TAG, "opaque": bool(why), "why": why}
    for k in _SETS:
        entry[k] = sorted(kept[k])
    return entry


def stale(entry: dict, rec: dict, test: str, blob_now: str | None, root: Path) -> list:
    """Why the committed entry no longer covers this run, or [] when it does.
    An opaque entry claims nothing, so it cannot be stale. An entry that holds
    MORE than this run read is safe (it only keeps the test selected more
    often), so only a read the entry does not hold is a finding."""
    if not isinstance(entry, dict) or entry.get("opaque"):
        return []
    out = []
    if entry.get("blob") != blob_now:
        out.append("the test file changed since its entry was recorded")
    try:
        now = entry_from(rec, test, blob_now, root)
        # Names are compared only where a tracked repo module could satisfy
        # them. The rest are stdlib and installed modules, which differ by
        # Python version and platform (the macOS map held `_io_kqueue`, `zstd`)
        # and which no PR can change.
        now["names"] = sorted(set(now["names"]) & _importable(now["imports"], root))
    except Unreadable as exc:
        return out + [f"could not list git's tracked files ({exc}), so this run "
                      "cannot be checked; it fails closed"]
    if now["opaque"]:
        out.append("this run is opaque: " + "; ".join(now["why"][:3]))
    for k in _SETS:
        extra = sorted(set(now[k]) - set(entry.get(k) or ()))
        if extra:
            out.append(f"{k} not in the entry: " + ", ".join(extra[:5])
                       + (f" (+{len(extra) - 5} more)" if len(extra) > 5 else ""))
    return out


def refresh_command(tests) -> str:
    return REFRESH_CMD + "".join(f" --test {t}" for t in sorted(tests))


# ------------------------------------------------------------- the writer
def _load_script(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, HERE / filename)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def floor_scanners(root: Path) -> list:
    """The tests change-size puts on the always-run floor, minus bash runners."""
    cs = _load_script("kipi_change_size_rs", "change-size.py")
    declared, _fragments, covers = cs.read_declared(root)
    runners = {}
    for frag in sorted((root / cs.EXPECTED_TESTS_DIR).glob("*.json")):
        try:
            e = json.loads(frag.read_text())
            runners[e.get("path")] = e.get("runner")
        except (OSError, ValueError):
            continue
    return sorted(t for t, text in declared.items()
                  if cs.scans_the_tree(text) and t not in covers and runners.get(t) != "bash")


# THE MAP IS USED ONLY UNDER THE PYTHON THE VALIDATE JOB PINS. PR #1070 round 3:
# the map was refreshed under 3.14, CI pins 3.12, usable() was 0 there and no
# scanner left the floor, silently. So the writer refuses any other interpreter,
# and refuses to write a map with zero usable entries (RCA
# rca-ask6651-pr1070-three-rounds-2026-12-09, action items 1 and 2).
CI_WORKFLOW_REL = ".github/workflows/validate.yml"
_PIN_RE = re.compile(r"^\s*python-version:\s*['\"]?(\d+\.\d+)['\"]?\s*$", re.M)


def ci_python(root: Path) -> str | None:
    """The one major.minor the validate job pins, or None when it is not exactly one."""
    try:
        pins = set(_PIN_RE.findall((Path(root) / CI_WORKFLOW_REL).read_text()))
    except OSError:
        return None
    return pins.pop() if len(pins) == 1 else None


def usable_count(readmap: dict, py: str) -> int:
    """Entries a run under `py` could use, ignoring the test-blob check."""
    return sum(1 for e in readmap.values()
               if isinstance(e, dict) and not e.get("opaque") and e.get("py") == py)


def refresh(root: Path, tests: list | None) -> dict:
    root = Path(root).resolve()
    pin = ci_python(root)
    if pin is None:
        raise SystemExit(f"refresh: no single python-version pin in {CI_WORKFLOW_REL}; "
                         "the map would not be tied to the interpreter that reads it")
    if PY_TAG != pin:
        raise SystemExit(f"refresh: running under python {PY_TAG}, the validate job pins {pin}. "
                         f"Run: python{pin} q-system/.q-system/scripts/readset_map.py refresh")
    gate = _load_script("kipi_capability_gate_rs", "capability-gate.py")
    errors, notes = [], []
    mode = gate.detect_mode(root, errors)
    manifest = gate.load_manifest(root, errors)
    if manifest is None or errors:
        raise SystemExit("refresh: the capability manifest did not load: " + "; ".join(errors[:3]))
    gate.load_overlay(root, manifest, errors)
    wanted = list(tests) if tests else floor_scanners(root)
    recorded: dict = {}
    gate.run_tests(root, manifest, mode, errors, notes, set(wanted), record_into=recorded)
    current = load(root)
    for t in wanted:
        if t in recorded:
            current[t] = recorded[t]
        else:
            # Failed, timed out, quarantined or a bash runner: no entry, so it
            # stays on the floor. Never keep an old entry for a test we just
            # could not record.
            current.pop(t, None)
    for e in current.values():
        if e.get("opaque"):
            # An opaque entry claims nothing (usable() and stale() ignore its
            # sets), and carrying them was 2.6 MB of the first 4 MB map.
            for k in _SETS:
                e[k] = []
    if current and usable_count(current, PY_TAG) == 0:
        raise SystemExit(f"refresh: 0 of {len(current)} entries are usable under python {PY_TAG}; "
                         "not writing a map that takes no scanner off the floor")
    data = {"about": "ASK-6651 read sets. Written only by: " + REFRESH_CMD, "tests": current}
    out = root / MAP_REL
    tmp = out.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=0, sort_keys=True) + "\n")
    os.replace(tmp, out)
    opaque = sum(1 for t in wanted if current.get(t, {}).get("opaque"))
    return {"asked": len(wanted), "recorded": len(recorded), "opaque": opaque,
            "usable": len(recorded) - opaque, "errors": errors}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("refresh", help="record read sets and write the map (the only writer)")
    r.add_argument("--repo-root", default=".")
    r.add_argument("--test", action="append", default=[], metavar="PATH",
                   help="refresh only this declared test (repeatable); default: every floor scanner")
    a = ap.parse_args(argv)
    res = refresh(Path(a.repo_root), a.test)
    print(json.dumps({k: v for k, v in res.items() if k != "errors"}))
    for e in res["errors"]:
        print("  not recorded: " + e.splitlines()[0], file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
