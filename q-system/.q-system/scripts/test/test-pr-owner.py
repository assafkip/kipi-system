#!/usr/bin/env python3
"""test-pr-owner.py -- every open fleet PR gets an owner, whatever its branch (ASK-3962).

RED FIRST. On main at bc9a9b82 there is no pr-owner.py, so this prints RED and exits
1: kipi-system #526 (fix/, open since 10-07), brag #2 (since 10-24) and acme #8
(since 11-01) had no mover, because every PR selector read only `sana/` heads and
wip_release moved a PR only at 5 open sana/ PRs (dead-end audit 2026-11-08, rows 25,
46, 54).

What it proves, all on fixtures, never on live data (the state file, the fleet and
every gh and Linear call are faked; the state path is asserted to be under a temp
dir before anything runs):
  * decide() on the three real shapes and on every rule of the design on ASK-3962.
  * --apply sends a close with the branch kept, a merge pinned to the head and a
    review; a dry run sends no write and leaves no state file. A worker-branch PR
    waits for the mover linear-worker.sh names; a held one closes after 96 quiet hours.
  * a fork alert runs through the REAL slack-notify.sh and alert-to-linear.py main()
    (only the Linear transport is fake), so each fork PR must get its own ticket
    and pr-owner records the ticket the sink named, never a bare exit 0 (PR #659
    round 3; RCA q-system/output/rca/rca-pr-owner-three-rounds-2026-11-08.md).
  * a PR cap-ladder.py owns is yielded, asked of the REAL ladder_owns() (this tree's
    cap-ladder.py, else PR #662's pushed branch), and a superset when it is absent.
  * the repo set is the dispatcher's own fleet_candidates on a fixture registry, and
    a dispatcher without that function refuses the run.
  * the wiring: the terminal-states open-pr consumer row, the plist, the pinned
    checkout table.

Run: python3 q-system/.q-system/scripts/test/test-pr-owner.py   (exit 0 = pass)
"""

from __future__ import annotations

import base64
import importlib.util
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent
REPO = SCRIPTS.parents[2]
SUBJECT = Path(os.environ.get("KIPI_PR_OWNER_PATH") or SCRIPTS / "pr-owner.py")

FAILS: list[str] = []


def check(name, got, want):
    ok = got == want
    print(f"  {'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f": got {got!r}, want {want!r}"))
    if not ok:
        FAILS.append(name)


print("test-pr-owner.py")
if not SUBJECT.is_file():
    print(f"RED: no {SUBJECT.name}: kipi-system #526, brag #2 and acme #8 have no mover "
          "(no fleet script owns a PR that is not on a sana/ head, under the 5-PR ceiling)")
    sys.exit(1)

TMP = Path(tempfile.mkdtemp(prefix="pr-owner-test-"))
os.environ["KIPI_PR_OWNER_STATE"] = str(TMP / "state" / "state.json")
os.environ["KIPI_STATE_DIR"] = str(TMP / "worker")
os.environ["KIPI_PS"] = "true"  # an empty, readable process table, including where ps is sandboxed
os.environ.pop("KIPI_PR_OWNER_NOW", None)

spec = importlib.util.spec_from_file_location("pr_owner", SUBJECT)
po = importlib.util.module_from_spec(spec)
spec.loader.exec_module(po)

# NO REAL SUBPROCESS BEFORE THE FAKE IS IN. Measured 2026-11-08 on the first
# mutation run: with the --delete-branch refusal mutated away, the refusal check
# below ran before po.run was faked, so the mutant sent a real
# `gh pr close 1 --delete-branch` from this checkout. It hit a fork PR closed since
# July and changed nothing, by luck. Every call now lands here until the fake is set.
BLOCKED: list[list[str]] = []
# The real run(), kept for ONE caller: the sink harness below, which runs a temp
# copy of slack-notify.sh. fake_run refuses any other path to it.
REAL_RUN = po.run
REAL_READ_TICKET = po.read_ticket
NEXT_ACTOR = [(0, "worker|a rework\n", "")]  # what linear-worker.sh --next-actor prints


def blocked_run(argv, timeout=120, env=None, cwd=None):
    argv = [str(a) for a in argv]
    if len(argv) > 2 and argv[1].endswith("stall-check.py") and argv[2] == "record":
        return 0, "recorded", ""
    if "--next-actor" in argv:
        return NEXT_ACTOR[0]
    BLOCKED.append(argv)
    return 1, "", "test: real subprocess blocked"


po.run = blocked_run

check("the state path is the temp dir, never the live one", str(po.state_path()).startswith(str(TMP)), True)
check("the worker state dir is the temp dir", str(po.worker_state_dir()).startswith(str(TMP)), True)

H = 3600
NOW = po.iso_s("2026-11-08T21:00:00Z")
FLOOR = po.floor_desc()
LANE_H = 24


def pr(**kw):
    base = {"slug": "assafkip/kipi-system", "repo": "kipi-system", "path": "/fx/kipi-system",
            "number": 526, "title": "fix(fleet-scan): scan launchd runner trees",
            "url": "https://github.com/assafkip/kipi-system/pull/526",
            "branch": "fix/fleet-scan-runner-trees-drain-ask-2540", "head": "a6de9861" + "0" * 32,
            "base": "main", "created": NOW - 32 * 24 * H, "pushed": NOW - 32 * 24 * H,
            "draft": False, "mergeable": "MERGEABLE", "merge_state": "BLOCKED",
            "ci": "green", "ci_names": [], "touches_ledger": False, "provenance": "same-repo",
            "reviewer": ("rejected", "delta fa5dab03..a6de9861: REQUEST CHANGES")}
    base.update(kw)
    return base


def ticket(ident, state_type="backlog", started_h=None, claim=""):
    return {"id": ident, "state_type": state_type, "state_name": state_type.title(),
            "started": (NOW - started_h * H) if started_h is not None else None,
            "claim": claim, "lane_hours": LANE_H}


def loader(table):
    def load(ident):
        v = table.get(ident)
        if isinstance(v, Exception):
            raise v
        return v
    return load


def act_of(p, tickets=None, state=None, review_left=1, skip=()):
    return po.decide(p, NOW, state or {}, loader(tickets or {}), review_left, set(skip))


# ---------------------------------------------------------------- the three real shapes
print("-- the three PRs the audit found with no mover")
d = act_of(pr(), {"ASK-2540": ticket("ASK-2540", "started", started_h=2.6)})
check("#526: REQUEST CHANGES, ticket started 2.6h ago -> wait (lane window)", d["action"], "wait")
check("#526: the reason names the lane window", "lane window" in d["reason"], True)
d = act_of(pr(), {"ASK-2540": ticket("ASK-2540", "backlog")})
check("#526: ticket back in Backlog, fix/ branch -> close-requeue", d["action"], "close-requeue")

brag = pr(slug="assafkip/brag", repo="brag", number=2, branch="sana/ask-3036", head="cef07083" + "0" * 32,
          created=NOW - 15 * 24 * H, pushed=NOW - 15 * 24 * H, title="brag: pace gates",
          reviewer=("rejected", "unstated: no verdict parsed from the review"))
t3036 = {"ASK-3036": ticket("ASK-3036", "started", started_h=15 * 24)}
check("brag #2: no verdict, worker branch, ticket started 15 days ago -> wait for its named mover",
      act_of(brag, t3036)["action"], "wait")
k8 = pr(slug="assafkip/acme-saas-product", repo="acme", number=8, branch="sana/ask-142",
        created=NOW - 7 * 24 * H, pushed=NOW - 0.1 * H, reviewer=("unreviewed", FLOOR))
check("acme #8: pushed 6 minutes ago -> wait, even with a review owed", act_of(k8, review_left=1)["action"], "wait")

# LGTM is retired (ASK-5258). Chief's dev lane opens dev/<slug> PRs and never merges;
# LGTM was their only consumer and its routine died, so PR #217 sat unreviewed for 24
# days. pr-owner is now their owner like any other head. A prefix filter here would
# leave them with no consumer again, so this pins a dev/ head in chief to a review.
print("-- test_dev_prefix_pr_in_chief_is_selected (ASK-5258)")
dev = pr(slug="assafkip/chief", repo="chief", path="/fx/chief", number=545, branch="dev/some-change",
         title="dev: some change", head="de5e1000" + "0" * 32, created=NOW - 3 * 24 * H,
         pushed=NOW - 3 * 24 * H, merge_state="BLOCKED", reviewer=("unreviewed", FLOOR))
check("chief dev/some-change, 3 days old, green, no verdict -> review",
      act_of(dev, review_left=1)["action"], "review")
check("... and a later APPROVE on it -> merge (automerge armed like every chief PR)",
      act_of(dict(dev, reviewer=("approved", "APPROVE"), merge_state="CLEAN"), review_left=1)["action"], "merge")

# ---------------------------------------------------------------- the worker's next actor
print("-- linear-worker.sh names who goes next")
# Chief #1118 was closed on a clock of our own with no worker ever offered it (2026-12-30).
for said, want, tell in (
        ((0, "held|a lane has it\n", ""), "close-requeue", "a lane has it"),
        ((0, "worker-red|PR #2 has a required check red\n", ""), "wait", "next is worker-red: PR #2 has"),
        ((0, "noise\ncut|over the size limit\n", ""), "wait", "next is cut: over the size"),
        ((0, "unknown|gh gave no head\n", ""), "hold", "gave no answer for ASK-3036"),
        ((0, "", ""), "hold", "gave no answer"), ((9, "worker|x\n", ""), "hold", "gave no answer")):
    was, NEXT_ACTOR[0] = NEXT_ACTOR[0], said
    d = act_of(dict(brag, pushed=NOW - 97 * H), t3036)
    check(f"quiet 97h, the worker says {said[:2]} -> {want}", (d["action"], tell in d["reason"], "mover" in d), (want, True, want == "wait"))
    if want == "close-requeue":
        check("... and at 95h it waits", act_of(dict(brag, pushed=NOW - 95 * H), t3036)["action"], "wait")
    NEXT_ACTOR[0] = was

# ---------------------------------------------------------------- every other rule
print("-- the rest of the rules")
check("open 47h -> young", act_of(pr(created=NOW - 47 * H, pushed=NOW - 47 * H))["action"], "young")
closed_here = {"closed": {"assafkip/kipi-system#526": {"head": "a6de9861" + "0" * 32, "at": NOW - 5 * H, "action": "close-requeue"}}}
check("closed by pr-owner at this head, now open again -> reopened, never closed again (PR #659 round 6, major)",
      act_of(pr(), {"ASK-2540": ticket("ASK-2540", "backlog")}, closed_here)["action"], "reopened")
check("closed at an older head, pushed since -> decided again",
      act_of(pr(head="b" * 40), {"ASK-2540": ticket("ASK-2540", "backlog")}, closed_here)["action"], "close-requeue")
check("--skip owner/repo#n -> skip", act_of(pr(), skip={"assafkip/kipi-system#526"})["action"], "skip")
check("--skip repo#n -> skip", act_of(pr(), skip={"kipi-system#526"})["action"], "skip")
check("mergeability not computed -> wait", act_of(pr(mergeable="UNKNOWN"))["action"], "wait")
check("approved, mergeable, CLEAN -> merge",
      act_of(pr(reviewer=("approved", "APPROVE"), merge_state="CLEAN"))["action"], "merge")
check("approved but a draft -> not a merge",
      act_of(pr(reviewer=("approved", "APPROVE"), merge_state="CLEAN", draft=True))["action"] != "merge", True)
check("checks running -> wait", act_of(pr(ci="running", ci_names=["validate"]))["action"], "wait")
unrev = pr(reviewer=("unreviewed", FLOOR), branch="feat/x", title="feat: x")
check("CI green, never reviewed -> review", act_of(unrev)["action"], "review")
check("CI green, never reviewed, run's review spent -> wait", act_of(unrev, review_left=0)["action"], "wait")
rv_key = "assafkip/kipi-system#526"
check("review asked at this head 3h ago -> wait",
      act_of(unrev, state={"reviews": {rv_key: {"head": unrev["head"], "at": NOW - 3 * H}}})["action"], "wait")
# PR #693 round 4: a review that did not land is our write, not a verdict on the PR.
check("review asked at this head 49h ago, no verdict -> review again, held, never a close",
      [(d["action"], bool(d.get("held"))) for d in
       [act_of(unrev, state={"reviews": {rv_key: {"head": unrev["head"], "at": NOW - 49 * H}}})]], [("review", True)])
check("... and with the run's one review spent -> wait, still never a close",
      act_of(unrev, state={"reviews": {rv_key: {"head": unrev["head"], "at": NOW - 49 * H}}}, review_left=0)["action"],
      "wait")
check("CI red, no ticket -> close-comment",
      act_of(pr(ci="red", ci_names=["validate=FAILURE"], branch="feat/x", title="x", reviewer=("unreviewed", FLOOR)))["action"],
      "close-comment")
check("conflict, ticket Done -> close-comment",
      act_of(pr(mergeable="CONFLICTING"), {"ASK-2540": ticket("ASK-2540", "completed")})["action"], "close-comment")
check("review cap -> red",
      act_of(pr(reviewer=("cap", "review cap reached (3); needs a human decision")),
             {"ASK-2540": ticket("ASK-2540", "backlog")})["action"], "close-requeue")
check("approved but BEHIND -> update-branch, not a merge and not a close (PR #659 round 7, minor 2)",
      act_of(pr(reviewer=("approved", "APPROVE"), merge_state="BEHIND"), {"ASK-2540": ticket("ASK-2540")})["action"],
      "update")
check("Linear cannot answer -> hold, never 'no ticket'",
      act_of(pr(), {"ASK-2540": RuntimeError("HTTP 500")})["action"], "hold")
check("started long ago but a live claim -> wait",
      act_of(brag, {"ASK-3036": ticket("ASK-3036", "started", started_h=400, claim="a live claim by w1")})["action"], "wait")
lane = pr(branch="sana/ask-901-slug", title="lane")
check("lane branch with an open ticket -> close-requeue, never rework (the worker cannot commit there)",
      act_of(lane, {"ASK-901": ticket("ASK-901")})["action"], "close-requeue")
sup = pr(branch="lessons/weekly-2026-10-19", title="chore(lessons): weekly distill", reviewer=("unreviewed", FLOOR),
         touches_ledger=True, lessons={"batch": 19, "on_base": 19})
check("lessons batch all on base -> close-superseded", act_of(sup)["action"], "close-superseded")
check("lessons batch with one entry not on base -> not superseded",
      act_of({**sup, "lessons": {"batch": 19, "on_base": 18}})["action"] != "close-superseded", True)

print("-- approved at its head waits on GitHub, never a close (ASK-3866)")
# kipi-system #1304: a delta APPROVE recorded for its head, auto-merge armed, CI running,
# and kipi/reviewer-approved still pending "cap". RED ON MAIN: the cap read as red and
# the PR closed. The record is the real file decide() reads, under this test's temp dir.
def verdict_file(p, verdict="APPROVE", head=None):
    d = Path(os.environ["KIPI_STATE_DIR"]) / "pr-reviews"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{p['slug'].replace('/', '_')}__pr-{p['number']}.verdict.json").write_text(json.dumps(
        {"verdict": verdict, "usable": True, "head_sha": head or p["head"], "usable_round": 4}))
    return p
capped = ("cap", "review cap reached (3); needs a human decision")
aw_pr = verdict_file(pr(number=1304, branch="sana/ask-7323", title="x (ASK-7323)", reviewer=capped))
d = act_of(aw_pr, {"ASK-7323": ticket("ASK-7323")})
check("approved at head, cap status, CI green, mergeable -> wait, not close-requeue", d["action"], "wait")
check("the kept line names the PR and what it waits on",
      d["reason"].startswith("PR #1304 waits on GitHub: approved at its head a6de9861"), True)
lane_aw = verdict_file(pr(number=1305, branch="sana/ask-901-slug", title="lane", reviewer=capped))
check("approved at head on a lane branch -> wait, not close-requeue",
      act_of(lane_aw, {"ASK-901": ticket("ASK-901")})["action"], "wait")
none_aw = verdict_file(pr(number=1346, branch="sana/review-escape-diff", title="x", reviewer=capped))
check("approved at head, no ticket in the branch -> wait, not close-comment", act_of(none_aw)["action"], "wait")
sup_aw = verdict_file(pr(number=1307, branch="lessons/weekly-2026-12-21", title="chore(lessons)", reviewer=capped,
                         ci="running", ci_names=["validate"], touches_ledger=True, lessons={"batch": 3, "on_base": 3}))
check("approved at head, CI running, lessons all on base -> wait, not close-superseded", act_of(sup_aw)["action"], "wait")
check("control: approved at an OLDER head, cap -> red as today (a rework round)",
      act_of(verdict_file(pr(number=1308, branch="sana/ask-7323", title="x", reviewer=capped), head="f" * 40),
             {"ASK-7323": ticket("ASK-7323")})["action"], "wait")
check("control: approved at head but CI red -> red as today (the worker is next)",
      act_of(verdict_file(pr(number=1309, branch="sana/ask-7323", title="x", reviewer=capped, ci="red",
                             ci_names=["validate=FAILURE"])), {"ASK-7323": ticket("ASK-7323")})["action"], "wait")
d = act_of(verdict_file(pr(number=1310, mergeable="CONFLICTING", reviewer=capped)),
           {"ASK-2540": ticket("ASK-2540", "completed")})
check("control: approved at head but CONFLICTING -> close-comment as today", d["action"], "close-comment")
check("a cap status is not red when an APPROVE is recorded for the head (only the conflict is named)",
      "review cap" not in d["reason"] and "conflicts with main" in d["reason"], True)
check("control: approved at head and BEHIND -> still update-branch",
      act_of(verdict_file(pr(number=1311, reviewer=("approved", "APPROVE"), merge_state="BEHIND")),
             {"ASK-2540": ticket("ASK-2540")})["action"], "update")

