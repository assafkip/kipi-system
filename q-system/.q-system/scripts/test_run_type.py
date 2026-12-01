#!/usr/bin/env python3
"""Tests for run_type.py: a fleet job gets 0 injected bytes (ASK-6020), and in his
interactive session an engineering turn gets no voice, lessons or knowledge while a
content turn keeps the voice (ASK-6058).

Each hook test runs a COPY of the hook in a temp dir (the helpers from
test_turn_classifier.py), so nothing here reads or writes a live corpus or ledger.
Every "cut" assertion in this test file is paired with a control run of the same hook,
fixture and prompt where the hook still injects. A cut that also silenced the control
fails the assertion.
Run: python3 -m pytest q-system/.q-system/scripts/test_run_type.py -q
"""
from __future__ import annotations

import json
import shutil
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run_type as rt  # noqa: E402
from test_turn_classifier import _run, _sandbox  # noqa: E402

FLEET = {"CLAUDE_CODE_ENTRYPOINT": "sdk-cli", "KIPI_AGENT": "sana"}
INTERACTIVE = {"CLAUDE_CODE_ENTRYPOINT": "cli"}
# A worker brief's shape: multi-line, so turn_classifier calls it "writing".
BRIEF = ("You are Sana, working Linear issue ASK-1.\n"
         "Fix the failing hook test, then commit the gate change.\n"
         "Draft a reply on the ticket when done. Do not merge.")


class TestSkipInjection(unittest.TestCase):
    def test_the_matrix(self):
        cases = [
            (FLEET, True),
            (dict(FLEET, KIPI_AGENT="pr-reviewer"), True),
            (dict(FLEET, CLAUDE_CODE_ENTRYPOINT="sdk-py"), True),
            # His session: a shell that exported KIPI_AGENT never cuts it.
            (dict(INTERACTIVE, KIPI_AGENT="sana"), False),
            (INTERACTIVE, False),
            # Headless without KIPI_AGENT: chief's WhatsApp turns, granola transport.
            ({"CLAUDE_CODE_ENTRYPOINT": "sdk-cli"}, False),
            ({"CLAUDE_CODE_ENTRYPOINT": "sdk-cli", "KIPI_AGENT": "  "}, False),
            ({}, False),
            # A fleet job that names the hook keeps it.
            (dict(FLEET, KIPI_INJECT_HOOKS="lessons-inject, voice-dna-loader"), False),
        ]
        for env, want in cases:
            with self.subTest(env=env):
                self.assertEqual(rt.skip_injection("voice-dna-loader", env), want)

    def test_naming_one_hook_does_not_open_the_others(self):
        env = dict(FLEET, KIPI_INJECT_HOOKS="lessons-inject")
        self.assertFalse(rt.skip_injection("lessons-inject", env))
        self.assertTrue(rt.skip_injection("knowledge-inject", env))


class TestSkipEngineering(unittest.TestCase):
    """ASK-6058: the engineering cut is his interactive session only."""

    def test_the_matrix(self):
        cases = [
            (INTERACTIVE, True),
            (dict(INTERACTIVE, KIPI_AGENT="sana"), True),
            ({"CLAUDE_CODE_ENTRYPOINT": "claude-vscode"}, True),
            # Headless: fleet jobs are cut by skip_injection already; chief and
            # granola (no KIPI_AGENT) keep their injections.
            (FLEET, False),
            ({"CLAUDE_CODE_ENTRYPOINT": "sdk-cli"}, False),
            # Unset is a hand run or a scrubbed test, never a cut.
            ({}, False),
            ({"CLAUDE_CODE_ENTRYPOINT": "  "}, False),
            (dict(INTERACTIVE, KIPI_INJECT_HOOKS="voice-dna-loader"), False),
        ]
        for env, want in cases:
            with self.subTest(env=env):
                self.assertEqual(rt.skip_engineering("voice-dna-loader", env), want)

    def test_only_the_three_turn_injectors(self):
        for hook in ("voice-dna-loader", "lessons-inject", "knowledge-inject"):
            self.assertTrue(rt.skip_engineering(hook, INTERACTIVE), hook)
        for hook in ("open-loops", "default", "lessons-index"):
            self.assertFalse(rt.skip_engineering(hook, INTERACTIVE), hook)


