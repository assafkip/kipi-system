#!/usr/bin/env python3
"""Pairs with fleet-health-daily.py: stranded commits (ASK-773), sweep split (ASK-776).

Every repo here is a throwaway under a temp dir with a throwaway bare remote, and
the sweep history is a temp file. Nothing reads or writes a live repo or the live
history, and nothing is filed: the detectors' pure halves are called directly.

Run: python3 test-fleet-health-stranded-sweep.py   (exit 0 = pass)
"""

import atexit
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HEALTH = Path(__file__).resolve().parents[1] / "fleet-health-daily.py"
_spec = importlib.util.spec_from_file_location("fh", HEALTH)
fh = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fh)

failures = []


def check(name, got, want):
    if got != want:
        failures.append(f"{name}: got {got!r}, want {want!r}")
    else:
        print(f"  ok: {name}")


ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
ENV.update(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t.t",
           GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t.t")


def git(repo, *args, when=None):
    env = dict(ENV)
    if when is not None:
        env["GIT_COMMITTER_DATE"] = env["GIT_AUTHOR_DATE"] = f"{int(when)} +0000"
    return subprocess.run(["git", "-C", str(repo), "-c", "commit.gpgsign=false", *args],
                          capture_output=True, text=True, check=True, env=env).stdout.strip()


def commit(repo, name, when=None):
    (Path(repo) / name).write_text(name + "\n")
    git(repo, "add", name)
    git(repo, "commit", "-qm", name, when=when)
    return git(repo, "rev-parse", "HEAD")


NOW = time.time()
OLD = NOW - 2 * 86400

tmp = Path(tempfile.mkdtemp())
# Every run left this folder in the system temp dir (9 after one mutation pass on
# 2026-12-22, while the disk floor was near), so it goes at exit, pass or fail.
atexit.register(shutil.rmtree, tmp, True)
bare = tmp / "remote.git"
subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True, env=ENV)
repo = tmp / "repo"
subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True, env=ENV)
git(repo, "remote", "add", "origin", str(bare))
pushed = commit(repo, "a", when=OLD)
git(repo, "push", "-q", "origin", "main")
git(repo, "checkout", "-q", "-b", "feat")
git(repo, "push", "-q", "-u", "origin", "feat")

# Someone else advances origin/feat, so this checkout's feat falls BEHIND. That
# is the sp-85446513 scar: a branch 15 behind origin took an unpushed commit.
other = tmp / "other"
subprocess.run(["git", "clone", "-q", "-b", "feat", str(bare), str(other)], check=True, env=ENV)
commit(other, "upstream-moved", when=OLD)
git(other, "push", "-q", "origin", "feat")
# NO fetch here, on purpose: a checkout nobody reopens is a checkout nobody
# fetches, so its origin/feat is frozen where it was (PR #439 review, major 3).
stranded = commit(repo, "b", when=OLD)           # ahead 1, behind 1 on the SERVER

# Ahead-only: an ordinary pending push (and every instance's local exhaust).
git(repo, "checkout", "-q", "-b", "ahead-only", "main")
git(repo, "push", "-q", "-u", "origin", "ahead-only")
ahead_only = commit(repo, "d", when=OLD)
# Never pushed, or its remote branch deleted after a squash merge: no counterpart.
git(repo, "checkout", "-q", "-b", "no-counterpart", "main")
orphan = commit(repo, "e", when=OLD)

# --- ASK-773 ---------------------------------------------------------------
found = fh.stranded_findings([repo], NOW)
body = found[0]["body"] if found else ""
check("a diverged branch's old unpushed commit is reported", len(found), 1)
check("it names the stranded sha", stranded[:10] in body, True)
check("a pushed commit is not reported", pushed[:10] in body, False)
check("an ahead-only branch is a pending push, not stranded", ahead_only[:10] in body, False)
check("a branch with no remote counterpart is not reported", orphan[:10] in body, False)
check("the branch name is not carried (ASK-204)", "feat" in body, False)
check("one finding per repo, keyed by the repo", found[0]["subject"] if found else None,
      f"stranded-{repo}")
# The body must not embed a clock: a new hash every morning re-files and re-pages
# an untouched repo forever (PR #439 review, major 1).
later = fh.stranded_findings([repo], NOW + 86400)
check("an untouched repo renders the same body a day later",
      (later[0]["body"] if later else None) == body, True)

