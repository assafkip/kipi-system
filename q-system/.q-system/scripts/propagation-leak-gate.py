#!/usr/bin/env python3
"""Fingerprint semantic leak findings so a baseline stays a real statement.

Pairs with q-system/.q-system/scripts/test/test-propagation-leak-gate.py and
q-system/.q-system/scripts/test/test-propagation-leak-sources.py.

A baseline is an allowlist over content that is already known and accepted. Two
properties make it honest, and both are easy to get wrong:

- Key on the offending line's CONTENT, not its line number. Reformatting a file
  must not churn the baseline, or the baseline gets regenerated so often that
  nobody reads the diff.
- Carry the OCCURRENCE COUNT. A bare set of fingerprints is a permanent replay
  permit: bless one `- Client: Northwind` and the same line can be pasted a
  second time, or deleted and reintroduced months later, without ever
  registering as new.

This module owns the fingerprint algebra and the source enumeration it runs
over. Reading the baseline file and wiring the gate into the propagation entry
points are separate issues (pff-baseline-provenance, pff-baseline-lifecycle,
pff-updater-preflight, pff-all-propagation-entrypoints).

The source half exists because the scan surface is NOT one snapshot.
`kipi-update.sh` propagates from two different places:

- `q-system/` from `git archive HEAD`, so a committed snapshot;
- `plugins/*/` (rsync) and `.claude/{agents,output-styles,rules}/*.md` (cp)
  from the LIVE WORKTREE, so untracked and unstaged content included.

Enumerating only the Git index would miss both halves of the real risk: an
untracked file dropped into a plugin, and the contents of a symlink. rsync
dereferences its transfer ROOT and `cp` (without -P) dereferences its argument,
so `plugins/memory-lifecycle -> <external repo>` reaches every instance while
never appearing in a tracked-path manifest at all.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import stat
from collections.abc import Mapping
from pathlib import Path, PurePosixPath


def normalize_line(text: str) -> str:
    """The asserted text, with line endings and surrounding space removed."""
    return text.replace("\r\n", "\n").strip()


def indent_bucket(text: str) -> str:
    """"top" for an unindented line, "nested" for any indented one.

    Indentation cannot be discarded outright: an indented
    `- Client: Northwind` inside a fenced example is not the same thing as the
    same line asserted at top level, and hashing them together lets a baseline
    for the example bless the assertion. Nor can the exact width be kept, or
    re-indenting two spaces would churn the baseline. Bucketing keeps the
    distinction that carries meaning and drops the one that does not.
    """
    stripped = text.replace("\r\n", "\n").lstrip("\n")
    return "nested" if stripped[:1].isspace() else "top"


def fingerprint(finding: dict) -> tuple:
    """(path, fact_class, indent bucket, sha256 of the offending line).

    The finding must carry its own text. Re-reading the line from disk here
    would fingerprint whatever is at that line NOW, which is not necessarily
    the line the classifier judged.
    """
    text = finding.get("text")
    if not isinstance(text, str):
        raise ValueError(
            f"finding for {finding.get('path')!r} carries no text to fingerprint"
        )
    path = finding.get("path")
    fact_class = finding.get("fact_class")
    if not isinstance(path, str) or not path:
        raise ValueError("finding carries no path")
    if not isinstance(fact_class, str) or not fact_class:
        raise ValueError(f"finding for {path!r} carries no fact_class")
    digest = hashlib.sha256(normalize_line(text).encode("utf-8")).hexdigest()
    return (path, fact_class, indent_bucket(text), digest)


def fingerprint_findings(findings) -> dict:
    """{fingerprint: occurrence count}."""
    counts: dict = {}
    for finding in findings:
        key = fingerprint(finding)
        counts[key] = counts.get(key, 0) + 1
    return counts


def new_findings(baseline: dict, current: dict) -> list:
    """Everything in `current` the baseline does not already account for.

    An increased count is an addition too: one blessed occurrence does not
    bless the second one.
    """
    additions = []
    for key in sorted(current):
        allowed = baseline.get(key, 0)
        found = current[key]
        if found > allowed:
            path, fact_class, indent, digest = key
            additions.append(
                {
                    "path": path,
                    "fact_class": fact_class,
                    "indent": indent,
                    "line_sha256": digest,
                    "baseline_count": allowed,
                    "current_count": found,
                    "count_delta": found - allowed,
                }
            )
    return additions


def prune_baseline(baseline: dict, current: dict) -> dict:
    """Drop permits for content that is gone, and lower ones that shrank.

    Without this a retired fingerprint parks in the baseline forever and
    silently re-authorizes the same line when it comes back.
    """
    pruned = {}
    for key, allowed in baseline.items():
        found = current.get(key, 0)
        if found > 0:
            pruned[key] = min(allowed, found)
    return pruned


def baseline_delta(baseline: dict, current: dict) -> dict:
    """Adds and removals reported separately.

    One combined number lets an unrelated real leak ride along with expected
    classifier churn during a re-baseline.
    """
    return {
        "added": new_findings(baseline, current),
        "removed": [
            {
                "path": key[0],
                "fact_class": key[1],
                "indent": key[2],
                "line_sha256": key[3],
                "baseline_count": allowed,
                "current_count": current.get(key, 0),
            }
            for key, allowed in sorted(baseline.items())
            if current.get(key, 0) < allowed
        ],
    }


# --------------------------------------------------------------------------
# Sources: what propagation actually copies
# --------------------------------------------------------------------------

SCRIPT_DIR = Path(__file__).resolve().parent
GATE_REPO_ROOT = SCRIPT_DIR.parents[2]

# The roots kipi-update.sh copies from the WORKTREE rather than from a commit:
# `for plugin_dir in "$SCRIPT_DIR"/plugins/*/` rsynced with a trailing slash,
# and `cp "$SCRIPT_DIR"/.claude/<kind>/*.md`. Both dereference symlinks (rsync
# at the transfer root, cp because it is not passed -P) and both copy untracked
# and unstaged content, so neither can be enumerated from the Git index.
WORKTREE_CONFIG_KINDS = ("agents", "output-styles", "rules")

# settings-template.json is copied too, by a route that is easy to miss:
# kipi-update.sh:806 runs kipi-settings-merge.py, which json.loads the LIVE
# worktree file and writes every template key into each instance's
# .claude/settings.json. Reading it from the index would clear bytes the
# updater does not copy, and an UNTRACKED template would be invisible.
WORKTREE_COPIED_FILES = ("settings-template.json",)
WORKTREE_COPIED_PREFIXES = (
    ("plugins",)
    + tuple(f".claude/{kind}" for kind in WORKTREE_CONFIG_KINDS)
    + WORKTREE_COPIED_FILES
)

# The archive half: `git archive HEAD -- q-system/` piped into an rsync that
# carries five ANCHORED excludes (kipi-update.sh:700-705). Nothing else tracked
# propagates at all -- no path copies a repo-root file, and .claude/ + plugins/
# come from the worktree. Scanning outside this set blocks fleet updates over
# facts that cannot leak, and canonical/ + my-project/ are exactly where the
# real client facts live, so that misfire lands on the loudest possible files.
ARCHIVED_ROOT = "q-system"
ARCHIVE_EXCLUDED_SUBTREES = (
    ".q-system/agent-pipeline/bus",
    # Per-instance metrics live here. The skeleton tracks a metrics.db and each
    # instance generates its own, so syncing it overwrote instance-owned state
    # -- caught by the collision guard on a real run 2026-07-25, on all 23.
    ".q-system/data",
    "canonical",
    "memory",
    "my-project",
    "output",
)

# Mirrors the updater's rsync filters, INCLUDING their type semantics. A
# trailing slash in an rsync exclude means DIRECTORY ONLY: `--exclude="/.git/"`
# does not exclude a regular file named `.git`, which is exactly the shape a
# submodule or a linked worktree uses, and `--exclude="__pycache__/"` likewise.
# `--exclude="*.pyc"` has no trailing slash, so it matches either kind.
# Excluding by name alone would hand a copied file a free pass.
RSYNC_EXCLUDED_ROOT_DIRS = (".git",)
RSYNC_EXCLUDED_DIRS = ("__pycache__", ".venv", ".pytest_cache")
RSYNC_EXCLUDED_SUFFIXES = (".pyc",)
# Exact filenames and name PREFIXES, which a suffix tuple cannot express.
# `.env` and `.env.*` are excluded by kipi-update.sh's PLUGIN_COPY_EXCLUDES and
# were missing here (ASK-1145). rsync never copied them, so this was not a leak
# -- it inflated the baseline with files that cannot propagate.
RSYNC_EXCLUDED_NAMES = (".env",)
RSYNC_EXCLUDED_PREFIXES = (".env.",)
RSYNC_FILTERED = "excluded-by-rsync-filter"

# Suffixes that cannot carry a `label: value` record, so an undecodable file
# with one of them is an asset rather than an unscanned source. This is a DENY
# list on purpose: an allowlist of text extensions fails open, because any
# unlisted extension (a UTF-16 `.rst` holding a client record) would be filed
# under "binary" and skipped. Anything not listed here that fails to decode is
# a source the gate cannot read, and refuses.
# Containers and databases are NOT on this list. A .tar stores its members
# uncompressed, sqlite stores text verbatim, and a .zip or .pdf can hold an
# uncompressed stream, so the record sits in the bytes and calling them assets
# that "cannot carry a record" is false in the fail-open direction. Only
# formats whose bytes cannot contain the record verbatim belong here:
# compiled objects, images, fonts, media, and COMPRESSED archives.
BINARY_ASSET_SUFFIXES = (
    ".a", ".bin", ".bz2", ".class", ".dll", ".dylib", ".eot", ".gif",
    ".gz", ".ico", ".icns", ".idx", ".jpeg", ".jpg", ".mov", ".mp3",
    ".mp4", ".node", ".o", ".otf", ".pack", ".png", ".pyd", ".so",
    ".tgz", ".ttf", ".wasm", ".wav", ".webp",
    ".woff", ".woff2", ".xz",
)


class PropagationSourceRefused(RuntimeError):
    """Raised when a source propagation copies cannot be scanned.

    Silence is not evidence of cleanliness. A source that is copied into every
    instance and cannot be read has to stop the run, not pass it.
    """


def copied_from_worktree(relative_path: str) -> bool:
    """True for a path under a root the updater copies off disk."""
    path = PurePosixPath(relative_path)
    return any(
        relative_path == prefix or str(path).startswith(prefix + "/")
        for prefix in WORKTREE_COPIED_PREFIXES
    )


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise PropagationSourceRefused(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _containment_targets():
    return _load_module(
        "kipi_containment_targets", SCRIPT_DIR / "containment-targets.py"
    )


def _default_classifier():
    """This repo's classifier, not the scanned tree's.

    The baseline is a statement about what one classifier saw, so the gate
    always runs its own copy even when pointed at another checkout.
    """
    module = _load_module(
        "kipi_validate_separation", GATE_REPO_ROOT / "validate-separation.py"
    )
    return module.semantic_leakage_findings


def _read_source_or_refuse(real_path: Path, relative_path: str) -> str | None:
    """The source's text, or None when it is a non-text asset."""
    if not real_path.is_file():
        raise PropagationSourceRefused(
            f"propagation copies a source that is not a readable file: "
            f"{relative_path}"
        )
    try:
        content = real_path.read_bytes()
    except OSError as exc:
        raise PropagationSourceRefused(
            f"propagation copies a source the gate cannot read: {relative_path}"
        ) from exc
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError as exc:
        if relative_path.endswith(BINARY_ASSET_SUFFIXES):
            return None
        raise PropagationSourceRefused(
            f"propagation copies a source the gate cannot decode: "
            f"{relative_path}"
        ) from exc
    if "\x00" in text:
        # UTF-16/32 without a BOM decodes CLEANLY as UTF-8, because NUL is a
        # legal codepoint. So it is neither refused nor flagged: it is scanned
        # as mojibake the classifier cannot read, which is silent blindness
        # rather than a refusal. No legitimate text source carries a NUL.
        raise PropagationSourceRefused(
            f"propagation copies a source that is not readable text: "
            f"{relative_path}"
        )
    return text


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _rsync_filter_reason(entry, at_transfer_root: bool) -> str | None:
    if entry.is_symlink():
        # `rsync -a` implies -l, so only the transfer ROOT is dereferenced. A
        # link inside the tree arrives as a link; its target never travels.
        return "nested-symlink-copied-as-link"
    is_directory = entry.is_dir(follow_symlinks=False)
    if is_directory and at_transfer_root and entry.name in RSYNC_EXCLUDED_ROOT_DIRS:
        return RSYNC_FILTERED
    if is_directory and entry.name in RSYNC_EXCLUDED_DIRS:
        return RSYNC_FILTERED
    if entry.name in RSYNC_EXCLUDED_NAMES:
        return RSYNC_FILTERED
    if entry.name.startswith(RSYNC_EXCLUDED_PREFIXES):
        return RSYNC_FILTERED
    if entry.name.endswith(RSYNC_EXCLUDED_SUFFIXES):
        return RSYNC_FILTERED
    return None