# His engineering turn: a ticket id, a PR number and a code file, no writing word.
# Multi-line, so the old class is "writing"; "hook" fires the voice loader's own
# trigger, so the control proves the voice would have arrived.
ENGINEERING = ("Fix the failing hook test in run_type.py, then open PR #12 for ASK-6058.\n"
               "Run pytest again.\nDo not merge.")
# His content turns that NAME engineering artifacts: one writing word anywhere keeps
# the voice. The round-1 review reproducers (PR #972) are each one of these.
_ARTIFACT_PASTE = ("here is my draft body\n\nWe cut 15k chars a turn in run_type.py.\n\n"
                   "ASK-6058 shipped it.")
CONTENT = (
    "draft a LinkedIn post about how run_type.py cut our tokens",
    "draft a post about how run_type.py cut our tokens",       # same, "LinkedIn" removed
    "write a reply to her email about PR #12",
    "write a post about why we left Node.js",
    "rewrite the opening of my talk on how we killed pytest flakes",
    _ARTIFACT_PASTE + "\n\nedit this",                          # paste, then the ask
    # A long ask whose only writing word is at the very end.
    "We moved the gate into run_type.py under ASK-6058 and PR #12.\n"
    + ("It measured the first request with startup_census on a real run.\n" * 12)
    + "Turn this into a LinkedIn piece.",
)
HEADLESS_NO_AGENT = {"CLAUDE_CODE_ENTRYPOINT": "sdk-cli"}


class _HookCase(unittest.TestCase):
    hook_name = ""

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def _sandbox(self, scripts):
        self.root, self.sdir = _sandbox(scripts)
        shutil.copy(HERE / "run_type.py", self.sdir / "run_type.py")

    def assert_cut_for_fleet_only(self, prompt, marker):
        live = _run(self.hook, prompt, self.root, INTERACTIVE)
        self.assertIn(marker, live, "the interactive control must inject, or the cut proves nothing")
        self.assertEqual(_run(self.hook, prompt, self.root, FLEET), "")
        named = _run(self.hook, prompt, self.root, dict(FLEET, KIPI_INJECT_HOOKS=self.hook_name))
        self.assertIn(marker, named)

    def assert_engineering_cut_in_his_session_only(self, marker):
        """The A2 guard (ASK-6058). Controls first: the same prompt outside his
        session must inject, or the cut proves nothing. _run asserts exit 0."""
        def run(env, n):
            # Own TMPDIR per run: lessons-inject dedupes per session there and _run
            # keys the session on the prompt, so a 4th run of one prompt found every
            # lesson already seen and read as a cut (first run of this guard).
            tmp = self.root / f"tmp{n}"
            tmp.mkdir()
            return _run(self.hook, ENGINEERING, self.root, dict(env, TMPDIR=str(tmp)))
        for n, env in enumerate((HEADLESS_NO_AGENT, {})):
            self.assertIn(marker, run(env, n), f"control {env}: the engineering prompt must still inject here")
        self.assertEqual(run(INTERACTIVE, 2), "")
        named = run(dict(INTERACTIVE, KIPI_INJECT_HOOKS=self.hook_name), 3)
        self.assertIn(marker, named, "KIPI_INJECT_HOOKS must open the hook back up")


