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


@pytest.fixture(autouse=True)
def _no_live_emitter_roots(tmp_path, monkeypatch):
    """The source search reads fleet repos; a test searches none. An empty list
    is no search at all; a list of roots none of which exists is a failed
    search, and that files (test_a_failed_emitter_search_files_and_says_so)."""
    monkeypatch.setenv("KIPI_EMITTER_ROOTS", "")
    a2l._source_cache.clear()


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


# PR #1405 second seat: fleet stop-pages name no path, and their emitter is the
# file a builder changes. Texts from each emitter's source line on origin/main.
FLEET_PAGES = {
    "critical-stall-alarm.py": ('critical-stall (ASK-7452): critical ticket ASK-7323 "DoR drafter has not '
                                'written a Definition of Ready" has had no move for 6h'),
    "kipi-dispatch.sh-stale": ("[kipi-system] kipi dispatch: paused -- this checkout is behind origin/main, "
                               "so it will not dispatch (it would run superseded control code and auto-merge "
                               "the result)."),
    "kipi-dispatch.sh-budget": ("[kipi-system] kipi dispatch: cannot compute its spend budget window, so it "
                                "refused to dispatch rather than run uncapped."),
    "pr-owner.py": ("[kipi-system] pr-owner: assafkip/kipi-system PR #1090 at 1a2b3c4d, decision hold: "
                    "the branch has local work"),
    "pr-review-agent.sh": ("[kipi-system] reviewer: PR #1405 released a nonblocking major on ASK-7789 and the "
                           "spillover capture FAILED. The finding is on the PR only; nothing queued it."),
}


@pytest.mark.parametrize("msg", list(FLEET_PAGES.values()), ids=list(FLEET_PAGES))
def test_a_fleet_stop_page_files_because_its_emitter_is_the_target(msg, fake):
    code, line = a2l.file_alert(msg, now=1000.0)
    assert fake.created == 1, line


def test_the_emitter_map_resolves_names_that_are_not_file_names():
    reg = json.load(open(REGISTRY, encoding="utf-8"))
    em = next(r for r in reg["producers"] if r["id"] == "alert-to-linear")["emitters"]
    assert a2l.emitter_target(FLEET_PAGES["pr-review-agent.sh"], em).endswith("pr-review-agent.sh")
    assert a2l.emitter_target(FLEET_PAGES["kipi-dispatch.sh-stale"], em) == "kipi-dispatch"
    assert a2l.emitter_target(NO_TARGET, em) == ""
    # A single word is a whole file name or nothing: "kipi" must not reach kipi-dispatch.
    assert a2l.emitter_target("[x] kipi: something odd", em) == ""


def test_an_emitter_entry_naming_no_file_fails_the_lint():
    reg = json.load(open(REGISTRY, encoding="utf-8"))
    reg2 = copy.deepcopy(reg)
    row = next(r for r in reg2["producers"] if r["id"] == "alert-to-linear")
    row["emitters"]["ghost"] = "q-system/.q-system/scripts/no-such-emitter.sh"
    assert "emitters[ghost] `q-system/.q-system/scripts/no-such-emitter.sh` does not exist" in "\n".join(tp.lint(reg2, ROOT))


# --- ASK-7789 r5: the emitter can live in any fleet repo -------------------
# The second seat's verifier replayed 250 real alert tickets: the r4 gate refused
# ASK-7106 (completed, 12 PRs attached) and ASK-6878 (merged PR #1095). Both
# lines are fixable work. ASK-7106's emitter is lessons-daily.sh, whose source
# holds the line's own words; ASK-6878 names a commit and a PR. The r4 rule only
# looked for a script NAMED like the detector, in this checkout, so every line
# raised by a consulting or chief script read as "no fleet script".
LESSONS_7106 = ("[unknown-project] Fleet learning (2026-12-15): 0 new lesson(s), propagate FAILED "
                "· propagation FAILED, see log")
LESSONS_6878 = ("[kipi-system] 121 lessons from auto/lessons-20261205-e029c5e8 were never merged: PR #1011 "
                "was closed by pr-owner on 2026-12-07 for red validate, the branch was deleted 2026-12-11 to "
                "unhold distilling, and the 2026-12-11 rerun distilled 0 new. Commit e029c5e8 is still in the "
                "kipi-system object store. Recover: new branch from e029c5e8 rebased on main, fix whatever "
                "made validate red, merge.")
