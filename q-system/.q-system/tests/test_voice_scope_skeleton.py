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
    assert gate.extract_publishable(ANALYSIS) == ""
    assert gate.extract_lintable(ANALYSIS) == ""
    assert "audit found the gate green" in gate.extract_lintable(FENCED)


def test_extract_publishable_drops_an_inline_draft_without_a_set_off_block():
    # ASK-6173: publish words alone do not turn an ordinary chat reply into a post.
    assert gate.extract_publishable(INLINE) == ""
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


OPT_IN = ("q-system", ".q-system", "data", "voice-scope-lint.json")


@pytest.mark.parametrize("content, want", (
    (None, False),                          # absent: any other instance keeps the whole-message lint
    (b'{"narrow": true}', True),            # the instance declared that an exit gate stands behind it
    (b'{"narrow": false}', False),
    (b'{"narrow": "true"}', False),         # only the JSON literal true opts in
    (b'[true]', False),                     # wrong shape
    (b'{"narrow": tru', False),             # corrupt
    (b'\xff\xfe{"narrow": true}', False),   # non-UTF-8 (review of #729: it used to raise out of main)
))
def test_the_narrowing_is_on_only_where_the_instance_opted_in(monkeypatch, tmp_path, content, want):
    # RCA 2026-12-02 (rca-stop-gate-narrowing-predicate): three probes of other components' config each
    # met a login or instance they misread; the instance now declares it, so there is a ground truth.
    monkeypatch.setattr(gate, "INSTANCE_ROOT", tmp_path)
    if content is not None:
        f = tmp_path.joinpath(*OPT_IN)
        f.parent.mkdir(parents=True)
        f.write_bytes(content)
    assert gate.voice_scope_active() is want


def test_a_directory_where_the_opt_in_file_should_be_is_not_narrowed(monkeypatch, tmp_path):
    monkeypatch.setattr(gate, "INSTANCE_ROOT", tmp_path)
    tmp_path.joinpath(*OPT_IN).mkdir(parents=True)
    assert gate.voice_scope_active() is False


def test_settings_naming_an_exit_gate_do_not_turn_the_narrowing_on(monkeypatch, tmp_path):
    # the old probe read settings.json; a settings file is not the declaration (#976 round 3: it ignored
    # CLAUDE_CONFIG_DIR and turned the narrowing on under the bot logins)
    home = tmp_path / "home"
    for root in (home, tmp_path):
        (root / ".claude").mkdir(parents=True, exist_ok=True)
        (root / ".claude" / "settings.json").write_text(
            '{"hooks": {"PreToolUse": [{"hooks": [{"command": "python3 outbound_gate.py chrome_exit_gate.py"}]}]}}')
    monkeypatch.setattr(pathlib.Path, "home", classmethod(lambda cls: home))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(home / ".claude"))
    monkeypatch.setattr(gate, "INSTANCE_ROOT", tmp_path)
    assert gate.voice_scope_active() is False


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


def test_main_lints_a_set_off_draft_but_not_an_inline_one(monkeypatch, tmp_path):
    calls = []
    assert _main(monkeypatch, tmp_path, FENCED, False, calls) == 2 and calls
    calls = []
    assert _main(monkeypatch, tmp_path, INLINE, False, calls) == 0 and not calls
    calls = []
    assert _main(monkeypatch, tmp_path, INLINE, True, calls) == 0 and not calls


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


@pytest.mark.parametrize("prompt", ("polish this before I ship the fix", "what should I say to him about the bug"))
def test_a_code_noun_outside_the_verb_window_does_not_drop_a_writing_ask(prompt):
    # #976 round 3: reading the whole prompt for a code noun dropped this ask. The object of a bare
    # verb sits in the 3 words after it; a code noun further on belongs to another clause.
    assert loader.looks_like_writing_request(prompt, classifier=None), prompt


@pytest.mark.parametrize("prompt", ("rephrase the commit message", "redraft the PR description",
                                    "polish the migration script before I run it",
                                    "what should I write in the test docstring",
                                    "what should we say in the hook refusal"))
def test_a_code_noun_inside_the_verb_window_injects_nothing(prompt):
    # the "what should I write" pattern skips on a code noun too (#976 round 3 brief)
    assert not loader.looks_like_writing_request(prompt, classifier=None), prompt


@pytest.mark.parametrize("prompt, want", (
    ("We shipped the audit.\n\nNobody owned the handoff after the form submitted.\n\nedit this", True),
    ("edit the regex so it anchors", False),
    ("edit this file to add the import", False),
))
def test_edit_this_after_a_pasted_post_is_a_writing_ask(prompt, want):
    # test_turn_classifier.py::test_a_pasted_post_gets_the_voice_payload was green on main and red on
    # #976: the old list matched "edit", the bare-verb list did not
    assert loader.looks_like_writing_request(prompt, classifier=None) is want, prompt


