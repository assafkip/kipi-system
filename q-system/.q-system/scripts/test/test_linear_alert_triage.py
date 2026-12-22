#!/usr/bin/env python3
"""Pins the ONE property linear-alert-triage.py exists to create: after a
promotion, BOTH refusing readers accept the issue.

The readers are not reimplemented here. linear-worker.sh's is_fleet_alert lives
inside a bash heredoc and cannot be imported, so its Python text is EXTRACTED
FROM THE SHIPPED FILE and exec'd. A hand-written copy of that predicate would
pass this test forever while the real one drifted -- which is precisely the
"two substring tests in two places is how they drift" failure the drafter's own
docstring names.
"""
import importlib.util
import os
import re
import sys
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent


def _load(name, filename):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / filename)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# alert_triage_mutants.py points this at a copy with one fix reverted, to show
# the pin for that defect goes RED. Unset, it is the shipped script.
UNDER_TEST = os.environ.get("KIPI_ALERT_TRIAGE_UNDER_TEST")
if UNDER_TEST:
    _spec = importlib.util.spec_from_file_location("triage", UNDER_TEST)
    triage = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(triage)
else:
    triage = _load("triage", "linear-alert-triage.py")
drafter = _load("drafter", "linear-dor-drafter.py")


def worker_is_fleet_alert():
    """is_fleet_alert, lifted verbatim out of linear-worker.sh."""
    src = (SCRIPTS / "linear-worker.sh").read_text(encoding="utf-8")
    m = re.search(r"^ALERT_MARKER = .*?^def is_fleet_alert\(i\):.*?^    return False$",
                  src, re.S | re.M)
    if not m:
        raise AssertionError(
            "could not locate is_fleet_alert in linear-worker.sh -- the extraction "
            "anchor moved, so this test is no longer reading the shipped predicate")
    ns = {}
    exec(compile(m.group(0), "linear-worker.sh:is_fleet_alert", "exec"), ns)
    return ns["is_fleet_alert"]


IS_FLEET_ALERT = worker_is_fleet_alert()

ALERT_DESC = (
    "Filed automatically by the fleet alert path.\n\n"
    "```\nmain is RED and the auto-merge lane is still live\n```\n\n"
    "<!-- kipi-alert-fingerprint: 6f1a2b3c4d5e -->"
)


def as_issue(desc, labels=("owner:sana", "needs-triage"), project="kipi-system",
             state="backlog"):
    return {"identifier": "ASK-9999", "id": "u", "description": desc,
            "state": {"type": state},
            "project": {"name": project} if project else None,
            "labels": {"nodes": [{"id": f"id-{n}", "name": n} for n in labels]}}


def _worker_ready(repo_project="kipi-system"):
    """ready(), lifted VERBATIM out of linear-worker.sh.

    The first version of this helper was hand-written and omitted
    blocked:capability and the project check, which is the same subset bug codex
    found in promotion_refusal. A test carrying its own copy of the predicate
    cannot detect that the real one has a condition the code under test lacks."""
    src = (SCRIPTS / "linear-worker.sh").read_text(encoding="utf-8")
    m = re.search(r"^def ready\(i\):.*?^    return \"## Definition of Ready\" in d "
                  r"or \"Definition of Ready\" in d$", src, re.S | re.M)
    if not m:
        raise AssertionError("could not locate ready() in linear-worker.sh")
    ns = {"is_fleet_alert": IS_FLEET_ALERT, "repo_project": repo_project,
          "project_of": lambda i: ((i.get("project") or {}).get("name") or "")}
    exec(compile("def in_this_repo(i):\n    return project_of(i) == repo_project\n",
                 "worker:in_this_repo", "exec"), ns)
    exec(compile(m.group(0), "linear-worker.sh:ready", "exec"), ns)
    return ns["ready"]


worker_ready = _worker_ready()


DOR = "## Definition of Ready\n\n- Reproducer: `gh pr checks`\n- Done: main is green\n"


class TestPromotionUnblocksBothReaders(unittest.TestCase):

    def test_negative_self_test_alert_is_refused_by_both(self):
        """The bad case must be RED first, or nothing below proves anything."""
        self.assertTrue(IS_FLEET_ALERT(as_issue(ALERT_DESC)),
                        "worker predicate did not see the alert marker")
        self.assertTrue(drafter.is_alert_ticket(ALERT_DESC),
                        "drafter predicate did not see the alert marker")
        self.assertIsNone(drafter.selection_mode(as_issue(ALERT_DESC)),
                          "drafter would have drafted an alert ticket")
        self.assertFalse(worker_ready(as_issue(ALERT_DESC)),
                         "worker would have picked an alert ticket")

    def test_a_dor_alone_does_not_unblock_it(self):
        """The founder's proposed fix, tested rather than argued: emitting a DoR
        from alert-to-linear.py changes NOTHING, because is_fleet_alert is
        evaluated before the DoR is ever looked at."""
        with_dor = ALERT_DESC + "\n\n" + DOR
        self.assertIn("Definition of Ready", with_dor)
        self.assertFalse(worker_ready(as_issue(with_dor)),
                         "a DoR on a still-marked alert must remain refused")
        self.assertIsNone(drafter.selection_mode(as_issue(with_dor)))

    def test_promotion_makes_both_readers_accept(self):
        body = triage.promote_body(ALERT_DESC, DOR, "6f1a2b3c4d5e", "real, scoped.")
        self.assertFalse(IS_FLEET_ALERT(as_issue(body)),
                         "worker still refuses a promoted issue")
        self.assertFalse(drafter.is_alert_ticket(body),
                         "drafter still refuses a promoted issue")
        self.assertTrue(worker_ready(as_issue(body, labels=("owner:sana",))),
                        "promoted issue is not in the worker ready set")

    def test_audit_marker_does_not_retrip_either_reader(self):
        body = triage.promote_body(ALERT_DESC, DOR, "6f1a2b3c4d5e", "")
        self.assertIn("kipi-alert-promoted", body,
                      "provenance was dropped; promotion must stay auditable")
        self.assertFalse(IS_FLEET_ALERT(as_issue(body)))
        self.assertFalse(drafter.is_alert_ticket(body))

    def test_strip_removes_every_marker_not_just_the_first(self):
        two = ALERT_DESC + "\n<!-- kipi-alert-fingerprint: second -->\n"
        self.assertFalse(triage.is_alert_ticket(triage.strip_alert_marker(two)),
                         "a second marker survived the strip")

    def test_strip_does_not_eat_text_between_two_comments(self):
        d = ("<!-- kipi-alert-fingerprint: aa -->\nKEEP THIS LINE\n"
             "<!-- something-else: bb -->")
        out = triage.strip_alert_marker(d)
        self.assertIn("KEEP THIS LINE", out)
        self.assertIn("something-else", out)

    def test_fingerprint_is_recovered_for_the_audit_line(self):
        self.assertEqual(triage.alert_fingerprint(ALERT_DESC), "6f1a2b3c4d5e")


class FakeLinear:
    """Records every mutation so a test can assert what was NOT sent."""

    def __init__(self, comment_ok=True, update_ok=True):
        self.calls = []
        self.comment_ok = comment_ok
        self.update_ok = update_ok

    def graphql(self, query, variables):
        self.calls.append((query, variables))
        if "commentCreate" in query:
            return {"commentCreate": {"success": self.comment_ok}}
        if "teams(" in query:
            return {"teams": {"nodes": [{"states": {"nodes": [
                {"id": "cancel-id", "name": "Canceled", "type": "canceled"}]}}]}}
        if "issueLabels" in query:
            return {"issueLabels": {"nodes": [{"id": "held-id", "name": "triage:held"}]}}
        if "issueUpdate" in query:
            return {"issueUpdate": {"success": self.update_ok,
                                    "issue": {"identifier": "ASK-9"}}}
        if "issue(" in query:
            return {"issue": {"id": "issue-id", "identifier": "ASK-9",
                              "description": ALERT_DESC,
                              "labels": {"nodes": []}}}
        return {}

    def sent(self, needle):
        return any(needle in q for q, _ in self.calls)


class TestCloseIsNeverSilent(unittest.TestCase):
    """codex review of PR #268, major 2. do_close sent the rationale comment and
    discarded the result, so commentCreate.success=false still fell through to the
    close and printed CLOSED. Getting the ORDER right is not enough; the first
    write's result has to be read."""

    def test_close_refuses_when_the_rationale_comment_fails(self):
        f = FakeLinear(comment_ok=False)
        with self.assertRaises(RuntimeError) as cm:
            triage.do_close(f, {"id": "issue-id", "identifier": "ASK-9"},
                            "duplicate noise", True)
        self.assertIn("refusing to close", str(cm.exception))
        self.assertFalse(f.sent("issueUpdate"),
                         "the close mutation was sent despite the comment failing")

    def test_close_still_works_when_the_comment_lands(self):
        """Negative control: the guard must not block the good path."""
        f = FakeLinear(comment_ok=True)
        out = triage.do_close(f, {"id": "issue-id", "identifier": "ASK-9"},
                              "duplicate noise", True)
        self.assertIn("CLOSED", out.line)
        self.assertTrue(out.wrote)
        self.assertTrue(f.sent("issueUpdate"))


class TestPromotedIssuesAreActuallySelectable(unittest.TestCase):
    """codex round 4, major 1. Promotion strips the alert marker BEFORE the body is
    validated, so a promotion that omits the DoR heading leaves the issue out of the
    triage pool and still refused by the worker: promoted and unselectable."""

    def test_a_model_body_opening_with_another_heading_still_gets_a_dor(self):
        body = triage.promote_body(ALERT_DESC, "## Problem\n\nthe parser stalls",
                                   "fp", "")
        self.assertIn("Definition of Ready", body,
                      "a body starting with '## Problem' shipped no DoR")
        self.assertTrue(worker_ready(as_issue(body, labels=("owner:sana",))),
                        "promoted issue is not selectable by the worker")

    def test_a_body_that_already_has_the_heading_is_not_doubled(self):
        body = triage.promote_body(ALERT_DESC, DOR, "fp", "")
        self.assertEqual(body.count("Definition of Ready"), 1,
                         "the DoR heading was duplicated")
        self.assertTrue(worker_ready(as_issue(body, labels=("owner:sana",))))

    def test_a_lower_level_heading_counts(self):
        """### Definition of Ready is still a DoR; only structure matters."""
        body = triage.promote_body(ALERT_DESC, "### Definition of Ready\n\n- x",
                                   "fp", "")
        self.assertEqual(body.count("Definition of Ready"), 1)



class TestPromotionRequiresASelectableOwner(unittest.TestCase):
    """codex round 9. linear-worker.sh refuses on `owner:sana not in labels`
    BEFORE it reads the description, and alert-to-linear.py tolerates a failed
    label resolution. Promoting such an alert strips the marker (removing it from
    this tool's pool) while the worker still refuses it."""

    def _fake(self, labels):
        class L:
            def __init__(s): s.calls = []
            def graphql(s, q, v):
                s.calls.append((q, v))
                if "issue(" in q:
                    return {"issue": {"id": "u", "identifier": "ASK-1",
                            "description": ALERT_DESC,
                            "project": {"name": "kipi-system"},
                            "labels": {"nodes": [{"id": f"i{n}", "name": n}
                                                 for n in labels]}}}
                if "issueUpdate" in q:
                    return {"issueUpdate": {"success": True, "issue": {"identifier": "ASK-1"}}}
                return {}
            def wrote(s): return [q for q, _ in s.calls if "issueUpdate" in q]
        return L()

    def test_an_alert_without_owner_sana_is_not_promoted(self):
        f = self._fake(("needs-triage",))
        out = triage.do_promote(f, {"identifier": "ASK-1"}, DOR, "why", True)
        self.assertFalse(out.wrote)
        self.assertIn("owner:sana", out.line)
        self.assertEqual(f.wrote(), [],
                         "an unselectable issue was promoted out of the pool")

    def test_a_normal_alert_still_promotes(self):
        """Negative control: the guard must not block the ordinary path."""
        f = self._fake(("owner:sana", "needs-triage"))
        out = triage.do_promote(f, {"identifier": "ASK-1"}, DOR, "why", True)
        self.assertTrue(out.wrote)
        self.assertEqual(len(f.wrote()), 1)


class TestCloseOnlyTouchesAlerts(unittest.TestCase):
    """codex review of PR #275. do_promote always re-read and checked; do_close
    never did, so a mistyped identifier could CANCEL unrelated founder work. Both
    functions looked equally careful and only one was."""

    def _fake(self, desc, comments=(), close_ok=True):
        class L:
            def __init__(s): s.calls = []
            def graphql(s, q, v):
                s.calls.append((q, v))
                if "comments(first" in q:
                    return {"issue": {"comments": {"nodes": [{"body": b} for b in comments]}}}
                if "issue(" in q:
                    return {"issue": {"id": "u", "identifier": "ASK-9",
                                      "description": desc, "labels": {"nodes": []}}}
                if "commentCreate" in q:
                    return {"commentCreate": {"success": True}}
                if "teams(" in q:
                    return {"teams": {"nodes": [{"states": {"nodes": [
                        {"id": "c", "name": "Canceled", "type": "canceled"}]}}]}}
                if "issueUpdate" in q:
                    return {"issueUpdate": {"success": close_ok}}
                return {}
            def sent(s, n): return any(n in q for q, _ in s.calls)
            def comments_posted(s):
                return [v for q, v in s.calls if "commentCreate" in q]
        return L()

    def test_close_refuses_anything_that_is_not_an_alert(self):
        f = self._fake("A real founder issue with no alert marker at all.")
        out = triage.do_close(f, {"id": "u", "identifier": "ASK-9"}, "typo", True)
        self.assertFalse(out.wrote)
        self.assertIn("not an alert", out.line)
        self.assertFalse(f.sent("issueUpdate"), "unrelated work was cancelled")
        self.assertFalse(f.sent("commentCreate"), "it commented on unrelated work")

    def test_close_still_works_on_a_real_alert(self):
        """Negative control: the guard must not block the ordinary path."""
        f = self._fake(ALERT_DESC)
        out = triage.do_close(f, {"id": "u", "identifier": "ASK-9"}, "noise", True)
        self.assertTrue(out.wrote)
        self.assertIn("CLOSED", out.line)

    def test_a_retry_does_not_post_a_second_rationale(self):
        """The close can fail after the comment lands, leaving the rationale on an
        open issue. A retry used to add another identical copy."""
        prior = triage.CLOSE_MARKER + "\nTriage decision ... earlier attempt"
        f = self._fake(ALERT_DESC, comments=(prior,))
        triage.do_close(f, {"id": "u", "identifier": "ASK-9"}, "noise", True)
        self.assertEqual(f.comments_posted(), [],
                         "a second identical rationale was posted on retry")

    def test_the_rationale_is_worded_as_a_decision_not_a_finished_close(self):
        """It may end up sitting on an issue that is still open, so it must not
        assert a state that did not happen."""
        f = self._fake(ALERT_DESC)
        triage.do_close(f, {"id": "u", "identifier": "ASK-9"}, "noise", True)
        body = f.comments_posted()[0]["input"]["body"]
        self.assertIn(triage.CLOSE_MARKER, body, "the retry key is missing")
        self.assertIn("Triage decision", body)
        self.assertIn("still open", body,
                      "the note does not tell a reader what an open issue means")


