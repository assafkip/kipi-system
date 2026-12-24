#!/usr/bin/env python3
"""ASK-7912 review rework: the PR #1666 findings, one file, red before green."""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
SCRIPTS = ROOT / "q-system/.q-system/scripts"
CAP_LADDER = Path(os.environ.get("ASK7912_CAP_LADDER", SCRIPTS / "cap-ladder.py"))
STALL_CHECK = Path(os.environ.get("ASK7912_STALL_CHECK", SCRIPTS / "stall-check.py"))
PR_OWNER = Path(os.environ.get("ASK7912_PR_OWNER", SCRIPTS / "pr-owner.py"))
SLUG = "assafkip/kipi-system"
HEAD = "443eb9d8b4e3"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _cap(tmp: str):
    state = Path(tmp) / "state.json"
    reviews = Path(tmp) / "reviews"
    reviews.mkdir(exist_ok=True)
    os.environ["CAP_LADDER_STATE"] = str(state)
    os.environ["CAP_LADDER_REVIEWS"] = str(reviews)
    return _load("ask7912_cap", CAP_LADDER), state


def _cap_row(sigs: list[str]) -> dict:
    return {"rung": 1, "handled": list(sigs), "last_at": "2026-12-24T04:00:00+00:00",
            "handled_head": HEAD,
            "history": [{"rung": 1, "head": HEAD, "round_head": HEAD,
                         "round_pr": 1479, "sigs": list(sigs)}]}


def _pr(head: str = HEAD) -> dict:
    return {"number": 1479, "headRefName": "sana/ask-7789-one-decision",
            "headRefOid": head, "title": "deadlock (ASK-7789)"}


def _pr_owner(tmp: str):
    os.environ["KIPI_PR_OWNER_STATE"] = str(Path(tmp) / "pr-owner-state.json")
    os.environ["KIPI_STATE_DIR"] = str(Path(tmp) / "worker-state")
    (Path(tmp) / "worker-state").mkdir(exist_ok=True)
    return _load("ask7912_pr_owner", PR_OWNER)


def test_suffix_lane_with_escalation_stays_with_the_ladder() -> None:
    with tempfile.TemporaryDirectory() as td:
        m, state = _cap(td)
        marker = f"review_escalated_rework_pr1479_{HEAD}"
        ledger = {"ASK-7789": {marker: "2026-12-24T03:00:00+00:00"}}
        (Path(td) / "linear-worker-attempts.json").write_text(json.dumps(ledger))
        pr = _pr()
        sigs = m.cap_sigs(ledger["ASK-7789"], SLUG, 1479, Path(td) / "reviews", head=HEAD)
        assert any(s.startswith("escalated:") for s in sigs), sigs
        row = _cap_row(sigs)
        state.write_text(json.dumps({"ASK-7789": row}))
        verb, why = m.handled_next(row, sigs, pr, SLUG, "ASK-7789")
        assert verb == "hold", (verb, why)
        assert "lane that opened it" in why and "pr-owner.py" not in why, why
        owner = m.ladder_owns(SLUG, 1479, pr["headRefName"], td, head=HEAD)
        assert owner.startswith("cap-ladder owns it"), owner


def test_suffix_lane_handoff_is_not_a_close_requeue() -> None:
    with tempfile.TemporaryDirectory() as td:
        m, state = _cap(td)
        marker = f"review_escalated_rework_pr1479_{HEAD}"
        ledger = {"ASK-7789": {marker: "2026-12-24T03:00:00+00:00"}}
        (Path(td) / "linear-worker-attempts.json").write_text(json.dumps(ledger))
        pr = _pr()
        sigs = m.cap_sigs(ledger["ASK-7789"], SLUG, 1479, Path(td) / "reviews", head=HEAD)
        state.write_text(json.dumps({"ASK-7789": _cap_row(sigs)}))
        owner = m.ladder_owns(SLUG, 1479, pr["headRefName"], td, head=HEAD)
        po = _pr_owner(td)
        now = 1767225600
        ticket = {"id": "ASK-7789", "state_type": "backlog", "state_name": "Backlog",
                  "started": None, "claim": "", "lane_hours": 24}
        full = {"slug": SLUG, "number": 1479, "branch": pr["headRefName"], "head": HEAD,
                "base": "main", "title": pr["title"], "created": now - 3 * 86400,
                "pushed": now - 13 * 3600, "draft": False, "mergeable": "MERGEABLE",
                "merge_state": "BLOCKED", "ci": "green", "ci_names": [],
                "provenance": "same-repo",
                "reviewer": ("cap", "review cap reached (3); needs a human decision"),
                "ladder": owner, "armed": False, "touches_ledger": False, "lessons": None}
        decision = po.decide(full, now, {}, lambda ident: ticket if ident == ticket["id"] else None,
                             1, set())
        assert owner.startswith("cap-ladder owns it"), owner
        assert decision["action"] == "ladder", decision


