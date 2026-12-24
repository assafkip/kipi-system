"""Pins spillover-linear-check.py (ASK-1552): a captured finding cannot sit where
Sana does not see it.

Founder, 2026-09-12: "Backlog where? In linear or is it going to disappear".
Measured that day: `.prd-os/spillover.jsonl` is untracked in git in every repo
that has one and nothing carried it to Linear. These tests pin the daily check
that retries the Linear link for new rows and says so, loudly, when rows stay
unlinked.

Isolation: every ledger is a tmp file, and every Linear write goes through
KIPI_ALERT_CAPTURE (alert-to-linear's own capture hatch), so no test can file a
real ticket. The one test that needs a real `filed ASK-n` line gets it from the
PRODUCER (alert-to-linear.file_alert against a fake Linear client), never from a
string typed here.
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
CHECK = SCRIPTS / "spillover-linear-check.py"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _row(sid: str, created_at: str, status: str = "open", **extra) -> dict:
    rec = {"id": sid, "source": "ASK-1552", "severity": "medium",
           "description": f"finding {sid} needs a Linear issue",
           "status": status, "created_at": created_at, "owner": "sana"}
    rec.update(extra)
    return rec


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    r = tmp_path / "repo"
    (r / ".prd-os").mkdir(parents=True)
    (r / ".git").mkdir()
    return r


def _seed(repo: Path, rows: list) -> None:
    path = repo / ".prd-os" / "spillover.jsonl"
    with path.open("a") as fh:
        for rec in rows:
            fh.write(json.dumps(rec) + "\n")


def _ledger(repo: Path) -> dict:
    items: dict = {}
    for raw in (repo / ".prd-os" / "spillover.jsonl").read_text().splitlines():
        if raw.strip():
            rec = json.loads(raw)
            items[rec["id"]] = rec
    return items


def _check(repo: Path, capture: Path, *args: str) -> subprocess.CompletedProcess:
    env = dict(os.environ, KIPI_ALERT_CAPTURE=str(capture))
    return subprocess.run([sys.executable, str(CHECK), *args, str(repo)],
                          capture_output=True, text=True, env=env, timeout=120)


def _captured(capture: Path) -> list:
    return capture.read_text().splitlines() if capture.exists() else []


def test_check_files_new_unlinked_rows_and_skips_pre_cutoff(repo, tmp_path):
    _seed(repo, [
        _row("sp-old00001", "2026-01-01T00:00:00Z"),            # pre-existing backlog
        _row("sp-new00001", _now()),
        # A second source: two no-PR rows from ONE source bundle since ASK-6627, and
        # this test is about the cutoff, not bundling.
        _row("sp-new00002", _now(), source="ASK-1553"),
        _row("sp-done0001", _now(), status="resolved"),         # not open
    ])
    cap = tmp_path / "capture.txt"
    res = _check(repo, cap)
    assert res.returncode == 0, res.stdout + res.stderr

    lines = _captured(cap)
    assert len(lines) == 2, lines
    assert any("sp-new00001" in ln for ln in lines)
    assert any("sp-new00002" in ln for ln in lines)
    assert not any("sp-old00001" in ln for ln in lines), "pre-cutoff row was filed"

    items = _ledger(repo)
    assert items["sp-new00001"]["linear"]["state"] == "captured"
    assert items["sp-new00002"]["linear"]["state"] == "captured"
    assert "linear" not in items["sp-old00001"]
    assert items["sp-done0001"]["status"] == "resolved"
    # The pre-existing backlog is printed as its own number, not folded in.
    assert "pre-existing unlinked backlog" in res.stdout
    assert "pre_cutoff_unlinked=1" in res.stdout


def test_rerun_never_double_files(repo, tmp_path):
    _seed(repo, [_row("sp-new00003", _now())])
    cap = tmp_path / "capture.txt"
    assert _check(repo, cap).returncode == 0
    assert len(_captured(cap)) == 1
    again = _check(repo, cap)
    assert again.returncode == 0
    assert len(_captured(cap)) == 1, "second run filed the same row again"
    assert "filed_now=0" in again.stdout


def test_rows_left_unlinked_raise_exactly_one_summary_alert(repo, tmp_path):
    _seed(repo, [_row(f"sp-lim0000{i}", _now()) for i in range(3)])
    cap = tmp_path / "capture.txt"
    res = _check(repo, cap, "--limit", "1")
    assert res.returncode == 0, res.stdout + res.stderr
    lines = _captured(cap)
    rows_filed = [ln for ln in lines if ln.startswith("spillover sp-")]
    summaries = [ln for ln in lines if ln.startswith("spillover-linear-check:")]
    assert len(rows_filed) == 1
    assert len(summaries) == 1, lines
    assert "still_unlinked=2" in res.stdout

    # Dedup on the Linear side: tomorrow's summary for the SAME condition must
    # carry the same alert-to-linear fingerprint, so it counts on one ticket.
    res2 = _check(repo, cap, "--limit", "1")
    summaries = [ln for ln in _captured(cap) if ln.startswith("spillover-linear-check:")]
    assert len(summaries) == 2
    atl = _load("atl_for_fp", SCRIPTS / "alert-to-linear.py")
    assert atl.fingerprint(summaries[0]) == atl.fingerprint(summaries[1]), res2.stdout


def test_no_summary_alert_when_every_new_row_is_linked(repo, tmp_path):
    """Negative control for the summary test above: without it, a check that
    alerted on every run would pass that test too."""
    _seed(repo, [_row("sp-new00009", _now())])
    cap = tmp_path / "capture.txt"
    assert _check(repo, cap).returncode == 0
    assert not [ln for ln in _captured(cap) if ln.startswith("spillover-linear-check:")]


def test_filer_failure_keeps_rows_marks_retry_and_fails_loudly(repo, tmp_path):
    _seed(repo, [_row("sp-fail0001", _now())])
    cap = tmp_path / "capture-is-a-directory"
    cap.mkdir()  # the filer cannot append to a directory: a real exit 1
    res = _check(repo, cap)
    # The rows could not be filed AND the summary could not be sent: a job
    # that cannot alert must not exit 0 (launchd-health reads the exit code).
    assert res.returncode != 0, res.stdout + res.stderr
    rec = _ledger(repo)["sp-fail0001"]
    assert rec["status"] == "open"
    assert rec["linear"]["state"] == "failed"
    assert rec["linear"]["exit"] == 1

    # Next run with a working filer retries the failed row.
    cap2 = tmp_path / "capture.txt"
    assert _check(repo, cap2).returncode == 0
    assert _ledger(repo)["sp-fail0001"]["linear"]["state"] == "captured"


def test_parser_reads_identifier_from_the_producer_lines(tmp_path, monkeypatch):
    """The `filed ASK-n` and `repeat #n on ASK-n` lines come from alert-to-linear
    itself, run against a fake Linear client, so a format change there turns
    this red instead of silently leaving every row unlinked."""
    atl = _load("atl_producer", SCRIPTS / "alert-to-linear.py")
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from test_alert_to_linear import FakeLinear  # the suite's own fake client

    fake = FakeLinear()
    monkeypatch.setattr(atl, "_state_dir", lambda: str(tmp_path))
    monkeypatch.setattr(atl, "_load_linear", lambda: fake)
    check = _load("slc_parser", CHECK)
    # The reply lines are the subject, so the sample is an alert that may open a ticket:
    # a spillover line and a plain alert are refused at the door (ASK-7789).
    msg = "nightly.sh: main is red"

    code, line = atl.file_alert(msg, now=1000.0)
    link = check.parse_filer_output(code, f"alert-to-linear: {line}\n", "")
    assert link["state"] == "filed" and link["identifier"] == "ASK-101", line

    code, line = atl.file_alert(msg, now=1001.0)
    assert fake.created == 1
    link = check.parse_filer_output(code, f"alert-to-linear: {line}\n", "")
    assert link["state"] == "filed" and link["identifier"] == "ASK-101", line


def test_distinct_rows_never_collapse_into_one_ticket():
    """alert-to-linear strips paths, digits and hex before fingerprinting, so two
    rows whose descriptions differ only by a path would share one ticket. The
    per-row key keeps them apart while a re-file of the SAME row still dedups."""
    atl = _load("atl_fp2", SCRIPTS / "alert-to-linear.py")
    check = _load("slc_fp2", CHECK)
    a = _row("sp-aaaa1111", _now(), description="stale read in q-consult/a.py")
    b = _row("sp-bbbb2222", _now(), description="stale read in q-consult/b.py")
    assert atl.fingerprint(check.message_for(a)) != atl.fingerprint(check.message_for(b))
    assert atl.fingerprint(check.message_for(a)) == atl.fingerprint(check.message_for(dict(a)))


# --- PR #344 review round 1 --------------------------------------------------

def test_check_never_files_a_new_minor_row(repo, tmp_path):
    """F3. Pre-sync instances still write minors; RULE-2026-09-12-A says a minor
    is never queued, so the check counts them and files nothing."""
    _seed(repo, [_row("sp-min00001", _now(), severity="minor"),
                 _row("sp-nit00001", _now(), severity="nit"),
                 _row("sp-med00001", _now(), severity="medium")])
    cap = tmp_path / "capture.txt"
    res = _check(repo, cap)
    assert res.returncode == 0, res.stdout + res.stderr
    lines = _captured(cap)
    assert len(lines) == 1 and "sp-med00001" in lines[0], lines
    assert "new_minor_skipped=2" in res.stdout


def test_check_closes_the_ticket_of_a_row_that_left_the_ledger(repo, tmp_path):
    """F2. A resolved or voided row's capture ticket must not stay open forever."""
    link = {"state": "captured", "identifier": None, "exit": 0, "at": _now()}
    _seed(repo, [_row("sp-void0001", _now(), status="resolved",
                      void_reason="not real after all", linear=link),
                 _row("sp-open0001", _now(), linear=dict(link))])
    cap = tmp_path / "capture.txt"
    res = _check(repo, cap)
    assert res.returncode == 0, res.stdout + res.stderr
    closes = [ln for ln in _captured(cap) if ln.startswith("spillover-close ")]
    assert len(closes) == 1 and "sp-void0001" in closes[0], _captured(cap)
    assert "closed_now=1" in res.stdout
    assert _ledger(repo)["sp-void0001"]["linear"]["closed_at"]
    assert "closed_at" not in _ledger(repo)["sp-open0001"]["linear"]
    # Idempotent: the second run closes nothing.
    again = _check(repo, cap)
    assert len([ln for ln in _captured(cap) if ln.startswith("spillover-close ")]) == 1
    assert "closed_now=0" in again.stdout