# Fresh unpushed work on a diverged branch is in flight, not stranded.
git(repo, "checkout", "-q", "feat")
fresh = commit(repo, "c", when=NOW - 60)
body = (fh.stranded_findings([repo], NOW) or [{"body": ""}])[0]["body"]
check("a commit inside the grace window is not reported", fresh[:10] in body, False)

lonely = tmp / "lonely"
subprocess.run(["git", "init", "-q", "-b", "main", str(lonely)], check=True, env=ENV)
commit(lonely, "x", when=OLD)
check("a repo with no remote is skipped, not flagged", fh.stranded_findings([lonely], NOW), [])

# An inherited GIT_DIR must not rebind every repo to one answer.
os.environ["GIT_DIR"] = str(lonely / ".git")
try:
    rebound = fh.stranded_findings([repo], NOW)
finally:
    del os.environ["GIT_DIR"]
check("an inherited GIT_DIR does not rebind the repo", len(rebound), 1)

git(repo, "fetch", "-q", "origin")
git(repo, "merge", "-q", "--no-edit", "origin/feat")
git(repo, "push", "-q", "origin", "feat")
check("once merged and pushed, silence", fh.stranded_findings([repo], NOW), [])

# One unreachable remote is ITS OWN finding, not a blind detector: before this a
# single dead origin raised, run_detectors marked the whole detector "error", and
# every other repo went unchecked (PR #439 round-2 review, minor 1).
broken = tmp / "broken"
subprocess.run(["git", "init", "-q", "-b", "main", str(broken)], check=True, env=ENV)
git(broken, "remote", "add", "origin", str(tmp / "no-such-remote.git"))
commit(broken, "z", when=OLD)
mixed = fh.stranded_findings([broken, repo], NOW)
check("an unreachable repo is its own finding",
      [f["subject"] for f in mixed], [f"stranded-unreadable-{broken}"])
# Not vacuous: an empty list must fail this, not pass it (PR #444 review, nit).
check("git's stderr is not carried (ASK-204)",
      bool(mixed) and "no-such-remote" not in mixed[0]["body"], True)
check("a failed remote read blames the remote",
      bool(mixed) and "ls-remote --heads origin" in mixed[0]["body"], True)
try:
    fh.stranded_findings([broken], NOW)
    everything_failed_raised = False
except Exception:  # noqa: BLE001
    everything_failed_raised = True
check("when EVERY repo fails, the detector still reads error", everything_failed_raised, True)

# A remote-less repo is not a repo that was checked: two live instances have no
# remote, and counting them made the all-failed guard unreachable, so an outage
# filed one permanent issue per repo (PR #444 review, major).
try:
    fh.stranded_findings([broken, lonely], NOW)
    outage_with_remoteless_raised = False
except Exception:  # noqa: BLE001
    outage_with_remoteless_raised = True
check("an outage still reads error when a remote-less repo is in the fleet",
      outage_with_remoteless_raised, True)

# A HUNG remote is a failed read of that repo, not an uncaught exception that
# blinds every repo (PR #444 review, minor).
_real_run = fh.subprocess.run


def _hang_on_ls_remote(cmd, *a, **k):
    if "ls-remote" in cmd and str(broken) in cmd:
        raise fh.subprocess.TimeoutExpired(cmd, 60)
    return _real_run(cmd, *a, **k)


fh.subprocess.run = _hang_on_ls_remote
git(broken, "remote", "set-url", "origin", str(bare))
try:
    hung = fh.stranded_findings([broken, repo], NOW)
except Exception as exc:  # noqa: BLE001
    hung = [{"subject": f"RAISED {exc.__class__.__name__}"}]
finally:
    fh.subprocess.run = _real_run
check("a hung remote is that repo's finding, not a blind detector",
      [f["subject"] for f in hung], [f"stranded-unreadable-{broken}"])

reg = tmp / "registry.json"
reg.write_text(json.dumps({"instances": [
    {"name": "i1", "path": str(repo)},
    {"name": "gone", "path": str(tmp / "missing")},
    {"name": "old", "path": str(lonely), "status": "merged-into-x"},
]}))
repos = fh.fleet_repos(reg)
check("registry instances are covered", repo in repos, True)
check("merged and missing instances are not", (lonely in repos, tmp / "missing" in repos),
      (False, False))
check("the skeleton checkout is always covered", fh.REPO_ROOT in repos, True)


