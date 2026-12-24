#!/usr/bin/env python3
"""PR #1668 review round 2, against the fixes for round 1.

Round 1's fixes (test_capability_review_1668.py) narrowed merged-PR evidence to
attachments linked AND merged after the park, moved a failed restore out of the
clear counts, made Done evidence idempotent, and stopped an attachments read
failure from falling through to a passing probe. The second review found three
ways those fixes still lied:

1. a PR linked before the park but merged during it was ignored, so a passing
   probe unblocked merged work and made it dispatchable again;
2. a Done subprocess timeout escaped after unblock, skipping label restoration
   and the JSON summary;
3. an attachments read failure left the ticket parked but exited 0, so the
   unattended supervisor saw a healthy run.

RED ON THE ROUND-1 FIX HEAD: all three fail there.
"""
from __future__ import annotations

import contextlib
import io
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from test_capability_review_1668 import (  # noqa: E402
    SweepLinear, _board, _live, _summary, _times, load,
)
from test_capability_route import BLOCK, LoopLinear  # noqa: E402


def test_pr_linked_before_park_but_merged_during_it_moves_to_done():
    """The worker opened the PR before a capability refusal and it merged
    while parked. The merge is the evidence, so link age must not send the
    merged work back through a passing probe."""
    t = _times()
    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        load(td)
        loop = LoopLinear()
        try:
            ident = "ASK-LP"
            probe_target = td / "capability-arrived"
            probe_target.write_text("x")
            loop.issues[ident] = {"labels": {"owner:sana", BLOCK}, "state": "started"}
            comments = {ident: [{
                "createdAt": t["parked"],
                "body": f"parked\n<!-- capability-probe: path:{probe_target} -->",
            }]}
            attachments = {ident: [{
                "url": "https://github.com/o/r/pull/10",
                "createdAt": t["old_linked"],
                "metadata": {"status": "merged", "mergedAt": t["merged"]},
            }]}
            mod = _live(td, "cbe_review_linked_before_park", loop,
                        SweepLinear(attachments, t["parked"], comments=comments),
                        _board([ident]))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = mod.main(["--repo-project", "kipi-system", "--apply"])
            out = buf.getvalue()
            assert rc == 0, out
            assert loop.removals.get(ident) == 1, out
            assert loop.issues[ident]["state"] == "completed", out
            assert BLOCK not in loop.issues[ident]["labels"], out
            assert any("The linked PR merged" in c
                       for c in loop.comments.get(ident, [])), out
        finally:
            loop.srv.shutdown()


def test_done_timeout_restores_the_block_and_emits_summary():
    """A Done subprocess timeout is a failed route, not an exception that
    escapes after unblock with no label restore and no summary."""
    t = _times()
    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        load(td)
        loop = LoopLinear()
        try:
            ident = "ASK-T"
            loop.issues[ident] = {"labels": {"owner:sana", BLOCK}, "state": "started"}
            attachments = {ident: [{
                "url": "https://github.com/o/r/pull/11",
                "createdAt": t["linked"],
                "metadata": {"status": "merged", "mergedAt": t["merged"]},
            }]}
            mod = _live(td, "cbe_review_timeout", loop,
                        SweepLinear(attachments, t["parked"]), _board([ident]))
            real_sync = mod._sync

            def sync(verb, ident, *args):
                if verb == "done":
                    raise subprocess.TimeoutExpired(
                        cmd=["linear-sync.py", "done"], timeout=120)
                return real_sync(verb, ident, *args)

            mod._sync = sync
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = mod.main(["--repo-project", "kipi-system", "--apply"])
            out = buf.getvalue()
            summary = _summary(out)
            assert rc != 0, out
            assert summary["cleared"] == 0, out
            assert summary["unblock_failed"] == 1, out
            assert summary["still_blocked"] == 1, out
            assert BLOCK in loop.issues[ident]["labels"], out
            assert loop.issues[ident]["state"] == "started", out
            assert "timed out" in out, out
        finally:
            loop.srv.shutdown()


def test_attachment_read_failure_fails_the_run_not_exit_zero():
    """A transient attachments read failure skips every check for the ticket.
    It is a skipped check, not a healthy run: the supervisor must see it."""
    t = _times()
    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        load(td)
        loop = LoopLinear()
        try:
            ident = "ASK-U2"
            probe_target = td / "capability-arrived"
            probe_target.write_text("x")
            loop.issues[ident] = {"labels": {"owner:sana", BLOCK}, "state": "started"}
            comments = {ident: [{
                "createdAt": t["parked"],
                "body": f"parked\n<!-- capability-probe: path:{probe_target} -->",
            }]}
            mod = _live(td, "cbe_review_unreadable_exit", loop,
                        SweepLinear({}, t["parked"], comments=comments,
                                    attachments_error="fixture transport failure"),
                        _board([ident]))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = mod.main(["--repo-project", "kipi-system", "--apply"])
            out = buf.getvalue()
            summary = _summary(out)
            assert rc != 0, out
            assert summary.get("unreadable") == 1, out
            assert summary["still_blocked"] == 1, out
            assert summary["cleared"] == 0, out
            assert loop.removals.get(ident, 0) == 0, out
            assert BLOCK in loop.issues[ident]["labels"], out
            assert loop.issues[ident]["state"] == "started", out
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