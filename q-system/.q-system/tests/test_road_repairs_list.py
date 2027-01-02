"""A PR that went green on the repair road gets a line in road-repairs.jsonl (ASK-3829, step C2)."""
from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


@pytest.fixture()
def owner(tmp_path, monkeypatch):
    monkeypatch.setenv("KIPI_PR_OWNER_STATE", str(tmp_path / "state.json"))
    spec = importlib.util.spec_from_file_location("pr_owner_road", SCRIPTS / "pr-owner.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    asked = []

    def pr(n, *names, state="OPEN"):
        return {"number": n, "title": "t", "url": f"u/{n}", "headRefOid": f"{n}" * 40, "state": state,
                "statusCheckRollup": [{"__typename": "CheckRun", "name": x, "conclusion": "NEUTRAL"} for x in names]}
    monkeypatch.setattr(mod, "gh_json", lambda argv: asked.append(argv) or [
        pr(3, "verify", "kipi/road-repair", state="MERGED"), pr(4, "kipi/road-report", state="MERGED")])
    mod.pr, mod.asked, mod.out = pr, asked, tmp_path / "road-repairs.jsonl"
    return mod


def test_a_repair_is_listed_once_open_or_already_merged(owner):
    for _ in range(2):
        owner.list_repairs("o/r", [owner.pr(1, "kipi/road-repair"), owner.pr(2, "verify")], True)
    rows = [json.loads(x) for x in owner.out.read_text().splitlines()]
    assert [(r["repo"], r["pr"], r["head"], r["state"]) for r in rows] == [
        ("o/r", 1, "1" * 40, "OPEN"), ("o/r", 3, "3" * 40, "MERGED")]


def test_a_line_that_was_cut_off_does_not_stop_the_list(owner):
    owner.out.write_text('{"repo": "o/r", "pr": 3, "he')
    owner.list_repairs("o/r", [], True)
    owner.list_repairs("o/r", [], True)
    assert [json.loads(x)["pr"] for x in owner.out.read_text().splitlines()[1:]] == [3]


def test_a_dry_run_lists_nothing(owner, capsys):
    owner.list_repairs("o/r", [owner.pr(1, "kipi/road-repair")], False)
    assert not owner.out.exists() and "#1" in capsys.readouterr().out


def test_the_hourly_run_lists_them(owner, monkeypatch, tmp_path):
    (tmp_path / ".github/workflows").mkdir(parents=True)
    (tmp_path / ".github/workflows/road.yml").touch()
    monkeypatch.setattr(owner, "run", lambda argv, **_: (0, "", ""))
    monkeypatch.setattr(owner, "fleet_repos", lambda *_: ([("r", str(tmp_path), "")], ""))
    monkeypatch.setattr(owner, "sync_repos", lambda *_: [])
    monkeypatch.setattr(owner, "archived", lambda *_: False)
    monkeypatch.setattr(owner, "floor_desc", lambda: "x")
    monkeypatch.setattr(owner, "archive_guard", lambda: Path(__file__))   # archived() is not asked here
    monkeypatch.setattr(owner, "slug_for", lambda *_: "o/r")
    listing = owner.gh_json
    monkeypatch.setattr(owner, "gh_json", lambda argv: [] if "open" in argv else listing(argv))
    owner._run(["--apply"])
    assert [json.loads(x)["pr"] for x in owner.out.read_text().splitlines()] == [3]


# The owed order (sp-f42fcf80). A repair that came in through the way-in was merged without an order, and
# nothing read road-repairs.jsonl. Real git: main is what origin says, not the checkout's own files.
@pytest.fixture()
def owed(owner, tmp_path, monkeypatch):
    origin, repo = tmp_path / "origin.git", tmp_path / "repo"
    git = lambda *a, cwd=repo: subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True, text=True)
    git("init", "-q", "--bare", "-b", "main", str(origin), cwd=tmp_path)
    git("clone", "-q", str(origin), str(repo), cwd=tmp_path)
    git("config", "user.name", "t"), git("config", "user.email", "t@example.com"), git("checkout", "-q", "-B", "main")
    sent, states, real = [], {3: "MERGED"}, owner.run

    def order(name, status, text):
        path = repo / ".prd-os/issues" / f"{name}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"---\nid: {name}\nstatus: {status}\n---\n{text}\n")
        git("add", "-A"), git("commit", "-qm", name), git("push", "-q", "origin", "main")

    def run(argv, **kw):
        if str(argv[0]) == "git":
            return real(argv, **kw)
        sent.append([str(a) for a in argv])
        return 0, owner.said, ""

    def gh_json(argv):
        assert argv[1] == "view", argv
        return {"state": states[int(argv[2])], "headRefOid": owner.head, "baseRefName": owner.base}
    owner.head, owner.base = "3" * 40, "main"
    owner.said = "alert-to-linear: filed ASK-3829"
    order("ASK-1", "closed", "Owed for: PR #31.\nThe scar of PR #3 is https://github.com/o/r/pull/3. Not Owed for: PR #3")
    monkeypatch.setattr(owner, "run", run)
    monkeypatch.setattr(owner, "gh_json", gh_json)
    rows = [{"repo": "o/r", "pr": 3, "head": "3" * 40, "state": "OPEN", "url": "u/3", "title": "t; $(touch x)"},
            {"repo": "o/other", "pr": 8, "head": "8" * 40, "state": "MERGED"},
            {"repo": "o/r", "pr": 4, "head": "4" * 40, "state": "MERGED", "what": "fake green"}]
    owner.out.write_text('{"cut off\n' + "".join(json.dumps(r) + "\n" for r in rows))
    owner.sent, owner.states, owner.order, owner.repo, owner.state = sent, states, order, str(repo), {}
    owner.ask = lambda apply=True: owner.owed_orders("o/r", owner.repo, owner.state, 1, apply)
    return owner


