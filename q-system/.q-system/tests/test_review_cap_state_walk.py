"""State walk and remedy-versus-refusal for the review cap (ASK-6627, PR #1202 round-3 RCA).

THE CLASS THIS CATCHES. PR #1202 hit its 3-round cap with three findings open, and 57 review
tests were green the whole time. Each mutant flipped a condition inside a state the author
had thought of. None removed a state, so none could fail on a state nobody built. Two of the
three bugs were the same shape: a refusal named a remedy that the same code refused from
that very state (a claimed round whose reviewer died: the runner said "ask the decision run",
the decision gate said no). This file builds the states instead of the conditions.

TWO CHECKS, ONE ENGINE.
  1. test_every_state_has_a_reachable_exit: every state of an issue or a PRD (below cap, at
     cap, claimed and unfinished, spent, grant pending/used/for another sha/self-written,
     open blocker or major vs none, delta vs none) is built from real runner code. A refusal
     must name a remedy, and each remedy it names is EXECUTED against a fresh copy of that
     state: the decision run must grant and the re-claim must then succeed.
  2. test_every_decision_run_refusal_names_an_action_that_works: each refusal the decision
     script can print is produced, must say what to do next, and that action is taken.

Every ledger lives under tmp_path. The decision run's judge is faked (no model call); the
gate, the evidence, the reader and both runners are the real code.
"""
from __future__ import annotations

import ast
import contextlib
import functools
import importlib.util
import io
import json
import os
import re
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
DSSE = ROOT / "plugins/kipi-dsse/scripts"
PRDOS = ROOT / "plugins/prd-os/scripts"
DECIDE = ROOT / "q-system/.q-system/scripts/review-cap-decide.py"


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# The issue fixtures are the ones the issue-runner suites already use (a real L change, so the
# standard cap is 2 and the adversarial cap is 1).
sys.path.insert(0, str(DSSE))
_rr = _load(DSSE / "test_review_rounds_in_code.py", "_walk_issue_fixtures")
import issue_runner  # noqa: E402
import review_cap_grants  # noqa: E402

sys.path.append(str(PRDOS))  # appended: the twin modules above must win the shared names
import review_rounds  # noqa: E402

decide = _load(DECIDE, "review_cap_decide_walk")
ASKER = {"CLAUDE_CODE_SESSION_ID": "session-asker"}


@pytest.fixture(autouse=True)
def _no_worker_classifier(monkeypatch):
    monkeypatch.delenv("KIPI_SIZE_CLASSIFIER", raising=False)


class GrantJudge:
    """The decision run's model, faked: always GRANT. The gate in front of it is real, so a
    state the gate refuses is refused here exactly as in production."""

    def __call__(self, packet):
        return '{"decision": "GRANT", "reason": "an open finding or a delta decides it"}', None


# ---- the two subjects, driven through their real runner code ---------------------------------

