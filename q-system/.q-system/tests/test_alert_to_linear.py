#!/usr/bin/env python3
"""Pins alert-to-linear.py: the flood collapses, and a test can never file live.

Every message string below is a REAL line copied out of #general on 2026-08-10,
the day the founder said "I dont want to see any of these." The fixtures are the
evidence, not an invention -- an invented fixture would let the dedup pass here
and still flood Linear on the first real run.
"""
import importlib.util
import datetime
import json
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ticket_decision_double import every_line_files  # noqa: E402

SCRIPTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts")


def _load():
    path = os.path.join(SCRIPTS, "alert-to-linear.py")
    spec = importlib.util.spec_from_file_location("alert_to_linear", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


mod = _load()


# --- the 51 auto-commit messages are ONE alert -------------------------------

AUTOCOMMIT = [
    "[consulting] auto-commit left 3 file(s) uncommitted in consulting: .prd-os/issues/lane-h-presented-is-not-contacted.md, .prd-os/judgments-tip.json, q-consult/pipeline/tests/test_hiring_harvest.py [2026-08-10 14:06:41 PDT]",
    "[consulting] auto-commit left 2 file(s) uncommitted in consulting: .prd-os/issues/lane-h-presented-is-not-contacted.md, .prd-os/judgments-tip.json [2026-08-10 13:45:18 PDT]",
    "[consulting] auto-commit left 6 file(s) uncommitted in consulting: .prd-os/issues/lane-h-presented-is-not-contacted.md, .prd-os/judgments-tip.json, q-consult/pipeline/apify_sync.py (+3 more) [2026-08-10 13:44:41 PDT]",
    "[consulting] auto-commit left 9 file(s) uncommitted in consulting: .prd-os/issues/lane-h-presented-is-not-contacted.md, .prd-os/judgments-tip.json, q-consult/.q-system/apify-rules.md (+6 more) [2026-08-10 12:35:45 PDT]",
]

# The home directory is a PLACEHOLDER, and it has to stay one. This repo is
# public, and validate-separation.py's full skeleton sweep fails on the founder's
# real home prefix appearing anywhere under q-system/. What these two strings
# need to exercise is the SHAPE -- two path-shaped tokens that differ only by
# timestamp -- because fingerprint() scrubs any `\S*/\S*` token before hashing.
# The real username was never load-bearing; it was just what got pasted in.
#
# This comment does not spell that prefix out, and that is the point: the first
# version of it did, so the comment explaining the ban tripped the ban. A text
# rule that scans comments as well as code has to be written about the data
# class, never with a sample of the data.
CARVEOUT = [
    "[cole-gtm] Daily X tool post (2026-07-17): CARVE-OUT ACTIVE: /Users/founder/.config/kipi/cole.OFF is ON (the fleet is paused) but /Users/founder/.config/kipi/podcast-social.ON opts THIS lane back in. [2026-08-10 14:05:24 PDT]",
    "[cole-gtm] Daily X tool post (2026-07-17): CARVE-OUT ACTIVE: /Users/founder/.config/kipi/cole.OFF is ON (the fleet is paused) but /Users/founder/.config/kipi/podcast-social.ON opts THIS lane back in. [2026-08-10 13:48:02 PDT]",
]


def test_every_autocommit_message_shares_one_fingerprint():
    """51 tickets would be the same defect with a worse surface."""
    prints = {mod.fingerprint(m) for m in AUTOCOMMIT}
    assert len(prints) == 1, f"auto-commit split into {len(prints)} tickets"


def test_every_carveout_message_shares_one_fingerprint():
    prints = {mod.fingerprint(m) for m in CARVEOUT}
    assert len(prints) == 1, f"carve-out split into {len(prints)} tickets"


def test_different_alerts_do_not_collapse_together():
    """The negative self-test. A fingerprint that maps everything to one bucket
    would pass both tests above and silently swallow every real alert."""
    distinct = [
        AUTOCOMMIT[0],
        CARVEOUT[0],
        "[ask-317] SECURITY: unsanctioned .claude/ change -- 2 modified, 4 added, 0 removed",
        "[/] Meeting loop could not run: NOTION_TOKEN_ASK is not in the launchd environment.",
        "[example_instance] repo sync BLOCKED: /path/to/repo is not a git repo",
    ]
    prints = {mod.fingerprint(m) for m in distinct}
    assert len(prints) == len(distinct), "distinct alerts collapsed into one ticket"


def test_security_alerts_naming_different_files_stay_one_ticket():
    """Same condition, different file list -> still one ticket."""
    a = "[ask-317] SECURITY: q-system/.q-system/scripts/claude-integrity-tripwire.py was deleted; restored from git"
    b = "[ask-317] SECURITY: q-system/.q-system/scripts/claude-path-write-guard.py was deleted; restored from git"
    assert mod.fingerprint(a) == mod.fingerprint(b)


# --- ASK-6972: a rollup alert's job list is a value, not its identity ---------
#
# Verbatim from the Linear tickets each one opened (home prefix and client name replaced with
# placeholders, see CARVEOUT above). Job names are WORDS, so the number/path/sha
# scrub left them in and every run with a different job set hashed new: 50 watchdog
# and 15 fleet tickets in 30 days, one per run, each closed by hand.
WATCHDOG_6932 = "[kipi-system] launchd watchdog: 23 job issue(s) -- com.alice.account-procurement-sweep (installed but NOT running), com.alice.aistudio-malware-pass (installed but NOT running), com.alice.cua-leads-sweep (installed but NOT running), com.ask.client-a-delivery-check (installed but NOT running), com.ask.client-a-header-contract (installed but NOT running), com.ask.client-a-parser-watchdog (installed but NOT running), com.ask.client-a-report-sync-bluepeak (exit 1), com.ask.client-a-unknown-values (installed but NOT running), com.chief.respond (exit 3), com.kipi.d35-resume (installed but NOT running), com.kipi.fractional-cxo.bolt-on-discovery (installed but NOT running), com.kipi.fractional-cxo.opp-scan (installed but NOT running), com.kipi.linear-alert-triage (exit 1), com.kipi.linear-route-decide (exit 9), com.kipi.sent-mail-audit (exit 2), com.kipi.stall-sweep (exit 1), com.kipi.ticket-watch (exit 1), io.askconsulting.ask-crm-morning-refresh (exit 1), io.askconsulting.ask-reddit-hourly (exit 2), io.askconsulting.podcast-delivery-watch (exit 1), io.askconsulting.podcast-social-deadman (exit 3), com.learned. (2 installed job(s) in a family neither watched nor denylisted), homebrew.mxcl. (1 installed job(s) in a family neither watched nor denylisted)"
WATCHDOG_6946 = "[kipi-system] launchd watchdog: 22 job issue(s) -- com.alice.account-procurement-sweep (installed but NOT running), com.alice.aistudio-malware-pass (installed but NOT running), com.alice.cua-leads-sweep (installed but NOT running), com.ask.client-a-delivery-check (installed but NOT running), com.ask.client-a-header-contract (installed but NOT running), com.ask.client-a-parser-watchdog (installed but NOT running), com.ask.client-a-report-sync-bluepeak (exit 1), com.ask.client-a-unknown-values (installed but NOT running), com.chief.respond (exit 3), com.kipi.d35-resume (installed but NOT running), com.kipi.fractional-cxo.bolt-on-discovery (installed but NOT running), com.kipi.fractional-cxo.opp-scan (installed but NOT running), com.kipi.linear-alert-triage (exit 1), com.kipi.linear-route-decide (exit 9), com.kipi.sent-mail-audit (exit 2), com.kipi.stall-sweep (exit 1), com.kipi.ticket-watch (exit 1), io.askconsulting.ask-crm-morning-refresh (exit 1), io.askconsulting.ask-problem-bank (exit 2), io.askconsulting.podcast-daily (exit 1), com.learned. (2 installed job(s) in a family neither watched nor denylisted), homebrew.mxcl. (1 installed job(s) in a family neither watched nor denylisted)"
FLEET_6839 = "[consulting] launchd fleet: 7 job(s) reporting a nonzero last exit: com.ask.client-a-report-sync-bluepeak (exit 1) report-sync-bluepeak.out: OK: newest exec 268024, 3 min old, no errors in last 20; com.kipi.lessons-daily (exit 1) (plist unreadable); com.kipi.linear-alert-triage (exit 1) linear-alert-triage.log: heartbeat: in 60, done 0, published; com.kipi.linear-route-decide (exit 9) linear-route-decide.out: heartbeat: in 1, done 0, published; com.kipi.sent-mail-audit (exit 2) launchd.err: sent-mail audit: pinned checkout /Users/founder/.local/state/kipi/checkouts/consulting-sent-audit has local edits; refusing to run them; com.kipi.ticket-watch (exit 1) err.log: FileNotFoundError: [Errno 2] No such file or directory: '/Users/founder/projects/kipi-system/q-system/.q-system/scripts/slack_founder.py'; io.askconsulting.ask-crm-morning-refresh (exit 1) ask-crm-morning-refresh.out: 4 of our launchd job(s) reporting a nonzero last exit"
FLEET_6938 = "[consulting] launchd fleet: 11 job(s) reporting a nonzero last exit: com.ask.client-a-report-sync-bluepeak (exit 1) report-sync-bluepeak.out: OK: newest exec 268954, 3 min old, no errors in last 20; com.kipi.linear-alert-triage (exit 1) linear-alert-triage.log: heartbeat: in 60, done 0, published; com.kipi.linear-route-decide (exit 9) linear-route-decide.out: heartbeat: in 1, done 0, published; com.kipi.sent-mail-audit (exit 2) launchd.err: sent-mail audit: pinned checkout /Users/founder/.local/state/kipi/checkouts/consulting-sent-audit has local edits; refusing to run them; com.kipi.stall-sweep (exit 1) stall-sweep.out.log: EXCLUDED assafkip/client-a-gold: registry repo marked no-dispatch (.kipi-no-dispatch); com.kipi.ticket-watch (exit 1) err.log: FileNotFoundError: [Errno 2] No such file or directory: '/Users/founder/projects/kipi-system/q-system/.q-system/scripts/slack_founder.py'; io.askconsulting.ask-crm-morning-refresh (exit 1) ask-crm-morning-refresh.out: 7 of our launchd job(s) reporting a nonzero last exit; io.askconsulting.ask-problem-bank (exit 2) ask-problem-bank.out: alert-to-linear: repeat #2 on ASK-6762 (commented); io.askconsulting.ask-reddit-hourly (exit 2) ask-reddit-hourly.out: alert-to-linear: repeat #4 on ASK-6788 (counted); io.askconsulting.podcast-daily (exit 1) launchd.out.log: [06:00:58] FAIL: curation produced no valid candidates JSON; io.askconsulting.podcast-daily-catchup (exit 1) daily-podcast-catchup.launchd.out.log: [06:44:57] rendering video of the day (before email)"


def test_watchdog_rollups_with_different_job_lists_share_one_fingerprint():
    assert mod.fingerprint(WATCHDOG_6932) == mod.fingerprint(WATCHDOG_6946)


def test_fleet_rollups_with_different_job_lists_share_one_fingerprint():
    assert mod.fingerprint(FLEET_6839) == mod.fingerprint(FLEET_6938)


def test_rollup_classes_stay_apart_from_each_other_and_from_siblings():
    """The negative control. Collapsing the list must not collapse the class:
    the watchdog's own 'no channel took them' line, the same rollup from another
    instance, and the 'NOT filed to Linear' variant are each a different alert."""
    distinct = [
        WATCHDOG_6946,
        FLEET_6938,
        WATCHDOG_6946.replace("[kipi-system]", "[consulting]", 1),
        WATCHDOG_6946 + " [NOT filed to Linear: 3]",
        "launchd watchdog: 4 alert(s) were due and no channel took them -- "
        "ping times NOT recorded, the next run re-alerts.",
        AUTOCOMMIT[0],
    ]
    prints = {mod.fingerprint(m) for m in distinct}
    assert len(prints) == len(distinct), "distinct alert classes collapsed"


def test_a_changed_job_list_counts_on_the_open_ticket(isolated_state, monkeypatch):
    """The board-level failure: a second ticket filed for the same alert class."""
    fake = FakeLinear()
    monkeypatch.setattr(mod, "_load_linear", lambda: fake)
    for msg in (WATCHDOG_6932, WATCHDOG_6946, FLEET_6839, FLEET_6938):
        code, _ = mod.file_alert(msg, now=1000.0)
        assert code == mod.EXIT_OK
    assert fake.created == 2, f"{fake.created} tickets for 2 alert classes"


# --- the guard that matters most ---------------------------------------------

def test_pytest_can_never_file_a_real_ticket():
    """PYTEST_CURRENT_TEST is set by pytest itself for every test, so this holds
    for tests nobody has written yet. That is the point: the 2026-08-01 scar was
    a test paging the founder from a branch that carried no stub."""
    assert os.environ.get("PYTEST_CURRENT_TEST"), "pytest must set its own marker"
    rc = mod.main(["alert-to-linear.py", AUTOCOMMIT[0]])
    assert rc == mod.EXIT_REFUSED_FIXTURE


def test_empty_message_is_a_no_op():
    assert mod.main(["alert-to-linear.py", ""]) == mod.EXIT_OK
    assert mod.main(["alert-to-linear.py"]) == mod.EXIT_OK


# --- dedup behaviour against a stubbed Linear --------------------------------

class FakeLinear:
    """Records calls. Stands in for linear-sync.py's module surface."""

    def __init__(self, state_type="unstarted"):
        self.calls = []
        self.state_type = state_type
        self.created = 0
        self.comments = 0
        # The payload the last issueCreate actually sent. ASK-839 is a defect in
        # a FIELD OF THE PAYLOAD, so the fixture has to keep the payload; a test
        # that only reads the returned identifier cannot see the field at all.
        self.create_input = None
        self.labels_created = []
        self.projects = [{"id": "proj-kipi", "name": "kipi-system",
                          "description": ""}]

    def linear_api_key(self):
        return "stub"

    def graphql(self, query, variables):
        self.calls.append(query)
        if "teams(filter" in query:
            return {"teams": {"nodes": [{"id": "team-1", "key": "ASK"}]}}
        if "labels(first" in query:
            return {"team": {"labels": {"nodes": [
                {"id": "lab-1", "name": "owner:sana"}]}}}
        if "issueLabelCreate" in query:
            # The team owns `owner:sana` and NOT `needs-triage`, so the healthy
            # path creates the second one. This branch was missing: the mutation
            # fell through to `return {}`, `needs-triage` never resolved, and
            # every "healthy" file in this suite was quietly DEGRADED with no
            # test able to see it -- the fixture was modelling a broken Linear
            # and calling it the happy path (found by the round-5 control).
            self.labels_created.append(variables["input"]["name"])
            return {"issueLabelCreate": {"issueLabel": {
                "id": f"lab-new-{len(self.labels_created)}"}}}
        if "projects(first" in query:
            return {"team": {"projects": {"nodes": self.projects}}}
        if "issueCreate" in query:
            self.created += 1
            self.create_input = variables["input"]
            return {"issueCreate": {"success": True, "issue": {
                "id": f"iss-{self.created}", "identifier": f"ASK-{100 + self.created}",
                "url": "https://linear.app/x"}}}
        if "issue(id" in query:
            return {"issue": {"id": "iss-1", "identifier": "ASK-101",
                              "url": "https://linear.app/x",
                              "state": {"type": self.state_type}}}
        if "commentCreate" in query:
            self.comments += 1
            return {"commentCreate": {"success": True}}
        return {}


@pytest.fixture
def isolated_state(tmp_path, monkeypatch):
    monkeypatch.setattr(mod, "_state_dir", lambda: str(tmp_path))
    # A failed create now lands in the retry queue, so every stubbed failure in
    # this file writes one. It must be a tmp file: a queued fixture message on
    # the real queue is filed for real by the next good run (the ASK-635 shape).
    monkeypatch.setenv("KIPI_LINEAR_QUEUE", str(tmp_path / "linear-queue.jsonl"))
    # These tests cover routing, the repeat path and the retry queue, not
    # RULE-2026-12-21-NOUNBUILDABLE: their synthetic lines name no file, so the
    # builder-target gate is held open. The real gate runs in test_no_unbuildable_tickets.py.
    every_line_files(monkeypatch, mod)
    return tmp_path


def test_repeat_updates_one_ticket_instead_of_creating_more(isolated_state, monkeypatch):
    fake = FakeLinear()
    monkeypatch.setattr(mod, "_load_linear", lambda: fake)

    code, line = mod.file_alert(AUTOCOMMIT[0], now=1000.0)
    assert code == mod.EXIT_OK and "filed ASK-101" in line
    assert fake.created == 1

    # Same shape, different file list and count. Must NOT create a second ticket.
    for msg in AUTOCOMMIT[1:]:
        code, line = mod.file_alert(msg, now=1001.0)
        assert code == mod.EXIT_OK
    assert fake.created == 1, "a repeating alert opened more than one ticket"
    assert "repeat #4" in line


def test_repeat_inside_the_window_counts_without_commenting(isolated_state, monkeypatch):
    fake = FakeLinear()
    monkeypatch.setattr(mod, "_load_linear", lambda: fake)
    mod.file_alert(AUTOCOMMIT[0], now=1000.0)
    mod.file_alert(AUTOCOMMIT[1], now=1000.0 + 60)
    assert fake.comments == 0, "commented on a repeat inside the quiet window"


def test_repeat_after_the_window_comments_once(isolated_state, monkeypatch):
    fake = FakeLinear()
    monkeypatch.setattr(mod, "_load_linear", lambda: fake)
    mod.file_alert(AUTOCOMMIT[0], now=1000.0)
    later = 1000.0 + mod.REPEAT_COMMENT_AFTER_HOURS * 3600 + 1
    code, line = mod.file_alert(AUTOCOMMIT[1], now=later)
    assert fake.comments == 1 and "commented" in line


def test_recurrence_after_close_opens_a_fresh_ticket(isolated_state, monkeypatch):
    """Reopening a closed ticket would hide the recurrence, which is the signal."""
    fake = FakeLinear()
    monkeypatch.setattr(mod, "_load_linear", lambda: fake)
    mod.file_alert(AUTOCOMMIT[0], now=1000.0)
    fake.state_type = "completed"
    code, line = mod.file_alert(AUTOCOMMIT[1], now=2000.0)
    assert code == mod.EXIT_OK and fake.created == 2, "closed ticket was not re-raised"


def test_recurrence_after_a_duplicate_close_opens_a_fresh_ticket(isolated_state, monkeypatch):
    """"duplicate" is a closed state type on this team (ASK-7845). Read as open,
    a refire was counted onto the closed duplicate and never filed."""
    fake = FakeLinear()
    monkeypatch.setattr(mod, "_load_linear", lambda: fake)
    mod.file_alert(AUTOCOMMIT[0], now=1000.0)
    fake.state_type = "duplicate"
    code, line = mod.file_alert(AUTOCOMMIT[1], now=2000.0)
    assert code == mod.EXIT_OK and fake.created == 2, line


def test_missing_key_is_reported_not_swallowed(isolated_state, monkeypatch):
    class NoKey(FakeLinear):
        def linear_api_key(self):
            raise RuntimeError("no Linear API key")

    monkeypatch.setattr(mod, "_load_linear", lambda: NoKey())
    code, line = mod.file_alert(AUTOCOMMIT[0], now=1000.0)
    assert code == mod.EXIT_NO_KEY
    assert AUTOCOMMIT[0] in line, "the undelivered message must stay readable"


def test_create_failure_preserves_the_message(isolated_state, monkeypatch):
    class Broken(FakeLinear):
        def graphql(self, query, variables):
            if "issueCreate" in query:
                raise RuntimeError("HTTP 500")
            return FakeLinear.graphql(self, query, variables)

    monkeypatch.setattr(mod, "_load_linear", lambda: Broken())
    code, line = mod.file_alert(AUTOCOMMIT[0], now=1000.0)
    assert code == mod.EXIT_FAILED and AUTOCOMMIT[0] in line


def test_label_failure_still_files_the_ticket(isolated_state, monkeypatch):
    """A missing label must never cost the alert."""
    class NoLabels(FakeLinear):
        def graphql(self, query, variables):
            if "labels(first" in query or "issueLabelCreate" in query:
                raise RuntimeError("no label perms")
            return FakeLinear.graphql(self, query, variables)

    monkeypatch.setattr(mod, "_load_linear", lambda: NoLabels())
    code, line = mod.file_alert(AUTOCOMMIT[0], now=1000.0)
    assert code == mod.EXIT_OK and line  # filed anyway
    # ROUND 5: this test used to stop at "filed anyway", and that weak
    # assertion is what let the finding through -- it is true of both a
    # correctly-degraded file and a silently unlabelled one.
    assert "DEGRADED" in line, line


def test_the_label_query_failing_outright_is_reported_degraded(
        isolated_state, monkeypatch):
    """ROUND 5 MAJOR. Two failure points, only one of them visible.

    The round-4 fix taught the per-label CREATE path to record an unresolved
    name, so a create that failed for a real reason reached the caller's
    `[DEGRADED: ...]` suffix. The earlier point -- the LABELS_QUERY itself
    raising -- kept a bare `return []` and skipped both out-lists. A labels
    endpoint timeout therefore filed a ticket with NO labels, exit 0, and a
    result line indistinguishable from a fully-labelled file, which is the one
    thing the triage measurement cannot afford to be blind to.

    Reproduced on the PR head: degraded_visible=False, labelIds absent.
    """
    class LabelsEndpointDown(FakeLinear):
        def graphql(self, query, variables):
            if "labels(first" in query:
                raise RuntimeError("labels endpoint timeout")
            return FakeLinear.graphql(self, query, variables)

    fake = LabelsEndpointDown()
    monkeypatch.setattr(mod, "_load_linear", lambda: fake)
    code, line = mod.file_alert(AUTOCOMMIT[0], now=1000.0)

    # the alert still lands: a dropped alert is worse than an unlabelled one
    assert code == mod.EXIT_OK
    assert fake.created == 1
    assert "labelIds" not in (fake.create_input or {})
    # and the run's own summary line says so
    assert "DEGRADED" in line, line
    assert mod.TRIAGE_LABEL in line, line


def test_a_fully_labelled_file_is_never_marked_degraded(
        isolated_state, monkeypatch):
    """The negative control. A suffix that is always present says nothing.

    FakeLinear resolves `owner:sana` from the team and creates `needs-triage`,
    so this is the healthy path and it must come back clean.
    """
    fake = FakeLinear()
    monkeypatch.setattr(mod, "_load_linear", lambda: fake)
    code, line = mod.file_alert(AUTOCOMMIT[0], now=1000.0)
    assert code == mod.EXIT_OK
    assert "DEGRADED" not in line, line


def test_title_is_one_bounded_line():
    long_msg = "[x] " + ("word " * 80)
    title = mod.title_for(long_msg)
    assert "\n" not in title and len(title) <= 113


# --- noise suppression: pure all-clear pings never become a ticket -----------
#
# THE SCAR. The 2026-08-16 Linear cleanup found 50 open tickets that were pure
# status confirmations -- heartbeat resumed, tripwire baselined, a scheduled
# post posted -- filed by this script alongside real problems, indistinguishable
# without opening each one. The founder asked for the source fixed so it stops
# happening, not just cleaned up once.
#
# Every message string below is a REAL line read directly from a live Linear
# ticket during that cleanup (get_issue, not paraphrased), same evidence
# standard as the AUTOCOMMIT fixtures above.

NOISE_EXAMPLES = [
    "[kipi-system] kipi heartbeat: RESUMED after 885 min down",
    "[dryco] kipi heartbeat: RESUMED after 99 min down",
    "[assafkip_kipi-system__pr-191] armed .claude/ integrity tripwire: 45 file(s) baselined",
    "[cole-gtm] Reddit paste-list 2026-08-13: nothing due to paste. Job ran fine",
    "[/] Daily X tool post scheduled for 2026-08-13T14:00:00-04:00. Tags: "
    "@guillaumemeyer @cathrynlavery @dillon_mulroy. (auto-posted, cancel in Publer if off)",
    "[kipi-system] converge ASK-700: APPROVE, PR #141 auto-merge armed",
    "[/] delivery self-heal tier 3 STARTED on build-radar-needs: build-radar-needs: "
    "log stale 440h (> 72h) -- the delivery job may have stopped running entirely. "
    "— dispatching a fix-agent (reproduce → fix → test → commit).",
    "[kipi-wt-729base] probe: local endpoints only, ASK-447",
    # ASK-884, filed 2026-08-16T21:17 AFTER the classifier shipped earlier the
    # same day -- a shape nobody had seen when the list above was built. Text
    # read from the ticket (get_issue) and matched byte for byte against its
    # producer, kipi-dispatch.sh:818.
    "[kipi-system] kipi dispatch: hit the daily cap of 10 issues (~60 agent "
    "sessions). Not an error -- the loop is resting until 7am, then it picks "
    "up again on its own. Do: nothing, or raise KIPI_DISPATCH_DAILY_MAX in "
    "com.kipi.dispatch.plist to go faster.",
]


def test_every_noise_example_is_recognized_as_noise():
    for msg in NOISE_EXAMPLES:
        assert mod.is_noise(msg), f"should be suppressed, was not: {msg}"


def test_real_problems_are_never_suppressed():
    """The negative self-test. A classifier broad enough to catch the noise
    examples above must not also catch messages describing an actual problem
    -- these are REAL lines from tickets that had to stay filed."""
    real_problems = [
        "[/] Daily podcast failed (2026-08-12): candidate contract failed "
        "(invented URL or missing evidence)",
        "[/] BLOCK daily-podcast: uncaught exit rc=1",
        "[kipi-system] review-redrive: ASK-294 PR #72 still has "
        "kipi/reviewer-approved failing after the machine tier.",
        "[kipi-system] converge ASK-701: stalled at 'BLOCK', no code change in round 2",
        "[kipi-system] SECURITY: unsanctioned .claude/ change -- 1 modified, "
        "0 added, 0 removed: .claude/rules/skill-hook-pairing.md | reverted 1, "
        "quarantined at q-system/output/claude-integrity/quarantine/20260816T173315Z",
        # The two OTHER things kipi-dispatch.sh can page about (its own
        # kipi-dispatch.sh:1335 and :1379 strings). The daily-cap pattern is
        # written narrowly so a dispatch FAILURE never rides in behind the
        # routine cap notice -- these are the same emitter, opposite meaning.
        "[kipi-system] kipi dispatch: could not launch the converge run for "
        "ASK-884, so NO work is happening even though the loop looks alive. "
        "Do: run `bash kipi-dispatch.sh` by hand and read the error.",
        "[kipi-system] kipi dispatch: ASK-884 was launched but died immediately "
        "-- the loop is spending budget and doing no work. Do: check "
        "~/.config/kipi/converge-ASK-884.log and whether launchd is reaping the child.",
    ]
    for msg in real_problems:
        assert not mod.is_noise(msg), f"a real problem was suppressed: {msg}"


def test_the_security_override_beats_every_noise_pattern():
    """THE ASK-870 REGRESSION TEST. A tripwire message that both mentions
    'armed'/'tripwire' (the noise shape) AND 'unsanctioned'/'reverted' (a real
    detection) must file, every time. This is the exact confusion that caused
    ASK-870 to be wrongly canceled by a reviewer during the 2026-08-16 cleanup."""
    real_detection = (
        "[kipi-system] SECURITY: unsanctioned .claude/ change -- 1 modified, "
        "0 added, 0 removed: .claude/rules/skill-hook-pairing.md | reverted 1, "
        "quarantined at q-system/output/claude-integrity/quarantine/20260816T173315Z"
    )
    assert not mod.is_noise(real_detection)
    # Also guard the inverse shape directly, independent of the fixture above
    # drifting: "armed" + "tripwire" alone is noise, the same message plus
    # "reverted" must not be.
    baseline_only = "[x] armed .claude/ integrity tripwire: 3 file(s) baselined"
    with_revert = baseline_only + " | 1 unsanctioned change reverted"
    assert mod.is_noise(baseline_only)
    assert not mod.is_noise(with_revert)


def test_noise_is_logged_locally_not_filed_as_a_ticket(isolated_state, monkeypatch):
    """A suppressed alert is never dropped -- it goes to a local log instead of
    Linear, so nothing here can accidentally hide a message that should have
    filed. Linear is never touched: no fake client is even wired up, so a
    regression that stopped checking is_noise would fail this test by trying
    to load the real module and hitting the missing-key path, not by a mock
    silently accepting a create call."""
    code, line = mod.file_alert(NOISE_EXAMPLES[0], now=1000.0)
    assert code == mod.EXIT_OK
    assert "suppressed" in line.lower()
    with open(mod._noise_log_path(), encoding="utf-8") as fh:
        logged = fh.read()
    assert NOISE_EXAMPLES[0] in logged


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))


