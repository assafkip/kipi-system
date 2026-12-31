#!/usr/bin/env python3
"""change-size.py -- reads a diff, prints the ceremony that diff earns (ASK-1749).

WHY THIS EXISTS. Every change paid the same price. Measured 2026-09-19 on CI run
35478270323: the capability gate step ran every declared test artifact, serially,
and took 17m41s of a 19m36s job, on every push of every PR. A
review round that changes three lines waits that long for `validate` before it
can merge, and a converge run has up to four rounds. The founder's words the same
night: "make sure you dont run full sweeps on small issues like line changes.
They should not run 6000+ tests." An earlier scar, same shape: 18 full sweeps in
one day. A written rule about this is one people drift from, so this is a script.

WHAT IT DECIDES, from the diff alone. Never from a description, a commit body or
an agent's opinion of its own change:

  size  one PR stays under PR_MAX_LINES (RULE-2026-12-25-SMALL)
  tier  S   at most 20 changed lines of app code
        M   at most 150
        L   anything larger, or ANY escalator below
        The tier is the HUMAN ceremony: how much review the change earns.
  tests every declared test that SCANS the tree OR works out the repository root
        (750 of 965 on 2026-12-29: it reads files nobody named, so no selection
        can be trusted to include it); plus declared test artifacts that name a
        changed file, or a script that uses it, one step out (an edge is a mention
        on a line that executes; a comment does not run it); for a fixture, tests
        naming its directory; plus any changed or newly declared test.

ESCALATORS force the FULL SUITE (and tier L) whatever the line count says. Line
count alone never does: a large diff names more files, so it selects more tests,
and it becomes a full run through the last escalator when it truly is suite-wide.
  * the machinery that decides what runs (this file, the gate, the manifest
    assembler, verify_select.py, any conftest.py)
  * a file CI installs from or every test loads (requirements*.txt,
    pyproject.toml, pytest.ini, tox.ini, setup.cfg, any conftest.py)
  * a capability declaration other than an expected_tests entry
  * a new third-party import in app code (a test importing pytest is not one)

NOT AN ESCALATOR: a WIDE selection. A change many tests name runs exactly those
tests (ASK-2388). The old cap turned "more than 60 name it" into the whole suite;
PR #362 (the kipi CLI, 67 naming tests) scored full_suite on that alone, against
RULE-2026-10-01-A ("no 6000-test runs on small changes").

NOT AN ESCALATOR: a CI workflow, lefthook.yml or verify.sh (RULE-2026-10-01-A,
2026-10-01). They run the tests that name them, like any other file. A workflow
change used to buy a full run, and that was the door the full suite kept coming
back through: every CI-only PR paid ~20 minutes, which the 2026-09-30 freeze
forbids. What they decide is pinned by their own tests (test_ci_workflows.py,
test_validate_workflow.py and the verify harnesses), and a selection those miss
is the nightly's to catch.

NOT AN ESCALATOR EITHER: a changed file no declared test names. "The full suite" means
the declared tests, so when none of them can see the file, running all of them
exercises it exactly as much as running none. Escalating there buys no coverage;
measured on the last 80 commits of main it bought 17 minutes. The missing owner
is a real finding and it has its own issue; it is not this script's job.

THE ASYMMETRY. Everything uncertain resolves UPWARD. An unreadable diff, a
missing base ref, a crash in here: the caller runs the FULL suite. This script can
make a run cheaper only when it can name exactly why that is safe. Since
2026-09-30 a push to main is scoped too, so the full suite runs only in the
nightly gates.yml. It runs every night again and files its red as a GitHub issue
labelled gates-red.

It prints and exits 0 (2 on an unreadable diff). It enforces nothing by itself:
capability-gate.py --diff-base is the caller that acts on it, and validate.yml
passes that flag on pull requests and on pushes to main.

NO --head FLAG, ON PURPOSE. The declared tests are read from the checkout on
disk, so the diff has to end at that same checkout. Pointed at another ref it
diffed one tree and searched another: it called a new script UNTESTED BY NAME
while the test that names it sat on the ref it was not reading (tried on the
ASK-1888 branch, 2026-09-19).

Usage:  change-size.py --base origin/main [--repo-root .] [--json]
"""
from __future__ import annotations

import argparse
import csv
import functools
import importlib.util
import io
import json
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import capability_manifest  # noqa: E402

S_MAX_LINES = 20
M_MAX_LINES = 150
PR_MAX_LINES = 300      # the one PR limit (founder 2026-12-25, ASK-4617). Tests count.
CAPABILITY_DIR = "q-system/.q-system/capability/"
EXPECTED_TESTS_DIR = CAPABILITY_DIR + "expected_tests/"
WORK_RULES = Path(__file__).resolve().parent.parent / "work-rules.json"

# The machinery that decides what runs. A change here can make every OTHER
# selection wrong, so it never gets to vouch for itself with a narrow run.
FULL_RUN_PATHS = (
    "q-system/.q-system/scripts/change-size.py",
    "q-system/.q-system/scripts/capability-gate.py",
    "q-system/.q-system/scripts/capability_manifest.py",
    # Divides the picked tests over machines and proves each one ran (ASK-7719).
    "q-system/.q-system/scripts/gate_parts.py",
    # The verify door's selector. A change here can make every scoped verify
    # run wrong, so it does not get to grade itself narrowly either.
    "q-system/.q-system/verify_select.py",
)
# EMPTY ON PURPOSE (RULE-2026-10-01-A). `.github/workflows/` was here, and with
# verify.sh and lefthook.yml it turned every CI edit into a full-suite run.
FULL_RUN_PREFIXES: tuple[str, ...] = ()
# Files that configure or are installed into EVERY test run. pytest.ini was the
# one this list missed (codex, PR #377 round 5): it sets the options for every
# pytest invocation in the repo, so a PR editing it ran 72 of 236 and went green.
# tox.ini and setup.cfg are here because pytest reads its config from whichever
# of the four it finds first, so which file is authoritative can change without
# this list changing.
FULL_RUN_BASENAMES = ("conftest.py", "pyproject.toml", "pytest.ini", "tox.ini", "setup.cfg")
FULL_RUN_BASENAME_RE = re.compile(r"^requirements[\w.-]*\.txt$")

CODE_SUFFIXES = (".py", ".sh")
# A real import STATEMENT, not a sentence that starts with "from". The first cut
# matched `+    from that point on...` inside a docstring and called `that` a new
# dependency (measured on the last 40 commits of main, 2026-09-19).
# `import THIS file into the fixture` is prose too, so the WHOLE line has to parse
# as an import statement, and every module on it is read (`import json, torch`).
_MODULE = r"[A-Za-z_][\w.]*(?:\s+as\s+\w+)?"
_IMPORT_LINE_RE = re.compile(r"^\+\s*import\s+(" + _MODULE + r"(?:\s*,\s*" + _MODULE + r")*)\s*(?:#.*)?$")
_FROM_LINE_RE = re.compile(r"^\+\s*from\s+([A-Za-z_]\w*)(?:\.\w+)*\s+import\s+[\w*(]")
_DIFF_FILE_RE = re.compile(r"^\+\+\+ b/(.+)$")