class _CloseLinear:
    """Fake linear-sync surface for the close path: one open issue."""

    def __init__(self, state_type="unstarted"):
        self.state_type, self.updates, self.comments = state_type, [], []

    def graphql(self, query, variables):
        if "issueUpdate" in query:
            self.updates.append(variables)
            return {"issueUpdate": {"success": True}}
        if "commentCreate" in query:
            self.comments.append(variables)
            return {"commentCreate": {"success": True}}
        if "issue(id" in query:
            return {"issue": {"id": "uuid-7", "identifier": variables["id"],
                              "state": {"type": self.state_type},
                              "team": {"states": {"nodes": [
                                  {"id": "st-done", "type": "completed"},
                                  {"id": "st-cancel", "type": "canceled"},
                                  {"id": "st-todo", "type": "unstarted"}]}}}}
        raise AssertionError(query)


def test_close_record_cancels_a_voided_row_and_completes_a_fixed_one(monkeypatch):
    monkeypatch.delenv("KIPI_ALERT_CAPTURE", raising=False)
    check = _load("slc_close", CHECK)
    base = {"state": "filed", "identifier": "ASK-7", "exit": 0}
    voided = _row("sp-v", _now(), status="resolved", void_reason="dup", linear=base)
    fixed = _row("sp-f", _now(), status="resolved", resolution_ref="ASK-9", linear=base)
    fake = _CloseLinear()
    assert check.close_record(voided, Path("."), ln=fake)["close"] == "canceled"
    assert fake.updates[-1]["input"]["stateId"] == "st-cancel"
    assert check.close_record(fixed, Path("."), ln=fake)["close"] == "completed"
    assert fake.updates[-1]["input"]["stateId"] == "st-done"
    assert len(fake.comments) == 2
    done = _CloseLinear(state_type="completed")
    assert check.close_record(fixed, Path("."), ln=done)["close"] == "already-closed"
    assert done.updates == []