# --- ASK-776 ---------------------------------------------------------------
def row(mode="real", updated=20, failed=0, names=(), only="", ts="t"):
    return {"ts": ts, "mode": mode, "skeleton_sha": "abc", "updated": updated,
            "failed": failed, "skipped": 0, "only": only, "failed_names": list(names)}


subjects = lambda rows: sorted(f["subject"] for f in fh.sweep_findings(rows))
check("all green is silent", subjects([row(), row()]), [])
check("no history is silent", subjects([]), [])
check("a degraded ratio fires", subjects([row(updated=6, failed=3, names=["x", "y", "z"])]),
      ["sweep-ratio"])
check("a newly failing instance fires, a standing one does not",
      subjects([row(updated=21, failed=1, names=["a"]),
                row(updated=20, failed=2, names=["a", "b"])]),
      ["sweep-regressed-b"])
check("an unchanged standing refusal is silent on day 2",
      subjects([row(updated=21, failed=2, names=["a", "b"]),
                row(updated=21, failed=2, names=["a", "b"])]), [])
check("a dry row is never compared with a real one",
      subjects([row(mode="real"), row(mode="dry", updated=22, failed=1, names=["x"])]), [])
check("an --only run is ignored",
      subjects([row(), row(updated=0, failed=1, names=["x"], only="x")]), [])


# --- ASK-3678: a correct refusal is not a regression -------------------------
# kipi-update.sh:4037 refuses an instance whose sync scope is dirty, so it never
# packages a person's uncommitted edits into an infra commit. That refusal IS the
# guard working. fleet-reach-audit.py exists to split it from the other kind
# (updater exhaust the writer never committed), and sweep_findings read neither:
# every newly-failing name became "stopped receiving fleet updates". ASK-3678
# spent a Sana dispatch to learn its one blocker was `.claude/settings.json`,
# kind `founder` -- the guard declining to overwrite a person's work.
def reach(verdict, kinds=(), name="b"):
    return {name: {"name": name, "verdict": verdict,
                   "blocked_by": [{"status": "M", "path": f"p{i}", "staged": False,
                                   "kind": k} for i, k in enumerate(kinds)]}}


two_rows = [row(updated=21, failed=1, names=["a"]),
            row(updated=20, failed=2, names=["a", "b"])]
subj_reach = lambda rows, r: sorted(f["subject"] for f in fh.sweep_findings(rows, reach=r))

# ASK-3678, 2026-12-21: the founder is never the next actor. A refusal over a
# person's file used to be suppressed as "correct", and BLOCKED-FOUNDER has no
# reader that acts, so the instance went unsynced with no ticket. It files now,
# and the reason names the updater as the code path a builder changes.
check("a founder-only refusal is filed: a label nobody reads ends no hold",
      subj_reach(two_rows, reach("BLOCKED-FOUNDER", ["founder"])), ["sweep-regressed-b"])
check("its reason names the updater as the code to change, not a person",
      [("kipi-update.sh" in f["volatile"] and "p0" in f["volatile"])
       for f in fh.sweep_findings(two_rows, reach=reach("BLOCKED-FOUNDER", ["founder"]))],
      [True])
check("a fleet-written blocker carries no person's-file line",
      [("never commits" in f["volatile"])
       for f in fh.sweep_findings(two_rows, reach=reach("BLOCKED-FLEET", ["fleet-written"]))],
      [False])
check("founder work mixed with updater exhaust is still filed",
      subj_reach(two_rows, reach("BLOCKED-FOUNDER", ["founder", "fleet-written"])),
      ["sweep-regressed-b"])
check("a fleet-written blocker is still filed",
      subj_reach(two_rows, reach("BLOCKED-FLEET", ["fleet-written"])),
      ["sweep-regressed-b"])
check("a red gate is still filed",
      subj_reach(two_rows, reach("BLOCKED-GATE")), ["sweep-regressed-b"])
check("an audit that could not run files as before",
      subj_reach(two_rows, None), ["sweep-regressed-b"])
check("an instance the audit has no row for files as before",
      subj_reach(two_rows, reach("BLOCKED-FOUNDER", ["founder"], name="other")),
      ["sweep-regressed-b"])
check("the reason the audit gave reaches the reader, so nobody re-runs it",
      [("BLOCKED-FLEET" in f["volatile"] and "p0" in f["volatile"])
       for f in fh.sweep_findings(two_rows, reach=reach("BLOCKED-FLEET", ["fleet-written"]))],
      [True])