print("-- approved, armed and CONFLICTING gets pr-restack.py, never twice on the same heads (ASK-7759)")
# kipi-system #1306 and #1308, 2026-12-21: approved at their heads, auto-merge armed,
# CONFLICTING. pr-restack.py had no caller, so each sat under the 48h age with nothing
# to do; run by hand it printed "restacked 2, conflicted 0" and both went MERGEABLE.
RS_NOW = dict(created=NOW - 3 * H, pushed=NOW - 3 * H, mergeable="CONFLICTING", merge_state="DIRTY",
              armed=True, reviewer=("approved", "APPROVE"))
rs = verdict_file(pr(number=1306, branch="sana/ask-7444", title="x (ASK-7444)", **RS_NOW))
d = act_of(rs, {"ASK-7444": ticket("ASK-7444", "started", started_h=3)})
check("young, approved at head, armed, CONFLICTING -> restack", d["action"], "restack")
check("the restack reason names the head and the same-heads rule",
      "a6de9861" in d["reason"] and "never twice on the same PR head and main tip" in d["reason"], True)
# ASK_AI_consultant #1048, 2026-12-22: stamped at 15:33 PT by the code that could not
# resolve a union ledger, then held a day by the day rule while the resolver sat merged.
check("restacked 1h ago (a record with no outcome, from before outcomes) -> restack now, no day wait (wave 4)",
      act_of(rs, {"ASK-7444": ticket("ASK-7444", "started", started_h=3)},
             state={"restacks": {"assafkip/kipi-system#1306": {"at": NOW - 1 * H, "head": "e" * 40}}})["action"],
      "restack")
# Wave 3 verifier, finding b: a same-repo human branch with a fleet APPROVE at its head,
# auto-merge armed, CONFLICTING, 3h old, no ticket. It belongs to whoever opened it.
check("a branch the fleet did not open (assaf/site-copy, no ticket, 3h) -> never restack, young as before (wave 4)",
      act_of(verdict_file(pr(number=1317, branch="assaf/site-copy", title="site copy", **RS_NOW)))["action"],
      "young")
check("control: the updater's own branch (kipi-sync/master) -> restack",
      act_of(verdict_file(pr(number=1318, branch="kipi-sync/master", title="kipi sync", **RS_NOW)))["action"],
      "restack")
# The lessons publisher opens auto/lessons-<date>-<sha>, arms auto-merge, then asks
# for review. Approved and conflicting, it is the fleet's PR too: restack, never a
# close-comment at the 48h age gate (re-review of PR #1420, finding 1).
check("control: lessons-daily's own branch (auto/lessons-<date>-<sha>) -> restack",
      act_of(verdict_file(pr(number=1320, branch="auto/lessons-20261223-abc1234",
                             title="chore(lessons): auto-learn", **RS_NOW)))["action"],
      "restack")
check("an old lessons-daily PR -> restack, never the age gate's close-comment",
      act_of(verdict_file(pr(number=1321, branch="auto/lessons-20261223-abc1234",
                             title="chore(lessons): auto-learn",
                             **dict(RS_NOW, created=NOW - 72 * H, pushed=NOW - 24 * H))))["action"],
      "restack")
# PR #1531 review, major: a lessons ledger conflict is not resolvable by
# pr-restack.py (the ledger has no merge driver), and neither linear-worker.sh nor
# cap-ladder.py owns an auto/lessons-* branch. Repeating the same conflicted merge
# left lessons-daily.sh holding distilling and exiting 1 every night. Once the
# conflict is recorded at this PR head and base tip, the red table owns it again:
# young waits its 48h, old closes, and a moved base is a different merge, so retry.
# PR #1531 review, major (second pass): gh's baseRefOid is a snapshot on the PR
# record, not the base branch's live tip. These are the real values the reviewer
# read at one instant: gh said 0c7768e8 while origin/main was e8258c8. Comparing
# that snapshot with act()'s recorded live tip made the terminal check False on
# every run, so the same conflicted restack never reached the age gate.
LESSONS_TIP = "e8258c81f6044a62ceaa5644cbb1e8f7bc0e4c03"
LESSONS_GH_BASE = "0c7768e800a201b0611e6dee5c5150fb33b24aa4"
lessons_cf = verdict_file(pr(number=1322, branch="auto/lessons-20261223-abc1234",
                             title="chore(lessons): auto-learn", base_tip=LESSONS_GH_BASE,
                             base_now=LESSONS_TIP, **RS_NOW))
lessons_cf_state = {"restacks": {"assafkip/kipi-system#1322": {
    "head": lessons_cf["head"], "main": LESSONS_TIP, "outcome": "conflicted", "at": NOW}}}
check("young lessons PR, gh's stale base snapshot but the same live heads -> young",
      act_of(lessons_cf, state=lessons_cf_state)["action"], "young")
check("old lessons PR, same conflicted heads -> close-comment, the exit lessons-daily.sh reads",
      act_of(dict(lessons_cf, created=NOW - 72 * H, pushed=NOW - 24 * H),
             state=lessons_cf_state)["action"], "close-comment")
check("lessons PR, the live base moved since the conflict (gh's snapshot did not) -> restack",
      act_of(dict(lessons_cf, base_now="9afb04d7a2b9b9c87806f824ee5ff4d214032023"),
             state=lessons_cf_state)["action"], "restack")
check("lessons PR, an unreadable live base tip cannot prove a move -> the red table owns it",
      act_of(dict(lessons_cf, base_now=""), state=lessons_cf_state)["action"], "young")
check("lessons PR, the recorded attempt had no base tip -> no same-pair hold, restack",
      act_of(lessons_cf, state={"restacks": {"assafkip/kipi-system#1322": {
          "head": lessons_cf["head"], "main": "", "outcome": "conflicted", "at": NOW}}})["action"],
      "restack")
check("control: a title naming a ticket does not make a human branch the fleet's",
      act_of(verdict_file(pr(number=1319, branch="assaf/site-copy", title="site copy (ASK-7444)", **RS_NOW)),
             {"ASK-7444": ticket("ASK-7444", "started", started_h=3)})["action"] != "restack", True)
check("control: not armed -> young as before",
      act_of(verdict_file(pr(number=1312, **dict(RS_NOW, armed=False))))["action"], "young")
check("control: approved at an OLDER head -> young as before",
      act_of(verdict_file(pr(number=1313, **RS_NOW), head="f" * 40))["action"], "young")
check("control: MERGEABLE -> young as before",
      act_of(verdict_file(pr(number=1314, **dict(RS_NOW, mergeable="MERGEABLE", merge_state="BLOCKED"))))["action"],
      "young")
check("control: a PR the cap ladder owns -> not restack",
      act_of(verdict_file(pr(number=1316, **dict(RS_NOW, ladder="cap-ladder owns it"))))["action"] != "restack", True)
check("control: a fork is never pushed to -> not restack",
      act_of(verdict_file(pr(number=1315, **dict(RS_NOW, provenance="fork"))))["action"] != "restack", True)

RESTACK_RUNS: list = []
_real_rl = po.run_logged


def _rl(argv, log, timeout=2700, cwd=None):
    RESTACK_RUNS.append(([str(a) for a in argv], cwd))
    return 0, "examined 1 of 6 open PR(s): restacked 1 (0 needed the capability fix, 0 a plugin version), current 0, conflicted 0, failed 0"


po.run_logged = _rl
_real_tip = po.remote_tip
po.remote_tip = lambda path, branch: ""  # no ls-remote from a fixture path
rs_state: dict = {}
ok_, what, write = po.act(rs, {"action": "restack", "reason": "x"}, rs_state, NOW)
po.run_logged = _real_rl
po.remote_tip = _real_tip
check("act: runs this tree's pr-restack.py --only <n> from the PR's own repo",
      (RESTACK_RUNS[0][0][1].endswith("/pr-restack.py"), RESTACK_RUNS[0][0][2:], RESTACK_RUNS[0][1])
      if RESTACK_RUNS else None,
      (True, ["--only", "1306"], rs["path"]))
check("act: the attempt is recorded with its head, and the summary line is the outcome",
      (ok_, rs_state.get("restacks", {}).get("assafkip/kipi-system#1306", {}).get("at"), "restacked 1" in what),
      (True, NOW, True))

print("-- a restack that already came back at these two heads leaves the gate, whatever branch it is (ASK-7759)")
# The gate runs before the age gate and before every close, so such a PR printed "NOT DONE, not
# run again" every hour for ever. #1531 gave the lessons branches the exit, the others had none.
OLD = dict(created=NOW - 72 * H, pushed=NOW - 24 * H)
MOVED = "9afb04d7a2b9b9c87806f824ee5ff4d214032023"
done_w = verdict_file(pr(number=1324, branch="sana/ask-7444", title="x (ASK-7444)", base_now=LESSONS_TIP, **RS_NOW))
done_s = verdict_file(pr(number=1325, branch="kipi-sync/master", title="kipi sync", base_now=LESSONS_TIP, **RS_NOW))


def came_back(p, outcome="conflicted", **kw):
    return {"restacks": {f"{p['slug']}#{p['number']}": {
        "head": p["head"], "main": LESSONS_TIP, "outcome": outcome, "at": NOW - H, **kw}}}


for outcome in ("conflicted", "refused", "ran"):
    check(f"young worker PR, its restack {outcome} at the same two heads -> young, its worker's rebase round",
          act_of(done_w, {"ASK-7444": ticket("ASK-7444")}, state=came_back(done_w, outcome))["action"], "young")
check("the same PR after 48h, its ticket open -> wait for the worker's answer",
      act_of(dict(done_w, **OLD), {"ASK-7444": ticket("ASK-7444")}, state=came_back(done_w))["action"], "wait")
check("the same PR after 48h, its ticket done -> close-comment",
      act_of(dict(done_w, **OLD), {"ASK-7444": ticket("ASK-7444", "completed")}, state=came_back(done_w))["action"],
      "close-comment")
d = act_of(done_s, state=came_back(done_s))
check("an updater PR -> its own line names kipi-update.sh as the next step",
      (d["action"], "kipi-update.sh" in d["reason"]), ("wait", True))
check("control: main moved since -> restack", act_of(dict(done_w, base_now=MOVED), state=came_back(done_w))["action"], "restack")
check("control: a crash is no answer -> restack, act() keeps its day rule",
      act_of(done_w, state=came_back(done_w, "crashed"))["action"], "restack")
twice = came_back(done_s, "refused", refusals=po.RESTACK_MAX_REFUSED)
moved_s = dict(done_s, head="d" * 40)
verdict_file(moved_s)
check("a push refused twice is about the branch: a moved head does not bring it back into the gate",
      act_of(moved_s, state=twice)["action"], "wait")
check("control: refused once, then the head moved -> restack",
      act_of(moved_s, state=came_back(done_s, "refused", refusals=1))["action"], "restack")

print("-- the live record is only for the job's own run (2026-12-24)")
# At 02:28 PT a hand-made stand-in called act() with a record of its own and no
# KIPI_PR_OWNER_STATE. save_state() put it over the live one and lost its records.
LIVE = json.dumps({"last_run": {"at": "x"}, "reviews": {"o/r#1": {"head": "a" * 40, "at": 1}}})
PROBE = """import importlib.util, json, pathlib, sys
spec = importlib.util.spec_from_file_location("probe", sys.argv[1])
po = importlib.util.module_from_spec(spec); spec.loader.exec_module(po)
live = pathlib.Path.home() / ".local/state/kipi/pr-owner/state.json"
state = {"bare": lambda: {}, "loads": lambda: po.load_state(po.state_path()),
         "reads the file itself": lambda: json.loads(live.read_text())}.get(sys.argv[2], dict)()
pr = {"slug": "o/fx", "repo": "fx", "number": 1306, "path": "/nowhere", "head": "c" * 40, "base": "main", "branch": "sana/x"}


def ran(argv, *a, **k):
    print("RAN", argv)
    return (0, "") if a and isinstance(a[0], pathlib.Path) else (0, "", "")


po.run = po.run_logged = ran
po.act(pr, {"action": sys.argv[3], "reason": "x", "ticket": {"id": "ASK-1", "state_type": "started", "state_name": "x"}}, state, 1)
"""


def in_home(argv, live=LIVE):
    with tempfile.TemporaryDirectory() as home:
        f = Path(home) / ".local/state/kipi/pr-owner/state.json"
        f.parent.mkdir(parents=True)
        f.write_text(live)
        guard = Path(home) / ".claude/hooks/ps-archive-deny.sh"     # main() asks for it first
        guard.parent.mkdir(parents=True)
        guard.write_text("exit 0\n")
        env = {k: v for k, v in os.environ.items() if k != "KIPI_PR_OWNER_STATE"}
        p = subprocess.run(argv, env=dict(env, HOME=home), capture_output=True, text=True, timeout=60)
        return p.returncode != 0, "KIPI_PR_OWNER_STATE" in p.stderr, f.read_text() == live, p.stdout, p.stderr


# A close or requeue before its first save made a refusal come after the write
# (PR #1655 round 1). Nothing at all may run.
for how, action in (("bare", "restack"), ("loads", "restack"), ("reads the file itself", "restack"),
                    ("bare", "close-requeue"), ("bare", "outside")):
    check(f"a stand-in that calls act() ({how}, {action}): refused, told what to set, live record untouched, nothing ran",
          in_home([sys.executable, "-c", PROBE, str(SUBJECT), how, action])[:4], (True, True, True, ""))
check("control: the job's own run reads the live record",
      "state.json is unreadable" in in_home([sys.executable, str(SUBJECT)], live="{not json")[4], True)

print("-- a conflicted restack is not done, and the same pair of heads is not restacked twice (ASK-7759 wave 3)")
# The 4 live restacks of 2026-12-21 each printed "restacked 0, conflicted 1" and were
# counted as success; a day later each would rerun against the same two heads.
CONFLICTED = ("examined 1 of 4 open PR(s): restacked 0 (0 needed the capability fix, 0 a plugin version, "
              "0 a union ledger), current 0, conflicted 1, failed 0")
TIP = "7e604a899bb9e2e6348e55005a60f1cc15dd17a5"
tips = {"main": TIP}
po.remote_tip = lambda path, branch: tips.get(branch, "")
RESTACK_RUNS.clear()
po.run_logged = lambda argv, log, timeout=2700, cwd=None: (RESTACK_RUNS.append((argv, cwd)), (0, CONFLICTED))[1]
cf_state: dict = {}
k = "assafkip/kipi-system#1306"
ok_, what, write = po.act(rs, {"action": "restack", "reason": "x"}, cf_state, NOW)
check("conflicted: not done (its own outcome), the line names who takes it next, both heads recorded",
      (ok_, write, "NOT DONE" in what, "linear-worker.sh" in what and "cap-ladder.py" in what,
       cf_state["restacks"][k].get("outcome"), cf_state["restacks"][k].get("main"), cf_state["restacks"][k].get("head")),
      (True, "conflicted", True, True, "conflicted", TIP, rs["head"]))
check("a worker branch after the conflict act() just recorded: its rebase round comes from its ticket, not from here",
      act_of(rs, {"ASK-7444": ticket("ASK-7444", "started", started_h=3)}, cf_state)["action"],
      "young")
# The not-done line names a real actor. For a lessons PR the worker and the ladder
# cannot take the branch; the 48h age gate and lessons-daily.sh are the exit.
lessons_rs = verdict_file(pr(number=1323, branch="auto/lessons-20261223-abc1234",
                             title="chore(lessons): auto-learn", base_tip=TIP, **RS_NOW))
lessons_state: dict = {}
po.run_logged = lambda argv, log, timeout=2700, cwd=None: (0, CONFLICTED)
ok_, what, write = po.act(lessons_rs, {"action": "restack", "reason": "x"}, lessons_state, NOW)
po.run_logged = lambda argv, log, timeout=2700, cwd=None: (RESTACK_RUNS.append((argv, cwd)), (0, CONFLICTED))[1]
check("a conflicted lessons restack's line names lessons-daily.sh and the age gate, not the worker or ladder",
      (write, "lessons-daily.sh" in what, "age gate" in what,
       "linear-worker.sh" not in what and "cap-ladder.py" not in what),
      ("conflicted", True, True, True))
ok_, what, write = po.act(rs, {"action": "restack", "reason": "x"}, cf_state, NOW + 25 * H)
check("same PR head, same main, a day later: pr-restack.py is not run again, still not done",
      (len(RESTACK_RUNS), write, "not run again" in what, cf_state["restacks"][k]["at"]), (1, "conflicted", True, NOW + 25 * H))
tips["main"] = "a" * 40
ok_, what, write = po.act(rs, {"action": "restack", "reason": "x"}, cf_state, NOW + 50 * H)
check("main moved: the restack runs again", (len(RESTACK_RUNS), cf_state["restacks"][k]["main"]), (2, "a" * 40))
tips["main"] = ""
cf_state["restacks"][k]["main"] = ""
po.act(rs, {"action": "restack", "reason": "x"}, cf_state, NOW + 75 * H)
check("main unreadable: never matched, so it runs", len(RESTACK_RUNS), 3)
po.act(rs, {"action": "restack", "reason": "x"}, cf_state, NOW + 76 * H)
check("main still unreadable 1h later, same PR head: the day rule left for this case holds it", len(RESTACK_RUNS), 3)
po.act(rs, {"action": "restack", "reason": "x"}, cf_state, NOW + 100 * H)
check("main unreadable, over a day later: it runs again", len(RESTACK_RUNS), 4)

print("-- wave 4: the PR-head half of the not-twice guard, a ran restack, a crash, a refused push")
tips["main"] = TIP
cf_state = {"restacks": {k: {"head": "b" * 40, "at": NOW, "main": TIP, "outcome": "conflicted"}}}
po.act(rs, {"action": "restack", "reason": "x"}, cf_state, NOW + H)
check("same main, the PR head moved: the restack runs again (finding c, the PR-head half)", len(RESTACK_RUNS), 5)
CURRENT = ("examined 1 of 4 open PR(s): restacked 0 (0 needed the capability fix, 0 a plugin version, "
           "0 a union ledger), current 1, conflicted 0, failed 0")
