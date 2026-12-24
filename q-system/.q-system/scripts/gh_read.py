#!/usr/bin/env python3
"""gh, with a refusal that says it is a refusal (ASK-7444).

    gh_read.py <gh arguments...>    same output and exit code as gh, except on a refusal
    gh_read.py --report             one line: points left and the biggest callers of the last hour
    gh_read.py --rerun              asks once an hour whether GitHub starts jobs again, then runs again
                                    what it did not start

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

A JOB GITHUB DID NOT START IS NOT A FAILED CHECK. On 2026-12-24 from 2:37 AM PT GitHub started no
job in the private repos ("recent account payments have failed or your spending limit needs to be
increased") and reported each one as a FAILURE after 7 seconds. Read as red, that costs a ticket an
attempt and an approved PR a rung, and no push can mend it. So such a check is handed on as QUEUED,
which is what it is: it has not run. Never as green, and GitHub itself still refuses the merge.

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
from urllib.parse import quote
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
STATE = Path(os.environ.get("KIPI_GH_READS_DIR") or Path.home() / ".local/state/kipi/github-reads")
COULD_NOT_READ = 75
REFUSED = re.compile(r"API rate limit (already )?exceeded|secondary rate limit|\bRATE_LIMIT\b|HTTP 5\d\d"
                     r"|error connecting to|connection re(set|fused)|timeout|timed out|unexpected EOF|no such host", re.I)
READS = {"pr": {"view", "list", "checks", "diff", "status"}, "run": {"list", "view"},
         "issue": {"view", "list", "status"}, "repo": {"view", "list"}, "search": None}
KEEP_HOURS = 48
ASK_AGAIN_S = 3600
JOB_URL = re.compile(r"github\.com/([\w.-]+/[\w.-]+)/actions/runs/(\d+)/job/(\d+)")
NOT_STARTED = re.compile(r"job was not started because", re.I)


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


def ask(gh: str, *args):
    """One JSON answer, None when GitHub has no answer, SystemExit(75) when it refused the read."""
    rc, out, err = call(gh, list(args))
    if refused(rc, err):
        sys.stderr.write("could not read GitHub: whether a failed job ever started\n")
        raise SystemExit(COULD_NOT_READ)
    if b"No commit found" in err:   # the branch is gone: an answer, and the wait on it is over
        return {"sha": "gone"}
    try:
        # `gh pr checks` has an exit code for a failed check; `gh api` prints a body for a 404 too.
        return json.loads(out) if rc == 0 or args[0] == "pr" else None
    except ValueError:
        return None


def save_wait(f: Path, row: dict) -> None:
    """Whole or not at all: a half record is one that nobody can use."""
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(f".{os.getpid()}")
    tmp.write_text(json.dumps(row))
    tmp.replace(f)


def refusal(gh: str, repo: str, job: dict) -> str:
    """GitHub's words on a job it did not start: a failure without a step, and the reason in its notes."""
    if job.get("conclusion") != "failure" or job.get("steps"):
        return ""
    notes = ask(gh, "api", f"repos/{repo}/check-runs/{job['id']}/annotations") or []
    return next((n["message"] for n in notes if NOT_STARTED.search(n.get("message") or "")), "")


def jobs_of(gh: str, repo: str, run) -> list:
    return (ask(gh, "api", f"repos/{repo}/actions/runs/{run}/jobs") or {}).get("jobs") or []


def not_started(gh: str, url: str) -> str:
    """GitHub's own words when it never started this failed job, else "". A finished job's answer
    never changes, so it is asked once and kept."""
    m = JOB_URL.search(url or "")
    if not m:
        return ""
    repo, run, job = m.groups()
    saved = STATE / "jobs" / job
    if keeps(gh) and saved.exists():
        return saved.read_text()
    row, why = ask(gh, "api", f"repos/{repo}/actions/jobs/{job}"), ""
    if not isinstance(row, dict):
        return ""
    why = refusal(gh, repo, {**row, "id": job})
    if keeps(gh):
        saved.parent.mkdir(parents=True, exist_ok=True)
        # One record an attempt: a rerun that GitHub does not start either waits again. Which run and
        # attempt it is stands in the name and nowhere else.
        waits = STATE / "not-started" / f"{run}-{row.get('run_attempt')}.json"
        if why and not waits.exists():
            save_wait(waits, {"repo": repo, "head": row.get("head_sha"), "why": why,
                              "branch": row.get("head_branch"), "at": row.get("completed_at")})
        saved.write_text(why)
    return why