def _skipped_by_shell_glob(name: str) -> bool:
    """`plugins/*/` and `*.md` are shell globs, and `*` never matches a dot.

    Walking a dotdir the updater cannot reach turns unreadable content that
    never propagates into a refusal, which is how a gate gets switched off.
    """
    return name.startswith(".")


def _scandir_or_refuse(real_dir: Path, relative_dir: str):
    try:
        return sorted(os.scandir(real_dir), key=lambda entry: entry.name)
    except OSError as exc:
        raise PropagationSourceRefused(
            f"propagation copies a directory the gate cannot enumerate: "
            f"{relative_dir}"
        ) from exc


def _special_file_reason(real_path: Path) -> str | None:
    """FIFOs, sockets and devices: recreated by `rsync -a` (-D) with NO bytes.

    Nothing can ride a zero-content special into an instance, and opening a
    FIFO would block the updater forever. Refusing on one stops the whole fleet
    over content that cannot leak, which is how a gate gets switched off.
    """
    try:
        mode = real_path.lstat().st_mode
    except OSError:
        return None  # let the read path produce the refusal, with its message
    if (
        stat.S_ISFIFO(mode)
        or stat.S_ISSOCK(mode)
        or stat.S_ISCHR(mode)
        or stat.S_ISBLK(mode)
    ):
        return "special-file-carries-no-content"
    return None