# --- the live-check regression -----------------------------------------------

def test_bare_filenames_without_a_directory_still_collapse():
    """Found by a LIVE check, not by this suite, which is the point of keeping it.

    Every fixture above names paths with slashes, and the path rule is greedy
    enough to swallow a trailing comma with the token. So separator residue was
    invisible here and split real tickets: with two files the ", " survived,
    with one file it did not, and one condition opened two tickets."""
    a = "[consulting] auto-commit left 3 file(s) uncommitted in consulting: a.md, b.json"
    b = "[consulting] auto-commit left 9 file(s) uncommitted in consulting: c.py (+6 more)"
    assert mod.fingerprint(a) == mod.fingerprint(b)


def test_punctuation_alone_never_decides_a_ticket():
    """Trailing punctuation, quoting and separators are formatting, not identity."""
    base = "[x] huntkit sync BLOCKED: not a git repo"
    for variant in (base + ".", base + "!", base.replace(":", " --"),
                    base.replace("BLOCKED:", "BLOCKED --"), '"' + base + '"'):
        assert mod.fingerprint(variant) == mod.fingerprint(base), variant


# --- ASK-839: every filed ticket carries a project ---------------------------
#
# THE DEFECT. issueCreate was built with teamId + labelIds and no projectId, so
# every alert landed project-unset. Measured against the live board 2026-08-15:
# 81 open alert tickets, all unset; the DoR drafter had already promoted 19 of
# them into ready-shaped work, and an unset project cannot route to any checkout,
# so those 19 were 43% of the worker's permanently-UNREACHABLE bucket.
#
# Asserted on the PAYLOAD, not on the returned identifier. The old fixture read
# only the identifier back, which is why a suite of 15 cases could not see a
# missing field in the input it never inspected.