@pytest.mark.parametrize("prompt", ("edit the docstring in the parser so it matches", "edit CLAUDE.md to add the new rule",
                                    "edit settings.json and add the hook", "edit line 42 of the loader",
                                    "edit it so the import is at the top", "edit the readme",
                                    "please edit the assertion in that spec"))
def test_edit_is_not_a_bare_trigger(prompt):
    # #976 round 4: "edit" as a bare verb flipped 10 of 10 engineering prompts to inject; only a
    # closing "edit this" under pasted text is an ask about words
    assert not loader.looks_like_writing_request(prompt, classifier=None), prompt


@pytest.mark.parametrize("prompt", ("what should I write to the PR author about this", "what should I say to the job candidate",
                                    "what should I post about the bug bounty we paid",
                                    "what should I send the client about the fix we shipped",
                                    "what should I reply to the commit author"))
def test_what_should_i_write_to_a_person_is_kept_when_a_code_word_names_who_or_what(prompt):
    # #976 round 4: the code-noun skip on this pattern dropped 3 of 5 person-directed asks; it now skips
    # only "what should I write IN <code thing>"
    assert loader.looks_like_writing_request(prompt, classifier=None), prompt


def test_knowledge_supply_uses_the_guarded_intent_not_the_raw_patterns():
    # #976 round 4: knowledge_supply ran INTENT_PATTERNS raw, so the code-noun window never applied there
    import importlib.util as _u
    spec = _u.spec_from_file_location("ks_followup", SCRIPTS / "knowledge_supply.py")
    ks = _u.module_from_spec(spec)
    spec.loader.exec_module(ks)
    import datetime as _dt
    acme = [{"name": "acme"}]
    assert ks.classify("rewrite the migration script for acme", acme, [], _dt.date(2026, 12, 2))[0] == "entity_lookup"
    assert ks.classify("polish the acme config file", acme, [], _dt.date(2026, 12, 2))[0] == "entity_lookup"
    assert ks.classify("draft a linkedin post about acme", acme, [], _dt.date(2026, 12, 2))[0] == "writing"


def test_the_skeleton_itself_ships_no_opt_in_file():
    # #976 round 4: "the skeleton ships no such file" was a docstring claim; committing it here would
    # narrow every instance the sync reaches. Runs only in kipi-system (kipi-update.sh marks it); an
    # instance that opted in carries the file on purpose.
    root = gate.INSTANCE_ROOT
    if not (root / "kipi-update.sh").exists():
        pytest.skip("not the kipi-system skeleton")
    assert not root.joinpath(*gate.VOICE_SCOPE_LINT_OPT_IN).exists()


# --- ASK-6173 step 7: the rule and the skill say what the code reads ----------------------------
# The text lives here, not in an instance: rules and plugins/kipi-core are skeleton-owned, so a
# consulting-only edit reverted at the next sync (consulting PR #731 review, major). Generic wording
# because this repo is public. An instance registry's `definition` must equal DEFINITION too.
DEFINITION = ("Words need the founder's voice when they leave this machine to a person "
              "who will read them as written by the founder.")
REPO = pathlib.Path(__file__).resolve().parents[3]
VSCOPE_RULE = REPO / ".claude" / "rules" / "voice-scope.md"
SKILL = REPO / "plugins" / "kipi-core" / "skills" / "founder-voice" / "SKILL.md"


def _skill_description(text):
    import re
    found = re.search(r'(?m)^description:\s*"(.*)"\s*$', text)
    return found.group(1) if found else ""


def _vscope_rule_problems(rule_text, skill_text):
    problems = []
    if "Rule-ID: RULE-2026-12-01-VSCOPE" not in rule_text:
        problems.append("no Rule-ID line")
    if DEFINITION not in rule_text:
        problems.append("the rule does not state the definition")
    if DEFINITION not in _skill_description(skill_text):
        problems.append("the founder-voice skill description does not carry the definition")
    if "/".join(gate.VOICE_SCOPE_LINT_OPT_IN) not in rule_text:
        problems.append("the rule does not name the opt-in path the gate reads")
    if '{"narrow": true}' not in rule_text:
        problems.append('the rule does not name the {"narrow": true} content')
    return problems


def test_the_vscope_rule_and_the_skill_carry_one_definition_and_the_opt_in_the_gate_reads():
    assert _vscope_rule_problems(VSCOPE_RULE.read_text("utf-8"), SKILL.read_text("utf-8")) == []


def test_the_vscope_rule_check_can_fail():
    # Controls: each planted defect must be caught, or the check above proves nothing.
    rule, skill = VSCOPE_RULE.read_text("utf-8"), SKILL.read_text("utf-8")
    old_skill = skill.replace(_skill_description(skill), "Founder voice enforcement for all written output.")
    assert _vscope_rule_problems(rule, old_skill)
    assert _vscope_rule_problems(rule.replace(DEFINITION, ""), skill)
    assert _vscope_rule_problems(rule.replace("voice-scope-lint.json", "voice-scope.json"), skill)
    assert _vscope_rule_problems(rule.replace("RULE-2026-12-01-VSCOPE", "RULE-X"), skill)
