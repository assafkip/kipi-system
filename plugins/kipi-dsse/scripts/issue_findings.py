#!/usr/bin/env python3
"""DSSE issue per-finding writer for the kipi-dsse plugin.

Mirrors the prd-os findings_writer pattern. Codex review can produce many
findings on a single issue; the gate must terminate without forcing every
finding to be patched. This writer persists each finding with an explicit
disposition (pending|accepted|rejected|deferred). The DSSE issue-runner gate
accepts deferred and rejected findings (with rationale) and only blocks on
pending in-scope findings.

Repo root resolves via CLAUDE_PROJECT_DIR, then CWD walk-up. Findings dir
reads from `.prd-os/config.json` when present. Default storage is under the
host instance's issues dir: `<issues_dir>/findings/<issue-id>-findings.jsonl`.
When `findings_dir` is configured (shared with PRD findings), issue findings
go under `<findings_dir>/issue/`.
Answers to a review of a head (`add --review`) also go, without the body, to the committed
`.prd-os/reviews/<issue-id>-answers.json`, not those given `--after-approval`. `unready` lists what is missing.

Subcommands:

  add <issue-id> --source <codex-review|codex-adversarial|manual> [--allowed-files-json '<json>']
      Reads a JSON array on stdin. Each item: {severity, body, affected_path}.
      Validates affected_path against allowed_files (when supplied) and stamps
      out_of_scope=true for paths outside the list. Records get sequential
      finding-N ids and disposition=pending.

  list <issue-id> [--only-pending] [--only-in-scope]
      Prints the findings file as a JSON array.

  set-disposition <issue-id> <finding-id> <disposition> [--rationale <text>] [--followup-issue-id <id>]
      [--search <pattern>] [--place <where=answer>] [--place ...]
      Updates one record. rejected and deferred require --rationale. Stamps
      resolved_at when leaving pending; clears it when returning.

  count <issue-id> [--in-scope-pending]
      Prints counts. With --in-scope-pending, prints just the count of in-scope
      pending findings (the gate-blocking number).

Exit codes:
  0  success
  2  validation error, schema violation, missing record
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import fnmatch
import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

sys.path.insert(0, str(Path(__file__).resolve().parent))
import review_discipline as rd  # noqa: E402
import same_fault  # noqa: E402

CONFIG_RELPATH = ".prd-os/config.json"
# Runner triage reads this folder; the defaults differed until 2026-12-26 and open findings were not counted (ASK-4617)
DEFAULT_ISSUES_DIR = ".prd-os/issues"
DEFAULT_FINDINGS_SUBDIR = "findings"

SEVERITIES = ("blocker", "major", "minor", "nit")
# The issue-level twin of prd-os's REVIEWER_SOURCES. Widened 2026-07-26 for the
# same reason: whichever vendor is unavailable on a given day, the reviewer that
# steps in must be able to stamp itself honestly. Accepting only codex-* forced a
# non-Codex reviewer to either stamp a false provenance record or record nothing. Fixing
# this only at the PRD level left the issue path still lying.
SOURCES = (
    "codex-review",
    "codex-adversarial",
    "claude-review",
    "claude-adversarial",
    "kimi-review",
    "kimi-adversarial",
    "manual",
)
DISPOSITIONS = ("pending", "accepted", "rejected", "deferred")
REQUIRES_RATIONALE = ("rejected", "deferred")
REFUSED_DEFER_SEVERITIES = ("minor", "low", "nit")
MINOR_REFUSAL = ("a minor is fixed in this change or rejected with a reason; "
                 "it is never queued (founder 2026-09-12)")
# A DEFERRED ROW'S SEVERITY CAME FROM A REVIEWER, so the row it writes is
# `explicit`, never `unknown`. Unknown is the bucket meaning "predates the
# field", and leaving the stamp off made the most-assessed rows in the ledger
# count as the least-examined -- 598 of 600 the day the field shipped (ASK-465).
#
# A DUPLICATE OF prd_runner.SEVERITY_SOURCE_EXPLICIT, NOT AN IMPORT, and that is
# a deliberate reversal of ASK-465's deliverable 3, decided here and recorded
# rather than silently dropped. The DoR was written 2026-08-06, when
# `_sync_spillover_for_finding` reached prd-os over sys.path. That coupling was
# removed afterwards: `_sync_spillover`'s own docstring now states "the file is
# written directly so this plugin stays independent of prd-os at import time".
# Re-adding a cross-plugin runtime import to satisfy the clause literally would
# regress a later, documented decision.
#
# The clause's INTENT -- no derivation split -- is met by the pattern this file
# already uses one line up: REFUSED_DEFER_SEVERITIES duplicates
# prd_runner.SPILLOVER_REFUSED_SEVERITIES and
# plugins/prd-os/tests/test_spillover_files_linear.py pins the two equal. The
# same test now pins this constant the same way, so a change to prd-os's
# vocabulary turns a test red instead of drifting quietly.
SEVERITY_SOURCE_EXPLICIT = "explicit"
ID_RE = re.compile(r"^finding-([0-9]+)$")
RECORD_FIELDS = (
    "id",
    "issue_id",
    "source",
    "severity",
    "disposition",
    "body",
    "affected_path",
    "out_of_scope",
    "created_at",
)


def _resolve_repo_root() -> Path:
    env = os.environ.get("CLAUDE_PROJECT_DIR")
    if env:
        return Path(env).resolve()
    cwd = Path.cwd().resolve()
    for candidate in (cwd, *cwd.parents):
        if (candidate / ".git").exists() or (candidate / CONFIG_RELPATH).is_file():
            return candidate
    return cwd


def _load_config(repo_root: Path) -> dict:
    path = repo_root / CONFIG_RELPATH
    if not path.is_file():
        return {}
    try:
        with path.open() as fh:
            return json.load(fh) or {}
    except (OSError, json.JSONDecodeError):
        return {}


def _findings_dir(repo_root: Path) -> Path:
    cfg = _load_config(repo_root)
    findings_override = cfg.get("findings_dir")
    if findings_override:
        return repo_root / findings_override / "issue"
    issues_dir = cfg.get("issues_dir", DEFAULT_ISSUES_DIR)
    return repo_root / issues_dir / DEFAULT_FINDINGS_SUBDIR


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _findings_path(repo_root: Path, issue_id: str) -> Path:
    return _findings_dir(repo_root) / f"{issue_id}-findings.jsonl"


ANSWER_FIELDS = ("rationale", "places", "followup_issue_id")


def answers_path(repo_root, issue_id: str) -> Path:
    return Path(repo_root) / ".prd-os/reviews" / f"{issue_id}-answers.json"


def finding_key(rec: dict) -> str:
    """A row that take_over() made from the answers file has no text to hash, so it brings its key along."""
    return rec.get("finding") or hashlib.sha256(json.dumps([rec.get(k) for k in ("issue_id", "severity", "body", "affected_path")]).encode()).hexdigest()


def _write_answers(repo_root, issue_id: str, records) -> None:
    """The answers as they travel with the branch. Never the finding's text: the repository is public."""
    keys = ("id", "severity", "affected_path", "disposition", "review", "resolved_at", *ANSWER_FIELDS)
    answers = [{"finding": finding_key(rec), **{k: rec[k] for k in keys if k in rec}} for rec in records
               if rec.get("disposition") != "pending" and rec.get("review") and not rec.get("after_approval")]
    path = answers_path(repo_root, issue_id)
    if answers or path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"order": issue_id, "answers": answers}, indent=2, sort_keys=True) + "\n")


