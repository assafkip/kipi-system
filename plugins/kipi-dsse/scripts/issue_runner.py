#!/usr/bin/env python3
"""Portable DSSE issue-runner for the kipi-dsse plugin.

Loads issue specs, enforces scope, records receipts, gates stop. Repo root is
resolved via CLAUDE_PROJECT_DIR (set by Claude Code when hooks/commands run)
with a CWD walk-up fallback for tests and direct invocation. Issues, findings,
and state directories are read from `.prd-os/config.json` when present; when
absent, defaults are used that work for any generic instance.

Subcommands:
  load <issue-id> [--age-override REASON]
                           Load spec, write active-issue state, print JSON summary.
                           Refuses (exit 2, aging list on stderr) while the PRD's oldest
                           work ages (ASK-3826, work_item_age.py). The override is logged.
  status                   Print active issue + receipt state
  scope <path>             Exit 0 if path is in allowed_files (or carve-out), exit 2 otherwise
  gate                     Exit 0 if stop is allowed, exit 2 if gate blocks
  mark <receipt>           REFUSES (exit 2). A receipt is written only by the code
                           that computed it; the error names the verb to run.
  verify                   Run every required_check from the snapshot, store the
                           evidence, write the `verified` receipt if all pass. An
                           issue loaded under contract 2 (ASK-1810) also gets the
                           real path, tests defined vs ran and k-of-N repeats
                           computed and sealed, and a full-suite check refused
  triage                   Recompute in-scope pending/invalid findings, write the
                           `findings_triaged` receipt only when both are zero
  approve                  Flip spec status open -> in-progress; reset stale receipts
  amend --reason STR       Re-snapshot spec scope, clear verified+reviewed receipts, log amendment
  close                    Verify all receipts; flip status=closed; flush amendments to spec footer; clear state
  clear                    Clear active state (for abandoned work)
  allowed-files            Print snapshotted allowed_files as JSON array
  record-review <kind> [--dry]
                           CLAIM a review slot (standard|adversarial) under the cap
                           the diff's size class earns (check_budget.DEPTH).
                           Writes no receipt: the review has not run yet. --dry
                           prints the class and caps and claims nothing.
  complete-review <kind> --verdict STR --evidence-file PATH
                           Record a FINISHED review: hashes the reviewer's own
                           output, seals it to the issue, and writes `reviewed`
                           once EVERY kind has landed. Refuses without a slot,
                           without an artifact, or on an empty one.
  mutant <name> (--revert-change | --file F --anchor TEXT --replacement TEXT)
                           Record one run of the checks against broken code. The runner makes
                           the break itself, in a copy of the tree: it takes the change away,
                           or replaces one text that is in the file exactly once.
  run-step --pr N --repo O/N --checkout PATH
                           Run the spec's `run_step` in the deployed checkout after the
                           merge and write the `ran` receipt. A close before the merge says
                           `after_the_merge: pending` in its receipt instead.
  reopen <issue-id> --reason STR
                           Take a CLOSED issue back to in-progress on a new commit. Every
                           receipt starts empty.

`--state-dir PATH` (before the verb) keeps the state, mutant runs, review artifacts and
receipts in a folder outside the repository. The findings ledger stays where
issue_findings.py writes it: that script is its one writer and has its own path rule.

Behavior contract mirrors the pre-plugin runner at
q-ktlyst/.q-system/scripts/issue-runner.py, with ONE deliberate break (ASK-402):
`mark` used to stamp any receipt and exit 0, so a receipt could be asserted by
code that had computed nothing. It now refuses. Every other subcommand keeps its
exit codes, stderr messages, and stdout JSON.

A caller still on `mark` is BROKEN, not degraded, and that is the point -- the
refusal names its replacement verb. `test_command_files_do_not_call_refused_verbs`
in test_computed_receipts.py holds the shipped command markdown to the same line.
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import importlib.util
import json
import os
import re
import shlex
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from concurrency import ConcurrencyError, assert_no_active_prd  # noqa: E402
import runtime_receipt  # noqa: E402
import check_budget  # noqa: E402
import ticket_passes  # noqa: E402
import ledger_fragments  # noqa: E402
import work_item_age  # noqa: E402
import review_cap_grants  # noqa: E402
import review_discipline  # noqa: E402
import tree_copy  # noqa: E402
import issue_findings  # noqa: E402
import same_fault  # noqa: E402


RECEIPT_FIELDS = ("verified", "reviewed", "findings_triaged")
REVIEW_KINDS = ("standard", "adversarial")
# The fourth receipt (ASK-3829), needed only when the spec declares `run_step`. The three above
# prove the build. Nothing in code proved the merged thing was ever run where it is used, so
# BUILT was read as done. It is not in RECEIPT_FIELDS because the stop gate reads that list, and
# a session cannot finish a step that waits for a merge.
RAN_FIELD = "ran"
# receipts-ledger-check.py's rule, word for word. The proof of a run holds its command, and that
# gate refuses such a path in a public repo. test_run_receipt.py holds the two equal.
ABS_PATH_RE = re.compile(r"(^|[\s='\"(:])[/~]")
# The per-kind caps live in check_budget.DEPTH, keyed by the diff's ASK-1749 size class
# (ASK-3827). They were one fixed {"standard": 2, "adversarial": 1} for every issue.
#
# THE CAP OVERRIDE IS NOT AN ENV VAR AND NOT A FOUNDER COMMAND (ASK-6627, founder 2026-12-15).
# ISSUE_ALLOW_REVIEW_REPEAT=1 was set from the agent's own shell, so any agent could skip the
# cap it was bound by. A root-owned record fixed that and put a privileged command on the
# founder for every PR, which he refused ("overkill"). Extra rounds now come from a grant written by the
# decision run (q-system/.q-system/scripts/review-cap-decide.py) and read here through
# review_cap_grants.read_grant. The reader is a module attribute so a test can point it at a
# fixture ledger; no env var reaches it.
_grant_reader = review_cap_grants.read_grant
# The ledger the refusal text checks to know whether the decision run would refuse. A test
# that points _grant_reader at a fixture ledger points this at the same file.
_grant_ledger = ""

CONFIG_RELPATH = ".prd-os/config.json"
DEFAULT_ISSUES_DIR = ".prd-os/issues"
DEFAULT_FINDINGS_SUBDIR = "findings"
DEFAULT_STATE_DIR = ".claude/state"
DEFAULT_RECEIPTS_PATH = ".prd-os/receipts.jsonl"


# ---------------------------------------------------------------------------
# Repo root + config resolution
# ---------------------------------------------------------------------------


def _resolve_repo_root(cli_override: str | None) -> Path:
    """Locate the host repo. Priority: --repo-root, CLAUDE_PROJECT_DIR, CWD walk-up."""
    if cli_override:
        return Path(cli_override).resolve()
    env = os.environ.get("CLAUDE_PROJECT_DIR")
    if env:
        candidate = Path(env).resolve()
        if candidate.is_dir():
            return candidate
    start = Path.cwd().resolve()
    for candidate in (start, *start.parents):
        if (candidate / ".git").exists() or (candidate / CONFIG_RELPATH).is_file():
            return candidate
    return start


class Paths:
    def __init__(self, repo_root: Path, external_state: str | None = None):
        self.repo_root = repo_root
        cfg = self._load_config(repo_root)
        self.issues_dir = repo_root / cfg.get("issues_dir", DEFAULT_ISSUES_DIR)
        findings_override = cfg.get("findings_dir")
        if findings_override:
            # When a shared findings_dir is configured (e.g. `.prd-os/findings`
            # that also holds PRD findings), keep issue findings under an
            # `/issue/` subdir so the two types don't collide.
            self.findings_dir = repo_root / findings_override / "issue"
        else:
            self.findings_dir = self.issues_dir / DEFAULT_FINDINGS_SUBDIR
        state_dir = repo_root / cfg.get("state_dir", DEFAULT_STATE_DIR)
        self.state_path = state_dir / "active-issue.json"
        self.active_prd_state_path = state_dir / "active-prd.json"
        self.receipts_path = repo_root / cfg.get("receipts_path", DEFAULT_RECEIPTS_PATH)
        # What the repo closed so far. It stays the repo's own when the state is kept outside, or
        # the age gate finds an empty box there and lets every start through (PR #1806).
        self.history_path = self.receipts_path
        self.reviews_dir = repo_root / REVIEW_ARTIFACT_PATHS[0]
        self.outside = external_state is not None
        if external_state is not None:
            # ASK-3829: the worker's tree is removed when its run ends, and a receipt committed
            # after the reviewer's approval moves the head that approval was given for. Kept
            # outside, both survive and the head stays put.
            box = Path(external_state).expanduser().resolve()
            root = Path(repo_root).resolve()
            if box == root or root in box.parents:
                raise ValueError(f"--state-dir {box} is inside {root}; it must be outside the repository")
            self.state_path = box / "active-issue.json"
            self.active_prd_state_path = box / "active-prd.json"
            self.receipts_path = box / "receipts.jsonl"
            self.reviews_dir = box / "reviews"

    @staticmethod
    def _load_config(repo_root: Path) -> dict:
        path = repo_root / CONFIG_RELPATH
        if not path.is_file():
            return {}
        try:
            data = json.loads(path.read_text())
        except (json.JSONDecodeError, OSError):
            return {}
        return data if isinstance(data, dict) else {}


# ---------------------------------------------------------------------------
# Spec parsing (minimal YAML frontmatter — no external deps)
# ---------------------------------------------------------------------------


def _parse_frontmatter(text: str) -> dict:
    if not text.startswith("---"):
        raise ValueError("spec missing YAML frontmatter")
    end = text.find("\n---", 3)
    if end == -1:
        raise ValueError("spec frontmatter not closed with ---")
    block = text[3:end].strip("\n")
    return _parse_yaml_block(block)


# Marker contract: issue specs must be generated by prd_split.py. The
# marker's position (first non-empty line after frontmatter) and format
# are enforced here; see prd-os/scripts/prd_split.py for the emitter.
MARKER_RE = re.compile(
    r"<!--\s+generated-by:\s+prd_split\.py\s+"
    r"prd=(?P<prd>\S+)\s+finding=(?P<finding>\S+)\s+at=(?P<at>\S+)\s+-->"
)


def _require_marker(text: str) -> str | None:
    """Return None if the spec carries a conforming marker, else an error string."""
    if not text.startswith("---"):
        return "issue spec rejected: missing frontmatter"
    end = text.find("\n---", 3)
    if end == -1:
        return "issue spec rejected: frontmatter not closed"
    body = text[end + len("\n---"):]
    for line in body.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if MARKER_RE.fullmatch(stripped):
            return None
        return (
            "issue spec rejected: marker not generated by prd_split.py. "
            "Delete the spec and re-run /prd-split to regenerate it."
        )
    return (
        "issue spec rejected: empty body; expected generated-by marker "
        "from prd_split.py"
    )


def _parse_yaml_block(block: str) -> dict:
    result: dict = {}
    current_key: str | None = None
    for raw in block.splitlines():
        line = raw.rstrip()
        if not line or line.lstrip().startswith("#"):
            continue
        if line.startswith("  - "):
            if current_key is None:
                raise ValueError("list item without key: " + raw)
            result.setdefault(current_key, []).append(line[4:].strip())
            continue
        if ":" not in line:
            raise ValueError("cannot parse line: " + raw)
        key, _, value = line.partition(":")
        key = key.strip()
        value = value.strip()
        if value == "":
            result[key] = []
            current_key = key
        elif value == "[]":
            result[key] = []
            current_key = None
        else:
            result[key] = value
            current_key = None
    return result


def _decode_bypass_check(value: str) -> str:
    """Turn a frontmatter bypass_check scalar into an sh-VALID shell command.

    prd_split serializes bypass_check via json.dumps (prd_split.py), so the
    stored value is a JSON flow scalar. Decode it SYMMETRICALLY with json.loads
    so nested double quotes (\\") unescape into a real command. The old code
    stripped ONE outer pair WITHOUT unescaping, leaving literal backslashes
    that died with "syntax error near unexpected token" under /bin/sh whenever
    a bypass_check used nested " (sp-8e9a12b8, 2026-06-28).

    Single-quoted / bare values (hand-authored, or a command ending in a
    legitimate 'quoted arg') are NOT JSON; strip one balanced single-quote pair
    only, preserving inner/trailing quotes (sp gate-truncation, 2026-06-23).
    """
    value = (value or "").strip()
    if len(value) >= 2 and value[0] == '"' and value[-1] == '"':
        try:
            return json.loads(value)
        except ValueError:
            return value[1:-1]
    if len(value) >= 2 and value[0] == value[-1] and value[0] == "'":
        return value[1:-1]
    return value


def _load_spec(paths: Paths, issue_id: str) -> tuple[Path, dict, str]:
    candidates = [
        paths.issues_dir / f"{issue_id}.md",
        paths.issues_dir / issue_id,
    ]
    for path in candidates:
        if path.is_file():
            text = path.read_text()
            return path, _parse_frontmatter(text), text
    raise FileNotFoundError(f"issue spec not found for id={issue_id!r}")


# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------


def _read_state(paths: Paths) -> dict:
    if not paths.state_path.exists():
        return _empty_state()
    try:
        return _migrate_state(json.loads(paths.state_path.read_text()))
    except json.JSONDecodeError:
        return _empty_state()


def _findings_path(paths: Paths, issue_id: str) -> Path:
    return paths.findings_dir / f"{issue_id}-findings.jsonl"


def _count_in_scope_pending(paths: Paths, issue_id: str) -> tuple[int, list[str]]:
    path = _findings_path(paths, issue_id)
    if not path.is_file():
        return 0, []
    pending = 0
    bad: list[str] = []
    with path.open() as fh:
        for lineno, raw in enumerate(fh, start=1):
            line = raw.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError as exc:
                bad.append(f"{path.name}:{lineno}: invalid JSON ({exc})")
                continue
            if not isinstance(rec, dict):
                bad.append(f"{path.name}:{lineno}: not an object")
                continue
            if rec.get("out_of_scope"):
                continue
            disp = rec.get("disposition")
            if disp == "pending":
                pending += 1
            elif disp == "accepted":
                message = same_fault.unanswered(paths.repo_root, rec, path)
                if message:
                    bad.append(f"{rec.get('id', '?')}: {message}")
            elif disp in ("rejected", "deferred"):
                rationale = rec.get("rationale")
                if not isinstance(rationale, str) or not rationale.strip():
                    bad.append(
                        f"{rec.get('id', '?')}: disposition={disp!r} missing rationale"
                    )
    return pending, bad


def _empty_state() -> dict:
    return {
        "issue_id": None,
        "loaded_at": None,
        "spec_path": None,
        "receipts": {k: None for k in RECEIPT_FIELDS},
        "review_rounds": {k: 0 for k in REVIEW_KINDS},
        "allowed_files_snapshot": [],
        "required_checks_snapshot": [],
        "disallowed_files_snapshot": [],
        "amendments": [],
    }


def _migrate_state(state: dict) -> dict:
    if "review_rounds" not in state:
        state["review_rounds"] = {k: 0 for k in REVIEW_KINDS}
    else:
        for k in REVIEW_KINDS:
            state["review_rounds"].setdefault(k, 0)
    state.setdefault("allowed_files_snapshot", [])
    state.setdefault("required_checks_snapshot", [])
    state.setdefault("disallowed_files_snapshot", [])
    state.setdefault("amendments", [])
    return state


def _write_state(paths: Paths, state: dict) -> None:
    paths.state_path.parent.mkdir(parents=True, exist_ok=True)
    paths.state_path.write_text(json.dumps(state, indent=2) + "\n")


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _worktree_tree(repo_root: Path, exclude: tuple = ()) -> str | None:
    """The git tree id of the working tree as it is now: tracked files with their current
    bytes plus untracked ones, .gitignore honoured. None when git cannot answer.
    `exclude` paths are dropped from the throwaway index, so they never move the id.

    why (ASK-5146): close carried a verification of older code. On chief PR #452 verify last
    ran at 03ce0739, the round 4 fold changed chief/hooks/audio_deny.py, and close at 05a1f17b
    kept the 03ce0739 receipt. A HEAD sha cannot catch that honestly, because the normal order
    is edit, verify, commit, close: the commit moves HEAD without changing a byte. A tree of
    the working CONTENT can. Built in a throwaway index (a copy of the real one, so stat data
    keeps it fast); the real index is never written."""
    import shutil
    import tempfile

    def git(*args, env=None):
        return subprocess.run(["git", *args], cwd=str(repo_root), capture_output=True,
                              text=True, env=env)

    r = git("rev-parse", "--git-path", "index")
    if r.returncode != 0:
        return None
    real_index = Path(r.stdout.strip())
    if not real_index.is_absolute():
        real_index = repo_root / real_index
    with tempfile.TemporaryDirectory() as tmp:
        idx = Path(tmp) / "index"
        if real_index.is_file():
            shutil.copyfile(real_index, idx)
        env = {**os.environ, "GIT_INDEX_FILE": str(idx)}
        # In a lean tree a plain add refuses a new file on a hidden path (ASK-7790), and
        # None here means the drift check is skipped.
        if git("add", "-A", "--sparse", env=env).returncode != 0:
            return None
        for gone in exclude:
            if git("rm", "-r", "--cached", "--ignore-unmatch", "-q", "--", gone, env=env).returncode != 0:
                return None
        w = git("write-tree", env=env)
    tree = w.stdout.strip()
    return tree if w.returncode == 0 and re.fullmatch(r"[0-9a-f]{40}", tree) else None


# Review artifacts are the review's own output, not the work it reads. Measured 2026-12-15 on a
# real round: complete-review wrote .prd-os/reviews/<issue>-standard.md, and the very next
# cap-evidence reported delta=true with no code changed, so "no new delta" could never be
# true after a completed round and the gate's no-change refusal never fired for issues.
REVIEW_ARTIFACT_PATHS = (".prd-os/reviews",)


def _review_tree(paths: Paths) -> str | None:
    """The tree a review round reads and a grant is bound to: the working tree minus the
    review artifacts and the findings ledger (both are the review's output; the ledger is
    ignored by *.jsonl in this repo but a configured findings_dir need not be). Close still
    uses _worktree_tree, where an artifact is part of the work."""
    gone = list(REVIEW_ARTIFACT_PATHS)
    try:
        gone.append(str(Path(paths.findings_dir).relative_to(paths.repo_root)))
    except ValueError:
        pass
    return _worktree_tree(paths.repo_root, exclude=tuple(gone))


def _verified_tree_drift(paths: Paths, state: dict) -> list[str] | None:
    """Allowed paths whose bytes differ from the tree the verified receipt checked.
    None when there is nothing to compare: no verified_tree (a receipt from before
    ASK-5146) or git could not build the current tree."""
    then = state.get("verified_tree")
    if not then:
        return None
    now = _worktree_tree(paths.repo_root)
    if not now:
        return None
    if now == then:
        return []
    return _allowed_drift(paths, then, now, list(state.get("allowed_files_snapshot") or []))


def _allowed_drift(paths: Paths, then: str, now: str, allowed: list[str]) -> list[str] | None:
    """Allowed paths that differ between two trees. None when git cannot compare them."""
    r = subprocess.run(["git", "diff", "--name-only", "--no-renames", "-z", then, now],
                       cwd=str(paths.repo_root), capture_output=True, text=True)
    if r.returncode != 0:
        return None

    def version_only(p: str) -> bool:
        # PR #1171 round 1, major: lefthook's plugin-version-bump --fix rewrites an allowed
        # plugin.json in the very commit that follows verify, so without this every plugin
        # issue refused close in the normal order. Only the "version" key is forgiven; any
        # other manifest edit (a new hook) is code and still refuses.
        if not _PLUGIN_MANIFEST.match(p):
            return False
        blobs = []
        for tree in (then, now):
            b = subprocess.run(["git", "show", f"{tree}:{p}"], cwd=str(paths.repo_root),
                               capture_output=True, text=True)
            try:
                d = json.loads(b.stdout) if b.returncode == 0 else None
            except ValueError:
                d = None
            if not isinstance(d, dict):
                return False
            d.pop("version", None)
            blobs.append(d)
        return blobs[0] == blobs[1]

    return sorted(p for p in r.stdout.split("\0")
                  if p and not _runner_owned(paths, p) and any(_match(pat, p) for pat in allowed)
                  and not version_only(p))


def _git_head_sha(repo_root: Path) -> str | None:
    """Return the current HEAD sha, or None if the tree has no commit yet."""
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError:
        return None
    if result.returncode != 0:
        return None
    sha = result.stdout.strip()
    return sha or None


def _extract_marker_fields(text: str) -> dict[str, str] | None:
    """Return {prd_id, finding_id, at} from the spec's generated-by marker."""
    if not text.startswith("---"):
        return None
    end = text.find("\n---", 3)
    if end == -1:
        return None
    body = text[end + len("\n---"):]
    for line in body.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        m = MARKER_RE.fullmatch(stripped)
        if m is None:
            return None
        return {
            "prd_id": m.group("prd"),
            "finding_id": m.group("finding"),
            "marker_at": m.group("at"),
        }
    return None


def _version_key(name: str) -> tuple:
    try:
        return tuple(int(piece) for piece in name.split("."))
    except ValueError:
        return (-1,)


def _prd_os_scripts_dir(repo_root: Path) -> Path | None:
    """Where prd-os's scripts are, for the imports close makes. None when no layout has them.

    Scar sp-93f41220 (chief, 2026-10-29): gate registration looked only in
    <repo>/plugins/prd-os/scripts. chief has no plugins/ dir, so every close there died with
    "No module named prd_runner" and two were finished by hand with a PYTHONPATH. The runner
    knows where it is installed, and prd-os sits beside it in every layout:
      source and marketplace clone   plugins/kipi-dsse/scripts -> plugins/prd-os/scripts
      install cache                  cache/<mkt>/kipi-dsse/<ver>/scripts
                                       -> cache/<mkt>/prd-os/<highest ver with prd_runner>/scripts
    The repo's own copy is tried first, so kipi-system closes against the prd-os it is changing."""
    here = Path(__file__).resolve()
    candidates = [Path(repo_root) / "plugins" / "prd-os" / "scripts"]
    if len(here.parents) > 2:
        candidates.append(here.parents[2] / "prd-os" / "scripts")
    if len(here.parents) > 3 and (here.parents[3] / "prd-os").is_dir():
        versions = sorted((d for d in (here.parents[3] / "prd-os").iterdir() if d.is_dir()),
                          key=lambda d: _version_key(d.name), reverse=True)
        candidates.extend(d / "scripts" for d in versions)
    for candidate in candidates:
        if (candidate / "prd_runner.py").is_file():
            return candidate
    return None


def _use_prd_os(repo_root: Path) -> None:
    """Put prd-os's scripts first on sys.path. When no layout has them, sys.path is left alone,
    so the import that follows still fails with Python's own "No module named" line."""
    found = _prd_os_scripts_dir(repo_root)
    if found is not None:
        sys.path.insert(0, str(found))


def _closed_finding_class(paths: "Paths", prd_id: str, finding_id: str) -> str | None:
    """The `finding_class` of the PRD finding this close settles, or None.

    ASK-1968: a receipt read alone could not say what kind of problem its work
    fixed (81 of 100 abstained). Only a value on findings_writer's closed list
    is returned, because the receipt lands in a public ledger and its gate
    refuses anything else. The list is imported, not restated. A missing
    findings file (Linear-split issues, a worktree without .prd-os/findings)
    means no class, never a refused close: the field is optional.
    """
    try:
        _use_prd_os(paths.repo_root)
        from findings_writer import FINDING_CLASSES
    except ImportError:
        return None
    cfg = Paths._load_config(paths.repo_root)
    path = paths.repo_root / cfg.get("findings_dir", ".prd-os/findings") / f"{prd_id}-findings.jsonl"
    if not path.is_file():
        return None
    for raw in path.read_text().splitlines():
        try:
            rec = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if isinstance(rec, dict) and rec.get("id") == finding_id:
            value = rec.get("finding_class")
            return value if value in FINDING_CLASSES else None
    return None


def _append_receipt(path: Path, entry: dict) -> Path:
    """One receipt, one fragment file (ASK-3829). Every close used to append to the one tracked
    receipts.jsonl, so two parallel closes conflicted on GitHub every time. The bytes per row are
    unchanged; ledger_fragments decides the file."""
    return ledger_fragments.append_line(path, json.dumps(entry, sort_keys=True), kind="receipt")


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


def _validate_deliverables_count(fm: dict) -> int | None:
    """Deliverable-count lock (prd-fable-discipline-2026-07-04): None when the
    spec has no `deliverables_count` (every pre-lock spec closes under the old
    rules, check skipped entirely); the int when present. A malformed value
    (non-integer, < 1) raises at LOAD so the defect surfaces at issue-start,
    never as a surprise refusal at closeout."""
    if "deliverables_count" not in fm:
        return None
    raw = fm.get("deliverables_count")
    # present-but-empty (`deliverables_count:`) and quoted values are
    # malformed, not absent: only an ABSENT key opts a spec out of the lock,
    # and the schema says bare integer (a quoted "2" is a string)
    text = str(raw).strip() if not isinstance(raw, list) else ""
    if not text.isdigit() or int(text) < 1:
        raise ValueError(
            f"deliverables_count must be a bare integer >= 1, got {raw!r}. "
            "Fix the spec before /issue-start."
        )
    return int(text)


def _count_checked_deliverables(text: str) -> tuple[int, int]:
    """(checked, listed) checkbox lines in the FIRST '## Deliverables'
    section, top-level boxes only. One section, column-0 boxes: an indented
    nested subtask or a second injected Deliverables section must not be able
    to satisfy the locked count (codex major, dsse-deliverable-count-lock).
    (0, 0) when the section is absent."""
    in_section = False
    section_seen = False
    checked = listed = 0
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("## "):
            if in_section:
                break
            if stripped.lower() == "## deliverables" and not section_seen:
                in_section = True
                section_seen = True
            continue
        if not in_section:
            continue
        if line != stripped:
            continue  # indented = nested subtask, not a deliverable
        if stripped.startswith("- [x]") or stripped.startswith("- [X]"):
            checked += 1
            listed += 1
        elif stripped.startswith("- [ ]"):
            listed += 1
    return checked, listed


def _depends_on(fm: dict) -> list[str]:
    """Issue ids a spec lists in depends_on. prd_split writes `[a, b]` inline;
    a hand-written block list parses to a list already. No key, or `[]`: none."""
    raw = fm.get("depends_on") or []
    if isinstance(raw, str):
        raw = raw.strip()
        if raw.startswith("[") and raw.endswith("]"):
            raw = raw[1:-1].split(",")
        else:
            raw = [raw]
    return [x.strip() for x in raw if x.strip()]


def _dependency_refusal(paths: Paths, issue_id: str, fm: dict) -> str | None:
    """ASK-4233: why this start must be refused, or None.

    why: prd_split dropped depends_on, so an out-of-order spec started without
    a word (sp-e37fa02c). A listed issue that has no spec is refused with its
    own message, never read as closed: a typo must not open the gate.
    """
    not_closed, missing = [], []
    for dep in _depends_on(fm):
        try:
            _, dep_fm, _ = _load_spec(paths, dep)
        except FileNotFoundError:
            missing.append(dep)
            continue
        if (dep_fm.get("status") or "").strip() != "closed":
            not_closed.append(dep)
    if missing:
        return (f"cannot start {issue_id}: depends_on names {', '.join(missing)}, "
                "which has no spec in the issues dir")
    if not_closed:
        return (f"cannot start {issue_id}: depends_on {', '.join(not_closed)} "
                "is not closed yet")
    return None


def _run_step(fm: dict) -> str | None:
    """The spec's `run_step` command, or None. prd_split writes it with json.dumps."""
    raw = fm.get("run_step")
    return (_decode_bypass_check(raw).strip() or None) if isinstance(raw, str) else None


def _run_step_problem(fm: dict, held: str | None = None) -> str | None:
    """ASK-4947: ASK-7444 and ASK-7470 declared a step that reads ~/.config, and only the commit of
    the proof, after the merge, refused it. So a new step is refused while the order can still change.

    `held` is the step the order already runs under, and that one stays. The first version refused
    it too, and `load` then failed on ASK-7822 and ASK-7844, both in progress (PR 1595 round 5)."""
    step = _run_step(fm)
    if step and step != held and ABS_PATH_RE.search(step):
        return (f"run_step holds an absolute or home path ({step!r}). Its proof goes into a public "
                "ledger that refuses one. Read the thing through a script of this repo, then "
                "`issue_runner.py amend`")
    return None


def _spec_fields_problem(paths: Paths, fm: dict, held: str | None = None) -> str | None:
    return _run_step_problem(fm, held) or _new_files_problem(paths, fm)


def _new_files_problem(paths: Paths, fm: dict) -> str | None:
    """ASK-3829: a spec that marks its new files has every other allowed file checked for being
    real. One plan named 62 new files and nothing said so, so a typo in a path and a file to be
    created read the same. A spec without the key keeps the old rule."""
    if "new_files" not in fm:
        return None
    new = fm.get("new_files") or []
    allowed = fm.get("allowed_files") or []
    problems = []
    outside = [n for n in new if not any(_match(pat, n) for pat in allowed)]
    if outside:
        problems.append(f"new_files names {', '.join(outside)}, which allowed_files does not cover")
    missing = []
    for a in allowed:
        if "*" in a or a in new or (paths.repo_root / a).exists():
            continue
        # A file the change deletes is not on disk and is not a typo: git has seen it.
        seen = subprocess.run(["git", "log", "-1", "--format=%H", "--", a],
                              cwd=str(paths.repo_root), capture_output=True, text=True)
        if not seen.stdout.strip():
            missing.append(a)
    if missing:
        problems.append(f"allowed_files names {', '.join(missing)}, which is not on disk and is not "
                        "marked in new_files. Fix the path, or add it to new_files if this issue "
                        "creates it")
    return "; ".join(problems) or None


def _snapshot_extras(state: dict, fm: dict) -> None:
    """The ASK-3829 spec fields, frozen like allowed_files. One place, because load, approve,
    amend and reopen each take the snapshot and a field one of them forgets is not enforced."""
    state["new_files"] = list(fm.get("new_files") or [])
    state["run_step_snapshot"] = _run_step(fm)
    state["work_order"] = fm.get("work_order") or None


def _order_size_note(paths: Paths, allowed: list[str]) -> str:
    """The order's own changed lines against change-size.py's PR limit, or why uncounted."""
    try:
        env = os.environ.get(check_budget.CLASSIFIER_ENV, "").strip()
        path = Path(env or paths.repo_root / check_budget.CLASSIFIER_RELPATH)
        if not env and not path.is_file():
            path = check_budget._skeleton_classifier()[0]
        if path is None or (base := check_budget.resolve_base(paths.repo_root)[0]) is None:
            raise ValueError("no change-size.py" if path is None else "no diff base resolves")
        spec = importlib.util.spec_from_file_location("kipi_change_size_order", path)
        spec.loader.exec_module(mod := importlib.util.module_from_spec(spec))
        size = mod.pr_size(paths.repo_root, base)
        files = [(p, n) for p, n in size["files"] if any(_match(a, p) for a in allowed)]
        if (lines := sum(n for _, n in files)) <= size["limit"]:
            return ""
        return (f"the files of this order already hold {lines} changed lines against {base}, "
                f"a new PR may have {size['limit']} (tests count): "
                f"{', '.join(f'{p} ({n})' for p, n in files[:5])}. "
                "Cut the order into parts that each work alone before you build on.")
    except Exception as exc:
        return f"the size of this order was not counted: {type(exc).__name__}: {exc}"[:200]


def cmd_load(paths: Paths, args: argparse.Namespace) -> int:
    # Cross-runner concurrency: refuse to load an issue while a non-archived PRD
    # is active. Symmetric with prd-os's prd_runner, which refuses to start a
    # PRD while an issue is active. Reads active-prd.json directly.
    try:
        assert_no_active_prd(
            paths.active_prd_state_path, action=f"load issue {args.issue_id!r}"
        )
    except ConcurrencyError as exc:
        sys.stderr.write(f"{exc}\n")
        return 2
    path, fm, text = _load_spec(paths, args.issue_id)
    err = _require_marker(text)
    if err is not None:
        sys.stderr.write(err + "\n")
        return 2
    allowed = fm.get("allowed_files", []) or []
    checks = fm.get("required_checks", []) or []
    disallowed = fm.get("disallowed_files", []) or []
    reviews = fm.get("required_reviews", [])
    try:
        deliverables_count = _validate_deliverables_count(fm)
    except ValueError as exc:
        sys.stderr.write(f"cannot load {args.issue_id}: {exc}\n")
        return 2
    started = (fm.get("status") or "").strip() == "in-progress"
    files_err = _spec_fields_problem(paths, fm, _run_step(fm) if started else None)
    if files_err is not None:
        sys.stderr.write(f"cannot load {args.issue_id}: {files_err}.\n")
        return 2
    dep_err = _dependency_refusal(paths, fm.get("id", args.issue_id), fm)
    if dep_err is not None:
        sys.stderr.write(dep_err + "\n")
        return 2
    if _age_gate_refuses(paths, fm.get("id", args.issue_id), getattr(args, "age_override", None)):
        return 2
    state = {
        "issue_id": fm.get("id", args.issue_id),
        "loaded_at": _now_iso(),
        "spec_path": str(path.relative_to(paths.repo_root)),
        "receipts": {k: None for k in RECEIPT_FIELDS},
        "review_rounds": {k: 0 for k in REVIEW_KINDS},
        "allowed_files_snapshot": list(allowed),
        "required_checks_snapshot": list(checks),
        "disallowed_files_snapshot": list(disallowed),
        "deliverables_count_snapshot": deliverables_count,
        "amendments": [],
        # ASK-1810: an issue is held to the contract in force when it was LOADED.
        "verify_contract": VERIFY_CONTRACT,
    }
    _snapshot_extras(state, fm)
    _write_state(paths, state)
    note = _order_size_note(paths, allowed)
    if note:
        sys.stderr.write(f"size: {note}\n")
    print(json.dumps({
        "loaded": state["issue_id"],
        "spec_path": state["spec_path"],
        "title": fm.get("title", ""),
        "priority": fm.get("priority", ""),
        "allowed_files": allowed,
        "required_checks": checks,
        "required_reviews": reviews,
        # The scope hook and the Stop gate read the repo's own state folder. With the state
        # outside they see no issue and allow everything, so the caller is told (PR #1511).
        **({"session_hooks": "not gated: the scope hook and the Stop gate do not read --state-dir; "
                             "close still refuses a changed path outside allowed_files"}
           if paths.outside else {}),
        **({"size_note": note} if note else {}),
    }, indent=2))
    return 0


def _prd_items(paths: Paths) -> list:
    """Every spec as {id, prd_id, at, status}, read with the runner's own parsers."""
    items = []
    for spec in sorted(paths.issues_dir.glob("*.md")) if paths.issues_dir.is_dir() else []:
        try:
            text = spec.read_text()
            fm = _parse_frontmatter(text)
        except (OSError, ValueError):
            continue
        marker = _extract_marker_fields(text) or {}
        items.append({"id": fm.get("id") or spec.stem, "stem": spec.stem,
                      "prd_id": marker.get("prd_id"),
                      "at": work_item_age._ts(marker.get("marker_at")),
                      "status": str(fm.get("status") or "").strip()})
    return items


def _age_gate_refuses(paths: Paths, issue_id: str, override: str | None) -> bool:
    """ASK-3826: True (and the aging list on stderr) when this start must be refused."""
    if override is not None and not override.strip():
        sys.stderr.write(f"cannot load {issue_id}: {work_item_age.OVERRIDE_FLAG} needs a reason\n")
        return True
    blockers, notes = work_item_age.gate(paths.repo_root, paths.history_path,
                                         _prd_items(paths), issue_id, paths.issues_dir)
    for note in notes:
        sys.stderr.write(note + "\n")
    if not blockers:
        return False
    listing = "".join(f"  - {b}\n" for b in blockers)
    if override is None:
        sys.stderr.write(
            f"cannot start {issue_id}: its PRD's oldest work comes first (ASK-3826). Aging list:\n"
            f"{listing}Finish the started items first, and promote each named spillover row to "
            f"a Linear issue (`spillover-promote.py <id>`). For an item that is obsolete, rerun "
            f"with {work_item_age.OVERRIDE_FLAG} REASON; every use is logged.\n")
        return True
    try:
        ledger = work_item_age.record_override(paths.repo_root, issue_id, override.strip(),
                                               blockers, _now_iso())
    except OSError as exc:
        sys.stderr.write(f"cannot load {issue_id}: the override could not be logged ({exc}), "
                         "and an unlogged override is a silent bypass\n")
        return True
    sys.stderr.write(f"age gate OVERRIDDEN for {issue_id} ({override.strip()}); logged to "
                     f"{ledger}. Aging list:\n{listing}")
    return False


def cmd_status(paths: Paths, args: argparse.Namespace) -> int:
    state = _read_state(paths)
    print(json.dumps(state, indent=2))
    return 0


def _workflow_control_plane_paths(state: dict) -> set[str]:
    """Paths the DSSE workflow itself needs Claude to Edit while an issue is loaded.

    Only the active issue's own spec file. The state file is intentionally NOT
    here: it holds receipts and would allow synthetic receipts or silent
    deactivation if editable. The runner writes state via write_text from
    Python, which never passes through the Edit/Write tool scope check.
    """
    paths: set[str] = set()
    spec = state.get("spec_path")
    if spec:
        paths.add(_normalize_path(spec, None))
    return paths


def cmd_scope(paths: Paths, args: argparse.Namespace) -> int:
    state = _read_state(paths)
    issue_id = state.get("issue_id")
    if not issue_id:
        return 0
    target_rel = _normalize_path(args.path, paths.repo_root)
    if target_rel in _workflow_control_plane_paths(state):
        return 0
    _, fm, _ = _load_spec(paths, issue_id)
    allowed = fm.get("allowed_files", []) or []
    disallowed = fm.get("disallowed_files", []) or []
    if any(_match(pat, target_rel) for pat in disallowed):
        sys.stderr.write(
            f"DSSE scope deny: {target_rel} matched disallowed in {issue_id}\n"
        )
        return 2
    if not allowed:
        sys.stderr.write(
            "DSSE scope block: "
            f"allowed_files is empty for {issue_id} — no edits permitted "
            "outside the active spec (control-plane carve-out). "
            f"Widen allowed_files in {state.get('spec_path')} first, "
            "or set ISSUE_GATE_OFF=1.\n"
        )
        return 2
    if any(_match(pat, target_rel) for pat in allowed):
        return 0
    sys.stderr.write(
        "DSSE scope block: "
        f"{target_rel} is not in allowed_files for {issue_id}. "
        f"Update {state.get('spec_path')} first or set ISSUE_GATE_OFF=1.\n"
    )
    return 2


def _record_gate_bypass(paths: Paths, env_name: str) -> None:
    """Every override leaves a countable row (the linear-bypass pattern).

    ISSUE_GATE_OFF is agent-settable, which breaks the fleet's own "an agent
    cannot set it for itself" principle. A process cannot make its own env
    un-settable, so the honest fallback is to make each use visible rather
    than silent.
    """
    try:
        state = _read_state(paths)
        ledger = paths.repo_root / ".prd-os/gate-bypasses.jsonl"
        ledger.parent.mkdir(parents=True, exist_ok=True)
        with ledger.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({
                "env": env_name,
                "issue_id": state.get("issue_id"),
                "at": _now_iso(),
            }, sort_keys=True) + "\n")
    except OSError as exc:  # never let bookkeeping break the gate itself
        sys.stderr.write(f"warning: could not record gate bypass: {exc}\n")