def test_promotion_adopts_the_capture_ticket_instead_of_filing_a_second(tmp_path):
    """F1. A blocking row with no DoR files a capture ticket; promoting it later
    must put the DoR on THAT ticket, not open a second permanent issue."""
    sys.path.insert(0, str(SCRIPTS))
    import test_spillover_promote_selection as sel  # the promoter's own stub

    class AdoptLinear(sel.RecordingLinear):
        def __init__(self, board=None):
            super().__init__(board)
            self.updated = None

        def graphql(self, query, variables):
            if "issueUpdate" in query:
                self.updated = variables
                for issue in self.board:
                    if issue["identifier"] == variables["id"]:
                        issue["description"] = variables["input"]["description"]
                return {"issueUpdate": {"success": True,
                                        "issue": {"identifier": variables["id"]}}}
            return super().graphql(query, variables)

    root = tmp_path
    (root / ".prd-os").mkdir()
    (root / ".prd-os" / "spillover.jsonl").write_text(json.dumps({
        "id": "sp-test01", "status": "open", "severity": "major", "source": "ASK-451",
        "description": "the conveyor is dead",
        "linear": {"state": "filed", "identifier": "ASK-7001", "exit": 0}}) + "\n")
    mod = sel.load_promote()
    stub = AdoptLinear(board=[{"identifier": "ASK-7001",
                               "description": "Filed automatically by the fleet alert path."}])
    mod.linear_module = lambda: stub
    dor = root / "dor.md"
    dor.write_text(sel.DOR)
    old_argv, old_env = sys.argv, dict(os.environ)
    sys.argv = ["spillover-promote.py", "sp-test01", "--title", "conveyor",
                "--dor-file", str(dor), "--repo-root", str(root)]
    os.environ["KIPI_LINEAR_PROJECT"] = "kipi-system"
    try:
        rc = mod.main()
    finally:
        sys.argv = old_argv
        os.environ.clear()
        os.environ.update(old_env)
    assert rc == 0
    assert stub.created is None, "promotion filed a SECOND issue for one finding"
    assert stub.updated and stub.updated["id"] == "ASK-7001"
    body = stub.updated["input"]["description"]
    assert body.startswith(mod.promotion_marker("sp-test01")) and "Definition of Ready" in body
    rows = [json.loads(x) for x in (root / ".prd-os" / "spillover.jsonl").read_text().splitlines()]
    assert rows[-1]["status"] == "promoted" and rows[-1]["linear_ref"] == "ASK-7001"


# --- ASK-3949: one ticket per merged PR, zero for a capped or released PR -----
#
# Measured 2026-11-28 on kipi-system's ledger: 234 tickets in 14 days, one per
# medium-or-worse row, 205 of them from PR reviews over 143 PRs, 31 from a
# source ticket that was not Done. The fixture below has the same SHAPE (the
# "PR #N review, nonblocking major:" prefix pr-review-agent.sh writes, several
# rows per PR, sources in every fate) with invented text: no live row is copied.