def _load(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    out: list[dict] = []
    with path.open() as fh:
        for lineno, raw in enumerate(fh, start=1):
            line = raw.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{lineno}: invalid JSON: {exc}") from exc
            if not isinstance(rec, dict):
                raise ValueError(f"{path}:{lineno}: not an object")
            out.append(rec)
    return out


def _write_all(path: Path, records: Iterable[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as fh:
        for rec in records:
            fh.write(json.dumps(rec, sort_keys=True) + "\n")


def _validate(rec: dict, where: str) -> None:
    for field in RECORD_FIELDS:
        if field not in rec:
            raise ValueError(f"{where}: missing field {field!r}")
    if not isinstance(rec["id"], str) or not ID_RE.match(rec["id"]):
        raise ValueError(f"{where}: id must match finding-N; got {rec['id']!r}")
    if rec["source"] not in SOURCES:
        raise ValueError(f"{where}: source must be in {SOURCES}; got {rec['source']!r}")
    if rec["severity"] not in SEVERITIES:
        raise ValueError(f"{where}: severity must be in {SEVERITIES}; got {rec['severity']!r}")
    if rec["disposition"] not in DISPOSITIONS:
        raise ValueError(f"{where}: disposition must be in {DISPOSITIONS}; got {rec['disposition']!r}")
    if not isinstance(rec["body"], str) or not rec["body"].strip():
        raise ValueError(f"{where}: body must be a non-empty string")
    if not isinstance(rec["affected_path"], str) or not rec["affected_path"].strip():
        raise ValueError(f"{where}: affected_path must be a non-empty string")
    if not isinstance(rec["out_of_scope"], bool):
        raise ValueError(f"{where}: out_of_scope must be bool")
    if rec["disposition"] in REQUIRES_RATIONALE:
        rationale = rec.get("rationale")
        if not isinstance(rationale, str) or not rationale.strip():
            raise ValueError(
                f"{where}: disposition={rec['disposition']!r} requires non-empty rationale"
            )


def _next_id(existing: list[dict]) -> int:
    max_n = 0
    for rec in existing:
        m = ID_RE.match(str(rec.get("id", "")))
        if m:
            n = int(m.group(1))
            if n > max_n:
                max_n = n
    return max_n + 1


# A trailing `:<line>` or `:<line>-<line>` (ASK-3417). Digits only, so a path whose
# own name holds a colon keeps it.
_LINE_SUFFIX_RE = re.compile(r":\d+(?:-\d+)?$")


def _path_in_allowed(target: str, allowed: list[str]) -> bool:
    if not allowed:
        return False
    for pat in allowed:
        if pat.endswith("/**"):
            base = pat[:-3].rstrip("/")
            if target == base or target.startswith(base + "/"):
                return True
            continue
        if "**" in pat:
            regex = "^" + re.escape(pat).replace(r"\*\*", ".*").replace(r"\*", "[^/]*") + "$"
            if re.match(regex, target):
                return True
            continue
        if fnmatch.fnmatch(target, pat):
            return True
    return False


REVIEWER_SOURCES = ("codex-review", "codex-adversarial", "claude-review", "claude-adversarial",
                    "kimi-review", "kimi-adversarial")


def kind_of(source: str) -> str:
    return "adversarial" if str(source).endswith("adversarial") else "standard"


def _review_state_dir(repo_root: Path) -> Path:
    """Where round context and the dropped log live: the state dir, NOT the findings dir.

    close refuses any untracked file outside allowed_files; a context file beside the
    findings was counted as the issue's own out-of-scope change (test_hooks, ASK-6627).
    The state dir is the one place the runner already exempts."""
    return repo_root / (_load_config(repo_root).get("state_dir") or ".claude/state") / "review"


def context_path(repo_root: Path, issue_id: str) -> Path:
    """Written by issue_runner record-review (the only writer); read here."""
    return _review_state_dir(repo_root) / f"{issue_id}-round-context.json"


def _round_context(repo_root: Path, issue_id: str, source: str):
    """The claimed round this reviewer-sourced add belongs to, or None (no claim, no filter)."""
    if source not in REVIEWER_SOURCES:
        return None
    try:
        ctx = json.loads(context_path(repo_root, issue_id).read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(ctx, dict) or ctx.get("kind") != kind_of(source):
        return None
    if not isinstance(ctx.get("round"), int) or ctx["round"] < 1:
        return None
    return ctx


def _prior_blocks(existing: list, kind: str, rnd: int) -> list:
    """One list of rows per earlier round of this kind, oldest first."""
    by_round: dict = {}
    for rec in existing:
        r = rec.get("review_round")
        if isinstance(r, int) and r < rnd and kind_of(rec.get("source", "")) == kind \
                and rec.get("source") in REVIEWER_SOURCES:
            by_round.setdefault(r, []).append(
                rd.make_row(rec.get("severity", ""), rec.get("body", ""), rec.get("affected_path", "")))
    return [by_round[r] for r in sorted(by_round)]


def previous_round_severities(existing: list, kind: str, rnd: int) -> set:
    """Severities recorded by round `rnd` of `kind` (what a second round is allowed on)."""
    return {rec.get("severity") for rec in existing
            if rec.get("review_round") == rnd and rec.get("source") in REVIEWER_SOURCES
            and kind_of(rec.get("source", "")) == kind}


def _log_dropped(repo_root: Path, issue_id: str, rnd: int, drops: list) -> None:
    """Append-only; the drops are visible, never silent."""
    path = _review_state_dir(repo_root) / f"{issue_id}-dropped.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as fh:
        for rec, why in drops:
            fh.write(json.dumps({"round": rnd, "why": why, "severity": rec["severity"],
                                 "body": rec["body"], "affected_path": rec["affected_path"],
                                 "at": _now_iso()}, sort_keys=True) + "\n")


def cmd_add(args: argparse.Namespace) -> int:
    if args.source not in SOURCES:
        sys.stderr.write(f"--source must be in {SOURCES}; got {args.source!r}\n")
        return 2
    allowed: list[str] = []
    if args.allowed_files_json:
        try:
            allowed = json.loads(args.allowed_files_json)
        except json.JSONDecodeError as exc:
            sys.stderr.write(f"--allowed-files-json invalid: {exc}\n")
            return 2
        if not isinstance(allowed, list):
            sys.stderr.write("--allowed-files-json must decode to a list\n")
            return 2
    try:
        raw = json.load(sys.stdin)
    except json.JSONDecodeError as exc:
        sys.stderr.write(f"stdin not valid JSON: {exc}\n")
        return 2
    if not isinstance(raw, list):
        sys.stderr.write("stdin must be a JSON array of {severity, body, affected_path}\n")
        return 2
    if not raw:
        sys.stderr.write("stdin array empty; nothing to add\n")
        return 2
    repo_root = _resolve_repo_root()
    path = _findings_path(repo_root, args.issue_id)
    try:
        existing = _load(path)
    except ValueError as exc:
        sys.stderr.write(f"{exc}\n")
        return 2
    next_num = _next_id(existing)
    new_records: list[dict] = []
    for i, item in enumerate(raw):
        if not isinstance(item, dict):
            sys.stderr.write(f"input #{i}: must be an object\n")
            return 2
        unknown = set(item) - {"severity", "body", "affected_path"}
        if unknown:
            sys.stderr.write(
                f"input #{i}: unexpected keys {sorted(unknown)}; "
                "writer input must be exactly {severity, body, affected_path}\n"
            )
            return 2
        severity = item.get("severity")
        body = item.get("body")
        affected = item.get("affected_path")
        if severity not in SEVERITIES:
            sys.stderr.write(f"input #{i}: severity must be in {SEVERITIES}; got {severity!r}\n")
            return 2
        if not isinstance(body, str) or not body.strip():
            sys.stderr.write(f"input #{i}: body must be non-empty string\n")
            return 2
        if not isinstance(affected, str) or not affected.strip():
            sys.stderr.write(f"input #{i}: affected_path must be non-empty string\n")
            return 2
        # MATCH THE PATH, NOT THE REVIEWER'S LINE REFERENCE (ASK-3417). Reviewers write
        # `tests/chief_isolation.py:185`; matched whole, fnmatch missed, the row was
        # stamped out of scope, and `count --in-scope-pending` skipped it, so an
        # in-scope finding could not block close (ASK-3415, three rows). The stored
        # affected_path keeps the line; only the scope match drops it.
        match_path = _LINE_SUFFIX_RE.sub("", affected.strip())
        out_of_scope = bool(allowed) and not _path_in_allowed(match_path, allowed)
        rec = {
            "id": f"finding-{next_num}",
            "issue_id": args.issue_id,
            "source": args.source,
            "severity": severity,
            "disposition": "pending",
            "body": body.strip(),
            "affected_path": affected.strip(),
            "out_of_scope": out_of_scope,
            "created_at": _now_iso(),
        }
        if args.review: rec["review"] = args.review
        # Only new rows carry the duty, so an open order is not turned red.
        if severity in ("blocker", "major", "minor") and not out_of_scope:
            rec["places_due"] = True
        try:
            _validate(rec, f"input #{i}")
        except ValueError as exc:
            sys.stderr.write(f"{exc}\n")
            return 2
        new_records.append(rec)
        next_num += 1
    # LATER ROUNDS ARE SCOPED IN CODE (ASK-6627, founder 2026-12-15 "must be code"): after
    # round 1, a finding is recorded only if it cites a line of the delta since the last
    # reviewed version and does not reopen a closed finding. The same filter pr-review-agent.sh
    # uses (review_discipline.drop_rows). A drop is logged and printed, never silent.
    ctx = _round_context(repo_root, args.issue_id, args.source)
    dropped: list = []
    if ctx is not None:
        for rec in new_records:
            rec["review_round"] = ctx["round"]
        prior = _prior_blocks(existing, kind_of(args.source), ctx["round"])
        if prior:
            rows = [rd.make_row(r["severity"], r["body"], r["affected_path"]) for r in new_records]
            gone = {id(row): why for row, why in
                    rd.drop_rows(rows, prior, ctx.get("delta"))}
            kept = []
            for rec, row in zip(new_records, rows):
                if id(row) in gone:
                    dropped.append((rec, gone[id(row)]))
                else:
                    kept.append(rec)
            new_records = kept
            for n, rec in enumerate(new_records, start=_next_id(existing)):
                rec["id"] = f"finding-{n}"
            for rec, why in dropped:
                sys.stderr.write(f"  dropped (round {ctx['round']}, {why}): "
                                 f"{rec['severity']}|{rec['body'][:100]}|{rec['affected_path']}\n")
            _log_dropped(repo_root, args.issue_id, ctx["round"], dropped)
    if new_records:
        _write_all(path, existing + new_records)
    print(json.dumps({
        "dropped": len(dropped),
        "added": len(new_records),
        "ids": [r["id"] for r in new_records],
        "out_of_scope_count": sum(1 for r in new_records if r["out_of_scope"]),
    }))
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    repo_root = _resolve_repo_root()
    path = _findings_path(repo_root, args.issue_id)
    try:
        records = _load(path)
    except ValueError as exc:
        sys.stderr.write(f"{exc}\n")
        return 2
    if args.only_pending:
        records = [r for r in records if r.get("disposition") == "pending"]
    if args.only_in_scope:
        records = [r for r in records if not r.get("out_of_scope", False)]
    print(json.dumps(records, indent=2, sort_keys=True))
    return 0


def _earlier(issue_id: str) -> list:
    """The closed orders a `-again-N` order follows, the newest first (prd_road.py _next_order names them)."""
    stem, again, n = issue_id.rpartition("-again-")
    return [*(f"{stem}-again-{k}" for k in range(int(n) - 1, 1, -1)), stem] if again and n.isdigit() else []


def take_over(repo_root, issue_id: str, state_dir=None) -> None:
    """The order that follows a closed one starts with its findings and answers, so they are asked before the push.
    An order in a checkout that lost its ledger starts with its own, from the branch.
    Not those of an order on main: they belong to a change that merged, and this one is the ticket's next part."""
    path = _findings_path(repo_root, issue_id)
    if path.exists() or state_dir and (Path(state_dir) / "findings.jsonl").exists():
        return
    for old in (issue_id, *_earlier(issue_id)):
        try:
            if same_fault._git(repo_root, "ls-tree", "origin/main", "--", f".prd-os/issues/{old}.md"):
                return
        except ValueError:
            return   # no origin/main to ask; the close still reads the committed answers
        for kept in (_findings_path(repo_root, old), *([Path(state_dir).parent / old / "findings.jsonl"] if state_dir else [])):
            if kept.is_file():
                path.parent.mkdir(parents=True, exist_ok=True)
                return _write_all(path, [{**rec, "issue_id": issue_id} for rec in _load(kept)])
        if rows := committed_answers(repo_root, old):   # another machine or a new checkout has the branch alone
            path.parent.mkdir(parents=True, exist_ok=True)
            where = lambda e: next((a["path"] for a in (e.get("places") or {}).get("answers", []) if not a["sha"]), e["affected_path"])
            return _write_all(path, [{**e, "issue_id": issue_id, "affected_path": where(e), "source": "claude-adversarial",
                                      "out_of_scope": False, "created_at": e.get("resolved_at") or _now_iso(),
                                      "body": "(its text is in the review; the answer says what was repaired)"} for e in rows.values()])


def finding_keys(rec: dict, issue_id: str) -> list:
    """The finding's key in this order and in each one before it."""
    return [finding_key({**rec, "issue_id": order}) for order in (issue_id, *_earlier(issue_id))]


def _answer_read(repo_root, issue_id: str, rev: str = "HEAD"):
    """rec -> its committed answer: this order's own, or the one an earlier order was closed with."""
    files = [committed_answers(repo_root, order, rev) for order in (issue_id, *_earlier(issue_id))]
    return lambda rec: next((kept[key] for kept in files for key in finding_keys(rec, issue_id) if key in kept), None)


def committed_answers(repo_root, issue_id: str, rev: str = "HEAD") -> dict:
    """The answers at `rev` by finding. One that no review of this branch asked for is none, and of two
    for the same finding nobody can say which is meant."""
    rel = answers_path("", issue_id).as_posix()
    try:
        if not same_fault._git(repo_root, "ls-tree", rev, "--", rel):
            return {}
        rows = [a for a in json.loads(same_fault._git(repo_root, "show", f"{rev}:{rel}"))["answers"]
                if isinstance(a.get("finding"), str) and re.fullmatch("[0-9a-f]{40}", str(a.get("review")))]
        ours = set(same_fault._git(repo_root, "rev-list", rev).decode().split())
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        sys.stderr.write(f"issue_findings: cannot read {rel} at {rev}: {' '.join(str(exc).split())}\n")
        return {}
    keys = [a["finding"] for a in rows]
    return {a["finding"]: a for a in rows if a["review"] in ours and keys.count(a["finding"]) == 1}


def take_answers(repo_root, issue_id: str, pending_only: bool = False) -> None:
    """A close in another tree has only what is committed. It wins over the ledger's own answer,
    because it is the one the reviewer read (ASK-3829)."""
    read, path = _answer_read(repo_root, issue_id), _findings_path(repo_root, issue_id)
    records, fields = _load(path), ("disposition", "review", "resolved_at", *ANSWER_FIELDS)
    for n, rec in enumerate(records):
        entry = read(rec)   # not by id: each tree numbers its own rows
        if entry is None or entry.get("disposition") == "pending" or pending_only and rec.get("disposition") != "pending":
            continue
        answered = {**{k: v for k, v in rec.items() if k not in (*fields, "after_approval")},
                    **{k: entry[k] for k in fields if k in entry}}
        try:
            _validate(answered, f"the committed answer to {rec.get('id')}")
            records[n] = answered
        except ValueError as exc:
            sys.stderr.write(f"issue_findings: {exc}; not taken\n")
    if records:
        _write_all(path, records)


def stamp_review(repo_root, issue_id: str, sha: str) -> None:
    """Rows from before the review was kept with them belong to the refusal being read."""
    path = _findings_path(repo_root, issue_id)
    if (records := [{"review": sha, **rec} for rec in _load(path)]) != _load(path):
        _write_all(path, records)
        _write_answers(repo_root, issue_id, records)


def _branch_diff_paths(repo_root) -> list:
    """The open branch's own changed paths (merge-base with origin's default branch
    to HEAD); empty on the default branch or when git cannot answer. Copied from
    prd_runner._branch_diff_paths, not imported, for the reason _ledger_root gives."""
    import subprocess as _subprocess

    def git(*a):
        return _subprocess.run(["git", "-C", str(repo_root), *a],
                               capture_output=True, text=True, timeout=30)
    try:
        head = git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
        ref = git("symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD").stdout.strip()
        for cand in ([ref] if ref else []) + ["origin/main", "origin/master"]:
            if git("rev-parse", "--verify", "-q", cand + "^{commit}").returncode == 0:
                ref = cand
                break
        else:
            return []
        if not head or head == "HEAD" or head == ref.split("/", 1)[-1]:
            return []
        mb = git("merge-base", ref, "HEAD").stdout.strip()
        if not mb:
            return []
        out = git("diff", "--name-only", "--no-renames", mb, "HEAD").stdout
    except (OSError, _subprocess.SubprocessError):
        return []
    return [p for p in out.splitlines() if p.strip()]


def _ledger_root(repo_root) -> Path:
    """The main checkout every worktree shares, so a deferral lands in ONE ledger.

    why (ASK-1805, RECURRED sp-bc42f1d3): `*.jsonl` is gitignored, so a ledger under
    the worktree's own root is never seen by `gates run` from the main checkout.
    prd_runner fixed this in `_ledger_root` with `--git-common-dir`; this file kept
    `Path(repo_root)`, and every DSSE deferral made in a worktree became an orphan.
    Same derivation as prd_runner, copied rather than imported so this plugin stays
    independent of prd-os at import time (the reason `_sync_spillover` gives).
    Falls back to repo_root when git cannot answer: a degraded write beats a lost one.
    """
    import subprocess as _subprocess
    try:
        out = _subprocess.run(["git", "rev-parse", "--git-common-dir"], cwd=str(repo_root),
                              capture_output=True, text=True, timeout=10)
        if out.returncode == 0 and out.stdout.strip():
            common = Path(out.stdout.strip())
            if not common.is_absolute():
                common = Path(repo_root) / common
            parent = common.resolve().parent
            # A bare repo's parent is an arbitrary directory; only a checkout root counts.
            if (parent / ".git").exists():
                return parent
    except Exception:  # noqa: BLE001
        pass
    # Said out loud (PR #1034 review minor): a worktree that lands here writes the
    # local ledger the gate cannot see, so the operator must hear about it.
    if (Path(repo_root) / ".git").is_file():
        sys.stderr.write(f"issue_findings: could not resolve the shared ledger from {repo_root}; "
                         "writing the worktree-local .prd-os/spillover.jsonl\n")
    return Path(repo_root)


def _sync_spillover(repo_root, issue_id: str, finding: dict) -> None:
    """A `deferred` finding must not be terminal. Mirror it as an OPEN
    spillover row so the standing gate keeps it visible; moving the finding
    off `deferred` resolves the row.

    sp-5642a835: no-orphan-findings.md promises this on BOTH findings
    systems. prd-os's findings_writer grew its half (sp-5bcfbfe8); this
    path -- the one every increment of a split PRD actually runs -- kept
    dropping deferrals silently. Ledger format matches prd_runner's
    append-only, last-write-wins shape; the file is written directly so
    this plugin stays independent of prd-os at import time.
    """
    ledger = _ledger_root(repo_root) / ".prd-os" / "spillover.jsonl"
    # The lock spans the READ and the append. It is NOT held across the Linear
    # call in _link_spillover (a network round trip under the fleet's ledger lock
    # would stall every other writer); _link_spillover re-takes it for its own
    # re-read and append.
    with _ledger_lock(ledger):
        record = _sync_spillover_locked(ledger, issue_id, finding)
    if record is not None and record.get("status") == "open":
        _link_spillover(repo_root, ledger, record)


def _sync_spillover_locked(ledger: Path, issue_id: str, finding: dict):
    """Read-modify-append under the ledger lock. Returns the appended row or None."""
    sid = f"defer-{issue_id}-{finding.get('id')}"
    existing: dict = {}
    if ledger.is_file():
        for raw in ledger.read_text().splitlines():
            line = raw.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(rec, dict) and rec.get("id") == sid:
                existing = rec

    disposition = finding.get("disposition")
    if disposition == "deferred":
        if existing and existing.get("status") == "open":
            return None  # idempotent: already tracked open
        record = {
            "id": sid,
            "source": issue_id,
            "finding_id": finding.get("id"),
            "description": (
                f"deferred finding {finding.get('id')}: "
                f"{str(finding.get('body', ''))[:120]} | rationale: "
                f"{str(finding.get('rationale', ''))[:160]}"
            ),
            "severity": finding.get("severity", "minor"),
            # See SEVERITY_SOURCE_EXPLICIT's definition for why this is a pinned
            # duplicate rather than an import from prd-os (ASK-465).
            "severity_source": SEVERITY_SOURCE_EXPLICIT,
            "status": "open",
            "created_at": _now_iso(),
        }
        if finding.get("affected_path"):
            record["affected_path"] = finding["affected_path"]
    elif existing and existing.get("status") == "open":
        record = dict(existing)
        record.update(
            status="resolved",
            void_reason=f"finding re-dispositioned to {disposition}",
            resolved_at=_now_iso(),
        )
    else:
        return None

    _append_ledger(ledger, record)
    return record


LEDGER_LOCK_WAIT_S = float(os.environ.get("KIPI_SPILLOVER_LOCK_WAIT_S", "60"))


@contextlib.contextmanager
def _ledger_lock(ledger: Path):
    """Same lock file and protocol as prd_runner._spillover_lock (`<ledger>.lock`, flock EX).

    why (PR #1034 review, round 1): ASK-1805 moved this writer onto the SHARED
    ledger, where prd_runner's resolve/reclassify read-copy-append under this lock.
    An unlocked read here can form a stale copy that resurrects a resolved row
    (the PR #112 race). Degrades like prd_runner's: a lock that cannot be taken
    is said out loud and the write still lands, because a lost capture is worse
    than a false-red gate.
    """
    lock_path = ledger.with_name(ledger.name + ".lock")
    fh = None
    try:
        ledger.parent.mkdir(parents=True, exist_ok=True)
        fh = lock_path.open("w")
        # Bounded wait (PR #1034 review, round 2): spillover-promote holds this lock
        # while it files a Linear ticket, and an unbounded block here sits after the
        # findings file is already written, so a killed wait loses the row.
        deadline = time.monotonic() + LEDGER_LOCK_WAIT_S
        while True:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise OSError(f"held by another writer for {LEDGER_LOCK_WAIT_S}s")
                time.sleep(0.2)
    except OSError as exc:
        if fh is not None:
            fh.close()
            fh = None
        sys.stderr.write(f"issue_findings: spillover lock unavailable ({exc}); writing unlocked\n")
    try:
        yield
    finally:
        if fh is not None:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            fh.close()


def _append_ledger(ledger: Path, record: dict) -> None:
    """This plugin's one ledger write path (append-only, last-write-wins)."""
    ledger.parent.mkdir(parents=True, exist_ok=True)
    with ledger.open("a") as fh:
        fh.write(json.dumps(record) + "\n")


def _link_spillover(repo_root, ledger: Path, record: dict) -> None:
    """File the new deferred row to Linear and append its link (ASK-1552).

    why (founder, 2026-09-12): "Backlog where? In linear or is it going to
    disappear". The row is already written; this only adds the link, so a
    filer failure records `failed` + the exit code for the daily check
    (spillover-linear-check.py) to retry and never loses the row. The filer is
    the repo's q-system/.q-system/scripts/spillover-linear-check.py, loaded by
    path so this plugin stays independent of prd-os at import time. Never raises.
    """
    import importlib.util
    path = Path(repo_root) / "q-system" / ".q-system" / "scripts" / "spillover-linear-check.py"
    if not path.is_file():
        return  # no filer in this repo yet; the daily check files it later
    try:
        spec = importlib.util.spec_from_file_location("spillover_linear_check", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        link = mod.file_record(record, Path(repo_root))
        # Re-read the CURRENT row so the linked copy never resurrects a state
        # change made while the filer ran. Under the ledger lock (PR #1034 review,
        # round 2): file_record does not take it, so an unlocked re-read here could
        # form a stale copy of a row prd_runner resolved in between.
        with _ledger_lock(ledger):
            current = record
            for raw in ledger.read_text().splitlines():
                try:
                    rec = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if isinstance(rec, dict) and rec.get("id") == record["id"]:
                    current = rec
            if current.get("status") != "open":
                return
            out = dict(current)
            out["linear"] = link
            _append_ledger(ledger, out)
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(f"WARNING: spillover Linear filing failed ({exc!r}); the row "
                         "is recorded and spillover-linear-check.py retries it\n")


def cmd_set_disposition(args: argparse.Namespace) -> int:
    if args.disposition not in DISPOSITIONS:
        sys.stderr.write(f"disposition must be in {DISPOSITIONS}\n")
        return 2
    if args.disposition in REQUIRES_RATIONALE and not (args.rationale and args.rationale.strip()):
        sys.stderr.write(f"disposition={args.disposition!r} requires --rationale\n")
        return 2
    repo_root = _resolve_repo_root()
    path = _findings_path(repo_root, args.issue_id)
    try:
        records = _load(path)
    except ValueError as exc:
        sys.stderr.write(f"{exc}\n")
        return 2
    found = False
    target = None
    for rec in records:
        if rec.get("id") == args.finding_id:
            # Founder 2026-09-12: "New minor findings: fix or reject, never
            # queue." Refused before the findings file changes. Same tuple and
            # message as prd_runner.py (this plugin does not import prd-os).
            if (args.disposition == "deferred"
                    and str(rec.get("severity") or "minor").strip().lower()
                    in REFUSED_DEFER_SEVERITIES):
                sys.stderr.write(f"refused: {MINOR_REFUSAL}. Accept and fix it, or "
                                 "reject it with --rationale.\n")
                return 2
            # FIX IT IN THIS PR (ASK-6892, founder 2026-12-11). A deferral becomes a
            # spillover row and a ticket; on a file this branch already changes,
            # that is the follow-up PR the rule forbids (consulting PR #864).
            ap_path = str(rec.get("affected_path") or "").split(":", 1)[0].strip()
            ap_path = ap_path[2:] if ap_path.startswith("./") else ap_path
            # A bare filename counts too (657 of 12877 real rows carry one; PR
            # #1097 review minor): same rule as prd_runner, equal or a /-suffix.
            if (args.disposition == "deferred" and ap_path
                    and any(p == ap_path or p.endswith("/" + ap_path)
                            for p in _branch_diff_paths(repo_root))):
                sys.stderr.write(f"refused: fix it in this PR. {ap_path} is in this "
                                 "branch's diff, so the finding is accepted and fixed "
                                 "here, or rejected with --rationale.\n")
                return 2
            places = None
            if args.disposition == "accepted":
                search = (getattr(args, "search", "") or "").strip()
                given = getattr(args, "place", [])
                if not search and (given or rec.get("places_due")):
                    sys.stderr.write("--search takes a pattern that finds this fault, git grep -P; "
                                     "a --place needs that search\n")
                    return 2
                if search:
                    try:
                        places = same_fault.answer_places(repo_root, rec, search, given,
                                                    (args.rationale or "").strip(), path)
                    except ValueError as exc:
                        sys.stderr.write(f"{exc}\n")
                        return 2
            target = rec
            found = True
            old = rec.get("disposition")
            rec["disposition"] = args.disposition
            # This rejection follows approval; the close may not alter what the reviewer read.
            rec["after_approval"] = args.after_approval
            if args.disposition in REQUIRES_RATIONALE:
                rec["rationale"] = args.rationale.strip()
            elif args.disposition == "accepted":
                rec.pop("rationale", None)
                if places is not None:
                    rec["places"] = places
            if args.disposition != "accepted":
                rec.pop("places", None)
            if args.followup_issue_id:
                rec["followup_issue_id"] = args.followup_issue_id.strip()
            if args.disposition == "pending":
                rec.pop("resolved_at", None)
            elif old == "pending" or "resolved_at" not in rec:
                rec["resolved_at"] = _now_iso()
            try:
                _validate(rec, f"finding {args.finding_id}")
            except ValueError as exc:
                sys.stderr.write(f"{exc}\n")
                return 2
            break
    if not found:
        sys.stderr.write(f"finding {args.finding_id!r} not found in {path}\n")
        return 2
    _write_all(path, records)
    _write_answers(repo_root, args.issue_id, records)
    if target is not None:
        _sync_spillover(repo_root, args.issue_id, target)
    print(json.dumps({"set": args.finding_id, "disposition": args.disposition}))
    return 0


def cmd_unready(args: argparse.Namespace) -> int:
    path = _findings_path(repo_root := _resolve_repo_root(), args.issue_id)
    read, out = _answer_read(repo_root, args.issue_id, args.at), []
    for rec in _load(path):
        entry = read(rec) or {}
        if args.at != "HEAD" and not rec.get("after_approval"):   # what that commit says, whatever was answered since
            rec = {**rec, "disposition": "pending", **{k: entry[k] for k in ("disposition", *ANSWER_FIELDS) if k in entry}}
        in_scope, why = not rec.get("out_of_scope", False), None
        if rec.get("disposition") == "pending":
            why = "no answer yet" if in_scope or rec.get("severity") in ("blocker", "major") else None
        elif not rec.get("after_approval"):
            why = same_fault.unanswered(repo_root, rec, path) if in_scope else None
            if not why and rec.get("review") and any(rec.get(k) != entry.get(k) for k in ("disposition", "rationale", "places")):
                why = f"its answer is not committed in {answers_path('', args.issue_id)}"
        out += [{"id": rec.get("id"), "why": why}] if why else []
    print(json.dumps(out))
    return 0


def cmd_count(args: argparse.Namespace) -> int:
    repo_root = _resolve_repo_root()
    path = _findings_path(repo_root, args.issue_id)
    try:
        records = _load(path)
    except ValueError as exc:
        sys.stderr.write(f"{exc}\n")
        return 2
    if args.in_scope_pending:
        n = sum(
            1 for r in records
            if r.get("disposition") == "pending" and not r.get("out_of_scope", False)
        )
        print(n)
        return 0
    counts: dict[str, int] = {d: 0 for d in DISPOSITIONS}
    in_scope = 0
    out_scope = 0
    for r in records:
        d = r.get("disposition")
        if d in counts:
            counts[d] += 1
        if r.get("out_of_scope"):
            out_scope += 1
        else:
            in_scope += 1
    print(json.dumps({
        "total": len(records),
        "by_disposition": counts,
        "in_scope": in_scope,
        "out_of_scope": out_scope,
    }))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_add = sub.add_parser("add")
    p_add.add_argument("issue_id")
    p_add.add_argument("--source", required=True)
    p_add.add_argument("--allowed-files-json", default="")
    p_add.add_argument("--review", default="")
    p_add.set_defaults(func=cmd_add)

    p_list = sub.add_parser("list")
    p_list.add_argument("issue_id")
    p_list.add_argument("--only-pending", action="store_true")
    p_list.add_argument("--only-in-scope", action="store_true")
    p_list.set_defaults(func=cmd_list)

    p_set = sub.add_parser("set-disposition")
    p_set.add_argument("issue_id")
    p_set.add_argument("finding_id")
    p_set.add_argument("disposition")
    p_set.add_argument("--rationale", default="")
    p_set.add_argument("--followup-issue-id", default="")
    p_set.add_argument("--search", default="")
    p_set.add_argument("--place", action="append", default=[])
    p_set.add_argument("--after-approval", action="store_true")
    p_set.set_defaults(func=cmd_set_disposition)

    p_unready = sub.add_parser("unready")
    p_unready.add_argument("issue_id")
    p_unready.add_argument("--at", default="HEAD", help="the commit whose answers are asked about")
    p_unready.set_defaults(func=cmd_unready)

    p_count = sub.add_parser("count")
    p_count.add_argument("issue_id")
    p_count.add_argument("--in-scope-pending", action="store_true")
    p_count.set_defaults(func=cmd_count)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
