#!/usr/bin/env bash
# wait-guard.sh <blocker> [waiter-ticket]: call this BEFORE you start waiting (ASK-4306).
# wait-guard.sh <blocker> [waiter-ticket] -- <job...>          and it starts the job for you
# wait-guard.sh --then "<command with a script>" -- <job...>   and that script goes on after it
#
# Rule-ID: RULE-2026-11-09-B
# Exit 0 means a consumer will act on the blocker inside 24 hours and prints it. Any other
# exit means DO NOT WAIT, and no job was started: 1 = nothing picks it up, 2 = the check could
# not look (fail closed, a wait nobody verified is not a wait), 64 = bad argument.
#
# WHY A WRAPPER: wait-has-consumer.py was only reachable through lane-mark.py hold, and
# nothing called that (PR #712 review, rounds 1 to 3). The watchers that actually wait
# are shell, so the first caller is shell: `wait-guard.sh ASK-4195 || exit 1`.
#
# WHY IT STARTS THE JOB (ASK-3829): a job in the harness's own background holds the agent that
# started it, so two agents spent about 200,000 tokens each on looking at one (2026-12-30). Here
# the job has a session of its own and the agent may end. The next step gets JOB_RC and JOB_LOG;
# when it fails, or a job with a consumer does, slack-notify.sh says so: nobody is left who would see it.
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
usage() {
  echo "usage: wait-guard.sh <ASK-id | owner/repo#N> [waiter ASK-id] [-- <job...>]" >&2
  echo "       wait-guard.sh --then \"<command>\" -- <job...>" >&2
  exit 64
}
[ "$#" -ge 1 ] || usage

next=""
consumer=""
has_next=0
if [ "$1" = "--then" ]; then
  [ "$#" -ge 4 ] && [ "$3" = "--" ] || usage
  next="$2"
  has_next=1
  shift 3
else
  ref="$1"
  shift
  waiter=""
  if [ "$#" -gt 0 ] && [ "$1" != "--" ]; then
    waiter="$1"
    shift
  fi
  started=0
  if [ "$#" -gt 0 ]; then
    [ "$1" = "--" ] || usage
    shift
    [ "$#" -gt 0 ] || usage
    started=1
  fi
  if [ -n "$waiter" ]; then
    out="$(python3 "$HERE/wait-has-consumer.py" "$ref" --waiter "$waiter" 2>&1)"
  else
    out="$(python3 "$HERE/wait-has-consumer.py" "$ref" 2>&1)"
  fi
  rc=$?
  if [ "$rc" -ne 0 ]; then
    echo "wait-guard: DO NOT WAIT on $ref (exit $rc): $out" >&2
    exit "$rc"
  fi
  if [ "$started" -eq 0 ]; then
    echo "wait-guard: OK to wait on $ref: $out"
    exit 0
  fi
  consumer="$out"
fi
[ "$#" -gt 0 ] || usage

# Python owns validation and detachment: the job's argv never makes a trip through a shell string.
python3 - "$HERE" "$has_next" "$next" "$consumer" "$@" <<'PY'
import os
import shlex
import subprocess
import sys
import tempfile

here, has_next, next_command, consumer = sys.argv[1:5]
job = sys.argv[5:]
if has_next == "1":
    try:
        words = shlex.split(next_command)
    except ValueError as exc:
        words = []
        reason = str(exc)
    else:
        reason = "name an existing .py or .sh file in the command"
    if not any(w.endswith((".py", ".sh")) and os.path.isfile(w) for w in words):
        sys.stderr.write("wait-guard: DO NOT WAIT: invalid --then command: %s\n" % reason)
        sys.exit(1)

state = os.environ.get("KIPI_STATE_DIR") or os.path.join(os.environ.get("HOME", ""), ".local/state/kipi")
log_dir = os.path.abspath(os.path.join(state, "wait-guard"))
os.makedirs(log_dir, exist_ok=True)
fd, log_path = tempfile.mkstemp(prefix="job-", suffix=".log", dir=log_dir)
os.close(fd)

# This small monitor, not the caller, waits; the job and its next step share one log.
monitor = r'''
import os, shlex, subprocess, sys
here, path, next_command, job = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4:]
with open(path, "a") as log:
    try:
        rc = subprocess.call(job, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
    except OSError as exc:
        print("wait-guard: could not start job: %s" % exc, file=log)
        rc = 127
    log.write("wait-guard: job ended rc=%d\n" % rc)
    log.flush()
    words = job
    if next_command:
        env = dict(os.environ, JOB_RC=str(rc), JOB_LOG=path)
        words = shlex.split(next_command)
        rc = subprocess.call(["bash", "-c", next_command], stdin=subprocess.DEVNULL,
                             stdout=log, stderr=subprocess.STDOUT, env=env)
    if rc:   # the last thing that ran: the next step, or a job whose consumer never sees its exit code
        # By name alone: alert-to-linear.py takes paths and file names out, and two scripts were one ticket (PR 1965).
        name = os.path.basename(next((w for w in words if w.endswith((".py", ".sh"))), words[0])).split(".")[0]
        told = shlex.split(os.environ.get("KIPI_NOTIFY") or "") or ["bash", os.path.join(here, "slack-notify.sh")]
        subprocess.call(told + ["wait-guard: %s exited %d and nobody waits for it. Log: %s" % (name, rc, path)],
                        stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
'''
try:
    with open(log_path, "a") as output:
        subprocess.Popen([sys.executable, "-c", monitor, here, log_path, next_command] + job,
                         stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT,
                         start_new_session=True)
except OSError as exc:
    os.unlink(log_path)
    sys.stderr.write("wait-guard: DO NOT WAIT: could not detach job: %s\n" % exc)
    sys.exit(1)
print("wait-guard: job: " + " ".join(shlex.quote(w) for w in job))
print("wait-guard: log: " + log_path)
print("wait-guard: next step: " + (next_command if has_next == "1" else consumer))
print("You may end your turn.")
PY