def is_test_path(path: str) -> bool:
    p = Path(path)
    return (p.name.startswith(("test_", "test-")) or p.name.endswith("_test.py")
            or any(part in ("test", "tests", "fixtures") for part in p.parts[:-1]))


def is_code(path: str) -> bool:
    return path.endswith(CODE_SUFFIXES) and not is_test_path(path)


# WHAT kipi-update.sh COPIES INTO AN INSTANCE. Inside an instance a file under these
# prefixes arrived by sync: the skeleton wrote it, the next sync rewrites it, and
# counting it as the instance's change made acme product an L over a synced
# conftest.py and brag an L over a synced capability fragment (ASK-4648, 2026-11-12).
# `.claude/` is absent on purpose: the sync copies its *.md and settings.json, and
# neither is code this classifier sizes.
# A copy of kipi-update.sh's INSTANCE_OWNED_SUBTREES (the sync never touches these, so
# they are the instance's own code); test_change_size.py parses the bash array and
# fails on drift, the way test_instance_automation_guard.py does.
SYNCED_PREFIXES = ("q-system/",)
# plugins/ is NOT synced wholesale (ASK-4657, review of PR #761): kipi-update.sh
# rsyncs only the directories managed_plugin_names() finds in the skeleton's plugins/,
# so an instance's own plugin (consulting's plugins/memory-lifecycle) is its code and a
# blanket prefix sized a real change as 0 lines. This script runs INSIDE the instance,
# where the skeleton is absent and the sync writes no manifest, so the list ships WITH
# the script and is as current as the last sync. test_change_size.py compares it to the
# skeleton's plugins/*/ and fails on drift, so a new plugin cannot land unlisted.
SHIPPED_PLUGINS = ("kipi-core", "kipi-design", "kipi-dsse", "kipi-notebooklm", "kipi-ops", "prd-os")
INSTANCE_OWNED_SUBTREES = ("my-project", "canonical", "memory", "output", "research",
                           ".q-system/data", ".q-system/agent-pipeline/bus")


def is_synced(path: str) -> bool:
    if path.startswith("plugins/"):
        return path.split("/")[1] in SHIPPED_PLUGINS
    if not path.startswith(SYNCED_PREFIXES):
        return False
    rest = path[len("q-system/"):] if path.startswith("q-system/") else ""
    return not any(rest == o or rest.startswith(o + "/") for o in INSTANCE_OWNED_SUBTREES)


def machinery_reason(path: str) -> str | None:
    name = Path(path).name
    if path in FULL_RUN_PATHS or path.startswith(FULL_RUN_PREFIXES):
        return f"{path} decides what runs"
    if name in FULL_RUN_BASENAMES or FULL_RUN_BASENAME_RE.match(name):
        return f"{path} is a file CI installs from or every test loads"
    if path.startswith(CAPABILITY_DIR) and not path.startswith(EXPECTED_TESTS_DIR):
        return f"{path} is a capability declaration other than an expected_tests entry"
    return None


def names(path: str) -> list[str]:
    """The strings that count as 'this text names that file'. The basename always.
    For a .py file also its stem, because Python imports by stem (the ASK-517
    scar: a module wired only by `import` was invisible to a basename match)."""
    p = Path(path)
    out = [p.name]
    if p.suffix == ".py" and len(p.stem) >= 5:
        out.append(p.stem)
    return out


def mention_matcher(path: str):
    """text -> does it name `path`. Built ONCE per path (ASK-4648 2c): plan() asks the
    same path of every declared test, and rebuilding names() and the pattern per test
    was 581,765 builds on a large instance repo.

    SUBSTRING FIRST. The regex needs the literal name, so a name that is not a
    substring cannot match: `in` runs at memchr speed and leaves ~2,300 real searches
    of 581,765. Measured 2026-11-12 on a large instance repo: 1750 paths x 379 tests
    over 6.4 MB of test text, 212 of 229 seconds in the regex; reading every file took
    0.9. The answer is the same for every input; only the cost moved."""
    pats = [(n, re.compile(r"(?<![\w.-])" + re.escape(n) + r"(?![\w-]|\.\w)")) for n in names(path)]
    return lambda text: any(n in text and rx.search(text) for n, rx in pats)


_RUN_RE = re.compile(r"[\w.-]+")


def mention_index(texts: dict[str, str]) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    r"""({name: texts where `mentions` is true}, {name: texts where `mentions_dir` is
    true}) for every name made only of [\w.-], built in ONE pass per text.

    Why an index and not a faster scan (ASK-4648 2c): even the memchr prefilter was
    ~3s of the 4s left on a large instance repo, because it scans 6.4 MB per name. The
    `mentions` pattern pins a name between (?<![\w.-]) and (?![\w-]|\.\w), so a hit
    always STARTS a maximal run of [\w.-] characters. Then, with R that run:
      * R == name                               (next char is outside the class), or
      * R[len(name)] == "." and the char after it is not \w  (R ends, or ".", or "-").
    `mentions_dir` ends on (?![\w.-]), so it is R == name alone.
    A name holding a character outside [\w.-] has no run to look up; callers keep the
    regex for those. test_change_size.py pins this index against the regexes."""
    named, dirs = {}, {}
    for path, text in texts.items():
        for run in set(_RUN_RE.findall(text)):
            named.setdefault(run, set()).add(path)
            dirs.setdefault(run, set()).add(path)
            for k in range(1, len(run)):
                if run[k] == "." and (k + 1 == len(run) or run[k + 1] in ".-"):
                    named.setdefault(run[:k], set()).add(path)
    return named, dirs


def _clean(name: str) -> bool:
    return _RUN_RE.fullmatch(name) is not None


def tests_mentioning(path: str, declared: dict[str, str], index) -> set[str]:
    """Same set as {t for t, text in declared.items() if mentions(text, path)}."""
    out, slow = set(), []
    for n in names(path):
        if _clean(n):
            out |= index[0].get(n, set())
        else:
            slow.append(n)
    if slow:
        m = mention_matcher(path)
        out |= {t for t, text in declared.items() if m(text)}
    return out


def tests_mentioning_dirs(dirs: list[str], declared: dict[str, str], index) -> set[str]:
    """Same set as {t for t, text in declared.items() if any(mentions_dir(text, d) for d in dirs)}."""
    out = set()
    for d in dirs:
        if _clean(d):
            out |= index[1].get(d, set())
        else:
            out |= {t for t, text in declared.items() if mentions_dir(text, d)}
    return out


def mentions(text: str, path: str) -> bool:
    return mention_matcher(path)(text)


# Directory names too generic to identify an owner. `fixtures/` names every
# fixture in the repo, so matching on it would select every test that has one.
_GENERIC_DIRS = frozenset({"test", "tests", "fixtures", "fixture", "scripts", "data", "lib", "src",
                           "q-system", ".q-system", "plugins", "templates", "hooks", "."})


