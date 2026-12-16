#!/usr/bin/env python3
"""Judgment Compiler: append-only decision receipts for PRD finding triage.

PRD: q-system/output/prd-judgment-compiler-2026-08-04.md (ASK-363).
Paired tests: plugins/prd-os/tests/test_judgment_compiler.py.

Why this exists (verified v1 benchmark, founder-judge-calibration-v1): finding
text + severity alone predict the founder's triage disposition at 40% exact
agreement, kappa 0.032, worse than the 76.6% accept-all baseline. A disposition
is not a property of an objection; it is a property of an objection inside
workflow state. The findings ledger mutates records in place, so decision-time
state is destroyed the moment state moves on. This module freezes it.

Design constraints (each anchored to a scar):
  - Ledger lives under the shared worktree root via prd_runner._ledger_root,
    never cfg.repo_root (sp-bc42f1d3: 26 private worktree ledgers hid 71 open
    findings from the gate that existed to see them).
  - Receipts are append-only and hash-chained. Corrections append a superseding
    receipt; nothing rewrites history (v1 scar: case 049's mutable body carried
    its own adjudication into a "blind" benchmark).
  - Missing evidence stays "unknown", never false (v1 scar: absent workflow
    context silently became a property of the finding text).
  - The self-test is fully in-memory (rca-founder-judge-calibration RCA: the
    first benchmark's selftest died in Codex's read-only sandbox on a
    tempfile call).
  - This module contains NO code path that installs policy: promotion of a
    policy candidate goes through the human-reviewed prd-os flow. A grep test
    in the paired test file holds that line.

Subcommands:
  assemble           build a deterministic decision-context packet
  capture            validate + append one triage episode receipt
  verify             re-walk the chain; also --packet/--receipt-id binding
  evaluate           score prospective judge-vs-human cases (read-only)
  sample-check       deterministic 5% sampling verdict for a basis hash
  policy-candidates  detect repeated override patterns, append proposals
  --selftest         in-memory contract proof (read-only safe)

Exit codes: 0 success, 2 validation error (matches findings_writer contract).
"""

from __future__ import annotations

import argparse
import copy
import fcntl
import hashlib
import json
import math
import os
import re
import shlex
import subprocess
import sys
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from config import Config, ConfigError, load as load_config  # noqa: E402
import ledger_fragments  # noqa: E402

RECEIPT_SCHEMA_VERSION = 1
# 1 -> 2 (ASK-1886). The packet's FIELD SET is unchanged -- the readable text is
# derived into the judge view, never stored -- but `scope.source`/`scope.sha256`
# now resolve where they used to read `unknown` on 128 of 128 receipts, and the
# judge prompt therefore carries different input. Receipts assembled at version
# 1 and version 2 must not be pooled in one calibration measurement: the whole
# defect being fixed is that the judge was shown a different world.
PACKET_SCHEMA_VERSION = 2
LEDGER_NAME = "judgments.jsonl"
CANDIDATES_NAME = "judgment-policy-candidates.jsonl"

SAMPLE_SALT = "kipi-judgment-sample-v1"
SAMPLE_MODULUS = 10000
SAMPLE_THRESHOLD = 500  # 5%
SAMPLE_RULE = f"int(sha256('{SAMPLE_SALT}:' + basis_sha256), 16) % {SAMPLE_MODULUS} < {SAMPLE_THRESHOLD}"

LEGACY_DISPOSITIONS = ("pending", "accepted", "rejected", "deferred")
TECHNICAL_VALIDITY = ("valid", "invalid", "uncertain")
WORKFLOW_DISPOSITIONS = (
    "fix-now", "already-remediated", "duplicate", "scope-removed",
    "out-of-scope", "defer", "invalid", "needs-human",
)
REASON_CODES = (
    "valid-fix-now", "already-remediated", "duplicate", "owned-by-other-prd",
    "scope-removed", "out-of-scope", "superseded", "defer-dependency",
    "defer-ordering", "invalid-finding", "insufficient-context", "needs-human",
)
JUDGE_OUTPUT_FIELDS = (
    "technical_validity", "technical_reason", "workflow_disposition",
    "workflow_reason_code", "evidence_refs", "missing_context", "confidence",
)
# Reason codes / workflow dispositions that must not pass without a stable
# reference (PRD Change 4). Value = tuple of required ref prefixes; every
# listed prefix must be present at least once.
EVIDENCE_REQUIREMENTS = {
    "duplicate": (("finding:", "issue:", "spillover:"),),
    "already-remediated": (("receipt:", "commit:", "test:"),),
    "owned-by-other-prd": (("prd:",), ("issue:",)),
    "scope-removed": (("scope:",),),
    "out-of-scope": (("scope:",),),
    "superseded": (("judgment:",),),
}
EVIDENCE_REF_RE = re.compile(
    r"^(finding|issue|prd|receipt|judgment|commit|test|scope|spillover):\S+$"
)
JUDGE_TO_LEGACY = {
    "fix-now": "accepted",
    "already-remediated": "rejected",
    "duplicate": "rejected",
    "scope-removed": "rejected",
    "out-of-scope": "rejected",
    "invalid": "rejected",
    "defer": "deferred",
    "needs-human": None,  # excluded from automation metrics
}
if set(WORKFLOW_DISPOSITIONS) != set(JUDGE_TO_LEGACY):
    raise RuntimeError(  # pragma: no cover - import-time invariant
        "WORKFLOW_DISPOSITIONS and JUDGE_TO_LEGACY disagree; the pair check "
        "below is derived from both and would silently weaken")
# A reason code whose NAME is also a workflow disposition denotes the same
# concept in the enums' OWN vocabulary, so the pair is checkable without
# writing a second code->disposition table -- and a second hand-maintained
# table would drift from these, a defect class this file has already fixed
# more than once. `duplicate` reasoning cannot end in a `fix-now` decision.
#
# The non-twin codes (valid-fix-now, owned-by-other-prd, superseded, defer-*,
# invalid-finding, insufficient-context) are left UNCONSTRAINED on purpose.
# Nothing in these tables states what they refine, so a rule covering them
# would be semantics invented at review time; getting one wrong rejects real
# judge output and scores zero calibration cases, which is worse than the hole
# it closes. `owned-by-other-prd` is the live example: pairing it with
# `out-of-scope` would union that disposition's `scope:` requirement onto its
# own `prd:`+`issue:`, stranding the code behind a ref the judge's view has no
# reason to carry. The remainder is captured as sp-9755c728, not dropped.
TWIN_REASON_CODES = frozenset(REASON_CODES) & frozenset(WORKFLOW_DISPOSITIONS)

RECEIPT_FIELDS = frozenset((
    "schema_version", "receipt_id", "sequence", "captured_at", "finding",
    "review", "repo_state", "prd_state", "issue_state", "scope", "duplicates",
    "remediation", "related_prds", "prior_receipts", "missing_context",
    "judge", "human", "sampling", "supersedes", "prev_receipt_sha256",
))
TIP_NAME = "judgments-tip.json"
TIP_FIELDS = frozenset(("count", "last_receipt_sha256", "last_receipt_id",
                        "updated_at"))
PACKET_FIELDS = frozenset((
    "packet_schema_version", "assembled_at", "packet_sha256", "finding",
    "review", "repo_state", "prd_state", "issue_state", "scope", "duplicates",
    "remediation", "related_prds", "prior_receipts", "missing_context",
))
CANDIDATE_FIELDS = frozenset((
    "candidate_id", "status", "created_at", "pattern",
    "supporting_receipt_ids", "case_count", "counterexamples",
    "counterexample_search", "proposed_rule", "proposed_tests",
    "false_positive_risk", "integration_point",
))


class ValidationError(ValueError):
    """A contract violation. Caller converts to exit 2."""


# ---------------------------------------------------------------------------
# Canonical hashing (pinned by the paired tests from the other side)
# ---------------------------------------------------------------------------


def canonical_hash(record: dict) -> str:
    payload = json.dumps(record, sort_keys=True, separators=(",", ":"),
                         ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def packet_hash(packet: dict) -> str:
    body = {k: v for k, v in packet.items()
            if k not in ("packet_sha256", "assembled_at")}
    return canonical_hash(body)


def receipt_content_id(record: dict) -> str:
    body = {k: v for k, v in record.items() if k != "receipt_id"}
    return "jr-" + canonical_hash(body)[:16]


def sample_decision(basis_sha256: str) -> bool:
    digest = hashlib.sha256(f"{SAMPLE_SALT}:{basis_sha256}".encode()).hexdigest()
    return int(digest, 16) % SAMPLE_MODULUS < SAMPLE_THRESHOLD


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Ledger paths (shared across worktrees; see module docstring)
# ---------------------------------------------------------------------------


def _ledger_dir(cfg: Config) -> Path:
    from prd_runner import _ledger_root  # sibling; one definition of the root

    return _ledger_root(cfg.repo_root) / ".prd-os"


def ledger_path(cfg: Config) -> Path:
    return _ledger_dir(cfg) / LEDGER_NAME


def candidates_path(cfg: Config) -> Path:
    return _ledger_dir(cfg) / CANDIDATES_NAME


def tip_path(cfg: Config) -> Path:
    return _ledger_dir(cfg) / TIP_NAME


# Re-entrancy depth, per THREAD. Thread-local rather than a plain global so two
# threads still serialise against each other through real flocks; only the same
# thread re-entering skips the second acquire.
_LOCK_DEPTH = threading.local()


@contextmanager
def ledger_lock(cfg: Config):
    """Exclusive lock held across read + build + append + anchor.

    RE-ENTRANT within one thread, and it has to be: findings_writer now holds
    this across its findings write AND the capture that follows (sp-0c725cde),
    while capture_episode takes it again on the way down. flock keys on the
    OPEN FILE DESCRIPTION, not the process, so a second LOCK_EX on a second fd
    blocks the caller against itself -- measured before writing this, a nested
    acquire hangs forever. A depth counter, not a second flock.

    WHY (adversarial review 2026-08-04, reproduced with 4 concurrent captures):
    capture is a read-modify-append. Both `sequence` and `prev_receipt_sha256`
    are derived from the ledger AS READ, and the ledger deliberately lives at
    the SHARED worktree root so N worktrees write one file. Without a lock, two
    interleaved triage calls both computed sequence=N, the chain forked, and
    BOTH processes exited 0 — the corruption only surfaced later at `verify`.
    That is unrecoverable by contract: `evaluate` and `policy-candidates` both
    refuse on a failed verify, and repairing it means rewriting lines, which is
    exactly what append-only forbids. One interleaved triage would brick the
    evaluator for the whole repo.

    flock is advisory and per-host: it does not protect a ledger on a network
    filesystem shared between machines. Named, not hidden.
    """
    depth = getattr(_LOCK_DEPTH, "value", 0)
    if depth:
        _LOCK_DEPTH.value = depth + 1
        try:
            yield
        finally:
            _LOCK_DEPTH.value = depth
        return
    path = _ledger_dir(cfg) / ".judgments.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        _LOCK_DEPTH.value = 1
        try:
            yield
        finally:
            _LOCK_DEPTH.value = 0
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def read_tip(path: Path) -> dict | None:
    """The tip anchor: how long the chain is and what its last line hashes to.

    WHY THIS EXISTS (self-attack 2026-08-04, before this file ever shipped):
    a prev-hash chain proves each retained line follows the one before it. It
    cannot prove the chain is COMPLETE, because any prefix of a valid chain is
    itself a valid chain. Truncating the tail (or deleting the whole ledger)
    passed `verify` cleanly. Reproduced: 2 receipts -> VERIFY PASS; `head -1`
    the file -> still VERIFY PASS. The anchor closes deletion, the one
    tamper class the chain structurally cannot see.

    HONEST BOUNDARY: the anchor is written by the same process that writes the
    ledger, so an attacker who can edit one can edit the other. This is
    tamper-EVIDENT (accidental truncation, a crashed write, a partial sync,
    a naive edit), not tamper-PROOF. For an independent check use
    `verify --cross-check`, which reads the findings ledgers instead.
    """
    if not path.is_file():
        return None
    try:
        tip = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        raise ValidationError(f"{path}: unreadable tip anchor: {exc}") from exc
    if not isinstance(tip, dict):
        raise ValidationError(f"{path}: tip anchor must be an object")
    _require_keys(tip, TIP_FIELDS, str(path))
    if not isinstance(tip["count"], int) or isinstance(tip["count"], bool) \
            or tip["count"] < 0:
        raise ValidationError(f"{path}: tip count must be a non-negative int")
    return tip


def write_tip(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "count": len(records),
        "last_receipt_sha256": canonical_hash(records[-1]) if records else None,
        "last_receipt_id": records[-1]["receipt_id"] if records else None,
        "updated_at": _now_iso(),
    }
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n",
                    encoding="utf-8")