def _fixture_14_days() -> tuple:
    rows, fates = [], {}
    n = 0
    plan = [  # (source, pr, rows, fate)
        ("ASK-9001", 801, 3, {"state": "completed"}),
        ("ASK-9002", 802, 1, {"state": "completed"}),
        ("ASK-9003", 803, 4, {"state": "completed"}),
        ("ASK-9004", 804, 2, {"state": "backlog", "attempts": {"wip_released_pr804": True}}),
        ("ASK-9005", 805, 3, {"state": "unstarted", "attempts": {"capout": True}}),
        ("ASK-9006", 806, 2, {"state": "backlog", "attempts": {"count": 3}}),
        ("ASK-9007", 807, 2, {"state": "started"}),
        ("ASK-9008", None, 1, {"state": "completed"}),
        ("ASK-9009", None, 2, {"state": "backlog",
                               "attempts": {"review_escalated_rework_pr899_x": True}}),
    ]
    for day, (src, pr, count, fate) in enumerate(plan):
        fates[src] = fate
        for k in range(count):
            n += 1
            desc = (f"PR #{pr} review, nonblocking major: finding {k} on {src} (x.py:{k})"
                    if pr else f"follow-up {k} found while working {src}")
            rows.append(_row(f"sp-a3949{n:03d}", f"2026-11-{14 + day:02d}T0{k}:00:00Z",
                             source=src, severity="major", description=desc))
    return rows, fates


def test_replay_before_files_one_ticket_per_row():
    """RED baseline: the old route, one ticket per row, is what the counter
    reports when the per-PR collapse and the fate check are both off."""
    check = _load("slc_a3949_before", CHECK)
    rows, fates = _fixture_14_days()
    got = check.replay(rows, lambda src: fates.get(src), legacy=True)
    assert got["tickets"] == len(rows) == 20
    # And the same fixture through route() files fewer: the counter is live.
    assert check.replay(rows, lambda src: fates.get(src))["tickets"] < got["tickets"]


def test_replay_files_at_most_one_per_merged_pr_and_none_for_a_capped_pr():
    check = _load("slc_a3949_after", CHECK)
    rows, fates = _fixture_14_days()
    got = check.replay(rows, lambda src: fates.get(src))
    per = got["by_group"]
    # Merged PRs: exactly one ticket each, later findings append to it.
    for pr in (801, 802, 803):
        assert per[f"ASK-9{pr - 800:03d}/pr{pr}"]["tickets"] == 1, per
    assert per["ASK-9003/pr803"]["appended"] == 3
    # Released, capped, out of attempts: zero tickets, every finding rides.
    for pr in (804, 805, 806):
        assert per[f"ASK-9{pr - 800:03d}/pr{pr}"]["tickets"] == 0, per
        assert per[f"ASK-9{pr - 800:03d}/pr{pr}"]["rode"] == per[f"ASK-9{pr - 800:03d}/pr{pr}"]["rows"]
    # An escalated source rides too, even with no PR named in the row.
    assert per["ASK-9009"]["tickets"] == 0 and per["ASK-9009"]["rode"] == 2
    # A PR still in flight files nothing YET: held for the daily check.
    assert per["ASK-9007/pr807"]["tickets"] == 0 and per["ASK-9007/pr807"]["held"] == 2
    # A non-PR row from a Done source keeps its own ticket (no PR to bundle on).
    assert per["ASK-9008"]["tickets"] == 1
    assert got["tickets"] == 4


def _same_source_rows(source: str, count: int, tag: str) -> list:
    return [_row(f"sp-6627{tag}{k:02d}", f"2026-12-0{k + 1}T01:00:00Z", source=source,
                 severity="major", description=f"finding {k} with no PR named ({source})")
            for k in range(count)]


def test_rows_with_no_pr_bundle_by_source():
    """ASK-6627: 81 of 137 spillover tickets since 12-01 named no PR, so each filed its own.
    Three such rows from one source now file one ticket and append twice."""
    check = _load("slc_6627_source", CHECK)
    rows = _same_source_rows("factory-assumptions-test-2026-12-07", 3, "a")
    got = check.replay(rows, lambda src: None)
    assert got["tickets"] == 1, got
    assert got["by_group"]["factory-assumptions-test-2026-12-07"]["appended"] == 2, got


def test_pr_rows_still_bundle_per_pr_not_per_source():
    check = _load("slc_6627_pr", CHECK)
    rows = [_row(f"sp-6627b{k:02d}", f"2026-12-0{k + 1}T01:00:00Z", source="ASK-9100",
                 severity="major", description=f"PR #{900 + k % 2} review, major: f{k} (x.py:{k})")
            for k in range(4)]
    got = check.replay(rows, lambda src: {"state": "completed"})
    assert got["tickets"] == 2, got                       # one per PR, as before
    assert got["by_group"]["ASK-9100/pr900"]["tickets"] == 1
    assert got["by_group"]["ASK-9100/pr901"]["tickets"] == 1


