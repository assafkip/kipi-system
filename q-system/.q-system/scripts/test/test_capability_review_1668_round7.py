#!/usr/bin/env python3
"""PR #1668 round 7: the three failures that survived the round-5 fixes.

1. an unblock that commits before its client times out must be read back, then
   continue to Done instead of skipping it and reporting the ticket parked;
2. a transient park-history comments read failure skips every check and must
   fail the run, not exit 0;
3. a rejected restore-marker comment must not erase the original park boundary
   when the next sweep runs.

RED ON THE ROUND-5 FIX HEAD: all three fail there.

Round 8 added the two cases the round-7 fixes themselves opened, in this file
rather than a sixth one (the cap RCA's STOP: no new per-round file):

4. the read-back that rescues a timed-out unblock cannot tell this run's removal
   from a CONCURRENT sweep's, so a racer that removes the label and then restores
   it must not leave this run reporting `cleared`;
5. a restore record written with no label event (the marker comment failed AND
   the label-event read failed) must still date the park on the next sweep.

RED ON THE ROUND-7 FIX HEAD f181acc5f: cases 4 and 5 fail there.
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
from test_capability_route import (  # noqa: E402
    BLOCK, NOW, OLD, FakeLinear, LoopLinear, park_comment,
)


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


def test_a_concurrent_restore_after_the_read_back_is_not_reported_cleared():
    """Round 8 finding 1: the read-back proves the label is OFF, never whose
    removal did it. The racer removed it, its own route post failed, and it put
    the block back -- on a ticket this run had already moved to Done. Reporting
    `cleared` there is the one state nothing downstream reconsiders.
    """
    t = _times()
    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        load(td)
        loop = LoopLinear()
        try:
            ident = "ASK-R8R"
            loop.issues[ident] = {"labels": {"owner:sana", BLOCK}, "state": "started"}
            attachments = {ident: [{
                "url": "https://github.com/o/r/pull/74",
                "createdAt": t["linked"],
                "metadata": {"status": "merged", "mergedAt": t["merged"]},
            }]}
            # The read-back sees the label gone: this client's unblock timed out
            # and a concurrent sweep is the one that actually removed it.
            ls = Round7Linear(attachments, t["parked"], labels={ident: set()})
            mod = _live(td, "cbe_review_racer_restore", loop, ls, _board([ident]))
            real_sync = mod._sync

            def sync(verb, ident_arg, *args):
                rc, detail = real_sync(verb, ident_arg, *args)
                if verb == "unblock":
                    raise subprocess.TimeoutExpired(
                        cmd=["linear-sync.py", "unblock"], timeout=120)
                if verb == "progress":
                    # The racer's Done post failed, so it restores the block it
                    # removed -- after this run already wrote Done and the note.
                    ls.labels[ident] = {BLOCK}
                    loop.issues[ident]["labels"].add(BLOCK)
                return rc, detail

            mod._sync = sync
            rc, out = _run_main(mod)
            summary = _summary(out)
            assert summary["cleared"] == 0, out
            assert summary["unblock_failed"] == 1, out
            assert summary["still_blocked"] == 1, out
            assert rc != 0, out
            assert BLOCK in loop.issues[ident]["labels"], out
        finally:
            loop.srv.shutdown()


def test_a_unkeyed_restore_record_still_dates_the_park_next_sweep():
    """Round 8 finding 2: both records of the boundary can fail at once. The
    marker comment is rejected AND the label-event read fails, so the local
    record carries no `label_event` and is dated only by its own write time --
    which is necessarily LATER than the restore's server event. Rejecting it on
    that is rejecting every unkeyed record there will ever be.
    """
    t = _times()
    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        load(td)
        loop = LoopLinear()
        try:
            ident = "ASK-R8K"
            url = "https://github.com/o/r/pull/75"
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
            mod = _live(td, "cbe_review_unkeyed_record", loop, first_ls,
                        _board([ident]))
            real_sync = mod._sync

            def sync(verb, ident_arg, *args):
                if verb == "progress" and any(
                        "capability-park-restored" in str(a) for a in args):
                    return 1, "restore marker comment rejected"
                return real_sync(verb, ident_arg, *args)

            mod._sync = sync
            # The label-event read fails too, so the record is written unkeyed.
            mod._block_label_event = lambda *_a, **_k: None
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


class ProbeReadLinear(Round7Linear):
    """Comments readable for the park-boundary read, unreadable at the probe read.

    `comments_error` on Round7Linear fails EVERY comments query, which breaks
    parked_at first and never reaches the probe. Round 9's minor is the probe
    read specifically, so only reads after the first one fail here.
    """

    def __init__(self, *args, **kwargs):
        self.comments_reads = 0
        super().__init__(*args, **kwargs)

    def graphql(self, query, variables):
        if "comments(" in query:
            self.comments_reads += 1
            if self.comments_reads > 1:
                raise self.LinearAPIError("transient probe comments read failure")
        return super().graphql(query, variables)


class LabelAwareLinear(FakeLinear):
    """FakeLinear plus a readable block-label list, for the round-9 read-back."""

    def __init__(self, bodies, labels=None):
        super().__init__(bodies)
        self.labels = labels or {}

    def graphql(self, query, variables):
        if "labels(first:" in query:
            return {"issue": {"labels": {"nodes": [
                {"id": "l-b" if n == BLOCK else "l-" + n, "name": n}
                for n in sorted(self.labels.get(variables["id"], set()))]}}}
        return super().graphql(query, variables)


def test_a_committed_unblock_is_read_back_outside_route_merged_too():
    """Round 9 finding 1: the round-7 read-back was wired only to route_merged.

    The claude-write route's unblock times out AFTER the removal committed. With
    no reader, unblock_then_post calls that a failed removal and returns before
    the claim, the note and the requeue -- so the ticket is un-parked (the label
    really is off), carries no note saying why, is never requeued, and the line
    claims the next run retries it. The next run cannot: blocked_issues only
    lists tickets that still carry the label.
    """
    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        mod, calls = load(td)
        ident = "ASK-R9W"
        ls = LabelAwareLinear(
            {ident: [park_comment("the Write tool refuses .claude/rules/x.md", "same")]},
            labels={ident: set()})          # the removal committed: the label is gone
        real_sync = mod._sync

        def sync(verb, ident_arg, *args):
            out = real_sync(verb, ident_arg, *args)
            if verb == "unblock":
                raise subprocess.TimeoutExpired(
                    cmd=["linear-sync.py", "unblock"], timeout=120)
            return out

        mod._sync = sync
        line = mod.route_unprobeable(ls, ident, OLD, True, NOW)
        assert "did NOT land" not in line, line
        assert "unblocked" in line, line
        assert any(c[0] == "progress" and "apply-claude-changes.sh" in c[2]
                   for c in calls), (line, calls)
        assert any(c[:2] == ["requeue", ident] for c in calls), (line, calls)


def test_a_merged_route_whose_done_always_fails_stops_rewriting_the_ticket():
    """Round 9 finding 2: a DETERMINISTIC Done failure re-ran every sweep.

    linear-sync refuses Done for a learned-lesson ticket for every caller, so
    this route can never finish. Each sweep removed the label, failed Done,
    restored the label and posted one more permanent restore-marker comment --
    a comment Linear cannot delete, once per sweep, forever.
    """
    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        mod, calls = load(td)
        ident, url = "ASK-R9L", "https://github.com/o/r/pull/91"
        since = "2026-12-01T00:00:00Z"
        real_sync = mod._sync

        def sync(verb, ident_arg, *args):
            real_sync(verb, ident_arg, *args)
            if verb == "done":
                return 1, ("a learned-lesson ticket never closes on a run's own evidence; "
                           "its one ending is a reviewed PR")
            return 0, "ok"

        mod._sync = sync

        class StillParked:
            class LinearAPIError(Exception):
                pass

            def graphql(self, query, _variables):
                if "state" in query:
                    return {"issue": {"state": {"type": "started"}}}
                if "labels(first:" in query:
                    return {"issue": {"labels": {"nodes": [{"id": "l-b", "name": BLOCK}]}}}
                return {}

        ls = StillParked()
        sweeps = []
        for _ in range(4):
            calls.clear()
            line, outcome = mod.route_merged(ident, url, True, ls=ls, since=since)
            sweeps.append((line, outcome, [c[0] for c in calls]))

        verbs = [s[2] for s in sweeps]
        markers = sum(1 for s in sweeps for v in s[2] if v == "progress")
        assert verbs[0] and verbs[1], sweeps          # the cap allows one retry
        assert verbs[2] == [] and verbs[3] == [], sweeps
        assert markers <= mod.MERGED_ROUTE_MAX_ATTEMPTS, sweeps
        assert all(s[1] != "cleared" for s in sweeps), sweeps
        assert "NOT retried" in sweeps[2][0], sweeps[2][0]
        dry_line, dry_outcome = mod.route_merged(ident, url, False, ls=ls, since=since)
        assert dry_outcome == "dry" and "WOULD clear" not in dry_line, dry_line


def test_a_probe_comments_read_failure_fails_the_run():
    """Round 9 minor: the probe read's own failure was counted in `fail`.

    `fail` is excluded from EXIT_PARTIAL by design ("still blocked" is this job
    working), so a sweep that never ran the probe exited 0 and reported a
    healthy run -- the same shape round 7 fixed for the park-history read.
    """
    t = _times()
    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        load(td)
        loop = LoopLinear()
        try:
            ident = "ASK-R9P"
            loop.issues[ident] = {"labels": {"owner:sana", BLOCK}, "state": "started"}
            ls = ProbeReadLinear({ident: []}, t["parked"], labels={ident: {BLOCK}})
            mod = _live(td, "cbe_review_probe_unreadable", loop, ls, _board([ident]))
            rc, out = _run_main(mod)
            summary = _summary(out)
            assert rc != 0, out
            assert summary["unreadable"] == 1, out
            assert summary["still_blocked"] == 1, out
            assert loop.removals.get(ident, 0) == 0, out
            assert BLOCK in loop.issues[ident]["labels"], out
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