# ASK-7381, a consulting emitter (gtm/cloud-brain/ops/delivery_watch_run.py prints it).
CONSULTING_7381 = NO_TARGET
# Real lines whose words no fleet script holds and that name nothing: ASK-7146
# (the bare "--help" a caller sent) and ASK-7487 (a chief brief header).
NOTHING = {"ASK-7146": "--help", "ASK-7487": "chief-bot:gates.brief: Sun 20 Dec"}


@pytest.fixture
def roots(tmp_path, monkeypatch):
    """A fleet of two fixture repos; never the live ones."""
    a = tmp_path / "skel" / "q-system" / ".q-system" / "scripts"
    b = tmp_path / "consulting" / "gtm" / "cloud-brain" / "ops"
    a.mkdir(parents=True); b.mkdir(parents=True)
    # The emitters' own source lines, copied from each repo.
    (a / "lessons-daily.sh").write_text(
        'MSG="Fleet learning ($(date +%Y-%m-%d)): ${PUB} new lesson(s), ${PROP_TXT}"\n')
    (b / "delivery_watch_run.py").write_text(
        'line = f"content delivery watcher: {why}"\n')
    # A test file holding the words must not count: tests are not emitters.
    (b / "test_quiet.py").write_text('X = "Sun 20 Dec"\n')
    import subprocess
    for repo in (tmp_path / "skel", tmp_path / "consulting"):
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    monkeypatch.setenv("KIPI_EMITTER_ROOTS", os.pathsep.join([str(tmp_path / "skel"), str(tmp_path / "consulting")]))
    a2l._source_cache.clear()
    return tmp_path


@pytest.mark.parametrize("msg", [LESSONS_7106, CONSULTING_7381], ids=["ASK-7106", "ASK-7381"])
def test_a_line_whose_words_a_fleet_script_holds_files(msg, roots, fake):
    code, line = a2l.file_alert(msg, now=1000.0)
    assert fake.created == 1, line


# ASK-7827, open: chief prints the fix command in the line.
CHIEF_7827 = ("chief-bot:accountant.chief-alert:eb36b196: agent accountant: run refused, settings keys "
              "probe-cli never measured: ['hooks.UserPromptSubmit']. Fix: python3 -m chief.agent probe-cli, "
              "then python3 -m chief.agent probe-sandbox")


@pytest.mark.parametrize("msg,sig", [(LESSONS_6878, "git object"), (CHIEF_7827, "command")],
                         ids=["ASK-6878-commit-pr", "ASK-7827-command"])
def test_a_line_naming_a_git_object_or_a_command_files(msg, sig, roots, fake):
    assert sig in a2l.builder_targets(msg)
    code, line = a2l.file_alert(msg, now=1000.0)
    assert fake.created == 1, line


@pytest.mark.parametrize("msg", ["[x] job ran: sha e029c5e8 checked", "[x] see PR #1011 for it"])
def test_each_git_object_form_alone_is_a_target(msg):
    assert "git object" in a2l.builder_targets(msg)


def test_a_bare_hex_word_is_not_a_git_object():
    assert "git object" not in a2l.builder_targets("[x] key deadbeef12 rotated")


@pytest.mark.parametrize("tid", list(NOTHING), ids=list(NOTHING))
def test_a_line_no_fleet_script_holds_and_naming_nothing_is_refused(tid, roots, fake, tmp_path):
    code, line = a2l.file_alert(NOTHING[tid], now=1000.0)
    assert fake.created == 0 and "refused (no builder target" in line, line


def test_source_emitter_names_the_script_and_skips_tests(roots):
    assert a2l.source_emitter(LESSONS_7106).endswith("lessons-daily.sh")
    assert a2l.source_emitter(CONSULTING_7381).endswith("delivery_watch_run.py")
    assert a2l.source_emitter(NOTHING["ASK-7487"]) == ""


def test_two_short_words_are_not_a_phrase(roots):
    """A 2-word run under 14 characters ("new lesson") is too common to name an emitter."""
    assert a2l._source_phrases("[x] new lesson: ok") == []
    assert a2l._source_phrases(LESSONS_7106)[0] == "Fleet learning"


