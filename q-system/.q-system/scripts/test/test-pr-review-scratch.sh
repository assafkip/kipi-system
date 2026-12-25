#!/bin/bash
# The reviewer's engine runs in a scratch $TMPDIR this script owns and deletes,
# any worktree the engine cuts is removed with it, and the claude engine cannot
# `git clone`. Scar: 2026-10-01, the Opus fallback left a 1.4G worktree and a 1.8G
# full clone in /tmp across cole-gtm PR #16 rounds and filled the disk
# mid-review. Drives the REAL functions, sliced out of pr-review-agent.sh,
# against a stub claude on a sealed PATH.
set -uo pipefail
# This suite stubs `claude` as the runner, so it asks for the Claude seat out loud;
# without it the build and review route (RULE-2026-12-19-ROUTE, ASK-7393) would send
# the run to fleet-run.sh and Bedrock. model_route.py reads this.
export KIPI_ROUTE_SEAT=claude
# NOT A BILLING TEST (ASK-4311). This suite stubs `claude` on PATH and tests its
# own subject, so its runs take the plan path: KIPI_FLEET_API_KEYS=0 makes the
# worker, the reviewer and the dispatcher call `env -u ANTHROPIC_API_KEY claude`
# exactly as before the fleet door. The door has its own suites
# (test_fleet_api_credit.py, test-dispatch-api-key-gate.sh, test-worker-usage-brake.sh).
export KIPI_FLEET_API_KEYS=0
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
AGENT="${PR_REVIEW_SCRATCH_AGENT:-$HERE/../pr-review-agent.sh}"
T="$(mktemp -d)"
fail=0
check() { if eval "$2"; then echo "PASS $1"; else echo "FAIL $1"; fail=1; fi; }

# The sweep every start of the script runs, then the scratch block through the end of run_engine.
sed -n '/^# scratch-sweep-begin$/,/^# scratch-sweep-end$/p' "$AGENT" > "$T/slice.sh"
check "the sweep stands before the first read of GitHub, so no exit after it can skip it" \
  '[ "$(grep -n "^# scratch-sweep-end$" "$AGENT" | cut -d: -f1)" -lt "$(grep -n "^read_meta()" "$AGENT" | cut -d: -f1)" ]'
awk '/^REVIEW_SCRATCH=""$/{on=1} on{print} on && /^}$/ && seen_engine{exit} /^run_engine\(\)/{seen_engine=1}' \
  "$AGENT" >> "$T/slice.sh"
check "slice holds the scratch block and run_engine" \
  'grep -q "^run_engine()" "$T/slice.sh" && grep -q "review_scratch_cleanup" "$T/slice.sh"'

mkdir -p "$T/bin" "$T/home" "$T/repo"
git -C "$T/repo" init -q
git -C "$T/repo" -c user.name=t -c user.email=t@example.invalid commit -q --allow-empty -m init
SHA="$(git -C "$T/repo" rev-parse HEAD)"
# A worktree that exists BEFORE the run (another reviewer's, attached): must survive.
git -C "$T/repo" worktree add -q -b other "$T/bystander" HEAD
# Scratch a SIGKILLed run left behind 13 hours ago: must be reaped.
BASE="$T/home/.config/kipi/review-scratch"
mkdir -p "$BASE/run.stale"
# GNU date first (CI is ubuntu), BSD second (macOS): `-v-13H` alone left the dir
# fresh on Linux, so the reap check went red only in CI (PR #495 validate).
stale_ts="$(date -d '13 hours ago' +%Y%m%d%H%M 2>/dev/null || date -v-13H +%Y%m%d%H%M)"
touch -t "$stale_ts" "$BASE/run.stale"
[ -n "$(find "$BASE/run.stale" -maxdepth 0 -mmin +720)" ] || { echo "FAIL setup: run.stale is not 12h old"; exit 1; }

# ASK-7790: a dead run's marker is its process number. Dead numbers go at once,
# even when fresh; a live owner keeps an old folder; a reused number does not.
bash -c 'exit 0' &
dead_pid=$!
wait "$dead_pid" 2>/dev/null || true
if kill -0 "$dead_pid" 2>/dev/null; then echo "FAIL setup: dead_pid is still running"; exit 1; fi
for d in run.dead ctx.dead; do
  mkdir -p "$BASE/$d"
  printf '%s\n' "$dead_pid" > "$BASE/$d/.review-pid"