check("with no audit row there is no reason block",
      ["Reason" in f["volatile"] for f in fh.sweep_findings(two_rows, reach=None)], [False])
check("the ratio finding still counts a founder refusal (thresholds unchanged)",
      subj_reach([row(updated=6, failed=3, names=["x", "y", "z"])],
                 reach("BLOCKED-FOUNDER", ["founder"], name="x")), ["sweep-ratio"])


# --- ASK-3678 round-2 review (major): live audit state must not restamp -------
# The reach audit is today's git status of somebody's checkout. The sweep row it
# explains is a WRITTEN row that never moves. Put the audit's answer in the hashed
# body and an instance whose dirty paths shift overnight gets a Linear rewrite and
# a false "1 updated ... nothing to do now" Slack line on a fleet where no sweep
# ran -- the same scar LAUNCHD_FINDING_IDS already carries at
# fleet-health-daily.py:165, re-opened by a second detector. So the reason is
# rendered by `issue_description` and left OUT of `finding_hash`.
def only_regressed(r):
    return [f for f in fh.sweep_findings(two_rows, reach=r)
            if f["subject"] == "sweep-regressed-b"][0]


day1 = only_regressed(reach("BLOCKED-FOUNDER", ["founder", "fleet-written"]))
# Same sweep, next morning: the person touched another file, so the audit now
# names two blocking paths instead of one. Nothing about the sweep changed.
day2 = only_regressed(reach("BLOCKED-FOUNDER", ["founder", "fleet-written", "fleet-written"]))
check("a shifted audit state does not restamp the issue",
      [fh.finding_hash(day1) == fh.finding_hash(day2)], [True])
check("the two days really did render different reasons (the test is not vacuous)",
      [day1["volatile"] != day2["volatile"]], [True])
check("a changed SWEEP still restamps it",
      [fh.finding_hash(day1) == fh.finding_hash(
          [f for f in fh.sweep_findings(
              [row(updated=21, failed=1, names=["a"]),
               row(ts="t9", updated=20, failed=2, names=["a", "b"])],
              reach=reach("BLOCKED-FOUNDER", ["founder", "fleet-written"]))
           if f["subject"] == "sweep-regressed-b"][0])],
      [False])
check("the reason is still rendered onto the issue a reader opens",
      [("p0" in fh.issue_description("k", day1)
        and "fleet-reach-audit.py" in fh.issue_description("k", day1))], [True])
check("a finding with no volatile section renders exactly as it did before",
      [fh.issue_description("k", {"title": "t", "body": "b"})],
      ["<!-- kipi-key: k -->\n"
       f"<!-- kipi-hash: {fh.finding_hash({'title': 't', 'body': 'b'})} -->\n\n"
       "b\n\nFiled by `fleet-health-daily.py`.\n<!-- kipi-managed-end -->"])
check("an unstamped audit row says so rather than reading as current",
      ["an unrecorded time" in day1["volatile"]], [True])

# --- ASK-3678 round-2 review (minor): never-commit rides with founder ---------
# classify() in fleet-reach-audit.py: `never-commit` is a TRACKED path the shipped
# never-commit stanza ignores, and kipi-update.sh untracks it BEFORE its dirty-tree
# guard runs (ASK-605). So it is not what the updater refused over, and demanding
# every blocker be `founder` filed a correct refusal as a regression the moment one
# appeared beside the person's work.
check("never-commit beside founder work files too (no suppression is left)",
      subj_reach(two_rows, reach("BLOCKED-FOUNDER", ["founder", "never-commit"])),
      ["sweep-regressed-b"])
check("never-commit ALONE is BLOCKED-FLEET, explains no refusal, and still files",
      subj_reach(two_rows, reach("BLOCKED-FLEET", ["never-commit"])),
      ["sweep-regressed-b"])
check("staged-only beside founder work is still filed",
      subj_reach(two_rows, reach("BLOCKED-FOUNDER", ["founder", "staged-only"])),
      ["sweep-regressed-b"])

