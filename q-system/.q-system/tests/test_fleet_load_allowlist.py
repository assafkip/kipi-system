"""The load allowlist per job class is real data (RULE-2026-11-13-E).

Sana's decision 2026-11-13 (D1): a headless worker, the PR reviewer and background calls
load only the fleet's own plugins a job class names, no account connectors, and the big
non-fleet plugins leave user scope. The file is q-system/.q-system/fleet-load-allowlist.json.
ASK-4756 wires the launchers to read it. This test holds the file to the fleet as it
exists: a plugin name must be one the fleet marketplace ships, an MCP server one a fleet
plugin declares, and no fleet plugin may be listed to leave user scope.

WHY a closed check on names: the file is read by launch flags later, and a typo there
turns into a plugin that silently does not load. A name that is not in the marketplace
manifest is refused here, before any launcher reads it.
"""
import json
import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
ALLOW = REPO / "q-system/.q-system/fleet-load-allowlist.json"
MARKET = REPO / ".claude-plugin/marketplace.json"
JOBS = {"worker", "review", "background"}
INSTALL_KEY = re.compile(r"^[a-z0-9-]+@[a-z0-9-]+$")


def fleet():
    m = json.loads(MARKET.read_text())
    plugins = {p["name"] for p in m["plugins"]}
    servers, by_plugin = set(), {}
    for p in m["plugins"]:
        mcp = REPO / p["source"] / ".mcp.json"
        if mcp.exists():
            by_plugin[p["name"]] = set(json.loads(mcp.read_text()).get("mcpServers", {}))
            servers |= by_plugin[p["name"]]
    return m["name"], plugins, servers, by_plugin


# ASK-6019: an exclude is a claudeMdExcludes glob on the job's launch. A wildcard in
# the file name ("**/.claude/rules/*.md") would switch off every rule at once, and a
# CLAUDE.md carries the founder's own instructions, which only he can drop. So each
# glob names exactly one rule file under .claude/rules/, and says why.
EXCLUDE_GLOB = re.compile(r"^\*\*/\.claude/rules/[a-z0-9][a-z0-9-]*\.md$")
# ASK-6055: the ONE CLAUDE.md the founder ruled out of the worker (RULE-2026-11-30-A):
# his user-scope file. Spelled out as a literal, never a pattern, so a project CLAUDE.md
# ("**/CLAUDE.md") or a wildcard cannot ride in on it.
USER_CLAUDE_MD = "~/.claude/CLAUDE.md"


def exclude_problems(job, excludes):
    out = []
    for e in excludes:
        g = str(e.get("glob", ""))
        if g == USER_CLAUDE_MD:
            if job != "worker":
                out.append(f"{job}: only the worker may drop {USER_CLAUDE_MD} (ASK-6055)")
        elif not EXCLUDE_GLOB.match(g):
            out.append(f"{job}: exclude {g!r} is not one named rule file under .claude/rules/")
        if not str(e.get("why", "")).strip():
            out.append(f"{job}: exclude {g!r} has no why")
    return out


def problems(doc, market, plugins, servers, by_plugin):
    out = []
    if set(doc.get("jobs", {})) != JOBS:
        out.append(f"job classes {sorted(doc.get('jobs', {}))} != {sorted(JOBS)}")
    for job, row in doc.get("jobs", {}).items():
        out += [f"{job}: plugin {p} is not a fleet plugin" for p in row.get("plugins", []) if p not in plugins]
        out += [f"{job}: MCP server {s} no fleet plugin declares" for s in row.get("mcp_servers", []) if s not in servers]
        for p in row.get("plugins", []):
            extra = by_plugin.get(p, set()) - set(row.get("mcp_servers", []))
            if extra and row.get("strict_mcp") is not True:   # PR #788 review: kipi-core ships one
                out.append(f"{job}: {p} ships MCP server(s) {sorted(extra)} the row neither lists nor strips")
        if row.get("account_connectors") is not False:
            out.append(f"{job}: account_connectors must be false")
        if not str(row.get("why", "")).strip():
            out.append(f"{job}: no why")
        out += exclude_problems(job, row.get("instruction_excludes") or [])
        # ASK-6069: auto_memory is a bool, and turning the index off names why.
        if "auto_memory" in row:
            if not isinstance(row["auto_memory"], bool):
                out.append(f"{job}: auto_memory must be true or false")
            elif row["auto_memory"] is False and not str(row.get("auto_memory_why", "")).strip():
                out.append(f"{job}: auto_memory off has no auto_memory_why")
        # ASK-7964: only the worker states a mode, and only the one it always had. A wider
        # mode for an unattended run is the founder's decision, so this check refuses it.
        want = "acceptEdits" if job == "worker" else None
        if row.get("permission_mode") != want:
            out.append(f"{job}: permission_mode is {row.get('permission_mode')!r}, want {want!r}")
    for key in doc.get("interactive", {}).get("leave_user_scope", []):
        if not INSTALL_KEY.match(key):
            out.append(f"interactive: {key} is not name@marketplace")
        elif key.endswith("@" + market):
            out.append(f"interactive: {key} is a fleet plugin; fleet plugins stay user scope")
    return out