class Issue:
    subject_type = "issue"

    def __init__(self, tmp_path, monkeypatch):
        self.repo = _rr.l_repo(tmp_path)
        self.paths = issue_runner.Paths(self.repo)
        self.id = issue_runner._read_state(self.paths)["issue_id"]
        self.ledger_dir = tmp_path / "ledger"
        self.ledger_dir.mkdir()
        self.ledger = self.ledger_dir / review_cap_grants.GRANTS_FILENAME
        monkeypatch.setattr(issue_runner, "_grant_reader",
                            functools.partial(review_cap_grants.read_grant, path=str(self.ledger)))
        monkeypatch.setattr(issue_runner, "_grant_ledger", str(self.ledger))
        self.runner = str(DSSE / "issue_runner.py")
        self.edits = 0

    def claim(self, kind, dry=False):
        err = io.StringIO()
        out = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
            rc = issue_runner.cmd_record_review(
                self.paths, types.SimpleNamespace(kind=kind, dry=dry))
        if dry:
            return json.loads(out.getvalue())["would_claim"], json.loads(out.getvalue())["refusal"]
        return rc == 0, err.getvalue()

    def finish(self, kind, sevs):
        src = "codex-review" if kind == "standard" else "codex-adversarial"
        if sevs:
            items = [{"severity": s, "body": f"{s} finding {self.edits}-{i}",
                      "affected_path": "scripts/big.py:5"} for i, s in enumerate(sevs)]
            r = _rr.add_findings(self.repo, src, items)
            assert r.returncode == 0, r.stderr
        # The path /issue-review tells the agent to write. It is inside the worktree, and a
        # state that ignored it hid a delta that never went away (see the walk's facts test).
        art = self.repo / ".prd-os/reviews" / f"{self.id}-{kind}.md"
        art.parent.mkdir(parents=True, exist_ok=True)
        art.write_text("reviewer ran\n")
        r = _rr._issue(self.repo, "complete-review", kind, "--verdict", "REQUEST CHANGES (walk)",
                       "--evidence-file", str(art))
        assert r.returncode == 0, r.stderr

    def edit(self):
        self.edits += 1
        big = self.repo / "scripts/big.py"
        big.write_text(big.read_text() + f"\n# edit {self.edits}\n")

    def resolve(self):
        f = next((self.repo / ".prd-os").glob(f"**/{self.id}-findings.jsonl"), None)
        if f:
            rows = [json.loads(x) for x in f.read_text().splitlines()]
            for r in rows:
                r["disposition"] = "accepted"
            f.write_text("".join(json.dumps(r) + "\n" for r in rows))

    def digest(self):
        return issue_runner._review_tree(self.paths)

    def evidence(self, kind):
        return issue_runner._cap_evidence(self.paths, issue_runner._read_state(self.paths), kind)

    def record_missing_findings(self, kind):
        """The remedy "Record its findings with issue_findings.py add first"."""
        src = "codex-review" if kind == "standard" else "codex-adversarial"
        r = _rr.add_findings(self.repo, src, [{"severity": "blocker", "body": "the real finding",
                                               "affected_path": "scripts/big.py:5"}])
        assert r.returncode == 0, r.stderr


class Prd:
    subject_type = "prd"

    def __init__(self, tmp_path, monkeypatch):
        self.id = "PRD-WALK"
        self.cfg = types.SimpleNamespace(findings_dir=tmp_path / "findings", prds_dir=tmp_path / "prds")
        self.cfg.prds_dir.mkdir()
        self.cfg.findings_dir.mkdir()
        self.spec = self.cfg.prds_dir / f"{self.id}.md"
        self.spec.write_text("".join(f"line {i}\n" for i in range(30)))
        self.ledger_dir = tmp_path / "ledger"
        self.ledger_dir.mkdir()
        self.ledger = self.ledger_dir / review_cap_grants.GRANTS_FILENAME
        self.runner = str(PRDOS / "prd_runner.py")
        self.rounds, self.edits, self.n = {}, 0, 0

    def claim(self, kind, dry=False):
        try:
            if dry:
                review_rounds.check(self.cfg, self.id, kind, str(self.ledger))
            else:
                self.rounds[kind] = review_rounds.begin(self.cfg, self.id, kind, str(self.ledger))
            return True, ""
        except review_rounds.RoundRefused as exc:
            return False, str(exc)

    def _findings_file(self):
        return self.cfg.findings_dir / f"{self.id}-findings.jsonl"

    def finish(self, kind, sevs):
        kept = []
        with open(self._findings_file(), "a") as fh:
            for s in sevs:
                self.n += 1
                fh.write(json.dumps({"id": f"finding-{self.n}", "severity": s,
                                     "disposition": "pending"}) + "\n")
                kept.append({"severity": s, "body": f"{s} {self.n}", "cites": "3"})
        review_rounds.complete(self.cfg, self.id, self.rounds[kind], kept, [])

    def edit(self):
        self.edits += 1
        self.spec.write_text(self.spec.read_text() + f"added {self.edits}\n")

    def resolve(self):
        f = self._findings_file()
        if f.is_file():
            rows = [json.loads(x) for x in f.read_text().splitlines()]
            for r in rows:
                r["disposition"] = "accepted"
            f.write_text("".join(json.dumps(r) + "\n" for r in rows))

    def digest(self):
        return review_rounds.spec_digest(self.cfg, self.id)

    def evidence(self, kind):
        return review_rounds.evidence(self.cfg, self.id, kind)

    def record_missing_findings(self, kind):
        raise AssertionError("a PRD refusal never names findings_writer as a remedy")


