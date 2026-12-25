"""The fleet worker tells its session which ticket it was dispatched on (ASK-5967).

Why: focus_gate.py (~/.config/kipi/focus-gate/hooks, a host-local PreToolUse hook) refuses
`gh pr create` for any ticket on no critical list. Fleet tickets are on no list by definition,
so every worker session was refused at its own PR step and fell back to the shell's bodyless
PR. The gate now lets a session open the PR for exactly the ticket it was dispatched on, but
only when the claude process carries BOTH KIPI_AGENT and KIPI_DISPATCHED_ISSUE. Only this
launch line sets them, so a founder session stays gated. If the line drops the second var,
the gate goes back to refusing every worker, silently: this test is the wire.
"""
import re
from pathlib import Path

WORKER = Path(__file__).resolve().parents[1] / "scripts" / "linear-worker.sh"
LAUNCH = re.compile(r"KIPI_AGENT='\$AGENT'[^\n]*\$FLEET_CLAUDE -p")


def _launch_lines():
    return [ln for ln in WORKER.read_text().splitlines() if LAUNCH.search(ln)]


def test_there_is_a_worker_session_launch():
    # Control: if the launch line is renamed, the pin below would pass on zero lines.
    assert _launch_lines(), "no `KIPI_AGENT='$AGENT' ... $FLEET_CLAUDE -p` line in linear-worker.sh"


def test_every_worker_launch_names_the_dispatched_issue():
    missing = [ln.strip()[:160] for ln in _launch_lines() if "KIPI_DISPATCHED_ISSUE='$ISSUE'" not in ln]
    assert not missing, "worker launch without KIPI_DISPATCHED_ISSUE='$ISSUE' (focus_gate refuses its PR): %s" % missing