def test_a_filed_ticket_carries_the_project_of_the_alerting_repo(isolated_state, monkeypatch, tmp_path):
    fake = FakeLinear()
    monkeypatch.setattr(mod, "_load_linear", lambda: fake)
    repo = tmp_path / "some-checkout"
    repo.mkdir()
    reg = tmp_path / "instance-registry.json"
    reg.write_text(json.dumps([{"name": "kipi-system", "path": str(repo)}]))
    monkeypatch.setenv("KIPI_INSTANCE_REGISTRY", str(reg))
    monkeypatch.setenv("KIPI_ALERT_REPO_PATH", str(repo))

    code, _ = mod.file_alert(AUTOCOMMIT[0], now=1000.0)
    assert code == mod.EXIT_OK
    assert fake.create_input.get("projectId") == "proj-kipi", (
        "the ticket was filed with no project, so no checkout can ever route it")


def test_the_registry_alias_decides_the_project_not_the_directory_name(
        isolated_state, monkeypatch, tmp_path):
    """A registry row's board name and its directory routinely differ (ASK-840).

    Measured on the live board: of 81 unset alert tickets, only 33 carried a
    `[label]` prefix that is an exact project name. `consulting` lives on the
    board as another name entirely, so deriving from the directory would file
    those into nothing."""
    fake = FakeLinear()
    fake.projects = [{"id": "proj-cons", "name": "ASK Consulting", "description": ""}]
    monkeypatch.setattr(mod, "_load_linear", lambda: fake)
    repo = tmp_path / "consulting"
    repo.mkdir()
    reg = tmp_path / "instance-registry.json"
    reg.write_text(json.dumps(
        [{"name": "consulting", "linear_project": "ASK Consulting", "path": str(repo)}]))
    monkeypatch.setenv("KIPI_INSTANCE_REGISTRY", str(reg))
    monkeypatch.setenv("KIPI_ALERT_REPO_PATH", str(repo))

    mod.file_alert(AUTOCOMMIT[0], now=1000.0)
    assert fake.create_input.get("projectId") == "proj-cons"