def unstart(gh: str, node) -> bool:
    """Every failed check in this answer that never started becomes QUEUED. True when one did."""
    if isinstance(node, list):
        return any([unstart(gh, n) for n in node])
    if not isinstance(node, dict):
        return False
    hit = any([unstart(gh, v) for v in node.values()])
    url = node.get("detailsUrl") or node.get("link")
    if "FAILURE" in (node.get("conclusion"), node.get("state")) or node.get("bucket") == "fail":
        why = not_started(gh, url) if isinstance(url, str) else ""
        if why:
            node.update({k: v for k, v in {"conclusion": "", "status": "QUEUED", "state": "QUEUED",
                                           "bucket": "pending"}.items() if k in node}, notStarted=why)
            return True
    return hit


def settle(gh: str, args: list, out: bytes) -> bytes:
    """The answer with GitHub's unstarted jobs called what they are. Any other answer is untouched."""
    if b"FAILURE" not in out and b'"fail"' not in out:
        return out
    try:
        d = json.loads(out)
        if args[:2] == ["pr", "checks"] and "link" not in d[0]:
            # The caller asked for no link, and only the link names the job.
            at = args.index("--json") + 1
            d = ask(gh, *args[:at], args[at] + ",link", *args[at + 1:])
            hit = unstart(gh, d)
            for row in d:
                row.pop("link")
        else:
            hit = unstart(gh, d)
    except (ValueError, LookupError, TypeError):
        return out
    return json.dumps(d).encode() + b"\n" if hit else out


def say_once(repo: str, about: str, line: str) -> None:
    """One line a repo and day."""
    mark = STATE / "not-started" / f"{about}-{repo.replace('/', '_')}-{time.strftime('%Y%m%d')}"
    if not mark.exists():
        mark.touch()
        print(line)


def ask_again(gh: str, owner: str, rows: list) -> str:
    """When GitHub started a job of this owner again, or "". It asks by running one waiting run, once an hour.

    A stop used to end for the fleet only when somebody pushed. On 2026-12-24 nobody did: the two repos
    were paused by hand, and a session asked GitHub and lifted the pause. A refused job costs no minutes.
    Once an hour and not each tick, because GitHub mails the owner about every run that fails.
    """
    f = STATE / "not-started" / f"asked-{owner}"
    try:
        last = json.loads(f.read_text())
        jobs = jobs_of(gh, last["repo"], last["run"])
        started = [j["started_at"] for j in jobs if j.get("steps")]
        if started:
            return max(started)
        for i, (record, r) in enumerate(rows):
            if (r["repo"], r["run"]) == (last["repo"], last["run"]) and jobs and jobs[0]["run_attempt"] > r["attempt"] \
                    and all(refusal(gh, r["repo"], j) for j in jobs):
                # Refused again. This attempt is the one that waits now; under the old name its wait
                # would end as "somebody ran it again".
                r.update(attempt=jobs[0]["run_attempt"], at=max(j["completed_at"] for j in jobs))
                rows[i] = (f.with_name(f"{r['run']}-{r['attempt']}.json"), r)
                save_wait(rows[i][0], {k: v for k, v in r.items() if k not in ("run", "attempt")})
                record.unlink()
    except (OSError, ValueError, LookupError, TypeError):
        pass   # not asked yet, or a note that cannot be read: the hour below starts a new one
    waits = sorted((r for _, r in rows), key=lambda r: r["at"], reverse=True)
    asked = f.stat().st_mtime if f.exists() else min(record.stat().st_mtime for record, _ in rows)
    if time.time() - asked >= ASK_AGAIN_S:
        for r in waits[:3]:   # GitHub takes no rerun of a run that is too old
            save_wait(f, {"repo": r["repo"], "run": r["run"]})
            if call(gh, ["run", "rerun", r["run"], "-R", r["repo"]])[0] == 0:
                break
    return ""


def missed_nightly(gh: str, repo: str, workflow: int, started: str) -> None:
    """Run the last scheduled run of this workflow again when GitHub never started it. No PR shows it, so
    nothing waits for it, and main is judged by it until the next night."""
    runs = (ask(gh, "api", f"repos/{repo}/actions/workflows/{workflow}/runs?event=schedule&per_page=1") or {}).get("workflow_runs")
    if not runs:
        return
    run = str(runs[0]["id"])
    jobs = jobs_of(gh, repo, run)
    if jobs and all(j["completed_at"] < started and refusal(gh, repo, j) for j in jobs):
        rc, _, err = call(gh, ["run", "rerun", run, "-R", repo])
        print(f"github: starts jobs again; rerun of the missed nightly {run} in {repo}" if rc == 0 else
              f"github: did not take the rerun of the missed nightly {run} in {repo}: {err.decode('utf-8', 'replace').strip()[:200]}")


