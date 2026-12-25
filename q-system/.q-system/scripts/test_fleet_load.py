"""Tests for fleet_load.py: the lean launch and the start-up ratchet (ASK-4747, ASK-4756).

Fixture shapes are copied from real records: installed_plugins.json (version 2), a
skills-dir plugin.json, and the attachment records of two `claude -p` sessions taken
2026-11-12 in a kipi-system tree (full set: 345 / 617 / 14; lean: 106 / 13 / 0).
"""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fleet_load  # noqa: E402

BUILTIN = ["CronCreate", "CronDelete", "CronList", "EnterWorktree", "ExitWorktree", "Monitor", "NotebookEdit",
           "SendMessage", "TaskStop", "WebFetch", "WebSearch", "ArtifactComments", "ArtifactData"]


def tx_lines(skills: int, mcp_names: list[str], instr: list[str], pending: list[str] | None = None) -> str:
    recs = [
        {"type": "attachment", "attachment": {"type": "skill_listing", "content": "- s: d\n" * skills,
                                              "skillCount": skills, "isInitial": True,
                                              "names": [f"s{i}" for i in range(skills)],
                                              "digests": ["0" * 16] * skills}},
        {"type": "attachment", "attachment": {"type": "deferred_tools_delta", "addedNames": BUILTIN + mcp_names,
                                              "addedLines": BUILTIN + mcp_names, "removedNames": [],
                                              "wireHiddenNames": [], "readdedNames": [],
                                              "pendingMcpServers": pending or [], "needsAuthMcpServers": [],
                                              "failedMcpServers": []}},
    ]
    if instr:
        recs.append({"type": "attachment", "attachment": {"type": "mcp_instructions_delta", "addedNames": instr,
                                                          "addedBlocks": ["## x"] * len(instr), "removedNames": []}})
    recs.append({"type": "assistant", "message": {"id": "m1", "usage": {"input_tokens": 2}}})
    return "\n".join(json.dumps(r) for r in recs) + "\n"


LEAN = tx_lines(106, [], [])
LEAN_AFTER_SYNC = tx_lines(121, [], [])  # 2026-11-13: +15 account skills no enabledPlugins key reaches
FULL = tx_lines(345, [f"mcp__linear__t{i}" for i in range(300)] + [f"mcp__claude_ai_Gmail__t{i}" for i in range(304)],
                [f"srv{i}" for i in range(14)], pending=["apify", "playwright"])


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.cfg = self.tmp / "cfg"
        self.tree = self.tmp / "tree"
        (self.cfg / "plugins").mkdir(parents=True)
        (self.tree / ".claude").mkdir(parents=True)
        (self.cfg / "plugins" / "installed_plugins.json").write_text(json.dumps(
            {"version": 2, "plugins": {"kipi-core@kipi": [{"scope": "user"}], "prd-os@kipi": [{"scope": "user"}],
                                       "posthog@claude-plugins-official": [{"scope": "user"}]}}))
        (self.cfg / "settings.json").write_text(json.dumps(
            {"enabledPlugins": {"vercel@claude-plugins-official": True, "kipi-core@kipi": True}}))
        (self.cfg / "settings.local.json").write_text(json.dumps(
            {"permissions": {"allow": []}, "enabledPlugins": {"slack@claude-plugins-official": True}}))
        (self.tree / ".claude" / "settings.json").write_text(json.dumps(
            {"enabledPlugins": {"frontend-design@claude-code-plugins": True}}))
        pj = self.cfg / "skills" / "last30days" / ".claude-plugin"
        pj.mkdir(parents=True)
        (pj / "plugin.json").write_text(json.dumps({"name": "last30days", "version": "2.9.5"}))
        sp = self.cfg / "plugins" / "synced" / "acct_org" / "dab4db2f" / ".claude-plugin"
        sp.mkdir(parents=True)
        (sp / "plugin.json").write_text(json.dumps({"name": "small-business", "version": "1.35.2"}))
        self.allow = self.tmp / "allow.json"
        self.allow.write_text(fleet_load.ALLOW.read_text())

    def session(self, sid: str, body: str) -> None:
        d = self.cfg / "projects" / "-tree"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{sid}.jsonl").write_text(body)