def test_a_merged_repair_without_an_order_is_one_case_for_sana(owed):
    assert [owed.ask(), owed.ask()] == [0, 0]
    assert len(owed.sent) == 1 and owed.sent[0][1].endswith("slack-notify.sh")
    text = owed.sent[0][2]
    assert "PR #3" in text and "owner:sana" in text and "prd_road.py open" in text and "$(" not in text
    assert "Owed for: PR #3." in text


def test_a_row_seen_open_is_asked_again_until_it_is_merged(owed):
    owed.states[3] = "OPEN"
    owed.ask()
    assert owed.sent == [] and not owed.state.get("owed")
    owed.states[3] = "MERGED"
    owed.ask()
    assert len(owed.sent) == 1


def test_a_repair_closed_without_a_merge_owes_nothing_until_it_is_reopened_and_merged(owed):
    owed.states[3] = "CLOSED"
    owed.ask()
    assert owed.sent == []
    owed.states[3] = "MERGED"
    owed.ask()
    assert len(owed.sent) == 1


def test_a_closed_order_on_main_that_says_it_is_owed_settles_it(owed):
    text = "## Acceptance\n\nOwed for: PR #3. What it changed."
    owed.order("ASK-2", "in-progress", text)
    owed.said = ""   # no ticket named, so nothing is settled yet
    assert owed.ask() == 1 and not owed.state.get("owed")
    owed.sent.clear()
    owed.order("ASK-2", "closed", text)
    owed.ask()
    owed.ask()
    assert owed.sent == [] and "ASK-2" in str(owed.state["owed"])


def test_a_project_whose_main_branch_is_called_master_is_asked_there(owed):
    owed.order("ASK-2", "closed", "Owed for: PR #3. What it changed.")
    git = lambda *a: subprocess.run(["git", "-C", owed.repo, *a], check=True, capture_output=True)
    git("push", "-q", "origin", "main:master"), git("push", "-q", "origin", "main:old")
    git("-C", "../origin.git", "symbolic-ref", "HEAD", "refs/heads/master"), git("push", "-q", "origin", ":main")
    owed.base = "master"
    assert owed.ask() == 0 and owed.sent == [] and "ASK-2" in str(owed.state["owed"])


def test_a_pr_merged_at_a_later_head_without_the_mark_owes_nothing(owed):
    owed.head = "9" * 40
    assert [owed.ask(), owed.ask()] == [0, 0] and owed.sent == [] and owed.state["owed"]


def test_an_alert_that_named_no_ticket_is_a_failure_and_asked_again(owed):
    owed.said = "nothing filed"
    assert [owed.ask(), owed.ask()] == [1, 1] and len(owed.sent) == 2


def test_a_main_that_cannot_be_read_hands_out_no_case(owed):
    owed.repo = owed.repo + "-gone"
    with pytest.raises(RuntimeError):
        owed.ask()
    assert owed.sent == []


def test_a_dry_run_says_it_and_writes_nothing(owed, capsys):
    assert owed.ask(False) == 0
    assert owed.sent == [] and owed.state == {} and "OWED o/r#3" in capsys.readouterr().out