def test_the_emitter_roots_default_to_the_fleet_repos(monkeypatch, tmp_path):
    monkeypatch.delenv("KIPI_EMITTER_ROOTS", raising=False)
    reg = tmp_path / "reg.json"
    reg.write_text(json.dumps({"skeleton": {"path": str(tmp_path / "s")},
                               "instances": [{"name": "c", "path": str(tmp_path / "c")}]}))
    monkeypatch.setenv("KIPI_INSTANCE_REGISTRY", str(reg))
    monkeypatch.setenv("KIPI_ALERT_REPO_PATH", str(tmp_path / "r"))
    got = a2l._emitter_roots(["~/x-extra"])
    for want in (str(tmp_path / "s"), str(tmp_path / "c"), str(tmp_path / "r"), os.path.expanduser("~/x-extra"), a2l._ROOT):
        assert want in got, got


# --- r5: one real line per machine-condition phrase ------------------------
# Each line matches ONE alternative of the route, so deleting that alternative
# turns this test red (the r4 suite let 8 of 12 go). The phrases with no real
# line in the 14 days of tickets and logs were removed from the route instead:
# memory pressure, network down/unreachable, could not resolve host (last seen
# 2026-11-29), is unreachable or auth expired (never fired). load average was
# removed too: its 9 real tickets (ASK-7205, 7206, 7300, 7152 ...) were code
# defects measured under load, so the phrase would refuse buildable work.
PHRASE_LINES = {
    "short of memory": MACHINE["memory-words"],  # the dispatch page minus its self-paced clause
    "credit balance is too low": ("[kipi-system] key 1 $0.00 (refused by the API on 2026-12-12, HTTP 400, "
                                  "'credit balance is too low'; ledger estimate $40.77)"),  # ASK-6940, its clause
    "credit read as exhausted": ("[kipi-system] kipi dispatch: every known API key's credit read as exhausted, "
                                 "so the fleet is paused. It re-probes once at the start of the next budget day "
                                 "and the first success resumes it. Nothing buys credit. Do: nothing, or check "
                                 "`fleet_api_key.py status`."),  # ASK-6695
    "fleet API paused since": "[consulting] fleet API paused since 2026-12-06 (5 days): key 1 $0",  # ASK-6898, its head
    "hit your usage limit": MACHINE["ASK-7140-usage-limit"],
    "fleet key door refused": MACHINE["ASK-7061-key-door"],
    "could not reach the n8n API": MACHINE["ASK-6755-outage"],
    # PR #1416 verifier: real plan-limit and network lines r5 still filed.
    # ASK-7391, cancelled by the fleet's own triage as an environmental quota.
    "hit your weekly limit": ("[kipi-system] kipi worker: dispatch HALTED, the runner itself is unavailable "
                              "(You've hit your weekly limit (the rest of the line is in the worker log, not "
                              "copied here)). ASK-7390 was not attempted and neither were 0 issue(s) behind "
                              "it -- one machine-wide condition, not one fault per issue. No attempts were "
                              "charged. Nothing to fix per issue; the loop resumes on its own when the runner "
                              "is available."),
    # ASK-7383, cancelled the same way.
    "subscription unavailable under cron": ("[unknown-project] Daily podcast: Claude subscription unavailable "
                                            "under cron (session limit / auth). Skipping this run; the "
                                            "catch-up job retries. NOT billing the API."),
    # linear-worker.sh line 1924 as kipi work logged it, 2026-09-05.
    "INFRA: linear unreachable": ("infra error from kipi work: 2026-09-05T14:08:38Z INFRA: linear unreachable "
                                  "(The read operation timed out). Not counted against any issue."),
}
# pr-review-agent.sh exit 9 as logged 2026-09-25: same phrase as ASK-7391.
REVIEWER_WEEKLY = ("the claude reviewer's runner is unavailable (You've hit your weekly limit · resets 7am "
                   "(America/Los_Angeles)); no review, no status. Exit 9.")


def _alternatives():
    import re as _re
    reg = json.load(open(REGISTRY, encoding="utf-8"))
    pat = reg["route_patterns"]["machine-condition"]
    body = pat[len("\\b(?:"):-1]
    return [p for p in body.split("|")], _re


def test_every_route_phrase_has_a_real_line_and_no_other():
    alts, _re = _alternatives()
    assert len(alts) == len(PHRASE_LINES), alts
    for phrase, line in PHRASE_LINES.items():
        hits = [a for a in alts if _re.search(a, line, _re.I)]
        assert len(hits) == 1, (phrase, hits)


@pytest.mark.parametrize("phrase", list(PHRASE_LINES), ids=list(PHRASE_LINES))
def test_each_real_machine_line_files_no_ticket(phrase, fake, tmp_path):
    code, line = a2l.file_alert(PHRASE_LINES[phrase], now=1000.0)
    assert fake.created == 0, line
    assert "machine-condition" in _noise(tmp_path), (phrase, _noise(tmp_path))


