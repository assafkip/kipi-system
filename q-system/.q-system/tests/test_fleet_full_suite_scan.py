#!/usr/bin/env python3
"""fleet-full-suite-scan.py against a stubbed GitHub and throwaway checkouts.

No network: `gh` is a recording stub (KIPI_GH) answering from a table, and the
alert is a recording stub (KIPI_ALERT_CMD). State lives under tmp_path. Holds:
  * the population is READ, and an empty listing exits 2, never an all-clear
  * a PR/push door is found; a disabled workflow and the nightly class are not
  * the slow-step estimator sees a suite hidden inside a script
  * a local pre-push door is found only in a checkout whose origin is the owner's
  * the alert fires on a state change and stays quiet on a repeat
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "fleet-full-suite-scan.py"
OWNER = "acme"

FULL = "on:\n  pull_request:\njobs:\n  j:\n    steps:\n      - run: pytest tests/\n"
NIGHTLY = "on:\n  schedule:\n    - cron: '0 9 * * *'\njobs:\n  j:\n    steps:\n      - run: pytest tests/\n"
HIDDEN = "on:\n  push:\njobs:\n  j:\n    steps:\n      - name: Run build gate\n        run: python3 build.py\n"

STUB = r'''
import json, sys
table = json.load(open(sys.argv[1]))
key = " ".join(sys.argv[2:])
with open(sys.argv[1] + ".calls", "a") as f:
    f.write(key + "\n")
rc, out = table.get(key, [1, "gh: Not Found (HTTP 404)"])
if out == "__HANG__":
    import time
    time.sleep(10)
print(out)
sys.exit(rc)
'''


def _b64(s):
    return {"content": base64.b64encode(s.encode()).decode()}


def _table(repos):
    t = {"api user": [0, json.dumps({"login": OWNER})],
         f"repo list {OWNER} --limit 500 --no-archived --json name,defaultBranchRef":
             [0, json.dumps([{"name": r, "defaultBranchRef": {"name": "main"}} for r in repos])]}
    wf = f"repos/{OWNER}/app/contents/.github/workflows?ref=main"
    t[f"api {wf}"] = [0, json.dumps([{"path": ".github/workflows/full.yml"},
                                      {"path": ".github/workflows/off.yml"},
                                      {"path": ".github/workflows/nightly.yml"},
                                      {"path": ".github/workflows/hidden.yml"}])]
    t[f"api repos/{OWNER}/app/actions/workflows?per_page=100"] = [0, json.dumps({"workflows": [
        {"path": ".github/workflows/full.yml", "state": "active", "id": 1},
        {"path": ".github/workflows/off.yml", "state": "disabled_manually", "id": 2},
        {"path": ".github/workflows/nightly.yml", "state": "active", "id": 3},
        {"path": ".github/workflows/hidden.yml", "state": "active", "id": 4}]})]
    for name, text in (("full", FULL), ("off", FULL), ("nightly", NIGHTLY), ("hidden", HIDDEN)):
        t[f"api repos/{OWNER}/app/contents/.github/workflows/{name}.yml?ref=main"] = [0, json.dumps(_b64(text))]
    for wid, rid in ((1, 11), (4, 44)):
        t[f"api repos/{OWNER}/app/actions/workflows/{wid}/runs?status=success&event=pull_request&per_page=1"] = \
            [0, json.dumps({"workflow_runs": [{"id": rid}]})]
    step = lambda n, a, b: {"name": n, "started_at": f"2026-10-01T00:{a}Z", "completed_at": f"2026-10-01T00:{b}Z"}
    t[f"api repos/{OWNER}/app/actions/runs/11/jobs"] = [0, json.dumps({"jobs": [{"steps": [step("pytest", "00:00", "00:10")]}]})]
    t[f"api repos/{OWNER}/app/actions/runs/44/jobs"] = [0, json.dumps({"jobs": [{"steps": [step("Run build gate", "00:00", "05:49")]}]})]
    return t


def _run(tmp_path, table, *extra, alert_rc=0, env_extra=None, fail_on=""):
    tf = tmp_path / "gh.json"
    tf.write_text(json.dumps(table))
    stub = tmp_path / "gh_stub.py"
    stub.write_text(STUB)
    alerts = tmp_path / "alerts.txt"
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(KIPI_GH=f"{sys.executable} {stub} {tf}",
               KIPI_ALERT_CMD=f"{sys.executable} -c \"import sys; open('{alerts}','a').write(chr(32).join(sys.argv[1:])+chr(10)); sys.exit({alert_rc} or int(bool('{fail_on}') and '{fail_on}' in chr(32).join(sys.argv[1:])))\"",
               HOME=str(tmp_path), **(env_extra or {}))
    p = subprocess.run([sys.executable, str(SCRIPT), "--json", "--state-dir", str(tmp_path / "state"),
                        "--registry", str(tmp_path / "none.json"), *extra],
                       env=env, capture_output=True, text=True)
    lines = alerts.read_text().splitlines() if alerts.exists() else []
    return p, lines


def _checkout(root: Path, name: str, origin: str, hook: str):
    d = root / name
    d.mkdir(parents=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "init", "-q", str(d)], check=True, env=env)
    subprocess.run(["git", "-C", str(d), "remote", "add", "origin", origin], check=True, env=env)
    h = d / ".git" / "hooks" / "pre-push"
    h.write_text(hook)
    return d


def test_ci_doors_disabled_nightly_and_hidden(tmp_path):
    p, alerts = _run(tmp_path, _table(["app"]), "--no-local", "--fail-on-doors")
    assert p.returncode == 1, p.stderr
    rep = json.loads(p.stdout)
    assert [d["door"] for d in rep["doors"]] == [".github/workflows/full.yml"], rep["doors"]
    assert [(s["door"], s["seconds"]) for s in rep["slow_steps"]] == [(".github/workflows/hidden.yml", 349)]
    assert len(alerts) == 1 and "1 open" in alerts[0], alerts


def test_an_exempted_workflow_that_grew_slow_is_still_reported(tmp_path):
    t = _table(["app"])
    exempt = "# full-suite-exempt: 20s measured on run 1 (2026-10-01)\n" + HIDDEN
    t[f"api repos/{OWNER}/app/contents/.github/workflows/hidden.yml?ref=main"] = [0, json.dumps(_b64(exempt))]
    p, _ = _run(tmp_path, t, "--no-local")
    rep = json.loads(p.stdout)
    assert [(s["door"], s["seconds"]) for s in rep["slow_steps"]] == [(".github/workflows/hidden.yml", 349)]


def test_a_repeat_is_quiet_and_a_change_alerts(tmp_path):
    t = _table(["app"])
    _, a1 = _run(tmp_path, t, "--no-local")
    _, a2 = _run(tmp_path, t, "--no-local")
    assert len(a2) == len(a1) == 1, "the same doors twice is one alert, not two"
    t[f"api repos/{OWNER}/app/contents/.github/workflows/full.yml?ref=main"] = \
        [0, json.dumps(_b64(FULL.replace("pytest tests/", "pytest tests/test_a.py")))]
    p, a3 = _run(tmp_path, t, "--no-local")
    assert len(a3) == 2 and "0 open" in a3[-1], a3


def test_a_normal_day_with_doors_exits_0_for_the_watchdog(tmp_path):
    # launchd-health-check reads exit != 0 as a broken job (PR #492 review).
    p, _ = _run(tmp_path, _table(["app"]), "--no-local")
    assert p.returncode == 0, p.stderr


def test_an_undelivered_alert_is_retried_next_run(tmp_path):
    t = _table(["app"])
    p, a1 = _run(tmp_path, t, "--no-local", alert_rc=1)
    assert p.returncode == 3 and not (tmp_path / "state" / "state.json").exists()
    p, a2 = _run(tmp_path, t, "--no-local")
    assert p.returncode == 0 and len(a2) == 2, "the change must be announced again"


def test_no_alert_never_touches_the_state(tmp_path):
    p, alerts = _run(tmp_path, _table(["app"]), "--no-local", "--no-alert")
    assert alerts == [] and not (tmp_path / "state" / "state.json").exists()


def test_a_hung_gh_is_a_blind_scan(tmp_path):
    t = _table(["app"])
    stub_sleep = tmp_path / "sleep_gh.py"
    stub_sleep.write_text("import time; time.sleep(30)\n")
    p = subprocess.run([sys.executable, str(SCRIPT), "--no-local", "--state-dir", str(tmp_path / "s")],
                       env={**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
                            "KIPI_GH": f"{sys.executable} {stub_sleep}", "KIPI_GH_TIMEOUT_S": "1",
                            "HOME": str(tmp_path)}, capture_output=True, text=True, timeout=20)
    assert p.returncode == 2 and "timed out" in p.stderr, p.stderr


def _reds(alerts):
    return [a for a in alerts if "nightly red:" in a]


def test_a_red_nightly_is_reported(tmp_path):
    # cole-gtm PR #16 review: the nightly is the one full run, so its result needs a reader.
    t = _table(["app"])
    t[f"api repos/{OWNER}/app/actions/workflows/3/runs?event=schedule&status=completed&per_page=1"] = \
        [0, json.dumps({"workflow_runs": [{"id": 33, "conclusion": "failure"}]})]
    p, alerts = _run(tmp_path, t, "--no-local")
    rep = json.loads(p.stdout)
    assert rep["red_nightlies"] == [{"repo": "app", "door": ".github/workflows/nightly.yml",
                                     "run": 33, "conclusion": "failure", "suite": True, "failed": None}]
    assert _reds(alerts) == [
        "nightly red: app nightly full suite failed, main is red: .github/workflows/nightly.yml "
        "scheduled run 33 (failure), failing ids unknown: log not read. Reproduce one: "
        "gh run view 33 -R acme/app --log-failed. fleet-full-suite-scan.py closes this ticket "
        "when the next scheduled run is green."]


def _missed_night(before, steps=()):
    """GitHub's answer on 2026-12-24: the payment stop, a run without a step, in front of a real nightly."""
    t = _table(["app"])
    runs = f"api repos/{OWNER}/app/actions/workflows/3/runs?event=schedule&status=completed&per_page="
    missed = {"id": 34, "conclusion": "failure"}
    t[runs + "1"] = [0, json.dumps({"workflow_runs": [missed]})]
    t[runs + "5"] = [0, json.dumps({"workflow_runs": [missed, {"id": 33, "conclusion": before}]})]
    t[f"api repos/{OWNER}/app/actions/runs/34/jobs"] = [0, json.dumps({"jobs": [{"conclusion": "failure", "steps": list(steps)}]})]
    return t


