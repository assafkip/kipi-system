"""ASK-7206: one long-lived LUAR worker per machine, shared by concurrent callers.

The model is never loaded here. A fake `uv` and a fake worker module stand in for
the declared environment, so the test measures the WORKER LIFECYCLE: two callers
that arrive at the same time must reach one server process, not one each.
"""
from __future__ import annotations

import fcntl
import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time

import pytest

PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PLUGIN_ROOT not in sys.path:
    sys.path.insert(0, PLUGIN_ROOT)

from voiceloop import luar_env_backend as env_backend  # noqa: E402

FAKE_MODULE = "luar_shared_worker_fake"

FAKE_SOURCE = r'''
import json
import os
import socket
import sys
import time


def reply(request):
    docs = request.get("documents", [])
    return {"vectors": [[float(len(d)), 1.0] for d in docs],
            "worker_pid": os.getpid()}


def record_pid():
    path = os.environ.get("LUAR_TEST_WORKER_LOG")
    if path:
        with open(path, "a") as fh:
            fh.write("%d\n" % os.getpid())


if "--worker" in sys.argv:
    out = sys.argv[sys.argv.index("--out") + 1]
    request = json.load(sys.stdin)
    record_pid()
    with open(out, "w") as fh:
        json.dump(reply(request), fh)
    sys.exit(0)

if "--serve" in sys.argv:
    time.sleep(float(os.environ.get("LUAR_TEST_WORKER_START_DELAY", "0")))
    sock_path = sys.argv[sys.argv.index("--socket") + 1]
    pid_path = sys.argv[sys.argv.index("--pid-file") + 1]
    with open(pid_path, "w") as fh:
        fh.write(str(os.getpid()))
    try:
        os.unlink(sock_path)
    except FileNotFoundError:
        pass
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(sock_path)
    server.listen(16)
    server.settimeout(30)
    while True:
        try:
            conn, _ = server.accept()
        except socket.timeout:
            break
        data = b""
        while True:
            chunk = conn.recv(65536)
            if not chunk:
                break
            data += chunk
        if data:
            record_pid()
            conn.sendall(json.dumps(reply(json.loads(data))).encode())
        conn.close()
'''

DRIVER = r'''
import json
import os
import sys
import time
from voiceloop import luar_env_backend as b
gate = os.environ.get("LUAR_TEST_GATE")
if gate:
    deadline = time.monotonic() + 10
    while not os.path.exists(gate) and time.monotonic() < deadline:
        time.sleep(0.01)
b.WORKER_MODULE = "luar_shared_worker_fake"
b._declared_python = lambda: sys.executable
b.ensure_declared_env = lambda: None
print(json.dumps(b.encode_via_declared_env(["hello"])))
'''


@pytest.fixture
def shared_worker_env(tmp_path, monkeypatch):
    # AF_UNIX paths are capped near 104 bytes on macOS, and pytest's tmp_path is
    # already most of that. The socket needs its own short dir.
    worker_dir = tempfile.mkdtemp(prefix="lw-", dir="/tmp")
    log = tmp_path / "worker-pids.log"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    fake_module = tmp_path / (FAKE_MODULE + ".py")
    fake_module.write_text(FAKE_SOURCE)
    fake_uv = fake_bin / "uv"
    fake_uv.write_text(
        "#!%s\n" % sys.executable +
        "import os, sys\n"
        "args = sys.argv[1:]\n"
        "if 'python3' not in args:\n"
        "    sys.exit(0)\n"
        "rest = args[args.index('python3') + 1:]\n"
        "os.execv(sys.executable, [sys.executable] + rest)\n"
    )
    fake_uv.chmod(fake_uv.stat().st_mode | stat.S_IXUSR)

    monkeypatch.setenv("KIPI_LUAR_WORKER_DIR", str(worker_dir))
    monkeypatch.setenv("LUAR_TEST_WORKER_LOG", str(log))
    monkeypatch.setenv("LUAR_TEST_WORKER_START_DELAY", "0.2")
    monkeypatch.setenv("PATH", str(fake_bin) + os.pathsep + os.environ.get("PATH", ""))
    monkeypatch.setenv(
        "PYTHONPATH",
        os.pathsep.join((str(tmp_path), PLUGIN_ROOT,
                         os.environ.get("PYTHONPATH", ""))),
    )
    monkeypatch.setattr(env_backend, "WORKER_MODULE", FAKE_MODULE)
    monkeypatch.setattr(env_backend, "_declared_python", lambda: sys.executable,
                        raising=False)
    monkeypatch.setattr(env_backend, "ensure_declared_env", lambda: None)
    yield worker_dir, log

    for name in os.listdir(worker_dir):
        if not name.endswith(".pid"):
            continue
        try:
            with open(os.path.join(worker_dir, name)) as fh:
                os.kill(int(fh.read().strip()), signal.SIGTERM)
        except (OSError, ValueError):
            pass
    shutil.rmtree(worker_dir, ignore_errors=True)