done
mkdir -p "$BASE/run.alive"
printf '%s\n' "$$" > "$BASE/run.alive/.review-pid"
touch -t "$stale_ts" "$BASE/run.alive"
mkdir -p "$BASE/run.reused"
printf '%s\n' "$$" > "$BASE/run.reused/.review-pid"
touch -t 202001010000 "$BASE/run.reused/.review-pid"
# A killed run whose parent has not collected it still answers kill -0.
python3 -c 'import os, sys, time
pid = os.fork()
if pid == 0:
    os._exit(0)
open(sys.argv[1], "w").write("%d\n" % pid)
time.sleep(600)' "$T/zombie.pid" &
zombie_parent=$!
for _ in $(seq 1 100); do
  [ -s "$T/zombie.pid" ] && case "$(ps -o stat= -p "$(cat "$T/zombie.pid")")" in *Z*) break ;; esac
  sleep 0.1
done
zombie_pid="$(cat "$T/zombie.pid")"
case "$(ps -o stat= -p "$zombie_pid")" in *Z*) ;; *) echo "FAIL setup: $zombie_pid is no uncollected process"; fail=1 ;; esac
mkdir -p "$BASE/run.zombie"
printf '%s\n' "$zombie_pid" > "$BASE/run.zombie/.review-pid"
mkdir -p "$BASE/run.word"
printf 'x\n' > "$BASE/run.word/.review-pid"

cat > "$T/bin/claude" <<'EOF'
#!/bin/bash
printf '%s\n' "$@" > "$STUB_ARGV"
printf '%s\n' "$TMPDIR" > "$STUB_TMPDIR"
printf '%s\n' "${CLAUDE_CODE_TMPDIR:-unset}" > "$STUB_TMPDIR.cli"
cat "$TMPDIR/.review-pid" > "$STUB_REVIEW_PID_COPY" 2>/dev/null || true
head -c 1024 /dev/zero > "$TMPDIR/repro-copy"
# The scar's shape: a mutable copy cut OUTSIDE $TMPDIR.
git -C "$STUB_REPO" worktree add -q --detach "$STUB_OUTSIDE" HEAD
# Round 2: a copy on a BRANCH (not detached at the head) is still the engine's.
git -C "$STUB_REPO" worktree add -q -b engine-branch "$STUB_OUTSIDE-branch" HEAD
# Round 3: a concurrent review's copy in ITS scratch dir, under the same base.
mkdir -p "$STUB_SCRATCH_BASE/run.concurrent"
git -C "$STUB_REPO" worktree add -q --detach "$STUB_SCRATCH_BASE/run.concurrent/copy" HEAD
# This run's own copy, the way the prompt says to cut it.
git -C "$STUB_REPO" worktree add -q --detach "$TMPDIR/copy" HEAD
# A concurrent reviewer's tree appearing mid-run: never the engine's to remove.
git -C "$STUB_REPO" worktree add -q --detach "$STUB_REVIEW_TREES/other__pr-9" HEAD
mkdir -p "$TMPDIR/mode000"
printf 'locked\n' > "$TMPDIR/mode000/file"
# A folder in a shut folder, and a hard link to a file that lives elsewhere.
mkdir -p "$TMPDIR/mode000/inner"; printf 'x\n' > "$TMPDIR/mode000/inner/file"
ln "$STUB_ELSEWHERE" "$TMPDIR/mode000/inner/link"
chmod 000 "$TMPDIR/mode000/inner" "$TMPDIR/mode000"
printf '%s\n' "$TMPDIR/mode000" > "$STUB_MODE000"
echo "FINDINGS:"; echo "END FINDINGS"
EOF
chmod +x "$T/bin/claude"
for tool in bash env git mkdir mktemp rm head printf cat awk cut grep find du chmod ln python3 ps; do
  ln -s "$(command -v "$tool")" "$T/bin/$tool"
done