def test_fresh_attempts_beside_old_escalation_stay_with_the_ladder() -> None:
    with tempfile.TemporaryDirectory() as td:
        m, state = _cap(td)
        marker = f"review_escalated_rework_pr1479_{HEAD}"
        ledger = {"ASK-7789": {"count": 3, "last": "2026-12-24T04:00:00+00:00",
                               marker: "2026-12-24T03:00:00+00:00"}}
        (Path(td) / "linear-worker-attempts.json").write_text(json.dumps(ledger))
        pr = _pr()
        sigs = m.cap_sigs(ledger["ASK-7789"], SLUG, 1479, Path(td) / "reviews", head=HEAD)
        assert any(s.startswith("attempts:") for s in sigs), sigs
        assert any(s.startswith("escalated:") for s in sigs), sigs
        escalated = [s for s in sigs if s.startswith("escalated:")]
        # The old rung answered only the escalation. A new attempts cap is work
        # the ladder must climb, not handled memory to hand to pr-owner.
        row = _cap_row(escalated)
        state.write_text(json.dumps({"ASK-7789": row}))
        verb, _ = m.handled_next(row, sigs, pr, SLUG, "ASK-7789")
        assert verb == "act", verb
        owner = m.ladder_owns(SLUG, 1479, pr["headRefName"], td, head=HEAD)
        assert owner.startswith("cap-ladder owns it"), owner
        # The same cap set already answered at this head is a reclear, also the
        # ladder's, never a handoff while the ledger still holds the cap.
        row = _cap_row(sigs)
        state.write_text(json.dumps({"ASK-7789": row}))
        verb, _ = m.handled_next(row, sigs, pr, SLUG, "ASK-7789")
        assert verb == "reclear", verb
        owner = m.ladder_owns(SLUG, 1479, pr["headRefName"], td, head=HEAD)
        assert owner.startswith("cap-ladder owns it"), owner


def test_unread_pr_head_keeps_handled_memory() -> None:
    with tempfile.TemporaryDirectory() as td:
        m, _ = _cap(td)
        sigs = [f"reviewcap:{SLUG}#1399"]
        row = {"rung": 3, "handled": list(sigs), "last_at": "2026-12-22T04:55:18+00:00",
               "handled_head": "7b26ee6f46720a653e2d6a58461368ac2c9f604f",
               "history": [{"rung": 3, "sigs": list(sigs), "head": "7b26ee6f46720a653e2d6a58461368ac2c9f604f"}]}
        pr = {"number": 1399, "headRefName": "sana/ask-7787-dead-seat",
              "headRefOid": "", "title": "dead seat (ASK-7787)"}
        assert m.head_moved(row, pr, SLUG) is False
        verb, _ = m.handled_next(row, sigs, pr, SLUG, "ASK-7787")
        assert verb == "hold", verb


def _issue(probe: str | None, second_park: bool = False) -> dict:
    comments = []
    if probe is not None:
        comments.append({"createdAt": "2026-12-01T00:00:00Z",
                         "body": "Blocked on a missing capability, not on scope.\n\n"
                                f"<!-- capability-probe: {probe} -->"})
    if second_park:
        comments.append({"createdAt": "2026-12-02T00:00:00Z",
                         "body": "Blocked on a missing capability, not on scope."})
    return {"identifier": "ASK-902", "createdAt": "2026-12-01T00:00:00Z",
            "startedAt": "2026-12-01T00:00:00Z",
            "state": {"type": "started"}, "labels": {"nodes": [
                {"id": "label-owner", "name": "owner:sana"},
                {"id": "label-capability", "name": "blocked:capability"}]},
            "history": {"nodes": [{
                "createdAt": "2026-12-02T00:00:00Z" if second_park
                             else "2026-12-01T00:00:00Z",
                "addedLabelIds": ["label-capability"]}]},
            "comments": {"nodes": comments}}


