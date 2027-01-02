"""The Linear connector door: a ticket made by hand passes the script door's check (ASK-6861).

Rule-ID: RULE-2026-12-11-EXECTICKET

The fixtures were captured, not typed. offered.json is every tool name that sessions of
2026-12-22 and 2026-12-23 were offered by the connector. create_issue.json is the input
of a real CreateIssue call of 2026-12-23 7:05 PM Pacific, which went through unchecked.

The hook runs as Claude Code runs it: a subprocess, the payload on stdin. No test
reaches Linear: the update cases replace _linear().
"""
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / "q-system" / ".q-system" / "scripts"
FIX = Path(__file__).resolve().parent / "fixtures" / "linear_connector"
BY_ID = "27c3a22e-9ea3-4f57-bfcc-a18f3531e6e4"
OFFERED = json.loads((FIX / "offered.json").read_text())["tools"]
REAL_CREATE = json.loads((FIX / "create_issue.json").read_text())["tool_input"]


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


gate = _load("exec_ticket_gate_lc", SCRIPTS / "exec_ticket_gate.py")
lc = _load("linear_connector_t", SCRIPTS / "linear_connector.py")


@pytest.fixture
def hook(tmp_path):
    """The hook with a home of its own: no key, no live token list, no live log."""
    (tmp_path / ".config" / "kipi").mkdir(parents=True)

    def run(tool, tin):
        env = {k: v for k, v in os.environ.items() if not k.startswith("KIPI_")}
        env.update(HOME=str(tmp_path), KIPI_EXEC_TICKET_LOG=str(tmp_path / "log.jsonl"))
        res = subprocess.run([sys.executable, "-I", str(SCRIPTS / "exec_ticket_gate.py"), "--hook"],
                             input=json.dumps({"tool_name": tool, "tool_input": tin}),
                             capture_output=True, text=True, env=env, timeout=30)
        assert res.returncode == 0, res.stderr
        log = tmp_path / "log.jsonl"
        assert not (log.exists() and '"error"' in log.read_text()), log.read_text()
        out = res.stdout.strip()
        return json.loads(out)["hookSpecificOutput"]["permissionDecisionReason"] if out else ""
    run.home = tmp_path
    return run


# ------------------------------------------------------------ a create

@pytest.mark.parametrize("server", ["linear", "claude_ai_Linear", "plugin_x_linear", BY_ID])
def test_a_real_create_that_went_through_is_refused_on_every_server(hook, server):
    why = hook(f"mcp__{server}__CreateIssue", REAL_CREATE)
    assert "consumer" in why and "is not a fleet agent" in why


def test_the_same_ticket_with_a_real_consumer_passes(hook):
    good = dict(REAL_CREATE, description=re.sub(
        r"(?mi)^(\W*consumer\W*:\W*).*$", r"Consumer: sana", REAL_CREATE["description"]))
    assert good["description"] != REAL_CREATE["description"]
    assert hook("mcp__linear__CreateIssue", good) == ""
    # The project rule's own hook reads save_issue only, so this door holds it too.
    assert "needs a `project`" in hook("mcp__linear__CreateIssue", dict(good, project=None))


# ------------------------------------------------------------ the names

def test_the_known_list_is_what_the_connector_offers():
    assert lc.unknown_writes(OFFERED) == []
    ours = {t for t in lc.WRITES if t[0].isupper()}
    assert ours - set(OFFERED) == set(), "a known tool that the connector does not offer"


def test_a_write_no_check_knows_is_refused_by_name(hook):
    for tool in ("mcp__linear__IssueCreate", "mcp__linear__make_ticket", f"mcp__{BY_ID}__FileIssue", f"mcp__{BY_ID}__close_issues"):
        why = hook(tool, {"title": "x"})
        assert tool in why and "no check knows it" in why


def test_reading_tools_and_other_servers_are_free(hook):
    reads = [t for t in OFFERED if t not in lc.WRITES]
    assert len(reads) > 50
    assert {lc.kind(f"mcp__{s}__{t}") for t in reads for s in ("linear", BY_ID)} == {"read"}
    assert hook("mcp__linear__ListNewThings", {}) == "" == hook("mcp__linear__list_issues", {})
    for other in (f"mcp__{BY_ID}__create_draft", f"mcp__{BY_ID}__create_kms_issuer", f"mcp__{BY_ID}__issue_cert",
                  "mcp__github__CreateIssue", "Bash"):
        assert lc.kind(other) == "" and hook(other, {"title": "x"}) == ""


# ------------------------------------------------------------ client names

