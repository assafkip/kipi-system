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
import importlib.util
import os
import re

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
GUARD = os.path.join(ROOT, "q-system", ".q-system", "token-guard.py")
TOKEN_DISCIPLINE = os.path.join(ROOT, ".claude", "rules", "token-discipline.md")
LOOP_EXITS = os.path.join(ROOT, ".claude", "rules", "loop-exits.md")
WORKER = os.path.join(ROOT, "q-system", ".q-system", "scripts", "linear-worker.sh")

# Synonyms too (PR #1016 review): "escalate to the founder" is the same ask.
FOUNDER_ASK = re.compile(
    r"\b(tell|ask|escalate to|ping|notify|message|page|contact|check with|wait for) the founder",
    re.I)
# Env vars the rules cite as NAME=value. Every OTHER cited NAME must be a
# token-guard constant, so a renamed or env-driven constant fails here instead
# of leaving the rule citing a name the guard no longer reads (PR #1016 review).
CITED_ENV_VARS = {"KIPI_TOKEN_GUARD_VOLUME_CEILING", "ALLOW_DESTRUCTIVE"}
# The worker reads a refusal only from these files: the Sana brief's step 7 names
# the first two; the second-runner brief names the third (PR #1016 round 2).
REFUSAL_FILES = (".sana-blocked-capability", ".sana-needs-scope", ".codex-blocked-capability")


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
        dangling = sorted({n for n, _ in cited if n not in consts and n not in CITED_ENV_VARS})
        assert dangling == [], f"{os.path.basename(path)} cites names token-guard.py does not define as int literals: {dangling}"
        checked = [(n, v) for n, v in cited if n in consts]
        assert checked, f"{os.path.basename(path)} cites no token-guard constant"
        wrong = [(n, v, consts[n]) for n, v in checked if int(v) != consts[n]]
        assert wrong == [], f"{os.path.basename(path)} cites stale values: {wrong}"


def _load_guard():
    """A fresh module object, so VOLUME_CEILING_ENABLED is read from the env as
    the test set it. Importing runs no hook: main() sits behind __name__."""
    spec = importlib.util.spec_from_file_location("token_guard_under_test", GUARD)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_volume_ceiling_is_off_by_default(monkeypatch, tmp_path):
    # Asks the activation path itself, not a source substring (PR #1016 review):
    # re-enabling the ceiling inside _volume_ceiling_active must turn this red.
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    monkeypatch.delenv("KIPI_TOKEN_GUARD_VOLUME_CEILING", raising=False)
    assert _load_guard()._volume_ceiling_active() is False
    # Control: the same path does report ON when the env var is set, so the
    # assertion above can fail.
    monkeypatch.setenv("KIPI_TOKEN_GUARD_VOLUME_CEILING", "1")
    assert _load_guard()._volume_ceiling_active() is True


def test_blocked_agents_are_sent_to_the_worker_refusal_files():
    # PR #1016 review, major: "say it in the final report; the worker routes it
    # to Sana" named a route no code has. The worker reads only these files.
    worker = _read(WORKER)
    text = _read(TOKEN_DISCIPLINE)
    for name in REFUSAL_FILES:
        assert name in worker, f"linear-worker.sh no longer reads {name}"
        assert name in text, f"token-discipline.md does not name {name}"
    assert "routes it to Sana" not in text


def test_token_discipline_says_the_volume_block_is_off():
    lines = [l for l in _read(TOKEN_DISCIPLINE).splitlines() if "50 tool calls" in l]
    assert lines, "token-discipline.md no longer names the 50-call block"
    for line in lines:
        assert "OFF" in line and "KIPI_TOKEN_GUARD_VOLUME_CEILING=1" in line, line


def test_loop_exits_keeps_its_pointer_to_the_guard():
    text = _read(LOOP_EXITS)
    assert "VOLUME_CEILING" in text and "token-guard.py" in text
    row2 = [l for l in text.splitlines() if l.startswith("| 2 |")]
    assert row2 and "KIPI_TOKEN_GUARD_VOLUME_CEILING=1" in row2[0], row2
