#!/usr/bin/env python3
"""review-redrive must see a reviewer slot that was NEVER POSTED (sp-d87c5416).

THE DEFECT
----------
`candidates()` did `slots = reviewer_slot_failing(pr_obj); if not slots: continue`.
That predicate is two-valued (failing / not-failing) over a three-valued world:

    failing        the reviewer objected or came back phantom   -> handled
    passing        a verdict exists and is green                -> correctly skipped
    NEVER POSTED   the reviewer has not run at all              -> ALSO skipped

The third state is silence, and silence was read as health. Measured 2026-08-06:
18 of 29 open PRs had no reviewer status context at all, so the majority of the
backlog was invisible to the only mechanism that could move it.

WHY THIS IS NOT THE ASK-318 CASE, WHICH STAYS REFUSED
-----------------------------------------------------
ASK-318 is "a FAILING slot with no verdict record on disk" -- the producer ran,
posted a failure, and recorded nothing. Re-reviewing that papers over a broken
producer, so the module refuses it, and TEST 3 holds that refusal in place.

An ABSENT slot is a different animal: there is no verdict to be missing, because
no review was ever claimed to have happened. Requiring a verdict record before
a PR may receive its FIRST review is circular, so the absent path deliberately
skips the record lookup.

WHY IT EMITS `re-review` AND NOT A NEW ACTION NAME
--------------------------------------------------
kipi-dispatch.sh:1000 branches on the exact string "re-review" to run
`pr-review-agent.sh <PR> --post`. ANY other action string falls through to
`./kipi converge` -- a full rework round against a review that does not exist.
So a new vocabulary word would not be a no-op, it would be an expensive wrong
action. The existing word already means "nobody read the code; there is no
spec", which is exactly true here. The distinction is carried in the REASON,
which is what select and the escalation message print.

Fixtures are the real producer's shapes, captured 2026-08-06 from
`gh pr view <n> --json statusCheckRollup`:
  PR #121 -> []                                              (the absent case)
  PR #80  -> CheckRun validate SUCCESS
             StatusContext kipi/reviewer-approved FAILURE
Nothing here shells gh: CI.list_prs is replaced with a fixture list.

Run: python3 test-review-redrive-absent.py   (exit 0 = pass, 1 = fail)
"""
import importlib.util
import re
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent

spec = importlib.util.spec_from_file_location("rr", SCRIPTS / "review-redrive.py")
rr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rr)

failures = []


def check(name, got, want):
    if got != want:
        failures.append("%s: got %r, want %r" % (name, got, want))


# --- the real producer's rollup shapes -------------------------------------
ABSENT_ROLLUP = []                      # verbatim from PR #121
FAILING_ROLLUP = [
    {"__typename": "CheckRun", "name": "validate",
     "status": "COMPLETED", "conclusion": "SUCCESS"},
    {"__typename": "StatusContext", "context": "kipi/reviewer-approved",
     "state": "FAILURE"},
]
PASSING_ROLLUP = [
    {"__typename": "StatusContext", "context": "kipi/reviewer-approved",
     "state": "SUCCESS"},
]


def pr(number, rollup, branch="sana/ask-447-sweep", draft=False, headsha=None,
       title="Verify a launchd job's paused/running state against declared "
             "intent (ASK-447, sp-2c7e5819)"):
    """A PR object shaped like the one gh actually returns.

    `title` is NOT decoration. CI.attribute() reads the branch tail FIRST and
    the PR title SECOND, and this branch (`sana/ask-447-sweep`, a real one)
    yields nothing from its tail -- the issue id is only in the title. My first
    fixture omitted the field, attribute() returned None, and the reproducer
    stayed red for a reason that had nothing to do with the defect. An invented
    fixture tests the invention; this one carries what the producer sends.
    """
    return {
        "number": number, "isDraft": draft, "headRefName": branch,
        "title": title,
        "headRefOid": headsha or "b61f215a52007610ce66bf39c9b45ce0a837f838",
        "url": "https://github.com/assafkip/kipi-system/pull/%s" % number,
        "statusCheckRollup": rollup,
    }