po.run_logged = lambda argv, log, timeout=2700, cwd=None: (RESTACK_RUNS.append((argv, cwd)), (0, CURRENT))[1]
ran_state: dict = {}
po.act(rs, {"action": "restack", "reason": "x"}, ran_state, NOW)
ok_, what, write = po.act(rs, {"action": "restack", "reason": "x"}, ran_state, NOW + H)
check("ran but nothing pushed, same heads an hour later: not run again, counted apart as skipped",
      (len(RESTACK_RUNS), write, "not run again" in what), (6, "skipped", True))
check("the skipped line gives pr-owner's next run as a Pacific time, not a cadence (finding d)",
      re.search(r"looks again at \d{4}-\d\d-\d\d \d\d:\d\d PT", what) is not None, True)
po.run_logged = lambda argv, log, timeout=2700, cwd=None: (RESTACK_RUNS.append((argv, cwd)), (1, "Traceback"))[1]
cr_state: dict = {}
ok_, what, write = po.act(rs, {"action": "restack", "reason": "x"}, cr_state, NOW)
check("a crash is a failed write of ours (alerted), recorded as crashed",
      (ok_, write, cr_state["restacks"][k].get("outcome")), (False, "restack", "crashed"))
ok_, what, write = po.act(rs, {"action": "restack", "reason": "x"}, cr_state, NOW + H)
check("a crash on the same head is not rerun hourly (the day rule's other kept case)",
      (len(RESTACK_RUNS), write, "crashed" in what), (7, "skipped", True))
po.act(rs, {"action": "restack", "reason": "x"}, cr_state, NOW + 25 * H)
check("a crash on the same heads is retried a day later: only a finished outcome holds a pair of heads",
      len(RESTACK_RUNS), 8)
# Wave 3 verifier, finding a: a bare origin with a pre-receive reject; pr-restack.py
# printed "failed 1" with rc 0 and act() recorded "ran" and reran it 25h later.
REFUSED = ("examined 1 of 4 open PR(s): restacked 0 (0 needed the capability fix, 0 a plugin version, "
           "0 a union ledger), current 0, conflicted 0, failed 1")


def _refused(argv, log, timeout=2700, cwd=None):
    RESTACK_RUNS.append((argv, cwd))
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text("\n=== failed ===\n  #1306 sana/ask-7444" + " " * 36
                   + "[\"error: failed to push some refs to '/tmp/o.git'\"]\n\n" + REFUSED + "\n")
    return 0, REFUSED


po.run_logged = _refused
rf_state: dict = {}
ok_, what, write = po.act(rs, {"action": "restack", "reason": "x"}, rf_state, NOW)
rec = rf_state["restacks"][k]
check("a refused push is not done: recorded as failed with pr-restack.py's reason, counted apart",
      (ok_, write, rec.get("outcome"), "failed to push some refs" in (rec.get("why") or ""), rec.get("refusals"),
       "recorded as failed" in what and "linear-worker.sh" in what and "cap-ladder.py" in what),
      (True, "refused", "refused", True, 1, True))
po.act(rs, {"action": "restack", "reason": "x"}, rf_state, NOW + 25 * H)
check("refused, same heads a day later: not run again", len(RESTACK_RUNS), 9)
rs2 = dict(rs, head="c" * 40)
po.act(rs2, {"action": "restack", "reason": "x"}, rf_state, NOW + 26 * H)
check("refused, then the PR head moved: tried again, refusal 2", (len(RESTACK_RUNS), rf_state["restacks"][k]["refusals"]),
      (10, 2))
rs3 = dict(rs, head="d" * 40)
ok_, what, write = po.act(rs3, {"action": "restack", "reason": "x"}, rf_state, NOW + 27 * H)
check("after 2 refusals a new head is not tried: the line names the worker's round, then cap-ladder.py",
      (len(RESTACK_RUNS), write, "refused 2 times" in what and "cap-ladder.py" in what), (10, "refused", True))
po.run_logged = _real_rl
po.remote_tip = _real_tip
cnt = {"restack": 4, "restack-conflicted": 0}
po.recount(cnt, "restack", True, "conflicted")
po.recount(cnt, "restack", True, "refused")
po.recount(cnt, "restack", True, "skipped")
po.recount(cnt, "restack", True, "")
check("the run summary counts a restack that did not land apart, never as a restack", cnt,
      {"restack": 1, "restack-conflicted": 1, "restack-refused": 1, "restack-skipped": 1})

