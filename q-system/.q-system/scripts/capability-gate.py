#!/usr/bin/env python3
"""Capability gate: diff DECLARED capabilities against ACTUAL repo state, both
directions, then run every in-scope test artifact.

Why this exists (scar, 2026-07-23, prd-silent-absence-capability-gate): 38 test
artifacts existed under q-system/.q-system/scripts while CI ran 4 by hardcoded
allowlist — 89.5% never executed anywhere; an 802-line stat-verify engine
sat unwired for months; a skeleton-only test shipped to 24 instances and
crashed in 23. Nothing declared what was supposed to exist, so nothing could
detect what was missing. Silent absences are invisible to exit codes; this
gate makes absence loud in both directions.

Manifest: q-system/.q-system/capability/ (canonical, synced) -- one JSON
          fragment per declaration, assembled by capability_manifest.py.
Overlay:  <repo-root>/capability-manifest.local.json (instance-local, ADD-only).

--diff-base <ref> scopes BOTH halves to the change (ASK-3828). Tests: the set
change-size.py says the diff earns. Structure: the same checks run on <ref> as
exported by `git archive`, and a finding <ref> already has is printed as a note,
never failed. A required PR check that went red for a file the PR did not touch
could not be made green by its author (RCA 2026-11-06 root cause #6). The full,
unscoped structure check runs nightly in gates.yml, whose red files an issue
against the commit that broke it (gates-red-filer.py).

--only <path> runs just that declared test: the nightly filer's bisect probe.

Exit codes: 0 green, 1 red, 3 refused (worktree copy).
"""

import argparse
import datetime
import importlib.util
import io
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import threading
from pathlib import Path

# Same directory, and this script is invoked by path from several
# roots (lefthook, kipi check, CI), so the parent dir is put on the
# path explicitly rather than relying on the caller's cwd.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import capability_manifest  # noqa: E402

SCHEMA_VERSION = 1
ALLOWED_TOP_KEYS = {
    "schema_version", "expected_tests", "required_data",
    "skeleton_only", "declared_inert", "uncovered_known", "scope_exempt",
}
OVERLAY_ALLOWED_KEYS = {"expected_tests", "required_data"}
TEST_PATTERNS = ("test_*.py", "test-*.py", "test-*.sh")
# Both contracted roots: scripts/ recursive, plus top-level .q-system test
# files (finding-9/adversarial: token-guard-adjacent tests may land there).
SCAN_ROOTS = ("q-system/.q-system/scripts", "q-system/.q-system")
DEFAULT_TIMEOUT_S = 60
TIMEOUT_MIN_S, TIMEOUT_MAX_S = 5, 600
# A FAILING TEST'S FAIL LINE IS USUALLY NOT IN ITS LAST 20 LINES (ASK-3797).
# test-dispatch-stale-checkout.sh went red on main's nightly and on PR #619
# three times as "69 passed, 1 failed", and the 20-line tail held only the
# PASS lines of its last section. Nobody could see which assertion failed, so
# the flake sat for days as a guess. A bash test prints `  FAIL: ...`, unittest
# prints `FAIL: test_x`, pytest prints `FAILED path::t`, TAP prints `not ok`.
# Every such line above the tail is kept, capped so a test that fails 5000
# times cannot flood the log.
FAIL_LINE = re.compile(r"^\s*(FAIL|FAILED|not ok)\b")
TAIL_LINES, FAIL_LINES_CAP = 20, 40

# Wiring surfaces for the inert-engine check (F2 class). Textual-reference
# heuristic, declared as such in the PRD: a false "inert" is resolved by a
# declared_inert entry or a real call site — both loud, neither silent.
WIRING_SURFACES = (
    ".claude/settings.json",
    "settings-template.json",
    "validate-separation.py",
    # lefthook is this repo's pre-commit enforcement layer (gitleaks,
    # blocked-paths, instruction-budget, linear-issue-ref). A script wired ONLY
    # there was reported inert, which is backwards: a commit-blocking hook is
    # the strongest wiring a script can have. Added 2026-07-26 when
    # receipts-ledger-check.py, wired in lefthook and nowhere else, was flagged.
    "lefthook.yml",
)
WIRING_SURFACE_GLOBS = (
    "plugins/*/hooks/hooks.json",
    "plugins/*/hooks.json",
    ".github/workflows/*.yml",
    "kipi*",
    "*.sh",
    "q-system/.q-system/scripts/*.sh",
    # A launchd plist template IS wiring, and for a SCHEDULED job it is the only
    # wiring there is. Measured 2026-08-30 (ASK-1178): morning-brief.py and
    # morning-brief-deadman.py were reported inert while both had a committed
    # plist naming them and both were loaded and firing on this Mac. The gate was
    # telling a scheduled job to justify itself as dead code. install-plist.sh
    # renders these into ~/Library/LaunchAgents, so a name appearing here is a
    # job that actually runs.
    "q-system/.q-system/scripts/*.plist",
    "q-system/hooks/*",
    ".claude/**/*.md",
    "plugins/**/*.md",
    "q-system/.q-system/**/*.md",
    "q-system/.q-system/**/*.py",
    "q-system/.q-system/*.py",
    # verify.sh and its siblings live HERE, not under scripts/, and `*.sh` above
    # is a Path.glob pattern that never crosses a directory separator. So the
    # repo's floor -- the script lefthook runs at pre-commit and CI runs at
    # --full -- was not a wiring surface at all. Measured 2026-09-18 (ASK-1795):
    # verify_select.py, called from verify.sh and from nowhere else, was reported
    # inert. A commit-blocking script is the strongest wiring there is, which is
    # the same argument that put lefthook.yml on the list above.
    # Two scars, one line. ASK-1170 first named `q-system/.q-system/verify.sh` in
    # WIRING_SURFACES above, because .github/workflows/verify.yml runs
    # `bash q-system/.q-system/verify.sh --full` on every push and PR #279 went RED
    # on `inert-engine: mcp-denylist-namespace-check.py` while CI was running it.
    # That by-path entry was removed when this glob landed: the glob subsumes it
    # (measured 2026-09-22, --check-only output byte-identical with and without),
    # and two declarations of one fact is the restated-value trap -- they agree
    # until one moves. Only ONE level deep, so a .sh in a subdirectory under
    # .q-system still wires nothing; that boundary is the negative control in
    # test_capability_gate.py.
    "q-system/.q-system/*.sh",
    # The MCP server's source tree is where an agent-facing tool gets wired
    # (wiring-check.md: "any new MCP tool is registered in the server"). Without
    # it reddit_read.py, called only from kipi-mcp's web_read.py, was reported
    # inert on CI (PR #294, 2026-09-02).
    "plugins/*/kipi-mcp/src/**/*.py",
)


def refuse_if_worktree(root):
    """A .claude/worktrees copy is a parallel checkout; gating it double-reports
    and its registry state is not authoritative. Refuse, do not guess."""
    if "/.claude/worktrees/" in str(root.resolve()) + "/":
        print("REFUSED: run the capability gate from the primary checkout, "
              "not a .claude/worktrees copy.", file=sys.stderr)
        sys.exit(3)


def detect_mode(root, errors):
    """skeleton iff instance-registry.json exists at repo root. A present but
    unparseable registry is RED, never silently instance mode (finding-13)."""
    reg = root / "instance-registry.json"
    if not reg.is_file():
        return "instance"
    try:
        json.loads(reg.read_text())
    except (json.JSONDecodeError, OSError) as exc:
        errors.append(f"instance-registry.json present but unreadable: {exc}")
    return "skeleton"


def load_manifest(root, errors):
    """Assemble the manifest from its fragment directory, then validate it.

    The manifest used to be one hand-maintained file with one unsorted
    182-entry `expected_tests` array, so every branch that declared a test
    appended to the same lines and collided with every other branch: it was the
    conflict in 37 of 41 conflicting PRs and the ONLY conflict in 16. It is now
    one file per declaration under q-system/.q-system/capability/; two branches
    adding two declarations write two different filenames and never collide.
    Only the ASSEMBLY moved -- every rule below still reads the same dict, so
    the declared-vs-actual diff is unchanged in both directions.
    """
    data = capability_manifest.load(root, errors)
    if data is None:
        return None
    validate_manifest(data, errors)
    return data


def unsafe_path(p):
    """Manifest/overlay paths are repo-root-relative only. An absolute path or
    a .. escape would let a declaration point OUTSIDE the repo (adversarial
    finding: overlay entry naming /etc/... must be RED, not silently checked)."""
    if not isinstance(p, str) or not p:
        return True
    if p.startswith(("/", "~")) or "\\" in p:
        return True
    return ".." in p.split("/")


