#!/usr/bin/env python3
"""Run the LUAR embedding in the DECLARED environment, from an interpreter that
does not have it (sp-d912cc82).

## The problem this solves

`gate_post.py` runs under the repo interpreter (homebrew python 3.14). torch
publishes no wheels for 3.14, so `TransformersBackend._load()` raises, the gate's
failure contract turns that into `authorship: null`, and the metric reads as
permanently broken. Before this module the only way to get a number was to
hand-type

    uv run --python 3.12 --with torch --with transformers --with numpy --with einops ...

which is a dependency declaration that exists only in somebody's shell history.
That is the same class as a lazy import that works on one machine: the thing that
makes it run is not in the repo.

## The shape

One long-lived worker, one socket, one declared requirements file:

    parent (repo interpreter, no torch)
      -> short-lived client (repo interpreter, no torch)
           -> Unix socket under ~/.local/state/kipi
                -> long-lived worker (declared env, has torch)
                     imports luar_scorer.TransformersBackend

The worker starts on first use and serves every caller on the machine, so
concurrent pytest runs pay one model load instead of one per run.

THE CHILD RUNS THE SAME `TransformersBackend` THIS REPO ALREADY HAD. That is the
load-bearing part, not an implementation detail. The scorer contract pins
`max_length`/`truncation` to exactly one site and `backend.encode` to exactly one
caller; a worker that re-implemented tokenization would satisfy both detectors
(they read luar_scorer.py) while silently computing a different number in the one
path a human actually runs. Crossing a process boundary must not fork the
contract, so the worker imports it instead of restating it.

## Why this file holds BOTH sides of the protocol

The spawner, the client protocol and the worker are one file on purpose. They
agree on a wire format, and a wire format split across two files drifts the first
time one side gains a key. There is no import cycle risk: the worker half only
runs under `--serve`. There is no entry that starts a worker for one caller.

## What is deliberately NOT here

No batching and no model changes. Requests are served one at a time so the model
is never called concurrently, and the caller's JSON is unchanged. The worker
outlives its first caller on purpose, so two limits end it: it idles out after
`WORKER_IDLE_SECONDS`, and one request that never returns ends it after
`REQUEST_LIMIT_SECONDS`. Its socket and pid files live under
`~/.local/state/kipi`, or `KIPI_LUAR_WORKER_DIR` for a test.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REQUIREMENTS = os.path.join(HERE, "requirements-authorship.txt")

#: What the child is told to run. Derived from THIS module's own dotted name, so a
#: move takes it along. Scar (2026-09-06): the name was typed, the module moved, and
#: every authorship score went null at exit 0. Run with `-m`, never as a file path:
#: a path puts the package dir on sys.path[0] and its modules shadow real packages.
WORKER_MODULE = __name__ if "." in __name__ else f"voiceloop.{__name__}"
_REAL_WORKER_MODULE = WORKER_MODULE

# THE INTERPRETER PIN. It cannot live in requirements-authorship.txt (a
# requirements file has no way to say it), and it is not cosmetic: the repo
# interpreter is 3.14 and torch has no 3.14 wheels, so an unpinned `uv run` would
# inherit 3.14 and fail to resolve. Held equal to the comment in the requirements
# file by test_luar_env_backend.py, because two files stating one fact is how the
# fact goes stale on one of them.
PYTHON_PIN = "3.12"

# A cold run downloads ~2GB of wheels; a warm one is a cache hit plus the model
# load. Generous on purpose -- the failure this cap exists for is a hang, not
# slowness, and a cap that fires on an ordinary cold start would make the metric
# look broken on exactly the machine that needed it most.
TIMEOUT_SECONDS = 900

#: Bound on BUILDING the env once (resolve + wheels), and on waiting for the one
#: process that is building it. Measured 2026-10-30: a cold build was 66s, exit 0.
#: 300s is 4x that; past it the build is hung, not slow.
BUILD_TIMEOUT_SECONDS = int(os.environ.get("KIPI_LUAR_ENV_BUILD_TIMEOUT", "300"))

#: Set by verify.sh to a per-run directory. Its presence means "share the build
#: verdict (ok or failed) across every pytest worker of this run".
STATE_DIR_ENV = "KIPI_LUAR_ENV_STATE_DIR"

#: Every failure of the env step carries this name, so a red test names its cause
#: instead of reading as a model or scorer defect.
ENV_ERROR_NAME = "LUAR_ENV_UNAVAILABLE"

_IN_PROCESS_OK = set()

#: Env keys this process took on the reuse path, past the build floor. Their
#: worker runs with HF_HUB_OFFLINE=1 so a model fetch cannot happen under the
#: floor that reuse skipped (PR #872 review, minor 2).
_REUSED = set()

#: LUAR gets its OWN caches on the internal disk (ASK-3515, measured 2026-10-30).
#: The fleet-wide UV_CACHE_DIR / HF_HOME point at /Volumes/Storage, where a file
#: open costs about 160 ms against 0.75 ms on the internal disk (20 opens: 3.28s
#: vs 0.015s). Importing torch + transformers touches thousands of small files, so
#: one worker took 80s to 300s+ and 10 to 25 concurrent workers thrashed the volume
#: until nothing finished. Scoped to this child only: the fleet env is untouched.
MIN_FREE_BYTES = int(float(os.environ.get("KIPI_LUAR_MIN_FREE_GB", "5")) * 1024 ** 3)
MODEL_DIR = "models--rrivera1849--LUAR-MUD"

#: Bound on the offline reuse probe. Measured 2026-11-23 on the built env:
#: `uv run --offline ... -c pass` took 0.11s. 60s is far past slow; it is hung.
OFFLINE_CHECK_TIMEOUT_SECONDS = float(os.environ.get("KIPI_LUAR_OFFLINE_CHECK_TIMEOUT", "60"))

#: Hard floor for REUSE. Reuse downloads nothing (--offline) and needs a completed
#: env already on disk, but uv may still write metadata or clones; under 1 GB the
#: machine is too close to the 2026-10-30 disk-full event to run anything here.
REUSE_MIN_FREE_BYTES = int(float(os.environ.get("KIPI_LUAR_REUSE_MIN_FREE_GB", "1")) * 1024 ** 3)

#: The long-lived worker's home. Machine-wide on purpose: every lane, worktree
#: and test run on this machine shares it. `KIPI_LUAR_WORKER_DIR` exists so a
#: test can point the whole lifecycle at a temp dir.
WORKER_STATE_DIR_ENV = "KIPI_LUAR_WORKER_DIR"

#: A worker that has served nothing for this long exits, so a lane that stopped
#: using the model does not leave a 319MB process behind forever.
WORKER_IDLE_SECONDS = float(os.environ.get("KIPI_LUAR_WORKER_IDLE_SECONDS", "1800"))

#: Bound on ONE request inside the worker, the model load of the first one included.
#: The accept timeout above cannot see a request that never returns, so without this
#: a hung load kept the process for ever once its caller was gone (ASK-7106 is the
#: scar: orphans filled the swap). Past TIMEOUT_SECONDS the caller has given up; the
#: margin lets the socket's own timeout answer first.
REQUEST_LIMIT_SECONDS = float(
    os.environ.get("KIPI_LUAR_WORKER_REQUEST_LIMIT", str(TIMEOUT_SECONDS + 30)))

#: Bound on spawning the worker and waiting for its socket. The model load is NOT
#: in this window: the weights load inside the first request.
WORKER_START_TIMEOUT_SECONDS = float(
    os.environ.get("KIPI_LUAR_WORKER_START_TIMEOUT", "300"))

#: The per-call client. It is deliberately a `python -c` program with no
#: reference to this module's name: `pgrep -f luar_env_backend` must count the
#: one model worker, not every short-lived caller. It also needs no torch, so it
#: runs under the repo interpreter instead of paying a `uv run` per call.
_PROXY_CODE = r"""
import json, socket, sys
out = sys.argv[sys.argv.index("--out") + 1]
sock_path = sys.argv[sys.argv.index("--socket") + 1]
timeout = float(sys.argv[sys.argv.index("--timeout") + 1])
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
s.settimeout(timeout)
s.connect(sock_path)
s.sendall(sys.stdin.buffer.read())
s.shutdown(socket.SHUT_WR)
chunks = []
while True:
    chunk = s.recv(65536)
    if not chunk:
        break
    chunks.append(chunk)