def test_a_nightly_github_never_started_is_no_red_main(tmp_path):
    p, alerts = _run(tmp_path, _missed_night("success"), "--no-local")
    assert json.loads(p.stdout)["red_nightlies"] == [] and _reds(alerts) == []


def test_a_missed_night_does_not_hide_the_red_one_before_it(tmp_path):
    p, _ = _run(tmp_path, _missed_night("failure"), "--no-local")
    assert [r["run"] for r in json.loads(p.stdout)["red_nightlies"]] == [33]


def test_a_nightly_that_took_a_step_counts(tmp_path):
    p, _ = _run(tmp_path, _missed_night("success", [{"name": "Set up job"}]), "--no-local")
    assert [r["run"] for r in json.loads(p.stdout)["red_nightlies"]] == [34]


def test_a_persistently_red_nightly_alerts_once(tmp_path):
    t = _table(["app"])
    key = f"api repos/{OWNER}/app/actions/workflows/3/runs?event=schedule&status=completed&per_page=1"
    t[key] = [0, json.dumps({"workflow_runs": [{"id": 33, "conclusion": "failure"}]})]
    _, a1 = _run(tmp_path, t, "--no-local")
    t[key] = [0, json.dumps({"workflow_runs": [{"id": 34, "conclusion": "failure"}]})]
    _, a2 = _run(tmp_path, t, "--no-local")
    assert len(_reds(a1)) == len(_reds(a2)) == 1, "a new red run of the same nightly is the same state"