class TestVoiceLoader(_HookCase):
    hook_name = "voice-dna-loader"

    def setUp(self):
        self._sandbox(["voice-dna-loader.py"])
        refs = self.root / "plugins" / "kipi-core" / "skills" / "founder-voice" / "references"
        refs.mkdir(parents=True)
        (refs / "voice-dna.md").write_text("VOICE-MARKER-7731\n" + ("a real voice rule line\n" * 120))
        self.hook = self.sdir / "voice-dna-loader.py"

    def test_fleet_brief_gets_nothing_his_writing_request_keeps_the_voice(self):
        self.assert_cut_for_fleet_only(BRIEF, "VOICE-MARKER-7731")
        self.assertIn("VOICE-MARKER-7731", _run(self.hook, "draft a reply to this comment", self.root, INTERACTIVE))

    def test_his_engineering_turn_gets_no_voice(self):
        self.assert_engineering_cut_in_his_session_only("VOICE-MARKER-7731")

    def test_his_content_turn_keeps_the_voice_even_naming_code(self):
        for p in CONTENT:
            with self.subTest(p=p):
                self.assertIn("VOICE-MARKER-7731", _run(self.hook, p, self.root, INTERACTIVE))


class TestLessonsInject(_HookCase):
    hook_name = "lessons-inject"

    def setUp(self):
        self._sandbox(["lessons-inject.py"])
        les = self.root / "q-system" / "lessons"
        les.mkdir(parents=True)
        for i in range(4):
            (les / f"lesson-{i}.md").write_text(
                f"---\nid: lesson-{i}\ntitle: fix the failing hook test {i}\n---\n\n"
                + ("hook test fix gate commit detail line\n" * 60))
        self.hook = self.sdir / "lessons-inject.py"

    def test_fleet_brief_gets_nothing(self):
        self.assert_cut_for_fleet_only(BRIEF, "[lessons-inject]")

    def test_his_engineering_turn_gets_no_lessons(self):
        self.assert_engineering_cut_in_his_session_only("[lessons-inject]")


class TestKnowledgeInject(_HookCase):
    hook_name = "knowledge-inject"
    STUB = (
        "def supply(root, prompt, session_id, **kw):\n"
        "    open(str(root) + '/supply-called', 'a').write('x')\n"
        "    return {'x': 1}\n"
        "def render(bundle):\n"
        "    return '[knowledge-supply] COVERAGE FULL\\nfact line\\n'\n"
    )

    def setUp(self):
        self._sandbox(["knowledge-inject.py"])
        (self.sdir / "knowledge_supply.py").write_text(self.STUB)
        self.hook = self.sdir / "knowledge-inject.py"

    def test_fleet_brief_gets_nothing(self):
        self.assert_cut_for_fleet_only(BRIEF, "[knowledge-supply]")

    def test_his_engineering_turn_gets_no_knowledge(self):
        self.assert_engineering_cut_in_his_session_only("[knowledge-supply]")

    def test_a_client_question_naming_a_ticket_keeps_knowledge(self):
        # PR #972 round 1, minor 3: a lookup that names a ticket is still a lookup.
        p = "what did we promise the client about the audit scope for ASK-5001"
        import turn_classifier as tc
        self.assertEqual(tc.classify(p), "engineering", "fixture must be engineering-class")
        self.assertIn("[knowledge-supply]", _run(self.hook, p, self.root, INTERACTIVE))