def _stall(sc, issue: dict) -> list:
    repos = {"o/r": ([{"createdAt": "2026-12-01T00:00:00Z",
                       "mergedAt": f"2026-12-01T{h:02d}:00:00Z"} for h in (1, 1, 2)], [])}
    table = {"blocked:capability": {"consumer": {
        "path": "q-system/.q-system/scripts/capability_block_expiry.py",
        "job": "com.kipi.capability-expiry"}}}
    # cmd_run's production transform: it strips comments before decide().
    return sc.decide(repos, [sc.slim_issue(issue)], {}, sc._ts("2026-12-11T12:00:00Z"), table)[0]


def test_failing_probe_is_a_wait_not_a_stall() -> None:
    sc = _load("ask7912_stall", STALL_CHECK)
    assert "comments(first: 100)" in sc.ISSUES_QUERY
    raw = _issue("bin:definitely-not-installed-ask7912")
    slim = sc.slim_issue(raw)
    assert "comments" not in slim and "description" in slim
    # Only the allowlisted kind is kept: a path/write value can name a client.
    assert slim["capability_probe"] == "bin"
    assert _stall(sc, raw) == []
    assert _stall(sc, slim) == []


def test_dump_raw_keeps_only_the_probe_kind() -> None:
    sc = _load("ask7912_stall", STALL_CHECK)
    private = "/Users/founder/CLIENT-NAME-PRIVATE/project"
    with tempfile.TemporaryDirectory() as td:
        fx = Path(td) / "fixture"
        fx.mkdir()
        (fx / "o__r.merged.json").write_text(json.dumps([
            {"createdAt": "2026-12-01T00:00:00Z",
             "mergedAt": f"2026-12-01T{h:02d}:00:00Z"} for h in (1, 1, 2)]))
        (fx / "o__r.open.json").write_text("[]")
        (fx / "linear.issues.json").write_text(json.dumps([
            _issue(f"path:{private}")]))
        out = Path(td) / "captured"
        os.environ["KIPI_STALL_CHECK_STATE"] = str(Path(td) / "state")
        os.environ["KIPI_STALL_CHECK_NOW"] = "2026-12-11T12:00:00Z"
        sc.main(["run", "--repo", "o/r", "--fixture", str(fx),
                 "--dump-raw", str(out)])
        captured = (out / "linear.issues.json").read_text()
        assert private not in captured, captured
        slim = json.loads(captured)[0]
        assert slim["capability_probe"] == "path", slim
        assert "comments" not in slim
        # An already-slim fixture from before the redaction is redacted on rewrite.
        legacy = _issue(None)
        legacy["capability_probe"] = f"write:{private}"
        assert sc.slim_issue(legacy)["capability_probe"] == "write"


class _PagedSync:
    """One issue whose comment connection serves 100 per page, cursor-driven."""

    def __init__(self, issue: dict, comments: list):
        self.issue = issue
        self.comments = comments
        self.calls = []

    def graphql(self, query: str, variables: dict) -> dict:
        self.calls.append((query, dict(variables)))
        if "issues(first: 100" in query:
            node = dict(self.issue)
            node["comments"] = {
                "nodes": self.comments[:100],
                "pageInfo": {"hasNextPage": len(self.comments) > 100,
                             "endCursor": "100" if len(self.comments) > 100 else None}}
            return {"issues": {"nodes": [node], "pageInfo": {
                "hasNextPage": False, "endCursor": None}}}
        if "issue(id: $id)" in query and "comments(first: 100, after: $a)" in query:
            start = int(variables.get("a") or 0)
            more = start + 100 < len(self.comments)
            return {"issue": {"comments": {
                "nodes": self.comments[start:start + 100],
                "pageInfo": {"hasNextPage": more,
                             "endCursor": str(start + 100) if more else None}}}}
        raise AssertionError(query)


def test_current_park_after_the_first_comment_page_is_read() -> None:
    sc = _load("ask7912_stall", STALL_CHECK)
    issue = _issue(None)
    issue["id"] = "uuid-ask-902"
    comments = [{"createdAt": f"2026-12-01T00:{i:02d}:00Z", "body": "discussion"}
                for i in range(100)]
    comments.append({"createdAt": "2026-12-02T00:00:00Z",
                     "body": "Blocked on a missing capability, not on scope.\n\n"
                             "<!-- capability-probe: bin:definitely-not-installed-ask7912 -->"})
    fake = _PagedSync(issue, comments)
    sc._load_sync = lambda: fake
    got = sc.read_issues(None)
    assert len(got[0]["comments"]["nodes"]) == 101
    assert sc.slim_issue(got[0])["capability_probe"] == "bin"
    assert _stall(sc, got[0]) == []
    assert any("comments(first: 100, after: $a)" in q and v.get("a") == "100"
               for q, v in fake.calls), fake.calls