def test_a_done_source_findings_bundle_into_a_new_ticket_never_onto_the_source():
    """ASK-6627 acceptance: a row whose source is already Done does not land on the source
    ticket. The contrast is a capped source, whose findings DO ride onto it: same rows,
    same bundle head, and only the fate differs (PR #1163 review round 2, minor)."""
    check = _load("slc_6627_done", CHECK)
    head, late = _same_source_rows("ASK-9101", 2, "c")
    head["linear"] = {"state": "filed", "identifier": "ASK-9150"}
    assert check.route(late, [head, late], "merged") == ("append", "ASK-9150")
    assert check.route(late, [head, late], "capped") == ("ride", "ASK-9101")
    # Its burst files one new ticket, not one per finding, and nothing rides.
    got = check.replay(_same_source_rows("ASK-9101", 3, "f"), lambda src: {"state": "completed"})
    assert got["tickets"] == 1 and got["rode"] == 0, got


def test_a_promoted_head_never_collects_more_findings():
    """PR #1163 review, major: promotion adopts the capture ticket into real work."""
    check = _load("slc_6627_promoted", CHECK)
    head, late = _same_source_rows("factory-y", 2, "e")
    head.update(status="promoted", linear={"state": "filed", "identifier": "ASK-9103"})
    assert check.route(late, [head, late], "file") == ("file", None)
    head["status"] = "open"
    assert check.route(late, [head, late], "file") == ("append", "ASK-9103")


def test_a_sibling_appended_to_a_promoted_ticket_is_never_a_bundle_owner():
    """PR #1163 review round 2, major: the appended siblings carry the adopted ticket's id."""
    check = _load("slc_6627_sibling", CHECK)
    head, sibling, late = _same_source_rows("factory-z", 3, "g")
    head.update(status="promoted", linear_ref="ASK-9104",
                linear={"state": "filed", "identifier": "ASK-9104"})
    sibling["linear"] = {"state": "appended", "identifier": "ASK-9104"}
    assert check.route(late, [head, sibling, late], "file") == ("file", None)
    # Control: with nothing promoted, the same sibling is a valid bundle owner.
    head["status"] = "open"
    assert check.route(late, [head, sibling, late], "file") == ("append", "ASK-9104")


def test_a_closed_source_bundle_is_never_appended_to():
    check = _load("slc_6627_closed", CHECK)
    first, second = _same_source_rows("factory-x", 2, "d")
    first["linear"] = {"state": "filed", "identifier": "ASK-9102", "closed_at": _now()}
    assert check.route(second, [first, second], "file") == ("file", None)
    first["linear"].pop("closed_at")
    assert check.route(second, [first, second], "file") == ("append", "ASK-9102")


def test_unknown_fate_files_as_before():
    """No Linear key, no network, a test with no fate file: fail toward
    visibility. The finding gets its ticket; only the bundling still applies."""
    check = _load("slc_a3949_unknown", CHECK)
    rows, _ = _fixture_14_days()
    got = check.replay(rows, lambda src: None)
    assert got["by_group"]["ASK-9005/pr805"]["tickets"] == 1   # capped, but nobody could say so
    assert got["held"] == 0 and got["rode"] == 0


def _run_check(repo: Path, env: dict) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(CHECK), "--limit", "50", str(repo)],
                          capture_output=True, text=True, env=env, timeout=120)


def test_check_end_to_end_bundles_rides_and_holds(repo, tmp_path):
    """Through the real daily check and the capture hatch: one alert per merged
    PR, comments for the rest, and nothing filed for the held PR."""
    rows, fates = _fixture_14_days()
    now = _now()
    _seed(repo, [dict(r, created_at=now) for r in rows])
    cap = tmp_path / "capture.txt"
    fates_path = tmp_path / "fates.json"
    fates_path.write_text(json.dumps(fates))
    env = dict(os.environ, KIPI_ALERT_CAPTURE=str(cap), KIPI_SPILLOVER_FATES=str(fates_path))
    res = _run_check(repo, env)
    assert res.returncode == 0, res.stdout + res.stderr
    lines = _captured(cap)
    alerts = [ln for ln in lines if not ln.startswith("spillover-")]
    comments = [ln for ln in lines if ln.startswith("spillover-comment ")]
    assert len(alerts) == 4, lines
    # Appends on merged PRs (2 + 0 + 3) plus rides (2 + 3 + 2 + 2).
    assert len(comments) == 14, lines
    states = [(rec.get("linear") or {}).get("state") for rec in _ledger(repo).values()]
    assert states.count("held") == 2, states
    assert "held_now=2" in res.stdout
    # A rerun files nothing new and comments on nothing new.
    again = _run_check(repo, env)
    assert again.returncode == 0, again.stdout + again.stderr
    assert _captured(cap) == lines


def test_a_ride_never_closes_the_source_ticket(repo, tmp_path):
    """A rode row points at its SOURCE ticket. Resolving the row must never
    close that ticket: it is the requeued work itself."""
    rode = {"state": "rode", "identifier": "ASK-9004", "exit": 0, "at": _now()}
    _seed(repo, [_row("sp-ride0001", _now(), status="resolved", resolution_ref="ASK-1",
                      linear=rode)])
    cap = tmp_path / "capture.txt"
    assert _check(repo, cap).returncode == 0
    assert not [ln for ln in _captured(cap) if ln.startswith("spillover-close ")]