def validate_scope_exempt(data, errors):
    """Read `scope_exempt` and return the path prefixes it declares.

    This is the ONLY way a declaration may sit outside SCAN_ROOTS, and it exists
    because the alternative shapes both fail (ASK-972, measured 2026-08-22 on
    this repo): refusing every unscanned path outright is RED on 15 entries the
    day it ships, and widening discovery to the repo root surfaces 123
    undeclared test-pattern files. A gate red on its own population gets
    switched off, and a gate that is off protects nothing.

    So the boundary is not removed, it is made LEGIBLE: every escape is named
    with a reason in one reviewable place, counted in the summary of every run,
    and still subject to the existence check. What it buys is that a NEW escape
    can no longer happen in silence, which is the whole defect.

    What this deliberately does NOT do is close the undeclared-artifact
    direction inside an exempt tree; that population and its design call are
    captured as sp-c3d0f4d3 rather than left as a comment. # spillover-skip
    """
    prefixes = []
    for item in data.get("scope_exempt", []):
        if not isinstance(item, dict) or not item.get("prefix") or not item.get("reason"):
            errors.append(f"scope_exempt entry needs prefix+reason: {item!r}")
            continue
        if unsafe_path(item["prefix"]):
            errors.append(f"unsafe or non-relative prefix in scope_exempt: {item['prefix']!r}")
            continue
        prefixes.append(item["prefix"])
    return prefixes


def declaration_scope_error(path, exempt_prefixes):
    """The message for a declaration that neither scan root covers.

    Named separately so the refusal text is written once and both the canonical
    manifest and the instance overlay refuse with the identical wording.
    """
    if any(path.startswith(pref) for pref in exempt_prefixes):
        return None
    return (f"declared outside the scan roots and not exempt: {path} — "
            f"expected_tests paths live under {SCAN_ROOTS[0]}/ or directly in "
            f"{SCAN_ROOTS[1]}/, because the undeclared-artifact direction of the "
            "diff can only see what those roots discover. Move it, or add a "
            "scope_exempt {prefix, reason} entry saying why this tree is not "
            "scanned.")


def validate_test_entry(entry, seen, errors, exempt_prefixes=()):
    """One validator for canonical AND overlay entries (finding: overlay
    entries were appended after validation and never validated themselves)."""
    p = entry.get("path", "")
    if unsafe_path(p):
        errors.append(f"unsafe or non-relative path in expected_tests: {p!r}")
        return
    if not in_scan_scope(p):
        # ASK-972: this was the silent escape. `in_scan_scope` was consulted only
        # by the diff, which then had nothing to compare an unscanned path
        # against, so such a path skipped the undeclared-artifact direction
        # entirely and nothing said so. Refusing at DECLARATION time is the
        # earliest point the two scopes can be held equal.
        msg = declaration_scope_error(p, exempt_prefixes)
        if msg:
            errors.append(msg)
    if entry.get("runner") not in RUNNERS:
        errors.append(
            f"expected_tests entry needs runner {'|'.join(RUNNERS)}: {p}")
    if p in seen:
        errors.append(f"duplicate expected_tests path: {p}")
    seen.add(p)
    t = entry.get("timeout_s", DEFAULT_TIMEOUT_S)
    if not (isinstance(t, int) and TIMEOUT_MIN_S <= t <= TIMEOUT_MAX_S):
        errors.append(f"timeout_s out of bounds [{TIMEOUT_MIN_S},{TIMEOUT_MAX_S}]: {p}")
    validate_quarantine(entry, errors)
    # ASK-5808: `serial: true` takes a test out of the pool. It is the answer to
    # "fails only when pooled", never a quiet skip, so it must carry its reason.
    if "serial" in entry:
        reason = entry.get("serial_reason")
        if entry["serial"] is not True or not (isinstance(reason, str) and reason.strip()):
            errors.append(f"serial must be true and come with a non-empty serial_reason: {p}")


# A declared test's runner has to be the one that actually EXECUTES it.
#
# ASK-1145, measured 2026-08-29. 13 manifest entries declared `runner: python3`
# on pytest-shaped modules -- bare `def test_` at module level, no `__main__`
# block. `python3 <file>` imports such a module, binds the function names, and
# exits 0 having run nothing. The gate counted 13 tests, reported them green,
# and was structurally blind to the 248 real cases inside them. Three of those
# were FAILING, invisibly, in the fact-propagation leak gate on a public repo.
#
# `pytest` is added as a third runner rather than patching a `__main__` block
# into 13 files, because the 14th file would arrive without one and nothing
# would say so. The detector below is what makes that true: a python3-declared
# module that is pytest-shaped is REFUSED at declaration time, so the mistake
# cannot be made silently again.
RUNNERS = ("python3", "bash", "pytest")

# Module-level `def test_...`. Indented defs are methods on a unittest class,
# which `python3 <file>` still cannot run without a `__main__` block, so they
# count the same way.
_BARE_TEST_DEF = re.compile(r"^\s*def test_\w*\s*\(", re.M)
_HAS_MAIN = re.compile(r"^if __name__\s*==\s*[\"']__main__[\"']\s*:", re.M)


def executes_nothing(entry, full):
    """Refuse a python3-declared test that `python3 <file>` cannot execute.

    The check is deliberately narrow: it fires only on a `.py` file declared
    `python3` that DEFINES test functions and has NO `__main__` entry point.
    A script that does its work at import time (most of the bash-adjacent
    python helpers here) defines no `def test_` and is untouched.

    An unreadable file is not a pass and not a failure here -- the missing-file
    direction is already reported by the manifest diff, so this returns quietly
    rather than adding a second, differently-worded error for one cause.
    """
    if entry.get("runner") != "python3":
        return False
    if not str(full).endswith(".py"):
        return False
    try:
        text = full.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return bool(_BARE_TEST_DEF.search(text)) and not _HAS_MAIN.search(text)


def validate_data_entry(entry, errors):
    """required_data needs a safe path and a well-formed scope: a typo like
    'skeletn' must be RED, not a silently-never-applies contract (finding-3
    of the standard review)."""
    p = entry.get("path", "")
    if unsafe_path(p):
        errors.append(f"unsafe or non-relative path in required_data: {p!r}")
    scope = entry.get("scope", "all")
    ok = scope in ("all", "skeleton") or (
        isinstance(scope, list) and scope and all(isinstance(s, str) for s in scope))
    if not ok:
        errors.append(f"required_data scope must be 'all'|'skeleton'|[instance...]: {scope!r}")


def validate_manifest(data, errors):
    if not isinstance(data, dict):
        errors.append("manifest must be a JSON object")
        return
    sv = data.get("schema_version")
    # exact-int check: JSON `1.0` and `true` both == 1 in Python, so a bare
    # equality test accepted them (codex, sag-manifest-schema-validation)
    if not isinstance(sv, int) or isinstance(sv, bool) or sv != SCHEMA_VERSION:
        errors.append(f"manifest schema_version must be the integer {SCHEMA_VERSION}")
    unknown = set(data) - ALLOWED_TOP_KEYS
    if unknown:
        errors.append(f"manifest unknown top-level keys: {sorted(unknown)}")
    exempt = validate_scope_exempt(data, errors)
    seen = set()
    for entry in data.get("expected_tests", []):
        validate_test_entry(entry, seen, errors, exempt)
    for set_name in ("required_data", "skeleton_only", "declared_inert"):
        items = data.get(set_name, [])
        paths = [i if isinstance(i, str) else (i or {}).get("path", "") for i in items]
        for dup in {p for p in paths if paths.count(p) > 1}:
            errors.append(f"duplicate path in {set_name}: {dup}")
    for entry in data.get("required_data", []):
        validate_data_entry(entry, errors)
    for p in data.get("skeleton_only", []):
        if unsafe_path(p):
            errors.append(f"unsafe or non-relative path in skeleton_only: {p!r}")
    for entry in data.get("declared_inert", []):
        if not entry.get("path") or not entry.get("reason") or not entry.get("spillover_id"):
            errors.append(f"declared_inert entry needs path+reason+spillover_id: {entry}")
        elif unsafe_path(entry["path"]):
            errors.append(f"unsafe or non-relative path in declared_inert: {entry['path']!r}")