# A filesystem walk, in the spellings this repo's declared tests actually use.
# This is deliberately NOT a pattern parser. Four review rounds on PR #377 were one
# class -- "the selection can miss a test that matters" -- and each round named
# another text form the parser did not know: a fixture reached by directory, a
# `rglob`, a caller's test, then iterdir / os.walk / os.listdir / a shell glob. A
# parser that must recognise every spelling has a fifth gap waiting. So the question
# changes from WHICH FILES does this test scan, which needs the spelling per pattern,
# to DOES THIS TEST SCAN AT ALL, which needs one spelling per WALKING TOOL.
#
# FEWER SPELLINGS, NOT ZERO, and the difference is the whole honest claim (claude
# review of PR #377, minor 1). The earlier wording here said the detector "does not
# need the spelling", which is what made `grep -r` invisible: two declared tests walk
# the tree with recursive grep and sat off the always-run floor, silently, for exactly
# the reason a missing spelling always does. A tool this misses is a scanner being
# skipped, and ASK-1918's `covers` mechanism is built on this function, so the gap
# propagates -- a test the detector cannot see can never be taken off a floor it was
# never on, and never gets the floor's protection either.
#
# WIDENED AGAINST THE CORPUS, NEVER SPECULATIVELY
# (count-the-shape-in-the-corpus-before-you-widen-a-pattern-for-it). Measured over
# the 278 declared tests, 2026-09-20: `grep -r` appears in 5, of which 2 were
# invisible here. An `rg` INVOCATION appears in 0 -- the only `rg` token in the
# corpus is a local variable in test_dc_reader_verdicts.py -- so ripgrep is
# deliberately NOT in this pattern. Add it the day a declared test runs it, with the
# count that says so.
_SCAN_RE = re.compile(
    r"\b(?:r?glob|iterdir|listdir|scandir|walk|fnmatch)\b"
    r"|\bfind\s+[\"\'$./]|\bls\s+[-\"\'$./]|\bls-(?:files|tree)\b|\bgit[\"',\s]+grep\b"
    r"|\bgrep\s+(?:-\w+\s+)*-[A-Za-z]*r"
    r"|\bfor\s+\w+\s+in\s+[^\n]*\*")

# PR 1870 merged green while test_lean_tree.py was red: it calls git with a list.
# Many tests hand the root to a script that walks it, so the question is whether
# the test knows the root. When it does nobody can tell what it reads and it is
# picked; `covers` takes it off again. The steps up are counted, not spelled
# (review of PR 1880); too many counted is the safe side. Not seen: a root from
# an imported helper under another name.
_ROOT_RE = re.compile(r"\bparents\[\d\]|show-toplevel|\bREPO_ROOT\b")
_STEP_UP_RE = re.compile(r"\.parent\b|\bdirname\b|\bpardir\b|(?<![.\w])\.\.(?![.\w])")


def knows_the_root(text: str, path: str) -> bool:
    """Return whether the test knows the repository root."""
    if _ROOT_RE.search(text) or "/" not in path:
        return True
    lines = executable_text(text).splitlines()
    return (any(len(_STEP_UP_RE.findall(line)) >= 2 for line in lines)
            or sum(len(_STEP_UP_RE.findall(line)) for line in lines) > path.count("/"))


def scans_the_tree(text: str, path: str = "?/" * 9 + "test") -> bool:
    # no path given means a test far from the root.
    return _SCAN_RE.search(text) is not None or knows_the_root(text, path)


def _segment_re(seg: str) -> str:
    """One path segment's glob, as regex. `*` and `?` STOP AT A SEPARATOR, which
    is the whole reason `**` has something left to mean."""
    out, i, n = [], 0, len(seg)
    while i < n:
        c = seg[i]
        if c == "*":
            out.append("[^/]*")
        elif c == "?":
            out.append("[^/]")
        elif c == "[":
            j = i + 1
            if j < n and seg[j] in "!^":
                j += 1
            if j < n and seg[j] == "]":
                j += 1
            while j < n and seg[j] != "]":
                j += 1
            if j >= n:
                out.append(r"\[")                  # unclosed: a literal bracket
            else:
                body = seg[i + 1:j].replace("\\", r"\\")
                out.append("[" + ("^" + body[1:] if body[:1] in "!^" else body) + "]")
                i = j + 1
                continue
        else:
            out.append(re.escape(c))
        i += 1
    return "".join(out)


@functools.lru_cache(maxsize=512)
def _covers_re(pattern: str) -> re.Pattern:
    """A coverage glob compiled ONCE. covers-lint runs every declared glob against
    every tracked path, so this is O(globs x files) calls on one small set."""
    segs = pattern.split("/")
    out = []
    for i, seg in enumerate(segs):
        last = i == len(segs) - 1
        if seg == "**":
            # ZERO OR MORE SEGMENTS. The `+` inside and the `*` outside are the
            # bug: `[^/]+/` alone is "at least one", which is exactly what
            # fnmatch did and exactly what missed depth zero, twice.
            out.append(".*" if last else "(?:[^/]+/)*")
        else:
            out.append(_segment_re(seg))
            if not last:
                out.append("/")
    return re.compile("".join(out))


def covers_matches(pattern: str, path: str) -> bool:
    """Does a DECLARED coverage glob claim this path? (ASK-1918, ASK-1922)

    NOT THE PARSER THAT WAS REJECTED. Rounds 1-4 of PR #377 tried to INFER what a
    test covers by reading globs out of its own source, and each round named
    another spelling the parser did not know, until round 4 gave up and made
    every scanner always-run. That rejection stands and this does not reopen it:
    the pattern here is WRITTEN DOWN by someone who knows the test, in its own
    capability fragment, so there is no source to mis-read and no fifth spelling.

    ONE MATCHER, NOT A PILE OF BRANCHES (ASK-1922). The first cut was `fnmatch`
    with special cases bolted on, and `fnmatch` has no concept of `**` at all --
    it only appeared to work because its `*` crosses `/`. PR #385 round 1 found
    that a LEADING `**/` missed all 39 root-level scripts; round 2 found the same
    defect one position over, on an INTERIOR `**/`. Same finding class twice
    means the fix SHAPE was wrong, so every position is handled by one translate
    rather than by a third branch waiting for a fourth.

    The semantics, all pinned by `DOUBLE_STAR_CASES` in the paired test:
      * `**` as a whole segment is ZERO OR MORE segments, at any position.
      * `*` and `?` stop at `/`. Under fnmatch they did not, which made `*` and
        `**` synonyms and left `**` as decoration. `a/*/b` is now one level.
      * a trailing `**` is everything BELOW that directory.
      * a pattern with no `/` matches the BASENAME, the way `find -name` and a
        bare pathspec do.
      * the match is ANCHORED at the repo root. The old third branch also tried
        `*/<pattern>`, so `scripts/*.py` silently claimed any `scripts/` in the
        tree; write the leading `**/` when that is what you mean.

    A `**` that is NOT a whole segment (`**.py`, `a**b`) is not a `**` here; it
    degrades to `*`. covers-lint refuses such a glob rather than let the matcher
    guess -- see its `_bad_double_star`."""
    subject = path if "/" in pattern else Path(path).name
    return _covers_re(pattern).fullmatch(subject) is not None


def owning_dirs(path: str) -> list[str]:
    """The directory names that identify whose fixture this is: every ancestor
    that is not a generic container name."""
    return [d for d in Path(path).parts[:-1] if d not in _GENERIC_DIRS and len(d) >= 4]


def mentions_dir(text: str, name: str) -> bool:
    # Substring first, same reason as mention_matcher (ASK-4648 2c): 21,179 of these
    # searches cost 4.3s on a large instance repo, and a name that is not in the text
    # cannot match the regex.
    return name in text and re.search(r"(?<![\w.-])" + re.escape(name) + r"(?![\w.-])", text) is not None


