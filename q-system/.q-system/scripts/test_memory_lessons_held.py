#!/usr/bin/env python3
"""Memory rule notes held by the lessons corpus and its injector (ASK-7149, lane F1).

WHY THIS FILE EXISTS. Founder, 2026-12-15: memory notes are useless unless code
enforces them. Some agent notes are engineering method, not a property a gate can
read off an artifact ("instrument the funnel before calling a source dry"). The
honest code-held form of those is delivery: the ruling lives in a lesson that
`lessons-inject.py` (UserPromptSubmit, wired in settings-template.json) puts IN FULL
in front of the model when a matching engineering prompt arrives. Each row names the
memory note (its file stem and its name: the linkage capability-claim-lint reads),
the lesson that carries its ruling, a probe prompt, and the ruling sentence.

What each row proves, against the REAL corpus and the REAL hook, not a fixture:
  1. the lesson file exists, declares this file as its holder, and its body carries
     the ruling sentence (a lesson that lost its rule fails here);
  2. the probe is an engineering prompt by the hook's own trigger regex;
  3. running the hook on the probe emits that lesson's body (it ranked into the
     injected set and survived the size ceiling).

HONEST BOUNDARY: this proves the words reach the model on a matching prompt. It
cannot prove the model applied them. That is the limit lessons-inject.py documents
for itself, and the reason these notes are disposition d (judgment), not a gate.
"""
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
HOOK = HERE / "lessons-inject.py"
LESSONS = REPO / "q-system" / "lessons"
SELF_REL = "q-system/.q-system/scripts/test_memory_lessons_held.py"

