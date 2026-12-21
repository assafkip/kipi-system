"""ASK-7111: the 09:00 reachability check reads the dispatcher's own map.

The live alert counted 24 issues on project `Chief`. Chief is not an
`instances[]` row; it is dispatched through the private
`~/.config/kipi/dispatch-targets.json` overlay, exactly like the dispatcher's
fleet_candidates() reads it. The health check read only instance-registry.json,
so a project the dispatcher was already entering read as "no checkout backs
it". The alert also named neither the project nor the dormant issues, so the
first triage could not act on it.

RED-FIRST: against origin/main, `test_reachability_reads_the_dispatch_overlay`
returns exit 2 with ASK-5210 unreachable, and the alert-line test has no detail
to assert and no stable detail-stripped fingerprint.
"""
import importlib.util
import json
import pathlib
from datetime import datetime, timedelta, timezone

HERE = pathlib.Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "scripts"


def _load(filename, modname):
    spec = importlib.util.spec_from_file_location(modname, SCRIPTS / filename)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


health = _load("linear-triage-health.py", "health_ask7111")
reach = _load("linear-route-reachability-check.py", "reach_ask7111")
alerts = _load("alert-to-linear.py", "alerts_ask7111")


def _issue(ident, project="Chief", *, labels=("owner:sana",), days_old=8,
           state_type="backlog", title=None):
    now = datetime(2026, 12, 15, 17, 0, 0, tzinfo=timezone.utc)
    stamp = (now - timedelta(days=days_old)).isoformat().replace("+00:00", "Z")
    return {
        "id": f"uuid-{ident}",
        "identifier": ident,
        "title": title or f"{ident} some work",
        "description": "## Definition of Ready\nOutcome: x",
        "createdAt": stamp,
        "updatedAt": stamp,
        "state": {"name": state_type.title(), "type": state_type},
        "project": {"id": f"p-{project}", "name": project} if project else None,
        "labels": {"nodes": [{"name": n} for n in labels]},
    }


# --- the overlay path decision ----------------------------------------------

def test_overlay_defaults_to_the_private_dispatch_map():
    assert reach.overlay_path(None, environ={}, home="/home/x") == \
        "/home/x/.config/kipi/dispatch-targets.json"


def test_an_explicit_registry_does_not_inherit_the_live_overlay():
    assert reach.overlay_path("/tmp/reg.json", environ={}, home="/home/x") == ""


def test_an_explicit_overlay_wins_over_both():
    env = {"KIPI_DISPATCH_TARGETS": "/tmp/overlay.json"}
    assert reach.overlay_path("/tmp/reg.json", environ=env, home="/home/x") == \
        "/tmp/overlay.json"


# --- the reachability decision ----------------------------------------------

def _registry(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    reg = tmp_path / "instance-registry.json"
    reg.write_text(json.dumps({
        "skeleton": {"name": "kipi-system", "path": str(home)},
        "instances": [],
    }))
    return reg


def _overlay(tmp_path, name="Chief"):
    checkout = tmp_path / name.lower()
    checkout.mkdir()
    overlay = tmp_path / "dispatch-targets.json"
    overlay.write_text(json.dumps({"instances": [{
        "name": name.lower(),
        "linear_project": name,
        "path": str(checkout),
        "dispatch": {"enabled": True,
                     "expected_remote": "https://github.com/assafkip/chief.git"},
    }]}))
    return overlay


def _run_check(monkeypatch, tmp_path, overlay, capsys):
    reg = _registry(tmp_path)
    monkeypatch.setattr(reach, "_load_sync", lambda: object())
    monkeypatch.setattr(reach, "fetch_board",
                        lambda sync, team: [_issue("ASK-5210")])
    monkeypatch.setattr(reach.linear_registry, "default_registry_path",
                        lambda: str(reg))
    monkeypatch.setenv("KIPI_DISPATCH_TARGETS", str(overlay))
    rc = reach.main(["--json"])
    return rc, json.loads(capsys.readouterr().out)


def test_reachability_reads_the_dispatch_overlay(tmp_path, monkeypatch, capsys):
    """The project the dispatcher enters is backed, not unreachable."""
    overlay = _overlay(tmp_path)
    rc, out = _run_check(monkeypatch, tmp_path, overlay, capsys)
    assert rc == reach.EXIT_OK
    assert out["unreachable"] == []
    assert "Chief" in out["local_projects"]


def test_without_the_overlay_row_the_same_issue_is_unreachable(
        tmp_path, monkeypatch, capsys):
    """Negative control: the overlay row is what changed the answer."""
    empty = tmp_path / "empty-overlay.json"
    empty.write_text(json.dumps({"instances": []}))
    rc, out = _run_check(monkeypatch, tmp_path, empty, capsys)
    assert rc == reach.EXIT_UNREACHABLE
    assert [r["id"] for r in out["unreachable"]] == ["ASK-5210"]


# --- the health message and its fingerprint ---------------------------------

def _measurement(projects, dormant_count):
    return {
        "unrouted": 0,
        "needs_triage": 0,
        "oldest_triage_days": 0.0,
        "oldest_triage_id": "",
        "route_unreachable": 1,
        "route_unreachable_projects": projects,
        "dormant": dormant_count,
    }


def test_the_alert_names_the_project_and_dormant_issues():
    m = _measurement(["Chief"], 2)
    dormant = [(_issue("ASK-5210"), 11.0), (_issue("ASK-5137"), 11.0)]
    line = health.build_alert_line(m, health.breaches(m), dormant, 7)
    assert "Chief" in line
    assert "ASK-5210" in line and "ASK-5137" in line


def test_the_detail_tail_does_not_change_the_alerts_fingerprint():
    """One condition stays one ticket even when the named set moves."""
    a = _measurement(["Chief"], 2)
    b = _measurement(["design-chain"], 1)
    line_a = health.build_alert_line(
        a, health.breaches(a),
        [(_issue("ASK-5210"), 11.0), (_issue("ASK-5137"), 11.0)], 7)
    line_b = health.build_alert_line(
        b, health.breaches(b), [(_issue("ASK-9999", "design-chain"), 9.0)], 7)
    assert alerts.fingerprint("[kipi-system] " + line_a) == "ebab6081eb600f59"
    assert alerts.fingerprint("[kipi-system] " + line_b) == "ebab6081eb600f59"


def test_route_unreachable_report_keeps_the_rows(monkeypatch):
    """The count and the names travel together out of the subprocess."""
    payload = json.dumps({"registry_ok": True, "unreachable": [
        {"id": "ASK-5210", "project": "Chief", "reason": "x"}]})

    class Res:
        stdout = payload

    monkeypatch.setattr(health.subprocess, "run", lambda *a, **k: Res())
    report = health.route_unreachable_report()
    assert report == {"count": 1, "ran": True, "unreachable": [
        {"id": "ASK-5210", "project": "Chief", "reason": "x"}]}