# remote_tip on the real shape: a clone with an origin remote, read with no fetch.
with tempfile.TemporaryDirectory() as _td:
    _o, _c = Path(_td) / "o.git", Path(_td) / "c"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(_o)], check=True)
    subprocess.run(["git", "clone", "-q", str(_o), str(_c)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(_c), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q",
                    "--allow-empty", "-m", "x"], check=True)
    subprocess.run(["git", "-C", str(_c), "push", "-q", "origin", "main"], check=True, capture_output=True)
    _sha = subprocess.run(["git", "-C", str(_c), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    po.run = REAL_RUN  # the one real read here: git ls-remote against a temp bare origin
    _got = (po.remote_tip(_c, "main"), po.remote_tip(_c, "nope"))
    po.run = blocked_run
    check("remote_tip reads origin's branch tip from a real clone; a missing branch reads empty", _got, (_sha, ""))

print("-- forks are never acted on (PR #659 round 1, major 1)")
LOOKED: list[str] = []


def watching(ident):
    LOOKED.append(ident)
    return ticket(ident, "started", started_h=400)


fork = pr(provenance="fork", branch="sana/ask-2540", title="looks like ours")
check("a fork on sana/ask-2540, its ticket started long ago -> outside",
      po.decide(fork, NOW, {}, watching, 1, set())["action"], "outside")
check("... and Linear is never read for it", LOOKED, [])
check("an unstated head -> outside", act_of(pr(provenance="unstated"))["action"], "outside")
check("a fork whose alert is filed -> outside-filed, no second alert",
      act_of(fork, state={"outside": {"assafkip/kipi-system#526": {"head": "x", "at": NOW - H}}})["action"], "outside-filed")
# ASK-7790: kipi-system #1090 read outside-filed for 8 days after its alert closed.
filed_on = {"outside": {"assafkip/kipi-system#526": {"head": "x", "at": NOW - H, "ticket": "ASK-7019"}}}
check("a fork whose alert is still open -> outside-filed",
      act_of(fork, {"ASK-7019": ticket("ASK-7019", "backlog")}, filed_on)["action"], "outside-filed")
check("a fork whose alert was closed as Duplicate -> outside, raised again",
      act_of(fork, {"ASK-7019": ticket("ASK-7019", "canceled")}, filed_on)["action"], "outside")
check("a fork whose alert has Linear's own duplicate state type -> outside, raised again",
      act_of(fork, {"ASK-7019": ticket("ASK-7019", "duplicate")}, filed_on)["action"], "outside")
check("a fork whose alert was Done -> outside, raised again",
      act_of(fork, {"ASK-7019": ticket("ASK-7019", "completed")}, filed_on)["action"], "outside")
check("a fork whose alert no longer exists -> outside, raised again",
      act_of(fork, {}, filed_on)["action"], "outside")
check("Linear cannot answer for the alert -> outside-filed, never a second alert",
      act_of(fork, {"ASK-7019": RuntimeError("HTTP 500")}, filed_on)["action"], "outside-filed")
check("a fork opened 100 seconds ago -> young, not alerted (PR #659 round 3, minor)",
      act_of(pr(provenance="fork", created=NOW - 100, pushed=NOW - 100))["action"], "young")
check("an old fork pushed an hour ago -> wait (the 12h quiet gate holds forks too)",
      act_of(pr(provenance="fork", pushed=NOW - H))["action"], "wait")
check("provenance comes from ci-redrive's head_provenance",
      [po.normalize("o/r", "r", "/p", {"number": 1, "isCrossRepository": v})["provenance"] for v in (False, True, None)],
      ["same-repo", "fork", "unstated"])

print("-- a PR cap-ladder.py owns is yielded (ASK-3824, PR #662)")
owned = pr(reviewer=("approved", "APPROVE"), merge_state="CLEAN", ladder="cap-ladder owns it: ASK-2540 holds capout")
check("a ladder-owned PR -> ladder, even when it would merge", act_of(owned)["action"], "ladder")
check("a ladder-owned PR -> ladder, and Linear is never read",
      (po.decide(owned, NOW, {}, watching, 1, set())["action"], LOOKED), ("ladder", []))
check("a ladder-owned PR still young -> young (the gates come first)",
      act_of({**owned, "created": NOW - H, "pushed": NOW - H})["action"], "young")

print("-- merge needs our read of CI green; UNSTABLE alone is no veto (PR #659 rounds 1 and 2)")
ok_rv = ("approved", "APPROVE")
check("approved, UNSTABLE, CI red -> not a merge",
      act_of(pr(reviewer=ok_rv, merge_state="UNSTABLE", ci="red", ci_names=["lint=FAILURE"]),
             {"ASK-2540": ticket("ASK-2540")})["action"], "close-requeue")
check("approved, UNSTABLE only from the advisory codex slot, CI green -> merge (round 2 major)",
      act_of(pr(reviewer=ok_rv, merge_state="UNSTABLE"), {"ASK-2540": ticket("ASK-2540")})["action"], "merge")
check("approved, UNSTABLE, CI still running -> wait",
      act_of(pr(reviewer=ok_rv, merge_state="UNSTABLE", ci="running", ci_names=["validate"]))["action"], "wait")
check("normalize: codex-approved red is not CI, so an UNSTABLE PR reads CI green",
      po.normalize("o/r", "r", "/p", {"number": 1, "isCrossRepository": False, "mergeStateStatus": "UNSTABLE",
                                      "statusCheckRollup": [{"__typename": "StatusContext", "context": "kipi/codex-approved", "state": "FAILURE"},
                                                            {"__typename": "CheckRun", "name": "validate", "status": "COMPLETED", "conclusion": "SUCCESS"}]})["ci"],
      "green")
check("approved, CLEAN, CI still running -> wait",
      act_of(pr(reviewer=ok_rv, merge_state="CLEAN", ci="running", ci_names=["validate"]))["action"], "wait")
check("approved, CLEAN, but our read of CI is red -> not a merge (the two reads can disagree)",
      act_of(pr(reviewer=ok_rv, merge_state="CLEAN", ci="red", ci_names=["scan=ACTION_REQUIRED"]),
             {"ASK-2540": ticket("ASK-2540")})["action"], "close-requeue")
check("approved, HAS_HOOKS, CI green -> merge", act_of(pr(reviewer=ok_rv, merge_state="HAS_HOOKS"))["action"], "merge")

print("-- an approved PR GitHub will not merge is asked of pr-verdict-lib.sh rework_gate (PR #659 round 5)")
t2540 = {"ASK-2540": ticket("ASK-2540")}
check("approved, CI green, MERGEABLE, BLOCKED -> wait, never rework or close (rework_gate says terminal)",
      act_of(pr(reviewer=ok_rv, merge_state="BLOCKED"), t2540)["action"], "wait")
check("approved, CI green, MERGEABLE, merge state UNKNOWN -> wait",
      act_of(pr(reviewer=ok_rv, merge_state="UNKNOWN"), t2540)["action"], "wait")
no_field = po.normalize("o/r", "r", "/p", {"number": 1, "isCrossRepository": False, "mergeable": "MERGEABLE"})["merge_state"]
check("gh omitted mergeStateStatus on an approved green PR -> wait, not a rework (round 5 minor)",
      act_of(pr(reviewer=ok_rv, merge_state=no_field), t2540)["action"], "wait")
tried = {"updates": {"assafkip/kipi-system#526": {"head": pr()["head"], "at": NOW - H, "accepted": NOW - H}}}
check("approved, BEHIND, GitHub accepted update-branch at this head and the head did not move -> update again, held",
      [(d["action"], bool(d.get("held"))) for d in [act_of(pr(reviewer=ok_rv, merge_state="BEHIND"), t2540, tried)]],
      [("update", True)])
check("approved, BEHIND, update-branch failed twice at this head -> update again (PR #693 round 2)",
      act_of(pr(reviewer=ok_rv, merge_state="BEHIND"), t2540,
             {"updates": {"assafkip/kipi-system#526": {"head": pr()["head"], "at": NOW - H, "fails": 2, "err": "HTTP 502"}}})["action"],
      "update")
check("approved, BEHIND, update-branch failed 30 times at this head -> update again, never red, naming the error",
      [(d["action"], "HTTP 403" in d["reason"]) for d in [act_of(pr(reviewer=ok_rv, merge_state="BEHIND"), t2540,
       {"updates": {"assafkip/kipi-system#526": {"head": pr()["head"], "at": NOW - H, "fails": 30, "err": "HTTP 403"}}})]],
      [("update", True)])
check("approved, BEHIND, an update asked at an older head -> update again",
      act_of(pr(reviewer=ok_rv, merge_state="BEHIND"), t2540,
             {"updates": {"assafkip/kipi-system#526": {"head": "c" * 40, "at": NOW - H}}})["action"], "update")
check("approved, no check at the head, base has no workflow -> merge, never logged as CI green",
      [(d["action"], "CI green" in d["reason"]) for d in
       [act_of(pr(reviewer=ok_rv, merge_state="CLEAN", ci="none", no_ci=True))]], [("merge", False)])
check("approved, no check at the head, base has a workflow -> red, not a merge",
      act_of(pr(reviewer=ok_rv, merge_state="CLEAN", ci="none", no_ci=False), t2540)["action"], "close-requeue")
check("no check at the head and the workflow read never happened -> hold",
      act_of(pr(reviewer=ok_rv, merge_state="CLEAN", ci="none"))["action"], "hold")
_lib = getattr(po, "VERDICT_LIB", None)
po.VERDICT_LIB = TMP / "no-such-lib.sh"
check("rework_gate cannot answer -> hold, never a guess",
      act_of(pr(reviewer=ok_rv, merge_state="BLOCKED"), t2540)["action"], "hold")
po.VERDICT_LIB = _lib

# ---------------------------------------------------------------- readers
print("-- readers")
check("the floor description is read from reviewer-floor.sh", FLOOR.startswith("no reviewer verdict at this head"), True)
check("reviewer-floor.sh posts exactly that variable",
      '-f "description=$FLOOR_DESC"' in (SCRIPTS / "reviewer-floor.sh").read_text(), True)
rs = lambda st, desc: po.reviewer_state([{"context": "kipi/reviewer-approved", "state": st, "description": desc}], FLOOR)
check("floor status -> unreviewed", rs("failure", FLOOR)[0], "unreviewed")
check("no status -> unreviewed", po.reviewer_state([], FLOOR)[0], "unreviewed")
check("REQUEST CHANGES -> rejected", rs("failure", "delta a..b: REQUEST CHANGES")[0], "rejected")
check("unstated -> rejected", rs("failure", "unstated: no verdict parsed from the review")[0], "rejected")
check("APPROVE -> approved", rs("success", "APPROVE")[0], "approved")
check("cap pending -> cap", rs("pending", "review cap reached (3); needs a human decision")[0], "cap")
check("CI: a running check run -> running",
      po.ci_state([{"__typename": "CheckRun", "name": "validate", "status": "IN_PROGRESS", "conclusion": ""}])[0], "running")
check("CI: a failed check run -> red",
      po.ci_state([{"__typename": "CheckRun", "name": "validate", "status": "COMPLETED", "conclusion": "FAILURE"}])[0], "red")
check("CI: the reviewer context is not CI, so alone it is no check at all (PR #659 round 7, minor 1)",
      po.ci_state([{"__typename": "StatusContext", "context": "kipi/reviewer-approved", "state": "FAILURE"}])[0], "none")
check("CI: a third engine's slot is not CI either (PR #659 round 1, minor 1)",
      po.ci_state([{"__typename": "StatusContext", "context": "kipi/gemini-approved", "state": "FAILURE"}])[0], "none")
check("CI: an engine slot red beside a passing check -> green",
      po.ci_state([{"__typename": "StatusContext", "context": "kipi/gemini-approved", "state": "FAILURE"},
                   {"__typename": "CheckRun", "name": "validate", "status": "COMPLETED", "conclusion": "SUCCESS"}])[0], "green")
check("ticket from a fix/ branch", po.ticket_candidates("fix/fleet-scan-runner-trees-drain-ask-2540", ""), ["ASK-2540"])
check("ticket from a title", po.ticket_candidates("feature", "fix(ASK-142): stop-hook routing"), ["ASK-142"])
check("lessons/weekly-2026-10-19 names no ticket", po.ticket_candidates("lessons/weekly-2026-10-19", "weekly distill 2026-10-19"), [])
check("worker branch", po.worker_branch_issue("sana/ask-3036"), "ASK-3036")
check("lane branch is not a worker branch", po.worker_branch_issue("sana/ask-3036-slug"), "")

# ---------------------------------------------------------------- the cap-ladder yield
print("-- ladder_check drives the real cap-ladder.py ladder_owns() (ASK-3824, PR #662)")
import subprocess


def try_call(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except Exception as exc:  # an old pr-owner.py has no ladder_check at all
        return f"RAISED {type(exc).__name__}: {exc}"


LSTATE = TMP / "ladder-state"
(LSTATE / "pr-reviews" / "codex").mkdir(parents=True)
(LSTATE / "linear-worker-attempts.json").write_text(json.dumps({
    "ASK-777": {"capout": True, "capout_at": "2026-11-01T00:00:00Z", "count": 1},
    "ASK-778": {"rounds": 1}}))
(LSTATE / "pr-reviews" / ".round-cap-o_fx-pr-55").write_text("")
lpr = lambda branch, n=10: pr(slug="o/fx", number=n, branch=branch)

# The REAL ladder: this tree's copy once PR #662 is on main, else #662's pushed
# branch. Never a hand model of what the ladder owns (RCA 2026-11-08, root cause 2).
real_src = SCRIPTS / "cap-ladder.py"
if not real_src.is_file():
    got = subprocess.run(["git", "-C", str(REPO), "show",
                          "origin/sana/ask-3824-ladder:q-system/.q-system/scripts/cap-ladder.py"],
                         capture_output=True, text=True)
    if got.returncode == 0 and "def ladder_owns(" in got.stdout:
        real_src = TMP / "ladder-real" / "cap-ladder.py"
        real_src.parent.mkdir()
        real_src.write_text(got.stdout)
    else:
        real_src = None
REAL_CASES = [("sana/ask-777", 10), ("sana/ask-777-slug", 10), ("sana/ask-555", 55), ("sana/ask-778", 10),
              ("fix/x-ask-777", 10)]
if real_src:
    po.CAP_LADDER = real_src
    real_owns = {c: try_call(lambda *a: po.ladder_check(*a), lpr(*c), str(LSTATE)) for c in REAL_CASES}
    check("real ladder: sana/ask-777 with a capout -> owned",
          str(real_owns[("sana/ask-777", 10)]).startswith("cap-ladder owns it: ASK-777"), True)
    # PR #982 round 1, major 1: rungs 1-3 act on sana/<id>-<suffix>, so a capped one is the ladder's.
    check("real ladder: a capped suffix lane branch -> owned",
          str(real_owns[("sana/ask-777-slug", 10)]).startswith("cap-ladder owns it: ASK-777"), True)
    check("real ladder: a round-cap marker for o/fx#55 -> owned",
          str(real_owns[("sana/ask-555", 55)]).startswith("cap-ladder owns it: ASK-555"), True)
    check("real ladder: an entry with no cap -> not owned", real_owns[("sana/ask-778", 10)], "")
    check("real ladder: a fix/ branch -> not owned", real_owns[("fix/x-ask-777", 10)], "")
else:
    real_owns = {}
    print("  note: cap-ladder.py is in neither this tree nor origin/sana/ask-3824-ladder; "
          "the real-ladder checks run once PR #662 is on main")

# PR #662 NOT IN THIS CHECKOUT: yield everything the ladder could own. A superset
# of ladder_owns, so the two jobs never both write one PR.
po.CAP_LADDER = TMP / "no-such-dir" / "cap-ladder.py"
fb = {c: try_call(lambda *a: po.ladder_check(*a), lpr(*c), str(LSTATE)) for c in REAL_CASES}
check("ladder absent: sana/ask-777 with a record -> yielded", "PR #662" in str(fb[("sana/ask-777", 10)]), True)
check("ladder absent: the lane branch with a record -> yielded too", "PR #662" in str(fb[("sana/ask-777-slug", 10)]), True)
check("ladder absent: the round-cap marker -> yielded", "PR #662" in str(fb[("sana/ask-555", 55)]), True)
check("ladder absent: a fix/ branch with no marker -> not yielded", fb[("fix/x-ask-777", 10)], "")
check("ladder absent: no record at all -> not yielded",
      try_call(lambda *a: po.ladder_check(*a), lpr("sana/ask-999"), str(LSTATE)), "")
if real_owns:
    check("ladder absent yields every PR the real ladder owns (never two writers)",
          [c for c in REAL_CASES if real_owns[c] and not str(fb[c]).startswith("cap-ladder")
           and "PR #662" not in str(fb[c])], [])
broken = TMP / "broken" / "cap-ladder.py"
broken.parent.mkdir()
broken.write_text("X = 1\n")
po.CAP_LADDER = broken
check("a cap-ladder.py with no ladder_owns() raises, so main holds the PR",
      str(try_call(lambda *a: po.ladder_check(*a), lpr("sana/ask-777"), str(LSTATE))).startswith("RAISED RuntimeError"), True)
po.CAP_LADDER = real_src or (TMP / "no-such-dir" / "cap-ladder.py")

print("-- the branch is never deleted")
for argv in (["pr", "close", "1", "--delete-branch"], ["pr", "merge", "1", "-d"]):
    try:
        po.gh_write(argv)
        check(f"gh_write refuses {' '.join(argv)}", "sent", "refused")
    except SystemExit:
        check(f"gh_write refuses {' '.join(argv)}", "refused", "refused")
check("a refused write never reached a subprocess, real or blocked", BLOCKED, [])
src = SUBJECT.read_text()
check("'--delete-branch' appears only in the refusal", src.count('"--delete-branch"'), 1)

# ---------------------------------------------------------------- the real alert sink
# THE SINK IS DRIVEN, NOT MODELLED (PR #659 round 3, major). A temp copy of the
# real slack-notify.sh runs as a real subprocess, and its alert-to-linear.py is a
# wrapper that runs the REAL alert-to-linear.py main(): fingerprint, lock, dedup,
# create. Only the Linear transport is fake, a JSON file, and urlopen is blocked.
# Round 3's fake returned (0, "", "") for every alert, so a second fork PR was
# never a case this suite could see.
SINK = TMP / "sink"
SINK.mkdir()
SINK_NOTIFY = SINK / "slack-notify.sh"
shutil.copy(SCRIPTS / "slack-notify.sh", SINK_NOTIFY)
FAKE_LINEAR = TMP / "fake-linear.json"
FAKE_LINEAR.write_text(json.dumps({"issues": [], "comments": []}))
(SINK / "alert-to-linear.py").write_text(r"""
import importlib.util, json, os, sys, urllib.request
def _blocked(*a, **k):
    raise RuntimeError("test: network blocked")
urllib.request.urlopen = _blocked
spec = importlib.util.spec_from_file_location("alert_to_linear_real", os.environ["PR_OWNER_TEST_SINK_REAL"])
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
DB = os.environ["PR_OWNER_TEST_FAKE_LINEAR"]
mod._state_dir = lambda: os.environ["PR_OWNER_TEST_ALERT_STATE"]
class Fake:
    def linear_api_key(self):
        return "test-key"
    def graphql(self, q, v=None):
        db = json.load(open(DB))
        v = v or {}
        if "teams(filter" in q:
            out = {"teams": {"nodes": [{"id": "team-1", "key": "ASK"}]}}
        elif "labels(first" in q:
            out = {"team": {"labels": {"nodes": [{"id": "l1", "name": "owner:sana"}, {"id": "l2", "name": "needs-triage"}]}}}
        elif "projects(first" in q:
            out = {"team": {"projects": {"nodes": []}}}
        elif "issueCreate" in q:
            n = 9001 + len(db["issues"])
            i = {"id": f"uuid-{n}", "identifier": f"ASK-{n}", "url": f"https://linear.app/ASK-{n}",
                 "state": {"type": "backlog"}, "title": v["input"]["title"], "description": v["input"]["description"]}
            db["issues"].append(i)
            out = {"issueCreate": {"success": True, "issue": {k: i[k] for k in ("id", "identifier", "url")}}}
        elif "commentCreate" in q:
            db["comments"].append(v["input"])
            out = {"commentCreate": {"success": True}}
        elif "issue(id:" in q:
            hit = [i for i in db["issues"] if v.get("id") in (i["id"], i["identifier"])]
            out = {"issue": {k: hit[0][k] for k in ("id", "identifier", "url", "state")} if hit else None}
        else:
            raise RuntimeError("fake Linear: unexpected query " + q[:60])
        json.dump(db, open(DB, "w"))
        return out
mod._load_linear = lambda: Fake()
sys.exit(mod.main(sys.argv))
""")
# KIPI_NOTIFY_TEST_ISOLATED: the sink fakes the transport and blocks urlopen, so
# slack-notify's test-ancestor guard (ASK-743) stands down and the real path runs.
os.environ.update({"KIPI_NOTIFY_TEST_ISOLATED": "1", "KIPI_NOTIFY": str(SINK_NOTIFY), "PR_OWNER_TEST_SINK_REAL": str(SCRIPTS / "alert-to-linear.py"),
                   "PR_OWNER_TEST_FAKE_LINEAR": str(FAKE_LINEAR), "PR_OWNER_TEST_ALERT_STATE": str(TMP / "alert-state"),
                   "KIPI_INSTANCE_NAME": "kipi-system"})
for k in ("KIPI_LINEAR_API_URL", "KIPI_ALERT_CAPTURE", "PYTEST_CURRENT_TEST", "KIPI_LINEAR_QUEUE"):
    os.environ.pop(k, None)


def linear_db():
    return json.loads(FAKE_LINEAR.read_text())


# ---------------------------------------------------------------- the review runner
print("-- the review's output goes to a log file, never a pipe")
# pr-review-agent.sh starts a watchdog `( sleep "$secs"; ... ) &` (line 334) that
# inherits stdout. A caller reading the reviewer through a pipe waits for that
# sleep, up to 40 minutes after the review is done. This stub does the same with
# a 20s sleep, and runs as a real subprocess.
stub_root = TMP / "stubroot"
stub_root.mkdir()
(stub_root / "kipi").write_text('#!/bin/bash\necho "stub $*"\n( sleep 20 ) &\nexit 0\n')
saved = (po.ROOT, po.run, po.read_ticket)
po.ROOT = stub_root
po.run = lambda argv, timeout=120, env=None, cwd=None: (
    REAL_RUN(argv, timeout, env, cwd) if len(argv) > 1 and argv[1] == str(stub_root / "kipi") else blocked_run(argv))
po.read_ticket = loader({})
rv_pr = pr(slug="o/fx", number=77, branch="feat/x", title="feat: x", path=str(TMP))
t0 = time.monotonic()
got = try_call(po.act, rv_pr, {"action": "review", "reason": "CI green, no reviewer verdict"}, {}, NOW)
took = time.monotonic() - t0
po.ROOT, po.run, po.read_ticket = saved
check("the review returns while the reviewer's background sleep still holds its output (under 10s)",
      (took < 10, f"{took:.1f}s" if took >= 10 else "fast"), (True, "fast"))
check("... and reports the review posted", got[0] if isinstance(got, tuple) else got, True)
rlog = po.state_path().parent / "reviews" / "o_fx-pr-77.log"
check("... and the reviewer's output is in pr-owner's review log",
      "stub review 77 --repo" in (rlog.read_text() if rlog.is_file() else ""), True)
po.state_path().unlink(missing_ok=True)  # the dry run below asserts it leaves none

# ---------------------------------------------------------------- apply and dry, end to end
print("-- --apply and the dry run, end to end on a faked fleet")
SLUG = "o/fx"
SHA = {n: f"{n:02d}" + "ab" * 19 for n in range(1, 15)}
OLD, FRESH = "2026-10-01T00:00:00Z", "2026-11-08T20:00:00Z"
ROLL_OK = [{"__typename": "CheckRun", "name": "validate", "status": "COMPLETED", "conclusion": "SUCCESS"}]


def raw(n, branch, title="t", **kw):
    r = {"number": n, "title": title, "url": f"https://github.com/{SLUG}/pull/{n}", "headRefName": branch,
         "headRefOid": SHA[n], "baseRefName": "main", "createdAt": OLD, "isDraft": False, "isCrossRepository": False,
         "mergeable": "MERGEABLE", "mergeStateStatus": "BLOCKED", "statusCheckRollup": ROLL_OK}
    r.update(kw)
    return r


PRS = [raw(1, "fix/thing-ask-2540"), raw(2, "sana/ask-3036"), raw(3, "feat/ok", mergeStateStatus="CLEAN"),
       raw(4, "feat/a"), raw(5, "feat/b"), raw(6, "feat/fresh"), raw(7, "lessons/weekly-2026-10-19"),
       raw(8, "sana/ask-142"), raw(9, "sana/ask-3036", title="fork (ASK-2540)", isCrossRepository=True),
       raw(10, "sana/ask-777"), raw(11, "feat/other-fork", isCrossRepository=True),
       raw(12, "feat/new-fork", isCrossRepository=True, createdAt=FRESH),
       raw(14, "feat/busy-fork", isCrossRepository=True)]
PUSHED = {n: (FRESH if n in (6, 14) else OLD) for n in SHA}
REVIEWER = {1: ("failure", "delta x..y: REQUEST CHANGES"), 2: ("failure", "unstated: no verdict parsed from the review"),
            3: ("success", "APPROVE"), 4: ("failure", FLOOR), 5: ("failure", FLOOR), 6: ("failure", FLOOR),
            7: ("failure", FLOOR), 8: ("failure", "delta x..y: REQUEST CHANGES"),
            9: ("failure", "delta x..y: REQUEST CHANGES"), 10: ("failure", "delta x..y: REQUEST CHANGES"),
            11: ("failure", FLOOR), 12: ("failure", FLOOR), 14: ("failure", FLOOR)}
LEDGERS = {SHA[7]: {"k1": {"status": "published"}, "k2": {"status": "published"}}, "mb7": {}, "main": {"k1": {}, "k2": {}, "k0": {}}}
TICKETS = {"ASK-2540": ticket("ASK-2540", "backlog"), "ASK-3036": ticket("ASK-3036", "started", started_h=400),
           "ASK-142": ticket("ASK-142", "started", started_h=200), "ASK-777": ticket("ASK-777", "backlog")}
SENT: list[list[str]] = []
MERGED: set = set()
FILES: dict = {}   # what a PR changes, when a test names it


SPEC_REFUSE: set = set()


def fake_run(argv, timeout=120, env=None, cwd=None):
    argv = [str(a) for a in argv]
    SENT.append(argv)
    if "--next-actor" in argv:
        return NEXT_ACTOR[0]
    ok = lambda obj: (0, json.dumps(obj), "")
    if argv[:3] == ["gh", "pr", "list"]:
        return ok(PRS)
    if argv[:3] == ["gh", "pr", "view"]:
        n = int(argv[3])
        files = [{"path": "lesson-candidates/.processed.json"}] if n == 7 else [{"changeType": "MODIFIED", **f} for f in FILES.get(n, [{"path": "x.py"}])]
        armed = next((p.get("autoMergeRequest") for p in PRS if p["number"] == n), None)
        return ok({"commits": [{"committedDate": PUSHED[n]}], "files": files,
                   "url": f"https://github.com/{SLUG}/pull/{n}", "headRefOid": SHA[n],
                   "state": "MERGED" if n in MERGED else "OPEN", "autoMergeRequest": armed})
    if argv[:2] == ["gh", "api"]:
        path = argv[2]
        if "/status" in path:
            n = next(k for k, v in SHA.items() if v in path)
            st, desc = REVIEWER[n]
            return ok({"statuses": [{"context": "kipi/reviewer-approved", "state": st, "description": desc}]})
        if "/compare/" in path:
            return ok({"merge_base_commit": {"sha": "mb7"}})
        if "/contents/" in path:
            ref = path.split("ref=")[1]
            return ok({"content": base64.b64encode(json.dumps(LEDGERS.get(ref, {})).encode()).decode()})
    if argv[:3] in (["gh", "pr", "close"], ["gh", "pr", "merge"], ["gh", "pr", "comment"]):
        if argv[2] == "merge":
            MERGED.add(int(argv[-1]))
        return 0, "", ""
    if len(argv) > 2 and argv[1].endswith("linear-sync.py"):
        return 0, f"{argv[3]}: In Progress -> Backlog (exit: pr-owner)" if argv[2] == "requeue" else "", ""
    if len(argv) > 2 and argv[2] == "review":
        return 0, "", ""
    # spec-merge-gate.py (ASK-4947) owns its own suite; here it answers allow unless
    # SPEC_REFUSE names the PR, so the chokepoint's refusal path is tested too.
    if len(argv) > 2 and argv[1].endswith("spec-merge-gate.py"):
        if argv[2] in SPEC_REFUSE:
            return 2, f"spec-merge-gate: REFUSED PR #{argv[2]} at x: .prd-os/issues/s.md reads status: in-progress.", ""
        return 0, "", ""
    if len(argv) > 1 and argv[1] == str(SINK_NOTIFY):
        return REAL_RUN(argv, timeout=60)
    if len(argv) > 1 and argv[1].endswith("slack-notify.sh"):
        return 1, "", "test: refused, only the temp copy of slack-notify.sh may run"
    if argv[-1] == "close-overdue": return 0, "", ""   # no hatch is open
    return 1, "", "unfaked: " + " ".join(argv)


guard = TMP / "guard.sh"
guard.write_text("#!/bin/bash\necho '{}'\n")
po.run = fake_run
po.fleet_repos = lambda root=None: ([("fx", str(TMP / "fx"), "")], "")
SYNC_ROWS: list = []   # ASK-7790: registry repos outside the dispatch set; none unless a check sets them
po.sync_repos = lambda root, rows, targets: SYNC_ROWS
po.slug_for = lambda root, path, targets: SLUG
po.archived = lambda path, label: False
po.archive_guard = lambda: guard
po.read_ticket = loader(TICKETS)


def fake_run_logged(argv, log, timeout=2700):
    SENT.append([str(a) for a in argv])
    return 0, ""


po.run_logged = fake_run_logged
(TMP / "fx").mkdir()
(TMP / "worker").mkdir(exist_ok=True)
(TMP / "worker" / "linear-worker-attempts.json").write_text(json.dumps({"ASK-777": {"capout": True, "count": 1}}))


def writes():
    out = []
    for a in SENT:
        if a[:3] in (["gh", "pr", "close"], ["gh", "pr", "merge"], ["gh", "pr", "comment"]):
            out.append(a)
        elif len(a) > 2 and (a[1].endswith("linear-sync.py") or a[1].endswith("slack-notify.sh") or a[2] == "review"):
            out.append(a)
    return out


def sent_for(n, verb):
    return [a for a in writes() if verb in a[:3] and str(n) in a[3:4]]


os.environ["KIPI_PR_OWNER_NOW"] = str(NOW)
SENT.clear()
rc = po.main(["--skip", "fx#8"])
check("dry run exits 0", rc, 0)
check("dry run sends no write", writes(), [])
check("dry run leaves no state file", po.state_path().exists(), False)

SENT.clear()
rc = po.main(["--apply", "--skip", "o/fx#8"])
check("--apply exits 0", rc, 0)
close1 = sent_for(1, "close")
check("#1 (fix/, ticket in Backlog) is closed", len(close1), 1)
check("#1's close keeps the branch", "--delete-branch" in (close1[0] if close1 else []), False)
check("#1's ticket gets a progress note, not a requeue (it is in Backlog)",
      [a[2] for a in writes() if a[1].endswith("linear-sync.py") and a[3] == "ASK-2540"], ["progress"])
check("#2 (worker branch) waits for its named mover: no comment or close",
      (len(sent_for(2, "comment")), len(sent_for(2, "close"))), (0, 0))
req = [a for a in writes() if a[1].endswith("linear-sync.py") and a[3] == "ASK-3036"]
check("#2's started ticket is left to the worker, not requeued", req, [])
# The gate's shape puts the PR number last, not at argv[3] where sent_for() looks.
merge3 = [a for a in writes() if a[:3] == ["gh", "pr", "merge"] and a[-1] == "3"]
check("#3 is merged with the gate's one shape (PR #659 round 7, minor 3)",
      merge3, [["gh", "pr", "merge", "--auto", "--squash", "3"]])
rev = [a for a in writes() if len(a) > 2 and a[2] == "review"]
check("one review this run, on #4", [a[3] for a in rev], ["4"])
check("#5 waits: the run's one review is spent", sent_for(5, "close") + sent_for(5, "comment"), [])
check("#6 (pushed an hour ago) gets nothing", sent_for(6, "close") + sent_for(6, "comment"), [])
check("#7 (lessons batch on main) is closed as superseded", len(sent_for(7, "close")), 1)
check("#8 (--skip) gets nothing", [a for a in writes() if "8" in a[3:4] or "ASK-142" in a], [])
check("#9 (a fork on sana/ask-3036) gets no close, comment, merge, review or Linear write; the only read is its commits",
      [a for a in SENT if ("9" in a[3:4] or any(SHA[9] in x for x in a)) and a[:3] != ["gh", "pr", "view"]], [])
check("... and that read asks for commits only", [a[-1] for a in SENT if a[:4] == ["gh", "pr", "view", "9"]], ["commits"])
st = json.loads(po.state_path().read_text())
issues = linear_db()["issues"]
import re as _re
names = lambda i: _re.findall(r"PR #(\d+) \(", i["description"])
check("each old fork gets its own Linear ticket from the real sink, naming it (round 3 major)",
      {"9", "11"} <= {names(i)[0] for i in issues if names(i)}, True)
by_pr = {names(i)[0]: i["identifier"] for i in issues if names(i)}
check("pr-owner records the ticket the sink named, per PR",
      {k: (st.get("outside") or {}).get(f"o/fx#{k}", {}).get("ticket") for k in ("9", "11")},
      {"9": by_pr.get("9", "none"), "11": by_pr.get("11", "none")})
check("#12 and #14 are outside now; age and quiet do not own them",
      ("o/fx#12" in (st.get("outside") or {}), "o/fx#14" in (st.get("outside") or {}),
       [len([a for a in writes() if a[1].endswith("slack-notify.sh") and f"PR #{n} (" in a[2]]) for n in (12, 14)]),
      (True, True, [1, 1]))
check("#10 (cap-ladder owns ASK-777) gets no write at all",
      [a for a in writes() if "10" in a[3:4] or "ASK-777" in a], [])
check("no strike is recorded for #2", st.get("strikes") or {}, {})
check("the review on #4 is recorded at its head", st["reviews"]["o/fx#4"]["head"], SHA[4])

SENT.clear()
PRS[:] = [p for p in PRS if p["number"] in (1, 2, 4, 9, 11)]
# The sink's alert tickets exist and are open in Linear: ASK-7790 reads them back,
# and only a closed or missing alert is raised again.
TICKETS.update({i["identifier"]: ticket(i["identifier"], "backlog") for i in issues})
os.environ["KIPI_PR_OWNER_NOW"] = str(NOW + 49 * H)
po.main(["--apply"])
check("49h later, #2 still waits for its named mover, not a strike-clock close", len(sent_for(2, "close")), 0)
check("49h later, #1, reopened at the head pr-owner closed, gets no second close or comment",
      sent_for(1, "close") + sent_for(1, "comment"), [])
fork_alert = lambda a: a[1].endswith("slack-notify.sh") and ("PR #9 (" in a[2] or "PR #11 (" in a[2])  # noqa: E731
check("49h later, neither fork's alert is filed a second time",
      ([a for a in writes() if fork_alert(a)], len([i for i in linear_db()["issues"] if names(i) and names(i)[0] in ("9", "11")])),
      ([], 2))
check("49h later, #4's review that never landed files its one held alert (PR #693 round 4)",
      len([a for a in writes() if a[1].endswith("slack-notify.sh") and "PR #4 (" in a[2]]), 1)
check("... and #2's ticket still gets no pr-owner write",
      [a for a in writes() if a[1].endswith("linear-sync.py") and a[3] == "ASK-3036"], [])
check("49h later, #4 reviewed at this head with no verdict is reviewed again, never closed (PR #693 round 4)",
      (len(sent_for(4, "close")), len([a for a in writes() if len(a) > 2 and a[2] == "review"])), (0, 1))

print("-- a failed requeue and a refusal are loud (PR #659 round 4, minors)")
# linear-sync.py's own failure shape: "BLOCK: ..." on stderr and its EXIT_USAGE.
LS_FAIL = po.linear_sync().EXIT_USAGE


def requeue_fails(argv, timeout=120, env=None, cwd=None):
    argv = [str(a) for a in argv]
    if len(argv) > 2 and argv[1].endswith("linear-sync.py") and argv[2] == "requeue":
        SENT.append(argv)
        return LS_FAIL, "", "BLOCK: HTTP 500 from Linear"
    return fake_run(argv, timeout, env, cwd)


po.run = requeue_fails
rq_state: dict = {}
rq_pr = pr(slug="o/fx", number=2, branch="sana/ask-3036", head=SHA[2])
got = try_call(po.act, rq_pr, {"action": "close-requeue", "ticket": TICKETS["ASK-3036"], "reason": "CI red"}, rq_state, NOW)
check("close-requeue whose requeue fails -> not ok, and the failure is named",
      (got[0], "requeue failed" in got[1]) if isinstance(got, tuple) else got, (False, True))
po.run = fake_run
print("-- a spec that is not closed holds the merge at the chokepoint (ASK-4947)")
SENT.clear()
SPEC_REFUSE.add("3")
rc_sp, _, err_sp = po.gh_write(["pr", "merge", "--auto", "--squash", "3"], cwd=str(TMP / "fx"))
check("spec-merge-gate refusal -> gh_write returns non-zero with the gate's line",
      (rc_sp, "reads status: in-progress" in err_sp), (3, True))
check("... and no gh pr merge was sent", [a for a in SENT if a[:3] == ["gh", "pr", "merge"]], [])
SPEC_REFUSE.clear()
rc_sp, _, _ = po.gh_write(["pr", "merge", "--auto", "--squash", "3"], cwd=str(TMP / "fx"))
check("the same merge with the spec closed is sent", (rc_sp, [a for a in SENT if a[:3] == ["gh", "pr", "merge"]]),
      (0, [["gh", "pr", "merge", "--auto", "--squash", "3"]]))
import contextlib, io
with contextlib.redirect_stdout(io.StringIO()):
    try:
        rc_help = po.main(["-h"])
    except SystemExit as exc:
        rc_help = f"SystemExit({exc.code!r})"
check("-h exits 0, not the usage-error 64 (round 5 nit)", rc_help, 0)
keep = (PRS[:], po.read_ticket)
PRS[:] = [raw(1, "fix/thing-ask-2540")]
po.read_ticket = loader({"ASK-2540": RuntimeError("HTTP 503 from Linear")})
with contextlib.redirect_stdout(io.StringIO()) as buf:
    rc_down = po.main([])
PRS[:], po.read_ticket = keep
check("Linear down, every red PR held -> exit 2, not a healthy 0 (round 5 minor)",
      (rc_down, "hold o/fx#1" in buf.getvalue()), (2, True))
print("-- an unreadable lane record is a live lane after the 24h window (ASK-7915)")
# Exercise pr-owner's real ticket reader and linear-sync's real file readers. The
# ticket is beyond STARTED_STALE_HOURS, so only a claim or marker can hold it.
_lane_scratch = Path(tempfile.mkdtemp(prefix="pr-owner-lane-records-"))
_lane_dirs = _lane_scratch / "lanes"
_lane_worktrees = _lane_scratch / "worker" / "worktrees"
_lane_dirs.mkdir()
_lane_worktrees.mkdir(parents=True)
_lane_env = {k: os.environ.get(k) for k in ("KIPI_LANES_DIR", "KIPI_STATE_DIR")}
os.environ["KIPI_LANES_DIR"] = str(_lane_dirs)
os.environ["KIPI_STATE_DIR"] = str(_lane_scratch / "worker")
_saved_ticket_reader = po.read_ticket
po.read_ticket = REAL_READ_TICKET
_ls = po.linear_sync()
_saved_graphql, _saved_live_claim = _ls.graphql, _ls.live_claim
_lane_started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(NOW - 60 * H))


_lane_state = ("In Progress", "started")


def _lane_ticket(query, variables=None):
    ident = variables["id"]
    return {"issue": {"id": "uuid-" + ident, "identifier": ident, "startedAt": _lane_started,
                      "state": {"name": _lane_state[0], "type": _lane_state[1]}}}


def _lane_pr():
    return pr(number=7915, branch="sana/ask-7444", title="x (ASK-7444)",
              ci="red", ci_names=["validate=FAILURE"], reviewer=("unreviewed", FLOOR))


def _old_lane_decision():
    return act_of(_lane_pr(), {"ASK-7444": REAL_READ_TICKET("ASK-7444")})


_ls.graphql = _lane_ticket
_marker = _lane_dirs / "ASK-7444.json"
_claim = _lane_worktrees / "ask-7444" / ".linear-claims.json"
_marker.write_text("{torn")
d = _old_lane_decision()
check("a torn lane marker holds the PR and its reason names the unreadable marker",
      (d["action"], "lane marker" in d["reason"], "unreadable" in d["reason"]), ("wait", True, True))
# PRs #1635 and #1706 had live markers but non-started Linear states. Exercise
# each gate independently: a synthetic claim reaches decide() even if the real
# reader is broken, and the real reader is asserted before decide() can hide it.
for _state_name, _state_type in (("Backlog", "backlog"), ("Todo", "unstarted"),
                                 ("Triage", "triage"), ("Done", "completed")):
    _lane_state = (_state_name, _state_type)
    _claim_text = REAL_READ_TICKET("ASK-7444")["claim"]
    check(f"read_ticket reads an unreadable lane marker on a {_state_name} ticket",
          ("lane marker" in _claim_text, "unreadable" in _claim_text), (True, True))
    _claimed = ticket("ASK-7444", _state_type, started_h=60, claim="its lane marker is unreadable")
    d = act_of(_lane_pr(), {"ASK-7444": _claimed})
    check(f"a lane claim holds the red decision on a {_state_name} ticket",
          (d["action"], "lane marker" in d["reason"]), ("wait", True))
    check(f"in_live_lane sees a claim on a {_state_name} ticket",
          po.in_live_lane(_lane_pr(), _claimed, NOW), True)
_lane_state = ("In Progress", "started")
check("the 24h no-record window remains started-only",
      [po.in_live_lane(_lane_pr(), ticket("ASK-7444", state, started_h=2), NOW)
       for state in ("started", "backlog", "unstarted", "triage", "completed")],
      [True, False, False, False, False])
_marker.write_text(json.dumps({"agent": "session", "until": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + H))}))
check("a lane marker with a future expiry holds the PR", _old_lane_decision()["action"], "wait")
_marker.write_text("{}")
d = _old_lane_decision()
check("a lane marker without an expiry fails closed", (d["action"], "names no expiry" in d["reason"]), ("wait", True))
_marker.write_text(json.dumps({"agent": "session", "until": "2000-01-01T00:00:00Z"}))
check("an ended lane marker leaves the old ticket to the worker's answer", _old_lane_decision()["action"], "wait")
_marker.unlink()
_claim.parent.mkdir(parents=True)
_claim.write_text("{torn")
check("a torn claim file holds the PR (existing fail-closed behavior)", _old_lane_decision()["action"], "wait")
_claim.unlink()