@pytest.mark.parametrize("line", [
    # ASK-7205 / ASK-7300 shapes: a code defect seen under load still files.
    "[kipi-system] verify.sh test copies outlive their commit and pile up (load average 434 to 442)",
], ids=["load-average-defect"])
def test_load_average_is_not_a_machine_condition(line, fake):
    code, out = a2l.file_alert(line, now=1000.0)
    assert fake.created == 1, out


# --- r5: the survivors the verifier named -----------------------------------
# kipi worker emitter: ASK-6701 (repo identity matches no project) names no file;
# its emitter is linear-worker.sh by the registry's map, no file spells "kipi worker".
KIPI_WORKER_6701 = ("[ask6627-skel-remote] kipi worker: repo identity 'ask6627-skel-remote' matches no "
                    "Linear project, so the queue reads empty and NO work can ever be picked. Do: set "
                    "KIPI_LINEAR_PROJECT in the worker's environment, or rename the project to match the checkout.")
# usage-breaker: no real UNMETERED page in 14 days; this is the source line of
# plugins/kipi-core/voiceloop/usage_breaker.py rendered with its WINDOW_DAYS and
# the one bot in ~/.config/kipi/usage-breaker.json (second-seat minor on r4).
USAGE_BREAKER = ("[kipi-system] usage-breaker: worker is UNMETERED -- no usage rows in the 7-day window ending "
                 "2026-12-21, so its brake can never fire. Wire it into the usage ledger (ASK-2008) or stop "
                 "checking it.")


@pytest.mark.parametrize("msg", [KIPI_WORKER_6701, USAGE_BREAKER], ids=["kipi-worker", "usage-breaker"])
def test_an_emitter_known_only_by_the_map_files(msg, fake):
    code, line = a2l.file_alert(msg, now=1000.0)
    assert fake.created == 1, line


def test_the_map_needs_a_whole_name_not_a_prefix():
    """N16: "reviewer" must not claim a "reviewerbot" detector."""
    em = {"reviewer": "q-system/.q-system/scripts/pr-review-agent.sh"}
    assert a2l.emitter_target("[x] reviewerbot: odd", em) == ""
    assert a2l.emitter_target("[x] reviewer: odd", em).endswith("pr-review-agent.sh")


def test_a_row_that_does_not_build_from_the_message_is_not_judged(monkeypatch):
    """N9: only the alert row's `builds: named-in-message` is judged here."""
    g = a2l._gate()
    real = g.route
    monkeypatch.setattr(g, "route", lambda *a, **k: {**real(*a, **k), "builds": None})
    monkeypatch.setattr(a2l, "_gate", lambda: g)
    assert a2l.no_builder_target(NOTHING["ASK-7146"]) == ""


def test_a_matched_route_with_builds_is_not_refused(monkeypatch, tmp_path):
    """G3: a route that names a consumer AND its `builds` file passes at runtime."""
    reg, reg2 = _with_pr1329_routes()
    row = next(r for r in reg2["producers"] if r["id"] == "alert-to-linear")
    row["routes"][0]["builds"] = ["q-system/.q-system/scripts/worktree-reaper.py"]
    p = tmp_path / "reg.json"
    p.write_text(json.dumps(reg2))
    g = a2l._gate()
    real = g.route
    monkeypatch.setattr(g, "route", lambda caller, text, path=None: real(caller, text, str(p)))
    monkeypatch.setattr(a2l, "_gate", lambda: g)
    assert a2l.no_builder_target(REAPER) == ""


def test_the_alert_row_searches_chief_for_emitters():
    """chief has no registry row, and its bots raise chief-bot: alerts."""
    r = a2l._gate().route(os.path.join(SCRIPTS, "alert-to-linear.py"), "x")
    assert "~/projects/chief" in (r.get("emitter_repos") or []), r


def test_a_test_file_holding_the_words_is_not_an_emitter(tmp_path, monkeypatch):
    import subprocess
    repo = tmp_path / "only-tests"
    (repo / "tests").mkdir(parents=True)
    (repo / "tests" / "test_watch.py").write_text('LINE = "content delivery watcher: x"\n')
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    monkeypatch.setenv("KIPI_EMITTER_ROOTS", str(repo))
    a2l._source_cache.clear()
    assert a2l.source_emitter(CONSULTING_7381) == ""