def test_an_unresolvable_repo_still_gets_a_project_and_still_files(
        isolated_state, monkeypatch, tmp_path):
    """22 of the 81 were raised from a cwd of `/` with no repo at all.

    They must not go back to being unset, and they must never be dropped: losing
    an alert is the failure this whole path exists to prevent. The fallback is
    the checkout this script itself runs from, which is a derivation, not a guess.
    """
    fake = FakeLinear()
    monkeypatch.setattr(mod, "_load_linear", lambda: fake)
    reg = tmp_path / "instance-registry.json"
    reg.write_text(json.dumps([]))
    monkeypatch.setenv("KIPI_INSTANCE_REGISTRY", str(reg))
    monkeypatch.delenv("KIPI_ALERT_REPO_PATH", raising=False)
    monkeypatch.setenv("KIPI_ALERT_FALLBACK_PROJECT", "kipi-system")

    code, _ = mod.file_alert("[/] Meeting loop could not run: token missing", now=1000.0)
    assert code == mod.EXIT_OK
    assert fake.create_input.get("projectId") == "proj-kipi"


def test_a_broken_project_lookup_never_costs_the_alert(isolated_state, monkeypatch):
    """Same posture as the label: a ticket with no project is worth far more than
    a dropped alert, so a lookup failure degrades rather than raises."""
    class NoProjects(FakeLinear):
        def graphql(self, query, variables):
            if "projects(first" in query:
                raise RuntimeError("no project read perms")
            return FakeLinear.graphql(self, query, variables)

    fake = NoProjects()
    monkeypatch.setattr(mod, "_load_linear", lambda: fake)
    code, _ = mod.file_alert(AUTOCOMMIT[0], now=1000.0)
    assert code == mod.EXIT_OK and fake.created == 1


# --- the skeleton is a registry row too (ASK-839, PR #191 review round 3) ----
#
# `_registry_rows()` read only `reg["instances"]`, and the skeleton -- the
# checkout this script itself lives in and the single biggest alert producer on
# the board -- is NOT an instances row. It is the registry's own top-level
# `skeleton` key. So the skeleton was absent from the rows that rung 2 (repo
# path) and rung 5 (own checkout) both search, and both rungs were dead for it.
#
# Measured on the live board 2026-08-15, 82 open alert tickets: 22 carry the
# label `/` (a cwd with no repo, so no path is exported and no label resolves --
# rung 5 is their ONLY cover) and 18 carry a kipi-system worktree directory
# (`.wt-ask791`, `kipi-wt-ask729`, `cleanmain`, `dispatch-checkout`, ...), whose
# --git-common-dir path is the skeleton -- rung 2. 40 of 82 had no live rung at
# all.
#
# The registry fixture below carries the REAL file's shape, top-level `skeleton`
# alongside `instances`, because that shape IS the defect. A fixture shaped as a
# bare list -- which is what every earlier case in this file uses -- cannot see
# it, which is how a 21-case suite stayed green over a dead production path.

SKELETON_REGISTRY_SHAPE = {
    "skeleton": {"path": "/tmp/skel", "remote": "https://example.invalid/x.git",
                 "linear_project": "kipi-system"},
    "instances": [{"name": "consulting", "linear_project": "ASK Consulting",
                   "path": "/tmp/consulting"}],
}


def _registry_with_skeleton(tmp_path, skel_path, **skel_extra):
    reg = tmp_path / "instance-registry.json"
    body = json.loads(json.dumps(SKELETON_REGISTRY_SHAPE))
    body["skeleton"]["path"] = str(skel_path)
    body["skeleton"].update(skel_extra)
    reg.write_text(json.dumps(body))
    return reg


def test_the_skeleton_is_one_of_the_registry_rows(monkeypatch, tmp_path):
    """Rungs 2 and 5 both search `_registry_rows()`. A skeleton missing from that
    list is a skeleton neither rung can ever resolve."""
    reg = _registry_with_skeleton(tmp_path, tmp_path / "skel")
    monkeypatch.setenv("KIPI_INSTANCE_REGISTRY", str(reg))

    paths = {r.get("path") for r in mod._registry_rows()}
    assert str(tmp_path / "skel") in paths, (
        "the skeleton is absent from the rows, so an alert raised from it "
        "resolves to no project at all")


def test_an_alert_raised_from_the_skeleton_carries_the_skeleton_project(
        isolated_state, monkeypatch, tmp_path):
    """Rung 2, for the 18 worktree-labelled tickets.

    slack-notify.sh exports --git-common-dir, so a worktree alert arrives with
    the SKELETON path and a label (`.wt-ask791`) that names no project. Rung 2 is
    the whole answer for that shape."""
    fake = FakeLinear()
    monkeypatch.setattr(mod, "_load_linear", lambda: fake)
    skel = tmp_path / "kipi-system"
    skel.mkdir()
    monkeypatch.setenv("KIPI_INSTANCE_REGISTRY",
                       str(_registry_with_skeleton(tmp_path, skel)))
    monkeypatch.setenv("KIPI_ALERT_REPO_PATH", str(skel))
    monkeypatch.delenv("KIPI_ALERT_FALLBACK_PROJECT", raising=False)

    code, _ = mod.file_alert(
        "[.wt-ask791] auto-commit left 3 file(s) uncommitted", now=1000.0)
    assert code == mod.EXIT_OK
    assert fake.create_input.get("projectId") == "proj-kipi"


def test_the_last_resort_rung_works_without_an_env_production_never_sets(
        isolated_state, monkeypatch, tmp_path):
    """Rung 5, for the 22 `[/]` tickets.

    The existing `[/]` case sets KIPI_ALERT_FALLBACK_PROJECT by hand, and NOTHING
    in this repo sets it -- grep finds one reader and no writer. So that case was
    passing on an invented fixture while the rung it claims to cover returned "".
    This one removes the env and leaves rung 5 to do the work it documents."""
    fake = FakeLinear()
    monkeypatch.setattr(mod, "_load_linear", lambda: fake)
    # Through _common_repo_root, so this case reads the same root the rung does
    # whether the suite runs in the skeleton or in a worktree of it. Hardcoding
    # SCRIPTS/../../.. passed only in the skeleton and is a false RED elsewhere.
    own_root = os.path.realpath(mod._common_repo_root(mod._own_checkout_root()))
    monkeypatch.setenv("KIPI_INSTANCE_REGISTRY",
                       str(_registry_with_skeleton(tmp_path, own_root)))
    monkeypatch.delenv("KIPI_ALERT_REPO_PATH", raising=False)
    monkeypatch.delenv("KIPI_ALERT_FALLBACK_PROJECT", raising=False)

    code, _ = mod.file_alert("[/] Meeting loop could not run: token missing",
                             now=1000.0)
    assert code == mod.EXIT_OK
    assert fake.create_input.get("projectId") == "proj-kipi"


def test_a_skeleton_row_with_no_alias_offers_nothing_rather_than_a_guess(
        monkeypatch, tmp_path):
    """The negative self-test. Including the skeleton row must not smuggle in a
    basename derivation -- that is the ASK-840 defect this file's own docstring
    refuses. A skeleton with no `linear_project` contributes no candidate."""
    reg = tmp_path / "instance-registry.json"
    reg.write_text(json.dumps({
        "skeleton": {"path": str(tmp_path / "kipi-system"),
                     "remote": "https://example.invalid/x.git"},
        "instances": []}))
    monkeypatch.setenv("KIPI_INSTANCE_REGISTRY", str(reg))
    monkeypatch.setenv("KIPI_ALERT_REPO_PATH", str(tmp_path / "kipi-system"))
    monkeypatch.delenv("KIPI_ALERT_PROJECT", raising=False)
    monkeypatch.delenv("KIPI_ALERT_FALLBACK_PROJECT", raising=False)

    assert "kipi-system" not in mod.project_candidates("[x] something broke")


def test_rung_five_survives_running_out_of_a_worktree(
        isolated_state, monkeypatch, tmp_path):
    """A worktree is never its own registry row, and the fleet's agents all run
    in one -- 18 of the 82 live alert tickets are labelled with a worktree
    directory. The last-resort rung has to reach the common repo root, the same
    fact slack-notify.sh resolves with --git-common-dir, or it is dead in exactly
    the checkouts that raise the most alerts."""
    fake = FakeLinear()
    monkeypatch.setattr(mod, "_load_linear", lambda: fake)
    skel = tmp_path / "kipi-system"
    (skel / ".git" / "worktrees" / "wt").mkdir(parents=True)
    wt = tmp_path / "wt-ask999"
    wt.mkdir()
    # The real shape git writes for a linked worktree: .git is a FILE naming the
    # common dir, and the common dir's parent is the skeleton.
    (wt / ".git").write_text(f"gitdir: {skel}/.git/worktrees/wt\n")
    monkeypatch.setenv("KIPI_INSTANCE_REGISTRY",
                       str(_registry_with_skeleton(tmp_path, skel)))
    monkeypatch.setattr(mod, "_own_checkout_root", lambda: str(wt))
    monkeypatch.delenv("KIPI_ALERT_REPO_PATH", raising=False)
    monkeypatch.delenv("KIPI_ALERT_FALLBACK_PROJECT", raising=False)

    code, _ = mod.file_alert("[/] Meeting loop could not run: token missing",
                             now=1000.0)
    assert code == mod.EXIT_OK
    assert fake.create_input.get("projectId") == "proj-kipi"


