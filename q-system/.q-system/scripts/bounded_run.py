"""subprocess.run() with a time limit that ends everything the command started (ASK-7786).

subprocess.run(timeout=...) kills only the process it started. A reviewer over its limit left
its model and that model's test suites running for nobody, on a machine that was already slow
(ASK-7444, PR #1582 fixed this for the shell scripts). Used by cap-ladder.py and pr-owner.py.
The list of what to end has one owner: end_run in env-failure-lib.sh. It follows parent links,
so it is asked BEFORE the first process dies; a new process group would not be enough, because
claude starts each of its commands in another one.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

LIB = Path(__file__).resolve().parent / "env-failure-lib.sh"
END_LIMIT = 20          # end_run itself needs up to 5s


def run(argv: list, timeout: int, **kw) -> subprocess.CompletedProcess:
    """As subprocess.run(argv, timeout=timeout, **kw); raises TimeoutExpired after ending it all."""
    if kw.pop("capture_output", False):
        kw.update(stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    with subprocess.Popen(argv, **kw) as p:
        try:
            out, err = p.communicate(timeout=timeout)
        except BaseException as exc:
            if isinstance(exc, subprocess.TimeoutExpired):
                _end(p)
            p.kill()            # a no-op on a process that already ended
            raise
    return subprocess.CompletedProcess(argv, p.returncode, out, err)


def _end(p: subprocess.Popen) -> None:
    try:
        ender = subprocess.Popen(["bash", "-c", '. "$1" && end_run "$2"', "end_run", str(LIB), str(p.pid)],
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        return
    for proc in (p, ender):     # p first: end_run waits until p is gone, and p is gone once it is reaped
        try:
            proc.wait(timeout=END_LIMIT)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