def read_ledger(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    records = []
    for line_number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not raw.strip():
            continue
        try:
            record = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValidationError(f"{path}:{line_number}: invalid JSON: {exc}") from exc
        if not isinstance(record, dict):
            raise ValidationError(f"{path}:{line_number}: expected an object")
        records.append(record)
    return records


# ---------------------------------------------------------------------------
# Field validators (small and boring on purpose)
# ---------------------------------------------------------------------------


def _require_keys(obj: dict, allowed: frozenset, where: str) -> None:
    extra = sorted(set(obj) - allowed)
    missing = sorted(allowed - set(obj))
    if extra:
        raise ValidationError(f"{where}: unknown fields {extra}")
    if missing:
        raise ValidationError(f"{where}: missing fields {missing}")


def _require_str_or_unknown(value, where: str) -> None:
    if not isinstance(value, str) or not value:
        raise ValidationError(
            f"{where}: must be a non-empty string (use 'unknown' for missing "
            f"evidence, never false/null); got {value!r}")


def _validate_confidence(value, where: str) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValidationError(f"{where}: confidence must be a number, got {value!r}")
    if not math.isfinite(value) or not 0 <= value <= 1:
        raise ValidationError(
            f"{where}: confidence must be finite and within [0, 1], got {value!r}")


def _validate_evidence_refs(refs, where: str) -> None:
    if not isinstance(refs, list) or not all(isinstance(r, str) for r in refs):
        raise ValidationError(f"{where}: evidence_refs must be a list of strings")
    for ref in refs:
        if not EVIDENCE_REF_RE.match(ref):
            raise ValidationError(
                f"{where}: evidence ref {ref!r} does not match the stable "
                "reference grammar prefix:value")


def evidence_gate_errors(reason_code: str | None, disposition: str | None,
                         refs: list[str],
                         citable: frozenset[str] | None = None) -> list[str]:
    """Which required reference prefixes are missing for this decision.

    `citable` is the closed set from `judge_view`. When supplied (the JUDGE
    path), a ref outside it is not evidence at all and is discarded before the
    prefix requirements are counted -- so an unsupported decision degrades to
    needs-human instead of being scored as supported. Left None for the HUMAN
    path: a human has tools and may legitimately cite something the judge's
    view never contained.
    """
    if citable is not None:
        refs = [r for r in refs if r in citable]
    requirements: list[tuple[str, ...]] = []
    for key in (reason_code, disposition):
        for group in EVIDENCE_REQUIREMENTS.get(key or "", ()):  # type: ignore[arg-type]
            if group not in requirements:
                requirements.append(group)
    errors = []
    for group in requirements:
        if not any(ref.startswith(prefix) for prefix in group for ref in refs):
            errors.append(
                f"disposition/reason {reason_code or disposition!r} requires an "
                f"evidence ref with prefix in {sorted(group)}")
    return errors


def validate_judge_output(output: dict, where: str) -> None:
    if not isinstance(output, dict):
        raise ValidationError(f"{where}: judge output must be an object")
    extra = sorted(set(output) - set(JUDGE_OUTPUT_FIELDS))
    if extra:
        raise ValidationError(f"{where}: unexpected judge output fields {extra}")
    missing = sorted(set(JUDGE_OUTPUT_FIELDS) - set(output))
    if missing:
        raise ValidationError(f"{where}: missing judge output fields {missing}")
    if output["technical_validity"] not in TECHNICAL_VALIDITY:
        raise ValidationError(
            f"{where}: technical_validity must be one of {TECHNICAL_VALIDITY}")
    if output["workflow_disposition"] not in WORKFLOW_DISPOSITIONS:
        raise ValidationError(
            f"{where}: workflow_disposition must be one of {WORKFLOW_DISPOSITIONS}")
    if output["workflow_reason_code"] not in REASON_CODES:
        raise ValidationError(
            f"{where}: workflow_reason_code must be one of the canonical "
            f"reason codes; got {output['workflow_reason_code']!r}")
    code = output["workflow_reason_code"]
    disposition = output["workflow_disposition"]
    # The needs-human EXEMPTION is not a softening: `_judge_block_from_run`
    # rewrites the disposition to needs-human on an evidence-gate conversion
    # and deliberately keeps the original code (`converted_from` records what
    # it was), so every converted receipt carries a non-matching pair. It is
    # safe by the same table the rule is derived from -- JUDGE_TO_LEGACY maps
    # it to None, so it is excluded from scoring before any metric sees it.
    # Keyed on that None rather than the literal string so the exemption
    # follows the table if another abstention is ever added.
    if code in TWIN_REASON_CODES and disposition != code \
            and JUDGE_TO_LEGACY[disposition] is not None:
        raise ValidationError(
            f"{where}: workflow_reason_code {code!r} contradicts "
            f"workflow_disposition {disposition!r} -- a reason code that names "
            f"a disposition must carry that disposition, or an abstention")
    if not isinstance(output["technical_reason"], str):
        raise ValidationError(f"{where}: technical_reason must be a string")
    _validate_evidence_refs(output["evidence_refs"], where)
    if not isinstance(output["missing_context"], list) or not all(
            isinstance(m, str) for m in output["missing_context"]):
        raise ValidationError(f"{where}: missing_context must be a list of strings")
    _validate_confidence(output["confidence"], where)


def validate_packet(packet: dict, where: str = "packet") -> None:
    if not isinstance(packet, dict):
        raise ValidationError(f"{where}: must be an object")
    _require_keys(packet, PACKET_FIELDS, where)
    if packet["packet_schema_version"] != PACKET_SCHEMA_VERSION:
        raise ValidationError(f"{where}: unsupported packet_schema_version")
    if packet_hash(packet) != packet["packet_sha256"]:
        raise ValidationError(f"{where}: packet_sha256 does not match content")
    _validate_state_groups(packet, where)


def _validate_state_groups(container: dict, where: str) -> None:
    """Shared shape checks for the context groups in packets and receipts."""
    finding = container["finding"]
    _require_keys(finding, frozenset(
        ("prd_id", "finding_id", "severity", "body", "body_sha256")),
        f"{where}.finding")
    if _sha256_text(finding["body"]) != finding["body_sha256"]:
        raise ValidationError(f"{where}.finding: body_sha256 mismatch")
    repo_state = container["repo_state"]
    _require_keys(repo_state, frozenset(("branch", "commit_sha", "dirty")),
                  f"{where}.repo_state")
    for key in ("branch", "commit_sha"):
        _require_str_or_unknown(repo_state[key], f"{where}.repo_state.{key}")
    if repo_state["dirty"] not in ("true", "false", "unknown"):
        raise ValidationError(
            f"{where}.repo_state.dirty: must be 'true'/'false'/'unknown' "
            f"(strings — missing evidence stays unknown, never a fabricated "
            f"boolean); got {repo_state['dirty']!r}")
    _require_keys(container["prd_state"], frozenset(
        ("path", "sha256", "status", "revision")), f"{where}.prd_state")
    _require_keys(container["issue_state"], frozenset(
        ("issue_id", "manifest_sha256", "issue_order")), f"{where}.issue_state")
    if not isinstance(container["issue_state"]["issue_order"], list):
        raise ValidationError(f"{where}.issue_state.issue_order: must be a list")
    _require_keys(container["scope"], frozenset(("source", "sha256")),
                  f"{where}.scope")
    for name in ("duplicates", "remediation", "related_prds", "prior_receipts",
                 "missing_context"):
        if not isinstance(container[name], list):
            raise ValidationError(f"{where}.{name}: must be a list")


def validate_receipt(record: dict, where: str) -> None:
    _require_keys(record, RECEIPT_FIELDS, where)
    if record["schema_version"] != RECEIPT_SCHEMA_VERSION:
        raise ValidationError(f"{where}: unsupported schema_version")
    sequence = record["sequence"]
    if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 1:
        raise ValidationError(f"{where}: sequence must be a positive integer")
    if receipt_content_id(record) != record["receipt_id"]:
        raise ValidationError(
            f"{where}: receipt_id does not match record content (mutated "
            "receipt or forged id)")
    _validate_state_groups(record, where)
    _validate_review(record["review"], where)
    _validate_sampling(record["sampling"], where)
    _validate_judge_block(record["judge"], where)
    _validate_human_block(record["human"], where)
    supersedes = record["supersedes"]
    if supersedes is not None and not isinstance(supersedes, str):
        raise ValidationError(f"{where}: supersedes must be a receipt id or null")
    prev = record["prev_receipt_sha256"]
    if prev is not None and (not isinstance(prev, str) or len(prev) != 64):
        raise ValidationError(f"{where}: prev_receipt_sha256 must be sha256 or null")


def _validate_review(review: dict, where: str) -> None:
    _require_keys(review, frozenset(("source", "review_run_id")), f"{where}.review")


def _validate_sampling(sampling: dict, where: str) -> None:
    _require_keys(sampling, frozenset(
        ("basis_sha256", "rule", "salt", "sampled")), f"{where}.sampling")
    if not isinstance(sampling["sampled"], bool):
        raise ValidationError(f"{where}.sampling.sampled: must be a boolean")
    if sampling["rule"] != SAMPLE_RULE or sampling["salt"] != SAMPLE_SALT:
        raise ValidationError(f"{where}.sampling: rule/salt drifted from contract")
    if sample_decision(sampling["basis_sha256"]) != sampling["sampled"]:
        raise ValidationError(
            f"{where}.sampling: recorded verdict does not reproduce from the rule")


def _validate_judge_block(judge, where: str) -> None:
    if judge is None:
        return
    _require_keys(judge, frozenset(
        ("model", "prompt_sha256", "review_run_id", "input_sha256",
         "raw_output_sha256", "output_sha256", "output",
         "converted_to_needs_human", "converted_from")), f"{where}.judge")
    validate_judge_output(judge["output"], f"{where}.judge.output")
    if canonical_hash(judge["output"]) != judge["output_sha256"]:
        raise ValidationError(
            f"{where}.judge.output_sha256 does not hash the stored output")
    if not isinstance(judge["converted_to_needs_human"], bool):
        raise ValidationError(f"{where}.judge.converted_to_needs_human: bool required")


def _validate_human_block(human, where: str) -> None:
    if human is None:
        return
    _require_keys(human, frozenset(
        ("actor", "decided_at", "disposition", "reason_code", "evidence_refs",
         "rationale")), f"{where}.human")
    if human["disposition"] not in LEGACY_DISPOSITIONS:
        raise ValidationError(f"{where}.human.disposition: unknown disposition")
    code = human["reason_code"]
    if code is not None and code not in REASON_CODES:
        raise ValidationError(
            f"{where}.human.reason_code: must be one of the canonical reason "
            f"codes or null; got {code!r}")
    _validate_evidence_refs(human["evidence_refs"], f"{where}.human")
    gate = evidence_gate_errors(code, None, human["evidence_refs"])
    if gate:
        raise ValidationError(f"{where}.human: " + "; ".join(gate))


def validate_candidate(record: dict, where: str) -> None:
    _require_keys(record, CANDIDATE_FIELDS, where)
    if record["status"] != "proposed":
        raise ValidationError(
            f"{where}: candidate status must stay 'proposed' in this ledger; "
            "promotion happens in the human-reviewed prd-os flow")
    if not isinstance(record["counterexample_search"], str) or \
            not record["counterexample_search"].strip():
        raise ValidationError(
            f"{where}: counterexample_search is required — a candidate without "
            "a recorded counterexample search is an unsupported pattern claim")
    if not isinstance(record["counterexamples"], list):
        raise ValidationError(f"{where}: counterexamples must be a list")
    if not isinstance(record["supporting_receipt_ids"], list) or \
            not record["supporting_receipt_ids"]:
        raise ValidationError(f"{where}: supporting_receipt_ids required")


# ---------------------------------------------------------------------------
# Context assembly (deterministic; unknown stays unknown)
# ---------------------------------------------------------------------------


def _git(repo_root: Path, *args: str) -> str | None:
    try:
        proc = subprocess.run(["git", *args], cwd=str(repo_root),
                              capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout.strip()


def _assemble_repo_state(repo_root: Path, missing: list[str]) -> dict:
    branch = _git(repo_root, "rev-parse", "--abbrev-ref", "HEAD")
    commit = _git(repo_root, "rev-parse", "HEAD")
    porcelain = _git(repo_root, "status", "--porcelain")
    state = {
        "branch": branch or "unknown",
        "commit_sha": commit or "unknown",
        "dirty": "unknown" if porcelain is None else
                 ("true" if porcelain else "false"),
    }
    for key in ("branch", "commit_sha", "dirty"):
        if state[key] == "unknown":
            missing.append(f"repo_state.{key}")
    return state


def _prd_spec_path(cfg: Config, prd_id: str) -> Path:
    return cfg.prds_dir / f"{prd_id}.md"


def _assemble_prd_state(cfg: Config, prd_id: str, missing: list[str]) -> dict:
    path = _prd_spec_path(cfg, prd_id)
    rel = os.path.relpath(path, cfg.repo_root)
    if not path.is_file():
        missing.extend(["prd_state.sha256", "prd_state.status",
                        "prd_state.revision"])
        return {"path": rel, "sha256": "unknown", "status": "unknown",
                "revision": "unknown"}
    text = path.read_text(encoding="utf-8")
    status_match = re.search(r"(?m)^status:\s*(\S+)", text)
    revision = _git(cfg.repo_root, "log", "-1", "--format=%H", "--", rel)
    if not revision:
        missing.append("prd_state.revision")
    if not status_match:
        missing.append("prd_state.status")
    return {
        "path": rel,
        "sha256": _sha256_text(text),
        "status": status_match.group(1) if status_match else "unknown",
        "revision": revision or "unknown",
    }


def _assemble_issue_state(cfg: Config, prd_id: str, missing: list[str]) -> dict:
    path = _prd_spec_path(cfg, prd_id)
    issue_id = None
    state_path = cfg.active_issue_state_path
    if state_path.is_file():
        try:
            issue_id = json.loads(state_path.read_text()).get("issue_id")
        except (json.JSONDecodeError, OSError):
            issue_id = None
    if not path.is_file():
        missing.append("issue_state.manifest")
        return {"issue_id": issue_id, "manifest_sha256": "unknown",
                "issue_order": []}
    raw = _issues_manifest_raw(path.read_text(encoding="utf-8"))
    if raw is None:
        missing.append("issue_state.manifest")
        return {"issue_id": issue_id, "manifest_sha256": "unknown",
                "issue_order": []}
    try:
        entries = json.loads(raw)
    except ValueError:
        missing.append("issue_state.manifest")
        return {"issue_id": issue_id, "manifest_sha256": "unknown",
                "issue_order": []}
    order = [entry.get("id") for entry in entries
             if isinstance(entry, dict) and entry.get("id")]
    return {"issue_id": issue_id, "manifest_sha256": _sha256_text(raw),
            "issue_order": order}


def _issues_manifest_raw(text: str) -> str | None:
    """The raw `## Issues` JSON block, or None.

    Extracted so `_assemble_issue_state` (which hashes it) and
    `_resolve_judge_text` (which re-reads it to show the judge ONE entry) parse
    it the same way. Two parsers would be two sources of truth for the value
    the hash check binds.
    """
    try:
        import prd_split  # sibling: the one parser of the Issues manifest

        body_start = text.find("---", 3)
        return prd_split._extract_issues_block(text[body_start:])
    except (ValueError, OSError, ImportError):
        return None


def _prd_section(text: str, heading: str) -> str | None:
    """One section's body, by EXACT heading.

    Anchored: `.*?Scope.*?` also matched "## Out of Scope" and "## Scope
    Notes", and re.search takes the FIRST hit — so a PRD with either heading
    above its real one recorded a confident hash of the wrong section,
    inverting the unknown-never-becomes-a-fact rule (review 2026-08-04). No
    match falls through to None, never to an empty string that reads as
    "the section is empty".
    """
    match = re.search(
        r"(?ms)^##\s+(?:\d+\.\s*)?" + re.escape(heading) + r"\s*$(.*?)"
        r"(?=^##\s|\Z)", text)
    return match.group(1).strip() if match else None


# WHICH SECTIONS ARE THE SCOPE (ASK-1886). `_assemble_scope` looked for a
# `## Scope` heading that `plugins/prd-os/templates/prd.md` never emits, so
# `scope.sha256` was `unknown` on 128 of 128 stored receipts and every judge saw
# "scope" in its own missing_context. Counted in this repo 2026-09-29: 1 of 45
# PRD specs carries `## Scope`; 45 carry `## Goals` and 45 `## Non-goals`.
# `## Scope` still wins when present (the old PRDs and the marketing template
# use it); otherwise a prd-os PRD's scope IS its goals plus its non-goals.
SCOPE_HEADINGS: tuple[tuple[str, ...], ...] = (
    ("Scope",),
    ("Goals", "Non-goals"),
)


def _scope_sections(text: str) -> tuple[str, str] | None:
    """(anchor, text) for the scope of this PRD, or None when it has none.

    THE single derivation. `_assemble_scope` hashes what this returns and
    `_resolve_judge_text` re-reads it to show the judge, so the hash check
    binding those two cannot drift: both call this rather than restating the
    heading list (`derive-a-value-from-its-owner` lesson).
    """
    for group in SCOPE_HEADINGS:
        bodies = [(name, _prd_section(text, name)) for name in group]
        if all(body is not None for _, body in bodies):
            anchor = "+".join(name for name, _ in bodies)
            joined = "\n\n".join(f"## {name}\n\n{body}"
                                 for name, body in bodies)
            return anchor, joined
    return None


def _assemble_scope(cfg: Config, prd_id: str, missing: list[str]) -> dict:
    path = _prd_spec_path(cfg, prd_id)
    rel = os.path.relpath(path, cfg.repo_root)
    if path.is_file():
        found = _scope_sections(path.read_text(encoding="utf-8"))
        if found:
            anchor, scope_text = found
            return {"source": f"{rel}#{anchor}",
                    "sha256": _sha256_text(scope_text)}
    missing.append("scope")
    return {"source": "unknown", "sha256": "unknown"}


def _assemble_duplicates(cfg: Config, prd_id: str, finding_id: str,
                         finding_body: str, missing: list[str]) -> list[dict]:
    duplicates: list[dict] = []
    try:
        import findings_xref

        for match in findings_xref.cross_reference(prd_id, cfg=cfg,
                                                   repo_root=cfg.repo_root):
            if match.get("current_finding_id") != finding_id:
                continue
            duplicates.append({
                "prd_id": match["prior_prd_id"],
                "finding_id": match["prior_finding_id"],
                "similarity": match["similarity"],
                "source": str(os.path.relpath(
                    cfg.findings_dir / f"{match['prior_prd_id']}-findings.jsonl",
                    cfg.repo_root)),
            })
        threshold = getattr(findings_xref, "DEFAULT_THRESHOLD", 0.5)
        own_path = cfg.findings_dir / f"{prd_id}-findings.jsonl"
        for record in _read_findings(own_path):
            if record.get("id") == finding_id:
                continue
            similarity = findings_xref.jaccard(finding_body,
                                               str(record.get("body", "")))
            if similarity >= threshold:
                duplicates.append({
                    "prd_id": prd_id,
                    "finding_id": record["id"],
                    "similarity": similarity,
                    "source": str(os.path.relpath(own_path, cfg.repo_root)),
                })
    except (ImportError, OSError, ValueError, KeyError, TypeError,
            AttributeError) as exc:
        # Narrowed from a bare `except Exception` (repo rule: never silently
        # swallow). Two changes: the failure is NAMED in missing_context, and
        # partial results are DISCARDED — a half-built duplicate list recorded
        # next to "duplicates: unknown" let partial masquerade as resolved
        # (review 2026-08-04).
        missing.append(f"duplicates ({type(exc).__name__}: {exc})")
        return []
    return duplicates


def _read_findings(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    records = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        if not raw.strip():
            continue
        try:
            record = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if isinstance(record, dict):
            records.append(record)
    return records


def _assemble_remediation(cfg: Config, prd_id: str, finding_id: str,
                          missing: list[str]) -> list[dict]:
    path = cfg.receipts_path
    if not ledger_fragments.has_rows(path):
        return []
    rows = []
    try:
        for source, line_number, raw in ledger_fragments.iter_lines(path):
            if not raw.strip():
                continue
            rel = os.path.relpath(source, cfg.repo_root)
            record = json.loads(raw)
            if record.get("prd_id") == prd_id and \
                    record.get("finding_id") == finding_id:
                rows.append({
                    "issue_id": record.get("issue_id"),
                    "finding_id": record.get("finding_id"),
                    "closed_at": record.get("closed_at"),
                    "commit_sha": record.get("commit_sha"),
                    "source": f"{rel}:{line_number}",
                })
    except (json.JSONDecodeError, OSError):
        missing.append("remediation")
    return rows


def assemble_packet(cfg: Config, prd_id: str, finding_id: str) -> dict:
    findings_file = cfg.findings_dir / f"{prd_id}-findings.jsonl"
    finding = next((r for r in _read_findings(findings_file)
                    if r.get("id") == finding_id), None)
    if finding is None:
        raise ValidationError(
            f"finding not found: {prd_id}/{finding_id} in {findings_file}")
    body = str(finding.get("body", ""))
    missing: list[str] = []
    duplicates = _assemble_duplicates(cfg, prd_id, finding_id, body, missing)
    prior = [r["receipt_id"] for r in read_ledger(ledger_path(cfg))
             if r.get("finding", {}).get("prd_id") == prd_id
             and r.get("finding", {}).get("finding_id") == finding_id]
    packet = {
        "packet_schema_version": PACKET_SCHEMA_VERSION,
        "finding": {
            "prd_id": prd_id,
            "finding_id": finding_id,
            "severity": finding.get("severity"),
            "body": body,
            "body_sha256": _sha256_text(body),
        },
        "review": {"source": finding.get("source"), "review_run_id": None},
        "repo_state": _assemble_repo_state(cfg.repo_root, missing),
        "prd_state": _assemble_prd_state(cfg, prd_id, missing),
        "issue_state": _assemble_issue_state(cfg, prd_id, missing),
        "scope": _assemble_scope(cfg, prd_id, missing),
        "duplicates": duplicates,
        "remediation": _assemble_remediation(cfg, prd_id, finding_id, missing),
        "related_prds": sorted({d["prd_id"] for d in duplicates
                                if d["prd_id"] != prd_id}),
        "prior_receipts": prior,
        "missing_context": sorted(set(missing)),
    }
    packet["assembled_at"] = _now_iso()
    packet["packet_sha256"] = packet_hash(packet)
    return packet


# ---------------------------------------------------------------------------
# Capture
# ---------------------------------------------------------------------------


def _check_packet_freshness(cfg: Config, packet: dict) -> None:
    """A receipt freezes decision-time state, so the packet must BE
    decision-time state: if the PRD or finding moved since assembly, refuse
    and demand a re-assemble instead of freezing a lie."""
    prd_state = packet["prd_state"]
    if prd_state["sha256"] != "unknown":
        path = cfg.repo_root / prd_state["path"]
        current = _sha256_text(path.read_text(encoding="utf-8")) \
            if path.is_file() else "unknown"
        if current != prd_state["sha256"]:
            raise ValidationError(
                "stale context packet: the PRD changed after assembly "
                f"({prd_state['path']}). Re-run assemble.")
    finding = packet["finding"]
    findings_file = cfg.findings_dir / f"{finding['prd_id']}-findings.jsonl"
    current_finding = next(
        (r for r in _read_findings(findings_file)
         if r.get("id") == finding["finding_id"]), None)
    if current_finding is None or \
            _sha256_text(str(current_finding.get("body", ""))) != finding["body_sha256"]:
        raise ValidationError(
            "stale context packet: the finding body changed after assembly. "
            "Re-run assemble.")


def _load_judge_run(path: Path, packet: dict) -> dict:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        raise ValidationError(f"judge run {path}: unreadable: {exc}") from exc
    allowed = frozenset(("model", "prompt_sha256", "review_run_id",
                         "input_sha256", "output"))
    extra = sorted(set(raw) - allowed)
    if extra:
        raise ValidationError(f"judge run: unknown fields {extra}")
    for key in ("model", "prompt_sha256", "input_sha256", "output"):
        if key not in raw:
            raise ValidationError(f"judge run: missing field {key}")
    if raw["input_sha256"] != packet["packet_sha256"]:
        raise ValidationError(
            "judge run input_sha256 does not match the context packet hash — "
            "the judge saw different context than this capture (stale hash)")
    validate_judge_output(raw["output"], "judge run")
    return raw


def _judge_block_from_run(run: dict, citable: frozenset[str]) -> dict:
    """`citable` comes from `judge_view` on the SAME packet this receipt
    freezes. Gating here as well as in `run_judge` is not a second seam: it is
    the one authoritative gate, because a receipt can be captured from a
    hand-written `--judge-run` file that never went through `run_judge`."""
    output = dict(run["output"])
    # Two hashes, because the stored output is not always the emitted one:
    # raw_output_sha256 attests what the judge actually said, output_sha256
    # attests what this receipt stores after any gate conversion. One field
    # covering both was unfalsifiable — the natural check failed on every
    # converted receipt (review 2026-08-04).
    raw_output_sha256 = canonical_hash(output)
    converted_from = None
    gate = evidence_gate_errors(output["workflow_reason_code"],
                                output["workflow_disposition"],
                                output["evidence_refs"], citable)
    output["evidence_refs"] = [r for r in output["evidence_refs"]
                               if r in citable]
    if gate:
        # PRD Change 4: an unsupported JUDGE recommendation degrades to
        # needs-human (advisory contract). A human decision hard-fails instead.
        converted_from = output["workflow_disposition"]
        output["workflow_disposition"] = "needs-human"
        output["missing_context"] = sorted(set(output["missing_context"]) |
                                           {"required_evidence"})
    return {
        "model": run["model"],
        "prompt_sha256": run["prompt_sha256"],
        "review_run_id": run.get("review_run_id"),
        "input_sha256": run["input_sha256"],
        "raw_output_sha256": raw_output_sha256,
        "output_sha256": canonical_hash(output),
        "output": output,
        "converted_to_needs_human": converted_from is not None,
        "converted_from": converted_from,
    }


def build_receipt(packet: dict, *, disposition: str,
                  actor: str, reason_code: str | None,
                  evidence_refs: list[str], rationale: str | None,
                  judge_run: dict | None, supersedes: str | None,
                  existing: list[dict]) -> dict:
    """Validate the whole episode and produce the receipt record (pure).

    Takes no Config on purpose: everything here is a function of the packet and
    the existing chain, which is what lets --selftest prove the contract with
    no filesystem at all. Reference RESOLUTION (which does need a repo) happens
    in the caller, before this runs.
    """
    validate_packet(packet)
    if disposition not in LEGACY_DISPOSITIONS:
        raise ValidationError(f"disposition must be one of {LEGACY_DISPOSITIONS}")
    if reason_code is not None and reason_code not in REASON_CODES:
        raise ValidationError(
            f"reason-code must be one of the canonical codes; got {reason_code!r}")
    _validate_evidence_refs(evidence_refs, "human decision")
    gate = evidence_gate_errors(reason_code, None, evidence_refs)
    if gate:
        raise ValidationError("human decision: " + "; ".join(gate))

    known_ids = {r["receipt_id"] for r in existing}
    if supersedes is not None and supersedes not in known_ids:
        raise ValidationError(f"supersedes target not found: {supersedes}")
    if supersedes is None:
        finding = packet["finding"]
        already_superseded = {r["supersedes"] for r in existing
                             if r.get("supersedes")}
        priors = [r for r in existing
                  if r["finding"]["prd_id"] == finding["prd_id"]
                  and r["finding"]["finding_id"] == finding["finding_id"]
                  and r["receipt_id"] not in already_superseded]
        if priors:
            supersedes = priors[-1]["receipt_id"]

    missing_context = list(packet["missing_context"])
    if reason_code is None:
        missing_context.append("human.reason_code")

    # deepcopy, not reference: the receipt_id is a hash of this content, so a
    # later mutation of the caller's packet (or of args.evidence) would
    # silently invalidate an already-appended receipt and every chain link
    # after it. Immutability held by the data, not by call ordering.
    frozen = copy.deepcopy(packet)
    record = {
        "schema_version": RECEIPT_SCHEMA_VERSION,
        "sequence": len(existing) + 1,
        "captured_at": _now_iso(),
        "finding": frozen["finding"],
        "review": frozen["review"],
        "repo_state": frozen["repo_state"],
        "prd_state": frozen["prd_state"],
        "issue_state": frozen["issue_state"],
        "scope": frozen["scope"],
        "duplicates": frozen["duplicates"],
        "remediation": frozen["remediation"],
        "related_prds": frozen["related_prds"],
        "prior_receipts": frozen["prior_receipts"],
        "missing_context": sorted(set(missing_context)),
        "judge": _judge_block_from_run(judge_run, judge_view(packet)[1])
        if judge_run else None,
        "human": {
            "actor": actor,
            "decided_at": _now_iso(),
            "disposition": disposition,
            "reason_code": reason_code,
            "evidence_refs": list(evidence_refs),
            "rationale": rationale,
        },
        "sampling": {
            "basis_sha256": packet["packet_sha256"],
            "rule": SAMPLE_RULE,
            "salt": SAMPLE_SALT,
            "sampled": sample_decision(packet["packet_sha256"]),
        },
        "supersedes": supersedes,
        "prev_receipt_sha256": canonical_hash(existing[-1]) if existing else None,
    }
    record["receipt_id"] = receipt_content_id(record)
    if record["receipt_id"] in known_ids:
        # DEFENSIVE, and knowingly untested: no normal path reaches it, because
        # captured_at, prev_receipt_sha256 and sequence all differ between any
        # two real captures, so the content hash cannot collide. A mutation run
        # confirmed deleting this line breaks no test. The ENFORCED half is the
        # read-side duplicate check in verify_ledger (test_n7), which catches a
        # forged ledger. Kept because it is free and would catch a future change
        # that made receipt content less unique.
        raise ValidationError(
            f"duplicate receipt id {record['receipt_id']}: refusing to append")
    validate_receipt(record, record["receipt_id"])
    return record


def append_receipt(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(record, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")
        handle.flush()


def capture_episode(cfg: Config, packet: dict, **kwargs) -> dict:
    """The single write path into the judgments ledger."""
    validate_packet(packet)
    _check_packet_freshness(cfg, packet)
    path = ledger_path(cfg)
    with ledger_lock(cfg):
        # Read INSIDE the lock: a snapshot taken outside it is exactly the
        # stale `existing` that forked the chain in the concurrency repro.
        existing = read_ledger(path)
        record = build_receipt(packet, existing=existing, **kwargs)
        append_receipt(path, record)
        # THE POINT OF NO RETURN. Everything above is validated and reversible;
        # everything below is DERIVED and recomputable. Nothing past this line
        # may raise, because an append-only ledger cannot participate in a
        # rollback-based transaction: a caller that rolls back its own write on
        # a post-append failure reports refusal for a decision that is already
        # durable, and leaves a phantom receipt (Codex major, PR #103 round 6 —
        # the THIRD distinct defect in this one transaction).
        #
        # Anchor AFTER the append: anchoring first would claim a receipt that
        # was never written and fail every later verify.
        _write_anchor_or_warn(cfg, existing + [record])
    return record


def _write_anchor_or_warn(cfg: Config, records: list[dict]) -> bool:
    """Write the tip anchor. RECOVER FORWARD, never roll back.

    The anchor is a pure function of the ledger (count + last hash), so a
    failed anchor write is not a lost transaction — it is a stale derived
    artifact. One bounded inline retry, because the anchor exists for deletion
    detection and a hash chain cannot detect truncation on its own, so every
    minute it is stale is a minute the tail sits outside that detection.

    Bounded at one retry and NEVER escalates to a refusal: a hanging or failing
    repair must not wedge a triage whose decision already succeeded. On failure
    the state is self-describing — `verify` reports "receipt(s) BEYOND the tip
    anchor" and names `reanchor` as the repair, so the recovery path is owned
    by tools that already exist rather than by this writer.
    """
    for attempt in (1, 2):
        try:
            write_tip(tip_path(cfg), records)
            return True
        except OSError as exc:
            last = exc
    sys.stderr.write(
        f"WARNING: the decision was captured but the tip anchor could not be "
        f"written ({last}). The receipt IS durable and the findings file is "
        f"correct; only the anchor is stale, so the ledger tail is temporarily "
        f"outside deletion detection. Run `kipi judgment verify` to see the "
        f"anchor state: `reanchor` repairs an anchor that EXISTS and "
        f"under-counts, but deliberately refuses a MISSING anchor (with no "
        f"baseline it cannot tell a crashed write from a truncation), which "
        f"is the state when this is the first receipt. "
        f"This is NOT a failed decision and was not rolled back.\n")
    return False


def capture_from_triage(cfg: Config, prd_id: str, finding: dict, *,
                        actor: str, reason_code: str | None,
                        evidence_refs: list[str], rationale: str | None,
                        judge_run_path: str | None,
                        packet: dict | None = None) -> dict:
    """Called by findings_writer.cmd_set_disposition around the disposition
    write. The caller pre-validated the evidence gate via
    validate_triage_decision (fail-fast, before any mutation).

    `packet` is supplied by the caller and assembled BEFORE the findings write.
    Assembling it here, after the write, was wrong twice over (Codex major, PR
    #103 round 4):

    1. It broke the judge binding outright. `findings_xref.cross_reference`
       computes duplicate candidates ONLY for findings that are currently
       `pending` (findings_xref.py:186-188). The judge assembles while the
       finding is pending and sees cross-PRD candidates; by the time this ran,
       the disposition was written, the candidates were gone, the packet hash
       had moved, and `_load_judge_run` refused the run as stale. Every finding
       with a cross-PRD duplicate was un-capturable with a judge run.
    2. It froze the wrong moment. A receipt exists to freeze DECISION-TIME
       context, and decision time is before the decision is applied.

    The plan claimed independent assembly was safe because `packet_hash`
    excludes `assembled_at` and `packet_sha256`. That exclusion is real, but
    the conclusion needed the state to be UNCHANGED between assemblies, and the
    disposition write is exactly a change to that state.
    """
    if packet is None:
        packet = assemble_packet(cfg, prd_id, finding["id"])
    judge_run = None
    if judge_run_path:
        judge_run = _load_judge_run(Path(judge_run_path), packet)
    unresolved = resolve_evidence_refs(cfg, evidence_refs)
    if unresolved:
        raise ValidationError("; ".join(unresolved))
    return capture_episode(
        cfg, packet, disposition=finding["disposition"], actor=actor,
        reason_code=reason_code, evidence_refs=evidence_refs,
        rationale=rationale, judge_run=judge_run, supersedes=None)


def validate_triage_decision(reason_code: str | None,
                             evidence_refs: list[str],
                             disposition: str | None = None,
                             cfg: Config | None = None) -> list[str]:
    """Fail-fast half for findings_writer, run BEFORE the findings file moves."""
    errors = []
    if reason_code is not None and reason_code not in REASON_CODES:
        errors.append(
            f"reason-code must be one of {REASON_CODES}; got {reason_code!r}")
        return errors
    # KNOWN, MEASURED BYPASS (adversarial review 2026-08-04): omitting the code
    # opts a decision out of the evidence gate, because requirements are keyed
    # off the code. `rejected --rationale "dupe of something else"` records a
    # duplicate-rejection with zero evidence.
    #
    # Requiring a code on rejected/deferred closes it and was implemented — then
    # reverted, because it changes the contract of `set-disposition`, a shipped
    # command every instance in the fleet inherits (it broke 5 existing tests
    # encoding that contract). This repo's own rule: a gate whose blast radius
    # is the whole fleet earns its own issue instead of arriving as a side
    # effect of another PRD. Captured as sp-1caf70c9.
    #
    # Until then the bypass is not silent: the receipt records reason_code null
    # plus a `human.reason_code` missing_context entry, and `evaluate` reports
    # `ungated_decision_rate` so its size is a number, not a vibe.
    try:
        _validate_evidence_refs(evidence_refs, "human decision")
    except ValidationError as exc:
        errors.append(str(exc))
        return errors
    errors.extend(evidence_gate_errors(reason_code, None, evidence_refs))
    if cfg is not None and evidence_refs:
        errors.extend(resolve_evidence_refs(cfg, evidence_refs))
    return errors


# ---------------------------------------------------------------------------
# Verify
# ---------------------------------------------------------------------------


def verify_ledger(records: list[dict], tip: dict | None = None) -> list[str]:
    errors = []
    seen_ids: set[str] = set()
    prev_hash: str | None = None
    for index, record in enumerate(records, 1):
        where = f"receipt line {index}"
        if record.get("sequence") != index:
            errors.append(
                f"{where}: sequence {record.get('sequence')!r} does not match "
                f"its position {index} — a receipt was deleted or reordered")
        # Duplicate detection runs on the STORED id, before content validation:
        # a forged copy of an earlier receipt fails self-hash too, but the
        # duplicate must be named as such (N-7) — one error per defect class.
        rid = record.get("receipt_id")
        if isinstance(rid, str):
            if rid in seen_ids:
                errors.append(f"{where}: duplicate receipt id {rid}")
            seen_ids.add(rid)
        try:
            validate_receipt(record, where)
        except ValidationError as exc:
            errors.append(str(exc))
            prev_hash = canonical_hash(record)
            continue
        if record["prev_receipt_sha256"] != prev_hash:
            errors.append(
                f"{where}: broken chain — prev_receipt_sha256 does not match "
                "the previous receipt")
        if record["supersedes"] is not None and \
                record["supersedes"] not in seen_ids - {rid}:
            errors.append(
                f"{where}: supersedes {record['supersedes']} which does not "
                "appear earlier in the ledger")
        prev_hash = canonical_hash(record)
    errors.extend(_tip_errors(records, tip, prev_hash))
    return errors


def _tip_errors(records: list[dict], tip: dict | None,
                last_hash: str | None) -> list[str]:
    """Deletion detection. A prefix of a valid chain is a valid chain, so the
    chain walk above cannot see a truncated tail; the anchor can."""
    if tip is None:
        # A missing anchor used to be a silent pass ("legacy ledger"). That
        # restored the whole truncation hole for the price of one extra `rm`:
        # deleting the anchor is CHEAPER than editing it, and a bad rsync or
        # `git clean` does it by accident (adversarial review 2026-08-04,
        # reproduced: rm tip && head -1 ledger -> VERIFY PASS).
        # Every ledger this code has ever written has an anchor — the feature
        # shipped with it — so a non-empty ledger without one is missing
        # evidence, not legacy. An EMPTY ledger with no anchor is a genuinely
        # fresh repo and stays clean.
        if records:
            return ["tip anchor .prd-os/judgments-tip.json is MISSING while "
                    f"{len(records)} receipt(s) exist: the anchor was deleted "
                    "or never written, so completeness cannot be checked"]
        return []
    if len(records) < tip["count"]:
        return [f"ledger is TRUNCATED: {len(records)} receipt(s) present, tip "
                f"anchor recorded {tip['count']}"]
    if len(records) > tip["count"]:
        # An UNDER-counting anchor was originally treated as fine, on the theory
        # that a crash between append and anchor-write must not raise a
        # truncation alarm. Codex review (PR #97) showed what that actually
        # bought: the receipts past the anchor sit OUTSIDE deletion detection,
        # so verify/evaluate/policy-candidates all trust a tail that could be
        # silently truncated back to the anchor later and still pass. Verify
        # cannot claim the chain is intact when it has not checked all of it.
        # Recoverable, not corrupt: `reanchor` re-covers the tail, and it only
        # accepts this one state (an anchor that exists and under-counts). It
        # refuses a truncation and refuses a missing anchor, because without a
        # baseline it cannot tell the two apart — see cmd_reanchor, where the
        # first version of exactly that reasoning was wrong.
        return [f"ledger has {len(records) - tip['count']} receipt(s) BEYOND "
                f"the tip anchor ({len(records)} present, {tip['count']} "
                "anchored): the tail is outside deletion detection. If the "
                "extra receipts are legitimate (a crash between append and "
                "anchor write), run `kipi judgment reanchor` to cover them."]
    if tip["last_receipt_sha256"] is not None \
            and last_hash != tip["last_receipt_sha256"]:
        return ["ledger tail does not match the tip anchor: the last receipt "
                "was replaced"]
    return []


def verify_candidates(records: list[dict],
                      known_receipt_ids: set[str] | None = None) -> list[str]:
    """Validate each candidate AND resolve its receipt citations.

    A candidate is the input to a human-reviewed promotion that changes triage
    behavior, so an unresolvable citation inflating a case count is exactly the
    claim a reviewer would lean on. Previously `supporting_receipt_ids:
    ['jr-doesnotexist']` with `case_count: 99` verified clean (review 2026-08-04).
    """
    errors = []
    for index, record in enumerate(records, 1):
        where = f"candidate line {index}"
        try:
            validate_candidate(record, where)
        except ValidationError as exc:
            errors.append(str(exc))
            continue
        if known_receipt_ids is None:
            continue
        dangling = [rid for rid in record["supporting_receipt_ids"]
                    if rid not in known_receipt_ids]
        if dangling:
            errors.append(f"{where}: cites receipt id(s) that do not exist in "
                          f"the ledger: {sorted(dangling)}")
        if record["case_count"] != len(record["supporting_receipt_ids"]):
            errors.append(
                f"{where}: case_count {record['case_count']} does not match "
                f"{len(record['supporting_receipt_ids'])} supporting receipt(s)")
    return errors


def resolve_evidence_refs(cfg: Config, refs: list[str]) -> list[str]:
    """Open each reference and report the ones that point at nothing.

    WHY (adversarial review 2026-08-04): the gate used to check only that a ref
    matched `prefix:value`, so `--evidence finding:prd-does-not-exist/finding-999`
    and `--evidence commit:zzzz` both passed and were recorded as the evidence
    that justified a rejection. A reference nobody opens is not evidence, and
    the PRD sells these codes as REFUSED without a stable reference.

    Unresolvable-by-design kinds are named rather than silently skipped:
    `test:` and `scope:` point at a path (and optionally a #section) which may
    legitimately not exist yet in the working tree of the machine running the
    check, so they are existence-checked only when the path is present.
    """
    errors = []
    for ref in refs:
        kind, _, value = ref.partition(":")
        problem = _resolve_one_ref(cfg, kind, value)
        if problem:
            errors.append(f"evidence ref {ref!r}: {problem}")
    return errors


def _resolve_one_ref(cfg: Config, kind: str, value: str) -> str | None:
    if kind == "finding":
        prd_id, _, finding_id = value.partition("/")
        if not prd_id or not finding_id:
            return "expected finding:<prd-id>/<finding-id>"
        path = cfg.findings_dir / f"{prd_id}-findings.jsonl"
        if any(r.get("id") == finding_id for r in _read_findings(path)):
            return None
        return f"no finding {finding_id} in {os.path.relpath(path, cfg.repo_root)}"
    if kind == "prd":
        return None if (cfg.prds_dir / f"{value}.md").is_file() \
            else f"no PRD spec {value}.md"
    if kind == "issue":
        return None if (cfg.issues_dir / f"{value}.md").is_file() \
            else f"no issue spec {value}.md"
    if kind == "judgment":
        known = {r.get("receipt_id") for r in read_ledger(ledger_path(cfg))}
        return None if value in known else "no such judgment receipt"
    if kind == "receipt":
        if not ledger_fragments.has_rows(cfg.receipts_path):
            return "no receipts ledger exists"
        for _src, _n, raw in ledger_fragments.iter_lines(cfg.receipts_path):
            if raw.strip() and json.loads(raw).get("issue_id") == value:
                return None
        return "no remediation receipt for that issue"
    if kind == "spillover":
        path = _ledger_dir(cfg) / "spillover.jsonl"
        if not path.is_file():
            return "no spillover ledger exists"
        # Substring-matched the raw file, so a value appearing in ANY field
        # (a description quoting an id, a resolution_ref) resolved as if it
        # were the item itself (Codex, PR #97 minor sp-fcb3573e). Parse and
        # compare the id field.
        for raw in path.read_text(encoding="utf-8").splitlines():
            if not raw.strip():
                continue
            try:
                if json.loads(raw).get("id") == value:
                    return None
            except json.JSONDecodeError:
                continue
        return "no such spillover item"
    if kind == "commit":
        if not re.fullmatch(r"[0-9a-f]{7,40}", value):
            return "not a commit sha"
        return None if _git(cfg.repo_root, "cat-file", "-e", f"{value}^{{commit}}") \
            is not None else "commit not found in this repo"
    if kind in ("test", "scope"):
        candidate = cfg.repo_root / value.split("#", 1)[0]
        if candidate.exists():
            return None
        return f"path {value.split('#', 1)[0]} does not exist"
    return "unknown reference kind"


def _decision_fingerprint(disposition, rationale) -> tuple:
    """What makes two human decisions the same decision.

    ONE definition, used for both sides of the comparison, so adding a frozen
    field cannot silently go unchecked on one side. Rationale is normalised:
    the writer stores None for an empty one while a findings record may simply
    omit the key, and that difference is not a decision change.
    """
    text = (rationale or "").strip()
    return (disposition, text)


def cross_check_findings(cfg: Config, records: list[dict],
                         since: str | None = None, *,
                         prd_id: str | None = None
                         ) -> tuple[list[str], list[str]]:
    """Completeness check against an INDEPENDENT source: every dispositioned
    finding should have a receipt.

    Returns (missing, disagreements). Two lists because the two results carry
    different force. A MISSING receipt is a permanent, invisible hole in the
    calibration set: `cmd_evaluate` reads ONLY the ledger, so a decision with
    no receipt is one the calibration set can never see. A DISAGREEMENT is the
    MUTABLE findings copy having drifted off the IMMUTABLE receipt, and the
    receipt is still the honest record of what was decided. So the approval
    gate blocks on the first and only warns on the second, while
    `verify --cross-check` reports both as errors -- it is a diagnostic and
    stays maximally informative.

    The tip anchor and the ledger share a writer, so both move together if that
    writer is wrong or malicious. The findings ledgers do not: they are written
    by findings_writer's own path. A dispositioned finding with no receipt is
    either a truncation the anchor missed or a capture that silently failed.

    `since` filters by finding resolved_at and exists for the DIAGNOSTIC
    caller, which passes an explicit --since. The approval gate does not use it
    at all: it scopes with `prd_id` and requires a receipt UNCONDITIONALLY.

    Three shapes of date inference were tried and all failed the same way --
    `resolved_at` (PR #101 rounds 2/7/8, a mutable strippable field), then the
    PRD id's creation date (PR #102), then hardening that date against
    impossible values. The last one still exempted every FUTURE decision on an
    old PRD. `prd_runner._judgment_receipt_gate` therefore reads no date at
    all, and this docstring names no helper for doing so, because none exists.
    """
    # Map to the LATEST recorded human disposition, not merely to "a receipt
    # exists". Identity-only coverage let a receipt for an earlier decision
    # satisfy the gate after the findings file was hand-edited to a different
    # one, so the decision actually recorded had no receipt and approval passed
    # anyway (Codex, PR #101 round 2, executed repro). Receipts are appended in
    # order and supersede by position, so the last human-bearing receipt for a
    # finding is its current claim.
    # Compare EVERY decision field the receipt freezes, not one field at a time.
    # Rounds 2-5 of PR #101 each found a different unchecked field (identity
    # only, then disposition, then rationale); patching them one by one is
    # whack-a-mole on a class. `_decision_fingerprint` is the single definition
    # of "the same decision", so a new frozen field is covered by construction.
    covered: dict[tuple, tuple] = {}
    for record in records:
        human = record.get("human")
        if not human:
            continue  # judge-only receipt makes no claim about a human decision
        covered[(record["finding"]["prd_id"],
                 record["finding"]["finding_id"])] = _decision_fingerprint(
                     human.get("disposition"), human.get("rationale"))
    missing: list[str] = []
    disagreements: list[str] = []
    for path in sorted(cfg.findings_dir.rglob("*-findings.jsonl")):
        for record in _read_findings(path):
            disposition = record.get("disposition")
            if disposition in (None, "pending"):
                continue
            if prd_id is not None and record.get("prd_id") != prd_id:
                continue
            resolved_at = str(record.get("resolved_at") or "")
            key = (record.get("prd_id"), record.get("id"))
            # The floor exempts findings that CANNOT have a receipt because
            # they were decided before the compiler existed. A finding that HAS
            # one is not in that category, so the floor must never shield a
            # mismatch between it and the record. It also must not shield a
            # finding with no resolved_at at all: "" sorts before every
            # timestamp, so those were skipped silently even when a conflicting
            # receipt existed (Codex, PR #101 round 7).
            if since and resolved_at and resolved_at < since \
                    and key not in covered:
                continue
            if since and not resolved_at and key not in covered:
                continue  # undateable AND unclaimed: cannot judge, do not guess
            if key not in covered:
                missing.append(
                    f"{key[0]}/{key[1]}: dispositioned {disposition!r} at "
                    f"{resolved_at or 'unknown time'} but no judgment receipt "
                    "exists")
            else:
                current = _decision_fingerprint(
                    disposition, record.get("rationale"))
                if covered[key] != current:
                    disagreements.append(
                        f"{key[0]}/{key[1]}: the findings file records "
                        f"{current} but the latest receipt froze {covered[key]} "
                        "— the current decision was never captured "
                        "(hand-edited, or a capture that failed after the "
                        "write)")
    return missing, disagreements


def verify_packet_binding(packet: dict, receipt: dict) -> list[str]:
    errors = []
    recomputed = packet_hash(packet)
    if recomputed != receipt["sampling"]["basis_sha256"]:
        errors.append(
            "packet does not re-hash to the receipt's sampling basis "
            f"({recomputed} != {receipt['sampling']['basis_sha256']})")
    judge = receipt.get("judge")
    if judge and judge["input_sha256"] != recomputed:
        errors.append("packet does not re-hash to the judge input_sha256")
    return errors


# ---------------------------------------------------------------------------
# Evaluate
# ---------------------------------------------------------------------------


def _active_receipts(records: list[dict]) -> tuple[list[dict], int]:
    superseded = {r["supersedes"] for r in records if r.get("supersedes")}
    active = [r for r in records if r["receipt_id"] not in superseded]
    return active, len(records) - len(active)


def _score_cases(cases: list[tuple[str, str, float]]) -> dict:
    """cases: (gold_legacy, predicted_legacy, confidence)."""
    labels = ("accepted", "rejected", "deferred")
    matrix = {g: {p: 0 for p in labels} for g in labels}
    for gold, predicted, _confidence in cases:
        matrix[gold][predicted] += 1
    total = len(cases)
    correct = sum(matrix[l][l] for l in labels)
    gold_totals = {l: sum(matrix[l].values()) for l in labels}
    pred_totals = {l: sum(matrix[g][l] for g in labels) for l in labels}
    per_class = {}
    for label in labels:
        tp = matrix[label][label]
        recall = tp / gold_totals[label] if gold_totals[label] else 0.0
        precision = tp / pred_totals[label] if pred_totals[label] else 0.0
        f1 = (2 * precision * recall / (precision + recall)) \
            if precision + recall else 0.0
        per_class[label] = {"precision": precision, "recall": recall, "f1": f1}
    expected = sum(gold_totals[l] * pred_totals[l] for l in labels) / (total * total) \
        if total else 0.0
    accuracy = correct / total if total else 0.0
    # Degenerate case (one class everywhere) => kappa undefined; the convention
    # is 0.0, because chance agreement fully explains the result. Returning 1.0
    # published a perfect score for a constant classifier — the single failure
    # mode this whole PRD exists to catch, since v1's judge said "accepted"
    # 45/50 times (review 2026-08-04).
    kappa = (accuracy - expected) / (1 - expected) \
        if total and not math.isclose(expected, 1.0) else 0.0
    ece = _expected_calibration_error(cases)
    return {
        "cases": total,
        "exact_agreement": accuracy,
        "balanced_accuracy": sum(per_class[l]["recall"] for l in labels) / len(labels),
        "macro_f1": sum(per_class[l]["f1"] for l in labels) / len(labels),
        "cohen_kappa": kappa,
        "per_class": per_class,
        "confusion_matrix": matrix,
        "ece_10_bin": ece,
    }


def _expected_calibration_error(cases: list[tuple[str, str, float]]) -> float:
    total = len(cases)
    if not total:
        return 0.0
    ece = 0.0
    for bin_index in range(10):
        lower, upper = bin_index / 10, (bin_index + 1) / 10
        members = [(gold, predicted, confidence)
                   for gold, predicted, confidence in cases
                   if confidence >= lower and
                   (confidence < upper or (upper == 1.0 and confidence <= upper))]
        if not members:
            continue
        mean_confidence = sum(c for _, _, c in members) / len(members)
        accuracy = sum(1 for g, p, _ in members if g == p) / len(members)
        ece += (len(members) / total) * abs(accuracy - mean_confidence)
    return ece


def evaluate(records: list[dict], decision_disagreements: int = 0) -> dict:
    active, superseded_excluded = _active_receipts(records)
    judged = [r for r in active if r.get("judge") and r.get("human")
              and r["human"]["disposition"] != "pending"]
    cases = []
    needs_human = 0
    converted = 0
    for record in judged:
        output = record["judge"]["output"]
        if record["judge"]["converted_to_needs_human"]:
            converted += 1
        mapped = JUDGE_TO_LEGACY[output["workflow_disposition"]]
        if mapped is None:
            needs_human += 1
            continue
        cases.append((record["human"]["disposition"], mapped,
                      float(output["confidence"])))
    result = _score_cases(cases)
    # Set union, not a sum: a receipt that is BOTH needs-human and in the 5%
    # sample was counted twice, so a "rate" could print above 1.0.
    human_reviewed = {
        r["receipt_id"] for r in judged
        if JUDGE_TO_LEGACY[r["judge"]["output"]["workflow_disposition"]] is None
        or r["sampling"]["sampled"]}
    by_code: dict[str, dict] = {}
    for record in judged:
        code = record["human"]["reason_code"] or "null"
        bucket = by_code.setdefault(code, {"cases": 0, "agreements": 0})
        bucket["cases"] += 1
        mapped = JUDGE_TO_LEGACY[record["judge"]["output"]["workflow_disposition"]]
        if mapped == record["human"]["disposition"]:
            bucket["agreements"] += 1
    population = {}
    for record in active:
        if record.get("human"):
            disposition = record["human"]["disposition"]
            population[disposition] = population.get(disposition, 0) + 1
    # Computed BEFORE the gates, because the gates read them. They used to be
    # computed into the result dict after _release_gates had already run, which
    # is how a documented release condition ended up unenforced.
    ungated_rate = (
        sum(1 for r in active
            if r.get("human") and r["human"]["reason_code"] is None
            and r["human"]["disposition"] in ("rejected", "deferred"))
        / len(active)) if active else 0.0
    unsupported_rate = (converted / len(judged)) if judged else 0.0
    # `/prd-triage` continues WITHOUT --judge-run when the judge call fails, so
    # a model outage costs a calibration case instead of an author's ability to
    # close findings. Silent fail-soft would rebuild the hole this feature
    # closes: a judge erroring on every triage for a month looks exactly like
    # "not enough triage volume yet" -- both leave `cases` short of 50 with a
    # red gate and no way to tell which. The deterministic blocker is the
    # `zero_unjudged_decisions` check in `_release_gates` below, covered by
    # TestFailSoftJudgeStaysCountable in test_judgment_compiler.py.
    decided = [r for r in active if r.get("human")]
    unjudged_rate = (
        sum(1 for r in decided if not r.get("judge")) / len(decided)
    ) if decided else 0.0
    gates = _release_gates(result, ungated_rate, unsupported_rate,
                           decision_disagreements, unjudged_rate)
    result.update({
        "superseded_excluded": superseded_excluded,
        "active_receipts": len(active),
        "judged_receipts": len(judged),
        "human_review_rate": (len(human_reviewed) / len(judged))
        if judged else 0.0,
        "needs_human_count": needs_human,
        # Decisions carrying no reason code skipped the evidence gate entirely
        # (the code is what the requirements key off). Reported AND gated.
        "ungated_decision_rate": ungated_rate,
        "unsupported_disposition_rate": unsupported_rate,
        # The approval gate WARNS on these rather than blocking (PR #101
        # rounds 6-8 false-blocked legitimate work and a gate that false-blocks
        # gets switched off). Surfaced here so the demotion is not a silent
        # drop: release_gates reads it, same shape as the evidence-gate bypass
        # rate in 41c0876, which was a documented release condition nothing
        # read. Zero when the caller did not supply a count.
        "decision_disagreement_count": decision_disagreements,
        # Human decisions carrying no judge prediction. This is the visible
        # cost of the fail-soft judge call; a nonzero rate means calibration
        # is losing cases to something operational, not to low volume.
        "unjudged_decision_rate": unjudged_rate,
        "missing_context_rate": (
            sum(1 for r in active if r["missing_context"]) / len(active))
        if active else 0.0,
        "by_reason_code": by_code,
        "population_counts": population,
        "release_gates": gates,
    })
    return result


def _release_gates(scored: dict, ungated_rate: float = 0.0,
                   unsupported_rate: float = 0.0,
                   decision_disagreements: int = 0,
                   unjudged_rate: float = 0.0) -> dict:
    """The gates that must ALL pass before any disposition class auto-decides.

    The bypass checks are here because they were missing: the PRD listed "no
    schema or evidence-gate bypasses" as a release condition and nothing read
    it, so `release_gates.passed` could return True over a ledger containing
    decisions that skipped the gate entirely (Codex review round 5, executed
    repro: 60 clean cases + 1 ungated -> passed=True, ungated_rate=0.016).
    A caller trusting that field would enable automation on known-invalid
    calibration data. A gate nobody reads is not a gate.
    """
    checks = {
        # An ungated decision is one whose reason code was omitted, which is
        # what keys the evidence requirements — so the evidence gate never ran
        # for it. Any nonzero rate means the calibration set contains decisions
        # the gate did not cover, and the release condition is literally zero.
        "zero_gate_bypasses": {
            "required": 0.0, "actual": ungated_rate,
            "passed": ungated_rate == 0.0,
        },
        # Distinct from a bypass: this counts judge recommendations the gate
        # CAUGHT and converted to needs-human. The gate working, not failing.
        # Reported as a gate anyway because a judge that keeps proposing
        # unsupported dispositions is not ready to decide unattended.
        "zero_unsupported_judge_dispositions": {
            "required": 0.0, "actual": unsupported_rate,
            "passed": unsupported_rate == 0.0,
        },
        # Approval only WARNS when the findings copy drifts off a receipt, so
        # without this the demotion would let a ledger whose operational copy
        # disagrees authorize auto-decide. Blocking a human's approval over it
        # is a false block; blocking AUTOMATION over it is the right severity.
        "zero_decision_disagreements": {
            "required": 0, "actual": decision_disagreements,
            "passed": decision_disagreements == 0,
        },
        # Threshold is literally zero, matching zero_gate_bypasses rather than
        # carrying a tolerance. A tolerance here would be a budget for losing
        # calibration cases to an outage, and the failure is silent by nature:
        # nothing else in this report distinguishes "the judge is broken" from
        # "we have not triaged much yet". This check is what withholds
        # `release_gates.passed`, the field a caller reads before authorizing
        # auto-decide; the paired test is test_a_triage_with_no_judge_is_counted_and_gated.
        "zero_unjudged_decisions": {
            "required": 0.0, "actual": unjudged_rate,
            "passed": unjudged_rate == 0.0,
        },
        "min_cases": {"required": 50, "actual": scored["cases"],
                      "passed": scored["cases"] >= 50},
        "exact_agreement": {"required": 0.88, "actual": scored["exact_agreement"],
                            "passed": scored["exact_agreement"] >= 0.88},
        "cohen_kappa": {"required": 0.80, "actual": scored["cohen_kappa"],
                        "passed": scored["cohen_kappa"] >= 0.80},
        "per_class_recall": {
            "required": 0.80,
            "actual": {l: v["recall"] for l, v in scored["per_class"].items()},
            "passed": all(v["recall"] >= 0.80
                          for v in scored["per_class"].values()),
        },
    }
    checks["passed"] = all(c["passed"] for c in checks.values()
                           if isinstance(c, dict))
    return checks


# ---------------------------------------------------------------------------
# Policy candidates
# ---------------------------------------------------------------------------


def _override_pattern_key(record: dict) -> tuple | None:
    human = record.get("human")
    judge = record.get("judge")
    if not human or not judge or human["reason_code"] is None:
        return None
    mapped = JUDGE_TO_LEGACY[judge["output"]["workflow_disposition"]]
    if mapped is None:
        # needs-human is an ABSTENTION, not a disagreement. Counting it as an
        # override made the detector manufacture patterns out of the very
        # receipts the evidence gate creates: the more the gate fired, the more
        # "repeated overrides" it proposed rules for, each built on cases where
        # the judge never expressed an opinion (review 2026-08-04). `evaluate`
        # already excluded these; the detector now uses the same filter.
        return None
    if mapped == human["disposition"] and \
            judge["output"]["workflow_reason_code"] == human["reason_code"]:
        return None  # agreement, nothing to compile
    evidence_kinds = tuple(sorted({ref.split(":", 1)[0]
                                   for ref in human["evidence_refs"]}))
    return (human["reason_code"], evidence_kinds)


def detect_policy_candidates(records: list[dict], min_cases: int) -> list[dict]:
    active, _ = _active_receipts(records)
    groups: dict[tuple, list[dict]] = {}
    for record in active:
        key = _override_pattern_key(record)
        if key is not None:
            groups.setdefault(key, []).append(record)
    candidates = []
    for (reason_code, evidence_kinds), members in sorted(groups.items()):
        if len(members) < min_cases:
            continue
        counterexamples = [
            r["receipt_id"] for r in active
            if (key := _override_pattern_key(r)) is not None
            and key[1] == evidence_kinds and key[0] != reason_code]
        candidates.append(_candidate_record(
            reason_code, evidence_kinds, members, counterexamples, len(active)))
    return candidates


def _candidate_record(reason_code: str, evidence_kinds: tuple,
                      members: list[dict], counterexamples: list[str],
                      searched: int) -> dict:
    pattern = {
        "human_reason_code": reason_code,
        "evidence_kinds": list(evidence_kinds),
        "judge_disagreed": True,
    }
    record = {
        "status": "proposed",
        "created_at": _now_iso(),
        "pattern": pattern,
        "supporting_receipt_ids": [m["receipt_id"] for m in members],
        "case_count": len(members),
        "counterexamples": counterexamples,
        "counterexample_search": (
            f"scanned {searched} active receipts for judge-overridden decisions "
            f"sharing evidence kinds {list(evidence_kinds)} with a human reason "
            f"code other than {reason_code!r}"),
        "proposed_rule": (
            f"before the LLM judge runs, resolve refs of kind "
            f"{list(evidence_kinds)} deterministically; when they establish "
            f"{reason_code!r}, record that disposition from the reference "
            "itself instead of asking the judge"),
        "proposed_tests": [
            f"a finding whose context resolves {reason_code!r} evidence is "
            "dispositioned without a judge call",
            "a finding whose context lacks that evidence still reaches the judge",
        ],
        "false_positive_risk": (
            f"{len(counterexamples)} counterexample(s) in the scanned window; "
            "similarity-based references can collide on boilerplate findings"),
        "integration_point": "before-llm-judge",
    }
    body = {k: v for k, v in record.items() if k != "created_at"}
    record["candidate_id"] = "jpc-" + canonical_hash(body)[:12]
    return record


def append_candidates(path: Path, candidates: list[dict]) -> list[dict]:
    existing_ids = set()
    if path.is_file():
        for raw in path.read_text(encoding="utf-8").splitlines():
            if raw.strip():
                try:
                    existing_ids.add(json.loads(raw).get("candidate_id"))
                except json.JSONDecodeError:
                    continue
    fresh = [c for c in candidates if c["candidate_id"] not in existing_ids]
    if fresh:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            for candidate in fresh:
                handle.write(json.dumps(candidate, sort_keys=True,
                                        separators=(",", ":"),
                                        ensure_ascii=False) + "\n")
    return fresh


# ---------------------------------------------------------------------------
# Selftest (fully in-memory: must pass in a read-only sandbox)
# ---------------------------------------------------------------------------


def _fixture_packet(index: int = 0) -> dict:
    body = f"fixture objection {index}"
    packet = {
        "packet_schema_version": PACKET_SCHEMA_VERSION,
        "finding": {"prd_id": "prd-selftest", "finding_id": f"finding-{index + 1}",
                    "severity": "major", "body": body,
                    "body_sha256": _sha256_text(body)},
        "review": {"source": "codex-review", "review_run_id": None},
        "repo_state": {"branch": "unknown", "commit_sha": "unknown",
                       "dirty": "unknown"},
        "prd_state": {"path": "prd.md", "sha256": "unknown",
                      "status": "unknown", "revision": "unknown"},
        "issue_state": {"issue_id": None, "manifest_sha256": "unknown",
                        "issue_order": []},
        "scope": {"source": "unknown", "sha256": "unknown"},
        "duplicates": [], "remediation": [], "related_prds": [],
        "prior_receipts": [],
        "missing_context": ["repo_state.branch"],
    }
    packet["assembled_at"] = "2026-08-04T00:00:00Z"
    packet["packet_sha256"] = packet_hash(packet)
    return packet


def _selftest_receipt(existing: list[dict], index: int, **overrides) -> dict:
    packet = _fixture_packet(index)
    kwargs = dict(disposition="accepted", actor="selftest", reason_code=None,
                  evidence_refs=[], rationale=None, judge_run=None,
                  supersedes=None)
    kwargs.update(overrides)
    return build_receipt(packet, existing=existing, **kwargs)


def selftest() -> int:
    failures: list[str] = []

    def expect(condition: bool, label: str) -> None:
        if not condition:
            failures.append(label)

    def tip_for(records: list[dict]) -> dict:
        return {"count": len(records),
                "last_receipt_sha256": canonical_hash(records[-1])
                if records else None,
                "last_receipt_id": records[-1]["receipt_id"] if records else None,
                "updated_at": "2026-08-04T00:00:00Z"}

    ledger: list[dict] = []
    ledger.append(_selftest_receipt(ledger, 0))
    ledger.append(_selftest_receipt(ledger, 1))
    expect(verify_ledger(ledger, tip_for(ledger)) == [], "clean chain verifies")

    mutated = [dict(ledger[0]), ledger[1]]
    mutated[0] = json.loads(json.dumps(mutated[0]))
    mutated[0]["human"]["disposition"] = "rejected"
    expect(bool(verify_ledger(mutated, tip_for(ledger))),
           "mutated receipt is detected")
    expect(bool(verify_ledger(ledger[:1], tip_for(ledger))),
           "truncated chain is detected")
    expect(bool(verify_ledger(ledger, None)),
           "a missing tip anchor over a non-empty ledger is detected")

    try:
        _selftest_receipt(ledger, 2, disposition="rejected",
                          reason_code="duplicate")
        expect(False, "evidence-free duplicate is refused")
    except ValidationError:
        pass

    packet = _fixture_packet(3)
    judge_run = {
        "model": "selftest", "prompt_sha256": "0" * 64,
        "review_run_id": None, "input_sha256": packet["packet_sha256"],
        "output": {
            "technical_validity": "valid", "technical_reason": "fixture",
            "workflow_disposition": "already-remediated",
            "workflow_reason_code": "already-remediated",
            "evidence_refs": [], "missing_context": [], "confidence": 0.9,
        },
    }
    block = _judge_block_from_run(judge_run, judge_view(packet)[1])
    expect(block["output"]["workflow_disposition"] == "needs-human",
           "unsupported judge disposition converts to needs-human")
    expect(block["converted_to_needs_human"] is True, "conversion is flagged")

    try:
        validate_judge_output({**judge_run["output"], "vibes": "good"}, "selftest")
        expect(False, "extra judge field is refused")
    except ValidationError:
        pass

    basis = _sha256_text("selftest-basis")
    expect(sample_decision(basis) == sample_decision(basis),
           "sampling is deterministic")

    report = evaluate(ledger)
    expect(report["release_gates"]["passed"] is False,
           "release gates stay closed with no judged cases")

    if failures:
        for failure in failures:
            print(f"SELFTEST FAIL: {failure}", file=sys.stderr)
        return 1
    print("SELFTEST PASS: chain, evidence gate, judge contract, sampling, "
          "release gates all enforced in memory")
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def cmd_assemble(cfg: Config, args: argparse.Namespace) -> int:
    packet = assemble_packet(cfg, args.prd, args.finding)
    text = json.dumps(packet, indent=2, sort_keys=True) + "\n"
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
        print(json.dumps({"packet_sha256": packet["packet_sha256"],
                          "missing_context": packet["missing_context"],
                          "path": args.output}, indent=2))
    else:
        print(text, end="")
    return 0


def cmd_capture(cfg: Config, args: argparse.Namespace) -> int:
    try:
        packet = json.loads(Path(args.context).read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        raise ValidationError(f"context packet unreadable: {exc}") from exc
    if packet.get("finding", {}).get("prd_id") != args.prd or \
            packet.get("finding", {}).get("finding_id") != args.finding:
        raise ValidationError(
            "context packet is for a different finding than the capture args")
    validate_packet(packet)  # unconditional: an unvalidated packet used to
    # reach _check_packet_freshness and raise a bare KeyError, exiting 1 and
    # breaking the documented 0/2 contract (adversarial review 2026-08-04).
    judge_run = None
    if args.judge_run:
        judge_run = _load_judge_run(Path(args.judge_run), packet)
    gate = validate_triage_decision(args.reason_code, args.evidence or [],
                                    args.disposition, cfg)
    if gate:
        raise ValidationError("; ".join(gate))
    record = capture_episode(
        cfg, packet, disposition=args.disposition, actor=args.actor,
        reason_code=args.reason_code, evidence_refs=args.evidence or [],
        rationale=args.rationale, judge_run=judge_run,
        supersedes=args.supersedes)
    print(json.dumps({"receipt_id": record["receipt_id"],
                      "sampled": record["sampling"]["sampled"],
                      "supersedes": record["supersedes"],
                      "path": str(ledger_path(cfg))}, indent=2))
    return 0


def cmd_verify(cfg: Config, args: argparse.Namespace) -> int:
    records = read_ledger(ledger_path(cfg))
    errors = verify_ledger(records, read_tip(tip_path(cfg)))
    candidate_records = read_ledger(candidates_path(cfg))
    errors.extend(verify_candidates(
        candidate_records, {r.get("receipt_id") for r in records}))
    # Cross-check runs BY DEFAULT (changed 2026-08-05). It is the only check
    # here that reads a source the judgment writer does not own, and it is the
    # only one that catches the single attack the hash chain cannot: truncate
    # the tail AND rewrite the tip anchor to agree. Measured by attack in a
    # virgin repo -- five tamper attempts are caught by the chain and the
    # anchor; that sixth passed at rc=0 printing "chain intact".
    #
    # Leaving it behind an opt-in flag meant the command a person naturally
    # runs was the command that reassured them wrongly. The documented
    # "tamper-evident, not tamper-proof" boundary was always honest; the defect
    # was invocation, not design.
    cross_checked = not getattr(args, "no_cross_check", False)
    if cross_checked:
        # The diagnostic reports BOTH classes as errors. Only the approval gate
        # demotes a disagreement to a warning; `verify` is where you go to see
        # everything, so narrowing it here would hide the drift entirely.
        gaps, drift = cross_check_findings(cfg, records,
                                           getattr(args, "since", None))
        errors.extend(gaps)
        errors.extend(drift)
    if args.packet or args.receipt_id:
        if not (args.packet and args.receipt_id):
            raise ValidationError("--packet and --receipt-id go together")
        packet = json.loads(Path(args.packet).read_text(encoding="utf-8"))
        receipt = next((r for r in records
                        if r.get("receipt_id") == args.receipt_id), None)
        if receipt is None:
            errors.append(f"receipt not found: {args.receipt_id}")
        else:
            errors.extend(verify_packet_binding(packet, receipt))
    if errors:
        print("VERIFY FAIL:", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        return 2
    # The PASS line names which checks actually ran. A pass that does not say
    # what it checked is the same reassurance problem one level up: "chain
    # intact" was literally true on a forged ledger.
    scope = "cross-checked" if cross_checked else "cross-check skipped"
    print(f"VERIFY PASS: {len(records)} receipt(s), "
          f"{len(candidate_records)} candidate(s), chain intact, {scope}")
    return 0


def cmd_reanchor(cfg: Config, args: argparse.Namespace) -> int:
    """Re-cover a legitimate unanchored tail (crash between append and anchor).

    ONE repairable state: an anchor that EXISTS and under-counts. Everything
    else is refused.

    The first version of this claimed it "can never launder tampering" and was
    wrong — Codex review round 3 falsified that citation with an executed repro.
    It filtered every "tip anchor" error out of the chain check, including the
    missing-anchor error, so deleting the anchor AND truncating the ledger, then
    running reanchor, wrote a fresh anchor over the surviving prefix and made
    the deletion permanent. Without the old anchor there is no baseline, so this
    command cannot tell a legitimate tail from a truncation and must not guess.
    `verify --cross-check` reads the findings ledgers — a source this writer does
    not own — and is the way to establish what SHOULD be there.
    """
    with ledger_lock(cfg):
        records = read_ledger(ledger_path(cfg))
        tip = read_tip(tip_path(cfg))
        if tip is None and records:
            raise ValidationError(
                f"refusing to reanchor {len(records)} receipt(s) with NO existing "
                "tip anchor: without the old anchor there is no baseline, so "
                "this cannot prove the retained chain is complete rather than "
                "truncated. Establish the truth first with "
                "`kipi judgment verify --cross-check`, which reads the findings "
                "ledgers independently.")
        if tip is not None and len(records) < tip["count"]:
            raise ValidationError(
                f"refusing to reanchor a TRUNCATED ledger: {len(records)} "
                f"present, {tip['count']} anchored. Restore the missing "
                "receipts first; reanchor is not a truncation eraser.")
        chain_errors = [e for e in verify_ledger(records, None)
                        if "tip anchor" not in e]
        if chain_errors:
            print("refusing to reanchor: the chain itself does not verify",
                  file=sys.stderr)
            for error in chain_errors:
                print(f"  - {error}", file=sys.stderr)
            return 2
        write_tip(tip_path(cfg), records)
    print(json.dumps({"reanchored": len(records),
                      "path": str(tip_path(cfg))}, indent=2))
    return 0


def cmd_evaluate(cfg: Config, args: argparse.Namespace) -> int:
    records = read_ledger(ledger_path(cfg))
    errors = verify_ledger(records, read_tip(tip_path(cfg)))
    if errors:
        print("EVALUATE REFUSED: ledger fails verification:", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        return 2
    # Counted here, not inside evaluate(): the disagreement lives in the
    # findings files, which evaluate() cannot see (it takes records only, and
    # the ledger is deliberately the single input to scoring). No floor is
    # needed -- a disagreement requires a receipt to disagree WITH, so legacy
    # pre-compiler findings cannot produce one.
    _, drift = cross_check_findings(cfg, records)
    print(json.dumps(evaluate(records, len(drift)), indent=2, sort_keys=True))
    return 0


def cmd_sample_check(cfg: Config, args: argparse.Namespace) -> int:
    basis = args.basis.strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", basis):
        raise ValidationError("--basis must be a 64-char sha256 hex digest")
    print(json.dumps({
        "basis_sha256": basis,
        "sampled": sample_decision(basis),
        "rule": SAMPLE_RULE,
        "salt": SAMPLE_SALT,
        "threshold": SAMPLE_THRESHOLD,
        "modulus": SAMPLE_MODULUS,
    }, indent=2))
    return 0


def cmd_policy_candidates(cfg: Config, args: argparse.Namespace) -> int:
    records = read_ledger(ledger_path(cfg))
    errors = verify_ledger(records, read_tip(tip_path(cfg)))
    if errors:
        print("POLICY-CANDIDATES REFUSED: ledger fails verification",
              file=sys.stderr)
        return 2
    candidates = detect_policy_candidates(records, args.min_cases)
    fresh = append_candidates(candidates_path(cfg), candidates) \
        if candidates else []
    print(json.dumps({
        "detected": len(candidates),
        "appended": len(fresh),
        "path": str(candidates_path(cfg)),
        "note": "candidates are proposals; promotion requires the "
                "human-reviewed prd-os path and runs before the LLM judge",
    }, indent=2))
    return 0


# ---------------------------------------------------------------------------
# Judge runner: the PRODUCER (ASK-363, sp-320d30e3)
# ---------------------------------------------------------------------------
#
# This half of the compiler shipped with a consumer and no producer.
# `_load_judge_run` and the `--judge-run` flag existed, `evaluate` counted a
# calibration case only when a receipt carried BOTH `judge` and `human`, and
# NOTHING in production ever wrote a judge run: `/prd-triage` never passed the
# flag. So every triage wrote a human-only receipt, `judged` stayed empty
# forever, and all four release gates were unreachable by construction. ~90
# tests passed on that path because each of them hand-built the judge run --
# the recurring "a gate's input needs a production producer, not just a test"
# class. This is the missing write site.

JUDGE_MODEL_DEFAULT = "claude-opus-5"

# The prompt is CONTENT, and its hash is a required receipt field, so tuning it
# after seeing disagreements shows up in the ledger as a discontinuity instead
# of silently redefining the experiment. Cases either side of a prompt change
# are different experiments and must not be pooled.
JUDGE_PROMPT = """\
You are adjudicating one code-review finding for a PRD triage system.

You are given a frozen context packet as JSON. Decide, from that packet ALONE,
how the finding should be dispositioned. You have no tools and cannot open
files; if the packet does not contain what you need, say so in missing_context
and use the needs-human disposition rather than guessing.

Reply with ONE JSON object and nothing else. Exactly these fields:

  technical_validity    one of: valid, invalid, uncertain
  technical_reason      one sentence, plain text
  workflow_disposition  one of: fix-now, already-remediated, duplicate,
                        scope-removed, out-of-scope, defer, invalid, needs-human
  workflow_reason_code  one of: valid-fix-now, already-remediated, duplicate,
                        owned-by-other-prd, scope-removed, out-of-scope,
                        superseded, defer-dependency, defer-ordering,
                        invalid-finding, insufficient-context, needs-human
  evidence_refs         list of "kind:value" refs (finding:, issue:, prd:,
                        receipt:, judgment:, commit:, test:, scope:,
                        spillover:). Use [] if you cannot cite a real one.
  missing_context       list of strings naming what the packet lacked
  confidence            number in [0,1]

Do not invent an evidence ref. Refs are resolved by the `resolve_evidence_refs`
function, which OPENS each one rather than pattern-matching it, and
`evidence_gate_errors` converts an unsupported disposition to needs-human. A
fabricated citation therefore cannot pass; it only costs you the case. An empty
list is the honest answer when you cannot cite something real.
"""
# The paragraph above is not prompt-only enforcement: the executable blockers
# it names are `resolve_evidence_refs` (opens every ref, exit 2 on a miss),
# `evidence_gate_errors` (downgrades unsupported dispositions), and
# `validate_judge_output`, which `run_judge` calls on every attempt before a
# run file is written. The prompt merely tells the judge what the code will do.


def _prompt_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


JUDGE_PROMPT_SHA256 = _prompt_hash(JUDGE_PROMPT)

JUDGE_MAX_ATTEMPTS = 3


def _judge_argv(model: str) -> list[str]:
    """The real invocation: `claude -p`, no tools.

    TOOLS OFF is a dataset requirement, not a hardening nicety. The packet's
    `duplicates[].source` is a filesystem path to a findings file and
    `prior_receipts` lists receipt ids; a judge that can open files reads prior
    HUMAN dispositions straight out of both, and the calibration set stops
    measuring prediction and starts measuring leakage.

    `claude -p` is the established LLM client in this fleet (no API key, rides
    the founder's subscription). The model is pinned and recorded on the run:
    unpinned headless jobs here silently rode a cheaper model and burned 3% of
    a weekly budget in an hour, and an unrecorded model change would confound a
    kappa shift with a capability shift.
    """
    # `--tools ""` is the AVAILABILITY control; `claude --help` states: "Use
    # "" to disable all tools". The first version used `--allowedTools ""`,
    # which is a permission ALLOWLIST and does not remove availability -- the
    # judge kept its tools and the paired test asserted the wrong flag, so the
    # test encoded the bug instead of catching it (Codex, PR #103 round 1).
    #
    # ASK-6022: `--tools ""` does NOT stop MCP. claude.ai connectors arrive from
    # the login and were sent in full on every judge run: first request 763,955
    # tokens measured 2026-11-30 (583k mean over 64 transcripts in the chief
    # worktrees/learned-to-fleet project dir; this judge is what runs there).
    # The judge calls no MCP tool and no skill, so strict MCP with an empty
    # config and no slash commands cut the same call to 40,942.
    #
    # Round 2 (PR #954 review): `--setting-sources ""` loads no user, project
    # or local settings. Without it the project's UserPromptSubmit hooks fire
    # on `claude -p` and put 10,108 chars of out-of-packet context into a
    # prompt this module promises is a closed world. `--no-session-persistence`
    # stops each run leaving a transcript (64 runs = 225 MB, never read back).
    return ["claude", "-p", "--model", model, "--tools", "",
            "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
            "--disable-slash-commands", "--setting-sources", "",
            "--no-session-persistence"]


# --- The judge's view of the world: ONE constructor -------------------------
#
# WHY ONE FUNCTION. Blindness and citation integrity were previously enforced
# at four independent seams and three of them failed, each caught a round
# later: `--allowedTools ""` is a permission ALLOWLIST and does not remove
# availability (round 1); the prompt still carried `duplicates[].source`
# (round 2); the summary printed the prediction next to a note asking the
# reader not to look at it (round 2); and a syntactically valid ref that merely
# EXISTED counted as relevant evidence (round 3). A property enforced at N
# sites is not a chokepoint, and a clean review round would not have proved
# sufficiency -- it would only mean the reviewer had not yet found the next
# insufficient guard. This applies fable-discipline's single-writer rule to an
# invariant instead of a data path.
#
# ALLOWLIST, never a blacklist-pop. The old builder deep-copied the whole
# packet and popped one known pointer, so anything a future assembler starts
# copying is visible by default -- and a findings ledger record DOES carry
# `disposition` and `rationale`. Executed reproducer (test_zz_repro R1, red at
# 85d4a46): splicing `rationale` into `packet["finding"]` put the string
# verbatim into the prompt.
JUDGE_VIEW_SPEC: dict[str, tuple[str, ...] | None] = {
    # None = a scalar or a list of scalars, shown as-is (carries no label).
    "packet_schema_version": None,
    "assembled_at": None,
    "packet_sha256": None,
    "finding": ("prd_id", "finding_id", "severity", "body", "body_sha256"),
    "review": ("source", "review_run_id"),
    "repo_state": ("branch", "commit_sha", "dirty"),
    "prd_state": ("path", "sha256", "status", "revision"),
    "issue_state": ("issue_id", "manifest_sha256", "issue_order"),
    "scope": ("source", "sha256"),
    # `source` is dropped from BOTH row types. Each is a filesystem path into a
    # ledger (`<findings>.jsonl`, `<receipts>.jsonl:<line>`) that carries OTHER
    # findings' human dispositions -- useful only to a reader that can open it,
    # which the judge must not be able to do. The citable set below is how the
    # judge refers to one of these rows without ever holding a path.
    "duplicates": ("prd_id", "finding_id", "similarity"),
    "remediation": ("issue_id", "finding_id", "closed_at", "commit_sha"),
    "related_prds": None,
    "prior_receipts": None,
    "missing_context": None,
}


# --- Citation PROVENANCE: the class, enumerated ----------------------------
#
# Rounds 3-9 each killed ONE insufficient guard belonging to one class, and
# each time the class moved one field over instead of dying. The class:
#
#   A reason code that asserts a relationship to a SPECIFIC OTHER ENTITY must
#   cite a ref whose source VARIES WITH THE FINDING. An AMBIENT source -- one
#   whose value is identical for every finding in the run -- can never prove
#   such a relationship, because it is present whether or not the relationship
#   holds.
#
# `commit:<HEAD>` was this bug for `already-remediated` (round 3; killed by
# taking commits only from remediation rows). `issue:<active issue>` was the
# SAME bug for `duplicate`: 83e3877 added it to the citable set below and
# deleted the comment that had documented the hole, and rounds 7-9 reviewed
# narrower things over the top of it (Codex round 9, executed repro: a packet
# with `duplicates == []` cited the active issue and scored as a supported
# duplicate, converted=False, exact_agreement=1.0).
#
# "Does the field always exist?" is the WRONG rule and would condemn `scope:`.
# `scope-removed` / `out-of-scope` are DOCUMENTARY: the claim is "this falls
# outside that documented scope", not "this is the same thing as that specific
# entity". An always-present scope section is correct evidence for a
# documentary claim. The axis is relational-vs-documentary, not always-exists.
#
# The two refusals already documented below (`spillover:`, `test:`) fall out of
# this table rather than being special cases, which is the check on the
# classification: a rule derived to catch `issue:` reproduces the two holes
# that were already closed by hand.
RELATIONAL_REASON_CODES = frozenset((
    "duplicate",            # which duplicate?
    "already-remediated",   # which remediation?
    "owned-by-other-prd",   # which PRD, which issue?
    "superseded",           # which judgment?
))
DOCUMENTARY_REASON_CODES = frozenset((
    "scope-removed", "out-of-scope",
))
# Every source that feeds `_citable_refs`, traced to the assembler that fills
# it. "finding-dependent" = the assembler takes finding_id (or derives from
# something that did). "ambient" = same value for every finding in the run.
# "absent" = the packet carries no source for it at all.
CITABLE_REF_PROVENANCE = {
    "finding:": "finding-dependent",    # duplicates[] rows, per finding_id
    "judgment:": "finding-dependent",   # ledger filtered by finding_id
    "prd:": "finding-dependent",        # derived from duplicates[]
    "receipt:": "finding-dependent",    # remediation rows, per finding_id
    "commit:": "finding-dependent",     # remediation rows, per finding_id
    "scope:": "ambient",                # _assemble_scope, per PRD
    "issue:": "ambient",                # cfg.active_issue_state_path
    "spillover:": "absent",             # no spillover block in the packet
    "test:": "absent",                  # nothing enumerates test paths
}


def _relational_prefixes() -> frozenset[str]:
    out: set[str] = set()
    for code in RELATIONAL_REASON_CODES:
        for group in EVIDENCE_REQUIREMENTS.get(code, ()):
            out.update(group)
    return frozenset(out)


# A prefix that can satisfy a RELATIONAL requirement must never be emitted from
# a non-finding-dependent source. Derived, so a source added later with ambient
# provenance is caught the day it is added instead of in round N+1.
FORBIDDEN_CITABLE_PREFIXES = _relational_prefixes() & frozenset(
    p for p, kind in CITABLE_REF_PROVENANCE.items()
    if kind != "finding-dependent")
if set(EVIDENCE_REF_RE.pattern.split("(")[1].split(")")[0].split("|")) != {
        p.rstrip(":") for p in CITABLE_REF_PROVENANCE}:
    raise RuntimeError(  # pragma: no cover - import-time invariant
        "CITABLE_REF_PROVENANCE does not classify every prefix in the evidence "
        "ref grammar; an unclassified prefix is an unchecked citation route")


def _citable_refs(view: dict) -> frozenset[str]:
    """The closed set of refs derivable from the view the judge was shown.

    Relevance stops being a rule somebody has to enforce and becomes
    structural: you can only cite what you were shown. Every accepted prefix in
    EVIDENCE_REQUIREMENTS is accounted for here, and the two with no source in
    the packet -- `spillover:` (no spillover block exists) and `test:` (nothing
    enumerates test paths) -- are therefore refused BY CONSTRUCTION rather than
    by a special case. Both refusals are principled, not defaults: the judge
    cannot see either kind, so it cannot honestly cite either.

    `issue:` joins them, for the same structural reason rather than as a third
    special case: its only source is the GLOBALLY ACTIVE issue, which is
    ambient, and `duplicate` is relational (see CITABLE_REF_PROVENANCE). Two
    consequences, both loud and both intended:

    - `duplicate` keeps ONE honest route on the judge path, `finding:`, taken
      from a real `duplicates[]` candidate. `already-remediated` still keeps
      two (`receipt:`, `commit:`), both from remediation rows.
    - `owned-by-other-prd` becomes UNSATISFIABLE on the judge path: it requires
      an `issue:` group that now has no finding-dependent source, so it always
      converts to needs-human. That is the gate working. The packet contains no
      honest way for a blind judge to name WHICH issue owns a finding, and
      inventing one (e.g. reusing a remediation row's issue_id) would rebuild
      exactly the hole this table closes. The HUMAN path is untouched --
      `evidence_gate_errors` is called with citable=None there, because a human
      has tools.
    """
    refs: set[str] = set()
    for row in view["duplicates"]:
        if row.get("prd_id") and row.get("finding_id"):
            refs.add(f"finding:{row['prd_id']}/{row['finding_id']}")
    for receipt_id in view["prior_receipts"]:
        if receipt_id:
            refs.add(f"judgment:{receipt_id}")
    for prd_id in view["related_prds"]:
        if prd_id:
            refs.add(f"prd:{prd_id}")
    # NO `issue:` HERE. `issue_state.issue_id` is the globally active issue and
    # is AMBIENT: it is present for every finding in the run, so it cannot
    # evidence a relationship to a specific other entity. Emitting it let a
    # packet with `duplicates == []` cite it and score as a supported duplicate
    # (Codex round 9). This is the same shape as the `commit:<HEAD>` refusal
    # below, which is why the guard after the loop enforces the CLASS instead
    # of this one field.
    for row in view["remediation"]:
        if row.get("issue_id"):
            refs.add(f"receipt:{row['issue_id']}")
        # ONLY a remediation row's commit. `repo_state.commit_sha` is the
        # CURRENT commit and is deliberately NOT a source here: it always
        # exists, so an existence check accepted `commit:<HEAD>` as proof that
        # the finding was already remediated -- a judge citing HEAD as its own
        # remediation (test_zz_repro R2/R4, red at 85d4a46).
        if row.get("commit_sha"):
            refs.add(f"commit:{row['commit_sha']}")
    if view["scope"].get("source") and view["scope"]["source"] != "unknown":
        refs.add(f"scope:{view['scope']['source']}")
    # The CLASS guard, not a check on any one field: nothing that could satisfy
    # a relational requirement may reach the citable set from an ambient
    # source. A future assembler that starts emitting one trips this here,
    # rather than being found by a reviewer N rounds later.
    leaked = sorted(r for r in refs
                    if any(r.startswith(p) for p in FORBIDDEN_CITABLE_PREFIXES))
    if leaked:
        raise ValidationError(
            "citable set admits ambient refs for a relational reason code: "
            f"{leaked}")
    return frozenset(refs)


# --- The READABLE half of the view: derived, never stored (ASK-1886) --------
#
# THE MEASUREMENT. All 128 receipts in `.prd-os/judgments.jsonl`, scored
# 2026-09-19: the recorded claude-opus-5 judge answered `needs-human` on 31 of
# its 40 cases, Jev on 126 of 128, and an always-accept baseline beat both arms
# on kappa (0.0 vs 0.119 against a gate wanting 0.80). Both judges named the
# same gap in their own `missing_context` -- "issue body and acceptance
# criteria", "PRD text at revision", "scope". Two unrelated models abstaining on
# one input is evidence about the input, not about the models: the view carried
# `prd_state.sha256`, `scope.sha256` and `issue_state.manifest_sha256` and no
# readable text at all. A hash is not context; it is a promise that context
# existed.
#
# WHY DERIVED AND NOT A PACKET FIELD. `_require_keys` is exact-set in BOTH
# directions and `_validate_state_groups` is shared by packets and receipts, so
# adding `scope.text` to the packet makes every one of the 128 stored receipts
# fail `validate_receipt` with `missing fields ['text']`. That is the hash chain
# and `verify`. `judge_view` is hashed into nothing (see its docstring), so the
# text is re-read HERE from the pointers the packet already froze, and refused
# when it does not match the frozen hash. Packet shape, receipt shape and the
# chain are untouched.
#
# Its OWN allowlist, for the same reason JUDGE_VIEW_SPEC has one: this text
# never passed through that allowlist, so a blacklist-pop here would make
# anything a future PRD author writes into a manifest entry visible by default
# -- and a findings-derived manifest entry can carry `disposition`/`rationale`.
JUDGE_DERIVED_SPEC: dict[str, tuple[str, ...] | None] = {
    "scope_text": None,
    # The manifest entry for THIS finding. Finding-dependent: entries carry
    # `finding_id`, so the relevant issue is derivable rather than ambient.
    # `bypass_exempt` is deliberately NOT here -- it is a human's rationale for
    # waiving a gate, which is the class of field this view exists to withhold.
    "relevant_issue": ("id", "finding_id", "title", "allowed_files",
                       "required_checks", "acceptance"),
    "text_revision": None,
    # Never a silent omission. A judge that cannot see the scope must be able to
    # say so in missing_context, which is the disposition it is asked to take.
    "unavailable": None,
}

# Jev's docs say accuracy falls as state grows with unrelated detail, and the
# same is true of the recorded judge's abstention rate, so the readable half is
# capped rather than unbounded. Truncation is announced in the text itself.
DERIVED_TEXT_MAX_CHARS = 4000
_TRUNCATION_SUFFIX = "\n[truncated]"


def _bounded(text: str) -> str:
    if len(text) <= DERIVED_TEXT_MAX_CHARS:
        return text
    return text[:DERIVED_TEXT_MAX_CHARS - len(_TRUNCATION_SUFFIX)] \
        + _TRUNCATION_SUFFIX


def _prd_text_at_revision(cfg: Config, packet: dict) -> str | None:
    """The PRD as the packet froze it.

    Reads `git show <revision>:<path>` so the judge sees the revision the
    receipt will name, not whatever the working tree holds now. Falls back to
    the working tree when the revision is `unknown` (52 of 128 receipts), which
    is why every caller below still hash-checks what it gets back.
    """
    prd_state = packet.get("prd_state") or {}
    rel = prd_state.get("path")
    if not rel:
        return None
    revision = prd_state.get("revision")
    if revision and revision != "unknown":
        shown = _git(cfg.repo_root, "show", f"{revision}:{rel}")
        if shown is not None:
            return shown
    path = cfg.repo_root / rel
    return path.read_text(encoding="utf-8") if path.is_file() else None


def _resolve_judge_text(cfg: Config, packet: dict) -> dict:
    """The readable half, re-read and hash-checked against the frozen packet."""
    derived = {"scope_text": None, "relevant_issue": None,
               "text_revision": (packet.get("prd_state") or {}).get("revision"),
               "unavailable": []}
    text = _prd_text_at_revision(cfg, packet)
    if text is None:
        derived["unavailable"] = ["scope: PRD spec not readable",
                                  "relevant_issue: PRD spec not readable"]
        return derived

    frozen_scope = (packet.get("scope") or {}).get("sha256")
    found = _scope_sections(text)
    if not found:
        derived["unavailable"].append("scope: no scope section in the PRD")
    elif frozen_scope in (None, "unknown"):
        derived["unavailable"].append("scope: the packet froze no scope hash")
    elif _sha256_text(found[1]) != frozen_scope:
        # A receipt freezes decision-time state, so text from a MOVED file is
        # not that state. Showing it would make the judge reason about one
        # revision while the receipt names another -- the same lie
        # `_check_packet_freshness` refuses on the capture path.
        derived["unavailable"].append(
            "scope: text does not match the frozen scope.sha256")
    else:
        derived["scope_text"] = _bounded(found[1])

    raw = _issues_manifest_raw(text)
    frozen_manifest = (packet.get("issue_state") or {}).get("manifest_sha256")
    finding_id = (packet.get("finding") or {}).get("finding_id")
    if raw is None:
        derived["unavailable"].append("relevant_issue: no Issues manifest")
    elif frozen_manifest in (None, "unknown"):
        derived["unavailable"].append(
            "relevant_issue: the packet froze no manifest hash")
    elif _sha256_text(raw) != frozen_manifest:
        derived["unavailable"].append(
            "relevant_issue: manifest does not match the frozen "
            "issue_state.manifest_sha256")
    else:
        try:
            entries = json.loads(raw)
        except ValueError:
            entries = []
        entry = next((e for e in entries if isinstance(e, dict)
                      and e.get("finding_id") == finding_id), None)
        if entry is None:
            derived["unavailable"].append(
                "relevant_issue: no manifest entry names this finding")
        else:
            derived["relevant_issue"] = entry
    return derived


def _apply_spec(spec: dict, source: dict) -> dict:
    """Allowlist one block-per-key mapping. Shared by both specs so the view
    has ONE filter, not two that can drift."""
    out: dict = {}
    for key, allowed in spec.items():
        value = source.get(key)
        if allowed is None:
            out[key] = copy.deepcopy(value)
        elif isinstance(value, list):
            out[key] = [{k: row[k] for k in allowed if k in row}
                        for row in value if isinstance(row, dict)]
        elif isinstance(value, dict):
            out[key] = {k: value[k] for k in allowed if k in value}
        else:
            out[key] = copy.deepcopy(value)
    return out


def judge_view(packet: dict,
               cfg: Config | None = None) -> tuple[dict, frozenset[str]]:
    """Construct the judge's ENTIRE view of the world, and the closed set of
    refs derivable from it. The single writer of both properties.

    Returns (view, citable). The view is what gets rendered into the prompt;
    `citable` is the only set of refs a decision built on that view may cite.
    Neither is hashed into anything, so this does not touch `packet_sha256` and
    the `input_sha256` binding is unaffected.

    `cfg` is what makes the READABLE half possible: without it the derived
    block is present and empty rather than silently read from the working tree,
    so a caller that has no repo handle cannot accidentally show the judge a
    different revision than the packet froze.
    """
    view = _apply_spec(JUDGE_VIEW_SPEC, packet)
    derived = _resolve_judge_text(cfg, packet) if cfg is not None else {
        "scope_text": None, "relevant_issue": None, "text_revision": None,
        "unavailable": ["derived text not resolved: no repo handle"]}
    view["derived_text"] = _apply_spec(JUDGE_DERIVED_SPEC, derived)
    return view, _citable_refs(view)


def _judge_prompt_text(packet: dict, cfg: Config | None = None) -> str:
    """Prompt = instructions + the JUDGE VIEW as text (never the raw packet)."""
    view, _ = judge_view(packet, cfg=cfg)
    return (JUDGE_PROMPT + "\nCONTEXT PACKET:\n"
            + json.dumps(view, indent=2, sort_keys=True))


def _extract_json_object(raw: str) -> dict:
    """Parse the model's reply. EXTRACTION only, never repair.

    A tolerant parser that patches missing fields would fabricate a prediction,
    and a fabricated prediction poisons the calibration set worse than a
    missing one. So this only strips fences and slices the outermost object;
    anything still malformed raises and burns a retry.
    """
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-z]*\n", "", text)
        text = re.sub(r"\n?```\s*$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ValidationError("judge reply contained no JSON object")
    return json.loads(text[start:end + 1])


def _subscription_env():
    """os.environ without ANTHROPIC_API_KEY, for the headless `claude` call.

    Subscription only, never the billed API (founder, 2026-09-28): claude
    prefers the key over the subscription login, so an inherited key turns the
    call into metered spend. Pinned by test-subscription-only.sh (ASK-2176).
    """
    return {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}


_FAILOVER_REL = "q-system/.q-system/scripts/claude_failover.py"


class _BareSpawn:
    """claude_failover.run's signature over plain subprocess.run, for a tree without it."""

    @staticmethod
    def run(argv, *, caller=None, **kw):
        kw.pop("env", None)  # subscription only, whatever the caller handed in
        return subprocess.run(argv, env=_subscription_env(), **kw)


def _judge_failover(cfg: Config | None):
    """The judge's spawn module: the kipi login failover when this tree carries it.
    Returned as a module and called as `claude_failover.run(...)`, the name the
    subscription-only guard and the login census both read.

    why (ASK-6053, RULE-2026-11-30-S): the judge rides a subscription login, and a weekly
    limit on one login failed all JUDGE_MAX_ATTEMPTS while the other login had usage
    left. The failover lives in q-system, which this plugin cannot import by name, so it
    is loaded by path, the way prd_runner loads spillover-linear-check.py. A repo with no
    q-system has no second login wiring to use: that run is the bare spawn and says so.
    """
    import importlib.util
    roots = [Path(cfg.repo_root)] if cfg is not None else []
    if os.environ.get("CLAUDE_PROJECT_DIR"):
        roots.append(Path(os.environ["CLAUDE_PROJECT_DIR"]))
    roots.append(Path(__file__).resolve().parents[3])
    for root in roots:
        path = root / _FAILOVER_REL
        if path.is_file():
            spec = importlib.util.spec_from_file_location("claude_failover", path)
            claude_failover = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(claude_failover)
            return claude_failover
    sys.stderr.write("judgment_compiler: no %s in this tree -- no login failover\n"
                     % _FAILOVER_REL)
    return _BareSpawn


def run_judge(packet: dict, *, model: str, cfg: Config | None = None) -> dict:
    """Run the judge; the `validate_judge_output` validator and its pytest
    cases are the executable blockers on everything this docstring claims.

    CITATIONS still need no Config: they are checked by MEMBERSHIP in the set
    `judge_view` derives from the packet, so the packet remains the whole
    citable world. `cfg` is passed only so the view can carry the READABLE half
    -- the scope text and this finding's issue entry, re-read at the revision
    the packet froze and refused on a hash mismatch (ASK-1886). Optional, and
    the judge simply sees the hashes-only view without it, which is the
    behaviour that measured 31 needs-human out of 40.

    Bounded at JUDGE_MAX_ATTEMPTS then fails LOUDLY (self-healing-retry
    contract). There is deliberately no fallback disposition: returning a
    default on exhaustion would write a decision the judge did not make.
    Enforced by `validate_judge_output` on every attempt plus the raise
    below; the paired tests are test_malformed_output_retries_then_fails_loudly
    and test_a_transient_malformed_reply_recovers_within_the_cap.
    """
    view, citable = judge_view(packet, cfg=cfg)
    prompt = (JUDGE_PROMPT + "\nCONTEXT PACKET:\n"
              + json.dumps(view, indent=2, sort_keys=True))
    override = os.environ.get("KIPI_JUDGE_CMD")
    argv = shlex.split(override) if override else _judge_argv(model)
    failures = []
    claude_failover = _judge_failover(cfg)
    for attempt in range(1, JUDGE_MAX_ATTEMPTS + 1):
        try:
            proc = claude_failover.run(argv, input=prompt, capture_output=True,
                                       text=True, timeout=300, env=_subscription_env(),
                                       caller="prd-os-judge")
        except (OSError, subprocess.TimeoutExpired) as exc:
            failures.append(f"attempt {attempt}: invocation failed: {exc}")
            continue
        if proc.returncode != 0:
            failures.append(
                f"attempt {attempt}: judge exited {proc.returncode}: "
                f"{(proc.stderr or '').strip()[:200]}")
            continue
        try:
            output = _extract_json_object(proc.stdout)
            validate_judge_output(output, "judge run")
        except (ValidationError, json.JSONDecodeError) as exc:
            failures.append(f"attempt {attempt}: {exc}")
            continue
        # ONE membership test, against the closed set derived from the SAME
        # view the judge was shown. This replaces two earlier layers that each
        # turned out to be insufficient on their own: prefix-matching alone let
        # an invented-but-well-formed ref through (round 1), and
        # prefix+existence let a real-but-irrelevant one through -- any real
        # issue in the repo "proved" a duplicate (round 3). Membership is
        # strictly stronger than both: a ref that is in the set necessarily
        # exists, because the view was assembled from real state.
        #
        # Non-citable refs are DROPPED rather than retried: a model that cannot
        # cite something it was shown will not do better on attempt 2, and the
        # honest outcome is an unsupported disposition. Dropping leaves
        # `evidence_gate_errors` to convert it to needs-human, which is the
        # gate WORKING and is already counted as `converted_to_needs_human`.
        # The negative self-test over all nine prefixes is what stops this
        # becoming "refuse everything", which would pass a membership test
        # trivially while scoring zero calibration cases.
        output["evidence_refs"] = [r for r in (output.get("evidence_refs") or [])
                                   if r in citable]
        return {
            "model": model,
            "prompt_sha256": JUDGE_PROMPT_SHA256,
            "input_sha256": packet["packet_sha256"],
            "output": output,
        }
    raise ValidationError(
        f"judge produced no valid output in {JUDGE_MAX_ATTEMPTS} attempts:\n  "
        + "\n  ".join(failures)
        + "\nRefusing to write a run. A fabricated prediction is worse than a "
          "missing one: it enters the calibration set as if a judge had made "
          "it.")


def cmd_judge(cfg: Config, args: argparse.Namespace) -> int:
    packet = assemble_packet(cfg, args.prd, args.finding)
    model = args.model or os.environ.get("KIPI_JUDGE_MODEL") \
        or JUDGE_MODEL_DEFAULT
    run = run_judge(packet, model=model, cfg=cfg)
    # Written only on success, and only after validation, so a failed judge
    # leaves no partial file for a later `--judge-run` to pick up.
    destination = Path(args.output)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(run, indent=2, sort_keys=True),
                           encoding="utf-8")
    # The PREDICTION IS DELIBERATELY ABSENT from this summary (Codex major, PR
    # #103 round 2). `/prd-triage` runs this command inside the founder's
    # interactive session, so anything printed here lands in the transcript
    # they read BEFORE setting a disposition. A founder who sees the prediction
    # and agrees inflates measured agreement, and the calibration set stops
    # measuring anything.
    #
    # The first version printed `workflow_disposition` alongside a `note`
    # saying not to show it. That is prose doing a job that belongs to code:
    # the value was already on screen by the time anyone read the warning. The
    # prediction lives in the run file, which `set-disposition --judge-run`
    # consumes without displaying. Paired test:
    # TestTheJudgeSummaryWithholdsThePrediction.
    print(json.dumps({
        "path": str(destination),
        "model": run["model"],
        "prompt_sha256": run["prompt_sha256"],
        "input_sha256": run["input_sha256"],
        "prediction": "withheld until the disposition is set",
    }, indent=2))
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--repo-root", help="override repo root discovery")
    sub = parser.add_subparsers(dest="cmd")

    p_assemble = sub.add_parser("assemble")
    p_assemble.add_argument("--prd", required=True)
    p_assemble.add_argument("--finding", required=True)
    p_assemble.add_argument("--output")
    p_assemble.set_defaults(func=cmd_assemble)

    p_capture = sub.add_parser("capture")
    p_capture.add_argument("--prd", required=True)
    p_capture.add_argument("--finding", required=True)
    p_capture.add_argument("--context", required=True)
    p_capture.add_argument("--disposition", required=True)
    p_capture.add_argument("--reason-code", dest="reason_code")
    p_capture.add_argument("--evidence", action="append", default=[])
    p_capture.add_argument("--rationale")
    p_capture.add_argument("--actor", default="founder")
    p_capture.add_argument("--judge-run", dest="judge_run")
    p_capture.add_argument("--supersedes")
    p_capture.set_defaults(func=cmd_capture)

    p_verify = sub.add_parser("verify")
    p_verify.add_argument("--packet")
    p_verify.add_argument("--receipt-id", dest="receipt_id")
    # --cross-check is now the DEFAULT and the flag is a no-op, kept so every
    # existing caller, doc line and runbook keeps working unchanged.
    p_verify.add_argument("--cross-check", action="store_true",
                          dest="cross_check",
                          help="no-op: the independent completeness check now "
                               "runs by default (kept for compatibility)")
    p_verify.add_argument("--no-cross-check", action="store_true",
                          dest="no_cross_check",
                          help="skip the independent completeness check; the "
                               "chain alone cannot catch a truncation whose "
                               "tip anchor was rewritten to match")
    p_verify.add_argument("--since", help="ISO timestamp floor for --cross-check")
    p_verify.set_defaults(func=cmd_verify)

    p_judge = sub.add_parser("judge")
    p_judge.add_argument("--prd", required=True)
    p_judge.add_argument("--finding", required=True)
    p_judge.add_argument("--output", required=True)
    p_judge.add_argument("--model", default=None,
                         help="override the pinned judge model (recorded on "
                              "the run so a change is visible in the ledger)")
    p_judge.set_defaults(func=cmd_judge)

    p_evaluate = sub.add_parser("evaluate")
    p_evaluate.set_defaults(func=cmd_evaluate)

    p_reanchor = sub.add_parser("reanchor")
    p_reanchor.set_defaults(func=cmd_reanchor)

    p_sample = sub.add_parser("sample-check")
    p_sample.add_argument("--basis", required=True)
    p_sample.set_defaults(func=cmd_sample_check)

    p_policy = sub.add_parser("policy-candidates")
    p_policy.add_argument("--min-cases", dest="min_cases", type=int, default=3)
    p_policy.set_defaults(func=cmd_policy_candidates)

    args = parser.parse_args(argv)
    if args.selftest:
        return selftest()
    if not getattr(args, "func", None):
        parser.error("choose a subcommand or --selftest")
    try:
        repo_root = Path(args.repo_root).resolve() if args.repo_root else None
        cfg = load_config(repo_root, strict=True)
    except ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2
    try:
        return args.func(cfg, args)
    except ValidationError as exc:
        print(f"{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