def spillover_ledger_path(root):
    """The ONE spillover ledger for this checkout and all of its worktrees.

    Mirrors prd_runner._ledger_root deliberately rather than importing it: this
    gate is synced to every instance by `kipi update` and must run where
    plugins/prd-os is absent. The rule it copies is load-bearing — `*.jsonl` is
    gitignored, so resolving the ledger from a per-worktree root gives every
    worktree a private copy, and a gate reading the wrong copy reports a safety
    it cannot provide (sp-bc42f1d3, 26 private ledgers / 71 invisible findings).
    `--git-common-dir` is shared across the worktree set, so its parent is the
    main checkout no matter which worktree calls us.

    Falls back to `root` when git cannot answer. Degraded, never fatal: the
    caller treats a missing ledger as "not mine to judge".
    """
    ledger_root = Path(root)
    try:
        out = subprocess.run(["git", "rev-parse", "--git-common-dir"],
                             cwd=str(root), capture_output=True, text=True, timeout=10)
        if out.returncode == 0 and out.stdout.strip():
            common = Path(out.stdout.strip())
            if not common.is_absolute():
                common = Path(root) / common
            parent = common.resolve().parent
            # Only trust it if it really looks like a checkout root; a bare
            # repo's parent is an arbitrary directory.
            if (parent / ".git").exists():
                ledger_root = parent
    except (OSError, subprocess.SubprocessError):
        pass
    return ledger_root / ".prd-os" / "spillover.jsonl"


# A row present with status None is not the same as an id with no row at all;
# `status.get(sid)` collapses both to None and would make a real row look absent.
_ABSENT = object()


def check_inert_spillover_live(root, manifest, errors, notes=None, mode="instance"):
    """A declared_inert entry must cite a spillover id that is still a LIVE
    decision (ASK-345).

    `validate_manifest` only checked that `spillover_id` is a non-empty string.
    So the pointer that makes "parked as inert" a tracked wire-or-retire
    decision could aim at a `resolved` ledger row, and the gate stayed GREEN
    about a silencer that now silences nothing but itself. Measured on main
    2026-08-19: memory_outcomes.py, memory_reflect.py and session_recall.py all
    cited sp-cac8540c, status `resolved`. That is the gate's own silent-absence
    class turned inward.

    `resolved` is the ONLY terminal status prd_runner writes (both the fixed and
    the voided paths land there), so it is the only one judged dead. `promoted`
    stays live on purpose: promotion creates a Linear issue that
    `spillover promoted-audit` re-reads, so the decision is still open.

    TWO SKIPS, both fleet-safety and not lenience — `kipi update` runs this gate
    in all 20+ instances:
      * no ledger file -> skip, and SAY SO in notes (see the blindness note).
      * id not in THIS ledger -> skip IN INSTANCE MODE ONLY. An instance WITH
        prd-os has its own ids, so "unknown" means "another ledger's row", not
        "dead pointer"; judging it would turn every declared_inert entry RED
        fleet-wide. In SKELETON mode the ledger is this manifest's own ledger,
        so an unknown id is a typo'd or fabricated pointer and goes RED. All 19
        real ids resolve in the skeleton ledger today (measured 2026-08-19), so
        the strict half reds nothing that exists (PR #224 review, minor).

    WHERE THIS IS BLIND, AND WHY THE SKIP IS LOUD (PR #224 review, major):
    `.gitignore:43` excludes `*.jsonl` and un-ignores only `receipts.jsonl`, so
    `.prd-os/spillover.jsonl` is never committed. Every `actions/checkout` in
    `.github/workflows/validate.yml` therefore takes the no-ledger branch, and CI
    CANNOT catch a dead pointer — do not count that step as coverage. Liveness is
    enforced wherever a ledger is readable: the founder's skeleton checkout via
    `kipi check`, any worktree of it (git-common-dir), and any instance carrying
    prd-os. The skip appends a note rather than returning quietly, because a
    silent GREEN reads as "checked, clean" when it means "not checked" — the same
    silent-absence class this whole gate exists to make loud.
    """
    path = spillover_ledger_path(root)
    if not path.is_file():
        if notes is not None:
            notes.append(
                f"inert-spillover-liveness: SKIPPED, no ledger at {path}. "
                f"{len(manifest.get('declared_inert', []))} declared_inert pointer(s) "
                "were NOT checked for a closed decision. Expected in CI (*.jsonl is "
                "gitignored) and in instances without prd-os; this run proves nothing "
                "about pointer liveness.")
        return
    status = {}
    try:
        text = path.read_text(errors="ignore")
    except OSError as exc:
        errors.append(f"spillover ledger unreadable at {path}: {exc}")
        return
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue  # append-only log; one corrupt line must not blind the rest
        if isinstance(rec, dict) and rec.get("id"):
            status[rec["id"]] = rec.get("status")  # last row wins
    for entry in manifest.get("declared_inert", []):
        sid = entry.get("spillover_id")
        if not sid:
            continue  # validate_manifest already owns the empty-string error
        st = status.get(sid, _ABSENT)
        if st == "resolved":
            errors.append(
                f"declared_inert {entry.get('path')} cites {sid}, which is RESOLVED "
                "in the spillover ledger: the wire-or-retire decision it points at "
                "is closed, so nothing tracks this script any more. Repoint it at an "
                "open item or decide the script.")
        elif st is _ABSENT and mode == "skeleton":
            errors.append(
                f"declared_inert {entry.get('path')} cites {sid}, which matches NO "
                f"row in {path}. In the skeleton that ledger IS this manifest's "
                "ledger, so an id it has never heard of is a typo or a fabricated "
                "pointer, and a pointer nothing can resolve tracks nothing. (An "
                "INSTANCE skips this: its ledger legitimately holds other ids.)")


def validate_quarantine(entry, errors):
    q = entry.get("quarantine")
    if q is None:
        return
    for key in ("reason", "spillover_id", "expires"):
        if not q.get(key):
            errors.append(f"quarantine for {entry.get('path')} missing {key}")
            return
    try:
        expires = datetime.date.fromisoformat(q["expires"])
    except ValueError:
        errors.append(f"quarantine expires not ISO date: {entry.get('path')}")
        return
    if expires < datetime.date.today():
        errors.append(f"quarantine EXPIRED {q['expires']}: {entry.get('path')} "
                      f"({q['reason']}, {q['spillover_id']})")


def load_overlay(root, manifest, errors):
    """Instance-local ADD-only overlay. It may only add expected_tests and
    required_data; colliding with or reclassifying a canonical entry is RED
    (finding-5: the overlay must not be a bypass surface)."""
    path = root / "capability-manifest.local.json"
    if not path.is_file():
        return
    try:
        data = json.loads(path.read_text())
    except json.JSONDecodeError as exc:
        errors.append(f"overlay malformed JSON: {exc}")
        return
    unknown = set(data) - OVERLAY_ALLOWED_KEYS
    if unknown:
        errors.append(f"overlay may only ADD {sorted(OVERLAY_ALLOWED_KEYS)}; found: {sorted(unknown)}")
    canonical = {e.get("path") for e in manifest.get("expected_tests", [])}
    # The overlay reads the CANONICAL exemptions and cannot declare its own:
    # `scope_exempt` is absent from OVERLAY_ALLOWED_KEYS on purpose. An overlay
    # that could mint its own exemption would be a per-instance hatch out of the
    # scan roots, which is the bypass surface load_overlay exists to refuse.
    exempt = [i["prefix"] for i in manifest.get("scope_exempt", [])
              if isinstance(i, dict) and i.get("prefix")]
    seen = set(canonical)
    for entry in data.get("expected_tests", []):
        if entry.get("path") in canonical:
            errors.append(f"overlay collides with canonical entry: {entry.get('path')}")
        elif entry.get("quarantine"):
            errors.append(f"overlay may not quarantine: {entry.get('path')}")
        else:
            validate_test_entry(entry, seen, errors, exempt)
            manifest.setdefault("expected_tests", []).append(entry)
    canonical_data = {e.get("path") for e in manifest.get("required_data", [])}
    for entry in data.get("required_data", []):
        # a same-path overlay entry could NARROW a canonical scope (e.g.
        # canonical scope "all" shadowed by scope [nobody]) — add-only means
        # new paths only (codex, sag-overlay-add-only)
        if entry.get("path") in canonical_data:
            errors.append(f"overlay collides with canonical required_data: {entry.get('path')}")
            continue
        validate_data_entry(entry, errors)
        manifest.setdefault("required_data", []).append(entry)


def discover_tests(root):
    found = set()
    scripts_root = root / SCAN_ROOTS[0]
    for pattern in TEST_PATTERNS:
        for p in scripts_root.rglob(pattern):
            if p.is_file():
                found.add(str(p.relative_to(root)))
        # top-level .q-system: non-recursive, or scripts/ would double-scan
        for p in (root / SCAN_ROOTS[1]).glob(pattern):
            if p.is_file():
                found.add(str(p.relative_to(root)))
    return found