def test_the_shipped_registry_states_its_own_board_name(monkeypatch):
    """The data half, which the code half cannot supply.

    The board alias is a FIELD, never derived (ASK-840), so the skeleton row has
    to carry one or the rung stays dead with the code correct. Reading the real
    file on purpose: a fixture would pass while the shipped registry drifted.

    Asserted on the SKELETON row, not on "the checkout this test runs from" --
    the first draft did the latter and it is false by construction in a worktree,
    which is where the fleet's agents run."""
    monkeypatch.delenv("KIPI_INSTANCE_REGISTRY", raising=False)
    skel = [r for r in mod._registry_rows() if r.get("is_skeleton")]
    assert skel, "the shipped registry contributes no skeleton row"
    assert mod._linear_project_of(skel[0]), (
        "the skeleton row names no board project, so rungs 2 and 5 resolve "
        "nothing for the checkout this script lives in")


def test_the_punctuation_strip_did_not_collapse_everything():
    """Re-guards the negative case at the new, more aggressive normalization."""
    distinct = [
        "[a] auto-commit left 2 file(s) uncommitted",
        "[a] SECURITY: unsanctioned .claude/ change",
        "[a] Meeting loop could not run: NOTION_TOKEN_ASK missing",
        "[a] huntkit sync BLOCKED: not a git repo",
    ]
    assert len({mod.fingerprint(m) for m in distinct}) == len(distinct)


# --- the registry lives at the SKELETON root; this script ships to instances ---
# ASK-839, PR #191 review round 4. The fleet updater copies q-system/ and nothing
# at the repo root, so three-levels-up from an INSTANCE's scripts/ names a file
# that is not there. Measured 2026-08-15 against the live registry: 24 of 25
# instances ship this writer, 25 of 25 lack the registry, and 8 have a basename
# that is not their board alias -- so rungs 2, 3 and 5 were dead in every instance
# at once and rung 4 handed back a name no project carries.
#
# These cases load the writer FROM the copied instance tree rather than patching a
# path, because the defect is a property of where the running copy sits.

import shutil as _shutil


def _instance_checkout(tmp_path, name):
    """A kipi instance as the fleet updater leaves it: q-system/ copied in, and
    no instance-registry.json at the repo root."""
    scripts = tmp_path / name / "q-system" / ".q-system" / "scripts"
    scripts.mkdir(parents=True)
    _shutil.copy2(os.path.join(SCRIPTS, "alert-to-linear.py"),
                  scripts / "alert-to-linear.py")
    _shutil.copy2(os.path.join(SCRIPTS, "linear-sync.py"), scripts / "linear-sync.py")
    _shutil.copy2(os.path.join(SCRIPTS, "linear_registry.py"), scripts / "linear_registry.py")
    return tmp_path / name, scripts / "alert-to-linear.py"