# --- ASK-3678: a failure that keeps failing stays filed --------------------------
# The real rows, 2026-12-17 to 2026-12-21, instance renamed. The sweep failed the
# consulting instance four days running. fleet-health filed it on 12-18 only:
# from 12-19 the name was in the previous row's failed_names, so the "newly
# failing" test skipped it, and livegate then closed the ticket Done on 12-21
# while the instance was still failing. Nothing a builder looks at said so.
real = [row(ts="2026-12-17T16:22:08Z", updated=14, failed=0),
        row(ts="2026-12-18T16:05:58Z", updated=13, failed=1, names=["consulting"]),
        row(ts="2026-12-19T16:05:45Z", updated=13, failed=1, names=["consulting"]),
        row(ts="2026-12-20T16:05:24Z", updated=12, failed=1, names=["consulting"]),
        row(ts="2026-12-21T16:05:39Z", updated=12, failed=1, names=["consulting"])]
would_sync = {"consulting": {"name": "consulting", "verdict": "WOULD-SYNC", "blocked_by": []}}


def streak_day(n):
    return [f for f in fh.sweep_findings(real[:n], reach=would_sync)
            if f["subject"] == "sweep-regressed-consulting"]


def streak_one(n):
    # A missing finding reads as an empty title/body, so the checks below FAIL by
    # name instead of crashing the file on an IndexError.
    got = streak_day(n)
    return got[0] if got else {"title": "", "body": "", "volatile": ""}


check("every day of the 12-18 to 12-21 failure carries the finding",
      [len(streak_day(n)) for n in (2, 3, 4, 5)], [1, 1, 1, 1])
check("the body holds still across the streak: one ticket, no daily restamp",
      len({fh.finding_hash(streak_one(n)) for n in (2, 3, 4, 5)}), 1)
check("day one renders the body it rendered before this change (hash continuity)",
      streak_one(2)["body"].startswith(
          "run 2026-12-18T16:05:58Z, mode real, skeleton abc.\n\n`consulting` failed this "
          "sweep and did not fail the previous real sweep (2026-12-17T16:22:08Z)."), True)
check("the volatile line counts the streak and names the latest run",
      [("4 real sweeps in a row" in streak_one(5)["volatile"]),
       ("2026-12-21T16:05:39Z" in streak_one(5)["volatile"])], [True, True])
gap = [f for f in fh.sweep_findings(
           [row(ts="t1", updated=13, failed=1, names=["consulting"]), row(ts="t2"), row(ts="t3"),
            row(ts="t4", updated=13, failed=1, names=["consulting"]),
            row(ts="t5", updated=13, failed=1, names=["consulting"])], reach=None)
       if f["subject"] == "sweep-regressed-consulting"]
check("the streak starts after the LAST pass, and the body names that pass",
      [(g["body"].startswith("run t4,"), "(t3)" in g["body"],
        "2 real sweeps in a row" in g["volatile"]) for g in gap], [(True, True, True)])
check("a passing sweep ends the finding",
      subjects(real + [row(ts="2026-12-22T16:05:00Z", updated=14, failed=0)]), [])
check("a failure with no passing row on record stays the ratio detector's job",
      subjects([row(updated=21, failed=1, names=["c"]), row(updated=21, failed=1, names=["c"])]),
      [])

# --- ASK-3678, 2026-12-22: the sync log names the reason; a recovery closes ---
# Real logs, cut: lessons-daily.log's fan-out block for the 12-17 sweep (the
# consulting instance updated) and for the 12-21 sweep (it did not; its section
# is PR 1429's real cut). Home path shortened.
FIX = Path(__file__).resolve().parent / "fixtures"
LOG17 = FIX / "fleet-health-sweep-log-2026-12-17.log"
LOG21 = FIX / "fleet-health-sweep-log-2026-12-21.log"
INST = "ASK_AI_consultant"
r17 = row(ts="2026-12-17T16:22:08Z", updated=14, failed=0)
r21 = row(ts="2026-12-21T16:05:39Z", updated=12, failed=1, names=[INST])
b21 = fh.sweep_log_block(r21, LOG21)
check("the run's block is the one closing at the history row's second",
      (b21.startswith("=== Kipi System Update ==="), "NOT UPDATED" in b21), (True, True))
check("a row from another time finds no block",
      fh.sweep_log_block(row(ts="2026-12-21T12:00:00Z"), LOG21), "")
check("an unreadable log or ts finds no block",
      (fh.sweep_log_block(r21, tmp / "nope.log"), fh.sweep_log_block(row(ts="t"), LOG21)), ("", ""))
why = fh.sweep_log_reason(INST, b21)
check("the reason is fanout_failure_reason.py's line for the instance",
      ("ERROR: could not commit q-system sync" in why, "test_whatsapp_alert.py" in why), (True, True))
