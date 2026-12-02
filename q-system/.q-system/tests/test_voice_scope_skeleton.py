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
