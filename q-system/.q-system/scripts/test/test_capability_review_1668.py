#!/usr/bin/env python3
"""PR #1668 review findings on the merged-PR capability-expiry route.

Each test is the reviewer's failure shape, driven through main() or the real
linear-sync.py against the loopback Linear in test_capability_route.py:

1. a merged attachment older than the CURRENT park is history, not evidence
   for this park: it must not re-close work linear-not-done-reopen.py reopened;
2. a failed Done move whose compensating label restore also fails is a failed
   recovery, never a clear, and the sweep must exit nonzero;
3. a Done state-update rejection leaves the evidence comment behind, so the
   restored-block retry must not post a second copy;
4. an attachments read failure must not fall through to a passing probe and
   unblock a possibly merged ticket without Done;
5. the Done receipt for a merged PR must name the PR, not claim there is none.

Round 2's three findings are pinned in test_capability_review_1668_round2.py.

RED ON THE PR #1668 HEAD: all five fail there.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from test_capability_route import BLOCK, LoopLinear, _load_live, load  # noqa: E402


class SweepLinear:
    """The reads main() makes, with a controllable attachment list."""

    class LinearAPIError(Exception):
        pass

    EXIT_NOOP = 4

    def __init__(self, attachments, parked_at, comments=None, attachments_error=None):
        self.attachments = attachments
        self.parked_at = parked_at
        self.comments = comments or {}
        self.attachments_error = attachments_error

    def graphql(self, query, variables):
        if "attachments" in query:
            if self.attachments_error is not None:
                raise self.LinearAPIError(self.attachments_error)
            return {"issue": {"attachments": {
                "nodes": self.attachments.get(variables["id"], [])}}}
        if "history(" in query:
            return {"issue": {"history": {"nodes": [
                {"createdAt": self.parked_at, "addedLabelIds": ["l-b"]}]}}}
        if "comments(" in query:
            return {"issue": {"comments": {
                "nodes": self.comments.get(variables["id"], []),
                "pageInfo": {"hasNextPage": False, "endCursor": None}}}}
        if "state" in query and "issue(" in query:
            return {"issue": {"state": {"type": "started"}}}
        if "teams(" in query:
            return {"teams": {"nodes": [{"id": "t"}]}}
        return {}


def _times():
    now = datetime.now(timezone.utc)
    return {
        "parked": (now - timedelta(days=4)).isoformat(),
        "linked": (now - timedelta(days=3)).isoformat(),
        "merged": (now - timedelta(days=2)).isoformat(),
        "old_linked": (now - timedelta(days=10)).isoformat(),
        "old_merged": (now - timedelta(days=9)).isoformat(),
    }


def _board(idents, states=None):
    states = states or {}
    return [{"id": ident, "identifier": ident, "title": "t",
             "state": {"name": states.get(ident, "In Progress"),
                       "type": states.get(ident, "started")},
             "project": {"name": "kipi-system"},
             "labels": {"nodes": [{"id": "l-b", "name": BLOCK}]}}
            for ident in idents]


def _live(td, name, loop, ls, board):
    os.environ.update(KIPI_LINEAR_API_URL=loop.url,
                      KIPI_LINEAR_API_KEY="fixture-key-not-a-secret",
                      KIPI_LOCK_DIR=str(td / "locks"))
    mod = _load_live(td, name)
    mod._load_linear_sync = lambda: ls
    mod.blocked_issues = lambda _ls, _team, _proj: board
    return mod


def _summary(out):
    line = next(l for l in out.splitlines() if l.startswith("capability-expiry: {"))
    return json.loads(line.split(": ", 1)[1])


def test_historical_merged_attachment_does_not_close_current_park():
    """The reopen job's case: the PR was linked 12-01 and merged 12-02, the
    CURRENT park was added 12-20. A PR merged before the park is history even
    when its attachment was linked after the park. Neither may close it."""
    t = _times()
    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        load(td)
        loop = LoopLinear()
        try:
            idents = ("ASK-H", "ASK-HL")
            for ident in idents:
                loop.issues[ident] = {"labels": {"owner:sana", BLOCK}, "state": "started"}
            attachments = {
                "ASK-H": [{
                    "url": "https://github.com/o/r/pull/1",
                    "createdAt": t["old_linked"],
                    "metadata": {"status": "merged", "mergedAt": t["old_merged"]},
                }],
                "ASK-HL": [{
                    "url": "https://github.com/o/r/pull/2",
                    "createdAt": t["linked"],
                    "metadata": {"status": "merged", "mergedAt": t["old_merged"]},
                }],
            }
            mod = _live(td, "cbe_review_historical", loop,
                        SweepLinear(attachments, t["parked"]), _board(idents))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = mod.main(["--repo-project", "kipi-system", "--apply"])
            out = buf.getvalue()
            assert rc == 0, out
            for ident in idents:
                assert loop.removals.get(ident, 0) == 0, out
                assert loop.issues[ident]["state"] == "started", out
                assert BLOCK in loop.issues[ident]["labels"], out
                assert not loop.comments.get(ident), out
        finally:
            loop.srv.shutdown()


def test_restore_failure_is_reported_and_not_cleared():
    """Done rejected AND the compensating label restore rejected: exit
    nonzero, nothing counted cleared, and the unrecoverable state named."""
    t = _times()
    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        load(td)
        loop = LoopLinear()
        try:
            ident = "ASK-R"
            loop.issues[ident] = {"labels": {"owner:sana", BLOCK}, "state": "started"}
            loop.fail_done_move = True
            loop.fail_label_restore = True
            attachments = {ident: [{
                "url": "https://github.com/o/r/pull/7",
                "createdAt": t["linked"],
                "metadata": {"status": "merged", "mergedAt": t["merged"]},
            }]}
            mod = _live(td, "cbe_review_restore", loop,
                        SweepLinear(attachments, t["parked"]), _board([ident]))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = mod.main(["--repo-project", "kipi-system", "--apply"])
            out = buf.getvalue()
            summary = _summary(out)
            assert rc != 0, out
            assert summary["cleared"] == 0, out
            assert summary.get("restore_failed") == 1, out
            assert "could NOT be restored" in out, out
        finally:
            loop.srv.shutdown()


def test_done_evidence_is_not_posted_twice_across_retries():
    """Real linear-sync cmd_done. The first Done move is rejected after its
    evidence comment lands; the retry must not append an identical comment.
    Also pins that the receipt names the merged PR, not 'no PR'."""
    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        load(td)
        loop = LoopLinear()
        try:
            os.environ.update(KIPI_LINEAR_API_URL=loop.url,
                              KIPI_LINEAR_API_KEY="fixture-key-not-a-secret",
                              KIPI_LOCK_DIR=str(td / "locks"))
            mod = _load_live(td, "cbe_review_retry")
            ident = "ASK-D"
            url = "https://github.com/o/r/pull/8"
            loop.issues[ident] = {"labels": {"owner:sana", BLOCK}, "state": "started"}
            loop.fail_done_move = True
            line1, outcome1 = mod.route_merged(ident, url, True)
            assert outcome1 == "failed", (line1, outcome1)
            assert len([c for c in loop.comments.get(ident, [])
                        if "linked PR merged:" in c]) == 1, loop.comments

            loop.fail_done_move = False
            line2, outcome2 = mod.route_merged(ident, url, True)
            assert outcome2 == "cleared", (line2, outcome2)
            evidence = [c for c in loop.comments.get(ident, [])
                        if "linked PR merged:" in c]
            assert len(evidence) == 1, loop.comments
            assert any("The linked PR merged" in c for c in loop.comments[ident]), loop.comments
            assert not any("so there is no PR" in c for c in loop.comments[ident]), loop.comments
            assert loop.issues[ident]["state"] == "completed", loop.issues
        finally:
            loop.srv.shutdown()


def test_unreadable_attachments_leave_the_block_parked():
    """A transient attachment read failure must not fall through to a passing
    path probe and unblock without Done."""
    t = _times()
    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        load(td)
        loop = LoopLinear()
        try:
            ident = "ASK-U"
            probe_target = td / "capability-arrived"
            probe_target.write_text("x")
            loop.issues[ident] = {"labels": {"owner:sana", BLOCK}, "state": "started"}
            comments = {ident: [{
                "createdAt": t["parked"],
                "body": f"parked\n<!-- capability-probe: path:{probe_target} -->",
            }]}
            mod = _live(td, "cbe_review_unreadable", loop,
                        SweepLinear({}, t["parked"], comments=comments,
                                    attachments_error="one transient attachment read failure"),
                        _board([ident]))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = mod.main(["--repo-project", "kipi-system", "--apply"])
            out = buf.getvalue()
            summary = _summary(out)
            assert rc != 0, out
            assert summary.get("unreadable") == 1, out
            assert summary["still_blocked"] == 1, out
            assert loop.removals.get(ident, 0) == 0, out
            assert loop.issues[ident]["state"] == "started", out
            assert BLOCK in loop.issues[ident]["labels"], out
            assert not loop.comments.get(ident), out
        finally:
            loop.srv.shutdown()


def main() -> int:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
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