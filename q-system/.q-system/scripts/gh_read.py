#!/usr/bin/env python3
"""gh, with a refusal that says it is a refusal (ASK-7444).

    gh_read.py <gh arguments...>    same output and exit code as gh, except on a refusal
    gh_read.py --report             one line: points left and the biggest callers of the last hour

GitHub gives one login 5,000 GraphQL points an hour. On 2026-12-23 the fleet used them up, gh
exited 1 like it does for "no such PR", and callers wrote "no PR", "nothing ready" and "bad
credentials", and charged tickets an attempt. So when GitHub refuses, this exits 75 (EX_TEMPFAIL),
prints nothing on stdout, and says on stderr that it could not read and when the limit resets.

The same for the reads GitHub never answered: a network fault, a 5xx, or its limit on many calls at
once. Those words are from the fleet's logs, where they stood behind "no PR" and "could not read the
default branch" too. A 404 or "could not resolve" is an answer and passes through.

The reset time comes from the refused answer itself. `gh api rate_limit` cannot be used for it:
GitHub kept two counters for the one login that evening and rate_limit showed the one with room.
For the same reason nothing here holds later calls back until the reset: the next call may be
served from the counter with room, and a refused call costs no points.

ghbin/gh is this file under the name gh. A launcher that puts ghbin first on PATH gives every
script under it the same answer and counts their calls.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
STATE = Path(os.environ.get("KIPI_GH_READS_DIR") or Path.home() / ".local/state/kipi/github-reads")
COULD_NOT_READ = 75
REFUSED = re.compile(r"API rate limit (already )?exceeded|secondary rate limit|\bRATE_LIMIT\b|HTTP 5\d\d"
                     r"|error connecting to|connection re(set|fused)|timeout|timed out|unexpected EOF|no such host", re.I)
READS = {"pr": {"view", "list", "checks", "diff", "status"}, "run": {"list", "view"},
         "issue": {"view", "list", "status"}, "repo": {"view", "list"}, "search": None}
KEEP_HOURS = 48


def real_gh() -> str:
    """The next gh on PATH that is not ghbin, so a test's stub is still the one that answers."""
    for d in os.environ.get("PATH", "").split(os.pathsep):
        p = Path(d or ".") / "gh"
        if p.parent.resolve() != HERE / "ghbin" and os.access(p, os.X_OK) and p.is_file():
            return str(p)
    sys.stderr.write("gh_read: gh is not on PATH\n")
    raise SystemExit(127)


def keeps(gh: str) -> bool:
    """Whether this call is counted and its answer saved. A test's stand-in for gh is a script and
    GitHub's gh is a program: on 2026-12-23 other suites, which put a stand-in on PATH and keep the
    real HOME, wrote 153 calls that never reached GitHub into the live counts."""
    if os.environ.get("KIPI_GH_READS_DIR"):
        return True
    with open(gh, "rb") as fh:
        return fh.read(2) != b"#!"


def kind(args: list) -> str:
    """'graphql', 'core' (REST) or 'other' (a write, or a command this file does not know)."""
    if not args or "--watch" in args:   # a watch prints as it goes; read() would hold it all back
        return "other"
    if args[0] == "api":
        rest = args[1:]
        if "graphql" in rest:
            return "other" if any(re.search(r"query=\s*mutation\b", a) for a in rest) else "graphql"
        writes = ("-X", "--method", "-f", "-F", "--field", "--raw-field", "--input")
        return "other" if any(a.split("=")[0] in writes or re.match(r"-[XfF].", a) for a in rest) else "core"
    verbs = READS.get(args[0], ())
    if verbs is None or (len(args) > 1 and args[1] in verbs):
        return "core" if args[0] in ("run", "search") else "graphql"
    return "other"


def caller() -> str:
    """The script that asked: the nearest parent whose command names a .sh or .py file."""
    pid = os.getppid()
    for _ in range(5):
        try:
            out = subprocess.run(["ps", "-o", "ppid=,command=", "-p", str(pid)], capture_output=True,
                                 text=True, timeout=5).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            break
        m = re.search(r"([\w.-]+\.(?:sh|py))(?:\s|$)", out)
        # A caller's own time limit (perl ... python3 gh_read.py) names this file, not the caller.
        if m and not m.group(1).startswith("snapshot-") and m.group(1) != Path(__file__).name:
            return m.group(1)
        if not out or int(out.split()[0]) <= 1:
            break
        pid = int(out.split()[0])
    return "typed"


def note(gh: str, resource: str, result: str) -> None:
    """One line a call, one file an hour. Counting must never stop a read."""
    if not keeps(gh):
        return
    try:
        STATE.mkdir(parents=True, exist_ok=True)
        with open(STATE / time.strftime("calls-%Y%m%d%H.tsv", time.gmtime()), "a") as fh:
            fh.write(f"{int(time.time())}\t{resource}\t{caller()}\t{result}\n")
    except OSError:
        pass


