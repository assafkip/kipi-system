#!/usr/bin/env python3
"""Can a builder fix this line? The one decision, replayed on real lines (ASK-7789).

Founder, 2026-12-21, by voice: "I don't want any tickets. Created that can't work.
Uh, that no builder can fix. I don't understand why I would have those."

ticket-decision-lines.json holds the lines as their emitters wrote them: every
alert ticket opened from 2026-12-19 to 2026-12-22 that the gate can judge alone,
plus 30-day lines whose ticket ended in a pull request. Client names are replaced.
`want` is what each should have done, labelled by reading the ticket. On the gate
this replaced, 26 of the kipi lines labelled no-new-ticket opened one.
Chief's own part (its run records and job days) is tested in chief.
"""
from __future__ import annotations

import copy
import datetime as dt
import importlib.util
import json
import os
import re

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "..", "scripts")
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
REGISTRY = os.path.join(HERE, "..", "ticket-producers.json")
LINES = json.load(open(os.path.join(HERE, "ticket-decision-lines.json"), encoding="utf-8"))
LINE = {r["id"]: r["line"] for r in LINES}


def _load(name, file, base=SCRIPTS):
    spec = importlib.util.spec_from_file_location(name, os.path.join(base, file))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


gate = _load("etg_decision", "exec_ticket_gate.py")
a2l = _load("a2l_decision", "alert-to-linear.py")
tp = _load("tp_decision", "ticket_producers.py")
ut = _load("ut_decision", "useless_tickets.py")
FakeLinear = _load("t_a2l_decision", "test_alert_to_linear.py", HERE).FakeLinear


def _exempt(line):
    return a2l.budget_class(line) != "budgeted"


@pytest.fixture
def door(tmp_path, monkeypatch):
    """The alert door on a temp state dir, a fake Linear and a fake Chief."""
    monkeypatch.setattr(a2l, "_state_dir", lambda: str(tmp_path))
    monkeypatch.setenv("KIPI_LINEAR_QUEUE", str(tmp_path / "linear-queue.jsonl"))
    fake = FakeLinear()
    fake.said, fake.chief_rc = [], 0
    monkeypatch.setattr(a2l, "_load_linear", lambda: fake)

    def chief(*args):
        fake.said.append(args)
        return fake.chief_rc, "sent" if not fake.chief_rc else "send failed"
    monkeypatch.setattr(a2l, "_chief_alert", chief)
    fake.noise = lambda: (tmp_path / "noise.log").read_text() if (tmp_path / "noise.log").exists() else ""
    return fake


# --- every real line --------------------------------------------------------

def test_every_real_line_goes_where_it_should():
    seen, wrong = set(), []
    for r in LINES:
        d = gate.ticket_decision(r["line"], exempt=_exempt(r["line"]))
        repeat = d["key"] and d["key"] in seen
        opens = d["verdict"] == "file" and not repeat
        if d["verdict"] == "file" and d["key"]:
            seen.add(d["key"])
        reaches = opens or repeat
        if (r["want"] == "ticket" and not reaches) or (r["want"] == "no-new-ticket" and opens):
            wrong.append((r["id"], r["want"], d["verdict"], d["cause"]))
    assert not wrong, "\n".join(map(str, wrong))
    # A fixture that lost its rows would pass the loop above.
    assert sum(r["want"] == "no-new-ticket" for r in LINES) >= 50
    assert sum(r["want"] == "ticket" for r in LINES) >= 60


@pytest.mark.parametrize("tid,verdict", [
    ("ASK-7882", "founder"), ("ASK-5944", "log"), ("ASK-6891", "log"),
    ("ASK-7895", "log"), ("ASK-7893", "log"), ("ASK-7901", "log")])
def test_the_six_named_tickets_open_nothing_and_say_why(tid, verdict):
    d = gate.ticket_decision(LINE[tid], exempt=_exempt(LINE[tid]))
    assert d["verdict"] == verdict, d
    assert d["cause"].split(": ", 1)[1], d


@pytest.mark.parametrize("tid", ["ASK-7882", "ASK-7895", "ASK-7901"])
def test_a_refused_line_through_the_real_door_is_logged_with_its_cause(tid, door):
    code, said = a2l.file_alert(LINE[tid], now=1000.0)
    assert code == a2l.EXIT_OK and door.created == 0, said
    assert gate.BUILD_RULE_ID in door.noise()


def test_a_declared_defect_through_the_real_door_opens_one_ticket(door):
    line = next(r["line"] for r in LINES if r["want"] == "ticket" and r["door"] == "kipi" and not _exempt(r["line"]))
    code, said = a2l.file_alert(line, now=1000.0)
    assert door.created == 1, said


