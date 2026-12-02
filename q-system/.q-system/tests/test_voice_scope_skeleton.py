"""ASK-6173 step 8: the skeleton carries the voice-scope changes made in consulting (RULE-2026-12-01-VSCOPE).

Founder 2026-12-01: words need his voice when they leave this machine to a person. A reply to him is
not that. The full guards live in consulting (q-consult/pipeline/tests/test_voice_stop_gate_scope.py,
test_voice_dna_loader_intent.py); these pin the same behavior on the skeleton copies so a fanout
cannot quietly put the old ones back.
"""
import importlib.util
import pathlib

import pytest

SCRIPTS = pathlib.Path(__file__).resolve().parents[1] / "scripts"


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


gate = _load("vsg_skeleton_scope", "voice-stop-gate.py")
loader = _load("vdl_skeleton_scope", "voice-dna-loader.py")

ANALYSIS = ("- the replay found 83% of holds were analysis replies\n"
            "- the email draft check fired on a note to you, not on a draft\n"
            "- lowercase bullets are how I write to you\n"
            "Nothing here is going to anyone else, so nothing here needs your voice.\n")
FENCED = ("Here's the LinkedIn post:\n\n```draft\nThe audit found the gate green and the test never ran. "
          "Nobody owned the handoff after the form submitted, and the queue kept growing.\n```\n")
INLINE = ("Here's the LinkedIn post: The audit found the gate green and the test never ran. Nobody owned "
          "the handoff after the form submitted, and the queue kept growing for a month.")


def test_a_reply_to_the_founder_lints_nothing_but_a_set_off_draft_still_does():
    assert gate.extract_publishable(ANALYSIS) and gate.extract_lintable(ANALYSIS) == ""
    assert "audit found the gate green" in gate.extract_lintable(FENCED)


def test_extract_publishable_is_not_narrowed():
    # the gtm chat gates and the route path import it (consulting PR #724 review)
    assert "audit found the gate green" in gate.extract_publishable(INLINE)
    assert gate.extract_lintable(INLINE) == ""


@pytest.mark.parametrize("prompt", ("write me a linkedin post about clickfix", "draft a reply to Olivia",
                                    "make me a linkedin post about detection debt", "in my voice pls"))
def test_the_loader_injects_on_writing_intent(prompt):
    assert loader.looks_like_writing_request(prompt, classifier=None)


@pytest.mark.parametrize("prompt", ("type Canva into the tiktok ad library search box", "what is this hook doing",
                                    "check the policy text on this page", "run the reply-rate query",
                                    "how many edits did the gate block",
                                    "show me the thread state for this message",
                                    "write a test for the linkedin post ranking code"))
def test_the_loader_injects_nothing_on_a_prompt_that_only_shares_a_word(prompt):
    assert not loader.looks_like_writing_request(prompt, classifier=None)


SECTION = ("Result from the lane.\n\n=== DRAFT ===\nThe audit found the gate green and the test "
           "never ran. Nobody owned the handoff.\n=== ROUTE RECEIPT ===\n{}\n")
QUOTING_REPLY = ("The lane printed this:\n```\n=== DRAFT ===\nMost teams drown their analysts in dashboards "
                 "and call it visibility. The dashboard is not the decision.\n```\n\nSo the section marker "
                 "is what the regex keys on. Nothing above went to anyone.\nI will post the numbers on the "
                 "issue and then stop for the night.\n")


def test_a_draft_section_is_linted_and_one_quoted_in_a_fence_is_not():
    # the === DRAFT === branch is the only genuinely new extraction; deleting it must turn this red
    assert "audit found the gate green" in gate.extract_lintable(SECTION)
    assert gate.extract_lintable(QUOTING_REPLY) == ""


def _settings(root, text):
    (root / ".claude").mkdir(parents=True, exist_ok=True)
    (root / ".claude" / "settings.json").write_text(text)


def test_the_narrowing_applies_only_where_an_exit_gate_stands_behind_the_lint(monkeypatch, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(pathlib.Path, "home", classmethod(lambda cls: home))
    monkeypatch.setattr(gate, "INSTANCE_ROOT", tmp_path / "instance")
    assert gate.voice_scope_active() is False          # another founder's instance: whole-message lint
    _settings(tmp_path / "instance", '{"hooks": {"Stop": ["voice-stop-gate.py"]}}')
    assert gate.voice_scope_active() is False          # the Stop gate alone is not an exit gate
    _settings(home, '{"hooks": {"PreToolUse": ["python3 outbound_gate.py"]}}')
    assert gate.voice_scope_active() is True           # a user-level exit gate stands behind it
    _settings(home, "{}")
    _settings(tmp_path / "instance", '{"hooks": {"PreToolUse": ["python3 automation/chrome_exit_gate.py"]}}')
    assert gate.voice_scope_active() is True           # or the instance's own


def _main(monkeypatch, tmp_path, reply, active, calls):
    import io
    import json
    path = tmp_path / "t.jsonl"

    def rec(text, role):
        return {"type": role, "isSidechain": False, "userType": "external",
                "message": {"role": role, "content": [{"type": "text", "text": text}]}}
    path.write_text("\n".join(json.dumps(r) for r in (rec("what did the replay find", "user"),
                                                       rec(reply, "assistant"))), encoding="utf-8")
    monkeypatch.setattr(gate, "INSTANCE_ROOT", tmp_path)
    monkeypatch.setattr(gate, "voice_scope_active", lambda: active)
    monkeypatch.setattr(gate, "run_check", lambda *a, **k: (calls.append("lint") or (2, "voice violations")))
    monkeypatch.setattr(gate, "request_is_current", lambda *_: True)
    monkeypatch.setattr("sys.argv", ["voice-stop-gate.py"])
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"transcript_path": str(path)})))
    monkeypatch.setattr("sys.stderr", io.StringIO())
    with pytest.raises(SystemExit) as exit_info:
        gate.main()
    return exit_info.value.code


def test_main_lints_an_inline_draft_where_the_registry_is_absent_and_not_where_it_exists(monkeypatch, tmp_path):
    calls = []
    assert _main(monkeypatch, tmp_path, INLINE, False, calls) == 2 and calls   # the skeleton default: held
    calls = []
    assert _main(monkeypatch, tmp_path, INLINE, True, calls) == 0 and not calls  # this machine: exit gates apply


def test_main_never_lints_an_analysis_reply_where_the_registry_exists(monkeypatch, tmp_path):
    calls = []
    assert _main(monkeypatch, tmp_path, ANALYSIS, True, calls) == 0 and not calls


@pytest.mark.parametrize("prompt", ("what should I write to him", "rewrite this", "polish this version"))
def test_the_loader_keeps_his_own_iteration_asks(prompt):
    assert loader.looks_like_writing_request(prompt, classifier=None)


@pytest.mark.parametrize("prompt", ("rewrite this test", "polish the regex", "redraft the migration"))
def test_a_bare_iteration_verb_about_code_injects_nothing(prompt):
    # review of #729: the bare verbs skipped the code guard and flipped engineering prompts to inject
    assert not loader.looks_like_writing_request(prompt, classifier=None)
