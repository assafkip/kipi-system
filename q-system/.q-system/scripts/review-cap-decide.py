#!/usr/bin/env python3
"""review-cap-decide.py: the decision run that grants ONE extra review round (ASK-6627).

Founder, 2026-12-15: a privileged command for him on every new PR is overkill; Sana decides
whether another round is necessary, and "this can't be only enforced in prose. Must be
code." This script IS that decision, and the only writer of the grants ledger.

HOW IT WORKS (a runner refused a claim and printed this command):
  1. It asks the subject's own runner for the evidence (`cap-evidence`): the content digest
     now, the digest the last same-kind round reviewed, the findings still pending with id
     and severity. The asker supplies only its reason in prose, never the evidence.
  2. GATE, in code, before any model is paid for: a grant needs an open blocker or major, or
     a delta (the content changed since the last round). Neither: refused and logged. One
     grant per (id, kind, digest).
  3. JUDGE: a fresh model run (fable-escalate.call_fable, own process, no tools, packet on
     stdin, no shared context with the asker) reads the evidence and the asker's reason and
     answers GRANT or REFUSE with a reason. It can only narrow the gate, never widen it. An
     unreadable, failed or timed-out answer is a refusal.
  4. A grant row is appended: id, review kind, digest, one round, the requester, the
     deciding run (an id minted HERE, never taken from the caller), the evidence, the reason.
  5. Every outcome, grant or refusal, is appended to the decisions log with its reason, so
     "a PR got another round with no reason" is a grep, not a memory.

WHY NOT cap-ladder.py (recorded here, per the brief). It is the fleet's cap path for
Linear tickets that hit a merge or attempt cap: a 2-hourly sweep, a per-ticket rung counter,
an RCA and SPLIT / CLOSE / BLOCKED-ON. A review round is claimed synchronously by a runner
for one (id, digest) and needs a ledger that claim reads. The shared part is the fresh-model
run, and that is reused (call_fable), so there is one such mechanism, not two.

THE ENFORCED PIECES (each has a red/green test in tests/test_review_cap_decision.py):
  - only this file appends to the ledger or the decisions log (the test scans the tree);
  - the reader (plugins/*/scripts/review_cap_grants.py) refuses a grant that is missing,
    for another id or digest, used, written with requester == decider, or with no evidence;
  - this script refuses an unidentified requester: with no session id it cannot show the
    deciding run is a different one.

THE LIMIT, STATED. The ledger is a file the same unix user can write. This stops a careless
or self-serving grant, not a deliberate forger with a shell.
"""
from __future__ import annotations

import argparse
import fcntl
import glob
import hashlib
import importlib.util
import json
import os
import pwd
import subprocess
import sys
import uuid
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
SEVERE = ("blocker", "major")
SUBJECTS = {"issue": ("kipi-dsse", "issue_runner.py"), "prd": ("prd-os", "prd_runner.py")}
JUDGE_TIMEOUT = 180
EVIDENCE_TIMEOUT = 120


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def requester_session(env=None) -> str:
    """The session that is asking. Read from the process env, never from an argument."""
    env = os.environ if env is None else env
    for var in ("CLAUDE_CODE_SESSION_ID", "CLAUDE_SESSION_ID", "KIPI_SESSION_ID"):
        if env.get(var):
            return env[var]
    return ""


def find_runner(subject_type: str, repo_root: str) -> str:
    plugin, name = SUBJECTS[subject_type]
    cands = [os.path.join(repo_root, "plugins", plugin, "scripts", name)]
    cands += sorted(glob.glob(os.path.expanduser(
        f"~/.claude/plugins/marketplaces/*/plugins/{plugin}/scripts/{name}")))
    return next((c for c in cands if os.path.isfile(c)), "")


