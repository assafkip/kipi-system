"""The shared Reddit source list, without a network."""
from __future__ import annotations

import sys
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PLUGIN_ROOT))

from reddit_arctic import sources  # noqa: E402


def test_the_one_list_carries_every_required_room():
    required = {"threatintel", "OSINT", "Scams", "phishing"}
    assert required <= set(sources.SOURCES)
    assert set(sources.PODCAST_SUBREDDITS) <= set(sources.SOURCES)
    assert set(sources.AMBER_SUBREDDITS) <= set(sources.SOURCES)


def test_the_union_is_unique_case_insensitively():
    lowered = [name.lower() for name in sources.SOURCES]
    assert len(lowered) == len(set(lowered))


def test_each_consumer_reads_a_named_view_of_that_one_list():
    for lane in ("threat_signals", "investigations", "amber", "hourly", "podcast"):
        assert set(sources.for_lane(lane)) <= set(sources.SOURCES)
    assert sources.for_lane("podcast") == ("ClaudeCode", "mcp", "ClaudeAI", "LocalLLaMA")
    assert sources.for_lane("hourly") == sources.for_lane("amber")
    assert sources.for_source("reddit-tools") == sources.for_lane("podcast")
    assert sources.for_source("reddit-prof-services") == sources.for_lane("amber")


def test_an_unknown_config_source_falls_back_to_its_own_rows():
    assert sources.for_source("a-test-source", ["one", "two"]) == ("one", "two")
    assert sources.for_source("a-test-source") == ()