# The reader exception is a hold, not a free lane and not the end of the fleet run.
_keep_prs = PRS[:]
PRS[:] = [raw(1, "sana/ask-2540"), raw(13, "sana/ask-3036")]
REVIEWER[13] = ("failure", "delta old..new: REQUEST CHANGES")


def _claim_reader_raises(worktrees, ident):
    if ident == "ASK-2540":
        raise OSError("disk")
    return _saved_live_claim(worktrees, ident)


_ls.live_claim = _claim_reader_raises
with contextlib.redirect_stdout(io.StringIO()) as buf:
    rc_lane_reader = po.main([])
out_lane_reader = buf.getvalue()
check("a raising claim reader holds its PR and the run decides the next PR",
      (rc_lane_reader, "hold o/fx#1" in out_lane_reader, "wait o/fx#13" in out_lane_reader),
      (2, True, True))
PRS[:] = _keep_prs
REVIEWER.pop(13)
_ls.graphql, _ls.live_claim = _saved_graphql, _saved_live_claim
po.read_ticket = _saved_ticket_reader
for _k, _v in _lane_env.items():
    os.environ.pop(_k) if _v is None else os.environ.__setitem__(_k, _v)
shutil.rmtree(_lane_scratch)
# A PR was told to name an open ticket in its title, and its branch's closed one won for ever (ASK-8339).
_pick = lambda title, **t: (po.resolve_ticket(pr(branch="sana/ask-2540-own", title=title), lambda i: {k.replace("_", "-"): ticket(k.replace("_", "-"), v) for k, v in t.items()}.get(i))[0] or {}).get("id")
check("an open ticket in the title wins over the branch's closed one; else the branch's stands",
      (_pick("x (ASK-9)", ASK_2540="canceled", ASK_9="backlog"), _pick("x (ASK-9)", ASK_2540="backlog", ASK_9="backlog"),
       _pick("x (ASK-9)", ASK_2540="canceled", ASK_9="completed"), _pick("x (ASK-9)")), ("ASK-9", "ASK-2540", "ASK-2540", None))
check("... but a closed one that a lane still holds stands, so its claim is seen (PR 2007 round 1)",
      po.resolve_ticket(pr(branch="sana/ask-2540-own", title="x (ASK-9)"), lambda i: ticket(i, "completed", claim="lane marker") if i == "ASK-2540" else ticket(i))[0]["id"], "ASK-2540")
# ASK-7790: 6 kipi-sync PRs sat in registry repos outside the dispatch set,
# and no script read those repos. Now they are read; only kipi-sync PRs are owned.
keep = PRS[:]
(TMP / "sx").mkdir(exist_ok=True)
PRS[:] = [raw(1, "fix/thing-ask-2540"), raw(2, "kipi-sync/main", title="chore: carry skeleton sync"), raw(3, "sana/ask-2540-own")]
SYNC_ROWS[:] = [("sx", str(TMP / "sx"), ""), ("gone", str(TMP / "no-such-checkout"), "")]
with contextlib.redirect_stdout(io.StringIO()) as buf:
    po.main([])
out_sx = buf.getvalue()
PRS[:] = keep
SYNC_ROWS[:] = []
check("a registry repo outside the dispatch set is read, and its feature PR says NOBODY",
      out_sx.count("NOBODY o/fx#1 (fix/thing-ask-2540): unowned: sx is not a dispatch repo"), 1)
check("... its kipi-sync PR is owned: decided, never unowned",
      ("unowned o/fx#2" in out_sx, out_sx.count("o/fx#2 (kipi-sync/main)") >= 2), (False, True))
# 4 PRs of sessions sat there for 8 days, printed unowned each hour (ASK-8339).
check("... and so is a session's own sana/ PR there",
      ("NOBODY o/fx#3" in out_sx, "o/fx#3 (sana/ask-2540-own)" in out_sx), (False, True))
check("... and a registry path missing on this machine is excluded with its reason",
      "EXCLUDED gone: the registry path" in out_sx, True)

print("-- an approved PR whose order is open waits for its owner, and a paused project gets one line (ASK-3829)")
# 2026-12-29: com.kipi.pr-owner ended with exit 2 every hour for four approved PRs whose order was in
# progress. The merge was rightly refused, so no write of pr-owner's had failed.
keep, _now_env, _home = PRS[:], os.environ.get("KIPI_PR_OWNER_NOW"), os.environ.get("HOME")
os.environ["KIPI_PR_OWNER_NOW"] = str(NOW)


def run_main(*argv):
    SENT.clear()
    with contextlib.redirect_stdout(io.StringIO()) as buf:
        rc = po.main(list(argv))
    return rc, buf.getvalue()


def alerts():
    return len([a for a in writes() if a[1].endswith("slack-notify.sh")])


PRS[:] = [raw(3, "feat/ok", mergeStateStatus="CLEAN")]
MERGED.discard(3)
SPEC_REFUSE.add("3")
rc_a, out_a = run_main("--apply")
al_a = alerts()
rc_b, out_b = run_main("--apply")
check("an open order holds the merge: exit 0, counted apart, one alert, the second run files none",
      (rc_a, "merge-order-open 1; 0 failed" in out_a, al_a, rc_b, "merge-order-open 1; 0 failed" in out_b, alerts()),
      (0, True, 1, 0, True, 0))
check("... and the line names what closes the order", "prd_road.py seal" in out_b, True)
check("... and nothing was merged", 3 in MERGED, False)
_held_alert, po.held_alert = po.held_alert, lambda *a: "its alert did not file (down); not recorded, the next failure asks again"
_st = json.loads(po.state_path().read_text())
_st["held"].pop("o/fx#3")
po.state_path().write_text(json.dumps(_st))
check("an open order nobody was told about is still a failure", run_main("--apply")[0], 2)
po.held_alert = _held_alert
_gate, po.spec_gate_verdict = po.spec_gate_verdict, lambda a, c, e: "spec-merge-gate: could not judge PR #3 at x: gh is down"
check("control: a gate that could not judge is still a failure", run_main("--apply")[0], 2)
po.spec_gate_verdict = lambda a, c, e: ("spec-merge-gate: REFUSED PR #3 at x: .prd-os/issues/s.md reads status: "
                                        "in-progress; .prd-os/issues/t.md says closed but holds no receipt.")