class TestCliHelpMatchesReality(unittest.TestCase):
    def test_the_cli_does_not_advertise_a_verb_it_lacks(self):
        """codex review of PR #275, minor. The usage line still promised 'hold the
        rest' after the unattended lane was split out to ASK-1133.

        The verbs are READ FROM THE PARSER that owns them, not restated here: a
        literal list in this test would agree on the day it was written and then
        keep asserting the old contract."""
        cli = (SCRIPTS.parent.parent.parent / "kipi").read_text(encoding="utf-8")
        usage = [l for l in cli.split("\n") if "kipi alert-triage" in l and "echo" in l]
        self.assertTrue(usage, "the verb is no longer documented at all")
        m = re.search(r"alert-triage <([^>]+)>", usage[0])
        self.assertTrue(m, "the usage line no longer names its verbs")
        advertised = set(m.group(1).split("|"))
        real = set(next(a for a in triage.build_parser()._actions
                        if a.dest == "verb").choices or ())
        self.assertTrue(real, "derived an empty verb set from the parser")
        self.assertEqual(advertised, real,
                         "the CLI usage and the script's parser disagree on the verbs")


class TestCloseRacingAPromotion(unittest.TestCase):
    """codex review of PR #275 round 2. Linear has no CAS, so no ordering of
    checks closes the window between the last alert check and the close. ASK-1126
    already says a point-in-time check cannot make a shared mutable resource safe.
    So the act is verified AFTERWARDS and compensated."""

    def _fake(self, descs, reopen_ok=True):
        """`descs` is consumed one per reread, so the issue can change mid-flight."""
        seq = list(descs)
        class L:
            def __init__(s): s.calls = []; s.state = []
            def graphql(s, q, v):
                s.calls.append((q, v))
                if "comments(first" in q:
                    return {"issue": {"comments": {"nodes": []}}}
                if "issue(" in q:
                    d = seq.pop(0) if seq else ALERT_DESC
                    return {"issue": {"id": "u", "identifier": "ASK-9",
                                      "description": d, "labels": {"nodes": []}}}
                if "commentCreate" in q:
                    return {"commentCreate": {"success": True}}
                if "teams(" in q:
                    return {"teams": {"nodes": [{"states": {"nodes": [
                        {"id": "c", "name": "Canceled", "type": "canceled"},
                        {"id": "b", "name": "Backlog", "type": "backlog"}]}}]}}
                if "issueUpdate" in q:
                    s.state.append(v["input"].get("stateId"))
                    return {"issueUpdate": {"success": reopen_ok or
                                            v["input"].get("stateId") == "c"}}
                return {}
        return L()

    def test_a_promotion_landing_before_the_close_stops_it(self):
        promoted = triage.promote_body(ALERT_DESC, DOR, "fp", "")
        # reread #1 (alert gate) sees an alert; reread #2 (final check) sees a promotion
        f = self._fake([ALERT_DESC, promoted])
        out = triage.do_close(f, {"id": "u", "identifier": "ASK-9"}, "noise", True)
        self.assertFalse(out.wrote)
        self.assertIn("promoted", out.line)
        self.assertEqual(f.state, [], "executable work was cancelled")

    def test_a_promotion_landing_after_the_close_is_undone(self):
        promoted = triage.promote_body(ALERT_DESC, DOR, "fp", "")
        # gate ok, final check ok, and only the POST-close read sees the promotion
        f = self._fake([ALERT_DESC, ALERT_DESC, promoted])
        out = triage.do_close(f, {"id": "u", "identifier": "ASK-9"}, "noise", True)
        self.assertFalse(out.wrote)
        self.assertIn("UNDONE", out.line)
        self.assertIn("b", f.state, "the close was not compensated with a reopen")

    def test_an_ordinary_close_still_works(self):
        """Negative control: three clean reads must still close, once."""
        f = self._fake([ALERT_DESC, ALERT_DESC, ALERT_DESC])
        out = triage.do_close(f, {"id": "u", "identifier": "ASK-9"}, "noise", True)
        self.assertTrue(out.wrote)
        self.assertEqual(f.state, ["c"], "it closed more than once or not at all")


class TestExplicitVerbsReportSkips(unittest.TestCase):
    """codex review of PR #275 round 2. main() is run_triage's sibling and kept the
    identical skip-as-success defect after run_triage was fixed for it."""

    def test_main_exit_contract_is_covered_behaviourally(self):
        """Replaced by TestMainExitCodeBehaviour, which drives main() instead of
        grepping its source (codex r5 minor: the source test stayed green when
        the contract was deleted)."""
        self.assertTrue(hasattr(triage, "main"))


class TestUnverifiedCloseSaysSo(unittest.TestCase):
    """codex review of PR #275 round 3. A failed post-close re-read fell through
    to CLOSED, so the safety check was skipped and its success reported anyway."""

    def _fake(self, reads):
        seq = list(reads)
        class L:
            def __init__(s): s.calls = []
            def graphql(s, q, v):
                s.calls.append((q, v))
                if "comments(first" in q:
                    return {"issue": {"comments": {"nodes": []}}}
                if "issue(" in q:
                    d = seq.pop(0) if seq else ALERT_DESC
                    if d is None:
                        raise RuntimeError("transport failure on the verify read")
                    return {"issue": {"id": "u", "identifier": "ASK-9",
                                      "description": d, "labels": {"nodes": []}}}
                if "commentCreate" in q:
                    return {"commentCreate": {"success": True}}
                if "teams(" in q:
                    return {"teams": {"nodes": [{"states": {"nodes": [
                        {"id": "c", "name": "Canceled", "type": "canceled"},
                        {"id": "b", "name": "Backlog", "type": "backlog"}]}}]}}
                if "issueUpdate" in q:
                    return {"issueUpdate": {"success": True}}
                return {}
        return L()

    def test_a_failed_verify_read_is_reported_not_swallowed(self):
        # gate ok, final check ok, POST-close read fails
        f = self._fake([ALERT_DESC, ALERT_DESC, None])
        out = triage.do_close(f, {"id": "u", "identifier": "ASK-9"}, "noise", True)
        self.assertTrue(out.wrote, "the close did happen, so it must not claim otherwise")
        self.assertIn("UNVERIFIED", out.line,
                      "a skipped verification was reported as a verified close")

    def test_a_clean_close_does_not_say_unverified(self):
        """Negative control."""
        f = self._fake([ALERT_DESC, ALERT_DESC, ALERT_DESC])
        out = triage.do_close(f, {"id": "u", "identifier": "ASK-9"}, "noise", True)
        self.assertTrue(out.wrote)
        self.assertNotIn("UNVERIFIED", out.line)

    def test_promotion_comment_matches_the_mutation_it_makes(self):
        """The stale 'drop the hold too' comment survived the split while the
        payload reverted to needs-triage only. A comment describing a mutation
        the code does not make teaches a reader to distrust the comments."""
        import inspect
        body = inspect.getsource(triage).split("def do_promote(")[1].split("\ndef ")[0]
        if "HELD_LABEL" not in body:
            self.assertNotIn("triage:held", body,
                             "the comment promises to clear a label the payload leaves")


class TestPromotionRefusesUnroutableWork(unittest.TestCase):
    """codex review of PR #275 round 4. The project check lived in the unattended
    pool filter and never in do_promote, so a hand promotion still stripped the
    alert marker off an issue no checkout can ever serve."""

    def _issue(self, project, labels=("owner:sana",)):
        return {"identifier": "ASK-1", "id": "u", "description": ALERT_DESC,
                "project": {"name": project} if project else None,
                "labels": {"nodes": [{"id": "x", "name": n} for n in labels]}}

    def test_a_projectless_alert_is_refused(self):
        r = triage.promotion_refusal(self._issue(None))
        self.assertIsNotNone(r)
        self.assertIn("no project", r)

    def test_an_empty_project_name_is_refused(self):
        self.assertIsNotNone(triage.promotion_refusal(self._issue("   ")))

    def test_a_routable_alert_passes(self):
        """Negative control: all three preconditions satisfied."""
        self.assertIsNone(triage.promotion_refusal(self._issue("kipi-system")))

    def test_every_precondition_lives_in_one_function(self):
        """The reason this class of defect kept recurring: preconditions were
        open-coded per verb, so each new one landed in whichever function the
        reviewer named. do_promote must not grow its own."""
        import inspect
        body = inspect.getsource(triage).split("def do_promote(")[1].split("\ndef ")[0]
        self.assertIn("promotion_refusal(", body)
        for leaked in ("OWNER_LABEL not in", 'get("project")'):
            self.assertNotIn(leaked, body,
                             "a precondition is open-coded in do_promote instead of "
                             "promotion_refusal, where its sibling cannot see it")


class TestCloseRefusesOnAFailedFreshnessRead(unittest.TestCase):
    """codex review of PR #275 round 4. Round 3 fixed this on the POST-close read
    and I left the PRE-close read alone: the sibling pattern, again."""

    def test_a_failed_pre_close_read_does_not_permit_the_close(self):
        seq = [ALERT_DESC, None]
        class L:
            def __init__(s): s.calls = []
            def graphql(s, q, v):
                s.calls.append((q, v))
                if "comments(first" in q:
                    return {"issue": {"comments": {"nodes": []}}}
                if "issue(" in q:
                    d = seq.pop(0) if seq else ALERT_DESC
                    if d is None:
                        raise RuntimeError("transport failure on the freshness read")
                    return {"issue": {"id": "u", "identifier": "ASK-9",
                                      "description": d, "labels": {"nodes": []}}}
                if "commentCreate" in q:
                    return {"commentCreate": {"success": True}}
                if "teams(" in q:
                    return {"teams": {"nodes": [{"states": {"nodes": [
                        {"id": "c", "name": "Canceled", "type": "canceled"}]}}]}}
                if "issueUpdate" in q:
                    return {"issueUpdate": {"success": True}}
                return {}
        f = L()
        out = triage.do_close(f, {"id": "u", "identifier": "ASK-9"}, "noise", True)
        self.assertFalse(out.wrote)
        self.assertFalse(any("issueUpdate" in q for q, _ in f.calls),
                         "it closed without confirming the issue was still an alert")


class TestRefusalAgreesWithTheRealWorker(unittest.TestCase):
    """codex review of PR #275 round 5, major. Centralising the preconditions was
    only half the fix: the list itself was the SUBSET that had come up in review,
    missing owner:assaf, needs-scope, blocked:capability and the state type. So
    promote reported PROMOTED, stripped the alert marker, and left an issue the
    worker still refuses.

    This test does not re-list the conditions. It asserts the PROPERTY: anything
    promotion_refusal lets through must be accepted by linear-worker.sh's own
    ready(), extracted from the shipped file. A condition added to the worker, or
    dropped from here, breaks it."""

    SHAPES = [
        ("ordinary alert", {}),
        ("founder-owned", {"labels": ("owner:assaf", "owner:sana")}),
        ("no owner", {"labels": ("needs-triage",)}),
        ("needs-scope", {"labels": ("owner:sana", "needs-scope")}),
        ("blocked:capability", {"labels": ("owner:sana", "blocked:capability")}),
        ("started state", {"state": "started"}),
        ("completed state", {"state": "completed"}),
        ("no project", {"project": None}),
        ("wrong project", {"project": "some-other-repo"}),
    ]

    def test_anything_allowed_is_accepted_by_the_worker(self):
        allowed = 0
        for name, kw in self.SHAPES:
            issue = as_issue(ALERT_DESC, **kw)
            if triage.promotion_refusal(issue) is not None:
                continue
            allowed += 1
            promoted = dict(issue, description=triage.promote_body(
                issue["description"], DOR, "fp", ""))
            # ready() against the checkout that OWNS this issue's project.
            # in_this_repo() is per-checkout, not a global validity condition:
            # this tool is fleet-wide by design (--project is optional), so an
            # issue in another repo's project is legitimately promotable and a
            # dispatcher there picks it up. Pinning every shape to kipi-system
            # would assert something the system does not claim. What must hold
            # is that SOME checkout can serve it, which is why a projectless
            # issue is still refused: no checkout can ever match an empty name.
            ready = _worker_ready((issue.get("project") or {}).get("name") or "")
            self.assertTrue(ready(promoted),
                            f"promotion_refusal allowed {name!r}, but the worker's "
                            "own ready() still refuses it after promotion")
        self.assertGreater(allowed, 0,
                           "no shape was allowed, so this test proved nothing")

    def test_the_refusals_are_not_blanket(self):
        """Negative control: an ordinary alert must pass, or the check above is
        satisfied trivially by refusing everything."""
        self.assertIsNone(triage.promotion_refusal(as_issue(ALERT_DESC)))


