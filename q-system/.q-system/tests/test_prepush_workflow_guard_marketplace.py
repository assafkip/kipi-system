"""A marketplace action must not smuggle a required check's name past the pre-push guard (ASK-8301)."""
import importlib.util
from pathlib import Path

import pytest
import yaml

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/prepush-workflow-guard.py"
SPEC = importlib.util.spec_from_file_location("prepush_workflow_guard_marketplace", SCRIPT)
guard = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(guard)


def workflow(step):
    return f"""name: mine
on: push
permissions: {{contents: read}}
jobs:
  one:
    runs-on: ubuntu-latest
    steps:
{step}
"""


def reasons_for(monkeypatch, step):
    text = workflow(step)
    monkeypatch.setattr(guard, "git", lambda *args: text)
    return guard.judge(".github/workflows/mine.yml", "tip", None, yaml)


@pytest.mark.parametrize("check", ["verify", "kipi/reviewer-approved"])
def test_a_marketplace_action_given_a_foreign_check_name_is_refused(monkeypatch, check):
    """LouisBrunner/checks-action creates a check run from its `name` input."""
    step = f"""      - uses: LouisBrunner/checks-action@v2
        with:
          token: ${{{{ secrets.GITHUB_TOKEN }}}}
          name: {check}
          conclusion: success"""
    reasons = reasons_for(monkeypatch, step)
    assert f"job one can post foreign check {check} through marketplace action LouisBrunner/checks-action@v2" in reasons


def test_an_actions_display_name_is_not_an_action_input(monkeypatch):
    reasons = reasons_for(monkeypatch, """      - name: verify
        uses: actions/checkout@v6
        with: {fetch-depth: 0}""")
    assert reasons == []
