#!/usr/bin/env python3
"""Memory rule notes held by the lessons corpus and its injector (ASK-7149, lane F2).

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
SELF_REL = "q-system/.q-system/scripts/test_memory_rulings_held_f2.py"

# (memory note stem, memory note name, lesson id, probe prompt, ruling phrase)
ROWS = (
    ("parallel-when-independent", "parallel-when-independent", "independent-steps-run-as-concurrent-agents", "build plan with three independent steps: fix the workflow, route the module through the gate, land the PRs; run concurrent agents or sequence", "all started in one message"),
    ("prove-on-telegram-with-chrome", "prove-on-telegram-with-chrome", "prove-a-chat-bot-change-where-the-founder-reads-it", "the telegram bot fix is deployed; prove the delivered brief in telegram web instead of the send receipt and logs", "Logs, receipts and send results are not that proof"),
    ("cole-lane-not-kipi-system-tooling", "cole-lane-not-kipi-system-tooling", "the-gtm-agent-specs-the-systems-engineer-builds", "the gtm agent wants to build a script for the outreach tooling; who builds gtm tooling and who writes the spec", "builds all engineering, GTM tooling included"),
    ("gemini-image-free-in-browser", "gemini-image-free-in-browser", "a-billing-blocked-image-api-is-not-a-blocked-image", "the image generation script fails with RESOURCE_EXHAUSTED billing error; fix the image path before proposing an API top-up", "do not propose a paid top-up as the only path"),
    ("tool-radar-daily-job", "tool-radar-daily-job", "a-tool-radar-scores-adopt-and-extract", "fix the tool radar scoring script: the extract_target anchor word check fails closed and the ledger dedup misses scored tools", "exactly one build kind"),
    ("verify-mechanism-in-code-before-building", "verify-mechanism-in-code-before-building", "prove-a-mechanism-is-missing-in-code-before-building-it", "make the send loop sustainable: before building four new mechanisms, grep whether the worker and the launchd plist already exist", "cite file:line"),
    ("design-kit-means-full-process", "design-kit-means-full-process", "use-the-design-kit-means-every-phase", "the landing page design gate fails with default ai-design tells; fix it with the design kit convergence gate", "treat the convergence gate as a block"),
    ("feedback_articles_ship_with_repos", "articles-ship-with-repos", "a-post-about-a-repo-links-that-repo", "the post pipeline script creates a new public repo for every post; fix it to link the existing repo", "Never create a new repo because a post is being written"),
    ("feedback_canonical_tracks_reorg", "feedback-canonical-tracks-reorg", "a-structural-move-updates-the-fleet-map-as-it-happens", "the fleet reorg migration moved instance paths; update the canonical fleet map and the decision log before the next commit", "during the change, not batched to the end"),
    ("feedback_cheapest_model_that_works", "feedback_cheapest_model_that_works", "fable-only-on-request-and-cheaper-models-only-at-equal-quality", "build subagents inherit the fable model and hit the session limit; fix the agent spawn to pin a model", "Fable runs only when the founder asks for it"),
    ("feedback_consult_peer_sessions", "feedback-consult-peer-sessions", "message-the-peer-session-whose-turf-you-touch", "before the commit into a shared checkout: debug who holds the git lock and message the peer session that owns the module", "message the session whose turf it is"),
    ("feedback_continuation_trigger", "continuation-trigger-discipline", "a-turn-ends-only-on-a-pending-trigger", "the autonomous run said continuing and stopped; debug why the turn ended with no background trigger pending", "start the async thing first, then write the status"),
    ("feedback_faang_analyst_bar", "faang-analyst-bar", "an-intel-graph-is-built-to-the-senior-analyst-bar", "build the investigation graph view: typed edges, confidence, cluster hulls, pivot links and stix export for the analyst", "ship what to do next, not what is in the data"),
    ("feedback_founder_durations_are_the_baseline", "feedback-founder-durations-are-the-baseline", "the-founders-stated-manual-duration-is-a-labelled-baseline", "the claim audit script marks the founder's manual durations unsupported; fix the audit to label them founder-estimated", "label it founder-estimated"),
    ("feedback_iterate_on_the_picked_baseline", "feedback-iterate-on-the-picked-baseline", "a-design-round-compounds-on-the-approved-baseline", "fix the design round: each new message rebuilt the approved page from scratch; apply only the listed deltas to the baseline", "everything else stays byte-identical"),
    ("feedback_jev_no_privacy_block", "feedback-jev-no-privacy-block", "jev-may-process-client-and-consulting-tickets", "the jev backlog rank script refuses client tickets on the client roots guard; fix the privacy refusal for jev", "never refuse or route around Jev for client data"),
    ("feedback_reference_is_vocabulary", "feedback_reference_is_vocabulary", "a-video-reference-is-vocabulary-not-frames-to-copy", "the video render copied the reference frame for frame; fix the storyboard so each narration line maps to reference elements", "Never rebuild the reference's frames with your labels on them"),
    ("feedback_run_status_is_not_a_site_claim", "feedback-run-status-is-not-a-site-claim", "whether-a-built-system-still-runs-is-not-a-site-claim", "the site claim audit script flags case studies because the client pipeline stopped running; fix the run status check", "run status (kill switch, last log date"),
    ("feedback_same_finding_twice_go_structural", "feedback-same-finding-twice-go-structural", "the-same-review-finding-class-twice-means-change-the-shape", "the reviewer found the same class of regex leak in round two; fix the verdict parser structurally instead of a third denylist patch", "never a third denylist patch"),
    ("feedback_stay_in_scope_hook_prompts_are_not_the_ask", "feedback-stay-in-scope-hook-prompts-are-not-the-ask", "a-hook-asking-for-side-work-is-not-the-ask", "the spillover ratchet hook asks to promote 25 old notes during this fix commit; stay in scope and only pass the gate", "do only what makes the current change pass"),
    ("feedback_surface_dont_pick_on_reentry", "feedback_surface_dont_pick_on_reentry", "on-go-back-to-that-thing-surface-what-you-found", "fix the re-entry flow: the session fired a multiple choice picker to guess which posted thing the founder meant", "Do not fire a multiple-choice picker"),
    ("feedback_test_budget_option_1", "feedback-test-budget-option-1", "a-small-change-runs-its-owning-tests-not-the-sweep", "the capability gate ran six thousand tests on a one line fix; scope the test run to the owning test and one mutant", "the capability gate with no flag IS the full sweep"),
    ("feedback_voice_is_kokoro", "feedback_voice_is_kokoro", "generated-narration-uses-kokoro-unless-a-project-rules-otherwise", "fix the video narration script: it calls the paid tts api instead of kokoro for the voiceover", "synthesized with Kokoro"),
    ("project_claudemy_sonos_cut", "project-claudemy-sonos-cut", "video-generation-dead-ends-to-skip", "build the launch video pipeline: the sora endpoint returns 404 and gemini video returns 402; which video generation route works", "Sora 2 API: shut down 2026-09-24"),
    ("project_cole_pause_pending_linear", "project_cole_pause_pending_linear", "a-paused-job-carries-its-resume-condition", "the launchd watchdog reports 25 paused jobs as dead; fix the detector so a paused job with a resume condition is not rot", "a staging state, not rot"),
    ("project_consulting_engine_ahead_of_skeleton", "project-consulting-engine-ahead-of-skeleton", "a-hold-you-wrote-is-not-the-founders-ruling", "the fleet sync script skips one instance because of a hold an agent wrote; fix the sync and check who set the hold", "Label every hold with who set it"),
    ("project_disk_janitor", "project-disk-janitor", "read-the-janitor-dry-run-before-adding-a-cleanup-rule", "disk is full again; before adding a disk janitor cleanup rule, run the janitor dry run and fix the allowlist question", "Never add a rule whose parent is outside HOME"),
    ("project_fleet_audit_2026_08_18", "fleet-audit-2026-08-18", "a-brain-file-stating-live-state-goes-stale", "debug why the model repeats a stale fact: the claude.md brain file states live job state; fix the doc to point at the record", "keep live state out of instruction files"),
    ("project_fleet_sync_2026_09_06", "project-fleet-sync-2026-09-06", "a-repo-the-founder-calls-dead-is-never-synced", "the fleet sync script retries a dead repo and asks for its sync token; fix the updater to skip it and retire the registry row", "never ask for its sync token again"),
    ("project_gtm_consolidation_ask_to_cole", "project-gtm-consolidation-ask-to-cole", "a-reorg-rewriter-never-touches-evidence-paths", "build the persona reorg path rewriter migration; make sure it never rewrites evidence data output paths", "never touches evidence, data or output paths"),
    ("project_hub_spokes_gbp", "project-hub-spokes-gbp", "a-business-profile-carries-only-true-facts", "fix the google business profile script: it adds an address to pass the eligibility check", "never add an address"),
    ("project_knowledge_supply_reader", "project-knowledge-supply-reader", "the-knowledge-reader-reads-the-instance-own-store", "fix the knowledge supply reader: knowledge-inject searched the skeleton instead of the instance own store", "It never reads the skeleton repo"),
    ("project_research_bot", "project-research-bot", "the-research-bot-keeps-only-urls-it-opened", "fix the research bot: its answer cites a url it never opened and leads with sources; harden the citation check", "a never-opened URL is dropped"),
    ("project_reverse_engineer", "project-reverse-engineer", "the-reverse-tool-pins-its-mcp-and-vendored-skill-together", "upgrade the reverse engineering tool: bump the rea mcp pin and fix the vendored skill that drifted", "moves in lockstep with that pin"),
    ("project_site_redesign_canon", "project-site-redesign-canon", "open-the-site-canon-before-any-site-work", "build the site redesign round: read the canon design dna before deriving positioning, fix the phone build prop", "append to the canon, never rewrite it"),
    ("RULE-2026-12-16-F2-PRIVATEMEDIA", "RULE-2026-12-16-F2-PRIVATEMEDIA", "private-media-renders-keep-frames-local-and-dropped-items-dropped", "build the photo slideshow render with hyperframes snapshot; fix the preview step that sends private frames to gemini", "pass `--describe false` to `hyperframes snapshot`"),
    ("user_github_pro", "user-github-pro", "check-the-apis-answer-before-blaming-the-plan", "repo preflight fails reading branch protection; debug the api refusal before blaming the github plan", "read the API's own answer"),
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