def _record_source(real_path: Path, relative_path: str, sources: dict) -> None:
    special = _special_file_reason(real_path)
    if special is not None:
        sources["excluded"].append({"path": relative_path, "reason": special})
        return
    text = _read_source_or_refuse(real_path, relative_path)
    if text is None:
        sources["excluded"].append(
            {"path": relative_path, "reason": "generated-or-binary-asset"}
        )
        return
    sources["worktree"].append(
        {
            "path": relative_path,
            "real_path": str(real_path),
            "sha256": _digest(text),
        }
    )


def _collect_dir(real_dir: Path, relative_dir: str, at_root: bool,
                 stack: list, sources: dict) -> None:
    for entry in _scandir_or_refuse(real_dir, relative_dir):
        relative_path = f"{relative_dir}/{entry.name}"
        reason = _rsync_filter_reason(entry, at_root)
        if reason is not None:
            sources["excluded"].append({"path": relative_path, "reason": reason})
        elif entry.is_dir():
            stack.append((Path(entry.path), relative_path, False))
        else:
            _record_source(Path(entry.path), relative_path, sources)


def _collect_tree(real_root: Path, relative_root: str, sources: dict) -> None:
    stack = [(real_root, relative_root, True)]
    while stack:
        real_dir, relative_dir, at_root = stack.pop()
        _collect_dir(real_dir, relative_dir, at_root, stack, sources)


def _collect_plugins(root: Path, sources: dict) -> None:
    """Mirror `for plugin_dir in plugins/*/`, which only matches directories."""
    plugins = root / "plugins"
    if not plugins.is_dir():
        return
    for entry in _scandir_or_refuse(plugins, "plugins"):
        relative_path = f"plugins/{entry.name}"
        if _skipped_by_shell_glob(entry.name):
            sources["excluded"].append(
                {"path": relative_path, "reason": "not-matched-by-shell-glob"}
            )
        elif entry.is_dir():
            _collect_tree(Path(entry.path), relative_path, sources)
        else:
            # A dangling link or a loose file never matches `plugins/*/`, so
            # the updater copies nothing. Refusing here would block every
            # update over content that cannot leak.
            sources["excluded"].append(
                {"path": relative_path, "reason": "not-a-directory-not-copied"}
            )


def _collect_config_kind(root: Path, kind: str, sources: dict) -> None:
    """Mirror `cp .claude/<kind>/*.md`: one flat glob, symlinks dereferenced."""
    config_dir = root / ".claude" / kind
    if not config_dir.is_dir():
        return
    for entry in _scandir_or_refuse(config_dir, f".claude/{kind}"):
        if not entry.name.endswith(".md") or _skipped_by_shell_glob(entry.name):
            continue
        relative_path = f".claude/{kind}/{entry.name}"
        if entry.is_file():
            _record_source(Path(entry.path), relative_path, sources)
        else:
            sources["excluded"].append(
                {"path": relative_path, "reason": "not-a-file-not-copied"}
            )


def copied_by_archive(relative_path: str) -> bool:
    """True for a tracked path `git archive HEAD -- q-system/` really delivers."""
    parts = PurePosixPath(relative_path).parts
    if len(parts) < 2 or parts[0] != ARCHIVED_ROOT:
        return False
    inside = "/".join(parts[1:])
    return not any(
        inside == subtree or inside.startswith(subtree + "/")
        for subtree in ARCHIVE_EXCLUDED_SUBTREES
    )