# --- the default ------------------------------------------------------------

def test_a_line_nobody_declared_and_naming_no_code_is_a_log_line():
    d = gate.ticket_decision("[kipi-system] new-watcher: something looks off today")
    assert (d["verdict"], d["family"]) == ("log", gate.UNDECLARED)


@pytest.mark.parametrize("tail", [
    "new_watcher.py returned 3", "ValueError: bad row", "fix: python3 -m chief.agent probe-cli"])
def test_an_undeclared_line_that_names_code_files(tail):
    assert gate.ticket_decision(f"[kipi-system] new-watcher: {tail}")["verdict"] == "file"


@pytest.mark.parametrize("tail", [
    "see /Users/x/.config/kipi/new-watcher.log", "PR #1011 is red", "commit e029c5e8", "HTTP 400 invalid_request_error"])
def test_a_place_to_look_is_not_a_thing_to_change(tail):
    assert gate.ticket_decision(f"[kipi-system] new-watcher: {tail}")["verdict"] == "log"


def test_the_exempt_class_files_and_an_alarm_quoting_it_does_not():
    assert gate.ticket_decision("[kipi-system] main is red on the full suite", exempt=True)["verdict"] == "file"
    # The same line logs when it is not exempt: a family never mutes a security alert.
    assert gate.ticket_decision(LINE["ASK-7901"], exempt=True)["verdict"] == "file"
    stall = next(r["line"] for r in LINES if "critical-stall" in r["line"])
    assert gate.ticket_decision(stall, exempt=True)["verdict"] == "log"


def test_an_unreadable_registry_files_and_says_so(tmp_path, capsys):
    bad = tmp_path / "ticket-producers.json"
    bad.write_text("{")
    d = gate.ticket_decision("--help", path=str(bad))
    assert d["verdict"] == "file" and "filing, not judged" in capsys.readouterr().err


def test_the_raw_line_comes_out_of_the_tickets_fence():
    line = LINE["ASK-7882"]
    assert gate.raw_line(a2l.title_for(line), a2l._alert_description(line, "f" * 16)) == line
    assert gate.raw_line("a title", "a session wrote this") == "a title"


# --- only he can clear it ---------------------------------------------------

def test_his_login_reaches_him_through_chief_and_opens_no_ticket(door):
    code, said = a2l.file_alert(LINE["ASK-7882"], now=1000.0)
    assert code == a2l.EXIT_OK and door.created == 0, said
    (args,) = door.said
    assert args[:3] == ("--key", "notebooklm-login", "--text")
    assert args[3] == "The daily podcast is paused: its NotebookLM login expired. To clear it, run: nlm login"


def test_a_line_to_him_that_did_not_land_is_a_failure_not_a_ticket(door):
    door.chief_rc = 1
    code, said = a2l.file_alert(LINE["ASK-7882"], now=1000.0)
    assert code == a2l.EXIT_FAILED and "NOT delivered" in said and door.created == 0


def test_a_test_can_never_message_him(monkeypatch):
    monkeypatch.delenv("KIPI_CHIEF_RUNTIME", raising=False)
    with pytest.raises(RuntimeError):
        a2l._chief_alert("--key", "k", "--text", "t")


def test_the_login_coming_back_clears_the_key(door):
    fam = next(f for f in json.load(open(REGISTRY))["families"] if f.get("clears"))
    back = next((r["line"] for r in LINES if re.search(fam["match"], r["line"], re.I | re.M)), None)
    if back is None:
        pytest.skip("no recovery line in the window")
    a2l.file_alert(back, now=1000.0)
    assert ("--clear", "--key", fam["clears"]) in door.said and door.created == 0


# --- news about a ticket that already has the work --------------------------

ATTACH = next(r["line"] for r in LINES if gate.ticket_decision(r["line"])["verdict"] == "attach")


def test_news_about_an_open_ticket_is_one_comment_on_it(door):
    before = door.comments
    code, said = a2l.file_alert(ATTACH, now=1000.0)
    assert door.created == 0 and "comment added" in said and a2l.ticket_named(said), said
    code, said = a2l.file_alert(ATTACH, now=1060.0)
    assert door.created == 0 and said.startswith("already on ASK-") and a2l.ticket_named(said), said
    assert not a2l._FILED_LINE.match(said), "no Linear call was made, so this may not start a drain"
    assert door.comments == before + 1