def call(gh: str, args: list, debug: bool = False):
    env = dict(os.environ, GH_DEBUG="api") if debug else None
    p = subprocess.run([gh, *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    return p.returncode, p.stdout, p.stderr


def refused(rc: int, err: bytes) -> bool:
    """gh's own words are on stderr. stdout is not read: a failed check named "timeout" is an answer."""
    return rc != 0 and bool(REFUSED.search(err.decode("utf-8", "replace")))


def cached_api(gh: str, args: list):
    """A REST read with the last answer's ETag. An unchanged answer is a 304 and costs nothing."""
    path = STATE / "etag" / hashlib.sha256("\0".join([os.environ.get("GH_REPO", ""), os.getcwd(), *args])
                                           .encode()).hexdigest()
    try:
        old = json.loads(path.read_text())
    except (OSError, ValueError):
        old = None
    rc, out, err = call(gh, [*args, "-i", *(["-H", f"If-None-Match: {old['etag']}"] if old else [])])
    head, sep, body = out.replace(b"\r\n", b"\n").partition(b"\n\n")
    if not (sep and head.startswith(b"HTTP/")):
        return rc, out, err
    if old and b" 304" in head.split(b"\n")[0]:
        return 0, old["body"].encode(), b""
    tag = re.search(rb"(?im)^etag: *(.+)$", head)
    if rc == 0 and tag:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(f".{os.getpid()}")
            tmp.write_text(json.dumps({"etag": tag.group(1).decode(), "body": body.decode()}))
            tmp.replace(path)
        except (OSError, UnicodeDecodeError):
            pass
    return rc, body, err


def read(args: list) -> int:
    gh, resource = real_gh(), kind(args)
    if resource == "other":
        note(gh, resource, "sent")
        os.execv(gh, [gh, *args])
    plain = args[0] == "api" and resource == "core" and not {"-i", "--include", "--paginate"} & set(args)
    rc, out, err = cached_api(gh, args) if plain and keeps(gh) else call(gh, args)
    if refused(rc, err):
        # Ask once more with headers on: it may be served from the counter with room, and if it is
        # refused too, that answer carries the reset time. gh hides the token in this output, and
        # none of it is printed.
        rc, out, err = call(gh, args, debug=True)
        text = err.decode("utf-8", "replace")
        if refused(rc, err):
            m = re.findall(r"(?im)^\W*x-ratelimit-reset: *(\d+)", text)
            words = [ln for ln in text.splitlines() if REFUSED.search(ln) and ln[:1] not in "<>*"]
            said = (words or ["no reason given"])[-1].strip()[:200]
            when = ""
            if m and "API rate limit" in said:
                clock = datetime.fromtimestamp(int(m[-1]), ZoneInfo("America/Los_Angeles"))
                when = f"; the hourly limit resets at {clock:%-I:%M:%S %p PT} (in {max(0, int(m[-1]) - int(time.time())) + 5}s)"
            note(gh, resource, "refused")
            sys.stderr.write(f"could not read GitHub: {said}{when}\n")
            return COULD_NOT_READ
        err = b"" if rc == 0 else err
    note(gh, resource, "ok" if rc == 0 else f"rc{rc}")
    sys.stdout.buffer.write(out)
    sys.stdout.flush()
    sys.stderr.buffer.write(err)
    return rc


def report() -> int:
    since, calls, no = time.time() - 3600, Counter(), 0
    # The folder a call ran in is part of a saved answer's name, so every worktree adds its own.
    for f in [*STATE.glob("calls-*.tsv"), *STATE.glob("etag/*")]:
        try:
            if f.stat().st_mtime < time.time() - KEEP_HOURS * 3600:
                f.unlink()
        except FileNotFoundError:
            pass
    for f in sorted(STATE.glob("calls-*.tsv")):
        for line in f.read_text().splitlines():
            row = line.split("\t")
            if len(row) == 4 and row[0].isdigit() and int(row[0]) >= since and row[1] == "graphql":
                calls[row[2]] += 1
                no += row[3] == "refused"
    rc, out, _ = call(real_gh(), ["api", "rate_limit", "--jq", ".resources.graphql.remaining"])
    left = out.decode().strip() if rc == 0 else "unknown"
    top = ", ".join(f"{n} {c}" for n, c in calls.most_common(3)) or "none"
    print(f"github: {left} of 5000 points left on the counter that answered; last hour "
          f"{sum(calls.values())} counted calls, {no} refused; biggest: {top}")
    return 0


if __name__ == "__main__":
    sys.exit(report() if sys.argv[1:] == ["--report"] else read(sys.argv[1:]))
