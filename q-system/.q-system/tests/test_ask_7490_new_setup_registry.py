"""ASK-7490: a deleted fleet directory is retired, not reported as old setup.

The daily new-setup-check reads instances[] only. A deleted repo's row must move
to eliminated[], under a generic public label when the client-name guard refuses
to let the original name and path be re-added.
"""
import json
from pathlib import Path

REGISTRY = Path(__file__).resolve().parents[3] / "instance-registry.json"
RETIRED = "retired-consulting-repo"


def test_the_deleted_repo_is_eliminated_not_active():
    registry = json.loads(REGISTRY.read_text())
    active = {row.get("name") for row in registry.get("instances", [])}
    eliminated = {row.get("name"): row for row in registry.get("eliminated", [])}

    assert RETIRED not in active
    assert RETIRED in eliminated
    row = eliminated[RETIRED]
    assert "ASK-7490" in row["status"]
    assert "new-setup-check" in row["note"]