# --- PR #1416: the verifier's false admissions and mutant gaps ---------------
# Every line below is copied from the Linear ticket or log named beside it.

def test_the_reviewer_weekly_limit_line_files_no_ticket(fake, tmp_path):
    code, line = a2l.file_alert(REVIEWER_WEEKLY, now=1000.0)
    assert fake.created == 0, line
    assert "machine-condition" in _noise(tmp_path), _noise(tmp_path)


# ASK-7478 (chief-jobs, open): a job that never wrote a receipt is a code path a
# builder fixes, and the word "limit" is in it. J9: a bare "limit" must not refuse.
LIFEGUARD_7478 = ("Lifeguard: chief mail_triage (every 15m) has never written a receipt; the limit "
                  "is 45 minutes.")


def test_a_buildable_line_with_the_word_limit_still_files(fake):
    code, line = a2l.file_alert(LIFEGUARD_7478, now=1000.0)
    assert fake.created == 1, line


# A real git line from the reviewer's log: the URL is the only "path" in it.
GIT_FATAL = ("fatal: unable to access 'https://github.com/assafkip/kipi-system.git/': Recv failure: "
             "Connection reset by peer")


def test_a_url_is_not_a_file_a_builder_changes(fake):
    """BT5: a remote's URL names no fleet file."""
    assert a2l.builder_targets(GIT_FATAL) == []
    code, line = a2l.file_alert(GIT_FATAL, now=1000.0)
    assert fake.created == 0 and "refused (no builder target" in line, line


def test_the_word_pr_alone_is_not_a_git_object():
    """BT8: ASK-6694 says "no PR"; only "PR #n" names one."""
    assert "git object" not in a2l.builder_targets("[kipi-system] converge ASK-3194: stopped, no PR after round 1")


def test_a_lower_case_error_word_is_not_an_exception():
    """BT9: ASK-6898 quotes an HTTP error type, not a raised exception."""
    msg = ("[consulting] fleet API paused since 2026-12-06 (5 days): key 1 $0 (HTTP 400 invalid_request_error "
           "'credit balance is too low' on a direct probe 2026-12-11; ledger estimate $40.77 was wrong)")
    assert "exception" not in a2l.builder_targets(msg)


def test_python_running_a_file_is_not_a_fleet_command():
    """BT10: ASK-6939 runs a script by path; only `python3 -m <module>` is the command signal."""
    msg = ("[unknown-project] Daily podcast video 2026-12-12 HELD by the voice gate, not sent: refused: daily "
           "video 2026-12-12: verify refused: hard row(s) fired: figure-unsourced: figure(s) not found in the "
           "source this post came from: 00, 19. Next: A hard row fired; fix the copy (the kept stories), then "
           "run: python3 gtm/scripts/podcast/daily_video.py run --date 2026-12-12")
    assert "command" not in a2l.builder_targets(msg)


def _repo(tmp_path, monkeypatch, files):
    import subprocess
    repo = tmp_path / "fleet-repo"
    for rel, text in files.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    monkeypatch.setenv("KIPI_EMITTER_ROOTS", str(repo))
    a2l._source_cache.clear()
    return repo


@pytest.mark.parametrize("rel", ["ops/fixtures/lines.py", "docs/notes.md"], ids=["SE3-fixture", "SE4-not-code"])
def test_a_fixture_or_a_document_quoting_the_line_is_not_an_emitter(rel, tmp_path, monkeypatch, fake):
    """A fixture copies the line and a .md quotes it; neither raised it."""
    _repo(tmp_path, monkeypatch, {rel: f'LINE = "{CONSULTING_7381}"\n'})
    assert a2l.source_emitter(CONSULTING_7381) == ""
    code, line = a2l.file_alert(CONSULTING_7381, now=1000.0)
    assert fake.created == 0, line


# ASK-7106 ended in merged PR #1232; ASK-7381 is the same shape through a timeout.
@pytest.mark.parametrize("how", ["no-root-exists", "timeout"])
def test_a_failed_emitter_search_files_and_says_so(how, tmp_path, monkeypatch, fake, capsys):
    """SE10: a search that could not run is not "no emitter". It files, on stderr."""
    import subprocess
    if how == "no-root-exists":
        monkeypatch.setenv("KIPI_EMITTER_ROOTS", "/nonexistent-root")
        a2l._source_cache.clear()
    else:
        _repo(tmp_path, monkeypatch, {"ops/x.py": "pass\n"})

        def slow(*a, **k):
            raise subprocess.TimeoutExpired(a[0] if a else "git", 10)
        monkeypatch.setattr(a2l.subprocess, "run", slow)
    code, line = a2l.file_alert(LESSONS_7106, now=1000.0)
    assert fake.created == 1, line
    assert "emitter search failed" in capsys.readouterr().err


