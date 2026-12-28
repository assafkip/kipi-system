#!/usr/bin/env python3
"""Put one Linear ticket on the PRD OS road (ASK-3829).

    prd_road.py open ASK-n [--order ID] [--repo-root DIR] [--state-dir DIR]
                   [--from-diff BASE] [--work-order FILE] [--linear-json FILE]
    prd_road.py verify ASK-n [--order ID] [--repo-root DIR] [--state-dir DIR]

`open` makes the order from the ticket, a stated work order or an existing diff, loads it, approves
it, and runs its checks once on clean main in a copy. `verify` takes the committed change away in a
copy, where the checks have to go red, then runs the runner's verify. A change to tests or text
alone holds no code to take away: it passes with "nothing to break" in the answer, as the runner
does it, and whether such a test can fail is the review's question. Neither commits anything, and
neither sends anything to Linear or GitHub.

The exit code says who is at fault, because linear-worker.sh charges a ticket an attempt for one
of them only:
    0   passed
    3   REFUSED: the ticket or its change is at fault
    75  MACHINE: Linear, git, disk, a killed process, a crash. The same request can pass later.
    2   USAGE: the caller asked wrong or too early: the order is closed, the commit is not pushed,
        or other work goes first
Never 1: that is what Python gives a crash, and a crash is not the ticket's fault.
The last line of stdout is one JSON object with the same answer.
"""
import argparse
import contextlib
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUNNER, SPLIT = HERE / "issue_runner.py", HERE.parents[1] / "prd-os/scripts/prd_split.py"
SHOWN = 1500   # characters of a step's output that are printed
KILLED = (75, 137, 143)   # with a negative code: a check stopped from outside
# The tools exit 2 for these too, and they are about other work, an open PRD, an older order or an
# order this one depends on, or a commit GitHub does not have yet. A test holds each text to the tool that says it.
OTHER_WORK = (" is active (status=", "oldest work comes first", "is not closed yet",
              "so GitHub cannot run")
sys.path.insert(0, str(SPLIT.parent))
import prd_split  # noqa: E402
from tree_copy import moved, tree_copy  # noqa: E402


class Stop(Exception):
    """The ticket or its change is at fault. The two below are not the ticket's."""
    code, result = 3, "refused"


class Machine(Stop):
    code, result = 75, "machine"


class Usage(Stop):
    code, result = 2, "usage"