def cmd_gate(paths: Paths, args: argparse.Namespace) -> int:
    if os.environ.get("ISSUE_GATE_OFF") == "1":
        _record_gate_bypass(paths, "ISSUE_GATE_OFF")
        return 0
    state = _read_state(paths)
    issue_id = state.get("issue_id")
    if not issue_id:
        return 0
    try:
        _, fm, _ = _load_spec(paths, issue_id)
    except FileNotFoundError:
        return 0
    status = (fm.get("status") or "").strip()
    if status in ("open", "closed"):
        return 0
    receipts = state.get("receipts", {})
    missing = [k for k in RECEIPT_FIELDS if not receipts.get(k)]
    if missing:
        sys.stderr.write(
            "DSSE stop gate: active issue "
            f"{issue_id} has missing receipts: {', '.join(missing)}. "
            "Run /issue-verify, /issue-review, /issue-closeout. "
            "Override with ISSUE_GATE_OFF=1.\n"
        )
        return 2
    pending, bad = _count_in_scope_pending(paths, issue_id)
    if pending or bad:
        msgs = []
        if pending:
            msgs.append(f"{pending} in-scope finding(s) still pending")
        if bad:
            msgs.append(f"{len(bad)} finding(s) with invalid disposition: {bad[:3]}")
        sys.stderr.write(
            "DSSE stop gate: active issue "
            f"{issue_id} cannot close: {'; '.join(msgs)}. "
            "Run /issue-closeout to triage. Override with ISSUE_GATE_OFF=1.\n"
        )
        return 2
    return 0


COMPUTING_VERB = {
    "verified": "verify",
    "findings_triaged": "triage",
    "reviewed": "complete-review <kind> --verdict <v> --evidence-file <path>",
    RAN_FIELD: "run-step --pr <n> --repo <owner/name> --checkout <deployed checkout>",
}


def _write_receipt(paths: Paths, state: dict, field: str, extra: dict | None = None) -> str:
    """The ONLY writer of a receipt. Callers must have computed the fact first.

    Private on purpose: every caller lives in this module, immediately after
    the code that produced the evidence. There is no CLI verb that reaches it
    without doing the work.
    """
    stamp = _now_iso()
    state["receipts"][field] = stamp
    if extra:
        state.update(extra)
    _write_state(paths, state)
    return stamp


def cmd_mark(paths: Paths, args: argparse.Namespace) -> int:
    """Refuse. Kept as a subcommand so old callers get a teaching error.

    THE CLASS (founder, 2026-08-05): code that RECORDS a claim it never
    COMPUTED. Proven against the shipped runner in a virgin repo -- `mark
    verified`, `mark reviewed`, `mark findings_triaged` each exited 0 with zero
    work done, and the resulting receipts were byte-identical to honest ones.
    A receipt that can be asserted is not a receipt.

    Deleting the subcommand outright would surface as "invalid choice", which
    teaches nothing; this names the verb that computes each field.
    """
    if args.receipt not in COMPUTING_VERB:
        sys.stderr.write(f"unknown receipt: {args.receipt}\n")
        return 2
    verb = COMPUTING_VERB[args.receipt]
    sys.stderr.write(
        f"refusing to mark {args.receipt!r}: a receipt is written only by the "
        f"code that computed it.\n"
        f"Run `issue_runner.py {verb}` -- it does the work and records the "
        f"evidence in the same step.\n"
    )
    return 2


