#!/usr/bin/env python3
"""founder_notify.deliver(): "delivered" must say where the text actually is.

Review finding (PR #746, ASK-4479 S2): chief's dm_length turns a message over 20 rows
or 2000 chars into a first line plus an app Chat link, while deliver() reported a
plain delivery. The full text IS saved to the app Chat, so the delivery is honest,
but the result has to say so. These tests pin that.

No live path: the chief package here is a throwaway one written into a temp dir that
mirrors chief's phone_text shaping (fits / dm_length / save_long) and a post_to that
sends through a recording transport. Nothing is sent anywhere.
"""
import importlib.util
import json
import os
import sys
import tempfile
import textwrap
import unittest

import pytest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "scripts", "founder_notify.py")

_FAKE_PHONE_TEXT = '''
APP_LINK = "https://app.example.invalid"
def plain_links(text):
    return text or ""
DM_MAX_CHARS = 2000
DM_MAX_LINES = 20
SAVE_OK = {ok}
def fits(answer):
    t = (answer or "").strip()
    return len(t) <= DM_MAX_CHARS and t.count("\\n") < DM_MAX_LINES
def save_long(text):
    import os
    where = os.environ.get("FAKE_SAVES")
    if where:
        with open(where, "a") as fh:
            fh.write(text + chr(0))
    return "row1" if SAVE_OK else None
def dm_length(answer, saver=None):
    text = (answer or "").strip()
    if fits(text):
        return text
    first = next((l.strip() for l in text.splitlines() if l.strip()), "")
    saved = (saver or save_long)(text)
    if saved:
        return first + "\\nFull answer is in the app Chat: " + APP_LINK + ("/chat?m=" + saved if isinstance(saved, str) else "/chat")
    return text[:DM_MAX_CHARS - 60] + "\\n(cut: the full text could not be saved to the app)"
'''

_FAKE_TELEGRAM_OUT = '''
import os
from . import phone_text
def post_to(chat, text, label, saver=None):
    shown = label + ": " + text.strip()
    line = phone_text.dm_length(shown, saver=saver)
    if os.environ.get("FAKE_HOLD"):
        return {"delivered": True, "held": True, "reason": "kept for retry: down"}
    return {"delivered": True, "refused": False, "chat": chat, "sent": line, "got": text}
'''

_FAKE_PING_GATE = '''
def unquote(s):
    return s or ""
def check_whatsapp(text, alert_class=None):
    if (text or "").count(chr(10)) >= 20:
        return {"send": False, "reasons": ["too-long"], "words": []}
    if "REFUSE-ME" in (text or ""):
        return {"send": False, "reasons": ["engineering-on-whatsapp"], "words": ["ASK id"]}
    return {"send": True, "reasons": [], "words": []}
'''