def test_news_about_a_closed_ticket_is_a_log_line(door):
    door.state_type = "completed"
    code, said = a2l.file_alert(ATTACH, now=1000.0)
    assert door.created == 0 and "is closed" in said and "is closed" in door.noise()


@pytest.mark.parametrize("tid", ["ASK-7492", "ASK-7809"])
def test_a_stuck_pr_with_no_ticket_is_logged_and_never_sent_with_a_null_id(tid, door):
    """PR #1479 second seat: the line's only ref is its own rule, "(ASK-6798)"."""
    d = gate.ticket_decision(LINE[tid])
    assert (d["verdict"], d["family"], d["ref"]) == ("log", "stall-sweep-no-ticket", None)
    code, said = a2l.file_alert(LINE[tid], now=1000.0)
    assert code == a2l.EXIT_OK and a2l.logged_by_rule(said) and door.noise(), said


def test_the_stuck_pr_sweep_starts_its_countdown_on_a_logged_line():
    sweep, answer = _load("sweep_decision", "stall-sweep.py"), {}
    pr = {"repo": "assafkip/x", "number": 2, "url": "u", "headRefName": "b", "title": "t", "body": ""}

    class P:
        returncode, stderr = 0, ""

        def __init__(self):
            self.stdout = answer["out"]
    run = lambda *a, **k: P()  # noqa: E731
    answer["out"] = "alert-to-linear: refused (no builder target, RULE-X), logged to /n: x\n"
    assert sweep.file_pr_line(pr, "no commit in 24h", run=run)[0] == "in noise.log"
    answer["out"] = "alert-to-linear: repeat #1 on ASK-7109 (comment added; opened no ticket): x\n"
    assert sweep.file_pr_line(pr, "no commit in 24h", run=run)[0] == "ASK-7109"
    answer["out"] = "alert-to-linear: suppressed (noise), x\n"
    assert sweep.file_pr_line(pr, "no commit in 24h", run=run)[0] == ""


# --- the registry lint ------------------------------------------------------

@pytest.mark.parametrize("change,says", [
    ({"match": "("}, "does not compile"),
    ({"verdict": "maybe"}, "verdict of file, log, attach or founder"),
    ({"from": "yesterday"}, "real ticket"),
    ({"verdict": "file", "builds": None}, "needs `builds`"),
    ({"verdict": "file", "builds": "q-system/.q-system/scripts/no-such.py"}, "does not exist"),
    ({"verdict": "log", "why": ""}, "needs `why`"),
    ({"verdict": "founder", "why": "x", "say": ""}, "founder needs"),
])
def test_a_family_that_cannot_be_acted_on_fails_the_lint(change, says):
    reg = json.load(open(REGISTRY, encoding="utf-8"))
    assert tp.lint(reg, ROOT) == []
    bad = copy.deepcopy(reg)
    bad["families"][0].update(change)
    assert says in "\n".join(tp.lint(bad, ROOT))


def test_two_families_with_one_id_fail_the_lint():
    reg = json.load(open(REGISTRY, encoding="utf-8"))
    reg["families"].append(copy.deepcopy(reg["families"][0]))
    assert "listed twice" in "\n".join(tp.lint(reg, ROOT))


# --- a useless ticket that did open -----------------------------------------

@pytest.fixture
def ledger(tmp_path, monkeypatch):
    monkeypatch.setenv(ut.LEDGER_ENV, str(tmp_path / "useless.jsonl"))
    monkeypatch.setenv(ut.NOISE_ENV, str(tmp_path / "noise.log"))
    return tmp_path


def _ticket(ident, line, **kw):
    fp = a2l.fingerprint(line)
    return {"identifier": ident, "title": a2l.title_for(line), "description": a2l._alert_description(line, fp),
            "createdAt": "2026-12-22T10:00:00.000Z", "canceledAt": "2026-12-22T18:00:00.000Z",
            "attachments": {"nodes": []}, "comments": {"nodes": []}, **kw}


class Board:
    """Answers the two queries and holds a state per ticket."""

    def __init__(self, issues):
        self.issues, self.state = issues, {i["identifier"]: "unstarted" for i in issues}

    def graphql(self, query, variables):
        if "id" in variables:
            t = self.state[variables["id"]]
            return {"issue": {"identifier": variables["id"], "state": {"name": t, "type": t}}}
        return {"issues": {"nodes": self.issues, "pageInfo": {"hasNextPage": False}}}


PR = {"nodes": [{"url": "https://github.com/x/y/pull/9"}]}
GOOD = next(r["line"] for r in LINES if r["want"] == "ticket" and r["door"] == "kipi")