def rerun() -> int:
    """Run again what GitHub did not start, after it started a newer job of that owner.

    A wait ends when GitHub counts a newer attempt of the run, or when the branch moved on and the
    checks are not on the PR any more. Nothing else ends it, no number of tries, no age and no guess:
    each of the three was once a rerun that nobody sent and nobody missed.
    """
    gh, evidence, waiting, rows, unread = real_gh(), {}, Counter(), [], []
    for f in sorted((STATE / "not-started").glob("*.json")):
        try:
            run, attempt = map(int, f.stem.split("-"))
            r = json.loads(f.read_text())
            tries = r.get("tries", 0)
            if not all(isinstance(r[k], str) and r[k] for k in ("repo", "branch", "head", "at")):
                raise ValueError("a field is empty")
            # Three ticks in a row, then once an hour. Every try writes the record, so its age is the pause.
            if tries < 3 or f.stat().st_mtime < time.time() - 3600:
                rows.append((f, {**r, "run": str(run), "attempt": attempt, "tries": tries}))
        except (OSError, ValueError, LookupError, TypeError, AttributeError):
            unread.append(f.name)
    if unread:
        say_once("", "unread", f"github: could not read {len(unread)} waiting records in {STATE}/not-started, so their "
                 f"runs are not run again; left in place: {', '.join(unread)}")
    for repo in sorted({r["repo"] for _, r in rows}):
        since = min(r["at"] for _, r in rows if r["repo"] == repo)
        runs = (ask(gh, "api", f"repos/{repo}/actions/runs?per_page=30&created=%3E{since}") or {}).get("workflow_runs") or []
        for run in [r for r in runs if r.get("status") == "completed"][:5]:
            if any(j.get("steps") for j in jobs_of(gh, repo, run["id"])):
                owner = repo.split("/")[0]
                evidence[owner] = max(evidence.get(owner, ""), run["created_at"])
                break
    owners, nightlies = {}, set()
    for f, r in rows:
        owners.setdefault(r["repo"].split("/")[0], []).append((f, r))
    for owner, waits in owners.items():
        if evidence.get(owner, "") <= max(r["at"] for _, r in waits):
            evidence[owner] = max(evidence.get(owner, ""), ask_again(gh, owner, waits))
    for f, r in [row for waits in owners.values() for row in waits]:
        repo, branch = r["repo"], r["branch"]
        if not evidence.get(repo.split("/")[0], "") > r["at"]:
            waiting[repo] += 1
            continue
        run = ask(gh, "api", f"repos/{repo}/actions/runs/{r['run']}") or {}
        attempt = run.get("run_attempt")
        if run.get("workflow_id"):
            nightlies.add((repo, run["workflow_id"]))
        head = (ask(gh, "api", f"repos/{repo}/commits/{quote(branch)}") or {}).get("sha")
        if (attempt and attempt > r["attempt"]) or (head and head != r["head"]):
            f.unlink()
            continue
        if not (attempt and head):   # no answer is not "the branch moved on"
            waiting[repo] += 1
            continue
        # Counted before it is sent. Whether it worked is read from GitHub at the next tick, so a tick
        # that dies here, or an error on a rerun that GitHub did take, changes nothing.
        save_wait(f, {**{k: v for k, v in r.items() if k not in ("run", "attempt")}, "tries": r["tries"] + 1})
        rc, _, err = call(gh, ["run", "rerun", r["run"], "-R", repo])
        if rc:
            say_once(repo, "refused", f"github: starts jobs again, but did not take the rerun of {repo} run {r['run']} on {branch}: "
                     f"{err.decode('utf-8', 'replace').strip()[:200]}; tried again three ticks in a row, then every hour")
        else:
            print(f"github: starts jobs again; rerun of {repo} run {r['run']} on {branch}")
    for repo, workflow in sorted(nightlies):
        missed_nightly(gh, repo, workflow, evidence[repo.split("/")[0]])
    for repo, n in waiting.items():
        say_once(repo, "said", f"github: did not start the jobs of {n} runs in {repo}; their checks read as not run yet, "
                 "nothing is spent on them, and they run again when GitHub starts jobs there")
    return 0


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
    if resource == "graphql":   # whatever the exit code: `gh pr checks` has one for a failed check
        out = settle(gh, args, out)
    sys.stdout.buffer.write(out)
    sys.stdout.flush()
    sys.stderr.buffer.write(err)
    return rc


def report() -> int:
    since, calls, no = time.time() - 3600, Counter(), 0
    # The folder a call ran in is part of a saved answer's name, so every worktree adds its own.
    # A wait (*.json there) has no age at which it ends: only GitHub's answer ends it, in rerun().
    for f in [*STATE.glob("calls-*.tsv"), *(f for d in ("etag", "jobs", "not-started") for f in STATE.glob(d + "/*"))]:
        try:
            if f.match("not-started/*.json"):
                continue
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
    own = {"--report": report, "--rerun": rerun}.get(sys.argv[1] if len(sys.argv) == 2 else "")
    sys.exit(own() if own else read(sys.argv[1:]))