@pytest.mark.parametrize("tool,tin", [
    ("CreateIssue", {"title": "t", "customerRequest": {"body": "for Zorblatt"}}),
    ("UpdateIssue", {"issue": {"id": "u"}, "description": [{"type": "patch", "value": "+Zorblatt"}]}),
    ("PostComment", {"body": "Zorblatt"}),
    ("CreateDocument", {"title": "d", "content": "Zorblatt"}),
    ("CreateIssueTemplate", {"name": "n", "children": [{"title": "Zorblatt"}]}),
    ("CreateFile", {"name": "a.txt", "encoding": "base64", "content": "Wm9yYmxhdHQ="}),
])
def test_a_client_name_is_refused_in_any_text_of_any_write(hook, tool, tin):
    (hook.home / ".config" / "kipi" / "client-tokens").write_text("Zorblatt\n")
    why = hook(f"mcp__{BY_ID}__{tool}", tin)
    assert "names 1 client" in why and "Zorblatt" not in why


def test_ids_labels_and_reads_are_no_prose(hook):
    (hook.home / ".config" / "kipi" / "client-tokens").write_text("Zorblatt\n")
    assert hook("mcp__linear__CreateIssueLabel", {"name": "Zorblatt"}) == ""
    assert hook("mcp__linear__SearchEntities", {"query": "Zorblatt"}) == ""
    assert hook("mcp__linear__PostComment", {"body": "fine", "labels": [{"name": "Zorblatt"}]}) == ""


# ------------------------------------------------------------ updates

STATES = [{"id": "s-done", "name": "Shipped", "type": "completed"},
          {"id": "s-todo", "name": "Todo", "type": "unstarted"}]
OTHER_TEAM_DONE = "11111111-1111-4111-8111-111111111111"
GOOD = ("Change q-system/.q-system/scripts/x.py so it returns 0.\n\nTest: pytest test_x.py\n\n"
        "Consumer: sana\nAction: change q-system/.q-system/scripts/x.py so it returns 0")


OWN = ("Why.\n\n**Outcome, the work is finished when:**\n\n1. Every ticket carries a list.\n"
       "2. The list is locked.\n\n**Files:** `a.py`\n")
CARD = "Repo: x\n\n## The work is finished when\n\n- [ ] P0: the gate.\n- [ ] P1: sign-in ([ASK-2](https://l/2)).\n"
OLD = ("## Definition of Ready\n* **Outcome:** it works\n* Done when: the run exits 0\n* **Parts:**\n"
       "  - [ ] Part 1: one\n")
GROUP = "## The work is finished when\n### Now\n- [ ] P0: the gate.\n**Later**\n- [ ] P1: sign-in.\n"
OUTCOME = "## Definition of Ready\n* **Outcome:** it works\n"
PROJECTS = {"p-open": ("started", CARD), "p-done": ("completed", CARD), "p-bare": ("started", "words"),
            "p-none": ("started", "## The work is finished when\n\nNo finish line known. Searched 2026-12-30.")}
PROSE = "Why.\n\n## Done when\nOne day after the merge\nno new line.\n"
WORDS = "work needs to have an end state"


@pytest.fixture
def linear(monkeypatch):
    issues = {"open": ("started", GOOD), "thin": ("completed", "old text"),
              "closed-good": ("completed", GOOD), "p-done": ("completed", GOOD), "unticked": ("started", "## Done when\n- [ ] ship it"),
              "own": ("started", OWN), "card": ("started", CARD), "old": ("started", OLD), "prose": ("started", PROSE),
              "outcome": ("started", OUTCOME), "group": ("started", GROUP)}

    def fake(query, variables):
        if "projectStatuses" in query:
            return {"projectStatuses": {"nodes": [{"id": f"i-{t}", "name": t.title(), "type": t} for t in ("completed", "canceled")]}}
        if "projects(" in query:
            i = [*variables["f"].values()][0]["eq"]
            return {"projects": {"nodes": [{"name": i, "content": PROJECTS[i][1], "status": {"type": PROJECTS[i][0]}}]}}
        i = variables["id"]
        if "workflowState" in query:
            if i != OTHER_TEAM_DONE:
                raise RuntimeError("Entity not found")
            return {"workflowState": {"type": "completed"}}
        kind, desc = issues[i]
        return {"issue": {"identifier": i, "title": "Fix x.py", "state": {"type": kind}, "description": desc, "project": {"id": i} if i in PROJECTS else None,
                          "team": {"states": {"nodes": STATES}}, "attachments": {"nodes": []}}}
    monkeypatch.setattr(gate, "_linear", fake)
    return lambda tool, tin, log=None: gate.connector_refusal(f"mcp__linear__{tool}", tin, log)