# (memory note stem, memory note name, lesson id, probe prompt, ruling phrase)
ROWS = (
    ("feedback_compounding_across_revision_rounds_needs_a_file",
     "compounding-across-revision-rounds-needs-a-file",
     "cumulative-revision-notes-live-in-a-working-file",
     "fix the revision loop: round 5 rewrite dropped the round 2 notes again, every rewrite regenerates from the idea and loses earlier feedback",
     "every reviewer note verbatim in a table with a status column"),
    ("feedback_collect-broad-assess-strict",
     "collect-broad-assess-strict",
     "collect-broad-assess-strictly-report-precisely",
     "the collection scope filter and keyword pairing gate are dropping leads before assessment; fix the investigation sweep so it follows the trail",
     "rigor belongs at the assessment gate"),
    ("feedback_default_invocation_is_not_ci_invocation",
     "default-invocation-is-not-ci-invocation",
     "run-the-ci-invocation-not-the-default-one",
     "local validator run is green but the CI validate job fails on the same commit, debug the invocation arguments the workflow uses",
     "copy the invocation verbatim, arguments included"),
    ("feedback_evidence_from_the_thing_under_test",
     "evidence-from-the-thing-under-test",
     "a-check-s-evidence-must-not-come-from-the-thing-under-test",
     "the gate test passes on the fabricated fixture; debug whether the derivation rule or the HEAD fixture supplies the evidence",
     "Count what a derivation admits, not only what it accepts"),
    ("feedback_fixture_uses_real_producer_shape",
     "feedback-fixture-uses-real-producer-shape",
     "a-parser-fixture-is-a-captured-payload-not-a-hand-written-one",
     "write the parser test fixture for the vendor API payload; the hand-written fixture shape passed while the real producer payload was misread",
     "cite the captured sample's path in the test docstring"),
    ("feedback_gate_cost_is_part_of_the_gate",
     "gate-cost-is-part-of-the-gate",
     "a-gate-too-slow-for-its-door-gets-bypassed",
     "the pre-commit test gate takes ten minutes per commit; fix the test selection so the hook scopes by ownership",
     "Never let a narrowed selection come back empty and pass"),
    ("feedback_gate_input_is_part_of_the_gate",
     "gate-input-is-part-of-the-gate",
     "a-gate-verifies-the-tree-it-reads-not-the-door-it-sits-at",
     "the pre-push hook gate passed a broken commit because it reads the working tree; fix which tree the gate verifies",
     "Read the gate script for which tree, ref or sha it actually opens"),
    ("feedback_grandfather_baseline_taken_at_merge",
     "feedback-grandfather-baseline-taken-at-merge",
     "take-a-grandfather-baseline-at-merge-not-at-authoring",
     "the new gate grandfathers live records with a baseline; merge plan and test for a stale baseline before the gate ships",
     "run the gate's own scheduled report over the real registry immediately before merge"),
    ("feedback_lexical_same_content_filter_drops_news",
     "lexical-same-content-filter-drops-news",
     "a-word-based-nothing-new-filter-drops-real-news",
     "the duplicate follow-up filter drops real news messages; fix the same-content filter that compares words",
     "Default to keep"),
    ("feedback_masking_replacement_traps",
     "masking-replacement-traps",
     "masking-check-the-synthetic-words-and-the-unregistered-names",
     "fix the masking script: synthetic replacement names are registry terms and the after-scan regex reports leaks",
     "names outside the registry"),
    ("feedback_model_judge_allow_needs_closed_positive_shape",
     "model-judge-allow-needs-closed-positive-shape",
     "hold-a-model-judge-s-allow-with-a-closed-positive-shape",
     "the model judge lets commands through via a negation word list; fix the allow check with a closed positive shape",
     "closed positive shape"),
    ("feedback_mutation_test_the_detector",
     "mutation-test-the-detector",
     "mutation-test-the-detector-not-only-the-code",
     "the new lint detector reports clean; mutation test the detector and the stub before trusting the green",
     "Every alternative in a detector's pattern must name something that runs"),
    ("feedback_refusal_yet_is_a_claim",
     "refusal-yet-is-a-claim",
     "a-refusal-s-yet-is-a-claim-about-the-future",
     "fix the user-facing refusal string that says not supported yet; the lane can never reach that state for this input",
     "Grep user-facing strings for yet"),
    ("feedback_replicate_the_checker_not_a_grep",
     "replicate-the-checker-not-a-grep",
     "enumerate-a-gate-s-count-with-its-own-walker-not-a-grep",
     "the validate gate fails with a count of 3 files and no paths; debug by replicating the checker walker instead of grep",
     "Copy the checker's own walker verbatim"),
    ("feedback_review_evidence_is_extracted_not_transcribed",
     "review-evidence-is-extracted-not-transcribed",
     "review-evidence-is-extracted-by-code-never-retyped",
     "write the review evidence file for the hashed receipt; the reviewer transcript output must be extracted by script not retyped",
     "write the file with code"),
    ("feedback_reviewer_claim_about_its_own_fix",
     "reviewer-claim-about-its-own-fix",
     "re-measure-a-reviewer-s-claim-about-its-own-fix",
     "the reviewer proposed a fix for the regex guard and claims it excludes no caught defects; re-run the test population before the commit",
     "re-run the same population the code claims a number over"),
    ("feedback_sibling_column_may_already_hold_it",
     "sibling-column-may-already-hold-it",
     "check-sibling-columns-before-adding-or-overwriting-a-field",
     "migration ticket: the sheet column disagrees with the report, overwrite the column or add a new column; check sibling columns first",
     "compare the other source against every sibling column"),
    ("feedback_the_template_job_may_itself_be_dead",
     "the-template-job-may-itself-be-dead",
     "probe-a-template-job-s-last-run-before-copying-it",
     "build the new scheduled job by copying the template job's webhook send script; check the template's last run log first",
     "read X's most recent run output before copying"),
    ("feedback_truncation_hides_the_target",
     "truncation-hides-the-target",
     "a-silent-input-window-hides-the-one-record-you-need",
     "debug the extractor: the target record is never found, the counter reads clean; check input truncation and the match window",
     "print the target's offset against the window size"),
    ("feedback_updater_dry_run_copies_whole_instance",
     "updater-dry-run-copies-whole-instance",
     "measure-disk-and-instance-size-before-a-full-copy-dry-run",
     "fix the updater dry run: kipi-update dry-run copies the whole instance and fails on disk space; deploy the one-file carry instead",
     "measure free disk and the instance size before starting any updater run"),
    ("feedback_your_own_triage_note_is_a_hypothesis",
     "your-own-triage-note-is-a-hypothesis",
     "a-triage-note-s-ranking-and-stated-fix-are-hypotheses",
     "triage note says the fix is in the writer module and ranks this bug first; re-measure the bug against the code before building the fix",
     "Reproduce the person-facing output, not the described symptom"),
    ("feedback_zero_yield_check_the_filter",
     "zero-yield-check-the-filter",
     "a-zero-yield-run-check-every-filter-before-calling-the-source-dry",
     "the sweep pipeline reports zero results and source exhausted; debug the dedupe filter funnel before concluding the source is dry",
     "Instrument the funnel per stage before theorising"),
    ("feedback_no_guarded_action_pending",
     "no-guarded-action-pending",
     "never-end-a-run-on-an-action-that-fires-later",
     "the merge watcher was armed in the background and the run ended; fix the monitor that died so the merge never fired",
     "if this process exited now, what re-enters this state?"),
    ("feedback_writer_claude_p_runs_bare",
     "writer-claude-p-runs-bare",
     "a-one-shot-model-writer-runs-bare",
     "debug the claude -p writer script: the output document starts with a note about a hook refusal instead of the text",
     "must run bare"),
    ("reference_dsse_verify_repeats_and_findings_enum",
     "dsse-verify-repeats-and-findings-enum",
     "dsse-verify-repeats-each-check-and-findings-take-four-severities",
     "issue_findings add refused the batch because severity medium is not allowed; fix the dsse findings import and the verify flake",
     "Map a reviewer's medium to major"),
    ("reference_linear_dor_text_rewrites",
     "linear-dor-text-rewrites",
     "linear-rewrites-dor-markdown-on-save",
     "fix the DoR parser: prd_split from-linear reads an empty Files field after Linear autolinked the .py file and inserted a blank line",
     "backtick every file name and every ~ path"),
    ("reference_prdos_dsse_runner_mechanics",
     "prdos-dsse-runner-mechanics",
     "prd-and-issue-runner-operating-facts",
     "complete-review refused: no standard review round was claimed; fix the dsse issue runner review flow before the reviewer launches",
     "is the claim and goes before the reviewer launches"),
    # Lane K2 (ASK-7149): notes from memory dirs whose project path moved (the old
    # consulting path, the client investigation instance, the investigations tool).
    # Those dirs no longer load in any session, so the lesson corpus, which every
    # instance syncs and lessons-inject reads, is the one place their rulings reach.
    ("feedback_audhd_constrains_founder_not_me",
     "feedback-audhd-constrains-founder-not-me",
     "backend-throughput-is-not-the-founders-surface",
     "build the backend enrichment and drafting script end to end; I capped the scope at a first batch to see what we get and parked the rest",
     "when the founder says do X end to end, do X fully"),
    ("feedback_calendar_batched_not_single",
     "feedback-calendar-batched-not-single",
     "founder-calendar-blocks-batch-several-actions",
     "build the calendar sync script that creates one calendar event per outreach action for the founder",
     "never create a single-action calendar event"),
    ("feedback_compound_learnings_canonical_log",
     "feedback_compound_learnings_canonical_log",
     "iterative-tuning-keeps-an-append-only-tuning-log",
     "fix the podcast audio tuning again; round six of founder feedback on the mix and the tuning settings",
     "Current Best Config, Ruled Out, Iterations"),
    ("feedback_hostile_self_review_unblocks_engineering",
     "feedback-hostile-self-review-unblocks-engineering",
     "review-your-own-work-with-a-hostile-lens",
     "review my own voice lint code as a hostile senior staff engineer and find why it is broken",
     "what class of failure does it NOT see?"),
    ("feedback_no_bolting_on_tools",
     "feedback-no-bolting-on-tools",
     "every-tool-in-a-plan-must-be-load-bearing-for-the-strategy",
     "build the launch checklist and wire the newsletter email tool and analytics platform into the setup steps",
     "does this strategy actually require it"),
    ("a-channel-is-the-threat-actor",
     "a-channel-is-the-threat-actor",
     "one-channel-is-one-actor-cap-examples-per-channel",
     "build the example collection script for the client sheet; 48 of 50 example hits came from one channel",
     "Count toward any target with a per-channel cap"),
    ("a-ruling-never-overrides-his-own-yes",
     "a-ruling-never-overrides-his-own-yes",
     "code-a-short-ruling-against-exactly-the-rows-it-labels",
     "fix rulings.py: the exclusion ruling for the fan edits also removed rows the founder labelled yes",
     "never wider than the rows his words label"),
    ("account-procurement-verify-programmatic",
     "account-procurement-verify-programmatic",
     "a-deterministic-verify-loop-runs-as-a-script-not-a-subagent-fan-out",
     "build the verify loop script: search, dedupe, fetch, confirm, capture and row-build the candidates; walled captures keep failing",
     "a walled capture is dropped, not queued"),
    ("client-briefs-carry-no-mistake-log",
     "client-briefs-carry-no-mistake-log",
     "a-client-deliverable-states-evidence-limits-never-our-corrections",
     "fix the client brief: its method section lists our own corrections, the instrument we ran wrong and what we withdrew",
     "If the sentence is about the world, keep it. If it is about us, cut it."),
    ("conclusion-before-evidence",
     "conclusion-before-evidence",
     "run-the-check-before-stating-a-mechanism-or-a-status",
     "debug why the collector pre-filter drops these candidates and file the bug at high priority with the mechanism",
     "Past tense in a document is a claim"),
    ("findings-not-analysis",
     "findings-not-analysis",
     "a-finding-stops-at-the-url-and-an-honest-description",
     "build the findings sheet script; we found a live jailbreak endpoint and a leaked key, should we test whether the key works",
     "Never interact to confirm"),
    ("mine-true-positive-heuristics-after-every-sweep",
     "mine-true-positive-heuristics-after-every-sweep",
     "mine-true-positive-heuristics-after-every-sweep",
     "build the next sweep query set script after labeling the true positive and false positive rows of this sweep",
     "The next sweep is the holdout"),
    ("never-defend-against-an-objection-nobody-raised",
     "never-defend-against-an-objection-nobody-raised",
     "a-client-deliverable-never-argues-with-an-objection-nobody-raised",
     "fix the client brief: it warns the reader that this finding should not be used as a detection rule",
     "State the sample size inside the sentence that makes the claim"),
    ("official-channels-are-out-of-population",
     "official-channels-are-out-of-population",
     "official-verified-channels-are-not-the-abuse-population",
     "build the collection population filter script: official verified brand channels are being counted and used as the control group",
     "A control examined with a weaker instrument than the subject is not a control"),
    ("research-inputs-are-not-evidence",
     "research-inputs-are-not-evidence",
     "a-research-input-is-not-evidence",
     "fix the capture-evidence script run: it captured the forum permalinks we only used to find the videos and spent evidence ids on them",
     "The route is saved as a raw collection; the finding gets an evidence id"),
    ("edit-tool-fails-on-emdash-files",
     "edit-tool-fails-on-emdash-files",
     "when-edit-cannot-match-in-a-non-ascii-file-switch-to-a-script",
     "fix loop.ts: the Edit tool fails with String to replace not found in file even when the old string is copied from a Read",
     "fall back at once to a line-anchored script edit"),
    ("clone-requests-mean-clean-copy",
     "clone-requests-mean-clean-copy",
     "duplicate-exactly-means-a-clean-copy-with-empty-data",
     "build a clone script that duplicates the investigations tool exactly into a new repo but starts from scratch for the data",
     "act on the literal ask"),
    ("triage-undercounts-flips-are-builds",
     "triage-undercounts-flips-are-builds",
     "a-port-parity-flip-is-a-build-until-diffed-against-the-original",
     "fix the parity gate rows: flip the ported enrich surface to faithful, the triage code read of the port says it is already built",
     "never flip a parity row to faithful on a triage code read of the port"),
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
    # session_id "" means no dedupe record is read or written (load_seen and
    # save_seen return early), so this run reads the corpus and writes nothing.
    p = subprocess.run(
        [sys.executable, str(HOOK)],
        input=json.dumps({"prompt": prompt, "session_id": ""}),
        capture_output=True, text=True, timeout=60, check=False,
        env={"CLAUDE_PROJECT_DIR": str(repo), "PATH": "/usr/bin:/bin"})
    assert p.returncode == 0, p.stderr
    return p.stdout


class LessonCarriesTheRuling(unittest.TestCase):
    def test_every_row_has_a_lesson_that_carries_its_ruling(self):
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
                # The body reaches the model, not only the id: lessons-inject's own
                # scar is a title in context treated as delivery.
                self.assertIn(json.dumps(phrase)[1:-1], out)

    def test_negative_control_without_the_lesson_its_probe_injects_nothing_of_it(self):
        # A check that cannot fail proves nothing. Rebuild the corpus without the
        # first row's lesson; the same probe must then not emit it.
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


if __name__ == "__main__":
    unittest.main()
