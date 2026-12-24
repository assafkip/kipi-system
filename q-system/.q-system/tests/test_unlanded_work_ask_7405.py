"""ASK-7405: work on shared files merged in a project goes back to kipi-system as its own ticket.
Throwaway repos and a fake Linear only."""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
ENV.update(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
SHARED = "q-system/.q-system/scripts/a.py"
LESSON = "q-system/lessons/l.md"


def _load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_") + "_ut", SCRIPTS / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


uw, route = _load("unlanded-work"), _load("linear-route")


def git(repo, *a):
    return subprocess.run(["git", "-C", str(repo), *a], env=ENV, check=True, capture_output=True, text=True).stdout.strip()


def commit(repo, files, subject):
    for f, body in files.items():
        p = repo / f
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", subject)
    return git(repo, "rev-parse", "HEAD")


class Linear:
    """linear-sync.py's surface this script uses. Tickets are what Linear would hold."""
    ISSUE_UPDATE = "issueUpdate"

    def __init__(self, **tickets):
        self.tickets, self.writes = tickets, []

    def reopen_state_id(self, team):
        return "backlog-id"

    def _comment(self, issue_id, body):
        self.writes.append(("comment", issue_id, body))
        self.tickets[issue_id.upper().replace("ID-", "ASK-")]["comments"]["nodes"].append({"id": "c", "body": body})
        return True

    def graphql(self, query, v):
        if "states(filter" in query:
            return {"team": {"states": {"nodes": [{"id": "review", "position": 9}, {"id": "progress", "position": 2}]}}}
        if "projects(filter" in query:
            return {"team": {"projects": {"nodes": [{"id": "kipi-id"}]}}, "issueLabels": {"nodes": [{"id": "l-owner:sana"}]}}
        if query == self.ISSUE_UPDATE:
            self.writes.append(("update", v["id"], v["input"]))
            t = self.tickets[v["id"].replace("id-", "ASK-")]
            if "projectId" in v["input"]:
                t.update(description=v["input"]["description"], project={"name": "kipi-system"})
            t["state"] = {"type": "started" if v["input"]["stateId"] == "progress" else "backlog"}
            return {"issueUpdate": {"success": True}}
        t = self.tickets.get(v["id"])
        return {"issue": t and dict(t, **{name: {"nodes": [c for c in t["comments"]["nodes"] if v[word] in c["body"]]}
                                          for name, word in (("comments", "key"), ("cancels", "cancel"), ("notes", "short")) if word in v})}


def ticket(n, state="completed", project="Some Project", description="What broke.\n\nRepo: some-project\n",
           labels=(), repeats=None):
    return {"id": f"id-{n}", "identifier": f"ASK-{n}", "state": {"type": state}, "team": {"id": "team"},
            "project": {"name": project}, "description": description, "comments": {"nodes": []},
            "labels": {"nodes": [{"id": "l-" + n, "name": n} for n in labels]},
            "relations": {"nodes": [{"type": "duplicate", "relatedIssue": {"identifier": repeats}}] if repeats else []}}


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("KIPI_STATE_DIR", str(tmp_path / "state"))   # never the live worker trees
    sk, remote, inst = tmp_path / "sk", tmp_path / "remote", tmp_path / "inst"
    for r in (sk, remote):
        r.mkdir()
        git(r, "init", "-q", "-b", "main")
        commit(r, {SHARED: "one\n", LESSON: "one\n"}, "start")
    (sk / "kipi-update-shipped-blobs.py").write_text("")
    subprocess.run(["git", "clone", "-q", str(remote), str(inst)], env=ENV, check=True)
    reg = tmp_path / "registry.json"
    reg.write_text(json.dumps({"instances": [{"name": "kipi-system", "path": str(sk)}, {"name": "inst", "path": str(inst)}]}))

    class W:
        skeleton, project, checkout = sk, remote, inst

        def run(self, linear, *args):
            return uw.main(["--registry", str(reg), "--skeleton", str(sk), "--json", *args], sync=linear, route=route)

    return W()


def rows(capsys):
    return json.loads(capsys.readouterr().out)


def test_merged_work_reopens_its_ticket_in_kipi_system_once(world, capsys):
    sha = commit(world.project, {SHARED: "better\n"}, "A better check (ASK-9001) (#12)")
    linear = Linear(**{"ASK-9001": ticket(9001)})
    assert world.run(linear) == 0
    assert [(r["what"], r["files"]) for r in rows(capsys)["rows"]] == [("reopen", [SHARED])]
    assert linear.writes == []                                  # a report writes nothing
    assert world.run(linear, "--apply") == 0
    (_, _, change), = linear.writes
    assert (change["projectId"], change["stateId"]) == ("kipi-id", "backlog-id")
    assert f"--show {sha[:12]}" in change["description"] and SHARED in change["description"]
    assert "live check" not in change["description"]             # this ticket had none open
    assert "Repo: kipi-system" in change["description"] and "Repo: some-project" not in change["description"]
    rows(capsys)
    world.run(linear, "--apply")
    assert len(linear.writes) == 1 and rows(capsys)["rows"][0]["what"] == "waits"


@pytest.mark.parametrize("subject, what", [
    ("Carry it, a little different (ASK-9001) (#77)", "landed"),
    ("Something else on that file (ASK-90012) (#78)", "rca"),        # a longer number is another ticket
])
def test_a_corrected_carry_counts_once_the_ticket_was_sent_with_the_work(world, capsys, monkeypatch, subject, what):
    """The project keeps its own bytes until the next sync, so bytes would say "lost" for good."""
    linear = _sent_and_closed(world, capsys, "completed")
    _later(monkeypatch, 10)
    commit(world.skeleton, {SHARED: "better, for every project\n"}, subject)
    world.run(linear)
    assert [r["what"] for r in rows(capsys)["rows"]] == [what]
    assert len(released(world, capsys, linear, SHARED)[1]) == (what == "landed")


def test_a_corrected_carry_that_names_the_commit_needs_no_ticket(world, capsys):
    sha = commit(world.project, {SHARED: "better\n"}, "x (ASK-9001)")
    commit(world.skeleton, {SHARED: "better, for every project\n"}, f"Carry {sha[:12]}")
    world.run(Linear())
    assert rows(capsys)["rows"] == []
    assert released(world, capsys, Linear(), SHARED) == (0, [f"{sha}\t{SHARED}"])


@pytest.mark.parametrize("state, project, what", [
    ("started", "Some Project", "waits"),
    ("backlog", "kipi-system", "waits"),
    ("backlog", "Some Project", "waits"),       # linear-route.py moves it, or it is the project's own
    ("canceled", "kipi-system", "rca"),         # somebody said no: a judgement, never a blind reopen
])
def test_who_has_the_ticket_now_decides(world, capsys, state, project, what):
    commit(world.project, {SHARED: "better\n"}, "x (ASK-9001)")
    world.run(Linear(**{"ASK-9001": ticket(9001, state, project)}))
    assert rows(capsys)["rows"][0]["what"] == what


def test_a_canceled_ticket_goes_to_the_ladder_with_the_work_in_it(world, capsys, tmp_path):
    sha = commit(world.project, {SHARED: "better\n"}, "x (ASK-9001)")
    linear = Linear(**{"ASK-9001": ticket(9001, "canceled")})
    world.run(linear, "--apply")
    assert rows(capsys)["rows"][0]["what"] == "sent to rca"
    (_, _, change), = linear.writes
    assert (change["stateId"], change["projectId"]) == ("progress", "kipi-id")       # never Backlog
    assert f"--show {sha[:12]}" in change["description"]                              # what the ladder judges
    entry = json.loads((tmp_path / "state" / "linear-worker-attempts.json").read_text())["ASK-9001"]
    assert entry["capout_why"].startswith("canceled, but its work is merged")
    linear.tickets["ASK-9001"]["state"] = {"type": "canceled"}
    world.run(linear)
    assert rows(capsys)["rows"][0]["what"] == "rca"


def _later(monkeypatch, seconds):
    for who in ("GIT_AUTHOR_DATE", "GIT_COMMITTER_DATE"):
        monkeypatch.setitem(ENV, who, f"{2_000_000_000 + seconds} +0000")


def test_every_ticket_behind_a_file_has_its_row_not_only_the_newest(world, capsys, monkeypatch):
    """PR 1703 round 1: four real tickets stood behind a newer one on 2026-12-24."""
    _later(monkeypatch, 0)
    first = commit(world.project, {SHARED: "one\nfirst\n"}, "First (ASK-9001)")
    second = commit(world.project, {SHARED: "one\nfirst\nsecond\n"}, "Second (ASK-9002)")
    third = commit(world.project, {SHARED: "one\nfirst\nsecond\nthird\n"}, "First again (ASK-9001)")
    linear = Linear(**{"ASK-9001": ticket(9001), "ASK-9002": ticket(9002)})
    world.run(linear)
    assert {r["ticket"]: r["commits"] for r in rows(capsys)["rows"]} == {
        "ASK-9001": [first[:12], third[:12]], "ASK-9002": [second[:12]]}
    world.run(linear, "--apply")
    text = linear.tickets["ASK-9001"]["description"]
    assert text.index(f"--show {first[:12]}") < text.index(f"--show {third[:12]}")   # both, oldest first
    capsys.readouterr()
    _later(monkeypatch, 10)
    commit(world.skeleton, {SHARED: "one\nsecond\n"}, "carried (ASK-9002)")
    world.run(linear)
    assert {r["ticket"]: r["what"] for r in rows(capsys)["rows"]} == {"ASK-9001": "waits", "ASK-9002": "landed"}
    commit(world.skeleton, {SHARED: "one\nsecond\nfirst, third\n"}, "carried (ASK-9001)")
    world.run(linear)
    assert {r["what"] for r in rows(capsys)["rows"]} == {"landed"}
    _later(monkeypatch, 20)
    again = commit(world.project, {SHARED: "one\nfirst\nsecond\nthird\nfourth\n"}, "Once more (ASK-9001)")
    world.run(linear)
    assert [r["commits"] for r in rows(capsys)["rows"] if r["what"] != "landed"] == [[again[:12]]]     # never sent


def test_work_made_while_the_ticket_was_open_outlives_the_first_carry(world, capsys, monkeypatch):
    """PR 1703 round 2: the second commit was never in the ticket, and the carry of the first hid it."""
    _later(monkeypatch, 0)
    first = commit(world.project, {SHARED: "first\n"}, "first (ASK-9001)")
    linear = Linear(**{"ASK-9001": ticket(9001)})
    world.run(linear, "--apply")
    _later(monkeypatch, 10)
    second = commit(world.project, {SHARED: "first\nsecond, never carried\n"}, "second (ASK-9001)")
    capsys.readouterr()
    world.run(linear, "--apply")
    assert [(r["what"], r["commits"]) for r in rows(capsys)["rows"]] == [("waits", [first[:12], second[:12]])]
    _later(monkeypatch, 20)
    commit(world.skeleton, {SHARED: "first carried, without second\n"}, "carry only first (ASK-9001)")
    assert released(world, capsys, linear, SHARED) == (0, [])
    linear.tickets["ASK-9001"]["state"] = {"type": "completed"}
    monkeypatch.setattr(uw.time, "time", lambda: 2_000_000_030)
    world.run(linear, "--apply")
    assert [(r["what"], r["commits"]) for r in rows(capsys)["rows"]] == [("reopened", [second[:12]])]
    linear.tickets["ASK-9001"]["state"] = {"type": "completed"}
    assert released(world, capsys, linear, SHARED) == (0, [])           # that carry came before the ticket had it


def test_work_of_the_same_second_as_a_carry_is_not_carried_by_it(world, capsys, monkeypatch):
    _later(monkeypatch, 0)
    commit(world.skeleton, {SHARED: "something else\n"}, "other work (ASK-9001)")
    commit(world.project, {SHARED: "better\n"}, "x (ASK-9001)")
    assert released(world, capsys, Linear(**{"ASK-9001": ticket(9001)}), SHARED) == (0, [])


def test_a_change_kipi_system_holds_is_carried_whatever_its_ticket(world, capsys, monkeypatch):
    """Git answers: the project's change is in a shipped version, next to other work, and later gone again."""
    _later(monkeypatch, 0)
    commit(world.skeleton, {SHARED: "a\nb\nc\nd\ne\n"}, "base")
    commit(world.project, {SHARED: "a\nb\nc\nd\ne\n"}, "sync")
    sha = commit(world.project, {SHARED: "a\nB better\nc\nd\ne\n"}, "x (ASK-9001)")
    linear = Linear(**{"ASK-9001": ticket(9001)})
    assert released(world, capsys, linear, SHARED) == (0, [])
    _later(monkeypatch, 10)
    commit(world.skeleton, {SHARED: "a\nB better\nc\nd\ne, more\n"}, "carried under another name (ASK-9555)")
    commit(world.skeleton, {SHARED: "a\nB best\nc\nd\ne, more\n"}, "and changed again (ASK-9556)")
    assert released(world, capsys, linear, SHARED) == (0, [f"{sha}\t{SHARED}"])


def test_a_project_that_takes_a_change_back_is_not_carried_by_the_version_before_it(world, capsys, monkeypatch):
    _later(monkeypatch, 0)
    commit(world.skeleton, {SHARED: "a\nb\nc\nd\ne\n"}, "base")
    _later(monkeypatch, 10)
    commit(world.skeleton, {SHARED: "a\nBROKEN\nc\nd\nE\n"}, "a bad change (ASK-9555)")
    commit(world.project, {SHARED: "a\nBROKEN\nc\nd\nE\n"}, "sync")
    _later(monkeypatch, 20)
    commit(world.project, {SHARED: "a\nb\nc\nd\nE\n"}, "take it back (ASK-9001)")
    assert released(world, capsys, Linear(**{"ASK-9001": ticket(9001)}), SHARED) == (0, [])


def test_a_mode_change_alone_is_not_taken_for_carried(world, capsys):
    os.chmod(world.project / SHARED, 0o755)
    commit(world.project, {}, "make it run (ASK-9001)")
    assert released(world, capsys, Linear(**{"ASK-9001": ticket(9001)}), SHARED) == (0, [])


def test_work_before_the_last_shipped_version_is_not_on_the_list(world, capsys):
    commit(world.project, {SHARED: "old work\n"}, "Old (ASK-9001)")
    commit(world.project, {SHARED: "one\n"}, "sync")
    commit(world.project, {SHARED: "new work\n"}, "New (ASK-9002)")
    world.run(Linear(**{"ASK-9001": ticket(9001), "ASK-9002": ticket(9002)}))
    assert [r["ticket"] for r in rows(capsys)["rows"]] == ["ASK-9002"]


def _sent_and_closed(world, capsys, state):
    commit(world.project, {SHARED: "better\n"}, "x (ASK-9001)")
    linear = Linear(**{"ASK-9001": ticket(9001)})
    world.run(linear, "--apply")
    linear.tickets["ASK-9001"]["state"] = {"type": state}
    capsys.readouterr()
    return linear


def test_closed_again_without_landing_goes_to_the_ladder_not_the_queue(world, capsys, tmp_path):
    linear = _sent_and_closed(world, capsys, "completed")
    ledger = tmp_path / "state" / "linear-worker-attempts.json"
    world.run(linear)
    assert rows(capsys)["rows"][0]["what"] == "rca" and len(linear.writes) == 1 and not ledger.exists()
    world.run(linear, "--apply")
    assert rows(capsys)["rows"][0]["what"] == "sent to rca"
    assert linear.writes[1:] == [("update", "id-9001", {"stateId": "progress"})]     # never Backlog
    ladder = _load("cap-ladder")
    entry = json.loads(ledger.read_text())["ASK-9001"]
    assert entry["capout_why"].startswith("sent once, closed without landing")
    assert [sig.split(":")[0] for sig in ladder.cap_sigs(entry)] == ["capout"]       # taken, and no attempt invented
    assert "count" not in entry
    world.run(linear, "--apply")
    assert rows(capsys)["rows"][0]["what"] == "waits" and len(linear.writes) == 2


def test_no_state_change_when_the_cap_could_not_be_recorded(world, capsys, tmp_path):
    linear = _sent_and_closed(world, capsys, "completed")
    (tmp_path / "state" / "linear-worker-attempts.json").mkdir(parents=True)
    assert world.run(linear, "--apply") == 1
    assert rows(capsys)["rows"][0]["what"] == "refused" and len(linear.writes) == 1


def _canceled_by_the_ladder(world, capsys, tmp_path, rca):
    linear = _sent_and_closed(world, capsys, "canceled")
    doc = tmp_path / "rca-cap-ask-9001-build-2026-12-24.md"
    if rca is not None:
        doc.write_text(rca)
    linear.tickets["ASK-9001"]["comments"]["nodes"].append({"id": "k", "body":
        f"sana: **Canceled by {_load('cap-ladder').JOB}** after rung 1: wrong premise or obsolete work. "
        f"Reason: RCA {doc}. Reopen to undo."})
    return linear


@pytest.mark.parametrize("rca, what", [
    (f"Only this project needs it: {SHARED}.", "decided"),
    (f"It is about {SHARED}.json and x/{SHARED}", "unnamed"),       # other files that contain the name
    ("Not needed.", "unnamed"),
    (None, "unnamed"),                                               # the RCA is gone
])
def test_a_cancel_decides_only_what_the_ladders_rca_names(world, capsys, tmp_path, rca, what):
    linear = _canceled_by_the_ladder(world, capsys, tmp_path, rca)
    world.run(linear, "--apply")
    assert rows(capsys)["rows"][0]["what"] == what and len(linear.writes) == 1


@pytest.mark.parametrize("state, says, what", [
    ("canceled", "Do not carry this. The old code stays in {0} and `{1}`.", "declined"),
    ("canceled", "Do not carry {1}.", "rca"),                   # the other commit has no decision
    ("canceled", "Not needed any more.", "rca"),
    ("canceled", "unlanded-work:{0} unlanded-work:{1}", "rca"),  # this script's own words decide nothing
    ("completed", "Do not carry {0} and {1}.", "reopen"),
])
def test_a_written_decision_on_a_canceled_ticket_stands(world, capsys, state, says, what):
    made = [commit(world.project, {SHARED: text}, "x (ASK-9001)")[:9] for text in ("this\n", "that\n")]
    linear = Linear(**{"ASK-9001": ticket(9001, state)})
    linear.tickets["ASK-9001"]["comments"]["nodes"].append({"id": "k", "body": says.format(*made)})
    world.run(linear)
    assert [(r["what"], r["ticket"]) for r in rows(capsys)["rows"]] == [(what, "ASK-9001")]
    if what == "declined":
        world.run(linear, "--apply")
        capsys.readouterr()
        assert linear.writes == [] and released(world, capsys, linear, SHARED) == (0, [])


def test_a_cancel_without_the_ladder_goes_to_the_ladder(world, capsys, tmp_path, monkeypatch):
    monkeypatch.setenv("CAP_RCA_DIR", str(tmp_path / "rca"))
    linear = _sent_and_closed(world, capsys, "canceled")
    linear.tickets["ASK-9001"]["comments"]["nodes"].append({"id": "k", "body": f"not needed, RCA /x/rca-cap-ask-9001-a.md {SHARED}"})
    world.run(linear, "--apply")
    assert rows(capsys)["rows"][0]["what"] == "sent to rca"
    entry = json.loads((tmp_path / "state" / "linear-worker-attempts.json").read_text())["ASK-9001"]
    # The ladder copies this reason into the head of its RCA. An RCA that says nothing about the
    # file must not name it that way.
    doc = _load("fable-escalate")._write_rca("ASK-9001", "build", "Not needed.", entry["capout_why"])
    assert "full path" in entry["capout_why"] and Path(doc).name.startswith("rca-cap-ask-9001-")
    linear.tickets["ASK-9001"].update(state={"type": "canceled"}, comments={"nodes": [{"id": "k", "body":
        f"**Canceled by {_load('cap-ladder').JOB}** after rung 1. Reason: RCA {doc}. Reopen to undo."}]})
    world.run(linear)
    assert rows(capsys)["rows"][0]["what"] == "unnamed"


def released(world, capsys, linear, *paths):
    git(world.checkout, "pull", "-q")
    capsys.readouterr()
    rc = uw.main(["--skeleton", str(world.skeleton), "--released", str(world.checkout), *paths], sync=linear, route=route)
    return rc, capsys.readouterr().out.splitlines()


def test_the_sync_may_replace_only_the_commit_that_was_judged(world, capsys, tmp_path):
    linear = _canceled_by_the_ladder(world, capsys, tmp_path, f"Not needed: {SHARED}")
    judged = git(world.project, "log", "-1", "--format=%H", "--", SHARED)
    assert released(world, capsys, linear, SHARED) == (0, [f"{judged}\t{SHARED}"])
    linear.tickets["ASK-9001"]["state"] = {"type": "backlog"}
    assert released(world, capsys, linear, SHARED) == (0, [])        # open again: no longer decided
    linear.tickets["ASK-9001"]["state"] = {"type": "canceled"}
    commit(world.project, {SHARED: "newer\n"}, "Newer (ASK-9001)")
    assert released(world, capsys, linear, SHARED) == (0, [])        # nobody judged this one


def _merged(world, by_hand=""):
    """The checkout merges two versions that kipi-system shipped one after the other. Another file
    conflicts in the same merge, as in the first real one."""
    old, top, end = "1\n2\n3\n4\n5\n", "A\n2\n3\n4\n5\n", "1\n2\n3\n4\nZ\n"
    for body in (old, top, end):
        commit(world.skeleton, {SHARED: body}, "ship")
    commit(world.project, {SHARED: old}, "sync")
    git(world.checkout, "pull", "-q")
    commit(world.project, {SHARED: end, LESSON: "theirs\n"}, "sync")
    commit(world.checkout, {SHARED: top, LESSON: "ours\n"}, "sync")
    git(world.checkout, "fetch", "-q")
    done = subprocess.run(["git", "-C", str(world.checkout), "merge", "--no-commit", "--no-ff", "origin/main"], env=ENV, capture_output=True)
    assert done.returncode == 1
    assert (world.checkout / SHARED).read_text() == "A\n2\n3\n4\nZ\n"     # kipi-system never had this
    return commit(world.checkout, {SHARED: "A\n2\n3" + by_hand + "\n4\nZ\n", LESSON: "theirs\n"}, "Merge origin/main into main")


def test_what_git_merged_out_of_two_shipped_versions_holds_no_work(world, capsys):
    sha = _merged(world)
    assert released(world, capsys, Linear(), SHARED) == (0, [f"{sha}\t{SHARED}"])


def test_a_change_made_by_hand_inside_a_merge_is_work(world, capsys):
    _merged(world, by_hand=" by hand")
    assert released(world, capsys, Linear(), SHARED) == (0, [])


def test_a_merge_of_work_nobody_judged_is_not_released(world, capsys):
    first = "1\n2\n3\n4\n5\n"
    commit(world.skeleton, {SHARED: first}, "ship")
    commit(world.skeleton, {SHARED: first.replace("5", "Z")}, "ship")
    commit(world.project, {SHARED: first}, "sync")
    git(world.checkout, "pull", "-q")
    commit(world.project, {SHARED: first.replace("1", "work")}, "Better (ASK-9001)")
    commit(world.checkout, {SHARED: first.replace("5", "Z")}, "sync")
    git(world.checkout, "fetch", "-q")
    git(world.checkout, "merge", "-q", "--no-ff", "-m", "Merge origin/main into main", "origin/main")
    assert released(world, capsys, Linear(**{"ASK-9001": ticket(9001)}), SHARED) == (0, [])


def test_an_older_commit_nobody_judged_holds_the_file(world, capsys, tmp_path):
    commit(world.project, {SHARED: "one\nolder\n"}, "Older (ASK-9002)")
    linear = _canceled_by_the_ladder(world, capsys, tmp_path, f"Not needed: {SHARED}")
    linear.tickets["ASK-9002"] = ticket(9002)
    assert released(world, capsys, linear, SHARED) == (0, [])


def test_a_file_decided_under_the_ticket_it_repeats_is_released(world, capsys, tmp_path):
    """PR 1703 round 2: the report said decided, and the sync held the file for ever."""
    linear = _canceled_by_the_ladder(world, capsys, tmp_path, f"Not needed: {SHARED}")
    linear.tickets["ASK-9000"] = linear.tickets.pop("ASK-9001")
    linear.tickets["ASK-9001"] = ticket(9001, "duplicate", repeats="ASK-9000")
    rca = tmp_path / "rca-cap-ask-9000-a.md"
    rca.write_text(f"Not needed: {SHARED}")
    linear.tickets["ASK-9000"].update(identifier="ASK-9000", comments={"nodes": [
        {"id": "k", "body": f"**Canceled by cap-ladder.py** Reason: RCA {rca}."}]})
    world.run(linear)
    assert [(r["ticket"], r["what"]) for r in rows(capsys)["rows"]] == [("ASK-9000", "decided")]
    assert len(released(world, capsys, linear, SHARED)[1]) == 1


def test_nothing_is_released_when_linear_gives_no_answer(world, capsys, tmp_path):
    linear = _canceled_by_the_ladder(world, capsys, tmp_path, f"Not needed: {SHARED}")
    linear.graphql = lambda *a: (_ for _ in ()).throw(RuntimeError("no answer"))
    assert released(world, capsys, linear, SHARED) == (1, [])


def test_an_old_worker_tree_goes_first_then_the_ticket_moves(world, capsys, tmp_path):
    commit(world.project, {SHARED: "better\n"}, "x (ASK-9001)")
    tree = tmp_path / "state" / "worktrees" / "ask-9001"
    tree.mkdir(parents=True)
    linear = Linear(**{"ASK-9001": ticket(9001)})
    world.run(linear, "--apply")
    row, = rows(capsys)["rows"]
    assert row["what"] == "waits" and "worktree-reaper.py" in row["why"] and linear.writes == []
    tree.rmdir()
    world.run(linear, "--apply")
    assert rows(capsys)["rows"][0]["what"] == "reopened"


def test_the_worker_can_take_what_is_reopened(world, capsys):
    """Its ready(): owner:sana, a Definition of Ready, and none of the labels it skips."""
    commit(world.project, {SHARED: "better\n"}, "x (ASK-9001)")
    skipped = ("step0:already-built", "needs-live-check", "needs-scope", "blocked:capability", "owner:assaf")
    linear = Linear(**{"ASK-9001": ticket(9001, labels=("bug",) + skipped)})
    world.run(linear, "--apply")
    (_, _, change), = linear.writes
    assert change["labelIds"] == ["l-bug", "l-owner:sana"]
    for line in ("## Definition of Ready", "\nConsumer: ", "\nAction: ", "What broke.",
                 "* **Also done only when:** the live check of the first build has its proof."):
        assert line in change["description"]
    worker = (SCRIPTS / "linear-worker.sh").read_text()
    ready = worker[worker.index("def ready(i):"):worker.index('return "## Definition of Ready" in d')]
    assert all(f'"{label}" in labels' in ready for label in skipped)


def test_a_paused_project_is_named_and_left_alone(world, capsys, tmp_path):
    commit(world.project, {SHARED: "better\n"}, "x (ASK-9001)")
    reg = tmp_path / "registry.json"
    data = json.loads(reg.read_text())
    data["instances"][1]["paused"] = True
    reg.write_text(json.dumps(data))
    linear = Linear(**{"ASK-9001": ticket(9001)})
    world.run(linear, "--apply")
    row, = rows(capsys)["rows"]
    assert row["what"] == "paused" and linear.writes == []


def test_a_duplicate_stands_for_the_ticket_it_repeats(world, capsys, monkeypatch):
    """Each file by itself: PR 1703 round 2 reopened a finished ticket, because the second file's
    work was newer than the first file's carry."""
    _later(monkeypatch, 0)
    commit(world.project, {SHARED: "better\n"}, "x (ASK-9001)")
    linear = Linear(**{"ASK-9001": ticket(9001, "duplicate", repeats="ASK-9000"), "ASK-9000": ticket(9000)})
    world.run(linear, "--apply")
    row, = rows(capsys)["rows"]
    assert (row["ticket"], row["what"]) == ("ASK-9000", "reopened")
    _later(monkeypatch, 5)
    commit(world.skeleton, {SHARED: "better, for all\n"}, "carried (ASK-9000)")
    linear.tickets["ASK-9000"]["state"] = {"type": "completed"}
    _later(monkeypatch, 10)
    commit(world.project, {LESSON: "better\n"}, "y (ASK-9001)")
    world.run(linear, "--apply")
    row, = rows(capsys)["rows"]
    assert (row["what"], row["files"]) == ("reopened", [LESSON])
    _later(monkeypatch, 15)
    commit(world.skeleton, {LESSON: "better, for all\n"}, "carried (ASK-9000)")
    linear.tickets["ASK-9000"]["state"] = {"type": "completed"}
    world.run(linear, "--apply")
    assert [r["what"] for r in rows(capsys)["rows"]] == ["landed"] and len(linear.writes) == 2
    assert len(released(world, capsys, linear, SHARED, LESSON)[1]) == 2


def test_a_commit_without_a_ticket_is_told_once_on_the_class_ticket(world, capsys):
    commit(world.project, {SHARED: "better\n"}, "a hand edit")
    linear = Linear(**{"ASK-7405": ticket(7405, "started", "kipi-system")})
    world.run(linear, "--apply")
    assert rows(capsys)["rows"][0]["what"] == "told"
    world.run(linear, "--apply")
    assert rows(capsys)["rows"][0]["what"] == "waits" and len(linear.writes) == 1


def test_a_closed_class_ticket_is_opened_for_a_commit_without_one(world, capsys):
    """PR 1703 round 1: told once and then closed, the commit waited for nobody."""
    sha = commit(world.project, {SHARED: "better\n"}, "a hand edit")
    linear = Linear(**{"ASK-7405": ticket(7405, "started", "kipi-system")})
    world.run(linear, "--apply")
    linear.tickets["ASK-7405"]["state"] = {"type": "completed"}
    capsys.readouterr()
    world.run(linear, "--apply")
    assert rows(capsys)["rows"][0]["what"] == "reopened"
    assert f"names `{sha[:12]}`" in linear.tickets["ASK-7405"]["description"]
    world.run(linear, "--apply")
    assert rows(capsys)["rows"][0]["what"] == "waits" and len(linear.writes) == 2
    commit(world.skeleton, {SHARED: "better, for all\n"}, "Something else (ASK-7405)")
    world.run(linear)
    assert len(rows(capsys)["rows"]) == 1               # the class ticket has many commits
    commit(world.skeleton, {SHARED: "better, for everybody\n"}, f"Carry {sha[:12]} (ASK-7405)")
    world.run(linear)
    assert rows(capsys)["rows"] == []


def test_work_under_the_class_ticket_is_carried_only_by_its_commit(world, capsys, monkeypatch):
    _later(monkeypatch, 0)
    sha = commit(world.project, {SHARED: "better\n"}, "Better (ASK-7405)")[:12]
    linear = Linear(**{"ASK-7405": ticket(7405, "completed", "kipi-system")})
    world.run(linear, "--apply")
    assert rows(capsys)["rows"][0]["what"] == "reopened"
    assert f"names `{sha}`" in linear.tickets["ASK-7405"]["description"]
    _later(monkeypatch, 60)
    commit(world.skeleton, {SHARED: "something else\n"}, "Something else (ASK-7405)")
    world.run(linear)
    assert [r["what"] for r in rows(capsys)["rows"]] == ["waits"]     # not landed: many commits name it
    commit(world.skeleton, {SHARED: "better, for all\n"}, f"Carry {sha} (ASK-7405)")
    world.run(linear)
    assert rows(capsys)["rows"] == []


def test_a_project_that_cannot_be_read_is_named_and_red(world, capsys):
    git(world.checkout, "remote", "set-url", "origin", str(world.project) + "-gone")
    assert world.run(Linear()) == 1
    out = rows(capsys)
    assert out["rows"] == [] and out["unread"][0]["repo"] == "inst"


def test_the_projects_own_files_and_the_voice_engine_are_not_reported(world, capsys):
    commit(world.project, {"q-system/output/x.md": "o\n", "q-system/.q-system/scripts/own.py": "o\n",
                           "plugins/kipi-core/voiceloop/engine.py": "v\n"}, "own work (ASK-9001)")
    assert world.run(Linear()) == 0
    assert rows(capsys)["rows"] == []


def test_show_prints_the_commit_from_the_project_that_has_it(world, capsys):
    sha = commit(world.project, {SHARED: "better\n"}, "x (ASK-9001)")
    git(world.checkout, "fetch", "-q")
    assert world.run(None, "--show", sha[:12]) == 0
    assert "+better" in capsys.readouterr().out
    assert world.run(None, "--show", "0" * 12) == 1
