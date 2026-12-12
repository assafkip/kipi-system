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