def _load_at(path, tag):
    spec = importlib.util.spec_from_file_location(f"alert_at_{tag}", str(path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _kipi_on_path(tmp_path, skeleton, monkeypatch):
    """The CLI as it is actually installed: a symlink on PATH whose realpath is
    the skeleton root (measured on this machine, /opt/homebrew/bin/kipi)."""
    # The executable bit is load-bearing, not housekeeping: shutil.which tests
    # X_OK, so a 0644 stand-in makes this fixture answer "no CLI on PATH" and the
    # case would pass or fail for a reason that has nothing to do with the rung.
    (skeleton / "kipi").write_text("#!/bin/sh\n", encoding="utf-8")
    os.chmod(skeleton / "kipi", 0o755)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    os.symlink(str(skeleton / "kipi"), str(bindir / "kipi"))
    monkeypatch.setenv("PATH", str(bindir))


@pytest.fixture
def no_registry_env(monkeypatch, tmp_path):
    """Nothing about the real machine may decide these cases."""
    for var in ("KIPI_INSTANCE_REGISTRY", "KIPI_ALERT_PROJECT",
                "KIPI_ALERT_REPO_PATH", "KIPI_ALERT_FALLBACK_PROJECT"):
        monkeypatch.delenv(var, raising=False)
    empty_home = tmp_path / "home"
    empty_home.mkdir()
    monkeypatch.setenv("HOME", str(empty_home))
    monkeypatch.setenv("PATH", str(tmp_path / "nowhere"))
    # These tests cover routing, the repeat path and the retry queue, not
    # RULE-2026-12-21-NOUNBUILDABLE: their synthetic lines name no file, so the
    # builder-target gate is held open. The real gate runs in test_no_unbuildable_tickets.py.
    every_line_files(monkeypatch, mod)
    return empty_home


def test_an_instance_alert_resolves_its_board_alias_through_the_cli(
        no_registry_env, monkeypatch, tmp_path):
    """`consulting` is `ASK Consulting` on the board. Rung 4 offers the bare
    label and no project carries it, so the registry is the only thing that can
    answer -- and from an instance it is only reachable off the skeleton."""
    inst, writer = _instance_checkout(tmp_path, "consulting")
    skel = tmp_path / "skel"
    skel.mkdir()
    (skel / "instance-registry.json").write_text(json.dumps({
        "skeleton": {"path": str(skel), "linear_project": "kipi-system"},
        "instances": [{"name": "ASK_AI_consultant",
                       "linear_project": "ASK Consulting", "path": str(inst)}],
    }), encoding="utf-8")
    _kipi_on_path(tmp_path, skel, monkeypatch)
    m = _load_at(writer, "cli")
    got = m.project_candidates("[consulting] auto-commit left 3 file(s)")
    assert "ASK Consulting" in got, got


def test_a_launchd_alert_finds_the_registry_with_no_cli_on_path(
        no_registry_env, tmp_path):
    """3 of this repo's 5 plists set no PATH, so they inherit the minimal one and
    /opt/homebrew is absent. The canonical-home rung is what covers them."""
    inst, writer = _instance_checkout(tmp_path, "strategy")
    skel = no_registry_env / "projects" / "kipi-system"
    skel.mkdir(parents=True)
    (skel / "instance-registry.json").write_text(json.dumps({
        "skeleton": {"path": str(skel), "linear_project": "kipi-system"},
        # Synthetic alias, not a live instance name: this repo is public and
        # validate-separation Gate 1.2 refuses a shipped file that names one.
        # What the case needs is only basename != alias, which this has.
        "instances": [{"name": "Brandprefix_strategy", "path": str(inst)}],
    }), encoding="utf-8")
    m = _load_at(writer, "launchd")
    got = m.project_candidates("[strategy] harvest failed")
    assert "Brandprefix_strategy" in got, got


def test_an_instance_with_no_registry_anywhere_invents_nothing(
        no_registry_env, tmp_path):
    """THE NEGATIVE SELF-TEST. A ladder that ends in a guess is worse than the
    dead rung it replaces: it would file every instance's alerts under one wrong
    project and still look fixed. With no registry on any rung, the only candidate
    left is the bare label the caller supplied."""
    _inst, writer = _instance_checkout(tmp_path, "website")
    m = _load_at(writer, "nothing")
    assert m.project_candidates("[website] deploy failed") == ["website"]


def test_a_skeleton_checkout_still_reads_the_registry_beside_it(
        no_registry_env, tmp_path):
    """The in-place rung stays FIRST: a skeleton checkout must read its own
    registry, never a stale one under the canonical home path."""
    root = tmp_path / "skelroot"
    scripts = root / "q-system" / ".q-system" / "scripts"
    scripts.mkdir(parents=True)
    _shutil.copy2(os.path.join(SCRIPTS, "alert-to-linear.py"),
                  scripts / "alert-to-linear.py")
    _shutil.copy2(os.path.join(SCRIPTS, "linear-sync.py"), scripts / "linear-sync.py")
    _shutil.copy2(os.path.join(SCRIPTS, "linear_registry.py"), scripts / "linear_registry.py")
    (root / "instance-registry.json").write_text(json.dumps({
        "skeleton": {"path": str(root), "linear_project": "in-place"}}),
        encoding="utf-8")
    stale = no_registry_env / "projects" / "kipi-system"
    stale.mkdir(parents=True)
    (stale / "instance-registry.json").write_text(json.dumps({
        "skeleton": {"path": str(root), "linear_project": "stale"}}),
        encoding="utf-8")
    m = _load_at(scripts / "alert-to-linear.py", "inplace")
    got = m.project_candidates("[skelroot] auto-commit left 1 file(s)")
    assert "in-place" in got, got
    assert "stale" not in got, got


# --- the sustained-failure rule, on ONE fingerprint (ASK-2013) ---------------

# Real lines off the board, three different issue ids, one shape. The 45-day
# replay found this fingerprint owning 5 tickets and ZERO of them worked.
CONVERGE_STALL = [
    "[kipi-system] converge ASK-1135: stalled at 'REQUEST CHANGES', no code change in round 2",
    "[kipi-system] converge ASK-1959: stalled at 'REQUEST CHANGES', no code change in round 2",
    "[kipi-system] converge ASK-355: stalled at 'REQUEST CHANGES', no code change in round 3",
]


def test_sustained_fingerprint_is_the_converge_stall_shape():
    """The constant is pinned to real messages, not to a hash someone copied.

    SUSTAINED_FINGERPRINT is a literal, so nothing otherwise stops a change to
    _VOLATILE from re-pointing the rule at a shape nobody measured. This is the
    check that goes RED instead.
    """
    for message in CONVERGE_STALL:
        assert mod.fingerprint(message) == mod.SUSTAINED_FINGERPRINT, message


def test_another_instance_firing_the_same_condition_is_untouched():
    """THE BLAST-RADIUS CHECK. This file syncs to every instance, so the rule
    having no reach beyond one instance's own wording is the thing that makes it
    safe to ship fleet-wide."""
    other = "[consulting] converge ASK-1135: stalled at 'REQUEST CHANGES', no code change in round 2"
    assert mod.fingerprint(other) != mod.SUSTAINED_FINGERPRINT
    assert not mod.sustained_defers(mod.fingerprint(other), 1)


def test_the_sustained_shape_does_not_file_on_one_failure(isolated_state, monkeypatch):
    fake = FakeLinear()
    monkeypatch.setattr(mod, "_load_linear", lambda: fake)
    code, line = mod.file_alert(CONVERGE_STALL[0], now=1000.0)
    assert code == mod.EXIT_OK, line
    assert fake.created == 0, "filed a ticket on a single failure"
    assert "deferred (sustained rule" in line, line


def test_the_second_observation_of_the_sustained_shape_files(isolated_state, monkeypatch):
    fake = FakeLinear()
    monkeypatch.setattr(mod, "_load_linear", lambda: fake)
    mod.file_alert(CONVERGE_STALL[0], now=1000.0)
    code, line = mod.file_alert(CONVERGE_STALL[1], now=2000.0)
    assert code == mod.EXIT_OK and fake.created == 1, line
    assert "filed ASK-101" in line, line


def test_a_filed_sustained_ticket_resets_the_counter(isolated_state, monkeypatch):
    """One deferral must not buy permanent silence. After the ticket is closed,
    the next recurrence earns its ticket the same way the first one did."""
    fake = FakeLinear()
    monkeypatch.setattr(mod, "_load_linear", lambda: fake)
    mod.file_alert(CONVERGE_STALL[0], now=1000.0)
    mod.file_alert(CONVERGE_STALL[1], now=2000.0)
    assert fake.created == 1

    fake.state_type = "completed"          # Sana closed it; the shape comes back
    code, line = mod.file_alert(CONVERGE_STALL[2], now=3000.0)
    assert code == mod.EXIT_OK and fake.created == 1, line
    assert "deferred (sustained rule" in line, line
    code, line = mod.file_alert(CONVERGE_STALL[0], now=4000.0)
    assert fake.created == 2, line


def test_the_replay_of_702_real_tickets_keeps_every_worked_one():
    """THE ACCEPTANCE CHECK, run rather than remembered.

    The rule was chosen from the board's own rows, not from an argument, so the
    evidence has to be re-runnable. This drives `replay_alert_sustained_rule.py`
    over `alert-tickets-45d.json` -- 702 real alert tickets captured by
    `capture_alert_tickets.py`, their producer, never a fixture anyone typed.

    Naming those files here is also what keeps the pre-commit door fast:
    verify_select.py maps a staged file to the tests that NAME it, and a file no
    test names falls back to the whole suite. `mutate_sustained_rule.py` is the
    paired receipt that these assertions can go RED.
    """
    import subprocess
    here = os.path.dirname(os.path.abspath(__file__))
    proc = subprocess.run(
        [sys.executable, os.path.join(here, "replay_alert_sustained_rule.py")],
        capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "worked (completed/started): 11, kept 11, LOST 0" in proc.stdout, proc.stdout
    assert f"scoped fingerprint {mod.SUSTAINED_FINGERPRINT}" in proc.stdout, proc.stdout
    assert "never filed under this rule: 3" in proc.stdout, proc.stdout


def test_the_global_rule_still_destroys_the_work_it_was_refused_for():
    """The refusal, kept as a run. If this ever goes green, the reason the rule
    is scoped to one fingerprint has evaporated and the scope should be
    revisited -- deliberately, with the numbers, not by drift."""
    import subprocess
    here = os.path.dirname(os.path.abspath(__file__))
    proc = subprocess.run(
        [sys.executable, os.path.join(here, "replay_alert_sustained_rule.py"),
         "--rule", "global"], capture_output=True, text=True)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "kept 3, LOST 8" in proc.stdout, proc.stdout


def test_every_other_shape_still_files_on_the_first_failure(isolated_state, monkeypatch):
    """THE NEGATIVE SELF-TEST. The measured cost of the global rule was 8 of the
    11 worked tickets; a rule that quietly widened past its one fingerprint would
    pay that cost with nothing saying so."""
    fake = FakeLinear()
    monkeypatch.setattr(mod, "_load_linear", lambda: fake)
    code, line = mod.file_alert(AUTOCOMMIT[0], now=1000.0)
    assert code == mod.EXIT_OK and fake.created == 1, line
    assert "filed ASK-101" in line, line


# --- the captured payload ships to a PUBLIC repo -----------------------------
#
# The reduction that produced alert-tickets-45d.json dropped every scored field
# that could carry an instance name, and left `state_dir` behind as provenance:
# one absolute path naming the founder's home directory, committed to a public
# repo and synced fleet-wide by kipi update. validate-separation.py's full
# skeleton sweep is exactly the gate for that, and it went RED on this file --
# after the branch's review had already stored an APPROVE.
#
# This is the same trade the sweep's own comment records for
# impeccable-receipt.json (PR #374 round 6): excluding the file was the wrong
# answer, redacting the value is the right one. The reduction now collapses the
# home prefix at the PRODUCER, so a re-capture cannot reintroduce it.
#
# Asserted on the SHIPPED file, not on a round-trip through the producer. A
# producer test passes while the committed payload keeps the old string, which
# is the only copy the sweep and the public actually see.

def test_the_captured_payload_carries_no_absolute_home_path():
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, "alert-tickets-45d.json"), encoding="utf-8") as fh:
        payload = json.load(fh)

    # Derived from the sweep's own pattern rather than restated: the literal
    # prefix cannot be typed here, because this file is under q-system/ too and
    # a comment naming the banned data is the ban tripping itself (see CARVEOUT).
    home = os.path.expanduser("~")
    assert home.startswith("/"), home
    raw = json.dumps(payload)
    assert home not in raw, (
        "the captured payload ships an absolute home path to a public repo; "
        "validate-separation.py's full skeleton sweep fails on it")
    assert payload["state_dir"].startswith("~/"), payload["state_dir"]


# --- a failed create is queued, and the next good run drains it --------------
#
# THE SCAR (ASK-2848 sweep, 2026-10-22). Five alerts failed their create on 10-20
# and 10-21 with HTTP 401, and more with read timeouts, a TLS handshake timeout
# and a connection reset (content-engine at 07:50 PT today). Each printed "NOT
# filed" into a job log nobody reads and was never retried. The fleet already
# has an offline Linear queue (linear-queue.py, drained by /linear-drain), so a
# failed create goes there through linear-queue's own single writer.

class FailingCreate(FakeLinear):
    """The live 10-20 shape: everything answers, issueCreate is refused."""

    def graphql(self, query, variables):
        if "issueCreate" in query:
            raise RuntimeError("HTTP 401 Unauthorized")
        return FakeLinear.graphql(self, query, variables)


def _queue_ops(state):
    path = state / "linear-queue.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _pending(state):
    ops = _queue_ops(state)
    drained = {o["key"] for o in ops if o.get("op") == "drain"}
    return [o for o in ops if o.get("op") == "add" and o["key"] not in drained]


def test_a_failed_create_is_queued_for_retry(isolated_state, monkeypatch):
    monkeypatch.setattr(mod, "_load_linear", lambda: FailingCreate())
    code, line = mod.file_alert(AUTOCOMMIT[0], now=1000.0)
    assert code == mod.EXIT_FAILED, "a queued alert is still not a filed one"
    assert AUTOCOMMIT[0] in line, "the undelivered message must stay readable"
    pending = _pending(isolated_state)
    assert len(pending) == 1, f"the failed create was dropped: {pending}"
    item = pending[0]
    assert item["source"] == "alert-to-linear"
    assert item["kind"] == "issue"
    assert item["message"] == AUTOCOMMIT[0]
    assert item["fingerprint"] == mod.fingerprint(AUTOCOMMIT[0])
    assert "HTTP 401" in item["reason"]
    assert item["key"] in line, "the job log must name the queue entry"


def test_a_repeating_failure_queues_one_retry_per_shape(isolated_state, monkeypatch):
    """Four failures of one alert shape during an outage are one ticket's worth
    of work. Four queue entries would replay as one create and three repeats,
    which is noise the dedup already exists to prevent."""
    monkeypatch.setattr(mod, "_load_linear", lambda: FailingCreate())
    for i, msg in enumerate(AUTOCOMMIT):
        mod.file_alert(msg, now=1000.0 + i)
    assert len(_pending(isolated_state)) == 1


def test_a_queued_alert_is_drained_on_the_next_good_run(isolated_state, monkeypatch):
    monkeypatch.setattr(mod, "_load_linear", lambda: FailingCreate())
    mod.file_alert(AUTOCOMMIT[0], now=1000.0)
    assert len(_pending(isolated_state)) == 1

    healthy = FakeLinear()
    monkeypatch.setattr(mod, "_load_linear", lambda: healthy)
    lines = mod.drain_queued_alerts(limit=5, now=2000.0)

    assert healthy.created == 1, "the queued alert never reached Linear"
    assert AUTOCOMMIT[0] in healthy.create_input["description"]
    assert _pending(isolated_state) == [], "a filed alert is still pending"
    drains = [o for o in _queue_ops(isolated_state) if o.get("op") == "drain"]
    assert [d["identifier"] for d in drains] == ["ASK-101"]
    assert lines and lines[0][0] is True and "ASK-101" in lines[0][1]


def test_a_retry_that_fails_again_stays_queued_once(isolated_state, monkeypatch):
    """A drain during a second outage must neither drop the entry nor add a
    second one for it."""
    monkeypatch.setattr(mod, "_load_linear", lambda: FailingCreate())
    mod.file_alert(AUTOCOMMIT[0], now=1000.0)
    mod.drain_queued_alerts(limit=5, now=2000.0)
    ops = _queue_ops(isolated_state)
    assert [o["op"] for o in ops] == ["add", "retry_failed"], ops
    assert len(_pending(isolated_state)) == 1


def test_a_drain_after_the_shape_was_filed_counts_a_repeat(isolated_state, monkeypatch):
    """The outage ends, the same alert fires and files, THEN the drain runs. The
    queued copy must land on that ticket as a repeat, never open a second one."""
    monkeypatch.setattr(mod, "_load_linear", lambda: FailingCreate())
    mod.file_alert(AUTOCOMMIT[0], now=1000.0)
    healthy = FakeLinear()
    monkeypatch.setattr(mod, "_load_linear", lambda: healthy)
    mod.file_alert(AUTOCOMMIT[1], now=1500.0)
    mod.drain_queued_alerts(limit=5, now=2000.0)
    assert healthy.created == 1, "the drain opened a duplicate ticket"
    assert _pending(isolated_state) == []


def test_a_good_run_drains_one_queued_alert(isolated_state, monkeypatch):
    """The wiring main() uses: file this alert, then retry from the queue."""
    monkeypatch.setattr(mod, "_load_linear", lambda: FailingCreate())
    mod.file_alert(AUTOCOMMIT[0], now=1000.0)
    healthy = FakeLinear()
    monkeypatch.setattr(mod, "_load_linear", lambda: healthy)
    code, lines = mod.file_and_drain(CARVEOUT[0])
    assert code == mod.EXIT_OK
    assert healthy.created == 2, "the good run did not retry the queued alert"
    assert _pending(isolated_state) == []
    assert any(ok and "ASK-102" in ln for ok, ln in lines), lines


def test_an_unlocked_caller_queues_nothing(isolated_state, monkeypatch):
    """may_create=False means another writer IS filing this shape right now.
    Queueing it too would replay as a repeat at best."""
    fp = mod.fingerprint(AUTOCOMMIT[0])
    code, _ = mod._file_alert_serialized(AUTOCOMMIT[0], fp, FailingCreate(),
                                         1000.0, may_create=False)
    assert code == mod.EXIT_FAILED
    assert _queue_ops(isolated_state) == []


def test_a_fixture_run_never_resolves_the_live_queue(monkeypatch, tmp_path):
    """NEGATIVE CONTROL for the guard that keeps fixture messages off the real
    queue. Under pytest, against a fake Linear URL, or with the state dir
    redirected, and with no explicit KIPI_LINEAR_QUEUE, there is no queue. The
    last case proves the guard is not simply always None."""
    monkeypatch.delenv("KIPI_LINEAR_QUEUE", raising=False)
    monkeypatch.delenv("KIPI_LINEAR_API_URL", raising=False)
    assert os.environ.get("PYTEST_CURRENT_TEST")
    assert mod._alert_queue_path() is None

    monkeypatch.delenv("PYTEST_CURRENT_TEST")
    monkeypatch.setenv("KIPI_LINEAR_API_URL", "http://127.0.0.1:1/graphql")
    assert mod._alert_queue_path() is None

    monkeypatch.delenv("KIPI_LINEAR_API_URL")
    monkeypatch.setattr(mod, "_state_dir", lambda: str(tmp_path))
    assert mod._alert_queue_path() is None

    monkeypatch.setattr(mod, "_state_dir", mod._default_state_dir)
    live = mod._alert_queue_path()
    assert live and live.endswith(".linear-queue.jsonl"), live


# --- PR #546 review round 1: the second consumer, the poison entry, EXIT_OK --
#
# The fleet reviewer and Codex both reproduced these against the first cut.
# Each test below is that reviewer's reproducer, reduced to the fixture.

def _mark_drained_like_linear_drain(state, key, identifier):
    """/linear-drain step 5, verbatim: linear-queue.py mark-drained appends this
    exact op. It never touches alert-to-linear's fingerprint state."""
    with open(state / "linear-queue.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"op": "drain", "key": key,
                             "identifier": identifier}) + "\n")


