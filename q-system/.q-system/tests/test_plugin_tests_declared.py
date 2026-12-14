#!/usr/bin/env python3
"""Every tracked plugin test file is run by something (ASK-6846).

THE DEFECT. capability/scope_exempt/plugins__.json exempted plugin test trees
because "plugins/*/tests are run by the plugin's own harness". No CI step ran
most of them: 157 tracked test_*.py files under plugins/, and the ones under no
.verify-suites entry and in no expected_tests declaration were gated by nothing.
Same class as ASK-6797, where slop_shapes.py ran zero of its tests because
test_reveal_twist.py was undeclared.

THE RULE. A tracked plugins/ file matching the capability gate's TEST_PATTERNS is
covered when it sits under a .verify-suites entry (verify.sh runs pytest there) or
has an expected_tests declaration (the capability gate runs it). A file that is
neither must be in KNOWN_RED below, by name, with its measured failure. Anything
else is listed by name and fails this test.

Measured 2026-12-14: 35 were uncovered. Run the gate's way on a laptop, 27
passed; the capability gate in CI (validate run 49403022483, PR #1188) then
failed 5 of those 27, because CI has no PyYAML and no live $HOME hook. So 22
are declared and 13 are KNOWN_RED. A laptop pass is not the gate's verdict.
Declaring a red file would turn the capability gate red on arrival; leaving it
unnamed is the silent gap this test exists to close. Fixing one means declaring
it and deleting its row.

Reads the git index of this repo only; runs no test and touches no live path.
"""
from __future__ import annotations

import fnmatch
import json
import pathlib
import subprocess

ROOT = pathlib.Path(__file__).resolve().parents[3]
FRAGMENTS = ROOT / "q-system" / ".q-system" / "capability" / "expected_tests"
EXEMPT = ROOT / "q-system" / ".q-system" / "capability" / "scope_exempt" / "plugins__.json"
# The capability gate's own TEST_PATTERNS (capability-gate.py).
PATTERNS = ("test_*.py", "test-*.py", "test-*.sh")


MCP = "plugins/kipi-core/kipi-mcp/tests/"
KNOWN_RED = {
    MCP + "test_apify_executor.py": "7 failed",
    MCP + "test_backup.py": "every test errors at setup",
    MCP + "test_git_ops.py": "every test errors at setup",
    MCP + "test_harvest_orchestrator.py": "11 failed",
    MCP + "test_http_executor.py": "collection error: no module feedparser",
    MCP + "test_morning_init.py": "1 failed, 53 passed (TestDeliverablesCheck)",
    MCP + "test_server_integration.py": "5 failed, 3 passed",
    "plugins/kipi-design/hooks/tests/test_publish_gate.py": "exit 5: its one test skips",
    # Green on a laptop, red in CI (validate run 49403022483).
    MCP + "test_competitive_intel.py": "CI: no module yaml",
    MCP + "test_signal_core.py": "CI: no module yaml",
    MCP + "test_source_registry.py": "CI: no module yaml",
    "plugins/kipi-core/scripts/test/test-capability-signer.sh": "CI: rc=1",
    "plugins/kipi-core/scripts/test/test-capability-token-wiring.sh":
        "CI: rc=1, needs the live $HOME/.claude/hooks/destructive-op-deny.sh",
}


def tracked_plugin_tests() -> list:
    out = subprocess.run(["git", "-C", str(ROOT), "ls-files", "plugins"],
                         capture_output=True, text=True, check=True).stdout.split("\n")
    return sorted(p for p in out
                  if p and any(fnmatch.fnmatch(p.rsplit("/", 1)[-1], pat) for pat in PATTERNS))


def suite_entries() -> list:
    lines = (ROOT / ".verify-suites").read_text().splitlines()
    return [ln.strip().rstrip("/") for ln in lines if ln.strip() and not ln.lstrip().startswith("#")]


def declared() -> set:
    return {json.loads(f.read_text()).get("path") for f in FRAGMENTS.glob("*.json")}


def uncovered() -> list:
    suites, decl = suite_entries(), declared()
    return [p for p in tracked_plugin_tests()
            if p not in decl and p not in KNOWN_RED
            and not any(p == s or p.startswith(s + "/") for s in suites)]


def test_the_instrument_sees_plugin_tests():
    """Negative control: an empty listing would make the main assertion pass vacuously."""
    assert len(tracked_plugin_tests()) > 100


def test_every_plugin_test_file_is_run_by_a_suite_or_a_declaration():
    left = uncovered()
    assert not left, (f"{len(left)} tracked plugin test file(s) are run by nothing. Add the "
                      f"directory to .verify-suites (measured green) or declare the file in "
                      f"capability/expected_tests/:\n  " + "\n  ".join(left))


def test_every_known_red_row_is_still_tracked_and_still_unrun():
    """A fixed file must move to a declaration; a deleted one must leave the list."""
    tracked, decl = set(tracked_plugin_tests()), declared()
    assert not [p for p in KNOWN_RED if p not in tracked], "KNOWN_RED names an untracked file"
    assert not [p for p in KNOWN_RED if p in decl], "a KNOWN_RED file is declared: drop its row"


def test_the_exemption_text_claims_no_harness_that_does_not_run():
    reason = json.loads(EXEMPT.read_text())["reason"]
    assert "run by the plugin's own harness" not in reason
    # The uncovered_known row the old reason cited carried the same claim (PR #1188
    # review, minor).
    known = ROOT / "q-system" / ".q-system" / "capability" / "uncovered_known"
    assert not [f.name for f in known.glob("*.json") if "own harness" in f.read_text()]
    assert "83 tracked" not in reason
    assert "test_plugin_tests_declared.py" in reason
