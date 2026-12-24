#!/usr/bin/env python3
"""Gate the ONE .jsonl file allowed past blocked-paths, on content not on trust.

`.prd-os/receipts.jsonl` is the closure-evidence ledger. It is tracked (the
test that audits it cannot otherwise exist in a fresh clone) and it carries a
by-path exception in lefthook.yml's blocked-paths, which is otherwise a blanket
`*.jsonl` refusal covering session transcripts and secrets.

That exception is PERMANENT. The justification for it was a human reading the
file once on 2026-07-26 and finding only structural ids and timestamps. A
one-time read defending a permanent path is precisely the prompt-only
enforcement `q-system/CLAUDE.md` rule 3 forbids: a claim with no checker is not
enforcement. Adversarial review 2026-07-26 made the point concretely -- the repo
is PUBLIC, gitleaks only catches credential-SHAPED strings, and
validate-separation's containment sweep is rooted at `q-system/` so it never
looks at `.prd-os/` at all. A client-identifying issue slug would sail through
every existing gate.

So this is the checker. Closed allowlist: unknown keys, free text, paths,
emails, and anything with whitespace are refused. The producer
(`issue_runner.py::_append_receipt`) serializes a fixed 8-key dict, so a
conforming ledger stays conforming and a drifting one is caught at commit time.

WHAT THIS DOES NOT DO, stated plainly so nobody trusts it further than it goes:
it bounds the SHAPE, not the semantics. Free text, paths, emails, whitespace,
over-long values and unknown keys are refused. A client's name written as a
plain hyphenated slug (`chris-pi-onboarding`) is structurally indistinguishable
from any other issue id and WILL pass. Reducing the surface to "slugs the
founder chose" is the honest description of the protection; it is not a
semantic leak detector, and naming issues after clients remains a judgment call
the founder makes when creating them. The one non-slug form, a `prd_id` of
`linear:ASK-1808`, adds no surface: a Linear identifier is a team key and a
number, never a name.

Exit 0 clean, exit 1 on any violation (lefthook pre-commit contract).
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys

LEDGER = ".prd-os/receipts.jsonl"
# ASK-3829: since the fragment switch every close writes ONE new file here instead of a line in
# LEDGER (GitHub ignores merge=union, so parallel closes conflicted on LEDGER). Same public repo,
# same content rule, plus: the exact name ledger_fragments.append_line gives a receipt, a name
# hash that matches the bytes, exactly one record, and write-once. lefthook's blocked-paths lets
# exactly this name pattern through, so this is the checker for that exception too.
FRAGMENT_PREFIX = ".prd-os/receipts.d/"
FRAGMENT_NAME_RE = re.compile(
    r"^\.prd-os/receipts\.d/\d{8}T\d{12}Z-receipt-(?P<sha>[0-9a-f]{16})\.jsonl$")

# Every key the producer emits. Anything else is drift and must be reviewed
# before it reaches a public repo.
ALLOWED_KEYS = {
    "prd_id",
    "finding_id",
    "issue_id",
    "closed_at",
    "commit_sha",
    "findings_triaged_at",
    "reviewed_at",
    "verified_at",
    # ASK-988 round 3 (codex): a close row for an issue that later REOPENED
    # kept downstream closure metrics counting unfinished work. A reopen is
    # recorded with its own timestamped row; same shape contract as closed_at,
    # no free text.
    "reopened_at",
    "receipts",
    # ASK-1968: what KIND of problem the closed finding was. Allowed only with a
    # value from FINDING_CLASSES below, never free text.
    "finding_class",
    # ASK-7719: where the issue's repeats ran (ticket_passes.prove, issue_runner's `proof`), on a
    # close row or on a later row of its own. check_repeats holds every field to its own shape.
    "repeats",
    "repeats_at",
    # ASK-7020: prd_runner writes this nested object on a runtime-control close (ASK-3827,
    # 2026-11-06). Main held one from 2026-11-09 while this list lacked it, so merging
    # origin/main into any older branch was refused (PR #345). check_runtime_receipt
    # holds every field to its own shape; it never takes the slug-only rule, because
    # the command has spaces.
    "runtime_receipt",
    # ASK-3829: the sealed commit a reopened issue came back from (a sha), and the run
    # step's proof. check_ran_evidence holds every field of the second to its own shape.
    "reopened_from",
    "ran_evidence",
    # ASK-4947: a close before the merge, with a run step that can only run after it. One word.
    "after_the_merge",
}
# issue_runner._public_ran's keys. The output's own path and the checkout's absolute path stay
# in the state file: both name a home folder. Restated, not imported, as above.
RAN_EVIDENCE_KEYS = {"command", "exit_code", "output_sha256", "checkout", "checkout_head", "pr",
                     "merge_commit", "ran_at"}
FULL_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
# runtime_receipt.load_receipt's return dict. Restated, not imported, as above.
RUNTIME_RECEIPT_KEYS = {"path", "sha256", "command", "ran_at", "exit_code", "claim_terms"}
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
REPEATS_KEYS = {"github": {"where", "run_id", "commit", "tree", "n", "counts"},
                "mac": {"where", "n", "seconds", "why"}}
REPEATS_WHY = {"short", "here", "mac-only", "no-answer"}
# Same list as findings_writer.py FINDING_CLASSES. Restated, not imported: this
# gate runs at commit time and must not crash when a plugin is absent.
# test_receipt_finding_class.py fails when the two drift.
FINDING_CLASSES = {
    "correctness",
    "security",
    "wiring",
    "test-gap",
    "data-integrity",
    "docs",
    "other",
}
NESTED_RECEIPT_KEYS = {"findings_triaged", "reviewed", "verified"}

SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
# The one other prd_id the producer writes: `prd_split.py --from-linear ASK-n` marks the spec
# `prd=linear:ASK-n` and close copies it here. Refused as "not a plain slug" until ASK-1814,
# so every Linear-split issue closed locally and could not commit its receipt (ASK-1808 was
# the first to try). prd_id only, anchored, a Linear key and a number and nothing else.
# The key is bounded exactly as the producer bounds it (prd_split.py LINEAR_ISSUE_ID_RE,
# 1 to 10 characters): unbounded, `linear:ACMECORPPRICINGDEAL-1` passed (review of 0801a08f).
LINEAR_PRD_RE = re.compile(r"^linear:[A-Z][A-Z0-9]{0,9}-[0-9]+$")
ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})$")
SHA_RE = re.compile(r"^[0-9a-f]{7,40}$")
MAX_VALUE_LEN = 120

# ASK-6961: gate fragments are tracked too, so the PR carries a worktree's gate and
# main sees it only at merge (writing main's registry at close turned the nightly
# RED before merge, PR #1125 review). A gate row holds a SHELL COMMAND, so the
# slug-only rule cannot apply to it. The command is held instead to: no absolute
# or home path and no address, which is how a checkout path or a person leaks.
# Client names in it are client-name-guard.py's job (it scans staged lines).
GATE_PREFIX = ".prd-os/gates.d/"
GATE_NAME_RE = re.compile(
    r"^\.prd-os/gates\.d/\d{8}T\d{12}Z-gate-(?P<sha>[0-9a-f]{16})\.jsonl$")
# prd_runner.gate_register's row. Restated, not imported, for the same reason as
# FINDING_CLASSES: this runs at commit time without the plugin on sys.path.
GATE_REQUIRED_KEYS = {"gate_id", "prd_id", "issue_id", "command", "registered_at"}
# `protects` is the owning issue spec's title (prd_runner._gate_protects, ASK-1969),
# written on every close that has a spec. The specs themselves are committed under
# .prd-os/issues, so the title adds no new surface. It gets the shape rules only
# (string, one line, bounded): the path and @ rules refused 15 of 516 real titles
# (`/design-chain`, `@cos`), each a close whose gate could not commit, to guard text
# the spec already published. Round 1 of PR #1131: this key was missing and every
# real gate was refused.
GATE_ALLOWED_KEYS = GATE_REQUIRED_KEYS | {"lifecycle", "protects"}
GATE_TEXT_KEYS = ("command", "protects")
GATE_LEAK_KEYS = ("command",)
GATE_LIFECYCLES = {"regression", "historical-receipt", "retired"}
GATE_MAX_COMMAND_LEN = 4000  # chief has real 750-char pytest node lists; a bound, not a leak rule
# A token that starts at / or ~ is an absolute or home path. Repo-relative paths
# (plugins/x.py) are how a gate names the code it runs, and they are fine.
ABS_PATH_RE = re.compile(r"(^|[\s='\"(:])[/~]")


def staged_ledger_lines() -> list[str] | None:
    """The staged content of the ledger, or None when it is not in this commit."""
    names = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMRT"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.split()
    if LEDGER not in names:
        return None
    blob = subprocess.run(
        ["git", "show", f":{LEDGER}"], capture_output=True, text=True, check=False
    )
    if blob.returncode != 0:
        return []
    return blob.stdout.splitlines()


def check_value(where: str, key: str, value) -> list[str]:
    problems: list[str] = []
    if not isinstance(value, str):
        return [f"{where}: `{key}` is {type(value).__name__}, expected a string"]
    if len(value) > MAX_VALUE_LEN:
        problems.append(f"{where}: `{key}` is {len(value)} chars (max {MAX_VALUE_LEN})")
    if any(ch.isspace() for ch in value):
        problems.append(
            f"{where}: `{key}` contains whitespace -- structural ids never do, "
            "and free text is what leaks"
        )
    if "/" in value or "@" in value:
        problems.append(
            f"{where}: `{key}` looks like a path or address ({value!r}); the ledger "
            "carries ids and timestamps only"
        )
    if key == "after_the_merge" and value != "pending":
        return [f"{where}: `after_the_merge` is not the word pending"]
    if key == "finding_class" and value not in FINDING_CLASSES:
        problems.append(
            f"{where}: `finding_class`={value!r} is not one of {sorted(FINDING_CLASSES)}"
        )
    if key.endswith("_at") and not ISO_RE.match(value):
        problems.append(f"{where}: `{key}`={value!r} is not an ISO-8601 timestamp")
    elif key in ("commit_sha", "reopened_from") and not SHA_RE.match(value):
        problems.append(f"{where}: `commit_sha`={value!r} is not a hex sha")
    elif key == "prd_id" and LINEAR_PRD_RE.match(value):
        pass
    elif key.endswith("_id") and not SLUG_RE.match(value):
        problems.append(f"{where}: `{key}`={value!r} is not a plain slug")
    return problems


def staged_fragments(prefix: str = FRAGMENT_PREFIX) -> list[tuple[str, str]]:
    """(status letter, path) for every staged change under one fragment directory."""
    out = subprocess.run(
        ["git", "diff", "--cached", "--name-status", "--diff-filter=ACMRT"],
        capture_output=True, text=True, check=False,
    ).stdout
    rows = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) >= 2 and parts[-1].startswith(prefix):
            rows.append((parts[0][:1], parts[-1]))
    return rows


def check_gate_record(record, source: str) -> list[str]:
    where = f"{source} line 1"
    if not isinstance(record, dict):
        return [f"{where}: expected a JSON object, got {type(record).__name__}"]
    problems: list[str] = []
    unknown = set(record) - GATE_ALLOWED_KEYS
    if unknown:
        problems.append(f"{where}: unknown gate key(s) {sorted(unknown)}; the gate row is a "
                        "closed allowlist because it is committed to a PUBLIC repo")
    missing = GATE_REQUIRED_KEYS - set(record)
    if missing:
        problems.append(f"{where}: missing gate key(s) {sorted(missing)}")
    for key in ("gate_id", "prd_id", "issue_id", "registered_at"):
        if key in record:
            value = record[key]
            # 4 of 112 live gate rows carry prd_id `plan:<slug>`: still a slug.
            if (key == "prd_id" and isinstance(value, str)
                    and value.startswith("plan:")):
                value = value[len("plan:"):]
            problems.extend(check_value(where, key, value))
    if "lifecycle" in record and record["lifecycle"] not in GATE_LIFECYCLES:
        problems.append(f"{where}: `lifecycle`={record['lifecycle']!r} is not one of "
                        f"{sorted(GATE_LIFECYCLES)}")
    for key in GATE_TEXT_KEYS:
        if key in record:
            problems.extend(check_text(where, key, record[key],
                                       leak=key in GATE_LEAK_KEYS))
    return problems


def check_text(where: str, key: str, text, *, leak: bool) -> list[str]:
    """A one-line text field: a gate's command or protects, a runtime receipt's command.
    One copy, because a second copy of the leak rules is the one that drifts (ASK-7020)."""
    if not isinstance(text, str) or not text.strip():
        return [f"{where}: `{key}` must be a non-empty string"]
    problems: list[str] = []
    if len(text) > GATE_MAX_COMMAND_LEN:
        problems.append(f"{where}: `{key}` is {len(text)} chars "
                        f"(max {GATE_MAX_COMMAND_LEN})")
    if "\n" in text or "\r" in text:
        problems.append(f"{where}: `{key}` spans lines")
    if not leak:
        return problems
    if ABS_PATH_RE.search(text):
        problems.append(f"{where}: `{key}` names an absolute or home path; a "
                        "committed row carries repo-relative paths only")
    if "@" in text:
        problems.append(f"{where}: `{key}` holds an @ (an address or a handle)")
    return problems


def check_repeats(where: str, rec) -> list[str]:
    """Shape rules for the nested repeats object (ASK-7719). Numbers, two commit-like ids and one
    word from a fixed list. The reason somebody typed for `--here` is never in it."""
    kind = rec.get("where") if isinstance(rec, dict) else None
    if not isinstance(kind, str) or kind not in REPEATS_KEYS:
        return [f"{where}: `repeats` does not say where: github or mac"]
    if set(rec) != REPEATS_KEYS[kind]:
        return [f"{where}: repeats key(s) {sorted(set(rec) ^ REPEATS_KEYS[kind])} unknown or missing"]

    def number(v) -> bool:
        return isinstance(v, int) and not isinstance(v, bool)
    problems = [f"{where}: `repeats.{k}` is not an integer" for k in ("n", "seconds", "run_id")
                if k in rec and not number(rec[k])]
    problems += [f"{where}: `repeats.{k}` is not a full git id" for k in ("commit", "tree")
                 if k in rec and not (isinstance(rec[k], str) and FULL_SHA_RE.match(rec[k]))]
    if kind == "mac" and rec["why"] not in REPEATS_WHY:
        problems.append(f"{where}: `repeats.why` is not one of {sorted(REPEATS_WHY)}")
    counts = rec.get("counts", [])
    if not isinstance(counts, list) or not all(
            isinstance(c, dict) and set(c) == {"ran", "skipped"}
            and all(v is None or number(v) for v in c.values()) for c in counts):
        problems.append(f"{where}: `repeats.counts` is not a list of ran and skipped numbers")
    return problems


def check_runtime_receipt(where: str, rec) -> list[str]:
    """Shape rules for the nested runtime_receipt object (ASK-7020).

    `command` holds a shell command, so it gets the gate-command leak rules (one line,
    bounded, no absolute or home path, no @), not slug-only. The receipt's `output`
    is NOT on the list: that is free text from a real run, and it stays in the
    receipt file, out of the public ledger."""
    if not isinstance(rec, dict):
        return [f"{where}: `runtime_receipt` is not an object"]
    problems: list[str] = []
    unknown = set(rec) - RUNTIME_RECEIPT_KEYS
    if unknown:
        problems.append(f"{where}: unknown runtime_receipt key(s) {sorted(unknown)}")
    if "command" in rec:
        problems.extend(check_text(where, "runtime_receipt.command", rec["command"],
                                   leak=True))
    if "path" in rec:
        path = rec["path"]
        if (not isinstance(path, str) or not path or len(path) > MAX_VALUE_LEN
                or any(ch.isspace() for ch in path) or "@" in path
                or ABS_PATH_RE.search(path)):
            problems.append(f"{where}: `runtime_receipt.path`={path!r} is not a short "
                            "repo-relative path")
    if "sha256" in rec and not (isinstance(rec["sha256"], str)
                                and SHA256_RE.match(rec["sha256"])):
        problems.append(f"{where}: `runtime_receipt.sha256` is not a 64-char hex digest")
    if "ran_at" in rec:
        problems.extend(check_value(where, "runtime_receipt.ran_at", rec["ran_at"]))
    if "exit_code" in rec:
        code = rec["exit_code"]
        if code is not None and (isinstance(code, bool) or not isinstance(code, int)):
            problems.append(f"{where}: `runtime_receipt.exit_code` is not an integer")
    if "claim_terms" in rec:
        terms = rec["claim_terms"]
        if not isinstance(terms, list):
            problems.append(f"{where}: `runtime_receipt.claim_terms` is not a list")
        else:
            for term in terms:
                if not (isinstance(term, str) and SLUG_RE.match(term)
                        and len(term) <= MAX_VALUE_LEN):
                    problems.append(f"{where}: `runtime_receipt.claim_terms` holds "
                                    f"{term!r}, not a plain word")
    return problems


def check_ran_evidence(where: str, rec) -> list[str]:
    """Shape rules for the nested ran_evidence object (ASK-3829). Every key is required: a run
    step's row that lost its hash or its commit proves nothing and must not read as proof."""
    if not isinstance(rec, dict):
        return [f"{where}: `ran_evidence` is not an object"]
    if set(rec) != RAN_EVIDENCE_KEYS:
        return [f"{where}: ran_evidence key(s) {sorted(set(rec) ^ RAN_EVIDENCE_KEYS)} "
                "unknown or missing"]
    problems = check_text(where, "ran_evidence.command", rec["command"], leak=True)
    problems.extend(check_value(where, "ran_evidence.ran_at", rec["ran_at"]))
    for key, shape in (("output_sha256", SHA256_RE), ("checkout_head", FULL_SHA_RE),
                       ("merge_commit", FULL_SHA_RE)):
        if not (isinstance(rec[key], str) and shape.match(rec[key])):
            problems.append(f"{where}: `ran_evidence.{key}` is not a hex digest of its length")
    for key in ("exit_code", "pr"):
        if isinstance(rec[key], bool) or not isinstance(rec[key], int):
            problems.append(f"{where}: `ran_evidence.{key}` is not an integer")
    checkout = rec["checkout"]
    if not (isinstance(checkout, str) and len(checkout) <= MAX_VALUE_LEN
            and re.fullmatch(r"[\w.-]+/[\w.-]+", checkout)):
        problems.append(f"{where}: `ran_evidence.checkout` is not the checkout's last two folders")
    return problems


