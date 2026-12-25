#!/usr/bin/env python3
"""PR #1668 round 7: the three failures that survived the round-5 fixes.

1. an unblock that commits before its client times out must be read back, then
   continue to Done instead of skipping it and reporting the ticket parked;
2. a transient park-history comments read failure skips every check and must
   fail the run, not exit 0;
3. a rejected restore-marker comment must not erase the original park boundary
   when the next sweep runs.

RED ON THE ROUND-5 FIX HEAD: all three fail there.
"""
from __future__ import annotations

import contextlib
import io
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from test_capability_review_1668 import (  # noqa: E402
    SweepLinear, _board, _live, _summary, _times, load,
)
from test_capability_route import BLOCK, LoopLinear  # noqa: E402


class Round7Linear(SweepLinear):
    """SweepLinear with readable label state and a settable restore event."""

    def __init__(self, attachments, parked_at, comments=None, labels=None,
                 label_event=None, comments_error=None):
        super().__init__(attachments, parked_at, comments=comments)
        self.labels = labels or {}
        self.label_event = label_event
        self.comments_error = comments_error

    @staticmethod
    def _label_nodes(names):
        return [{"id": "l-b" if name == BLOCK else "l-" + name, "name": name}
                for name in sorted(names)]

    def graphql(self, query, variables):
        ident = variables.get("id")
        if "comments(" in query and self.comments_error is not None:
            raise self.LinearAPIError(self.comments_error)
        if "history(" in query and "labels(" in query:
            return {"issue": {
                "labels": {"nodes": self._label_nodes(self.labels.get(ident, set()))},
                "history": {"nodes": [{
                    "createdAt": self.label_event or self.parked_at,
                    "addedLabelIds": ["l-b"],
                }]},
            }}
        if "labels(first:" in query:
            return {"issue": {"labels": {
                "nodes": self._label_nodes(self.labels.get(ident, set()))}}}
        return super().graphql(query, variables)


def _run_main(mod):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = mod.main(["--repo-project", "kipi-system", "--apply"])
    return rc, buf.getvalue()


def test_unblock_commit_then_timeout_reads_back_and_finishes_done():
    t = _times()
    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        load(td)
        loop = LoopLinear()
        try:
            ident = "ASK-R7U"
            loop.issues[ident] = {"labels": {"owner:sana", BLOCK}, "state": "started"}
            attachments = {ident: [{
                "url": "https://github.com/o/r/pull/71",
                "createdAt": t["linked"],
                "metadata": {"status": "merged", "mergedAt": t["merged"]},
            }]}
            ls = Round7Linear(attachments, t["parked"], labels={ident: set()})
            mod = _live(td, "cbe_review_unblock_committed", loop, ls, _board([ident]))
            real_sync = mod._sync

            def sync(verb, ident_arg, *args):
                rc, detail = real_sync(verb, ident_arg, *args)
                if verb == "unblock":
                    raise subprocess.TimeoutExpired(
                        cmd=["linear-sync.py", "unblock"], timeout=120)
                return rc, detail

            mod._sync = sync
            rc, out = _run_main(mod)
            summary = _summary(out)
            assert rc == 0, out
            assert summary["cleared"] == 1, out
            assert summary["unblock_failed"] == 0, out
            assert summary["still_blocked"] == 0, out
            assert loop.issues[ident]["state"] == "completed", out
            assert BLOCK not in loop.issues[ident]["labels"], out
        finally:
            loop.srv.shutdown()


def test_park_history_comment_read_failure_fails_the_run():
    t = _times()
    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        load(td)
        loop = LoopLinear()
        try:
            ident = "ASK-R7C"
            loop.issues[ident] = {"labels": {"owner:sana", BLOCK}, "state": "started"}
            attachments = {ident: [{
                "url": "https://github.com/o/r/pull/72",
                "createdAt": t["linked"],
                "metadata": {"status": "merged", "mergedAt": t["merged"]},
            }]}
            ls = Round7Linear(attachments, t["parked"],
                              comments_error="transient restore-marker comments read failure")
            mod = _live(td, "cbe_review_history_unreadable", loop, ls, _board([ident]))
            rc, out = _run_main(mod)
            summary = _summary(out)
            assert rc != 0, out
            assert summary["unreadable"] == 1, out
            assert summary["still_blocked"] == 1, out
            assert summary["merged_pr"] == 0, out
            assert loop.removals.get(ident, 0) == 0, out
            assert BLOCK in loop.issues[ident]["labels"], out
        finally:
            loop.srv.shutdown()


def test_failed_restore_marker_keeps_the_next_sweep_on_the_merged_route():
    t = _times()
    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        load(td)
        loop = LoopLinear()
        try:
            ident = "ASK-R7M"
            url = "https://github.com/o/r/pull/73"
            restored_at = datetime.now(timezone.utc).isoformat()
            loop.issues[ident] = {"labels": {"owner:sana", BLOCK}, "state": "started"}
            loop.fail_done_move = True
            attachments = {ident: [{
                "url": url,
                "createdAt": t["linked"],
                "metadata": {"status": "merged", "mergedAt": t["merged"]},
            }]}
            first_ls = Round7Linear(
                attachments, t["parked"], labels={ident: {BLOCK}},
                label_event=restored_at)
            mod = _live(td, "cbe_review_marker_recovery", loop, first_ls,
                        _board([ident]))
            real_sync = mod._sync

            def sync(verb, ident_arg, *args):
                if verb == "progress" and any(
                        "capability-park-restored" in str(arg) for arg in args):
                    return 1, "marker comment rejected"
                return real_sync(verb, ident_arg, *args)

            mod._sync = sync
            rc1, out1 = _run_main(mod)
            assert rc1 != 0, out1
            assert BLOCK in loop.issues[ident]["labels"], out1
            assert not any("capability-park-restored" in c
                           for c in loop.comments.get(ident, [])), loop.comments

            mod._sync = real_sync
            loop.fail_done_move = False
            second_ls = Round7Linear(
                attachments, restored_at, labels={ident: {BLOCK}},
                label_event=restored_at)
            mod._load_linear_sync = lambda: second_ls
            assert mod.parked_at(second_ls, ident, "l-b") == t["parked"]

            rc2, out2 = _run_main(mod)
            assert rc2 == 0, out2
            assert loop.issues[ident]["state"] == "completed", out2
            assert BLOCK not in loop.issues[ident]["labels"], out2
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