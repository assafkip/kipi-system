#!/usr/bin/env python3
"""Tests for the Miyo KB hooks: miyo-session-pull.py and miyo-research-gate.py."""
import importlib.util
import json
import os
import stat
import subprocess
import sys

import pytest

SCRIPTS = os.path.dirname(os.path.abspath(__file__))


def load(name):
    spec = importlib.util.spec_from_file_location(
        name, os.path.join(SCRIPTS, name + ".py")
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


pull = load("miyo-session-pull")
gate = load("miyo-research-gate")


def write_stub_miyo(tmp_path, payload):
    stub = tmp_path / "fake-miyo"
    stub.write_text(
        "#!/bin/sh\n" + "printf '%s' " + json.dumps(json.dumps(payload)) + "\n"
    )
    stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
    return str(stub)


class TestScope:
    def test_default_scope_matches_consulting(self):
        assert pull.in_scope("/Users/x/projects/consulting/projects/foo")
        assert gate.in_scope("/Users/x/projects/consulting/projects/foo")

    def test_default_scope_rejects_outside(self):
        assert not pull.in_scope("/Users/x/other")
        assert not gate.in_scope("/Users/x/other")

    def test_empty_scope_allows_anywhere(self, monkeypatch):
        monkeypatch.setenv("MIYO_KB_SCOPE", "")
        assert pull.in_scope("/anywhere")
        assert gate.in_scope("/anywhere")


class TestSessionPull:
    def test_build_queries_uses_folder_name(self):
        q = pull.build_queries("/tmp/consulting/projects/example_client_project")
        assert q[0] == "example_client_project"
        assert "example_client_project" in q[1]

    def test_run_search_parses_json_list(self, tmp_path):
        payload = [
            {"file_path": "a/b.md", "title": "T", "snippet": "s" * 200},
            {"path": "c/d.md"},
        ]
        monkey_bin = write_stub_miyo(tmp_path, payload)
        orig = pull.MIYO_BIN
        pull.MIYO_BIN = monkey_bin
        try:
            hits = pull.run_search("q")
        finally:
            pull.MIYO_BIN = orig
        assert len(hits) == 2
        assert hits[0][0] == "a/b.md" and len(hits[0][2]) == 160

    def test_run_search_fail_open_on_bad_output(self, tmp_path):
        broken = tmp_path / "broken-miyo"
        broken.write_text("#!/bin/sh\necho 'not json'\n")
        broken.chmod(broken.stat().st_mode | stat.S_IEXEC)
        orig = pull.MIYO_BIN
        pull.MIYO_BIN = str(broken)
        try:
            assert pull.run_search("q") == []
        finally:
            pull.MIYO_BIN = orig

    def test_render_caps_and_dedupes(self):
        hits = [("same.md", "t", "s"), ("same.md", "t2", "s2"), ("other.md", "o", "")]
        text = pull.render("/x/consulting/p", ["q1"], [hits])
        assert text.count("same.md") == 1
        assert len(text) <= pull.MAX_CHARS

    def test_main_silent_when_missing_binary(self, tmp_path, capsys):
        rc = subprocess.run(
            [sys.executable, os.path.join(SCRIPTS, "miyo-session-pull.py")],
            input=json.dumps({"cwd": str(tmp_path)}),
            env={**os.environ, "MIYO_BIN": str(tmp_path / "nope")},
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert rc.returncode == 0
        assert rc.stdout == ""


class TestGateScan:
    def test_counts_research_and_miyo(self, tmp_path):
        t = tmp_path / "transcript.jsonl"
        rows = [
            {"type": "assistant", "message": {"content": [{"name": "Grep"}]}},
            {"type": "assistant", "message": {"content": [{"name": "Glob"}]}},
        ]
        lines = [json.dumps(r) for r in rows]
        lines.append('{"tool_name":"mcp__miyo__search","input":{"query":"x"}}')
        t.write_text("\n".join(lines))
        research, used = gate.scan_transcript(str(t))
        assert research == 2
        assert used is True

    def test_bash_miyo_counts_as_used(self, tmp_path):
        t = tmp_path / "transcript.jsonl"
        t.write_text('{"name":"Bash","command":"~/.miyo/bin/miyo search \\"q\\""}\n')
        research, used = gate.scan_transcript(str(t))
        assert used is True

    def test_no_miyo_detected(self, tmp_path):
        t = tmp_path / "transcript.jsonl"
        t.write_text('{"name":"Grep"}\n{"name":"Read"}\n')
        research, used = gate.scan_transcript(str(t))
        assert research == 1
        assert used is False


class TestGateDecide:
    def test_blocks_over_threshold_without_miyo(self):
        block, msg = gate.decide(5, False, 4)
        assert block is True
        assert "miyo search" in msg

    def test_passes_under_threshold(self):
        assert gate.decide(3, False, 4) == (False, None)

    def test_passes_once_miyo_used_even_over_threshold(self):
        assert gate.decide(50, True, 4) == (False, None)

    def test_message_names_kill_switch(self):
        _, msg = gate.decide(9, False, 4)
        assert "MIYO_GATE_OFF" in msg


class TestGateMain:
    BASE = {
        "tool_name": "Grep",
        "cwd": "/Users/x/projects/consulting/projects/p",
    }

    def run_gate(self, tmp_path, payload):
        return subprocess.run(
            [sys.executable, os.path.join(SCRIPTS, "miyo-research-gate.py")],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            timeout=30,
            cwd=str(tmp_path),
        )

    def make_transcript(self, tmp_path, n_grep=6, miyo=False):
        t = tmp_path / "t.jsonl"
        lines = ['{"name":"Grep"}'] * n_grep
        if miyo:
            lines.append('{"name":"mcp__miyo__search"}')
        t.write_text("\n".join(lines))
        return str(t)

    def test_blocks_at_threshold(self, tmp_path, monkeypatch):
        monkeypatch.setenv("MIYO_GATE_THRESHOLD", "4")
        p = dict(self.BASE, transcript_path=self.make_transcript(tmp_path))
        rc = self.run_gate(tmp_path, p)
        assert rc.returncode == 2
        assert "miyo" in rc.stderr.lower()

    def test_passes_with_miyo_in_transcript(self, tmp_path, monkeypatch):
        monkeypatch.setenv("MIYO_GATE_THRESHOLD", "4")
        p = dict(
            self.BASE,
            transcript_path=self.make_transcript(tmp_path, miyo=True),
        )
        rc = self.run_gate(tmp_path, p)
        assert rc.returncode == 0

    # ASK-2637. A subagent's event carries the PARENT's transcript_path plus its own
    # agent_id; its records live in <session>/subagents/agent-<agent_id>.jsonl.
    @pytest.mark.parametrize("searched,caller,blocked", [
        ("own", "one", False),       # the alert: its own search never released it
        ("parent", "one", False),    # as today
        ("nobody", "one", True),
        ("sibling", "one", True),    # another agent's search is not this agent's
        ("sibling", None, True),     # nor the parent's
    ])
    def test_a_subagent_is_released_by_its_own_or_its_parents_search_only(
            self, tmp_path, monkeypatch, searched, caller, blocked):
        monkeypatch.delenv("MIYO_GATE_OFF", raising=False)
        monkeypatch.setenv("MIYO_GATE_THRESHOLD", "4")
        search = '{"name":"mcp__miyo__search"}\n'
        side = tmp_path / "s" / "subagents"
        side.mkdir(parents=True)
        logs = {"parent": tmp_path / "s.jsonl", "own": side / "agent-one.jsonl",
                "sibling": side / "agent-two.jsonl"}
        for who, log in logs.items():
            log.write_text('{"name":"Grep"}\n' * 5 + (search if who == searched else ""))
        p = dict(self.BASE, tool_name="WebSearch", transcript_path=str(logs["parent"]))
        if caller:
            p["agent_id"] = caller
        rc = self.run_gate(tmp_path, p)
        assert rc.returncode == (2 if blocked else 0), rc.stderr

    def test_a_subagents_own_research_adds_no_new_block(self, tmp_path, monkeypatch):
        """Its log may only release. Some agents have neither Miyo nor a shell, so
        counting their searches here would stop them with no way on."""
        monkeypatch.setenv("MIYO_GATE_THRESHOLD", "4")
        side = tmp_path / "s" / "subagents"
        side.mkdir(parents=True)
        (tmp_path / "s.jsonl").write_text('{"name":"Read"}\n')
        (side / "agent-one.jsonl").write_text('{"name":"Grep"}\n' * 5)
        p = dict(self.BASE, transcript_path=str(tmp_path / "s.jsonl"), agent_id="one")
        assert self.run_gate(tmp_path, p).returncode == 0

    def test_a_subagent_without_a_log_yet_is_judged_on_its_parents(self, tmp_path, monkeypatch):
        monkeypatch.setenv("MIYO_GATE_THRESHOLD", "4")
        p = dict(self.BASE, transcript_path=self.make_transcript(tmp_path), agent_id="new")
        assert self.run_gate(tmp_path, p).returncode == 2

    def test_fails_open_without_transcript(self, tmp_path):
        p = dict(self.BASE, transcript_path="/nonexistent/t.jsonl")
        rc = self.run_gate(tmp_path, p)
        assert rc.returncode == 0

    def test_ignores_non_research_tools(self, tmp_path, monkeypatch):
        monkeypatch.setenv("MIYO_GATE_THRESHOLD", "1")
        p = dict(
            self.BASE,
            tool_name="Read",
            transcript_path=self.make_transcript(tmp_path),
        )
        rc = self.run_gate(tmp_path, p)
        assert rc.returncode == 0

    def test_out_of_scope_never_blocks(self, tmp_path, monkeypatch):
        monkeypatch.setenv("MIYO_GATE_THRESHOLD", "1")
        p = dict(
            self.BASE,
            cwd="/Users/somewhere/else",
            transcript_path=self.make_transcript(tmp_path),
        )
        rc = self.run_gate(tmp_path, p)
        assert rc.returncode == 0

    def test_malformed_stdin_fails_open(self, tmp_path):
        rc = subprocess.run(
            [sys.executable, os.path.join(SCRIPTS, "miyo-research-gate.py")],
            input="not json at all {{{",
            capture_output=True,
            text=True,
            timeout=30,
            cwd=str(tmp_path),
        )
        assert rc.returncode == 0