def _load_grants_module(runner: str):
    path = os.path.join(os.path.dirname(runner), "review_cap_grants.py")
    spec = importlib.util.spec_from_file_location("review_cap_grants_decide", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# Every refusal ends in a step the asking agent can take from that state. Scar (the PR #1202
# state walk): refusals said what was wrong and not what to do, and two of them sent the
# agent to a state the same code refused. test_review_cap_state_walk takes each step.
NEXT = {
    "no-runner": "run it from the repo that holds the runner, or pass --repo-root <that repo>.",
    "no-module": "use a runner whose folder also holds review_cap_grants.py: pass --repo-root of "
                 "a repo with plugins/ installed, or --runner.",
    "no-session": "run it from the agent session that is asking; the session id comes from the "
                  "session's environment, never an argument.",
    "no-reason": "pass --why with the reason another round is needed.",
    "evidence": "run it from the issue's worktree (or a repo holding the PRD) so the runner can "
                "compute the evidence.",
    "no-digest": "run it from a git worktree that holds the files, or make sure the PRD spec exists.",
    "no-grounds": "triage what is already recorded and close. Ask again when a blocker or major "
                  "is open or the content has changed since the last round.",
    "dup": "claim the round with that grant if it is unused; if it is used, change the content "
           "and ask again.",
    "judge-down": "ask again with the same command; the decision run failed or timed out.",
    "judge-no": "address what the reason names (an open finding, or a change in content), then "
                "ask again.",
}


def _with_next(reason: str, key: str) -> str:
    return f"{reason} Next: {NEXT[key]}"


def _refuse_without_module(args, why: str) -> int:
    """A refusal that needs nothing from the runner's grants module, and is still logged.

    Scar (PR #1202 round 3): the module load ran first, so a runner with no
    review_cap_grants.py beside it died in FileNotFoundError before any row existed and the
    asker saw a traceback with nothing in the decisions log. The log's name and directory are
    fixed here for that case only; the ledger dir comes from the password database, never
    $HOME, for the same reason the reader's does.
    """
    ldir = args.ledger_dir or os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".config", "kipi",
                                           "review-cap")
    _append(os.path.join(ldir, "review-cap-decisions.jsonl"),
            {"at": _now(), "subject_type": args.subject, "subject": args.id,
             "review_kind": args.review_kind, "outcome": "refused", "reason": why,
             "asked_because": args.why})
    sys.stderr.write(f"refused: {why}\n")
    return 2