def _evidence_seal(issue_id: str, evidence: list, green: dict | None = None) -> str:
    """A hash binding the `verified` receipt to the evidence that produced it.

    The write path was made honest first (`mark` refuses; verify/triage/
    record-review compute). The STORE stayed plain mutable JSON, so a receipt
    could still be typed straight into `.claude/state/active-issue.json` and
    read back as genuine -- proven 2026-08-05. issue_runner already excluded
    that file from agent-EDITABLE paths for exactly this reason, but the scope
    hook only matches Edit|Write|NotebookEdit, so a Bash heredoc writes it
    unimpeded.

    Seals the CONTENT, not the presence: command, returncode and output hash of
    every check, plus the issue id so a seal cannot be lifted between issues.
    Not a secret-keyed MAC -- anyone who can run this module can recompute it.
    It raises forgery from "edit one field" to "recompute the seal too", and
    pairs with the append-only judgment ledger for the tamper-evident story.
    """
    body = {"issue_id": issue_id,
            "evidence": [{"command": e.get("command"),
                          "returncode": e.get("returncode"),
                          "output_sha256": e.get("output_sha256")}
                         for e in evidence]}
    if green is not None:
        # ASK-1810: the computed green is sealed with the evidence, so an edited count,
        # repeat or real-path list fails close. Absent (contract 1), the payload is
        # byte-identical to before, so every existing seal still verifies.
        body["green"] = green
    payload = json.dumps(body, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _review_seal(issue_id: str, completions: dict) -> str:
    """Bind the `reviewed` receipt to the reviewer ARTIFACTS that produced it.

    Same construction as `_evidence_seal`, for the same reason. `verified` was
    made honest by hashing what the checks actually emitted; `reviewed` kept
    taking the caller's word (`--verdict "APPROVE"`, checked only for
    non-emptiness) and Codex minted a receipt from a fabricated string on PR
    #110 round 6.

    WHAT THIS DOES AND DOES NOT CLAIM -- read before trusting it. It does NOT
    prove a reviewer ran: `complete-review` shares a trust boundary with the
    agent that invokes it, so anyone who can write the artifact can write a
    fake one. Nothing at this layer can close that, and the PRD side does not
    either (`findings_writer.cmd_record_review` restricts --source to an enum
    and then stamps `codex_reviewed_at` with nothing verifying a run).

    What it DOES do is make the receipt a function of a durable artifact
    instead of a typed string, which converts the failure modes that actually
    occur -- an interrupted review, a partial workflow, a mistaken invocation,
    an agent summarising from memory -- from "green receipt" into "no receipt".
    Forgery stops being a typo away and becomes a deliberate act that leaves a
    file behind. That is the same bar `verified` clears, stated honestly.
    """
    payload = json.dumps(
        {"issue_id": issue_id,
         "completions": [{"kind": k,
                          "artifact_sha256": c.get("artifact_sha256"),
                          "artifact_bytes": c.get("artifact_bytes"),
                          "verdict": c.get("verdict")}
                         for k, c in sorted(completions.items())]},
        sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Verify contract 2 (ASK-1810): the green is computed, not typed
# ---------------------------------------------------------------------------
#
# Founder, 2026-09-18: "If the test passes, that's not the answer. The answer is: did the
# test pass, and could you then run it on production and it would pass again every time."
# And: "Ensure that you're not running the 6000 tests that take over ten minutes for every
# single thing." Until this, both were held by habit, and the numbers pasted at closeout
# were typed by hand -- wrong three times in one session on ASK-1796: 66 tests ran a COPY
# of the gate while a reviewer sealed a failing page with the real one; a mid-file
# unittest.main() hid 38 tests, 3 of them failing, behind every "38 OK".
#
# An issue LOADED under contract 2 gets, from verify itself and sealed into the receipt:
#   full suite  -- refused before anything runs (check_budget.full_suite_checks)
#   real path   -- which allowed non-test .py files ran at their tracked path (observer)
#   defined/ran -- AST count of test functions vs the runner's own count
#   repeats     -- k of N, N sized from the first pass against a 20-minute budget
# An issue loaded before contract 2 keeps the old verify (grandfathered by LOAD time, not
# spec date: a date cutoff would have exempted the 25 dc-* specs that produced the scar).

# CONTRACT 3 (ASK-3829), for an issue LOADED under it. A contract 2 issue keeps contract 2.
#   shell cases -- a shell test, or a Python script with its own main, printed at least one case.
#                  "not counted" was the answer for every one of them, so `true` was a green
#   own test    -- only a check that runs a test file the issue owns repeats; a neighbour runs once
#   the break   -- a spec with a `work_order` verifies only with its deliberate break MADE
VERIFY_CONTRACT = 3
# REPEAT_MIN and REPEAT_MAX were 5 and 10 for every issue. They come from the size class
# now (check_budget.DEPTH: S 2, M and L 5, ASK-3827 and ASK-3829). The budget is one number.
REPEAT_BUDGET_S = 1200.0
# Lower-only test seam: min(REPEAT_BUDGET_S, this). Raising it cannot skip the minimum.
REPEAT_BUDGET_ENV = "KIPI_VERIFY_BUDGET_S"
OBSERVER_DIR = Path(__file__).resolve().parent / "real_path_observer"
REAL_PATH_LIMITS = ("it sees Python processes only; a child started with PYTHON* variables "
                    "scrubbed is invisible (its parent's spawn argv still counts); it proves a "
                    "file ran at its production path, not that an assertion depended on it")
GREEN_SHAPE_TEXT = ("presence and shape are checked; a recomputed seal proves verify wrote "
                    "them, not that the runner's own count is true")


def _contract(state: dict) -> int:
    held = state.get("verify_contract")
    return held if isinstance(held, int) and not isinstance(held, bool) else 1


def _is_test_path(rel: str) -> bool:
    p = Path(rel)
    return (p.name.startswith(("test_", "test-")) or p.name == "conftest.py"
            or any(part in ("test", "tests") for part in p.parts[:-1]))


def _check_tokens(command: str) -> list[str]:
    try:
        return shlex.split(command)
    except ValueError:
        return command.split()


def _count_defined(path: Path) -> int:
    """Test functions and methods a runner could collect: `def test*` at module level or in
    any class body. The AST, so a mid-file unittest.main() cannot hide what comes after it."""
    import ast
    tree = ast.parse(path.read_text(encoding="utf-8"))

    # Class bodies at any depth and if/try/with blocks, never a function body: a nested
    # TestCase and an if-guarded test were both missed, so a nested class that never ran
    # passed (ASK-1810 review, finding-12). Counting too many refuses loudly and names both
    # numbers; counting too few passes silently, so recursion is the safe direction.
    def count(stmts) -> int:
        n = 0
        for node in stmts:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                n += node.name.startswith("test")
            elif isinstance(node, ast.ClassDef):
                n += count(node.body)
            elif isinstance(node, ast.If) and "__main__" in ast.unparse(node.test):
                continue  # nothing under the main guard is ever collected (final review of 64d4b38d)
            elif isinstance(node, (ast.If, ast.Try, ast.With, ast.AsyncWith)) or type(node).__name__ == "TryStar":
                for field in ("body", "orelse", "finalbody"):
                    n += count(getattr(node, field, []) or [])
                for h in getattr(node, "handlers", []) or []:
                    n += count(h.body)
        return n
    return count(tree.body)


_UNITTEST_RAN = re.compile(r"^Ran (\d+) tests? in ", re.M)
_UNITTEST_SKIPPED = re.compile(r"skipped=(\d+)")
# pytest 9 adds "3 subtests passed" to the line, and one word per count read that as no summary.
_PYTEST_SUMMARY = re.compile(r"^(?:=+ )?((?:\d+ (?:subtests )?[a-z]+(?:, )?)+) in [\d.]+s", re.M)


def _count_ran(stdout: str, stderr: str) -> tuple[int, int] | None:
    """(ran, skipped) from the runner's own summary, or None when there is none to read.

    unittest writes `Ran N tests in` to STDERR; a test's print() goes to stdout. Reading both
    let a test print "Ran 5 tests in 0.001s" and cover two hidden failing tests (ASK-1810
    review, finding-4). Lines are still summed, because one check can chain two unittest runs.
    pytest writes its summary to stdout; the last one counts."""
    runs = _UNITTEST_RAN.findall(stderr)
    if runs:
        skipped = sum(int(s) for s in _UNITTEST_SKIPPED.findall(stderr))
        ran = sum(int(r) for r in runs)
        return ran - skipped, skipped
    m = _PYTEST_SUMMARY.findall(stdout)
    if m:
        parts = dict((w, int(n)) for n, w in re.findall(r"(\d+) (?!subtests )([a-z]+)", m[-1]))
        ran = sum(parts.get(k, 0) for k in ("passed", "failed", "error", "errors", "xfailed", "xpassed"))
        return ran, parts.get("skipped", 0)
    return None


# What the fleet's own shell tests print per case, read from all 25 of them on 2026-12-22:
# FAIL in 23, PASS in 16, OK in 10, ok in 9, and one that prints only "N passed, N failed".
_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_CASE_LINE = re.compile(r"^[ \t]*\[?(PASSED|PASS|FAILED|FAIL|not ok|OK|ok)\]?(?=[\s:.-]|$).*$", re.M)
_CASE_TALLY = re.compile(r"\b(\d+) pass(?:ed)?\b(?:,? *(\d+) fail(?:ed)?\b)?")


def _shell_cases(stdout: str, stderr: str) -> tuple[int, set[str]]:
    """(cases, failing) from a test that is its own runner. The case lines when it prints any,
    else its last "N passed, N failed" line, else nothing."""
    text = _ANSI.sub("", f"{stdout}\n{stderr}")
    lines = list(_CASE_LINE.finditer(text))
    if lines:
        return len(lines), {m.group(0).strip() for m in lines
                            if m.group(1) in ("FAIL", "FAILED", "not ok")}
    tally = _CASE_TALLY.findall(text)
    if not tally:
        return 0, set()
    passed, failed = int(tally[-1][0]), int(tally[-1][1] or 0)
    return passed + failed, {f"{failed} failed"} if failed else set()


def _runs_a_test_runner(toks: list[str]) -> bool:
    names = [Path(t).name for t in toks]
    if "pytest" in names or "py.test" in names:
        return True
    return any(a == "-m" and b in ("pytest", "unittest") for a, b in zip(toks, toks[1:]))


def _test_files(paths: Paths, toks: list[str], suffixes: tuple = (".py",)) -> list[str]:
    """The test files a check names, as repo-relative paths. A dotted unittest module
    (`tests.test_tool`) counts as its file when that file resolves from the repo root.

    `cd sub && pytest tests/x.py` is how tickets of a repo with a nested project write their
    check, so the words after it resolve from `sub`. Only a folder inside the repo: a cd to a
    copy elsewhere proves the copy, and stays unnamed (refused)."""
    files = []
    if len(toks) > 3 and toks[0] == "cd" and toks[2] == "&&":
        root = paths.repo_root.resolve()
        for t in toks[3:]:
            hit = (root / toks[1] / t.split("::", 1)[0]).resolve()
            rel = hit.relative_to(root).as_posix() if root in hit.parents else ""
            if rel.endswith(suffixes) and _is_test_path(rel) and hit.is_file() and rel not in files:
                files.append(rel)
        return files
    for t in toks:
        base = t.split("::", 1)[0]
        if not base.endswith(".py") and "." in base and "/" not in base and not base.startswith("-"):
            dotted = base.replace(".", "/") + ".py"
            if (paths.repo_root / dotted).is_file() and _is_test_path(dotted):
                base = dotted
        if base.endswith(suffixes) and _is_test_path(base) and (paths.repo_root / base).is_file() \
                and base not in files:
            files.append(base)
    return files


def _unnamed_test_runs(paths: Paths, checks: list[str]) -> list[str]:
    """Checks that start pytest or unittest without naming a test file that resolves from the
    repo root: a directory, `.`, `discover`, a path relative to a `cd`. Their count cannot be
    read, and 'not counted' was the way past defined-vs-ran (ASK-1810 review, finding-5)."""
    return [c for c in checks
            if _runs_a_test_runner(_check_tokens(c)) and not _test_files(paths, _check_tokens(c))]


def _case_files(paths: Paths, command: str) -> list[str]:
    """The test files of a check whose test is its own runner: a shell test, or a Python script
    run by python3. Empty when the check starts pytest or unittest, or names no test file."""
    toks = _check_tokens(command)
    return [] if _runs_a_test_runner(toks) else _test_files(paths, toks, (".py", ".sh"))


def _defined_vs_ran(paths: Paths, command: str, stdout: str, stderr: str,
                    shell_cases: bool = False) -> dict:
    """`shell_cases` is contract 3. ci_reverify.py always counts this way."""
    toks = _check_tokens(command)
    files = _test_files(paths, toks)
    own_runner = _case_files(paths, command) if shell_cases else []
    if own_runner:
        counted = _count_ran(stdout, stderr) or (_shell_cases(stdout, stderr)[0], 0)
        if sum(counted) == 0:
            return {"command": command, "files": own_runner, "ran": 0, "status": "refused",
                    "reason": "0 cases: it printed no PASS, ok, FAIL or 'N passed' line, so "
                              "nothing shows that it tested anything. Print one line per case"}
        if not files:
            return {"command": command, "files": own_runner, "ran": counted[0],
                    "skipped": counted[1], "status": "ok"}
    if not files:
        return {"command": command, "status": "not counted", "reason": "names no Python test file"}
    narrowed = "-k" in toks or any("::" in t for t in toks)
    defined = 0
    for f in files:
        try:
            defined += _count_defined(paths.repo_root / f)
        except (SyntaxError, ValueError, UnicodeDecodeError, OSError) as e:
            return {"command": command, "files": files, "status": "refused",
                    "reason": f"{f} does not parse, so its tests cannot be counted: "
                              f"{type(e).__name__}: {e}"}
    if not own_runner:
        counted = _count_ran(stdout, stderr)
    row = {"command": command, "files": files, "defined": defined, "narrowed": narrowed}
    if counted is None:
        row.update(status="refused", reason="the runner printed no count this could read")
        return row
    ran, skipped = counted
    row.update(ran=ran, skipped=skipped)
    if narrowed:
        row["status"] = "ok" if ran > 0 else "refused"
        if ran == 0:
            row["reason"] = "a narrowed check ran nothing"
    elif ran + skipped < defined:
        row.update(status="refused", reason=f"{defined} defined, {ran} ran, {skipped} skipped: "
                                            f"{defined - ran - skipped} never ran")
    else:
        row["status"] = "ok"
    return row


# ---------------------------------------------------------------------------
# Mutant runs (ASK-2768): a mutant counts only from its own runner output
# ---------------------------------------------------------------------------
#
# Founder test budget, 2026-09-19: one mutant per new decision point. Nothing checked it, so
# every closeout's "N of N mutants killed" was a typed number, the class ASK-1810 removed for
# test counts. The idea, not the code, is ported from the canary check in Anthropic's
# code-modernization plugin (proof_pack.py check_canary, commit c1785e2e).
#
# THE RULE: where mutant runs live and how verify finds them.
#   `issue_runner.py mutant <name>` is the only writer. It makes the break in a copy of the
#   tree, runs every check in the spec snapshot there and stores the raw runner output at
#   <state_dir>/mutants/<issue_id>/<name>.json. verify reads every *.json in that directory
#   and nothing else. The state dir is gitignored, and it is outside allowed_files, so the
#   scope hook refuses an Edit or Write there while the issue is loaded.
#
# Each file becomes one row:
#   caught     a run shows a test failing that verify's clean run of the SAME check did not
#              fail. A test failing in both runs is not the mutant's doing and is not counted.
#   silent     the runner printed a count this could read and no new failure: the tests were
#              shown unable to fail. verify refuses, naming the mutant.
#   not shown  not a run this verb wrote, or no run pairs with a current check that printed a
#              readable count. A typed tally lands here: a claim, never evidence.
# A spec with a `work_order` under contract 3 is the exception to the next line: its break is
# MADE or verify refuses (_break_line, ASK-3829). It is new, so no open spec turns red.
# No caught row and no silent row is a GAP, recorded and sealed but not refused. Measured
# 2026-10-21 before choosing: refusing would have turned 221 of 221 open specs red
# (kipi-system 78, consulting 143), and a gate red on its own population gets switched off.
#
# Limits, said plainly: a file forged in this shape is a deliberate act, the same bar the
# review seal clears. A runner that names no failing test (pytest -rN) reads as silent and is
# refused loudly, which is the safe direction.

MUTANT_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
_UNITTEST_FAIL = re.compile(r"^(?:FAIL|ERROR): (.+)$", re.M)
_PYTEST_FAIL = re.compile(r"^(?:FAILED|ERROR) (\S+)", re.M)
_PYTEST_SUBFAIL = re.compile(r"^SUBFAILED.*? (\S+::\S+)", re.M)   # SUBFAILED[msg] (i=1) f.py::T::test


def _mutant_dir(paths: Paths, issue_id: str) -> Path:
    return paths.state_path.parent / "mutants" / issue_id


def _rel(paths: Paths, p: Path) -> str:
    try:
        return p.relative_to(paths.repo_root).as_posix()
    except ValueError:
        return str(p)


def _failing_tests(stdout: str, stderr: str) -> set[str] | None:
    """The tests a run shows failing, by name, or None when it printed no count to read.

    Same stream split as `_count_ran`: unittest names a failure on STDERR, pytest on stdout,
    so a test's own print() cannot plant a failure name in the stream that is read."""
    if _count_ran(stdout, stderr) is None:
        return None
    if _UNITTEST_RAN.search(stderr):
        return set(_UNITTEST_FAIL.findall(stderr))
    return set(_PYTEST_FAIL.findall(stdout)) | set(_PYTEST_SUBFAIL.findall(stdout))


def _failures(stdout: str, stderr: str, returncode, own_runner: bool,
              reverted: bool) -> set[str] | None:
    """The failures a run shows, by name, or None when it shows nothing readable.

    `own_runner`: the check's clean run printed cases and no pytest or unittest count, so its
    FAIL lines are read (contract 3). `reverted`: the runner took the change away itself, so a
    test that stops on the missing file has failed without the change, which is the claim. 15 of
    the 96 recorded tickets only add files, and a shell test under `set -e` then stops before it
    prints a FAIL line.
    A crash in a break typed by hand still shows nothing: it proves the syntax was wrong."""
    got = _shell_cases(stdout, stderr)[1] if own_runner else _failing_tests(stdout, stderr)
    if not got and reverted:
        return {f"exit {returncode}"} if returncode else set()
    if own_runner and not got and returncode:
        # It failed and named nothing. An empty set here read as "the test passed on broken
        # code", and verify told the builder to strengthen a test that had just gone red.
        return None
    return got


def _mutant_rows(paths: Paths, issue_id: str, clean: dict, shell_cases: bool = False) -> dict:
    """One row per recorded mutant run, judged against verify's own clean outputs."""
    d = _mutant_dir(paths, issue_id)
    own = {c for c, o in clean.items()
           if shell_cases and _case_files(paths, c) and _count_ran(*o) is None}
    clean_fail = {c: _failures(*o, 0, c in own, False) for c, o in clean.items()}
    rows = []
    for f in sorted(d.glob("*.json")) if d.is_dir() else []:
        raw = f.read_bytes()
        row = {"name": f.stem, "file": _rel(paths, f),
               "file_sha256": hashlib.sha256(raw).hexdigest()}
        try:
            record = json.loads(raw)
            runs = record["runs"]
            if not isinstance(runs, list):
                raise TypeError
        except (ValueError, KeyError, TypeError):
            row.update(status="not shown", reason="not a run recorded by `issue_runner.py mutant`")
            rows.append(row)
            continue
        new, readable = set(), False
        for run in runs:
            cmd = run.get("command") if isinstance(run, dict) else None
            if clean_fail.get(cmd) is None:
                continue
            got = _failures(str(run.get("stdout", "")), str(run.get("stderr", "")),
                            run.get("returncode"), cmd in own, bool(record.get("reverted")))
            if got is None:
                continue
            readable = True
            new |= got - clean_fail[cmd]
        if new:
            row.update(status="caught", new_failures=sorted(new))
        elif readable:
            row.update(status="silent", new_failures=[])
        else:
            row.update(status="not shown",
                       reason="no recorded run pairs with a current check that printed a readable count")
        rows.append(row)
    caught = [r["name"] for r in rows if r["status"] == "caught"]
    silent = [r["name"] for r in rows if r["status"] == "silent"]
    if silent:
        status, reason = "refused", f"no new failure from {', '.join(silent)}"
    elif caught:
        status, reason = "ok", f"{len(caught)} mutant run(s) caught: {', '.join(caught)}"
    elif rows:
        # PR #542 review, minor 1: a break that crashes the import stops the runner before it
        # prints a count. Telling that engineer "no mutant run, record one" sent them to redo
        # the step they had just done, so a recorded-but-unshown run is named instead.
        status, reason = "gap", (f"{len(rows)} mutant record(s), none shown by its own runner "
                                 f"output: {', '.join(r['name'] for r in rows)}. A run is shown only "
                                 "when a current check printed a count this can read; a break that "
                                 "stops the runner first (an import crash) shows no failing test. "
                                 "Break a line the tests call with `mutant <name> --file F --anchor "
                                 "TEXT --replacement TEXT`, then verify again")
    else:
        status, reason = "gap", ("no mutant run recorded, so the tests were never shown able to "
                                 "fail. Record one with `issue_runner.py mutant <name> --file F "
                                 "--anchor TEXT --replacement TEXT` or `--revert-change`, then "
                                 "verify again")
    return {"dir": _rel(paths, d), "status": status, "reason": reason, "rows": rows}


_CODE_SUFFIXES = (".py", ".sh", ".js", ".mjs", ".ts", ".tsx", ".jsx")


def _is_code(rel: str) -> bool:
    name = Path(rel).name
    return name.endswith(_CODE_SUFFIXES) or ("." not in name)   # bin/tool has no suffix


def _change_base(paths: Paths, state: dict) -> str | None:
    """The commit this change started from: where the branch left the remote default, else HEAD
    at approve when the repo has no remote default."""
    upstream = _upstream_ref(paths.repo_root)
    if upstream:
        r = subprocess.run(["git", "merge-base", "HEAD", upstream], cwd=str(paths.repo_root),
                           capture_output=True, text=True)
        if r.returncode == 0:
            return r.stdout.strip()
    return (state.get("scope_base") or {}).get("sha")


_TEST_REGISTER = "q-system/.q-system/capability/expected_tests/"


def _new_test_entries(paths: Paths, state: dict, base: str, changed: set[str]) -> set[str]:
    """New register entries that name a test of this same order. Taking one away turns no test red.

    why (ASK-3829): PR 1901 held a test and its entry, and verify asked for a break of the entry. The
    register says which tests have to exist, so a changed, deleted or renamed entry can hide one: with
    any of those in the change, every entry stays code. So does one that is unreadable, not committed
    as it lies here, or that names anything but one test file which this order adds or changes."""
    entries = {p for p in changed if p.startswith(_TEST_REGISTER)}
    if not entries:
        return set()
    root = paths.repo_root
    r = subprocess.run(["git", "diff", "--name-only", "--no-renames", "--diff-filter=A", "-z", base, "HEAD"],
                       cwd=str(root), capture_output=True, text=True)
    dirty = _changed_paths(root, "HEAD")
    if r.returncode != 0 or dirty is None or entries - set(r.stdout.split("\0")):
        return set()
    allowed = list(state.get("allowed_files_snapshot") or [])
    found = set()
    for entry in entries - dirty:
        try:
            pairs = json.loads((root / entry).read_text(encoding="utf-8"), object_pairs_hook=list)
            named = [v for k, v in pairs if k == "path"]
        except (OSError, ValueError, TypeError):
            continue
        if (len(named) == 1 and isinstance(named[0], str) and named[0] in changed and _is_test_path(named[0])
                and (root / named[0]).is_file() and any(_match(pat, named[0]) for pat in allowed)):
            found.add(entry)
    return found


def _changed_break_paths(paths: Paths, state: dict) -> list[str] | None:
    """Every changed file a deliberate break may take away, in or out of allowed_files."""
    base = _change_base(paths, state)
    changed = _changed_paths(paths.repo_root, base) if base else None
    if changed is None:
        return None
    entries = _new_test_entries(paths, state, base, changed)
    return [p for p in sorted(changed)
            if not _runner_owned(paths, p) and p not in entries
            and not _is_test_path(p) and not p.endswith(("_test.py", "_test.sh", "-test.sh", ".md"))
            and not _PLUGIN_MANIFEST.match(p)]


def _changed_code(paths: Paths, state: dict) -> list[str] | None:
    """The changed code a break could target, including code outside allowed_files."""
    changed = _changed_break_paths(paths, state)
    if changed is None:
        return None
    return [p for p in changed if _is_code(p)]


def _change_to_break(paths: Paths, state: dict) -> list[str] | None:
    """The issue's changed files that are not its tests: what a deliberate break breaks. None
    when git cannot say. A test is left out because taking the test away always fails it."""
    changed = _changed_break_paths(paths, state)
    if changed is None:
        return None
    allowed = list(state.get("allowed_files_snapshot") or [])
    return [p for p in changed if any(_match(pat, p) for pat in allowed)]


def _break_line(paths: Paths, state: dict, mutants: dict) -> tuple[str, str | None]:
    """(what the receipt says about the deliberate break, refusal or None) for a work order.

    why (ASK-3829): a mutant gap was recorded and never refused, so an order could promise a
    break and close with a gap. The test has to fail without the change, once, on the record."""
    caught = [r["name"] for r in mutants["rows"] if r["status"] == "caught"]
    if caught:
        return f"made: {', '.join(caught)}", None
    change = _change_to_break(paths, state)
    if change is not None and not any(_is_code(p) for p in change):
        # ASK-4947: code outside allowed_files is not code this order may break, but it is still
        # code. Saying "no code to break" let an order close with a feature that was never broken.
        outside = [p for p in (_changed_code(paths, state) or []) if p not in change]
        if outside:
            return "not made", (
                "the work order's deliberate break is not made: the change holds code outside "
                f"allowed_files ({', '.join(outside)}), so there is no in-scope code to break. "
                "Break the feature's own code with `issue_runner.py mutant <name> --file F "
                "--anchor TEXT --replacement TEXT` after widening allowed_files, or revert the "
                "out-of-scope code.")
        return f"none: the change holds no code to break ({', '.join(change) or 'tests or text only'})", None
    return "not made", (
        "the work order's deliberate break is not made: no recorded run shows a test failing on "
        f"broken code ({mutants['reason']}). Commit the change, then run `issue_runner.py mutant "
        "without-the-change --revert-change`, or `mutant <name> --file F --anchor TEXT --replacement TEXT`.")


# Core pytest option, no plugin and no import (PR #621 review, major 1).
COUNT_FLOOR_OPT = "--verbosity=0"


def _count_env(env: dict) -> dict:
    """`env` that lets pytest print its summary line, for every run whose count is read.

    Scar sp-dae00232: pytest prints its summary ("2 passed in 0.01s") only at verbosity -1 or
    higher. chief's addopts carry -q and every split spec's check carries -q too, so those runs
    sat at -2, printed no count even on a failure, and verify refused every chief issue. pytest
    applies the repo's ini addopts, then PYTEST_ADDOPTS, then the command's own args, so
    --verbosity=0 here resets only what the repo's addopts set, and the check's own -q still
    counts from zero. An operator's PYTEST_ADDOPTS goes after it and still applies.

    Scar PR #621 review: the first version loaded a plugin through PYTEST_PLUGINS plus a
    PYTHONPATH entry. A check that assigns PYTHONPATH itself (six specs in .prd-os/issues do)
    dropped the entry, kept the name, and pytest aborted on "Error importing plugin". A core
    option needs no import. A check that sets PYTEST_ADDOPTS itself replaces this, which is
    today's behaviour, never a crash. A command that runs no pytest ignores the variable."""
    env["PYTEST_ADDOPTS"] = " ".join(
        [COUNT_FLOOR_OPT] + ([env["PYTEST_ADDOPTS"]] if env.get("PYTEST_ADDOPTS") else []))
    return env


def _real_path_targets(paths: Paths, allowed: list[str]) -> tuple[list[str], list[str]]:
    """(targets, not_observed): the issue's non-test .py files, and the scripts the observer
    cannot see. One place, because the observer and _real_path must agree on the list."""
    targets, not_observed = [], []
    for a in allowed:
        if "*" in a or _is_test_path(a) or not (paths.repo_root / a).is_file():
            continue
        if a.endswith(".py"):
            targets.append(a)
        elif Path(a).suffix in (".sh", ".js", ".mjs", ".ts"):
            not_observed.append(a)
    return targets, not_observed


def _run_observed(paths: Paths, command: str, targets: list[str] = ()) -> tuple[subprocess.CompletedProcess, float, set[str]]:
    import shutil
    import tempfile
    import time
    # ASK-1810 finding-2 (ASK-1819): the log path rode in KIPI_REAL_PATH_LOG, so a check could
    # append "the real script ran" itself in one line. The environment now names no log. Each
    # check gets a private copy of the observer with the path in a file beside it, and the log
    # sits in a second private dir under a random name. Reaching it means reading the observer's
    # own file on purpose, which is code in the PR diff; ci_reverify re-runs it from there.
    obs = Path(tempfile.mkdtemp(prefix="kipi-observer-"))
    logdir = Path(tempfile.mkdtemp(prefix="kipi-real-path-"))
    log = str(logdir / f"{os.urandom(8).hex()}.jsonl")
    shutil.copy2(OBSERVER_DIR / "sitecustomize.py", obs / "sitecustomize.py")
    (obs / "log_path").write_text(log, encoding="utf-8")
    # finding-7b: the observer counts an exec of these files only when the code is the file's own
    (obs / "targets").write_text("".join(os.path.realpath(paths.repo_root / t) + "\n" for t in targets),
                                 encoding="utf-8")
    env = _count_env(dict(os.environ))
    env.pop("KIPI_REAL_PATH_LOG", None)
    env["PYTHONPATH"] = os.pathsep.join([str(obs)] + ([env["PYTHONPATH"]] if env.get("PYTHONPATH") else []))
    t0 = time.monotonic()
    try:
        result = subprocess.run(command, shell=True, cwd=paths.repo_root,
                                capture_output=True, text=True, env=env)
        took = time.monotonic() - t0
        seen: set[str] = set()
        text = Path(log).read_text(errors="replace") if Path(log).is_file() else ""
        for line in text.splitlines():
            try:
                seen.update(json.loads(line).get("paths", []))
            except ValueError:
                continue
    finally:
        shutil.rmtree(obs, ignore_errors=True)
        shutil.rmtree(logdir, ignore_errors=True)
    return result, took, seen


def _real_path(paths: Paths, allowed: list[str], seen_per_check: dict[str, set[str]]) -> dict:
    root = paths.repo_root.resolve()
    targets, not_observed = _real_path_targets(paths, allowed)
    per_check = {}
    driven: set[str] = set()
    for command, seen in seen_per_check.items():
        hits = set()
        for s in seen:
            try:
                rel = Path(s).resolve().relative_to(root).as_posix()
            except (ValueError, OSError):
                continue          # outside the repo: a copy in a temp dir lands here
            if rel in targets:
                hits.add(rel)
        per_check[command] = sorted(hits)
        driven |= hits
    status = "ok" if (driven or not targets) else "refused"
    return {"targets": targets, "driven": sorted(driven), "per_check": per_check,
            "not_observed": not_observed, "status": status}


def _own_checks(paths: Paths, checks: list[str], allowed: list[str]) -> list[str]:
    """The checks that run a test file this issue owns, else every check. A neighbour's test
    proved itself on main, so one green is enough for it (contract 3)."""
    return [c for c in checks
            if any(_match(pat, f) for f in _test_files(paths, _check_tokens(c), (".py", ".sh"))
                   for pat in allowed)] or list(checks)


def _github_checks(paths: Paths, own: list[str]) -> list[str]:
    """The ones GitHub can run: a test marked mac_only stays here (ASK-7719)."""
    return [c for c in own if not ticket_passes.is_mac_only(
        paths.repo_root, _test_files(paths, _check_tokens(c), (".py", ".sh")))]


def _github_now(paths: Paths):
    """HEAD as GitHub has it, or why GitHub cannot run the passes. Raises Red: a check that
    failed on this code there is refused before anything runs, with or without --here."""
    changed = _changed_paths(paths.repo_root, "HEAD")
    dirty = (["(git could not list the changes)"] if changed is None else
             sorted(p for p in changed if not _runner_owned(paths, p)))
    try:
        return ticket_passes.ready(paths.repo_root, dirty)
    except (ticket_passes.NoAnswer, ticket_passes.NotThere) as exc:
        return exc


def _github_repeats(paths: Paths, own: list[str], counts: list[dict], n: int, why_here: str | None, at) -> tuple:
    """(checks still to repeat here, GitHub's record or None, why not GitHub, refusal or None).

    ASK-7719: the repeats run on GitHub, one machine per pass. The one local run before this
    stays, because three answers come only from it: the real file ran at its own path (the
    observer), a recorded break failed a test the clean run did not, and the count each pass
    on GitHub has to reach."""
    go = _github_checks(paths, own)
    stay = [c for c in own if c not in go]
    note = f"{ONLY_HERE} {', '.join(stay)}" if stay else ""
    if not go or why_here:
        return own, None, why_here or note, None
    try:
        if isinstance(at, Exception):
            raise at
        return stay, ticket_passes.prove(at, [r for r in counts if r["command"] in go], n), note, None
    except ticket_passes.NoAnswer as exc:
        return own, None, f"no answer from GitHub: {exc}", None
    except ticket_passes.NotThere as exc:
        return [], None, "", (f"{exc}, so GitHub cannot run the {n} passes. Commit, push the branch and "
                              "verify again. If this code must not be pushed yet, "
                              "`verify --here \"<reason>\"` repeats on this Mac.")
    except ticket_passes.Red as exc:
        return [], None, "", f"the passes on GitHub are not a proof: {exc}."


ONLY_HERE = "only the Mac can run"


def _log_long_repeats(issue_id: str, where: str, seconds: float, n: int, why: str) -> None:
    """The line class C21 is counted from (problem-classes.json). Nothing printed the Mac's
    repeats before, so eleven fixes to test time were never seen as one problem."""
    base = Path(os.environ.get("KIPI_STATE_DIR") or Path.home() / ".local/state/kipi")
    row = {"at": _now_iso(), "issue": issue_id, "where": where, "seconds": round(seconds), "n": n, "why": why}
    try:
        base.mkdir(parents=True, exist_ok=True)
        with open(base / "ticket-repeats.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row) + "\n")
    except OSError as exc:
        sys.stderr.write(f"note: ticket-repeats.jsonl was not written ({exc})\n")


def _verify_v2(paths: Paths, state: dict, checks: list[str], why_here: str | None = None) -> int:
    import time
    from check_budget import full_suite_checks
    issue_id = state["issue_id"]
    v3 = _contract(state) >= 3
    full = full_suite_checks(checks)
    if full:
        sys.stderr.write(
            f"verify refused before running anything: {full[0]!r} runs the full suite. CI runs it "
            "once per PR for every issue; a spec that names it runs it twice and costs every "
            "issue ten minutes. Name the tests for the files this issue changes (founder, "
            "2026-09-18: not 6000 tests for every single thing).\n")
        return 2

    unnamed = _unnamed_test_runs(paths, checks)
    if unnamed:
        sys.stderr.write(
            f"verify refused before running anything: {unnamed[0]!r} starts a test runner "
            "without naming a test file, so the tests it ran cannot be counted against the tests "
            "that exist. name the test files this issue changes.\n")
        return 2
    try:
        raw = os.environ.get(REPEAT_BUDGET_ENV)
        budget = REPEAT_BUDGET_S if raw is None else float(raw)
        if not (0 < budget < float("inf")):
            raise ValueError
    except ValueError:
        sys.stderr.write(f"verify refused before running anything: {REPEAT_BUDGET_ENV}={raw!r} is "
                         "not a finite positive number of seconds.\n")
        return 2
    budget = min(REPEAT_BUDGET_S, budget)
    sized = check_budget.size_class(paths.repo_root)
    depth = check_budget.depth(sized["class"])

    try:
        at = _github_now(paths)
    except ticket_passes.Red as exc:
        sys.stderr.write(f"verify refused before running anything: {exc}.\n")
        return 2
    evidence, seen, seconds, outputs = [], {}, {}, {}
    targets, _ = _real_path_targets(paths, list(state.get("allowed_files_snapshot") or []))
    for command in checks:
        result, took, observed = _run_observed(paths, command, targets)
        blob = (result.stdout or "") + (result.stderr or "")
        evidence.append({"command": command, "returncode": result.returncode,
                         "output_sha256": hashlib.sha256(blob.encode("utf-8")).hexdigest(),
                         "ran_at": _now_iso()})
        seen[command], seconds[command] = observed, took
        outputs[command] = (result.stdout or "", result.stderr or "")
    state["verified_evidence"] = evidence
    failed = [e for e in evidence if e["returncode"] != 0]
    if failed:
        _write_state(paths, state)
        for e in failed:
            sys.stderr.write(f"check FAILED (rc={e['returncode']}): {e['command']}\n")
        sys.stderr.write(f"{len(failed)} of {len(evidence)} required_check(s) failed; "
                         "no verified receipt written.\n")
        return 2

    refusals = []
    real = _real_path(paths, list(state.get("allowed_files_snapshot") or []), seen)
    if real["status"] == "refused":
        refusals.append(
            f"no required check ran any of {real['targets']} at its tracked path. A test that "
            f"runs a copy proves the copy. Limits of this check: {REAL_PATH_LIMITS}.")
    counts = [_defined_vs_ran(paths, c, *outputs[c], shell_cases=v3) for c in checks]
    for row in counts:
        if row["status"] == "refused":
            refusals.append(f"{row['command']}: {row['reason']} ({', '.join(row.get('files', []))})")
    mutants = _mutant_rows(paths, issue_id, outputs, shell_cases=v3)
    for row in mutants["rows"]:
        if row["status"] == "silent":
            refusals.append(
                f"mutant {row['name']!r} ({row['file']}): its run shows no test failing that the "
                "clean run did not, so the tests were shown unable to fail. Strengthen the test "
                "until this mutant fails it, then record the mutant again.")

    broke = None
    if v3 and state.get("work_order"):
        broke, not_made = _break_line(paths, state, mutants)
        if not_made:
            refusals.append(not_made)

    own = _own_checks(paths, checks, list(state.get("allowed_files_snapshot") or [])) if v3 else checks
    repeated, github, note = own, None, ""
    long = (depth["repeat_min"] - 1) * sum(seconds[c] for c in own) > ticket_passes.local_repeats_s()
    if long and refusals:
        own = []      # refused already: a repeat would cost minutes and change nothing
    elif long:
        own, github, note, refused = _github_repeats(
            paths, own, counts, depth["repeat_min"], why_here, at)
        if refused:
            refusals.append(refused)
    first = sum(seconds[c] for c in own)
    n = depth["repeat_min"] if not own else (
        min(depth["repeat_max"], int(budget // first)) if first > 0 else depth["repeat_max"])
    if n < depth["repeat_min"]:
        slowest = max(own, key=seconds.get)
        refusals.append(
            f"the required checks take {first:.0f}s a pass, so only {n} run(s) fit the "
            f"{budget:.0f}s evidence budget and at least {depth['repeat_min']} are needed "
            f"(size class {sized['class']}: {sized['reasons'][0]}). Slowest: "
            f"{slowest!r} at {seconds[slowest]:.0f}s. Narrow it to the files this issue changes.")
        green = 0
    elif not own:
        green = n if github else 1
    else:
        green, t0 = 1, time.monotonic()
        for _ in range(n - 1):
            ok = all(subprocess.run(c, shell=True, cwd=paths.repo_root, capture_output=True,
                                    text=True).returncode == 0 for c in own)
            green += ok
        if long:
            _log_long_repeats(issue_id, "mac-only" if note.startswith(ONLY_HERE) else "mac",
                              time.monotonic() - t0, n, note)
        if green < n:
            refusals.append(f"green {green} of {n} runs: a check that fails some of the time "
                            "is not a green.")
    result_green = {
        "real_path": real,
        "defined_vs_ran": counts,
        "mutants": mutants,
        # The class is sealed with the count, so close can say which minimum it held n to.
        "repeats": {"green": green, "n": n, "first_pass_seconds": round(sum(seconds[c] for c in repeated), 2),
                    "budget_seconds": budget, "size_class": sized["class"],
                    "repeat_min": depth["repeat_min"], "repeated": repeated,
                    "here": own, "note": note,
                    # What close writes down for the pull request (ticket_passes.recheck).
                    # The ledger is public and takes no free text, so `why` is one of four words.
                    "proof": github or {
                        "where": "mac", "n": n, "seconds": round(first),
                        "why": ("short" if not long else "here" if why_here else
                                "mac-only" if note.startswith(ONLY_HERE) else "no-answer")}},
    }
    if github:
        _log_long_repeats(issue_id, "github", 0, n, note)
    elif long and not refusals and not isinstance(at, ticket_passes.NoWorkflow) and _github_checks(paths, own):
        sys.stderr.write(f"note: these repeats ran on this Mac ({note}). The pull request asks GitHub for "
                         f"them: after close and push, run `issue_runner.py repeats {issue_id}`.\n")
    if broke is not None:
        result_green["break"] = broke
    state["verified_green"] = result_green
    if refusals:
        _write_state(paths, state)
        for r in refusals:
            sys.stderr.write(f"verify refused: {r}\n")
        return 2
    state["verified_seal"] = _evidence_seal(issue_id, evidence, result_green)
    # ASK-5146: the bytes this receipt attests to, so close can refuse a later edit.
    stamp = _write_receipt(paths, state, "verified",
                           {"verified_tree": _worktree_tree(paths.repo_root)})
    print(json.dumps({"verified": issue_id, "at": stamp, "checks_run": len(evidence),
                      "checks": [e["command"] for e in evidence],
                      "real_path": {c: f for c, f in real["per_check"].items()},
                      "not_observed": real["not_observed"],
                      "defined_vs_ran": [{k: r[k] for k in ("command", "defined", "ran", "skipped", "status")
                                          if k in r} for r in counts],
                      "mutants": {k: mutants[k] for k in ("status", "reason", "rows")},
                      **({"break": broke} if broke is not None else {}),
                      "repeats": f"{green} of {n}",
                      "repeats_ran": ticket_passes.run_url(at.repo, github["run_id"]) if github else "here" + (f": {note}" if note else ""),
                      **({"repeats_here": own} if github and own else {})}))
    return 0


def _green_shape_problems(green, sized: dict) -> list[str]:
    """What close checks on a contract-2 issue: presence and shape, never truth.

    The repeat minimum is the one the change earns at CLOSE, not the one sealed at verify:
    an S verify (2 repeats) on a change that then grew to L must not close on 2."""
    if not isinstance(green, dict):
        return ["no computed green recorded"]
    probs = []
    real = green.get("real_path")
    if not isinstance(real, dict) or real.get("status") != "ok":
        probs.append("real_path missing or not ok")
    counts = green.get("defined_vs_ran")
    if not isinstance(counts, list) or any(not isinstance(r, dict) or r.get("status") not in ("ok", "not counted")
                                           for r in counts):
        probs.append("defined_vs_ran missing or refused")
    rep = green.get("repeats")
    floor = check_budget.depth(sized["class"])["repeat_min"]
    if (not isinstance(rep, dict) or not isinstance(rep.get("n"), int) or rep.get("n", 0) < floor
            or rep.get("green") != rep.get("n")):
        # The class's reason rides along: "size class L" alone sent an agent with one
        # uncommitted patch to re-verify instead of commit (PR #620 review, major 1).
        probs.append(f"repeats missing, under the minimum of {floor} for size class "
                     f"{sized['class']} ({sized['reasons'][0]}), or not all green")
    return probs


def _changed_paths(repo_root: Path, base: str) -> set[str] | None:
    """Tracked paths that differ from `base` (committed, staged or not) plus untracked ones.
    None when git cannot answer, so the caller can refuse rather than read it as "nothing"."""
    out: set[str] = set()
    for cmd in (["git", "diff", "--name-only", "--no-renames", "-z", base],
                ["git", "ls-files", "--others", "--exclude-standard", "-z"]):
        r = subprocess.run(cmd, cwd=str(repo_root), capture_output=True, text=True)
        if r.returncode != 0:
            return None
        out.update(p for p in r.stdout.split("\0") if p)
    return out


def _runner_owned(paths: Paths, rel: str) -> bool:
    """The runner's own workspace (state, specs, findings, receipts) and bytecode: written by
    Python and the test run, never the issue's deliverable."""
    if rel.startswith(".prd-os/") or "__pycache__/" in rel or rel.endswith(".pyc"):
        return True
    for d in (paths.state_path.parent, paths.issues_dir, paths.findings_dir,
              paths.receipts_path.parent):
        try:
            rel_d = str(d.resolve().relative_to(paths.repo_root.resolve()))
        except ValueError:
            continue
        if rel_d not in ("", ".") and (rel == rel_d or rel.startswith(rel_d + "/")):
            return True
    return False


def _upstream_ref(repo_root: Path) -> str | None:
    """The remote's default branch, not a hardcoded main: 8 fleet repos use another name
    (PR #1122 round 2). origin/HEAD first, then main, then master."""
    def git(*args):
        return subprocess.run(["git", *args], cwd=str(repo_root), capture_output=True, text=True)
    head = git("symbolic-ref", "-q", "refs/remotes/origin/HEAD").stdout.strip()
    return next((ref for ref in (head, "refs/remotes/origin/main", "refs/remotes/origin/master")
                 if ref and git("rev-parse", "--verify", "-q", ref).returncode == 0), None)


def _upstream_paths(repo_root: Path, base: str) -> set[str]:
    """Paths whose current change is main's, not the issue's. One rule for every branch shape:

    a path is main's when main changed it between merge-base(base, U) and merge-base(HEAD, U),
    and it still holds exactly main's content at merge-base(HEAD, U). U is the remote default.

    why (PR #1122, three rounds, one patch each): "changed since approve" is not "authored by
    this issue". Main moves the diff through a merge. Round 1 skipped main's paths only on a
    hardcoded origin/main, round 2 only when the base was an ancestor of the meeting point,
    and round 3 found that a branch carrying a commit at approve breaks that premise. Both
    merge-bases exist for any shape, so there is no ancestry condition. The content condition
    keeps a Bash write on top of a file main changed attributed to the issue, and an evil
    merge commit cannot hide a stray, because merge commits are never skipped as a whole."""
    def git(*args):
        return subprocess.run(["git", *args], cwd=str(repo_root), capture_output=True, text=True)
    upstream = _upstream_ref(repo_root)
    if not upstream:
        return set()
    then = git("merge-base", base, upstream).stdout.strip()
    now = git("merge-base", "HEAD", upstream).stdout.strip()
    if not then or not now or then == now:
        return set()
    r = git("diff", "--name-only", "--no-renames", "-z", then, now)
    if r.returncode != 0:
        return set()
    moved = {p for p in r.stdout.split("\0") if p}
    # Not main's content any more (edited after the merge, or in the merge itself): the issue's.
    differs = _changed_paths(repo_root, now)
    return moved - differs if differs is not None else set()


_PLUGIN_MANIFEST = re.compile(r"^(plugins/[^/]+/)\.claude-plugin/plugin\.json$")


def _scope_base(paths: Paths) -> dict | None:
    """HEAD and every path already changed at approve. Taken once, at approve."""
    sha = _git_head_sha(paths.repo_root)
    if not sha:
        return None
    changed = _changed_paths(paths.repo_root, sha)
    if changed is None:
        return None
    return {"sha": sha, "preexisting": sorted(changed)}


def _outdated_scope(paths: Paths, state: dict) -> str | None:
    """The refusal when the order's text and the scope frozen from it differ, else None.

    why (ASK-3829): the frozen scope guards against a text edited in silence, and nothing noticed the
    edit. In a tree whose order had changed since its last amend, verify ran the check of the older
    text, passed, and the receipt stood for files the order did not name. Only what verify and the
    break go by is compared: a ticked box or a status is no scope."""
    issue_id = state["issue_id"]
    try:
        _, fm, _ = _load_spec(paths, issue_id)
    except (FileNotFoundError, ValueError) as exc:
        return f"the order's text cannot be read: {exc}"
    differ = [k for k in ("allowed_files", "required_checks", "disallowed_files")
              if list(fm.get(k) or []) != list(state.get(f"{k}_snapshot") or [])]
    if not differ:
        return None
    return (f"{', '.join(differ)} in the text of {issue_id} changed since this scope was taken. "
            "Run `issue_runner.py amend --reason ...`, then verify again.")


def _out_of_scope(paths: Paths, state: dict) -> list[str] | None:
    """Every path this issue changed that its allowed_files snapshot does not cover.

    why (ASK-2130): the scope hook fires only on Edit, Write and NotebookEdit, so a write made
    through Bash (`python3 -c`, a shell redirect) was never checked. Measured 2026-09-26: the
    Edit of an out-of-scope file was refused and the same write through `python3 -c` went
    through. A hook that reads command text cannot see a computed path, so the check moved to
    the one place every write shows up: the diff at verify.
    Limit, stated: a path already changed at approve is not attributed to the issue, so a
    second write to it is not seen. None means no base was recorded (approved before this)."""
    base = state.get("scope_base")
    if not isinstance(base, dict) or not base.get("sha"):
        return None
    changed = _changed_paths(paths.repo_root, base["sha"])
    if changed is None:
        return ["(git could not list the changed paths)"]
    allowed = list(state.get("allowed_files_snapshot") or [])
    disallowed = list(state.get("disallowed_files_snapshot") or [])
    skip = (set(base.get("preexisting") or []) | _workflow_control_plane_paths(state)
            | _upstream_paths(paths.repo_root, base["sha"]))

    def in_scope(rel):
        return (not any(_match(pat, rel) for pat in disallowed)
                and any(_match(pat, rel) for pat in allowed))

    mine = [rel for rel in sorted(changed - skip) if not _runner_owned(paths, rel)]
    bad = []
    for rel in mine:
        if in_scope(rel):
            continue
        # The pre-commit hook bumps a plugin's version whenever the plugin changes (PR #1122
        # round 1). That bump rides along with an in-scope change in the same plugin.
        m = _PLUGIN_MANIFEST.match(rel)
        if m and any(o != rel and o.startswith(m.group(1)) and in_scope(o) for o in mine):
            continue
        bad.append(rel)
    return bad


def cmd_verify(paths: Paths, args: argparse.Namespace) -> int:
    """Run every required_check, record rc + output hash, write the receipt.

    The snapshot (taken at load) is the source, not the live spec: a spec
    edited mid-issue must not silently change what "verified" attested to.
    Evidence is recorded whether the run passes or fails -- a red run that
    stores nothing teaches nothing on the next read.
    """
    state = _read_state(paths)
    if not state.get("issue_id"):
        sys.stderr.write("no active issue\n")
        return 2
    outdated = _outdated_scope(paths, state)
    if outdated:
        sys.stderr.write(f"verify refused: {outdated}\n")
        return 2
    # Scope first, before any check runs, so a check's own output files cannot count.
    stray = _out_of_scope(paths, state)
    if stray is None:
        sys.stderr.write("note: no scope base in the issue state (approved before ASK-2130, or git "
                         "could not read HEAD at approve); the diff was not compared to "
                         "allowed_files. Run `issue_runner.py approve` again to record one.\n")
    elif stray:
        sys.stderr.write(
            f"DSSE scope block at verify: {len(stray)} changed path(s) not in allowed_files for "
            f"{state['issue_id']}:\n" + "".join(f"  {p}\n" for p in stray[:20]) +
            "Revert them, or widen allowed_files in the spec and run `issue_runner.py amend`. "
            "No verified receipt written.\n")
        return 2
    checks = state.get("required_checks_snapshot") or []
    if _contract(state) >= 2:
        if not checks:
            sys.stderr.write(
                "no required_checks in the spec snapshot; nothing to verify. "
                "Add a check to the issue spec, or amend the spec if it is wrong.\n")
            return 2
        return _verify_v2(paths, state, list(checks), getattr(args, "here", None))
    evidence = []
    for command in checks:
        result = subprocess.run(command, shell=True, cwd=paths.repo_root,
                                capture_output=True, text=True)
        blob = (result.stdout or "") + (result.stderr or "")
        evidence.append({
            "command": command,
            "returncode": result.returncode,
            "output_sha256": hashlib.sha256(blob.encode("utf-8")).hexdigest(),
            "ran_at": _now_iso(),
        })
    failed = [e for e in evidence if e["returncode"] != 0]
    state["verified_evidence"] = evidence
    if failed:
        _write_state(paths, state)  # keep the evidence; withhold the receipt
        for e in failed:
            sys.stderr.write(f"check FAILED (rc={e['returncode']}): {e['command']}\n")
        sys.stderr.write(
            f"{len(failed)} of {len(evidence)} required_check(s) failed; "
            "no verified receipt written.\n")
        return 2
    if not checks:
        # An empty check list cannot attest to anything. Refusing keeps the
        # receipt meaning "the checks ran and passed" rather than "there were
        # none", which is the same hand-wave in a different shape.
        sys.stderr.write(
            "no required_checks in the spec snapshot; nothing to verify. "
            "Add a check to the issue spec, or amend the spec if it is wrong.\n")
        return 2
    state["verified_seal"] = _evidence_seal(state["issue_id"], evidence)
    # ASK-5146: the bytes this receipt attests to, so close can refuse a later edit.
    stamp = _write_receipt(paths, state, "verified",
                           {"verified_tree": _worktree_tree(paths.repo_root)})
    print(json.dumps({"verified": state["issue_id"], "at": stamp,
                      "checks_run": len(evidence),
                      # issue-verify.md tells the agent to list the checks that
                      # ran. It could not: only a count was emitted (Codex r7,
                      # minor). The doc and the output are now one fact.
                      "checks": [e["command"] for e in evidence]}))
    return 0


def _put_tree(repo_root: Path, commit: str, files: list[str]) -> None:
    """Make `files` in the working tree what they are in `commit`: written when it has them,
    removed when it does not. The index is not touched. Raises when git refuses, because a
    change left half taken away must never read as a clean tree."""
    held = subprocess.run(["git", "ls-tree", "-r", "-z", "--name-only", "--full-tree", commit,
                           "--", *files], cwd=str(repo_root), capture_output=True, text=True, check=True)
    have = {p for p in held.stdout.split("\0") if p}
    if have:
        subprocess.run(["git", "restore", f"--source={commit}", "--worktree", "--", *sorted(have)],
                       cwd=str(repo_root), capture_output=True, text=True, check=True)
    for gone in set(files) - have:
        (repo_root / gone).unlink(missing_ok=True)


def cmd_mutant(paths: Paths, args: argparse.Namespace) -> int:
    """Record one mutant run. The ONLY writer of <state_dir>/mutants/<issue_id>/<name>.json.

    This verb records, never judges, so a count can only reach the receipt through verify, which
    judges the record against its own clean run (ASK-2768).

    THE RUNNER MAKES THE BREAK, IN A COPY OF THE TREE (ASK-7973). A break typed into the tree
    reached two commits of PR 1648. A mark that refused the next commit was tried in PR 1684 and
    went out with any other edit, so a break nobody types is the repair.

    --revert-change (ASK-3829): the runner makes the break itself, because an unattended run has
    nobody to type one. In a copy of the tree it puts every changed file that is not a test back
    to the commit the branch started from, and runs there. The tree itself never changes."""
    import tempfile
    state = _read_state(paths)
    issue_id = state.get("issue_id")
    if not issue_id:
        sys.stderr.write("no active issue\n")
        return 2
    outdated = _outdated_scope(paths, state)
    if outdated:
        sys.stderr.write(f"refusing the break: {outdated}\n")
        return 2
    d = _mutant_dir(paths, issue_id)
    if not MUTANT_NAME.match(args.name):
        sys.stderr.write(f"refusing mutant name {args.name!r}: lowercase letters, digits and "
                         f"dashes only, so the record stays inside {_rel(paths, d)}.\n")
        return 2
    reverted: list[str] = []
    line = (args.file, args.anchor, args.replacement)
    if bool(args.revert_change) == any(v is not None for v in line) or (
            not args.revert_change and None in line):
        sys.stderr.write("refusing: say which break to make, --revert-change or --file F --anchor TEXT "
                         "--replacement TEXT. The runner makes it in a copy; never type one into the "
                         "tree, where a commit can take it along (ASK-7973).\n")
        return 2
    if not args.revert_change:
        broken = (Path(paths.repo_root) / args.file).resolve()
        if not broken.is_relative_to(Path(paths.repo_root).resolve()) or not broken.is_file():
            sys.stderr.write(f"refusing --file {args.file!r}: not a file of this tree.\n")
            return 2
        found = broken.read_text(encoding="utf-8").count(args.anchor) if args.anchor else 0
        if found != 1 or args.anchor == args.replacement:
            sys.stderr.write(f"refusing the break: the anchor is in {args.file} {found} times, and it "
                             "must be there once and differ from the replacement.\n")
            return 2
    if args.revert_change:
        reverted = _change_to_break(paths, state) or []
        if not reverted:
            sys.stderr.write("refusing --revert-change: no changed file in allowed_files that is not "
                             "a test, so there is nothing to take away.\n")
            return 2
        dirty = _changed_paths(paths.repo_root, "HEAD")
        if dirty is None or dirty & set(reverted):
            sys.stderr.write("refusing --revert-change: uncommitted edits in "
                             f"{', '.join(sorted((dirty or set()) & set(reverted))) or 'this tree'}. "
                             "Commit them first; the break is recorded against HEAD.\n")
            return 2
    runs = []
    # Bytecode goes to a folder of its own: a break and its repair can share a second and a
    # size, and Python then runs the broken version's .pyc against the good file.
    with tempfile.TemporaryDirectory(prefix="kipi-mutant-pyc-") as pyc:
        env = _count_env({**os.environ, "PYTHONPYCACHEPREFIX": pyc})
        top = str(paths.repo_root)
        with tree_copy.tree_copy(top) as tree:
            if reverted:
                _put_tree(Path(tree), _change_base(paths, state), reverted)
            else:
                b = Path(tree) / broken.relative_to(Path(paths.repo_root).resolve())
                b.write_text(b.read_text(encoding="utf-8").replace(args.anchor, args.replacement), encoding="utf-8")
            env = {k: tree_copy.moved(v, top, tree) for k, v in env.items()}
            for command in state.get("required_checks_snapshot") or []:
                r = subprocess.run(tree_copy.moved(command, top, tree), shell=True, cwd=tree,
                                   capture_output=True, text=True, env=env)
                runs.append({"command": command, "returncode": r.returncode,
                             "stdout": tree_copy.moved(r.stdout or "", tree, top),
                             "stderr": tree_copy.moved(r.stderr or "", tree, top)})
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{args.name}.json"
    path.write_text(json.dumps({"name": args.name, "issue_id": issue_id,
                                "head_sha": _git_head_sha(paths.repo_root),
                                "ran_at": _now_iso(), "reverted": reverted, "runs": runs},
                               indent=2))
    print(json.dumps({"mutant": args.name, "recorded": _rel(paths, path),
                      "returncodes": [r["returncode"] for r in runs],
                      **({"reverted": reverted} if reverted else {"broke": args.file}),
                      "next": "run `issue_runner.py verify`"}))
    return 0


def cmd_triage(paths: Paths, args: argparse.Namespace) -> int:
    """Compute triage completeness from the findings ledger, then write.

    `_count_in_scope_pending` already existed and was already used as a
    close-time gate -- the computation was there while the receipt stayed
    hand-stamped. Same function, now the writer.
    """
    state = _read_state(paths)
    issue_id = state.get("issue_id")
    if not issue_id:
        sys.stderr.write("no active issue\n")
        return 2
    pending, bad = _count_in_scope_pending(paths, issue_id)
    if pending or bad:
        msgs = []
        if pending:
            msgs.append(f"{pending} in-scope finding(s) still pending")
        if bad:
            msgs.append(f"{len(bad)} finding(s) with invalid disposition: {bad[:3]}")
        sys.stderr.write(
            f"cannot record findings_triaged for {issue_id}: {'; '.join(msgs)}.\n")
        return 2
    stamp = _write_receipt(paths, state, "findings_triaged")
    print(json.dumps({"findings_triaged": issue_id, "at": stamp}))
    return 0


def cmd_approve(paths: Paths, args: argparse.Namespace) -> int:
    state = _read_state(paths)
    issue_id = state.get("issue_id")
    if not issue_id:
        sys.stderr.write("no active issue\n")
        return 2
    path, fm, text = _load_spec(paths, issue_id)
    current = (fm.get("status") or "").strip()
    if current == "in-progress":
        # A reload (/issue-start then /issue-approve) builds fresh state with no scope base,
        # and verify then skipped the diff check (PR #1122 round 1). Take it now: what was
        # already changed before the reload counts as preexisting, the stated limit.
        if not state.get("scope_base"):
            state["scope_base"] = _scope_base(paths)
            _write_state(paths, state)
        print(json.dumps({"approved": issue_id, "status": "in-progress", "note": "already"}))
        return 0
    if current != "open":
        sys.stderr.write(
            f"cannot approve {issue_id}: status is {current!r}, expected 'open'\n"
        )
        return 2
    try:
        approved_count = _validate_deliverables_count(fm)
    except ValueError as exc:
        # validate before the status flip: a failed approve must not leave the
        # spec mutated to in-progress with a stale deliverables snapshot
        sys.stderr.write(f"cannot approve: {exc}\n")
        return 2
    files_err = _spec_fields_problem(paths, fm)
    if files_err is not None:
        sys.stderr.write(f"cannot approve {issue_id}: {files_err}.\n")
        return 2
    new_text = re.sub(r"(?m)^status:\s*.+$", "status: in-progress", text, count=1)
    path.write_text(new_text)
    state["receipts"] = {k: None for k in RECEIPT_FIELDS}
    state["review_rounds"] = {k: 0 for k in REVIEW_KINDS}
    state["allowed_files_snapshot"] = list(fm.get("allowed_files", []) or [])
    state["required_checks_snapshot"] = list(fm.get("required_checks", []) or [])
    state["disallowed_files_snapshot"] = list(fm.get("disallowed_files", []) or [])
    state["deliverables_count_snapshot"] = approved_count
    _snapshot_extras(state, fm)
    state["scope_base"] = _scope_base(paths)
    state.setdefault("amendments", [])
    _write_state(paths, state)
    print(json.dumps({"approved": issue_id, "status": "in-progress"}))
    return 0


def cmd_amend(paths: Paths, args: argparse.Namespace) -> int:
    reason = (args.reason or "").strip()
    if not reason:
        sys.stderr.write("amend requires a non-empty --reason\n")
        return 2
    state = _read_state(paths)
    issue_id = state.get("issue_id")
    if not issue_id:
        sys.stderr.write("no active issue\n")
        return 2
    _, fm, _ = _load_spec(paths, issue_id)
    old_snapshot = {
        "allowed_files": list(state.get("allowed_files_snapshot", []) or []),
        "required_checks": list(state.get("required_checks_snapshot", []) or []),
        "disallowed_files": list(state.get("disallowed_files_snapshot", []) or []),
        "deliverables_count": state.get("deliverables_count_snapshot"),
        "run_step": state.get("run_step_snapshot"),
    }
    try:
        amended_count = _validate_deliverables_count(fm)
    except ValueError as exc:
        sys.stderr.write(f"cannot amend: {exc}\n")
        return 2
    files_err = _spec_fields_problem(paths, fm, state.get("run_step_snapshot"))
    if files_err is not None:
        sys.stderr.write(f"cannot amend {issue_id}: {files_err}.\n")
        return 2
    new_snapshot = {
        "allowed_files": list(fm.get("allowed_files", []) or []),
        "required_checks": list(fm.get("required_checks", []) or []),
        "disallowed_files": list(fm.get("disallowed_files", []) or []),
        "deliverables_count": amended_count,
        "run_step": _run_step(fm),
    }
    state["allowed_files_snapshot"] = new_snapshot["allowed_files"]
    state["required_checks_snapshot"] = new_snapshot["required_checks"]
    state["disallowed_files_snapshot"] = new_snapshot["disallowed_files"]
    state["deliverables_count_snapshot"] = amended_count
    _snapshot_extras(state, fm)
    # ASK-1810: up only. An issue loaded under an older contract reaches this one through amend
    # (a reload would reset its review cap); anything that is not an integer counts as 1.
    state["verify_contract"] = max(_contract(state), VERIFY_CONTRACT)
    receipts = state.setdefault("receipts", {k: None for k in RECEIPT_FIELDS})
    receipts["verified"] = None
    receipts["reviewed"] = None
    cleared = ["verified", "reviewed"] + ([RAN_FIELD] if receipts.pop(RAN_FIELD, None) else [])
    state.pop("run_failed_at", None)
    # The per-kind completions are WHY `reviewed` can be rewritten, so clearing
    # the receipt without clearing them is not a reset. Codex round 4, with a
    # repro: after an amend, `complete-review standard` alone saw adversarial
    # still "completed" from the pre-amend scope and re-earned the receipt --
    # a two-review receipt for one review, against the NEW scope.
    state["review_completions"] = {}
    entry = {
        "timestamp": _now_iso(),
        "reason": reason,
        "old_snapshot": old_snapshot,
        "new_snapshot": new_snapshot,
    }
    state.setdefault("amendments", []).append(entry)
    _write_state(paths, state)
    print(json.dumps({
        "amended": issue_id,
        "at": entry["timestamp"],
        "reason": reason,
        "cleared_receipts": cleared,
        "amendment_count": len(state["amendments"]),
    }, indent=2))
    return 0


def _ran_seal(issue_id: str, evidence: dict) -> str:
    """Binds the `ran` receipt to its evidence. The same bar as `_evidence_seal`, no higher."""
    payload = json.dumps({"issue_id": issue_id, "ran": evidence}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _code_since(paths: Paths, old: str, new: str = "HEAD") -> list[str] | None:
    """Committed paths that differ between two commits, the runner's own records left out."""
    r = subprocess.run(["git", "diff", "--name-only", "--no-renames", "-z", old, new],
                       cwd=str(paths.repo_root), capture_output=True, text=True)
    if r.returncode != 0:
        return None
    return sorted(p for p in r.stdout.split("\0") if p and not _runner_owned(paths, p))


def _deployed_problem(paths: Paths, checkout: Path, pr: dict) -> str | None:
    """Why `checkout` is not the deployed copy of this issue's merged PR, or None.

    Computed, never typed: "I ran it in the deployed checkout" was a sentence in a report. The
    PR carried this issue's commit and is merged, the checkout holds that merge, and what the
    checkout has is what the remote default has, with nothing edited on top."""
    def git(*args):
        return subprocess.run(["git", *args], cwd=str(checkout), capture_output=True, text=True)
    if checkout == paths.repo_root.resolve():
        return f"{checkout} is the issue's own tree; the step runs where the merged code is used"
    merge = (pr.get("mergeCommit") or {}).get("oid")
    if pr.get("state") != "MERGED" or not merge:
        return f"the PR is not merged (state {pr.get('state')})"
    head = _git_head_sha(paths.repo_root)
    if pr.get("headRefOid") != head:
        return (f"the PR's head {str(pr.get('headRefOid'))[:12]} is not this issue's commit "
                f"{str(head)[:12]}")
    if git("merge-base", "--is-ancestor", merge, "HEAD").returncode != 0:
        return f"{checkout} does not hold the merge commit {merge[:12]}; let it follow main first"
    upstream = _upstream_ref(checkout) or "refs/remotes/origin/main"
    if git("merge-base", "--is-ancestor", "HEAD", upstream).returncode != 0:
        return (f"{checkout} is at a commit that is not on {upstream.removeprefix('refs/remotes/')}, "
                "so it is not what is deployed")
    edited = git("status", "--porcelain", "--untracked-files=no")
    if edited.returncode != 0 or edited.stdout.strip():
        return (f"{checkout} has modified tracked files, so the run would not test what merged: "
                f"{', '.join(l[3:] for l in edited.stdout.splitlines()[:5])}")
    return None


def cmd_run_step(paths: Paths, args: argparse.Namespace) -> int:
    """Run the declared `run_step` in the deployed checkout. The only writer of `ran`."""
    state = _read_state(paths)
    issue_id = state.get("issue_id")
    if not issue_id:
        sys.stderr.write("no active issue. run-step works on a loaded order: after a close, run "
                         "`issue_runner.py load <order>` in a tree at the pull request's head first\n")
        return 2
    command = state.get("run_step_snapshot")
    if not command:
        sys.stderr.write(f"{issue_id} declares no run_step, so there is nothing to run. If its spec "
                         "names one now, run `issue_runner.py amend` first.\n")
        return 2
    if not args.checkout:
        sys.stderr.write("run-step needs --checkout: the path of the deployed checkout.\n")
        return 2
    checkout = Path(args.checkout).expanduser().resolve()
    try:
        pr = _gh_json("pr", "view", str(args.pr), "--repo", args.repo, "--json",
                      "state,headRefOid,mergeCommit")
        problem = (_deployed_problem(paths, checkout, pr) if checkout.is_dir()
                   else f"{checkout} is not a directory")
    except (RuntimeError, ValueError) as exc:
        problem = str(exc)
    if problem:
        sys.stderr.write(f"refusing run-step for {issue_id}: {problem}.\n")
        return 2
    checkout_head = _git_head_sha(checkout)
    # A session's CLAUDE_PROJECT_DIR points the deployed tools at the session's tree.
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_PROJECT_DIR"}
    ran_at = _now_iso()
    r = subprocess.run(command, shell=True, cwd=checkout, env=env,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    out = paths.state_path.parent / "runs" / issue_id / f"{re.sub(r'[^0-9TZ]', '', ran_at)}.log"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(r.stdout or b"")
    text = (r.stdout or b"").decode("utf-8", "replace")
    failed_lines = sorted(_shell_cases(text, "")[1])
    if r.returncode != 0 or failed_lines:
        tail = "\n".join(text.strip().splitlines()[-20:])
        if r.returncode == 0:
            # ASK-4947: exit 0 is not enough. Three fleet run steps printed FAIL and exited 0,
            # and this verb wrote a `ran` receipt for a step that had failed.
            shown = ", ".join(line[:200] for line in failed_lines[:5])
            sys.stderr.write(f"the run step printed FAIL ({shown}); no ran receipt written. "
                             f"Whole output: {out}\n{tail}\n")
        else:
            sys.stderr.write(f"the run step failed (exit {r.returncode}); no ran receipt written. "
                             f"Whole output: {out}\n{tail}\n")
        state["run_failed_at"] = ran_at  # a red run is not "pending": see _ran_problem
        _write_state(paths, state)
        return 2
    state.pop("run_failed_at", None)
    evidence = {"command": command, "exit_code": r.returncode,
                "output_sha256": hashlib.sha256(r.stdout or b"").hexdigest(),
                "output_path": str(out), "checkout": str(checkout), "checkout_head": checkout_head,
                "repo": args.repo, "pr": int(args.pr), "merge_commit": pr["mergeCommit"]["oid"],
                "issue_head": _git_head_sha(paths.repo_root), "ran_at": ran_at}
    stamp = _write_receipt(paths, state, RAN_FIELD,
                           {"ran_evidence": evidence, "ran_seal": _ran_seal(issue_id, evidence)})
    print(json.dumps({"ran": issue_id, "at": stamp, **evidence}))
    return 0


def _ran_problem(paths: Paths, state: dict, fm: dict) -> str | None:
    """Why close must refuse on the run step, or None. ASK-3829: a declared step nobody ran is
    the difference between BUILT and RUN, and only prose asked for it."""
    declared = _run_step(fm)
    again = ("run `issue_runner.py run-step --pr <n> --repo <owner/name> --checkout <deployed "
             "checkout>` after the merge")
    if declared != state.get("run_step_snapshot"):
        return ("the spec's run_step is not the one this issue was loaded with. Run "
                "`issue_runner.py amend` so the change is on the record")
    if not declared:
        return None
    if not state["receipts"].get(RAN_FIELD):
        # The step runs in the deployed checkout, so it needs the merge, and spec-merge-gate.py
        # refuses the merge of an open spec. Refusing here too closed the circle: six PRs merged
        # round that gate on 2026-12-23 and PR 1550 stood still (ASK-4947). So the close stands
        # for the build, and its row says that the run is still owed.
        if state.get("run_failed_at"):
            return (f"the run step failed at {state['run_failed_at']}, so it is not pending. Fix it, "
                    f"then {again}")
        return None
    if _run_step_problem(fm):   # this close would write the command into the public ledger
        return _run_step_problem(fm)
    ev = state.get("ran_evidence") or {}
    log = Path(ev.get("output_path") or os.devnull)
    if (state.get("ran_seal") != _ran_seal(state["issue_id"], ev) or not log.is_file()
            or hashlib.sha256(log.read_bytes()).hexdigest() != ev.get("output_sha256")):
        return f"the ran receipt does not match its evidence or its output file; {again}"
    since = _code_since(paths, ev["issue_head"])
    if since is None or since:
        return (f"code changed after the run step ({', '.join((since or ['git could not compare'])[:5])}), "
                f"so the run did not cover it; {again}")
    return None


def _public_ran(evidence: dict) -> dict:
    """What the close row carries. The receipts ledger is committed to a public repo and its gate
    refuses an absolute path, so the row holds the checkout's last two folders and leaves the
    output's path in the state file."""
    row = {k: evidence[k] for k in ("command", "exit_code", "output_sha256", "checkout_head", "pr",
                                    "merge_commit", "ran_at")}
    return {**row, "checkout": "/".join(Path(evidence["checkout"]).parts[-2:])}


def cmd_reopen(paths: Paths, args: argparse.Namespace) -> int:
    """Take a CLOSED issue back to in-progress because its code changed after the seal.

    why (ASK-3829): the road seals a ticket before the merge, and CI or a merge conflict can
    still send it back. The only way was to load the spec again, which refused on `closed`, or to
    edit the status by hand, which kept the old commit's proof. Every receipt starts empty, the
    sealed commit is the scope base so the repair is what gets checked, and the old commit's
    mutant runs are set aside under its sha."""
    if not args.reason.strip():
        sys.stderr.write("reopen requires a non-empty --reason\n")
        return 2
    active = _read_state(paths).get("issue_id")
    if active:
        sys.stderr.write(f"cannot reopen {args.issue_id}: {active} is still active. Close or clear it "
                         "first.\n")
        return 2
    try:
        assert_no_active_prd(paths.active_prd_state_path, action=f"reopen issue {args.issue_id!r}")
    except ConcurrencyError as exc:
        sys.stderr.write(f"{exc}\n")
        return 2
    path, fm, text = _load_spec(paths, args.issue_id)
    issue_id = fm.get("id", args.issue_id)
    if (fm.get("status") or "").strip() != "closed":
        sys.stderr.write(f"cannot reopen {issue_id}: its status is {fm.get('status')!r}, not closed\n")
        return 2
    sealed = None
    for _src, _n, line in ledger_fragments.iter_lines(paths.receipts_path):
        try:
            row = json.loads(line)
        except ValueError:
            continue
        # A close row and not a review row: the fleet's reviewer appends those to one ledger.
        if isinstance(row, dict) and row.get("issue_id") == issue_id and row.get("closed_at"):
            sealed = row.get("commit_sha") or sealed
    if not sealed:
        sys.stderr.write(f"cannot reopen {issue_id}: no close receipt for it in {paths.receipts_path}\n")
        return 2
    changed = _code_since(paths, sealed)
    if not changed:
        why = ("git cannot compare it with HEAD" if changed is None
               else "HEAD holds no other code")
        sys.stderr.write(f"cannot reopen {issue_id}: no new commit since it was sealed at "
                         f"{sealed[:12]} ({why}). Commit the repair first.\n")
        return 2
    problem = _require_marker(text) or _spec_fields_problem(paths, fm, _run_step(fm))
    try:
        count = _validate_deliverables_count(fm)
    except ValueError as exc:
        problem = problem or str(exc)
    if problem:
        sys.stderr.write(f"cannot reopen {issue_id}: {problem}\n")
        return 2
    old_runs = _mutant_dir(paths, issue_id)
    if old_runs.is_dir():
        old_runs.rename(old_runs.with_name(f"{issue_id}@{sealed[:12]}-{_now_iso().replace(':', '')}"))
    snapshot = {"allowed_files": list(fm.get("allowed_files", []) or []),
                "required_checks": list(fm.get("required_checks", []) or []),
                "disallowed_files": list(fm.get("disallowed_files", []) or [])}
    state = _empty_state()
    state.update({
        "issue_id": issue_id, "loaded_at": _now_iso(),
        "spec_path": str(path.relative_to(paths.repo_root)),
        **{f"{k}_snapshot": v for k, v in snapshot.items()},
        "deliverables_count_snapshot": count,
        "verify_contract": VERIFY_CONTRACT,
        "reopened_from": sealed,
        "scope_base": {"sha": sealed,
                       "preexisting": sorted(_changed_paths(paths.repo_root, "HEAD") or [])},
        "amendments": [{"timestamp": _now_iso(), "reason": f"reopened from {sealed[:12]}: {args.reason.strip()}",
                        "old_snapshot": snapshot, "new_snapshot": snapshot}],
    })
    _snapshot_extras(state, fm)
    # prd_runner and accept-rate.py read this row: without it the finding stays counted as closed.
    marker = _extract_marker_fields(text)
    landed = _append_receipt(paths.receipts_path, {
        "issue_id": issue_id, "prd_id": marker["prd_id"], "finding_id": marker["finding_id"],
        "reopened_at": _now_iso(), "commit_sha": _git_head_sha(paths.repo_root),
        "reopened_from": sealed})
    path.write_text(re.sub(r"(?m)^status:\s*.+$", "status: in-progress", text, count=1))
    _write_state(paths, state)
    print(json.dumps({"reopened": issue_id, "from": sealed, "changed": changed,
                      "receipt": _rel(paths, landed)}))
    return 0


def cmd_repeats(paths: Paths, args: argparse.Namespace) -> int:
    """Get a CLOSED issue's repeats from GitHub and write them beside its receipt (ASK-7719).

    why: the pull request refuses a slow issue without them, and a closed issue could not add
    them: GitHub was down at verify, `--here` was used, a rebase left the proven tree behind, or
    it closed before this command existed. reopen needs a code change, so it was no way out."""
    _path, fm, _text = _load_spec(paths, args.issue_id)
    issue_id = fm.get("id", args.issue_id)
    if (fm.get("status") or "").strip() != "closed":
        sys.stderr.write(f"{issue_id} is not closed. `issue_runner.py verify` gets its passes.\n")
        return 2
    allowed = list(fm.get("allowed_files") or [])
    go = _github_checks(paths, _own_checks(paths, list(fm.get("required_checks") or []), allowed))
    if not go:
        print(json.dumps({"repeats": issue_id, "needed": False, "why": f"{ONLY_HERE} its checks, or it has none"}))
        return 0
    n = check_budget.depth(check_budget.size_class(paths.repo_root)["class"])["repeat_min"]
    try:
        at = _github_now(paths)
        if isinstance(at, Exception):
            raise at
        counts = []
        for command in go:
            r = subprocess.run(command, shell=True, cwd=paths.repo_root, capture_output=True, text=True,
                               env=_count_env(dict(os.environ)))
            row = _defined_vs_ran(paths, command, r.stdout, r.stderr, shell_cases=True)
            if r.returncode or row["status"] == "refused":
                sys.stderr.write(f"repeats refused: {command}: {row.get('reason') or f'exit {r.returncode}'}\n")
                return 2
            counts.append(row)
        proof = ticket_passes.prove(at, counts, n)
    except (ticket_passes.NoAnswer, ticket_passes.NotThere, ticket_passes.Red) as exc:
        sys.stderr.write(f"repeats refused, nothing written: {exc}.\n")
        return 2
    landed = _append_receipt(paths.receipts_path, {"issue_id": issue_id, "repeats_at": _now_iso(), "repeats": proof})
    _log_long_repeats(issue_id, "github", 0, n, "after close")
    print(json.dumps({"repeats": issue_id, "passes": n, "url": ticket_passes.run_url(at.repo, proof["run_id"]),
                      "receipt": _rel(paths, landed)}))
    return 0


def cmd_close(paths: Paths, args: argparse.Namespace) -> int:
    state = _read_state(paths)
    issue_id = state.get("issue_id")
    if not issue_id:
        sys.stderr.write("no active issue\n")
        return 2
    outdated = _outdated_scope(paths, state)
    if outdated:
        sys.stderr.write(f"cannot close {issue_id}: {outdated}\n")
        return 2
    # The scope check again at close (PR #1122 round 2): a write made after verify would
    # otherwise close with a permanent receipt.
    stray = _out_of_scope(paths, state)
    if stray:
        sys.stderr.write(
            f"cannot close {issue_id}: {len(stray)} changed path(s) not in allowed_files:\n"
            + "".join(f"  {p}\n" for p in stray[:20])
            + "Revert them, or widen allowed_files in the spec and run `issue_runner.py amend`.\n")
        return 2
    # ASK-3827: the class of the change being CLOSED. A receipt earned while the change was
    # S does not cover it after it grew, so both the repeats and the review kinds read this.
    sized = check_budget.size_class(paths.repo_root)
    if _contract(state) >= 2 and state["receipts"].get("verified"):
        # ASK-1810. First, so an edited green is named for what it is rather than hidden
        # behind a missing-receipt message.
        green = state.get("verified_green")
        probs = _green_shape_problems(green, sized)
        if probs:
            sys.stderr.write(f"cannot close {issue_id}: the verified receipt's computed evidence is not whole "
                             f"({'; '.join(probs)}). {GREEN_SHAPE_TEXT}. Re-run "
                             "`issue_runner.py verify`.\n")
            return 2
        if state.get("verified_seal") != _evidence_seal(issue_id, state.get("verified_evidence") or [], green):
            sys.stderr.write(f"cannot close {issue_id}: the verified receipt does not match its "
                             f"evidence. {GREEN_SHAPE_TEXT}. Re-run `issue_runner.py verify`.\n")
            return 2
    # After the ASK-1810 check on purpose: a tampered green is named first.
    # RUNTIME RECEIPT (RCA 2026-10-02 / 2026-10-06): an issue whose title claims
    # a gate, cap, meter, budget, ledger, guard, limit, rate or quota fix closed on
    # source that read correctly and had never fired on the real caller. It needs a
    # receipt of a real call; runtime_receipt.py is mirrored from prd-os.
    runtime_ref = None
    try:
        _p, _fm, _t = _load_spec(paths, issue_id)
        terms = runtime_receipt.claims_runtime_control(str(_fm.get("title") or ""))
    except FileNotFoundError:
        terms = []
    if terms:
        # Bound to THIS issue: it names one of the issue's allowed files, it ran
        # after the issue was loaded, and no other issue's close row holds it
        # (PR #610 review, major 1: one `date` capture closed any issue).
        used: dict[str, str] = {}
        for _src, _n, line in ledger_fragments.iter_lines(paths.receipts_path):
            try:
                row = json.loads(line)
            except ValueError:
                continue
            ref = row.get("runtime_receipt") if isinstance(row, dict) else None
            if isinstance(ref, dict) and ref.get("sha256") and row.get("issue_id") != issue_id:
                used[ref["sha256"]] = str(row.get("issue_id") or "another issue")
        try:
            runtime_ref = runtime_receipt.load_receipt(
                getattr(args, "runtime_receipt", None), terms,
                repo_root=paths.repo_root,
                bind_to=list(state.get("allowed_files_snapshot") or _fm.get("allowed_files") or []),
                not_before=state.get("loaded_at"), used=used)
        except runtime_receipt.ReceiptError as exc:
            sys.stderr.write(f"cannot close {issue_id}: {exc}\n")
            return 2
    missing = [k for k in RECEIPT_FIELDS if not state["receipts"].get(k)]
    if missing:
        sys.stderr.write(
            f"cannot close {issue_id}: missing receipts {', '.join(missing)}\n"
        )
        return 2
    ran_err = _ran_problem(paths, state, _load_spec(paths, issue_id)[1])
    if ran_err:
        sys.stderr.write(f"cannot close {issue_id}: {ran_err}.\n")
        return 2
    pending, bad = _count_in_scope_pending(paths, issue_id)
    if pending or bad:
        msgs = []
        if pending:
            msgs.append(f"{pending} in-scope finding(s) still pending")
        if bad:
            msgs.append(f"invalid disposition records: {bad[:3]}")
        sys.stderr.write(
            f"cannot close {issue_id}: {'; '.join(msgs)}\n"
        )
        return 2
    # ASK-5146: the verified receipt names the bytes it checked. An allowed file that changed
    # since (a review fold after verify, PR #452) was never verified, so close refuses. Late on
    # purpose: the size-class and uncommitted-code refusals above name a more specific fix.
    if state["receipts"].get("verified"):
        drift = _verified_tree_drift(paths, state)
        if drift:
            sys.stderr.write(
                f"cannot close {issue_id}: {len(drift)} allowed path(s) changed after the verified "
                "receipt, so the receipt does not cover them:\n"
                + "".join(f"  {p}\n" for p in drift[:20])
                + "Re-run `issue_runner.py verify` on the code you are closing.\n")
            return 2
    path, fm, text = _load_spec(paths, issue_id)
    sha = _git_head_sha(paths.repo_root)
    if not sha:
        sys.stderr.write(
            f"cannot close {issue_id}: no git commit sha for working tree. "
            "Commit your work first so the receipt can pin to HEAD.\n"
        )
        return 2
    marker = _extract_marker_fields(text)
    if marker is None:
        sys.stderr.write(
            f"cannot close {issue_id}: spec is missing a prd_split.py "
            "generated-by marker. Regenerate the spec via /prd-split.\n"
        )
        return 2
    # Spine contract enforcement (prd-os-spine-native), BEFORE the status
    # flip so a failure leaves the issue open:
    #   deletes — every regex proven GONE from tracked source (the deletion
    #             rule is machinery now, not commit discipline)
    #   bypass_check — auto-registered into the permanent gate registry; an
    #             append failure aborts close.
    contract_err = _enforce_spine_contract(paths, fm, marker, issue_id)
    if contract_err:
        sys.stderr.write(contract_err)
        return 2

    # Wiring contract (RCA 2026-06-24): a closeout gate verified "tests pass in
    # this tree", never "the work is actually committed". A created-but-unstaged
    # file passed every gate and vanished on a fresh checkout. This blocks close
    # until every allowed_file that exists on disk is git-tracked in its own repo
    # (nested repos resolve via the file's directory).
    wiring_err = _enforce_wiring_contract(paths, fm, issue_id)
    if wiring_err:
        sys.stderr.write(wiring_err)
        return 2

    # Deliverable-count lock: the count was snapshotted at load/approve, so a
    # mid-issue spec edit cannot shrink the promise; only an explicit
    # founder-gated amend re-snapshots it. Absent snapshot = pre-lock spec,
    # old rules, no check.
    locked_count = state.get("deliverables_count_snapshot")
    if locked_count is not None:
        checked, listed = _count_checked_deliverables(text)
        if checked != locked_count:
            sys.stderr.write(
                f"cannot close {issue_id}: deliverables lock — the spec "
                f"promises {locked_count} deliverable(s), {checked} checked "
                f"under '## Deliverables' ({listed} listed). Check off what "
                "shipped, or amend the spec via /issue-amend (founder-gated).\n"
            )
            return 2

    # The `verified` receipt must still match the evidence that produced it.
    # Without this, close trusts a field anyone with filesystem access can type.
    if state["receipts"].get("verified") and _contract(state) < 2:
        expected = _evidence_seal(issue_id, state.get("verified_evidence") or [])
        if state.get("verified_seal") != expected:
            sys.stderr.write(
                f"cannot close {issue_id}: the verified receipt does not match "
                "its evidence.\n"
                "Either the receipt was written without running the checks, or "
                "the recorded\nevidence was edited afterwards. Re-run "
                "`issue_runner.py verify`.\n")
            return 2

    # Same bar as `verified` above: the receipt must still match the artifacts
    # that produced it, and every review kind must be present. Without this,
    # close trusts a field anyone with filesystem access can type.
    if state["receipts"].get("reviewed"):
        completions = state.get("review_completions") or {}
        missing = [k for k in _required_review_kinds(sized) if k not in completions]
        if missing:
            sys.stderr.write(
                f"cannot close {issue_id}: the reviewed receipt is set but "
                f"{missing} never completed, and size class {sized['class']} "
                f"({sized['reasons'][0]}) needs it. If the change grew after its "
                "review, run /issue-review for the missing kind.\n")
            return 2
        # REREAD the artifacts. The seal proves the stored RECORD is
        # self-consistent; it says nothing about the file still being there.
        # Codex round 7, with a repro: delete the artifact after
        # complete-review and close still passed, because both sides of the
        # comparison came from the same cached metadata. Sealing a hash you
        # never recompute is a checksum of your own memory.
        for kind, c in sorted(completions.items()):
            raw = c.get("artifact_path")
            if not raw:
                sys.stderr.write(
                    f"cannot close {issue_id}: the {kind} completion records no "
                    "artifact path.\n")
                return 2
            art = Path(raw)
            if not art.is_absolute():
                art = paths.repo_root / art
            if not art.is_file():
                sys.stderr.write(
                    f"cannot close {issue_id}: the {kind} reviewer artifact is "
                    f"gone: {art}\n"
                    "The receipt attests to a file that no longer exists. "
                    "Re-run the review.\n")
                return 2
            blob = art.read_bytes()
            if not blob.strip():
                sys.stderr.write(
                    f"cannot close {issue_id}: the {kind} reviewer artifact is "
                    f"now empty: {art}\n")
                return 2
            # sha256 alone. A byte-count comparison here is subsumed by the
            # hash -- no tamper can change the length without changing the
            # digest -- so it is a branch no test can isolate, and an
            # unkillable branch is one nobody can prove works. The count stays
            # in the SEAL payload, where it is data rather than a check.
            if hashlib.sha256(blob).hexdigest() != c.get("artifact_sha256"):
                sys.stderr.write(
                    f"cannot close {issue_id}: the {kind} reviewer artifact "
                    f"changed after it was recorded: {art}\n"
                    "Re-run `issue_runner.py complete-review "
                    f"{kind}` against the current output.\n")
                return 2

        if state.get("reviewed_seal") != _review_seal(issue_id, completions):
            sys.stderr.write(
                f"cannot close {issue_id}: the reviewed receipt does not match "
                "its reviewer artifacts.\n"
                "Either the receipt was written without a review, or the "
                "recorded evidence was\nedited afterwards. Re-run "
                "`issue_runner.py complete-review <kind>`.\n")
            return 2

    closed_at = _now_iso()
    receipt = {
        "issue_id": issue_id,
        "prd_id": marker["prd_id"],
        "finding_id": marker["finding_id"],
        "closed_at": closed_at,
        "verified_at": state["receipts"].get("verified"),
        "reviewed_at": state["receipts"].get("reviewed"),
        "findings_triaged_at": state["receipts"].get("findings_triaged"),
        "commit_sha": sha,
    }
    finding_class = _closed_finding_class(paths, marker["prd_id"], marker["finding_id"])
    if finding_class is not None:
        receipt["finding_class"] = finding_class
    proof = ((state.get("verified_green") or {}).get("repeats") or {}).get("proof")
    if proof:
        receipt["repeats"] = proof      # ci_reverify.py asks GitHub about it again on the PR
    if runtime_ref is not None:
        receipt["runtime_receipt"] = runtime_ref
    ran = state.get("ran_evidence") if state["receipts"].get(RAN_FIELD) else None
    owed = bool(state.get("run_step_snapshot")) and not ran
    if owed:
        receipt["after_the_merge"] = "pending"
    if ran:
        receipt["ran_evidence"] = _public_ran(ran)
    if state.get("reopened_from"):
        receipt["reopened_from"] = state["reopened_from"]
    landed = _append_receipt(paths.receipts_path, receipt)
    new_text = re.sub(
        r"(?m)^status:\s*.+$", "status: closed", text, count=1
    )
    amendments = state.get("amendments") or []
    if amendments:
        new_text = _append_amendments_footer(new_text, amendments)
    path.write_text(new_text)
    _write_state(paths, _empty_state())
    print(json.dumps({
        "closed": issue_id,
        "spec": str(path.relative_to(paths.repo_root)),
        "amendments_flushed": len(amendments),
        "commit_sha": sha,
        "receipt": _rel(paths, landed),
        "run": (f"exit {ran['exit_code']} in {ran['checkout']} at {ran['checkout_head'][:12]}" if ran
                else "after the merge: pending" if owed
                else "not declared: this issue proves the build and says nothing about a run"),
    }))
    return 0


def _file_is_git_tracked(abspath) -> bool:
    """True iff abspath is tracked in whatever git repo contains it. Runs git
    from the file's own directory so a NESTED repo (a project repo inside the
    instance) resolves to its own index, not the outer one."""
    import subprocess as _subprocess
    try:
        result = _subprocess.run(
            ["git", "-C", str(abspath.parent), "ls-files", "--error-unmatch",
             str(abspath)],
            capture_output=True, text=True,
        )
        return result.returncode == 0
    except OSError:
        return False


def _enforce_wiring_contract(paths, fm: dict, issue_id: str) -> str:
    """Block close when an allowed_file that EXISTS on disk is not git-tracked.

    Catches the create-but-never-stage miss: a new source/test file passes a
    working-tree gate (it is there, tests pass) but was never committed, so it
    vanishes on a fresh checkout and its standing gate cannot run. Only the
    issue's own declared files are checked, so there are no false positives from
    unrelated untracked files."""
    allowed = fm.get("allowed_files") or []
    untracked = []
    for rel in allowed:
        abspath = paths.repo_root / rel
        if abspath.exists() and not _file_is_git_tracked(abspath):
            untracked.append(rel)
    if not untracked:
        return ""
    lines = [
        f"cannot close {issue_id}: wiring contract failed — "
        f"{len(untracked)} allowed_file(s) exist on disk but are NOT git-tracked "
        "(created but never committed; they would vanish on a fresh checkout and "
        "their gate could not run):",
    ]
    lines += [f"    - {u}" for u in untracked]
    lines.append("  Fix: commit them (git add <file>), then re-run close.")
    return "\n".join(lines) + "\n"


_DELETES_EXCLUDE = ("tests/", ".prd-os/", "docs/", "q-system/output/")


def _enforce_spine_contract(paths, fm: dict, marker: dict, issue_id: str) -> str:
    """Returns an error string (close aborts) or '' (close proceeds)."""
    import subprocess as _subprocess
    deletes = fm.get("deletes") or []
    if isinstance(deletes, str):
        deletes = [deletes]
    if deletes:
        # The deletion rule targets the COMMITTED tree (untracked files are
        # not shipped); the type list covers every text-source family so a
        # bypass cannot hide in JS/CSS/config (codex finding).
        tracked = _subprocess.run(
            ["git", "ls-files", "*.py", "*.html", "*.js", "*.ts", "*.css",
             "*.sh", "*.yaml", "*.yml", "*.md", "*.json"],
            cwd=paths.repo_root, capture_output=True, text=True).stdout.splitlines()
        tracked = [f for f in tracked
                   if not any(part in f for part in _DELETES_EXCLUDE)]
        import re as _re
        for pattern in deletes:
            rx = _re.compile(pattern)
            for rel in tracked:
                try:
                    content = (paths.repo_root / rel).read_text(errors="ignore")
                except OSError:
                    continue
                if rx.search(content):
                    return (f"cannot close {issue_id}: deletes pattern "
                            f"{pattern!r} still present in {rel} — the old "
                            "path must be GONE, not shadowed.\n")
    bypass_check = _decode_bypass_check(fm.get("bypass_check") or "")
    if bypass_check:
        # RUN it before recording it. Registration alone wrote a permanently
        # red standing gate into a registry that only grows and has no
        # hand-clear (sp-50db1764): measured across 64 open issue specs, 2 of
        # the 6 reachable bypass_checks exited 5 (pytest collected nothing).
        # A green that was never executed is not evidence of anything.
        import subprocess as _subprocess_run
        try:
            result = _subprocess_run.run(
                bypass_check, shell=True, cwd=paths.repo_root,
                capture_output=True, text=True, timeout=900)
        except _subprocess_run.TimeoutExpired:
            return (f"cannot close {issue_id}: bypass_check exceeded 900s "
                    "without exiting — nothing registered.\n")
        if result.returncode == 5:
            tail = "\n".join(
                (result.stdout + result.stderr).strip().splitlines()[-5:])
            return (f"cannot close {issue_id}: bypass_check exited 5 "
                    "(pytest collected NOTHING — a zero-selection gate can "
                    f"never go green):\n{tail}\n")
        if result.returncode != 0:
            tail = "\n".join(
                (result.stdout + result.stderr).strip().splitlines()[-5:])
            return (f"cannot close {issue_id}: bypass_check exited "
                    f"{result.returncode}:\n{tail}\n")
        try:
            _use_prd_os(paths.repo_root)
            import prd_runner as _prd_runner
            from config import load as _load_config
            cfg = _load_config(paths.repo_root)
            # LIFECYCLE IS EXPLICIT, NEVER DEFAULTED. Scar 2026-08-24 (ASK-1038):
            # this call omitted `lifecycle=`, so it took LEGACY_GATE_LIFECYCLE,
            # which is "historical-receipt" -- the one value `gates run` filters
            # OUT before executing. The only producer of gates was writing the
            # one lifecycle the only consumer refuses to run, so `gates run`
            # printed "all 0 regression gates green" against a 47-gate registry
            # and had executed nothing since 2026-07-26. 47 closeouts registered
            # a permanent proof; all 47 were inert from the moment they landed.
            #
            # A bypass_check IS a permanent regression proof -- that is what the
            # registry section header calls it -- so `regression` is the correct
            # value and it is passed here rather than relied on as a default.
            # "legacy" in the constant's name reads as "applies to old rows" to
            # every reviewer, which is exactly why nobody caught it for 29 days.
            out = _prd_runner.gate_register(
                cfg, prd_id=marker["prd_id"], issue_id=issue_id,
                command=bypass_check, lifecycle="regression")
        except Exception as exc:
            return (f"cannot close {issue_id}: bypass_check gate registration "
                    f"failed ({exc}) — the permanent registry must record it "
                    "before close.\n")
        sys.stderr.write(f"gate registered: {out['gate_id']}\n")
    return ""


def _render_amendment_entries(amendments: list) -> str:
    lines: list[str] = []
    for entry in amendments:
        lines.append("")
        lines.append(f"### {entry.get('timestamp', '')}")
        lines.append(f"Reason: {entry.get('reason', '').strip()}")
        lines.append("")
        lines.append("Before:")
        old = entry.get("old_snapshot", {}) or {}
        lines.append(f"- allowed_files: {old.get('allowed_files', [])}")
        lines.append(f"- required_checks: {old.get('required_checks', [])}")
        lines.append(f"- disallowed_files: {old.get('disallowed_files', [])}")
        if old.get("run_step"):
            lines.append(f"- run_step: {old['run_step']}")
        lines.append("")
        lines.append("After:")
        new = entry.get("new_snapshot", {}) or {}
        lines.append(f"- allowed_files: {new.get('allowed_files', [])}")
        lines.append(f"- required_checks: {new.get('required_checks', [])}")
        lines.append(f"- disallowed_files: {new.get('disallowed_files', [])}")
        if new.get("run_step"):
            lines.append(f"- run_step: {new['run_step']}")
    return "\n".join(lines) + "\n"


def _append_amendments_footer(text: str, amendments: list) -> str:
    """Append unflushed amendment entries under an '## Amendments' section.

    If the section already exists (spec closed once, reopened, amended, closed
    again — unusual but possible), new entries append below without duplicating
    the header.
    """
    entries = _render_amendment_entries(amendments)
    separator = "" if text.endswith("\n") else "\n"
    if "## Amendments" in text:
        return text + separator + entries
    return text + separator + "\n## Amendments\n" + entries


def cmd_clear(paths: Paths, args: argparse.Namespace) -> int:
    _write_state(paths, _empty_state())
    print("cleared")
    return 0


def cmd_allowed_files(paths: Paths, args: argparse.Namespace) -> int:
    state = _read_state(paths)
    if not state.get("issue_id"):
        sys.stderr.write("no active issue\n")
        return 2
    print(json.dumps(state.get("allowed_files_snapshot", [])))
    return 0


def _required_review_kinds(sized: dict) -> list[str]:
    """The kinds a `reviewed` receipt needs: every kind the class gives a slot."""
    caps = check_budget.depth(sized["class"])["review_cap"]
    return [k for k in REVIEW_KINDS if caps[k] > 0]


def _tree_delta(repo_root: Path, old: str | None, new: str | None) -> str | None:
    """Unified diff old..new (no context lines), or None when it cannot be built."""
    if not old or not new:
        return None
    try:
        return subprocess.run(["git", "diff", "--no-color", "-U0", "--no-ext-diff", old, new],
                              cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return None


def _findings_records(paths: Paths, issue_id: str) -> list:
    path = _findings_path(paths, issue_id)
    if not path.is_file():
        return []
    out = []
    for raw in path.read_text().splitlines():
        if raw.strip():
            try:
                out.append(json.loads(raw))
            except ValueError:
                continue
    return out


def _used_grants(state: dict) -> set:
    return {e.get("grant") for e in state.get("review_log", []) if e.get("grant")}


def _round_verdict(paths: Paths, state: dict, kind: str, current: int, cap: int) -> tuple:
    """(allowed, refusal-or-empty, grant_id-or-None) for claiming round current+1 of `kind`.

    Two rules, both in code (ASK-6627):
      - the size class's cap;
      - a round after the first only when the previous round of this kind RECORDED a blocker
        or major (founder ruling 2026-11-14: "a second round only for a blocker or major,
        delta only"). A round that raised nothing, or that never recorded its findings, does
        not earn another.
    A refusal on either is lifted only by a grant for this issue, this kind and this exact
    worktree tree that no earlier claim used. The grant id is returned so the claim records it
    in review_log, which is what "used" means.
    """
    issue_id = state["issue_id"]
    refusal = ""
    if current >= cap:
        refusal = (f"review cap reached for {kind}: {current}/{cap}. Findings beyond this "
                   f"round should auto-defer.")
    elif current >= 1:
        got = issue_findings.previous_round_severities(
            _findings_records(paths, issue_id), kind, current)
        if not got & {"blocker", "major"}:
            seen = ("only " + ", ".join(sorted(x for x in got if x))) if got else "no findings"
            refusal = (f"a {kind} round {current + 1} needs round {current} to have recorded a "
                       f"blocker or major (founder ruling 2026-11-14: a second round only for "
                       f"a blocker or major, delta only). Round {current} recorded {seen}. "
                       f"Record its findings with issue_findings.py add first, or fix and close.")
    if not refusal:
        return True, "", None
    grant, why = _grant_reader(issue_id, kind, _review_tree(paths) or "",
                               _used_grants(state))
    if grant is None:
        # The decision run is named only when its gate would not refuse this very state
        # (state-walk finding: it was named on a state it refuses, e.g. round 1 recorded
        # nothing and the content is unchanged).
        help_ = review_cap_grants.decide_help(
            "issue", issue_id, kind, _cap_evidence(paths, state, kind),
            review_cap_grants.existing_grants(_grant_ledger))
        return False, f"{refusal} No grant: {why}. {help_}", None
    return True, "", grant["id"]


def _cap_evidence(paths: Paths, state: dict, kind: str) -> dict:
    """What the decision run reads, and what a refusal checks before it names that run."""
    issue_id = state.get("issue_id")
    now = _review_tree(paths) or ""
    log = state.get("review_log", [])
    last = next((e.get("tree") for e in reversed(log) if e.get("kind") == kind), None) or ""
    open_findings = [{"id": r.get("id"), "severity": r.get("severity")}
                     for r in _findings_records(paths, issue_id) if r.get("disposition") == "pending"]
    return {"subject_type": "issue", "subject": issue_id, "review_kind": kind, "digest": now,
            "last_reviewed_digest": last, "delta": bool(last) and bool(now) and now != last,
            "open_findings": open_findings,
            "rounds_used": len([e for e in log if e.get("kind") == kind])}


def cmd_cap_evidence(paths: Paths, args: argparse.Namespace) -> int:
    """Print what the decision run reads before it grants an extra round (read-only).

    review-cap-decide.py runs this itself, so the evidence is computed from this issue's own
    state and findings, never taken from the agent that is asking for the round.
    """
    state = _read_state(paths)
    if not state.get("issue_id"):
        sys.stderr.write("no active issue\n")
        return 2
    print(json.dumps(_cap_evidence(paths, state, args.kind)))
    return 0


def _open_claim(state: dict, kind: str):
    """The latest claimed round of `kind` that no completion has closed, or None.

    Mirrors the PRD side's review_rounds._open_claim. Scar (PR #1202 round 3): a claim whose
    reviewer never returned had no exit. The second-round rule needs a recorded blocker or
    major and the decision gate needs one or a delta, and a round that never finished has
    neither, so both refused the same state and the issue sat on a slot nothing could fill.
    A claimed-but-unfinished round is retried, not recounted.
    """
    done = ((state.get("review_completions") or {}).get(kind) or {}).get("round") or 0
    for e in reversed(state.get("review_log") or []):
        if e.get("kind") == kind:
            return e if (e.get("round") or 0) > done else None
    return None


def cmd_record_review(paths: Paths, args: argparse.Namespace) -> int:
    if args.kind not in REVIEW_KINDS:
        sys.stderr.write(f"kind must be one of {REVIEW_KINDS}; got {args.kind!r}\n")
        return 2
    state = _read_state(paths)
    if not state.get("issue_id"):
        sys.stderr.write("no active issue\n")
        return 2
    rounds = state.setdefault("review_rounds", {k: 0 for k in REVIEW_KINDS})
    current = rounds.get(args.kind, 0)
    # ASK-3827: the cap is the one the diff's size class earns, read fresh on every claim,
    # so a change that grows between rounds earns the bigger budget.
    sized = check_budget.size_class(paths.repo_root)
    caps = check_budget.depth(sized["class"])["review_cap"]
    cap = caps[args.kind]
    reuse = _open_claim(state, args.kind)
    if reuse:
        allowed, refusal, grant_id = True, "", None
    else:
        allowed, refusal, grant_id = _round_verdict(paths, state, args.kind, current, cap)
    if args.dry:
        sys.stderr.write(f"size class {sized['class']}: cap: standard {caps['standard']}, "
                         f"adversarial {caps['adversarial']} ({'; '.join(sized['reasons'])})\n")
        print(json.dumps({"dry": True, "kind": args.kind, "size_class": sized["class"],
                          "reasons": sized["reasons"], "caps": caps, "round": current,
                          "would_claim": allowed, "reuse": bool(reuse),
                          # The cause, so a caller never guesses it from a boolean (PR #1202
                          # round 3: the import precheck called every refusal "cap reached").
                          "refusal": refusal}))
        return 0
    if reuse:
        print(json.dumps({"kind": args.kind, "round": reuse["round"], "cap": cap,
                          "capped": rounds[args.kind] >= cap, "size_class": sized["class"],
                          "caps": caps, "reuse": True}))
        return 0
    if not allowed:
        sys.stderr.write(f"{refusal} (size class {sized['class']}: {sized['reasons'][0]})\n")
        return 2
    rounds[args.kind] = current + 1
    # The delta this round is measured against: the tree the previous round of this kind read.
    # issue_findings.py add reads the context file; no context means no claim, no filter.
    tree = _review_tree(paths)
    log = state.setdefault("review_log", [])
    prior_tree = next((e.get("tree") for e in reversed(log) if e.get("kind") == args.kind), None)
    entry = {"kind": args.kind, "round": rounds[args.kind], "tree": tree, "at": _now_iso()}
    if grant_id:
        entry["grant"] = grant_id  # the use: _used_grants reads it back
    log.append(entry)
    ctx_path = issue_findings.context_path(paths.repo_root, state["issue_id"])
    ctx_path.parent.mkdir(parents=True, exist_ok=True)
    ctx_path.write_text(json.dumps({
        "issue_id": state["issue_id"], "kind": args.kind, "round": rounds[args.kind],
        "delta": _tree_delta(paths.repo_root, prior_tree, tree) if prior_tree else None,
    }))
    # CLAIMS THE SLOT. Deliberately does NOT write the `reviewed` receipt.
    #
    # It did, for one commit, and Codex caught it with a reproducer (PR #110
    # round 2): /issue-review claims the slot BEFORE the reviewer runs, so the
    # receipt landed on a review that had not happened yet. An interrupted or
    # errored review then left a valid-looking `reviewed` receipt and close
    # accepted it. That is the exact class this file exists to kill -- a receipt
    # written by code that computed nothing -- reintroduced by the fix for it.
    #
    # Claiming a slot and completing a review are two facts. `complete-review`
    # writes the receipt, and only after a verdict is durably recorded.
    _write_state(paths, state)
    print(json.dumps({
        "kind": args.kind,
        "round": rounds[args.kind],
        "cap": cap,
        "capped": rounds[args.kind] >= cap,
        "size_class": sized["class"],
        "caps": caps,
    }))
    return 0


def cmd_complete_review(paths: Paths, args: argparse.Namespace) -> int:
    """Record that a review actually finished, then write the `reviewed` receipt.

    The receipt is a function of a durably-stored verdict, never of intent to
    review. Refuses if no slot was claimed for this kind, so the completion can
    never precede the round it belongs to.
    """
    if args.kind not in REVIEW_KINDS:
        sys.stderr.write(f"kind must be one of {REVIEW_KINDS}; got {args.kind!r}\n")
        return 2
    state = _read_state(paths)
    if not state.get("issue_id"):
        sys.stderr.write("no active issue\n")
        return 2
    claimed = (state.get("review_rounds") or {}).get(args.kind, 0)
    if not claimed:
        sys.stderr.write(
            f"no {args.kind} review round was claimed; run "
            f"`record-review {args.kind}` before the reviewer, and "
            f"`complete-review {args.kind}` after it returns.\n")
        return 2
    if not (args.verdict or "").strip():
        sys.stderr.write("--verdict must be a non-empty verdict from the reviewer\n")
        return 2
    # The artifact is the evidence. A verdict typed without one is a claim.
    artifact = Path(args.evidence_file)
    if not artifact.is_absolute():
        artifact = paths.repo_root / artifact
    if not artifact.is_file():
        sys.stderr.write(
            f"--evidence-file does not exist: {artifact}\n"
            "The reviewer's own output IS the evidence. Write it to a file and "
            "pass that path;\na clean pass records an explicit "
            "'ran, found nothing' artifact rather than an absence.\n")
        return 2
    blob = artifact.read_bytes()
    if not blob.strip():
        sys.stderr.write(f"--evidence-file is empty: {artifact}\n")
        return 2
    completions = state.setdefault("review_completions", {})
    completions[args.kind] = {
        "verdict": args.verdict,
        "round": claimed,
        "completed_at": _now_iso(),
        "artifact_path": str(artifact),
        "artifact_sha256": hashlib.sha256(blob).hexdigest(),
        "artifact_bytes": len(blob),
    }
    # The receipt attests that THE REVIEW happened, and /issue-review requires
    # two kinds. Writing it after the first completion let `close` report
    # reviewed work while the adversarial pass had never run -- Codex caught
    # exactly that, twice (PR #110 rounds 2 and 3). One completion is not the
    # review; it is half of it. Which kinds make it whole is the size class's call
    # (ASK-3827): an S change earns no adversarial pass, so its standard pass is whole.
    sized = check_budget.size_class(paths.repo_root)
    missing = [k for k in _required_review_kinds(sized) if k not in completions]
    if missing:
        _write_state(paths, state)
        print(json.dumps({"recorded": args.kind, "verdict": args.verdict,
                          "awaiting": missing, "reviewed": None,
                          "size_class": sized["class"]}))
        return 0
    state["reviewed_seal"] = _review_seal(state["issue_id"], completions)
    stamp = _write_receipt(paths, state, "reviewed")
    print(json.dumps({"reviewed": state["issue_id"], "kind": args.kind,
                      "verdict": args.verdict, "at": stamp}))
    return 0


REVIEWER_CONTEXT = "kipi/reviewer-approved"
IMPORT_RULING = ("one review per issue through pr-review-agent.sh, a second round only for a "
                 "blocker or major, delta only")
NO_READ = "no model read"
_VERDICT_LINE = re.compile(r"\A## Verdict: (APPROVE(?: WITH NITS)?)[ \t]*$", re.M)
# The public-repo floor body (pr-verdict-lib.sh review_public_counts_line) has no heading:
# "[DEGRADED (...). ]Verdict: APPROVE. Findings: N. ...". PR #815 round 1: a real approve
# under a success status refused because only the heading form matched.
_FLOOR_VERDICT = re.compile(
    r"\A(?:DEGRADED \([^)]*\)\. )?Verdict: (APPROVE(?: WITH NITS)?)\. Findings: ")
# Any verdict, approving or not: a REQUEST CHANGES round carries findings too (ASK-5005).
_VERDICT_ANY = re.compile(r"\A## Verdict: [A-Z]", re.M)
_FLOOR_ANY = re.compile(r"\A(?:DEGRADED \([^)]*\)\. )?Verdict: [A-Z][A-Z ]*\. Findings: ")


def _approve_word(body: str) -> str | None:
    m = _VERDICT_LINE.search(body) or _FLOOR_VERDICT.search(body)
    return m.group(1) if m else None


def _gh_json(*args: str):
    # PR #815 round 1: no gh on PATH raised FileNotFoundError past the refusal path as a
    # traceback and rc=1. A missing or hung gh is a refusal like any other.
    try:
        r = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"gh {' '.join(args[:2])}: {exc}") from exc
    if r.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args[:2])}: {(r.stderr or r.stdout).strip()[:200]}")
    return json.loads(r.stdout)


SECOND_SEAT_CONTEXT = "kipi/codex-approved"
# Each writer's text, word for word: receipt-carry-approval.sh writes `_CARRIED`,
# pr-review-agent.sh post_reviewer_status writes `_CARRIED_TO`, review-risk-lib.sh risk_promote
# writes `_SECOND_SEAT`. The second one was missing: PR 1524 was approved, took main in, and its
# approval could not be imported (2026-12-23).
_CARRIED = re.compile(r"\Acarried from ([0-9a-f]{7,40}) \(")
_CARRIED_TO = re.compile(r"\Acarried ([0-9a-f]{7,40})->([0-9a-f]{7,40}), PR diff unchanged")
_SECOND_SEAT = "risk: reviewer + second signal: "
_COMMENT_URL = re.compile(r"#issuecomment-(\d+)$")
_CARRY_DEPTH = 10


def _linked_approval(repo: str, pr: str, status: dict) -> dict:
    """The approving comment `status` links, checked for author, PR and verdict line."""
    m = _COMMENT_URL.search(status.get("target_url") or "")
    if not m:
        raise ValueError(f"the {status.get('context')} status links no PR comment "
                         f"({status.get('target_url')!r}), so there is no verdict to copy")
    comment = _gh_json("api", f"repos/{repo}/issues/comments/{m.group(1)}")
    author = (comment.get("user") or {}).get("login")
    poster = (status.get("creator") or {}).get("login")
    if not author or author != poster:
        raise ValueError(f"the linked comment is by {author!r} and the status by {poster!r}; the "
                         "verdict must come from the reviewer that set the status")
    if not str(comment.get("issue_url", "")).endswith(f"/issues/{pr}"):
        raise ValueError(f"the linked comment is not on {repo}#{pr}")
    if not _approve_word(comment.get("body") or ""):
        raise ValueError("the linked comment does not open with an approving verdict line")
    return comment


def _approval(repo: str, pr: str, sha: str, depth: int = 0, no_read: str | None = None) -> dict:
    """The approval on `sha`: {form, status, comment, url, and where it came from}.

    FOUR FORMS (ASK-3829), read off live heads on 2026-12-22. Only the first two link their
    comment on the approving status, so a ticket approved in either of the others had no
    verdict to import and could not close:
      linked comment     the status links the reviewer's comment
      public floor line  the same, and the comment is the counts-only line a public repo gets
      carried approval   receipt-carry-approval.sh or pr-review-agent.sh moved it from an earlier
                         head of this PR; the approval on that head is what is imported
      second seat        a risk hold kept the reviewer's approval waiting for the second seat
    """
    statuses = _gh_json("api", f"repos/{repo}/commits/{sha}/statuses?per_page=100")
    ours = [st for st in statuses if st.get("context") == REVIEWER_CONTEXT]
    if not ours:
        raise ValueError(f"no {REVIEWER_CONTEXT} verdict on {repo}#{pr} head {sha[:12]}. Either "
                         "the reviewer has not run on this head or the head moved since its review")
    newest = ours[0]   # the statuses API lists newest first; the merge gate reads the same one
    said = newest.get("description") or "no description"
    if newest.get("state") != "success":
        raise ValueError(f"the newest {REVIEWER_CONTEXT} on {sha[:12]} is {newest.get('state')} "
                         f"({said}). Only an approve imports")
    carried = _CARRIED.match(said)
    carried_to = _CARRIED_TO.match(said)
    if (carried or carried_to) and not newest.get("target_url"):
        if carried_to:
            if not sha.startswith(carried_to.group(2)):
                raise ValueError(f"the {REVIEWER_CONTEXT} status was carried to "
                                 f"{carried_to.group(2)}, not to this head {sha[:12]}")
            source = carried_to.group(1)
        else:
            source = carried.group(1)
        if depth >= _CARRY_DEPTH:
            raise ValueError(f"the approval on {sha[:12]} was carried more than {_CARRY_DEPTH} times")
        found = _approval(repo, pr, source, depth + 1, no_read)
        if (found["status"].get("creator") or {}).get("login") != (newest.get("creator") or {}).get("login"):
            raise ValueError(f"the approval on {sha[:12]} was carried by someone other than the "
                             "reviewer that gave it")
        seat_urls = list(found.get("carried_seat_urls") or [])
        seat = next((st for st in statuses if st.get("context") == SECOND_SEAT_CONTEXT), None)
        if (seat is not None and seat.get("state") == "success"
                and _COMMENT_URL.search(seat.get("target_url") or "")):
            seat_urls.append(seat["target_url"])
        return {**found, "form": NO_READ if found["form"] == NO_READ else "carried approval", "carried_from": source,
                "carried_seat_urls": seat_urls}
    if said.startswith(_SECOND_SEAT) and not newest.get("target_url"):
        # The first reader's newest linked word. A change of normal risk has no hold: when two readers
        # were started together, the second one's status stands on a plain approval (PR 1816).
        held = next((st for st in ours[1:] if st.get("target_url")), None)
        if held is None or not (held.get("state") == "success" or (
                held.get("state") == "pending" and str(held.get("description")).startswith("risk hold"))):
            raise ValueError(f"{sha[:12]} was released by a second signal and no approval below it "
                             "links a comment, so there is no verdict to copy")
        seat = next((st for st in statuses if st.get("context") == SECOND_SEAT_CONTEXT), None)
        if seat is None or seat.get("state") != "success":
            raise ValueError(f"{sha[:12]} was released by a second signal, and the second seat "
                             f"({SECOND_SEAT_CONTEXT}) did not approve it")
        try:
            second = _linked_approval(repo, pr, seat)
        except ValueError as exc:
            raise ValueError(f"the second seat's approval does not hold: {exc}") from exc
        return {"form": "second seat", "status": held, "comment": _linked_approval(repo, pr, held),
                "url": held["target_url"], "second_seat_url": seat["target_url"],
                "second_comment": second}
    if "no model review" in said:
        if no_read:   # ASK-3829: the kind of the files says so, never the words of the status
            return {"form": NO_READ, "status": newest, "url": None, "comment": {"user": newest["creator"], "body": (
                f"Verdict: APPROVE. Findings: 0. No model read: {no_read} gets none (work-rules.json). Status: {said}\n")}}
        raise ValueError(f"the approval on {sha[:12]} is {said!r}. A light lane status opens the "
                         "merge gate; no model review ran, so there is no verdict to import")
    comment = _linked_approval(repo, pr, newest)
    form = "linked comment" if _VERDICT_LINE.search(comment["body"]) else "public floor line"
    return {"form": form, "status": newest, "comment": comment, "url": newest["target_url"]}


def _read_pr_verdict(repo: str, pr: str, local: str | None, no_read: str | None = None) -> tuple[str, dict]:
    """(head, approval) for the approving verdict on the PR's current head; see `_approval`.

    Raises ValueError with the refusal reason. The binding is the status, not the comment:
    pr-review-agent.sh posts kipi/reviewer-approved on the sha it reviewed with the comment
    as target_url, and the comment body carries no sha.
    """
    head = _gh_json("pr", "view", pr, "--repo", repo, "--json", "headRefOid")["headRefOid"]
    if local != head:
        raise ValueError(f"{repo}#{pr} head is {head[:12]} but this tree is at "
                         f"{(local or 'no commit')[:12]}. The verdict covers different code; push "
                         "this tree and let pr-review-agent.sh review its head")
    found = _approval(repo, pr, head, no_read=no_read)
    again = _gh_json("pr", "view", pr, "--repo", repo, "--json", "headRefOid")["headRefOid"]
    if again != head:
        raise ValueError(f"{repo}#{pr} head moved during the import ({head[:12]} then {again[:12]})")
    return head, found


def _refused_review(repo: str, pr: str, root: Path, local: str | None):
    """A refused head's findings are read before the repair is pushed; None if nothing refused."""
    head = _gh_json("pr", "view", pr, "--repo", repo, "--json", "headRefOid")["headRefOid"]
    statuses = _gh_json("api", f"repos/{repo}/commits/{head}/statuses?per_page=100")
    ours = [st for st in statuses if st.get("context") == REVIEWER_CONTEXT]
    if not ours or ours[0].get("state") != "failure":
        return None
    # A reader started twice posts its recorded refusal again, and that post links no comment (PR 1934): under a
    # red word the newest post with a link counts, when it is a refusal too.
    linked = []
    for context in (REVIEWER_CONTEXT, SECOND_SEAT_CONTEXT):
        own = [st for st in statuses if st.get("context") == context]
        read = next((st for st in own if _COMMENT_URL.search(st.get("target_url") or "")), None)
        if read and own[0].get("state") == "failure" == read.get("state"):
            linked.append(read)
    if not linked:
        return None
    if local != head and subprocess.run(
            ["git", "merge-base", "--is-ancestor", head, local or ""], cwd=root,
            capture_output=True).returncode != 0:
        raise ValueError(f"{repo}#{pr} head is {head[:12]} but this tree is at "
                         f"{(local or 'no commit')[:12]}")
    return (head, (linked[0].get("creator") or {}).get("login"),   # GitHub's own floor is another login
            max(int(_COMMENT_URL.search(s["target_url"]).group(1)) for s in linked))


_SEVERITY_ROW = re.compile(r"\A(blocker|major|minor|nit)\|", re.I)
_LINE_SUFFIX = re.compile(r":\d+(?:-\d+)?\Z")


def _reviewer_rounds(repo: str, pr: str, reviewer: str, upto: int) -> list[dict]:
    """Every verdict comment `reviewer` posted on the PR, up to the approving one.

    WHY ALL ROUNDS (ASK-5005). Chief #432: rounds 1 and 2 held 9 findings, one major, in
    comments before the approving one. Reading only the approving comment left the ledger
    empty and triage passed with nothing to check. A later comment is not this import's.
    """
    try:
        r = subprocess.run(["gh", "api", f"repos/{repo}/issues/{pr}/comments?per_page=100",
                            "--paginate", "--jq", ".[]"],
                           capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"gh api comments: {exc}") from exc
    if r.returncode != 0:
        raise RuntimeError(f"gh api comments: {(r.stderr or r.stdout).strip()[:200]}")
    out = []
    for line in r.stdout.splitlines():
        if not line.strip():
            continue
        c = json.loads(line)
        if ((c.get("user") or {}).get("login") == reviewer and int(c.get("id", 0)) <= upto
                and (_VERDICT_ANY.search(c.get("body") or "")
                     or _FLOOR_ANY.search(c.get("body") or ""))):
            out.append(c)
    return out


def _comment_findings(body: str) -> list[dict]:
    """Rows of the FIRST complete FINDINGS block in one verdict comment.

    First, not last: pr-review-agent.sh posts its canonical block (already picked by
    findings_block) at the top, and the raw reviewer output below it can echo a template
    block. Row shape: severity|claim|path[:line][|nonblocking]; a claim may hold '|'.
    """
    m = re.search(r"^FINDINGS:[ \t]*\n(.*?)^END FINDINGS", body, re.M | re.S)
    rows = []
    for line in (m.group(1).splitlines() if m else []):
        line = line.strip()
        if not _SEVERITY_ROW.match(line):
            continue
        parts = line.split("|")
        nonblocking = len(parts) > 3 and parts[-1].strip().lower() == "nonblocking"
        if nonblocking:
            parts = parts[:-1]
        if len(parts) < 3:
            continue
        loc = parts[-1].strip()
        claim = "|".join(parts[1:-1]).strip()
        if not loc or not claim:
            continue
        path = _LINE_SUFFIX.sub("", loc)
        text = claim + (f" ({loc})" if loc != path else "")
        if nonblocking:
            text += " [reviewer marked nonblocking]"
        rows.append({"severity": parts[0].lower(), "body": text, "affected_path": path})
    return rows


_STATED_COUNT = re.compile(r"(?:^|\. )Findings: (\d+)", re.M)


def _stated_count(body: str) -> int:
    m = _STATED_COUNT.search(body)
    return int(m.group(1)) if m else 0


def _local_review_rows(repo: str, pr: str) -> list[dict]:
    """Rows from pr-review-agent.sh's own review records of this PR on this machine.

    WHY (PR #819 round 1, major). On a public repo the PR comment carries counts only, by
    design (review_public_body), so the comment held no rows and the import sealed with an
    empty ledger: the ASK-5005 failure on the repo this plugin ships in. The reviewer keeps
    the full review at $HOME/.config/kipi/pr-reviews/<owner>_<name>__pr-<N>-<stamp>.md;
    each file's LAST complete block is its verdict block, as findings_block reads it.
    Every record of the PR is read: an extra round's rows are still this reviewer's
    findings on this PR, and over-reading is the safe direction for triage.

    The second seat keeps its records one folder down, in codex/. Only the first folder was
    read, so PR #1511's import took one finding of four and said nothing about the rest.
    """
    d = Path(os.environ.get("KIPI_PR_REVIEWS_DIR") or Path.home() / ".config/kipi/pr-reviews")
    rows = []
    name = f"{repo.replace('/', '_')}__pr-{pr}-*.md"
    for f in sorted([*d.glob(name), *d.glob(f"codex/{name}")]):
        try:
            text = f.read_text(errors="replace")
        except OSError:
            continue
        blocks = re.findall(r"^FINDINGS:[ \t]*\n.*?^END FINDINGS", text, re.M | re.S)
        if blocks:
            rows.extend(_comment_findings(blocks[-1]))
    return rows


def _import_findings(paths: Paths, state: dict, rounds: list[dict],
                     repo: str = "", pr: str = "", head: str = "") -> tuple[int, int]:
    """Write every round's findings through issue_findings.py add. Returns (rc, added).

    The same writer /issue-review uses, so the rows are byte-for-byte the standard shape
    (one writer to the ledger). A row already in the ledger is not written again, so a
    retried or repeated import, or a finding a later round repeats, stays one row.
    """
    issue_id = state["issue_id"]
    source = "claude-adversarial"   # pr-review-agent.sh records itself as claude-adversarial
    existing, brought = set(), set()   # brought: take_over() made the row from the branch, by its key and with no text
    path = _findings_path(paths, issue_id)
    if path.is_file():
        for raw in path.read_text().splitlines():
            if raw.strip():
                rec = json.loads(raw)
                existing.add((rec.get("severity"), rec.get("body"), rec.get("affected_path")))
                brought.add(rec.get("finding"))
    found, blind = [], 0
    for c in rounds:
        got = _comment_findings(c.get("body") or "")
        if not got and _stated_count(c.get("body") or "") > 0:
            blind += 1   # a counts-only round: the rows live in the local review record
        found.extend(got)
    if blind:
        local = _local_review_rows(repo, pr)
        if not local:
            # Stated findings with no rows anywhere is a refusal, never a silent pass:
            # findings_added 0 would read as a clean review at 3am.
            sys.stderr.write(
                f"refusing import: {blind} reviewer round(s) on {repo}#{pr} state findings "
                "but carry no FINDINGS block (public-repo counts-only comment), and no local "
                "review record of this PR was found under ~/.config/kipi/pr-reviews. Nothing "
                "was claimed. Run the import on the machine that ran pr-review-agent.sh.\n")
            return 2, 0
        found.extend(local)
    new = []
    for row in found:
        key = (row["severity"], row["body"], row["affected_path"])
        if key not in existing and brought.isdisjoint(issue_findings.finding_keys(row, issue_id)):
            existing.add(key)
            new.append(row)
    if not new:
        return 0, 0
    r = subprocess.run(
        [sys.executable, str(Path(__file__).resolve().parent / "issue_findings.py"), "add",
         issue_id, "--source", source,
         "--allowed-files-json", json.dumps(state.get("allowed_files_snapshot", [])),
         *(["--review", head] if head else [])],
        input=json.dumps(new), capture_output=True, text=True,
        env={**os.environ, "CLAUDE_PROJECT_DIR": str(paths.repo_root)})
    if r.returncode != 0:
        sys.stderr.write(f"refusing import: the findings ledger refused the rows: "
                         f"{(r.stderr or r.stdout).strip()[:300]}\n")
        return 2, 0
    return 0, len(new)


def cmd_import_review(paths: Paths, args: argparse.Namespace) -> int:
    """Take pr-review-agent.sh's approving verdict on the PR as this issue's standard review.

    WHY (ASK-4949). The fleet's one reviewer is pr-review-agent.sh: a verdict comment on
    the PR and the kipi/reviewer-approved status on the head it read. `close` only took a
    receipt from /issue-review, so an issue the fleet reviewer approved could not close.
    On chief PR #433 the receipt was made by hand: the comment copied into
    .prd-os/reviews/, then record-review and complete-review, claiming the slot after the
    review had run. This verb does that from the evidence, and the verdict it seals says
    "imported" and quotes the ruling that lets it fill every required kind.
    """
    import contextlib
    import io
    state = _read_state(paths)
    if not state.get("issue_id"):
        sys.stderr.write("no active issue\n")
        return 2
    repo, pr = args.repo, str(args.pr)
    no_read = check_budget.kind_without("reads", paths.repo_root)
    try:
        if (refused := _refused_review(repo, pr, paths.repo_root, _git_head_sha(paths.repo_root))):
            rounds = _reviewer_rounds(repo, pr, refused[1], refused[2])
            rc, added = _import_findings(paths, state, rounds, repo, pr, refused[0])
            if rc:
                return rc
            # A second tree starts without the earlier rounds' answers; its first answer would write the file without them.
            issue_findings.take_answers(paths.repo_root, state["issue_id"], pending_only=True)
            issue_findings.stamp_review(paths.repo_root, state["issue_id"], refused[0])
            state["refused_head"] = refused[0]   # prepush-approved-head.py lets no repair past an unread refusal
            _write_state(paths, state)
            print(json.dumps({"imported": [], "verdict": "refused", "head": refused[0],
                              "findings_added": added, "rounds_read": len(rounds)}))
            sys.stderr.write(
                f"{repo}#{pr} was refused at {refused[0][:12]}. Only an approve imports, no review slot "
                f"was claimed; its findings are in the ledger ({added} new). Before the repair is "
                "pushed: answer each one with issue_findings.py set-disposition <issue id> "
                "<finding id> accepted --search '<pattern of the fault>' --rationale '<what was "
                "repaired>' (the search names every other place, each gets its own --place), or "
                "rejected with the reason; then `issue_runner.py triage` has to exit 0. Commit "
                f"`.prd-os/reviews/{state['issue_id']}-answers.json` with the repair, for a close from another tree.\n")
            return 2
        head, found = _read_pr_verdict(repo, pr, _git_head_sha(paths.repo_root), no_read)
        status, comment = found["status"], found["comment"]
        # Up to the newest approving comment: a second seat's findings are this import's too.
        # A carried approval's second seat read the new head, so its comment is newer than the
        # ones on the source head (review of PR 1538).
        urls = (found["url"], found.get("second_seat_url"), *found.get("carried_seat_urls", []))
        upto = max((int(_COMMENT_URL.search(u).group(1)) for u in urls if u), default=sys.maxsize)
        rounds_seen = _reviewer_rounds(repo, pr, comment["user"]["login"], upto)
    except (RuntimeError, ValueError, KeyError, TypeError, IndexError) as exc:
        sys.stderr.write(f"refusing import: {exc}\n")
        return 2
    required = _required_review_kinds(check_budget.size_class(paths.repo_root))
    # A kind already COMPLETED is skipped, never re-claimed (ASK-4990). On class M the real
    # /issue-review standard pass completed and Codex never ran adversarial: the precheck
    # refused the whole import on standard's full slot, and the override it suggested
    # re-claimed standard past its cap and overwrote the real review's verdict and artifact.
    # Only an APPROVING completion is skipped (PR #819 round 1): a completed REQUEST
    # CHANGES is not a review this import may stand beside, so its kind stays in the
    # precheck and refuses at the cap, as before.
    completed = (state.get("review_completions") or {})
    kinds = [k for k in required
             if not str((completed.get(k) or {}).get("verdict", "")).strip().upper()
             .startswith("APPROVE")]
    # Every kind's slot is checked before any is claimed, so a refused import burns nothing.
    # PR #815 round 1 scar: the loop claimed and sealed standard, then refused on an
    # adversarial slot /issue-review had claimed before codex failed (chief #432's state).
    # Each retry ate another standard round until the issue needed an override to close.
    for k in kinds:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            cmd_record_review(paths, argparse.Namespace(kind=k, dry=True))
        dry = json.loads(out.getvalue())
        if not dry["would_claim"]:
            sys.stderr.write(
                f"refusing import for {k} (round {dry['round']}, cap {dry['caps'][k]}, size "
                f"class {dry['size_class']}). Nothing was claimed. {dry['refusal']}\n")
            return 2
    # The findings go in before any slot is claimed: a ledger refusal is still a refusal
    # that burns nothing, and a crash after this point leaves true rows a retry dedupes.
    rc, added = _import_findings(paths, state, rounds_seen, repo, pr, head)
    if rc != 0:
        return rc
    issue_findings.take_answers(paths.repo_root, state["issue_id"])
    # Every refusal is above this line, so a refused import never burns a review slot.
    #
    # ONE IMPORTED VERDICT IS THE WHOLE REVIEW, AT EVERY SIZE CLASS. Founder ruling
    # 2026-11-14 (binding): "one review per issue through pr-review-agent.sh, a second
    # round only for a blocker or major, delta only." pr-review-agent.sh is the adversarial
    # reviewer by its own provenance: its header says reviews are recorded as
    # `claude-adversarial`. So its approve fills every kind the size class requires. The
    # scar: chief #432 was class L, Codex was out, and complete-review refused the receipt
    # for want of an adversarial pass that the ruling says the fleet reviewer already is.
    body = comment["body"]
    word = _approve_word(body)
    ruling = IMPORT_RULING if found["form"] != NO_READ else f"{NO_READ}: {no_read} (work-rules.json)"
    verdict = (f"{word} (imported from pr-review-agent.sh on {repo}#{pr} at {head[:12]}; "
               f"counts as the {{kind}} review under the founder ruling 2026-11-14: "
               f"{ruling!r})")
    imported = {"source": "pr-review-agent.sh", "repo": repo, "pr": int(pr), "head": head,
                "form": found["form"],
                "comment_url": found["url"], "reviewer": comment["user"]["login"],
                **{k: found[k] for k in ("carried_from", "second_seat_url") if k in found},
                # 'delta <base>..<sha>' and DEGRADED live only here (ASK-3884); keep them.
                "status_description": status.get("description"),
                "ruling": ruling}
    rounds, done = {}, {}
    for k in kinds:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = cmd_record_review(paths, argparse.Namespace(kind=k, dry=False))
        if rc != 0:
            return rc
        rounds[k] = json.loads(out.getvalue())["round"]
        art = paths.reviews_dir / f"{state['issue_id']}-{k}-r{rounds[k]}.md"
        art.parent.mkdir(parents=True, exist_ok=True)
        art.write_bytes(body.encode("utf-8"))   # byte for byte what the reviewer posted
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = cmd_complete_review(paths, argparse.Namespace(
                kind=k, verdict=verdict.format(kind=k), evidence_file=str(art)))
        if rc != 0:
            return rc
        done = json.loads(out.getvalue())
        # Provenance lands in the same pass that sealed this kind, so no early return can
        # leave a sealed completion without it (PR #815 round 1).
        state = _read_state(paths)
        state["review_completions"][k]["imported"] = {**imported, "imported_at": _now_iso()}
        _write_state(paths, state)
    print(json.dumps({"imported": kinds, "skipped_completed": [k for k in required
                                                                if k not in kinds],
                      "rounds": rounds, "verdict": word, "form": found["form"],
                      "findings_added": added, "rounds_read": len(rounds_seen),
                      "reviewed": done.get("reviewed") or
                      (state.get("receipts") or {}).get("reviewed") and state["issue_id"],
                      "awaiting": done.get("awaiting", [])}))
    return 0


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _normalize_path(target: str, repo_root: Path | None) -> str:
    """Resolve target to a repo-relative path, collapsing '..' segments.

    Inputs that escape the repo root are returned as absolute filesystem
    paths so they cannot accidentally fnmatch any repo-rooted allowed_files
    glob. Falls back to the raw input when repo_root is unknown (used by
    control-plane-paths resolution where the spec path is already relative).
    """
    p = Path(target)
    if repo_root is None:
        return target
    if not p.is_absolute():
        p = repo_root / p
    resolved = p.resolve()
    try:
        return str(resolved.relative_to(repo_root))
    except ValueError:
        return str(resolved)


def _match(pattern: str, path: str) -> bool:
    if "**" in pattern:
        regex = "^" + re.escape(pattern).replace(r"\*\*", ".*").replace(r"\*", "[^/]*") + "$"
        return re.match(regex, path) is not None
    return fnmatch.fnmatch(path, pattern)


# ---------------------------------------------------------------------------
# Entry
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo-root",
        help="override repo root (default: CLAUDE_PROJECT_DIR or walk-up)",
    )
    parser.add_argument(
        "--state-dir", dest="state_dir", metavar="PATH",
        help="keep state, mutant runs, review artifacts and receipts in this folder, outside the "
             "repository (default: the repo's own state dir and .prd-os)",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_load = sub.add_parser("load")
    p_load.add_argument("issue_id")
    p_load.add_argument("--age-override", dest="age_override", metavar="REASON", default=None,
                        help="start despite the aging list (ASK-3826); writes a row to "
                             ".prd-os/gate-bypasses.jsonl naming the reason and each blocker")
    p_load.set_defaults(func=cmd_load)

    sub.add_parser("status").set_defaults(func=cmd_status)

    p_scope = sub.add_parser("scope")
    p_scope.add_argument("path")
    p_scope.set_defaults(func=cmd_scope)

    sub.add_parser("gate").set_defaults(func=cmd_gate)

    p_mark = sub.add_parser("mark")
    p_mark.add_argument("receipt")
    p_mark.set_defaults(func=cmd_mark)

    p_verify = sub.add_parser("verify")
    p_verify.add_argument("--here", metavar="REASON", default=None,
                          help="repeat slow checks on this machine for now; a red run on GitHub still "
                               "refuses, and the pull request still asks for GitHub's passes")
    p_verify.set_defaults(func=cmd_verify)
    p_repeats = sub.add_parser("repeats", help="get a closed issue's repeats from GitHub, for its pull request")
    p_repeats.add_argument("issue_id")
    p_repeats.set_defaults(func=cmd_repeats)
    p_mutant = sub.add_parser("mutant", help="record one mutant run for verify to judge")
    p_mutant.add_argument("name")
    p_mutant.add_argument("--revert-change", dest="revert_change", action="store_true",
                          help="make the break by taking this issue's committed change away")
    p_mutant.add_argument("--file", help="or: the file to break, from the top of the tree")
    p_mutant.add_argument("--anchor", help="the text to replace; it must be in the file once")
    p_mutant.add_argument("--replacement", help="what stands there during the run")
    p_mutant.set_defaults(func=cmd_mutant)
    sub.add_parser("triage").set_defaults(func=cmd_triage)

    sub.add_parser("approve").set_defaults(func=cmd_approve)

    p_amend = sub.add_parser("amend")
    p_amend.add_argument("--reason", required=True, help="why the spec is being amended")
    p_amend.set_defaults(func=cmd_amend)

    p_close = sub.add_parser("close")
    p_close.add_argument("--runtime-receipt", dest="runtime_receipt",
                         help="JSON receipt of a REAL call; required when the issue "
                              "title claims a gate/cap/meter/budget/ledger/guard/limit/"
                              "rate/quota fix (runtime_receipt.py capture)")
    p_close.set_defaults(func=cmd_close)
    p_run = sub.add_parser("run-step", help="run the spec's run_step in the deployed checkout and "
                                            "write the ran receipt (ASK-3829)")
    p_run.add_argument("--pr", required=True, type=int, help="the merged PR that carried this issue")
    p_run.add_argument("--repo", required=True, help="owner/name")
    p_run.add_argument("--checkout", help="the deployed checkout to run in")
    p_run.set_defaults(func=cmd_run_step)
    p_reopen = sub.add_parser("reopen", help="take a closed issue back to in-progress on a new commit")
    p_reopen.add_argument("issue_id")
    p_reopen.add_argument("--reason", required=True)
    p_reopen.set_defaults(func=cmd_reopen)
    sub.add_parser("clear").set_defaults(func=cmd_clear)
    sub.add_parser("allowed-files").set_defaults(func=cmd_allowed_files)

    p_complete = sub.add_parser("complete-review")
    p_complete.add_argument("kind")
    p_complete.add_argument("--verdict", required=True,
                            help="the reviewer's verdict, sealed with the artifact")
    p_complete.add_argument("--evidence-file", required=True,
                            help="path to the reviewer's OWN output; hashed and "
                                 "sealed into the receipt")
    p_complete.set_defaults(func=cmd_complete_review)

    p_ce = sub.add_parser("cap-evidence", help="read-only evidence for the extra-round decision run")
    p_ce.add_argument("--kind", choices=REVIEW_KINDS, default="standard")
    p_ce.set_defaults(func=cmd_cap_evidence)

    p_record = sub.add_parser("record-review")
    p_record.add_argument("kind", help="standard|adversarial")
    p_record.add_argument("--dry", action="store_true",
                          help="print the size class and its caps; claim nothing")
    p_record.set_defaults(func=cmd_record_review)

    p_import = sub.add_parser("import-review",
                              help="take pr-review-agent.sh's approving verdict on the PR's "
                                   "current head as the standard review (ASK-4949)")
    p_import.add_argument("--pr", required=True, type=int)
    p_import.add_argument("--repo", required=True, help="owner/name")
    p_import.set_defaults(func=cmd_import_review)

    args = parser.parse_args(argv)
    try:
        paths = Paths(_resolve_repo_root(args.repo_root), args.state_dir)
    except ValueError as exc:
        sys.stderr.write(f"{exc}\n")
        return 2
    return args.func(paths, args)


if __name__ == "__main__":
    sys.exit(main())
