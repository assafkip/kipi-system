#!/usr/bin/env python3
"""ASK-7416: a signal-killed review is a signal, and a timeout names its own expiry.

Incident finding for the ticket: the retained PR #956 log starts the reviewer at
2026-12-19T20:11:41Z with a 2400s bound and reports SIGTERM/143 at 20:51:46Z.
That matches run_bounded's 2400s timer plus its 5s grace period, strongly
supporting a self-inflicted timeout. The retained .no-verdict artifact is empty.
The old watchdog logged no sender evidence; this patch makes its expiry explicit.
"""

from __future__ import annotations

import importlib.util
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent
SUBJECT = Path(os.environ.get("KIPI_PR_OWNER_PATH") or SCRIPTS / "pr-owner.py")
AGENT = Path(os.environ.get("KIPI_REVIEW_AGENT_PATH") or SCRIPTS / "pr-review-agent.sh")

FAILS: list[str] = []


def check(name, got, want):
    ok = got == want
    print(f"  {'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f": got {got!r}, want {want!r}"))
    if not ok:
        FAILS.append(name)


TMP = Path(tempfile.mkdtemp(prefix="ask-7416-signal-"))
os.environ["KIPI_PR_OWNER_STATE"] = str(TMP / "state" / "state.json")
os.environ["KIPI_STATE_DIR"] = str(TMP / "worker")

spec = importlib.util.spec_from_file_location("pr_owner_signal", SUBJECT)
po = importlib.util.module_from_spec(spec)
spec.loader.exec_module(po)
po.read_ticket = lambda _ident: None

NOW = po.iso_s("2026-12-20T12:00:00Z")
PR = {"slug": "assafkip/ASK_AI_consultant", "number": 956, "path": str(TMP),
      "url": "https://github.com/assafkip/ASK_AI_consultant/pull/956",
      "branch": "feat/x", "title": "feat: x", "head": "126543a7" + "0" * 32}
D = {"action": "review", "reason": "CI green, no reviewer verdict at this head"}
TAIL = ("2026-12-19T20:51:41Z run_bounded: 2400s timeout expired; sending SIGTERM to pid 45186 "
        "2026-12-19T20:51:46Z no verdict this run, so no round spent; partial output kept at "
        "/Users/assafkipnis/.config/kipi/pr-reviews/review.md.no-verdict")

real_run_logged = po.run_logged
try:
    po.run_logged = lambda argv, log, timeout=2700: (143, TAIL)
    got = po.act(PR, D, {}, NOW)
finally:
    po.run_logged = real_run_logged

ok, what, write = got if isinstance(got, tuple) else (None, str(got), None)
check("signal-terminated review gets its own write kind", write, "review-signal")
check("signal termination names the number and SIGTERM", "review process terminated by signal 15 (SIGTERM)" in what, True)
check("the self-inflicted timeout value rides in the reason", "2400s" in what, True)
alert = po.held_text(PR, D, what, write)
check("a signal death is not called a failed pr-owner write",
      "a write of pr-owner's own did not take" in alert, False)
check("the alert carries the signal", "SIGTERM" in alert, True)
check("the reason has no empty leading fragment", ":  this run" in alert, False)

try:
    po.run_logged = lambda argv, log, timeout=2700: (1, "reviewer crashed")
    got = po.act(PR, D, {}, NOW)
finally:
    po.run_logged = real_run_logged

ok, what, write = got if isinstance(got, tuple) else (None, str(got), None)
check("an ordinary review failure keeps the existing write kind", write, "review")
alert = po.held_text(PR, D, what, write)
check("an ordinary review failure keeps the existing write wording",
      "a write of pr-owner's own did not take (review):" in alert, True)

try:
    po.run_logged = lambda argv, log, timeout=2700: (1, "")
    got = po.act(PR, D, {}, NOW)
finally:
    po.run_logged = real_run_logged

ok, what, write = got if isinstance(got, tuple) else (None, str(got), None)
check("an ordinary failure with an empty log is still a review write", write, "review")
check("an ordinary failure with an empty log has no dangling separator", what.endswith(": "), False)
alert = po.held_text(PR, D, what, write)
check("an ordinary failure with an empty log has no empty alert clause", ": ." in alert, False)

try:
    po.run_logged = lambda argv, log, timeout=2700: (9, "")
    got = po.act(PR, D, {}, NOW)
finally:
    po.run_logged = real_run_logged

ok, what, write = got if isinstance(got, tuple) else (None, str(got), None)
check("a machine-condition exit with an empty log has no dangling separator", what.endswith(": "), False)
alert = po.held_text(PR, D, what, write)
check("a machine-condition exit with an empty log has no empty alert clause", ": ." in alert, False)

last = ("2026-12-19T20:51:46Z no verdict this run, so no round spent; partial output kept at "
        "/Users/assafkipnis/.config/kipi/pr-reviews/assafkip_ASK_AI_consultant__pr-956-20261219-121113.md.no-verdict")
tail_log = TMP / "tail.log"
rc, tail = po.run_logged(["bash", "-c", 'printf "%s\\n" "$1"', "_", last], tail_log, timeout=10)
check("the log tail fixture ran", rc, 0)
check("the tail is the whole final line, not a mid-sentence 160-byte slice", tail, last)

fn = TMP / "run_bounded.sh"
extracted = subprocess.run(
    ["awk", r"/^run_bounded\(\) \{/{on=1} on{print} on && /^\}/{exit}", str(AGENT)],
    capture_output=True, text=True, timeout=10)
fn.write_text((SCRIPTS / "env-failure-lib.sh").read_text() + extracted.stdout)  # end_run lives there
check("run_bounded was extracted from the shipping script", "run_bounded() {" in extracted.stdout, True)
run = subprocess.run(
    ["bash", "-c", f'. "{fn}"; run_bounded 1 sleep 30; echo rc=$?'],
    capture_output=True, text=True, timeout=15)
bounded_out = run.stdout + run.stderr
check("the timeout still terminates the child", re.search(r"rc=[1-9][0-9]*", bounded_out) is not None, True)
check("the watchdog logs its own expiry and the configured value",
      "run_bounded: 1s timeout expired" in bounded_out, True)

retire_fn = TMP / "retire.sh"
retire = subprocess.run(
    ["awk", r"/^retire_unverdicted_review\(\) \{/{on=1} on{print} on && /^\}/{exit}", str(AGENT)],
    capture_output=True, text=True, timeout=10)
retire_fn.write_text(retire.stdout)
review = TMP / "review.md"
review.write_text("partial review")
retired = subprocess.run(
    ["bash", "-c", f'TS() {{ date -u +%Y-%m-%dT%H:%M:%SZ; }}; REVIEW="{review}"; . "{retire_fn}"; retire_unverdicted_review'],
    capture_output=True, text=True, timeout=10)
check("a killed review's partial output is retained", Path(str(review) + ".no-verdict").read_text(), "partial review")
check("the retained output leaves the round unspent",
      "no verdict this run, so no round spent" in retired.stdout + retired.stderr, True)

# Exercise the real watchdog, retirement, log capture and alert together. All
# processes and artifacts are disposable; no GitHub or Linear writes can run.
integrated = TMP / "integrated"
integrated.mkdir()
partial = integrated / "review.md"
driver = integrated / "review.sh"
driver.write_text(f'''#!/usr/bin/env bash
TS() {{ date -u +%Y-%m-%dT%H:%M:%SZ; }}
source "{fn}"
source "{retire_fn}"
REVIEW="{partial}"
run_bounded 1 bash -c 'echo partial review > "$1"; exec sleep 30' _ "$REVIEW"
rc=$?
retire_unverdicted_review
exit "$rc"
''')
writes = []
real_gh_write = po.gh_write
try:
    po.gh_write = lambda *args, **kwargs: writes.append(args) or (0, "", "")
    po.run_logged = lambda argv, log, timeout=2700: real_run_logged(
        ["bash", str(driver)], log, timeout=15)
    ok, what, write = po.act(PR, D, {}, NOW)
finally:
    po.run_logged = real_run_logged
    po.gh_write = real_gh_write
alert = po.held_text(PR, D, what, write)
check("real timeout is reported as SIGTERM", "signal 15 (SIGTERM)" in alert, True)
check("real timeout value survives log capture", "run_bounded: 1s timeout expired" in alert, True)
check("real signal alert is not a write failure", "a write of pr-owner's own did not take" in alert, False)
check("real signal retains the partial", Path(str(partial) + ".no-verdict").read_text(), "partial review\n")
check("no round-counted markdown remains", list(integrated.glob("*.md")), [])
check("no verdict record is written", list(integrated.glob("*.json")), [])
check("signal handling does not close the PR or perform a GitHub write", writes, [])

for code in (-15, 137, 255):
    try:
        po.run_logged = lambda argv, log, timeout=2700: (code, "")
        ok, what, write = po.act(PR, D, {}, NOW)
    finally:
        po.run_logged = real_run_logged
    check(f"signal exit {code} with an empty log is classified", write, "review-signal")
    check(f"signal exit {code} has no dangling reason separator", what.endswith(": "), False)

print(f"PASS: {len(FAILS) == 0}  FAILURES: {len(FAILS)}")
sys.exit(1 if FAILS else 0)