class TestOpenLoops(_HookCase):
    hook_name = "open-loops"

    def setUp(self):
        self._sandbox(["open-loops.py"])
        mem = self.root / "q-system" / "memory"
        mem.mkdir(parents=True)
        (mem / "open-loops.json").write_text(json.dumps({"loops": [
            {"title": "LOOP-MARKER-5120", "next_action": "reply", "status": "open", "needs_founder": True}]}))
        self.hook = self.sdir / "open-loops.py"

    def test_fleet_session_start_gets_nothing(self):
        self.assert_cut_for_fleet_only("", "LOOP-MARKER-5120")

    def test_report_mode_still_prints_for_the_heartbeat_job(self):
        import os
        import subprocess
        env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE_", "KIPI_"))}
        env.update(FLEET, CLAUDE_PROJECT_DIR=str(self.root), HOME=str(self.root))
        r = subprocess.run([sys.executable, str(self.hook), "--report"], capture_output=True,
                           text=True, env=env, cwd=str(self.root), timeout=60)
        self.assertIn("LOOP-MARKER-5120", r.stdout)

    def test_fail_open_leaves_a_visible_record(self):
        # The hook wires 2>/dev/null; a lagging instance without run_type.py reverted
        # the cut with no trace (PR #953 review).
        (self.sdir / "run_type.py").unlink()
        out, log = _fail_open_run(self, self.hook, None, FLEET)
        self.assertIn("LOOP-MARKER-5120", out, "fail-open must inject as before")
        self.assertTrue(log.exists(), "fail-open left no record in ~/.config/kipi")
        self.assertIn("open-loops: run_type unavailable", log.read_text())

    def test_fail_open_in_his_session_writes_no_record(self):
        (self.sdir / "run_type.py").unlink()
        out, log = _fail_open_run(self, self.hook, None, INTERACTIVE)
        self.assertIn("LOOP-MARKER-5120", out)
        self.assertFalse(log.exists(), "a session the cut never applies to wrote a record")


def _fail_open_run(case, hook, stdin, run_env):
    """Run a hook copy with HOME in the sandbox and KIPI_STATE_DIR unset, so the record
    lands at the DEFAULT dir: ~/.config/kipi, like every KIPI_STATE_DIR reader (round
    3). Not TMPDIR: the PR reviewer deletes its TMPDIR at run end (round 2)."""
    import os
    import subprocess
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE_", "KIPI_"))}
    env.update(run_env, CLAUDE_PROJECT_DIR=str(case.root), HOME=str(case.root))
    r = subprocess.run([sys.executable, str(hook)], input=stdin, capture_output=True, text=True,
                       env=env, cwd=str(case.root), timeout=60)
    return r.stdout, case.root / ".config" / "kipi" / "run-type-failopen.log"


class TestTurnClassifierFailOpen(_HookCase):
    """The turn_classifier half: serves voice-dna-loader, lessons-inject and
    knowledge-inject (3 of the 4 cut hooks). Round 2: deleting it stayed green."""
    hook_name = "voice-dna-loader"
    PROMPT = json.dumps({"prompt": "draft a reply to this comment"})

    def setUp(self):
        self._sandbox(["voice-dna-loader.py"])
        refs = self.root / "plugins" / "kipi-core" / "skills" / "founder-voice" / "references"
        refs.mkdir(parents=True)
        (refs / "voice-dna.md").write_text("VOICE-MARKER-7731\n" + ("a real voice rule line\n" * 120))
        (self.sdir / "run_type.py").unlink()
        self.hook = self.sdir / "voice-dna-loader.py"

    def test_fail_open_leaves_a_visible_record(self):
        out, log = _fail_open_run(self, self.hook, self.PROMPT, FLEET)
        self.assertIn("VOICE-MARKER-7731", out, "fail-open must inject as before")
        self.assertTrue(log.exists(), "fail-open left no record in ~/.config/kipi")
        self.assertIn("turn_classifier: run_type unavailable", log.read_text())

    def test_fail_open_in_his_session_writes_no_record(self):
        # Round 3: one line per founder turn, on turns the cut never applies to.
        out, log = _fail_open_run(self, self.hook, self.PROMPT, INTERACTIVE)
        self.assertIn("VOICE-MARKER-7731", out)
        self.assertFalse(log.exists(), "a session the cut never applies to wrote a record")


ROOT = HERE.parents[2]
MANIFEST = ROOT / "q-system" / ".q-system" / "capability" / "expected_tests"
# A test file that names one of these reaches a cut hook, in-process or as a child.
CUT_TOKENS = ("voice-dna-loader", "lessons-inject", "knowledge-inject", "open-loops.py",
              "turn_classifier", "run_type")
