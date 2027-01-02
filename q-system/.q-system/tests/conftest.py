"""Shared fixtures for this test directory."""
import pytest


@pytest.fixture(autouse=True)
def _not_a_cloud_session(monkeypatch):
    # auto-commit.py commits nothing when CLAUDE_CODE_REMOTE is set
    # (sp-8680be69). Its tests fire the hook with an inherited os.environ, so
    # inside a cloud session (a routine, a cloud PR review) every one of them
    # went red on the marker, not on a defect. Measured: 19 + 6 reds.
    monkeypatch.delenv("CLAUDE_CODE_REMOTE", raising=False)


@pytest.fixture(autouse=True)
def _not_inside_a_review(monkeypatch):
    # A reader runs these tests from inside a review, so they inherit the variables that
    # tell pr-review-agent.sh who is reading. On 2026-12-24 a case took itself for a second
    # read and blocked PR #1508; GitHub never sets them, so it was green there.
    for name in ("KIPI_RISK_SEAT_SHA", "KIPI_REVIEW_SEAT", "KIPI_ROUTE_SEAT"):
        monkeypatch.delenv(name, raising=False)
