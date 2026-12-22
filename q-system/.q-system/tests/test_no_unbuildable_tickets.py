#!/usr/bin/env python3
"""No ticket is created that no builder can fix (RULE-2026-12-21-NOUNBUILDABLE).

Founder, 2026-12-21, by voice, verbatim: "I don't want any tickets. Created that
can't work. Uh, that no builder can fix. I don't understand why I would have
those."

What broke before: RULE-2026-12-13-CONSUMER judged that a route DECLARED a
consumer and an action. PR #1329 routed two disk alarms to "sana" with a
well-formed action, the gate passed them, and ASK-7803 / ASK-7850 asked a
builder to free macOS swap. The red case below is those two routes, byte for
byte from `git show 029973a72`. Every alert line here is copied from the
ticket it filed (Linear, 2026-12-08 to 2026-12-21) or from kipi-dispatch.sh.
"""
from __future__ import annotations

import copy
import importlib.util
import json
import os

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "..", "scripts")
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
REGISTRY = os.path.join(HERE, "..", "ticket-producers.json")


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


a2l = _load("alert_to_linear_nounbuild", os.path.join(SCRIPTS, "alert-to-linear.py"))
tp = _load("ticket_producers_nounbuild", os.path.join(SCRIPTS, "ticket_producers.py"))
FakeLinear = _load("t_a2l_nounbuild", os.path.join(HERE, "test_alert_to_linear.py")).FakeLinear

# PR #1329 (029973a72), the two routes it added before disk-low.
PR1329_ROUTES = [
    {"id": "reaper-disk-alarm", "match": "^\\s*(?:\\[[^\\]]*\\]\\s*)*\\[disk-floor\\] Free disk space on this Mac",
     "consumer": "sana",
     "action": "frees disk from the kept-worktree list the alarm carries (largest first, each with its keep reason; full list in ~/.config/kipi/worktree-reaper-kept.txt): salvages and removes the trees that can go, or fixes the reaper step that kept them",
     "why": "founder ASK-7790, 2026-12-21: both disk alarms went to noise.log under disk-low while free space fell from 22 GB to 5.1 GB and the reaper removed nothing. The alarm now names what can be freed, so Sana has an action. Listed before disk-low, which still refuses every other disk shape."},
    {"id": "dispatch-disk-hold", "match": "kipi dispatch: free disk is under the worktree floor",
     "consumer": "sana",
     "action": "frees disk from the reaper's kept-worktree list (~/.config/kipi/worktree-reaper-kept.txt, largest first, each with its keep reason) so dispatch resumes: salvages and removes the trees that can go, or fixes the reaper step that kept them",
     "why": "founder ASK-7790, 2026-12-21: dispatch held with no ticket while the disk alarm sat in noise.log. Same consumer and action as reaper-disk-alarm."},
]
REAPER = ("[disk-floor] Free disk space on this Mac is under the 10 GB floor after the worktree "
          "reaper ran. Numbers and the kept worktrees are in ~/.config/kipi/worktree-reaper.out")

# kipi-dispatch.sh page_once memory-gate on origin/main before this change, as
# slack-notify.sh prefixes it.
MEMORY_GATE = ("[kipi-system] kipi dispatch: holding new runs, the Mac is short of memory. It resumes "
               "on its own when memory frees up; the reading is in dispatch.log.")
MACHINE = {
    "ASK-7140-usage-limit": ("[kipi-system] kipi worker: the second runner (Codex) is unavailable (Codex "
                             "unavailable (You've hit your usage limit); the Opus stand-in did not finish "
                             "it either). Issues Sana could not do are held, not parked and not charged, "
                             "until it answers again."),
    "ASK-6940-credit": ("[kipi-system] fleet API paused since 2026-12-11T07:16:11 (24h): key 1 $0.00 "
                        "(refused by the API on 2026-12-12, HTTP 400, 'credit balance is too low'; ledger "
                        "estimate $40.77)."),
    "ASK-7061-key-door": ("[unknown-project] heartbeat: sweep HALTED, the runner itself is unavailable "
                          "(fleet key door refused (exit 4: no key, paused, or the month's credit spent)). "
                          "14 instance(s) not attempted -- this is one machine-wide condition, not one "
                          "fault per instance."),
    # The client instance prefix and sheet name are replaced with generic labels (public repo).
    "ASK-6755-outage": ("[client-instance] :rotating_light: *carrier report -> client sheet — UNREACHABLE*\n"
                        "could not reach the n8n API: timeout: The read operation timed out."),
    # The page's text with the self-paced clause cut: the memory words alone refuse.
    "memory-words": "[kipi-system] kipi dispatch: holding new runs, the Mac is short of memory.",
}
# ASK-7381: a budgeted alert naming nothing a builder changes (open since 12-19).
NO_TARGET = ("[unknown-project] content delivery watcher: delivery watcher: newest post is 29.5h old "
             "(> 28.0h) — delivery may have stopped")
# ASK-7559 ended in a merged PR: the exception is the target.
EXCEPTION = ("chief-bot:chief.chief-alert:3c1d9e81: telegram learned: a turn failed (tg:learned:135): "
             "ModuleNotFoundError: No module named 'bots'")