def test_a_canceled_useless_ticket_is_recorded_once_with_its_producer(ledger):
    board = Board([_ticket("ASK-7895", LINE["ASK-7895"]), _ticket("ASK-1", GOOD),
                   _ticket("ASK-2", LINE["ASK-7901"], attachments=PR),
                   {**_ticket("ASK-3", "x"), "description": "a session wrote this"}])
    find = lambda line: "/x/kipi-system/q-system/.q-system/scripts/launchd-health-check.py"  # noqa: E731
    assert ut.ingest_closed(board, find=find) == 1
    assert ut.ingest_closed(board, find=find) == 0, "a second run must not count it again"
    (r,) = ut.read()
    assert (r["ticket"], r["action"]) == ("ASK-7895", "canceled")
    assert r["producer"].endswith("launchd-health-check.py") and r["cause"]


def test_one_ticket_that_cannot_be_judged_costs_no_other_row_and_is_not_silent(ledger):
    board = Board([_ticket("ASK-40", "x"), _ticket("ASK-41", LINE["ASK-7901"])])

    def judged(issue):
        if issue["identifier"] == "ASK-40":
            raise AttributeError("no attribute 'cause_key'")
        return ut.judge(issue, gate, a2l)
    note, found = ut.sync_closed(lambda: ut.ingest_closed(board, find=lambda line: "", judged=judged))
    assert [r["ticket"] for r in ut.read()] == ["ASK-41"]
    assert "1 canceled ticket(s) not judged, 1 recorded: ASK-40" in note
    assert len(found) == 1 and "ASK-40" in found[0]["body"] and gate.names_code(found[0]["title"])


def _not_judged_finding():
    def ingest():
        raise ut.NotJudged(["ASK-40 (AttributeError: no attribute 'cause_key')"], 1)
    (finding,) = ut.sync_closed(ingest)[1]
    return finding


@pytest.mark.parametrize("form", ["title", "title and body", "body"])
def test_the_not_judged_finding_opens_a_ticket_at_the_alert_door(form, door):
    """PR #1479 round 5, major: "ticket_decision() logs it as undeclared and opens no defect
    ticket". Read off the code by a seat with no tools, while the test above asserted only
    names_code(). This is the finding sync_closed() emits, sent through the real door."""
    f = _not_judged_finding()
    line = {"title": f["title"], "title and body": f"{f['title']}: {f['body']}", "body": f["body"]}[form]
    d = gate.ticket_decision(line)
    assert (d["verdict"], d["family"], d["builds"]) == ("file", "names-code", "named-in-line")
    code, said = a2l.file_alert(line, now=1000.0)
    assert (code, door.created) == (a2l.EXIT_OK, 1), said
    assert gate.UNDECLARED not in door.noise()


def test_the_same_finding_naming_no_file_is_what_round_5_described(door):
    """The control: take the file out of the title and the door does log it."""
    line = _not_judged_finding()["title"].replace("useless_tickets.py", "the ledger")
    a2l.file_alert(line, now=1000.0)
    assert door.created == 0 and gate.UNDECLARED in door.noise()


def test_the_not_judged_finding_passes_the_door_it_really_uses():
    """fleet-health-daily.py files it through ensure(), never through the alert door."""
    f = _not_judged_finding()
    assert gate.ensure(f["title"], f["body"], caller="fleet-health-daily.py", defect=True)


def test_cleanup_never_cancels_a_line_no_family_declares():
    line = ("[consulting] client-d: kipi-web/node_modules is absent and the repo has no CI, so the ~70 vitest "
            "and playwright gates registered in .prd-os/gates.jsonl cannot run (prd_runner gates run).")
    plan = ut.cleanup_plan([_ticket("ASK-7177", line), _ticket("ASK-7901", LINE["ASK-7901"])], set(),
                           lambda i: ut.judge(i, gate, a2l))
    assert [r["ticket"] for r in plan["cancel"]] == ["ASK-7901"]
    assert [(r["ticket"], r["kept"]) for r in plan["kept"]] == [("ASK-7177", "no family declares it")]


def test_the_not_judged_finding_does_not_change_with_the_write_count():
    def body(wrote):
        def ingest():
            raise ut.NotJudged(["ASK-40 (AttributeError: x)"], wrote)
        return ut.sync_closed(ingest)[1][0]["body"]
    assert body(3) == body(0) and "ASK-40" in body(0)


def test_a_linear_outage_is_a_note_and_never_a_finding(ledger):
    def down():
        raise TimeoutError("read timed out")
    note, found = ut.sync_closed(down)
    assert "not read this time" in note and found == []


