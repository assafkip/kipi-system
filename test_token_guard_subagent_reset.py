"""ASK-777: a subagent's per-actor budget must be able to reset.

Scar: 2026-08-14. A read-only subagent (verification sweep, triage, issue
filing through MCP) authors nothing, so `git commit` -- its only reset path --
is unreachable. `UserPromptSubmit` never fires for a subagent actor
(token-guard.py's own comment at the sweep says so), so the counter only ever
climbs. The cache persists in /tmp, so a RESUMED subagent starts already at
VOLUME_CEILING and its first tool call is blocked. The run that night was
unblocked only by a human deleting the cache by hand.

Two fixes are pinned here:

1. A human message on the parent session resets that session's subagent actors
   too, not just the main actor. A new human turn is a new turn for every actor
   under it, which is exactly the rule the main actor already gets.
2. A subagent at the ceiling is told to stop and summarize, not to commit. The
   old text sent an agent with nothing to commit looking for a commit to
   manufacture.

The main actor's ceiling is unchanged, and that is asserted here too: a fix
that quietly disarms the guard for everyone is not a fix.
"""
import importlib.util
import json
import os
import sys
import tempfile
import time
import unittest

GUARD = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "token-guard.py")
_spec = importlib.util.spec_from_file_location("token_guard_ask777", GUARD)
tg = importlib.util.module_from_spec(_spec)
sys.modules["token_guard_ask777"] = tg
_spec.loader.exec_module(tg)

SESSION = "ask777-sess"
OTHER_SESSION = "ask777-other"


def _at_ceiling(actor_key):
    """A cache seeded exactly as a stopped actor leaves it: at the ceiling."""
    cache = tg.load_cache(actor_key)
    cache["tool_calls_since_user"] = tg.VOLUME_CEILING
    cache["warnings_issued"] = 1
    return cache


class SubagentResetTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.mkdtemp(prefix="ask777-guard-")
        self._orig_cache_path = tg.cache_path
        tg.cache_path = lambda key: os.path.join(self._tmp, "claude-guard-%s.json" % key)
        # The ceiling is off by default fleet-wide since 2026-11-21; these tests
        # pin the mechanism, so they turn it on the way token-discipline.md says.
        self._orig_enabled = tg.VOLUME_CEILING_ENABLED
        tg.VOLUME_CEILING_ENABLED = True
        self._orig_off = tg._volume_ceiling_off
        tg._volume_ceiling_off = lambda: False

    def tearDown(self):
        tg.cache_path = self._orig_cache_path
        tg.VOLUME_CEILING_ENABLED = self._orig_enabled
        tg._volume_ceiling_off = self._orig_off

    # --- actor classification -------------------------------------------
    def test_a_subagent_actor_key_is_recognised(self):
        self.assertTrue(tg.is_subagent_actor("%s-agent-abc123" % SESSION))

    def test_a_main_actor_key_is_not_a_subagent(self):
        self.assertFalse(tg.is_subagent_actor(SESSION))

    def test_a_missing_actor_key_is_not_a_subagent(self):
        self.assertFalse(tg.is_subagent_actor(None))

    # --- fix 1: a human turn resets this session's subagents -------------
    def test_a_resumed_subagent_at_the_ceiling_is_blocked_before_the_reset(self):
        """Today's failing fixture: the bug itself."""
        key = "%s-agent-aaa" % SESSION
        verdict = tg.check_volume(_at_ceiling(key))
        self.assertIsNotNone(verdict)
        self.assertEqual(verdict[0], "block")

    def test_a_human_turn_clears_this_session_s_subagent_caches(self):
        key = "%s-agent-aaa" % SESSION
        tg.save_cache(key, _at_ceiling(key))

        reset = tg.reset_subagent_counters_for_session(SESSION)

        self.assertEqual(reset, [key])
        self.assertEqual(tg.load_cache(key)["tool_calls_since_user"], 0)
        self.assertIsNone(tg.check_volume(tg.load_cache(key)))

    def test_every_subagent_of_the_session_is_reset_not_just_the_first(self):
        keys = ["%s-agent-%s" % (SESSION, n) for n in ("aaa", "bbb", "ccc")]
        for key in keys:
            tg.save_cache(key, _at_ceiling(key))

        self.assertEqual(sorted(tg.reset_subagent_counters_for_session(SESSION)),
                         sorted(keys))
        for key in keys:
            self.assertEqual(tg.load_cache(key)["tool_calls_since_user"], 0)

    def test_another_session_s_subagents_are_left_alone(self):
        """Fails closed: one human's message must not re-arm a stranger's
        runaway background agent."""
        mine = "%s-agent-aaa" % SESSION
        theirs = "%s-agent-aaa" % OTHER_SESSION
        tg.save_cache(mine, _at_ceiling(mine))
        tg.save_cache(theirs, _at_ceiling(theirs))

        tg.reset_subagent_counters_for_session(SESSION)

        self.assertEqual(tg.load_cache(mine)["tool_calls_since_user"], 0)
        self.assertEqual(tg.load_cache(theirs)["tool_calls_since_user"],
                         tg.VOLUME_CEILING)

    def test_the_main_actor_cache_is_not_touched_by_the_fan_out(self):
        """The main actor's own reset runs on its own cache, under its own
        lock. The fan-out must not double-write it."""
        tg.save_cache(SESSION, _at_ceiling(SESSION))

        self.assertEqual(tg.reset_subagent_counters_for_session(SESSION), [])
        self.assertEqual(tg.load_cache(SESSION)["tool_calls_since_user"],
                         tg.VOLUME_CEILING)

    def test_an_unreadable_subagent_cache_does_not_crash_the_turn(self):
        key = "%s-agent-bad" % SESSION
        with open(tg.cache_path(key), "w") as fh:
            fh.write("{not json")

        self.assertEqual(tg.reset_subagent_counters_for_session(key and SESSION), [key])

    # --- fix 2: the block text matches the actor's reset paths -----------
    def test_a_subagent_block_says_stop_and_summarize_not_commit(self):
        key = "%s-agent-aaa" % SESSION
        kind, message = tg.check_volume(_at_ceiling(key))

        self.assertEqual(kind, "block")
        self.assertIn("stop and summarize", message.lower())
        self.assertNotIn("commit finished work now", message.lower())

    def test_the_main_actor_block_still_names_the_commit_reset(self):
        kind, message = tg.check_volume(_at_ceiling(SESSION))

        self.assertEqual(kind, "block")
        self.assertIn("commit finished work now", message.lower())

    def test_the_main_actor_ceiling_still_blocks_at_fifty(self):
        """The guard must not be quietly disarmed for everyone."""
        cache = tg.load_cache(SESSION)
        cache["tool_calls_since_user"] = tg.VOLUME_CEILING - 1
        cache["warnings_issued"] = 1
        self.assertIsNone(tg.check_volume(cache))

        cache["tool_calls_since_user"] = tg.VOLUME_CEILING
        self.assertEqual(tg.check_volume(cache)[0], "block")

    def test_a_subagent_gate_refusal_block_is_unchanged(self):
        """The gate-grace branch is about a refused commit, so its text is
        correct for any actor and must not be rewritten."""
        key = "%s-agent-aaa" % SESSION
        cache = _at_ceiling(key)
        cache["gate_grace_gate"] = "voice-lint"
        cache["gate_grace_remaining"] = 0

        kind, message = tg.check_volume(cache)
        self.assertEqual(kind, "block")
        self.assertIn("voice-lint", message)

    def test_the_warning_text_is_actor_aware_too(self):
        key = "%s-agent-aaa" % SESSION
        cache = tg.load_cache(key)
        cache["tool_calls_since_user"] = tg.VOLUME_WARNING
        kind, message = tg.check_volume(cache)

        self.assertEqual(kind, "warn")
        self.assertNotIn("committing finished work resets", message.lower())


if __name__ == "__main__":
    unittest.main()
