#!/usr/bin/env python3
"""review_rounds: PRD review rounds counted, capped and scoped in code (ASK-6627).

WHY. The five reviewer rules (report only what would hurt, a pattern is one finding, later
rounds review only the delta, a closed finding stays closed, zero findings approves) were
prompt text in /prd-review, pinned only by tests/test_reviewer_five_rules.py. Founder,
2026-12-15: "this can't be only enforced in prose. Must be code". Founder ruling
2026-11-14: "one review per issue through pr-review-agent.sh, a second round only for a
blocker or major, delta only." prd_runner.py had no round count, so nothing refused a
fourth /prd-review and nothing dropped a later finding that sat outside what changed.

THE CAP IS FIXED, NOT SIZED. An issue's cap comes from check_budget's diff size class; a
PRD has no diff, so there is no class to read. A fixed small cap is the founder's own
ruling: standard 2 and adversarial 1 (the L row of check_budget.DEPTH), and a SECOND
standard round only when the first recorded a blocker or major. Past that a round
needs a grant from the decision run (review_cap_grants.read_grant, written only by
q-system/.q-system/scripts/review-cap-decide.py): bound to this PRD and the spec text's
sha256, one round, evidence-gated. Never an env var, never the asking agent's word.

ONE WRITER. The ledger `<findings_dir>/<prd-id>-review-rounds.jsonl` is appended only by
`_append` below, under an flock, from `begin` and `complete`. prd_runner `review-round`
and findings_writer `add` / `record-review` both go through them, so a reviewer pass cannot
be recorded without its round being counted (findings_writer begins one itself when none is
claimed, which is why skipping the claim skips nothing).

THE DELTA is a unified diff of the PRD text the last SAME-KIND round reviewed against the
text now. A later round's finding must cite a line of it (`cites`, e.g. `<prd-id>.md:42`),
must not reopen a closed finding, and is otherwise dropped, logged into the ledger and
printed. The filter itself is review_discipline.drop_rows, shared with pr-review-agent.sh.
"""
from __future__ import annotations

import difflib
import fcntl
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path

import review_cap_grants as grants
import review_discipline as rd

KINDS = ("standard", "adversarial")
# The L row of kipi-dsse check_budget.DEPTH. See the module note for why it is fixed.
CAPS = {"standard": 2, "adversarial": 1}
SECOND_ROUND_SEVERITIES = ("blocker", "major")


class RoundRefused(Exception):
    """A round the cap or the second-round rule refuses. str() is the message to print."""


def kind_of(source: str) -> str:
    return "adversarial" if str(source).endswith("adversarial") else "standard"


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def ledger_path(cfg, prd_id: str) -> Path:
    return cfg.findings_dir / f"{prd_id}-review-rounds.jsonl"


def _snap_dir(cfg) -> Path:
    return cfg.findings_dir / "review-snapshots"


def spec_path(cfg, prd_id: str) -> Path:
    return cfg.prds_dir / f"{prd_id}.md"


def load(cfg, prd_id: str) -> list:
    p = ledger_path(cfg, prd_id)
    if not p.is_file():
        return []
    out = []
    for n, raw in enumerate(p.read_text().splitlines(), start=1):
        if not raw.strip():
            continue
        try:
            rec = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{p}:{n}: invalid JSON: {exc}") from exc
        if not isinstance(rec, dict):
            raise ValueError(f"{p}:{n}: not an object")
        out.append(rec)
    return out


def _append(cfg, prd_id: str, rec: dict) -> None:
    """The only writer of the ledger."""
    p = ledger_path(cfg, prd_id)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf-8") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            fh.write(json.dumps(rec, sort_keys=True) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def _open_claim(events: list, kind: str):
    done = {(e.get("kind"), e.get("round")) for e in events if e.get("event") == "complete"}
    for e in reversed(events):
        if e.get("event") == "claim" and e.get("kind") == kind and (kind, e.get("round")) not in done:
            return e
    return None


def spec_digest(cfg, prd_id: str) -> str:
    """The content digest a grant is bound to: sha256 of the spec text, the same value a
    completed round stores as its `snapshot`, so "last reviewed" and "now" compare directly."""
    sp = spec_path(cfg, prd_id)
    return hashlib.sha256(sp.read_text().encode("utf-8")).hexdigest() if sp.is_file() else ""


def evidence(cfg, prd_id: str, kind: str) -> dict:
    """What the decision run reads about this PRD, computed from files and never from the
    asker's words: the digest now, the digest the last same-kind round reviewed, the pending
    findings with their severity."""
    events = load(cfg, prd_id)
    done = [e for e in events if e.get("event") == "complete" and e.get("kind") == kind]
    last = done[-1].get("snapshot", "") if done else ""
    now = spec_digest(cfg, prd_id)
    findings = []
    fp = cfg.findings_dir / f"{prd_id}-findings.jsonl"
    if fp.is_file():
        for raw in fp.read_text().splitlines():
            try:
                rec = json.loads(raw)
            except ValueError:
                continue
            if isinstance(rec, dict) and rec.get("disposition") == "pending":
                findings.append({"id": rec.get("id"), "severity": rec.get("severity")})
    return {"subject_type": "prd", "subject": prd_id, "review_kind": kind, "digest": now,
            "last_reviewed_digest": last, "delta": bool(last) and now != last,
            "open_findings": findings, "rounds_used": len([e for e in events
                                                           if e.get("event") == "claim" and e.get("kind") == kind])}