def offered(pr_objs):
    """candidates() over a fixture list. records_dir is an empty tmpdir, so every
    read_record returns None -- which is the truth for all four fixtures."""
    rr.CI.list_prs = lambda repo_dir: pr_objs
    with tempfile.TemporaryDirectory() as records:
        return rr.candidates("/nonexistent-repo", Path(records))


# =============================================================================
# 1. THE REPRODUCER: a PR whose reviewer slot was never posted.
# =============================================================================
got = offered([pr(121, ABSENT_ROLLUP)])
check("REPRODUCER: an absent reviewer slot is offered", len(got), 1)
if got:
    check("REPRODUCER: and it is offered as re-review, the action dispatch "
          "actually routes to pr-review-agent", got[0]["action"], "re-review")
    check("REPRODUCER: the reason names the absence, so it is not confused "
          "with a phantom review", "never" in got[0]["reason"].lower(), True)

# =============================================================================
# 2. CONTROL, MUST SURVIVE: a posted, passing slot is still left alone.
# =============================================================================
# This is the assertion the fix could most easily break: if "not failing" became
# "offer it", every green PR in the fleet would be re-reviewed forever.
check("CONTROL: a passing reviewer slot is not offered",
      offered([pr(51, PASSING_ROLLUP)]), [])

# =============================================================================
# 3. CONTROL, MUST SURVIVE: the ASK-318 refusal is untouched.
# =============================================================================
# A FAILING slot with no verdict record is the absent-PRODUCER case and is
# deliberately left alone. The fix must not swallow it into the absent path.
check("CONTROL: failing slot with no verdict record is still refused (ASK-318)",
      offered([pr(80, FAILING_ROLLUP)]), [])

# =============================================================================
# 4. CONTROL, MUST SURVIVE: a draft is still the author saying not yet.
# =============================================================================
check("CONTROL: a draft with no reviewer slot is not offered",
      offered([pr(122, ABSENT_ROLLUP, draft=True)]), [])

# =============================================================================
# 5. An unattributable branch is a human's branch, absent slot or not.
# =============================================================================
check("CONTROL: an unattributable branch is left alone",
      offered([pr(999, ABSENT_ROLLUP, branch="dependabot/npm/lodash-4.17.21", title="Bump lodash from 4.17.20 to 4.17.21")]), [])

# =============================================================================
# 5b. A record ON DISK with no status posted is NOT a virgin PR.
# =============================================================================
# Codex review of PR #123, finding 1 (major), reproduced before accepting.
# pr-review-agent.sh writes the verdict record unconditionally but posts the
# status only inside `if [ "$POST" = "1" ]` (:917, :975). So `kipi review <PR>`
# without --post, a failed status post (":915 recorded but NO gate moved"), or a
# missing head sha all leave a usable REQUEST CHANGES record with an empty
# rollup -- and OUT_DIR (:111) is the same dir read_record reads.
#
# The first version of this fix skipped read_record on the absent path, so this
# shape was offered as re-review with the reason "the reviewer has never posted a
# verdict", while classify() on that very record said rework. That spends a
# review round manufacturing a second verdict next to a real one with findings,
# and points the operator at a producer bug that does not exist.
import json as _json
_tmp = tempfile.mkdtemp()
_sha = "b61f215a52007610ce66bf39c9b45ce0a837f838"
Path(_tmp, "pr-121.verdict.json").write_text(_json.dumps({
    "pr": 121, "issue": "ASK-447", "verdict": "REQUEST CHANGES",
    "stated": "REQUEST CHANGES", "usable": True, "round": 1,
    "review": "", "head_sha": _sha, "ts": "now"}))