def one(ident, **kw):
    return {"issue": {"id": ident}, **kw}


@pytest.mark.parametrize("state", [{"id": "s-done"}, {"name": "Shipped"}, {"type": "completed"},
                                   {"id": OTHER_TEAM_DONE}])
def test_done_meets_the_close_guard_however_the_state_is_named(linear, state):
    assert "cannot move to Done" in linear("UpdateIssue", one("unticked", state=state))


def test_a_state_id_linear_does_not_know_is_refused(linear):
    why = linear("UpdateIssue", one("open", state={"id": "22222222-2222-4222-8222-222222222222"}))
    assert "Linear knows no state" in why


def test_a_reopened_ticket_is_judged_like_a_new_one(linear):
    todo = {"name": "Todo"}
    assert "would be open again" in linear("UpdateIssue", one("thin", state=todo))
    assert linear("UpdateIssue", one("closed-good", state=todo)) == ""
    assert linear("UpdateIssue", one("thin", state=todo, description=GOOD)) == ""
    # A closed ticket that stays closed, an open one that moves on, and a plain edit are free.
    assert linear("UpdateIssue", one("thin", state={"type": "canceled"})) == ""
    assert linear("UpdateIssue", one("unticked", state=todo)) == ""
    assert linear("UpdateIssue", one("thin", description="typo")) == ""


def test_a_bulk_call_is_refused_whole_and_names_the_ticket(linear):
    ids = [{"id": "closed-good"}, {"id": "thin"}]
    assert linear("BulkUpdateIssue", {"issues": ids, "state": {"name": "Todo"}}).startswith("thin would be open")
    many = {"issues": [{"id": "open"}] * (gate.BULK_MAX + 1), "state": {"name": "Todo"}}
    assert "Split it" in linear("BulkUpdateIssue", many)


def test_a_restore_is_judged_unless_the_ticket_comes_back_closed(linear, monkeypatch):
    assert linear("RestoreIssue", one("open")) == "" == linear("RestoreIssue", one("thin"))
    assert "would be open again" in linear("RestoreIssue", one("unticked"))


# ------------------------------------------------------------ the finish list and its lock

def said(tmp_path, text, origin="human", at="2026-12-30T20:00:00.000Z"):
    """A transcript with one record, in the shape sessions of 2026-12-30 carry."""
    path = tmp_path / "t.jsonl"
    path.write_text(json.dumps({
        "type": "user", "timestamp": at, "origin": {"kind": origin} if origin else None,
        "message": {"role": "user", "content": [{"type": "text", "text": text}]}}) + "\n")
    return str(path)


def patch(*lines):
    return [{"type": "patch", "value": "\n".join(lines)}]


@pytest.mark.parametrize("ident,desc", [
    ("own", OWN.replace("locked.", "locked.\n3. A dashboard.")),
    ("own", patch("@@", " 2. The list is locked.", "+3. A dashboard.")),
    ("own", patch("@@ 2. The list is locked.", "+3. A dashboard.")),
    ("own", patch("@@", "-Why.", "+Why, longer.", "@@", "+3. A dashboard.", " **Files:** `a.py`")),
    ("group", GROUP.replace("P1: sign-in.", "P1: sign-in and a dashboard.")),
    ("own", OWN.replace("1. Every ticket carries a list.\n", "")),
    ("card", CARD.replace("the gate", "the gate and its dashboard")),
    ("old", OLD.replace("exits 0", "exits 0 and a dashboard shows it")),
    ("prose", PROSE.replace("One day", "Thirty days")),
    ("own", OWN.replace("locked.", "locked\n   and shown on a dashboard.")),
    ("old", OLD + "\n## The work is finished when\n- [ ] A dashboard.\n"),
])
def test_an_agent_cannot_change_a_finish_list(linear, ident, desc):
    why = linear("UpdateIssue", one(ident, description=desc))
    assert "fleet ticket" in why and ident in why
    lost = patch("@@", " 2. No such line.", "+3. A dashboard.")
    assert "Send the whole text" in linear("UpdateIssue", one(ident, description=lost))


