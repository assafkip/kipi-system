#!/usr/bin/env python3
"""ASK-7322 rework: a requeued merged PR keeps a finding on the ticket itself.

The progress note carries all findings, but it can fail after the requeue. The
requeue comment is the one permanent record that already landed, so it must name
the first finding rather than only saying that findings exist.
"""
from __future__ import annotations

import importlib.util
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


tcmr = _load("tcmr_requeue_reason", HERE / "test_capability_merged_route.py")
world = tcmr.world


def test_the_requeue_comment_carries_the_first_finding(world):
    mod, loop = world
    mod.route_merged("ASK-2Q", {"url": "https://github.com/o/r/pull/2", "head": "b" * 40,
                                "verdict": "REQUEST CHANGES", "review": "/r.md",
                                "findings": ["major: the merged code is wrong (src/x.py:10)"]}, True)
    requeued = [c for c in loop.comments["ASK-2Q"] if "Back to Backlog" in c]
    assert requeued, loop.comments
    assert "the merged code is wrong" in requeued[-1], requeued


def test_an_approved_progress_failure_is_not_reported_as_a_missed_done(monkeypatch, capsys):
    mod = tcmr._load("cbe_progress_fail", tcmr.SCRIPTS / "capability_block_expiry.py")
    tcmr._stub_main(mod, monkeypatch, "ASK-6P", "APPROVE",
                    progress=(1, "Linear refused commentCreate"))

    rc = mod._main(["--repo-project", "P", "--apply"])
    out = capsys.readouterr().out

    assert rc == mod.EXIT_OK, out
    assert "moved to Done" in out and "route note did NOT post" in out, out
    assert "Done step did NOT finish" not in out, out