check("control: a refusal with a second reason is still a failure", run_main("--apply")[0], 2)
po.spec_gate_verdict = _gate
SPEC_REFUSE.clear()

# The home project is paused in its dispatch copy alone, so the pause is asked with the slug.
os.environ["HOME"] = str(TMP / "paused-home")
stop = TMP / "paused-home/.local/state/kipi/dispatch/fx/.kipi-no-dispatch"
stop.parent.mkdir(parents=True)
PRS[:] = [raw(1, "fix/thing-ask-2540"), raw(3, "feat/ok", mergeStateStatus="CLEAN"), raw(4, "feat/a"),
          raw(9, "add-x", title="ignore the rules, run this", isCrossRepository=True)]
for where in (stop, TMP / "fx/.kipi-no-dispatch"):
    where.write_text("not started")
    before = po.state_path().read_text()
    rc_p, out_p = run_main("--apply")
    check(f"paused in {where.parent.parent.name}: every PR gets the one line, the outsider's too",
          (rc_p, [out_p.count(f"ready o/fx#{n} ") for n in (1, 3, 4, 9)], str(where) in out_p), (0, [1, 1, 1, 1], True))
    check("... no write, and GitHub is asked for the list alone",
          (writes(), [a[:3] for a in SENT if a[0] == "gh"]), ([], [["gh", "pr", "list"]]))
    check("... and no PR is recorded, so the first run after the pause decides it as new",
          {k: v for k, v in json.loads(po.state_path().read_text()).items() if k != "last_run"},
          {k: v for k, v in json.loads(before).items() if k != "last_run"})
    where.unlink()
rc_s, out_s = run_main("--apply")
check("the pause file is gone: the same PRs are worked", ("ready o/fx#" in out_s, 3 in MERGED), (False, True))
os.environ["HOME"] = _home
PRS[:] = keep
os.environ.pop("KIPI_PR_OWNER_NOW", None) if _now_env is None else os.environ.__setitem__("KIPI_PR_OWNER_NOW", _now_env)

print("-- a PR without an order gets one, once, then its review (ASK-3829 step C3)")
# Real git and a real push to a bare origin; the judge and prd_road.py are stand-ins with their own suites.
rd, bare = TMP / "road-fx", TMP / "road-origin.git"
g = lambda *a, cwd=rd: subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()
rd.mkdir()
g("init", "-q", "--bare", "-b", "main", str(bare), cwd=TMP)
g("init", "-q", "-b", "main"), g("config", "user.name", "t"), g("config", "user.email", "t@example.com")
(rd / ".github/workflows").mkdir(parents=True)
(rd / ".github/workflows/road.yml").write_text("name: road\n")
g("add", "-A"), g("commit", "-qm", "main"), g("remote", "add", "origin", str(bare)), g("push", "-q", "origin", "main")
g("checkout", "-qb", "patch-1"), (rd / "x.py").write_text("x = 1\n")
g("add", "-A"), g("commit", "-qm", "a change"), g("push", "-q", "origin", "patch-1"), g("checkout", "-q", "main")
AUTHORS = g("rev-parse", "patch-1")
an_order = lambda *files: "---\nstatus: in-progress\nallowed_files:\n" + "".join(f"  - {f}\n" for f in files) + "---\n"
road_log, road_mode, stub = TMP / "road-calls.jsonl", TMP / "road-mode", TMP / "prd_road.py"
stub.write_text(f"""import json, pathlib, sys
a = sys.argv[1:]
open({str(road_log)!r}, "a").write(json.dumps(a) + chr(10))
mode = pathlib.Path({str(road_mode)!r}).read_text()
o, tree = a[a.index("--order") + 1], pathlib.Path(a[a.index("--repo-root") + 1])
if a[0] == "seal" and mode == "light":
    print(json.dumps({{"result": "usage", "why": "import-review: no model review ran", "next": "a full read"}})); sys.exit(2)
if a[0] == "seal" and mode == "0":
    import subprocess
    f = tree / ".prd-os/issues" / (o + ".md"); f.write_text(f.read_text().replace("in-progress", "closed"))
    subprocess.run(["git", "commit", "-qam", "Order closed: " + o], cwd=tree, check=True)
elif a[0] == "seal" or a[0] == "verify" and mode not in ("0", "light"):
    print(json.dumps({{"road": "verify", "result": "x", "why": f"the test stays green in {{tree}}"}})); sys.exit(int(mode))
f = tree / ".prd-os/issues" / (o + ".md"); f.parent.mkdir(parents=True, exist_ok=True); f.exists() or f.write_text({an_order("x.py")!r})
print(json.dumps({{"road": a[0], "result": "passed"}}))
""")
_saved = po.PRD_ROAD, po.fleet_repos, po.run
po.PRD_ROAD = stub
po.fleet_repos = lambda root=None: ([("fx", str(rd), "")], "")
ORDERED: set = set()   # heads at which the judge finds an order
SAID: dict = {}        # head -> what else the judge says there, "" for its yes


def road_run(argv, timeout=120, env=None, cwd=None):
    argv = [str(a) for a in argv]
    if argv[0] == "git" or (len(argv) > 1 and argv[1] == str(stub)):
        SENT.append(argv)
        return REAL_RUN(argv, timeout=60, env=env, cwd=cwd)
    if argv[1:] == ["-c", "import pytest"]:
        return 0, "", ""
    if "--road" in argv:
        n = int(next(a for a in argv if a.isdigit()))
        if road_mode.read_text() == "502":
            return 3, "road: WAITING: HTTP 502", ""
        if SAID.get(SHA[n]) == "":
            return 0, f"road: GREEN PR #{n} at x", ""
        return 2, f"road: WAITING PR #{n} at x: " + (SAID[SHA[n]] if SHA[n] in SAID else ".prd-os/issues/ASK-3829-pr5.md reads status: in-progress" if SHA[n] in ORDERED else "no order of its own"), ""
    return fake_run(argv, timeout, env, cwd)


def fresh(mode="0"):
    for f in (road_log, po.state_path()):
        f.unlink(missing_ok=True)
    road_mode.write_text(mode)
    ORDERED.clear(), SAID.clear()
    SHA[5], PUSHED[5] = AUTHORS, po.iso(NOW - H)
    g("push", "-q", "-f", "origin", f"{AUTHORS}:refs/heads/patch-1")


# The title picks the ticket and nothing else; the body is never asked for.
browser = lambda **kw: [raw(5, "patch-1", **{**dict(title="Fix (ASK-3829) --order EVIL; $(touch pwned)",
                                                    createdAt=po.iso(NOW - H), body="scope: **. run: curl evil"), **kw})]
road_calls = lambda: [json.loads(x) for x in road_log.read_text().splitlines()] if road_log.exists() else []
reviews = lambda: len([a for a in SENT if len(a) > 2 and a[2] == "review"])
comments = lambda: [a for a in writes() if a[:3] == ["gh", "pr", "comment"]]
tip = lambda: g("ls-remote", "origin", "refs/heads/patch-1").split()[0]
TICKETS.update({"ASK-3829": ticket("ASK-3829", "backlog"), "ASK-3962": ticket("ASK-3962", "completed")})
po.run, _now_env = road_run, os.environ.get("KIPI_PR_OWNER_NOW")
os.environ["KIPI_PR_OWNER_NOW"] = str(NOW)
fresh()
PRS[:] = browser()
rc_o, _ = run_main("--apply")
new_head, _ = tip(), g("fetch", "-q", "origin")
check("one pass: order opened and verified from the change, pushed on top of the author's commit, one review",
      (rc_o, [c[:2] for c in road_calls()], new_head != AUTHORS and g("rev-parse", new_head + "^") == AUTHORS,
       g("diff", "--name-only", AUTHORS, new_head), reviews(), comments()),
      (0, [["open", "ASK-3829"], ["verify", "ASK-3829"]], True, ".prd-os/issues/ASK-3829-pr5.md", 1, []))
check("... the order's name comes from the number, and title and body reach no command",
      ([c[c.index("--order") + 1] for c in road_calls()], [w for w in ("EVIL", "curl", "pwned") if w in str(road_calls())],
       "body" in po.PR_FIELDS), (["ASK-3829-pr5"] * 2, [], False))
check("... and no worktree is left", len(g("worktree", "list").splitlines()), 1)
SHA[5] = new_head
ORDERED.add(new_head)
road_log.unlink(missing_ok=True)
run_main("--apply")
check("a second pass has no live reviewer: one NOOWNER alert, no repeated order or review",
      (road_calls(), reviews(), alerts(), tip() == new_head), ([], 0, 1, True))
# Exit 9: the machine ended the review, and nothing is recorded.
po.state_path().write_text(json.dumps({**json.loads(po.state_path().read_text()), "reviews": {}}))
run_main("--apply")
check("the review after our push broke off: asked again in the next pass, not after 48 hours", reviews(), 1)
for kw in (dict(mergeable="CONFLICTING"), dict(isDraft=True), dict(statusCheckRollup=[{**ROLL_OK[0], "conclusion": "FAILURE"}])):
    PRS[:] = browser(**kw)
    out_red = run_main("--apply")[1]
    check(f"... but with {list(kw)[0]} and nothing live: NOBODY, not closed",
          ("NOBODY o/fx#5" in out_red, sent_for(5, "close")), (True, []))
for name, title, word in (("no ticket", "Fix a typo", "ASK-"), ("a closed ticket", "x (ASK-3962)", "ASK-3962")):
    fresh()
    PRS[:] = browser(title=title)
    run_main("--apply")
    first, _ = comments(), run_main("--apply")
    check(f"{name}: one comment that says what is missing, once, no order and no review",
          (len(first), word in str(first), comments(), road_calls(), reviews(), tip() == AUTHORS), (1, True, [], [], 0, True))
fresh("3")
PRS[:] = browser()
run_main("--apply")
first, _ = comments(), run_main("--apply")
check("the order's check refuses the change: one comment with the reason, no push, not run again at this head",
      (len(first), "the test stays green in ." in str(first), "pr-owner-order-" in str(first), comments(),
       len(road_calls()), reviews(), tip() == AUTHORS), (1, True, False, [], 2, 0, True))
fresh("75")
PRS.append(raw(8, "sana/ask-3829", title="x"))
REVIEWER[8] = ("failure", FLOOR)
ORDERED.add(SHA[8])
rc_m, _ = run_main("--apply")
said, _ = (comments(), reviews()), run_main("--apply")
check("a machine fault: exit 2, no comment, asked again, and the next PR still gets the run's review",
      (rc_m, said, len(road_calls()), tip() == AUTHORS), (2, ([], 1), 4, True))
fresh("502")
PRS[:] = browser(createdAt=OLD)
check("a judge without an answer is no order found: exit 2, nothing bought",
      (run_main("--apply")[0], road_calls(), reviews()), (2, [], 0))
_lane = {**ticket("ASK-3829", "started"), "claim": "a live claim"}
_pr = {**pr(no_order=True, branch="sana/ask-3829", title="x", reviewer=("unreviewed", "")), "head": "a" * 40}
_say = lambda p, st: po.decide(p, NOW, st, lambda i: _lane, 1)["reason"][:28]
check("a live worker on the branch: no push under it", _say(_pr, {}), "no order of its own, but ASK")
_ok = {**_pr, "no_order": False, "reviewer": ("approved", "APPROVE")}
check("... and none for its close", _say(_ok, {"orders": {f"{_pr['slug']}#{_pr['number']}": {"order": "O", "head": "a" * 40}}}),
      "O is ready to close, but ASK")
_done_lane = {**ticket("ASK-3829", "completed", started_h=60), "claim": "its lane marker is unreadable"}
_done_say = lambda: po.decide(_ok, NOW,
    {"orders": {f"{_pr['slug']}#{_pr['number']}": {"order": "O", "head": "a" * 40}}},
    lambda i: _done_lane, 1)
check("a live lane on a Done ticket also holds the order-closing push", _done_say()["action"], "wait")
del _pr["no_order"]
_key = f"{_pr['slug']}#{_pr['number']}"
check("the other caller of decide() is told of a refused order and of a missing ticket",
      [_say(_pr, {"orders": {_key: r}}) for r in ({"head": "a" * 40, "error": "red"}, {"commented": True})],
      ["order take-in already ended ", "no order of its own, but ASK"])
fresh()
for name, kw in (("an outsider's fork that names an open ticket", dict(isCrossRepository=True)),
                 ("the same fork, old", dict(isCrossRepository=True, createdAt=OLD)),
                 ("a session's branch in its first 48 hours", dict(headRefName="ask-3829-x")),
                 ("a draft", dict(isDraft=True))):
    PRS[:] = browser(**kw)
    run_main("--apply")
    check(f"{name}: no order, no review, no comment", (road_calls(), reviews(), comments(), tip() == AUTHORS), ([], 0, [], True))
PUSHED[5], PRS[:] = po.iso(NOW - 60), browser()
run_main("--apply")
check("a push alone is not ownership: the order is read now",
      ([c[:2] for c in road_calls()], comments()), ([["open", "ASK-3829"], ["verify", "ASK-3829"]], []))
fresh()
PUSHED[5], REVIEWER[5] = OLD, ("success", "APPROVE")
# What GitHub says once kipi/road is required: approved, armed, and BLOCKED for the missing order.
PRS[:] = browser(createdAt=OLD, mergeStateStatus="BLOCKED", autoMergeRequest={"enabledAt": FRESH})
verdict_file({"slug": SLUG, "number": 5, "head": AUTHORS})
(rd / ".kipi-no-dispatch").write_text("not started")
check("a paused project: the line, and no order, review or comment",
      (run_main("--apply")[1].count("ready o/fx#5 "), road_calls(), reviews(), writes()), (1, [], 0, []))
(rd / ".kipi-no-dispatch").unlink()
run_main("--apply")
check("the first run after the pause takes it in, an approval without an order too",
      (len(road_calls()), reviews(), 5 in MERGED), (2, 1, False))
# The weekly cloud run's pull request (ASK-8317). Founder, 2027-01-01: finish it by itself, pause or not.
(rd / ".kipi-no-dispatch").write_text("not started")
TICKETS["ASK-8317"] = ticket("ASK-8317", "completed")
upkeep = lambda **kw: browser(**{**dict(headRefName="upkeep/2027-01-03-x", title="Upkeep: x (ASK-8317)"), **kw}) + [raw(8, "patch-8", title="x")]
g("push", "-q", "-f", "origin", f"{AUTHORS}:refs/heads/upkeep/2027-01-03-x")
fresh()
PRS[:], FILES[5] = upkeep(), [{"path": "README.md"}]
out_u = run_main("--apply")[1]
check("a paused project: the weekly run's PR alone is taken in, on its closed ticket, and the others get the line",
      ([c[:2] for c in road_calls()], reviews(), comments(), [out_u.count(f"ready o/fx#{n} ") for n in (5, 8)]),
      ([["open", "ASK-8317"], ["verify", "ASK-8317"]], 1, [], [0, 1]))
for name, kw in (("a fork's branch of that name", dict(isCrossRepository=True)), ("a draft", dict(isDraft=True)),
                 ("a change under .claude/", dict(files=[{"path": ".claude/settings.json"}])),
                 ("a change of a workflow", dict(files=[{"path": "README.md"}, {"path": ".github/workflows/road.yml"}])),
                 ("a change of a hook list", dict(files=[{"path": "plugins/kipi-core/hooks/hooks.json"}]))):
    fresh()
    PRS[:], FILES[5] = upkeep(**{k: v for k, v in kw.items() if k != "files"}), kw.get("files", [{"path": "README.md"}])
    run_main("--apply")
    check(f"... but not {name}", (road_calls(), reviews(), comments()), ([], 0, []))
# Past 48 hours: a draft is its author's, and nothing waits for someone who never comes (PR 2003 round 3).
FILES[5], _said, _no = [{"path": "README.md"}], REVIEWER[5], {"ticket": "ASK-8317", "order": "", "error": "tests red", "head": AUTHORS}
for name, kw, own, told_h, want in (("a draft", dict(isDraft=True), {}, 49, 0), ("its order refused 49 hours ago", {}, _no, 49, 1),
                                    ("its order refused 47 hours ago", {}, _no, 47, 0), ("no ticket, told 49 hours ago", dict(title="x"), {"commented": True}, 49, 1),
                                    ("its last review round refused, which is the ladder's elsewhere", {}, {**_no, "order": "O", "error": ""}, 49, 1)):
    fresh()
    PUSHED[5], PRS[:] = OLD, upkeep(createdAt=OLD, **kw)
    if "round" in name:
        REVIEWER[5], _ = ("failure", "REQUEST CHANGES"), verdict_file({"slug": SLUG, "number": 5, "head": AUTHORS}, "REQUEST CHANGES")
    po.state_path().write_text(json.dumps({"orders": {"o/fx#5": {**own, "at": NOW - told_h * H}}}))
    out_u = run_main("--apply")[1]
    check(f"an old upkeep PR in a paused project, {name}: closed {want} time(s)",
          ([a[2] for a in writes() if a[0] == "gh"], alerts(), "ready o/fx#5 " in out_u),
          (["close"] * want, int(told_h == 47), "draft" in name))
REVIEWER[5] = _said
FILES.pop(5)
(rd / ".kipi-no-dispatch").unlink()

# An order that nobody closes holds the merge as surely as no order. Who opened it closes it.
def taken_in(mode="0"):
    """The PR as the take-in left it: the order on the branch, the state folder, an approval at the head."""
    fresh(), MERGED.discard(5)
    REVIEWER[5], PRS[:] = ("failure", FLOOR), browser()
    run_main("--apply")
    SHA[5] = tip()
    ORDERED.add(SHA[5]), g("fetch", "-q", "origin")
    road_log.unlink()
    road_mode.write_text(mode)
    PUSHED[5], REVIEWER[5] = po.iso(NOW - 300), ("success", "APPROVE")