def _collect_tracked(manifest: dict, sources: dict) -> None:
    """The `git archive` half, minus anything the worktree walk already owns."""
    for relative_path in manifest["targets"]:
        if copied_from_worktree(relative_path):
            continue
        if not copied_by_archive(relative_path):
            sources["excluded"].append(
                {"path": relative_path, "reason": "not-copied-by-propagation"}
            )
            continue
        sources["tracked"].append(relative_path)
        sources["tracked_objects"][relative_path] = manifest["target_objects"][
            relative_path
        ]
    for entry in manifest["excluded"]:
        if not copied_from_worktree(entry["path"]):
            sources["excluded"].append(entry)


def _collect_worktree(root: Path) -> dict:
    """The disk half alone, so the same snapshot can be re-taken and compared."""
    collected: dict = {"worktree": [], "excluded": []}
    _collect_plugins(root, collected)
    for kind in WORKTREE_CONFIG_KINDS:
        _collect_config_kind(root, kind, collected)
    for relative_path in WORKTREE_COPIED_FILES:
        real_path = root / relative_path
        if real_path.is_file():
            _record_source(real_path, relative_path, collected)
    return collected


def _worktree_sha256(collected: dict) -> str:
    """A digest of the SOURCE SET, not of each source.

    Per-entry digests only prove that files already seen still say the same
    thing. A file ADDED to a copied root after enumeration is invisible to
    them, and the updater copies it regardless.

    What the rsync filter leaves out does not count: PR 1795 went red because a
    neighbour test's import wrote __pycache__ under plugins/ during the scan.
    """
    digest = hashlib.sha256()
    for entry in sorted(collected["worktree"], key=lambda item: item["path"]):
        digest.update(f"{entry['path']}\0{entry['sha256']}\0".encode("utf-8"))
    for entry in sorted(collected["excluded"], key=lambda item: item["path"]):
        if entry["reason"] == RSYNC_FILTERED:
            continue
        digest.update(f"{entry['path']}\0{entry['reason']}\0".encode("utf-8"))
    return digest.hexdigest()


def enumerate_propagation_sources(repo_root: Path | str) -> dict:
    """Every source a propagation run copies, plus a reason for each exclusion."""
    root = Path(repo_root).resolve()
    manifest = _containment_targets().enumerate_containment_targets(root)
    sources = {
        "schema_version": 3,
        "index_sha256": manifest["index_sha256"],
        "tracked": [],
        "tracked_objects": {},
        "worktree": [],
        "excluded": [],
    }
    _collect_tracked(manifest, sources)
    collected = _collect_worktree(root)
    sources["worktree"] = collected["worktree"]
    sources["excluded"].extend(collected["excluded"])
    sources["worktree_sha256"] = _worktree_sha256(collected)
    return sources


def _findings_with_text(text: str, relative_path: str, classify) -> list:
    """Attach the offending line, which is what the fingerprint hashes."""
    lines = text.splitlines()
    located = []
    for finding in classify(text, source_path=relative_path):
        line_number = finding["line"]
        if not 1 <= line_number <= len(lines):
            raise PropagationSourceRefused(
                f"classifier reported line {line_number} outside {relative_path}"
            )
        located.append(
            {**finding, "path": relative_path, "text": lines[line_number - 1]}
        )
    return located


def _scan_tracked(root: Path, sources: dict, targets, classify) -> list:
    findings = []
    for relative_path in sources["tracked"]:
        text = targets.read_indexed_target(
            root, relative_path, sources["tracked_objects"][relative_path]
        )
        findings.extend(_findings_with_text(text, relative_path, classify))
    return findings


def _read_recorded_source(entry: dict) -> str:
    """Re-read one enumerated worktree source, refusing if it moved under us."""
    text = _read_source_or_refuse(Path(entry["real_path"]), entry["path"])
    if text is None or _digest(text) != entry["sha256"]:
        raise PropagationSourceRefused(
            f"propagation source changed during the scan: {entry['path']}"
        )
    return text


def _scan_worktree(sources: dict, classify) -> list:
    findings = []
    for entry in sources["worktree"]:
        findings.extend(
            _findings_with_text(_read_recorded_source(entry), entry["path"], classify)
        )
    return findings


def assert_worktree_unchanged(repo_root: Path | str, sources: dict) -> None:
    """The disk-half twin of containment's assert_index_unchanged.

    A verdict is only about the bytes that were read. If a worktree source
    changed, appeared, or vanished while the scan ran, the verdict describes
    content the updater will not copy, so it is not a verdict at all.
    """
    root = Path(repo_root).resolve()
    if _worktree_sha256(_collect_worktree(root)) != sources["worktree_sha256"]:
        raise PropagationSourceRefused(
            "the set of sources propagation copies changed during the scan"
        )


def scan_propagation_sources(repo_root: Path | str, classify=None) -> list:
    """Classify every propagated source, with the offending line attached.

    Tracked content is read from the same Git index snapshot the manifest was
    built from; worktree-copied content has no index entry and is read from
    disk, then re-verified against the digest taken at enumeration.
    """
    root = Path(repo_root).resolve()
    classify = classify or _default_classifier()
    targets = _containment_targets()
    sources = enumerate_propagation_sources(root)
    findings = _scan_tracked(root, sources, targets, classify)
    findings.extend(_scan_worktree(sources, classify))
    targets.assert_index_unchanged(root, sources["index_sha256"])
    assert_worktree_unchanged(root, sources)
    return findings


# --------------------------------------------------------------------------
# Baseline: what is blessed, and who said why
# --------------------------------------------------------------------------