def test_the_command_exits_1_when_the_count_is_short(ledger, monkeypatch, capsys):
    monkeypatch.setattr(ut, "sync_closed", lambda: ("1 canceled ticket(s) not judged", []))
    assert ut.main([]) == 1 and "not judged" in capsys.readouterr().out
    monkeypatch.setattr(ut, "sync_closed", lambda: ("", []))
    assert ut.main([]) == 0


def test_a_deployed_chief_one_merge_behind_still_judges_its_lines():
    class Old:
        @staticmethod
        def refusal(gate, title, body, now=None, root=None):
            return "machine-condition: x"
    j = ut.judge({"identifier": "ASK-1", "title": "Lifeguard: x", "description": "producer: chief-jobs"}, gate, a2l, Old)
    assert (j["verdict"], j["key"]) == ("log", None)


def test_the_ranking_counts_refused_lines_and_opened_tickets_together(ledger):
    now = dt.datetime.now(dt.timezone.utc)
    for i in range(3):
        ut.append(door="kipi", producer="kipi-system:s/a.sh", line=f"a {i}", cause="x", at=now)
    ut.append(door="kipi", producer="kipi-system:s/b.sh", line="b", cause="x", at=now, action="canceled", ticket="ASK-5")
    rows = {r["producer"]: r for r in ut.rank(ut.read(), 7)}
    assert set(rows) == {"kipi-system:s/a.sh", "kipi-system:s/b.sh"}


def test_an_undeclared_line_on_two_days_asks_its_emitter_to_declare_it(ledger):
    now = dt.datetime.now(dt.timezone.utc)
    cause = gate.ticket_decision("[x] new-watcher: something looks off")["cause"]
    ut.append(door="kipi", producer="kipi-system:s/new-watcher.sh", line="new-watcher: off", cause=cause, at=now)
    assert ut.findings(now=now) == [], "one day is not a pattern"
    ut.append(door="kipi", producer="kipi-system:s/new-watcher.sh", line="new-watcher: off", cause=cause,
              at=now - dt.timedelta(days=1, minutes=5))
    (f,) = ut.findings(now=now)
    assert "never declared" in f["title"] and "families" in f["body"] and "Done when" in f["body"]


# --- the cleanup ------------------------------------------------------------

def test_the_cleanup_takes_only_what_the_rule_refuses_and_nobody_holds():
    bad = LINE["ASK-7895"]
    issues = [_ticket("ASK-10", bad), _ticket("ASK-11", GOOD), _ticket("ASK-12", bad, attachments=PR),
              _ticket("ASK-13", bad), _ticket("ASK-14", bad, comments={"nodes": [{"user": {"app": False}}]}),
              _ticket("ASK-15", bad, comments={"nodes": [{"user": {"app": True}}, {"user": None}]})]
    plan = ut.cleanup_plan(issues, {"ASK-13"})
    assert [r["ticket"] for r in plan["cancel"]] == ["ASK-10", "ASK-15"]
    assert {r["ticket"]: r["kept"] for r in plan["kept"]} == {
        "ASK-12": "it has a PR", "ASK-13": "a lane is working it", "ASK-14": "it was commented on by hand"}
    assert all(r["cause"] and r["line"] and r["door"] == "kipi" for r in plan["cancel"])


def test_the_oldest_open_ticket_of_a_cause_stays():
    j = {"door": "chief", "line": "x", "cause": "", "verdict": "file", "key": "plugin-dir"}
    issues = [_ticket("ASK-21", "x", createdAt="2026-12-22T11:00:00Z"), _ticket("ASK-20", "x", createdAt="2026-12-21T11:00:00Z")]
    plan = ut.cleanup_plan(issues, set(), judged=lambda i: j)
    assert [r["ticket"] for r in plan["cancel"]] == ["ASK-21"] and "ASK-20" in plan["cancel"][0]["cause"]


def test_apply_closes_the_saved_list_reads_it_back_and_can_run_again(capsys):
    issues = [_ticket("ASK-30", "x"), _ticket("ASK-31", "y"), _ticket("ASK-32", "z")]
    board, closed = Board(issues), []

    def close(ticket, why):
        closed.append((ticket, why))
        if ticket == "ASK-31":
            return "REFUSED: ASK-31 is started"
        board.state[ticket] = "canceled"
        return ""
    plan = {"cancel": [{"ticket": t, "cause": "c1", "line": "l1"} for t in ("ASK-30", "ASK-31")], "kept": []}
    assert ut.cleanup_apply(plan, board, close) == 1
    assert "1 of 2 read back closed; still open: ASK-31" in capsys.readouterr().out
    assert "c1" in closed[0][1] and gate.BUILD_RULE_ID in closed[0][1]
    closed.clear()
    board.state["ASK-31"] = "canceled"
    assert ut.cleanup_apply(plan, board, close) == 0 and closed == [] and board.state["ASK-32"] == "unstarted"