def in_scan_scope(path):
    if path.startswith(SCAN_ROOTS[0] + "/"):
        return True
    return path.startswith(SCAN_ROOTS[1] + "/") and "/" not in path[len(SCAN_ROOTS[1]) + 1:]


def diff_declared_vs_actual(root, manifest, errors, mode="skeleton"):
    """The two-direction diff. One direction alone would miss F3 (an artifact
    that appears without a declaration) or mask a vanished test."""
    declared = {e["path"] for e in manifest.get("expected_tests", []) if e.get("path")}
    discovered = discover_tests(root)
    in_scope_declared = {p for p in declared if in_scan_scope(p)}
    for missing in sorted(in_scope_declared - discovered):
        errors.append(f"declared-but-missing: {missing}")
    for extra in sorted(discovered - declared):
        # Name the exact file to create. The old message said "add to
        # expected_tests" and every author then appended to the same array,
        # which is what made this manifest the conflict in 37 of 41
        # conflicting PRs. A declaration is one file now, so the refusal hands
        # over its path rather than a section name.
        frag = capability_manifest.fragment_name("expected_tests", {"path": extra})
        errors.append(
            f"present-but-undeclared: {extra} — declare it by creating "
            f"{capability_manifest.FRAGMENT_DIR}/expected_tests/{frag} "
            'containing {"path": "%s", "runner": "python3"|"bash"}' % extra)
    skeleton_only = set(manifest.get("skeleton_only", []))
    for outside in sorted(declared - in_scope_declared):
        if mode == "instance" and outside in skeleton_only:
            # A skeleton-only test is ABSENT from every instance by design;
            # only run_tests consulted skeleton_only, so this check turned the
            # whole fleet RED for a file that must not exist there (codex,
            # PR #216). In skeleton mode the check still bites: the skeleton
            # is where the file must exist.
            continue
        if not (root / outside).is_file():
            errors.append(f"declared-but-missing (outside scan root): {outside}")


def instance_name(root):
    return root.resolve().name


def check_required_data(root, manifest, mode, errors):
    for entry in manifest.get("required_data", []):
        scope = entry.get("scope", "all")
        applies = (
            scope == "all"
            or (scope == "skeleton" and mode == "skeleton")
            or (isinstance(scope, list) and instance_name(root) in scope)
        )
        if applies and not (root / entry.get("path", "")).is_file():
            errors.append(f"required-data-missing: {entry.get('path')} (scope={scope})")


class ContainedResult:
    """What run_contained observed. `timed_out` is the deadline verdict; stdout /
    stderr are always populated, partial on a timeout."""

    def __init__(self, returncode, stdout, stderr, timed_out):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr
        self.timed_out = timed_out


def run_contained(cmd, cwd, env, timeout):
    """Run a test artifact so that NOTHING it spawns can outlive it or hold the
    gate past `timeout`.

    Two failures this closes (ASK-190):

    1. `subprocess.run(capture_output=True, timeout=...)` waits on pipe EOF, not
       on child exit. A test that backgrounds a child which inherits stdout keeps
       that pipe's write end open, so the gate blocks after the test is already
       gone -- reporting a PASSING test as RED with no way to tell the two apart.
    2. On timeout `run()` kills only the direct child. Grandchildren survive as
       orphans, and the next thing that reads the same pipe inherits the hang.

    `start_new_session=True` puts the child in its own process group, so the
    group signal below reaches the whole subtree. The group id is the child's
    own pid -- never this process's group -- so cleanup can never reach the gate
    itself. (A cleanup that re-raised at its own pid killed its caller once; that
    is the shape being avoided here.)
    """
    proc = subprocess.Popen(
        cmd, cwd=cwd, env=env, text=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        start_new_session=True,
    )
    # Read the pgid NOW. `start_new_session=True` makes it equal to proc.pid, but
    # once the child is reaped its pid is gone and getpgid() would raise -- so
    # looking it up during cleanup would silently skip the very orphan we are
    # here to kill.
    pgid = proc.pid

    # Drain concurrently rather than reading after the wait: a test that writes
    # more than one pipe buffer (64K) would block on write, never exit, and be
    # reported as a timeout it did not earn.
    chunks = {"out": [], "err": []}

    def drain(stream, key):
        try:
            for line in iter(stream.readline, ""):
                chunks[key].append(line)
        except (ValueError, OSError):
            pass  # closed under us by the reap; whatever we already read stands
        finally:
            try:
                stream.close()
            except (ValueError, OSError):
                pass

    readers = [
        threading.Thread(target=drain, args=(proc.stdout, "out"), daemon=True),
        threading.Thread(target=drain, args=(proc.stderr, "err"), daemon=True),
    ]
    for t in readers:
        t.start()

    # The deadline is on the CHILD'S EXIT, not on pipe EOF. That is the entire
    # fix: a leaked grandchild holding the write end can no longer make a test
    # that already exited 0 look like a hang.
    timed_out = False
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True

    # Unconditional, not timeout-only: a test that exits cleanly while leaking a
    # child is the common case here, and that orphan both holds this pipe and
    # outlives the run into whatever reads next.
    reap_group(proc, pgid)
    for t in readers:
        t.join(timeout=5)

    return ContainedResult(
        None if timed_out else proc.returncode,
        "".join(chunks["out"]), "".join(chunks["err"]), timed_out,
    )