def _git(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", *args], cwd=str(repo), capture_output=True, text=True)
    if r.returncode:
        raise Machine(f"git {' '.join(args)}: exit {r.returncode}: {r.stderr.strip()}")
    return r.stdout.strip()


def _run(argv: list[str], tree: Path, env: dict | None = None) -> subprocess.CompletedProcess:
    """subprocess.run, with the whole process group killed when this is stopped. A check runs under
    a shell under the runner; killing only the runner leaves the check writing in the copy."""
    p = subprocess.Popen(argv, cwd=str(tree), env=env, text=True, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, start_new_session=True)
    try:
        out, err = p.communicate()
    except BaseException:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(p.pid, signal.SIGKILL)
        p.wait()
        raise
    return subprocess.CompletedProcess(argv, p.returncode, out, err)


def _stopped(signum, _frame):
    raise SystemExit(128 + signum)


def _env() -> dict:
    # The session's own project variable would send a deployed tool to the session's tree.
    return {k: v for k, v in os.environ.items() if k != "CLAUDE_PROJECT_DIR"}


def _tool(name: str, argv: list[str], tree: Path) -> subprocess.CompletedProcess:
    if not Path(argv[0]).is_file():   # python exits 2 for it, and that would read as a refusal
        raise Machine(f"missing tool: {argv[0]}")
    started = time.monotonic()
    r = _run([sys.executable, *argv], tree, _env())
    out = (r.stdout + (r.stderr if r.returncode else "")).strip()
    print(f"[{name}] exit {r.returncode} in {time.monotonic() - started:.0f}s\n"
          f"{out if len(out) <= SHOWN else out[:SHOWN] + ' ...'}\n", flush=True)
    return r


def _step(name: str, argv: list[str], tree: Path) -> str:
    r = _tool(name, argv, tree)
    if r.returncode == 0:
        return r.stdout
    other = any(text in r.stderr for text in OTHER_WORK)
    # A check killed from outside says nothing about the ticket.
    killed = name == "verify" and re.search(r"check FAILED \(rc=(-\d+|75|137|143)\)", r.stderr)
    kind = Machine if r.returncode != 2 or killed else Usage if other else Stop
    raise kind(f"{name}: {r.stderr[-600:].strip()}")


def _runner(tree: Path, state_dir) -> list[str]:
    return [str(RUNNER), "--repo-root", str(tree), *(["--state-dir", str(state_dir)] if state_dir else [])]


def open_order(tree, ticket, *, order=None, state_dir=None, from_diff=None, work_order=None, linear_json=None) -> dict:
    tree, order = Path(tree), order or ticket
    spec = tree / ".prd-os/issues" / f"{order}.md"
    # Resolved first: the splitter reads a BASE git does not know as "no diff".
    base = from_diff or _git(tree, "merge-base", "HEAD", "origin/main")
    base = _git(tree, "rev-parse", "--verify", base + "^{commit}")
    made = not spec.exists()
    if not made:
        status = re.search(r"(?m)^status:\s*(\S+)", spec.read_text())
        if status and status.group(1) == "closed":
            raise Usage(f"{order} is closed: it belongs to an earlier change; name a new one with --order")
        print(f"order {order} is there already; skipping split")
    else:
        try:
            prd_split.order_id(ticket, order)
        except ValueError as exc:
            raise Usage(str(exc)) from exc
        try:
            # On its own: the splitter exits 2 for a dead Linear and for a bad ticket alike.
            payload = prd_split._load_linear_payload(prd_split.load_config(tree, strict=True), ticket, linear_json)
        except Exception as exc:
            raise Machine(f"cannot get the Linear payload: {exc}") from exc
        with tempfile.TemporaryDirectory(prefix="kipi-road-payload-") as tmp:
            payload_file = Path(tmp) / "payload.json"
            payload_file.write_text(json.dumps(payload))
            argv = [str(SPLIT), "--repo-root", str(tree), "--from-linear", ticket, "--order", order,
                    "--linear-json", str(payload_file), "--from-diff", base]
            if work_order:
                argv += ["--work-order", str(work_order)]
            _step("split", argv, tree)
    run = _runner(tree, state_dir)
    try:
        loaded = json.loads(_step("load", [*run, "load", order], tree))
        _step("approve", [*run, "approve"], tree)
    except Stop:
        if made:
            spec.unlink()   # or the next open skips the split and misses the repaired ticket
        raise
    # This reports and never refuses: a ticket often names a test file that is green on main until
    # its new case is written. `verify` is what proves the test can fail.
    on_main = []
    with tree_copy(tree) as copy:
        _git(Path(copy), "checkout", "-q", "--force", "--detach", base)
        _git(Path(copy), "clean", "-fdq")
        for command in loaded["required_checks"]:
            r = _run(["bash", "-c", moved(command, str(tree), copy)], Path(copy), _env())
            on_main.append({"command": command, "returncode": r.returncode})
            print(f"on main: {'RED' if r.returncode else 'green'} (rc={r.returncode}): {command}")
    return {"order": order, "spec": str(spec.relative_to(tree)), "base": base,
            "on_main": on_main, "red_on_main": any(r["returncode"] for r in on_main)}


def verify_order(tree, ticket, *, order=None, state_dir=None) -> dict:
    tree, order = Path(tree), order or ticket
    run = _runner(tree, state_dir)
    state = json.loads(_step("status", [*run, "status"], tree))
    if state.get("issue_id") != order:
        raise Usage(f"no open order {order}; run open first")
    base, own = _git(tree, "merge-base", "HEAD", "origin/main"), ("--", ".", ":!.prd-os")
    # The checks run on the tree and the receipt names the commit, so the two have to be the same.
    if dirty := _git(tree, "status", "--porcelain", *own):
        raise Usage(f"uncommitted change, commit it first: {dirty[:300]}")
    if not _git(tree, "diff", "--name-only", base, "HEAD", *own):
        raise Stop("the branch holds no change")
    # Judged here: the runner insists on a break only for an order with `work_order:`. One split
    # from a ready ticket before the build has none, and could close with a test that cannot fail.
    broke = _tool("break", [*run, "mutant", "without-the-change", "--revert-change"], tree)
    result = "red without the change"
    if broke.returncode == 0:
        codes = json.loads(broke.stdout)["returncodes"]
        if any(c < 0 or c in KILLED for c in codes):
            raise Machine(f"a check was killed: {codes}")
        if not any(codes):
            raise Stop("the test stays green with the change undone, so it does not test the change")
    elif broke.returncode == 2 and "nothing to take away" in broke.stderr:
        result = "nothing to break"
    else:
        kind = Machine if broke.returncode != 2 else Stop
        raise kind(f"break: {broke.stderr[-600:].strip()}")
    verified = json.loads(_step("verify", [*run, "verify"], tree))
    return {"order": order, "break": result, "verified": verified["at"]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="road", required=True)
    path = lambda p: str(Path(p).resolve())
    for name, func in (("verify", verify_order), ("open", open_order)):   # open last: it takes more
        p = sub.add_parser(name)
        p.set_defaults(func=func)
        p.add_argument("ticket", metavar="ASK-n")
        p.add_argument("--order", help="the order's id when it is not the ticket's")
        p.add_argument("--repo-root", type=path)
        p.add_argument("--state-dir", type=path)
    p.add_argument("--from-diff", metavar="BASE", help="make the order from the diff since BASE")
    p.add_argument("--work-order", type=path, metavar="FILE")
    p.add_argument("--linear-json", type=path, metavar="FILE", help="the ticket, without asking Linear")
    args = ap.parse_args(argv)
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, _stopped)
    answer = {"road": args.road, "ticket": args.ticket}
    try:
        options = {k: v for k, v in vars(args).items() if k not in ("road", "ticket", "repo_root", "func")}
        tree = args.repo_root or _git(Path.cwd(), "rev-parse", "--show-toplevel")
        got = args.func(Path(tree).resolve(), args.ticket, **options)
    except Stop as exc:
        code, answer = exc.code, {**answer, "result": exc.result, "why": str(exc)}
    except Exception as exc:
        traceback.print_exc()
        code, answer = 75, {**answer, "result": "machine", "why": str(exc) or type(exc).__name__}
    else:
        code, answer = 0, {**answer, "result": "passed", **got}
    print(json.dumps(answer), flush=True)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