def check_fragment(status: str, path: str) -> list[str]:
    is_gate = path.startswith(GATE_PREFIX)
    kind = "gate" if is_gate else "receipt"
    if status != "A":
        return [f"{path}: a {kind} fragment is written once and never edited, renamed or "
                f"copied (git status {status}); write a new {kind} instead"]
    m = (GATE_NAME_RE if is_gate else FRAGMENT_NAME_RE).match(path)
    if not m:
        return [f"{path}: not a name ledger_fragments writes "
                f"(.prd-os/{kind}s.d/<YYYYmmddTHHMMSSffffffZ>-{kind}-<16 hex>.jsonl)"]
    blob = subprocess.run(["git", "show", f":{path}"], capture_output=True, check=False)
    if blob.returncode != 0:
        return [f"{path}: staged but unreadable"]
    if hashlib.sha256(blob.stdout).hexdigest()[:16] != m.group("sha"):
        return [f"{path}: the name's hash does not match its bytes, so it was edited after "
                "it was written"]
    lines = [line for line in blob.stdout.decode("utf-8", "replace").splitlines() if line.strip()]
    if len(lines) != 1:
        return [f"{path}: holds {len(lines)} records; a fragment holds exactly one"]
    try:
        record = json.loads(lines[0])
    except json.JSONDecodeError as exc:
        return [f"{path}: not valid JSON ({exc})"]
    if is_gate:
        return check_gate_record(record, source=path)
    return check_record(1, record, source=path)


