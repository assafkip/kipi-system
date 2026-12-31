"""An OpenCode failure is one metered failure, never a second unmetered provider.

The review of PR #72 measured the defect: a non-zero `opencode run` fell through
to the Claude branch, so one gate admission invoked two providers and the ledger
held only Claude's row. These tests pin the refusal and the ledger row.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from voiceloop import model_gate, prompt_render, usage_ledger  # noqa: E402


class _Done:
    def __init__(self, returncode, stdout="", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def _isolate(tmp_path, monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("CHIEF_JOB", raising=False)
    monkeypatch.setenv("OPENCODE", "1")
    monkeypatch.setenv("OPENCODE_MODEL", "opencode-test-model")
    monkeypatch.setenv(usage_ledger.LEDGER_ENV, str(tmp_path / "usage.jsonl"))
    monkeypatch.setenv("KIPI_MODEL_GATE_DIR", str(tmp_path / "gate"))
    monkeypatch.setenv("KIPI_MODEL_GATE_MODE", "enforce")
    monkeypatch.setattr(model_gate, "_notify", lambda text: None)
    monkeypatch.setattr(prompt_render.shutil, "which", lambda name: "/fake/opencode")
    claude = tmp_path / "claude"
    claude.write_text("")
    return str(claude)


def _gate_calls(tmp_path):
    rows = []
    for name in os.listdir(tmp_path / "gate"):
        with open(tmp_path / "gate" / name) as fh:
            rows += [json.loads(line) for line in fh if line.strip()]
    return [r for r in rows if r.get("kind") == "call"]


def _providers(monkeypatch, opencode):
    calls = []
    answer = json.dumps({
        "type": "result", "subtype": "success", "is_error": False,
        "result": "claude answer", "total_cost_usd": 0.0, "modelUsage": {},
    })

    def fake_run(argv, **kwargs):
        calls.append(list(argv))
        if argv[0] == "opencode":
            return opencode
        return _Done(0, answer)

    monkeypatch.setattr(prompt_render.subprocess, "run", fake_run)
    return calls


def test_a_nonzero_opencode_exit_refuses_instead_of_calling_claude(tmp_path, monkeypatch):
    binary = _isolate(tmp_path, monkeypatch)
    calls = _providers(monkeypatch, _Done(9, stderr="opencode exploded"))

    assert prompt_render.run_model("p", binary, caller="job") is None

    assert [c[0] for c in calls] == ["opencode"], "a failed OpenCode call reached Claude"
    assert len(_gate_calls(tmp_path)) == 1
    [row] = usage_ledger.read()
    assert row["kind"] == "failure"
    assert row["subtype"] == "failed:opencode exit 9"
    assert row["job"] == "job" and row["is_error"] is True


def test_a_normal_claude_call_is_still_the_only_metered_call(tmp_path, monkeypatch):
    binary = _isolate(tmp_path, monkeypatch)
    monkeypatch.delenv("OPENCODE", raising=False)
    calls = _providers(monkeypatch, _Done(0))

    assert prompt_render.run_model("p", binary, caller="job") == "claude answer\n"

    assert [c[0] for c in calls] == [binary]
    [row] = usage_ledger.read()
    assert row["kind"] == "run" and row["subtype"] == "success"