# The classes worth blocking on. Measured on this repo after the copy-set fix:
# 253 findings in these classes against 10,127 `unclassified_populated_record`
# hits, a 40x ratio. Those are mostly YAML frontmatter (`name:` in an agent
# file) read as client identity. A 253-entry file can be read by a human; a
# 10k one cannot, and a baseline nobody can read is an unaudited allowlist.
#
# `validate-separation.py` emits EIGHT classes. ONE is absent here:
# `unclassified_populated_record`, for the volume reason above.
#
# `relationship` WAS absent, and that was a hole: it is the one class that
# describes PEOPLE and it is not shadowed by `client_identity` (`relationship`
# is not in IDENTITY_FIELDS), so a line naming a person and no company emitted
# it alone and passed as a warning. Worse, `_baseline_key` refuses a permit for
# a non-blocking class, so nobody could even record having reviewed one. The
# PRD's resolved decision names six classes; it gives no reason for excluding
# this one, which reads as an omission rather than a judgement. Added on the
# founder's explicit decision 2026-07-25 (sp-6b42ce65). Cost measured before
# adding: 0 findings on this repo, so it blocks nothing that exists today.
BLOCKING_FACT_CLASSES = (
    "case_proof_gap",
    "client_identity",
    "dated_interaction",
    "pricing",
    "relationship",
    "source_identity",
    "sourced_interaction",
)

BASELINE_SCHEMA_VERSION = 1
BASELINE_INDENT_VALUES = ("nested", "top")
LINE_SHA256_RE = re.compile(r"[0-9a-f]{64}")


class BaselineRefused(RuntimeError):
    """Raised when a baseline would bless something nobody stood behind."""


def _fact_class(finding) -> str:
    """The finding's class, normalized, refusing malformed classifier output.

    Exact string matching fails OPEN here: a `fact_class` of `"pricing "` or a
    missing one would quietly land in the warning bucket, and a warning never
    stops a run. Anything the classifier emits that this cannot read is a
    refusal, not a warning.
    """
    if not isinstance(finding, Mapping):
        raise BaselineRefused(f"finding is not a record: {finding!r}")
    fact_class = finding.get("fact_class")
    if not isinstance(fact_class, str) or not fact_class.strip():
        raise BaselineRefused(
            f"finding for {finding.get('path')!r} carries no fact_class"
        )
    return " ".join(fact_class.lower().split())


def blocking_findings(findings) -> list:
    """The findings that can stop a propagation run, with the class canonical.

    The normalized class is substituted so the fingerprint keys on the canonical
    form; otherwise `"pricing "` and `"pricing"` would be two different permits.
    """
    return [
        {**finding, "fact_class": _fact_class(finding)}
        for finding in findings
        if _fact_class(finding) in BLOCKING_FACT_CLASSES
    ]


def warning_findings(findings) -> list:
    """Reported, never blocking. Mostly `unclassified_populated_record`."""
    return [
        finding
        for finding in findings
        if _fact_class(finding) not in BLOCKING_FACT_CLASSES
    ]


def blocking_fingerprints(findings) -> dict:
    """{fingerprint: count} over the blocking classes only."""
    return fingerprint_findings(blocking_findings(findings))


def _describe(key) -> str:
    path, fact_class, indent, digest = key
    return f"{path} [{fact_class}/{indent}] {digest[:12]}"


def _materialize_justifications(justifications) -> dict:
    """A real dict built from real items, never from the caller's `get`.

    A Mapping subclass whose `get` returns a constant reason and whose
    `__iter__` is empty would otherwise satisfy every per-entry check while
    being precisely the bulk accept this refuses.
    """
    if not isinstance(justifications, Mapping):
        raise BaselineRefused(
            "a baseline is built per-entry: pass one justification per "
            "fingerprint, not a single reason for the whole set"
        )
    materialized = {}
    for key in list(justifications.keys()):
        if (
            type(key) is not tuple
            or len(key) != 4
            or not all(type(part) is str for part in key)
        ):
            # A key object with a hostile __eq__/__hash__ compares equal to a
            # real fingerprint, so `key not in counts` passes and the entry is
            # written with a reason that was never attached to that fact.
            raise BaselineRefused(
                f"justification key is not a fingerprint: {key!r}"
            )
        value = justifications[key]
        if type(value) is not str:
            # The loader requires a real str. Accepting any object and str()ing
            # it lets a list through as "['reviewed']", and an unstable __str__
            # emit an entry this module's own loader then refuses.
            raise BaselineRefused(
                f"justification for {_describe(key)} is not text: {value!r}"
            )
        materialized[key] = value
    _refuse_reused_reasons(materialized)
    return materialized


FINGERPRINT_SUFFIX_RE = re.compile(
    r"\s*[-—–]{1,2}\s*\S+\s*\[[a-z_]+\]\s*[0-9a-f]{6,}\s*$"
)


def _human_part(justification: str) -> str:
    """The reason with any machine-appended fingerprint stripped off.

    Scar 2026-07-25: the first armed baseline defeated the check below with 7
    canned sentences across 29 entries, each made unique by appending
    ` — <path> [<class>] <hash>`. That is the machine uniquifying, not a human
    reading, and the guard could not see through it. It compares the human part.
    """
    return FINGERPRINT_SUFFIX_RE.sub("", justification).strip()


def _refuse_reused_reasons(justifications: dict) -> None:
    """One sentence covering many entries is a bulk accept, spelled differently.

    Refusing a bare string only catches the obvious spelling.
    `{key: ONE_REASON for key in blocking_fingerprints(findings)}` is a single
    expression that blesses the whole population while satisfying "a mapping",
    "a key per fingerprint" and "non-empty" — and it was what this repo's own
    test helper did, labelled "the honest way".
    """
    seen: dict = {}
    for key, value in justifications.items():
        seen.setdefault(_human_part(value), []).append(key)
    reused = {reason: keys for reason, keys in seen.items() if len(keys) > 1}
    if reused:
        raise BaselineRefused(
            "a justification is per-entry, and these are reused:\n  "
            + "\n  ".join(
                f"{reason!r} covers {len(keys)} entries" for reason, keys in reused.items()
            )
        )


def _assert_every_entry_is_justified(counts: dict, justifications: dict) -> None:
    missing = [key for key in counts if not str(justifications.get(key) or "").strip()]
    if missing:
        raise BaselineRefused(
            "every baselined high-confidence fact needs its own written "
            "justification; missing for:\n  "
            + "\n  ".join(_describe(key) for key in sorted(missing))
        )
    unknown = [key for key in justifications if key not in counts]
    if unknown:
        # A permit written before the fact exists is a pre-authorized leak: the
        # line can be introduced later and the delta gate will already allow it.
        raise BaselineRefused(
            "justification given for a fact that is not present:\n  "
            + "\n  ".join(_describe(key) for key in sorted(unknown))
        )