rr.CI.list_prs = lambda repo_dir: [pr(121, ABSENT_ROLLUP)]
_got = rr.candidates("/nonexistent-repo", Path(_tmp))
check("a verdict record with no posted status is rework, not a first review",
      [(c["action"], c["reason"]) for c in _got],
      [("rework", "reviewer said REQUEST CHANGES at the current head")])


# =============================================================================
# 5c. THE WHOLE VERDICT SPACE on the never-posted path, sampled not assumed.
# =============================================================================
# Every fixture in 5b used REQUEST CHANGES. The fall-through has two outcomes and
# only one was asserted, so a review that PASSED but was never posted fell out
# silently -- classify() returns (None, ...) for a non-refusal and the shared tail
# does `if action is None: continue`. PR #23 was exactly that: approved,
# never posted, auto-merge armed, waiting forever on a status nobody sends. The
# cheapest PR in the queue was the one the selector could not see.
#
# The fixture had encoded an assumption about the population instead of sampling
# it. This table is the sample, counted from ~/.config/kipi/pr-reviews on
# 2026-08-06 (96 records): APPROVE WITH NITS 54, REQUEST CHANGES 23, APPROVE 17,
# BLOCK 1, empty 1. The non-refusals are 71 of 96 -- the MAJORITY was the
# unasserted branch. Re-sample before adding a verdict here.
VERDICT_SPACE = [
    # verdict,             observed, expected action, reason fragment
    ("APPROVE WITH NITS",  54, "re-review", "passed but its status was never posted"),
    ("REQUEST CHANGES",    23, "rework",    "reviewer said REQUEST CHANGES"),
    ("APPROVE",            17, "re-review", "passed but its status was never posted"),
    ("BLOCK",               1, "rework",    "reviewer said BLOCK"),
    ("",                    1, "re-review", "states no verdict"),
]
for _verdict, _n, _want_action, _frag in VERDICT_SPACE:
    _d = tempfile.mkdtemp()
    Path(_d, "pr-23.verdict.json").write_text(_json.dumps({
        "pr": 23, "verdict": _verdict, "stated": _verdict, "usable": True,
        "round": 1, "review": "", "head_sha": _sha, "ts": "now"}))
    rr.CI.list_prs = lambda repo_dir: [pr(23, ABSENT_ROLLUP, headsha=_sha)]
    _out = rr.candidates("/nonexistent-repo", Path(_d))
    check("no status + verdict %r (%d in the corpus) is offered"
          % (_verdict, _n), len(_out), 1)
    if _out:
        check("no status + verdict %r routes to %s" % (_verdict, _want_action),
              _out[0]["action"], _want_action)
        check("no status + verdict %r reason names why" % _verdict,
              _frag in _out[0]["reason"], True)


# =============================================================================
# 5d. An UNREADABLE record is never described as an absent one.
# =============================================================================
# json.JSONDecodeError is a ValueError, so read_record's original
# `except (OSError, ValueError)` reported a truncated record and a missing one
# identically -- and the never-posted reason then asserts no verdict exists.
# Latent, not live: 0 unparseable across the 96 sampled records.
_d = tempfile.mkdtemp()
Path(_d, "pr-23.verdict.json").write_text('{"pr": 23, "verdict": "APPR')  # truncated
rr.CI.list_prs = lambda repo_dir: [pr(23, ABSENT_ROLLUP, headsha=_sha)]
check("a truncated verdict record is refused, not called absent",
      rr.candidates("/nonexistent-repo", Path(_d)), [])


# =============================================================================
# 6. NEGATIVE SELF-TEST: test 1's assertion must be able to fail.
# =============================================================================
# A green test 1 could mean "the absent slot is now seen" or "offered() returns
# something for anything I hand it". Feed it a shape that must NOT be offered
# and prove the same assertion goes the other way. Without this, test 1 is a
# filter with an opinion rather than a filter with a rule.
neg = offered([pr(51, PASSING_ROLLUP)])
if len(neg) != 0:
    failures.append("NEGATIVE SELF-TEST: offered() returned %d for a passing "
                    "slot, so test 1's non-empty result proves nothing" % len(neg))