LOG_A = ("validate\tpytest\tFAILED tests/test_a.py::test_x - AssertionError: boom\n"
         "validate\tpytest\tERROR tests/test_b.py::test_y\n"
         "validate\tpytest\tE       FAILED tests/test_a.py::test_x - repeated inside a nested run\n")
FIXTURES = Path(__file__).resolve().parent / "fixtures"
# Real chief nightly logs (validate.yml, scheduled runs 50781875247 on 2026-12-21
# and 51035629510 on 2026-12-22), cut to four failing lines each.
NIGHT_1221 = (FIXTURES / "nightly-red-chief-run-50781875247.log").read_text()
NIGHT_1222 = (FIXTURES / "nightly-red-chief-run-51035629510.log").read_text()
RUNS = f"api repos/{OWNER}/app/actions/workflows/3/runs?event=schedule&status=completed&per_page=1"


def _red_table(run_id, log, conclusion="failure"):
    t = _table(["app"])
    t[RUNS] = [0, json.dumps({"workflow_runs": [{"id": run_id, "conclusion": conclusion}]})]
    if log is not None:
        t[f"run view {run_id} -R {OWNER}/app --log-failed"] = [0, log]
    return t


def test_the_alert_names_the_failing_checks_and_their_files(tmp_path):
    """ASK-7701: a builder starts from a node id, not from "1 red nightly"."""
    p, alerts = _run(tmp_path, _red_table(33, LOG_A), "--no-local")
    assert json.loads(p.stdout)["red_nightlies"][0]["failed"] == ["tests/test_a.py::test_x", "tests/test_b.py::test_y"]
    (line,) = _reds(alerts)
    assert "2 failing: tests/test_a.py::test_x, tests/test_b.py::test_y." in line
    assert "Reproduce one: python -m pytest tests/test_a.py::test_x; every id: gh run view 33 -R acme/app --log-failed" in line