def build_baseline_document(findings, justifications,
                            classifier_sha256: str | None = None) -> dict:
    """The committed baseline, one reviewed entry at a time.

    `justifications` is a mapping from fingerprint to the reason that specific
    line is known and accepted. A single reason covering the set is refused:
    bulk acceptance is exactly how a fact that leaked before this gate shipped
    gets blessed forever without anyone reading it.
    """
    justifications = _materialize_justifications(justifications)
    counts = blocking_fingerprints(findings)
    _assert_every_entry_is_justified(counts, justifications)
    return _document(counts, justifications, classifier_sha256)


def _document(counts: dict, reasons: dict, classifier_sha256: str | None) -> dict:
    return {
        "schema_version": BASELINE_SCHEMA_VERSION,
        "blocking_classes": list(BLOCKING_FACT_CLASSES),
        "classifier_sha256": classifier_sha256,
        "entries": [
            {
                "path": key[0],
                "fact_class": key[1],
                "indent": key[2],
                "line_sha256": key[3],
                "count": counts[key],
                "justification": str(reasons[key]).strip(),
            }
            for key in sorted(counts)
        ],
    }


def _baseline_key(entry, position: int) -> tuple:
    """The fingerprint an entry grants, or a refusal.

    Fields are required to BE strings, not merely to stringify into something
    non-empty: a key built from a non-string never compares equal to a freshly
    computed fingerprint, so the permit would silently grant nothing while
    reading as reviewed.
    """
    if not isinstance(entry, Mapping):
        raise BaselineRefused(f"baseline entry {position} is not a record")
    for field in ("path", "fact_class", "indent", "line_sha256", "justification"):
        value = entry.get(field)
        if type(value) is not str or not value.strip():
            raise BaselineRefused(f"baseline entry {position} has no {field}")
    if entry["fact_class"] not in BLOCKING_FACT_CLASSES:
        raise BaselineRefused(
            f"baseline entry {position} is class {entry['fact_class']!r}, which "
            "cannot block, so a permit for it grants nothing and hides review"
        )
    if entry["indent"] not in BASELINE_INDENT_VALUES:
        raise BaselineRefused(
            f"baseline entry {position} has indent {entry['indent']!r}"
        )
    if LINE_SHA256_RE.fullmatch(entry["line_sha256"]) is None:
        raise BaselineRefused(
            f"baseline entry {position} has no line digest"
        )
    return (
        entry["path"],
        entry["fact_class"],
        entry["indent"],
        entry["line_sha256"],
    )


def _assert_document_shape(document) -> None:
    if not isinstance(document, Mapping):
        raise BaselineRefused("baseline is not a JSON object")
    if document.get("schema_version") != BASELINE_SCHEMA_VERSION:
        raise BaselineRefused(
            f"baseline schema_version is {document.get('schema_version')!r}, "
            f"expected {BASELINE_SCHEMA_VERSION}"
        )
    if document.get("blocking_classes") != list(BLOCKING_FACT_CLASSES):
        raise BaselineRefused(
            "baseline declares a different blocking scope than the gate enforces"
        )
    if not isinstance(document.get("entries"), list):
        raise BaselineRefused("baseline has no entries list")


def _read_baseline_entries(document, classifier_sha256: str | None = None) -> dict:
    """{fingerprint: {count, justification}} with every row validated.

    Unbounded on purpose: this is what re-baselining reads, and at that moment
    a stale permit legitimately exceeds what exists. Bounding belongs to the
    GRANTING read in load_baseline_document, not to the rewrite.
    """
    _assert_document_shape(document)
    if classifier_sha256 is not None:
        recorded = document.get("classifier_sha256")
        if recorded != classifier_sha256:
            raise BaselineRefused(
                f"baseline was built by classifier {recorded!r}, running "
                f"{classifier_sha256!r}"
            )
    entries: dict = {}
    for position, entry in enumerate(document["entries"]):
        key = _baseline_key(entry, position)
        if key in entries:
            # Two rows for one fingerprint split an inflated permit across two
            # innocuous-looking lines.
            raise BaselineRefused(f"baseline entry {position} repeats {_describe(key)}")
        count = entry.get("count")
        if not isinstance(count, int) or isinstance(count, bool) or count < 1:
            raise BaselineRefused(f"baseline entry {position} has no count")
        entries[key] = {"count": count, "justification": entry["justification"]}
    return entries


def load_baseline_document(document, classifier_sha256: str | None = None,
                           current: dict | None = None) -> dict:
    """{fingerprint: count}, refusing a file that lost its provenance.

    The checks run on LOAD as well as on build, because the file is committed
    and a hand-edit is the cheapest way to slip an unjustified permit in.

    `current` (the fingerprint counts actually found) bounds each permit. A
    count is how many copies of a line one written justification covers, so an
    unbounded count is a bulk accept with one reason attached: `count: 999` on
    a line found twice pre-authorizes 997 copies nobody reviewed.
    """
    entries = _read_baseline_entries(document, classifier_sha256)
    if entries and current is None:
        raise BaselineRefused(
            "a baseline that grants permits cannot be loaded unbounded; pass "
            "current=blocking_fingerprints(findings)"
        )
    counts: dict = {}
    for key, entry in entries.items():
        found = current.get(key, 0)
        if entry["count"] > found:
            raise BaselineRefused(
                f"baseline permits {entry['count']} of {_describe(key)} but only "
                f"{found} exist; a permit cannot exceed what was reviewed"
            )
        counts[key] = entry["count"]
    return counts