def write_grant(subj, kind, how="ok"):
    rec = {"id": f"grant-{how}", "subject": subj.id, "review_kind": kind, "digest": subj.digest(),
           "extra_rounds": 1, "requested_by": "session:asker", "requested_session": "asker",
           "decided_by": "decision-run:d1", "decided_session": "d1", "reason": "a blocker is open",
           "evidence": {"open_findings": [{"id": "finding-9", "severity": "blocker"}], "delta": False}}
    if how == "wrong-sha":
        rec["digest"] = "deadbeef" * 5
    if how == "self":
        rec["decided_by"], rec["decided_session"] = rec["requested_by"], rec["requested_session"]
    with open(subj.ledger, "a") as fh:
        fh.write(json.dumps(rec) + "\n")

    # The decision run writes this row beside every grant (ASK-6627); the reader asks for it.
    import hashlib as _hl
    with open(os.path.join(os.path.dirname(str(subj.ledger)), "review-cap-decisions.jsonl"), "a") as dfh:
        dfh.write(json.dumps({"outcome": "granted", "grant_id": rec["id"], "subject": rec["subject"],
                              "review_kind": rec["review_kind"], "digest": rec["digest"],
                              "reason": rec["reason"],
                              "reason_sha256": _hl.sha256(rec["reason"].encode()).hexdigest()}) + "\n")


# ---- the states. Each is a list of steps applied to a fresh subject ---------------------------
# Steps: ("claim", kind) ("finish", kind, [severities]) ("edit",) ("resolve",) ("grant", kind, how)

S, A = "standard", "adversarial"
CLAIM_FINISH_BLOCKER = [("claim", S), ("finish", S, ["blocker"])]
AT_CAP = CLAIM_FINISH_BLOCKER * 2            # two standard rounds, a blocker open after each
GRANT_USED = AT_CAP + [("grant", S, "ok"), ("claim", S), ("finish", S, ["blocker"])]
# label: (steps, kind asked for, delta the state really has, severe findings really open).
# The last two are CHECKED against the runner's own evidence (test_the_walk_builds_every_state),
# so a state that builds as a different one fails there instead of passing here.
STATES = {
    "fresh": ([], S, False, 0),
    "claimed-unfinished (reviewer died)": ([("claim", S)], S, False, 0),
    "r1 done, nothing recorded": ([("claim", S), ("finish", S, [])], S, False, 0),
    "r1 done, only a minor": ([("claim", S), ("finish", S, ["minor"])], S, False, 0),
    "r1 done, a blocker open": (CLAIM_FINISH_BLOCKER, S, False, 1),
    "r1 done, nothing recorded, delta": ([("claim", S), ("finish", S, []), ("edit",)], S, True, 0),
    "at cap, blocker open, no delta": (AT_CAP, S, False, 2),
    "at cap, blocker open, delta": (AT_CAP + [("edit",)], S, True, 2),
    "at cap, findings resolved, no delta": (AT_CAP + [("resolve",)], S, False, 0),
    "at cap, findings resolved, delta": (AT_CAP + [("resolve",), ("edit",)], S, True, 0),
    "at cap, grant pending": (AT_CAP + [("grant", S, "ok")], S, False, 2),
    "at cap, grant for another sha": (AT_CAP + [("grant", S, "wrong-sha")], S, False, 2),
    "at cap, grant self-written": (AT_CAP + [("grant", S, "self")], S, False, 2),
    "grant used, same content": (GRANT_USED, S, False, 3),
    "grant used, content changed": (GRANT_USED + [("edit",)], S, True, 3),
    "grant used, round unfinished": (AT_CAP + [("grant", S, "ok"), ("claim", S)], S, False, 2),
    "adversarial r1 claimed unfinished": ([("claim", A)], A, False, 0),
    "adversarial at cap, blocker open": ([("claim", A), ("finish", A, ["blocker"])], A, False, 1),
    "adversarial at cap, nothing recorded": ([("claim", A), ("finish", A, [])], A, False, 0),
    "adversarial at cap, delta": ([("claim", A), ("finish", A, []), ("edit",)], A, True, 0),
}
# The states where the claim must simply WORK. Without this the walk accepts a refusal that
# says "triage and close" for a state that should have been allowed (the unfinished round of a
# dead reviewer): a mutant that removed the reuse of an open PRD claim stayed green.
ALLOWED = {"fresh", "claimed-unfinished (reviewer died)", "r1 done, a blocker open",
           "at cap, grant pending", "grant used, round unfinished",
           "adversarial r1 claimed unfinished"}
