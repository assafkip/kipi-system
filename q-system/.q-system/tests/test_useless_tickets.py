"""useless_tickets.py and fleet-health's useless-lines detector (ASK-7789).

The ledger and noise.log are tmp files; the module itself refuses the live paths
under pytest. The noise rows are real ones, 2026-12-20..22."""
from __future__ import annotations

import datetime as dt
import importlib.util
import json
import pathlib
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
KIPI = ROOT.parents[1] / "kipi"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ut = _load("useless_tickets", ROOT / "scripts" / "useless_tickets.py")
NOW = dt.datetime(2026, 12, 22, 18, 0, tzinfo=dt.timezone.utc)
BACK = ("[ks-7844-opus] reviewer: codex is BACK (PR #1473) -- kipi/reviewer-approved is an independent "
        "second opinion again.")
NOISE = f"""1797962593 [not-a-failure] {BACK} :: not a failure (second-reviewer-back): a recovery
1797963287 [kipi-system] converge ASK-7692: APPROVE after 1 round(s), PR #1091 approved and auto-merge armed
1797963400 [no-consumer] spillover sp-1a (high) from ASK-1: a real defect :: no consumer: nobody is named
1797963525 [no-builder] --help :: no builder target: the alert names no file
"""


@pytest.fixture(autouse=True)
def files(tmp_path, monkeypatch):
    monkeypatch.setenv(ut.LEDGER_ENV, str(tmp_path / "state" / "ledger.jsonl"))
    monkeypatch.setenv(ut.NOISE_ENV, str(tmp_path / "noise.log"))
    return tmp_path


def _raise(n, producer="kipi-system:x/pr-review-agent.sh", hours_ago=1.0, line=BACK):
    for i in range(n):
        ut.append(door="kipi", producer=producer, line=f"{line} {i}", cause="not-a-failure",
                  at=NOW - dt.timedelta(hours=hours_ago, seconds=i))


def test_ingest_takes_the_refused_lines_once_and_names_the_file(files):
    (files / "noise.log").write_text(NOISE, encoding="utf-8")
    repo = files / "kipi-system"
    (repo / ".git").mkdir(parents=True)
    asked = []

    def find(line):
        asked.append(line)
        return str(repo / "q" / "pr-review-agent.sh") if "codex is BACK" in line else ""

    assert ut.ingest(find) == 2, "a progress row and a spillover copy are not useless tickets"
    assert ut.ingest(find) == 0 and len(asked) == 2, "a second run neither writes nor searches again"
    back, helped = ut.read()
    assert back["producer"] == "kipi-system:q/pr-review-agent.sh" and back["job"] == "ks-7844-opus"
    assert back["at"] == "2026-12-22T18:03:13+00:00" and back["cause"].startswith("not-a-failure: ")
    assert helped["producer"] == ut.UNNAMED


def test_the_real_source_search_finds_the_reviewer_script():
    assert ut.producer_of(BACK) == "kipi-system:q-system/.q-system/scripts/pr-review-agent.sh"


def test_a_canceled_ticket_is_one_row_however_often_it_is_reported():
    for _ in range(2):
        ut.append(door="chief", producer="chief:chief/jobs.py", line="Lifeguard: x", cause="weekly limit",
                  ticket="ASK-1", action="canceled")
    assert len(ut.read()) == 1


def test_a_torn_row_loses_itself_only(files):
    _raise(1)
    with open(ut.ledger_path(), "a", encoding="utf-8") as fh:
        fh.write('{"at": "2026-1')
    assert len(ut.read()) == 1


def test_rank_counts_per_producer_inside_the_window():
    _raise(3)
    _raise(2, "chief:chief/jobs.py", line="Lifeguard: x")
    _raise(9, "chief:chief/jobs.py", hours_ago=24 * 8)
    got = [(r["producer"], r["lines"]) for r in ut.rank(ut.read(), 7, NOW)]
    assert got == [("kipi-system:x/pr-review-agent.sh", 3), ("chief:chief/jobs.py", 2)]


