"""A key added to a shell profile needs a fresh process, not an MCP reconnect (ASK-7606).

Holds the lesson a-newly-set-api-key-needs-a-full-relaunch-not-just-reconnecting: the setup
playbook is where someone with this fault looks, so the fix has to be written there.
"""
from pathlib import Path

PLAYBOOK = Path(__file__).resolve().parents[1] / "onboarding/mcp-setup-playbook.md"
HEADING = '### "I added an API key to my shell profile but the MCP still fails"'


def test_a_new_key_in_the_shell_profile_asks_for_a_full_relaunch():
    text = PLAYBOOK.read_text()
    assert HEADING in text, "the playbook has no entry for a key added to a shell profile"
    section = text.split(HEADING, 1)[1].split("\n### ", 1)[0].lower()
    fix = [line for line in section.splitlines() if "fresh terminal" in line and "relaunch" in line]
    assert fix, "the entry never says to relaunch from a fresh terminal"
    assert any("reconnect" in line and "not enough" in line for line in fix), \
        "the entry does not say that reconnecting the server is not enough"