def test_two_concurrent_callers_share_one_worker_pid(shared_worker_env, tmp_path,
                                                     monkeypatch):
    _worker_dir, log = shared_worker_env
    gate = tmp_path / "go"
    monkeypatch.setenv("LUAR_TEST_GATE", str(gate))
    env = os.environ.copy()
    procs = [subprocess.Popen(
        [sys.executable, "-c", DRIVER], cwd=PLUGIN_ROOT, env=env,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        for _ in range(2)]
    gate.write_text("go")

    results = []
    for proc in procs:
        out, err = proc.communicate(timeout=30)
        assert proc.returncode == 0, err
        results.append(json.loads(out.strip().splitlines()[-1]))

    assert results == [[[5.0, 1.0]], [[5.0, 1.0]]]
    pids = [line.strip() for line in log.read_text().splitlines() if line.strip()]
    assert len(pids) == 2, pids
    assert len(set(pids)) == 1, "each caller started its own worker: %s" % pids


def test_worker_start_takes_the_machine_lock(tmp_path, monkeypatch):
    """Two starters must serialize on the machine lock, not race."""
    monkeypatch.setenv("KIPI_LUAR_WORKER_DIR", str(tmp_path))
    checks = iter([False, True])
    monkeypatch.setattr(env_backend, "_can_connect", lambda _path: next(checks))
    locks = []
    monkeypatch.setattr(env_backend.fcntl, "flock",
                        lambda _fh, flags: locks.append(flags))
    env_backend._ensure_shared_worker()
    assert any(flags & fcntl.LOCK_EX for flags in locks)


def test_worker_key_changes_when_the_worker_source_changes(tmp_path, monkeypatch):
    """A lane on new worker code must not be served by yesterday's process."""
    before = env_backend._worker_key()
    variant = tmp_path / "luar_env_backend_variant.py"
    variant.write_text("# a different worker\n")
    monkeypatch.setattr(env_backend, "__file__", str(variant))
    assert env_backend._worker_key() != before


def test_worker_key_changes_when_the_scorer_source_changes(tmp_path, monkeypatch):
    """The worker also runs luar_scorer, so its version belongs in the key."""
    before = env_backend._worker_key()
    (tmp_path / "luar_scorer.py").write_text("# a different scorer\n")
    monkeypatch.setattr(env_backend, "HERE", str(tmp_path))
    assert env_backend._worker_key() != before


def test_worker_command_uses_the_declared_interpreter_not_uv(monkeypatch):
    """`uv run` leaves a second process whose cmdline names the worker."""
    monkeypatch.setattr(env_backend, "_declared_python",
                        lambda: "/declared/env/bin/python")
    cmd = env_backend._worker_command("/tmp/w.sock", "/tmp/w.pid")
    assert cmd[0] == "/declared/env/bin/python"
    assert "uv" not in cmd


def test_stale_worker_files_are_cleared(tmp_path, monkeypatch):
    sock = tmp_path / "w.sock"
    pid = tmp_path / "w.pid"
    sock.write_text("stale")
    pid.write_text("4242")
    stopped = []
    monkeypatch.setattr(env_backend, "_worker_command_line_matches",
                        lambda got_pid, got_sock: True)
    monkeypatch.setattr(env_backend, "_stop_worker_process",
                        lambda got_pid: stopped.append(got_pid))
    env_backend._clear_stale_worker(str(sock), str(pid))
    assert stopped == [4242]
    assert not sock.exists()
    assert not pid.exists()


def test_proxy_command_does_not_name_the_worker_module():
    """`pgrep -f luar_env_backend` must see the worker, not its callers."""
    assert "luar_env_backend" not in env_backend._PROXY_CODE