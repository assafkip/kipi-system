"""The two rule files that describe token-guard.py say what it actually does.

Rule-ID: RULE-2026-12-05-TOKDISC (.claude/rules/token-discipline.md, "# Token Discipline")
Rule-ID: RULE-2026-12-05-LOOPEXIT (.claude/rules/loop-exits.md, "## The 8 exits ...")

The scar (harness audit 2026-12-03, finding M3; ASK-6425): token-discipline.md
loads into every worker run and told the agent to "tell the founder" or "ask the
founder" 5 times, though the worker runs unattended and has no founder to ask. It
also listed the 50-call volume block as live after the founder turned it off on
2026-11-21 ("remove the 50 tool call block"), and gave the agent cap as 25 while
token-guard.py held 30. loop-exits.md cited the same volume ceiling as the live
turn cap. Prose drifted from code because nothing compared them; this test does.

Read-only: it parses the tracked rule files and token-guard.py source. It never
runs the guard and never touches a guard cache.
"""

import ast
import os
import re

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
GUARD = os.path.join(ROOT, "q-system", ".q-system", "token-guard.py")
TOKEN_DISCIPLINE = os.path.join(ROOT, ".claude", "rules", "token-discipline.md")
LOOP_EXITS = os.path.join(ROOT, ".claude", "rules", "loop-exits.md")

FOUNDER_ASK = re.compile(r"(tell|ask) the founder", re.I)


def _read(path):
    with open(path) as fh:
        return fh.read()


def _guard_constants():
    """Module-level NAME = <int> assignments in token-guard.py."""
    out = {}
    for node in ast.parse(_read(GUARD)).body:
        if (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
                and isinstance(node.value, ast.Constant)
                and isinstance(node.value.value, int)
                and not isinstance(node.value.value, bool)):
            out[node.targets[0].id] = node.value.value
    return out


def test_rules_never_tell_the_agent_to_ask_the_founder():
    for path in (TOKEN_DISCIPLINE, LOOP_EXITS):
        hits = FOUNDER_ASK.findall(_read(path))
        assert hits == [], f"{os.path.basename(path)}: {len(hits)} founder asks"


def test_every_constant_a_rule_cites_matches_the_guard():
    consts = _guard_constants()
    assert consts.get("AGENT_CEILING"), "token-guard.py lost AGENT_CEILING"
    for path in (TOKEN_DISCIPLINE, LOOP_EXITS):
        cited = re.findall(r"`?\b([A-Z][A-Z_]+)=(\d+)", _read(path))
        checked = [(n, v) for n, v in cited if n in consts]
        assert checked, f"{os.path.basename(path)} cites no token-guard constant"
        wrong = [(n, v, consts[n]) for n, v in checked if int(v) != consts[n]]
        assert wrong == [], f"{os.path.basename(path)} cites stale values: {wrong}"


def test_token_discipline_says_the_volume_block_is_off():
    src = _read(GUARD)
    # The guard: off unless the env var is exactly "1".
    assert 'os.environ.get("KIPI_TOKEN_GUARD_VOLUME_CEILING") == "1"' in src
    lines = [l for l in _read(TOKEN_DISCIPLINE).splitlines() if "50 tool calls" in l]
    assert lines, "token-discipline.md no longer names the 50-call block"
    for line in lines:
        assert "OFF" in line and "KIPI_TOKEN_GUARD_VOLUME_CEILING=1" in line, line


def test_loop_exits_keeps_its_pointer_to_the_guard():
    text = _read(LOOP_EXITS)
    assert "VOLUME_CEILING" in text and "token-guard.py" in text
    row2 = [l for l in text.splitlines() if l.startswith("| 2 |")]
    assert row2 and "KIPI_TOKEN_GUARD_VOLUME_CEILING=1" in row2[0], row2