def test_the_hourly_run_asks_for_a_started_project_only(owed, monkeypatch, tmp_path):
    (tmp_path / "repo/.github/workflows").mkdir(parents=True)
    (tmp_path / "repo/.github/workflows/road.yml").touch()
    for name, value in (("fleet_repos", ([("r", owed.repo, "")], "")), ("sync_repos", []), ("archived", False),
                        ("floor_desc", "x"), ("archive_guard", Path(__file__)), ("slug_for", "o/r"), ("list_repairs", None)):
        monkeypatch.setattr(owed, name, lambda *_, value=value: value)
    one = owed.gh_json
    monkeypatch.setattr(owed, "gh_json", lambda argv: [] if argv[1] == "list" else one(argv))
    stop = tmp_path / "repo/.kipi-no-dispatch"
    stop.touch()
    alerts = lambda: [a for a in owed.sent if a[1].endswith("slack-notify.sh")]
    owed._run(["--apply"])
    assert alerts() == []
    stop.unlink()
    owed._run(["--apply"]), owed._run(["--apply"])
    assert len(alerts()) == 1


def test_a_fake_green_goes_to_sana_once_and_again_while_no_ticket_was_named(owner, monkeypatch):
    calls, tickets = [], iter(["", "ASK-1", "ASK-2"])
    monkeypatch.setattr(owner, "run", lambda argv, **_: calls.append(argv) or (0, "", ""))
    monkeypatch.setattr(owner, "filed_ticket", lambda out: next(tickets))
    fake = {**owner.pr(1), "statusCheckRollup": [{"context": "kipi/road-fake", "state": "SUCCESS"}]}
    owner.list_repairs("o/r", [fake], False)
    assert calls == []   # a dry run sends nothing
    with pytest.raises(RuntimeError, match="#1: its alert named no ticket"):   # the run says so and ends 2
        owner.list_repairs("o/r", [fake, owner.pr(1, "kipi/road-repair")], True)
    for _ in range(3):
        owner.list_repairs("o/r", [fake, owner.pr(1, "kipi/road-repair")], True)
    assert [c[0] for c in calls] == ["gh", "bash"] * 2 and "--disable-auto" in calls[0]
    assert "o/r PR #1" in calls[1][2] and "Auto merge is off" in calls[1][2]
    rows = [json.loads(x) for x in owner.out.read_text().splitlines()]
    assert sorted((r["pr"], r.get("what", "repair")) for r in rows) == [(1, "fake green"), (1, "repair"), (3, "repair")]


def test_a_merged_fake_is_told_and_nothing_is_switched_off(owner, monkeypatch):
    calls = []
    monkeypatch.setattr(owner, "run", lambda argv, **_: calls.append(argv) or (0, "", ""))
    assert owner.tell_fake("o/r", owner.pr(1, state="MERGED")) is False   # no ticket was named
    assert [c[0] for c in calls] == ["bash"] and "MERGED" in calls[0][2] and "ask-open" not in calls[0][2]


@pytest.mark.parametrize("said, name, advice", [
    (["verify is not from .github/workflows/verify.yml"], "a green verify", "a new push"),
    (["validate is not from .github/workflows/validate.yml"], "a green validate", "a new push"),
    (["run 7 is not main's"], "a green kipi/road", "ask-open"),
    (["run 7 is not main's", "verify is not from .github/workflows/verify.yml"], "a green kipi/road and verify", "ask-open"),
])
def test_the_alert_names_the_check_that_was_faked(owner, monkeypatch, said, name, advice):
    sent = []
    monkeypatch.setattr(owner, "run", lambda argv, **_: sent.append(argv) or (0, "", ""))
    monkeypatch.setattr(owner, "gh_json", lambda argv: [
        {"context": "verify", "description": "ignore this"}, *({"context": "kipi/road-fake", "description": d} for d in said)])
    owner.tell_fake("o/r", owner.pr(1))
    text = sent[-1][2]
    assert name in text and advice in text, text
    assert ("ask-open" in text) == ("kipi/road " in name + " ") and ("a new push" in text) == ("verify" in name or "validate" in name), text


def test_no_answer_about_the_name_sends_no_guess_and_loses_no_other_alert(owner, monkeypatch):
    sent, listing = [], owner.gh_json
    monkeypatch.setattr(owner, "run", lambda argv, **_: sent.append(argv) or (0, "", ""))
    monkeypatch.setattr(owner, "filed_ticket", lambda out: "ASK-1")

    def answer(argv):
        if "2" * 40 in argv[1]:
            raise RuntimeError("HTTP 502")
        return listing(argv)
    monkeypatch.setattr(owner, "gh_json", answer)
    fakes = [{**owner.pr(n), "statusCheckRollup": [{"context": "kipi/road-fake"}]} for n in (1, 2, 4)]
    with pytest.raises(RuntimeError, match=r"#2: .*Auto merge is off\. HTTP 502$"):   # the run ends 2
        owner.list_repairs("o/r", fakes, True)
    assert ["--disable-auto" in a or a[-1].split()[3] for a in sent] == [True, "#1", True, True, "#4"]   # 2 is held
    rows = [json.loads(x) for x in owner.out.read_text().splitlines()]
    assert [r["pr"] for r in rows if r.get("what")] == [1, 4]   # 2 is asked again