class LeanSettings(Base):
    def test_every_source_is_read(self):
        self.assertEqual(fleet_load.known_plugins(self.tree, self.cfg), {
            "kipi-core@kipi", "prd-os@kipi", "posthog@claude-plugins-official", "vercel@claude-plugins-official",
            "frontend-design@claude-code-plugins", "last30days@skills-dir", "small-business@synced",
            "slack@claude-plugins-official"})

    def test_off_is_the_complement_of_the_row_and_the_guard_survives(self):
        guard = json.dumps({"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "g"}]}]},
                            "permissions": {"deny": ["Bash(rm -rf *)"]}})
        doc = json.loads(fleet_load.lean_settings("worker", self.tree, guard, self.cfg, self.allow))
        self.assertEqual(doc["hooks"], json.loads(guard)["hooks"])
        self.assertEqual(doc["permissions"]["deny"], ["Bash(rm -rf *)"])
        self.assertEqual(doc["enabledPlugins"], {
            "posthog@claude-plugins-official": False, "vercel@claude-plugins-official": False,
            "frontend-design@claude-code-plugins": False, "last30days@skills-dir": False,
            "small-business@synced": False, "slack@claude-plugins-official": False})

    def test_nothing_to_pass_prints_nothing(self):
        for f in (self.cfg / "plugins" / "installed_plugins.json", self.cfg / "settings.json",
                  self.cfg / "settings.local.json",
                  self.tree / ".claude" / "settings.json",
                  self.cfg / "skills" / "last30days" / ".claude-plugin" / "plugin.json",
                  self.cfg / "plugins" / "synced" / "acct_org" / "dab4db2f" / ".claude-plugin" / "plugin.json"):
            f.unlink()
        d = json.loads(self.allow.read_text())
        d["jobs"]["worker"].pop("instruction_excludes")
        d["jobs"]["worker"].pop("auto_memory")   # ASK-6069: also a setting the worker row emits
        d["jobs"]["worker"].pop("permission_mode", None)   # ASK-7964: and so is this one
        self.allow.write_text(json.dumps(d))
        self.assertEqual(fleet_load.lean_settings("worker", self.tree, "", self.cfg, self.allow), "")

    def test_the_row_excludes_become_claudeMdExcludes_after_the_guards(self):
        # ASK-6019: the worker's launch drops the rule files its row names, and only those.
        row = json.loads(self.allow.read_text())["jobs"]["worker"]
        guard = json.dumps({"claudeMdExcludes": ["/g/CLAUDE.md"]})
        doc = json.loads(fleet_load.lean_settings("worker", self.tree, guard, self.cfg, self.allow))
        self.assertEqual(doc["claudeMdExcludes"], ["/g/CLAUDE.md"] + [fleet_load.user_scope_path(e["glob"], self.cfg) for e in row["instruction_excludes"]])
        self.assertIn("**/.claude/rules/auto-detection.md", doc["claudeMdExcludes"])

    def test_the_user_claude_md_entry_is_resolved_from_the_config_dir_not_home(self):
        # ASK-6055 + ASK-6069: the CLI matches absolute paths, and loads the user CLAUDE.md
        # from CLAUDE_CONFIG_DIR when set (the failover login, ASK-6048). cfg here is a
        # scratch dir that is NOT ~/.claude: an exclude built from $HOME misses it and
        # this test fails (PR #965 review, minor 2).
        doc = json.loads(fleet_load.lean_settings("worker", self.tree, "", self.cfg, self.allow))
        self.assertIn(str(self.cfg / "CLAUDE.md"), doc["claudeMdExcludes"])
        self.assertNotIn(os.path.expanduser("~/.claude/CLAUDE.md"), doc["claudeMdExcludes"])
        self.assertFalse([g for g in doc["claudeMdExcludes"] if g.startswith("~")])

    def test_the_cli_resolves_the_exclude_from_CLAUDE_CONFIG_DIR(self):
        # Through main(), the path the worker takes: the env var, not a parameter.
        old = os.environ.get("CLAUDE_CONFIG_DIR")
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.cfg)
        try:
            with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()):
                self.assertEqual(fleet_load.main(["settings", "--job", "worker", "--tree", str(self.tree)]), 0)
        finally:
            if old is None:
                os.environ.pop("CLAUDE_CONFIG_DIR")
            else:
                os.environ["CLAUDE_CONFIG_DIR"] = old
        self.assertIn(str(self.cfg / "CLAUDE.md"), json.loads(out.getvalue())["claudeMdExcludes"])

    def test_only_the_user_scope_prefix_is_rewritten(self):
        c = Path("/scratch/cfg")
        self.assertEqual(fleet_load.user_scope_path("~/.claude/CLAUDE.md", c), "/scratch/cfg/CLAUDE.md")
        self.assertEqual(fleet_load.user_scope_path("**/.claude/rules/x.md", c), "**/.claude/rules/x.md")
        self.assertEqual(fleet_load.user_scope_path("~/.claudex/y", c), os.path.expanduser("~/.claudex/y"))

    def test_the_worker_turns_auto_memory_off_and_other_jobs_do_not(self):
        # ASK-6069: measured with a real claude -p, autoMemoryEnabled=false in --settings
        # dropped MEMORY.md from the first request (57,089 to 50,296 tokens).
        w = json.loads(fleet_load.lean_settings("worker", self.tree, "", self.cfg, self.allow))
        self.assertIs(w["autoMemoryEnabled"], False)
        r = json.loads(fleet_load.lean_settings("review", self.tree, "", self.cfg, self.allow) or "{}")
        self.assertNotIn("autoMemoryEnabled", r)

    def test_the_worker_states_its_permission_mode_beside_the_guards_deny_list(self):
        # ASK-7964: the worker had this mode only because each project's settings.json said so.
        guard = json.dumps({"permissions": {"deny": ["Read(.env)"]}})
        w = json.loads(fleet_load.lean_settings("worker", self.tree, guard, self.cfg, self.allow))
        self.assertEqual(w["permissions"], {"deny": ["Read(.env)"], "defaultMode": "acceptEdits"})
        r = json.loads(fleet_load.lean_settings("review", self.tree, guard, self.cfg, self.allow))
        self.assertEqual(r["permissions"], {"deny": ["Read(.env)"]})

    def test_a_worker_row_without_the_flag_keeps_the_cli_default(self):
        d = json.loads(self.allow.read_text())
        d["jobs"]["worker"].pop("auto_memory")
        self.allow.write_text(json.dumps(d))
        w = json.loads(fleet_load.lean_settings("worker", self.tree, "", self.cfg, self.allow))
        self.assertNotIn("autoMemoryEnabled", w)

    def test_the_worker_brief_carries_the_three_lessons_the_memory_index_used_to_deliver(self):
        # ASK-6069: with the index off, these are the only copy the worker sees.
        src = (Path(__file__).resolve().parent / "linear-worker.sh").read_text()
        brief = src[src.index('PROMPT="You are Sana'):]
        brief = brief[:brief.index("Anything real you find")]
        for marker in ("git -C $TREE <cmd>", "git -C $TREE diff --stat origin/$DEFAULT_BRANCH",
                       "log origin/$DEFAULT_BRANCH -1 -- <path>"):
            self.assertIn(marker, brief)

    def test_a_job_with_no_excludes_gets_no_claudeMdExcludes(self):
        doc = json.loads(fleet_load.lean_settings("review", self.tree, "", self.cfg, self.allow))
        self.assertNotIn("claudeMdExcludes", doc)

    def test_a_record_that_does_not_parse_is_an_error_not_an_empty_set(self):
        (self.cfg / "plugins" / "installed_plugins.json").write_text("{not json")
        with self.assertRaises(ValueError):
            fleet_load.known_plugins(self.tree, self.cfg)