def test_a_manual_drain_is_adopted_not_duplicated(isolated_state, monkeypatch):
    """Reviewer finding 2 / Codex P1. /linear-drain created ASK-500 for a queued
    alert. The next firing of that shape must count on ASK-500, not open a
    second permanent ticket."""
    monkeypatch.setattr(mod, "_load_linear", lambda: FailingCreate())
    mod.file_alert(AUTOCOMMIT[0], now=1000.0)
    key = _pending(isolated_state)[0]["key"]
    _mark_drained_like_linear_drain(isolated_state, key, "ASK-500")

    healthy = FakeLinear()
    monkeypatch.setattr(mod, "_load_linear", lambda: healthy)
    code, line = mod.file_alert(AUTOCOMMIT[1], now=2000.0)
    assert code == mod.EXIT_OK
    assert healthy.created == 0, "a manual drain's ticket was duplicated"
    assert "ASK-500" in line, line
    # The state keeps the UUID the open-check returned, not the identifier, so
    # the 12-hour commentCreate gets the id shape it was always given.
    with open(isolated_state / f"{mod.fingerprint(AUTOCOMMIT[0])}.json") as fh:
        assert json.load(fh)["issue_id"] == "iss-1"


def test_an_adopted_ticket_that_was_closed_opens_a_fresh_one(isolated_state, monkeypatch):
    """Adoption must not hide a real recurrence: closed is still closed."""
    monkeypatch.setattr(mod, "_load_linear", lambda: FailingCreate())
    mod.file_alert(AUTOCOMMIT[0], now=1000.0)
    key = _pending(isolated_state)[0]["key"]
    _mark_drained_like_linear_drain(isolated_state, key, "ASK-500")

    healthy = FakeLinear(state_type="completed")
    monkeypatch.setattr(mod, "_load_linear", lambda: healthy)
    mod.file_alert(AUTOCOMMIT[1], now=2000.0)
    assert healthy.created == 1


def test_the_queued_note_carries_the_kipi_key_marker(isolated_state, monkeypatch):
    """Codex P2. /linear-drain's remote guard finds an existing issue only by
    `<!-- kipi-key: <key> -->`; without it a stale drain creates a copy."""
    monkeypatch.setattr(mod, "_load_linear", lambda: FailingCreate())
    mod.file_alert(AUTOCOMMIT[0], now=1000.0)
    item = _pending(isolated_state)[0]
    assert f"<!-- kipi-key: {item['key']} -->" in item["note"]


POISON = "[kipi-system] POISON: linear refuses this one, always"
GOOD = "[kipi-system] real alert: the nightly backup job died at 03:00"


class RefusesPoison(FakeLinear):
    """Healthy Linear that permanently refuses one payload: the POISON alert's
    own body. The escalation quotes its title but is a different payload."""

    def graphql(self, query, variables):
        if ("issueCreate" in query
                and f"```\n{POISON}\n```" in variables["input"]["description"]):
            raise RuntimeError("HTTP 400 description too large")
        return FakeLinear.graphql(self, query, variables)


def test_a_poison_entry_does_not_block_the_queue(isolated_state, monkeypatch):
    """Reviewer finding 1. FIFO plus stop-on-failure left a refused entry at the
    head forever, so every later queued alert was unreachable."""
    monkeypatch.setattr(mod, "_load_linear", lambda: FailingCreate())
    mod.file_alert(POISON, now=1000.0)
    mod.file_alert(GOOD, now=1001.0)

    linear = RefusesPoison()
    monkeypatch.setattr(mod, "_load_linear", lambda: linear)
    for i in range(3):
        mod.drain_queued_alerts(limit=1, now=2000.0 + i)
    titles = [p["message"] for p in _pending(isolated_state)]
    assert titles == [POISON], f"the good alert is stuck behind poison: {titles}"
    assert linear.created == 1


def test_a_poison_entry_stops_at_the_cap_and_escalates(isolated_state, monkeypatch):
    """Reviewer finding 1, second half: a failed retry was a stdout line with
    exit 0. At the cap it must stop costing HTTP every run AND reach the board."""
    monkeypatch.setattr(mod, "_load_linear", lambda: FailingCreate())
    mod.file_alert(POISON, now=1000.0)

    linear = RefusesPoison()
    monkeypatch.setattr(mod, "_load_linear", lambda: linear)
    results = []
    for i in range(mod.RETRY_CAP + 2):
        results.extend(mod.drain_queued_alerts(limit=1, now=2000.0 + i))

    failed_retries = [ln for ok, ln in results if not ok and ln.startswith("retry ")]
    assert len(failed_retries) == mod.RETRY_CAP, "retries did not stop at the cap"
    assert linear.created == 1, "the stuck entry was never escalated"
    assert "failed" in linear.create_input["description"]
    assert [p["message"] for p in _pending(isolated_state)] == [POISON], (
        "a stuck entry must stay pending for a manual drain, not vanish")


def test_a_replay_that_files_nothing_is_not_marked_drained(isolated_state, monkeypatch):
    """Reviewer finding 3. EXIT_OK is not "filed": the sustained-failure rule
    returns EXIT_OK with "NOT filed". Draining on it discarded the alert."""
    monkeypatch.setattr(mod, "_load_linear", lambda: FailingCreate())
    mod.file_alert(AUTOCOMMIT[0], now=1000.0)

    monkeypatch.setattr(mod, "_load_linear", lambda: FakeLinear())
    monkeypatch.setattr(mod, "sustained_defers", lambda fp, n: True)
    results = mod.drain_queued_alerts(limit=1, now=2000.0)
    assert results and results[0][0] is False, results
    assert len(_pending(isolated_state)) == 1, "a deferred replay was discarded"


# --- PR #546 review round 2 --------------------------------------------------

NOISE = "[kipi-system] armed .claude/ integrity tripwire: 12 file(s) baselined"


def test_a_good_run_that_filed_nothing_does_not_drain(isolated_state, monkeypatch):
    """Round-2 finding 1. A noise alert returns EXIT_OK without touching Linear.
    Draining on it during an outage burned a real entry's whole retry budget."""
    assert mod.is_noise(NOISE)
    monkeypatch.setattr(mod, "_load_linear", lambda: FailingCreate())
    mod.file_alert(AUTOCOMMIT[0], now=1000.0)
    for _ in range(mod.RETRY_CAP):
        code, lines = mod.file_and_drain(NOISE)
        assert code == mod.EXIT_OK
    ops = [o["op"] for o in _queue_ops(isolated_state)]
    assert ops == ["add"], f"noise runs spent retries: {ops}"


def test_past_the_cap_the_log_does_not_promise_a_retry(isolated_state, monkeypatch):
    """Round-2 finding 3. Past RETRY_CAP no drain will attempt the entry, so the
    job log must not say "queued for retry"."""
    monkeypatch.setattr(mod, "_load_linear", lambda: FailingCreate())
    mod.file_alert(POISON, now=1000.0)
    linear = RefusesPoison()
    monkeypatch.setattr(mod, "_load_linear", lambda: linear)
    for i in range(mod.RETRY_CAP):
        mod.drain_queued_alerts(limit=1, now=2000.0 + i)
    code, line = mod.file_alert(POISON, now=3000.0)
    assert code == mod.EXIT_FAILED
    assert "queued for retry" not in line, line
    assert "/linear-drain" in line and POISON in line, line


def test_with_no_queue_a_failed_create_says_so(monkeypatch, tmp_path):
    monkeypatch.setattr(mod, "_state_dir", lambda: str(tmp_path))
    monkeypatch.delenv("KIPI_LINEAR_QUEUE", raising=False)
    monkeypatch.setattr(mod, "_load_linear", lambda: FailingCreate())
    code, line = mod.file_alert(AUTOCOMMIT[0], now=1000.0)
    assert code == mod.EXIT_FAILED
    assert "NOT queued" in line and AUTOCOMMIT[0] in line


DISK_A = ("[consulting] disk-janitor: internal disk still at 4.1 GB free after cleanup (floor 5 GB); "
          "junk rules are exhausted; largest under ~: ~/projects 44.2 GB; ~/Library 17.0 GB")
DISK_B = ("[consulting] disk-janitor: internal disk still at 3.7 GB free after cleanup (floor 5 GB); "
          "junk rules are exhausted; largest under ~: ~/.local 12.9 GB; ~/projects 45.0 GB; TIMEOUT .cache")


