"""ASK-1930: commands.md routes /q-morning to the one-message brief, not the retired pipeline.

commands.md reaches every instance through the updater, unlike root CLAUDE.md, so a stale
route here is read fleet-wide as the live one. The 9-phase agent pipeline is RETIRED by
decisions.md RULE-2026-08-30-A; the brief is `morning-brief.py`.
"""
from pathlib import Path

COMMANDS = Path(__file__).resolve().parents[1] / "commands.md"


def _section() -> str:
    text = COMMANDS.read_text(encoding="utf-8")
    start = text.index("### Morning briefing (`/q-morning`)")
    end = text.index("\n### ", start + 1)
    return text[start:end]


def test_the_q_morning_section_names_the_brief():
    assert "morning-brief.py" in _section()


def test_the_q_morning_section_does_not_route_to_the_retired_pipeline():
    sec = _section()
    for retired in ("step-orchestrator.md", "fully handled by the agent pipeline",
                    "agent pipeline is the source of truth"):
        assert retired not in sec, retired


def test_the_section_is_found_where_it_lives():
    """CONTROL: the slicer reads the real heading, so a pass is not an empty slice."""
    assert _section().startswith("### Morning briefing")
    assert len(_section()) > 50


def test_the_command_table_row_describes_the_brief():
    """PR #1124 round 1: the summary row still described the pipeline's parallel checks."""
    row = next(l for l in COMMANDS.read_text(encoding="utf-8").splitlines()
               if l.startswith("| `/q-morning` |"))
    assert "morning-brief.py" in row and "in parallel" not in row



# ASK-6993: the retired pipeline's numbered steps. Each id below was a phase of the
# 9-phase run that RULE-2026-08-30-A retired; a duty that still cites one names a
# runner that does not exist. The audit found every one either LIVE under another
# runner (cited by that runner's name now) or retired with the pipeline (text removed).
import re

_RETIRED_STEP = re.compile(
    r"q-morning`?\s+Step"                       # "/q-morning Step 6"
    r"|\bStep (?:0[a-f]?|1\.5|2\.5|3\.[5-8]|5\.[89]b?|7\.5|9\.5)\b"  # pipeline step ids
    r"|Monday (?:`/q-morning`|Step)"            # the Monday review hook
    r"|during morning routine"                  # the 1st-of-month hook
    r"|MORNING ROUTINE HALTED"                  # the Step 0f fail-fast protocol
)


def _retired_step_lines(text: str) -> list:
    return [l for l in text.splitlines() if _RETIRED_STEP.search(l)]


def test_no_duty_cites_a_retired_morning_step():
    hits = _retired_step_lines(COMMANDS.read_text(encoding="utf-8"))
    assert hits == [], "\n".join(hits)


def test_the_retired_step_matcher_catches_each_shape():
    """CONTROL: a matcher that can never fire would pass the test above on any text."""
    for planted in ("Run the check (same as `/q-morning` Step 6)",
                    "Next session reads this in Step 0c",
                    "auto-detected in Step 3.8 Part D",
                    "Step 0f is the VERY FIRST thing that runs",
                    "Monday Step 3.7: Review weekly files",
                    "Monthly audit (1st of month, during morning routine):",
                    "MORNING ROUTINE HALTED AT STEP [X]"):
        assert _retired_step_lines(planted), planted
    # A debrief's own numbered steps are not pipeline steps.
    assert not _retired_step_lines("After reading the history (Step 2) but before (Step 3)")
