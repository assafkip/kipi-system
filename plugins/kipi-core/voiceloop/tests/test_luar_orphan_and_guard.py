"""ASK-7106 + ASK-7206: no LUAR worker outlives its use, and a test cannot start one.

Scar, 2026-12-15: a pre-commit pytest run left ~24 per-caller LUAR workers (~270 MB
each); after the pytest tree was killed, 10 survived as orphans, swap reached 12 of
13 GB and free disk fell to 0.85 GB. The first fix tied each worker to its spawner.
One shared worker per machine replaced those workers and outlives its first caller on
purpose, so what is held here now is that something else always ends it.

The worker under test is the REAL `_serve_main` with a stand-in scorer: nothing loads
torch or a model, and nothing touches a real uv, a real cache or the live worker.
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, PLUGIN_ROOT)
from voiceloop import luar_env_backend as eb  # noqa: E402
from voiceloop.luar_scorer import ScorerUnavailable  # noqa: E402

STAND_IN = "luar_stand_in_worker"
STAND_IN_SOURCE = '''
import os, sys, time
from voiceloop import luar_env_backend as eb, luar_scorer


class Scorer:
    def encode(self, documents):
        if documents == ["hang"]:
            open(os.path.join(os.environ["KIPI_LUAR_WORKER_DIR"], "hanging"), "w").close()
            time.sleep(600)
        return [[float(len(d))] for d in documents]


luar_scorer.TransformersBackend = Scorer
sys.exit(eb._serve_main(sys.argv[1:]))
'''

# A caller that answers and then stays, so the test decides how it ends.
CALLER = '''
import json, sys, time
from voiceloop import luar_env_backend as b
b.WORKER_MODULE = "luar_stand_in_worker"
b._declared_python = lambda: sys.executable
b._uv_available = lambda: True
b.ensure_declared_env = lambda: None
print(json.dumps(b.encode_via_declared_env([sys.argv[1]])), flush=True)
time.sleep(600)
'''


def _alive(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    # a zombie is dead for this purpose
    out = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)],
                         capture_output=True, text=True).stdout.strip()
    return bool(out) and not out.startswith("Z")


def _wait(check, secs):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        got = check()
        if got:
            return got
        time.sleep(0.1)
    return check()


class SharedWorkerEndsWhenUnused(unittest.TestCase):
    def setUp(self):
        # Short on purpose: macOS caps an AF_UNIX path near 104 bytes.
        self.dir = tempfile.mkdtemp(prefix="lw-", dir="/tmp")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.addCleanup(self._kill_worker)
        with open(os.path.join(self.dir, STAND_IN + ".py"), "w") as fh:
            fh.write(STAND_IN_SOURCE)

    def _worker_pid(self):
        for name in os.listdir(self.dir):
            if name.endswith(".pid"):
                with open(os.path.join(self.dir, name)) as fh:
                    text = fh.read().strip()
                return int(text) if text else None
        return None

    def _kill_worker(self):
        pid = self._worker_pid()
        if pid and _alive(pid):
            os.kill(pid, signal.SIGKILL)

    def _call(self, text, **limits):
        env = dict(os.environ, KIPI_LUAR_WORKER_DIR=self.dir,
                   PYTHONPATH=self.dir + os.pathsep + PLUGIN_ROOT, **limits)
        caller = subprocess.Popen([sys.executable, "-c", CALLER, text], env=env,
                                  stdout=subprocess.PIPE, text=True,
                                  start_new_session=True)
        self.addCleanup(self._end, caller)
        return caller

    @staticmethod
    def _end(caller):
        """The abrupt end of the scar: SIGKILL to the caller's whole tree."""
        if caller.poll() is None:
            os.killpg(caller.pid, signal.SIGKILL)
        caller.wait()
        caller.stdout.close()

    def test_worker_outlives_its_first_caller_then_ends_at_the_idle_limit(self):
        limits = {"KIPI_LUAR_WORKER_IDLE_SECONDS": "10"}
        first = self._call("one", **limits)
        self.assertEqual(json.loads(first.stdout.readline()), [[3.0]])
        pid = self._worker_pid()
        self._end(first)

        second = self._call("three", **limits)
        self.assertEqual(json.loads(second.stdout.readline()), [[5.0]])
        self.assertEqual(self._worker_pid(), pid, "the second caller got a new worker")
        self.assertTrue(_alive(pid))
        self._end(second)

        self.assertTrue(_wait(lambda: not _alive(pid), 40),
                        "worker lived past its idle limit with nobody calling")
        self.assertIsNone(self._worker_pid(), "an idle exit left its pid file")

    def test_a_request_that_never_returns_ends_the_worker(self):
        # The idle limit is left at 1800s: accept() is not what ends this one.
        limits = {"KIPI_LUAR_WORKER_REQUEST_LIMIT": "3"}
        stuck = self._call("hang", **limits)
        # The pid file comes before the request, so wait for the request itself.
        self.assertTrue(_wait(lambda: os.path.exists(os.path.join(self.dir, "hanging")), 30),
                        "the worker never took the request")
        pid = self._worker_pid()
        self._end(stuck)
        self.assertTrue(_wait(lambda: not _alive(pid), 30),
                        "a stuck request kept the worker with no caller left")

        after = self._call("four", **limits)
        self.assertEqual(json.loads(after.stdout.readline()), [[4.0]])
        self.assertNotEqual(self._worker_pid(), pid)

    def test_there_is_no_entry_that_starts_a_worker_for_one_caller(self):
        out = os.path.join(self.dir, "vectors.json")
        env = {k: v for k, v in os.environ.items() if k != "PYTEST_CURRENT_TEST"}
        env["PYTHONPATH"] = PLUGIN_ROOT
        r = subprocess.run([sys.executable, "-m", "voiceloop.luar_env_backend",
                            "--worker", "--out", out], env=env,
                           capture_output=True, text=True, timeout=30, input="")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertFalse(os.path.exists(out), "the per-caller worker ran")