def test_a_clean_search_with_no_hit_still_refuses(tmp_path, monkeypatch, fake, capsys):
    """The other direction: a search that ran and found nothing is no emitter."""
    _repo(tmp_path, monkeypatch, {"ops/x.py": "pass\n"})
    assert a2l._source_phrases(NO_TARGET), "the line must have words to search"
    code, line = a2l.file_alert(NO_TARGET, now=1000.0)
    assert fake.created == 0 and "refused (no builder target" in line, line
    assert "emitter search failed" not in capsys.readouterr().err


# ASK-7526 (stall-sweep), as filed.
STALL_7526 = ("[kipi-system] stall-sweep: assafkip/ASK_AI_consultant PR #1034 (https://github.com/assafkip/"
              "ASK_AI_consultant/pull/1034) is stuck: no commit, review or check run in 24h, and no lane marker "
              "or live worker run on ASK-7109; neither review-redrive.py nor cap-ladder.py selects it.")


def test_phrases_come_from_the_line_head_without_its_instance_prefix():
    """SP6: the [instance] prefix is the notifier's, so the 160-character head
    starts after it. SP4: words past the head are not searched."""
    assert a2l._source_phrases(STALL_7526) == ["review or check run in"]


def test_words_past_the_head_do_not_name_an_emitter(tmp_path, monkeypatch):
    """SP4: a script holding only a phrase from past character 160 did not raise the line."""
    _repo(tmp_path, monkeypatch, {"ops/other.py": 'X = "and no lane marker or live worker run on"\n'})
    assert a2l.source_emitter(STALL_7526) == ""


def test_every_head_phrase_is_searched(tmp_path, monkeypatch):
    """SP5: ASK-7407 (ci-redrive); the emitter here holds the line's second phrase only."""
    msg = ("[kipi-system] ci-redrive: ASK-7322 PR #1274 is still red on validate after the machine tier. "
           "What the machine tried: it handed ASK-7322 back to sana once for this failure; no new commit has "
           "landed on the branch since, so it stopped rather than hand back an unchanged tree.")
    _repo(tmp_path, monkeypatch, {"ops/redrive.py": 'say("What the machine tried: ...")\n'})
    assert a2l.source_emitter(msg).endswith("redrive.py")


def _alert_emitters():
    reg = json.load(open(REGISTRY, encoding="utf-8"))
    return next(r for r in reg["producers"] if r["id"] == "alert-to-linear")["emitters"]


# ASK-7774 ended in merged PR #1383; its detector is the script's exact name.
CAP_7774 = ("cap-ladder: the linear-identity pre-commit check refused commits on 12 tickets in 24h; fix the "
            "shared check, not the tickets")


def test_a_detector_spelling_a_script_exactly_files(fake):
    """ET6: cap-ladder.py has no longer cap-ladder-* sibling, so only the exact stem finds it."""
    assert a2l.emitter_target(CAP_7774, _alert_emitters()) == "cap-ladder"
    code, line = a2l.file_alert(CAP_7774, now=1000.0)
    assert fake.created == 1, line


def test_a_stem_prefix_stops_at_a_hyphen():
    """ET10: ASK-7854's title; "kipi-update-sh" must not claim kipi-update-shipped-blobs."""
    title = "kipi-update.sh leak-gate verdict check races under pipefail (printf | grep -q, line 1336)"
    assert a2l.emitter_target(title, _alert_emitters()) == "kipi-update"


def test_the_worker_detector_is_the_worker_script():
    """J12: ASK-7136, raised by linear-worker.sh as "worker:"."""
    msg = ("[kipi-system] worker: ASK-7135 PR #544 is NOT armed -- it goes green and sits there forever. "
           "Needs a human: gh pr merge --auto --squash 544")
    assert a2l.emitter_target(msg, _alert_emitters()).endswith("linear-worker.sh")