def test_an_unprobeable_block_still_stalls() -> None:
    sc = _load("ask7912_stall", STALL_CHECK)
    assert len(_stall(sc, _issue("none"))) == 1
    assert len(_stall(sc, _issue("quantum:maybe"))) == 1
    assert len(_stall(sc, _issue("bin:old", second_park=True))) == 1


def test_lost_repark_comment_does_not_reuse_an_old_parks_probe() -> None:
    sc = _load("ask7912_stall", STALL_CHECK)
    raw = _issue("bin:definitely-not-installed-ask7912")
    # The current park began after the only marker, whose best-effort re-park
    # comment failed to post. The producer sees no current-park probe.
    raw["history"]["nodes"] = [{"createdAt": "2026-12-10T00:00:00Z",
                                "addedLabelIds": ["label-capability"]}]
    assert sc.current_park_probe(raw) == ""
    assert not sc.probe_waiting(raw)
    assert sc.slim_issue(raw)["capability_probe"] == ""
    assert len(_stall(sc, raw)) == 1


def test_a_recent_park_is_not_stalled_on_an_old_ticket() -> None:
    sc = _load("ask7912_stall", STALL_CHECK)
    raw = _issue(None)
    raw["history"]["nodes"] = [{"createdAt": "2026-12-11T11:55:00Z",
                                "addedLabelIds": ["label-capability"]}]
    # Five minutes into a 12h floor. The ticket is ten days old, but its
    # capability consumer has not had one run yet. No probe is recorded, so
    # the wait path cannot be what quiets this.
    assert not sc.probe_waiting(raw)
    assert _stall(sc, raw) == []
    slim = sc.slim_issue(raw)
    assert slim["capability_parked_at"] == "2026-12-11T11:55:00Z", slim
    assert _stall(sc, slim) == []
    # A --dump-raw fixture is read back through slim_issue again. It has no
    # history left, so the park clock must survive the second slim.
    assert sc.slim_issue(slim)["capability_parked_at"] == "2026-12-11T11:55:00Z"
    assert _stall(sc, sc.slim_issue(slim)) == []


def test_the_floor_reports_the_parks_age_not_the_tickets() -> None:
    sc = _load("ask7912_stall", STALL_CHECK)
    raw = _issue(None)
    raw["history"]["nodes"] = [{"createdAt": "2026-12-10T23:00:00Z",
                                "addedLabelIds": ["label-capability"]}]
    stalled = _stall(sc, sc.slim_issue(raw))
    assert len(stalled) == 1, stalled
    assert stalled[0]["age_h"] == 13.0, stalled


def test_rework_suite_is_declared_to_capability_gate() -> None:
    frag = (ROOT / "q-system/.q-system/capability/expected_tests"
            / "q-system__.q-system__scripts__test__test_ask7912_rework.py.json")
    assert json.loads(frag.read_text()) == {
        "path": "q-system/.q-system/scripts/test/test_ask7912_rework.py",
        "runner": "python3"}


def test_runtime_text_no_longer_promises_removed_clocks() -> None:
    worker = (SCRIPTS / "linear-worker.sh").read_text()
    plist = (SCRIPTS / "com.kipi.capability-expiry.plist").read_text()
    redrive = (SCRIPTS / "ci-redrive.py").read_text()
    for stale in ("takes a route at day 14", "at day 14 routes", "every night at 04:20",
                  "the nightly 04:20 re-test"):
        assert stale not in worker, stale
    assert "at day 14" not in plist
    assert "20h" not in redrive
    assert "next capability-expiry run" in worker
    assert "on the next run" in plist


def main() -> int:
    tests = [(name, fn) for name, fn in sorted(globals().items())
             if name.startswith("test_") and callable(fn)]
    failed = []
    for name, fn in tests:
        try:
            fn()
        except Exception as exc:
            failed.append(name)
            print(f"FAIL {name}: {type(exc).__name__}: {exc}")
        else:
            print(f"PASS {name}")
    print(f"{len(tests) - len(failed)} passed, {len(failed)} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())