s.close()
data = b"".join(chunks)
json.loads(data)
with open(out, "wb") as fh:
    fh.write(data)
"""


def _cache_root():
    return os.environ.get("KIPI_LUAR_CACHE_DIR") or os.path.join(
        os.path.expanduser("~"), ".cache", "kipi-luar")


def _local_cache_env():
    root = _cache_root()
    return {"UV_CACHE_DIR": os.path.join(root, "uv"),
            "HF_HOME": os.path.join(root, "hf")}


def _seed_hf_model(dest_hf):
    """Copy the LUAR-MUD snapshot from the fleet HF cache once; never re-download.

    A missing source is not an error here: the worker then downloads as it did
    before, and the build/worker bounds still apply.
    """
    dst = os.path.join(dest_hf, "hub", MODEL_DIR)
    if os.path.isdir(dst):
        return
    src_home = os.environ.get("KIPI_LUAR_SEED_HF") or os.environ.get("HF_HOME") or \
        os.path.join(os.path.expanduser("~"), ".cache", "huggingface")
    src = os.path.join(src_home, "hub", MODEL_DIR)
    if not os.path.isdir(src) or os.path.realpath(src_home) == os.path.realpath(dest_hf):
        return
    os.makedirs(os.path.join(dest_hf, "hub"), exist_ok=True)
    tmp = dst + f".part{os.getpid()}"
    shutil.copytree(src, tmp, symlinks=True)
    os.replace(tmp, dst)


def _env_key():
    h = hashlib.sha256()
    h.update(PYTHON_PIN.encode())
    try:
        with open(REQUIREMENTS, "rb") as fh:
            h.update(fh.read())
    except OSError:
        pass
    return h.hexdigest()[:16]


#: A test that really needs a worker sets this; nothing else may start one.
OPT_IN_ENV = "KIPI_LUAR_ALLOW_REAL_WORKER"

_REAL_STARTERS = {"run": subprocess.run, "Popen": subprocess.Popen}


class RealWorkerInTest(BaseException):
    """Deliberately NOT an Exception: consulting's `voicefp_gate` wraps this call
    in several `except Exception` blocks that turn any failure into a null score,
    which would let the test pass while hiding that it tried to run a worker.
    Only ever raised when PYTEST_CURRENT_TEST is set, never in production."""


def _refuse_real_worker_in_a_test(starter="run"):
    """Scar (ASK-7106, 2026-12-15): a pre-commit pytest run with parallel workers
    left ~24 real LUAR workers (~270 MB each) alive; swap hit 12 of 13 GB and free
    disk fell to 0.85 GB. Tests that score must use a fake backend.

    Asked twice, because the shared worker has two doors. "run" is the client: a
    test must not score through the machine's live worker either, or it passes only
    where one is up. "Popen" is the start: a suite that patches `subprocess.run`
    passes the first door and its failed client would then start a real worker.
    A patched starter or a stand-in WORKER_MODULE is not a real worker.
    """
    if (os.environ.get("PYTEST_CURRENT_TEST") and not os.environ.get(OPT_IN_ENV)
            and WORKER_MODULE == _REAL_WORKER_MODULE
            and getattr(subprocess, starter) is _REAL_STARTERS[starter]):
        raise RealWorkerInTest(
            "a test tried to use a real LUAR worker; use the fake backend, or "
            f"set {OPT_IN_ENV}=1 in a test that must run one")


def _run_bounded(cmd, cwd, env, timeout):
    """Run `cmd`; on timeout kill its whole process group and return (None, "").

    Scar (ASK-3515, 2026-10-30): `subprocess.run(timeout=)` kills only the direct
    child. `uv run` spawns python under it, so a timed-out run left descendants
    holding the uv cache lock at 0% CPU. A new session lets killpg take the lot.
    """
    proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=subprocess.DEVNULL,
                            stderr=subprocess.PIPE, text=True,
                            start_new_session=True)
    try:
        _, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
        proc.communicate()
        return None, ""
    return proc.returncode, err or ""


def ensure_declared_env():
    """Build (or verify) the uv env ONCE, bounded, and fail fast when it cannot be.

    ASK-3515 scar, 2026-10-30: after a disk-full event every xdist worker ran its
    own `uv run --with-requirements ...`; 30 workers sat at 0% CPU, wrote 81 empty
    luar-vectors files, and two commits hung 54 and 77 minutes. One builder under
    a lock, a bounded build, and a shared verdict make the other workers either
    reuse the env or fail at once with a NAMED error. Never a silent skip.
    """
    from .luar_scorer import ScorerUnavailable
    key = _env_key()
    if key in _IN_PROCESS_OK:
        return
    state_dir = os.environ.get(STATE_DIR_ENV)
    lock_dir = state_dir or os.path.join(
        os.environ.get("TMPDIR") or "/tmp", f"kipi-luar-env-{os.getuid()}")
    os.makedirs(lock_dir, exist_ok=True)
    marker = os.path.join(lock_dir, f"verdict-{key}.json") if state_dir else None

    def verdict():
        if not marker:
            return None
        try:
            with open(marker) as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return None

    def fail(detail):
        raise ScorerUnavailable(f"{ENV_ERROR_NAME}: {detail}")

    deadline = time.monotonic() + BUILD_TIMEOUT_SECONDS
    lock_fh = open(os.path.join(lock_dir, f"build-{key}.lock"), "w")
    try:
        while True:
            try:
                fcntl.flock(lock_fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                v = verdict()
                if v and v.get("status") == "failed":
                    fail(v.get("detail", "an earlier build in this run failed"))
                if time.monotonic() >= deadline:
                    fail(f"waited {BUILD_TIMEOUT_SECONDS}s for another process "
                         "to build the env")
                time.sleep(0.2)
        v = verdict()
        if v and v.get("status") == "ok":
            _IN_PROCESS_OK.add(key)
            return
        if v and v.get("status") == "failed":
            fail(v.get("detail", "an earlier build in this run failed"))
        cache = _local_cache_env()
        cwd = os.path.dirname(HERE)
        reusable, why_not = _built_env_reusable(cache, cwd)
        if reusable:
            _record(marker, {"status": "ok"})
            _IN_PROCESS_OK.add(key)
            _REUSED.add(key)
            return
        os.makedirs(cache["UV_CACHE_DIR"], exist_ok=True)
        free = shutil.disk_usage(cache["UV_CACHE_DIR"]).free
        if free < MIN_FREE_BYTES:
            # Never build or seed into a nearly full disk: it hit 313 MiB free on
            # 2026-10-30 and the half-written torch install is what followed.
            fail(f"internal disk has {free // 2**20} MiB free, need "
                 f"{MIN_FREE_BYTES // 2**20} MiB before building the LUAR env"
                 + (f"; {why_not}" if why_not else ""))
        try:
            _seed_hf_model(cache["HF_HOME"])
        except OSError as exc:
            fail(f"could not seed the LUAR model into {cache['HF_HOME']}: {exc}")
        cmd = ["uv", "run", "--python", PYTHON_PIN,
               "--with-requirements", REQUIREMENTS, "python3", "-c", "pass"]
        try:
            rc, err = _run_bounded(cmd, cwd, _child_env(cwd), BUILD_TIMEOUT_SECONDS)
        except OSError as exc:
            rc, err = -1, str(exc)
        if rc == 0:
            result = {"status": "ok"}
        elif rc is None:
            result = {"status": "failed",
                      "detail": f"env build timed out after {BUILD_TIMEOUT_SECONDS}s"}
        else:
            tail = " | ".join(err.strip().splitlines()[-3:]) or "no stderr"
            result = {"status": "failed",
                      "detail": f"env build failed (exit {rc}): {tail}"}
        _record(marker, result)
        if result["status"] != "ok":
            fail(result["detail"])
        _IN_PROCESS_OK.add(key)
    finally:
        lock_fh.close()


def _record(marker, result):
    if not marker:
        return
    tmp = marker + f".{os.getpid()}"
    with open(tmp, "w") as fh:
        json.dump(result, fh)
    os.replace(tmp, marker)


def _model_snapshot_complete(hf_home):
    """A snapshot with config and weights that resolve, and no half-downloaded blob.

    PR #872 review (P2): a bare model dir is what an interrupted download leaves,
    and the worker's from_pretrained would then resume the download under the floor.
    """
    root = os.path.join(hf_home, "hub", MODEL_DIR)
    blobs = os.path.join(root, "blobs")
    if os.path.isdir(blobs) and any(n.endswith(".incomplete") for n in os.listdir(blobs)):
        return False
    snaps = os.path.join(root, "snapshots")
    if not os.path.isdir(snaps):
        return False
    for snap in os.listdir(snaps):
        d = os.path.join(snaps, snap)
        has_cfg = (os.path.isfile(os.path.join(d, "config.json"))
                   and os.path.isfile(os.path.join(d, "tokenizer_config.json")))
        has_w = any(os.path.isfile(os.path.join(d, n))
                    for n in ("model.safetensors", "pytorch_model.bin"))
        if has_cfg and has_w:
            return True
    return False


def _pins():
    """(name, version) for every `name==version` line of the requirements file."""
    out = []
    try:
        with open(REQUIREMENTS) as fh:
            for line in fh:
                line = line.split("#", 1)[0].strip()
                if "==" in line:
                    name, ver = (p.strip() for p in line.split("==", 1))
                    out.append((name.lower().replace("-", "_"), ver))
    except OSError:
        pass
    return out


def _env_with_pins(uv_dir):
    """The env directory holding EVERY pin of the requirements, or None."""
    pins = _pins()
    envs = os.path.join(uv_dir, "environments-v2")
    if not pins or not os.path.isdir(envs):
        return None
    # Measured 2026-11-23 (uv on this Mac): environments-v2/<key>/<key2> is a
    # symlink into archive-v0/<id>, which is the venv. Both depths are read.
    candidates = []
    for name in os.listdir(envs):
        top = os.path.join(envs, name)
        candidates.append(top)
        if os.path.isdir(top):
            candidates.extend(os.path.join(top, c) for c in os.listdir(top))
    for env in candidates:
        sp = os.path.join(env, "lib", f"python{PYTHON_PIN}", "site-packages")
        if all(os.path.isfile(os.path.join(sp, f"{n}-{v}.dist-info", "RECORD"))
               for n, v in pins):
            return env
    return None


def _env_python(uv_dir):
    """The `bin/python` of a uv env holding EVERY pin, or None.

    The shared worker is spawned with this interpreter directly. Going through
    `uv run` leaves a uv parent whose own command line also names the worker, so
    `pgrep -f luar_env_backend` would count two processes for one worker.
    """
    env = _env_with_pins(uv_dir)
    if not env:
        return None
    for exe in ("python3", "python"):
        path = os.path.join(env, "bin", exe)
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return None


def _env_installed(uv_dir):
    """A uv `--with` env holding EVERY pin of requirements-authorship.txt, fully.

    PR #872 review (P1): `--offline` only disables the network; with wheels cached
    but the env evicted, uv would re-install gigabytes before the floor ran.
    Consulting PR #637 review (major): "any env with a torch/ dir" matched a stale
    sibling env or a half-written one, so the probe could still install under the
    skipped floor. Now one python{PYTHON_PIN} site-packages must hold
    <name>-<version>.dist-info with a RECORD for each pin, read without running uv.
    """
    return _env_with_pins(uv_dir) is not None


def _built_env_reusable(cache, cwd):
    """True when the env and model are already on disk and resolve offline.

    ASK-5577 scar, 2026-11-23: the free-disk floor ran in every new process, so
    at 4086 MiB free every CRM "Draft comment" failed with LUAR_ENV_UNAVAILABLE
    while a built 4.4 GB env sat in ~/.cache/kipi-luar. The floor exists to stop
    a BUILD or SEED into a full disk; reusing what is built writes nothing big.
    The env and the model are proven on disk first, without running uv; only
    then does a bounded `--offline` probe confirm uv resolves to them, so a
    probe that would need a download fails and the floor applies as before.

    Returns (reusable, why_not). why_not is "" when nothing was there to reuse,
    so a refusal names a failed probe instead of reading as plain low disk
    (PR #872 review, minor 1).
    """
    uv_dir = cache["UV_CACHE_DIR"]
    if not _model_snapshot_complete(cache["HF_HOME"]) or not _env_installed(uv_dir):
        return False, ""
    free = shutil.disk_usage(uv_dir).free
    if free < REUSE_MIN_FREE_BYTES:
        return False, (f"reuse refused too: {free // 2**20} MiB free, reuse needs "
                       f"{REUSE_MIN_FREE_BYTES // 2**20} MiB")
    cmd = ["uv", "run", "--offline", "--python", PYTHON_PIN,
           "--with-requirements", REQUIREMENTS, "python3", "-c", "pass"]
    try:
        rc, err = _run_bounded(cmd, cwd, _child_env(cwd), OFFLINE_CHECK_TIMEOUT_SECONDS)
    except OSError as exc:
        return False, f"offline reuse check could not run: {exc}"
    if rc == 0:
        return True, ""
    if rc is None:
        return False, f"offline reuse check timed out after {OFFLINE_CHECK_TIMEOUT_SECONDS}s"
    tail = " | ".join(err.strip().splitlines()[-2:]) or "no stderr"
    return False, f"offline reuse check failed (exit {rc}): {tail}"


def _worker_env(cwd):
    env = _child_env(cwd)
    if _env_key() in _REUSED:
        env["HF_HUB_OFFLINE"] = "1"
    return env


def _uv_available():
    from shutil import which
    return which("uv") is not None


def _child_env(package_parent):
    """The child's environment: PYTHONPATH so it can find the package, and no
    pytest marker.

    PYTHONPATH is REQUIRED, not belt-and-braces. `uv run python3 <abs path>` puts
    the SCRIPT's own directory on sys.path[0] -- here that is `pipeline/` itself,
    not its parent -- so the sibling `luar_scorer` import raised
    `ModuleNotFoundError` on the first working run,
    with cwd already correct. cwd is not a sys.path entry for a script invocation,
    and assuming it was cost one round of this loop.

    PYTEST_CURRENT_TEST is stripped because the child imports luar_scorer, and a
    suite-detection chokepoint keyed on that variable would read the worker as a
    test and refuse the real work.
    """
    env = {k: v for k, v in os.environ.items() if k != "PYTEST_CURRENT_TEST"}
    env.update(_local_cache_env())
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = (f"{package_parent}{os.pathsep}{existing}"
                         if existing else package_parent)
    return env


def _worker_state_dir():
    override = os.environ.get(WORKER_STATE_DIR_ENV)
    if override:
        return override
    base = os.environ.get("XDG_STATE_HOME") or os.path.join(
        os.path.expanduser("~"), ".local", "state")
    return os.path.join(base, "kipi")


def _worker_key():
    """One worker per env AND per worker source.

    Keying only on the requirements would let a worker running yesterday's code
    serve today's protocol or model after a pull. Hashing the backend and the
    scorer means changed worker code gets its own socket; the old one idles out
    instead of being killed under a lane that is still using it.
    """
    h = hashlib.sha256()
    h.update(_env_key().encode())
    for path in (os.path.abspath(__file__), os.path.join(HERE, "luar_scorer.py")):
        try:
            with open(path, "rb") as fh:
                h.update(fh.read())
        except OSError:
            pass
    return h.hexdigest()[:16]


def _worker_paths():
    root = _worker_state_dir()
    key = _worker_key()
    stem = os.path.join(root, f"luar-worker-{key}")
    return (root, key, stem + ".sock", stem + ".pid", stem + ".lock",
            stem + ".log")


def _declared_python():
    """The interpreter of the built declared env, without a `uv run` parent."""
    from .luar_scorer import ScorerUnavailable
    python = _env_python(_local_cache_env()["UV_CACHE_DIR"])
    if python:
        return python
    cwd = os.path.dirname(HERE)
    cmd = ["uv", "run", "--offline", "--python", PYTHON_PIN,
           "--with-requirements", REQUIREMENTS,
           "python3", "-c", "import sys; print(sys.executable)"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=OFFLINE_CHECK_TIMEOUT_SECONDS,
                              cwd=cwd, env=_child_env(cwd))
    except Exception as exc:                              # noqa: BLE001
        raise ScorerUnavailable(
            f"could not resolve the declared LUAR interpreter: {exc}") from exc
    lines = (proc.stdout or "").strip().splitlines()
    if proc.returncode == 0 and lines:
        candidate = lines[-1].strip()
        if os.path.isfile(candidate):
            return candidate
    raise ScorerUnavailable(
        "could not find the declared LUAR interpreter after building it")


def _pid_alive(pid):
    if not pid or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _stop_worker_process(pid):
    if not _pid_alive(pid):
        return
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        return
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if not _pid_alive(pid):
            return
        time.sleep(0.05)
    try:
        os.kill(pid, signal.SIGKILL)
    except OSError:
        pass


def _worker_command_line_matches(pid, sock_path):
    """True only for a live worker of ours, so a reused pid is never killed."""
    try:
        out = subprocess.check_output(
            ["ps", "-p", str(pid), "-o", "command="],
            text=True, stderr=subprocess.DEVNULL, timeout=5)
    except Exception:                                     # noqa: BLE001
        return False
    return (WORKER_MODULE in out and "--serve" in out and sock_path in out)


def _clear_stale_worker(sock_path, pid_path):
    pid = None
    try:
        with open(pid_path) as fh:
            pid = int(fh.read().strip())
    except (OSError, ValueError):
        pass
    if pid and _worker_command_line_matches(pid, sock_path):
        _stop_worker_process(pid)
    for path in (sock_path, pid_path):
        try:
            os.unlink(path)
        except OSError:
            pass


def _can_connect(sock_path, timeout=1.0):
    client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    client.settimeout(timeout)
    try:
        client.connect(sock_path)
        return True
    except OSError:
        return False
    finally:
        client.close()


def _tail_file(path, lines=4):
    try:
        with open(path, errors="replace") as fh:
            tail = fh.read().splitlines()[-lines:]
        return " | ".join(tail) or "no worker log"
    except OSError:
        return "no worker log"


def _worker_command(sock_path, pid_path):
    return [_declared_python(), "-m", WORKER_MODULE, "--serve",
            "--socket", sock_path, "--pid-file", pid_path]


def _spawn_shared_worker(sock_path, pid_path, log_path):
    _refuse_real_worker_in_a_test("Popen")
    cwd = os.path.dirname(HERE)
    log = open(log_path, "ab", buffering=0)
    try:
        return subprocess.Popen(
            _worker_command(sock_path, pid_path),
            stdin=subprocess.DEVNULL, stdout=log, stderr=log,
            cwd=cwd, env=_worker_env(cwd), start_new_session=True,
            close_fds=True)
    finally:
        log.close()


def _ensure_shared_worker():
    """Start the machine's worker if it is not already accepting requests.

    The socket is the readiness signal; the lock is what makes the first two
    concurrent callers start one process instead of two. A pid file whose
    process is gone is stale state, not a reason to refuse forever.
    """
    from .luar_scorer import ScorerUnavailable
    root, _, sock_path, pid_path, lock_path, log_path = _worker_paths()
    os.makedirs(root, exist_ok=True)
    if _can_connect(sock_path):
        return
    deadline = time.monotonic() + WORKER_START_TIMEOUT_SECONDS
    lock_fh = open(lock_path, "w")
    try:
        while True:
            try:
                fcntl.flock(lock_fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if _can_connect(sock_path):
                    return
                if time.monotonic() >= deadline:
                    raise ScorerUnavailable(
                        "timed out waiting for another process to start the "
                        "shared LUAR worker")
                time.sleep(0.1)
        if _can_connect(sock_path):
            return
        _clear_stale_worker(sock_path, pid_path)
        proc = _spawn_shared_worker(sock_path, pid_path, log_path)
        while True:
            if _can_connect(sock_path):
                return
            rc = proc.poll()
            if rc is not None:
                raise ScorerUnavailable(
                    f"shared LUAR worker exited during startup (exit {rc}): "
                    f"{_tail_file(log_path)}")
            if time.monotonic() >= deadline:
                _stop_worker_process(proc.pid)
                raise ScorerUnavailable(
                    "shared LUAR worker did not open its socket within "
                    f"{WORKER_START_TIMEOUT_SECONDS}s: {_tail_file(log_path)}")
            time.sleep(0.1)
    finally:
        lock_fh.close()


def _proxy_once(request, out_path):
    """One short-lived socket client. Returns (completed_process, payload)."""
    from .luar_scorer import ScorerUnavailable
    _, _, sock_path, _, _, _ = _worker_paths()
    cwd = os.path.dirname(HERE)
    cmd = [sys.executable, "-c", _PROXY_CODE,
           "--out", out_path, "--socket", sock_path,
           "--timeout", str(TIMEOUT_SECONDS)]
    try:
        os.unlink(out_path)
    except OSError:
        pass
    try:
        proc = subprocess.run(
            cmd, input=json.dumps(request), capture_output=True, text=True,
            timeout=TIMEOUT_SECONDS + 30, cwd=cwd, env=_child_env(cwd))
    except subprocess.TimeoutExpired as exc:
        raise ScorerUnavailable(
            f"declared-env embedding timed out after {TIMEOUT_SECONDS}s") from exc
    except Exception as exc:                              # noqa: BLE001
        raise ScorerUnavailable(f"could not run the LUAR worker client: {exc}") from exc
    try:
        with open(out_path) as fh:
            payload = json.load(fh)
    except Exception:                                     # noqa: BLE001
        payload = None
    return proc, payload


def _worker_error_detail(proc, payload):
    detail = str((payload or {}).get("error") or "")
    if not detail:
        tail = (proc.stderr or "").strip().splitlines()
        detail = " | ".join(tail[-3:]) or "no output on stdout or stderr"
    return detail


def _shared_worker_payload(request, out_path):
    """Send one request to the shared worker, starting it on first use.

    A missing socket is the normal first-call case, so the first client fails
    fast, starts the worker, and retries. A worker that answered with its own
    error is NOT retried: that is a model/scorer failure, not a transport one.
    """
    from .luar_scorer import ScorerUnavailable
    proc, payload = _proxy_once(request, out_path)
    if payload is not None and "error" in payload:
        raise ScorerUnavailable(
            f"declared-env embedding failed (exit {proc.returncode}): "
            f"{_worker_error_detail(proc, payload)}")
    if proc.returncode == 0 and payload is not None:
        return payload

    _ensure_shared_worker()
    proc, payload = _proxy_once(request, out_path)
    if payload is not None and "error" in payload:
        raise ScorerUnavailable(
            f"declared-env embedding failed (exit {proc.returncode}): "
            f"{_worker_error_detail(proc, payload)}")
    if proc.returncode != 0 or payload is None:
        raise ScorerUnavailable(
            f"declared-env embedding failed (exit {proc.returncode}): "
            f"{_worker_error_detail(proc, payload)}")
    return payload


def encode_via_declared_env(documents, windowed_text=None, windowed_texts=None):
    """Vectors for `documents`, computed in the declared environment.

    Raises `ScorerUnavailable` for every failure mode, because the caller
    (`voicefp_gate._advisory_authorship`) turns exactly that into the additive
    null. A subprocess gives this function more ways to fail than an in-process
    call has -- uv missing, resolution failure, a non-zero exit, unparseable
    stdout, a wrong-length reply -- and every one of them has to arrive at the
    caller as the same "no number this run", or the failure contract that the
    other issues pinned stops holding on the one path a human runs.
    """
    from .luar_scorer import ScorerUnavailable

    if windowed_texts is not None and not list(windowed_texts):
        raise ScorerUnavailable("encode_windowed_many needs at least one text")
    if not _uv_available():
        raise ScorerUnavailable(
            "uv is not on PATH, so the declared authorship environment "
            f"({os.path.basename(REQUIREMENTS)}) cannot be built")
    if not os.path.isfile(REQUIREMENTS):
        raise ScorerUnavailable(f"missing requirements file: {REQUIREMENTS}")

    ensure_declared_env()
    _refuse_real_worker_in_a_test()

    # One long-lived worker per machine. The first caller starts it; every
    # later caller, in every pytest run and lane, reuses the same process.
    # The result file is still the only data channel: the proxy writes the
    # worker's JSON there, and stdout stays prose from the model loader.
    out_fd, out_path = tempfile.mkstemp(prefix="luar-vectors-", suffix=".json")
    os.close(out_fd)
    try:
        payload = _shared_worker_payload(
            _request(documents, windowed_text, windowed_texts), out_path)
    finally:
        try:
            os.unlink(out_path)
        except OSError:
            pass

    vectors = payload.get("vectors")
    if not isinstance(vectors, list):
        raise ScorerUnavailable("declared-env worker returned no vectors")
    if windowed_texts is not None:
        _check_many(payload, vectors, windowed_texts, documents)
        return payload
    if windowed_text is not None:
        if not isinstance(payload.get("window_vectors"), list):
            raise ScorerUnavailable("declared-env worker returned no windows")
        return payload
    return vectors


def _check_many(payload, vectors, texts, documents):
    """The batch reply crosses a process boundary, so each text's entry gets the
    same re-plan the single-text path gets in score(). Scar: a head-only window
    list labelled windowed-512 reads 1,200 tokens on 504 and reports share 1.0
    (PR #837); the first cut of this batch path checked only the list length, and
    a [{}, None, 7] reply passed (PR #869 review)."""
    from .luar_scorer import ScorerUnavailable, WINDOW_TOKENS, plan_windows
    per_text = payload.get("per_text")
    if not isinstance(per_text, list) or len(per_text) != len(texts):
        raise ScorerUnavailable("declared-env worker returned no per-text windows")
    if len(vectors) != len(documents):
        raise ScorerUnavailable("declared-env worker returned the wrong vector count")
    for i, rec in enumerate(per_text):
        try:
            planned = len(plan_windows(int(rec["tokens"]), WINDOW_TOKENS))
            ok = (len(rec["window_vectors"]) == planned
                  and 0.0 <= float(rec["share_read"]) <= 1.0)
        except (KeyError, TypeError, ValueError):
            ok = False
        if not ok:
            raise ScorerUnavailable(
                f"declared-env worker returned a malformed window list for text #{i}")


def _request(documents, windowed_text, windowed_texts=None):
    # ONE child per score (ASK-5358): the draft's windows are cut and embedded in
    # the same process that embeds the exemplars, so the 319MB load is not paid
    # twice to read a long draft.
    req = {"documents": list(documents)}
    if windowed_text is not None:
        req["windowed_text"] = windowed_text
    if windowed_texts is not None:
        # ASK-5540: N drafts, one child, so the model load is paid once.
        req["windowed_texts"] = list(windowed_texts)
    return req


class UvEnvBackend:
    """A `luar_scorer` backend whose `encode` happens in another process.

    Satisfies the same duck type as `TransformersBackend`: an `encode(documents)`
    returning one vector per document, and a `model_id` that rides into the
    emitted record. `model_id` deliberately reports the MODEL, not the transport,
    so a stored score is comparable with one computed in-process -- the number is
    the same computation either way, and recording the transport here would make
    two identical measurements look like two different instruments.
    """

    def __init__(self, model_id=None):
        from .luar_scorer import MODEL_ID
        self.model_id = model_id or MODEL_ID

    def encode(self, documents):
        return encode_via_declared_env(documents)

    def encode_windowed(self, text, documents):
        return encode_via_declared_env(documents, windowed_text=text)

    def encode_windowed_many(self, texts, documents):
        return encode_via_declared_env(documents, windowed_texts=list(texts))


def _worker_payload(request, backend):
    if "windowed_texts" in request:
        return backend.encode_windowed_many(request["windowed_texts"],
                                            request["documents"])
    if "windowed_text" in request:
        return backend.encode_windowed(request["windowed_text"],
                                       request["documents"])
    return {"vectors": backend.encode(request["documents"])}


def _worker_main(argv):
    """Run INSIDE the declared environment. stdin -> a FILE, never stdout.

    STDOUT IS NOT A DATA CHANNEL HERE, and that is the whole point of the `--out`
    argument. `AutoModel.from_pretrained(trust_remote_code=True)` prints a
    multi-line custom-code notice to STDOUT, so the first version of this worker
    handed the parent 11717 bytes of prose with the JSON somewhere inside it and
    the parent reported `unparseable output` -- an error that describes the
    symptom and names nothing about the cause. Any library on this path may print
    at any time; the answer is not to silence them one at a time but to stop
    sharing a channel with them.

    Errors are written to the same file AND reported by a non-zero exit, so the
    parent never has to distinguish "crashed" from "answered with a failure".
    """
    out_path = argv[argv.index("--out") + 1] if "--out" in argv else None
    if not out_path:
        return 2
    try:
        # RELATIVE, like every other import of a sibling in this file. This was
        # `from pipeline.luar_scorer import ...` and it is the SECOND stale spelling
        # slice 12e left behind; fixing the `-m` name is what exposed it, because
        # until then the child died before reaching this line. The worker runs as
        # `-m voiceloop.luar_env_backend`, so it has a real package context and a
        # relative import cannot go stale on the next move.
        from .luar_scorer import TransformersBackend
        request = json.load(sys.stdin)
        backend = TransformersBackend()
        payload = _worker_payload(request, backend)
        code = 0
    except Exception as exc:                              # noqa: BLE001
        payload, code = {"error": f"{type(exc).__name__}: {exc}"}, 1
    with open(out_path, "w") as fh:
        json.dump(payload, fh)
    return code


def _end_stuck_worker():
    print(f"worker ended: one request ran past {REQUEST_LIMIT_SECONDS}s",
          file=sys.stderr, flush=True)
    os._exit(75)


def _limited_payload(request, backend):
    """`_worker_payload`, or the end of this process when it never returns.

    `os._exit` from a timer thread: a stuck load cannot be cancelled from inside,
    and the next caller already clears the stale socket and starts a new worker.
    """
    timer = threading.Timer(REQUEST_LIMIT_SECONDS, _end_stuck_worker)
    timer.daemon = True
    timer.start()
    try:
        return _worker_payload(request, backend)
    finally:
        timer.cancel()


def _serve_main(argv):
    """The long-lived worker: one model load, many requests over a socket.

    Started by `_ensure_shared_worker` under the machine lock. It writes its own
    pid file, serves one request per connection, and exits after an idle period
    or a signal. The proxy client deliberately never imports this module, so
    `pgrep -f luar_env_backend` counts this one process and not the callers.
    """
    def arg(name):
        if name not in argv:
            return None
        i = argv.index(name) + 1
        return argv[i] if i < len(argv) else None

    sock_path, pid_path = arg("--socket"), arg("--pid-file")
    if not sock_path or not pid_path:
        return 2

    server = None
    stopping = {"flag": False}

    def stop(_signum, _frame):
        stopping["flag"] = True
        if server is not None:
            try:
                server.close()
            except OSError:
                pass

    try:
        with open(pid_path, "w") as fh:
            fh.write(str(os.getpid()))
        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)
        # One backend for the life of the process. The weights load inside the
        # first request, and a load failure is that request's own error reply.
        from .luar_scorer import TransformersBackend
        backend = TransformersBackend()
        try:
            os.unlink(sock_path)
        except OSError:
            pass
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(sock_path)
        os.chmod(sock_path, 0o600)
        server.listen(64)
        server.settimeout(WORKER_IDLE_SECONDS)
        while not stopping["flag"]:
            try:
                conn, _ = server.accept()
            except socket.timeout:
                break
            except OSError:
                break
            with conn:
                conn.settimeout(TIMEOUT_SECONDS)
                chunks = []
                while True:
                    try:
                        chunk = conn.recv(65536)
                    except (OSError, socket.timeout):
                        chunk = b""
                    if not chunk:
                        break
                    chunks.append(chunk)
                data = b"".join(chunks)
                if not data:
                    continue
                try:
                    request = json.loads(data)
                except ValueError:
                    response = {"error": "invalid worker request"}
                else:
                    try:
                        response = _limited_payload(request, backend)
                    except Exception as exc:              # noqa: BLE001
                        response = {"error": f"{type(exc).__name__}: {exc}"}
                if isinstance(response, dict):
                    response.setdefault("worker_pid", os.getpid())
                try:
                    conn.sendall(json.dumps(response).encode())
                except OSError:
                    pass
    finally:
        if server is not None:
            try:
                server.close()
            except OSError:
                pass
        for path in (sock_path, pid_path):
            try:
                os.unlink(path)
            except OSError:
                pass
    return 0


if __name__ == "__main__" and "--ensure" in sys.argv[1:]:
    try:
        ensure_declared_env()
        sys.exit(0)
    except Exception as _exc:                             # noqa: BLE001
        print(_exc, file=sys.stderr)
        sys.exit(1)

if __name__ == "__main__":
    if "--serve" in sys.argv[1:]:
        sys.exit(_serve_main(sys.argv[1:]))
    # No `--worker` entry (ASK-7206). It started one model per caller, which is what
    # was orphaned on 2026-12-15, and nothing calls it now that callers share one.
    sys.exit(2)