def test_one_missing_root_among_readable_ones_does_not_open_the_gate(tmp_path, monkeypatch, fake):
    """A registry row whose checkout moved is skipped; the readable repos decide."""
    repo = _repo(tmp_path, monkeypatch, {"ops/x.py": "pass\n"})
    monkeypatch.setenv("KIPI_EMITTER_ROOTS", os.pathsep.join(["/nonexistent-root", str(repo)]))
    a2l._source_cache.clear()
    code, line = a2l.file_alert(NO_TARGET, now=1000.0)
    assert fake.created == 0 and "refused (no builder target" in line, line


# --- a named defect outranks machine words (ASK-7789 intake lane, 2026-12-22) ---
# The two lines are the PR 1416 verifier's probes (seat-results, finding "Machine
# words outrank a named code path"): each carries machine words AND a failing
# function in a named script. Main refused both. The negatives are the real
# machine lines above plus ASK-6898, whose snake_case word is an API error code.
PROBE_USAGE_LIMIT = ("[kipi-system] kipi worker: the second runner (Codex) is unavailable (Codex "
                     "unavailable (You've hit your usage limit)); the Opus stand-in did not finish it "
                     "either: token-guard.py check_edit_spiral refused Edit on linear-worker.sh")
PROBE_DISK = ("[kipi-system] worktree-reaper: reaper_keep() reads a merged branch as unmerged; free "
              "disk is 12 GB and falling. Fix reaper_keep in worktree-reaper.py")
ASK_6898 = ("[consulting] fleet API paused since 2026-12-06 (5 days): key 1 $0 (HTTP 400 "
            "invalid_request_error 'credit balance is too low' on a direct probe 2026-12-11; ledger "
            "estimate $40.77 was wrong)")
# Real, from ~/.config/kipi/linear-worker.log 2026-12-21: the worker's full line with
# the stand-in's reason kept (the filed copy drops it; that is linear-worker.sh's).
WORKER_SPIRAL = ("[kipi-system] kipi worker: the second runner (Codex) is unavailable (Codex unavailable "
                 "(ERROR: You've hit your usage limit. Upgrade to Pro (https://chatgpt.com/explore/pro), "
                 "visit https://chatgpt.com/codex/se); the Opus stand-in did not finish it either: Edit "
                 "tool refused by claude-hook-bridge token-guard check_edit_spiral on "
                 "q-system/.q-system/scripts/test/test-dispatch-api-key-gate.sh: '2 earlier edit "
                 "attempts ... were not recorded as applied'.)")
# Real, same log: a guard refusing repeated calls names no function. It stays refused.
WORKER_REPEAT = ("[kipi-system] kipi worker: the second runner (Codex) is unavailable (Codex unavailable "
                 "(ERROR: You've hit your usage limit. Upgrade to Pro (https://chatgpt.com/explore/pro), "
                 "visit https://chatgpt.com/codex/se); the Opus stand-in did not finish it either: "
                 "Read/Edit on q-system/.q-system/scripts/test/test_review_compare.py after repeated "
                 "calls is refused by the claude-hook-bridge token-guard.)")
_gate = _load("exec_ticket_gate_defect", os.path.join(SCRIPTS, "exec_ticket_gate.py"))


@pytest.mark.parametrize("msg,route", [(WORKER_SPIRAL, "machine-condition"),
                                       (PROBE_USAGE_LIMIT, "machine-condition"), (PROBE_DISK, "disk-low")],
                         ids=["worker-real", "usage-limit", "disk"])
def test_a_named_defect_files_whatever_machine_words_it_carries(msg, route, fake):
    """Red on main: both refused, as machine-condition and disk-low."""
    assert a2l.no_consumer(msg) == "", a2l.no_consumer(msg)
    code, line = a2l.file_alert(msg, now=1000.0)
    assert fake.created == 1, line


@pytest.mark.parametrize("msg", list(MACHINE.values()) + [REAPER, MEMORY_GATE, ASK_6898, WORKER_REPEAT],
                         ids=list(MACHINE) + ["reaper-disk", "memory-gate", "ASK-6898", "worker-repeat"])
def test_no_real_machine_line_names_a_defect(msg):
    assert not _gate.names_defect(msg), msg
    assert a2l.no_consumer(msg), msg


# Each is machine-only: a real condition phrase, a status code beside a verb, and a
# script name. The code word (from ASK-6898's real line and the API's own error
# types) read as a failing function, so all four filed (verifier probe, 2026-12-22).
STATUS_CODE_LINES = [
    "[kipi-system] linear-worker.sh failed with invalid_request_error: credit balance is too low",
    "[kipi-system] rate_limit_error fails pr-review-agent.sh: You've hit your usage limit",
    "[kipi-system] fleet-run.sh: insufficient_quota errors; fleet API paused since 2026-12-06",
    "[kipi-system] converge.sh crashed on rate_limit_exceeded, You've hit your weekly limit",
]