check("no block, no reason", fh.sweep_log_reason(INST, ""), "")
seen = {INST: {"name": INST, "verdict": "WOULD-SYNC", "blocked_by": []}}


def day_one(log_block, reach_rows=seen):
    got = [f for f in fh.sweep_findings([r17, r21], reach=reach_rows, log_block=log_block)
           if f["subject"] == f"sweep-regressed-{INST}"]
    return got[0]["volatile"] if got else ""


v = day_one(lambda r: fh.sweep_log_block(r, LOG21))
check("day one on WOULD-SYNC names the logged failure, not 'still unknown'",
      ("names the failure: " + INST + " not updated" in v, "Reason still unknown" in v), (True, False))
check("control: with no log the old wording stays", "Reason still unknown" in day_one(None), True)
check("with no audit row the log line still reaches the issue",
      "Reason, as the sync log of 2026-12-21T16:05:39Z names it: " in day_one(
          lambda r: fh.sweep_log_block(r, LOG21), reach_rows={}), True)
check("the log line stays out of the hash",
      fh.finding_hash([f for f in fh.sweep_findings([r17, r21], reach=seen, log_block=lambda r: b21)][-1])
      == fh.finding_hash([f for f in fh.sweep_findings([r17, r21], reach=seen)][-1]), True)
b17 = fh.sweep_log_block(r17, LOG17)
check("a pass needs the instance's section and no NOT UPDATED row",
      (fh.sweep_passed(INST, b17), fh.sweep_passed(INST, b21), fh.sweep_passed("other", b17),
       fh.sweep_passed(INST, "")), (True, False, False, False))


# Real, from the same 12-21 block: an instance whose path is gone gets a SKIP
# section (name and home path generalized). It did not update.
SKIPPED = ("=== Kipi System Update ===\n--- instance-x (subtree) ---\n"
           "  SKIP: path ~/projects/consulting/projects/instance-x does not exist\n\n"
           "--- instance-y (subtree) ---\n  sync guard: 0 refusals\n=== Summary ===\n")
check("a skipped instance is not a pass; the next section still is",
      (fh.sweep_passed("instance-x", SKIPPED), fh.sweep_passed("instance-y", SKIPPED)), (False, True))


class SweepBoard:
    """In-memory Linear for the close pass: one tracked issue per key."""
    TEAM_STATES_QUERY, COMMENT_CREATE, ISSUE_UPDATE = "states", "comment", "update"

    def __init__(self, state_type="backlog"):
        self.sent = []
        self.key = fh.finding_key("sweep-degraded", f"sweep-regressed-{INST}")
        self.remote = {self.key: {"linear_id": "lin-1", "identifier": "ASK-1",
                                  "state_type": state_type, "team_id": "team-1"}}

    def fetch_remote_state(self, *_a, **_k):
        return "team-1", None, self.remote

    def read_ledger(self):
        return {}

    def graphql(self, query, variables):
        self.sent.append((query, variables))
        if query == self.TEAM_STATES_QUERY:
            return {"team": {"states": {"nodes": [{"id": "done", "type": "completed", "position": 1}]}}}
        if query == self.ISSUE_UPDATE:
            return {"issueUpdate": {"success": True}}
        return {}


fail18 = row(ts="2026-12-18T16:05:58Z", updated=13, failed=1, names=[INST])
log17 = lambda r: fh.sweep_log_block(r, LOG17)  # noqa: E731
board = SweepBoard()
out = fh.close_recovered_sweep(True, linear=board, rows=[fail18, r17], log_block=log17)
check("an instance that updated again closes its sweep ticket",
      (out["closed"], [q for q, _ in board.sent]), (1, ["states", "comment", "update"]))
check("the close comment names the run", INST in [v for q, v in board.sent if q == "comment"][0]["input"]["body"], True)
dry = SweepBoard()
check("a dry run counts and writes nothing",
      (fh.close_recovered_sweep(False, linear=dry, rows=[fail18, r17], log_block=log17)["closed"],
       dry.sent), (1, []))
none = SweepBoard()
check("no sync log for the latest sweep closes nothing",
      fh.close_recovered_sweep(True, linear=none, rows=[fail18, r17], log_block=lambda r: "")["closed"], 0)
check("still failing in the latest sweep closes nothing",
      fh.close_recovered_sweep(True, linear=SweepBoard(), rows=[fail18, r21],
                               log_block=lambda r: b17)["closed"], 0)
