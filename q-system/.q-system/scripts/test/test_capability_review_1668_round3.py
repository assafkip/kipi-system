#!/usr/bin/env python3
"""PR #1668 review round 4: a Done that commits before Linear's own request
timeout returns rc 1, not the outer subprocess's synthetic 124.

The route must read the issue state after ANY failed Done. Otherwise the
compensating restore puts blocked:capability back on a Completed ticket and
linear-not-done-reopen.py returns the merged work to the dispatch pool.

RED ON THE ROUND-3 FIX HEAD: the route restores the hold on Completed work.
"""
from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from test_capability_review_1668 import _times  # noqa: E402
from test_capability_route import BLOCK, LoopLinear, _load_live, load  # noqa: E402


def test_done_request_failure_after_commit_does_not_restore_hold():
    """linear-sync cmd_done returns 1 when its GraphQL response fails after
    the mutation committed. That ordinary exit is ambiguous, so the route
    must read the state before deciding whether to restore the hold."""
    t = _times()
    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        load(td)
        loop = LoopLinear()
        try:
            ident = "ASK-TR"
            url = "https://github.com/o/r/pull/14"
            loop.issues[ident] = {"labels": {"owner:sana", BLOCK}, "state": "started"}
            os.environ.update(KIPI_LINEAR_API_URL=loop.url,
                              KIPI_LINEAR_API_KEY="fixture-key-not-a-secret",
                              KIPI_LOCK_DIR=str(td / "locks"))
            mod = _load_live(td, "cbe_review_request_timeout_committed")
            real_sync = mod._sync
            calls = []

            def sync(verb, ident, *args):
                rc, detail = real_sync(verb, ident, *args)
                calls.append(verb)
                if verb == "done":
                    # linear-sync's own 30s request timeout is caught as a
                    # LinearAPIError and returns EXIT_USAGE (1), even when the
                    # mutation already committed.
                    return 1, ("BLOCK: network: response timed out after the "
                               "mutation committed")
                return rc, detail

            mod._sync = sync
            line, outcome = mod.route_merged(ident, url, True)
            assert outcome == "cleared", (line, outcome)
            assert loop.issues[ident]["state"] == "completed", loop.issues
            assert BLOCK not in loop.issues[ident]["labels"], loop.issues
            assert "label" not in calls, calls
            assert any("The linked PR merged" in c
                       for c in loop.comments.get(ident, [])), loop.comments

            spec = importlib.util.spec_from_file_location(
                "linear_not_done_reopen", HERE.parent / "linear-not-done-reopen.py")
            reopen = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(reopen)
            issue = loop.issue(ident)
            issue["attachments"] = {"nodes": [{
                "url": url,
                "createdAt": t["linked"],
                "metadata": {"status": "merged", "mergedAt": t["merged"]},
            }]}
            issue["history"] = {"nodes": [{
                "createdAt": t["parked"],
                "addedLabelIds": ["l-" + BLOCK],
            }]}
            decision = reopen.decide(issue, {})
            assert decision["reopen"] is False, decision
        finally:
            loop.srv.shutdown()


def main() -> int:
    tests = [v for k, v in sorted(globals().items())
             if k.startswith("test_") and callable(v)]
    failed = []
    for test in tests:
        try:
            test()
            print(f"  ok   {test.__name__}")
        except Exception as exc:  # noqa: BLE001
            failed.append(test.__name__)
            print(f"  FAIL {test.__name__}: {exc!r}")
    print(f"\n{'FAIL' if failed else 'PASS'}: {len(failed)} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())