@pytest.mark.parametrize("msg", STATUS_CODE_LINES, ids=["invalid-request", "rate-limit", "quota", "exceeded"])
def test_a_status_code_is_not_a_failing_function(msg):
    assert not _gate.names_defect(msg), msg
    assert a2l.no_consumer(msg), msg


def test_a_function_named_like_a_status_code_still_counts_with_parens():
    assert _gate.names_defect("model_gate.py: check_rate_limit() returns True on an empty ledger")


def test_only_a_script_file_makes_a_defect_line():
    """Mutant: any extension counts. A log or a state file is not a code path."""
    for name in ("worktree-reaper.log", "queue-depth.json", "state.jsonl"):
        assert not _gate.names_defect(f"reaper_keep() failed, see {name}; free disk is 9 GB"), name


def test_a_file_name_is_not_a_function():
    """Mutant: the lookahead dropped, so job_state in job_state.json is a function."""
    for name in ("job_state.json", "job_state/today", "free_disk-log"):
        assert not _gate.names_defect(f"worktree-reaper.py failed on {name}; free disk is 9 GB"), name


# The real line of the six closed CLAUDE.md tickets (one shape), then dirty-overlap and staged.
_DIRTY = ("[kipi-system] checkout-follow dirty for kipi-system (/Users/x/projects/kipi-system): 1 behind "
          "origin/main, not moved: tracked changes outside allow_dirty, so something writes inside this run "
          "checkout: CLAUDE.md")
_OVERLAP = ("[kipi-system] checkout-follow dirty-overlap for an-instance (/Users/x/projects/i): 1 behind "
            "origin/main, not merged: the merge changes 1 path(s) with uncommitted edits here: config/plan.json")
_STAGED = ("[kipi-system] checkout-follow staged for an-instance (/Users/x/projects/i): 64 behind origin/main, "
           "not merged: the index has staged changes git merge refuses on: pipeline/alert.py")
_CONFLICT = ("[kipi-system] checkout-follow conflict for an-instance (/Users/x/projects/i): 9 behind "
             "origin/main, not merged: local commits conflict with it in 1 path(s): plugins/kipi-core/scope.py")


@pytest.mark.parametrize("msg", [_DIRTY, _OVERLAP, _STAGED], ids=["dirty", "dirty-overlap", "staged"])
def test_uncommitted_edits_in_a_run_checkout_open_no_ticket(msg, fake):
    code, line = a2l.file_alert(msg, now=1000.0)
    assert code == a2l.EXIT_OK and fake.created == 0 and "refused" in line, line


def test_a_local_commit_conflict_still_files():
    assert a2l.no_consumer(_CONFLICT) == ""


def test_the_function_must_be_the_one_failing():
    """A function named next to no failure verb is not a defect report."""
    assert not _gate.names_defect("worktree-reaper.py: reaper_keep kept 12 trees; free disk is 9 GB")
    # The verb must sit next to the function, not anywhere in the line.
    assert not _gate.names_defect("reaper_keep ran on 12 trees in worktree-reaper.py; later the "
                                  "disk sweep step for the night failed")
    assert not _gate.names_defect("worktree-reaper.py: the sweep failed at 03:00 and the floor held "
                                  "the run until morning, then reaper_keep kept 12 trees")
    # A failure verb with no script named is not one either.
    assert not _gate.names_defect("reaper_keep() reads a merged branch as unmerged; free disk is 9 GB")


def test_a_stopped_route_without_the_flag_still_refuses(tmp_path):
    """Only a route that says yields_to_defect steps aside (spillover's run-time
    split has no consumer on purpose and must keep refusing)."""
    reg = json.load(open(REGISTRY, encoding="utf-8"))
    for row in reg["producers"]:
        for rt in row.get("routes") or []:
            rt.pop("yields_to_defect", None)
    p = tmp_path / "ticket-producers.json"
    p.write_text(json.dumps(reg), encoding="utf-8")
    r = _gate.route(os.path.join(SCRIPTS, "alert-to-linear.py"), PROBE_DISK, str(p))
    assert r["route"] == "disk-low" and r["consumer"] is None, r
    live = _gate.route(os.path.join(SCRIPTS, "alert-to-linear.py"), PROBE_DISK)
    assert live.get("route") != "disk-low", live