class FleetLoadAllowlist(unittest.TestCase):
    def test_the_file_matches_the_fleet(self):
        doc = json.loads(ALLOW.read_text())
        self.assertIn("RULE-2026-11-13-E", doc["_"])
        self.assertEqual(problems(doc, *fleet()), [])

    def test_the_worker_keeps_the_guard_plugins(self):
        # the hooks a builder works through ship in these; dropping one drops its gate
        worker = json.loads(ALLOW.read_text())["jobs"]["worker"]["plugins"]
        for p in ("kipi-core", "prd-os"):
            self.assertIn(p, worker)

    def test_negative_self_test_each_check_can_fail(self):
        market, plugins, servers, by_plugin = fleet()
        good = json.loads(ALLOW.read_text())
        self.assertEqual(problems(good, market, plugins, servers, by_plugin), [])
        cases = (
            lambda d: d["jobs"]["worker"]["plugins"].append("posthog"),
            lambda d: d["jobs"]["review"]["mcp_servers"].append("claude_ai_Gmail"),
            lambda d: d["jobs"]["background"].update(account_connectors=True),
            lambda d: d["jobs"]["worker"].pop("strict_mcp"),
            lambda d: d["jobs"].pop("review"),
            lambda d: d["interactive"]["leave_user_scope"].append("kipi-core@" + market),
            lambda d: d["interactive"]["leave_user_scope"].append("posthog"),
            lambda d: d["jobs"]["worker"]["instruction_excludes"].append({"glob": "**/.claude/rules/*.md", "why": "x"}),
            lambda d: d["jobs"]["worker"]["instruction_excludes"].append({"glob": "**/CLAUDE.md", "why": "x"}),
            lambda d: d["jobs"]["worker"]["instruction_excludes"][0].update(why=""),
            lambda d: d["jobs"]["worker"].pop("auto_memory_why"),
            lambda d: d["jobs"]["worker"].update(auto_memory="no"),
            lambda d: d["jobs"]["worker"].pop("permission_mode", None),
            lambda d: d["jobs"]["worker"].update(permission_mode="bypassPermissions"),
            lambda d: d["jobs"]["review"].update(permission_mode="acceptEdits"),
            # ASK-6055: the user-scope file is the worker's alone, and only as that literal.
            lambda d: d["jobs"]["review"].setdefault("instruction_excludes", []).append({"glob": USER_CLAUDE_MD, "why": "x"}),
            lambda d: d["jobs"]["worker"]["instruction_excludes"].append({"glob": "~/.claude/*.md", "why": "x"}),
            lambda d: d["jobs"]["worker"]["instruction_excludes"].append({"glob": "~/projects/x/CLAUDE.md", "why": "x"}),
        )
        for i, mutate in enumerate(cases):
            d = json.loads(json.dumps(good))
            mutate(d)
            self.assertTrue(problems(d, market, plugins, servers, by_plugin), f"case {i} passed")

    def test_the_worker_row_turns_auto_memory_off(self):
        # ASK-6069: remove the key and the worker loads the 14.9k-char memory index again.
        self.assertIs(json.loads(ALLOW.read_text())["jobs"]["worker"]["auto_memory"], False)

    def test_the_worker_row_drops_the_user_claude_md(self):
        # ASK-6055: the pin. Remove the entry and the worker loads the founder's 9,674
        # chars of interactive rules again on every run.
        row = json.loads(ALLOW.read_text())["jobs"]["worker"]
        self.assertIn(USER_CLAUDE_MD, [e["glob"] for e in row["instruction_excludes"]])


if __name__ == "__main__":
    unittest.main()