# --- the door's answer, and every script that reads it ----------------------
# PR #1479 took three rounds because each fix changed these words and a reader took
# the new ones for a different fact. One table: each answer, driven through the real
# door, against every reader. consulting's failure_notice.py is not in this checkout,
# so its pattern is copied (q-consult/pipeline/failure_notice.py file_ticket).

FAILURE_NOTICE = re.compile(r"(?:filed|on)\s+([A-Z]{2,10}-\d+)")
WORK = "[kipi-system] kipi dispatch: could not launch, so NO work is happening"


def _answer(door, name):
    if name == "filed":
        return a2l.file_alert(WORK, now=1000.0)
    if name == "repeat":
        a2l.file_alert(WORK, now=1000.0)
        door.calls.clear()
        return a2l.file_alert(WORK, now=1060.0)
    if name == "attached":
        return a2l.file_alert(ATTACH, now=1000.0)
    if name == "already on":
        a2l.file_alert(ATTACH, now=1000.0)
        door.calls.clear()
        return a2l.file_alert(ATTACH, now=1060.0)
    if name == "attach, ticket closed":
        door.state_type = "completed"
        return a2l.file_alert(ATTACH, now=1000.0)
    if name == "attach, Linear down":
        def down(*a, **k):
            raise TimeoutError("read timed out")
        door.graphql = down
        return a2l.file_alert(ATTACH, now=1000.0)
    if name == "logged":
        return a2l.file_alert(LINE["ASK-7895"], now=1000.0)
    if name == "told him":
        return a2l.file_alert(LINE["ASK-7882"], now=1000.0)
    door.chief_rc = 1
    return a2l.file_alert(LINE["ASK-7882"], now=1000.0)


#: answer -> (exit 0, names a ticket, proves Linear answered, stall-sweep has a record)
ANSWERS = {
    "filed": (True, True, True, True),
    "repeat": (True, True, True, True),
    "attached": (True, True, True, True),
    "already on": (True, True, False, True),
    "attach, ticket closed": (True, False, False, True),
    "attach, Linear down": (False, False, False, False),
    "logged": (True, False, False, True),
    "told him": (True, False, False, False),
    "he was not told": (False, False, False, False),
}


@pytest.mark.parametrize("name", list(ANSWERS))
def test_every_reader_takes_the_same_fact_from_each_answer(name, door):
    ok, ticket, linear, record = ANSWERS[name]
    code, said = _answer(door, name)
    out = f"alert-to-linear: {said}\n"
    assert (code == a2l.EXIT_OK) is ok, said
    # The proof of an answering Linear is a call this run made, never the words alone.
    assert bool(a2l._FILED_LINE.match(said)) is linear, said
    assert not linear or door.calls, "the words claim a Linear call that was not made"
    named = a2l.ticket_named(said)
    assert bool(named) is ticket, said

    ladder = _load("ladder_answers", "cap-ladder.py").FLEET_REPLY_RE.search(out)
    assert (ladder.group(2) if ladder else "") == named
    owner = _load("owner_answers", "pr-owner.py").filed_ticket(out)
    assert owner == named
    # It ignores the exit code, so a failed line that quotes the alert can still match
    # on the alert's own words. Only the door's words are pinned here.
    notice = FAILURE_NOTICE.search(out.replace(ATTACH, "").replace(a2l.title_for(ATTACH), ""))
    assert (notice.group(1) if notice else "") == named, "failure_notice.py would record a ticket"

    class P:
        returncode, stdout, stderr = code, out, ""
    sweep = _load("sweep_answers", "stall-sweep.py")
    pr = {"repo": "a/x", "number": 2, "url": "u", "headRefName": "b", "title": "t", "body": ""}
    assert bool(sweep.file_pr_line(pr, "no commit in 24h", run=lambda *a, **k: P())[0]) is record


def test_the_spillover_reader_is_never_shown_a_new_answer():
    """spillover-linear-check.py calls any other wording a failed filing and retries it daily."""
    line = "[kipi-system] spillover sp-0a1b2c3d (major, source ASK-1): a thing is wrong in no named file"
    d = a2l.decision(line)
    assert d["verdict"] in ("file",) or d["refused"].startswith(("not a failure", "no consumer")), d


