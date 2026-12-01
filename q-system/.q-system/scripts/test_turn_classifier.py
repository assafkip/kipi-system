#!/usr/bin/env python3
"""Tests for turn_classifier.py and the three UserPromptSubmit injectors that use it.

ASK-2511. Fixtures are generic paraphrases of real turns from one long session,
kept to their SHAPE (length, envelope, verbs, pasted body). No names, paths or
clients: this repo is public.

Every hook test runs a COPY of the hook in a temp dir, with HOME and the project
dir pointed at temp, so nothing here reads or writes a live corpus or ledger.
Run: python3 -m pytest q-system/.q-system/scripts/test_turn_classifier.py -q
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run_type  # noqa: E402

# At import, not in conftest or setUpModule (ASK-6020, PR #953 round 3): the manifest
# declares this file `runner: python3`, so `python3 test_turn_classifier.py` never
# loads conftest.py. Inside a fleet job should_inject() read the inherited
# KIPI_AGENT and 17 of 24 went red while CI stayed green. Import time runs under
# every runner. test_run_type.TestOwningTestsHoldInAFleetJob fails if this goes.
for _k in run_type.FLEET_ENV:
    os.environ.pop(_k, None)

import turn_classifier as tc  # noqa: E402

NOTIFICATION = (
    "<task-notification>\n<task-id>a0000000000000001</task-id>\n"
    "<status>completed</status>\n"
    "<summary>Agent \"Draft five posts\" finished</summary>\n"
    "<result>Drafted the reply and the post, fixed the failing test, wired the hook, "
    "and wrote the email. Commit pushed; the gate is green.</result>\n"
    "</task-notification>"
)
SYSTEM_NOTIFICATION = (
    "<system-reminder>\n[SYSTEM NOTIFICATION - NOT USER INPUT]\n"
    "This is an automated background-task event, NOT a message from the user.\n"
    "</system-reminder>\n" + NOTIFICATION
)
PASTED_POST = (
    "here is my version, use this one\n\n"
    "Most teams think the dashboard is the product.\n\n"
    "It is not. The product is the decision someone makes after reading it."
)

SHOULD_SKIP = [
    NOTIFICATION,
    SYSTEM_NOTIFICATION,
    "<task-notification>\n<task-id>b1</task-id>\n<summary>Background command "
    "\"Locate draft files\" completed (exit code 0)</summary>\n</task-notification>",
    "ok",
    "go",
    "yes",
    "done?",
    "how much longer",
    "what now?",
    "still going?",
    "is this done/",
    "whats working now?>",
    "go to round 3",
    "Has it been longer than 25 minutes",
    "Why is this taking so long?",
    "what is making it run for 13 minutes?",
    "explain whats going on simply",
]

SHOULD_INJECT = [
    "write the post",
    "draft a reply",
    "rewrite this so it sounds like me",
    "can you draft an email to the client about the delay",
    "reply to this comment for me",
    "Make it into a LinkedIn post about the audit",
    "draft three tweets from this idea",
    "write a short newsletter intro about the launch",
    PASTED_POST,
    "<pasted_content id=\"x1\">\nsome long text the founder pasted\n</pasted_content>\nfix this",
    "1. not actionable\n2. too technical\n3. makes no sense",
    "did you show me examples of posts?",
    "edit it",
    "polish this",
    "reword the opener",
    "pitch it to them",
    "counter-offer at the higher number",
]

# Neither class: each injector keeps its own trigger. Listed so a future widening
# of "status" that swallows real design questions turns this red.
SHOULD_FALL_THROUGH = [
    "Would this mechanism be different and separate from the voice loop?",
    "I need you to identify why this is taking so long exactly. This is taking way too long.",
    "you can turn off the number check",
    # A short question that NAMES someone is a knowledge lookup, not a status
    # check (PR #523 CI: test_knowledge_supply went red on exactly this shape).
    "what do we know about Jordan Example",
    "is Acme Widgets still waiting on us?",
]


class TestClassifier(unittest.TestCase):
    def test_fixture_counts_meet_the_spec(self):
        self.assertGreaterEqual(len(SHOULD_SKIP), 10)
        self.assertGreaterEqual(len(SHOULD_INJECT), 10)

    def test_skips(self):
        for p in SHOULD_SKIP:
            with self.subTest(p=p[:40]):
                self.assertFalse(tc.should_inject(p), tc.classify(p))

    def test_injects(self):
        for p in SHOULD_INJECT:
            with self.subTest(p=p[:40]):
                self.assertEqual(tc.classify(p), "writing")
                self.assertTrue(tc.should_inject(p))

    def test_falls_through_to_each_hooks_own_trigger(self):
        for p in SHOULD_FALL_THROUGH:
            with self.subTest(p=p[:40]):
                self.assertEqual(tc.classify(p), "other")

    def test_a_notification_full_of_writing_verbs_is_still_a_notification(self):
        # The exact defect: agent prose says draft/post/reply/email.
        self.assertTrue(tc.has_writing_verb(NOTIFICATION))
        self.assertEqual(tc.classify(NOTIFICATION), "notification")

    def test_every_harness_opener_the_stop_gate_knows_is_a_notification(self):
        # One authority (voice-stop-gate._INJECTED_OPENER). A peer session's
        # message and the bare SYSTEM NOTIFICATION opener were the two a second
        # list missed (consulting PR #226 review).
        for head in ("<task-notification>", "<system-reminder>", "<cross-session-message>",
                     "<local-command-stdout>", "<user-prompt-submit-hook>",
                     "[SYSTEM NOTIFICATION] peer done"):
            p = head + "\nhere is my version\nline one\n\nline two\n\nline three"
            with self.subTest(head=head):
                self.assertEqual(tc.classify(p), "notification")

    def test_a_slash_command_turn_is_his_turn(self):
        p = ("<command-message>voiceloop</command-message>\n<command-name>/voiceloop</command-name>\n"
             "<command-args>draft a post about the audit</command-args>")
        self.assertNotEqual(tc.classify(p), "notification")

    def test_engineering_class(self):
        # ASK-6058. Shapes from the 2026-11-30 replay of 828 interactive prompts.
        eng = [
            "go and close the gap that focus_add.py will close",
            "Fix the failing hook test in run_type.py, then open PR #12.\nRun pytest again.\nDo not merge.",
            "<bash-stdout>3 files changed</bash-stdout><bash-stderr></bash-stderr>",
            "\n\n<pasted_content id=\"a1\">\nToken program, round 2. Read the plan first.\n"
            "Work only in your own git worktree, branch sana/ask-6058.\n</pasted_content>",
            # Lowercase marks count (round 1, minor 4).
            "fix the failing test for ask-6058 and open pr #12 now please",
        ]
        for p in eng:
            with self.subTest(p=p[:40]):
                self.assertEqual(tc.classify(p), "engineering")
        content = [
            "draft a LinkedIn post about how run_type.py cut our tokens",
            "draft a post about how run_type.py cut our tokens",
            "write a reply to her email about PR #12",
            "write a post about why we left Node.js",
            "rewrite the opening of my talk on how we killed pytest flakes",
            "rewrite this in my voice, it is for the ASK-6058 writeup",
            # His content with no writing verb: the noun is the ask.
            "tighten my talk on how we killed pytest flakes",
            "shorten the deck slide on run_type.py",
            "make the second paragraph shorter",
            PASTED_POST + "\n\nedit this",
            "here is my draft body\n\nWe cut 15k chars a turn in run_type.py.\n\nASK-6058 shipped it.\n\nedit this",
            # One writing word anywhere wins, however deep (round 1, major).
            "Continue the gate work in run_type.py.\n" + ("Keep every test green.\n" * 20)
            + "Then reply on the ticket with the proof.",
            "We moved the gate into run_type.py under ASK-6058.\n" + ("It measured the first request.\n" * 12)
            + "Turn this into a LinkedIn piece.",
            # Harness text that quotes a whole session keeps its old class.
            "This session is being continued from a previous conversation.\nrun_type.py\n\nmore",
        ]
        for p in content:
            with self.subTest(p=p[:40]):
                self.assertNotEqual(tc.classify(p), "engineering")

    def test_engineering_falls_back_to_its_old_class_outside_his_session(self):
        # This file scrubs the run-type env at import, so should_inject sees no
        # interactive entrypoint: an engineering turn injects exactly as before.
        p = "Fix the failing test in run_type.py.\nThen open PR #12.\nDo not merge."
        self.assertEqual(tc.classify(p), "engineering")
        self.assertEqual(tc._shape(p), "writing")
        self.assertTrue(tc.should_inject(p, "voice-dna-loader"))
        # A trivial-shaped one must stay silent as before. "engineering" is in no
        # _SILENT set, so only this case fails if the fallback is deleted (round 1,
        # minor 2: the writing-shaped case above passed with the fallback gone).
        short = "fix ASK-12"
        self.assertEqual(tc.classify(short), "engineering")
        self.assertEqual(tc._shape(short), "trivial")
        self.assertFalse(tc.should_inject(short, "voice-dna-loader"))

    def test_the_engineering_mark_is_linear_on_a_dense_line(self):
        # Round 1, minor 5: the old file alternative took 9.5s on 32 KB of "a.".
        import time
        for s in ("a." * 16000, "a.b/" * 8000, "x-" * 16000 + "."):
            t0 = time.perf_counter()
            tc.classify(s)
            self.assertLess(time.perf_counter() - t0, 0.5, s[:8])

    def test_typed_text_before_a_quoted_notification_is_not_silenced(self):
        p = "write a reply based on this:\n" + NOTIFICATION
        self.assertEqual(tc.classify(p), "writing")

    def test_cap_marks_the_cut_and_respects_the_share(self):
        big = ("line of context\n" * 2000)
        out = tc.cap(big, "knowledge-inject")
        self.assertLessEqual(len(out.encode()), tc.SHARES["knowledge-inject"])
        self.assertIn("cut at 4000 bytes", out)
        self.assertEqual(tc.cap("small", "knowledge-inject"), "small")

    def test_the_largest_real_lesson_fits_the_lessons_share(self):
        lessons = HERE.parent.parent / "lessons"
        if not lessons.is_dir():
            self.skipTest("no lessons corpus in this checkout")
        # README.md is the corpus's authoring instruction, not a lesson;
        # lessons-inject.py skips it (K5 grew it to 5986 bytes and this
        # test, which globbed it, went red on a file that is never injected).
        biggest = max(len(p.read_bytes()) for p in lessons.glob("*.md")
                      if p.name != "README.md")
        self.assertLess(biggest + 600, tc.SHARES["lessons-inject"])

    def test_turn_cap_is_the_sum_of_shares(self):
        self.assertEqual(tc.TURN_BYTE_CAP, sum(tc.SHARES.values()))


def _sandbox(scripts):
    """Copy the named scripts plus the classifier into a temp scripts dir."""
    root = Path(tempfile.mkdtemp(prefix="ask2511-"))
    sdir = root / "q-system" / ".q-system" / "scripts"
    sdir.mkdir(parents=True)
    for name in list(scripts) + ["turn_classifier.py", "voice-stop-gate.py"]:
        shutil.copy(HERE / name, sdir / name)
    (root / ".claude").mkdir()
    return root, sdir


def _run(script, prompt, root, extra_env=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE_", "KIPI_"))}
    env.update({"HOME": str(root / "home"), "CLAUDE_PROJECT_DIR": str(root),
                "KIPI_VOICE_DIR": str(root / "no-voice-corpus"), "TMPDIR": str(root / "tmp")})
    (root / "home").mkdir(exist_ok=True)
    (root / "tmp").mkdir(exist_ok=True)
    env.update(extra_env or {})
    payload = json.dumps({"prompt": prompt, "session_id": "s-" + str(abs(hash(prompt))), "cwd": str(root)})
    r = subprocess.run([sys.executable, str(script)], input=payload, capture_output=True,
                       text=True, env=env, cwd=str(root), timeout=60)
    assert r.returncode == 0, r.stderr
    return r.stdout


class TestVoiceLoader(unittest.TestCase):
    def setUp(self):
        self.root, self.sdir = _sandbox(["voice-dna-loader.py"])
        refs = self.root / "plugins" / "kipi-core" / "skills" / "founder-voice" / "references"
        refs.mkdir(parents=True)
        (refs / "voice-dna.md").write_text("VOICE-MARKER-7731\n" + ("a real voice rule line\n" * 120))
        self.hook = self.sdir / "voice-dna-loader.py"

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_a_writing_request_still_gets_the_voice_payload(self):
        out = _run(self.hook, "can you draft a reply to this comment", self.root)
        ctx = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("Writing request detected", ctx)
        self.assertIn("VOICE-MARKER-7731", ctx)

    def test_a_pasted_post_gets_the_voice_payload(self):
        out = _run(self.hook, PASTED_POST + "\n\nedit this", self.root)
        self.assertIn("VOICE-MARKER-7731", out)

    def test_a_notification_gets_nothing(self):
        self.assertEqual(_run(self.hook, NOTIFICATION, self.root), "")
        self.assertEqual(_run(self.hook, SYSTEM_NOTIFICATION, self.root), "")

    def test_status_questions_get_nothing(self):
        for p in ("how much longer", "ok", "go", "is this done?"):
            with self.subTest(p=p):
                self.assertEqual(_run(self.hook, p, self.root), "")

    def test_negative_control_the_same_words_without_the_envelope_fire(self):
        # Proves the empty result above comes from the gate, not from a broken
        # sandbox: the notification's own body, typed by a person, does inject.
        body = NOTIFICATION.split("<result>")[1].split("</result>")[0]
        self.assertIn("VOICE-MARKER-7731", _run(self.hook, body, self.root))

    def test_the_full_size_legacy_voice_payload_arrives_uncut(self):
        # PR #523 review, round 2: the real fallback is ~42 KB across TWO files,
        # and a 7,000-byte voice cap dropped writing-samples.md entirely. A small
        # fixture could not see that, so this one is producer-sized.
        refs = self.root / "plugins" / "kipi-core" / "skills" / "founder-voice" / "references"
        (refs / "voice-dna.md").write_text("VOICE-MARKER-7731\n" + ("a real voice rule line\n" * 1200))
        (refs / "writing-samples.md").write_text("SAMPLES-MARKER-4417\n" + ("a real sample line\n" * 800))
        out = _run(self.hook, "draft a reply to this comment", self.root)
        ctx = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertGreater(len(ctx.encode()), 40000)
        self.assertIn("SAMPLES-MARKER-4417", ctx)
        self.assertNotIn("cut at", ctx)

    def test_a_missing_classifier_fails_open_not_silent(self):
        (self.sdir / "turn_classifier.py").unlink()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE_", "KIPI_"))}
        env.update({"HOME": str(self.root / "home"), "CLAUDE_PROJECT_DIR": str(self.root),
                    "KIPI_VOICE_DIR": str(self.root / "none")})
        (self.root / "home").mkdir(exist_ok=True)
        r = subprocess.run([sys.executable, str(self.hook)], capture_output=True, text=True,
                           input=json.dumps({"prompt": "write the post"}), env=env, timeout=60)
        self.assertIn("VOICE-MARKER-7731", r.stdout)
        # ...and it says the gate is off, so the fail-open is not silent.
        self.assertIn("turn gate OFF", r.stderr)


class TestLessonsInject(unittest.TestCase):
    def setUp(self):
        self.root, self.sdir = _sandbox(["lessons-inject.py"])
        les = self.root / "q-system" / "lessons"
        les.mkdir(parents=True)
        for i in range(4):
            (les / f"lesson-{i}.md").write_text(
                f"---\nid: lesson-{i}\ntitle: fix the failing hook test {i}\n---\n\n"
                + ("hook test fix gate commit detail line\n" * 60))
        self.hook = self.sdir / "lessons-inject.py"

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_a_notification_gets_nothing(self):
        self.assertEqual(_run(self.hook, NOTIFICATION, self.root), "")

    def test_a_non_ascii_lesson_is_never_trimmed_after_being_recorded(self):
        les = self.root / "q-system" / "lessons"
        for f in les.glob("*.md"):
            f.unlink()
        # ~3.6K chars but ~10K bytes: fits a char ceiling, not the byte share.
        (les / "wide.md").write_text("---\nid: wide\ntitle: fix the hook test\n---\n\n"
                                      + ("hook test fix \u2014\u2014\u2014\u2014\n" * 200))
        out = _run(self.hook, "fix the failing hook test", self.root)
        self.assertNotIn("cut at", out)

    def test_an_engineering_prompt_still_fires_and_stays_under_its_share(self):
        out = _run(self.hook, "fix the failing hook test before you commit the gate change", self.root)
        ctx = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("[lessons-inject]", ctx)
        self.assertLessEqual(len(ctx.encode()), tc.SHARES["lessons-inject"])


class TestKnowledgeInject(unittest.TestCase):
    STUB = (
        "def supply(root, prompt, session_id, **kw):\n"
        "    open(str(root) + '/supply-called', 'a').write('x')\n"
        "    return {'x': 1}\n"
        "def render(bundle):\n"
        "    return '[knowledge-supply] COVERAGE FULL\\n' + ('fact line\\n' * 3000)\n"
    )

    def setUp(self):
        self.root, self.sdir = _sandbox(["knowledge-inject.py"])
        (self.sdir / "knowledge_supply.py").write_text(self.STUB)
        self.hook = self.sdir / "knowledge-inject.py"

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_a_notification_gets_nothing_and_never_reaches_supply(self):
        self.assertEqual(_run(self.hook, NOTIFICATION, self.root), "")
        self.assertFalse((self.root / "supply-called").exists())

    def test_a_short_commitment_question_still_reaches_supply(self):
        # Status-shaped, no proper noun. The entity resolver decides, not the
        # turn gate (PR #523 review, round 2).
        self.assertEqual(tc.classify("what did we promise her?"), "status")
        out = _run(self.hook, "what did we promise her?", self.root)
        self.assertTrue((self.root / "supply-called").exists())
        self.assertIn("[knowledge-supply]", out)

    def test_a_real_prompt_is_capped_to_its_share(self):
        out = _run(self.hook, "what did we promise the client about the audit scope last week", self.root)
        ctx = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertTrue(ctx.startswith("[knowledge-supply]"))
        self.assertLessEqual(len(ctx.encode()), tc.SHARES["knowledge-inject"])
        self.assertIn("ASK-2511", ctx)


if __name__ == "__main__":
    unittest.main()
