"""Problem classes and the stop before a third patch (ASK-7785).

Rule-ID: RULE-2026-12-22-CORE

The log lines and PR titles are copied from real runs (2026-12-19 to 12-22). Every test
runs in a temp home: no GitHub, no Linear, no live log.
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "q-system/.q-system/scripts/problem_classes.py"
spec = importlib.util.spec_from_file_location("problem_classes", SCRIPT)
pc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pc)

LOG = ".config/kipi/linear-worker.log"
REFUSED = "WARN: ASK-7401: the commit of the runner's edits was refused (see the log); edits left in the tree"
T0 = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)
RCA_OK = ROOT / "q-system/output/rca/rca-pr1046-round-cap-double-review-2026-12-08.md"

CLS = {"id": "C02", "name": "A finished build is refused by a check that was already red",
       "question": "Is this test red without the change?", "target": 0, "rca": None,
       "symptom": [{"log": LOG, "re": r"commit of the runner's edits was refused"}],
       "match": {"words": [r"refused commit", r"red on (a )?clean main"], "files": ["scripts/env-failure-lib.sh"],
                 "tickets": [], "not_tickets": {}}, "fixes": []}
OTHER = {**CLS, "id": "C15", "name": "The disk fills", "question": "What may one run leave behind?", "symptom": [],
         "match": {"words": [r"reaper", r"disk floor"], "files": [], "tickets": [], "not_tickets": {}}}
TITLE = "A refused commit gets one rework pass that names the red test"


def at(hours):
    return T0 + timedelta(hours=hours)


def fix(n, hours):
    return {"pr": f"kipi-system#{n}", "at": at(hours)}


def judge(fixes, seen, now, rca=None, cls=CLS):
    return pc.judge(cls, fixes, [at(h) for h in seen], at(now), rca)


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("KIPI_CLASS_HOME", str(tmp_path))
    monkeypatch.setenv("KIPI_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setattr(pc, "REPO", tmp_path / "repo")
    return tmp_path


# ---- the count ---------------------------------------------------------------

def test_the_third_patch_is_stopped_when_the_problem_came_back_twice():
    r = judge([fix(1285, 0), fix(1366, 24)], [5, 30], 31)
    assert (r["state"], r["rounds"]) == ("rca-required", 2)
    assert r["since"] == pc.iso(at(30))


def test_one_patch_that_failed_does_not_stop_the_second():
    assert judge([fix(1285, 0)], [5], 6)["state"] == "open"


def test_planned_parts_with_no_return_between_them_are_one_patch():
    # ASK-7149 landed 15 PRs in a day. Nothing came back between them.
    parts = [fix(1238 + i, i) for i in range(15)]
    r = judge(parts, [-3, 40], 41)
    assert (r["rounds"], r["state"]) == (1, "open")


def test_a_symptom_inside_the_deploy_lag_is_the_old_code_not_a_return():
    assert judge([fix(1, 0), fix(2, 3)], [0.5, 10], 11)["rounds"] == 1
    assert judge([fix(1, 0), fix(2, 3)], [1.5, 10], 11)["rounds"] == 2


def test_a_merge_never_closes_a_class_and_seven_quiet_days_do():
    fixes = [fix(1, 0), fix(2, 24)]
    assert judge(fixes, [5], 26)["state"] == "fixed-watching"
    assert judge(fixes, [5], 24 + 24 * 6)["state"] == "fixed-watching"
    assert judge(fixes, [5], 26 + 24 * 7)["state"] == "closed"


def test_no_live_reader_never_closes_and_never_stops():
    r = judge([fix(1, 0), fix(2, 24)], [], 24 * 30, cls=OTHER)
    assert (r["state"], r["reader"]) == ("fixed-watching", False)


def test_an_rca_restarts_the_count_and_a_wrong_rca_is_caught_the_same_way():
    fixes = [fix(1, 0), fix(2, 24)]
    rca = {"path": "x.md", "after": at(40)}
    assert judge(fixes, [5, 30, 50], 51, rca)["state"] == "rca-done"
    again = fixes + [fix(3, 60), fix(4, 80)]
    assert judge(again, [5, 30, 50, 70, 90], 91, rca)["state"] == "rca-required"


# ---- which RCA lifts it ------------------------------------------------------

def write_rca(home, text, name="rca-red-base-2026-12-19.md"):
    d = home / "projects/kipi-system/q-system/output/rca"
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text(text)
    return pc.class_rca(CLS, at(24 * 4), [d])


GOOD_LINES = "\nProblem-class: C02\nWhole fix: ask at the refusal whether the check is red without the change\n"


def test_an_rca_must_name_the_class_the_whole_fix_and_pass_the_lint(home, monkeypatch):
    monkeypatch.setattr(pc, "_rca_lint", lambda m=pc._rca_lint(): m)
    body = RCA_OK.read_text()
    assert write_rca(home, body) is None  # names no class
    assert "names no whole fix" in write_rca(home, body + "\nProblem-class: C02\n")["refused"][0]
    assert "rca-lint refuses" in write_rca(home, "# RCA: thin\n" + GOOD_LINES)["refused"][0]
    skip = pc._rca_lint().SKIP_MARKER
    assert "skip marker" in write_rca(home, body + GOOD_LINES + skip + "\n")["refused"][0]
    assert write_rca(home, body + GOOD_LINES)["path"].endswith("rca-red-base-2026-12-19.md")


# ---- the matcher -------------------------------------------------------------

def test_a_title_places_and_weak_or_tied_work_is_unplaced():
    both = [CLS, OTHER]
    assert pc.place(both, TITLE)["cls"] == "C02"
    assert pc.place(both, "Tidy the roster page", "refused commit")["cls"] is None
    tie = pc.place(both, "A refused commit no longer stops the reaper")
    assert tie["cls"] is None and tie["why"].startswith("tie")


def test_a_shared_file_alone_places_nothing():
    assert pc.place([CLS], "Tidy", files=["scripts/env-failure-lib.sh"])["scores"] == {}


def test_the_workers_own_title_is_not_the_problem_it_fixes():
    assert pc.place([CLS], "refused commit edits, committed by the worker (ASK-7469)")["cls"] is None


def test_a_ticket_marked_not_this_class_is_not_placed_in_it():
    c = {**CLS, "match": {**CLS["match"], "not_tickets": {"ASK-9": "a new page about it"}}}
    assert pc.place([c], TITLE + " (ASK-9)")["cls"] is None
    assert pc.place([c], TITLE + " (ASK-8)")["cls"] == "C02"


# ---- reading the logs --------------------------------------------------------

def test_only_stamped_lines_count_because_the_log_also_quotes_itself(home):
    p = home / LOG
    p.parent.mkdir(parents=True)
    p.write_text(f"2026-12-19T01:00:00Z {REFUSED}\n2026-12-19T02:00:00Z picked ASK-1\n+ a diff that quotes: {REFUSED}\n"
                 f"2026-12-19T03:30:00Z {REFUSED}\n2026-12-19T03:00:00Z {REFUSED}\n2026-11-01T03:00:00Z {REFUSED}\n")
    seen, missing = pc.read_seen([CLS], T0)
    assert seen["C02"] == ["2026-12-19T01:00:00Z", "2026-12-19T03:30:00Z"] and missing == []


def test_c09_reads_a_held_checkout_and_is_silent_on_a_healthy_day(home):
    """Its one symptom line had printed once, on 2026-12-16, so the class was due to close
    while a checkout sat held (ASK-7953). `diverged` is the default ff row's standing answer for
    a client tree with its own commits, there on every tick, healthy or not: counted, the class
    could never close, and two planned fixes would have read as two failed ones. `unlanded` is a
    planned wait that ends by itself (ASK-7405). `rewritten` ends only when somebody compares two
    histories, so it counts."""
    c09 = next(c for c in pc.load_ledger() if c["id"] == "C09")
    log = home / ".local/state/kipi/kipi-system/logs/checkout-follow.out.log"
    log.parent.mkdir(parents=True)
    held = ["conflict 1, diverged 4, no-upstream 1, ok 11", "diverged 4, dirty-overlap 1, ok 11",
            "diverged 4, no-upstream 1, ok 12, staged 1", "busy-stuck 1, ok 16", "a-new-word 1, ok 16",
            "diverged 4, kept 1, ok 13", "ok 17, refresh-failed 1", "ok 16, unfinished 1",
            "ok 16, rewritten 1"]
    well = ["diverged 4, no-upstream 1, ok 12", "busy 1, diverged 4, no-upstream 1, ok 11", "ok 17",
            "delegated 1, diverged 4, missing 1, no-upstream 1, ok 10", "fetch-failed 1, ok 16",
            "no-upstream 1, ok 15, unlanded 1"]
    for text, n in [(t, 1) for t in held] + [(t, 0) for t in well]:
        log.write_text(f"2026-12-23T22:32:09Z tick: {text}\n")
        assert len(pc.read_seen([c09], at(0))[0]["C09"]) == n, text


def test_a_log_that_cannot_be_read_is_said(home):
    seen, missing = pc.read_seen([CLS], T0)
    assert seen["C02"] == [] and missing and LOG in missing[0]


# ---- the stop ----------------------------------------------------------------

def held_state(**extra):
    return {"at": pc.iso(at(31)), "seen": {"C02": [pc.iso(at(5)), pc.iso(at(30))]}, "unplaced": [], "missing_logs": [],
            "fixes": {"C02": [{"pr": "kipi-system#1285", "at": pc.iso(at(0))}, {"pr": "kipi-system#1366", "at": pc.iso(at(24))}]},
            "held": {"C02": pc.iso(at(31))}, **extra}


def ask(title=TITLE, **kw):
    kw.setdefault("state", held_state())
    return pc.stop_answer(title, now=at(32), classes=[CLS, OTHER], dirs=[], **kw)


def test_the_stop_names_what_starts_instead():
    ans = ask()
    assert ans["stop"] and ans["cls"] == "C02"
    assert "RCA first" in ans["why"] and CLS["question"] in ans["why"] and "packet C02" in ans["why"]


def test_what_is_not_a_third_patch_starts():
    assert not ask("Tidy the roster page")["stop"]
    assert not ask(files=["q-system/output/rca/rca-red-base-2026-12-19.md"])["stop"]
    assert ask(files=["q-system/output/rca/x.md", "scripts/a.sh"])["stop"]
    assert not ask(f'Revert "{TITLE}"')["stop"]
    assert not ask(started=at(20))["stop"]
    assert ask(started=at(31.5))["stop"]


def test_no_state_is_said_as_not_checked(home):
    ans = pc.stop_answer(TITLE, classes=[CLS])
    assert not ans["stop"] and "NOT CHECKED" in ans["why"]


# ---- the commit door, run as git runs it -------------------------------------

def git(repo, *a):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=repo, check=True, capture_output=True, text=True)


def own_tree(home):
    """The script with the shipped classes in a tree that holds no RCA. Run from this repo, the
    first RCA of the class these tests hold (C01, 2026-12-24) lifted the stop and turned them red."""
    script = home / "tree/q-system/.q-system/scripts" / SCRIPT.name
    if not script.exists():
        script.parent.mkdir(parents=True)
        shutil.copy(SCRIPT, script)
        shutil.copy(pc.LEDGER, script.parent.parent)
    return script


def commit_door(home, repo, msg):
    f = home / "MSG"
    f.write_text(msg)
    env = {**os.environ, "KIPI_CLASS_HOME": str(home), "KIPI_STATE_DIR": str(home / "state")}
    return subprocess.run([sys.executable, str(own_tree(home)), "commit-msg", str(f)], cwd=repo, env=env, capture_output=True, text=True)


def seed_live_class(home, cid="C01"):
    """Hold a shipped class through the state file that refresh writes."""
    now = datetime.now(timezone.utc)
    c = next(c for c in pc.load_ledger() if c["id"] == cid)
    title = "An approved head carries its approval (ASK-1)"
    # Printed every hour: the shipped ledger adds fixes at fixed dates, and with two prints one of
    # them fell inside the 1 h deploy lag before "60 hours ago", so main was red on 2026-12-23.
    st = {"at": pc.iso(now), "seen": {c["id"]: [pc.iso(now - timedelta(hours=h)) for h in range(72, 0, -1)]},
          "fixes": {c["id"]: [{"pr": f"kipi-system#{90000 + i}", "at": pc.iso(now - timedelta(hours=h))} for i, h in enumerate((70, 20))]},
          "unplaced": [], "missing_logs": [], "held": {c["id"]: pc.iso(now - timedelta(minutes=5))}}
    p = home / "state/problem-classes/state.json"
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps(st))
    return title


@pytest.mark.parametrize("where,rc", [("repo", 1), (".config/kipi/worktrees/ask-1", 0)])
def test_the_commit_door_refuses_a_session_and_never_a_paid_worker_build(home, where, rc):
    title = seed_live_class(home)
    repo = home / where
    repo.mkdir(parents=True)
    git(repo, "init", "-q")
    (repo / "a.sh").write_text("x\n")
    git(repo, "add", "a.sh")
    out = commit_door(home, repo, title + "\n")
    assert out.returncode == rc, out.stderr
    assert ("RCA first" in out.stderr) == bool(rc)
    assert commit_door(home, repo, "Tidy the roster page (ASK-1)\n").returncode == 0


# The message the gate refused on 2026-12-29, as the commit was to say it, and one of a real flaky test.
CALLED_FLAKY = "A check another workflow posted is no lost part, and a Mac test is not called flaky (ASK-3829)"
IS_FLAKY = "The flaky lane test waits for the real clock again (ASK-3829)"
OWN = "sana/ASK-3829-c4m-nightly-seen"


@pytest.mark.parametrize("branch,msg,rc", [
    (OWN, CALLED_FLAKY, 0),
    (OWN.lower(), CALLED_FLAKY, 0),
    ("sana/ASK-3829-c4p-exemption", CALLED_FLAKY, 1),
    ("sana/ASK-3829-c4p-exemption", IS_FLAKY, 1),
    ("sana/ask-3829", IS_FLAKY, 1),
    # An order whose id begins like the exempted one, or is the beginning of it, is another order.
    ("sana/ASK-3829-c4m-nightly", CALLED_FLAKY, 1),
    ("sana/ASK-3829-c4m-nightly-seen-2", CALLED_FLAKY, 1),
])
def test_an_exemption_of_one_order_holds_for_that_order_only(home, branch, msg, rc):
    seed_live_class(home, "C11")
    repo = home / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", branch)
    (repo / "a.sh").write_text("x\n")
    git(repo, "add", "a.sh")
    out = commit_door(home, repo, msg + "\n")
    assert out.returncode == rc, out.stderr
    assert ("RCA first: C11" in out.stderr) == bool(rc)
    if rc:
        assert "Add the order id of this branch" in out.stderr, "the refusal names the narrow entry first"


def test_a_merged_pr_is_exempt_by_its_branch_and_a_ticket_entry_still_holds_for_every_order():
    row = {"repo": "kipi-system", "title": TITLE + " (ASK-9)", "mergedAt": pc.iso(T0)}
    prs = [{**row, "number": 1, "headRefName": "sana/ASK-9-one"}, {**row, "number": 2, "headRefName": "sana/ASK-9-two"}]

    def placed(key):
        c = {**CLS, "match": {**CLS["match"], "not_tickets": {key: "a new page about it"}}}
        return [f["pr"] for f in pc.place_prs([c], prs)[0]["C02"]]
    assert placed("ASK-9-one") == ["kipi-system#2"]
    assert placed("ASK-9") == []
    # Naming the order in the title is no way in: the branch says whose work it is.
    prs[1]["title"] = TITLE + " after ASK-9-one"
    assert placed("ASK-9-one") == ["kipi-system#2"]
    assert placed("ASK-8") == ["kipi-system#1", "kipi-system#2"]


# ---- wiring and the shipped ledger -------------------------------------------

def test_refresh_writes_the_state_the_doors_read(home, monkeypatch):
    now = at(31)
    p = home / LOG
    p.parent.mkdir(parents=True)
    p.write_text("".join(f"{pc.iso(at(h))} {REFUSED}\n" for h in (5, 30)))
    monkeypatch.setattr(pc, "load_ledger", lambda *a: [CLS])
    prs = [{"repo": "kipi-system", "number": n, "title": TITLE, "body": "", "headRefName": "sana/ask-1", "mergedAt": pc.iso(at(h))}
           for n, h in ((1285, 0), (1366, 24))]
    monkeypatch.setattr(pc, "read_prs", lambda since: prs)
    monkeypatch.setattr(pc, "rca_dirs", lambda: [])
    state, judged = pc.refresh(now)
    assert judged["C02"]["state"] == "rca-required" and state["held"] == {"C02": pc.iso(now)}
    later, _ = pc.refresh(now + timedelta(hours=1))
    assert later["held"] == {"C02": pc.iso(now)}, "a hold keeps the time it was first said"
    assert "RCA FIRST" in pc.report([CLS], state, judged)
    assert pc.stop_answer(TITLE, now=at(32), classes=[CLS])["stop"]


def two_failed_patches(home, monkeypatch):
    p = home / LOG
    p.parent.mkdir(parents=True)
    p.write_text("".join(f"{pc.iso(at(h))} {REFUSED}\n" for h in (5, 30)))
    prs = [{"repo": "kipi-system", "number": n, "title": TITLE, "body": "", "headRefName": "", "mergedAt": pc.iso(at(h))}
           for n, h in ((1285, 0), (1366, 24))]
    monkeypatch.setattr(pc, "load_ledger", lambda *a: [CLS])
    monkeypatch.setattr(pc, "read_prs", lambda since: [x for x in prs if pc.parse_ts(x["mergedAt"]) >= since])
    monkeypatch.setattr(pc, "rca_dirs", lambda: [])
    assert pc.refresh(at(31))[1]["C02"]["state"] == "rca-required"
    return p


def test_lost_evidence_never_lifts_a_hold(home, monkeypatch):
    # PR #1485 r1: only an RCA lifts it, not a missing log, a rotated one, or age.
    log = two_failed_patches(home, monkeypatch)
    log.unlink()
    state, judged = pc.refresh(at(33))
    assert state["missing_logs"] and judged["C02"]["state"] == "rca-required"
    log.write_text(f"{pc.iso(at(33))} a fresh log\n")
    assert pc.refresh(at(34))[1]["C02"]["state"] == "rca-required"
    state, judged = pc.refresh(at(24 * 60))
    assert judged["C02"]["state"] == "rca-required" and state["held"]["C02"] == pc.iso(at(31))


def test_a_fix_on_the_lookback_day_is_kept_once(home, monkeypatch):
    # GitHub filters by day and LOOKBACK is to the second, so a PR merged earlier on the
    # boundary day came back from both and was added again on every refresh.
    two_failed_patches(home, monkeypatch)
    monkeypatch.setattr(pc, "read_prs", lambda since, read=pc.read_prs: read(since - timedelta(hours=12)))
    for h in (1, 2, 3):
        state, _ = pc.refresh(at(h) + pc.LOOKBACK)
    assert [f["pr"] for f in state["fixes"]["C02"]] == ["kipi-system#1285", "kipi-system#1366"]


def test_a_corrected_symptom_drops_the_old_sightings(home, monkeypatch):
    two_failed_patches(home, monkeypatch)
    fixed = {**CLS, "symptom": [{"log": LOG, "re": "a line that never prints"}]}
    monkeypatch.setattr(pc, "load_ledger", lambda *a: [fixed])
    assert pc.refresh(at(33))[1]["C02"]["state"] == "fixed-watching"


def test_an_unreadable_log_never_closes_a_class():
    st = {**held_state(), "seen": {"C02": []}, "held": {}}
    later = at(24 * 30)
    assert pc.judge_all([CLS], st, later, [])["C02"]["state"] == "closed"
    st["missing_logs"] = [f"{LOG}: No such file or directory"]
    assert pc.judge_all([CLS], st, later, [])["C02"]["state"] == "fixed-watching"


def test_the_pr_reader_asks_for_files_and_refuses_a_cut_off_page(monkeypatch):
    row = {"number": 1, "title": "Tidy", "body": "refused commit, red on clean main", "headRefName": "",
           "mergedAt": pc.iso(T0), "files": [{"path": "scripts/env-failure-lib.sh"}]}
    out = []

    def run(cmd, **kw):
        fields = cmd[cmd.index("--json") + 1].split(",")
        return subprocess.CompletedProcess(cmd, 0, json.dumps([{k: r[k] for k in fields} for r in out]), "")
    monkeypatch.setattr(pc.subprocess, "run", run)
    out[:] = [row]
    assert len(pc.place_prs([CLS], pc.read_prs(T0))[0]["C02"]) == len(pc.REPOS)
    out[:] = [row] * 1000
    with pytest.raises(pc.SourceError):
        pc.read_prs(T0)


def test_refresh_never_goes_live_from_a_test(monkeypatch):
    monkeypatch.delenv("KIPI_CLASS_HOME", raising=False)
    monkeypatch.setattr(pc, "load_ledger", lambda *a: pytest.fail("went on to the live read"))
    with pytest.raises(pc.SourceError):
        pc.refresh()


def test_the_doors_and_the_job_are_wired():
    assert "problem_classes.py commit-msg {1}" in (ROOT / "lefthook.yml").read_text()
    job = (ROOT / "q-system/.q-system/scripts/queue-throughput-watch.py").read_text()
    assert "        refresh_problem_classes()" in job and '"problem_classes.py"' in job


def test_the_shipped_ledger_is_whole():
    classes = pc.load_ledger()
    assert len({c["id"] for c in classes}) == len(classes) == 22
    for c in classes:
        assert c["question"].strip().endswith((".", "?")) and c["match"]["words"] and c["fixes"], c["id"]
        for s in c["symptom"]:
            pc.re.compile(s["re"])
    assert pc.MAX_PATCHES == 3


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