def test_a_bundle_ticket_closes_only_when_its_last_row_leaves(repo, tmp_path):
    head = {"state": "filed", "identifier": "ASK-9100", "exit": 0, "at": _now()}
    tail = {"state": "appended", "identifier": "ASK-9100", "exit": 0, "at": _now()}
    _seed(repo, [_row("sp-head0001", _now(), status="resolved", resolution_ref="ASK-1",
                      linear=head),
                 _row("sp-tail0001", _now(), linear=tail)])
    cap = tmp_path / "capture.txt"
    _check(repo, cap)
    assert not [ln for ln in _captured(cap) if ln.startswith("spillover-close ")]
    _seed(repo, [_row("sp-tail0001", _now(), status="resolved", resolution_ref="ASK-1",
                      linear=tail)])
    _check(repo, cap)
    closes = [ln for ln in _captured(cap) if ln.startswith("spillover-close ")]
    assert len(closes) == 1 and "sp-head0001" in closes[0], closes


def _ago(hours: int) -> str:
    from datetime import timedelta
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")


def test_held_rows_spend_no_retry_budget_and_are_not_failures(repo, tmp_path):
    """Older in-flight rows come first in the retry order. If a hold spent the
    budget, a week of open PRs would starve every row that could be filed."""
    fates = {"ASK-9007": {"state": "started"}, "ASK-9002": {"state": "completed"}}
    _seed(repo, [
        _row("sp-hold0001", _ago(3), source="ASK-9007",
             description="PR #807 review, nonblocking major: a (x.py:1)"),
        _row("sp-hold0002", _ago(2), source="ASK-9007",
             description="PR #807 review, nonblocking major: b (x.py:2)"),
        _row("sp-file0001", _ago(1), source="ASK-9002",
             description="PR #802 review, nonblocking major: c (x.py:3)"),
    ])
    cap = tmp_path / "capture.txt"
    fates_path = tmp_path / "fates.json"
    fates_path.write_text(json.dumps(fates))
    env = dict(os.environ, KIPI_ALERT_CAPTURE=str(cap), KIPI_SPILLOVER_FATES=str(fates_path))
    res = subprocess.run([sys.executable, str(CHECK), "--limit", "1", str(repo)],
                         capture_output=True, text=True, env=env, timeout=120)
    assert res.returncode == 0, res.stdout + res.stderr
    assert any("sp-file0001" in ln for ln in _captured(cap)), _captured(cap)
    assert "held_now=2" in res.stdout and "failed_now=0" in res.stdout, res.stdout


# --- PR #933 review round 1 ---------------------------------------------------

def _fate_env(tmp_path: Path, cap: Path, fates: dict) -> dict:
    p = tmp_path / "fates.json"
    p.write_text(json.dumps(fates))
    return dict(os.environ, KIPI_ALERT_CAPTURE=str(cap), KIPI_SPILLOVER_FATES=str(p))


def test_a_run_that_appends_to_a_bundle_never_closes_it_in_the_same_run(repo, tmp_path):
    """F1: the close gate read a snapshot from before the filing loop."""
    head = {"state": "filed", "identifier": "ASK-9110", "exit": 0, "at": _now()}
    _seed(repo, [
        _row("sp-bhead001", _now(), status="resolved", resolution_ref="ASK-1",
             source="ASK-9010", linear=head,
             description="PR #810 review, nonblocking major: a (x.py:1)"),
        _row("sp-bnew0001", _now(), source="ASK-9010",
             description="PR #810 review, nonblocking major: b (x.py:2)"),
    ])
    cap = tmp_path / "capture.txt"
    res = _run_check(repo, _fate_env(tmp_path, cap, {"ASK-9010": {"state": "completed"}}))
    assert res.returncode == 0, res.stdout + res.stderr
    lines = _captured(cap)
    assert any(ln.startswith("spillover-comment ASK-9110 ") for ln in lines), lines
    assert not [ln for ln in lines if ln.startswith("spillover-close ")], lines


def test_done_wins_over_a_stale_cap_marker():
    """F2: wip_released_* / review_escalated_* are never cleared."""
    check = _load("slc_a3949_done", CHECK)
    stale = {"wip_released_pr12": True, "review_escalated_rework_pr12_x": True, "count": 3}
    assert check.fate({"state": "completed", "attempts": stale}) == "merged"
    assert check.fate({"state": "backlog", "attempts": stale}) == "capped"


def test_a_hold_past_its_bound_files(repo, tmp_path):
    """F3: a source parked in Backlog must not keep a finding out of Linear."""
    old = (datetime.now(timezone.utc).replace(microsecond=0)
           - __import__("datetime").timedelta(days=8)).strftime("%Y-%m-%dT%H:%M:%SZ")
    _seed(repo, [_row("sp-old0hold", old, source="ASK-9011",
                      description="PR #811 review, nonblocking major: a (x.py:1)")])
    cap = tmp_path / "capture.txt"
    res = _run_check(repo, _fate_env(tmp_path, cap, {"ASK-9011": {"state": "backlog"}}))
    assert res.returncode == 0, res.stdout + res.stderr
    assert any("sp-old0hold" in ln for ln in _captured(cap)), _captured(cap)
    assert "filed_now=1" in res.stdout and "held_now=0" in res.stdout, res.stdout