class TestMainExitCodeBehaviour(unittest.TestCase):
    """codex r5 minor: the only test for main's exit contract asserted SOURCE
    substrings and stayed green when the contract was deleted. This drives main()
    and reads the code it returns."""

    def _main(self, argv, refusal_desc):
        import io, contextlib
        class LS:
            def graphql(s, q, v):
                if "comments(first" in q:
                    return {"issue": {"comments": {"nodes": []}}}
                if "issue(" in q:
                    return {"issue": {"id": "u", "identifier": "ASK-1",
                                      "description": refusal_desc,
                                      "state": {"type": "backlog"},
                                      "project": {"name": "kipi-system"},
                                      "labels": {"nodes": [
                                          {"id": "o", "name": "owner:sana"}]}}}
                if "issueUpdate" in q:
                    return {"issueUpdate": {"success": True, "issue": {"identifier": "ASK-1"}}}
                return {}
            def linear_api_key(s): return "k"
        orig_load, orig_ev = triage._load, triage.write_run_evidence
        triage._load = lambda n, f: LS()
        triage.write_run_evidence = lambda line: None
        argv_backup = sys.argv[:]
        sys.argv = ["linear-alert-triage.py"] + argv
        try:
            with contextlib.redirect_stdout(io.StringIO()), \
                 contextlib.redirect_stderr(io.StringIO()):
                return triage.main()
        finally:
            triage._load, triage.write_run_evidence = orig_load, orig_ev
            sys.argv = argv_backup

    def test_an_apply_that_writes_nothing_exits_nonzero(self):
        promoted = triage.promote_body(ALERT_DESC, DOR, "fp", "")
        rc = self._main(["promote", "ASK-1", "--dor", DOR, "--apply"], promoted)
        self.assertEqual(rc, 1, "promote --apply wrote nothing and reported success")

    def test_an_apply_that_writes_exits_zero(self):
        """Negative control."""
        rc = self._main(["promote", "ASK-1", "--dor", DOR, "--apply"], ALERT_DESC)
        self.assertEqual(rc, 0)


class TestFencedDorDoesNotCount(unittest.TestCase):
    """codex r5 minor. DOR_HEADING_RE claimed to mirror the drafter's
    find_dor_heading, which skips code fences, and did not. A DoR shown as an
    EXAMPLE inside a fence satisfied the bare regex, so promote_body added no
    real heading.

    Written because the first mutation run SURVIVED: reverting the fence fix left
    every test green, which means the fix was decoration until this existed."""

    FENCED = ("Here is the shape we want:\n\n"
              "```markdown\n## Definition of Ready\n\n- not a real one\n```\n\n"
              "That is only an example.")

    def test_a_fenced_dor_still_gets_a_real_heading(self):
        body = triage.promote_body(ALERT_DESC, self.FENCED, "fp", "")
        outside = triage._outside_fences(body)
        self.assertTrue(triage.DOR_HEADING_RE.search(outside),
                        "the only DoR heading is inside a code fence")

    def test_the_promoted_issue_is_still_worker_ready(self):
        body = triage.promote_body(ALERT_DESC, self.FENCED, "fp", "")
        self.assertTrue(worker_ready(as_issue(body, labels=("owner:sana",))))

    def test_an_unfenced_heading_is_not_duplicated(self):
        """Negative control: the fence skip must not make it add a second one."""
        body = triage.promote_body(ALERT_DESC, DOR, "fp", "")
        self.assertEqual(body.count("Definition of Ready"), 1)

    def test_outside_fences_blanks_only_the_fenced_span(self):
        out = triage._outside_fences("keep me\n```\nhide me\n```\nkeep me too")
        self.assertIn("keep me", out)
        self.assertIn("keep me too", out)
        self.assertNotIn("hide me", out)


# ---------------------------------------------------------------------------
# THE UNATTENDED LANE (ASK-1133).
#
# PR #268 took nine codex rounds and put seven of its eight majors in this lane.
# The ten defects it found are listed in ASK-1133, and each class below is named
# for the one it pins (D1..D10). Every one of them was shown RED against a build
# with that single fix reverted; `alert_triage_mutants.py` next to this file
# re-runs that proof.
# ---------------------------------------------------------------------------
import copy
import io
import plistlib
import subprocess
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

HAND_DOR = "## Definition of Ready\n\n- Promoted BY HAND while the lane ran\n"


def alert(ident, project="kipi-system", labels=("owner:sana", "needs-triage"),
          created="2026-08-01T00:00:00Z", desc=None):
    return {"id": f"uuid-{ident}", "identifier": ident, "title": f"alert {ident}",
            "url": "", "createdAt": created,
            # ONE MESSAGE PER IDENT (ASK-3823): the pre-pass closes an older alert
            # whose message repeats a newer one, so a shared message would turn
            # every multi-alert fixture into duplicates before the model ran.
            "description": desc if desc is not None
            else ALERT_DESC.replace("6f1a2b3c4d5e", f"fp-{ident}")
                           .replace("is still live\n", f"is still live ({ident})\n"),
            "state": {"name": "Backlog", "type": "backlog"},
            "project": {"name": project} if project else None,
            "labels": {"nodes": [{"id": f"lid-{n}", "name": n} for n in labels]}}


class Board:
    """The ASK team held in memory, mutated the way Linear mutates it.

    A label write is applied as a server-side DELTA (addedLabelIds /
    removedLabelIds); a description write replaces the whole body. The
    hold-versus-promotion race turns on exactly that difference, so a fake that
    applied them any other way would test nothing.

    `before[needle] = fn` runs fn(board) once, immediately before the first
    request whose text contains needle: that is how a concurrent promotion is
    landed inside a specific window.
    """

    def __init__(self, issues, team_labels=("owner:sana", "needs-triage"),
                 comment_ok=True, label_create_ok=True, update_ok=True):
        self.issues = {i["identifier"]: i for i in issues}
        self.team_labels = {n: f"lid-{n}" for n in team_labels}
        self.comments = {}
        # createdAt per comment, parallel to self.comments (ASK-4014: the hold's
        # exit orders comments). A comment seeded without a time reads as `now`.
        self.comment_at = {}
        self.now = "2026-11-08T03:00:00Z"
        self.calls = []
        self.before = {}
        self.comment_ok = comment_ok
        self.label_create_ok = label_create_ok
        self.update_ok = update_ok

    def _find(self, key):
        return next((i for i in self.issues.values()
                     if key in (i["identifier"], i["id"])), None)

    def _update(self, v):
        if not self.update_ok:
            return {"issueUpdate": {"success": False}}
        i, inp = self._find(v["id"]), v["input"]
        if "description" in inp:
            i["description"] = inp["description"]
        removed = set(inp.get("removedLabelIds") or [])
        nodes = [l for l in i["labels"]["nodes"] if l["id"] not in removed]
        names = {lid: n for n, lid in self.team_labels.items()}
        for lid in inp.get("addedLabelIds") or []:
            if lid not in {l["id"] for l in nodes}:
                nodes.append({"id": lid, "name": names[lid]})
        i["labels"]["nodes"] = nodes
        return {"issueUpdate": {"success": True,
                                "issue": {"identifier": i["identifier"]}}}

    def graphql(self, q, v):
        self.calls.append((q, copy.deepcopy(v)))
        for needle in [n for n in self.before if n in q]:
            self.before.pop(needle)(self)
        if "issueLabelCreate" in q:
            if not self.label_create_ok:
                return {"issueLabelCreate": {"success": False, "issueLabel": None}}
            name = v["input"]["name"]
            self.team_labels[name] = f"lid-{name}"
            return {"issueLabelCreate": {"success": True, "issueLabel": {
                "id": f"lid-{name}", "name": name}}}
        if "issueLabels(" in q:
            return {"issueLabels": {"nodes": [
                {"id": lid, "name": n, "team": {"key": "ASK"}}
                for n, lid in self.team_labels.items() if n == v["n"]]}}
        if "commentCreate" in q:
            if self.comment_ok:
                self.comments.setdefault(v["input"]["issueId"], []).append(
                    v["input"]["body"])
                self.comment_at.setdefault(v["input"]["issueId"], []).append(self.now)
            return {"commentCreate": {"success": self.comment_ok}}
        if "comments(first" in q:
            i = self._find(v["id"])
            bodies = self.comments.get(i["id"], [])
            times = self.comment_at.get(i["id"], [])
            return {"issue": {"comments": {"nodes": [
                {"body": b, "createdAt": times[n] if n < len(times) else self.now}
                for n, b in enumerate(bodies)]}}}
        if "issueUpdate" in q:
            return self._update(v)
        if "issues(" in q:
            return {"issues": {"pageInfo": {"hasNextPage": False},
                               "nodes": [copy.deepcopy(i) for i in self.issues.values()]}}
        if "issue(" in q:
            i = self._find(v["id"])
            return {"issue": copy.deepcopy(i) if i else None}
        if "teams(" in q:
            return {"teams": {"nodes": [{"id": "team-id", "states": {"nodes": [
                {"id": "c", "name": "Canceled", "type": "canceled"},
                {"id": "b", "name": "Backlog", "type": "backlog"}]}}]}}
        return {}

    # -- what the tests read back -------------------------------------------
    def reread(self, ident):
        """The issue as the board holds it NOW, through the same query the script uses."""
        return self.graphql(triage.ISSUE_Q, {"id": ident})["issue"]

    def labels_of(self, ident):
        return {l["name"] for l in self.issues[ident]["labels"]["nodes"]}

    def mutations(self):
        return [(q, v) for q, v in self.calls
                if "mutation" in q]


def run_lane(board, decider, apply=True, limit=8):
    out, err = io.StringIO(), io.StringIO()
    with patch.object(triage, "write_run_evidence", lambda line: None), \
         redirect_stdout(out), redirect_stderr(err):
        rc = triage.run_triage(board, limit=limit, apply=apply, decider=decider)
    return rc, out.getvalue(), err.getvalue()


def says(verdict, body):
    return lambda issue: (verdict, body)


def promotes_by_hand_during_the_call(board, verdict, body):
    """A decider that lets a person promote the issue while the model is thinking."""
    def decide(issue):
        cur = board.issues[issue["identifier"]]
        cur["description"] = triage.promote_body(cur["description"], HAND_DOR,
                                                 "fp", "by hand")
        return verdict, body
    return decide


def lane_plists():
    found = []
    plist_dir = Path(os.environ.get("KIPI_ALERT_TRIAGE_PLIST_DIR") or SCRIPTS)
    for p in sorted(plist_dir.glob("com.kipi.*.plist")):
        # Only the lane's own template is parsed: several sibling templates are
        # not well-formed XML until install-plist.sh materializes them.
        if "alert-triage" not in p.read_text(encoding="utf-8"):
            continue
        d = plistlib.loads(p.read_bytes())
        cmd = " ".join(d.get("ProgramArguments") or [])
        if "alert-triage" in cmd:
            found.append((p, d, cmd))
    return found


class TestD1LaneHasAScheduledCaller(unittest.TestCase):
    """R1: the lane shipped with no scheduled caller, so the consumer did not
    exist operationally -- the defect the whole script was written to fix."""

    def test_a_launchd_template_runs_the_lane_with_apply(self):
        plists = lane_plists()
        self.assertEqual(len(plists), 1, f"expected one lane template, got {plists}")
        path, d, cmd = plists[0]
        self.assertIn("alert-triage run", cmd)
        self.assertIn("--apply", cmd)
        self.assertEqual(d["Label"], path.stem, "label and filename disagree")
        self.assertIn("StartCalendarInterval", d)

    def test_the_template_is_portable(self):
        """install-plist.sh materializes __KIPI_REPO__/__HOME__; a hardcoded home
        fails validate-separation's skeleton sweep (ASK-113 / ASK-191)."""
        path, _, cmd = lane_plists()[0]
        text = path.read_text(encoding="utf-8")
        self.assertIn("__KIPI_REPO__", cmd)
        self.assertNotIn("/Users/", text)

    def test_the_cli_parses_the_scheduled_command(self):
        a = triage.build_parser().parse_args(["run", "--limit", "8", "--apply"])
        self.assertEqual((a.verb, a.limit, a.apply), ("run", 8, True))

    def test_the_nightly_limit_is_d1s_number(self):
        """ASK-3964, D1 of the stuck-work synthesis 2026-11-07: 60 a night while a
        pass is healthy, else 8. Pinned so that changing it is a decision with a
        reason (edit D1 and this test together), never a drift."""
        _, _, cmd = lane_plists()[0]
        m = re.search(r"--limit (\d+)", cmd)
        self.assertIsNotNone(m, cmd)
        self.assertEqual(int(m.group(1)), 60, cmd)


class TestD2HoldHasNoneOfClosesOldDefects(unittest.TestCase):
    """R2: the hold path was written in the commit that fixed do_close, and had
    both of do_close's defects: no still-an-alert re-check, and a rationale
    comment whose result was never read."""

    def test_hold_refuses_when_the_rationale_comment_fails(self):
        b = Board([alert("ASK-1")], comment_ok=False)
        with self.assertRaises(RuntimeError):
            triage.do_hold(b, b.reread("ASK-1"), "not scoped", True)
        self.assertFalse([q for q, _ in b.mutations() if "issueUpdate" in q],
                         "the hold label was written although the rationale did not land")
        self.assertNotIn(triage.HELD_LABEL, b.labels_of("ASK-1"))

    def test_hold_skips_an_issue_that_is_no_longer_an_alert(self):
        b = Board([alert("ASK-1")])
        stale = b.reread("ASK-1")
        b.issues["ASK-1"]["description"] = triage.promote_body(
            ALERT_DESC, HAND_DOR, "fp", "")
        out = triage.do_hold(b, stale, "not scoped", True)
        self.assertFalse(out.wrote)
        self.assertIn("SKIPPED", out.line)
        self.assertEqual(b.mutations(), [], "a promoted issue was held")

    def test_hold_still_works_on_a_real_alert(self):
        """Negative control."""
        b = Board([alert("ASK-1")])
        out = triage.do_hold(b, b.reread("ASK-1"), "not scoped", True)
        self.assertTrue(out.wrote, out.line)
        self.assertIn(triage.HELD_LABEL, b.labels_of("ASK-1"))
        self.assertIn("not scoped", b.comments["uuid-ASK-1"][0])