check("a closed ticket is left alone",
      fh.close_recovered_sweep(True, linear=SweepBoard("completed"), rows=[fail18, r17],
                               log_block=log17)["closed"], 0)
check("another mode's failure is not this mode's recovery",
      fh.close_recovered_sweep(True, linear=SweepBoard(), rows=[row(mode="dry", names=[INST], failed=1), r17],
                               log_block=log17)["closed"], 0)
check("still failing in another mode's latest sweep closes nothing (the key has no mode)",
      fh.close_recovered_sweep(True, linear=SweepBoard(),
                               rows=[fail18, row(mode="dry", updated=13, failed=1, names=[INST]), r17],
                               log_block=log17)["closed"], 0)
check("a test without an injected linear never reaches Linear",
      fh.close_recovered_sweep(True, rows=[fail18, r17], log_block=log17).get("skipped"),
      "test run without an injected linear")

hist = tmp / "history.jsonl"
hist.write_text(json.dumps(row()) + "\n{torn\n" + json.dumps(row(ts="t2")) + "\n")
check("a torn line is skipped, the rest are read",
      [r["ts"] for r in fh.read_sweep_history(hist)], ["t", "t2"])
check("a missing history file reads as empty", fh.read_sweep_history(tmp / "nope"), [])

# --- ASK-6093, 2026-12-22: the log path is the one the installed job writes ---
# lessons-daily.sh writes <its checkout>/q-system/output/lessons-daily.log unless
# KIPI_LESSONS_LOG is set. A pinned job runs the pinned tree's copy, so the reader
# follows the installed plist, not a fixed shared-checkout path.
import plistlib  # noqa: E402

os.environ.pop("KIPI_LESSONS_LOG", None)


def job_plist(name, args, env=None):
    doc = {"Label": "com.kipi.lessons-daily", "ProgramArguments": args}
    if env:
        doc["EnvironmentVariables"] = env
    p = tmp / name
    p.write_bytes(plistlib.dumps(doc))
    return p


PIN = "/h/.local/state/kipi/jobs/com.kipi.lessons-daily/kipi-system"
check("a pinned job's log is in its pinned tree",
      fh.lessons_log_path(job_plist("pin.plist", [
          "/bin/bash", f"{PIN}/q-system/.q-system/scripts/kipi-job-pinned.sh",
          "/bin/bash", f"{PIN}/q-system/.q-system/scripts/lessons-daily.sh"])),
      Path(PIN) / "q-system" / "output" / "lessons-daily.log")
check("the job's own KIPI_LESSONS_LOG wins over its script path",
      fh.lessons_log_path(job_plist("env.plist", [
          "/bin/bash", f"{PIN}/q-system/.q-system/scripts/lessons-daily.sh"],
          {"KIPI_LESSONS_LOG": "/h/.config/kipi/logs/lessons-daily.log"})),
      Path("/h/.config/kipi/logs/lessons-daily.log"))
check("a missing plist or one without the script keeps the fixed path",
      (fh.lessons_log_path(tmp / "nope.plist"),
       fh.lessons_log_path(job_plist("other.plist", ["/bin/bash", "/x/other.sh"]))),
      (fh.LESSONS_LOG, fh.LESSONS_LOG))
os.environ["KIPI_LESSONS_LOG"] = str(tmp / "override.log")
check("this run's own KIPI_LESSONS_LOG override is kept",
      fh.lessons_log_path(tmp / "pin.plist"), fh.LESSONS_LOG)
os.environ.pop("KIPI_LESSONS_LOG", None)
pinned = tmp / "pinned"
(pinned / "q-system" / "output").mkdir(parents=True)
(pinned / "q-system" / "output" / "lessons-daily.log").write_text(LOG21.read_text())
fh.LESSONS_PLIST = job_plist("live.plist", [
    "/bin/bash", str(pinned / "q-system" / ".q-system" / "scripts" / "lessons-daily.sh")])
check("with no path given, the sweep reader opens the installed job's log",
      fh.sweep_log_block(r21) == b21 and b21 != "", True)

by_id = {d["id"]: d for d in fh.DETECTORS}
check("both detectors are registered",
      ("stranded-commits" in by_id, "sweep-degraded" in by_id), (True, True))
check("the registry still validates", fh.validate_detectors(), [])

if failures:
    print("FAIL:")
    for line in failures:
        print(f"  - {line}")
    sys.exit(1)
print("PASS: stranded commits and sweep degradation are detected")
sys.exit(0)
