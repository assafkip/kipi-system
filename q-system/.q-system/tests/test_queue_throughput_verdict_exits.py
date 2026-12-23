"""queue-throughput-watch.py's own exit codes are verdicts, not launchd failures (ASK-7755).

PR #1319 opus re-review major 1: `run --apply` exits 1 on RED and 9 on an incomplete
read, and neither was declared in launchd-verdict-exits.json, so launchd-health-check.py
and fleet-health-daily.py filed "launchd-failing com.kipi.queue-throughput" for the
job's own answer on every stall.
"""
from __future__ import annotations

import importlib.util
import pathlib

SCRIPTS = pathlib.Path(__file__).resolve().parents[1] / "scripts"


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_watchs_red_and_incomplete_exits_are_declared_verdicts():
    wd = _load("wd", "launchd-health-check.py")
    qtw = _load("qtw", "queue-throughput-watch.py")
    for code in (qtw.EXIT_RED, qtw.EXIT_INCOMPLETE):
        assert wd.verdict_reason("com.kipi.queue-throughput", code), code
    assert wd.verdict_reason("com.kipi.queue-throughput", qtw.EXIT_USAGE) is None


def test_the_watch_declares_exactly_its_red_and_incomplete_exits():
    wd = _load("wd", "launchd-health-check.py")
    qtw = _load("qtw", "queue-throughput-watch.py")
    assert set(wd.load_verdict_exits()["com.kipi.queue-throughput"]) == {
        qtw.EXIT_RED, qtw.EXIT_INCOMPLETE}


if __name__ == "__main__":
    import sys
    import pytest
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