class TestD3HoldCannotClobberAPromotion(unittest.TestCase):
    """R3: hold re-read, checked, then wrote description = stale body + marker. A
    promotion landing in that window was CLOBBERED and its DoR deleted. Linear
    has no CAS, so the fix is structural: hold writes NO description at all."""

    def test_a_promotion_inside_the_hold_window_survives(self):
        b = Board([alert("ASK-1")])
        promoted = triage.promote_body(b.issues["ASK-1"]["description"], HAND_DOR,
                                       "fp", "by hand")

        def land(board):
            board.issues["ASK-1"]["description"] = promoted
        # After hold's own re-read and still-an-alert check, before its writes.
        b.before["commentCreate"] = land
        triage.do_hold(b, b.reread("ASK-1"), "not scoped", True)
        self.assertEqual(b.reread("ASK-1")["description"], promoted,
                         "the hold clobbered a promotion that landed mid-flight")

    def test_hold_never_sends_a_description(self):
        b = Board([alert("ASK-1")])
        triage.do_hold(b, b.reread("ASK-1"), "not scoped", True)
        self.assertTrue(b.mutations())
        updates = [v for q, v in b.mutations() if "issueUpdate" in q]
        self.assertTrue(updates, "hold wrote no label at all")
        for v in updates:
            self.assertNotIn("description", v["input"], "hold sent a description write")

    def test_a_hold_that_raced_a_promotion_does_not_leave_the_label(self):
        """The label delta cannot clobber the body, but it can still land on an
        issue that is now executable work. Verified after the write and undone,
        the way do_close compensates."""
        b = Board([alert("ASK-1")])
        b.before["issueUpdate"] = lambda board: board.issues["ASK-1"].update(
            description=triage.promote_body(ALERT_DESC, HAND_DOR, "fp", ""))
        out = triage.do_hold(b, b.reread("ASK-1"), "not scoped", True)
        self.assertFalse(out.wrote, out.line)
        self.assertNotIn(triage.HELD_LABEL, b.labels_of("ASK-1"))

    def test_lane_hold_during_the_model_call_is_never_a_clobber(self):
        """Acceptance: a promotion landing DURING THE MODEL CALL, re-read after."""
        b = Board([alert("ASK-1")])
        rc, out, _ = run_lane(b, promotes_by_hand_during_the_call(b, "HOLD", "noise"))
        body = b.reread("ASK-1")["description"]
        self.assertIn("Promoted BY HAND", body)
        self.assertFalse(triage.is_alert_ticket(body))
        self.assertNotIn(triage.HELD_LABEL, b.labels_of("ASK-1"))

    def test_lane_promote_during_the_model_call_is_never_a_clobber(self):
        b = Board([alert("ASK-1")])
        run_lane(b, promotes_by_hand_during_the_call(b, "PROMOTE", DOR))
        body = b.reread("ASK-1")["description"]
        self.assertIn("Promoted BY HAND", body)
        self.assertNotIn("gh pr checks", body, "the model's DoR overwrote the hand one")


class TestD4TotalModelFailureIsNotAQuietNight(unittest.TestCase):
    """R3: exit 0 when every model decision failed, so an outage read as a quiet
    night forever."""

    def test_every_decision_failing_exits_nonzero(self):
        b = Board([alert("ASK-1"), alert("ASK-2")])
        rc, out, _ = run_lane(b, lambda issue: None)
        self.assertNotEqual(rc, 0)
        self.assertEqual(b.mutations(), [])

    def test_a_dry_run_whose_decisions_all_failed_is_not_green_either(self):
        rc, _, _ = run_lane(Board([alert("ASK-1")]), lambda issue: None, apply=False)
        self.assertNotEqual(rc, 0)

    def test_a_working_night_exits_zero(self):
        """Negative control."""
        b = Board([alert("ASK-1", created="2026-08-01"), alert("ASK-2", created="2026-08-02")])
        verdicts = {"ASK-1": ("PROMOTE", DOR), "ASK-2": ("HOLD", "noise")}
        rc, out, err = run_lane(b, lambda i: verdicts[i["identifier"]])
        self.assertEqual(rc, 0, err)
        self.assertFalse(triage.is_alert_ticket(b.issues["ASK-1"]["description"]))
        self.assertIn(triage.HELD_LABEL, b.labels_of("ASK-2"))
        self.assertIn("2 written", out)

    def test_an_empty_pool_exits_zero(self):
        rc, _, _ = run_lane(Board([]), says("HOLD", "x"))
        self.assertEqual(rc, 0)

    def test_a_tied_split_on_an_apply_pass_exits_nonzero(self):
        """Review round 4 (152cfce7): one written, one failed exited 0, so a 50%
        model failure rate read as a working night."""
        b = Board([alert("ASK-1", created="2026-08-01"), alert("ASK-2", created="2026-08-02")])
        verdicts = {"ASK-1": ("PROMOTE", DOR), "ASK-2": None}
        rc, out, err = run_lane(b, lambda i: verdicts[i["identifier"]])
        self.assertIn("1 written", out)
        self.assertIn("1 failed", out)
        self.assertNotEqual(rc, 0, out + err)
        self.assertIn("DEGRADED", err)


class TestD5SkippedWritesAreNotSuccesses(unittest.TestCase):
    """R5: a skipped write counted as a success, so a fully-skipped batch exited 0."""

    def test_a_fully_skipped_pass_exits_nonzero(self):
        b = Board([alert("ASK-1"), alert("ASK-2")])
        rc, out, _ = run_lane(b, promotes_by_hand_during_the_call(b, "PROMOTE", DOR))
        self.assertNotEqual(rc, 0, out)
        self.assertIn("0 written", out)
        self.assertIn("2 skipped", out)


class TestD6TheLaneIsFleetWide(unittest.TestCase):
    """R5: the scheduler was pinned to one project and covered 55 of 151 tickets."""

    def test_the_schedule_is_not_pinned_to_a_project(self):
        _, _, cmd = lane_plists()[0]
        self.assertNotIn("--project", cmd)

    def test_the_pass_takes_alerts_from_every_project(self):
        b = Board([alert("ASK-1", project="kipi-system"),
                   alert("ASK-2", project="consulting")])
        seen = []
        run_lane(b, lambda i: (seen.append(i["identifier"]), None)[1])
        self.assertEqual(sorted(seen), ["ASK-1", "ASK-2"])

    def test_a_projectless_alert_never_reaches_the_model(self):
        b = Board([alert("ASK-1", project=None), alert("ASK-2")])
        seen = []
        rc, out, _ = run_lane(b, lambda i: (seen.append(i["identifier"]), ("PROMOTE", DOR))[1])
        self.assertEqual(seen, ["ASK-2"])
        self.assertTrue(triage.is_alert_ticket(b.issues["ASK-1"]["description"]))
        self.assertIn("1 refused", out, "a refused alert vanished from the run line")


class TestD7TheModelGetsNoTools(unittest.TestCase):
    """R6: untrusted alert text was passed to a model holding filesystem edit
    permission (ASK-1132 is the same defect in the drafter). A capability bound,
    not a filter: no built-in tools, no MCP servers, and not inside the repo."""

    def _call(self, stdout="HOLD\nnot scoped", rc=0, env=None):
        seen = {}

        # The stand-in sits at the fleet door, where the call now goes (ASK-4311).
        def fake_run(argv, **kw):
            seen["argv"], seen["kw"] = list(argv), kw
            return subprocess.CompletedProcess(argv, rc, stdout=stdout, stderr="")
        with patch.object(triage, "claude_binary", lambda: "claude"), \
             patch.object(triage.fleet_door, "run", fake_run), \
             patch.dict(triage.os.environ, env or {}):
            result = triage.decide(alert("ASK-1"))
        return seen, result

    def test_no_built_in_tools(self):
        argv = self._call()[0]["argv"]
        self.assertIn("--tools", argv)
        self.assertEqual(argv[argv.index("--tools") + 1], "")

    def test_no_mcp_servers(self):
        self.assertIn("--strict-mcp-config", self._call()[0]["argv"])
        self.assertNotIn("--mcp-config", self._call()[0]["argv"])

    def test_never_any_permission_grant(self):
        joined = " ".join(self._call()[0]["argv"])
        for grant in ("--permission-mode", "acceptEdits", "--allowedTools",
                      "--allowed-tools", "--dangerously-skip-permissions", "--add-dir"):
            self.assertNotIn(grant, joined)

    def test_the_prompt_is_not_swallowed_by_the_variadic_tools_flag(self):
        """`--tools <tools...>` is variadic: a prompt placed after it becomes a
        tool name and the model gets no prompt."""
        argv = self._call()[0]["argv"]
        prompt_at = next(n for n, a in enumerate(argv) if "fleet alert" in a)
        self.assertLess(prompt_at, argv.index("--tools"))

    def test_the_model_is_pinned_even_when_the_caller_sets_another(self):
        seen = self._call(env={"ANTHROPIC_MODEL": "claude-fable-5"})[0]
        argv = seen["argv"]
        self.assertEqual(argv[argv.index("--model") + 1], triage.TRIAGE_MODEL)
        self.assertEqual(seen["kw"]["env"]["ANTHROPIC_MODEL"], triage.TRIAGE_MODEL)

    def test_the_model_does_not_run_inside_the_repo(self):
        cwd = self._call()[0]["kw"].get("cwd")
        self.assertTrue(cwd, "no cwd: the model inherits the repo and its settings")
        self.assertFalse(str(Path(cwd).resolve()).startswith(
            str(SCRIPTS.parent.parent.parent.resolve())))

    def test_the_call_bills_the_fleet_key_through_the_door(self):
        """ASK-4311: a decide() that spawned claude itself would bypass the
        stand-in above, so `seen` would be empty and this goes red."""
        seen = self._call()[0]
        self.assertEqual(seen["kw"].get("actor"), triage.DOOR_ACTOR)
        self.assertEqual(seen["argv"][:2], ["claude", "-p"])

    def test_a_refused_door_is_no_decision(self):
        """Exit 4 is the door refusing (no key, or paused): a failed call, never
        a verdict, and never a quiet fallback to the plan."""
        self.assertIsNone(self._call(stdout="", rc=4)[1])

    def test_a_refused_door_names_the_door_not_the_answer(self):
        """PR #736 review round 1: the refusal read as "answer outside the
        contract", which blames the model for an empty credit."""
        import contextlib
        import io

        def refused(argv, **kw):
            return subprocess.CompletedProcess(
                argv, 4, stdout="", stderr="fleet_api_key: no key for slot 1; refusing\n")
        err = io.StringIO()
        with patch.object(triage, "claude_binary", lambda: "claude"), \
             patch.object(triage.fleet_door, "run", refused), \
             contextlib.redirect_stderr(err):
            self.assertIsNone(triage.decide(alert("ASK-1")))
        self.assertIn(triage.fleet_door.REFUSED, err.getvalue())
        self.assertNotIn("outside the contract", err.getvalue())

    def test_a_failed_call_is_no_decision(self):
        self.assertIsNone(self._call(rc=1)[1])
        self.assertIsNone(self._call(stdout="I think this is probably fine")[1])


class TestD8FreshWorkspaceNeedsNoHandMadeLabel(unittest.TestCase):
    """R7: the hold label existed only because it had been created by hand. On a
    fresh workspace every night raised AFTER the comment had posted, so one
    duplicate rationale per night, forever."""

    def test_a_fresh_workspace_run_creates_the_label_and_holds(self):
        b = Board([alert("ASK-1")])          # no triage:held on this team
        rc, out, err = run_lane(b, says("HOLD", "noise"))
        self.assertEqual(rc, 0, err)
        self.assertIn(triage.HELD_LABEL, b.labels_of("ASK-1"))

    def test_the_label_is_resolved_before_anything_is_written(self):
        b = Board([alert("ASK-1")], label_create_ok=False)
        with self.assertRaises(RuntimeError):
            triage.do_hold(b, b.reread("ASK-1"), "noise", True)
        self.assertEqual(b.comments, {}, "a rationale posted for a hold that cannot land")

    def test_a_retry_after_a_failed_label_write_posts_no_second_rationale(self):
        b = Board([alert("ASK-1")], update_ok=False)
        with self.assertRaises(RuntimeError):
            triage.do_hold(b, b.reread("ASK-1"), "noise", True)
        b.update_ok = True
        triage.do_hold(b, b.reread("ASK-1"), "noise", True)
        self.assertEqual(len(b.comments["uuid-ASK-1"]), 1, "one rationale per retry")


class TestD9ABodylessPromoteIsNeverAHold(unittest.TestCase):
    """R8: `if PROMOTE and body: promote else: hold` sent a PROMOTE with an empty
    body into the HOLD arm -- inverting the verdict and removing real work."""

    def test_a_bodyless_promote_is_a_failure_not_a_decision(self):
        self.assertIsNone(triage.parse_verdict("PROMOTE"))
        self.assertIsNone(triage.parse_verdict("PROMOTE\n\n   \n"))

    def test_the_lane_leaves_it_untouched_for_tomorrow(self):
        b = Board([alert("ASK-1")])
        rc, _, _ = run_lane(b, lambda i: triage.parse_verdict("PROMOTE\n"))
        self.assertNotEqual(rc, 0)
        self.assertTrue(triage.is_alert_ticket(b.issues["ASK-1"]["description"]))
        self.assertNotIn(triage.HELD_LABEL, b.labels_of("ASK-1"))
        self.assertEqual(b.mutations(), [])

    def test_an_unknown_verdict_writes_nothing(self):
        b = Board([alert("ASK-1")])
        run_lane(b, says("CLOSE", "it is noise"))
        self.assertEqual(b.mutations(), [])

    def test_a_bodyless_hold_has_no_rationale_so_it_is_no_decision_either(self):
        self.assertIsNone(triage.parse_verdict("HOLD"))

    def test_real_verdicts_parse(self):
        """Negative control."""
        self.assertEqual(triage.parse_verdict("PROMOTE\n" + DOR), ("PROMOTE", DOR.strip()))
        self.assertEqual(triage.parse_verdict("```\nHOLD\nnoise\n```"), ("HOLD", "noise"))


class TestD10TheLaneNeverPromotesAnUnroutableAlert(unittest.TestCase):
    """R9: an alert without owner:sana was promoted out of triage and left
    permanently worker-ineligible. #275 fixed the manual path; the lane has to
    go through the same single precondition function."""

    def test_an_alert_without_owner_sana_stays_an_alert(self):
        b = Board([alert("ASK-1", labels=("needs-triage",))])
        run_lane(b, says("PROMOTE", DOR))
        self.assertTrue(triage.is_alert_ticket(b.issues["ASK-1"]["description"]))
        self.assertFalse([v for q, v in b.mutations()
                          if "description" in (v.get("input") or {})])


