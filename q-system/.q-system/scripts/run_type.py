#!/usr/bin/env python3
"""run_type: one answer to "does this run want this hook's injected context?"

Read by every SessionStart and UserPromptSubmit injector that a fleet job never uses
(turn_classifier.should_inject for voice-dna-loader, lessons-inject and
knowledge-inject; open-loops.py in hook mode). An injector loads this by path and
fails open when it is absent: the hook then injects as before. Stdlib only, no I/O.

WHY (ASK-6020, measured 2026-11-30 over 7 days of transcripts). A fleet job's prompt
is a multi-line brief, so turn_classifier read every one as pasted content, a
"writing" turn, and all three UserPromptSubmit injectors fired on it:
  - voice-dna-loader 5.0-5.6k chars on 43 of 55 worker runs and on the reviewer.
    A worker builds code. Nothing it ships is in the founder's voice, and the voice
    gate (voice-stop-gate.py) does not read this payload.
  - knowledge-inject 2.7-3.8k chars; its "entities" were the brief's own boilerplate
    ("Systems Engineer", "DO NOT", "NOT MERGE") on 24 of 34 worker runs.
  - lessons-inject 4.7k chars; one lesson ("scoping-guards...") matched the brief's
    boilerplate on 31 of 52 runs, and 2 of 52 runs ever opened an injected lesson.
    The SessionStart title index (lessons-index.py) stays: workers opened a lesson
    that lessons-inject had not named on 13 of 61 runs, so they do use the index.
  - open-loops.py SessionStart 2.3k chars (81 KB at p90, persisted to a file):
    "surface these to the founder now". A worker never talks to the founder, and
    the heartbeat job runs open-loops.py --report itself.

THE CUT IS FLEET JOBS ONLY: a headless entrypoint (`claude -p` sets sdk-*) AND a
KIPI_AGENT the fleet launcher set (linear-worker.sh, pr-review-agent.sh,
open-loops-heartbeat.sh). Both, never one:
  - the founder's interactive sessions run with CLAUDE_CODE_ENTRYPOINT=cli and are
    never cut, whatever KIPI_AGENT a shell exported. What he sees in his own
    session is his call, not this file's.
  - headless runs WITHOUT KIPI_AGENT (chief's WhatsApp turns, consulting's granola
    transport) are unchanged. Chief copies knowledge-inject and lessons-inject into
    its runs on purpose (chief/agent.py KB_HOOKS); cutting them here would change
    his WhatsApp answers.
A fleet job that does want one names it: KIPI_INJECT_HOOKS=voice-dna-loader,...
(comma separated, the hook's script name without .py).
"""
import os

HEADLESS_PREFIX = "sdk"
# Every variable this module reads. A test that must not inherit its job's run type
# drops exactly these (test_turn_classifier.py at import, conftest.py per test). PR
# #953 had the names copied in four files and missed a runner each round.
FLEET_ENV = ("KIPI_AGENT", "CLAUDE_CODE_ENTRYPOINT", "KIPI_INJECT_HOOKS")


def is_fleet_job(env=None) -> bool:
    env = os.environ if env is None else env
    entry = (env.get("CLAUDE_CODE_ENTRYPOINT") or "").strip()
    return entry.startswith(HEADLESS_PREFIX) and bool((env.get("KIPI_AGENT") or "").strip())


def named_hooks(env=None) -> frozenset:
    env = os.environ if env is None else env
    return frozenset(h.strip() for h in (env.get("KIPI_INJECT_HOOKS") or "").split(",") if h.strip())


def skip_injection(hook: str, env=None) -> bool:
    """True means this injector emits nothing in this run."""
    env = os.environ if env is None else env
    return is_fleet_job(env) and hook not in named_hooks(env)