else:
    print("ok   negative self-test: the same call returns [] for a passing slot")

if failures:
    print("FAIL")
    for f in failures:
        print("  " + f)
    sys.exit(1)

# ---- ASK-2029: the floor's red is the absent state, not a broken producer ----------
# A REAL capture: PR #338, one of 63 armed PRs whose head carries
# kipi/reviewer-approved=FAILURE posted by the reviewer floor (github-actions[bot],
# FLOOR_DESC), reviewer-floor green, no local record. Before this change every
# one of them was "Left alone" on every dispatch cycle.
import json as _json
_FX = Path(__file__).parent / "fixtures" / "review-redrive" / "pr-338-floor-marked-2026-09-22.json"
_doc = _json.loads(_FX.read_text())
assert (_doc.get("_provenance") or {}).get("captured_at"), "fixture must be a real capture"
_floor_pr = dict(_doc["payload"]["pr"], isDraft=False,
                 title="The PR reviewer floor-marked head (ASK-338)")
_floor_pr["headRefName"] = "sana/ask-338"
_statuses = _doc["payload"]["statuses"]
check("CAPTURE: the failing verdict slot on PR #338 was posted by the floor, in its own words",
      [s["creator"] for s in _statuses if s["context"] == "kipi/reviewer-approved"
       and s["state"] == "failure" and "floor: absent is not approved" in (s["description"] or "")],
      ["github-actions[bot]"])
got = offered([_floor_pr])
check("ASK-2029: a floor-marked head with no record is offered", len(got), 1)
if got:
    check("ASK-2029: and offered as re-review, the action dispatch routes to pr-review-agent",
          got[0]["action"], "re-review")
    check("ASK-2029: the reason names the floor", "floor" in got[0]["reason"], True)
_no_floor = dict(_floor_pr, statusCheckRollup=[c for c in _floor_pr["statusCheckRollup"]
                                               if (c.get("name") or "") != "reviewer-floor"])
check("CONTROL: the same head with NO floor run stays refused (ASK-318's case)",
      offered([_no_floor]), [])
_floor_cancelled = dict(_floor_pr, statusCheckRollup=[
    (dict(c, conclusion="CANCELLED") if (c.get("name") or "") == "reviewer-floor" else c)
    for c in _floor_pr["statusCheckRollup"]])
check("CONTROL: a floor run that did not conclude SUCCESS marked nothing (round 1 minor)",
      offered([_floor_cancelled]), [])
# An AMBIGUOUS floor run (completed, not SUCCESS): the head's statuses decide,
# and the captured statuses carry the floor's own text on the verdict slot
# (round 2 minor). The API is stubbed with the capture; a stub that answers
# with another description is refused.
_floor_failed = dict(_floor_pr, statusCheckRollup=[
    (dict(c, conclusion="FAILURE") if (c.get("name") or "") == "reviewer-floor" else c)
    for c in _floor_pr["statusCheckRollup"]])
_asked = []
rr._statuses = lambda slug, sha: (_asked.append((slug, sha)) or _statuses)
check("AMBIGUOUS floor run + the floor's text on the slot: offered",
      [g["action"] for g in offered([_floor_failed]) if "floor" in g["reason"]], ["re-review"])
check("and the statuses were asked for exactly that head", _asked[-1][1], _floor_pr["headRefOid"])
rr._statuses = lambda slug, sha: [dict(s, description="a reviewer's own refusal text") for s in _statuses]
check("AMBIGUOUS floor run + another text on the slot: refused", offered([_floor_failed]), [])
rr._statuses = lambda slug, sha: []
check("AMBIGUOUS floor run + statuses unreachable: refused (fail closed)", offered([_floor_failed]), [])
check("FLOOR_DESC is read from reviewer-floor.sh, never retyped",
      rr._floor_desc(), "no reviewer verdict at this head (floor: absent is not approved)")
