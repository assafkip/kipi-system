#!/usr/bin/env python3
"""review_cap_grants: the READER of extra-review-round grants (ASK-6627).

THE RULE (founder 2026-12-15): an extra review round is not a privileged command for the founder and not the
asking agent's word. It is a decision by a separate run, with a reason tied to evidence,
bound to one id and one content digest, good for one round, logged.

WHO WRITES. Only `q-system/.q-system/scripts/review-cap-decide.py` appends to the grants
ledger and the decisions log. This module has NO write path to either: a caller that
wants a grant has to go through the decision run, and the test
test_review_cap_decision.py::test_only_the_decision_script_writes_the_ledger fails when a
second file opens the ledger for writing. Consuming a grant is not a ledger write: the claim
that uses it records the grant id in the subject's OWN log (a PRD ledger `claim` event, an
issue `review_log` entry), and `used_ids` reads them back.

WHY NOT cap-ladder.py. It was the first candidate: it already takes work over a cap to a
fresh model. It does not fit. It runs every 2h over Linear tickets that hit a MERGE or
ATTEMPT cap, keeps a per-ticket rung counter, and ends in an RCA plus SPLIT / CLOSE /
BLOCKED-ON. A review round is claimed synchronously by a runner, per (id, content digest),
and needs a ledger the claim reads. What is reused is the part that is the same problem:
the fresh-model run (fable-escalate.call_fable: own process, no tools, packet on stdin, no
shared context with the asker), called from the decision script.

THE HONEST LIMIT. The ledger is a file the same unix user can write. The reader refuses a
record that is not well formed, that names the same actor for request and decision, or
that carries no evidence, so a careless self-grant fails. A deliberate forger with a shell
is outside what a file can stop; the founder chose that over a privileged gate on every PR.

Byte-identical twin in plugins/kipi-dsse/scripts/ (a plugin cannot import across plugin
roots once installed); tests pin the twin.
"""
from __future__ import annotations

import json
import os
import hashlib
import pwd

GRANTS_FILENAME = "review-cap-grants.jsonl"
DECISIONS_FILENAME = "review-cap-decisions.jsonl"
SEVERE = ("blocker", "major")
KINDS = ("standard", "adversarial")


def ledger_dir() -> str:
    # The home directory comes from the password database, never $HOME: $HOME is an env var
    # the asking agent sets, and a grant ledger it can redirect is no ledger.
    return os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".config", "kipi", "review-cap")