SUBJECTS = {"issue": Issue, "prd": Prd}


def build(kind_of_subject, tmp_path, monkeypatch, steps):
    tmp_path.mkdir(parents=True, exist_ok=True)
    subj = SUBJECTS[kind_of_subject](tmp_path, monkeypatch)
    for step in steps:
        op, *rest = step
        if op == "claim":
            ok, msg = subj.claim(rest[0])
            assert ok, f"state setup was refused at {step}: {msg}"
        elif op == "finish":
            subj.finish(*rest)
        elif op == "grant":
            write_grant(subj, *rest)
        else:
            getattr(subj, op)()
    return subj


# ---- the remedies a refusal can name, and how each is taken -----------------------------------

def named_remedies(msg: str) -> list:
    out = []
    if "review-cap-decide.py" in msg:
        out.append("decide")
    if "issue_findings.py add" in msg:
        out.append("record-findings")
    # Only the message that SAYS no grant can be earned makes the claim that is taken below.
    # The cap line's own "resolve the findings" is advice, present beside a working command.
    if "No grant can be earned" in msg:
        out.append("triage-and-close")
    elif not out and re.search(r"auto-defer|Resolve the findings", msg):
        out.append("triage-and-close")
    return out


DECIDE_CMD = "--subject {t} --id {i} --review-kind {k}"


def take_decide(subj, msg, kind, why="the walk asks"):
    m = re.search(r"--subject (\w+) --id (\S+) --review-kind (\w+)", msg)
    assert m, f"the message names the decision run without its arguments: {msg}"
    sub, sid, rk = m.groups()
    assert (sub, sid, rk) == (subj.subject_type, subj.id, kind), "the command names another subject"
    ev = subj.evidence
    rc = decide.run(["--subject", sub, "--id", sid, "--review-kind", rk, "--why", why,
                     "--runner", subj.runner, "--ledger-dir", str(subj.ledger_dir)],
                    env=ASKER, judge=GrantJudge(),
                    evidence_fn=lambda st, i, k, root, runner: (ev(k), ""))
    return rc


def state_fact_problems(label, subj, kind, delta, severe) -> list:
    """The state's own evidence, from the runner's code, says what the label claims. Without
    this a state can silently build as another and the walk passes on the wrong one: the
    issue runner reported delta=true after a completed round with no code change, because the
    review's own artifact moved the digest."""
    ev = subj.evidence(kind)
    out = []
    if ev["delta"] is not delta:
        out.append(f"{label}: delta {ev['delta']}, expected {delta}")
    n = len([f for f in ev["open_findings"] if f["severity"] in ("blocker", "major")])
    if n != severe:
        out.append(f"{label}: {n} severe open, expected {severe}")
    return out


def assess(subj_name, label, tmp_path, monkeypatch, claim_fn=None):
    """Problems found in one state. Empty list: it is allowed, or every refusal remedy works."""
    steps, kind = STATES[label][:2]
    subj = build(subj_name, tmp_path / "a", monkeypatch, steps)
    wrong = state_fact_problems(label, subj, kind, *STATES[label][2:])
    if wrong:
        return wrong
    ok, msg = (claim_fn or (lambda s, k: s.claim(k)))(subj, kind)
    if ok != (label in ALLOWED):
        return [f"{label}: claim {'allowed' if ok else 'refused'}, expected "
                f"{'allowed' if label in ALLOWED else 'refused'}: {msg[:120]}"]
    if ok:
        return []
    problems = []
    dry_ok, dry_msg = subj.claim(kind, dry=True)
    if dry_ok:
        problems.append("dry run says it would claim but the real claim refused")
    if subj_name == "issue" and dry_msg and dry_msg not in msg:
        problems.append("the dry run reports a different cause than the real claim "
                        f"({dry_msg[:60]!r} vs {msg[:60]!r})")
    remedies = named_remedies(msg)
    if not remedies:
        problems.append(f"the refusal names no remedy: {msg}")
    for remedy in remedies:
        copy = build(subj_name, tmp_path / f"r-{remedy}", monkeypatch, steps)
        if remedy == "decide":
            rc = take_decide(copy, msg, kind)
            if rc != 0:
                problems.append("the refusal names the decision run, and the decision run "
                                f"refuses this state: {msg}")
                continue
            if not copy.claim(kind)[0]:
                problems.append("the decision run granted but the claim is still refused")
        elif remedy == "triage-and-close":
            # The message claims no grant can be earned now, and that one becomes earnable
            # when the content changes. Both halves are taken (PR #1208 round 1: the phrase
            # was matched and never exercised).
            if take_decide(copy, DECIDE_CMD.format(t=subj_name, i=copy.id, k=kind), kind) == 0:
                problems.append("the refusal says no grant can be earned, and the decision run "
                                f"grants it: {msg}")
                continue
            copy.edit()
            if take_decide(copy, DECIDE_CMD.format(t=subj_name, i=copy.id, k=kind), kind) != 0:
                problems.append("the refusal says a grant becomes earnable when the content "
                                f"changes, and after a change the decision run still refuses: {msg}")
        elif remedy == "record-findings":
            copy.record_missing_findings(kind)
            if not copy.claim(kind)[0]:
                problems.append("recording the findings did not allow the round")
    return problems


