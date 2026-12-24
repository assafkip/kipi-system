#!/usr/bin/env python3
"""A time limit in cap-ladder.py and pr-owner.py ends everything the command started (ASK-7786).

python3 test_bounded_run.py

The stand-in is a reviewer's shape: a shell that starts a program in a NEW process group and
waits for it, as claude does with each of its commands. subprocess.run(timeout=...) came back
at its limit and left that program running for nobody.
"""
import importlib.util
import os
import sys
import tempfile
import time
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent
FAILS: list = []
LIMIT, LASTS = 5, 60  # seconds; LIMIT leaves a slow machine time to start the shell and its program
CHILD = f'set -m; sleep {LASTS} & echo $! > "$1"; wait'      # set -m: a group of its own


def check(name: str, ok: bool, got: object = "") -> None:
    print(f"  {'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f"\n       {got}"))
    if not ok:
        FAILS.append(name)


def load(name: str):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_") + "_limit", SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def main() -> int:
    ladder, owner = load("cap-ladder"), load("pr-owner")
    env = dict(os.environ)
    runners = [
        ("cap-ladder run()", lambda a, d: ladder.run(a, timeout=LIMIT)[0], 99),
        ("cap-ladder run_logged()", lambda a, d: ladder.run_logged(a, d / "l.log", env, timeout=LIMIT), 124),
        ("pr-owner run()", lambda a, d: owner.run(a, timeout=LIMIT)[0], 124),
        ("pr-owner run_logged()", lambda a, d: owner.run_logged(a, d / "o.log", timeout=LIMIT)[0], 124),
    ]
    for name, call, want in runners:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            began = time.monotonic()
            rc = call(["bash", "-c", CHILD, "child", str(d / "pid")], d)
            took = time.monotonic() - began
            pid = int((d / "pid").read_text())
            check(f"{name}: comes back at its limit, with its timeout code", rc == want and took < LASTS - 20, (rc, round(took, 1)))
            check(f"{name}: the program it started in a new group is ended", not alive(pid), pid)
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        ok = [sys.executable, "-c", "import sys; print('out'); print('err', file=sys.stderr); sys.exit(int(sys.argv[1]))"]
        check("a command inside its limit answers as before",
              ladder.run([*ok, "0"]) == (0, "out") and ladder.run([*ok, "3"]) == (3, "out\nerr")
              and owner.run([*ok, "3"]) == (3, "out\n", "err\n")
              and ladder.run_logged([*ok, "3"], d / "a.log", env) == 3
              and sorted((d / "a.log").read_text().split()) == ["err", "out"], (d / "a.log").read_text())
        check("a program that does not exist answers as before",
              ladder.run(["/no/such/program"])[0] == 99 and owner.run(["/no/such/program"])[0] == 127
              and ladder.run_logged(["/no/such/program"], d / "b.log", env) == 127)
    print(f"{'FAIL' if FAILS else 'PASS'}: {len(FAILS)} failed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