def _load():
    spec = importlib.util.spec_from_file_location("founder_notify_t", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _fake_chief(root, save_ok=True):
    pkg = os.path.join(root, "chief")
    os.makedirs(pkg)
    open(os.path.join(pkg, "__init__.py"), "w").close()
    with open(os.path.join(pkg, "phone_text.py"), "w") as f:
        f.write(_FAKE_PHONE_TEXT.format(ok=save_ok))
    with open(os.path.join(pkg, "telegram_out.py"), "w") as f:
        f.write(_FAKE_TELEGRAM_OUT)
    with open(os.path.join(pkg, "ping_gate.py"), "w") as f:
        f.write(_FAKE_PING_GATE)


class TestDeliverSaysWhereTheTextIs(unittest.TestCase):
    def setUp(self):
        self.mod = _load()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        # pytest sets PYTEST_CURRENT_TEST, which makes deliver() refuse by design.
        p = mock.patch.object(self.mod, "_under_test", return_value=False)
        p.start()
        self.addCleanup(p.stop)

    def _deliver(self, message, save_ok=True, hold=False):
        _fake_chief(self.tmp.name, save_ok)
        env = {"KIPI_CHIEF_ROOT": self.tmp.name}
        if hold:
            env["FAKE_HOLD"] = "1"
        with mock.patch.dict(os.environ, env):
            os.environ.pop("KIPI_FOUNDER_NOTIFY_CMD", None)
            return self.mod.deliver(message, timeout=30)

    def test_short_message_is_plain_delivery(self):
        res = self._deliver("short note")
        self.assertTrue(res["delivered"])
        self.assertNotIn("collapsed", res)
        self.assertNotIn("held", res)

    def test_forty_line_message_reports_collapsed_with_the_link(self):
        body = "\n".join(f"row {i}" for i in range(40))
        res = self._deliver(body)
        self.assertTrue(res["delivered"])
        self.assertTrue(res.get("collapsed"), res)
        self.assertTrue(res["saved"])
        self.assertTrue(res["link"].endswith("/chat"), res)

    def test_a_long_message_whose_save_fails_is_gated_as_post_will_gate_it(self):
        """PR #749 review round 2, minor 3: with the app save down, _post's dm_length
        keeps the whole text (cut to 1940 chars) and the gate refuses it too-long. The
        pre-check gated a stand-in link line instead and passed. It must see what
        _post sees: refused, nothing posted, and the save failing too means no
        fallback line either."""
        body = "\n".join(f"row {i}" for i in range(40))
        res = self._deliver(body, save_ok=False)
        self.assertFalse(res["delivered"], res)
        self.assertTrue(res.get("fallback"), res)
        self.assertIn("too-long", res.get("gate_reasons") or [], res)

    def test_held_key_is_carried(self):
        res = self._deliver("short note", hold=True)
        self.assertTrue(res["delivered"])
        self.assertTrue(res.get("held"), res)

    def test_runner_seam_passes_the_flags_through(self):
        out = json.dumps({"delivered": True, "collapsed": True, "saved": True, "link": "L/chat"})
        res = self.mod.deliver("x", runner=lambda a, c, t: (0, out))
        self.assertTrue(res["collapsed"])
        self.assertEqual(res["link"], "L/chat")

    @pytest.mark.mac_only  # skips on a GitHub runner, so the commit runs it (ASK-7719)
    def test_the_fake_length_rule_matches_chiefs_when_chief_is_present(self):
        chief = self.mod.DEFAULT_CHIEF_ROOT
        real = os.path.join(chief, "chief", "phone_text.py")
        if not os.path.exists(real):
            self.skipTest("no chief checkout on this machine")
        spec = importlib.util.spec_from_file_location("real_phone_text", real)
        rm = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(rm)
        ns = {}
        exec(_FAKE_PHONE_TEXT.format(ok=True), ns)
        for text in ("a", "\n".join("x" * 5 for _ in range(19)), "\n".join("x" for _ in range(20)),
                     "y" * 2000, "y" * 2001):
            self.assertEqual(rm.fits(text), ns["fits"](text), repr(text[:20]))



class TestWhichChiefRuns(unittest.TestCase):
    """ASK-7575. Both scripts ran chief from ~/projects/chief, a human's checkout. It fell 81
    commits behind, so a founder message would run code two days old. The deployed runtime
    is the one com.chief.deploy keeps at chief's main."""

    RUNTIME = os.path.join(os.path.expanduser("~"), ".local", "state", "chief", "runtime", "chief")

    def _report(self):
        path = os.path.join(os.path.dirname(os.path.abspath(self.mod.__file__)), "fleet-api-report.py")
        spec = importlib.util.spec_from_file_location("fleet_api_report_root", path)
        rep = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(rep)
        return rep

    def setUp(self):
        self.mod = _load()
        env = {k: v for k, v in os.environ.items()
               if k not in ("KIPI_CHIEF_ROOT", "KIPI_FOUNDER_NOTIFY_CMD", "KIPI_CHIEF_ALERT")}
        p = mock.patch.dict(os.environ, env, clear=True)
        p.start()
        self.addCleanup(p.stop)

    def test_a_founder_message_runs_the_deployed_chief(self):
        self.assertEqual(self.mod._argv("x", "chief", None, None)[1], self.RUNTIME)

    def test_the_fleet_report_runs_the_deployed_chief(self):
        self.assertEqual(self._report().chief_alert_argv()[1], self.RUNTIME)

    def test_kipi_chief_root_still_overrides_both(self):
        with mock.patch.dict(os.environ, {"KIPI_CHIEF_ROOT": "/elsewhere"}):
            self.assertEqual(self.mod._argv("x", "chief", None, None)[1], "/elsewhere")
            self.assertEqual(self._report().chief_alert_argv()[1], "/elsewhere")


class TestDetailAndVerdict(unittest.TestCase):
    """ASK-4479 S2. The detail path (the digest's full list behind the app link) and
    the rule that chief saying nothing is not a delivery."""

    def setUp(self):
        self.mod = _load()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = mock.patch.object(self.mod, "_under_test", return_value=False)
        p.start()
        self.addCleanup(p.stop)

    def _child(self, message, detail, save_ok=True, kind=None):
        """deliver() against the fake chief, keeping the child's own JSON."""
        import subprocess
        _fake_chief(self.tmp.name, save_ok)
        seen = {}

        def runner(a, c, t):
            done = subprocess.run(a, cwd=c, capture_output=True, text=True, timeout=t)
            seen["answer"] = json.loads(done.stdout.strip().splitlines()[-1])
            return done.returncode, done.stdout

        with mock.patch.dict(os.environ, {"KIPI_CHIEF_ROOT": self.tmp.name}):
            os.environ.pop("KIPI_FOUNDER_NOTIFY_CMD", None)
            res = self.mod.deliver(message, runner=runner, timeout=30, detail=detail, kind=kind)
        return res, seen["answer"]

    def test_the_child_sends_exactly_what_with_detail_composes(self):
        res, answer = self._child("Linear today: 1 closed, 0 opened.", "ASK-1 the full list")
        self.assertEqual(answer["got"], self.mod.with_detail(
            "Linear today: 1 closed, 0 opened.", "row1", "https://app.example.invalid"))
        self.assertTrue(res["delivered"] and res["detail_saved"], res)

    def test_a_failed_save_says_so_on_the_phone_line(self):
        res, answer = self._child("Linear today: 1 closed, 0 opened.", "ASK-1 the full list", save_ok=False)
        self.assertEqual(answer["got"], self.mod.with_detail(
            "Linear today: 1 closed, 0 opened.", None, "https://app.example.invalid"))
        self.assertIn(self.mod.DETAIL_UNSAVED, answer["got"])
        self.assertFalse(res["detail_saved"], res)

    def test_no_detail_sends_the_message_unchanged(self):
        res, answer = self._child("short note", None)
        self.assertEqual(answer["got"], "short note")
        self.assertNotIn("detail_saved", res)

    def test_a_message_chief_would_refuse_goes_out_as_the_fallback_line(self):
        """PR #749 review, major 2: the refused text never reaches post_to (that call is
        what files the Sana ticket); the full text is saved and one clean line goes."""
        saves = os.path.join(self.tmp.name, "saves.bin")
        with mock.patch.dict(os.environ, {"FAKE_SAVES": saves}):
            res, answer = self._child("brief with REFUSE-ME inside", None, kind="Morning brief")
        self.assertTrue(res["delivered"] and res["fallback"] and res["full_saved"], res)
        self.assertEqual(answer["got"], self.mod.fallback_line("Morning brief", "row1", "https://app.example.invalid"))
        with open(saves) as fh:
            self.assertIn("brief with REFUSE-ME inside", fh.read())

    def test_a_refusal_whose_save_fails_is_undelivered_and_never_posted(self):
        res, answer = self._child("brief with REFUSE-ME inside", None, save_ok=False)
        self.assertFalse(res["delivered"], res)
        self.assertTrue(res["fallback"] and not res["full_saved"], res)
        self.assertNotIn("got", answer, "post_to ran with a text chief refuses")

    def test_an_empty_message_is_undelivered_and_nothing_is_saved(self):
        """PR #749 review round 2, minor 4: an empty message became a fallback and
        delivered a link to a blank app note. Before this PR chief said "empty"."""
        saves = os.path.join(self.tmp.name, "saves.bin")
        with mock.patch.dict(os.environ, {"FAKE_SAVES": saves}):
            res, answer = self._child("   ", None, kind="Morning brief")
        self.assertFalse(res["delivered"], res)
        self.assertNotIn("got", answer, "post_to ran for an empty message")
        self.assertFalse(os.path.exists(saves), "an empty message was saved to the app")
        self.assertNotIn("fallback", res)

    def test_exit_zero_with_no_verdict_is_not_a_delivery(self):
        """PR #519 review, minor: `or not answer` made silence a delivery, and the
        morning-brief receipt copies `delivered`, which keeps its deadman quiet."""
        for out in ("", "not-json", "[]", "{}"):
            res = self.mod.deliver("the founder's morning brief", runner=lambda a, c, t, o=out: (0, o))
            self.assertFalse(res["delivered"], (out, res))
            self.assertIn("exit 0", res["reason"], (out, res))


class TestTheChildRunsOnChiefsInterpreter(unittest.TestCase):
    """ASK-5848. cap-ladder's launchd job runs under `bash -lc`, where path_helper puts
    /usr/bin first, so a bare `python3` child was macOS's 3.9 and chief's `import tomllib`
    died before any verdict printed. Every scheduled send logged "exit 1, no delivery
    verdict from chief" for days while an interactive run delivered."""

    def setUp(self):
        self.mod = _load()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = mock.patch.object(self.mod, "_under_test", return_value=False)
        p.start()
        self.addCleanup(p.stop)

    def _venv_python(self, body):
        d = os.path.join(self.tmp.name, ".venv", "bin")
        os.makedirs(d)
        path = os.path.join(d, "python3")
        with open(path, "w") as f:
            f.write("#!/bin/sh\n" + body + "\n")
        os.chmod(path, 0o755)
        return path

    def _env(self):
        env = mock.patch.dict(os.environ, {"KIPI_CHIEF_ROOT": self.tmp.name})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("KIPI_FOUNDER_NOTIFY_CMD", None)
        os.environ.pop("KIPI_CHIEF_PYTHON", None)

    def _argv0(self):
        seen = []
        self._env()
        self.mod.deliver("x", runner=lambda a, c, t: (seen.append(a), (1, ""))[1])
        return seen[0][0]

    def test_the_child_uses_chiefs_venv_when_it_has_one(self):
        venv = self._venv_python("exit 1")
        self.assertEqual(self._argv0(), venv)

    def test_a_stale_pinned_python_loses_to_chiefs_venv(self):
        venv = self._venv_python("exit 1")
        self._env()
        os.environ["KIPI_CHIEF_PYTHON"] = os.path.join(self.tmp.name, "gone", "python3")
        self.assertEqual(self.mod._chief_python(self.tmp.name), venv)

    def test_without_a_venv_the_child_is_this_interpreter_never_a_bare_python3(self):
        self.assertEqual(self._argv0(), sys.executable)

    def test_a_child_that_crashes_names_its_error_in_the_reason(self):
        self._venv_python("echo 'Traceback (most recent call last):' >&2; "
                          "echo \"ModuleNotFoundError: No module named 'tomllib'\" >&2; exit 1")
        self._env()
        res = self.mod.deliver("x", timeout=30)
        self.assertFalse(res["delivered"], res)
        self.assertIn("No module named 'tomllib'", res["reason"], res)


if __name__ == "__main__":
    unittest.main()
