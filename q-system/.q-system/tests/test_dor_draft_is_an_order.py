"""linear-dor-drafter.py asks the order maker (prd_split.py) before a draft counts as ready (ASK-3829).

`Linear` below makes links of bare file names in the text it stores, as the real one does."""
import importlib.util
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / "q-system/.q-system/scripts"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = sys.modules[name] = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


dor = _load("order_dor", SCRIPTS / "linear-dor-drafter.py")
split = _load("order_split", ROOT / "plugins/prd-os/scripts/prd_split.py")

DRAFTER = "q-system/.q-system/scripts/linear-dor-drafter.py"
OLD = "## Definition of Ready\n\n- **Outcome:** old\n- **Files:** unknown\n"
NEEDS = {"id": "label-ns", "name": "needs-scope"}


def body(files=f"`{DRAFTER}`", check="`python3 -m pytest -q q-system/.q-system/tests/test_ticket_parts.py`"):
    return (f"- **Outcome:** the drafter does one more thing\n- **Files:** {files}\n- **Check:** {check}\n"
            "- **Blast radius:** none\n- **Not doing:** the rest\n\n**Energy:** Quick Win · **Time Est:** 1 h")


REFUSED = {
    "unknown": (body(files="unknown - needs a recon pass"), "paths are unknown"),
    "no file": (body(files="nowhere_at_all.py"), "is no file here"),   # Linear links it in the marker
    "wide": (body(files="q-system/.q-system/"), "too wide"),
    "no command": (body(check="read the log and compare"), "names no command"),
    "no energy": ("The ticket is too vague for a draft. " * 12, "no Energy/Time line"),
    "unreadable": (body(files="`~/notes/x.md`"), "unreadable by the parallel gate"),
}


class Linear:
    def __init__(self, desc, labels=(NEEDS,), project="kipi-system"):
        self.writes = []
        self.issue = {"id": "u1", "identifier": "ASK-9001", "title": "fixture", "description": desc,
                      "project": {"name": project}, "state": {"name": "Todo", "type": "unstarted"},
                      "labels": {"nodes": list(labels)}, "comments": {"nodes": []}}

    def graphql(self, query, variables):
        if "issueUpdate" in query:
            sent = variables["input"]
            self.writes.append(sent)
            names = [n for n in self.issue["labels"]["nodes"] if n["id"] not in sent.get("removedLabelIds", ())]
            names += [NEEDS] * (sent.get("addedLabelIds") == [NEEDS["id"]])
            self.issue = {**self.issue, "labels": {"nodes": names}, "description": re.sub(
                r"(?<![`/\w.\[-])([\w-]+\.(?:py|sh))(?![`\w])", r"[\1](<http://\1>)", sent["description"])}
            return {"issueUpdate": {"success": True}}
        if "issueLabels" in query:
            return {"issueLabels": {"nodes": [NEEDS]}}
        if "teams(filter" in query:
            return {"teams": {"nodes": [{"id": "t1"}]}}
        if "issues(filter" in query:
            return {"issues": {"nodes": [self.issue], "pageInfo": {"hasNextPage": False, "endCursor": None}}}
        return {"issue": self.issue}


@pytest.fixture
def night(monkeypatch, tmp_path):
    """night(linear, answer) is one run of the job; it returns the prompts sent in that run."""
    monkeypatch.setattr(dor, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(dor, "claude_binary", lambda: "claude")
    monkeypatch.setattr(dor, "_job_effect", lambda: SimpleNamespace(record=lambda *row: dor.receipts.append(row[1:])))
    monkeypatch.setattr(dor, "receipts", [], raising=False)
    for name in ("report_failures", "notify", "heartbeat"):
        monkeypatch.setattr(dor, name, lambda *a, **k: "none")
    monkeypatch.setattr(sys, "argv", ["linear-dor-drafter.py", "--apply"])

    def run(linear, answer):
        sent = []
        monkeypatch.setattr(dor, "_linear", lambda: linear)
        monkeypatch.setattr(dor.lean_call, "run", lambda argv, **_kwargs: (
            sent.append(argv[2]), subprocess.CompletedProcess(argv, 0, answer, ""))[1])
        assert dor.main() == 0
        return sent
    return run


@pytest.mark.parametrize("kind", REFUSED)
def test_a_refused_redraft_stays_held_and_the_next_one_hears_why(kind, night):
    answer, why = REFUSED[kind]
    linear = Linear("Founder text.\n\n" + OLD)
    night(linear, answer)
    text = linear.issue["description"]
    assert "needs-scope" in dor.label_names(linear.issue)
    assert dor.redraft_state(text) == (1, False) and "**Outcome:** old" in text and "one more thing" not in text
    sent, = night(linear, body())
    assert why in sent and "Founder text." in sent
    assert "needs-scope" not in dor.label_names(linear.issue)
    made = split._entry_from_dor("ASK-9001", "t", linear.issue["description"], exists=split._RepoExists(ROOT))
    assert made["allowed_files"][0] == DRAFTER


@pytest.mark.parametrize("kind", REFUSED)
def test_a_refused_first_draft_is_held_and_ends_after_three(kind, night):
    answer, why = REFUSED[kind]
    linear = Linear("Founder text, no section yet.", labels=())
    for n in (1, 2, 3):
        assert len(night(linear, answer)) == 1
        assert dor.redraft_state(linear.issue["description"]) == (n, False)
        assert "needs-scope" in dor.label_names(linear.issue)
        assert dor.receipts.pop() == (1, 1, 0) and "one more thing" not in linear.issue["description"]
    assert night(linear, answer) == []          # the terminal note, no model
    text = linear.issue["description"]
    assert dor.redraft_state(text) == (3, True) and text.startswith("Founder text, no section yet.")
    assert why in text.split("**Never written:**")[1]
    assert "names the files" in text.split("**Next step:**")[1].split("linear-worker.sh")[0]
    assert night(linear, answer) == [] and len(linear.writes) == 4


def test_a_section_written_meanwhile_is_not_held(night):
    linear = Linear("Founder text.", labels=())
    real = linear.graphql

    def moved(query, variables):
        if "issue(id:$id){\n" in query:
            linear.issue = {**linear.issue, "description": "Founder text.\n\n" + OLD}
        return real(query, variables)
    linear.graphql = moved
    night(linear, REFUSED["unknown"][0])
    assert linear.writes == []


def test_the_repo_is_searched_for_the_words_of_the_ticket(night, monkeypatch):
    sent, = night(Linear("The freshness check `reread_before_write` drops a write.\n\n" + OLD), body())
    assert f"\n- {DRAFTER}\n" in sent
    sent, = night(Linear("test_ticket_parts.py is slow.\n\n" + OLD), body())
    assert "\n- q-system/.q-system/tests/test_ticket_parts.py\n" in sent
    monkeypatch.setattr(dor, "ORDER_REPO", Path("/nonexistent"))
    sent, = night(Linear("`reread_before_write` drops a write.\n\n" + OLD), body())
    assert "could not be searched" in sent


def test_another_repository_is_not_judged_by_this_one(night):
    linear = Linear("`reread_before_write` drops a write.\n\n" + OLD, project="elsewhere")
    sent, = night(linear, REFUSED["unknown"][0])
    assert DRAFTER not in sent and "needs-scope" not in dor.label_names(linear.issue)
