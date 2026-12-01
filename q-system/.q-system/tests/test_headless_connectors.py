#!/usr/bin/env python3
"""ASK-6059: a headless fleet `claude -p` loads no claude.ai connector; interactive keeps them.

FIXTURES ONLY: every child is a FAKE `claude` in a tmpdir that prints the one env var
it was handed. KIPI_TEST=1 and KIPI_FLEET_API_KEYS=0 on every run, so no Keychain read
and no real model call.

WHAT THESE CASES EXIST TO KILL:
  * a headless door path (Python plan path, fleet-claude.sh) that launches `claude`
    without ENABLE_CLAUDEAI_MCP_SERVERS=false, so the 11 claude.ai connectors (about
    40k chars, measured 2026-11-30) ride every first request;
  * the worker's own plan path (`env -u ANTHROPIC_API_KEY claude`, past fleet-claude.sh)
    losing the switch;
  * the opt-in (KIPI_CLAUDEAI_CONNECTORS=1) or a caller's explicit value being overwritten;
  * the switch leaking into interactive sessions through a settings file's env block.
"""
from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.normpath(os.path.join(HERE, "..", "scripts"))
REPO = os.path.normpath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, SCRIPTS)
import fleet_door  # noqa: E402

VAR = "ENABLE_CLAUDEAI_MCP_SERVERS"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="headless-conn-")
        self.fake = os.path.join(self.tmp, "claude")
        with open(self.fake, "w") as fh:
            fh.write('#!/bin/sh\necho "VAR=${%s-unset}"\n' % VAR)
        os.chmod(self.fake, os.stat(self.fake).st_mode | stat.S_IEXEC)
        self.env = {k: v for k, v in os.environ.items()
                    if k not in (VAR, fleet_door.CONNECTORS_OPT_IN)}
        self.env.update({"KIPI_TEST": "1", "KIPI_FLEET_API_KEYS": "0"})

    def shell(self, extra=None):
        env = dict(self.env, KIPI_CLAUDE_BIN=self.fake, **(extra or {}))
        r = subprocess.run(["bash", os.path.join(SCRIPTS, "fleet-claude.sh"), "-p", "x"],
                           env=env, capture_output=True, text=True, timeout=60)
        return r.stdout.strip()

    def door(self, extra=None):
        env = dict(self.env, **(extra or {}))
        r = fleet_door.run([self.fake, "-p", "x"], "test-actor", env=env,
                           capture_output=True, text=True, timeout=60)
        return r.stdout.strip()


class TestHeadlessDropsConnectors(Base):
    def test_python_door_plan_path_turns_connectors_off(self):
        self.assertEqual(self.door(), "VAR=false")

    def test_fleet_claude_sh_turns_connectors_off(self):
        self.assertEqual(self.shell(), "VAR=false")

    def test_key_path_env_carries_the_switch_to_the_helper(self):
        # door_env is what the key helper runs under; its child inherits it.
        self.assertEqual(fleet_door.door_env([self.fake], self.env).get(VAR), "false")

    def _eval_before_plan_path(self, script, plan_line):
        src = open(os.path.join(SCRIPTS, script)).read()
        ev = src.find('python3 -I -S "$SCRIPT_DIR/fleet_door.py" headless-exports)"')
        plan = src.find(plan_line)
        self.assertGreater(plan, 0, "%s: plan path anchor moved; re-derive it" % script)
        self.assertGreater(ev, 0, "%s lost the headless-exports eval" % script)
        self.assertLess(ev, plan, "%s: the eval must run before the plan path" % script)
        self.assertIn('eval "$_hx"', src[ev:plan])

    def test_worker_applies_the_switch_before_its_plan_path_is_chosen(self):
        self._eval_before_plan_path("linear-worker.sh", 'FLEET_CLAUDE="env -u ANTHROPIC_API_KEY claude"')

    def test_reviewer_applies_the_switch_before_its_plan_path_is_chosen(self):
        # PR #959 review finding 1: kipi-dispatch.sh exports KIPI_FLEET_API_KEYS=0 on a
        # plan-billing tick and launches pr-review-agent.sh directly, past every door.
        self._eval_before_plan_path("pr-review-agent.sh", 'FLEET_CLAUDE="env -u ANTHROPIC_API_KEY claude"')

    def test_exports_line_is_what_the_shell_sites_eval(self):
        self.assertEqual(fleet_door.headless_exports(self.env), "export %s=false\n" % VAR)


class TestOptInAndCallerChoiceAreKept(Base):
    def test_opt_in_keeps_connectors_on_both_doors(self):
        self.assertEqual(self.door({fleet_door.CONNECTORS_OPT_IN: "1"}), "VAR=unset")
        self.assertEqual(self.shell({fleet_door.CONNECTORS_OPT_IN: "1"}), "VAR=unset")

    def test_opt_in_wins_over_an_inherited_false_on_both_doors(self):
        # PR #959 review finding 2: linear-worker.sh exports =false for its whole tree.
        nested = {VAR: "false", fleet_door.CONNECTORS_OPT_IN: "1"}
        self.assertEqual(self.door(nested), "VAR=unset")
        self.assertEqual(self.shell(nested), "VAR=unset")

    def test_an_explicit_caller_value_is_not_overwritten(self):
        self.assertEqual(self.door({VAR: "true"}), "VAR=true")
        self.assertEqual(self.shell({VAR: "true"}), "VAR=true")


class TestInteractiveKeepsConnectors(unittest.TestCase):
    def test_no_settings_env_block_sets_the_switch(self):
        # An interactive session reads only its settings env, never the door. The switch
        # in a settings env would strip the connectors from his own sessions.
        for rel in (".claude/settings.json", "settings-template.json"):
            p = os.path.join(REPO, rel)
            if not os.path.exists(p):
                continue
            env = (json.load(open(p)).get("env") or {})
            self.assertNotIn(VAR, env, rel)

    def test_plain_environment_is_not_touched_by_import(self):
        # Importing the door (hooks do) must not change the importing process's env.
        # PR #959 review finding 4: a source regex missed os.environ[CONNECTORS_VAR]; run it.
        code = ("import os,sys; sys.path.insert(0, %r); b=dict(os.environ); import fleet_door; "
                "print('SAME' if dict(os.environ)==b else 'CHANGED')" % SCRIPTS)
        env = {k: v for k, v in os.environ.items() if k != VAR}
        r = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), "SAME", r.stderr)

if __name__ == "__main__":
    unittest.main()
