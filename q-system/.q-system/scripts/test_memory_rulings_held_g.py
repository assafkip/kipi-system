#!/usr/bin/env python3
"""Memory rule notes from retired instances whose rulings still bind the fleet (ASK-7149, lane G).

WHY THIS FILE EXISTS. Founder, 2026-12-15: memory notes are useless unless code
enforces them. These notes were written in instances that no longer exist (the
dissolved hub's product and strategy instances, an old Desktop strategy
instance). No session loads them, but their rulings are generic and still bind
fleet work. Each one is held here by the strongest form its ruling allows:

  * A RULING A GATE ALREADY CHECKS is proven against that gate, red and green:
      feedback_voice_start_with_I   format-lint.py refuses a DM or email whose
                                    first line opens "Name, ..." (rule name-opener)
      feedback_cite_sources         the research-mode skill carries the three
                                    constraints and says it is not the default mode

  * A RULING ONLY JUDGMENT CAN APPLY (method, format, tone) is held the way
    test_memory_lessons_held.py holds lane F1's notes: a lesson in the corpus
    carries the ruling, and the real lessons-inject.py hook puts its body in
    front of the model on a matching engineering prompt.

Each row names the memory note's file stem (and its name where that is a slug):
that is the linkage capability-claim-lint reads when it decides a note is HELD.

HONEST BOUNDARY: the lesson rows prove the words reach the model on a matching
prompt, not that the model applied them, and the injector fires on engineering
prompts only. A chat reply that never mentions code gets no lesson. The two gate
rows prove the gate refuses the shape, not that every message passes through it
(format-lint fires on files written under q-system/output or marked kind: dm/email).
"""
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
HOOK = HERE / "lessons-inject.py"
FORMAT_LINT = HERE / "format-lint.py"
LESSONS = REPO / "q-system" / "lessons"
RESEARCH = REPO / "plugins" / "kipi-core" / "skills" / "research-mode"
SELF_REL = "q-system/.q-system/scripts/test_memory_rulings_held_g.py"

# (memory note stem, memory note name, lesson id, probe prompt, ruling phrase)
ROWS = (
    ("feedback_contract_drift_pattern",
     "contract-drift-pattern",
     "a-policy-change-lands-in-every-surface-that-teaches-it",
     "the code policy changed but reviewer prompts and docstrings still teach the old contract; fix the prompt drift and add a contract test that locks the new policy wording",
     "Update every surface that describes the policy in the same PR"),
    ("feedback_rca_check_gate_exists_first",
     "feedback_rca_check_gate_exists_first",
     "in-an-rca-prove-a-gate-is-missing-before-calling-it-missing",
     "rca this defect: was the gate missing, or scoped wrong, unwired for this content, informational only, or stranded on a branch",
     "Only after all four checks is missing a valid conclusion"),
    ("feedback_audhd_actionability",
     "feedback_audhd_actionability",
     "a-founder-facing-output-is-a-workbench-not-a-briefing",
     "fix the daily brief generator: it renders scores and dashboards with no action, cross-references instead of inline copy-paste text",
     "If he cannot copy-paste it, click it, or check it off, it does not belong"),
    ("feedback_read_agent_files_verbatim",
     "feedback_read_agent_files_verbatim",
     "spawn-a-sub-agent-with-its-agent-file-verbatim",
     "debug the orchestrator spawn: the sub-agent prompt was paraphrased from its agent file and it searched one platform instead of three",
     "pass the agent file body verbatim as the prompt"),
    ("feedback_scope_creep",
     "feedback_scope_creep",
     "a-fix-stays-inside-the-plan-it-was-given",
     "the fix broke downstream tests, then fixtures, then a builder gate; before patching the next layer check the plan scope and stop the scope creep",
     "name adjacent bugs in one line and do not bundle them"),
    ("feedback_error-body-not-label",
     "feedback_error-body-not-label",
     "read-the-error-body-not-the-label-an-agent-gave-it",
     "debug the pipeline step a sub-agent keeps reporting as a 503 infra error; the self-healing retry never read the raw error body",
     "Log the actual HTTP status, error code, message and request_id verbatim"),
    ("feedback_simple-terms-always",
     "feedback_simple-terms-always",
     "explain-a-technical-result-to-the-founder-in-plain-words",
     "the migration broke; debug it, then explain the root cause to the founder in plain words without jargon",
     "Short sentences, bullets over prose, the thing named plainly"),
    ("feedback_stage-cards-topic-bullets-only",
     "feedback_stage-cards-topic-bullets-only",
     "glance-cards-carry-topic-bullets-only",
     "fix the stage card script: the speaker cards come out with directorial notes, labeled sections and verbatim callouts instead of topic bullets",
     "Each bullet is a topic the speaker will speak to"),
    ("feedback_trim-in-place-not-reauthor",
     "trim-in-place-not-reauthor",
     "shorten-an-approved-artifact-by-editing-it-in-place",
     "fix the one-pager: asked to make it shorter, the draft was re-authored from scratch and dropped constraints locked earlier; trim it in place",
     "Edit in place with the smallest diff that does the job"),
    ("icp-work-lives-in-icp-working-md",
     "icp-work-lives-in-icp-working-md",
     "an-append-only-working-file-is-read-from-its-tail",
     "fix the claim cited from the middle of the append-only working file; a later decision-log entry already superseded that passage",
     "Read the last decision-log entries before quoting anything from the middle"),
)


def _hook_module():
    spec = importlib.util.spec_from_file_location("lessons_inject", HOOK)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _front(text):
    if not text.startswith("---"):
        return {}, text
    end = text.find("\n---", 3)
    out = {}
    for line in text[3:end].splitlines():
        k, _, v = line.partition(":")
        out[k.strip()] = v.strip()
    return out, text[end + 4:]


