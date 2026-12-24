"""The same step twice needs a new reason (ASK-7444-no-repeat).

The pass or fail is the replay of a real night: 2026-12-23 10 PM to 8 AM PT, 129 starts on 55
tickets. The fixture is that night's worker and dispatcher log and its review files, cut to the
line shapes the replay reads (ids, PR numbers, heads and verdict words, no text). RED on the old rule, which let every start
through and named no reason; GREEN on pick_reason.decide.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
import pick_reason  # noqa: E402
import starts_per_ticket as spt  # noqa: E402

NIGHT = HERE / "fixtures" / "pick-reason" / "night-2026-12-23.log"
SINCE, UNTIL = "2026-12-24T06:00:00Z", "2026-12-24T16:00:00Z"
LEDGER = SCRIPTS / "attempts-ledger.py"
# What the rule holds that night. Each was read by hand in the real log.
HELD = {
    ("ASK-7149", "07:05"), ("ASK-7845", "08:14"), ("ASK-7749", "09:19"),
    ("ASK-7845", "09:20"), ("ASK-7882", "09:22"), ("ASK-7913", "12:14"),
}
LADDER = {
    ("ASK-7743", "09:22"), ("ASK-7962", "10:41"),
}


def night():
    return spt.events(SINCE, UNTIL, str(NIGHT), os.devnull)


def replayed(decide=None):
    keep = pick_reason.decide
    if decide:
        pick_reason.decide = decide
    try:
        return spt.replay(night())
    finally:
        pick_reason.decide = keep


def test_the_fixture_is_the_night_that_was_measured():
    table = spt.runs(night())
    assert sum(len(r) for r in table.values()) == 129 and len(table) == 55
    assert len(table["ASK-7912"]) == len(table["ASK-7962"]) == 7 and len(table["ASK-7898"]) == 6


def the_night_passes(rows):
    """No start on a state its ticket's last run already had, and a reason on every repeat."""
    held = {(t, at[11:16]) for t, at, answer, _ in rows if answer == "hold"}
    ladder = {(t, at[11:16]) for t, at, answer, _ in rows if answer == "ladder"}
    named = all(why and why != "first start" for i, (t, _, answer, why) in enumerate(rows)
                if answer == "go" and t in {r[0] for r in rows[:i]})
    return held == HELD and ladder == LADDER and named


def test_the_replay_is_green_on_this_rule():
    rows = replayed()
    assert the_night_passes(rows), [r for r in rows if r[2] != "go"]
    assert sum(r[2] == "go" for r in rows) == 121


def test_the_replay_is_red_on_the_old_rule():
    rows = replayed(lambda last, now: ("go", ""))
    assert sum(r[2] == "go" for r in rows) == 129 and not the_night_passes(rows)


def test_a_review_the_worker_log_does_not_name_still_counts():
    """ASK-7913 at 12:34Z: a redrive had refused it at 12:32Z. The first replay held that start."""
    row = next(r for r in replayed() if r[0] == "ASK-7913" and r[1][11:16] == "12:34")
    assert row[2] == "go" and "REQUEST CHANGES" in row[3]


BASE = {"pr": "7", "head": "aaaa1111", "verdict": "REQUEST CHANGES@aaaa1111@t1", "conflict": "",
        "text": "x", "handoff": "", "at": 1000}


def ask(last=None, now=None, after=60):
    return pick_reason.decide(dict(BASE, **(last or {})), dict(BASE, at=1000 + after, **(now or {})))


def test_each_change_starts_it_again_and_is_named():
    for now, word in [({"verdict": "REQUEST CHANGES@bbbb2222@t2", "head": "bbbb2222"}, "REQUEST CHANGES at bbbb2222"),
                      ({"text": "y"}, "text changed"),
                      ({"handoff": "cap-ladder rung 2 (2)"}, "cap-ladder rung 2"),
                      ({"conflict": "aaaa1111"}, "does not merge"),
                      ({"pr": "", "head": ""}, "PR #7 is no longer")]:
        answer, why = ask(now=now)
        assert answer == "go" and word in why, (now, answer, why)
    assert ask(last={"parked": "needs-scope"})[0] == ask(last={"cleared": True})[0] == "go"
    assert ask(last={"pr": "", "verdict": ""}, now={"pr": "", "verdict": "", "head": "cccc3333"})[0] == "go"