def executable_text(text: str) -> str:
    """The lines that RUN: whole-line `#` comments dropped. Docstrings and inline
    comments stay, so this errs toward keeping an edge, never toward losing one."""
    return "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))


_TOKEN_RE = re.compile(r"[A-Za-z0-9_][\w.-]*")


def name_index(texts: dict[str, str]) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """ONE PASS PER FILE, then set lookups. The first closure ran the `mentions`
    regex for every (file, frontier) pair and took over ten minutes to classify 80
    commits, which is not a thing CI can afford on every pull request.

    Two maps from a name to the files that carry it: whole tokens (`converge.sh`,
    never `test-converge.sh` or `converge.sh.bak`, which are different tokens) and
    dot-pieces (`loops_path` out of `loops_path.resolve`), because Python reaches
    a module by its stem."""
    whole, pieces = {}, {}
    for path, text in texts.items():
        for tok in set(_TOKEN_RE.findall(text)):
            tok = tok.rstrip(".-")
            whole.setdefault(tok, set()).add(path)
            for piece in tok.split("."):
                pieces.setdefault(piece, set()).add(path)
    return whole, pieces


def files_naming(path: str, index: tuple[dict, dict]) -> set[str]:
    whole, pieces = index
    p = Path(path)
    found = set(whole.get(p.name, ()))
    if p.suffix == ".py" and len(p.stem) >= 5:
        found |= pieces.get(p.stem, set())
    return found


def dependents(path: str, index: tuple[dict, dict]) -> list[str]:
    """The code files that use <path>: ONE step out, always.

    Depth is a measured choice, not a default. On the last 80 commits of main
    (classifier only, 2026-09-19), against 236 declared tests:
      one step, only when nothing names the file   57 selected runs   <- round 1, and
                                                    it skipped a real downstream test
      one step, always                             45 selected runs   <- this
      the full transitive walk                     30 selected runs
    A few hub scripts (the worker, the dispatcher, converge) use almost everything
    and are used by almost everything, so the transitive walk reaches the width cap
    on most changes and IS the full suite. One step closes the case the review
    named, a lib with its own test plus a caller whose test breaks with it. A break
    two steps out is caught only by the nightly full run (which files its red as a
    GitHub issue labelled gates-red), never at merge."""
    return sorted(c for c in files_naming(path, index) if c != path)


def third_party_imports(diff_text: str, local_stems: set[str], own=lambda p: True) -> list[str]:
    """New imports in APP code only. A test file importing pytest is not a new
    dependency of the product: CI already installs it, and 9 of the last 40
    commits on main were called L for exactly that before this was scoped."""
    std = set(getattr(sys, "stdlib_module_names", ()))
    found, current = [], ""
    for line in diff_text.splitlines():
        f = _DIFF_FILE_RE.match(line)
        if f:
            current = f.group(1)
            continue
        # A synced file's imports are the skeleton's, not this instance's (codex, PR #761).
        if line.startswith("+++") or is_test_path(current) or not own(current):
            continue
        m, f2 = _IMPORT_LINE_RE.match(line), _FROM_LINE_RE.match(line)
        mods = [part.split()[0].split(".")[0] for part in m.group(1).split(",")] if m else []
        if f2:
            mods.append(f2.group(1))
        for mod in mods:
            if mod not in std and mod not in local_stems and mod not in found:
                found.append(mod)
    return found