drive() {   # drive <slice-prelude>
  cat > "$T/drive.sh" <<EOF
release_wt_lock() { :; }
run_bounded() { shift; "\$@"; }
REVIEW_REPO="$T/repo"; REVIEW_ROOT="$T/repo"; HEAD_SHA="$SHA"
CLAUDE_MODEL=m; CODEX_MODEL=m; TIMEOUT_SECONDS=5; PROMPT="the-prompt"
# The slice starts below the reviewer's FLEET_CLAUDE resolution (ASK-4311), so
# the prelude sets the value that resolution gives with KIPI_FLEET_API_KEYS=0.
FLEET_CLAUDE="env -u ANTHROPIC_API_KEY claude"
SCRIPT_DIR="$HERE/.."
printf '%s\n' "\$\$" > "$T/script.pid"
$1
source "$T/slice.sh"
run_engine claude "$T/out.txt"
EOF
  HOME="$T/home" PATH="$T/bin" STUB_ARGV="$T/argv" STUB_TMPDIR="$T/tmpdir" \
    STUB_REVIEW_PID_COPY="$T/review-pid.seen" STUB_MODE000="$T/mode000-made" \
    STUB_ELSEWHERE="$T/elsewhere" \
    STUB_REPO="$T/repo" STUB_OUTSIDE="$T/outside-copy" \
    STUB_REVIEW_TREES="$T/home/.config/kipi/review-trees" STUB_SCRATCH_BASE="$BASE" "$T/bin/bash" "$T/drive.sh" 2> "$T/stderr"
}
printf 'read only\n' > "$T/elsewhere"; chmod 400 "$T/elsewhere"
drive ""
echo "drive rc=$?"
check "a killed run that nobody collected does not keep its folder" '[ ! -e "$BASE/run.zombie" ]'
kill "$zombie_parent" 2>/dev/null; wait "$zombie_parent" 2>/dev/null

scratch="$(cat "$T/tmpdir" 2>/dev/null)"
check "engine ran with a scratch TMPDIR under the scratch base" \
  '[[ "$scratch" == "$BASE/run."* ]]'
check "scratch dir is gone after the run" '[ -n "$scratch" ] && [ ! -e "$scratch" ]'
# Round 4 cap: a worktree outside our own dir is never removed (its owner
# cannot be proven: verify.sh's snapshot lives in a temp root too). Reported.
check "a worktree outside TMPDIR survives and is warned about" \
  '[ -d "$T/outside-copy" ] && grep -q "WARN: a worktree appeared at .*outside-copy " "$T/stderr"'
check "a branch worktree outside TMPDIR survives and is warned about" \
  '[ -d "$T/outside-copy-branch" ] && grep -q "outside-copy-branch" "$T/stderr"'
check "nothing in our own scratch or review-trees is warned about" \
  '! grep -q -e run.concurrent -e review-trees "$T/stderr"'
check "a concurrent run's scratch copy survives" \
  '[ -d "$BASE/run.concurrent/copy" ] && git -C "$T/repo" worktree list | grep -q run.concurrent'
check "this run's own TMPDIR copy is unregistered" \
  '! git -C "$T/repo" worktree list | grep -qF "$scratch/copy"'
check "a review tree that appears mid-run survives" \
  '[ -d "$T/home/.config/kipi/review-trees/other__pr-9" ]'
check "a worktree that predates the run survives" \
  '[ -d "$T/bystander" ] && git -C "$T/repo" worktree list | grep -q bystander'
check "stale scratch from a killed run is reaped" '[ ! -e "$BASE/run.stale" ]'
check "a dead run's fresh run and ctx dirs are reaped" \
  '[ ! -e "$BASE/run.dead" ] && [ ! -e "$BASE/ctx.dead" ]'
check "a live owner's old scratch dir is kept" \
  '[ -d "$BASE/run.alive" ] && [ -f "$BASE/run.alive/.review-pid" ]'
check "a reused process number is not the owner" '[ ! -e "$BASE/run.reused" ]'
check "a non-numeric pid keeps the 12-hour rule" '[ -d "$BASE/run.word" ]'
check "the mode-000 fixture was made" '[ -s "$T/mode000-made" ]'
check "a mode-000 folder made by the engine is removed" \
  '[ -n "$scratch" ] && [ ! -e "$scratch/mode000" ]'