@pytest.fixture
def fake(tmp_path, monkeypatch):
    monkeypatch.setattr(a2l, "_state_dir", lambda: str(tmp_path))
    monkeypatch.setenv("KIPI_LINEAR_QUEUE", str(tmp_path / "linear-queue.jsonl"))
    f = FakeLinear()
    monkeypatch.setattr(a2l, "_load_linear", lambda: f)
    return f


def _noise(tmp_path):
    p = tmp_path / "noise.log"
    return p.read_text() if p.exists() else ""


# --- the registry lint: a route that sends work names the file it builds ----

def _with_pr1329_routes():
    reg = json.load(open(REGISTRY, encoding="utf-8"))
    reg2 = copy.deepcopy(reg)
    row = next(r for r in reg2["producers"] if r["id"] == "alert-to-linear")
    # A copy: a test that edits a route must not edit the constant for the next one.
    row["routes"] = copy.deepcopy(PR1329_ROUTES) + row["routes"]
    return reg, reg2


def test_red_pr1329_routes_fail_the_lint_for_no_builds():
    reg, reg2 = _with_pr1329_routes()
    assert tp.lint(reg, ROOT) == []
    got = "\n".join(tp.lint(reg2, ROOT))
    for rid in ("reaper-disk-alarm", "dispatch-disk-hold"):
        assert f"route {rid}: a route with a consumer needs `builds`" in got, got


def test_a_route_whose_builds_file_is_missing_fails_the_lint():
    _, reg2 = _with_pr1329_routes()
    row = next(r for r in reg2["producers"] if r["id"] == "alert-to-linear")
    row["routes"][0]["builds"] = ["q-system/.q-system/scripts/worktree-reaper.py"]
    row["routes"][1]["builds"] = ["q-system/.q-system/scripts/no-such-file.py"]
    got = "\n".join(tp.lint(reg2, ROOT))
    assert "reaper-disk-alarm" not in got, got
    assert "dispatch-disk-hold: builds `q-system/.q-system/scripts/no-such-file.py` does not exist" in got, got


def test_runtime_refuses_a_route_with_a_consumer_and_no_builds(fake, tmp_path, monkeypatch):
    """A deployed copy whose registry skipped the lint still files nothing."""
    _, reg2 = _with_pr1329_routes()
    path = tmp_path / "ticket-producers.json"
    path.write_text(json.dumps(reg2))
    g = a2l._gate()
    g.REGISTRY = str(path)
    monkeypatch.setattr(a2l, "_gate", lambda: g)
    code, line = a2l.file_alert(REAPER, now=1000.0)
    assert fake.created == 0 and "no builder target" in line, line
    assert "route reaper-disk-alarm names a consumer but no `builds`" in _noise(tmp_path)


# --- the alert line: a machine condition is a log line ----------------------

@pytest.mark.parametrize("msg", list(MACHINE.values()), ids=list(MACHINE))
def test_a_machine_condition_files_no_ticket(msg, fake, tmp_path):
    code, line = a2l.file_alert(msg, now=1000.0)
    assert code == a2l.EXIT_OK and fake.created == 0, line
    assert "why (machine-condition)" in _noise(tmp_path), _noise(tmp_path)


def test_the_old_memory_gate_page_files_no_ticket(fake):
    """Measured: origin/main already refused this exact page as "not a failure
    (self-paced)" (its "resumes on its own when"), so 0 memory-gate tickets
    were filed in 14 days. The dispatcher now logs it instead
    (test-dispatch-fill-verdict.sh 3a); this pins the backstop for an old copy."""
    code, line = a2l.file_alert(MEMORY_GATE, now=1000.0)
    assert fake.created == 0, line


def test_an_alert_naming_no_builder_target_files_no_ticket(fake, tmp_path):
    code, line = a2l.file_alert(NO_TARGET, now=1000.0)
    assert fake.created == 0 and "refused (no builder target" in line, line
    assert "[no-builder]" in _noise(tmp_path)


@pytest.mark.parametrize("msg", [
    EXCEPTION,
    NO_TARGET + "; see q-system/.q-system/scripts/content-delivery-watch.py",
    NO_TARGET + " (launchd io.askconsulting.content-delivery-watch exit 1)",
], ids=["exception", "file", "launchd-job"])
def test_the_same_alert_naming_a_target_still_files(msg, fake):
    code, line = a2l.file_alert(msg, now=1000.0)
    assert fake.created == 1, line


def test_an_exempt_alert_files_without_a_target(fake):
    """A red main pages through every gate by decision (_BUDGET_EXEMPT)."""
    code, line = a2l.file_alert("[kipi-system] main is red on the full suite", now=1000.0)
    assert fake.created == 1, line


def test_dry_run_says_the_refusal(fake):
    assert "refused, opens no ticket (no builder target" in a2l.intake_decision(NO_TARGET, 1000.0)
    assert "machine-condition" in a2l.intake_decision(MACHINE["ASK-7140-usage-limit"], 1000.0)


def test_a_crash_in_the_builder_check_files_and_says_so(fake, monkeypatch, capsys):
    """PR #1405 review r1: an internal error is not a refusal. It files, loudly."""
    def boom(*a, **k):
        raise RuntimeError("builder gate unavailable")
    monkeypatch.setattr(a2l, "no_builder_target", boom)
    code, line = a2l.file_alert(NO_TARGET, now=1000.0)
    assert fake.created == 1, line
    assert "builder-target check failed (RuntimeError: builder gate unavailable)" in capsys.readouterr().err