@pytest.mark.parametrize("name", ["already on", "logged", "told him"])
def test_a_queued_line_the_rule_answers_leaves_the_queue(name, door, monkeypatch):
    line = {"already on": ATTACH, "logged": LINE["ASK-7895"], "told him": LINE["ASK-7882"]}[name]
    if name == "already on":
        a2l.file_alert(line, now=1000.0)
    a2l._queue_for_retry(line, a2l.fingerprint(line), "HTTP 500")
    ((ok, said),) = a2l.drain_queued_alerts(now=1060.0)
    ops = [o["op"] for o in a2l._load_queue().read_ops()]
    assert ok and ops == ["add", "drain"], (said, ops)
    assert a2l._drained_identifier(a2l.fingerprint(line)) is None


def test_an_attach_during_an_outage_is_queued_and_lands_when_linear_is_back(door):
    real = door.graphql
    _answer(door, "attach, Linear down")
    assert [o["op"] for o in a2l._load_queue().read_ops()] == ["add"]
    door.graphql = real
    ((ok, said),) = a2l.drain_queued_alerts(now=1060.0)
    assert ok and "comment added" in said and door.comments == 1 and door.created == 0


# Callers that read exit 0 as "filed" and say so: the card tells the founder "Sent to
# Sana", the triage dead-man exits green. A line of theirs that is only logged is lost.
@pytest.mark.parametrize("line", [
    "triage-liveness (ASK-3816): linear-alert-triage is stale. Consumer: Sana. Last row: None. A pass that writes 0 "
    "decisions on a non-empty queue is an outage, not a quiet night.",
    "base44 board: the founder moved deal acme to Parked (tap 12). Parked holds several registry stages, so the board "
    "cannot pick one. Set the stage with registry_writer, then answer the card.",
    "voice-scope: example.com took typed text on 4 days (300 words, no receipt). It is in neither list of "
    "q-consult/config/voice-scope.json. Classify it as lookup or outbound. ASK-6173",
    "attempts ledger refused (corrupt): every attempt count, cap and once-only flag write is refused until it is fixed "
    "(ASK-4143). linear-alert-triage.py takes this ticket. Fix: repair the JSON in place.",
    "main is RED on the full suite: validate schedule run 7 on 0a1b2c3d: failure (u). Owner: Sana; fix it first.",
    "post-watch FAILED (exit 1). See ~/.local/state/kipi/consulting/logs/ask-post-watch.err",
    "state-commit died (exit 1) before its own report. See ~/.local/state/kipi/consulting/logs/ask-state-commit.err.",
    "problem-bank COVERAGE MISSING: reddit",
    "delivery-watch: RECONCILER CRASHED (KeyError: x), the delivery registry is BLIND; no channel is being checked",
    "auto-commit could not commit in /x: 'chore' was refused: hook.",
    "Daily podcast (2026-12-22): video selftest failed. Check the log.",
    "A LinkedIn post did not go out. It was due 09:00 PT.",
    "publer-calendar: 3 calendar event(s) failed 5 times and were dropped; first error: 422",
])
def test_a_caller_that_trusts_exit_0_gets_a_ticket(line):
    d = gate.ticket_decision(line, exempt=_exempt(line))
    assert d["verdict"] == "file", d


@pytest.mark.parametrize("line", [
    LINE["ASK-7856"],
    "kipi worker: the attempts ledger at /x is not answering (exit 5, first seen on ASK-7613/flag). Do: fix it.",
    "kipi worker: dispatch HALTED on ASK-7613: the claim check refuses every commit. No attempts were charged.",
    "converge ASK-7613: the attempts file cannot be read -- the retry cap is not enforceable until it is fixed",
    "converge ASK-7613: hit 3-round cap, still REQUEST CHANGES, and the cap-out could NOT be recorded in /x, so "
    "cap-ladder.py cannot see it. linear-alert-triage.py takes this ticket; the fix is the ledger write."])
def test_a_machine_wide_fault_is_not_a_comment_on_the_ticket_it_happened_to_name(line):
    d = gate.ticket_decision(line, exempt=_exempt(line))
    assert (d["verdict"], d["ref"]) == ("file", None), d


# --- the launchd summary opens nothing because each job has its own ticket --