# A REAL refusal at this head under the repo-keyed record name (the shape every
# write has used since ASK-738) must NOT be read as absent (round 1 major): the
# record is found through the slug lib, and the floor branch never fires.
import subprocess as _sp
with tempfile.TemporaryDirectory() as _repo, tempfile.TemporaryDirectory() as _records:
    _sp.run(["git", "-C", _repo, "init", "-q"], check=True)
    _sp.run(["git", "-C", _repo, "remote", "add", "origin", "https://github.com/assafkip/kipi-system.git"], check=True)
    _slug = rr.slug_for_repo(_repo)
    check("SLUG: the lib resolves the temp repo", _slug, "assafkip/kipi-system")
    _rec = {"pr": 338, "verdict": "REQUEST CHANGES", "usable": True, "engine": "claude",
            "head_sha": _floor_pr["headRefOid"], "review": "/nonexistent", "round": 1}
    Path(_records, "assafkip_kipi-system__pr-338.verdict.json").write_text(_json.dumps(_rec))
    rr.CI.list_prs = lambda repo_dir: [_floor_pr]
    _got = rr.candidates(_repo, Path(_records))
    check("MAJOR: a repo-keyed refusal record at head is read, so the floor branch does not fire",
          [g for g in _got if "floor" in g["reason"]], [])
    Path(_records, "assafkip_kipi-system__pr-338.verdict.json").unlink()
    _got2 = rr.candidates(_repo, Path(_records))
    check("and with that record gone the same head is the floor's absent case again",
          [g["action"] for g in _got2 if "floor" in g["reason"]], ["re-review"])
# A slug-lib failure is LOUD (round 2 minor): the legacy-only fallback says so.
import io as _io, contextlib as _ctx
_real_lib = rr.SLUG_LIB
rr.SLUG_LIB = "/nonexistent/repo-slug-lib.sh"
_err = _io.StringIO()
with _ctx.redirect_stderr(_err):
    _s = rr.slug_for_repo("/nonexistent-repo")
rr.SLUG_LIB = _real_lib
check("slug lib missing: empty slug", _s, "")
check("slug lib missing: says so on stderr", "LEGACY" in _err.getvalue(), True)
# the floor's PUBLISHED check-run name is read from the workflow: the job's
# `name:` when it has one, else the job id (round 1 minor).
_wf = (Path(__file__).resolve().parents[4] / ".github" / "workflows" / "reviewer-floor.yml").read_text()
_m = re.search(r"^  ([A-Za-z0-9_-]+):\n((?:    .*\n)+)", _wf[_wf.index("\njobs:\n"):], re.M)
_job_id, _job_body = _m.group(1), _m.group(2)
_name = re.search(r"^    name:\s*(\S.*)$", _job_body, re.M)
check("WIRING: FLOOR_CHECK is the check-run name the workflow publishes",
      rr.FLOOR_CHECK, (_name.group(1).strip().strip("'\"") if _name else _job_id))
# =============================================================================
# ASK-5844. A cap status inherited from another PR on the same commit.
# =============================================================================
# Measured 2026-11-27: #903 reused #899's head commit, so #899's PENDING "review
# cap reached (3)" showed on #903, and #903 never got a first review. The rollup
# shape is the one gh returns (no description); the text comes from statuses.
PENDING_ROLLUP = [
    {"__typename": "StatusContext", "context": "kipi/reviewer-approved",
     "state": "PENDING"},
]
CAP_TEXT = "review cap reached (3); cap-ladder.py takes this PR at its next nightly run"


def offered_with(pr_objs, desc, marker_pr=None):
    rr.CI.list_prs = lambda repo_dir: pr_objs
    rr._statuses = lambda slug, sha: [
        {"context": "kipi/reviewer-approved", "state": "pending", "description": desc}]
    with tempfile.TemporaryDirectory() as records:
        if marker_pr is not None:
            slug = rr.slug_for_repo("/nonexistent-repo")
            (Path(records) / (".round-cap-%s-pr-%s" % (slug.replace("/", "_"), marker_pr))).touch()
        return rr.candidates("/nonexistent-repo", Path(records))