def test_a_nightly_red_on_a_new_test_alerts_again(tmp_path):
    _, a1 = _run(tmp_path, _red_table(33, LOG_A), "--no-local")
    _, a2 = _run(tmp_path, _red_table(34, LOG_A), "--no-local")
    assert len(_reds(a2)) == len(_reds(a1)) == 1, "the same failing set is one state"
    _, a3 = _run(tmp_path, _red_table(35, LOG_A + "validate\tpytest\tFAILED tests/test_c.py::test_z\n"), "--no-local")
    assert len(_reds(a3)) == 2 and "tests/test_c.py::test_z" in a3[-1]


def test_red_nightlies_are_not_in_the_doors_line(tmp_path):
    """ASK-7789: the doors line carried the failing set, so its shape changed with
    every set and the queue line digested each new shape. A red nightly is its
    own keyed line now; a new failing set does not re-announce the doors."""
    _, a1 = _run(tmp_path, _red_table(33, NIGHT_1222), "--no-local")
    _, a2 = _run(tmp_path, _red_table(34, NIGHT_1221), "--no-local")
    doors = [a for a in a2 if "doors changed" in a]
    assert len(doors) == 1 and "nightly red" not in doors[0] and "test_agent_on" not in doors[0], a2
    assert len(_reds(a2)) == 2


def test_one_key_per_repo_and_workflow_across_two_real_nights(tmp_path):
    """The real 12-22 and 12-21 chief nights: two lines with the same head, so one
    ticket, each naming its own night's ids and a command that reproduces one."""
    _, a1 = _run(tmp_path, _red_table(51035629510, NIGHT_1222), "--no-local")
    _, a2 = _run(tmp_path, _red_table(50781875247, NIGHT_1221), "--no-local")
    first, second = _reds(a2)
    head = "nightly red: app nightly full suite failed, main is red:"
    assert first.startswith(head) and second.startswith(head)
    assert "4 failing: tests/test_agent_on.py::test_a_borrowing_bot_never_asks_elsewhere" in first
    assert "3 failing: tests/test_accountant_paperwork.py::test_monthly_job_is_quiet_except_the_first" in second
    assert "test_home_current_facts" not in second, "the set is replaced, not appended"


def test_a_green_nightly_closes_its_ticket_once(tmp_path):
    _run(tmp_path, _red_table(33, NIGHT_1222), "--no-local")
    _, a2 = _run(tmp_path, _red_table(34, None, conclusion="success"), "--no-local")
    rec = [a for a in a2 if a.startswith("--recovered ")]
    assert rec == ["--recovered nightly red: app nightly full suite green again: "
                   ".github/workflows/nightly.yml scheduled run 34 succeeded on acme/app. "
                   "scheduled run 34 of .github/workflows/nightly.yml concluded success"], a2
    _, a3 = _run(tmp_path, _red_table(35, None, conclusion="success"), "--no-local")
    assert [a for a in a3 if a.startswith("--recovered ")] == rec, "closed once, not every green night"


def test_a_green_nightly_never_alerted_sends_nothing(tmp_path):
    _, alerts = _run(tmp_path, _red_table(34, None, conclusion="success"), "--no-local")
    assert not [a for a in alerts if "nightly red" in a], alerts


def test_an_undelivered_red_line_is_sent_again(tmp_path):
    p, _ = _run(tmp_path, _red_table(33, NIGHT_1222), "--no-local", alert_rc=1)
    assert p.returncode == 3
    p, a2 = _run(tmp_path, _red_table(34, NIGHT_1222), "--no-local")
    assert p.returncode == 0 and len(_reds(a2)) == 2, "an undelivered red line is not recorded"