def test_counts_split_tickets_from_comments_and_holds_do_not_grow_the_ledger(repo, tmp_path):
    """F4 and F5: filed_now counts tickets only; an unchanged hold is not re-appended."""
    rows, fates = _fixture_14_days()
    _seed(repo, [dict(r, created_at=_now()) for r in rows])
    cap = tmp_path / "capture.txt"
    env = _fate_env(tmp_path, cap, fates)
    res = _run_check(repo, env)
    assert "filed_now=4 commented_now=14" in res.stdout, res.stdout
    ledger = repo / ".prd-os" / "spillover.jsonl"
    size = len(ledger.read_text().splitlines())
    again = _run_check(repo, env)
    assert "held_now=2" in again.stdout, again.stdout
    assert len(ledger.read_text().splitlines()) == size, "a rerun re-appended held rows"


def test_a_worktree_capture_bundles_onto_the_main_checkouts_ledger(tmp_path, monkeypatch):
    """The ledger lives under the MAIN checkout for every worktree (prd_runner
    _ledger_root). The bundle lookup read repo_root/.prd-os, so a capture from a
    worker's issue tree, or from the kipi-scheduled job tree, saw an empty ledger
    and filed one ticket per row again (found in the ASK-3949 live proof)."""
    main = tmp_path / "main"
    main.mkdir()
    git = ["git", "-c", "user.email=t@t", "-c", "user.name=t"]
    subprocess.run(git + ["init", "-q", str(main)], check=True)
    (main / "f").write_text("x")
    subprocess.run(git + ["-C", str(main), "add", "f"], check=True)
    subprocess.run(git + ["-C", str(main), "commit", "-qm", "i"], check=True)
    wt = tmp_path / "wt"
    subprocess.run(git + ["-C", str(main), "worktree", "add", "-q", str(wt)], check=True)
    (main / ".prd-os").mkdir()
    head = _row("sp-wthead01", _now(), source="ASK-9012",
                description="PR #812 review, nonblocking major: a (x.py:1)",
                linear={"state": "filed", "identifier": "ASK-9120", "exit": 0})
    (main / ".prd-os" / "spillover.jsonl").write_text(json.dumps(head) + "\n")
    cap = tmp_path / "capture.txt"
    fates = tmp_path / "fates.json"
    fates.write_text(json.dumps({"ASK-9012": {"state": "completed"}}))
    monkeypatch.setenv("KIPI_ALERT_CAPTURE", str(cap))
    monkeypatch.setenv("KIPI_SPILLOVER_FATES", str(fates))
    check = _load("slc_a3949_wt", CHECK)
    new = _row("sp-wtnew001", _now(), source="ASK-9012",
               description="PR #812 review, nonblocking major: b (x.py:2)")
    link = check.file_record(new, wt)
    assert link["state"] == "appended" and link["identifier"] == "ASK-9120", link


def test_a_missing_primary_ledger_fails_and_a_missing_sibling_is_skipped(repo, tmp_path):
    """PR #1046 review: the job names its ledger roots by absolute path, so a layout without
    them used to print 'no repo' and exit 0 forever. The FIRST root is the job's own ledger:
    missing means it cannot do its job (exit 1). Later roots are siblings and stay optional."""
    capture = tmp_path / "capture.txt"
    env = dict(os.environ, KIPI_ALERT_CAPTURE=str(capture))
    gone = tmp_path / "no-such-checkout"
    res = subprocess.run([sys.executable, str(CHECK), str(gone), str(repo)],
                         capture_output=True, text=True, env=env, timeout=120)
    assert res.returncode == 1 and "primary ledger" in res.stderr
    _seed(repo, [])  # a real primary has its ledger file (round 5: no file now fails)
    ok = subprocess.run([sys.executable, str(CHECK), str(repo), str(gone)],
                        capture_output=True, text=True, env=env, timeout=120)
    assert ok.returncode == 0 and "skipped" in ok.stdout


def test_a_primary_checkout_without_a_ledger_file_fails(repo, tmp_path):
    """PR #1046 review round 5: the guard keyed on is_dir(), so a checkout that exists but
    holds no .prd-os/spillover.jsonl (the sp-32d50642 shape) printed open=0 and exited 0."""
    capture = tmp_path / "capture.txt"
    env = dict(os.environ, KIPI_ALERT_CAPTURE=str(capture))
    bare = tmp_path / "checkout-without-ledger"
    bare.mkdir()
    res = subprocess.run([sys.executable, str(CHECK), str(bare), str(repo)],
                         capture_output=True, text=True, env=env, timeout=120)
    assert res.returncode == 1 and "primary ledger" in res.stderr, (res.returncode, res.stderr)