@pytest.mark.parametrize("ident,desc", [
    ("own", OWN.replace("Why.", "Why, longer.").replace("`a.py`", "`b.py`")),
    ("own", OWN.replace("1. Every ticket carries a list.", "- [ ] Every ticket carries a `list`")),
    ("card", CARD.replace("(https://l/2)", "(<https://l/2/title>)")),
    ("own", patch("@@", "+Note.", "+", " **Outcome, the work is finished when:**")),
    ("old", OLD.replace("Part 1: one", "Part 1: one\n  - [ ] Part 2: two")),
    ("old", OLD + "\n## The work is finished when\n- [ ] the run exits 0\n"),
    ("old", OLD.replace("* **Parts:**", "* Not doing: a dashboard\n* **Parts:**")),
    ("outcome", OUTCOME + "* **Done when:** the run exits 0\n"),
    ("thin", OWN),
])
def test_what_is_no_change_of_the_list_goes_through(linear, ident, desc):
    assert linear("UpdateIssue", one(ident, description=desc)) == ""


def test_only_his_own_words_of_that_day_change_the_list(linear, tmp_path):
    def add(day="2026-12-30", words=WORDS):
        line = f'locked.\n3. Projects close. Founder {day}: "{words}"'
        return one("own", description=OWN.replace("locked.", line))
    typed = said(tmp_path, f"<system-reminder>be brief</system-reminder>Look, {WORDS}. And go.")
    struck = one("own", description=OWN.replace(
        "The list is locked.", f'~~The list is locked.~~ Founder 2026-12-30: "{WORDS}"'))
    assert linear("UpdateIssue", add(), typed) == "" == linear("UpdateIssue", struck, typed)
    # Another day, words he did not say, one word, and no transcript to look in.
    for tin in (add(day="2026-12-28"), add(words="build a dashboard for me now"), add(words="go")):
        assert "fleet ticket" in linear("UpdateIssue", tin, typed)
    assert "fleet ticket" in linear("UpdateIssue", add()) and "fleet ticket" in linear("UpdateIssue", struck)
    # A brief one agent writes for another is a user record too, and so is text the harness adds.
    for text, more in ((WORDS, {"origin": None}), (WORDS, {"origin": "task-notification"}), (WORDS, {"at": None}),
                       (f"<system-reminder>{WORDS}</system-reminder>go", {})):
        assert "fleet ticket" in linear("UpdateIssue", add(), said(tmp_path, text, **more))


def test_a_line_is_ticked_only_with_what_was_seen(linear):
    for end, why in (("", "Seen"), (" Seen 2026-12-30: the run printed 0 errors", "")):
        ticked = one("card", description=CARD.replace("[ ] P0: the gate.", "[x] P0: the gate." + end))
        assert linear("UpdateIssue", ticked).count("`Seen") == bool(why)


def test_an_own_list_without_boxes_holds_a_ticket_open(linear):
    done = {"type": "completed"}
    assert "cannot move to Done" in linear("UpdateIssue", one("own", state=done))
    seen = OWN.replace("a list.", "a list. Seen 2026-12-30: 24 of 24").replace(
        "locked.", "locked. Seen 2026-12-30: the hook refused it")
    assert linear("UpdateIssue", one("own", state=done, description=seen)) == ""
    assert "2 Done-when" in linear("UpdateIssue", one("group", state=done))
    assert linear("UpdateIssue", one("outcome", state=done, description="## Done when\n- [ ] ~~ship it~~")) == ""


def test_a_project_has_the_same_lock_and_completes_on_proof(linear):
    def edit(ident, **kw):
        return linear("UpdateProject", {"project": {"id": ident}, **kw})
    more = [{"type": "replace", "value": CARD + "- [ ] A dashboard.\n"}]
    assert "fleet ticket" in edit("p-open", content=more)
    assert edit("p-open", name="New name") == "" == edit("p-bare", content=more) == edit("p-none", content=more)
    for ident, done in (("p-open", {"id": "i-completed"}), ("p-none", {"name": "Completed"}), ("p-bare", {"type": "completed"})):
        assert "cannot be completed" in edit(ident, status=done)
    assert edit("p-open", status={"name": "Canceled"}) == ""
    seen = CARD.replace("[ ]", "[x]").replace("gate.", "gate. Seen 2026-12-30: ran").replace(
        "/2)).", "/2)). Seen 2026-12-30: signed in")
    assert edit("p-open", status={"id": "i-completed"}, content=[{"type": "replace", "value": seen}]) == ""
    assert "The work is finished when" in linear("CreateProject", {"name": "n", "content": "words"})
    assert linear("CreateProject", {"name": "n", "content": CARD}) == ""