def test_a_legacy_state_is_not_a_doors_change(tmp_path):
    """A state.json written before ASK-7789 keyed its fingerprint on the red set."""
    t = _table(["app"])
    _, a1 = _run(tmp_path, t, "--no-local")
    st = tmp_path / "state" / "state.json"
    d = json.loads(st.read_text())
    d.pop("fp_version")
    d["fingerprint"] = "an old fingerprint that included red nightlies"
    st.write_text(json.dumps(d))
    _, a2 = _run(tmp_path, t, "--no-local")
    assert len(a2) == len(a1) == 1, a2


def test_an_unread_log_between_two_readable_ones_is_no_change(tmp_path):
    _, a1 = _run(tmp_path, _red_table(33, LOG_A), "--no-local")
    _, a2 = _run(tmp_path, _red_table(34, None), "--no-local")
    _, a3 = _run(tmp_path, _red_table(35, LOG_A), "--no-local")
    assert len(_reds(a1)) == len(_reds(a2)) == len(_reds(a3)) == 1, "one unread log is not a new state"


def test_an_unread_log_says_how_to_read_it(tmp_path):
    _, alerts = _run(tmp_path, _red_table(33, None), "--no-local")
    assert "log not read. Reproduce one: gh run view 33 -R acme/app --log-failed" in _reds(alerts)[-1]


def test_a_hung_log_read_is_named_not_a_blind_scan(tmp_path):
    p, alerts = _run(tmp_path, _red_table(33, "__HANG__"), "--no-local", env_extra={"KIPI_GH_TIMEOUT_S": "2"})
    assert p.returncode == 0, p.stderr
    assert "log not read" in _reds(alerts)[-1]


def test_the_alert_names_the_population_it_saw(tmp_path):
    _, alerts = _run(tmp_path, _table(["app"]), "--no-local")
    assert "scanned 1 repos (was ?)" in alerts[0], alerts


def test_a_nightly_full_run_is_not_the_doors_cost(tmp_path):
    # Live 2026-10-01: a scheduled full run was read as a PR door's 432s.
    t = _table(["app"])
    for k in [k for k in t if "workflows/4/runs?status=success&event=pull_request" in k]:
        del t[k]                         # hidden.yml has no PR/push success, only a nightly
    p, _ = _run(tmp_path, t, "--no-local")
    assert json.loads(p.stdout)["slow_steps"] == []


def test_no_workflow_readable_is_a_blind_scan(tmp_path):
    t = _table(["app"])
    for k in [k for k in t if "/contents/.github/workflows/" in k]:
        t[k] = [1, "gh: Server Error (HTTP 502)"]
    p, alerts = _run(tmp_path, t, "--no-local")
    assert p.returncode == 2 and alerts == [], (p.returncode, p.stderr)


def test_testlike_is_whole_words():
    import importlib.util
    s = importlib.util.spec_from_file_location("fss", SCRIPT)
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    for name, hit in (("Run deterministic build gate", True), ("pytest", True), ("Run tests", True),
                      ("aggregate results", False), ("upload latest", False), ("Attest build", False)):
        assert bool(m.TESTLIKE.search(name)) is hit, name


def test_zero_local_checkouts_is_a_blind_scan(tmp_path):
    empty = tmp_path / "projects"
    empty.mkdir()
    p, alerts = _run(tmp_path, _table(["app"]), "--no-ci", "--projects-root", str(empty))
    assert p.returncode == 2 and alerts == [], p.stderr


def test_a_hung_local_git_is_a_blind_scan(tmp_path):
    root = tmp_path / "projects"
    _checkout(root, "mine", f"https://github.com/{OWNER}/mine.git", "#!/bin/sh\n")
    b = tmp_path / "bin"
    b.mkdir()
    (b / "git").write_text("#!/bin/sh\nsleep 30\n")
    (b / "git").chmod(0o755)
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    # --owner and a gh that always fails: this test must never reach the real gh.
    env.update(PATH=f"{b}:{env['PATH']}", KIPI_GH_TIMEOUT_S="1", HOME=str(tmp_path),
               KIPI_GH=f"{sys.executable} -c 'import sys; sys.exit(9)'")
    p = subprocess.run([sys.executable, str(SCRIPT), "--no-ci", "--owner", OWNER, "--projects-root", str(root),
                        "--registry", str(tmp_path / "none.json"), "--state-dir", str(tmp_path / "s")],
                       env=env, capture_output=True, text=True, timeout=20)
    assert p.returncode == 2 and "timed out" in p.stderr, p.stderr