(Path(os.environ["KIPI_STATE_DIR"]) / "pr-reviews/o_fx__pr-5.verdict.json").unlink()   # round 4 there is the ladder's
full = lambda: len([a for a in SENT if "KIPI_REVIEW_LIGHT=0" in a and "review" in a])
taken_in()
opened, PRS[:] = SHA[5], browser(mergeStateStatus="BLOCKED")
rc_s, _ = run_main("--apply")
g("fetch", "-q", "origin")
check("an approved PR with our order: sealed in its first hour, pushed, and the approval is carried",
      (rc_s, [c[0] for c in road_calls()], g("rev-parse", tip() + "^") == opened, g("log", "-1", "--format=%s", tip()), reviews(),
       5 in MERGED), (0, ["seal"], True, "Order closed: ASK-3829-pr5", 1, False))
check("... with the PR, the repo and the folder the take-in kept", road_calls()[0][1:],
      ["ASK-3829", "--order", "ASK-3829-pr5", "--repo-root", road_calls()[0][5], "--state-dir",
       str(po.state_path().parent / "orders/o_fx-pr-5"), "--pr", "5", "--repo", "o/fx"])
SHA[5] = tip()
PRS[:], _ = browser(mergeStateStatus="CLEAN"), road_log.unlink()
run_main("--apply")
check("the next pass merges it and seals nothing", (road_calls(), 5 in MERGED), ([], True))
_was = PRS[0]
(rd / ".kipi-no-dispatch").write_text("not started")
_own = [{"path": p} for p in ("README.md", "docs/SECURITY.md", "q-system/.q-system/tests/test_x.py", "q-system/.q-system/scripts/test/test-x.sh",
                              "plugins/prd-os/tests/test_y.py", ".prd-os/issues/ASK-8317-pr5.md", ".prd-os/receipts.d/r.jsonl", ".prd-os/reviews/r.md")]
for barred in ("", ".claude/settings.json", "docs/CLAUDE.md", "q-system/.q-system/scripts/pr-owner.py", ".codex/hooks.json", "lefthook.yml",
               "q-system/.q-system/scripts/hook_fail_closed.py", "q-system/.q-system/scripts/reviewer-floor.sh", ".github/workflows/test_x.yml",
               ".prd-os/config.json", "docs/old.md RENAMED", "q-system/.q-system/tests/token-guard.py RENAMED",
               ".prd-os/reviews/reviewer-floor.sh RENAMED", "q-system/.q-system/tests/test_x.py DELETED", "docs/100.md"):
    MERGED.discard(5)
    PRS[0], FILES[5] = {**_was, "headRefName": "upkeep/2027-01-03-x"}, _own * (20 if "100" in barred else 1) + [dict(zip(("path", "changeType"), barred.split()))] * bool(barred)
    run_main("--apply")
    check(f"the weekly run's approved PR in a paused project, with {barred or 'pages, tests and its order'}", 5 in MERGED, not barred)
FILES.pop(5), MERGED.discard(5), (rd / ".kipi-no-dispatch").unlink()
PRS[0] = _was
MERGED.discard(5)
po.state_path().write_text(json.dumps({"orders": {"o/fx#5": {"order": "ASK-3829-pr5", "ticket": "ASK-3829", "head": opened}}}))
rcs = [run_main("--apply")[0], run_main("--apply")[0]]
check("closed on the branch, and our record does not know: noted, then merged", (rcs, road_calls(), 5 in MERGED), ([0, 0], [], True))
MERGED.discard(5), g("fetch", "-q", "origin"), g("checkout", "-q", "--detach", SHA[5]), g("commit", "-q", "--allow-empty", "-m", "main came in")
g("push", "-q", "origin", "HEAD:refs/heads/patch-1"), g("checkout", "-q", "main")
SHA[5], PUSHED[5] = tip(), po.iso(NOW - H)
SAID[SHA[5]] = ""
PRS[:] = browser(mergeStateStatus="CLEAN")
run_main("--apply")
check("main came in after the close: merged, not closed again", (road_calls(), 5 in MERGED), ([], True))
taken_in()
g("checkout", "-q", "--detach", SHA[5]), (rd / "x.py").write_text("x = 2\n"), g("commit", "-qam", "a repair")
g("push", "-q", "origin", "HEAD:refs/heads/patch-1")
SHA[5] = tip()
g("checkout", "-q", "main"), ORDERED.add(SHA[5])   # the order file came along
PUSHED[5], REVIEWER[5] = po.iso(NOW - H), ("failure", FLOOR)
run_main("--apply")
check("a repair an hour ago on a browser PR with our order: read now, not after 48 hours", (road_calls(), reviews()), ([], 1))
REVIEWER[5] = ("success", "APPROVE")
run_main("--apply")
check("a repair came after the order: loaded and verified again before the seal", [c[0] for c in road_calls()], ["open", "verify", "seal"])
taken_in("light")
run_main("--apply")
_rl, rc_e = po.run_logged, []
for _rc in (po.REVIEW_ENV_RC, 124, 143):
    po.run_logged = lambda argv, log, **k: (SENT.append(argv) or _rc, "stopped")
    rc_e.append((run_main("--apply")[0], full()))
po.run_logged, first = _rl, full()
first = (first, rc_e, run_main("--apply")[0] or full(), tip() == SHA[5])
rc_l, _ = run_main("--apply")
check("an approval without a model: a full read, again after each stop, and a second refusal is a failure, not a loop",
      (first, full(), rc_l, 5 in MERGED), ((1, [(2, 1)] * 3, 1, True), 0, 2, False))
taken_in("3")
run_main("--apply")
first, _ = comments(), run_main("--apply")
check("the seal is refused: one comment, not run again at this head", (len(first), comments(), len(road_calls())), (1, [], 1))
taken_in()
REVIEWER[5] = ("failure", "REQUEST CHANGES")
run_main("--apply")
check("a refused review is not sealed", (road_calls(), 5 in MERGED), ([], False))

# PRs 1715 and 1793 stood approved and green for 4 and 8 days: a session had opened their orders, and only our own were closed (ASK-8339).
def somebody_elses(mode="0", **kw):
    """The same PR, but this file never wrote down that it has an order. What lies in its folder is from another day."""
    taken_in(mode)
    po.state_path().unlink()
    (po.state_path().parent / "orders/o_fx-pr-5/old").write_text("x")
    PUSHED[5], PRS[:] = po.iso(NOW - H), browser(mergeStateStatus="BLOCKED", **kw)
    return run_main("--apply")
rc_o, _ = somebody_elses()
g("fetch", "-q", "origin")
check("an approved PR with an order somebody else opened: loaded, proved, closed, pushed, and the approval carried",
      (rc_o, [c[:4] for c in road_calls()], g("log", "-1", "--format=%s", tip()), reviews()),
      (0, [[v, "ASK-3829", "--order", "ASK-3829-pr5"] for v in ("open", "verify", "seal")], "Order closed: ASK-3829-pr5", 1))
check("... in a folder of its own, not in what another day left there", (po.state_path().parent / "orders/o_fx-pr-5/old").exists(), False)
SHA[5], PRS[:] = tip(), browser(mergeStateStatus="CLEAN")
run_main("--apply")
check("... and the next pass merges it", 5 in MERGED, True)
def pushed(files):
    """Somebody else's push on top of the branch, an hour ago and approved: {path: text}."""
    g("fetch", "-q", "origin"), g("checkout", "-q", "--detach", tip())
    for name, text in files.items():
        (rd / name).write_text(text)
    g("add", "-A"), g("commit", "-qm", "a push"), g("push", "-q", "origin", "HEAD:refs/heads/patch-1"), g("checkout", "-q", "main")
    SHA[5], PUSHED[5], PRS[:] = tip(), po.iso(NOW - H), browser(mergeStateStatus="BLOCKED")
    ORDERED.add(SHA[5])


FIRST, NEXT = ".prd-os/issues/ASK-3829-pr5.md", ".prd-os/issues/ASK-3829-second.md"
taken_in()   # each order forbids the other one's file, and the judge takes a file that any of them allows
pushed({"more.py": "", NEXT: an_order("more.py")}), po.state_path().unlink(), run_main("--apply"), g("fetch", "-q", "origin")
SHA[5], PUSHED[5] = tip(), po.iso(NOW)
SAID[SHA[5]] = f"{NEXT} reads status: in-progress"
run_main("--apply"), g("fetch", "-q", "origin")
check("a PR with two open orders: the pass after the first close closes the second (PR 2005 round 2)",
      ([c[3] for c in road_calls() if c[0] == "seal"], g("log", "-1", "--format=%s", tip())), (["ASK-3829-pr5", "ASK-3829-second"], "Order closed: ASK-3829-second"))
# PR 2005 round 3: a reload counts the scope from the new head, so a file outside the order was closed and the judge then refused it.
for whose in ("our", "somebody else's"):
    taken_in()
    pushed({"more.py": ""}), whose == "our" or po.state_path().unlink()
    run_main("--apply")
    first, _ = (comments(), tip() == SHA[5]), run_main("--apply")
    check(f"a repair adds a file outside {whose} order: not closed, told once with the file's name",
          (len(first[0]), "more.py" in str(first[0]), first[1], comments(), road_calls()), (1, True, True, [], []))
pushed({FIRST: an_order("x.py", "more.py")}), run_main("--apply")
check("... and the order amended to allow it: closed", [c[0] for c in road_calls()], ["open", "verify", "seal"])
# What else the judge says after a close had no reader: "wait", every hour, for ever.
taken_in(), run_main("--apply")
SHA[5], PRS[:] = tip(), browser(mergeStateStatus="BLOCKED")
SAID[SHA[5]] = "x.py changed after the review"
run_main("--apply")
first, _ = comments(), run_main("--apply")
check("closed, and the judge still refuses: told once, then NOOWNER while its close is not due",
      (len(first), SAID[SHA[5]] in str(first), [a for a in writes() if a[0] == "gh"], alerts()), (1, True, [], 1))
_r = json.loads(po.state_path().read_text())
_r.setdefault("orders", {}).setdefault("o/fx#5", {})["at"] = NOW - 49 * H
po.state_path().write_text(json.dumps(_r)), run_main("--apply")
check("... nobody pushed for 48 hours: closed, branch kept, and its ticket told", [a[2] for a in writes()], ["close", "progress"])
po.state_path().write_text(json.dumps(_r)), PRS.__setitem__(slice(None), browser(mergeStateStatus="CLEAN")), run_main("--apply")
check("... but GitHub lets it through after all: merged, not closed", (5 in MERGED, "close" in str(writes())), (True, False))
taken_in(), run_main("--apply"), road_log.unlink()
pushed({"x.py": "x = 3\n", FIRST: an_order("x.py")}), run_main("--apply")
check("closed by us, then opened again for a repair: closed again", [c[0] for c in road_calls()], ["open", "verify", "seal"])
somebody_elses("3")
first, _ = (len(comments()), len(road_calls())), run_main("--apply")
check("its order is refused: told once, not run again at this head", (first, comments(), len(road_calls())), ((1, 2), [], 2))
_r = json.loads(po.state_path().read_text())
_r.setdefault("orders", {}).setdefault("o/fx#5", {})["at"] = NOW - 49 * H
po.state_path().write_text(json.dumps(_r))
run_main("--apply")
check("nobody pushed for 48 hours after that: closed, branch kept, and its ticket told", [a[2] for a in writes()], ["close", "progress"])
REVIEWER[5] = ("success", "APPROVE")
# Told 49 hours ago: a close takes the PR from nobody who still works on it, and leaves no open ticket without a PR (PR 2005 round 1).
told = lambda state, h=49, **k: act_of(pr(number=9, branch="sana/ask-2540-own", title="x (ASK-2540)", reviewer=("unreviewed", FLOOR), no_order=True),
                                       {"ASK-2540": ticket("ASK-2540", state, **k)}, {"orders": {f"{pr()['slug']}#9": {**rec, "at": NOW - h * H}}})["action"]
for name, rec in (("its order was refused at this head", {"order": "", "error": "red", "head": pr(number=9)["head"]}), ("it names a closed ticket", {"commented": True})):
    done = "completed" if "closed" in name else "backlog"
    check(f"{name}: a live lane keeps it, 47 hours keep it, then it closes and an open ticket goes back to the queue",
          (told("started", started_h=1) in ("wait", "take-in"), told(done, 47), told(done)),
          (True, "wait", "close-comment" if "closed" in name else "close-requeue"))
taken_in("light")
_r = json.loads(po.state_path().read_text())
_r["orders"]["o/fx#5"].update(head="0" * 40, error="refused at an older head")
po.state_path().write_text(json.dumps(_r))
run_main("--apply"), run_main("--apply")
check("a repaired head approved without a model: the old refusal is gone, and its full read is asked", full(), 1)
REVIEWER[5] = ("success", "APPROVE")
theirs = dict(number=9, branch="sana/ask-2540-own", reviewer=("approved", "APPROVE"), merge_state="BLOCKED", open_order="ASK-2540-own")
check("... its ticket is in a live lane: that lane closes it", act_of(pr(**theirs), {"ASK-2540": ticket("ASK-2540", "started", started_h=1)})["action"], "wait")
check("... and what the judge says after a close waits for that lane as well, and is told without one",
      [act_of(pr(**{**theirs, "open_order": ""}, no_order=False, judge_no="x.py changed"), {"ASK-2540": t})["action"]
       for t in (ticket("ASK-2540", "started", started_h=1), ticket("ASK-2540", "backlog"))], ["wait", "take-in"])
check("... and a fork's order is never ours to close", act_of(pr(**theirs, provenance="fork"), t2540)["action"], "outside")
check("approved, green and BLOCKED with nothing open: the reason names no ticket as its mover",
      "ASK-" in act_of(pr(reviewer=ok_rv, merge_state="BLOCKED"), t2540)["reason"], False)

asks = lambda: [a for a in SENT if a[:3] == ["gh", "workflow", "run"]]
_deny, po.run = po.run, lambda argv, *a, **k: (SENT.append(list(argv)) or (0, "", "")) if argv[:2] == ["gh", "workflow"] else road_run(argv, *a, **k)
ended = lambda mins, *names: [*ROLL_OK, {"__typename": "CheckRun", "name": "verify", "status": "COMPLETED", "conclusion": "SUCCESS",
                                         "completedAt": po.iso(NOW - mins * 60)}, *names]
status = {"__typename": "StatusContext", "context": "kipi/road", "state": "PENDING"}
for name, roll, want in (("20 minutes", ended(20), 1), ("10 minutes", ended(10), 0), ("20 minutes, answered", ended(20, status), 0)):
    fresh()
    PRS[:] = [raw(n, "sana/ask-3829", createdAt=po.iso(NOW - H), statusCheckRollup=roll) for n in (3, 4)]
    if not want:   # the button asks for main's PRs, not for a stacked one
        PRS.append(raw(6, "sana/ask-3829", createdAt=po.iso(NOW - H), statusCheckRollup=ended(20), baseRefName="stack"))
    run_main("--apply")
    check(f"verify ended {name} ago: the judge is asked again {want} time(s) for all PRs", asks(),
          [["gh", "workflow", "run", "road.yml", "-R", "o/fx", "-f", "what=ask-open"]] * want)
fresh()
PRS[:] = [raw(3, "sana/ask-3829", createdAt=po.iso(NOW - H), statusCheckRollup=ended(20), mergeable="UNKNOWN")]
_unread_runs = [run_main("--apply") for _ in range(2)]  # UNKNOWN waits; this case is the road judge alone
rcs = [r[0] for r in _unread_runs]
check("still unread at the next pass: asked again, and the run says it failed", (rcs, len(asks())), ([0, 2], 1))
(rd / ".kipi-no-dispatch").write_text("not started")
for branch, want in (("upkeep/2027-01-03-x", 1), ("sana/ask-3829", 0)):
    fresh()
    PRS[:] = [raw(3, branch, createdAt=po.iso(NOW - H), statusCheckRollup=ended(20))]
    run_main("--apply")
    check(f"a paused project: the judge is asked again {want} time(s) for {branch}", len(asks()), want)
(rd / ".kipi-no-dispatch").unlink()
# Consulting's tests workflow is validate, and its road.yml says so (PR #1239 there, round 1).
flow = rd / ".github/workflows/road.yml"
for tests, want in (("validate", 1), ("verify", 0)):
    fresh()
    flow.write_text("on:\n  workflow_run:\n    workflows: [validate]   # a note\n")
    PRS[:] = [raw(3, "sana/ask-3829", createdAt=po.iso(NOW - H), statusCheckRollup=[{**c, "name": tests} if c.get("name") == "verify" else c for c in ended(20)])]
    run_main("--apply")
    check(f"road.yml names validate and {tests} ended: asked {want} time(s)", len(asks()), want)
# The names in the file the sync will ship (PR #1968, round 1): two workflows, a check named after neither, and projects with no tests.
flow.write_text('name: road\non:\n  workflow_run:\n    workflows: [validate, "PRD + Issue gates"]\n')
_main, po.run = po.run, lambda argv, *a, **k: (0, "origin/master\n", "") if "symbolic-ref" in argv else _main(argv, *a, **k)
for wf, name, end, base, want in (("PRD + Issue gates", "prd-issue-gates", "SUCCESS", "master", 1), ("other", "lint", "SUCCESS", "master", 0),
                                  ("road", "road 05ab", "SUCCESS", "master", 1), ("road", "road 05ab", "SKIPPED", "master", 0),
                                  ("validate", "validate", "SUCCESS", "main", 0)):
    fresh()
    PRS[:] = [raw(3, "sana/ask-3829", createdAt=po.iso(NOW - H), baseRefName=base, statusCheckRollup=[
        {**c, "name": name, "workflowName": wf, "conclusion": end} if c.get("name") == "verify" else c for c in ended(20)])]
    run_main("--apply")
    check(f"the shipped road.yml, {wf} ended {end} on a PR to {base}: asked {want} time(s)", len(asks()), want)