def run_hook(prompt, repo=REPO):
    # session_id "" means no dedupe record is read or written, so this run reads
    # the corpus and writes nothing.
    p = subprocess.run(
        [sys.executable, str(HOOK)],
        input=json.dumps({"prompt": prompt, "session_id": ""}),
        capture_output=True, text=True, timeout=60, check=False,
        env={"CLAUDE_PROJECT_DIR": str(repo), "PATH": "/usr/bin:/bin"})
    assert p.returncode == 0, p.stderr
    return p.stdout


class LessonsCarryTheRulings(unittest.TestCase):
    def test_each_lesson_exists_names_its_holder_and_carries_the_ruling(self):
        for stem, _name, lid, _probe, phrase in ROWS:
            with self.subTest(note=stem):
                path = LESSONS / f"{lid}.md"
                self.assertTrue(path.is_file(), f"{stem}: lesson {lid} missing")
                front, body = _front(path.read_text(encoding="utf-8"))
                self.assertEqual(front.get("id"), lid)
                self.assertEqual(front.get("held_by"), SELF_REL)
                self.assertIn(phrase, body, f"{stem}: lesson {lid} lost its ruling")

    def test_rows_are_unique(self):
        self.assertEqual(len({r[0] for r in ROWS}), len(ROWS))
        self.assertEqual(len({r[2] for r in ROWS}), len(ROWS))


class InjectorDeliversTheRuling(unittest.TestCase):
    def test_every_probe_is_an_engineering_prompt(self):
        mod = _hook_module()
        for stem, _name, _lid, probe, _phrase in ROWS:
            with self.subTest(note=stem):
                self.assertTrue(mod.TRIGGER_RE.search(probe), f"{stem}: probe would not fire the hook")

    def test_the_real_hook_injects_each_lesson_on_its_probe(self):
        for stem, _name, lid, probe, phrase in ROWS:
            with self.subTest(note=stem):
                out = run_hook(probe)
                self.assertIn(f"[{lid}]", out, f"{stem}: {lid} not injected for its probe")
                # The body reaches the model, not only the id.
                self.assertIn(json.dumps(phrase)[1:-1], out)

    def test_negative_control_without_the_lesson_its_probe_injects_nothing_of_it(self):
        _stem, _name, lid, probe, _phrase = ROWS[0]
        tmp = Path(tempfile.mkdtemp())
        try:
            dst = tmp / "q-system" / "lessons"
            dst.mkdir(parents=True)
            for p in LESSONS.glob("*.md"):
                if p.stem != lid:
                    shutil.copy(p, dst / p.name)
            self.assertNotIn(f"[{lid}]", run_hook(probe, repo=tmp))
            self.assertIn(f"[{lid}]", run_hook(probe, repo=REPO))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


def lint_dm(body):
    """Run the real format-lint.py CLI on a temp DM file. Returns (exit code, output)."""
    tmp = Path(tempfile.mkdtemp())
    try:
        f = tmp / "draft.md"
        f.write_text("---\nkind: dm\n---\n" + body + "\n", encoding="utf-8")
        p = subprocess.run([sys.executable, str(FORMAT_LINT), str(f)],
                           capture_output=True, text=True, timeout=30, check=False)
        return p.returncode, p.stdout + p.stderr
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


class NameFirstOpenerIsRefused(unittest.TestCase):
    """feedback_voice_start_with_I: he never opens "Name, been thinking about"; he starts with I."""

    def test_a_name_first_dm_is_refused(self):
        rc, out = lint_dm("Phil, just published a piece on the detection gap.")
        self.assertEqual(rc, 2, out)
        self.assertIn("name-opener", out)

    def test_an_I_opener_passes(self):
        # Control: the same message opened with I is clean, so the red above is the opener.
        rc, out = lint_dm("I just published a piece on the detection gap.")
        self.assertEqual(rc, 0, out)


THREE = (r'^###\s*1\.\s*Say "I don\'t know"', r"^###\s*2\.\s*Verify with citations",
         r"^###\s*3\.\s*Direct quotes for factual grounding")


def research_mode_gaps(skill_text, command_exists):
    """What feedback_cite_sources needs from the skill that is missing: the three
    constraints, the command that activates them, and the line saying it is not the default."""
    gaps = [rx for rx in THREE if not re.search(rx, skill_text, re.M)]
    if not command_exists:
        gaps.append("commands/q-research.md")
    if not re.search(r"\bNOT the default\b", skill_text):
        gaps.append("NOT the default")
    return gaps


class ResearchModeIsOnDemand(unittest.TestCase):
    """feedback_cite_sources: grounded research when asked (/q-research), free thinking by default."""

    def test_the_skill_carries_the_three_constraints_and_is_not_default(self):
        text = (RESEARCH / "SKILL.md").read_text(encoding="utf-8")
        cmd = RESEARCH / "commands" / "q-research.md"
        self.assertEqual(research_mode_gaps(text, cmd.is_file()), [])

    def test_negative_control_a_dropped_constraint_or_default_is_seen(self):
        text = (RESEARCH / "SKILL.md").read_text(encoding="utf-8")
        dropped = re.sub(r"(?m)^###\s*2\.\s*Verify with citations.*$", "", text)
        self.assertEqual(research_mode_gaps(dropped, True), [THREE[1]])
        always_on = text.replace("NOT the default", "the default")
        self.assertEqual(research_mode_gaps(always_on, True), ["NOT the default"])
        self.assertEqual(research_mode_gaps(text, False), ["commands/q-research.md"])


if __name__ == "__main__":
    unittest.main()