class TestLaneBookkeeping(unittest.TestCase):

    def test_a_dry_run_exits_zero_and_claims_no_writes(self):
        b = Board([alert("ASK-1", created="2026-08-01"), alert("ASK-2", created="2026-08-02")])
        verdicts = {"ASK-1": ("PROMOTE", DOR), "ASK-2": ("HOLD", "noise")}
        rc, out, _ = run_lane(b, lambda i: verdicts[i["identifier"]], apply=False)
        self.assertEqual(rc, 0)
        self.assertEqual(b.mutations(), [])
        self.assertIn("0 written", out)
        self.assertIn("WOULD PROMOTE", out)
        self.assertIn("WOULD HOLD", out)

    def test_held_alerts_leave_the_pool(self):
        b = Board([alert("ASK-1", labels=("owner:sana", "needs-triage", "triage:held")),
                   alert("ASK-2")], team_labels=("owner:sana", "needs-triage", "triage:held"))
        seen = []
        run_lane(b, lambda i: (seen.append(i["identifier"]), None)[1])
        self.assertEqual(seen, ["ASK-2"])

    def test_the_limit_bounds_the_batch_oldest_first(self):
        b = Board([alert("ASK-3", created="2026-08-03"), alert("ASK-1", created="2026-08-01"),
                   alert("ASK-2", created="2026-08-02")])
        seen = []
        rc, out, _ = run_lane(b, lambda i: (seen.append(i["identifier"]), None)[1], limit=2)
        self.assertEqual(seen, ["ASK-1", "ASK-2"])
        self.assertIn("1 still queued", out)

    def test_promotion_clears_a_previous_hold(self):
        b = Board([alert("ASK-1", labels=("owner:sana", "needs-triage", "triage:held"))],
                  team_labels=("owner:sana", "needs-triage", "triage:held"))
        out = triage.do_promote(b, b.reread("ASK-1"), DOR, "by hand", True)
        self.assertTrue(out.wrote, out.line)
        self.assertNotIn(triage.HELD_LABEL, b.labels_of("ASK-1"))


# ---------------------------------------------------------------------------
# ASK-3823 part 1: the lane finds claude under launchd. alert_triage_mutants.py
# reverts each half of the fix and shows this class going RED.
# ---------------------------------------------------------------------------
import stat
import tempfile