def _read_jsonl(path: str) -> list:
    try:
        with open(path, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except OSError:
        return []
    out = []
    for raw in lines:
        try:
            rec = json.loads(raw)
        except ValueError:
            continue
        if isinstance(rec, dict):
            out.append(rec)
    return out


def _bad(rec: dict, subject: str, kind: str, digest: str) -> str:
    """Why `rec` is not a usable grant for (subject, kind, digest); empty when it is."""
    if rec.get("subject") != subject:
        return "another id"
    if rec.get("review_kind") != kind:
        return "another review kind"
    if not digest or rec.get("digest") != digest:
        return "another content digest (the head moved since the decision)"
    gid = rec.get("id")
    if not isinstance(gid, str) or not gid:
        return "no grant id"
    if rec.get("extra_rounds") != 1 or isinstance(rec.get("extra_rounds"), bool):
        return "not exactly one round"
    req, dec = rec.get("requested_by"), rec.get("decided_by")
    if not req or not dec:
        return "requester or decider not recorded"
    if req == dec:
        return "decided by the same actor that requested it"
    if rec.get("requested_session") and rec.get("requested_session") == rec.get("decided_session"):
        return "decided in the same session that requested it"
    if not isinstance(rec.get("reason"), str) or not rec["reason"].strip():
        return "no reason"
    ev = rec.get("evidence")
    if not isinstance(ev, dict):
        return "no evidence"
    open_severe = [f for f in ev.get("open_findings", [])
                   if isinstance(f, dict) and f.get("id") and f.get("severity") in SEVERE]
    if not open_severe and ev.get("delta") is not True:
        return "evidence shows no open blocker or major and no new delta"
    return ""


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def decision_for(rec: dict, decisions: list) -> str:
    """'' when the decisions log holds the row that decided `rec`, else why not.

    ASK-6627: the grants ledger is a file any same-user process can append to, and a row
    written by hand passed every field check in _bad. The decision run writes a second row
    to the decisions log when it grants; this asks for that row. It must carry the same
    grant id, the same digest and subject, and the sha256 of the same reason text. A grant
    with no such row is refused, so a forger has to edit two files, and the PreToolUse
    guard refuses writes to both. The honest limit above still holds for a raw shell.
    """
    gid = rec.get("id")
    for d in decisions:
        if d.get("outcome") != "granted" or d.get("grant_id") != gid:
            continue
        ev = d.get("evidence") if isinstance(d.get("evidence"), dict) else {}
        digest = d.get("digest") or ev.get("digest")
        rsha = d.get("reason_sha256") or (_sha(d["reason"]) if isinstance(d.get("reason"), str) else "")
        if (d.get("subject") == rec.get("subject") and d.get("review_kind") == rec.get("review_kind")
                and digest and digest == rec.get("digest")
                and isinstance(rec.get("reason"), str) and rsha == _sha(rec["reason"])):
            return ""
    return "no matching decision row in the decisions log (the grant was not made by the decision run)"


def _decisions_path(grants_path: str) -> str:
    return os.path.join(os.path.dirname(grants_path), DECISIONS_FILENAME)


def read_grant(subject: str, kind: str, digest: str, used_ids=(), path: str = ""):
    """(grant_record|None, why). The first valid unused grant for this exact id, kind and digest.

    `why` explains the refusal when there is none, so the refusal message can say whether
    the grant is missing, for another sha, used, or self-written. `path` is for tests only.
    """
    p = path or os.path.join(ledger_dir(), GRANTS_FILENAME)
    recs = [r for r in _read_jsonl(p) if r.get("subject") == subject]
    decisions = _read_jsonl(_decisions_path(p))
    if not recs:
        return None, "no grant on file for this id"
    used = set(used_ids)
    reasons = []
    for rec in recs:
        bad = _bad(rec, subject, kind, digest) or decision_for(rec, decisions)
        if bad:
            reasons.append(bad)
            continue
        if rec["id"] in used:
            reasons.append("already used")
            continue
        return rec, ""
    return None, "; ".join(sorted(set(reasons))) or "no usable grant"


def cannot_earn(evidence: dict, existing: list) -> str:
    """Why `evidence` earns no grant, or '' when it does. Pure: no model, no write.

    The ONE statement of the decision gate. review-cap-decide.py enforces it before it pays
    for a judge, and the runners ask it before a refusal names the decision run, so a
    refusal never points at a grant the gate will refuse. Scar (PR #1202 round 3, then the
    state walk): the gate lived only in the decision script, so a runner that could not see
    it sent agents to a command that refused the very state they were in. A record only
    counts as an existing grant when the reader would accept it: a self-written row at this
    digest is no grant, and counting it would block the real one for that digest.
    """
    digest = evidence.get("digest")
    if not digest:
        return "no content digest, so a grant could not be bound to a head"
    severe = [f for f in evidence.get("open_findings", [])
              if isinstance(f, dict) and f.get("id") and f.get("severity") in SEVERE]
    if not severe and evidence.get("delta") is not True:
        return ("no open blocker or major and no new delta since the last round: "
                "another round would re-read what the last round already saw")
    for g in existing:
        if (g.get("subject") == evidence.get("subject")
                and g.get("review_kind") == evidence.get("review_kind")
                and g.get("digest") == digest
                and not _bad(g, evidence.get("subject"), evidence.get("review_kind"), digest)):
            return "a grant for this id, kind and digest already exists (one round per digest)"
    return ""


def existing_grants(path: str = "") -> list:
    """Grants the decision run made: a row with no decision row is not a grant (ASK-6627)."""
    p = path or os.path.join(ledger_dir(), GRANTS_FILENAME)
    decisions = _read_jsonl(_decisions_path(p))
    return [r for r in _read_jsonl(p) if not decision_for(r, decisions)]


def decide_help(subject_type: str, subject: str, kind: str, evidence=None, existing=None) -> str:
    """The refusal's next step. The decision run is named only when it would not refuse.

    Never a founder command. With `evidence`, the gate is asked first: a state the gate
    refuses gets the reason and the way out instead of a command that cannot work.
    """
    if evidence is not None:
        why_not = cannot_earn(evidence, existing or [])
        if why_not:
            return (f"No grant can be earned from this state ({why_not}). Triage the findings "
                    f"already recorded and close. The decision run becomes reachable when the "
                    f"content changes or a blocker or major is open.")
    return (f"For another round, ask the decision run: python3 q-system/.q-system/scripts/"
            f"review-cap-decide.py --subject {subject_type} --id {subject} --review-kind {kind} "
            f"--why \"<why another round is needed>\". It grants one round only when a blocker "
            f"or major is still open or the content changed since the last round, and logs "
            f"the grant or the refusal either way.")