check "a file outside keeps its mode" '[ -r "$T/elsewhere" ] && [ ! -w "$T/elsewhere" ]'
check "the engine saw the script's pid in .review-pid" \
  'cmp -s "$T/script.pid" "$T/review-pid.seen"'
check "the CLI's own scratchpad sits in the same folder" 'cmp -s "$T/tmpdir" "$T/tmpdir.cli"'
check "claude cannot git clone" 'grep -qx "Bash(git clone:\*)" "$T/argv"'
check "the prompt precedes the variadic flag" \
  '[ "$(grep -n -x "the-prompt" "$T/argv" | cut -d: -f1)" -lt "$(grep -n -x -- "--disallowedTools" "$T/argv" | cut -d: -f1)" ]'

# A scratch dir that cannot be made refuses with exit 4, never "codex is down".
: > "$T/argv"
drive "KIPI_REVIEW_SCRATCH_BASE=/dev/null/no-such-dir"
rc=$?
check "an unmakeable scratch dir refuses with exit 4" '[ "$rc" = 4 ]'
check "and no engine ran" '[ ! -s "$T/argv" ]'

# One line removed or broken per mutant; the same checks must go red on each.
if [ -z "${PR_REVIEW_SCRATCH_MUTANT:-}" ]; then
  mutant() {   # mutant <label> <kind>
    local label="$1" kind="$2" m="$T/mutant-$2.sh" out="$T/mutant-$2.out"
    if ! python3 - "$AGENT" "$m" "$kind" <<'PY'
import sys
from pathlib import Path
src = Path(sys.argv[1]).read_text()
kind = sys.argv[3]
anchors = {
    "run-pid": (
        "    printf '%s\\n' \"$$\" > \"$REVIEW_SCRATCH/.review-pid\" 2>/dev/null || true\n",
        "    : # mutant: no run marker\n",
    ),
    "dead-remove": (
        "      else\n        drop_scratch \"$_old\"\n      fi\n      continue\n",
        "      else\n        : # mutant: dead owner kept\n      fi\n      continue\n",
    ),
    "started-after": (
        "        if python3 \"$SCRIPT_DIR/linear-claim.py\" started-after \"$_scratch_pid\" \"$_old/.review-pid\" 2>/dev/null; then\n",
        "        if false; then\n",
    ),
    "zombie": (
        "  case \"$(ps -o stat= -p \"$1\" 2>/dev/null)\" in *Z*) return 1 ;; esac\n",
        "",
    ),
    "chmod": (
        "    find \"$1\" -type d ! -perm -700 -exec chmod u+rwx {} \\; 2>/dev/null || true\n",
        "    : # mutant: no chmod\n",
    ),
    "word": (
        "    ''|*[!0-9]*) ;;\n",
        "    '') ;;\n",
    ),
}
old, new = anchors[kind]
if src.count(old) != 1:
    raise SystemExit("mutant anchor for %s occurs %d times" % (kind, src.count(old)))
Path(sys.argv[2]).write_text(src.replace(old, new))
PY
    then
      echo "FAIL mutant setup: $label"; fail=1; return
    fi
    if PR_REVIEW_SCRATCH_AGENT="$m" PR_REVIEW_SCRATCH_MUTANT=1 \
         bash "${BASH_SOURCE[0]}" > "$out" 2>&1; then
      echo "FAIL mutant survived: $label"; fail=1
    elif grep -q '^FAIL ' "$out"; then
      echo "PASS mutant killed: $label"
    else
      echo "FAIL mutant reached no red check: $label"; fail=1
    fi
  }
  mutant "no .review-pid written in run_engine" run-pid
  mutant "dead-number removal removed" dead-remove
  mutant "started-after question removed" started-after
  mutant "uncollected-process question removed" zombie
  mutant "chmod removed" chmod
  mutant "a word counted as a dead number" word
fi

command chmod -R u+rwx "$T" 2>/dev/null || true
command rm -rf -- "$T"
exit "$fail"