def rebaseline_document(document, findings, justifications=None,
                        classifier_sha256: str | None = None) -> dict:
    """Rewrite the baseline against what exists now, and say what moved.

    `{"document": ..., "added": [...], "removed": [...]}`. Two properties, both
    of which the PRD names as the reason this is a separate explicit step:

    - Stale permits are PRUNED. A permit that outlives its fact silently
      re-authorizes the same line when it comes back months later.
    - Adds are reported apart from removals. A classifier change retires
      hundreds of entries at once, and one net number is exactly the cover a
      real new fact needs to ride along unnoticed.

    Surviving content keeps its existing justification; anything newly blessed,
    including one more copy of an already-blessed line, needs its own. Re-
    baselining is not a side door around per-entry provenance.
    """
    if classifier_sha256 is None and document.get("classifier_sha256") is not None:
        # Omitting the hash skips the provenance check entirely, so copying the
        # old stamp onto entries computed by an unknown classifier makes the
        # rewritten file assert something this tool never verified.
        raise BaselineRefused(
            "re-baselining a stamped baseline needs the classifier it was "
            "built by; pass classifier_sha256 so the provenance is checked"
        )
    previous = _read_baseline_entries(document, classifier_sha256)
    previous_counts = {key: entry["count"] for key, entry in previous.items()}
    current = blocking_fingerprints(findings)
    kept = prune_baseline(previous_counts, current)
    delta = baseline_delta(previous_counts, current)
    justifications = _materialize_justifications(justifications or {})
    # ANY movement, not just an increase. A shrink re-grants too: the document
    # conflates "how many a human reviewed" with "how many are permitted", so
    # once a count is wrong there is nothing left to prove the carried reason
    # ever covered the surviving copies. Scar: a baseline reviewed for 1 copy,
    # hand-edited to 3 against a reality of 2, was REFUSED by the loader and
    # then laundered by a rebaseline into a clean file granting 2 -- reported
    # only as a removal, with no new justification asked for.
    added_keys = [
        key for key in sorted(current) if current[key] != previous_counts.get(key, 0)
    ]
    _assert_additions_are_justified(added_keys, justifications)

    counts = dict(kept)
    reasons = {key: previous[key]["justification"] for key in kept}
    for key in added_keys:
        counts[key] = current[key]
        reasons[key] = justifications[key]
    return {
        # Stamp only what was proven, never the old hash carried forward.
        "document": _document(counts, reasons, classifier_sha256),
        "added": delta["added"],
        "removed": delta["removed"],
    }


DEFAULT_BASELINE_PATH = "q-system/.q-system/state/propagation-leak-baseline.json"
CLASSIFIER_PATH = "validate-separation.py"
REPORT_LIMIT = 20


def current_classifier_sha256() -> str:
    """The hash of the classifier this gate actually runs.

    The baseline is a statement about what ONE classifier saw. A baseline built
    by a different one describes findings this run cannot reproduce, so it is
    not evidence about this run.
    """
    return hashlib.sha256(
        (GATE_REPO_ROOT / CLASSIFIER_PATH).read_bytes()
    ).hexdigest()


def _report(entries: list, label: str) -> None:
    """Print findings, and say out loud how many were not printed."""
    for entry in entries[:REPORT_LIMIT]:
        print(f"  {entry['path']}: {entry['fact_class']} ({entry['line_sha256'][:12]})")
    if len(entries) > REPORT_LIMIT:
        print(f"  ... and {len(entries) - REPORT_LIMIT} more {label}")


def _restamp(root: Path, baseline_path: Path) -> int:
    """Repoint the baseline at a classifier whose FINDINGS did not move.

    CLASSIFIER_PATH is a whole file, so any edit to it -- including one nowhere
    near the classifier -- invalidates the stamp and hard-blocks every fleet
    update. Before this existed, unblocking meant hand-writing Python against
    this module while the fleet was down, which is a worse control than the one
    it was protecting.

    This is deliberately NOT a re-baseline. It refuses the moment any
    fingerprint is added, removed, or re-counted; that case is a real
    re-baseline and still needs per-entry justification. All it can ever do is
    update classifier_sha256 when the blocking set is byte-for-byte the same.
    """
    if not baseline_path.is_file():
        print(f"propagation leak gate: ABORT -- baseline missing at {baseline_path}")
        return 1
    document = json.loads(baseline_path.read_text(encoding="utf-8"))
    recorded = document.get("classifier_sha256")
    running = current_classifier_sha256()
    if recorded == running:
        print("propagation leak gate: restamp not needed -- classifier already matches")
        return 0

    findings = scan_propagation_sources(root)
    current = blocking_fingerprints(findings)
    # None: skip the provenance check, which is the very thing being repaired.
    previous = {k: e["count"] for k, e in _read_baseline_entries(document, None).items()}

    added = sorted(set(current) - set(previous))
    removed = sorted(set(previous) - set(current))
    recounted = sorted(k for k in set(previous) & set(current)
                       if previous[k] != current[k])
    if added or removed or recounted:
        print("propagation leak gate: ABORT -- restamp refused, the findings moved")
        print(f"  added {len(added)}, removed {len(removed)}, recounted {len(recounted)}")
        for k in added[:REPORT_LIMIT]:
            print(f"  + {k}")
        print("  This is a real re-baseline: each new entry needs its own")
        print("  justification. Restamp only repoints an UNCHANGED baseline.")
        return 1

    document["classifier_sha256"] = running
    baseline_path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    print(f"propagation leak gate: restamped {str(recorded)[:12]} -> {running[:12]} "
          f"({len(current)} fingerprints unchanged)")
    return 0