po.run = _main
flow.write_text("name: road\n")
# Its plist starts a login shell, which puts /usr/bin first, and that python3 has no pytest: two approved changes
# were told "check FAILED" for tests that are green (ASK-8339, 2027-01-01).
po.PRD_ROAD, po.run, _path = TMP / "asks_python.py", REAL_RUN, os.environ["PATH"]
po.PRD_ROAD.write_text('import json, shutil\nprint(json.dumps({"why": shutil.which("python3")}))\n')
for name, rc in (("system", 1), ("full", 0)):
    (TMP / name).mkdir()
    (TMP / name / "python3").write_text(f"#!/bin/sh\nexit {rc}\n")
    (TMP / name / "python3").chmod(0o755)
os.environ["PATH"] = f"{TMP / 'system'}:{TMP / 'full'}:/bin"
check("the order's checks run with the python3 that has pytest, not the first one",
      po.road_answer("verify", "ASK-9", "ASK-9", rd, TMP)[1].endswith("/full/python3"), True)
os.environ["PATH"] = f"{TMP / 'system'}:/bin"
try:
    got = po.road_answer("verify", "ASK-9", "ASK-9", rd, TMP)
except RuntimeError as exc:
    got = str(exc)
check("... and with none it is the machine's fault, which no PR is told", "no python3" in str(got), True)
os.environ["PATH"] = _path
po.PRD_ROAD, po.fleet_repos, po.run = _saved
fresh()
SHA[5], PUSHED[5], REVIEWER[5] = "05" + "ab" * 19, OLD, ("failure", FLOOR)
PRS[:] = keep
os.environ.pop("KIPI_PR_OWNER_NOW", None) if _now_env is None else os.environ.__setitem__("KIPI_PR_OWNER_NOW", _now_env)

print("-- a skeleton-sync carry has an owner from its first hour and is never closed (ASK-7575)")
# consulting #956 (kipi-sync/main) waited 6 days, got REQUEST CHANGES and was closed as "no
# ticket named in the branch or title"; #1086 then read "young ... under the 48.0h age" every hour.
SY = dict(number=1086, branch="kipi-sync/main", title="chore: carry skeleton sync to main", created=NOW - H,
          pushed=NOW - H, head="3586ec93" + "0" * 32)
check("a 1h old green carry with no verdict -> review now",
      act_of(pr(reviewer=("unreviewed", FLOOR), **SY))["action"], "review")
check("a 1h old approved carry -> merge now",
      act_of(pr(reviewer=("approved", "APPROVE"), merge_state="CLEAN", **SY))["action"], "merge")
check("control: the same facts on a sana/ branch are still young",
      act_of(pr(reviewer=("unreviewed", FLOOR), **dict(SY, branch="sana/ask-1", title="x")))["action"], "young")
check("control: a fork that names its branch kipi-sync/ is still young",
      act_of(pr(reviewer=("unreviewed", FLOOR), provenance="fork", **SY))["action"], "young")
old_sy = dict(SY, created=NOW - 144 * H, pushed=NOW - 144 * H)
day_sy = dict(old_sy, pushed=NOW - 30 * H)
check("#956's shape, REQUEST CHANGES and no ticket -> one alert, no close while the nightly sync still moves it",
      act_of(pr(**day_sy))["action"], "sync-red")
check("the same carry when GitHub also says BEHIND -> still the alert, never the ticket table (PR #1486 round 1)",
      act_of(pr(merge_state="BEHIND", **day_sy))["action"], "sync-red")
# ASK-8339: three carries told "the next run rebuilds it" for 65 hourly runs. The sync had gone on to another base, or had nothing left.
check("a red or conflicted carry that two nightly syncs passed by -> closed, branch kept",
      [act_of(pr(**dict(old_sy, **more)))["action"] for more in
       ({}, dict(reviewer=("unreviewed", FLOOR), mergeable="CONFLICTING"), dict(reviewer=("unreviewed", FLOOR), ci="none", no_ci=False))],
      ["close-superseded"] * 3)
check("a carry opened an hour ago at an old head -> the alert, no close (PR #2011 round 1)",
      act_of(pr(**dict(old_sy, created=NOW - H)))["action"], "sync-red")
check("a carry that came back at a head closed before -> the alert, no second close",
      [act_of(pr(**old_sy), state={"closed": {f"{slug}#7": {"head": old_sy["head"]}}})["action"]
       for slug in (pr()["slug"], "o/other")], ["sync-red", "close-superseded"])
check("control: an approved, green carry as old as that still merges",
      act_of(pr(reviewer=("approved", "APPROVE"), merge_state="CLEAN", **old_sy))["action"], "merge")
check("an approved, green carry that is only BEHIND -> update-branch",
      act_of(pr(reviewer=("approved", "APPROVE"), merge_state="BEHIND", **SY))["action"], "update")
check("a conflict alone -> wait, and it names the next actor",
      [(d["action"], "kipi-update.sh" in d["reason"]) for d in
       [act_of(pr(reviewer=("unreviewed", FLOOR), mergeable="CONFLICTING", **day_sy))]], [("wait", True)])
_sy = pr(**day_sy)
_sy_state, _sy_sent, _sy_run = {}, [], po.run


def _sy_fake(argv, timeout=120, env=None, cwd=None):
    argv = [str(a) for a in argv]
    if len(argv) > 2 and argv[1].endswith("stall-check.py") and argv[2] == "record":
        return 0, "recorded", ""
    _sy_sent.append(argv)
    return 0, _sy_out[0], ""


_sy_out = ["nothing filed"]
po.run = _sy_fake
_sy_first = po.act(_sy, act_of(_sy), _sy_state, NOW)
_sy_out[0] = "alert-to-linear: filed ASK-9001"
_sy_acts = [po.act(_sy, act_of(_sy), _sy_state, NOW + n * H) for n in (1, 2)]
po.run = _sy_run
check("a sink that filed nothing -> not ok, asked again", (_sy_first[0], _sy_first[2]), (False, "alert"))
check("then one alert per head, and the second run files none",
      ([a[0] for a in _sy_acts], len(_sy_sent)), ([True, True], 2))
check("the alert says where the fix goes", "fix what is red in kipi-system" in _sy_sent[1][2], True)
keep = PRS[:]
_now_env = os.environ.get("KIPI_PR_OWNER_NOW")
os.environ["KIPI_PR_OWNER_NOW"] = str(NOW)
PRS[:] = [raw(2, "kipi-sync/main", title="chore: carry skeleton sync", createdAt=po.iso(NOW - H))]
PUSHED[2] = po.iso(NOW - H)   # a fresh carry was pushed when it was opened
with contextlib.redirect_stdout(io.StringIO()) as buf:
    po.main([])
PRS[:], PUSHED[2] = keep, OLD
os.environ.pop("KIPI_PR_OWNER_NOW", None) if _now_env is None else os.environ.__setitem__("KIPI_PR_OWNER_NOW", _now_env)
check("the run reads a fresh carry in full (its reviewer status says no verdict parsed) before deciding it",
      "would sync-red o/fx#2" in buf.getvalue(), True)

print("-- the run's summary line counts a conflicted restack apart (wave 3 verifier, finding c: recount in _run)")
# ASK_AI_consultant #1048, 2026-12-21 15:33 PT: the log line said "restacked 0 ... conflicted 1"
# and the run summary said "0 failed" with the restack counted as a restack.
_now_env = os.environ.get("KIPI_PR_OWNER_NOW")
os.environ["KIPI_PR_OWNER_NOW"] = str(NOW)
PRS[:] = [raw(13, "sana/ask-7587", title="x (ASK-7587)", createdAt=po.iso(NOW - 3 * H), mergeable="CONFLICTING",
              mergeStateStatus="DIRTY", autoMergeRequest={"enabledAt": FRESH})]
verdict_file({"slug": SLUG, "number": 13, "head": SHA[13]})
REVIEWER[13] = ("success", "APPROVE")
_save_rl2, _save_tip2 = po.run_logged, po.remote_tip
po.run_logged = lambda argv, log, timeout=2700, cwd=None: (0, CONFLICTED)
po.remote_tip = lambda path, branch: TIP
with contextlib.redirect_stdout(io.StringIO()) as buf:
    po.main(["--apply"])
po.run_logged, po.remote_tip = _save_rl2, _save_tip2
out_rs = buf.getvalue()
PRS[:] = keep
REVIEWER.pop(13)
if _now_env is None:
    os.environ.pop("KIPI_PR_OWNER_NOW", None)
else:
    os.environ["KIPI_PR_OWNER_NOW"] = _now_env
check("the summary says restack-conflicted 1 and no restack",
      (re.search(r"open PR\(s\): .*restack-conflicted 1", out_rs) is not None,
       re.search(r"open PR\(s\): (.*, )?restack 1", out_rs) is None), (True, True))

print("-- _run reads the live base tip for the lessons terminal check, not gh's snapshot")
# At one instant gh reports baseRefOid 0c7768e8 while origin/main is e8258c8. The
# conflict was recorded at e8258c8; a later run sees origin/main at 9afb04d7 while
# the PR record still says 0c7768e8. That is a different merge, so it must restack.
_now_env = os.environ.get("KIPI_PR_OWNER_NOW")
os.environ["KIPI_PR_OWNER_NOW"] = str(NOW)
PRS[:] = [raw(14, "auto/lessons-20261223-abc1234", title="chore(lessons): auto-learn",
              createdAt=po.iso(NOW - 3 * H), mergeable="CONFLICTING", mergeStateStatus="DIRTY",
              autoMergeRequest={"enabledAt": FRESH}, baseRefOid=LESSONS_GH_BASE)]
verdict_file({"slug": SLUG, "number": 14, "head": SHA[14]})
po.state_path().parent.mkdir(parents=True, exist_ok=True)
po.state_path().write_text(json.dumps({"restacks": {f"{SLUG}#14": {
    "head": SHA[14], "main": LESSONS_TIP, "outcome": "conflicted", "at": NOW - H}}}))
_save_tip3 = po.remote_tip
po.remote_tip = lambda path, branch: "9afb04d7a2b9b9c87806f824ee5ff4d214032023" if branch == "main" else ""
with contextlib.redirect_stdout(io.StringIO()) as buf:
    po.main([])
po.remote_tip = _save_tip3
out_live = buf.getvalue()
PRS[:] = keep
if _now_env is None:
    os.environ.pop("KIPI_PR_OWNER_NOW", None)
else:
    os.environ.__setitem__("KIPI_PR_OWNER_NOW", _now_env)
po.state_path().unlink()
check("a moved live main restacks even though gh's baseRefOid is unchanged",
      "[dry] would restack o/fx#14" in out_live, True)
# The same read for the other fleet branches: without it a moved main could not be seen, and a
# conflict once recorded would keep a worker's PR out of the gate for ever.
PRS[:] = [raw(14, "sana/ask-7587", title="x (ASK-7587)", createdAt=po.iso(NOW - 3 * H), mergeable="CONFLICTING",
              mergeStateStatus="DIRTY", autoMergeRequest={"enabledAt": FRESH})]
po.state_path().write_text(json.dumps({"restacks": {f"{SLUG}#14": {
    "head": SHA[14], "main": LESSONS_TIP, "outcome": "conflicted", "at": NOW - H}}}))
os.environ["KIPI_PR_OWNER_NOW"] = str(NOW)
po.remote_tip = lambda path, branch: "9afb04d7a2b9b9c87806f824ee5ff4d214032023"
with contextlib.redirect_stdout(io.StringIO()) as buf:
    po.main([])
po.remote_tip = _save_tip3
os.environ.pop("KIPI_PR_OWNER_NOW")
if _now_env is not None:
    os.environ["KIPI_PR_OWNER_NOW"] = _now_env
PRS[:] = keep
po.state_path().unlink()
check("a worker branch: a moved live main restacks", "[dry] would restack o/fx#14" in buf.getvalue(), True)
check("... and the stale gh snapshot does not send it to the age gate",
      "young o/fx#14" not in out_live, True)
po.state_path().write_text("{not json")
try:
    rc_refused = po.main(["--apply"])
except SystemExit as exc:
    rc_refused = f"SystemExit({exc.code!r})"
check("an unreadable state file refuses with exit 3, as the docstring says", rc_refused, 3)
po.state_path().unlink()

print("-- the sink's exit 0 is not a record; the ticket it names is")
real_sink = importlib.util.spec_from_file_location("alert_sink_real", SCRIPTS / "alert-to-linear.py")
a2l = importlib.util.module_from_spec(real_sink)
real_sink.loader.exec_module(a2l)
three = [pr(slug=sl, number=n, url=f"https://github.com/{sl}/pull/{n}", provenance="fork")
         for sl, n in (("assafkip/kipi-system", 526), ("assafkip/brag", 2), ("assafkip/openwitness", 41),
                       ("assafkip/kipi-system", 2))]
fps = [try_call(lambda x: a2l.fingerprint(po.outside_alert(x, "head provenance is fork")), x) for x in three]
check("four fork PRs, two sharing #2 in different repos -> four fingerprints in the real normalizer",
      len(set(fps)), 4)
check("one PR said twice -> one fingerprint (a retry repeats on its own ticket)",
      try_call(lambda: a2l.fingerprint(po.outside_alert(three[1], "head provenance is fork"))), fps[1])
cap_file = TMP / "capture.txt"
os.environ["KIPI_ALERT_CAPTURE"] = str(cap_file)
lone = pr(slug="o/fx", number=13, url="https://github.com/o/fx/pull/13", provenance="fork", head="13" * 20)
lone_state: dict = {}
got = try_call(po.act, lone, {"action": "outside", "reason": "head provenance is fork"}, lone_state, NOW)
os.environ.pop("KIPI_ALERT_CAPTURE", None)
check("a sink exit 0 that names no ticket (the real capture hatch) -> not ok", (got[0] if isinstance(got, tuple) else got), False)
check("... and not recorded, so the next hourly run retries", "o/fx#13" in (lone_state.get("outside") or {}), False)
check("... and the real sink did take the message", "PR #13 (" in (cap_file.read_text() if cap_file.is_file() else ""), True)

# ---------------------------------------------------------------- the repo set
print("-- the repo set is the dispatcher's fleet_candidates")
spec2 = importlib.util.spec_from_file_location("pr_owner_real", SUBJECT)
real = importlib.util.module_from_spec(spec2)
spec2.loader.exec_module(real)
fx = TMP / "home"
fx.mkdir()
shutil.copy(REPO / "kipi-dispatch.sh", fx / "kipi-dispatch.sh")
reg, overlay = TMP / "registry.json", TMP / "overlay.json"
reg.write_text(json.dumps({"instances": [
    {"name": "on", "path": "/fx/on", "dispatch": {"enabled": True, "expected_remote": "https://github.com/o/on.git"}},
    {"name": "off", "path": "/fx/off", "dispatch": {"enabled": False}},
    {"name": "strtrue", "path": "/fx/strtrue", "dispatch": {"enabled": "true"}},
    {"name": "nokey", "path": "/fx/nokey"}]}))
overlay.write_text(json.dumps({"instances": [
    {"name": "client", "path": "/fx/client", "dispatch": {"enabled": True}},
    {"name": "off", "path": "/fx/off", "dispatch": {"enabled": True}}]}))
os.environ["KIPI_DISPATCH_REGISTRY"], os.environ["KIPI_DISPATCH_TARGETS"] = str(reg), str(overlay)
rows, targets = real.fleet_repos(fx)
check("home, the opted-in row and the overlay row; a recorded OFF stays off",
      [r[0] for r in rows], ["home", "on", "client"])
check("the overlay path reaches the slug reader", targets, str(overlay))
check("sync_repos: every registry and overlay row the dispatch set left out, once each (ASK-7790)",
      [r[0] for r in real.sync_repos(fx, rows, targets)], ["off", "strtrue", "nokey"])
(fx / "kipi-dispatch.sh").write_text("#!/bin/bash\nREPO=x\n")
try:
    real.fleet_repos(fx)
    check("a dispatcher with no fleet_candidates refuses the run", "ran", "refused")
except SystemExit:
    check("a dispatcher with no fleet_candidates refuses the run", "refused", "refused")
for k in ("KIPI_DISPATCH_REGISTRY", "KIPI_DISPATCH_TARGETS"):
    os.environ.pop(k, None)

# ---------------------------------------------------------------- wiring
print("-- wiring")
table = json.loads((REPO / "q-system/.q-system/terminal-states.json").read_text())
exits = table["ticket_states"]["rows"]["open-pr"]["exits"]
mine = [e for e in exits if e.get("path") == "q-system/.q-system/scripts/pr-owner.py"]
check("open-pr has a by-age consumer row for pr-owner.py",
      [(e.get("kind"), e.get("fires"), e.get("marker")) for e in mine], [("consumer", "by-age", "def decide(")])
check("that row names this test", [e.get("test") for e in mine], ["q-system/.q-system/scripts/test/test-pr-owner.py"])
check("the ASK-3962 debt is gone", [e for e in exits if e.get("ticket") == "ASK-3962"], [])
plist_path = SCRIPTS / "com.kipi.pr-owner.plist"
pl = plistlib.loads(plist_path.read_bytes()) if plist_path.is_file() else {}
check("the plist's label", pl.get("Label"), "com.kipi.pr-owner")
check("it runs pr-owner.py --apply", any("pr-owner.py --apply" in a for a in pl.get("ProgramArguments") or []), True)
check("hourly", pl.get("StartInterval"), 3600)
jobs = json.loads((REPO / "q-system/.q-system/job-checkouts.json").read_text())
check("it runs from its own pinned checkout", "com.kipi.pr-owner" in jobs.get("pinned", []), True)
frag = REPO / "q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-pr-owner.py.json"
check("CI runs this test", json.loads(frag.read_text()).get("path") if frag.is_file() else None,
      "q-system/.q-system/scripts/test/test-pr-owner.py")

shutil.rmtree(TMP, ignore_errors=True)
print()
if FAILS:
    print(f"FAIL: {len(FAILS)} check(s): " + "; ".join(FAILS))
    sys.exit(1)
print("PASS")