def test_disk_janitor_census_does_not_split_the_ticket():
    """ASK-5453: the census tail varies daily; without this every firing opened a ticket."""
    assert mod.fingerprint(DISK_A) == mod.fingerprint(DISK_B)
    assert mod.fingerprint(DISK_A) != mod.fingerprint("[consulting] disk-janitor: 2 delete errors on run x")


# --- the detector precision floor (ASK-7789) ---------------------------------
#
# Node shapes are the live response of PRECISION_QUERY, read 2026-12-20: a worked
# ticket is state.type "completed" with a GitHub attachment whose metadata.status
# is "merged" (ASK-7106 -> kipi-system PR #1232 on the board that day).

_CLOSE_CLOCK = iter(range(10**6))


def _node(title, state_type, merged=False, name=None, pr_status=None, closed_at=None):
    """closed_at defaults to a fresh hour per call, so separately built tickets
    never look like one bulk sweep. `[_node(...)] * n` repeats ONE close time."""
    if closed_at is None:
        closed_at = 1_790_000_000 + 3600 * next(_CLOSE_CLOCK)
    when = datetime.datetime.fromtimestamp(closed_at, datetime.timezone.utc).isoformat()
    status = "merged" if merged else pr_status
    atts = ([{"url": "https://github.com/assafkip/kipi-system/pull/1232",
              "metadata": {"status": status, "number": 1232}}] if status else [])
    return {"identifier": "ASK-1", "title": title[:110],
            "state": {"type": state_type, "name": name or state_type},
            "completedAt": when if state_type == "completed" else None,
            "canceledAt": when if state_type == "canceled" else None,
            "attachments": {"nodes": atts}}


# Detector A: the auto-commit shape, 12 closed, 1 fixed by a PR.
# Detector B: the carve-out shape, 12 closed, 8 fixed.
DETECTOR_A = ([_node(AUTOCOMMIT[0], "completed", merged=True)]
              + [_node(AUTOCOMMIT[1], "canceled", name="Canceled")] * 6
              + [_node(AUTOCOMMIT[2], "canceled", name="Duplicate")] * 3
              + [_node(AUTOCOMMIT[3], "completed")]        # Done, no PR
              # Done with a PR that was closed unmerged: not a fix.
              + [_node(AUTOCOMMIT[3], "completed", pr_status="closed")])
DETECTOR_B = ([_node(CARVEOUT[0], "completed", merged=True)] * 8
              + [_node(CARVEOUT[1], "canceled")] * 4)


def _write_floor(state_dir, nodes, computed_at):
    report = mod.detector_precision(nodes) if hasattr(mod, "detector_precision") else {}
    floored = mod.below_floor(report) if hasattr(mod, "below_floor") else [
        mod.alert_detector(AUTOCOMMIT[0])]
    (state_dir / "precision-floor.json").write_text(json.dumps({
        "computed_at": computed_at, "detectors": report, "floored": floored}))


def test_precision_floor_reproducer_a_digests_b_files(isolated_state, monkeypatch):
    """The ticket's reproducer, end to end through file_alert: A (1 of 12) goes to
    its digest, B (8 of 12) files its own ticket."""
    _write_floor(isolated_state, DETECTOR_A + DETECTOR_B, computed_at=1000.0)
    fake = FakeLinear()
    monkeypatch.setattr(mod, "_load_linear", lambda: fake)

    code, line = mod.file_alert(AUTOCOMMIT[0], now=2000.0)
    assert code == mod.EXIT_OK and line.startswith("digested into"), line
    assert "precision floor" in line
    assert fake.create_input["title"].startswith("Low-precision detector digest: ")
    assert mod.alert_detector(AUTOCOMMIT[0]) in fake.create_input["title"]
    assert "Fix the detector" in fake.create_input["description"]

    code, line = mod.file_alert(CARVEOUT[0], now=2001.0)
    assert code == mod.EXIT_OK and line.startswith("filed ASK-"), line
    assert fake.created == 2      # one digest for A, one ticket for B


def test_precision_floor_spends_no_budget_slot(isolated_state, monkeypatch):
    _write_floor(isolated_state, DETECTOR_A, computed_at=1000.0)
    monkeypatch.setattr(mod, "_load_linear", lambda: FakeLinear())
    mod.file_alert(AUTOCOMMIT[0], now=2000.0)
    tally = mod._read_state(mod._budget_key(2000.0))
    assert int(tally.get("global", 0)) == 0, tally


def test_precision_report_counts_merged_prs_only():
    report = mod.detector_precision(DETECTOR_A + DETECTOR_B)
    a, b = report[mod.alert_detector(AUTOCOMMIT[0])], report[mod.alert_detector(CARVEOUT[0])]
    assert (a["worked"], a["total"]) == (1, 12)
    assert (b["worked"], b["total"]) == (8, 12)
    assert mod.below_floor(report) == [mod.alert_detector(AUTOCOMMIT[0])]


def test_open_tickets_and_digests_are_not_scored():
    nodes = [_node(AUTOCOMMIT[0], "backlog"), _node(AUTOCOMMIT[0], "started"),
             _node(mod.DIGEST_TITLE, "canceled"),
             _node(mod.PRECISION_DIGEST_TITLE.format(detector="x"), "canceled")]
    assert mod.detector_precision(nodes) == {}


def test_a_small_sample_is_never_floored():
    """The minimum sample is the guard against muting a detector on 3 tickets.
    Kills the mutant that drops PRECISION_MIN_SAMPLE."""
    few = DETECTOR_A[1:10]        # 9 closed, 0 worked
    report = mod.detector_precision(few)
    assert report[mod.alert_detector(AUTOCOMMIT[0])]["total"] == mod.PRECISION_MIN_SAMPLE - 1
    assert mod.below_floor(report) == []


def test_spillover_and_exempt_detectors_are_never_floored(isolated_state, monkeypatch):
    red = "main is red on the full suite: 3 failed [2026-12-20 10:00:00 PST]"
    nodes = [_node(red, "canceled")] * 12
    report = mod.detector_precision(nodes)
    assert mod.below_floor(report) == []
    # Even a hand-written list naming it cannot stop an exempt alert filing.
    (isolated_state / "precision-floor.json").write_text(json.dumps({
        "computed_at": 1000.0, "detectors": report,
        "floored": [mod.alert_detector(red)]}))
    monkeypatch.setattr(mod, "_load_linear", lambda: FakeLinear())
    code, line = mod.file_alert(red, now=2000.0)
    assert line.startswith("filed ASK-"), line


def test_a_stale_floor_list_fails_toward_filing(isolated_state, monkeypatch):
    _write_floor(isolated_state, DETECTOR_A, computed_at=1000.0)
    monkeypatch.setattr(mod, "_load_linear", lambda: FakeLinear())
    later = 1000.0 + mod.PRECISION_STALE_HOURS * 3600 + 1
    code, line = mod.file_alert(AUTOCOMMIT[0], now=later)
    assert line.startswith("filed ASK-"), line


class PagedLinear(FakeLinear):
    """FakeLinear plus the precision query, served in two pages."""

    def __init__(self, pages):
        super().__init__()
        self.pages = pages
        self.reads = 0

    def graphql(self, query, variables):
        if "kipi-alert-promoted" in query:
            i = self.reads
            self.reads += 1
            last = i == len(self.pages) - 1
            return {"issues": {"nodes": self.pages[i], "pageInfo": {
                "hasNextPage": not last, "endCursor": None if last else f"c{i}"}}}
        return super().graphql(query, variables)


def test_refresh_reads_every_page_and_recovers_a_detector(isolated_state):
    """The floor list's one writer: pages are all read, a detector back over the
    floor leaves the list on the next read, and a fresh list is not re-read."""
    ln = PagedLinear([DETECTOR_A[:6], DETECTOR_A[6:]])
    said = mod.refresh_precision_floor(ln, now=1000.0)
    assert ln.reads == 2 and mod.alert_detector(AUTOCOMMIT[0]) in said
    assert mod.precision_floored(mod.alert_detector(AUTOCOMMIT[0]), 1001.0) is not None
    assert mod.refresh_precision_floor(ln, now=1000.0 + 3600) is None   # still fresh

    fixed = [_node(AUTOCOMMIT[0], "completed", merged=True)] * 12
    later = 1000.0 + mod.PRECISION_REFRESH_HOURS * 3600
    mod.refresh_precision_floor(PagedLinear([fixed]), now=later)
    assert mod.precision_floored(mod.alert_detector(AUTOCOMMIT[0]), later + 1) is None


def test_a_fixture_state_dir_never_starts_a_live_read(isolated_state, monkeypatch):
    started = []
    monkeypatch.setattr(mod.subprocess, "Popen", lambda *a, **k: started.append(a))
    assert mod._spawn_precision_refresh(1000.0) is None
    assert started == []


def test_the_unknown_bucket_is_never_floored():
    """alert_detector's fallback pools unparsable lines; it names no detector."""
    nodes = [_node("12345 #6789", "canceled")] * 12
    report = mod.detector_precision(nodes)
    assert list(report) == ["unknown"] and report["unknown"]["klass"] == "budgeted"
    assert mod.below_floor(report) == []


def test_a_bulk_sweep_is_unread_not_noise():
    """ASK-7789 r2: 10 tickets canceled inside one sweep say nothing about the
    detector. They leave the denominator, so 12 closed is 2 scored, no verdict."""
    t = 1_790_000_000
    sweep = [_node(AUTOCOMMIT[1], "canceled", closed_at=t + 20 * i) for i in range(10)]
    rest = [_node(AUTOCOMMIT[0], "completed", merged=True), _node(AUTOCOMMIT[2], "canceled")]
    row = mod.detector_precision(sweep + rest)[mod.alert_detector(AUTOCOMMIT[0])]
    assert (row["worked"], row["total"], row["unread"]) == (1, 2, 10)
    assert mod.below_floor(mod.detector_precision(sweep + rest)) == []


def test_nine_closes_together_are_not_a_sweep():
    t = 1_790_000_000
    nine = [_node(AUTOCOMMIT[1], "canceled", closed_at=t + i) for i in range(9)]
    assert mod.swept(nine) == set()
    assert len(mod.swept(nine + [_node(AUTOCOMMIT[1], "canceled", closed_at=t + 9)])) == 10


def test_a_digest_close_never_completes_a_sweep():
    t = 1_790_000_000
    nine = [_node(AUTOCOMMIT[1], "canceled", closed_at=t + i) for i in range(9)]
    digest = _node(mod.DIGEST_TITLE, "canceled", closed_at=t + 9)
    row = mod.detector_precision(nine + [digest])[mod.alert_detector(AUTOCOMMIT[1])]
    assert (row["total"], row["unread"]) == (9, 0)