class McpConfig(Base):
    def test_worker_gets_the_strict_empty_config(self):
        self.assertEqual(json.loads(fleet_load.mcp_config("worker", self.allow)), {"mcpServers": {}})

    def test_a_named_server_this_code_cannot_serve_is_refused(self):
        d = json.loads(self.allow.read_text())
        d["jobs"]["worker"]["mcp_servers"] = ["kipi"]
        self.allow.write_text(json.dumps(d))
        with self.assertRaises(fleet_load.Unservable):
            fleet_load.mcp_config("worker", self.allow)


class StartupRatchet(Base):
    def test_counts_from_the_two_measured_sessions(self):
        self.session("lean", LEAN)
        self.session("full", FULL)
        lean = fleet_load.startup_counts(self.cfg / "projects" / "-tree" / "lean.jsonl")
        full = fleet_load.startup_counts(self.cfg / "projects" / "-tree" / "full.jsonl")
        self.assertEqual((lean["skills"], lean["deferred_tools"], lean["mcp_servers"]), (106, 13, 0))
        self.assertEqual((full["skills"], full["deferred_tools"]), (345, 617))
        self.assertGreaterEqual(full["mcp_servers"], 14)

    def test_the_measured_lean_session_passes_the_committed_ceiling_and_the_full_one_does_not(self):
        ceiling = json.loads(fleet_load.ALLOW.read_text())["jobs"]["worker"]["startup_ceiling"]
        self.session("lean", LEAN)
        self.session("full", FULL)
        p = self.cfg / "projects" / "-tree"
        self.assertEqual(fleet_load.over_ceiling(fleet_load.startup_counts(p / "lean.jsonl"), ceiling), [])
        self.session("after", LEAN_AFTER_SYNC)
        self.assertEqual(fleet_load.over_ceiling(fleet_load.startup_counts(p / "after.jsonl"), ceiling), [])
        self.assertEqual(len(fleet_load.over_ceiling(fleet_load.startup_counts(p / "full.jsonl"), ceiling)), 3)

    def test_the_line_is_inclusive_and_one_past_it_fails(self):
        c = {"skills": 120, "deferred_tools": 20, "mcp_servers": 0}
        self.assertEqual(fleet_load.over_ceiling({"skills": 120, "deferred_tools": 20, "mcp_servers": 0}, c), [])
        self.assertEqual(fleet_load.over_ceiling({"skills": 121, "deferred_tools": 20, "mcp_servers": 0}, c),
                         ["skills 121 > 120"])
        self.assertEqual(fleet_load.over_ceiling({"skills": 120, "deferred_tools": 20, "mcp_servers": 1}, c),
                         ["mcp_servers 1 > 0"])

    def test_an_unread_count_is_over_never_a_clean_zero(self):
        self.session("bare", json.dumps({"type": "assistant", "message": {"id": "m"}}) + "\n")
        counts = fleet_load.startup_counts(self.cfg / "projects" / "-tree" / "bare.jsonl")
        self.assertIn("skills unread", fleet_load.over_ceiling(counts, {"skills": 120, "deferred_tools": 20}))

    def test_alert_once_on_the_state_change(self):
        rec = self.tmp / "state" / "worker-startup.jsonl"
        self.session("a", FULL)
        self.session("b", FULL)
        self.session("c", LEAN)
        self.session("d", FULL)
        first = fleet_load.startup("a", "ASK-1", rec, self.cfg, allow=self.allow)
        self.assertIn("grew past its ceiling on ASK-1", first)
        self.assertEqual(fleet_load.startup("b", "ASK-2", rec, self.cfg, allow=self.allow), "")
        self.assertEqual(fleet_load.startup("c", "ASK-3", rec, self.cfg, allow=self.allow), "")
        self.assertIn("ASK-4", fleet_load.startup("d", "ASK-4", rec, self.cfg, allow=self.allow))
        rows = [json.loads(x) for x in rec.read_text().splitlines()]
        self.assertEqual([r["ticket"] for r in rows], ["ASK-1", "ASK-2", "ASK-3", "ASK-4"])
        self.assertEqual(rows[2]["over"], [])

    def test_a_new_breach_alerts_while_an_old_one_persists(self):
        rec = self.tmp / "state" / "worker-startup.jsonl"
        self.session("skills", tx_lines(200, [], []))
        self.session("skills2", tx_lines(210, [], []))
        self.session("plus_mcp", tx_lines(200, ["mcp__linear__t1"], ["linear"]))
        self.assertIn("skills 200 > 140", fleet_load.startup("skills", "ASK-1", rec, self.cfg, allow=self.allow))
        self.assertEqual(fleet_load.startup("skills2", "ASK-2", rec, self.cfg, allow=self.allow), "")
        alert = fleet_load.startup("plus_mcp", "ASK-3", rec, self.cfg, allow=self.allow)
        self.assertIn("mcp_servers 1 > 0", alert)
        self.assertNotIn("skills", alert)

    def test_an_unread_run_does_not_hide_the_next_real_breach(self):
        rec = self.tmp / "state" / "worker-startup.jsonl"
        self.session("bare", json.dumps({"type": "assistant", "message": {"id": "m"}}) + "\n")
        self.session("big", tx_lines(200, [], []))
        self.assertIn("skills unread", fleet_load.startup("bare", "ASK-1", rec, self.cfg, allow=self.allow))
        self.assertIn("skills 200 > 140", fleet_load.startup("big", "ASK-2", rec, self.cfg, allow=self.allow))

    def test_an_unread_alert_says_unread_and_never_grew(self):
        # PR #796 review minor 1: an unread count alerted as "grew past its ceiling", so
        # Sana's ticket read a transcript that could not be read as a token regression.
        rec = self.tmp / "state" / "worker-startup.jsonl"
        self.session("bare", json.dumps({"type": "assistant", "message": {"id": "m"}}) + "\n")
        alert = fleet_load.startup("bare", "ASK-1", rec, self.cfg, allow=self.allow)
        self.assertIn("could not be read on ASK-1: skills unread", alert)
        self.assertNotIn("grew", alert)
        # A run that is over on one metric and unread on others says both, each in its
        # own words: the growth clause names only the real breach.
        rec2 = self.tmp / "state" / "worker-startup-2.jsonl"
        self.session("skills_only", tx_lines(200, [], []).splitlines()[0] + "\n")
        mixed = fleet_load.startup("skills_only", "ASK-2", rec2, self.cfg, allow=self.allow)
        grew, _, unread = mixed.partition("could not be read on ASK-2: ")
        self.assertIn("grew past its ceiling on ASK-2: skills 200 > 140", grew)
        self.assertNotIn("unread", grew)
        self.assertIn("deferred_tools unread", unread)

    def test_mcp_servers_unread_is_reported_and_a_real_zero_is_not(self):
        # PR #796 review minor 3: mcp_servers started at 0, so a transcript that carried
        # no server record passed the tightest ceiling (0) as a clean zero.
        ceiling = {"skills": 140, "deferred_tools": 20, "mcp_servers": 0}
        p = self.cfg / "projects" / "-tree"
        self.session("bare", json.dumps({"type": "assistant", "message": {"id": "m"}}) + "\n")
        bare = fleet_load.startup_counts(p / "bare.jsonl")
        self.assertIsNone(bare["mcp_servers"])
        self.assertIn("mcp_servers unread", fleet_load.over_ceiling(bare, ceiling))
        # A real zero: the measured lean run's deferred_tools_delta lists no MCP server.
        self.session("lean", LEAN)
        lean = fleet_load.startup_counts(p / "lean.jsonl")
        self.assertEqual(lean["mcp_servers"], 0)
        self.assertFalse([o for o in fleet_load.over_ceiling(lean, ceiling) if o.startswith("mcp_servers")])
        # An instructions record alone is a read: it names a server, so the count is not unread.
        self.session("instr", json.dumps({"type": "attachment", "attachment": {
            "type": "mcp_instructions_delta", "addedNames": ["linear"], "addedBlocks": ["## x"],
            "removedNames": []}}) + "\n")
        self.assertEqual(fleet_load.startup_counts(p / "instr.jsonl")["mcp_servers"], 1)

    def test_a_failed_server_entry_in_the_cli_shape_is_counted(self):
        # The CLI writes failedMcpServers entries as objects ({"name", "errorCode", "error"};
        # 14 of 400 real transcripts on 2026-11-13). set() on them raised TypeError, so the
        # run's whole row was lost in the full-launch fallback the ratchet exists to catch.
        rec = [json.loads(x) for x in LEAN.splitlines()]
        rec[1]["attachment"]["failedMcpServers"] = [
            {"name": "apify", "errorCode": "CONNECT_TIMEOUT", "error": "MCP server apify connection timed out after 60000ms"}]
        self.session("failed", "\n".join(json.dumps(r) for r in rec) + "\n")
        counts = fleet_load.startup_counts(self.cfg / "projects" / "-tree" / "failed.jsonl")
        self.assertEqual(counts["mcp_servers"], 1)
        self.assertIn("mcp_servers 1 > 0", fleet_load.over_ceiling(counts, {"mcp_servers": 0}))

    def test_the_alert_names_the_job_it_measured(self):
        # PR #797 review minor 2: the line said "worker" for any --job, pointing Sana at the wrong row.
        d = json.loads(self.allow.read_text())
        d["jobs"]["review"]["startup_ceiling"] = {"skills": 60}
        self.allow.write_text(json.dumps(d))
        self.session("big", tx_lines(200, [], []))
        alert = fleet_load.startup("big", "ASK-9", self.tmp / "s.jsonl", self.cfg, job="review", allow=self.allow)
        self.assertTrue(alert.startswith("review start-up grew past its ceiling on ASK-9"), alert)
        self.assertIn("review.startup_ceiling", alert)
        self.assertNotIn("worker", alert)

    def test_no_transcript_no_row(self):
        rec = self.tmp / "state" / "worker-startup.jsonl"
        self.assertEqual(fleet_load.startup("missing", "ASK-1", rec, self.cfg, allow=self.allow), "")
        self.assertFalse(rec.exists())


class Cli(Base):
    def test_exit_codes(self):
        err = io.StringIO()
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(err):
            self.assertEqual(fleet_load.main(["mcp-config", "--job", "worker"]), 0)
        self.assertEqual(json.loads(out.getvalue()), {"mcpServers": {}})
        with redirect_stdout(io.StringIO()), redirect_stderr(err):
            self.assertEqual(fleet_load.main(["settings", "--job", "nosuchjob", "--tree", str(self.tree)]), 1)


if __name__ == "__main__":
    unittest.main()