def test_a_producer_files_at_the_threshold_and_not_below():
    _raise(ut.MIN_LINES - 1)
    assert ut.findings(now=NOW) == []
    _raise(1, line="another line")
    (f,) = ut.findings(now=NOW)
    assert f["title"] == "pr-review-agent.sh keeps raising alerts no builder can fix"
    assert "`x/pr-review-agent.sh` in kipi-system" in f["body"] and "codex is BACK" in f["body"]


def test_the_fleets_own_ticket_gate_accepts_the_ticket():
    """The first wording named no test, and the gate would have refused it every morning."""
    gate = _load("exec_ticket_gate", ROOT / "scripts" / "exec_ticket_gate.py")
    _raise(ut.MIN_LINES, "chief:chief/jobs.py", line="Lifeguard: home brief did not land. You've hit your weekly limit")
    _raise(ut.MIN_LINES)
    fh = _load("fleet_health_daily", ROOT / "scripts" / "fleet-health-daily.py")
    for f in ut.findings(now=NOW):
        key = fh.finding_key("useless-lines", f["subject"])
        body = f"{f['body']}\n<!-- kipi-key: {key} -->\n{gate.standing_line(3)}"
        assert "Consumer:" in gate.ensure(f["title"], body, caller="q-system/.q-system/scripts/fleet-health-daily.py")


def test_a_producer_that_stopped_or_has_no_file_is_not_a_ticket():
    _raise(40, hours_ago=30)
    _raise(40, f"{ut.UNNAMED}:disk-floor")
    assert ut.findings(now=NOW) == []
    assert "unnamed:disk-floor" in ut.report(ut.read(), 7, NOW)


def test_more_of_the_same_line_does_not_rewrite_the_ticket_and_a_new_kind_does():
    fh = _load("fleet_health_daily", ROOT / "scripts" / "fleet-health-daily.py")
    _raise(12)
    first = fh.finding_hash(ut.findings(now=NOW)[0])
    _raise(5, line=BACK.replace("1473", "1502").replace("ks-7844-opus", "chief"), hours_ago=2)
    assert fh.finding_hash(ut.findings(now=NOW)[0]) == first
    _raise(1, line="reviewer: something new")
    assert fh.finding_hash(ut.findings(now=NOW)[0]) != first


def test_the_daily_health_run_files_one_ticket_per_producer(files):
    fh = _load("fleet_health_daily", ROOT / "scripts" / "fleet-health-daily.py")
    (det,) = [d for d in fh.DETECTORS if d["id"] == "useless-lines"]
    assert fh.validate_detectors([det]) == []
    now = dt.datetime.now(dt.timezone.utc)
    for p in ("a", "b", "c"):
        for i in range(ut.MIN_LINES):
            ut.append(door="kipi", producer=f"kipi-system:s/{p}.sh", line=f"{p} {i}", cause="x",
                      at=now - dt.timedelta(minutes=i + 1))
    got = det["detect"]({})
    for f in got:
        f["detector"], f["key"] = det["id"], fh.finding_key(det["id"], f["subject"])
    assert len({f["key"] for f in got}) == 3
    assert len(fh.bundle_findings(got)) == 3, "three producers are three fixes, never one bundle"


def test_the_kipi_command_prints_the_ranking(files, monkeypatch):
    now = dt.datetime.now(dt.timezone.utc)
    ut.append(door="chief", producer="chief:chief/jobs.py", line="l", cause="weekly limit", at=now)
    r = subprocess.run(["bash", str(KIPI), "useless-tickets", "--days", "1", "--json"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert [(x["producer"], x["lines"]) for x in json.loads(r.stdout)] == [("chief:chief/jobs.py", 1)]


def test_a_test_can_never_touch_the_live_files(monkeypatch):
    monkeypatch.delenv(ut.LEDGER_ENV)
    monkeypatch.delenv(ut.NOISE_ENV)
    for path in (ut.ledger_path, ut.noise_log_path):
        with pytest.raises(RuntimeError):
            path()
