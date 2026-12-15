"""ASK-7106: a LUAR worker dies with its spawner, and a test cannot start one.

Scar, 2026-12-15: a pre-commit pytest run left ~24 `luar_env_backend --worker`
processes (~270 MB each); after the pytest tree was killed, 10 survived as
orphans, swap reached 12 of 13 GB and free disk fell to 0.85 GB.

Nothing here loads torch or a model, and nothing touches a real uv or cache. The
worker entry runs under the plain interpreter; its heavy work is never reached
because the process is killed or refused before it.
"""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from unittest import mock

PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, PLUGIN_ROOT)
from voiceloop import luar_env_backend as eb  # noqa: E402
from voiceloop.luar_scorer import ScorerUnavailable  # noqa: E402

# A "spawner" that starts the real worker entry the way the production spawner
# does: lifeline fd passed, request written and stdin CLOSED (so stdin EOF is not
# what stops the worker, exactly as in production). A fake `torch` that sleeps
# parks the worker in its model-load phase, where the real one spends minutes.
SPAWNER = textwrap.dedent('''
    import os, subprocess, sys, time
    r, w = os.pipe()
    env = dict(os.environ, KIPI_LUAR_LIFELINE_FD=str(r),
               PYTHONPATH=sys.argv[1] + os.pathsep + sys.argv[2])
    env.pop("PYTEST_CURRENT_TEST", None)
    p = subprocess.Popen([sys.executable, "-m", "voiceloop.luar_env_backend",
                          "--worker", "--out", os.devnull],
                         stdin=subprocess.PIPE, env=env, pass_fds=(r,),
                         start_new_session=True, text=True)
    p.stdin.write('{"documents": ["x"]}')
    p.stdin.close()
    os.close(r)
    print(p.pid, flush=True)
    time.sleep(600)
''')


def _alive(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    # a zombie is dead for this purpose
    out = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)],
                         capture_output=True, text=True).stdout.strip()
    return bool(out) and not out.startswith("Z")


def _wait_gone(pid, secs):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        if not _alive(pid):
            return True
        time.sleep(0.1)
    return not _alive(pid)


class WorkerDiesWithParent(unittest.TestCase):
    def _spawn(self):
        fake = tempfile.mkdtemp(prefix="fake-torch-")
        self.addCleanup(shutil.rmtree, fake, True)
        with open(os.path.join(fake, "torch.py"), "w") as fh:
            fh.write("import time\ntime.sleep(600)\n")
        sp = subprocess.Popen([sys.executable, "-c", SPAWNER, PLUGIN_ROOT, fake],
                              stdout=subprocess.PIPE, text=True)
        self.addCleanup(self._reap, sp)
        worker = int(sp.stdout.readline())
        self.addCleanup(self._kill, worker)
        time.sleep(0.5)                      # let the worker reach its read loop
        self.assertTrue(_alive(worker), "worker did not start")
        return sp, worker

    @staticmethod
    def _kill(pid):
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass

    @staticmethod
    def _reap(sp):
        sp.kill()
        sp.wait()

    def test_worker_exits_when_parent_is_sigkilled(self):
        sp, worker = self._spawn()
        sp.kill()
        sp.wait()
        self.assertTrue(_wait_gone(worker, 5), "worker survived its parent")

    def test_worker_exits_when_parent_is_sigtermed(self):
        sp, worker = self._spawn()
        sp.terminate()
        sp.wait()
        self.assertTrue(_wait_gone(worker, 5), "worker survived SIGTERM of parent")

    def test_worker_without_a_lifeline_refuses_to_run(self):
        env = {k: v for k, v in os.environ.items()
               if k not in (eb.LIFELINE_ENV, "PYTEST_CURRENT_TEST")}
        env["PYTHONPATH"] = PLUGIN_ROOT
        r = subprocess.run([sys.executable, "-m", "voiceloop.luar_env_backend",
                            "--worker", "--out", os.devnull], env=env,
                           capture_output=True, text=True, timeout=30, input="")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("no usable", r.stderr)


class SpawnerClosesTheLifeline(unittest.TestCase):
    def test_lifeline_is_passed_and_closed_on_every_exit_path(self):
        seen = {}
        real_pipe = os.pipe

        def spy_pipe():
            seen["ends"] = real_pipe()
            return seen["ends"]

        def fake_run(cmd, **kw):
            fd = int(kw["env"][eb.LIFELINE_ENV])
            seen["fd"], seen["pass_fds"] = fd, kw["pass_fds"]
            raise subprocess.TimeoutExpired(cmd, 1)

        # _uv_available patched: CI has no uv, and the spawn is faked anyway.
        with mock.patch.object(eb, "ensure_declared_env"), \
                mock.patch.object(eb, "_uv_available", return_value=True), \
                mock.patch.object(eb.os, "pipe", spy_pipe), \
                mock.patch.object(eb.subprocess, "run", fake_run):
            with self.assertRaises(ScorerUnavailable):
                eb.encode_via_declared_env(["x"])
        self.assertEqual(seen["pass_fds"], (seen["fd"],))
        for fd in seen["ends"]:                          # BOTH ends closed; the write
            with self.assertRaises(OSError):             # end is the one that signals
                os.fstat(fd)


class RealWorkerRefusedInATest(unittest.TestCase):
    def test_a_real_spawn_without_opt_in_fails_the_test(self):
        # A fake `uv` first on PATH: if the guard is ever broken this test must
        # fail, not start a real 270 MB worker (mutation runs proved it would).
        with tempfile.TemporaryDirectory() as d:
            fake = os.path.join(d, "uv")
            with open(fake, "w") as fh:
                fh.write("#!/bin/sh\nexit 0\n")
            os.chmod(fake, 0o755)
            path = d + os.pathsep + os.environ.get("PATH", "")
            with mock.patch.dict(os.environ, {"PYTEST_CURRENT_TEST": "x",
                                              eb.OPT_IN_ENV: "", "PATH": path}), \
                    mock.patch.object(eb, "ensure_declared_env"):
                with self.assertRaises(eb.RealWorkerInTest):
                    eb.encode_via_declared_env(["x"])

    def test_the_refusal_is_not_swallowed_as_a_null_score(self):
        self.assertFalse(issubclass(eb.RealWorkerInTest, Exception))
        self.assertFalse(issubclass(eb.RealWorkerInTest, ScorerUnavailable))

    def test_opt_in_lets_the_guard_through(self):
        with mock.patch.dict(os.environ, {"PYTEST_CURRENT_TEST": "x", eb.OPT_IN_ENV: "1"}):
            eb._refuse_real_worker_in_a_test()

    def test_a_patched_run_is_not_a_real_spawn(self):
        with mock.patch.dict(os.environ, {"PYTEST_CURRENT_TEST": "x", eb.OPT_IN_ENV: ""}), \
                mock.patch.object(eb.subprocess, "run", lambda *a, **k: None):
            eb._refuse_real_worker_in_a_test()


if __name__ == "__main__":
    unittest.main()