def test_an_empty_population_is_a_failure_not_an_all_clear(tmp_path):
    p, alerts = _run(tmp_path, _table([]), "--no-local")
    assert p.returncode == 2 and alerts == [], (p.returncode, p.stderr)


def test_local_hook_door_only_in_the_owners_checkouts(tmp_path):
    root = tmp_path / "projects"
    _checkout(root, "mine", f"https://github.com/{OWNER}/mine.git", "#!/bin/sh\npython3 -m pytest\n")
    _checkout(root, "theirs", "https://github.com/someone-else/theirs.git", "#!/bin/sh\npython3 -m pytest\n")
    _checkout(root, "scoped", f"git@github.com:{OWNER}/scoped.git",
              "#!/bin/sh\nbash q-system/.q-system/verify.sh --changed\n")
    p, _ = _run(tmp_path, _table(["app"]), "--no-ci", "--projects-root", str(root))
    rep = json.loads(p.stdout)
    assert [(d["repo"], d["door"]) for d in rep["doors"]] == [("mine", "pre-push")], rep["doors"]
    assert rep["checkouts_scanned"] == 3


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q", *sys.argv[1:]]))


def test_a_failed_heartbeat_is_not_sent_as_a_red_main(tmp_path):
    """End to end on a repo whose scheduled workflow is this repo's real heartbeat.yml."""
    text = (SCRIPT.parents[3] / ".github" / "workflows" / "heartbeat.yml").read_text()

    def night(run, conclusion):
        t = _red_table(run, None, conclusion=conclusion)
        for key, (rc, out) in list(t.items()):
            if "contents/.github/workflows/nightly.yml" in key:
                t[key] = [0, json.dumps(_b64(text))]
        return t
    _, a1 = _run(tmp_path, night(33, "failure"), "--no-local")
    assert not _reds(a1)
    (line,) = [a for a in a1 if a.startswith("scheduled red: app nightly workflow failed")]
    assert "main is red" not in line and "gh run view 33 -R acme/app --log-failed" in line
    _, a2 = _run(tmp_path, night(34, "success"), "--no-local")
    assert [a for a in a2 if a.startswith("--recovered scheduled red: app nightly workflow green again")], a2


def test_only_a_suite_workflow_is_a_red_main(tmp_path):
    """This repo's own heartbeat.yml (no suite) and gates.yml (the nightly gate), real text."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("scan_suite", SCRIPT)
    scan = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(scan)
    wf = SCRIPT.parents[3] / ".github" / "workflows"
    assert scan.runs_suite((wf / "gates.yml").read_text())
    assert not scan.runs_suite((wf / "heartbeat.yml").read_text())
    # Real lines of the two scheduled non-suite workflows the live scan misread.
    for line in ("  workflow_dispatch: {}  # lets him run the check with pytest on demand",
                 "      - name: Run deadman check and alert on stale / could-not-verify",
                 "            --bundle automation/tests/fixtures/form_bundle_pre_ask306.js"):
        assert not scan.runs_suite("on:\n  schedule:\n" + line + "\n"), line


def test_a_red_line_is_labelled_and_routed_to_its_repo(tmp_path, monkeypatch):
    """The chief red was "[kipi-system]" and the kipi-system project: a builder
    there cannot fix chief. The repo names the label and the project."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("scan_label", SCRIPT)
    scan = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(scan)
    out = tmp_path / "env.txt"
    monkeypatch.setenv("KIPI_ALERT_CMD", f"{sys.executable} -c \"import os; open('{out}','w').write("
                       f"os.environ.get('KIPI_NOTIFY_LABEL','')+'|'+os.environ.get('KIPI_ALERT_PROJECT',''))\"")
    assert scan.alert("nightly red: chief validate full suite failed", repo="chief")
    assert out.read_text() == "chief|chief"


def test_a_failed_doors_line_keeps_what_the_red_lines_delivered(tmp_path):
    p, a1 = _run(tmp_path, _red_table(33, NIGHT_1222), "--no-local", fail_on="doors changed")
    assert p.returncode == 3 and len(_reds(a1)) == 1
    p, a2 = _run(tmp_path, _red_table(34, NIGHT_1222), "--no-local")
    assert p.returncode == 0 and len(_reds(a2)) == 1, "a delivered red line is not sent twice"
    assert len([a for a in a2 if "doors changed" in a]) == 2, "the doors change is retried"