def _check(root: Path, baseline_path: Path) -> int:
    """0 to let propagation proceed, 1 to abort it. Never silent."""
    if not baseline_path.is_file():
        print(f"propagation leak gate: ABORT -- propagation leak baseline missing at {baseline_path}")
        return 1
    try:
        document = json.loads(baseline_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"propagation leak gate: ABORT -- propagation leak baseline is unreadable: {exc}")
        return 1
    try:
        findings = scan_propagation_sources(root)
    except PropagationSourceRefused as exc:
        print(f"propagation leak gate: ABORT -- {exc}")
        return 1

    current = blocking_fingerprints(findings)
    warnings = warning_findings(findings)
    # Shape FIRST. Checking the stamp before validating the document let any
    # JSON object at all -- `{}`, `{"hello": "world"}` -- fall into the
    # not-enforcing branch, which is supposed to require an explicitly
    # unstamped baseline and nothing else.
    try:
        _assert_document_shape(document)
    except BaselineRefused as exc:
        print(f"propagation leak gate: ABORT -- {exc}")
        return 1
    stamped = document.get("classifier_sha256")
    if stamped is None:
        return _report_unarmed(current, warnings, baseline_path, document)

    expected = current_classifier_sha256()
    if stamped != expected:
        print(
            f"propagation leak gate: ABORT -- baseline was built by classifier {stamped[:12]}, running "
            f"{expected[:12]}"
        )
        # "its entries describe findings this run cannot reproduce" was an
        # ASSUMPTION. Measure it. The stamp is a hash of a whole file, so it
        # moves for edits nowhere near the classifier, and the two cases need
        # opposite responses: a stale stamp over identical findings is a
        # one-command repair, while findings that actually moved are a real
        # re-baseline needing per-entry justification. Both still ABORT -- this
        # only tells the operator which one they are looking at, instead of
        # leaving them to hand-write Python against this module to find out.
        try:
            previous = {
                key: entry["count"]
                for key, entry in _read_baseline_entries(document, None).items()
            }
        except BaselineRefused as exc:
            print(f"  The baseline is also malformed: {exc}")
            return 1
        added = sorted(set(current) - set(previous))
        removed = sorted(set(previous) - set(current))
        recounted = sorted(
            key for key in set(previous) & set(current)
            if previous[key] != current[key]
        )
        if not (added or removed or recounted):
            print(f"  Findings are IDENTICAL under both classifiers ({len(current)} "
                  "fingerprints), so no fact is unreviewed here -- only the stamp")
            print("  is stale. Repair it with:")
            print(f"    python3 {Path(__file__).name} --restamp")
        else:
            print(f"  Findings MOVED: added {len(added)}, removed {len(removed)}, "
                  f"recounted {len(recounted)}.")
            for key in added[:REPORT_LIMIT]:
                print(f"  + {key}")
            print("  This is a real re-baseline: every new entry needs its own")
            print("  justification. --restamp will refuse it, by design.")
        return 1
    try:
        baseline = load_baseline_document(document, expected, current)
    except BaselineRefused as exc:
        print(f"propagation leak gate: ABORT -- {exc}")
        return 1

    additions = new_findings(baseline, current)
    if additions:
        print(f"propagation leak gate: ABORT -- {len(additions)} fact(s) not in the propagation baseline:")
        _report(additions, "not shown")
        return 1
    print(
        f"propagation leak gate: clean "
        f"({len(current)} baselined, {len(warnings)} warnings)"
    )
    return 0


def _area_counts(current: dict) -> dict:
    """{top-level dir: fingerprint count}, so no area can hide behind a cap.

    A sorted prefix is alphabetical, so on this repo the first rows are all
    `.claude/` and `plugins/` while 138 of 243 fingerprints sit under
    `q-system/` and never print. The one place a real client fact lands was
    the one place the operator never saw.
    """
    counts: dict = {}
    for key in current:
        area = key[0].split("/", 1)[0]
        counts[area] = counts.get(area, 0) + 1
    return counts


def _report_unarmed(current: dict, warnings: list, baseline_path: Path,
                    document: dict) -> int:
    """The baseline ships empty because arming it is a human review.

    This state is REACHABLE ONLY by an explicitly unstamped committed file. A
    missing or unreadable baseline aborts above, so nothing can fall into
    "not enforcing" by deletion. It prints on every run so it cannot be
    forgotten, and it does not block, because a gate that blocks all 23
    instances on day one gets removed by Friday.
    """
    print("propagation leak gate: NOT ENFORCING -- baseline is not armed")
    print(
        f"  {len(current)} fingerprint(s) in blocking classes, "
        f"{len(warnings)} warning(s)"
    )
    areas = _area_counts(current)
    if areas:
        print(
            "  by area: "
            + ", ".join(f"{area}={areas[area]}" for area in sorted(areas))
        )
    entries = document.get("entries") or []
    if entries:
        print(
            f"  WARNING: {len(entries)} reviewed entry(ies) in this file are "
            "being IGNORED while classifier_sha256 is null"
        )
    _report(
        [
            {"path": key[0], "fact_class": key[1], "line_sha256": key[3]}
            for key in sorted(current)
        ],
        "not shown",
    )
    print(f"  Arm it by writing a per-entry justification into {baseline_path}")
    print("  and stamping classifier_sha256. Until then this reports only.")
    return 0


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Refuse to propagate a fact that is not in the baseline."
    )
    parser.add_argument("--check", action="store_true", help="run the gate")
    parser.add_argument("--repo-root", type=Path, default=GATE_REPO_ROOT)
    parser.add_argument("--baseline", type=Path, default=None)
    parser.add_argument(
        "--restamp",
        action="store_true",
        help="repoint the baseline at the current classifier, ONLY when no "
             "fingerprint moved; refuses otherwise",
    )
    args = parser.parse_args(argv)
    root = args.repo_root.resolve()
    baseline_path = args.baseline or (root / DEFAULT_BASELINE_PATH)
    if args.restamp:
        return _restamp(root, baseline_path)
    if not args.check:
        parser.error("nothing to do: pass --check or --restamp")
    return _check(root, baseline_path)


def _assert_additions_are_justified(added_keys: list, justifications: dict) -> None:
    missing = [
        key for key in added_keys if not str(justifications.get(key) or "").strip()
    ]
    if missing:
        raise BaselineRefused(
            "re-baselining does not bless new content for free; missing a "
            "justification for:\n  " + "\n  ".join(_describe(key) for key in missing)
        )
    unknown = [key for key in justifications if key not in added_keys]
    if unknown:
        raise BaselineRefused(
            "justification given for something that is not newly blessed:\n  "
            + "\n  ".join(_describe(key) for key in sorted(unknown))
        )


if __name__ == "__main__":
    raise SystemExit(main())