@pytest.fixture(autouse=True)
def _no_git_hook_env(monkeypatch):
    """Git exports GIT_DIR, GIT_INDEX_FILE and GIT_WORK_TREE to a pre-commit hook. The issue
    fixtures run git in their own tmp repo, and with these set that git acted on the OUTER
    repo, so every tree id moved and a state with no edit read as `delta True` (ASK-6627:
    5 of 50 walk states failed only inside `git commit`, the same suite green outside it)."""
    for name in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "GIT_OBJECT_DIRECTORY", "GIT_COMMON_DIR",
                 "GIT_PREFIX"):
        monkeypatch.delenv(name, raising=False)


@pytest.mark.parametrize("subj_name", sorted(SUBJECTS))
@pytest.mark.parametrize("label", sorted(STATES))
def test_every_state_has_a_reachable_exit(subj_name, label, tmp_path, monkeypatch):
    assert assess(subj_name, label, tmp_path, monkeypatch) == []


# ---- the harness must be able to fail (negative self-test) ------------------------------------

def test_the_walk_fails_on_a_remedy_that_is_refused_from_its_own_state(tmp_path, monkeypatch):
    """A refusal that sends the agent to the decision run from a state the gate refuses must be
    reported. The claim is forced to name the decision run from a no-grounds state."""
    def lying_claim(subj, kind):
        return False, ("review cap reached for standard. For another round, ask the decision run: "
                       f"python3 q-system/.q-system/scripts/review-cap-decide.py --subject "
                       f"{subj.subject_type} --id {subj.id} --review-kind {kind} --why \"x\".")
    probs = assess("issue", "r1 done, nothing recorded", tmp_path, monkeypatch, claim_fn=lying_claim)
    assert any("the decision run refuses this state" in p for p in probs), probs


def test_the_walk_fails_on_a_refusal_with_no_remedy(tmp_path, monkeypatch):
    probs = assess("prd", "r1 done, nothing recorded", tmp_path, monkeypatch,
                   claim_fn=lambda s, k: (False, "refused."))
    assert any("names no remedy" in p for p in probs), probs


def test_a_mislabelled_state_is_reported(tmp_path, monkeypatch):
    """The facts check can fail: a state labelled "no delta" that has one is named."""
    subj = build("issue", tmp_path, monkeypatch, STATES["r1 done, nothing recorded, delta"][0])
    assert state_fact_problems("x", subj, S, False, 0), "a delta labelled absent must be reported"
    assert not state_fact_problems("x", subj, S, True, 0)


# ---- the decision run's own refusals ----------------------------------------------------------