def check(cfg, prd_id: str, kind: str, grants_path: str = "") -> dict:
    """What a claim of `kind` would do, without writing. Raises RoundRefused on a refusal.

    A refusal is lifted only by a grant for this PRD, this kind and this exact spec digest
    that no earlier claim used. The grant id rides back in the result so `begin` records it
    on the claim event, which is what "used" means.
    """
    if kind not in KINDS:
        raise RoundRefused(f"kind must be one of {KINDS}; got {kind!r}")
    events = load(cfg, prd_id)
    open_claim = _open_claim(events, kind)
    claims = [e for e in events if e.get("event") == "claim" and e.get("kind") == kind]
    if open_claim:
        return {"round": open_claim["round"], "reuse": True, "claims": len(claims)}
    n = len(claims)
    refusal = ""
    if n >= CAPS[kind]:
        refusal = (f"review cap reached for {kind} on {prd_id}: {n}/{CAPS[kind]} rounds used. "
                   f"Resolve the findings already recorded instead of running another review.")
    elif kind == "standard" and n >= 1:
        prev = [e for e in events if e.get("event") == "complete" and e.get("kind") == kind]
        raised = {r.get("severity") for e in prev[-1:] for r in e.get("rows", [])}
        if not raised & set(SECOND_ROUND_SEVERITIES):
            refusal = (f"a second {kind} round on {prd_id} needs the first to have recorded a blocker "
                       f"or major (founder ruling 2026-11-14: a second round only for a blocker or "
                       f"major, delta only). Round {n} recorded none"
                       + (" (it never completed)" if not prev else "") + ".")
    if not refusal:
        return {"round": n + 1, "reuse": False, "claims": n}
    used = {e.get("grant") for e in events if e.get("grant")}
    grant, why = grants.read_grant(prd_id, kind, spec_digest(cfg, prd_id), used, grants_path)
    if grant is None:
        # The decision run is named only when its gate would not refuse this state.
        help_ = grants.decide_help("prd", prd_id, kind, evidence(cfg, prd_id, kind),
                                   grants.existing_grants(grants_path))
        raise RoundRefused(f"{refusal} No grant: {why}. {help_}")
    return {"round": n + 1, "reuse": False, "claims": n, "grant": grant["id"]}


class Round:
    def __init__(self, number, kind, prior_blocks, delta, doc):
        self.number, self.kind = number, kind
        self.prior_blocks, self.delta, self.doc = prior_blocks, delta, doc


def _snapshot_text(cfg, sha: str):
    p = _snap_dir(cfg) / f"{sha}.md"
    return p.read_text() if p.is_file() else None


def begin(cfg, prd_id: str, kind: str, grants_path: str = "") -> Round:
    """Claim a round (or reuse the open one) and build what its filter needs."""
    sp = spec_path(cfg, prd_id)
    if not sp.is_file():
        raise RoundRefused(f"PRD spec not found: {sp}")
    got = check(cfg, prd_id, kind, grants_path)
    events = load(cfg, prd_id)
    if not got["reuse"]:
        claim = {"event": "claim", "kind": kind, "round": got["round"], "at": _now()}
        if got.get("grant"):
            claim["grant"] = got["grant"]  # the use: read back as `used` by the next check
        _append(cfg, prd_id, claim)
    done = [e for e in events if e.get("event") == "complete" and e.get("kind") == kind]
    doc = f"{prd_id}.md"
    prior_blocks = [[rd.make_row(r["severity"], r["claim"], r.get("loc", "")) for r in e.get("rows", [])]
                    for e in done]
    delta = None
    if done:
        old = _snapshot_text(cfg, done[-1].get("snapshot", ""))
        if old is None:
            # No snapshot to diff against: a full later round applies closure only, the
            # same fallback pr-review-agent.sh takes when it cannot build the delta.
            delta = None
        else:
            delta = "\n".join(difflib.unified_diff(
                old.splitlines(), sp.read_text().splitlines(), f"a/{doc}", f"b/{doc}", lineterm="", n=0)) + "\n"
    return Round(got["round"], kind, prior_blocks, delta, doc)


def apply_filter(rnd: Round, items: list) -> tuple:
    """items: [{severity, body, cites}] -> (kept, dropped[(item, reason)]). Round 1 keeps all."""
    rows = [rd.make_row(i["severity"], i["body"], i.get("cites", "")) for i in items]
    drops = rd.drop_rows(rows, rnd.prior_blocks, rnd.delta, doc_mode=True, default_file=rnd.doc)
    gone = {id(r): why for r, why in drops}
    kept, dropped = [], []
    for item, row in zip(items, rows):
        if id(row) in gone:
            dropped.append((item, gone[id(row)]))
        else:
            kept.append(item)
    return kept, dropped


def complete(cfg, prd_id: str, rnd: Round, kept: list, dropped: list) -> None:
    """Close the round: its kept rows and the dropped ones, plus the text it reviewed."""
    sp = spec_path(cfg, prd_id)
    text = sp.read_text()
    sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
    snap = _snap_dir(cfg) / f"{sha}.md"
    if not snap.is_file():
        snap.parent.mkdir(parents=True, exist_ok=True)
        snap.write_text(text)
    _append(cfg, prd_id, {
        "event": "complete", "kind": rnd.kind, "round": rnd.number, "at": _now(), "snapshot": sha,
        "rows": [{"severity": i["severity"], "claim": i["body"], "loc": i.get("cites", "")} for i in kept],
        "dropped": [{"severity": i["severity"], "claim": i["body"], "loc": i.get("cites", ""), "why": why}
                    for i, why in dropped],
    })