def test_the_job_template_names_the_primary_ledger_first():
    """PR #1046 review round 2: the exit-1 guard keys on the FIRST target, so the launchd template
    must put the shared kipi-system checkout first. A reorder would retarget the guard."""
    plist = (Path(__file__).resolve().parents[3] / "automation" / "com.kipi.spillover-linear-check.plist").read_text()
    import re as _re
    m = _re.search(r"spillover-linear-check\.py\s+(\S+)\s+(\S+)\s+(\S+)</string>", plist)
    assert m, "the command line was not found"
    assert m.group(1) == "__HOME__/projects/kipi-system", m.groups()
    assert m.group(2).endswith("/consulting") and m.group(3).endswith("/chief")


def test_the_ticket_text_names_the_reviewed_head_when_the_row_has_one():
    import importlib.util
    spec = importlib.util.spec_from_file_location("slc_sha", CHECK)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    row = {"id": "sp-1", "severity": "major", "source": "ASK-1", "description": "d", "owner": "sana"}
    assert "reviewed at" not in mod.message_for(row)
    assert "reviewed at 8df829cbd88e" in mod.message_for(dict(row, reviewed_sha="8df829cbd88e6df00b2811784ed09910b6c31cc4"))


def test_the_comment_on_a_bundle_names_the_reviewed_head_too():
    import importlib.util
    spec = importlib.util.spec_from_file_location("slc_sha2", CHECK)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    row = {"id": "sp-1", "severity": "major", "source": "ASK-1", "description": "d"}
    assert "reviewed at" not in mod._comment_body(row, "why.")
    assert "(reviewed at 8df829cbd88e)" in mod._comment_body(dict(row, reviewed_sha="8df829cbd88e6df0"), "why.")


def test_close_and_comment_bodies_are_masked(monkeypatch, tmp_path):
    """PR #1137 round 1: close_record posted void_reason unmasked. Synthetic
    token in a tmp HOME, the real guard beside the check."""
    monkeypatch.delenv("KIPI_ALERT_CAPTURE", raising=False)
    home = tmp_path / "home"
    (home / ".config" / "kipi").mkdir(parents=True)
    (home / ".config" / "kipi" / "client-tokens").write_text("Zorptech\n")
    monkeypatch.setenv("HOME", str(home))
    check = _load("slc_mask", CHECK)
    base = {"state": "filed", "identifier": "ASK-7", "exit": 0}
    voided = _row("sp-v", _now(), status="resolved",
                  void_reason="dup of the Zorptech ticket", linear=base)
    fake = _CloseLinear()
    assert check.close_record(voided, Path("."), ln=fake)["close"] == "canceled"
    body = fake.comments[-1]["input"]["body"]
    assert "zorptech" not in body.lower() and "dup of the [client] ticket" in body
    cap = tmp_path / "cap.txt"
    monkeypatch.setenv("KIPI_ALERT_CAPTURE", str(cap))
    assert check.post_comment("ASK-7", "note on Zorptech")
    assert "zorptech" not in cap.read_text().lower() and "[client]" in cap.read_text()


def test_a_broken_guard_fails_the_row_and_never_raises(monkeypatch, tmp_path):
    """PR #1137 round 3 minor: mask() raised out of the ride/append path and
    close_record, ending the daily check mid-loop."""
    monkeypatch.delenv("KIPI_ALERT_CAPTURE", raising=False)
    check = _load("slc_broken", CHECK)

    def boom(_text):
        raise RuntimeError("guard broken")
    monkeypatch.setattr(check, "mask", boom)
    base = {"state": "filed", "identifier": "ASK-7", "exit": 0}
    voided = _row("sp-v", _now(), status="resolved", void_reason="dup", linear=base)
    fake = _CloseLinear()
    assert check.close_record(voided, Path("."), ln=fake)["close"] == "failed"
    assert fake.comments == []
    assert check.post_comment("ASK-7", "x") is False
    monkeypatch.setattr(check, "route", lambda rec, rows, fate: ("ride", "ASK-7"))
    monkeypatch.setattr(check, "fate_of", lambda source: None)
    link = check.file_record(_row("sp-r", _now()), tmp_path)
    assert link["state"] == "failed"


def test_a_broken_guard_on_the_close_path_exits_nonzero(repo, tmp_path, monkeypatch):
    """PR #1180 review minor 1: catching mask() per row turned a broken guard into
    close_failed=1 and a clean exit 0 with no alert. Before, the raise exited 1."""
    monkeypatch.setenv("KIPI_ALERT_CAPTURE", str(tmp_path / "capture.txt"))
    link = {"state": "captured", "identifier": None, "exit": 0, "at": _now()}
    _seed(repo, [_row("sp-void0002", _now(), status="resolved",
                      void_reason="not real after all", linear=link)])
    check = _load("slc_guard_rc", CHECK)

    def boom(_text):
        raise RuntimeError("guard broken")
    monkeypatch.setattr(check, "mask", boom)
    assert check.main([str(repo)]) == 1
    # Control: the same ledger with a working guard closes and exits 0.
    monkeypatch.undo()
    monkeypatch.setenv("KIPI_ALERT_CAPTURE", str(tmp_path / "capture2.txt"))
    ok = _load("slc_guard_rc_ok", CHECK)
    assert ok.main([str(repo)]) == 0