def reap_group(proc, pgid):
    """SIGKILL the child's whole process group, then the child, then reap it.

    TERM-then-KILL is not worth the extra deadline: by the time this runs the
    process either finished or is over budget, and a test that ignores TERM
    would spend the grace period twice.
    """
    # The one line that keeps cleanup off the parent. `pgid` is a child pid, so
    # this should never match -- but a cleanup that signalled its own group once
    # killed the harness that called it, and a cheap identity check is worth
    # more than the assumption that it cannot happen.
    if pgid and pgid != os.getpgid(0):
        try:
            os.killpg(pgid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            pass  # already gone, or the child never got its own session
    try:
        proc.kill()
    except (ProcessLookupError, OSError):
        pass
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass


def select_for_diff(root, base, notes):
    """The set of declared test paths a diff against <base> earns, or None for
    "run everything" (ASK-1749).

    NONE IS THE ONLY SAFE FAILURE. Measured 2026-09-19 on CI run 35478270323: this
    gate's test step took 17m41s of a 19m36s job, on every push of every PR,
    because it always ran every declared artifact. change-size.py decides what a
    diff earns; this function only ever turns its answer into FEWER tests when the
    verdict says, by name, that it is safe. A missing classifier, a base ref git
    cannot resolve, a crash, a verdict with no `selected_tests` list: every one of
    them returns None and the full suite runs. The note says which, so a full run
    is never mistaken for a decision.

    validate.yml passes --diff-base on pushes to main too (2026-09-30), so the
    only caller that runs the full suite is the nightly gates.yml, which passes
    none. The note below once said that workflow was disabled (2026-09-30). It
    is not: `gh workflow list` shows it active and it ran nightly through
    2026-11-06 (measured for ASK-3828), so a selection that was too narrow is
    caught there, within a day, and filed against the commit that caused it.
    """
    try:
        path = Path(__file__).resolve().parent / "change-size.py"
        spec = importlib.util.spec_from_file_location("kipi_change_size", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        verdict = mod.plan_for_repo(root, base)
        selected = verdict["selected_tests"]
        if verdict["full_suite"] or not isinstance(selected, list):
            notes.append(f"change-size vs {base}: tier {verdict['tier']}, FULL suite -- "
                         + "; ".join(verdict["reasons"][:3]))
            return None
        # AN EMPTY SELECTION IS NOT A DECISION (claude review of PR #377, nit 3).
        # `select_for_diff` used to hand `set()` back, `run_tests` then skipped every
        # artifact and the gate exited 0 having executed nothing -- green, with zero
        # evidence behind it. No producer emits an empty list today, because the
        # scanner floor guarantees at least 72, which is exactly why this would be
        # invisible if it ever happened. ASK-1918 shrinks that floor on purpose as
        # declarations accumulate, so "cannot happen" has an expiry date on it.
        # None means the full suite, the same answer every other unvouchable case
        # gets here.
        if not selected:
            notes.append(f"change-size vs {base}: tier {verdict['tier']}, selected ZERO of "
                         f"{verdict['declared_tests']} declared tests -- a selection that "
                         "runs nothing is not a verdict this gate will report green on, "
                         "so the FULL suite runs")
            return None
    except Exception as exc:  # noqa: BLE001 -- any failure here must mean "run everything"
        notes.append(f"change-size vs {base}: could not classify ({type(exc).__name__}: "
                     f"{str(exc)[:160]}), so the FULL suite runs")
        return None
    notes.append(f"change-size vs {base}: tier {verdict['tier']}, {verdict['app_lines']} app-code "
                 f"lines -- running {len(selected)} of {verdict['declared_tests']} declared tests; "
                 "the full suite runs only in the nightly gates workflow")
    return set(selected)


def failure_tail(text):
    """The last TAIL_LINES lines, preceded by every FAIL line printed above them.
    See FAIL_LINE for why the tail alone hid a red test's cause."""
    lines = text.splitlines()
    tail = lines[-TAIL_LINES:]
    early = [ln for ln in lines[:-TAIL_LINES] if FAIL_LINE.match(ln)]
    if not early:
        return "\n".join(tail)
    if len(early) > FAIL_LINES_CAP:
        early = early[:FAIL_LINES_CAP] + [
            f"... {len(early) - FAIL_LINES_CAP} more FAIL lines not shown"]
    return "\n".join(["FAIL lines above the tail:", *early,
                      f"last {TAIL_LINES} lines:", *tail])


CAPGATE_WORKERS_ENV = "KIPI_CAPGATE_WORKERS"
DEFAULT_CAPGATE_WORKERS = 4
# A typo like 4000 would launch that many test subprocesses at once and the first
# failed Popen would exit 1, which is this gate's own RED code (PR #900 review,
# minor 2). Clamped with a note, never silently.
MAX_CAPGATE_WORKERS = 16


def capgate_workers():
    """(pool size, note-or-None). 1 means serial. A bad value falls back to the
    default WITH a note: a typo in CI must not silently turn into a 40 minute
    serial run, and must not crash the gate either."""
    raw = os.environ.get(CAPGATE_WORKERS_ENV)
    if raw is None or raw.strip() == "":
        return DEFAULT_CAPGATE_WORKERS, None
    try:
        n = int(raw)
        if n < 1:
            raise ValueError(raw)
        if n > MAX_CAPGATE_WORKERS:
            return MAX_CAPGATE_WORKERS, (
                f"{CAPGATE_WORKERS_ENV}={raw!r} is above the cap, "
                f"using {MAX_CAPGATE_WORKERS}")
        return n, None
    except ValueError:
        return DEFAULT_CAPGATE_WORKERS, (
            f"{CAPGATE_WORKERS_ENV}={raw!r} is not a positive integer, "
            f"using {DEFAULT_CAPGATE_WORKERS}")


def run_jobs(jobs, root, env, workers, envs=None):
    """Run (path, cmd, timeout, serial) jobs; return results in JOB order.

    run_contained is untouched: it already drains its own pipes on threads and
    owns its process group, so one call per worker is safe. A `serial: true`
    entry runs alone, after the pool has drained, for a test that cannot share
    the machine. workers == 1 takes the plain loop, so "1 means serial" is the
    old code path and not a pool of one. `envs` = {job index: env} for a job
    that runs with the read-set recorder on (ASK-6651); the rest get `env`.
    """
    results = [None] * len(jobs)

    def one(i):
        _path, cmd, timeout, _serial = jobs[i]
        return run_contained(cmd, root, (envs or {}).get(i, env), timeout)

    pooled = [i for i, j in enumerate(jobs) if not j[3]]
    alone = [i for i, j in enumerate(jobs) if j[3]]
    if workers <= 1 or len(pooled) <= 1:
        for i in pooled:
            results[i] = one(i)
    else:
        from concurrent.futures import ThreadPoolExecutor
        # Ctrl-C waits for in-flight tests (bounded by each timeout_s) on purpose
        # (PR #900 review, minor 3, rejected): shutdown(wait=False) would leave
        # their process groups running with nobody to reap them, which is the
        # orphan leak run_contained exists to prevent. CI cancel kills the runner.
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for i, r in zip(pooled, pool.map(one, pooled)):
                results[i] = r
    for i in alone:
        results[i] = one(i)
    return results


READSET_STALE = "readset-stale:"


def load_readsets():
    """readset_map.py (ASK-6651), or None. None records nothing and checks
    nothing; change-size.py then cannot load the map either, so no scanner is
    off the floor and there is nothing to check."""
    try:
        spec = importlib.util.spec_from_file_location(
            "kipi_readset_map", Path(__file__).resolve().parent / "readset_map.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    except Exception:  # noqa: BLE001
        return None


def run_tests(root, manifest, mode, errors, notes, only=None, record_into=None):
    """`record_into`: a dict, passed only by `readset_map.py refresh` (the map's
    one writer). Every selected Python test then runs with the recorder on and
    its new entry lands in the dict; nothing is compared."""
    skeleton_only = set(manifest.get("skeleton_only", []))
    # KIPI_TEST=1: the shell suites' "under a test" signal (pytest sets its own).
    # attempts-ledger.py refuses a live-ledger write while it is set (ASK-4052).
    env = dict(os.environ, QROOT=str(root / "q-system"), KIPI_TEST="1")
    # THE READ-SET FRESHNESS CHECK (ASK-6651). change-size.py takes a scanner off
    # the always-run floor when its entry in the read-set map says this PR cannot
    # reach what it reads. That is only safe while the entry is true, so every
    # test that HAS an entry and is selected runs with the recorder on, and a
    # read its entry does not hold turns this gate RED with the refresh command.
    # Why that is enough, and the growth hole it closes: readset_map.py's
    # docstring. Skeleton only: change-size applies the map only there, and an
    # instance's tests read the instance's own files. Never nested: a test that
    # runs this gate inside a recorded run is already recorded by the outer one.
    rs = None
    readmap = {}
    if (mode == "skeleton" or record_into is not None) and not os.environ.get("KIPI_READSET_DIR"):
        rs = load_readsets()
        if rs is not None and record_into is None:
            readmap = rs.load(root)
    rec_root = Path(tempfile.mkdtemp(prefix="kipi-readset-")) if rs is not None else None
    envs, recorded, stale = {}, {}, {}
    ran = quarantined = skipped = not_selected = 0
    # PLAN FIRST, RUN SECOND (ASK-5808). Measured 2026-11-27: this loop was 2,562 s
    # of a 25 to 43 min `Skeleton Validation`, 266 tests one subprocess at a time
    # on a 4-core runner. The plan pass keeps every decision that reads the
    # manifest (select, quarantine, zero-execution) in manifest order and records
    # each as a slot; only the subprocess runs go to the pool. Results are folded
    # back into errors/notes from THIS thread in slot order, so the output is the
    # serial output apart from timing. Workers never touch errors/notes/ran.
    slots = []   # ("note"|"error", text) or ("job", index into jobs)
    jobs = []    # (path, cmd, timeout, serial)
    for entry in manifest.get("expected_tests", []):
        path = entry.get("path", "")
        if only is not None and path not in only:
            not_selected += 1
            continue
        if mode == "instance" and path in skeleton_only:
            skipped += 1
            continue
        q = entry.get("quarantine")
        if q:
            quarantined += 1
            slots.append(("note", f"QUARANTINED (until {q['expires']}, {q['spillover_id']}): "
                                  f"{path} — {q['reason']}"))
            continue
        full = root / path
        if not full.is_file():
            continue  # already reported by the diff
        if executes_nothing(entry, full):
            slots.append(("error",
                f"zero-execution test: {path} defines test functions but has "
                f"no __main__ block, so `python3 {path}` binds them and exits "
                f"0 without running one. Declare runner pytest, or add a "
                f"__main__ entry point (ASK-1145)."))
            continue
        runner = entry["runner"]
        if runner == "pytest":
            # `-p no:cacheprovider` so a gate run leaves no .pytest_cache in the
            # tree it just measured; `-q` keeps the failure tail readable inside
            # the 20-line cap below.
            cmd = ["python3", "-m", "pytest", str(full), "-q", "-p", "no:cacheprovider"]
        elif runner == "python3":
            cmd = ["python3", str(full)]
        else:
            cmd = ["bash", str(full)]
        timeout = entry.get("timeout_s", DEFAULT_TIMEOUT_S)
        if rs is not None and (record_into is not None or path in readmap):
            if runner == "bash":
                # The recorder lives in Python; a bash runner reads unseen. An
                # entry claiming otherwise did not come from the one writer.
                bash_entry = readmap.get(path)
                if isinstance(bash_entry, dict) and not bash_entry.get("opaque", True):
                    stale[path] = ["a bash-runner test cannot be recorded, so its "
                                   "entry must be opaque or absent"]
            elif record_into is None and (not isinstance(readmap[path], dict)
                                          or readmap[path].get("opaque")
                                          or readmap[path].get("py") != rs.PY_TAG):
                # An entry recorded under another Python is not comparable
                # (readset_map.PY_TAG), so it is skipped the same way.
                # An opaque entry cannot be stale and never takes its test off
                # the floor, so recording it buys nothing, whether or not its
                # test file moved: only refresh (record_into) rewrites it. It
                # cost 1.5x to 4.5x per test, cold pyc cache included (PR #1062
                # review rounds 1 and 3).
                pass
            else:
                envs[len(jobs)] = rs.recorder_env(env, root, path, rec_root / str(len(jobs)))
        slots.append(("job", len(jobs)))
        jobs.append((path, cmd, timeout, entry.get("serial") is True))

    workers, workers_note = capgate_workers()
    if workers_note:
        notes.append(workers_note)
    results = run_jobs(jobs, root, env, workers, envs)
    for i, (path, _cmd, _timeout, _serial) in enumerate(jobs):
        r = results[i]
        # A failed or timed-out run read a partial set. It is red already;
        # comparing it would only add noise to the finding that matters.
        if i not in envs or r.timed_out or r.returncode != 0:
            continue
        rec = rs.read_logs(rec_root / str(i), path)
        blob_now = rs.blob_of_path(root, path)
        if record_into is not None:
            record_into[path] = rs.entry_from(rec, path, blob_now, root)
            continue
        why = rs.stale(readmap.get(path), rec, path, blob_now, root)
        if why:
            stale[path] = why
    if rec_root is not None:
        shutil.rmtree(rec_root, ignore_errors=True)
    if readmap:
        notes.append(f"read sets: {len(envs)} test(s) ran with the recorder, "
                     f"{len(stale)} entr{'y' if len(stale) == 1 else 'ies'} stale")
    # ONE FINDING PER TEST, each with its own command, so demote_inherited_stale
    # can demote one that main already has and keep one this change made.
    for p, w in sorted(stale.items()):
        errors.append(
            f"{READSET_STALE} {p}: it read something its read-set entry does not hold, so "
            "change-size could take it off the floor on a PR that changes that. Refresh "
            f"the entry and commit the map: {rs.refresh_command([p])}\n" + "\n".join(w))

    for kind, val in slots:
        if kind == "note":
            notes.append(val)
        elif kind == "error":
            errors.append(val)
        else:
            path, _cmd, timeout, _serial = jobs[val]
            r = results[val]
            if r.timed_out:
                # the partial output often names the hang (a prompt, a URL being
                # polled) — discarding it made timeouts undiagnosable (codex,
                # sag-runner-contract)
                tail = failure_tail(r.stdout + r.stderr)
                errors.append(f"test-timeout ({timeout}s): {path}" + (f"\n{tail}" if tail else ""))
                continue
            ran += 1
            if r.returncode != 0:
                tail = failure_tail(r.stdout + r.stderr)
                errors.append(f"test-failed rc={r.returncode}: {path}\n{tail}")
    notes.append(f"tests: ran={ran} quarantined={quarantined} "
                 f"skipped-skeleton-only={skipped}"
                 + (f" not-selected-for-this-diff={not_selected}" if only is not None else ""))
    # ZERO EXECUTED IS NEVER GREEN (claude review of PR #377, nit 3). The selection
    # guard in select_for_diff stops the empty-list case one layer up; this is the
    # backstop for every other road to nothing -- a manifest whose entries all vanished
    # from disk, a selection naming only paths this mode skips, a future caller passing
    # a set the manifest does not contain. Quarantined and skeleton-only files are
    # ACCOUNTED FOR, so they are not silence: a run that skipped everything on purpose
    # says so in the note above and is allowed. A run that ran nothing and cannot say
    # why is a gate reporting on evidence it never collected.
    if ran == 0 and quarantined == 0 and skipped == 0:
        errors.append(
            "zero tests executed: this gate ran no test artifact at all and would "
            "otherwise have exited 0. Nothing was quarantined and nothing was skipped, "
            "so there is no account of where the suite went. Check the manifest and the "
            "selection (ASK-1921).")


def gather_wiring_text(root, exclude_names):
    """Test artifacts are NOT wiring surfaces: an engine referenced only by its
    own test suite is exactly the F2 trap ("its own suite passes, so the code
    is fine and inert" — the stat-verify scar, 2026-07-23). Worktree copies are
    parallel checkouts, not wiring. Candidate engines are excluded here and
    only earn surface status through the wired-closure pass below."""
    chunks = []
    for rel in WIRING_SURFACES:
        p = root / rel
        if p.is_file():
            chunks.append(p.read_text(errors="ignore"))
    for pattern in WIRING_SURFACE_GLOBS:
        for p in root.glob(pattern):
            if not p.is_file():
                continue
            if "/.claude/worktrees/" in str(p) + "/":
                continue
            # test/tests DIRECTORIES too, not just test-prefixed basenames: a
            # fixture or helper under test/ referencing an engine is still the
            # its-own-suite trap (codex, sag-wiring-detector-contract)
            if any(part in ("test", "tests") for part in p.parts):
                continue
            if p.name.startswith(("test_", "test-")) or p.name in exclude_names:
                continue
            chunks.append(p.read_text(errors="ignore"))
    return "\n".join(chunks)


def references_engine(name, surface):
    """True when `surface` references this engine by FILENAME or by Python import.

    Scar (ASK-517): the matcher was `p.name in surface`, i.e. the filename WITH
    its .py extension, while a Python import names the module by its STEM. So
    q-system/.q-system/scripts/loops_path.py -- imported by
    q-system/hooks/session-start.py, which is wired in both .claude/settings.json
    and settings-template.json -- was reported as a dead engine. That reddened
    origin/main and blocked every merge in the repo until this fix. An engine
    wired by `import` was structurally invisible to the one check built to find
    dead engines.

    The import form is matched EXPLICITLY, never by bare stem. A bare stem would
    make a script called utils.py read as wired anywhere the word "utils"
    appears, which turns the check off without anyone noticing -- trading a
    false positive for a silent false negative, in the check whose whole job is
    catching things nobody noticed.
    """
    if name in surface:
        return True
    if not name.endswith(".py"):
        return False
    stem = re.escape(name[:-3])
    return re.search(r"\bimport\s+%s\b|\bfrom\s+%s\s+import\b" % (stem, stem),
                     surface) is not None


# A file the TEST RUNNER loads by name, with no import and no call site anywhere
# by design. The textual-reference model this whole check rests on structurally
# cannot express "the runner picks this up by convention", so such a file can
# only ever be a false positive here -- and the only way to silence it with a
# reference would be to write a fake one.
RUNNER_LOADED_NAMES = frozenset({"conftest.py"})

# The `__main__` guard as SYNTAX: start of a line, not anywhere in the bytes.
_MAIN_GUARD_RE = re.compile(r"^\s*if\s+__name__\s*==\s*['\"]__main__['\"]\s*:",
                            re.MULTILINE)


def is_runnable_engine(path, text):
    """True when this file RUNS, as opposed to being read or imported.

    Scar (sp-7773af84's neighbour, measured 2026-08-14; main had been red on it
    since 2026-08-10). The test used to be:

        os.access(p, os.X_OK) or "__main__" in text

    a bare substring over the whole file. `conftest.py` has no exec bit and no
    guard -- the only `__main__` in it is one line of PROSE inside its module
    docstring, advising future authors to guard their exits under
    `if __name__ == "__main__":`. That sentence alone promoted it to a candidate,
    and because pytest loads conftest by NAME it could never then prove itself
    wired, so the gate reported it inert on every run forever.

    Two separate defects, so both are closed: a substring cannot tell code from a
    comment ABOUT code, hence the guard is now matched as syntax at the start of
    a line; and a runner-loaded file is not an engine at all, hence
    RUNNER_LOADED_NAMES. Fixing only the first would have hidden the second by
    accident, because THIS conftest happens to lack an exec bit -- one that
    carried the exec bit would still be flagged wrongly.

    Deliberately NOT widened past that. The check keeps its own scar in view: it
    exists because two dead engines citing each other stayed invisible for
    months, so anything that makes it blind is a bigger cost than a false
    positive, which is loud and resolved by a declared_inert entry.
    """
    if path.name in RUNNER_LOADED_NAMES:
        return False
    return os.access(path, os.X_OK) or _MAIN_GUARD_RE.search(text) is not None


def check_inert_engines(root, manifest, errors, notes):
    """F2 class: a runnable .py with zero textual references across the wiring
    surfaces and no declared_inert entry is a silently-dead engine.

    Wired-closure: an unwired engine cannot wire its sibling (two dead engines
    citing each other stayed invisible for months). Start from non-candidate
    surfaces; a candidate that proves wired joins the surface set; repeat to
    fixed point so hook -> script A -> script B chains still count."""
    declared = {e["path"]: e for e in manifest.get("declared_inert", [])}
    base = root / "q-system/.q-system"
    # plugins/ carries the runnable scripts this fleet actually ships, and the
    # candidate scan never looked there -- a dead script under plugins/ was
    # invisible to the one check built to see dead scripts. Widened 2026-08-05
    # after an adversarial sweep whose every finding lived in that tree.
    #
    # REPORT-ONLY for now, on purpose. The change cannot be validated from a
    # .claude/worktrees copy: calling this function directly against a worktree
    # reports 28 inert errors with the UNMODIFIED gate, on a repo whose gate is
    # meant to be green, so surface gathering is unreliable there. Shipping it
    # BLOCKING on an unvalidatable measurement could red 27 plugin scripts
    # across 22 governed instances. Notes carry the signal at zero blast
    # radius; promoting to `errors` is a one-line change once a real run in the
    # primary checkout confirms the delta is zero (sp-1cb1a348).
    plugin_candidates = set()
    for p in (list(root.glob("plugins/*/scripts/**/*.py"))
              + list(root.glob("plugins/*/hooks/*.py"))
              + list(root.glob("plugins/*/skills/*/scripts/*.py"))):
        if p.is_file() and not p.name.startswith(("test_", "test-")) \
                and not any(part in ("test", "tests") for part in p.parts):
            if is_runnable_engine(p, p.read_text(errors="ignore")):
                plugin_candidates.add(p)
    candidates = set()
    for p in list(base.glob("*.py")) + list((base / "scripts").rglob("*.py")):
        if not p.is_file() or p.name.startswith(("test_", "test-")):
            continue
        if any(part in ("test", "tests") for part in p.parts):
            continue
        # runnable contract: exec bit or a __main__ guard; a pure library
        # module with neither is not an "engine" (standard-review minor).
        # One authority for that question -- see is_runnable_engine.
        if is_runnable_engine(p, p.read_text(errors="ignore")):
            candidates.add(p)
    # Plugin closure FIRST: a plugin engine that proves wired (a skill script its
    # SKILL.md names, a hook its hooks.json names) is real wiring for the skeleton
    # engines it calls, so its text joins the skeleton surface. An UNWIRED plugin
    # engine still wires nothing (the closure principle is unchanged). Before this
    # ordering lessons_recall.py, imported only by the improve skill's
    # improve_ground.py, was reported inert on CI (PR #294, 2026-09-02).
    plugin_surface = gather_wiring_text(root, {p.name for p in plugin_candidates})
    p_wired, changed = set(), True
    while changed:
        changed = False
        for p in sorted(plugin_candidates - p_wired):
            if references_engine(p.name, plugin_surface):
                p_wired.add(p)
                plugin_surface += "\n" + p.read_text(errors="ignore")
                changed = True
    surface = gather_wiring_text(root, {p.name for p in candidates})
    for p in sorted(p_wired):
        surface += "\n" + p.read_text(errors="ignore")
    wired = set()
    changed = True
    while changed:
        changed = False
        for p in sorted(candidates - wired):
            if references_engine(p.name, surface):
                wired.add(p)
                surface += "\n" + p.read_text(errors="ignore")
                changed = True
    for p in sorted(candidates - wired):
        rel = str(p.relative_to(root))
        if rel in declared:
            notes.append(f"DECLARED-INERT ({declared[rel]['spillover_id']}): {rel} "
                         f"— {declared[rel]['reason']}")
            continue
        errors.append(f"inert-engine: {rel} has no reference on any wiring surface "
                      "and no declared_inert entry")

    # Same walk over plugins/, reported not enforced (see the note above).
    for p in sorted(plugin_candidates - p_wired):
        rel = str(p.relative_to(root))
        if rel in declared:
            continue
        notes.append(f"INERT-ENGINE (report-only, plugins/): {rel} has no "
                     "reference on any wiring surface")


def run_inert_engines(root, manifest, errors, notes, mode):
    """The ONE place the skeleton-vs-instance decision for F2 is made.

    Inert-engine detection is a SKELETON-mode check. An instance's synced
    scripts are wired by skeleton-root surfaces (validate.yml,
    validate-separation.py, the kipi CLI) that do not exist inside the instance
    repo, so re-judging with that subset flagged 3 false inerts in all 22
    instances on first propagation (ASK-340, sp-62b744b5, 2026-07-23). A gate
    that is RED in every instance for a reason no instance can fix trains people
    to ignore the one signal that says a propagation went wrong.

    The skip is STATED, never silent: a silent skip and a pass print the same
    thing, which is the defect class of ASK-327.

    Why a chokepoint rather than the `if` at each caller: check_inert_engines
    takes no `mode`, so the decision belongs to whoever calls it, and two
    callers want it -- main() and base_structure_findings() for --diff-base.
    demote_base_findings matches the base's findings against this run's by exact
    wording, so a condition changed in one copy alone would stop the base from
    producing the twin finding and start refusing a push for a finding main
    already carries (the PR #804 class, scarred inside demote_base_findings)."""
    if mode == "skeleton":
        check_inert_engines(root, manifest, errors, notes)
    else:
        notes.append("inert-engine check: skeleton-only (instance wiring is "
                     "declared and gated in the skeleton)")


def export_base(root, base, notes):
    """<base> as a plain directory (no .git), or None when it cannot be trusted.

    `git archive`, not a checkout: it touches neither the caller's working tree
    nor its worktree list, and 2965 files export in under a second (measured
    2026-11-06). It does honour export-ignore, which would drop files from the
    copy and make the base look as if it had MORE declared-but-missing findings,
    hiding the PR's own. So the copy is refused unless it holds every path
    `git ls-tree` lists. The untracked inputs the structure pass reads (the
    instance overlay, the spillover ledger) are copied across, so both sides are
    judged against the same environment."""
    try:
        # -z: without it git C-quotes any path with a non-ASCII byte, and one
        # accented filename on the base read as "missing" and turned every
        # demotion off (#608 review).
        listed = subprocess.run(["git", "ls-tree", "-r", "-z", "--name-only", base], cwd=str(root),
                                capture_output=True, text=True, timeout=60)
        arch = subprocess.run(["git", "archive", "--format=tar", base], cwd=str(root),
                              capture_output=True, timeout=120)
    except (OSError, subprocess.SubprocessError) as exc:
        notes.append(f"base {base}: could not export ({type(exc).__name__}); every structure "
                     "finding counts as this change's")
        return None
    if listed.returncode or arch.returncode:
        notes.append(f"base {base}: git could not export it; every structure finding counts "
                     "as this change's")
        return None
    dest = Path(tempfile.mkdtemp(prefix="capability-gate-base-"))
    with tarfile.open(fileobj=io.BytesIO(arch.stdout)) as tf:
        try:
            tf.extractall(dest, filter="tar")
        except TypeError:  # a Python without extraction filters
            tf.extractall(dest)
    want = {p for p in listed.stdout.split("\0") if p}
    have = {str(p.relative_to(dest)) for p in dest.rglob("*") if p.is_file() or p.is_symlink()}
    if want - have:
        notes.append(f"base {base}: the export is missing {len(want - have)} tracked path(s) "
                     "(export-ignore?); every structure finding counts as this change's")
        shutil.rmtree(dest, ignore_errors=True)
        return None
    overlay = root / "capability-manifest.local.json"
    if overlay.is_file():
        shutil.copy2(overlay, dest / overlay.name)
    ledger = spillover_ledger_path(root)
    if ledger.is_file():
        (dest / ".prd-os").mkdir(exist_ok=True)
        shutil.copy2(ledger, dest / ".prd-os" / "spillover.jsonl")
    return dest


def base_structure_findings(root, base, mode, notes):
    """Every structure finding <base> already has, root-normalised, or None.

    The same checks main() runs before any test, in the same order, on the base
    export. Equality is on the gate's own wording, so a finding counts as the
    base's only when the base would have printed exactly that line."""
    dest = export_base(root, base, notes)
    if dest is None:
        return None
    try:
        errors, scratch = [], []
        detect_mode(dest, errors)
        manifest = load_manifest(dest, errors)
        if manifest is not None:
            load_overlay(dest, manifest, errors)
            check_inert_spillover_live(dest, manifest, errors, scratch, mode)
            diff_declared_vs_actual(dest, manifest, errors, mode)
            check_required_data(dest, manifest, mode, errors)
            run_inert_engines(dest, manifest, errors, scratch, mode)
        return {e.replace(str(dest), "<root>") for e in errors}
    finally:
        shutil.rmtree(dest, ignore_errors=True)


def demote_base_findings(root, errors, on_base, base, notes):
    """Move each error the base already has from `errors` to `notes`.

    The note keeps it visible in every PR log; the nightly gates.yml runs this
    check unscoped and files it against the commit that broke it. None means the
    base could not be read, and then nothing is demoted: fail closed."""
    if on_base is None:
        return
    # The ledger path is normalised too. Under the pre-push hook `root` is a
    # temp worktree, but the ledger resolves through --git-common-dir to the
    # MAIN checkout, so a finding that embeds the ledger path never matched the
    # base's copy (export_base puts it at <root>/.prd-os/) and refused every
    # push for a finding main already had (PR #804 review, major 1).
    ledger = str(spillover_ledger_path(root))
    keep = []
    for e in errors:
        norm = e.replace(ledger, "<root>/.prd-os/spillover.jsonl").replace(str(root), "<root>")
        if norm in on_base:
            notes.append(f"ON THE BASE ALREADY ({base}), not this change's: {e.splitlines()[0]}")
        else:
            keep.append(e)
    errors[:] = keep


def demote_inherited_stale(root, base, errors, notes):
    """Move each readset-stale finding that main already has to `notes`.

    WHY A SEPARATE PASS (PR #1062 review, major 3). demote_base_findings runs
    before the tests, because the base pass runs none, so a readset-stale finding
    could never meet it. A stale entry inherited from main then reddened every
    open PR with a finding its author did not cause, which is the scar at the top
    of this file.

    WHY THIS IS "MAIN HAS IT", WITHOUT RUNNING MAIN. A test is deterministic over
    what it reads (readset_map.py's induction). If nothing this change makes
    (committed, uncommitted or untracked) touches the entry, and no readset
    machinery file or the map changed, the base run read what this run read, so
    the base was stale the same way. Two checks the first cut also made are
    implied and were removed: an edited map is machinery, and an edited test
    file touches its own entry (the entry always holds the test's own path).
    When the change DOES touch the entry, the new read may be this change's
    doing, and it stays RED. Any git failure keeps it RED: fail closed."""
    rs = load_readsets()
    stale_idx = [i for i, e in enumerate(errors) if e.startswith(READSET_STALE)]
    if rs is None or not stale_idx:
        return

    def git(*args):
        r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=60)
        if r.returncode != 0:
            raise RuntimeError(r.stderr.strip()[:200])
        return [p for p in r.stdout.splitlines() if p]

    try:
        untracked = git("ls-files", "--others", "--exclude-standard")
        changed = (git("diff", "--name-only", "--no-renames", f"{base}...HEAD")
                   + git("diff", "--name-only", "--no-renames", "HEAD")
                   + untracked)
    except (RuntimeError, OSError, subprocess.SubprocessError):
        return
    if rs.invalidates(changed):
        # The entries exclude the machinery, so touches() cannot say whether a
        # recorder or map change caused this finding (PR #1062 review round 2,
        # major). Nothing is demoted.
        return
    head_map = rs.load(root)
    keep = []
    for i, e in enumerate(errors):
        path = e[len(READSET_STALE):].split(":", 1)[0].strip() if i in stale_idx else None
        entry = head_map.get(path) if path else None
        if isinstance(entry, dict) and not rs.touches(entry, changed):
            # An untracked file is in `changed` but not in the base, so with
            # one present "the base has it" may be false; say what is known
            # (PR #1070 review round 1, minor 3).
            if untracked:
                why = (f"NOT THIS CHANGE'S (base {base}, or {len(untracked)} untracked "
                       f"working-tree file(s) that do not reach the entry)")
            else:
                why = f"ON THE BASE ALREADY ({base}), not this change's"
            notes.append(f"{why}: {e.splitlines()[0]}")
        else:
            keep.append(e)
    errors[:] = keep


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo-root", default=".", help="repo root (default: cwd)")
    ap.add_argument("--check-only", action="store_true",
                    help="structure/diff/wiring/data checks only; skip test execution")
    ap.add_argument("--diff-base", default="",
                    help="run only the declared tests a diff against this ref earns "
                         "(change-size.py decides; anything it cannot decide runs the full suite), "
                         "and fail only the structure findings this ref does not already have")
    ap.add_argument("--only", action="append", default=[], metavar="PATH",
                    help="run only this declared test (repeatable). The nightly filer's "
                         "bisect probe; the structure checks still run in full")
    args = ap.parse_args()
    if args.only and args.diff_base:
        ap.error("--only and --diff-base pick the tests two different ways; pass one")
    root = Path(args.repo_root).resolve()
    refuse_if_worktree(root)

    errors, notes = [], []
    mode = detect_mode(root, errors)
    manifest = load_manifest(root, errors)
    if manifest is None:
        report(mode, errors, notes)
        sys.exit(1)
    load_overlay(root, manifest, errors)
    # Needs the filesystem (the ledger), so it cannot live inside
    # validate_manifest, which is handed data only. Placed before the
    # fail-closed exit below: a declared_inert entry pointing at a closed
    # decision is a structural manifest problem, not a finding about the repo.
    check_inert_spillover_live(root, manifest, errors, notes, mode)
    # counts note BEFORE the structural early-exit: an expired quarantine is a
    # structural error, and exiting first meant exactly those runs lost the
    # quarantine count the contract promises in EVERY summary (codex,
    # sag-quarantine-expiry)
    expected = manifest.get("expected_tests", [])
    q_count = sum(1 for e in expected if isinstance(e, dict) and e.get("quarantine"))
    notes.append(f"declared: {len(expected)} tests ({q_count} quarantined), "
                 f"{len(manifest.get('skeleton_only', []))} skeleton-only, "
                 f"{len(manifest.get('declared_inert', []))} declared-inert")
    # ASK-972: say the coverage boundary out loud on EVERY run. The escape used
    # to be a property of the source you had to go read; a GREEN that silently
    # meant "some of these were only half-checked" is the same silent-absence
    # class the whole gate exists to make loud.
    n_exempt = sum(1 for e in expected
                   if isinstance(e, dict) and e.get("path")
                   and not in_scan_scope(e["path"]))
    notes.append(f"scan scope: {len(expected) - n_exempt} declared entries inside "
                 f"the scan roots (checked BOTH directions), {n_exempt} exempt "
                 "from undeclared-artifact detection (existence-checked only)")
    # Measured before anything is failed, so a manifest-level finding main
    # already carries is demoted too. Under --diff-base only.
    on_base = (base_structure_findings(root, args.diff_base, mode, notes)
               if args.diff_base else None)
    demote_base_findings(root, errors, on_base, args.diff_base, notes)
    if errors:  # fail closed on structural problems before trusting the sets
        report(mode, errors, notes)
        sys.exit(1)
    if q_count and args.check_only:
        for e in expected:
            q = e.get("quarantine")
            if q:
                notes.append(f"QUARANTINED (until {q['expires']}, {q['spillover_id']}): "
                             f"{e['path']} — {q['reason']}")
    diff_declared_vs_actual(root, manifest, errors, mode)
    check_required_data(root, manifest, mode, errors)
    # Skeleton-only, and the skip is stated. The decision and the scars behind
    # it live in run_inert_engines' docstring; this is a call site, not a second
    # copy of the rule (ASK-340 bypass check).
    run_inert_engines(root, manifest, errors, notes, mode)
    # Before run_tests, so a test failure is never compared with the base: the
    # base pass runs no test, and a red test is always this run's to answer.
    demote_base_findings(root, errors, on_base, args.diff_base, notes)
    if not args.check_only:
        if args.only:
            only = set(args.only)
        else:
            only = select_for_diff(root, args.diff_base, notes) if args.diff_base else None
        run_tests(root, manifest, mode, errors, notes, only)
        if args.diff_base:
            demote_inherited_stale(root, args.diff_base, errors, notes)
    report(mode, errors, notes)
    sys.exit(1 if errors else 0)


def report(mode, errors, notes):
    print(f"capability-gate mode={mode}")
    for n in notes:
        print(f"  {n}")
    # A multi-line error (a failing test's tail) prints its tail behind a `|`
    # gutter. A test that runs a gate of its own prints `  RED: ` lines in that
    # tail, and gates-red-filer.py reads exactly two-space `  RED: ` lines as this
    # run's findings; unguttered, a nested gate's line would be filed as ours.
    for e in errors:
        first, _, tail = e.partition("\n")
        print(f"  RED: {first}")
        for t in tail.splitlines():
            print(f"      | {t}")
    print(f"capability-gate: {'RED (' + str(len(errors)) + ')' if errors else 'GREEN'}")


if __name__ == "__main__":
    main()