def plan(changed: list[tuple[str, int]], declared: dict[str, str], code_texts: dict[str, str],
         diff_text: str = "", local_stems: set[str] | None = None,
         fragments: dict[str, str] | None = None,
         covers: dict[str, list[str]] | None = None, skeleton: bool = True) -> dict:
    """PURE. changed = [(path, changed_line_count)] (both sides of a rename listed);
    declared = {declared test path: its text}; code_texts = {non-test code path:
    its text}, used for the one-hop dependents; covers = {declared test path: the
    path globs its fragment says it covers}. Returns the whole verdict.

    skeleton=False means the repo is an INSTANCE: a path the sync owns is not the
    instance's change, so it is neither machinery nor app lines. A hand-edit of such
    a file inside an instance is ignored too, on purpose: the next sync overwrites it,
    and the diff cannot tell it from the sync commit itself."""
    reasons, escalators, selected = [], [], set()
    own = (lambda p: not is_synced(p)) if not skeleton else (lambda p: True)
    app_lines = sum(n for p, n in changed if is_code(p) and own(p))

    for path, _ in changed:
        why = machinery_reason(path) if own(path) else None
        if why:
            escalators.append(why)
        if path in (fragments or {}):
            # A newly declared test has to run on the PR that declares it. The
            # path comes from the fragment's own `path` key, never from its
            # filename, so the declaration has one reader.
            selected.add(fragments[path])
        if path in declared:
            selected.add(path)

    for mod in third_party_imports(diff_text, local_stems or set(), own):
        escalators.append(f"new third-party import: {mod}")

    # A SCANNER ALWAYS RUNS, UNLESS IT HAS SAID WHAT IT COVERS (ASK-1918). It
    # reads files nobody named, so absent a declaration no selection can be
    # trusted to include it. Measured 2026-09-19: 72 of 236 declared tests scan,
    # and they cost 699s of the full suite's 822s (runs 35488448685 /
    # 35486006414) -- 31% of the artifacts carrying 85% of the time, which is why
    # no SELECTOR alone ever got under 15%.
    #
    # A fragment that declares a non-empty `covers` list takes that test OFF the
    # floor and puts it on ordinary selection. The default stays the floor, so
    # zero declarations reproduce the old behaviour exactly and this lands one
    # fragment at a time. They are excluded from the width cap below -- a fixed
    # floor is not evidence that THIS diff is suite-wide.
    declared_covers = {t: pats for t, pats in (covers or {}).items() if pats}
    scanners = {t for t, text in declared.items() if scans_the_tree(text, t)}
    always = {t for t in scanners if t not in declared_covers}
    live = name_index({c: executable_text(text) for c, text in code_texts.items()}) if code_texts else ({}, {})
    test_index = name_index(declared) if declared else ({}, {})
    mention_idx = mention_index(declared)

    # A DECLARED COVERAGE GLOB SELECTS (ASK-1918), and only for a test that
    # actually scans. `covers` may take a test OFF the always-run floor; it may
    # never put one ON, or a declaration would be a second way to select and a
    # typo could aim it anywhere.
    #
    # ITS OWN PASS OVER EVERY CHANGED PATH (claude review of PR #385, minor 2).
    # It used to live inside the loop below, AFTER that loop's `continue` for a
    # path that is itself a declared test -- so a glob naming another declared
    # test's path was silently not honoured, and covers-lint could not see it
    # either, because such a glob does match a tracked file.
    for path, _ in changed:
        selected |= {t for t, pats in declared_covers.items()
                     if t in scanners and any(covers_matches(p, path) for p in pats)}

    for path, _ in changed:
        if path in declared or path in (fragments or {}) or machinery_reason(path):
            continue        # handled above: a test runs itself, a fragment runs its test
        direct = tests_mentioning(path, declared, mention_idx)
        # NO PATTERN PARSER HERE, ON PURPOSE. A test that ENUMERATES its inputs
        # never names them (codex, PR #377 round 1, major 2: test-install-jobs-
        # coverage.py globs `com.kipi.*.plist`). Round 1 answered that by reading
        # globs out of the test's text; rounds 2-4 each named another spelling it
        # did not know, and round 4 deleted the line that made it select anything,
        # because a test that enumerates ALSO walks the tree, so `always` below
        # already covers every one of them. The parser was 40 lines that chose
        # nothing. `scans_the_tree` is the answer to that class, at ONE spelling per
        # walking tool instead of one per pattern -- see its comment for what that
        # does and does not buy.
        #
        # (`covers` is handled in its own pass above, over every changed path.)
        if is_test_path(path) or not is_code(path):
            # A FIXTURE, A HELPER, OR A DATA FILE (same review, major 1). The first
            # cut skipped everything under test/ and fixtures/ before matching, so
            # a PR that broke only a tracked fixture ran ZERO tests while the test
            # that owns the fixture was red. A fixture is usually reached by its
            # DIRECTORY (`$HERE/fixtures/receipt-carry`), so that counts as a name.
            # Only for files that live under a test tree. Applied to every data
            # file it matched `.claude/rules/x.md` against every test that says
            # "rules", which is most of them.
            if is_test_path(path):
                direct |= tests_mentioning_dirs(owning_dirs(path), declared, mention_idx)
            # AND WHEN NOTHING NAMES IT, NOTHING EXTRA RUNS. Round 1 escalated to
            # the full suite here. Measured against the last 80 commits of main it
            # fired on 34, and what it fired on was mostly test files CI runs in
            # their own steps, never through this gate. "The full suite" means the
            # DECLARED tests: when none of them can see the file, running all 236
            # exercises it exactly as much as running none. It bought 17 minutes.
            selected |= direct
            continue
        # THE CALLERS' TESTS RUN TOO, WHETHER OR NOT THE FILE HAS ITS OWN (codex, PR
        # #377 round 2). The second cut looked one step out only when nothing named
        # the file directly, so a lib with its own unit test never reached the test
        # of the script that sources it. See `dependents` for why one step.
        #
        # An edge is a mention on a line that EXECUTES. This repo's scripts carry
        # long why-comments naming other scripts by their scars; a script that
        # only talks about another script does not run it.
        hop = set()
        for dep in dependents(path, live):
            hop |= files_naming(dep, test_index)
        selected |= direct | hop

    selected = {t for t in selected if t in declared} | always
    # NO WIDTH CAP (ASK-2388). A cap at 60 named tests escalated PR #362 to the
    # full suite for touching a file 67 tests name. Those 67 are the tests that
    # can see the change; the other ~250 exercise it exactly as much as none do.
    # Only the escalators above (the selector's own machinery, pytest config, a
    # declaration) can make every OTHER selection wrong, so only they run all.

    # TWO ANSWERS, NOT ONE. Size decides the human ceremony (how much review a
    # change earns). ESCALATORS decide whether the whole suite runs. The first cut
    # welded them, so a 304-line change that exactly 2 declared tests name ran all
    # 235 -- and because CI diffs the whole PR against main, it ran them again on
    # every 3-line review round. A bigger diff touches more files and so names
    # more tests, and that wider selection is still the honest answer.
    full_suite = bool(escalators)
    if escalators:
        tier = "L"
        reasons = escalators
    elif app_lines > M_MAX_LINES:
        tier = "L"
        reasons = [f"{app_lines} changed lines of app code, more than {M_MAX_LINES}"]
    elif app_lines > S_MAX_LINES:
        tier = "M"
        reasons = [f"{app_lines} changed lines of app code, at most {M_MAX_LINES}"]
    else:
        tier = "S"
        reasons = [f"{app_lines} changed lines of app code, at most {S_MAX_LINES}"]

    # NO COVERAGE-GAP REPORT HERE. Rounds 1-4 grew one: every changed file no
    # declared test owned was listed by name and floored the tier at M. It fired
    # on 36 of the last 80 commits with no triage path, and a selector is the
    # wrong place for it. It is a real finding and it has its own issue.
    return {"tier": tier, "full_suite": full_suite, "reasons": reasons, "app_lines": app_lines,
            "changed_files": len({p for p, _ in changed}), "declared_tests": len(declared),
            "selected_tests": sorted(selected)}