# Known owners at ASK-6020. Discovery must find each, or the fleet run proves nothing.
KNOWN_OWNERS = ("q-system/.q-system/scripts/test_turn_classifier.py",
                "q-system/.q-system/scripts/test/test_voice_dna_loader_is_advisory.py",
                "q-system/.q-system/scripts/test/test-open-loops.sh",
                "q-system/.q-system/scripts/test_lessons_inject.py",
                "q-system/.q-system/scripts/test_knowledge_supply.py")


def owning_tests():
    """(path, runner, timeout) for every manifest fragment whose file reaches a cut hook."""
    out = []
    for frag in sorted(MANIFEST.glob("*.json")):
        entry = json.loads(frag.read_text())
        path = entry.get("path", "")
        full = ROOT / path
        if path.endswith("test_run_type.py") or not full.is_file() or entry.get("quarantine"):
            continue
        if any(t in full.read_text(errors="replace") for t in CUT_TOKENS):
            out.append((path, entry["runner"], entry.get("timeout_s", 300)))
    return out


def declared_cmd(runner, full):
    # Mirrors capability-gate.py run_tests(): the runner field decides the command,
    # and `python3 <file>` never loads conftest.py. That is the whole of PR #953.
    if runner == "pytest":
        return ["python3", "-m", "pytest", str(full), "-q", "-p", "no:cacheprovider"]
    if runner == "python3":
        return ["python3", str(full)]
    if runner == "bash":
        return ["bash", str(full)]
    raise AssertionError(f"unknown runner {runner!r}: teach declared_cmd, do not skip it")


class TestOwningTestsHoldInAFleetJob(unittest.TestCase):
    """Every owning test passes under its DECLARED runner inside a fleet job.

    PR #953 drew one major per round for three rounds, all one class: a test
    inherited KIPI_AGENT + CLAUDE_CODE_ENTRYPOINT=sdk-cli from the job running it,
    the cut fired, the test went red, and CI (no fleet env) stayed green. Each fix
    was checked with one runner and missed the one the manifest declares. This
    puts the fleet env into a declared test, so CI sees the class, and a new owning
    test is covered by discovery, not by its author remembering a scrub.
    """

    def test_discovery_finds_the_known_owners(self):
        found = {p for p, _r, _t in owning_tests()}
        for p in KNOWN_OWNERS:
            self.assertIn(p, found, "discovery lost a known owner; the fleet run proves nothing")

    def test_each_owning_test_is_green_under_fleet_env(self):
        self._all_green(KIPI_AGENT="pr-reviewer", CLAUDE_CODE_ENTRYPOINT="sdk-cli")

    def test_each_owning_test_is_green_in_his_interactive_session(self):
        # ASK-6058 cuts on CLAUDE_CODE_ENTRYPOINT=cli, the env every test inherits
        # when he (or an agent in his session) runs it. Same class as PR #953, the
        # other side: an owning test that fires a hook on an engineering-shaped
        # prompt without scrubbing goes red there and green in CI.
        self._all_green(CLAUDE_CODE_ENTRYPOINT="cli")

    def _all_green(self, **run_env):
        import os
        import subprocess
        from concurrent.futures import ThreadPoolExecutor
        env = {k: v for k, v in os.environ.items()
               if k not in rt.FLEET_ENV and k != "PYTEST_CURRENT_TEST"}
        env.update(run_env, QROOT=str(ROOT / "q-system"), KIPI_TEST="1")

        def run(item):
            path, runner, timeout = item
            try:
                r = subprocess.run(declared_cmd(runner, ROOT / path), cwd=str(ROOT), env=env,
                                   capture_output=True, text=True, timeout=timeout)
                return path, runner, r.returncode, (r.stdout + r.stderr)[-1500:]
            except subprocess.TimeoutExpired:
                return path, runner, "timeout", ""

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(run, owning_tests()))
        red = [f"{p} ({runner}) rc={rc}\n{tail}" for p, runner, rc, tail in results if rc != 0]
        if red:
            self.fail(f"red under {run_env} with the declared runner:\n" + "\n---\n".join(red))


if __name__ == "__main__":
    unittest.main()