def _ask(tmp_path, *, env=ASKER, why="round needed", runner=None, repo_root=None,
         evidence_fn=None, judge=None, subject="prd", sid="PRD-WALK", extra=()):
    ledger = tmp_path / "ledger"
    argv = ["--subject", subject, "--id", sid, "--why", why, "--ledger-dir", str(ledger), *extra]
    if runner:
        argv += ["--runner", runner]
    if repo_root is not None:
        argv += ["--repo-root", str(repo_root)]
    rc = decide.run(argv, env=env, judge=judge or GrantJudge(), evidence_fn=evidence_fn)
    log = ledger / review_cap_grants.DECISIONS_FILENAME
    rows = [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []
    return rc, rows


GOOD_EV = {"subject_type": "prd", "subject": "PRD-WALK", "review_kind": "standard", "digest": "d1",
           "last_reviewed_digest": "d0", "delta": True, "open_findings": [], "rounds_used": 2}


def _refusal_cases(tmp_path):
    """(fingerprint, the call that produces it, the action that fixes it, expect ok)."""
    prd_runner = str(PRDOS / "prd_runner.py")
    empty = tmp_path / "empty-root"
    empty.mkdir()
    bare = tmp_path / "bare"
    (bare / "plugins/prd-os/scripts").mkdir(parents=True)
    (bare / "plugins/prd-os/scripts/prd_runner.py").write_text("# a runner with no grants module\n")
    ev = lambda st, i, k, root, runner: (dict(GOOD_EV), "")
    return [
        ("no prd runner found", dict(repo_root=empty), dict(runner=prd_runner, evidence_fn=ev)),
        ("no usable review_cap_grants.py", dict(repo_root=bare), dict(runner=prd_runner, evidence_fn=ev)),
        ("requester is unidentified", dict(env={}, runner=prd_runner, evidence_fn=ev),
         dict(runner=prd_runner, evidence_fn=ev)),
        ("no reason given", dict(why="  ", runner=prd_runner, evidence_fn=ev),
         dict(runner=prd_runner, evidence_fn=ev)),
        ("evidence run failed", dict(runner=prd_runner, evidence_fn=lambda *a: (None, "evidence run failed: x")),
         dict(runner=prd_runner, evidence_fn=ev)),
        ("no content digest", dict(runner=prd_runner, evidence_fn=lambda *a: ({**GOOD_EV, "digest": ""}, "")),
         dict(runner=prd_runner, evidence_fn=ev)),
        ("no open blocker or major", dict(runner=prd_runner,
                                         evidence_fn=lambda *a: ({**GOOD_EV, "delta": False}, "")),
         dict(runner=prd_runner, evidence_fn=lambda *a: ({**GOOD_EV, "delta": False,
                                                          "open_findings": [{"id": "f1", "severity": "major"}]}, ""))),
        ("did not answer", dict(runner=prd_runner, evidence_fn=ev, judge=lambda p: (None, "timeout")),
         dict(runner=prd_runner, evidence_fn=ev)),
        ("decision run refused", dict(runner=prd_runner, evidence_fn=ev,
                                      judge=lambda p: ('{"decision": "REFUSE", "reason": "comfort"}', None)),
         dict(runner=prd_runner, evidence_fn=ev)),
    ]


def test_every_decision_run_refusal_names_an_action_that_works(tmp_path, monkeypatch):
    # no runner is found only when neither the repo nor the installed marketplace has one;
    # the marketplace glob reads the live home, so the test empties it.
    monkeypatch.setattr(decide.glob, "glob", lambda *a, **k: [])
    for fingerprint, bad, good in _refusal_cases(tmp_path):
        case = tmp_path / re.sub(r"\W+", "-", fingerprint)
        case.mkdir()
        rc, rows = _ask(case, **bad)
        assert rc == 2, fingerprint
        assert rows and fingerprint in rows[-1]["reason"], (fingerprint, rows)
        assert "Next:" in rows[-1]["reason"], f"the refusal names no next step: {rows[-1]['reason']}"
        fixed = tmp_path / ("fixed-" + re.sub(r"\W+", "-", fingerprint))
        fixed.mkdir()
        rc2, rows2 = _ask(fixed, **good)
        assert rc2 == 0, f"the action the refusal names did not work for {fingerprint}: {rows2}"


def test_a_ledger_grant_written_by_nobody_valid_does_not_block_the_real_one(tmp_path):
    """A self-written row at this digest is not a grant (the reader refuses it). The gate must
    not count it as one: it did, and the decision run then refused "already exists" for a state
    where the reader said "no usable grant", a deadlock for that content."""
    ledger = tmp_path / "ledger"
    ledger.mkdir()
    forged = {"id": "g-self", "subject": "PRD-WALK", "review_kind": "standard", "digest": "d1",
              "extra_rounds": 1, "requested_by": "session:x", "decided_by": "session:x",
              "requested_session": "x", "decided_session": "x", "reason": "r",
              "evidence": {"open_findings": [], "delta": True}}
    (ledger / review_cap_grants.GRANTS_FILENAME).write_text(json.dumps(forged) + "\n")
    rc, rows = _ask(tmp_path, runner=str(PRDOS / "prd_runner.py"),
                    evidence_fn=lambda *a: (dict(GOOD_EV), ""))
    assert rc == 0, rows


def test_every_refusal_site_in_the_decision_script_has_a_row_in_the_table():
    """A refusal added later without a row here is a refusal nobody proved has a way out."""
    tree = ast.parse(DECIDE.read_text())
    sites = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
             and getattr(n.func, "id", "") in ("refuse", "_refuse_without_module")]
    # no runner, no grants module, unidentified, no reason, evidence failed, gate, judge x2, old reader = 9
    # (the gate's several reasons are rows of review_cap_grants.cannot_earn, covered above)
    assert len(sites) == 9, f"{len(sites)} refusal sites: add a row to _refusal_cases for the new one"