def test_nothing_is_added_to_a_finished_project(linear):
    new = {"title": "Fix x.py", "description": GOOD}
    assert "is finished" in linear("CreateIssue", {**new, "project": {"id": "p-done"}})
    assert "is finished" in linear("UpdateIssue", one("open", project={"id": "p-done"}))
    assert linear("CreateIssue", {**new, "project": {"id": "p-open"}}) == ""
    # A closed ticket of it does not open again, unless it moves to an open project.
    todo = {"type": "unstarted"}
    assert "is finished" in linear("UpdateIssue", one("p-done", state=todo))
    assert linear("UpdateIssue", one("p-done", state=todo, project={"id": "p-open"})) == ""
    assert linear("UpdateIssue", one("open", project=None)) == ""


def test_an_automation_that_could_file_tickets_is_refused(linear):
    grant = "allowChangesOutsideTrigger"
    assert "could file tickets" in linear("CreateAutomation", {"name": "a"})
    assert linear("CreateAutomation", {"name": "a", "capabilities": {grant: False}}) == ""
    assert linear("EditAutomation", {"title": "a"}) == ""
    assert "could file tickets" in linear("EditAutomation", {"capabilities": {grant: True}})


def test_an_edit_is_applied_before_it_is_judged():
    patch = [{"type": "patch", "value": "@@\n-old\n+new"}]
    assert lc.edited("keep\nold", patch) == "keep\nnew"
    assert lc.edited("b", [{"type": "prepend", "value": "a"}, {"type": "append", "value": "c"}]) == "abc"
    assert lc.edited("b", None) == "b" and lc.edited("b", "c") == "c"


# ------------------------------------------------------------ the wiring

# The project settings reach the kipi projects. The plugin reaches the rest: a repo with
# settings of its own (chief), and a session with no project folder.
PLUGIN = "plugins/kipi-core/hooks/hooks.json"


@pytest.mark.parametrize("path", [".claude/settings.json", "settings-template.json", PLUGIN])
def test_the_wired_matcher_reaches_every_write_on_every_server(path):
    data = json.loads((ROOT / path).read_text())
    found = [g["matcher"] for g in data["hooks"]["PreToolUse"]
             if any("exec_ticket_gate.py" in h["command"] or "linear-connector-door.py" in h["command"]
                    for h in g["hooks"])]
    names = [f"mcp__{s}__{t}" for s in ("linear", "claude_ai_Linear", "plugin_x_linear", BY_ID)
             for t in OFFERED if t in lc.WRITES] + [f"mcp__{BY_ID}__file_issue", "mcp__linear__anything_new"]
    if path == PLUGIN:  # the old names on an id-named server: the plugin reaches them for every project
        names += [f"mcp__{BY_ID}__{t}" for t in lc.WRITES]
    missed = [n for n in names if not any(re.fullmatch(m, n) for m in found)]
    assert missed == []
    assert not any(re.fullmatch(m, f"mcp__{BY_ID}__create_draft") for m in found)


def test_the_plugin_hook_judges_only_where_the_project_does_not(tmp_path):
    def run(project, tool="mcp__linear__CreateIssue", tin=REAL_CREATE):
        payload = json.dumps({"tool_name": tool, "tool_input": tin})
        env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "KIPI_EXEC_TICKET_LOG": str(tmp_path / "l"),
               "CLAUDE_PROJECT_DIR": str(project)}
        res = subprocess.run([sys.executable, str(ROOT / "plugins/kipi-core/hooks/linear-connector-door.py")],
                             input=payload, capture_output=True, text=True, env=env, timeout=30)
        assert (res.returncode, res.stderr) == (0, "")
        return res.stdout
    assert run(tmp_path) == "", "a machine without the checkout that follows main has no gate to run"
    home = tmp_path / ".local/state/kipi/dispatch"
    home.mkdir(parents=True)
    (home / "kipi-system").symlink_to(ROOT)
    assert "is not a fleet agent" in run(tmp_path), "no project settings"
    assert run(ROOT) == "", "the project's own hook judges this call"
    (tmp_path / ".config/kipi").mkdir(parents=True)
    (tmp_path / ".config/kipi/client-tokens").write_text("Zorblatt\n")
    assert "names 1 client" in run(ROOT, f"mcp__{BY_ID}__save_comment", {"issueId": "ASK-1", "body": "for Zorblatt"})
    # A worktree from before the rename: its settings know the old tool name only.
    old = json.loads((ROOT / ".claude/settings.json").read_text())
    old["hooks"]["PreToolUse"] = [g for g in old["hooks"]["PreToolUse"] if g.get("matcher") == "mcp__linear__save_issue"]
    assert len(old["hooks"]["PreToolUse"]) == 1
    (tmp_path / "w/.claude").mkdir(parents=True)
    (tmp_path / "w/.claude/settings.json").write_text(json.dumps(old))
    assert "is not a fleet agent" in run(tmp_path / "w")