def test_no_change_is_never_a_start_and_never_a_dead_end():
    assert ask()[0] == "ladder"
    assert ask(now={"head": "bbbb2222"})[0] == "hold"
    assert ask(now={"head": "bbbb2222"}, after=pick_reason.REVIEW_DUE_S)[0] == "ladder"


def test_a_halted_run_asks_again_and_a_wait_buys_one_run():
    answer, why = ask(last={"halted": True})
    assert answer == "go" and "no answer from the runner" in why
    assert ask(last={"waited": True}) == ("go", pick_reason.WAITED)
    assert ask(last={"waited": True, "retried": True})[0] == "ladder"


def test_the_pick_marks_the_one_more_run(tmp_path):
    path, seen = tmp_path / "attempts.json", tmp_path / "seen"
    seen.write_text("\taaaa1111\n")
    text = pick_reason.seen_state(str(seen), "the text", "", 5)
    path.write_text(json.dumps({"ASK-1": {"last_start": dict(text, waited=True)}}))
    cmd = [sys.executable, str(SCRIPTS / "pick_reason.py"), "pick", "--ledger", str(path), "--issue", "ASK-1",
           "--seen", str(seen), "--ladder-state", str(tmp_path / "none")]
    said = subprocess.run(cmd, input="the text", capture_output=True, text=True).stdout.splitlines()
    assert said[0] == "go|" + pick_reason.WAITED and json.loads(said[1])["retried"] is True


def ledger(path, *args):
    env = dict(os.environ, KIPI_NOTIFY="/usr/bin/true")
    out = subprocess.run([sys.executable, str(LEDGER), str(path), *args], capture_output=True, text=True, env=env)
    assert out.returncode in (0, 1), out.stderr
    return json.loads(path.read_text())["ASK-1"]


def test_the_ledger_remembers_how_the_last_start_ended(tmp_path):
    path = tmp_path / "attempts.json"
    start = json.dumps(BASE)
    ledger(path, "record-start", "ASK-1", start)
    assert ledger(path, "claim-flag", "ASK-1", "env_halt")["last_start"]["halted"] is True
    # converge.sh clears env_halt before the next run; the memory must outlive that.
    assert ledger(path, "clear-flag", "ASK-1", "env_halt")["last_start"]["halted"] is True
    # A refusal while the second runner is down is an answer, in both orders the worker writes.
    ledger(path, "record-start", "ASK-1", start)
    ledger(path, "claim-flag", "ASK-1", "env_halt")
    ended = ledger(path, "claim-flag", "ASK-1", "codex_outage_noted")["last_start"]
    assert "halted" not in ended and ended["waited"] is True
    ledger(path, "clear-flag", "ASK-1", "env_halt")
    assert "halted" not in ledger(path, "claim-flag", "ASK-1", "env_halt")["last_start"]
    # A budget given back is a decision to try again.
    ledger(path, "bump-attempt", "ASK-1", "why")
    assert ledger(path, "clear-flag", "ASK-1", "count")["last_start"] == {"cleared": True}


def test_the_state_is_what_next_actor_saw(tmp_path):
    record = tmp_path / "r.json"
    record.write_text(json.dumps({"head_sha": "aaaa1111", "ts": "t1"}))
    seen = tmp_path / "seen"
    seen.write_text("7\taaaa1111\t30\tAPPROVE\t%s\n" % record)
    state = pick_reason.seen_state(str(seen), "some text", "", 5)
    assert state["verdict"] == "APPROVE@aaaa1111@t1" and state["conflict"] == "aaaa1111" and state["text"]
    seen.write_text("\tbbbb2222\n")
    state = pick_reason.seen_state(str(seen), "", "", 5)
    assert (state["pr"], state["head"], state["verdict"], state["text"]) == ("", "bbbb2222", "", "")


def test_a_rung_and_a_red_check_are_hand_backs_and_their_bookkeeping_is_not(tmp_path):
    ladder = tmp_path / "state.json"
    ladder.write_text(json.dumps({"ASK-1": {"history": [{"rung": 1}, {"rung": 2}]}}))
    row = {"ci_redrive_abc": True, "ci_redrive_head_123": True, "ci_redrive_headrec_abc": True}
    assert pick_reason.handed_back(row, str(ladder), "ASK-1") == "cap-ladder rung 2 (2) and a red check (abc)"
    assert pick_reason.handed_back({}, str(tmp_path / "none"), "ASK-1") == ""