def collect_evidence(subject_type: str, subject: str, kind: str, repo_root: str, runner: str):
    """(evidence|None, failure). The subject's own runner computes it from its own files."""
    argv = [sys.executable, runner, "--repo-root", repo_root, "cap-evidence"]
    argv += ([subject, "--kind", kind] if subject_type == "prd" else ["--kind", kind])
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=EVIDENCE_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, f"evidence run failed: {exc}"
    if proc.returncode != 0:
        return None, f"evidence run exit {proc.returncode}: {(proc.stderr or '').strip()[:200]}"
    try:
        ev = json.loads(proc.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return None, "evidence run printed no JSON"
    if not isinstance(ev, dict) or ev.get("subject") != subject:
        return None, "evidence is for another subject"
    return ev, ""


def gate(evidence: dict, existing: list, grants) -> str:
    """Refusal reason, or '' when the evidence earns a grant. Pure: no model, no write.

    The rule itself is review_cap_grants.cannot_earn, in the reader the runners load, so the
    gate here and the runner's choice to name this command cannot drift apart.
    """
    return grants.cannot_earn(evidence, existing)


def build_packet(evidence: dict, why: str) -> str:
    return (
        "You are Sana, the systems engineer who decides whether a review round past the cap is "
        "necessary. Answer from the evidence below only. Grant ONE more round only if it is "
        "needed: a blocker or major is still open, or the content changed in a part the last "
        "round did not see. Refuse if the asker is re-reviewing for comfort.\n\n"
        f"EVIDENCE (computed from the subject's own files):\n{json.dumps(evidence, indent=2)}\n\n"
        f"THE ASKER'S REASON (a claim, not evidence):\n{why}\n\n"
        'Reply with exactly one line of JSON: {"decision": "GRANT" or "REFUSE", "reason": "..."}. '
        "The reason names the finding ids and severities or the delta that decide it.")


def default_judge(packet: str):
    """(text|None, failure). The fleet's one fresh-model run, from fable-escalate.py."""
    path = os.path.join(HERE, "fable-escalate.py")
    spec = importlib.util.spec_from_file_location("fable_escalate_decide", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.call_fable(packet, JUDGE_TIMEOUT)


def parse_verdict(text) -> tuple:
    """(granted, reason). Anything but an exact GRANT with a reason is a refusal."""
    for line in reversed((text or "").strip().splitlines()):
        line = line.strip().strip("`")
        if line.startswith("{"):
            try:
                v = json.loads(line)
            except ValueError:
                return False, "the decision run answered with unreadable JSON"
            reason = v.get("reason") if isinstance(v, dict) else None
            if not isinstance(reason, str) or not reason.strip():
                return False, "the decision run gave no reason"
            return v.get("decision") == "GRANT", reason.strip()
    return False, "the decision run gave no JSON verdict"


def _append(path: str, rec: dict) -> None:
    """The only append to the ledger and the decisions log, under an flock."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            fh.write(json.dumps(rec, sort_keys=True) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def run(argv: list, env=None, judge=None, evidence_fn=None) -> int:
    """`judge` and `evidence_fn` exist so tests fake the model run and the runner call."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--subject", choices=sorted(SUBJECTS), required=True)
    ap.add_argument("--id", required=True)
    ap.add_argument("--review-kind", choices=("standard", "adversarial"), default="standard")
    ap.add_argument("--why", required=True, help="why another round is needed (a claim, not evidence)")
    ap.add_argument("--repo-root", default=os.getcwd())
    ap.add_argument("--runner", default="")
    ap.add_argument("--ledger-dir", default="", help="tests only; the readers never look here")
    args = ap.parse_args(argv)

    runner = args.runner or find_runner(args.subject, args.repo_root)
    if not runner:
        return _refuse_without_module(
            args, _with_next(f"no {args.subject} runner found under the repo root", "no-runner"))
    try:
        grants = _load_grants_module(runner)
    except (OSError, ImportError, SyntaxError, AttributeError) as exc:
        return _refuse_without_module(
            args, _with_next(f"the resolved runner has no usable review_cap_grants.py beside it "
                             f"({type(exc).__name__}); fail closed", "no-module"))
    if not callable(getattr(grants, "cannot_earn", None)):
        # PR #1208 round 1: an installed plugin copy older than this gate has a reader with no
        # cannot_earn. The load guard above passes it, and the gate then raised AttributeError:
        # exit 1, no decisions row. Same class as the missing module, same logged refusal.
        return _refuse_without_module(
            args, _with_next("the resolved runner's review_cap_grants.py predates the shared "
                             "gate (no cannot_earn); fail closed", "no-module"))
    ldir = args.ledger_dir or grants.ledger_dir()
    grants_path = os.path.join(ldir, grants.GRANTS_FILENAME)
    log_path = os.path.join(ldir, grants.DECISIONS_FILENAME)
    req_sid = requester_session(env)
    decided_session = str(uuid.uuid4())
    base = {"at": _now(), "subject_type": args.subject, "subject": args.id,
            "review_kind": args.review_kind, "requested_by": f"session:{req_sid}" if req_sid else "",
            "requested_session": req_sid, "decided_by": f"decision-run:{decided_session}",
            "decided_session": decided_session, "asked_because": args.why}

    def refuse(reason: str, evidence=None) -> int:
        _append(log_path, {**base, "outcome": "refused", "reason": reason, "evidence": evidence})
        sys.stderr.write(f"refused: {reason}\n")
        return 2

    if not req_sid:
        return refuse(_with_next("the requester is unidentified (no session id), so a separate "
                                 "deciding run cannot be shown", "no-session"))
    if not args.why.strip():
        return refuse(_with_next("no reason given", "no-reason"))
    ev, fail = (evidence_fn or collect_evidence)(args.subject, args.id, args.review_kind,
                                                 args.repo_root, runner)
    if ev is None:
        return refuse(_with_next(fail, "evidence"))
    why_not = gate(ev, grants.existing_grants(grants_path), grants)
    if why_not:
        key = ("no-digest" if why_not.startswith("no content digest")
               else "dup" if "already exists" in why_not else "no-grounds")
        return refuse(_with_next(why_not, key), ev)
    text, failure = (judge or default_judge)(build_packet(ev, args.why))
    if text is None:
        return refuse(_with_next(f"the decision run did not answer ({failure})", "judge-down"), ev)
    granted, reason = parse_verdict(text)
    if not granted:
        return refuse(_with_next(f"the decision run refused: {reason}", "judge-no"), ev)
    grant = {**base, "id": f"grant-{uuid.uuid4()}", "extra_rounds": 1, "digest": ev["digest"],
             "reason": reason, "evidence": {
                 "open_findings": ev.get("open_findings", []), "delta": ev.get("delta") is True,
                 "last_reviewed_digest": ev.get("last_reviewed_digest", "")}}
    # digest and reason_sha256 are what the reader matches the grant row against (ASK-6627).
    _append(log_path, {**base, "outcome": "granted", "grant_id": grant["id"], "reason": reason,
                       "digest": ev["digest"],
                       "reason_sha256": hashlib.sha256(reason.encode("utf-8")).hexdigest(),
                       "evidence": ev})
    # Decision row first: a reader that sees the grant must find its decision (ASK-6627);
    # a decision row with no grant row is harmless.
    _append(grants_path, grant)
    print(json.dumps({"granted": True, "grant_id": grant["id"], "digest": ev["digest"],
                      "reason": reason}))
    return 0


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
