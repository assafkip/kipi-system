#!/usr/bin/env python3
"""PR #1668 codex review (round 5): the compensating restore starts a new park.

Three findings:

1. the label restore that follows a failed Done becomes the newest park in
   Linear's history, so the next sweep sees the merge as pre-park and the
   original park's probe marker falls out of scope;
2. an unblock TimeoutExpired escapes unblock_then_post and aborts the whole
   sweep, losing the per-ticket line and the JSON summary;
3. the unknown-state message says the write timed out when the Done returned
   an ordinary rc 1 and no restore was attempted.

RED ON THE ROUND-4 FIX HEAD: all three fail there.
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


def _run_main(mod):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = mod.main(["--repo-project", "kipi-system", "--apply"])
    return rc, buf.getvalue()


def test_compensating_restore_records_the_original_park_boundary():
    """A failed Done restores the label. The restore must leave a marker that
    lets the next sweep keep the ORIGINAL park start, which is what keeps the
    merge and the park's probe marker in scope."""
    t = _times()
    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        load(td)
        loop = LoopLinear()
        try:
            ident = "ASK-RR"
            probe_target = td / "capability-arrived"
            probe_target.write_text("x")
            probe = f"path:{probe_target}"
            loop.issues[ident] = {"labels": {"owner:sana", BLOCK}, "state": "started"}
            loop.fail_done_move = True
            attachments = {ident: [{
                "url": "https://github.com/o/r/pull/21",
                "createdAt": t["linked"],
                "metadata": {"status": "merged", "mergedAt": t["merged"]},
            }]}
            comments = {ident: [{
                "createdAt": t["parked"],
                "body": f"parked\n<!-- capability-probe: {probe} -->",
            }]}
            mod = _live(td, "cbe_review_restore_marker", loop,
                        SweepLinear(attachments, t["parked"], comments=comments),
                        _board([ident]))
            rc, out = _run_main(mod)
            assert rc != 0, out
            assert BLOCK in loop.issues[ident]["labels"], out
            markers = [b for b in loop.comments.get(ident, [])
                       if "capability-park-restored:" in b]
            assert markers, loop.comments
            assert t["parked"] in markers[-1], markers[-1]

            restored_at = datetime.now(timezone.utc).isoformat()
            ls = SweepLinear(attachments, restored_at, comments={ident: comments[ident] + [
                {"createdAt": restored_at, "body": markers[-1]},
            ]})
            assert mod.parked_at(ls, ident, "l-b") == t["parked"]
            assert mod.recorded_probe(ls, ident, t["parked"]) == probe
        finally:
            loop.srv.shutdown()


def test_restored_park_still_takes_the_merged_route_on_the_next_sweep():
    """With the boundary marker, a merge between the original park and the
    restore is this park's evidence. Without it, the merge looks historical
    and the park's probe is out of scope."""
    t = _times()
    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        load(td)
        loop = LoopLinear()
        try:
            ident = "ASK-RR2"
            url = "https://github.com/o/r/pull/22"
            probe_target = td / "capability-arrived"
            probe_target.write_text("x")
            probe = f"path:{probe_target}"
            restored_at = datetime.now(timezone.utc).isoformat()
            loop.issues[ident] = {"labels": {"owner:sana", BLOCK}, "state": "started"}
            attachments = {ident: [{
                "url": url,
                "createdAt": t["linked"],
                "metadata": {"status": "merged", "mergedAt": t["merged"]},
            }]}
            comments = {ident: [
                {"createdAt": t["parked"],
                 "body": f"parked\n<!-- capability-probe: {probe} -->"},
                {"createdAt": restored_at,
                 "body": ("**Block restored after an unfinished Done move.**\n"
                          f"<!-- capability-park-restored: {t['parked']} -->")},
            ]}
            mod = _live(td, "cbe_review_restore_next_sweep", loop,
                        SweepLinear(attachments, restored_at, comments=comments),
                        _board([ident]))
            since = mod.parked_at(mod._load_linear_sync(), ident, "l-b")
            assert since == t["parked"], since
            assert mod.recorded_probe(mod._load_linear_sync(), ident, since) == probe
            rc, out = _run_main(mod)
            assert rc == 0, out
            assert loop.issues[ident]["state"] == "completed", out
            assert BLOCK not in loop.issues[ident]["labels"], out
            assert any("The linked PR merged" in c
                       for c in loop.comments.get(ident, [])), loop.comments
        finally:
            loop.srv.shutdown()


def test_unblock_timeout_is_a_failed_ticket_not_an_aborted_sweep():
    """The unblock TimeoutExpired is a failed route. The sweep must still
    print the ticket line and the JSON summary, and exit nonzero."""
    t = _times()
    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        load(td)
        loop = LoopLinear()
        try:
            ident = "ASK-UT"
            loop.issues[ident] = {"labels": {"owner:sana", BLOCK}, "state": "started"}
            attachments = {ident: [{
                "url": "https://github.com/o/r/pull/23",
                "createdAt": t["linked"],
                "metadata": {"status": "merged", "mergedAt": t["merged"]},
            }]}
            mod = _live(td, "cbe_review_unblock_timeout", loop,
                        SweepLinear(attachments, t["parked"]), _board([ident]))

            def sync(verb, ident, *args):
                if verb == "unblock":
                    raise subprocess.TimeoutExpired(
                        cmd=["linear-sync.py", "unblock"], timeout=120)
                return 0, "ok"

            mod._sync = sync
            rc, out = _run_main(mod)
            summary = _summary(out)
            assert rc != 0, out
            assert ident in out, out
            assert "unblock timed out" in out, out
            assert summary["unblock_failed"] == 1, out
            assert summary["still_blocked"] == 1, out
            assert summary["cleared"] == 0, out
        finally:
            loop.srv.shutdown()


def test_unreadable_done_state_does_not_claim_a_timeout():
    """A Done that returned rc 1 with an unreadable state is not a timeout.
    The message must say the state could not be read, not that the write timed
    out, and no restore was attempted."""
    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        mod, _calls = load(td)

        def sync(verb, ident, *args):
            if verb == "unblock":
                return 0, "removed"
            if verb == "done":
                return 1, "BLOCK: state update rejected"
            return 0, "ok"

        mod._sync = sync
        outcome, _rc, detail = mod.unblock_then_post(
            "ASK-UM", [("done", "evidence")],
            verify_post=lambda verb, prc, pdetail: False)
        assert outcome == mod.FAILED_UNRESTORED, (outcome, detail)
        assert "could not be read" in detail, detail
        assert "timed out" not in detail, detail


def test_restore_marker_newer_than_the_label_event_is_ignored():
    """A marker that claims a park start after the restore's own label event
    is not this park's history. Fail closed to the label event."""
    t = _times()
    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        mod, _calls = load(td)
        ident = "ASK-RF"
        future = datetime.now(timezone.utc).isoformat()
        comments = {ident: [{
            "createdAt": t["merged"],
            "body": ("**Block restored after an unfinished Done move.**\n"
                     f"<!-- capability-park-restored: {future} -->"),
        }]}
        ls = SweepLinear({}, t["merged"], comments=comments)
        assert mod.parked_at(ls, ident, "l-b") == t["merged"]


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