def test_a_failing_job_keeps_one_ticket_and_a_new_one_gets_its_own(tmp_path, monkeypatch):
    """PR #1479 review r4: the summary is logged even when it says "[NOT filed to
    Linear: N]". True, and nothing is lost: every run files every failing job, not
    only the due ones, and the key is the job. The real watchdog and the real filer."""
    monkeypatch.setenv("HOME", str(tmp_path))
    dog = _load("dog_decision", "launchd-health-check.py")
    health = dog._fleet_health()
    down, board, made = [True], {}, []

    class Linear:
        ISSUE_CREATE, ISSUE_UPDATE, COMMENT_CREATE = "create", "update", "comment"

        def fetch_remote_state(self, *a):
            if down[0]:
                raise TimeoutError("read timed out")
            return "team-1", None, board

        def read_ledger(self):
            return {}

        def append_ledger(self, rows):
            pass

        def graphql(self, query, variables):
            assert query == "create", query
            made.append(variables["input"])
            return {"issueCreate": {"issue": {"id": f"i{len(made)}", "identifier": f"ASK-{len(made)}", "url": "u"}}}

    real = health.file_findings
    monkeypatch.setattr(health, "file_findings", lambda f, **k: real(f, linear=Linear(), **k))

    def run(*labels):
        before = len(made)
        out = dog.file_linear_findings([(x, "failing", "exit 1") for x in labels])
        for f in dog.linear_findings([(x, "failing", "exit 1") for x in labels]):
            if len(made) > before or f["key"] in board:
                board.setdefault(f["key"], {
                    "linear_id": "i", "identifier": "ASK-1", "state_type": "unstarted", "title": f["title"],
                    "description": health.issue_description(f["key"], f, filer="launchd-health-check.py")})
        return len(made) - before, dog.unfiled_count(out)

    summary = "[kipi-system] launchd watchdog: 1 job issue(s) -- com.example.worker (exit 1) [NOT filed to Linear: 1]"
    assert gate.ticket_decision(summary)["family"] == "launchd-summary"
    assert run("com.example.worker") == (0, 1), "Linear is down: nothing lands, and the count says so"
    down[0] = False
    assert run("com.example.worker") == (1, 0), "the next run files the job the summary only counted"
    assert run("com.example.worker") == (0, 0), "still failing: no second ticket"
    assert run("com.example.worker", "com.example.other") == (1, 0), "a new failure gets its own"


# --- one cause is one ticket, at the door and not only in the replay above ---

def _lines_by_cause():
    by = {}
    for r in LINES:
        d = gate.ticket_decision(r["line"], exempt=_exempt(r["line"]))
        if d["verdict"] == "file" and d["key"]:
            by.setdefault(d["key"], []).append(r["line"])
    return {k: v for k, v in by.items() if len({a2l.fingerprint(x) for x in v}) > 1}


BY_CAUSE = _lines_by_cause()


def test_keyed_file_families_share_one_ticket(door):
    """PR #1479 round 6, major, its own reproducer: it opened two."""
    first = a2l.file_alert(LINE["ASK-7849"], now=1000.0)
    second = a2l.file_alert(LINE["ASK-7856"], now=1060.0)
    assert door.created == 1, (first, second)
    assert a2l.ticket_named(second[1]) == a2l.ticket_named(first[1])


@pytest.mark.parametrize("key", sorted(BY_CAUSE))
def test_every_line_of_a_cause_reaches_its_one_ticket(key, door):
    for n, line in enumerate(BY_CAUSE[key]):
        code, said = a2l.file_alert(line, now=1000.0 + n)
        assert code == a2l.EXIT_OK and a2l.ticket_named(said), said
    assert door.created == 1


def test_a_second_line_puts_its_text_on_the_ticket_once(door):
    a2l.file_alert(LINE["ASK-7849"], now=1000.0)
    said = [a2l.file_alert(LINE["ASK-7856"], now=t)[1] for t in (1060.0, 1120.0)]
    assert "(commented)" in said[0] and "(counted)" in said[1]


def test_a_ticket_opened_under_the_lines_shape_is_found_by_its_cause(door):
    """ASK-7849 is open today, on record under its own shape: no duplicate on deploy day."""
    line = LINE["ASK-7849"]
    a2l._write_state(a2l.fingerprint(line), {"issue_id": "uuid-1", "identifier": "ASK-7849", "count": 1,
                                              "first_at": 1.0, "last_comment_at": 1.0})
    assert a2l.file_alert(line, now=1000.0)[1].startswith("repeat #2 on ASK-7849")
    assert door.created == 0


def test_a_line_with_no_cause_key_keeps_its_own_ticket(door):
    for said in ("the feed is short", "the index will not build"):
        a2l.file_alert(f"[kipi-system] new-watcher: {said}, new_watcher.py returned 3", now=1000.0)
    assert door.created == 2