# ---- the prose remedies: a command file is a refusal message too ------------------------------

DOC = ROOT / "plugins/kipi-dsse/commands/issue-review.md"


def _dead_reviewer_block(text: str) -> str:
    start = text.index("8. If either review failed to complete")
    return text[start:text.index("Do not fix findings in this command", start)]


def doc_remedy_problems(block: str, subj) -> list:
    """What step 8 tells an agent to do after its reviewer died, taken from that state."""
    problems = []
    if "review-cap-decide.py" in block:
        rc = take_decide(subj, f"--subject issue --id {subj.id} --review-kind standard", "standard")
        if rc != 0:
            problems.append("step 8 names the decision run, and the decision run refuses a "
                            "claimed round with no verdict")
    before = issue_runner._read_state(subj.paths)["review_rounds"]["standard"]
    ok, msg = subj.claim("standard")
    after = issue_runner._read_state(subj.paths)["review_rounds"]["standard"]
    if not ok or after != before:
        problems.append(f"the retry is refused or recounted ({msg[:80]})")
    if "RETRIED" not in block and "retried" not in block:
        problems.append("step 8 does not tell the agent to retry the open round")
    return problems


def test_the_dead_reviewer_remedy_in_issue_review_md_works_from_that_state(tmp_path, monkeypatch):
    subj = build("issue", tmp_path, monkeypatch, STATES["claimed-unfinished (reviewer died)"][0])
    assert doc_remedy_problems(_dead_reviewer_block(DOC.read_text()), subj) == []


def test_the_doc_check_fails_on_the_round_3_wording(tmp_path, monkeypatch):
    """The text PR #1202 shipped: re-running hits the cap, ask the decision run. Both false."""
    old = ("8. If either review failed to complete\n   - Note: the slot was already claimed. "
           "Re-running `/issue-review` will hit the cap. Only a grant from the decision run "
           "(`python3 q-system/.q-system/scripts/review-cap-decide.py --subject issue --id <id> "
           "--review-kind <kind> --why \"...\"`) grants a retry.\n")
    subj = build("issue", tmp_path, monkeypatch, STATES["claimed-unfinished (reviewer died)"][0])
    probs = doc_remedy_problems(old, subj)
    assert any("decision run refuses a claimed round" in p for p in probs), probs
    assert any("does not tell the agent to retry" in p for p in probs), probs


def test_a_runner_whose_reader_predates_the_shared_gate_is_a_logged_refusal(tmp_path):
    """PR #1208 round 1: an installed plugin copy from before cannot_earn must not make the
    decision run crash with a traceback and no decisions row."""
    old = tmp_path / "old"
    old.mkdir()
    (old / "prd_runner.py").write_text("# stand-in runner\n")
    src = (PRDOS / "review_cap_grants.py").read_text()
    cut = src[:src.index("def cannot_earn")] + src[src.index("def existing_grants"):]
    (old / "review_cap_grants.py").write_text(cut)
    rc, rows = _ask(tmp_path, runner=str(old / "prd_runner.py"),
                    evidence_fn=lambda *a: (dict(GOOD_EV), ""))
    assert rc == 2 and rows and "predates the shared gate" in rows[-1]["reason"]
    assert "Next:" in rows[-1]["reason"]


def test_the_command_docs_do_not_promise_a_command_the_refusal_no_longer_prints():
    for path in (ROOT / "plugins/kipi-dsse/commands/issue-review.md",
                 ROOT / "plugins/prd-os/commands/prd-review.md"):
        text = path.read_text()
        assert "The refusal prints the exact command;" not in text, path.name