def _fake_claude(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return str(path)


class TestB1ClaudeIsFoundUnderLaunchd(unittest.TestCase):
    """15 passes logged "no working claude binary": launchd had no PATH, and the
    real binary at ~/.local/bin/claude was not a candidate."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="alert-triage-b1-")
        self.home = Path(self.tmp.name) / "home"
        self.empty = Path(self.tmp.name) / "empty-path"
        self.empty.mkdir(parents=True)
        self.home.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def _resolve(self, extra_env=None, login=None):
        env = {"HOME": str(self.home), "PATH": str(self.empty)}
        env.update(extra_env or {})
        with patch.dict(triage.os.environ, env, clear=True), \
             patch.object(triage, "login_shell_claude", lambda: login):
            return triage.claude_binary()

    def test_local_bin_is_found_with_no_path_at_all(self):
        want = _fake_claude(self.home / ".local" / "bin" / "claude")
        self.assertEqual(self._resolve(), want)

    def test_negative_control_nothing_installed_is_none(self):
        self.assertIsNone(self._resolve())

    def test_kipi_claude_bin_still_wins(self):
        _fake_claude(self.home / ".local" / "bin" / "claude")
        pinned = _fake_claude(Path(self.tmp.name) / "pinned" / "claude")
        self.assertEqual(self._resolve({"KIPI_CLAUDE_BIN": pinned}), pinned)

    def test_the_login_shell_is_the_last_resort(self):
        found = _fake_claude(Path(self.tmp.name) / "elsewhere" / "claude")
        self.assertEqual(self._resolve(login=found), found)

    def _probe(self, stdout):
        seen = {}

        def fake_run(argv, **kw):
            seen["argv"] = list(argv)
            return subprocess.CompletedProcess(argv, 0, stdout=stdout, stderr="")
        with patch.object(triage.subprocess, "run", fake_run):
            return triage.login_shell_claude(), seen.get("argv")

    def test_the_login_shell_answer_survives_escape_codes(self):
        """Measured: iTerm's shell integration prints escape codes, BEL-ended,
        in front of `command -v claude`'s answer."""
        exe = _fake_claude(Path(self.tmp.name) / "zsh-found" / "claude")
        out = ("\x1b]1337;RemoteHost=me@mac\x07\x1b]1337;CurrentDir=/Users/me/p\x07"
               "\x1b]1337;ShellIntegrationVersion=14;shell=zsh\x07" + exe + "\n")
        self.assertEqual(self._probe(out)[0], exe)

    def test_an_alias_or_a_missing_file_is_not_a_binary(self):
        self.assertIsNone(self._probe("alias claude='npx claude'\n")[0])
        self.assertIsNone(self._probe(str(Path(self.tmp.name) / "gone" / "claude") + "\n")[0])

    def test_the_login_shell_is_interactive(self):
        """zsh -lc does not read ~/.zshrc, where ~/.local/bin joins PATH."""
        argv = self._probe("")[1]
        self.assertIn("-ilc", argv)

    def test_the_template_sets_path_with_local_bin_first(self):
        _, d, _ = lane_plists()[0]
        path = (d.get("EnvironmentVariables") or {}).get("PATH") or ""
        dirs = path.split(":")
        self.assertEqual(dirs[0], "__HOME__/.local/bin", path)
        self.assertIn("/opt/homebrew/bin", dirs, "gh and python3 resolve from here")

    def test_the_template_carries_the_login_identity(self):
        """PR #628 R1: with PATH alone, claude is found and `claude -p` answers
        "Not logged in", because the keychain lookup needs USER and LOGNAME."""
        _, d, _ = lane_plists()[0]
        env = d.get("EnvironmentVariables") or {}
        self.assertEqual(env.get("HOME"), "__HOME__", env)
        self.assertEqual(env.get("USER"), "__USER__", env)
        self.assertEqual(env.get("LOGNAME"), "__USER__", env)


# ---------------------------------------------------------------------------
# ASK-3823: the no-model pre-pass. It closes an alert only on a fact read from
# Linear or GitHub, never on a model's word. alert_triage_mutants.py reverts each
# fix below and requires its class to go RED.
# ---------------------------------------------------------------------------
import json

REPO = SCRIPTS.parent.parent.parent

# THE DEDUP STATE IS A SCRATCH DIR FOR THE WHOLE MODULE. The pre-pass reads
# alert-to-linear's fingerprint state, and the real one lives under ~/.cache.
# A test that read it would pass or fail on whatever the fleet filed last night.
SHIPPED_DEDUP_STATE_DIR = getattr(triage, "DEDUP_STATE_DIR", None)
_DEDUP_TMP = tempfile.TemporaryDirectory(prefix="alert-triage-dedup-")
triage.DEDUP_STATE_DIR = _DEDUP_TMP.name
# The pre-pass cursor too: every apply pass writes it, and the real one sits in
# ~/.config/kipi. The first run of this suite wrote it there, before this line.
_CURSOR = Path(_DEDUP_TMP.name) / "cursor" / "prepass-cursor.json"
triage.PREPASS_CURSOR_FILE = str(_CURSOR)


def dedup_state(fp, **state):
    """Write alert-to-linear's state file for one fingerprint, in the scratch dir."""
    Path(_DEDUP_TMP.name, f"{fp}.json").write_text(json.dumps(state), encoding="utf-8")


def clear_dedup_state():
    for p in Path(_DEDUP_TMP.name).glob("*.json"):
        p.unlink()
    if _CURSOR.exists():
        _CURSOR.unlink()


def state_alert(ident, msg, created="2026-08-01T00:00:00Z", fp=None, count=1,
                project="kipi-system", tag="kipi-system"):
    """An alert the way alert-to-linear.py writes one: the message in a fence,
    behind the filing checkout's tag. `count` is what the dedup state says this
    ticket has counted; None writes no state file at all."""
    fp = fp or f"fp-{ident}"
    if count is not None:
        dedup_state(fp, issue_id=f"uuid-{ident}", identifier=ident, count=count)
    return alert(ident, created=created, project=project, desc=(
        "Filed automatically by the fleet alert path.\n\n"
        f"```\n[{tag}] {msg}\n```\n\n"
        f"<!-- kipi-alert-fingerprint: {fp} -->"))


def still_firing(count, msg, tag="kipi-system"):
    """The repeat comment alert-to-linear.py posts (at most once per 12 hours)."""
    return (f"Still firing. {count} occurrence(s) since this ticket opened.\n\n"
            f"Most recent:\n```\n[{tag}] {msg}\n```")


def work(ident, state_type, name=None):
    """An ordinary, non-alert issue: the SUBJECT an alert can be about."""
    return {"id": f"uuid-{ident}", "identifier": ident, "title": f"work {ident}",
            "url": "", "createdAt": "2026-07-01T00:00:00Z", "description": "real work",
            "state": {"name": name or state_type.title(), "type": state_type},
            "project": {"name": "kipi-system"},
            "labels": {"nodes": [{"id": "lid-owner:sana", "name": "owner:sana"}]}}


def closes(board):
    return [v["id"] for q, v in board.mutations()
            if "issueUpdate" in q and v["input"].get("stateId") == "c"]


def lane(board, apply=True, pr_state=None, prepass_only=False):
    seen = []
    out, err = io.StringIO(), io.StringIO()
    kw = {"prepass_only": True} if prepass_only else {}
    with patch.object(triage, "write_run_evidence", lambda line: None), \
         redirect_stdout(out), redirect_stderr(err):
        rc = triage.run_triage(board, limit=8, apply=apply,
                               decider=lambda i: (seen.append(i["identifier"]), None)[1],
                               pr_state=pr_state or (lambda repo, n: None), **kw)
    return rc, seen, out.getvalue(), err.getvalue()


STUCK = "kipi worker: ASK-50 is STUCK after 3 attempts and the loop has stopped picking it up."


def stuck(ident):
    return STUCK.replace("ASK-50", ident)


class DedupScratch(unittest.TestCase):
    """Empty dedup state before AND after: the D-tests file same-message alerts,
    and a state file left behind would turn them into duplicates."""

    def setUp(self):
        clear_dedup_state()

    def tearDown(self):
        clear_dedup_state()


class TestB2PrepassClosesOnlyEndedSubjects(DedupScratch):

    def test_a_stuck_alert_whose_issue_is_done_is_closed_without_the_model(self):
        b = Board([work("ASK-50", "completed", "Done"), state_alert("ASK-1", STUCK)])
        rc, seen, out, err = lane(b)
        self.assertEqual(closes(b), ["ASK-1"], out + err)
        self.assertEqual(seen, [], "the model was asked about an alert the pre-pass owns")
        note = b.comments["uuid-ASK-1"][0]
        self.assertIn("ASK-50 is Done", note)
        self.assertIn("no model", note)
        self.assertIn("Nothing was deleted", note)
        self.assertIn("pre-pass (no model): 1 closed", out)
        self.assertEqual(rc, 0, err)

    def test_negative_control_an_open_subject_goes_to_the_model(self):
        b = Board([work("ASK-50", "backlog"), state_alert("ASK-1", STUCK)])
        _, seen, _, _ = lane(b)
        self.assertEqual(closes(b), [])
        self.assertEqual(seen, ["ASK-1"])

    def test_a_canceled_or_duplicate_subject_counts_as_ended(self):
        for state_type in ("canceled", "duplicate"):
            b = Board([work("ASK-50", state_type), state_alert("ASK-1", STUCK)])
            lane(b)
            self.assertEqual(closes(b), ["ASK-1"], state_type)

    def test_spillover_is_never_closed_even_when_its_pr_merged(self):
        """Merging is how a spillover finding comes to exist. The second message
        quotes a converge page mid-text: only an ANCHORED pattern skips it."""
        b = Board([work("ASK-50", "completed"),
                   state_alert("ASK-1", "spillover sp-1a2b (major) from ASK-50: PR #7 "
                               "review, nonblocking major: x https://github.com/o/r/pull/7"),
                   state_alert("ASK-2", "spillover sp-3c4d (major) from ASK-50: PR #7 "
                               "review, nonblocking major: converge ASK-50: hit 3-round cap")])
        _, seen, _, _ = lane(b, pr_state=lambda repo, n: "MERGED")
        self.assertEqual(closes(b), [])
        self.assertEqual(sorted(seen), ["ASK-1", "ASK-2"])

    def test_naming_a_closed_issue_is_not_being_about_it(self):
        b = Board([work("ASK-50", "completed"),
                   state_alert("ASK-1", "ASK-50 recurred on consulting PR #7: codex again"),
                   state_alert("ASK-2", "Follow-up for consulting PR #7 (merged on APPROVE "
                               "WITH NITS): ASK-50")])
        _, seen, _, _ = lane(b, pr_state=lambda repo, n: "MERGED")
        self.assertEqual(closes(b), [])
        self.assertEqual(sorted(seen), ["ASK-1", "ASK-2"])

    def test_a_pr_counts_only_through_an_explicit_url(self):
        asked = []

        def pr_state(repo, n):
            asked.append((repo, n))
            return "MERGED"
        msg = "review-redrive: ASK-50 PR #10 still has kipi/reviewer-approved failing"
        b = Board([work("ASK-50", "backlog"), state_alert("ASK-1", msg)])
        lane(b, pr_state=pr_state)
        self.assertEqual((closes(b), asked), ([], []),
                         "a PR number with no repo was looked up somewhere")
        b = Board([work("ASK-50", "backlog"), state_alert(
            "ASK-1", msg + " https://github.com/o/other/pull/10")])
        lane(b, pr_state=pr_state)
        self.assertEqual(closes(b), ["ASK-1"])
        self.assertEqual(asked, [("o/other", 10)])

    def test_an_open_pr_or_an_unreadable_one_does_not_close(self):
        msg = ("ci-redrive: ASK-50 PR #10 is still red on validate "
               "https://github.com/o/r/pull/10")
        for state in ("OPEN", "CLOSED", None):
            b = Board([work("ASK-50", "backlog"), state_alert("ASK-1", msg)])
            lane(b, pr_state=lambda repo, n, s=state: s)
            self.assertEqual(closes(b), [], state)

    def test_an_unreadable_subject_never_closes(self):
        b = Board([state_alert("ASK-1", STUCK)])        # ASK-50 is not on the board
        _, seen, _, _ = lane(b)
        self.assertEqual(closes(b), [])
        self.assertEqual(seen, ["ASK-1"])

    def test_a_dry_run_writes_nothing_and_says_would_close(self):
        b = Board([work("ASK-50", "completed"), state_alert("ASK-1", STUCK)])
        rc, seen, out, _ = lane(b, apply=False)
        self.assertEqual(b.mutations(), [])
        self.assertEqual(seen, [], "a dry run must preview the pass the real one runs")
        self.assertIn("WOULD CLOSE", out)
        self.assertIn("pre-pass (no model): 1 would close", out)

    def test_a_failed_close_is_counted_and_fails_the_pass(self):
        b = Board([work("ASK-50", "completed"), state_alert("ASK-1", STUCK)],
                  comment_ok=False)
        rc, seen, out, err = lane(b)
        self.assertEqual(closes(b), [], "closed with no recorded reason")
        self.assertIn("1 failed", out.split("pre-pass")[1])
        self.assertNotEqual(rc, 0, err)
        self.assertEqual(seen, [])

    def test_one_read_per_subject_for_a_cluster(self):
        b = Board([work("ASK-50", "completed"),
                   state_alert("ASK-1", STUCK, created="2026-08-01"),
                   state_alert("ASK-2", "kipi dispatch: ASK-50 was launched but died "
                               "immediately -- the loop is spending budget",
                               created="2026-08-02")])
        lane(b)
        self.assertEqual(sorted(closes(b)), ["ASK-1", "ASK-2"])
        reads = [v for q, v in b.calls if q == triage.ISSUE_Q and v == {"id": "ASK-50"}]
        self.assertEqual(len(reads), 1)

    def test_the_cap_bounds_the_closes(self):
        issues = [work("ASK-50", "completed")] + [
            state_alert(f"ASK-{n}", STUCK, created=f"2026-08-0{n}") for n in (1, 2, 3)]
        b = Board(issues)
        pool, _ = triage.lane_pool(b)
        with redirect_stdout(io.StringIO()):
            left, tally = triage.run_prepass(b, pool, True, lambda r, n: None, cap=2)
        self.assertEqual(tally["closed"], 2)
        self.assertEqual([i["identifier"] for i in left], ["ASK-3"])

    def test_converge_pages_that_outlive_the_issue_are_not_closed(self):
        """#606 review r1 major 1: a bare "converge ASK-N: " prefix closed a
        machine-wide fault and unreviewed-code pages on "ASK-N is Done"."""
        pages = [
            "converge ASK-50: attempts ledger unwritable -- the retry cap is not "
            "enforceable until it is fixed",
            "converge ASK-50: refused: this run is under a test and /x/attempts.json "
            "is the live ledger; set KIPI_STATE_DIR in the test -- the retry cap is "
            "not enforceable until it is fixed",
            "converge ASK-50: PR #7 is 'APPROVE' but only the degraded Opus fallback "
            "reviewed it (codex was down) - held, armed. Needs a real review",
            "converge ASK-50: PR #7 is 'APPROVE' at abc but its head def was never "
            "reviewed, and round 2 changed nothing",
            "worker: ASK-50 PR #7 is approved at abc but its head def is still "
            "unreviewed after 2 re-review rounds",
        ]
        b = Board([work("ASK-50", "completed", "Done")]
                  + [state_alert(f"ASK-{n}", m) for n, m in enumerate(pages, 1)])
        _, seen, _, _ = lane(b)
        self.assertEqual(closes(b), [])
        self.assertEqual(sorted(seen), ["ASK-1", "ASK-2", "ASK-3", "ASK-4", "ASK-5"])

    def test_converge_pages_about_the_run_still_close(self):
        """Negative control for the narrowing."""
        pages = ["converge ASK-50: stopped, no PR after round 1",
                 "converge ASK-50: APPROVE WITH NITS after 1 round(s), PR #7 approved",
                 "converge ASK-50: review produced no verdict on round 2",
                 "converge ASK-50: stalled at 'REQUEST CHANGES', no code change in round 2",
                 "converge ASK-50: hit 3-round cap, still REQUEST CHANGES. Parked"]
        b = Board([work("ASK-50", "completed", "Done")]
                  + [state_alert(f"ASK-{n}", m) for n, m in enumerate(pages, 1)])
        lane(b)
        self.assertEqual(sorted(closes(b)), ["ASK-1", "ASK-2", "ASK-3", "ASK-4", "ASK-5"])

    def test_every_converge_page_is_classified(self):
        src = (REPO / "q-system/.q-system/scripts/converge.sh").read_text(encoding="utf-8")
        pages = [l for l in src.splitlines()
                 if '"converge $ISSUE: ' in l and not l.lstrip().startswith("#")]
        listed = [text for _, producer, text, _ in triage.SUBJECT_SHAPES
                  if producer.endswith("converge.sh")]
        listed += [text for text, _ in triage.CONVERGE_NOT_SUBJECT]
        self.assertGreaterEqual(len(pages), 8, "converge.sh pages were not found")
        for line in pages:
            hits = [text for text in listed if text in line]
            self.assertEqual(len(hits), 1, f"unclassified or doubly classified: {line.strip()}")

    def test_reads_are_bounded_even_when_nothing_closes(self):
        """#606 review r1 major 3: open subjects cost a read each and never hit
        the close cap."""
        b = Board([work(f"ASK-{50 + n}", "backlog") for n in range(5)]
                  + [state_alert(f"ASK-{n + 1}", stuck(f"ASK-{50 + n}"),
                                 created=f"2026-08-0{n + 1}") for n in range(5)])
        pool, _ = triage.lane_pool(b)
        with redirect_stdout(io.StringIO()):
            left, tally = triage.run_prepass(b, pool, True, lambda r, n: None, max_lookups=2)
        subject_reads = [v for q, v in b.calls if q == triage.ISSUE_Q
                         and v["id"] in {f"ASK-{50 + n}" for n in range(5)}]
        self.assertEqual(len(subject_reads), 2)
        self.assertEqual(tally["unchecked"], 3)
        self.assertEqual(len(left), 5, "an unchecked alert must still reach the model")

    def test_the_deadline_hands_the_rest_to_the_model(self):
        b = Board([work("ASK-50", "completed"), state_alert("ASK-1", STUCK)])
        pool, _ = triage.lane_pool(b)
        with redirect_stdout(io.StringIO()):
            left, tally = triage.run_prepass(b, pool, True, lambda r, n: None, deadline_s=0)
        self.assertEqual(([i["identifier"] for i in left], tally["unchecked"]), (["ASK-1"], 1))
        self.assertEqual(closes(b), [])

    def test_every_shape_still_matches_what_its_producer_writes(self):
        """A filer reworded is a shape that silently stops matching."""
        for shape, producer, text, _ in triage.SUBJECT_SHAPES:
            src = (REPO / producer).read_text(encoding="utf-8")
            self.assertIn(text, src, f"{shape}: {producer} no longer writes {text!r}")


class TestB3AStandingTicketClosesOnlyWhenEverySubjectEnded(DedupScratch):
    """#606 review r3 (2026-11-06 12:22), the blocker. alert-to-linear.py strips
    every digit before it fingerprints, so "ASK-50 is STUCK" and "ASK-60 is
    STUCK" are ONE fingerprint and count on ONE ticket. Measured on the live
    queue 2026-11-07: of the 10 alerts the first pre-pass would have closed, 5
    carried repeats naming other subjects (ASK-1511 named 6, among them ASK-3064,
    whose PR #560 is still open), and 7 had no dedup state to count against."""

    LIVE = stuck("ASK-60")

    def board(self, *extra):
        return Board([work("ASK-50", "completed", "Done"), work("ASK-60", "backlog"),
                      work("ASK-70", "completed", "Done"), *extra])

    def test_a_repeat_naming_a_live_issue_keeps_the_standing_ticket_open(self):
        b = self.board(state_alert("ASK-1", STUCK, count=2))
        b.comments["uuid-ASK-1"] = [still_firing(2, self.LIVE)]
        _, seen, out, err = lane(b)
        self.assertEqual(closes(b), [], "closed the only ticket counting ASK-60, still stuck")
        self.assertEqual(seen, ["ASK-1"], out + err)

    def test_a_counted_repeat_with_no_comment_keeps_it_open(self):
        """A repeat inside 12 hours of the last comment is counted, not written:
        its subject is unknown, so it cannot be proven ended."""
        b = self.board(state_alert("ASK-1", STUCK, count=2))
        _, seen, _, _ = lane(b)
        self.assertEqual(closes(b), [])
        self.assertEqual(seen, ["ASK-1"])

    def test_with_no_dedup_state_every_written_repeat_is_still_read(self):
        """7 of the 10 measured tickets predate the 2026-10-27 dedup cache. With
        no counter, the written record is what the ticket stands for, so a live
        subject in it keeps the ticket open (ASK-1511 named ASK-3064)."""
        b = self.board(state_alert("ASK-1", STUCK, count=None))
        b.comments["uuid-ASK-1"] = [still_firing(2, self.LIVE)]
        _, seen, _, _ = lane(b)
        self.assertEqual(closes(b), [])
        self.assertEqual(seen, ["ASK-1"])

    def test_a_newer_ticket_holding_the_fingerprint_does_not_free_a_live_repeat(self):
        b = self.board(state_alert("ASK-1", STUCK, count=None))
        dedup_state("fp-ASK-1", issue_id="uuid-ASK-9", identifier="ASK-9", count=1)
        b.comments["uuid-ASK-1"] = [still_firing(2, self.LIVE)]
        lane(b)
        self.assertEqual(closes(b), [])

    def test_negative_control_a_ticket_no_longer_counted_on_closes_on_its_record(self):
        """The alert path never counts on it again, so nothing unseen can arrive."""
        for state in (None, {"issue_id": "uuid-ASK-9", "identifier": "ASK-9", "count": 3}):
            clear_dedup_state()
            b = self.board(state_alert("ASK-1", STUCK, count=None))
            if state:
                dedup_state("fp-ASK-1", **state)
            _, _, out, err = lane(b)
            self.assertEqual(closes(b), ["ASK-1"], (state, out + err))
            self.assertIn("no longer counts on this ticket", b.comments["uuid-ASK-1"][-1])

    def test_a_full_comment_page_may_hide_a_repeat(self):
        b = self.board(state_alert("ASK-1", STUCK, count=101))
        b.comments["uuid-ASK-1"] = [still_firing(n + 2, stuck("ASK-70")) for n in range(100)]
        lane(b)
        self.assertEqual(closes(b), [])

    def test_negative_control_every_counted_subject_ended_so_it_closes(self):
        b = self.board(state_alert("ASK-1", STUCK, count=2))
        b.comments["uuid-ASK-1"] = [still_firing(2, stuck("ASK-70"))]
        _, seen, out, err = lane(b)
        self.assertEqual(closes(b), ["ASK-1"], out + err)
        self.assertEqual(seen, [])
        note = b.comments["uuid-ASK-1"][-1]
        self.assertIn("ASK-50 is Done", note)
        self.assertIn("ASK-70 is Done", note)

    def test_a_repeat_of_another_shape_is_not_judged(self):
        b = self.board(state_alert("ASK-1", STUCK, count=2))
        b.comments["uuid-ASK-1"] = [still_firing(2, "something else entirely")]
        lane(b)
        self.assertEqual(closes(b), [])

    def test_the_state_dir_is_the_one_alert_to_linear_writes(self):
        """Two readers of one file layout: pin the path, so a move cannot leave
        the pre-pass reading an empty directory and refusing everything forever."""
        atl = _load("atl_for_dedup_dir", "alert-to-linear.py")
        with tempfile.TemporaryDirectory() as home, \
                patch.dict(os.environ, {"HOME": home}):
            self.assertEqual(os.path.expanduser(SHIPPED_DEDUP_STATE_DIR),
                             atl._default_state_dir())


DUP = "critic engine does not accept `capture` (likely reverted by a fleet sync)"


class TestB4ExactDuplicatesCloseIntoTheNewest(DedupScratch):
    """Measured 2026-11-07 on the 1288 queued alerts: 75 older tickets repeat the
    message of a newer open ticket in the same project, 47 of them the critic
    alert filed from 48 differently named worktrees. The fingerprint keys on the
    checkout tag, so each worktree opened its own ticket."""

    def test_the_older_duplicates_close_and_the_newest_stays(self):
        b = Board([state_alert("ASK-1", DUP, created="2026-09-01", tag="wt"),
                   state_alert("ASK-2", DUP, created="2026-09-02", tag="land-wt-1"),
                   state_alert("ASK-3", DUP, created="2026-09-03", tag="consulting")])
        _, seen, out, err = lane(b)
        self.assertEqual(sorted(closes(b)), ["ASK-1", "ASK-2"], out + err)
        self.assertEqual(seen, ["ASK-3"], "the kept ticket must still reach the model")
        note = b.comments["uuid-ASK-1"][0]
        self.assertIn("Duplicate of ASK-3", note)
        self.assertIn("Nothing was deleted", note)

    def test_the_same_message_in_another_project_is_not_a_duplicate(self):
        b = Board([state_alert("ASK-1", DUP, created="2026-09-01", project="Chief"),
                   state_alert("ASK-2", DUP, created="2026-09-02")])
        lane(b)
        self.assertEqual(closes(b), [])

    def test_a_different_message_is_not_a_duplicate(self):
        b = Board([state_alert("ASK-1", DUP + " again", created="2026-09-01"),
                   state_alert("ASK-2", DUP, created="2026-09-02")])
        lane(b)
        self.assertEqual(closes(b), [])

    def test_ids_are_part_of_the_message(self):
        """The fingerprint erases ASK-50 vs ASK-60. This key must not."""
        b = Board([work("ASK-50", "backlog"), work("ASK-60", "backlog"),
                   state_alert("ASK-1", stuck("ASK-50"), created="2026-09-01"),
                   state_alert("ASK-2", stuck("ASK-60"), created="2026-09-02")])
        lane(b)
        self.assertEqual(closes(b), [])

    def test_an_older_ticket_carrying_another_subject_stays_open(self):
        """Round-3 blocker, duplicate side: a repeat on the older ticket that the
        kept one does not carry would be lost with it."""
        b = Board([work("ASK-50", "backlog"), work("ASK-60", "backlog"),
                   state_alert("ASK-1", stuck("ASK-50"), created="2026-09-01",
                               fp="fp-shared", count=None),
                   state_alert("ASK-2", stuck("ASK-50"), created="2026-09-02",
                               fp="fp-shared", count=1)])
        b.comments["uuid-ASK-1"] = [still_firing(2, stuck("ASK-60"))]
        lane(b)
        self.assertEqual(closes(b), [])

    def test_an_older_ticket_the_state_no_longer_names_closes_on_its_record(self):
        """The newer ticket took the fingerprint over, so the older one is
        counted on no more and stands for what is written on it."""
        b = Board([state_alert("ASK-1", DUP, created="2026-09-01", fp="fp-shared",
                               count=None),
                   state_alert("ASK-2", DUP, created="2026-09-02", fp="fp-shared",
                               count=4)])
        lane(b)
        self.assertEqual(closes(b), ["ASK-1"])

    def test_a_standing_older_ticket_with_unseen_repeats_stays_open(self):
        """It still holds its own fingerprint and has counted 3 with 2 written:
        the third is unknown, so it cannot be shown to be the kept message."""
        b = Board([state_alert("ASK-1", DUP, created="2026-09-01", tag="wt", count=3),
                   state_alert("ASK-2", DUP, created="2026-09-02", tag="consulting")])
        b.comments["uuid-ASK-1"] = [still_firing(2, DUP, tag="wt")]
        lane(b)
        self.assertEqual(closes(b), [])

    def test_negative_control_a_pre_cache_ticket_closes_on_its_record(self):
        """The 47 critic tickets predate the dedup cache: no counter names them."""
        b = Board([state_alert("ASK-1", DUP, created="2026-09-01", tag="wt", count=None),
                   state_alert("ASK-2", DUP, created="2026-09-02", tag="consulting")])
        lane(b)
        self.assertEqual(closes(b), ["ASK-1"])

    def test_a_kept_ticket_closed_meanwhile_closes_nothing(self):
        b = Board([state_alert("ASK-1", DUP, created="2026-09-01"),
                   state_alert("ASK-2", DUP, created="2026-09-02")])
        pool, _ = triage.lane_pool(b)
        b.issues["ASK-2"]["state"] = {"name": "Canceled", "type": "canceled"}
        with redirect_stdout(io.StringIO()):
            triage.run_prepass(b, pool, True, lambda r, n: None)
        self.assertEqual(closes(b), [])

    def test_a_dry_run_names_the_duplicates_and_writes_nothing(self):
        b = Board([state_alert("ASK-1", DUP, created="2026-09-01"),
                   state_alert("ASK-2", DUP, created="2026-09-02")])
        _, _, out, _ = lane(b, apply=False)
        self.assertEqual(b.mutations(), [])
        self.assertIn("WOULD CLOSE", out)
        self.assertIn("duplicate 1", out)


class TestB6APrShapeEndsWithItsPr(DedupScratch):
    """#630 review r1, major 1. Four shapes page about a PR, and "ASK-50 is Done"
    does not end "PR #10 is still red". The first cut closed them anyway."""

    CI = ("ci-redrive: ASK-50 PR #10 is still red on validate after the machine "
          "tier. https://github.com/o/r/pull/10")
    ARMED = "worker: ASK-50 PR #10 is NOT armed for auto-merge https://github.com/o/r/pull/10"

    def test_an_open_pr_keeps_its_page_open_after_the_issue_is_done(self):
        for msg in (self.CI, self.ARMED):
            b = Board([work("ASK-50", "completed", "Done"), state_alert("ASK-1", msg)])
            _, seen, _, _ = lane(b, pr_state=lambda r, n: "OPEN")
            self.assertEqual((closes(b), seen), ([], ["ASK-1"]), msg)

    def test_a_pr_shape_with_no_url_never_closes_on_its_issue(self):
        b = Board([work("ASK-50", "completed", "Done"),
                   state_alert("ASK-1", "ci-redrive: ASK-50 PR #10 is still red on validate")])
        lane(b, pr_state=lambda r, n: "MERGED")
        self.assertEqual(closes(b), [])

    def test_negative_control_a_closed_pr_and_an_ended_issue_close(self):
        b = Board([work("ASK-50", "completed", "Done"), state_alert("ASK-1", self.CI)])
        lane(b, pr_state=lambda r, n: "CLOSED")
        self.assertEqual(closes(b), ["ASK-1"])
        self.assertIn("o/r#10 is closed unmerged and ASK-50 is Done",
                      b.comments["uuid-ASK-1"][-1])


class TestB7TheReadBoundResumesWhereItStopped(DedupScratch):
    """#630 review r1, major 2. Alerts about open subjects at the front of the
    oldest-first pool spent the whole read bound on every pass, so the closable
    ones behind them were never examined."""

    def passes(self, b, n, apply=True, max_lookups=5):
        closed = []
        for _ in range(n):
            pool, _ = triage.lane_pool(b)
            with redirect_stdout(io.StringIO()):
                _, tally = triage.run_prepass(b, pool, apply, lambda r, n: None,
                                              max_lookups=max_lookups)
            closed.append(tally["closed"])
        return closed

    def board(self):
        return Board([work(f"ASK-{60 + n}", "backlog") for n in range(5)]
                     + [work("ASK-50", "completed", "Done")]
                     + [state_alert(f"ASK-{n + 1}", stuck(f"ASK-{60 + n}"),
                                    created=f"2026-08-0{n + 1}") for n in range(5)]
                     + [state_alert("ASK-8", STUCK, created="2026-08-08"),
                        state_alert("ASK-9", "kipi dispatch: ASK-50 was launched but "
                                    "died immediately", created="2026-08-09")])

    def test_closable_alerts_behind_live_ones_are_reached(self):
        b = self.board()
        self.assertEqual(self.passes(b, 1), [0], "5 open subjects spend the bound of 5")
        self.assertEqual(self.passes(b, 1), [2])
        self.assertEqual(sorted(closes(b)), ["ASK-8", "ASK-9"])

    def test_a_dry_run_does_not_move_the_cursor(self):
        b = self.board()
        self.passes(b, 1, apply=False)
        self.assertFalse(_CURSOR.exists())
        self.assertEqual(self.passes(b, 1), [0], "the apply pass still starts at the oldest")

    def test_a_pass_that_saw_everything_starts_from_the_oldest_next(self):
        b = self.board()
        self.passes(b, 1)
        self.assertIsNotNone(triage.read_cursor())
        self.passes(b, 1, max_lookups=100)
        self.assertIsNone(triage.read_cursor())

    def test_a_cached_read_does_not_carry_the_cursor_past_a_skipped_alert(self):
        """C rides on A's cached read after B ran out of reads. The cursor must
        stop at A, or B is skipped again next pass."""
        b = Board([work("ASK-60", "backlog"), work("ASK-61", "completed", "Done"),
                   state_alert("ASK-1", stuck("ASK-60"), created="2026-08-01"),
                   state_alert("ASK-2", stuck("ASK-61"), created="2026-08-02"),
                   state_alert("ASK-3", "kipi dispatch: ASK-60 was launched but died "
                               "immediately", created="2026-08-03")])
        self.assertEqual(self.passes(b, 2, max_lookups=2), [0, 1])
        self.assertEqual(closes(b), ["ASK-2"])


class TestB5PrepassOnlyCallsNoModel(DedupScratch):
    """The founder's drain runs the pre-pass alone, so it spends no quota."""

    def test_prepass_only_closes_and_asks_no_model(self):
        b = Board([work("ASK-50", "completed"), state_alert("ASK-1", STUCK),
                   alert("ASK-2")])
        rc, seen, out, err = lane(b, prepass_only=True)
        self.assertEqual(closes(b), ["ASK-1"], out + err)
        self.assertEqual(seen, [])
        self.assertIn("1 still queued", out)
        self.assertEqual(rc, 0, err)

    def test_the_cli_has_the_flag(self):
        a = triage.build_parser().parse_args(["run", "--prepass-only"])
        self.assertTrue(a.prepass_only)


# ---------------------------------------------------------------------------
# ASK-4014: the hold's exit. A held alert re-enters on an EVENT since its hold,
# never on age; one whose subject ended is closed by the pre-pass. Measured
# 2026-11-08: 59 held alerts, none ever re-tested, because lane_pool skipped
# every held alert and the rationale asked for a hand edit nothing made.
# ---------------------------------------------------------------------------
HOLD_AT = "2026-10-01T00:00:00Z"
AFTER = "2026-10-05T00:00:00Z"
BEFORE = "2026-09-20T00:00:00Z"


def hold_note(desc="", model=None, basis=True):
    """The rationale do_hold posts, with or without the basis marker (a hold from
    before ASK-4014 has none)."""
    body = f"{triage.HOLD_MARKER}\nTriage decision: not executable.\n\nwhy"
    # getattr, so this fixture also builds against a script without the exit
    # (the red run on main), and the cases fail on behaviour, not on a name.
    if basis and hasattr(triage, "hold_basis"):
        body += "\n" + triage.hold_basis(desc, model)
    return body


def held(ident, msg=None, comments=(), basis=True, model=None, **kw):
    """A held alert, with the hold note dated HOLD_AT plus (time, body) comments."""
    a = state_alert(ident, msg or f"lane-h-digest: something odd ({ident})", **kw)
    a["labels"]["nodes"].append({"id": "lid-triage:held", "name": "triage:held"})
    notes = [(HOLD_AT, hold_note(a["description"], model, basis))] + list(comments)
    notes.sort(key=lambda c: c[0])
    return a, notes


def board_with(*helds, extra=()):
    issues = [a for a, _ in helds] + list(extra)
    b = Board(issues, team_labels=("owner:sana", "needs-triage", "triage:held"))
    for a, notes in helds:
        b.comments[a["id"]] = [body for _, body in notes]
        b.comment_at[a["id"]] = [at for at, _ in notes]
    return b


def label_removals(board):
    return [v["id"] for q, v in board.mutations()
            if "issueUpdate" in q and "lid-triage:held" in (v["input"].get("removedLabelIds") or [])]


class TestH1AHeldAlertReentersOnlyOnAnEvent(DedupScratch):

    def test_an_unchanged_hold_stays_held_however_old(self):
        """The mutant: re-entering by age. Held 13 months ago, nothing since."""
        a, notes = held("ASK-1")
        notes[0] = ("2025-10-01T00:00:00Z", notes[0][1])
        b = board_with((a, notes))
        b.comment_at[a["id"]] = ["2025-10-01T00:00:00Z"]
        rc, seen, out, err = lane(b)
        self.assertEqual(seen, [], "an unchanged hold went to the model")
        self.assertEqual(label_removals(b), [])
        self.assertIn("held: 1 after the pre-pass, 0 re-entered, 1 unchanged", out)
        self.assertEqual(rc, 0, err)

    def test_a_repeat_after_the_hold_reenters_it_with_the_evidence(self):
        msg = "lane-h-digest: something odd (ASK-1)"
        a, notes = held("ASK-1", msg, comments=[(AFTER, still_firing(2, msg))])
        b = board_with((a, notes))
        seen = []
        out, err = io.StringIO(), io.StringIO()

        def decider(issue):
            seen.append(issue)
            return None
        with patch.object(triage, "write_run_evidence", lambda line: None), \
             redirect_stdout(out), redirect_stderr(err):
            triage.run_triage(b, limit=8, apply=True, decider=decider,
                              pr_state=lambda r, n: None)
        self.assertEqual([i["identifier"] for i in seen], ["ASK-1"], out.getvalue())
        self.assertNotIn("triage:held", b.labels_of("ASK-1"))
        self.assertIn("it recurred since the hold", triage.prompt_description(seen[0]))
        note = b.comments["uuid-ASK-1"][-1]
        self.assertIn(triage.REENTRY_MARKER, note)
        self.assertIn("1 repeat comment(s)", note)

    def test_a_repeat_from_before_the_hold_is_not_an_event(self):
        msg = "lane-h-digest: something odd (ASK-1)"
        a, notes = held("ASK-1", msg, comments=[(BEFORE, still_firing(2, msg))])
        _, seen, _, _ = lane(board_with((a, notes)))
        self.assertEqual(seen, [])

    def test_alert_to_linear_counting_it_after_the_hold_reenters_it(self):
        a, notes = held("ASK-1")
        triage_dedup = {"issue_id": "uuid-ASK-1", "identifier": "ASK-1", "count": 3,
                        "last_at": triage._epoch(AFTER)}
        dedup_state("fp-ASK-1", **triage_dedup)
        b = board_with((a, notes))
        # Counted an hour ago: still firing. A count older than QUIET_HOURS on a
        # held alert closes it instead (ASK-7845, TestQ1).
        with patch.object(triage, "_wall_now", lambda: triage._epoch(AFTER) + 3600,
                          create=True):
            _, seen, _, _ = lane(b)
        self.assertEqual(seen, ["ASK-1"])
        self.assertIn("alert-to-linear counted it again", b.comments["uuid-ASK-1"][-1])

    def test_a_changed_description_reenters_it(self):
        a, notes = held("ASK-1")
        a["description"] += "\nedited after the hold"
        _, seen, _, _ = lane(board_with((a, notes)))
        self.assertEqual(seen, ["ASK-1"])

    def test_a_new_triage_model_reenters_it(self):
        a, notes = held("ASK-1", model="claude-old-model")
        b = board_with((a, notes))
        _, seen, _, _ = lane(b)
        self.assertEqual(seen, ["ASK-1"])
        self.assertIn("claude-old-model to", b.comments["uuid-ASK-1"][-1])

    def test_a_hold_with_no_basis_re_enters_only_on_recurrence(self):
        """A hold from before ASK-4014: no digest, no model, so only (a) applies."""
        a, notes = held("ASK-1", basis=False)
        a["description"] += "\nedited"
        _, seen, _, _ = lane(board_with((a, notes)))
        self.assertEqual(seen, [])

    def test_an_unreadable_comment_list_keeps_the_hold(self):
        a, notes = held("ASK-1")
        b = board_with((a, notes))
        b.comments[a["id"]] += ["x"] * triage.COMMENTS_PAGE
        _, seen, out, _ = lane(b)
        self.assertEqual(seen, [])
        self.assertIn("1 unreadable", out)

    def test_a_dry_run_writes_nothing(self):
        msg = "lane-h-digest: something odd (ASK-1)"
        a, notes = held("ASK-1", msg, comments=[(AFTER, still_firing(2, msg))])
        b = board_with((a, notes))
        _, _, out, _ = lane(b, apply=False)
        self.assertEqual(b.mutations(), [])
        self.assertIn("WOULD RE-ENTER", out)


class TestH2AReheldAlertDoesNotLoop(DedupScratch):
    """The baseline is the LATEST hold or re-entry note. Keyed on the first hold,
    an alert the model holds again re-enters every night on the same old repeat."""

    def test_rehold_then_next_pass_stays_held(self):
        msg = "lane-h-digest: something odd (ASK-1)"
        a, notes = held("ASK-1", msg, comments=[(AFTER, still_firing(2, msg))])
        b = board_with((a, notes))
        b.now = "2026-11-08T03:00:00Z"
        lane_holds = lambda i: ("HOLD", "still not executable")  # noqa: E731
        with patch.object(triage, "write_run_evidence", lambda line: None), \
             redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            triage.run_triage(b, limit=8, apply=True, decider=lane_holds,
                              pr_state=lambda r, n: None)
        self.assertIn("triage:held", b.labels_of("ASK-1"), "the model's re-hold did not land")
        # The re-hold posted its own reason and basis after the re-entry note.
        self.assertIn(triage.HOLD_MARKER, b.comments["uuid-ASK-1"][-1])
        self.assertIn("still not executable", b.comments["uuid-ASK-1"][-1])
        b.now = "2026-11-09T03:00:00Z"
        _, seen, _, _ = lane(b)
        self.assertEqual(seen, [], "the same old repeat re-entered it a second night")

    def test_a_retried_hold_posts_its_rationale_once(self):
        """R7 still holds: the latest note is this hold's, so nothing is re-posted."""
        a = alert("ASK-1")
        b = Board([a], team_labels=("owner:sana", "needs-triage", "triage:held"))
        triage._post_hold_rationale(b, a["id"], "ASK-1", "why", a["description"])
        triage._post_hold_rationale(b, a["id"], "ASK-1", "why", a["description"])
        self.assertEqual(len(b.comments[a["id"]]), 1)


class TestH3AHeldAlertWhoseSubjectEndedIsClosed(DedupScratch):

    def test_the_pre_pass_closes_a_held_stuck_alert_whose_issue_is_done(self):
        a, notes = held("ASK-1", STUCK)
        b = board_with((a, notes), extra=[work("ASK-50", "completed", "Done")])
        rc, seen, out, err = lane(b)
        self.assertEqual(closes(b), ["ASK-1"], out + err)
        self.assertEqual(seen, [])
        self.assertIn("ASK-50 is Done", b.comments["uuid-ASK-1"][-1])
        self.assertEqual(rc, 0, err)

    def test_a_held_stuck_alert_whose_issue_is_open_stays_held(self):
        a, notes = held("ASK-1", STUCK)
        b = board_with((a, notes), extra=[work("ASK-50", "backlog")])
        _, seen, _, _ = lane(b)
        self.assertEqual(closes(b), [])
        self.assertEqual(seen, [])


class TestH4AReentryNeverRemovesTheLabelWithoutItsNote(DedupScratch):

    def test_a_failed_note_keeps_the_hold_and_fails_the_pass(self):
        msg = "lane-h-digest: something odd (ASK-1)"
        a, notes = held("ASK-1", msg, comments=[(AFTER, still_firing(2, msg))])
        b = board_with((a, notes))
        b.comment_ok = False
        rc, seen, _, err = lane(b)
        self.assertEqual(label_removals(b), [])
        self.assertIn("triage:held", b.labels_of("ASK-1"))
        self.assertEqual(seen, [])
        self.assertEqual(rc, 1, err)
        self.assertIn("re-entry(ies) failed", err)


class TestH5TheHoldNoteNamesItsConsumer(unittest.TestCase):

    def test_the_hold_note_asks_for_no_hand_edit(self):
        a = alert("ASK-1")
        b = Board([a], team_labels=("owner:sana", "needs-triage", "triage:held"))
        triage._post_hold_rationale(b, a["id"], "ASK-1", "why", a["description"])
        note = b.comments[a["id"]][0]
        self.assertNotIn("Remove the", note)
        self.assertIn("re-tests this hold every pass", note)
        self.assertTrue(triage.HOLD_BASIS_RE.search(note), note)


# ---------------------------------------------------------------------------
# ASK-7845: a held alert that stopped firing closes. Measured 2026-12-21 on the
# live board: 82 held, 4 of them carry a subject shape the pre-pass knows, and a
# hold left only on recurrence, so 0 closed a night for 4 nights while held grew
# 37 to 66. 40 of the 82 had not been counted by alert-to-linear for 24h or more.
# Founder 2026-12-21: an alert that clears on its own is not a ticket.
# ---------------------------------------------------------------------------
NOW = 1_794_106_800.0          # 2026-11-08T03:00:00Z, the Board's own clock


def quiet_lane(board, apply=True):
    with patch.object(triage, "_wall_now", lambda: NOW):
        return lane(board, apply=apply)


class TestQ1AHeldAlertThatStoppedFiringCloses(DedupScratch):

    def held_seen(self, ident, hours_ago, **kw):
        a, notes = held(ident, **kw)
        if hours_ago is not None:
            dedup_state(f"fp-{ident}", issue_id=f"uuid-{ident}", identifier=ident,
                        count=1, last_at=NOW - hours_ago * 3600)
        return a, notes

    def test_held_and_quiet_for_two_days_closes_with_its_reason(self):
        b = board_with(self.held_seen("ASK-1", 50))
        rc, seen, out, err = quiet_lane(b)
        self.assertEqual(closes(b), ["ASK-1"], out + err)
        self.assertEqual(seen, [], "a quiet alert went to the model")
        note = b.comments["uuid-ASK-1"][-1]
        self.assertIn("50h ago", note)
        self.assertIn("files a new ticket", note)
        self.assertIn("(quiet 1)", out)
        self.assertEqual(rc, 0, err)

    def test_quiet_for_less_than_two_days_stays_open(self):
        # ASK-7491, measured 2026-12-22: of the first 42 quiet closes, 3 fired
        # again within 48h (ASK-7535 after 28h, ASK-7474 and ASK-7481 after 40h
        # and 41h). All three were then digested, so no builder saw them.
        for hours in (25, 41, 47):
            b = board_with(self.held_seen("ASK-1", hours))
            _, _, out, err = quiet_lane(b)
            self.assertEqual(closes(b), [], f"{hours}h: {out}{err}")

    def test_held_and_seen_recently_stays_open(self):
        b = board_with(self.held_seen("ASK-1", 2))
        _, _, out, err = quiet_lane(b)
        self.assertEqual(closes(b), [], out + err)

    def test_an_unheld_quiet_alert_is_left_to_the_model(self):
        a = state_alert("ASK-1", "lane-h-digest: something odd (ASK-1)")
        dedup_state("fp-ASK-1", issue_id="uuid-ASK-1", identifier="ASK-1", count=1,
                    last_at=NOW - 72 * 3600)
        b = Board([a])
        _, seen, out, err = quiet_lane(b)
        self.assertEqual(closes(b), [], out + err)
        self.assertEqual(seen, ["ASK-1"])

    def test_no_last_seen_time_never_closes(self):
        b = board_with(self.held_seen("ASK-1", None))
        _, _, out, err = quiet_lane(b)
        self.assertEqual(closes(b), [], out + err)

    def test_a_state_naming_another_ticket_never_closes(self):
        a, notes = held("ASK-1")
        dedup_state("fp-ASK-1", issue_id="uuid-ASK-9", identifier="ASK-9", count=1,
                    last_at=NOW - 72 * 3600)
        b = board_with((a, notes))
        _, _, out, err = quiet_lane(b)
        self.assertEqual(closes(b), [], out + err)

    def test_a_dry_run_previews_and_writes_nothing(self):
        b = board_with(self.held_seen("ASK-1", 50))
        _, _, out, _ = quiet_lane(b, apply=False)
        self.assertEqual(b.mutations(), [])
        self.assertIn("1 would close (quiet 1)", out)


class TestQ2DuplicateStateIsNotOpen(unittest.TestCase):

    def test_fetch_open_leaves_out_the_duplicate_state_type(self):
        """67 a night were refused for state type 'duplicate': closed tickets read
        as open, and counted as open by every reader of fetch_open."""
        seen = {}

        class Capture:
            def graphql(self, q, v):
                seen.update(v)
                return {"issues": {"pageInfo": {"hasNextPage": False}, "nodes": []}}
        triage.fetch_open(Capture(), None)
        self.assertIn("duplicate", seen["f"]["state"]["type"]["nin"])


class TestHeldAlertsAreLeftOut(unittest.TestCase):
    """`linear-alert-triage.py count`: held alerts leave the per-project count
    (ASK-7845). count_open is pure, fed hand-built issues."""

    ALERT = "Filed automatically.\n\n<!-- kipi-alert-fingerprint: fp1 -->"

    @staticmethod
    def issue(project, desc="work", labels=()):
        return {"description": desc, "project": {"name": project},
                "labels": {"nodes": [{"name": n} for n in labels]}}

    def test_held_alert_is_counted_apart(self):
        i, A = self.issue, self.ALERT
        per, held = triage.count_open([
            i("kipi-system"), i("kipi-system", A),          # work, open unheld alert
            i("kipi-system", A, ("triage:held",)),            # held: left out
            i("chief", A, ("triage:held",)), i(None)])
        self.assertEqual(per["kipi-system"], 2)
        self.assertNotIn("chief", per)
        self.assertEqual(per["(no project)"], 1)
        self.assertEqual(held, 2)
        self.assertIn("left out: 2 held alert(s)", triage.render_count(per, held))

    def test_a_held_label_on_ordinary_work_is_still_counted(self):
        per, held = triage.count_open([self.issue("kipi-system", "work", ("triage:held",))])
        self.assertEqual((per["kipi-system"], held), (1, 0))

    def test_the_cli_has_the_count_verb(self):
        self.assertEqual(triage.build_parser().parse_args(["count"]).verb, "count")


REHELD_AT = "2026-10-06T00:00:00Z"
AFTER2 = "2026-10-09T00:00:00Z"


class TestR1ARepeatRecurrenceIsPromotedNotHeldAgain(DedupScratch):
    """ASK-7774: 11 of 13 alerts released on 2026-12-21 were held again in the same
    run. The comment shapes are the real ones: hold note, re-entry note naming the
    recurrence, the model's re-hold, then another "Still firing." repeat."""

    def reheld(self, ident="ASK-1"):
        msg = f"lane-h-digest: something odd ({ident})"
        reentry = (f"{triage.REENTRY_MARKER}\nlinear-alert-triage.py returned this alert from "
                   "triage:held to the nightly pool: it recurred since the hold (1 repeat comment(s)).")
        a, notes = held(ident, msg, comments=[(AFTER, still_firing(2, msg)), ("2026-10-05T01:00:00Z", reentry),
                                              (REHELD_AT, hold_note(None, None)),
                                              (AFTER2, still_firing(3, msg))])
        return a, notes

    def test_second_recurrence_is_promoted_with_a_dor_and_no_model_call(self):
        a, notes = self.reheld()
        a_desc = a["description"]
        b = board_with((a, notes))
        _, seen, out, err = lane(b)
        self.assertEqual(seen, [], "a repeat recurrence went to the model again")
        labels = b.labels_of("ASK-1")
        self.assertNotIn("triage:held", labels)
        self.assertNotIn("needs-triage", labels)
        desc = b.issues["ASK-1"]["description"]
        self.assertIn("Definition of Ready", desc)
        self.assertIn("### Acceptance criteria", desc)
        self.assertNotEqual(desc, a_desc)
        self.assertIn("ASK-1: PROMOTED (recurred after its holds)", out)
        self.assertIn("1 promoted on a repeat recurrence", out)

    def test_first_recurrence_still_reenters_for_the_model(self):
        msg = "lane-h-digest: something odd (ASK-1)"
        a, notes = held("ASK-1", msg, comments=[(AFTER, still_firing(2, msg))])
        b = board_with((a, notes))
        _, seen, out, _ = lane(b)
        self.assertEqual(seen, ["ASK-1"], out)
        self.assertNotIn("PROMOTED", out)

    def test_dry_run_writes_nothing(self):
        a, notes = self.reheld()
        b = board_with((a, notes))
        _, _, out, _ = lane(b, apply=False)
        self.assertEqual(b.mutations(), [])
        self.assertIn("WOULD PROMOTE", out)


class TestR2TheDigestIsNeverHeldOrTriaged(DedupScratch):

    def test_titles_match_alert_to_linear(self):
        sink = _load("alert_to_linear_titles", "alert-to-linear.py")
        self.assertEqual(triage.DIGEST_TITLES,
                         (sink.DIGEST_TITLE, sink._PRECISION_DIGEST_PREFIX))

    def test_a_held_digest_is_released_and_not_judged(self):
        a, notes = held("ASK-7162")
        a["title"] = triage.DIGEST_TITLES[0]
        desc = a["description"]
        b = board_with((a, notes))
        _, seen, out, _ = lane(b)
        self.assertEqual(seen, [])
        self.assertNotIn("triage:held", b.labels_of("ASK-7162"))
        self.assertEqual(b.issues["ASK-7162"]["description"], desc, "the digest was promoted")
        self.assertIn("intake digest", b.comments["uuid-ASK-7162"][-1])

    def test_a_failed_digest_unhold_is_a_failed_pass(self):
        """PR #1383 review, major: the failure was swallowed and the pass exited 0."""
        a, notes = held("ASK-7162")
        a["title"] = triage.DIGEST_TITLES[0]
        b = board_with((a, notes))
        b.comment_ok = False            # the note does not post, so do_reenter raises
        rc, _, _, err = lane(b)
        self.assertIn("triage:held", b.labels_of("ASK-7162"))
        self.assertEqual(rc, 1, err)
        self.assertIn("DIGESTS: 1 held digest(s) not released", err)

    def test_an_unheld_precision_digest_never_reaches_the_model(self):
        a = state_alert("ASK-7900", "precision digest body")
        a["title"] = triage.DIGEST_TITLES[1] + "critical-stall (ASK-7789)"
        b = Board([a], team_labels=("owner:sana", "needs-triage", "triage:held"))
        _, seen, _, _ = lane(b)
        self.assertEqual(seen, [])
        self.assertEqual(b.mutations(), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