got = offered_with([pr(903, PENDING_ROLLUP)], CAP_TEXT)
check("INHERITED CAP: a PR with another PR's cap status and no marker of its "
      "own is offered for its first review", [c["action"] for c in got], ["re-review"])
got = offered_with([pr(899, PENDING_ROLLUP)], CAP_TEXT, marker_pr=899)
check("OWN CAP: a PR with its own .round-cap marker is still left alone", got, [])
got = offered_with([pr(903, PENDING_ROLLUP)], CAP_TEXT, marker_pr=899)
check("OTHER PR'S MARKER: #899's marker does not cap #903", len(got), 1)
got = offered_with([pr(904, PENDING_ROLLUP)], "review in progress")
check("PENDING, NOT A CAP: a pending review status is left alone", got, [])
# PR #918 round 1, major: the capped PR is still OPEN on the same head. A review
# of #903 would post on the shared commit over #899's cap hold, so both stay put.
got = offered_with([pr(903, PENDING_ROLLUP), pr(899, PENDING_ROLLUP)], CAP_TEXT, marker_pr=899)
check("SHARED HEAD, CAPPED PR OPEN: neither is offered (the cap hold is not overwritten)",
      [c["pr"] for c in got], [])
# Round 1, minor: the codex engine's cap posts on its own slot.
CODEX_PENDING = [{"__typename": "StatusContext", "context": "kipi/codex-approved",
                  "state": "PENDING"}]
rr.CI.list_prs = lambda repo_dir: [pr(905, CODEX_PENDING)]
rr._statuses = lambda slug, sha: [
    {"context": "kipi/codex-approved", "state": "pending", "description": CAP_TEXT}]
with tempfile.TemporaryDirectory() as _records:
    got = rr.candidates("/nonexistent-repo", Path(_records))
check("CODEX SLOT: an inherited cap on the codex slot is offered too",
      [c["action"] for c in got], ["re-review"])

# =============================================================================
# ASK-4617. The refusal record names its own next actor.
# =============================================================================
_rtmp = tempfile.TemporaryDirectory()
_rdir = _rtmp.name
_rsha = "c" * 40
_rslug = "assafkip/kipi-system"
_rkey = _rslug.replace("/", "_")
Path(_rdir, "%s__pr-77.refused.json" % _rkey).write_text(_json.dumps({
    "pr": 77, "slug": _rslug, "head_sha": _rsha,
    "reason": "too big: 400 changed lines",
    "next_actor": "the agent that opened PR #77",
    "at": "2026-01-01T00:00:00Z"}))
_saved_slug = rr.slug_for_repo
rr.slug_for_repo = lambda repo_dir: _rslug
rr.CI.list_prs = lambda repo_dir: [pr(77, ABSENT_ROLLUP, headsha=_rsha)]
_rerr = _io.StringIO()
with _ctx.redirect_stderr(_rerr):
    _rgot = rr.candidates("/nonexistent-repo", Path(_rdir))
rr.slug_for_repo = _saved_slug
check("ASK-4617: a live refusal is not offered", _rgot, [])
check("ASK-4617: stderr names the record's next actor",
      "the agent that opened PR #77" in _rerr.getvalue(), True)
check("ASK-4617: stderr does not name cap-ladder.py",
      "cap-ladder.py" in _rerr.getvalue(), False)

if failures:
    for f in failures:
        print("  FAIL - " + f)
    sys.exit(1)
print("PASS: an inherited cap status does not hide a PR's first review (ASK-5844)")
print("PASS: a floor-marked head is a first re-review (ASK-2029)")
print("PASS: review-redrive sees a never-posted reviewer slot")
sys.exit(0)