# ------------------------------------------------------------------ git + disk
def _git(root: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {r.stderr.strip()[:300]}")
    return r.stdout


PR_LOCKS = frozenset(
    "package-lock.json npm-shrinkwrap.json yarn.lock pnpm-lock.yaml bun.lock bun.lockb "
    "poetry.lock uv.lock Pipfile.lock Cargo.lock Gemfile.lock composer.lock go.sum".split())
LIGHT_KINDS = (".json", ".jsonl", ".ndjson", ".csv", ".tsv", ".xml", ".svg", ".md", ".txt", ".css", ".html")
STEERS = frozenset("""agent allow allowlist bot brain canonical capability charter claude command conf config
configuration constraint contract deny denied firebase fixture gate gemini hook instruction launchd learned llm
manifest mcp migration netlify package permission persona pipeline plugin policy playbook prompt railway registry
requirement robot route routing rule schema script setting skill switch template test tool tsconfig vercel voice
workflow wrangler""".split())


def is_light(path: str, text: str | None = None) -> bool:
    """Data, texts and page look: not read as code, so not counted (founder 2026-12-29, ASK-3829).
    A word of STEERS in the path, a dot folder, a .json near the root, or an own script: it counts."""
    lower = path.lower()
    if not lower.endswith(LIGHT_KINDS):
        return False
    parts = lower.split("/")
    if any(part.startswith(".") for part in parts) or parts[0] in ("plugins", "q-system"):
        return False
    if len(parts) < 3 and lower.endswith((".json", ".xml", ".txt")) and parts[0] != "data":
        return False
    if _steering_word(lower):
        return False
    if text is None or not lower.endswith((".html", ".svg")):
        return not lower.endswith((".html", ".svg"))
    return sum(map(len, _own_scripts(text))) <= 400


def _steering_word(text: str) -> bool:
    return any({w, w.removesuffix("s"), w.removesuffix("es"), re.sub("ies$", "y", w)} & STEERS
               for w in re.split(r"[^a-z0-9]+", text.lower()))


def _own_scripts(text: str, whole: bool = False) -> list[str]:
    """What a page runs itself. whole: with the tags and names, to see if any of it changed."""
    flags = re.IGNORECASE | re.DOTALL
    out = [m[0] if whole else m[1] for m in re.finditer(r"<script\b[^>]*>(.*?)</script\s*>", text, flags)]
    out += [m[0] if whole else m[1] or m[2] or m[3] or "" for m in re.finditer(
        r"(?<![\w:-])on[\w:-]*\s*=\s*(?:\"([^\"]*)\"|'([^']*)'|([^\s>]+))", text, flags)]
    return out + re.findall(r"javascript:[^\s\"'<>]*", text, flags)


def _old_uncounted(path: str, skeleton: bool) -> bool:
    p = Path(path)
    return (path.startswith((".prd-os/", "lesson-candidates/", "q-system/lessons/"))
            or p.name in PR_LOCKS
            or p.name.endswith((".min.js", ".min.css", ".map"))
            or path == "q-system/.q-system/test-seconds.json"
            or any(part in {"node_modules", "vendor", "vendored", "third_party"}
                   for part in p.parts[:-1])
            or (not skeleton and is_synced(path)))


def pr_uncounted(path: str, skeleton: bool, text: str | None = None) -> bool:
    return _old_uncounted(path, skeleton) or is_light(path, text)


def _head_blobs(root: Path, head: str, paths: list[str]) -> dict[str, bytes | None]:
    if not paths: return {}
    request = "".join(f"{head}:{path}\n" for path in paths).encode()
    r = subprocess.run(["git", "-C", str(root), "cat-file", "--batch"], input=request, capture_output=True)
    if r.returncode: raise RuntimeError(f"git cat-file: {r.stderr.decode(errors='replace')[:300]}")
    out, pos, blobs = r.stdout, 0, {}
    for path in paths:
        end = out.index(b"\n", pos)
        header = out[pos:end]
        if header.endswith(b" missing"):
            blobs[path], pos = None, end + 1
            continue
        size = int(header.rsplit(b" ", 1)[1])
        blobs[path] = out[end + 1:end + 1 + size]
        pos = end + 1 + size + 1
    return blobs


def _broken_data(path: str, raw: bytes, text: str) -> bool:
    # Evidence stays as it was captured, broken or not: a repair would falsify it.
    kind = Path(path.lower()).suffix
    if (kind in (".md", ".txt", ".css", ".html") or "evidence" in Path(path).parts
            or text.startswith("version https://git-lfs")):
        return False
    try:
        strict = raw.decode("utf-8-sig")
        if kind in (".json", ".jsonl", ".ndjson"):
            for part in [strict] if kind == ".json" else filter(str.strip, strict.split("\n")):
                json.loads(part)
        elif kind == ".csv":
            csv.field_size_limit(sys.maxsize)
            list(csv.reader(io.StringIO(strict, newline=""), strict=True))
        elif kind in (".xml", ".svg"):
            ET.fromstring(raw)
    except (ValueError, csv.Error, ET.ParseError):
        return True
    return False


# The records of an order. Next to other files they do not raise the kind of a change.
PAPERS = ("receipts.jsonl", "issues", "prds", "reviews", "receipts.d", "findings")
PLAIN = ("100644", "100755")


@functools.lru_cache(maxsize=1)
def _review_tier():
    spec = importlib.util.spec_from_file_location("kipi_review_tier", Path(__file__).resolve().with_name("review-tier.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _work_rules() -> dict:
    rules = json.loads(WORK_RULES.read_text())
    for kind in ("steer", "code", "copy", "page", "data", "notes", "papers"):
        rules["kinds"][kind]["test"], rules["kinds"][kind]["reads"]
    rules["page_files"], rules["page_not_under"], rules["notes_under"]
    return rules


def _file_kind(rules, path, status, modes, before, raw, skeleton) -> str:
    """The kind of one changed file. Every doubt ends at code, which gets what it always got."""
    old, text = (b.decode("utf-8-sig", errors="replace") if b is not None else None for b in (before, raw))
    parts, low = path.split("/"), path.lower()
    if parts[0] == ".prd-os" and len(parts) > 1 and parts[1] in PAPERS:
        # A model reads an order that registers a command for CI, and any change to what is there
        # already: it can be another change's record (review of PR 1951).
        rows = iter((raw or b"").splitlines())   # git puts this branch's row before the new ones of main
        added = status == "A" or parts[1] == "receipts.jsonl" and all(r in rows for r in (before or b"").splitlines())
        gates = re.findall(r"(?m)^[ \t]*bypass_check[ \t]*:(.*)$", text or "")
        return "papers" if added and all(g.strip() in ("", "~", "null", "''", '""') for g in gates) else "code"
    if not skeleton and is_synced(path):
        return "copy"
    ours = path.startswith("q-system/.q-system/")
    if (machinery_reason(path) or parts[0] == "plugins" or _review_tier().risk_classes([path])
            or any(p.startswith(".") for p in parts[2 if ours else 0:])):
        return "steer"
    if ours or status not in "AM" or any(m not in PLAIN for m in modes[status == "A":]) or is_test_path(path):
        return "code"
    folder = "/" + "/".join(parts[:-1]).lower() + "/"
    if (low.endswith((".md", ".txt", ".rst")) and any(f"/{n}/" in folder for n in rules["notes_under"])
            and not _steering_word(folder)):
        return "notes"
    if (low.endswith(tuple(rules["page_files"])) and parts[0] != "q-system"
            and not set(folder.split("/")) & set(rules["page_not_under"])):
        if not low.endswith((".html", ".htm", ".svg")):
            return "page"
        if old is not None:
            return "page" if _own_scripts(old, True) == _own_scripts(text, True) else "code"
        foreign = re.search(r"<script\b[^>]*\bsrc\s*=\s*[\"']?\s*(?:https?:|//)", text, re.IGNORECASE)
        return "page" if not foreign and sum(map(len, _own_scripts(text))) <= 400 else "code"
    if is_light(path, text) and not _broken_data(path, raw, text):
        return "page" if low.endswith((".md", ".txt")) else "data"
    return "code"


def _kind_answer(classify) -> dict:
    try:
        rules = _work_rules()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return {"kind": "steer", "test": True, "reads": None, "why": f"work-rules.json cannot be read: {exc!r}"}
    order = list(rules["kinds"])
    found = [(order.index(kind), path) for path, kind in classify(rules)]
    rank, path = min(found, default=(order.index("code"), "no changed file"))
    row = rules["kinds"][order[rank]]
    return {"kind": order[rank], "test": row["test"], "reads": row["reads"], "why": path}


def paths_kind(root: Path, paths) -> dict:
    """The kind of a ticket's files, before the change is there. A file that does not exist yet is
    judged by its name; a page is a page as long as nothing changed its script."""
    root, paths = Path(root), list(paths or [])
    skeleton = (root / "instance-registry.json").is_file()
    def classify(rules):
        for path in paths:
            file = root / path
            bad = not path or Path(path).is_absolute() or re.search(r"[*?\[]", path) or file.is_dir()
            raw = b"" if bad or not file.exists() else file.read_bytes()
            kind = "code" if bad else _file_kind(rules, path, "A" if path.startswith(".prd-os/") else "M",
                                                  ("100644", "100644"), raw, raw, skeleton)
            if not bad and not raw and kind == "code" and is_light(path, ""):
                kind = "page" if path.lower().endswith((".md", ".txt")) else "data"
            yield path, kind
    return _kind_answer(classify)


class _Page(HTMLParser):
    skip, show = 0, False

    def handle_starttag(self, tag, attrs):
        self.skip += tag in ("script", "style", "title")
        self.show |= tag in ("img", "svg", "video", "canvas")

    def handle_endtag(self, tag):
        self.skip = max(0, self.skip - (tag in ("script", "style", "title")))

    def handle_data(self, data):
        self.show |= not self.skip and bool(data.strip())


def _changed_code(root: Path) -> str:
    """The file that makes the branch's own change need a test, "" when none does or git cannot say."""
    for ref in ("origin/HEAD", "origin/main", "origin/master"):
        try:
            verdict = change_kind(root, ref, records=False)
        except (RuntimeError, OSError, ValueError):
            continue
        return verdict["why"] if verdict["test"] and verdict["why"] != "no changed file" else ""
    return ""


def opens(root: Path, paths) -> tuple[bool, str]:
    """The one check of a ticket without a test. The order was made from the names of the files, so
    this asks the kind again: a script that came into the page later needs its test after all."""
    root, paths = Path(root), list(paths or [])
    existing = [path for path in paths if (root / path).is_file()]
    contents = {path: (root / path).read_bytes() for path in existing}
    for path, raw in contents.items():
        if path.lower().endswith(LIGHT_KINDS) and _broken_data(path, raw, raw.decode("utf-8-sig", errors="replace")):
            return False, f"{path} does not parse"
    verdict = paths_kind(root, paths)
    if verdict["test"]:
        return False, f"{verdict['why']} needs a test: name one in the ticket"
    if not existing:
        return False, "none of them exists"
    if changed := _changed_code(root):
        return False, f"{changed} needs a test: name one in the ticket"
    for path in [p for p in existing if p.lower().endswith((".html", ".htm"))]:
        page = _Page()
        page.feed(contents[path].decode("utf-8-sig", errors="replace"))
        if not page.show:
            return False, f"{path} shows nothing"
    return True, f"{len(existing)} of {len(paths)} files"


def change_kind(root: Path, base: str, head: str = "HEAD", records: bool = True) -> dict:
    """Which kind of change this is, and with it: does it need a test, how many models read it (ASK-3829)."""
    def classify(rules):
        rows = _git(root, "diff", "--raw", "-z", "--no-renames", f"{base}...{head}").split("\0")
        changed = {path: row.lstrip(":").split() for row, path in zip(rows[::2], rows[1::2])
                   if records or not path.startswith(".prd-os/")}
        before = _head_blobs(root, _git(root, "merge-base", base, head).strip(), list(changed))
        after = _head_blobs(root, head, list(changed))
        skeleton = (root / "instance-registry.json").is_file()
        return [(p, _file_kind(rules, p, row[4], row[:2], before[p], after[p], skeleton))
                for p, row in changed.items()]
    return _kind_answer(classify)


def lane(root: Path, base: str) -> str:
    """"LIGHT:<note>" when no model reads this change, else why one does (ASK-6245, ASK-3829).

    Light is size S and no explicit trigger of review-tier.py, for every kind. Its "unknown is not
    safe" is no trigger here: every code change would get a full review. For a kind without a read the
    order's records are left out: they alone were a trigger, so a page with its order was read in full."""
    sized, kind, diff = plan_for_repo(root, base), change_kind(root, base), ["diff", f"{base}...HEAD"]
    if sized["tier"] != "S":
        return f"size tier {sized['tier']} ({sized['app_lines']} {'; '.join(sized['reasons'])[:120]})"
    if kind["reads"] == 0:
        diff += ["--", ".", *(f":!.prd-os/{name}" for name in PAPERS)]
    rt = _review_tier()
    tier, reasons = rt.classify(rt.parse_diff(_git(root, *diff)), root, "")
    if tier == rt.TIER_ESCALATE and not all(r.endswith(rt.UNKNOWN_NOT_SAFE) for r in reasons):
        return f"review-tier.py: {(reasons or ['?'])[0][:120]}"
    if kind["reads"] == 0:
        return f"LIGHT:kind {kind['kind']}, no model read"
    return f"LIGHT:size S ({sized['app_lines']} app lines), no explicit review-tier trigger"


def pr_size(root: Path, base: str, head: str = "HEAD") -> dict:
    if not base:
        raise ValueError("no base revision")
    rows = re.findall(r"(\d+|-)\t(\d+|-)\t(?:([^\0]+)\0|\0[^\0]*\0([^\0]+)\0)",
                      _git(Path(root), "diff", "--numstat", "-z", "-M",
                           "--diff-filter=d", f"{base}...{head}"))
    skeleton = (Path(root) / "instance-registry.json").exists()
    changed = []
    for a, d, path, moved in rows:
        path, n = path or moved, (0 if a == "-" else int(a)) + (0 if d == "-" else int(d))
        if n and not _old_uncounted(path, skeleton):
            changed.append((path, n))
    paths = [path for path, _ in changed if path.lower().endswith(LIGHT_KINDS)]
    blobs = _head_blobs(Path(root), head, paths)
    files, unread, texts = [], [], {}
    for path, n in sorted(changed, key=lambda row: row[1], reverse=True):
        raw = blobs.get(path)
        text = raw.decode("utf-8-sig", errors="replace") if raw is not None else None
        if raw is not None and is_light(path, text):
            unread.append([path, n])
            texts[path] = text
        else:
            files.append([path, n])
    broken = [path for path, _ in unread if _broken_data(path, blobs[path], texts[path])]
    return {"lines": sum(n for _, n in files), "limit": PR_MAX_LINES, "files": files,
            "unread": unread, "broken": broken}


def pr_rule_start(script=None) -> int | None:
    # A PR opened before the rule reached main is let through. Git keeps that
    # time. First-parent: on a real merge the branch commit is not on main's
    # own line, and the merge commit is when the constant arrived.
    here = Path(__file__ if script is None else script).resolve()
    refs = ("refs/remotes/origin/HEAD", "refs/remotes/origin/main",
            "refs/remotes/origin/master")
    try:
        if _git(here.parent, "rev-parse", "--is-shallow-repository").strip() == "true":
            return None
        have = set(_git(here.parent, "for-each-ref", "--format=%(refname)", *refs).split())
        ref = next((r for r in refs if r in have), None)
        if ref is None:
            return None
        out = _git(here.parent, "log", "--first-parent", "-SPR_MAX_LINES = ",
                   "--reverse", "--format=%ct", ref, "--", here.name).split()
        return int(out[0]) if out else None
    except (RuntimeError, OSError, ValueError, IndexError):
        return None


def pr_door(root: Path, base: str, head: str = "HEAD") -> dict:
    try:
        size = pr_size(root, base, head)
    except (RuntimeError, ValueError, OSError) as exc:
        return {"answer": "unknown", "why": f"could not count the PR ({exc})",
                "lines": 0, "files": []}
    lines, files = size["lines"], size["files"]
    def result(answer, why):
        return {"answer": answer, "why": why, "lines": lines, "files": files}

    if lines > size["limit"]:
        return result("too-big", f"{lines} changed lines, the limit is {size['limit']} (tests count)")
    if size["broken"]:
        return result("broken-data", ", ".join(size["broken"][:3]) + " does not parse as data")
    return result("fits", "")

def read_changed(root: Path, base: str, head: str) -> tuple[list[tuple[str, int]], str]:
    """Three-dot: what the branch changed since it left base, which is what a PR
    is. --no-renames so a rename is a delete plus an add and BOTH names are
    searched for; a moved file's tests still name the old path."""
    rng = f"{base}...{head}"
    changed = []
    for line in _git(root, "diff", "--numstat", "--no-renames", rng).splitlines():
        a, d, path = line.split("\t", 2)
        n = (0 if a == "-" else int(a)) + (0 if d == "-" else int(d))   # "-" = binary
        changed.append((path, n))
    return changed, _git(root, "diff", "-U0", "--no-renames", rng, "--", "*.py")


def read_declared(root: Path) -> tuple[dict[str, str], dict[str, str], dict[str, list[str]]]:
    """({declared test path: text}, {fragment file: the test path it declares},
    {declared test path: its `covers` globs}).

    A malformed `covers` (not a list, or holding non-strings) is DROPPED WHOLE
    rather than repaired: the asymmetry says an unreadable declaration leaves the
    test on the always-run floor, which is the expensive answer and the safe one.

    WHOLE is the word the first cut did not honour (claude review of PR #385,
    minor 3). It kept the good entries and dropped only the bad ones, so
    `["**/*.plist", null]` still took the test OFF the floor on a declaration
    nobody could read -- the docstring claimed the safe posture and the code did
    the unsafe one. One bad entry now voids the list. covers-lint refuses such a
    fragment at commit time, so this is the second line of defence, not the
    first."""
    out, fragments, covers = {}, {}, {}
    for frag in sorted((root / EXPECTED_TESTS_DIR).glob("*.json")):
        try:
            entry = json.loads(frag.read_text())
            path = entry.get("path", "")
        except (OSError, ValueError):
            continue
        full = root / path
        if path and full.is_file():
            out[path] = full.read_text(errors="ignore")
            fragments[EXPECTED_TESTS_DIR + frag.name] = path
            pats = entry.get("covers")
            if isinstance(pats, list) and pats and all(isinstance(p, str) and p for p in pats):
                covers[path] = list(pats)
    for entry in capability_manifest.undeclared_tests(root, set(out)):
        out[entry["path"]] = (root / entry["path"]).read_text(errors="ignore")
    return out, fragments, covers


def read_code(root: Path) -> tuple[dict[str, str], set[str]]:
    texts, stems = {}, set()
    for path in _git(root, "ls-files", "*.py", "*.sh").splitlines():
        stems.add(Path(path).stem)
        if is_code(path):
            try:
                texts[path] = (root / path).read_text(errors="ignore")
            except OSError:
                pass
    # Every directory name is local too: `from pipeline import x` inside a
    # package resolves to a sibling folder, not to PyPI.
    for path in texts:
        stems |= set(Path(path).parts[:-1])
    return texts, stems


def plan_for_repo(root: Path, base: str, head: str = "HEAD") -> dict:
    changed, diff_text = read_changed(root, base, head)
    code_texts, stems = read_code(root)
    declared, fragments, covers = read_declared(root)
    # Same test as instance-automation-guard.py: the skeleton has the registry at its root.
    skeleton = (root / "instance-registry.json").exists()
    return plan(changed, declared, code_texts, diff_text, stems, fragments, covers, skeleton)


def shorten(diff_text: str, root: Path) -> tuple[str, list[tuple[int, str]]]:
    """Over the limit a reader gets the names of data and texts, not their lines (ASK-3829)."""
    blocks, light = re.split(r"(?m)^(?=diff --git )", diff_text), {}
    for i, block in enumerate(blocks):
        header, (meta, _, body) = block.partition("\n")[0], block.partition("\n@@ ")
        if not header.startswith("diff --git ") or " b/" not in header:
            continue
        path = header.rsplit(" b/", 1)[1]
        moved = re.search(r"(?m)^rename from (.+)$", meta)
        try:
            # Of a deleted page the diff holds the whole text, its script too.
            text = body if "\ndeleted file mode" in meta else (Path(root) / path).read_text("utf-8-sig", "replace")
        except OSError:
            text = None
        # A renamed file has to be light under both names: a rule moved to a text is still shown.
        if is_light(path, text) and (not moved or is_light(moved[1], text)):
            light[i] = (len(re.findall(r"\n[+-]", body)), path)
    if sum(n for n, _ in light.values()) <= PR_MAX_LINES:
        return diff_text, []
    for i, (n, path) in light.items():
        blocks[i] = f"{blocks[i].partition(chr(10))[0]}\n({path}: {n} changed lines, NOT READ: data, text or page look)\n"
    return "".join(blocks), sorted(light.values(), reverse=True)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base")
    ap.add_argument("--opens", nargs="+", metavar="FILE")
    ap.add_argument("--repo-root", default=".")
    ap.add_argument("--shorten", metavar="FILE")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--kind", action="store_true")
    ap.add_argument("--lane", action="store_true")
    ap.add_argument("--pr-door", action="store_true")
    ap.add_argument("--ledger", metavar="FILE")
    ap.add_argument("--pr", metavar="SLUG#N")
    ap.add_argument("--head", metavar="SHA")
    args = ap.parse_args(argv)
    if args.opens:
        opened, said = opens(Path(args.repo_root).resolve(), args.opens)
        print(("opens: " if opened else "does not open: ") + said)
        return 0 if opened else 1
    if args.shorten:
        target = Path(args.shorten)
        with target.open(encoding="utf-8", errors="surrogateescape", newline="") as fh:
            before = fh.read()
        after, named = shorten(before, Path(args.repo_root).resolve())
        if after != before:
            with target.open("w", encoding="utf-8", errors="surrogateescape", newline="") as fh:
                fh.write(after)
        for n, path in named:
            print(f"{n}\t{path}")
        return 0
    if args.base is None:   # an empty base goes on: the door answers "unknown" and records it
        ap.error("--base is required")
    if args.kind or args.lane:
        root = Path(args.repo_root).resolve()
        print(json.dumps(change_kind(root, args.base)) if args.kind else lane(root, args.base))
        return 0
    if args.pr_door:
        root = Path(args.repo_root).resolve()
        verdict = pr_door(root, args.base, args.head or "HEAD")
        if args.ledger and verdict["answer"] != "fits":
            # No duplicate check: the size report counts a head once.
            row = {"ts": datetime.now(timezone.utc).isoformat(), "pr": args.pr or "",
                   "head": args.head or "", "answer": verdict["answer"],
                   "lines": verdict["lines"], "why": verdict["why"]}
            try:
                with open(args.ledger, "a") as fh:
                    fh.write(json.dumps(row) + "\n")
            except OSError as exc:
                print(f"  WARN: could not write the size-door record: {exc}", file=sys.stderr)
        files = ", ".join(f"{p} ({n})" for p, n in (verdict.get("files") or [])[:5])
        print("\t".join(" ".join(str(v).split()) for v in (
            verdict.get("answer", "unknown"), verdict.get("lines", 0),
            verdict.get("why") or "-", files or "-")))
        return 0
    try:
        verdict = plan_for_repo(Path(args.repo_root).resolve(), args.base)
    except (RuntimeError, ValueError, OSError) as exc:
        print(f"change-size: could not read the diff ({exc}). Treat as L: run the full suite.", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(verdict, indent=1))
        return 0
    print(f"change-size: tier {verdict['tier']} ({verdict['changed_files']} files, {verdict['app_lines']} app-code lines)")
    for r in verdict["reasons"]:
        print(f"  because: {r}")
    if verdict["full_suite"]:
        print(f"  tests: the FULL suite ({verdict['declared_tests']} declared)")
    else:
        print(f"  tests: {len(verdict['selected_tests'])} of {verdict['declared_tests']} declared")
        for t in verdict["selected_tests"]:
            print(f"    {t}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
