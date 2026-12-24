#!/usr/bin/env python3
"""Every open PR is read, however many pages it takes (ASK-6332)."""
from __future__ import annotations

import importlib.util
import json
import pathlib
import sys
from types import SimpleNamespace

import pytest

HERE = pathlib.Path(__file__).resolve().parent
SWEEP_PATH = HERE.parent / "scripts" / "stall-sweep.py"


def _load():
    spec = importlib.util.spec_from_file_location("stall_sweep_pr_pagination", SWEEP_PATH)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


sweep = _load()


def _graphql_pages(pages):
    calls = []

    def run(cmd, **kwargs):
        cursor = None
        for arg in cmd:
            if arg.startswith("cursor="):
                cursor = arg.split("=", 1)[1]
        calls.append(cursor)
        numbers, has_next, next_cursor = pages[len(calls) - 1]
        payload = {"data": {"repository": {"pullRequests": {
            "nodes": [{"number": n} for n in numbers],
            "pageInfo": {"hasNextPage": has_next, "endCursor": next_cursor},
        }}}}
        return SimpleNamespace(returncode=0, stdout=json.dumps(payload), stderr="")

    return run, calls


def test_every_page_is_read_until_github_says_the_list_is_complete():
    run, calls = _graphql_pages([
        (range(30), True, "c0"),
        (range(30, 35), False, None),
    ])
    prs = sweep.fetch_prs("assafkip/kipi-system", run=run)
    assert calls == [None, "c0"]
    assert [pr["number"] for pr in prs] == list(range(35))
    assert {pr["repo"] for pr in prs} == {"assafkip/kipi-system"}


def test_a_list_that_never_ends_stays_incomplete_at_the_page_bound():
    pages = [(range(30), True, f"c{i}") for i in range(sweep.PR_MAX_PAGES)]
    run, calls = _graphql_pages(pages)
    with pytest.raises(RuntimeError, match="more than 600 open PRs"):
        sweep.fetch_prs("assafkip/kipi-system", run=run)
    assert calls == [None] + [f"c{i}" for i in range(sweep.PR_MAX_PAGES - 1)]


@pytest.mark.parametrize("payload,message", [
    ({"data": {"repository": None}}, "repository read failed"),
    ({"errors": [{"message": "boom"}]}, "boom"),
])
def test_a_failed_read_is_not_an_empty_pr_list(payload, message):
    def run(cmd, **kwargs):
        return SimpleNamespace(returncode=0, stdout=json.dumps(payload), stderr="")

    with pytest.raises(RuntimeError, match=message):
        sweep.fetch_prs("assafkip/kipi-system", run=run)