class RealWorkerRefusedInATest(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp(prefix="lw-", dir="/tmp")
        self.addCleanup(shutil.rmtree, d, True)
        env = mock.patch.dict(os.environ, {"PYTEST_CURRENT_TEST": "x", eb.OPT_IN_ENV: "",
                                           "KIPI_LUAR_WORKER_DIR": d})
        env.start()
        self.addCleanup(env.stop)

    def test_a_test_may_not_score_through_a_worker_that_is_already_up(self):
        # The payload stands in for a live worker's answer: with no refusal this
        # returns vectors, green on a machine with a worker and red without one.
        with mock.patch.object(eb, "ensure_declared_env"), \
                mock.patch.object(eb, "_uv_available", return_value=True), \
                mock.patch.object(eb, "_shared_worker_payload",
                                  return_value={"vectors": [[1.0]]}):
            with self.assertRaises(eb.RealWorkerInTest):
                eb.encode_via_declared_env(["x"])

    def test_a_patched_client_cannot_start_a_real_worker_behind_it(self):
        # A suite that fakes `subprocess.run` passes the first door; its failed
        # client then asks for a start. _declared_python is `false`, so a broken
        # guard costs an exit 1 here and not a 270 MB process.
        failed = subprocess.CompletedProcess([], 1, "", "no worker")
        with mock.patch.object(eb, "ensure_declared_env"), \
                mock.patch.object(eb, "_uv_available", return_value=True), \
                mock.patch.object(eb, "_declared_python",
                                  return_value=shutil.which("false")), \
                mock.patch.object(eb.subprocess, "run", lambda *a, **k: failed):
            with self.assertRaises(eb.RealWorkerInTest):
                eb.encode_via_declared_env(["x"])

    def test_the_refusal_is_not_swallowed_as_a_null_score(self):
        self.assertFalse(issubclass(eb.RealWorkerInTest, Exception))
        self.assertFalse(issubclass(eb.RealWorkerInTest, ScorerUnavailable))

    def test_opt_in_lets_the_guard_through(self):
        with mock.patch.dict(os.environ, {eb.OPT_IN_ENV: "1"}):
            eb._refuse_real_worker_in_a_test()

    def test_a_patched_run_is_not_a_real_spawn(self):
        with mock.patch.object(eb.subprocess, "run", lambda *a, **k: None):
            eb._refuse_real_worker_in_a_test()

    def test_a_stand_in_module_is_not_a_real_worker(self):
        with mock.patch.object(eb, "WORKER_MODULE", STAND_IN):
            eb._refuse_real_worker_in_a_test()
            eb._refuse_real_worker_in_a_test("Popen")


if __name__ == "__main__":
    unittest.main()