def check_record(number: int, record, source: str = LEDGER) -> list[str]:
    where = f"{source} line {number}"
    if not isinstance(record, dict):
        return [f"{where}: expected a JSON object, got {type(record).__name__}"]
    problems: list[str] = []
    unknown = set(record) - ALLOWED_KEYS
    if unknown:
        problems.append(
            f"{where}: unknown key(s) {sorted(unknown)}. The ledger is a closed "
            "allowlist because it is committed to a PUBLIC repo; add the key here "
            "deliberately after checking it carries no identifying content."
        )
    for key, value in record.items():
        if key == "receipts":
            if not isinstance(value, dict):
                problems.append(f"{where}: `receipts` is not an object")
                continue
            nested_unknown = set(value) - NESTED_RECEIPT_KEYS
            if nested_unknown:
                problems.append(f"{where}: unknown receipts key(s) {sorted(nested_unknown)}")
            for nested_key, nested_value in value.items():
                problems.extend(check_value(where, f"receipts.{nested_key}", nested_value))
        elif key == "repeats":
            problems.extend(check_repeats(where, value))
        elif key == "runtime_receipt":
            problems.extend(check_runtime_receipt(where, value))
        elif key == "ran_evidence":
            problems.extend(check_ran_evidence(where, value))
        elif key in ALLOWED_KEYS:
            problems.extend(check_value(where, key, value))
    return problems


def main() -> int:
    lines = staged_ledger_lines()
    fragments = staged_fragments() + staged_fragments(GATE_PREFIX)
    if lines is None and not fragments:
        return 0  # ledger not part of this commit
    problems: list[str] = []
    for status, path in fragments:
        problems.extend(check_fragment(status, path))
    for number, line in enumerate(lines or [], start=1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            problems.append(
                f"{LEDGER} line {number}: not valid JSON ({exc}). If these are merge "
                "conflict markers, resolve them -- the ledger uses merge=union so "
                "both sides' receipts are kept."
            )
            continue
        problems.extend(check_record(number, record))

    if problems:
        sys.stderr.write(
            "BLOCK: .prd-os/receipts.jsonl and the receipts.d/ and gates.d/ fragments are "
            "the .jsonl paths allowed past blocked-paths, and they are committed to a "
            "PUBLIC repo. This commit failed their content check:\n\n"
        )
        for problem in problems[:40]:
            sys.stderr.write(f"  - {problem}\n")
        if len(problems) > 40:
            sys.stderr.write(f"  ... and {len(problems) - 40} more\n")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
