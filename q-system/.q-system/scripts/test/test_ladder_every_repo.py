#!/usr/bin/env python3
"""The fourth round reaches every reviewed repository, and its silence is reported (ASK-3829).

Two scars of 2026-12-28. The ladder listed only repositories whose dispatch row is on, so a
change refused at the review cap in any other repository had no mover. And a ladder that was
paused, or disabled while still loaded, made no alert.
Run: python3 -m pytest -q q-system/.q-system/scripts/test/test_ladder_every_repo.py
"""
import importlib.util
import json
import os
import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
LADDER = "com.kipi.cap-ladder"
GUARD = """if grep -q old-client; then echo '{"permissionDecision":"deny"}'; fi\n"""


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def cl(tmp_path, monkeypatch):
    """cap-ladder.py on a home of its own: registry, records, state and guard are all here."""
    for name in ("TARGETS", "REVIEWS", "STATE", "RUNS", "FINISH_RUNS", "ATTEMPTS"):
        monkeypatch.delenv(f"CAP_LADDER_{name}", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("CAP_LADDER_NOW", "2026-12-28T12:00:00+00:00")
    monkeypatch.setenv("CAP_LADDER_GH", "/usr/bin/false")
    guard = tmp_path / ".claude/hooks/ps-archive-deny.sh"
    guard.parent.mkdir(parents=True)
    guard.write_text(GUARD)
    rows = []
    for name in ("plain", "old-client", "unread"):
        repo = tmp_path / name
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        subprocess.run(["git", "-C", str(repo), "remote", "add", "origin",
                        f"https://github.com/o/{name}.git"], check=True)
        rows.append({"name": name, "path": str(repo)})
    registry = tmp_path / "registry.json"
    registry.write_text(json.dumps({"skeleton": {"name": "home", "remote": "https://github.com/o/home.git"},
                                    "instances": rows}))
    monkeypatch.setenv("CAP_LADDER_REGISTRY", str(registry))
    reviews = tmp_path / ".config/kipi/pr-reviews"
    reviews.mkdir(parents=True)
    for name in ("o_plain__pr-4.refused.json", "o_old-client__pr-1.verdict.json", "o_no_row__pr-2.verdict.json"):
        (reviews / name).write_text("{}")
    return load("cl_every_repo", "cap-ladder.py")


def capped(cl, slug, n, ts="2026-12-27T01:00:00Z"):
    p = cl.REVIEWS / f"{slug.replace('/', '_')}__pr-{n}.verdict.json"
    p.write_text(json.dumps({"usable": True, "usable_round": 3, "verdict": "REQUEST CHANGES",
                             "head_sha": "h1", "ts": ts}))


def pr(n, branch="sana/ask-9", title="t"):
    return {"number": n, "headRefName": branch, "headRefOid": "h1", "title": title}


def test_a_refused_record_with_no_dispatch_row_is_a_target(cl, tmp_path):
    out = []
    got = {t["slug"]: t for t in cl.targets(out)}
    assert list(got) == ["o/home", "o/no_row", "o/plain"]      # "unread" has no record
    assert got["o/plain"] == {"slug": "o/plain", "project": "plain", "path": str(tmp_path / "plain"), "reviewed_only": True}
    assert "reviewed_only" not in got["o/home"]
    assert len(out) == 1 and "o/old-client" in out[0] and "RULE-2026-10-23-B" in out[0]


def test_a_guard_that_cannot_answer_leaves_the_repository_out(cl, tmp_path):
    (tmp_path / ".claude/hooks/ps-archive-deny.sh").write_text("exit 3\n")
    out = []
    assert [t["slug"] for t in cl.targets(out)] == ["o/home"]
    assert len(out) == 3
    cl.REGISTRY.unlink()                                       # no home row: nobody skips the guard
    assert cl.targets() == []


def test_what_no_rung_can_do_is_named(cl):
    for n in (5, 6, 7):
        capped(cl, "o/plain", n)
    listed = [("o/no_row", pr(2)), ("o/plain", pr(5, "kipi-sync/main", "carry ASK-1")),
              ("o/plain", pr(6, "feature", "a title")), ("o/plain", pr(7)),
              ("o/plain", pr(8, "kipi-sync/other"))]
    lines = cl.coverage_lines(cl.targets(), listed)
    assert "o/no_row, o/plain" in lines[0]
    assert any("o/no_row" in x and "local path" in x for x in lines)
    assert any("o/no_row" in x and "Linear project" in x for x in lines)
    sync = [x for x in lines if "o/plain#5" in x]
    assert len(sync) == 1 and "pr-owner.py" in sync[0]
    assert [x for x in lines if "o/plain#6" in x and "no ticket" in x]
    assert not [x for x in lines if "#7" in x or "#8" in x]
    assert cl.issue_of_pr("kipi-sync/main", "carry ASK-1") == ""


@pytest.mark.parametrize("branch", ["sana/ask-1", "sana/ask-1-own-files", ""], ids=["bare", "suffix", "no-pr"])
def test_no_worker_means_one_cause_and_never_a_close(tmp_path, branch):
    """The real script over 9 days, on the fake GitHub, Linear and Fable of test_cap_ladder.py."""
    world = load("ladder_world", "test/test_cap_ladder.py")
    lane = load("ladder_lane", "test/test_cap_ladder_suffix_lane.py")
    env = lane.suffix_world(world, str(tmp_path), [(10, branch)] if branch else [])
    env["CAP_LADDER_TARGETS"] = json.dumps([{"slug": "o/r", "project": "kipi-system", "path": "", "reviewed_only": True}])
    (tmp_path / "reviews/o_r__pr-10.verdict.json").write_text(json.dumps(
        {"usable": True, "usable_round": 3, "verdict": "REQUEST CHANGES"}))
    out = []
    for day in range(10, 19):
        if day == 14 or not branch:        # led() moves an open PR's head: a new head gets its own cause
            world.led(env, "record-capout", "ASK-1", "hit the 3-round cap still at 'REQUEST CHANGES' on PR #10")
        env["CAP_LADDER_NOW"] = f"2026-11-{day}T04:40:00+00:00"
        out.append(world.ladder(env, "--apply"))
    assert "rung 1 (rca) taken" in out[0] and "waits for a builder" in out[-1]
    taken = [x for x in "".join(out).splitlines() if "taken on its" in x]
    assert len(taken) == (2 if branch else 1) and all("rung 1 " in x for x in taken)
    assert not [x for x in world.log(env, "gh") if x[:2] == ["pr", "close"]]
    sync = world.log(env, "sync")
    assert not [x for x in sync if x[0] == "requeue"]
    assert [x for x in sync if x[0] == "progress" and "no worker enters o/r" in x[2]]
    # Held before the dispatch row went off: its event must not requeue the ticket either.
    (tmp_path / "reviews/o_r__pr-10.verdict.json").unlink()
    (tmp_path / "attempts.json").write_text("{}")
    state = Path(env["CAP_LADDER_STATE"])
    rows = json.loads(state.read_text())
    rows["ASK-1"].update(held=True, decision={}, snapshot={"desc_hash": "old"})
    state.write_text(json.dumps(rows))
    assert "no worker enters o/r" in world.ladder(env, "--apply")
    assert not [x for x in world.log(env, "sync") if x[0] == "requeue"]


def test_a_change_that_got_its_cause_gives_the_turn_to_the_next(tmp_path):
    world, lane = load("ladder_world", "test/test_cap_ladder.py"), load("ladder_lane", "test/test_cap_ladder_suffix_lane.py")
    env = lane.suffix_world(world, str(tmp_path), [(10, "sana/ask-1"), (11, "sana/ask-1-more")])
    (gh := tmp_path / "gh-world.json").write_text(gh.read_text().replace("a" * 40, "b" * 40).replace("b" * 40, "a" * 40, 1))   # a head each
    env["CAP_LADDER_TARGETS"] = json.dumps([{"slug": "o/r", "project": "kipi-system", "path": "", "reviewed_only": True}])
    for n in (10, 11):
        (tmp_path / f"reviews/o_r__pr-{n}.verdict.json").write_text('{"usable": true, "usable_round": 3, "verdict": "REQUEST CHANGES"}')
    assert ["this run works PR o/r#10" in world.ladder(env, "--apply") for _ in "ab"] == [True, False]


def test_a_capped_change_with_no_mover_for_a_day(cl, tmp_path, monkeypatch):
    prs = {"o/plain": [pr(4), pr(5), pr(6), pr(7), pr(8, "sana/ask-10")]}
    for n in (4, 5, 6, 8):
        capped(cl, "o/plain", n)
    capped(cl, "o/plain", 7, "2026-12-28T01:00:00Z")           # its last review is 11 hours old
    cl.STATE.parent.mkdir(parents=True)
    cl.STATE.write_text(json.dumps({
        "ASK-9": {"history": [{"pr": 5, "at": "2026-12-28T02:00:00+00:00", "sigs": ["reviewcap:o/plain#5"]}]},
        "ASK-10": {"held": True}}))                            # waits on a named, owned event
    cl.RUNS.write_text(json.dumps({"slug": "o/plain", "pr": 6, "at": "2026-12-28T03:00:00+00:00"}) + "\n")
    monkeypatch.setattr(cl, "open_prs", lambda slug: prs.get(slug, []))
    pushed = {"at": "2026-12-26T01:00:00Z"}
    monkeypatch.setattr(cl, "run", lambda argv, timeout=120: (0, pushed["at"]))
    rows, _ = cl.unmoved()
    assert [k for k, _ in rows] == ["o/plain#4"] and "35 hours" in rows[0][1]
    held = tmp_path / ".local/state/kipi/dispatch/plain/.kipi-no-dispatch"    # not started
    held.parent.mkdir(parents=True)
    held.write_text("")
    assert cl.unmoved()[0] == []
    held.unlink()
    pushed["at"] = "2026-12-28T11:00:00Z"                      # someone pushed an hour ago
    assert cl.unmoved()[0] == []


def test_a_repository_github_or_the_guard_did_not_answer_for_is_unread(cl, tmp_path, monkeypatch):
    assert cl.unmoved() == ([], {"o/home", "o/no_row", "o/plain"})
    monkeypatch.setattr(cl, "open_prs", lambda slug: [])
    (tmp_path / ".claude/hooks/ps-archive-deny.sh").unlink()
    assert cl.unmoved() == ([], {"o/no_row", "o/old-client", "o/plain"})


# --- the health job ----------------------------------------------------------

@pytest.fixture
def wd(tmp_path, monkeypatch):
    mod = load("wd_every_repo", "launchd-health-check.py")
    w = mod.world = {"status": ("ok", 0), "overrides": {}, "problems": [], "rows": [], "unread": set(), "sent": True,
                     "refused": (), "targets": [{"slug": "o/a", "project": "Alpha"}, {"slug": "o/b", "project": "Beta Two"},
                                                {"slug": "o/new", "project": ""}]}
    pings = mod.pings = []
    sent_to = mod.sent_to = []

    class Fake:
        read_overrides = staticmethod(lambda: w["overrides"])
        unmoved = staticmethod(lambda: (w["rows"], w["unread"]))
        targets = staticmethod(lambda: w["targets"])

    def ping(message, project=""):
        pings.append(message)
        sent_to.append(project)
        return w["sent"] and project not in w["refused"]
    monkeypatch.setattr(mod, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(mod, "job_status", lambda label: w["status"])
    monkeypatch.setattr(mod, "_intent_module", lambda: Fake)
    monkeypatch.setattr(mod, "_ladder", lambda: Fake, raising=False)
    monkeypatch.setattr(mod, "discover_problems", lambda: list(w["problems"]))
    monkeypatch.setattr(mod, "send_ping", ping)
    monkeypatch.setattr(mod, "file_linear_findings", lambda p, apply=True: {"created": 0, "existing": 0, "owed": 0})
    for name in ("run_intent_check", "publish_heartbeat_pauses", "close_recovered_tickets", "retire_legacy_alerts"):
        monkeypatch.setattr(mod, name, lambda *a, **k: None)
    monkeypatch.setattr(mod, "FAIL_PING_TTL_SECONDS", 0)       # a repeat would show at once
    return mod


@pytest.mark.parametrize("off", [
    {"overrides": {LADDER: "disabled"}},
    {"problems": [(LADDER, "paused", "paused on purpose")], "status": ("not_loaded", None)},
    {"problems": [(LADDER, "not_loaded", "installed but not running")], "status": ("not_loaded", None)},
    {"status": ("not_loaded", None)},
], ids=["disabled", "paused", "not-loaded", "no-plist"])
def test_the_ladder_off_alerts_once_per_state_change(wd, off):
    on = dict(wd.world)
    for _ in range(2):
        wd.run(False)
        assert wd.pings == []
        wd.world.update(off)
        wd.run(False)
        wd.run(False)
        assert len(wd.pings) == 1 and LADDER in wd.pings[0]
        wd.world.update(on)
        wd.pings.clear()


def test_stuck_changes_alert_once_also_with_the_ladder_off(wd):
    wd.world.update(status=("not_loaded", None), rows=[("o/a#1", "30 hours"), ("o/a#2", "40 hours")])
    wd.run(False)
    stuck = [m for m in wd.pings if "no-mover" in m]
    assert len(wd.pings) == 2 and len(stuck) == 1 and "o/a#1" in stuck[0] and "o/a#2" in stuck[0]
    wd.world["rows"] = wd.world["rows"] + [("o/c#3", "25 hours")]
    wd.run(False)
    assert len(wd.pings) == 3 and "o/c#3" in wd.pings[2] and "o/a#1" not in wd.pings[2]


def test_an_unread_repository_neither_forgets_nor_repeats(wd):
    wd.world["rows"] = [("o/a#1", "30 hours")]
    wd.run(False)
    wd.world.update(rows=[], unread={"o/a"})
    wd.run(False)
    wd.world.update(rows=[("o/a#1", "42 hours")], unread=set())
    wd.run(False)
    assert len(wd.pings) == 1


def test_an_alert_nobody_took_is_sent_again(wd):
    wd.world.update(rows=[("o/a#1", "30 hours")], sent=False)
    wd.run(False)
    wd.run(False)
    assert len(wd.pings) == 2


def test_a_check_that_could_not_look_says_so_once(wd, monkeypatch):
    def broken():
        raise RuntimeError("no gh")
    monkeypatch.setattr(wd, "_ladder", broken, raising=False)
    wd.run(False)
    wd.run(False)
    assert len(wd.pings) == 1 and "could not run" in wd.pings[0]


# --- a stuck change is filed in the project of its own repository (ASK-3829-c4p-mover) ---

TWO = [("o/a#1", "30 hours"), ("o/b#2", "40 hours"), ("o/a#3", "50 hours")]


def test_two_repositories_give_two_tickets_in_their_own_projects(wd):
    wd.world["rows"] = TWO
    wd.run(False)
    assert wd.sent_to == ["Alpha", "Beta Two"]
    alpha, beta = wd.pings
    assert "o/a#1" in alpha and "o/a#3" in alpha and "o/b#2" not in alpha
    assert "o/b#2" in beta and "o/a#" not in beta
    assert all("paused project keeps" in m for m in wd.pings)
    atl = load("atl_every_repo", "alert-to-linear.py")
    prints = {atl.fingerprint("[kipi-system] " + m) for m in wd.pings}
    assert len(prints) == 2, "one fingerprint would count the second project on the first one's ticket"


def test_a_repository_without_a_known_project_says_so(wd):
    wd.world["rows"] = [("o/new#7", "30 hours"), ("o/unlisted#8", "30 hours"), ("o/a#1", "30 hours")]
    wd.run(False)
    assert sorted(wd.sent_to) == ["", "Alpha"]
    lost = wd.pings[wd.sent_to.index("")]
    assert "o/new#7" in lost and "o/unlisted#8" in lost and "no Linear project is known" in lost
    assert "no Linear project" not in wd.pings[wd.sent_to.index("Alpha")]


def test_one_project_failing_does_not_lose_the_other(wd):
    wd.world.update(rows=TWO, refused=("Alpha",))
    wd.run(False)
    assert wd.sent_to == ["Alpha", "Beta Two"]
    wd.world["refused"] = ()
    wd.run(False)
    assert wd.sent_to == ["Alpha", "Beta Two", "Alpha"], "only the refused project is sent again"


def test_a_case_of_the_old_combined_ticket_is_not_filed_again(wd):
    wd.STATE_FILE.write_text(json.dumps({
        k: {"pinged_at": 1, "kind": "no_mover", "detail": d} for k, d in TWO}))
    wd.world["rows"] = TWO
    wd.run(False)
    assert wd.pings == []


def test_a_dry_run_shows_project_and_changes_per_ticket(wd, capsys):
    wd.STATE_FILE.write_text(json.dumps({"o/b#2": {"pinged_at": 1, "kind": "no_mover", "detail": "x"}}))
    wd.world["rows"] = TWO + [("o/new#7", "30 hours")]
    wd.run(True)
    lines = [x for x in capsys.readouterr().out.splitlines() if x.startswith("[dry] no-mover ticket")]
    assert len(lines) == 3 and wd.pings == []
    assert "Alpha" in lines[0] and "o/a#1" in lines[0] and "o/a#3" in lines[0] and "already told" not in lines[0]
    assert "Beta Two" in lines[1] and "o/b#2 (already told)" in lines[1]
    assert "no known project" in lines[2] and "o/new#7" in lines[2]


def test_send_ping_states_the_project_to_the_notifier_and_only_for_that_call(monkeypatch):
    mod = load("wd_send_project", "launchd-health-check.py")
    seen = []

    def send(message, notify=None):
        seen.append(os.environ.get("KIPI_ALERT_PROJECT"))
        return {"delivered": True}
    monkeypatch.setattr(mod, "notify_channel_configured", lambda: True)
    monkeypatch.setattr(mod, "_notify_sender", lambda: send)
    monkeypatch.setenv("KIPI_ALERT_PROJECT", "before")
    assert mod.send_ping("m", "Alpha") and mod.send_ping("m")
    monkeypatch.delenv("KIPI_ALERT_PROJECT")
    assert mod.send_ping("m", "Alpha") and mod.send_ping("m")
    assert seen == ["Alpha", "before", "Alpha", None]
