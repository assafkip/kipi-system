#!/usr/bin/env bash
# converge.sh removes the worker's tree when a run ends with nothing to lose (ASK-7790).
#
# Founder, 2026-12-21: "I don't think any work tree anywhere should be untouched
# forever." linear-worker.sh cut every tree with `git worktree add` and nothing
# removed one, so all of them waited on worktree-reaper.py. converge.sh now runs
# drop_finished_tree on EXIT, after the receipt step.
#
# RED on main: converge.sh has no drop_finished_tree, so the clean pushed tree
# survives the run and the first check fails.
#
# Real git (a bare origin, a clone as KIPI_TARGET_REPO, the worker's tree cut by
# `git worktree add`), a fake worker and a fake gh. Everything under mktemp.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
CONV="${KIPI_CONVERGE_PATH:-$ROOT/q-system/.q-system/scripts/converge.sh}"
PASS=0
fail() { echo "FAIL: $1" >&2; exit 1; }
ok()   { PASS=$((PASS + 1)); echo "  ok: $1"; }

WORK="$(mktemp -d)"
trap 'chmod -R u+w "$WORK" 2>/dev/null; find "$WORK" -mindepth 1 -maxdepth 1 -exec rm -r {} + 2>/dev/null; rmdir "$WORK" 2>/dev/null' EXIT
mkdir -p "$WORK/bin" "$WORK/state/pr-reviews"
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1

git init -q -b main "$WORK/seed"
echo a > "$WORK/seed/a.txt"
git -C "$WORK/seed" add a.txt && git -C "$WORK/seed" commit -qm base
git clone -q --bare "$WORK/seed" "$WORK/origin.git"
git clone -q "$WORK/origin.git" "$WORK/primary"

cat > "$WORK/bin/gh" <<'EOF'
#!/usr/bin/env bash
case "${1:-} ${2:-}" in
  "pr list") cat "$FAKE_PR_FILE" 2>/dev/null ;;
  "pr view") cat "$FAKE_SHA_FILE" 2>/dev/null ;;
esac
exit 0
EOF
chmod +x "$WORK/bin/gh"

# The worker: cut the tree the way linear-worker.sh does, commit, push unless
# told not to, leave a file behind if told to, then write an APPROVE record.
cat > "$WORK/bin/worker" <<'EOF'
#!/usr/bin/env bash
TREE="$KIPI_STATE_DIR/worktrees/ask-t7790"
BR="sana/ask-t7790"
[ -d "$TREE" ] || git -C "$KIPI_TARGET_REPO" worktree add -q -B "$BR" "$TREE" origin/main
echo "work $RANDOM" > "$TREE/w.txt"
git -C "$TREE" add w.txt && git -C "$TREE" commit -qm work
[ "${FAKE_PUSH:-1}" = 1 ] && git -C "$TREE" push -q origin "$BR"
[ "${FAKE_DIRTY:-0}" = 1 ] && echo unsaved > "$TREE/notes.md"
git -C "$TREE" rev-parse HEAD > "$FAKE_SHA_FILE"
PR="$(cat "$FAKE_PR_FILE")"
python3 -c "
import json,sys
json.dump({'pr':int(sys.argv[1]),'issue':'ASK-T7790','verdict':'APPROVE','review':'x','ts':'t'},
          open(sys.argv[2],'w'))" "$PR" "$KIPI_STATE_DIR/pr-reviews/pr-$PR.verdict.json"
exit 0
EOF
chmod +x "$WORK/bin/worker"

export PATH="$WORK/bin:$PATH"
export KIPI_STATE_DIR="$WORK/state" KIPI_CONVERGE_WORKER="$WORK/bin/worker" KIPI_NOTIFY=/usr/bin/true
export KIPI_TARGET_REPO="$WORK/primary" FAKE_PR_FILE="$WORK/pr" FAKE_SHA_FILE="$WORK/sha"
TREE="$WORK/state/worktrees/ask-t7790"

run() {
  echo 701 > "$FAKE_PR_FILE"; : > "$FAKE_SHA_FILE"
  rm -f "$WORK/state/pr-reviews/"*.verdict.json
  set +e
  KIPI_NOTIFY=/usr/bin/true bash "$CONV" --issue ASK-T7790 --max-rounds 1 >"$WORK/out" 2>&1
  RC=$?
  set -e
}

cleanup_tree() {
  [ -d "$TREE" ] && git -C "$WORK/primary" worktree remove --force "$TREE" 2>/dev/null
  git -C "$WORK/primary" worktree prune
}

# 1. clean and pushed: removed, branch kept, and only after the receipt step.
run
[ ! -e "$TREE" ] || fail "a clean tree whose HEAD is on origin/sana/ask-t7790 was left on disk (rc=$RC): $(tail -5 "$WORK/out")"
git -C "$WORK/primary" rev-parse -q --verify sana/ask-t7790 >/dev/null || fail "the branch was deleted with the tree"
grep -q "removed its tree $TREE" "$WORK/out" || fail "no 'removed its tree' line: $(tail -5 "$WORK/out")"
ok "clean, pushed tree -> removed at the end of the run; its branch stays"
r_line="$(grep -n 'receipt' "$WORK/out" | head -1 | cut -d: -f1)"
d_line="$(grep -n 'removed its tree' "$WORK/out" | head -1 | cut -d: -f1)"
[ -n "$r_line" ] || fail "the receipt step printed nothing, so the order cannot be checked: $(cat "$WORK/out")"
[ "$r_line" -lt "$d_line" ] || fail "the tree was removed (line $d_line) before the receipt step (line $r_line)"
ok "the removal comes after the receipt step"

# 2. dirty: kept for the reaper.
cleanup_tree
FAKE_DIRTY=1 run
[ -d "$TREE" ] || fail "a tree with an untracked file was removed"
grep -q "tree kept: $TREE has uncommitted or untracked files" "$WORK/out" || fail "no 'kept: uncommitted' line"
ok "dirty tree -> kept, and the line says the reaper salvages it"

# 3. committed but not pushed: kept.
cleanup_tree
git -C "$WORK/primary" branch -q -D sana/ask-t7790 2>/dev/null
git -C "$WORK/origin.git" update-ref -d refs/heads/sana/ask-t7790 2>/dev/null
git -C "$WORK/primary" update-ref -d refs/remotes/origin/sana/ask-t7790 2>/dev/null
FAKE_PUSH=0 run
[ -d "$TREE" ] || fail "a tree with an unpushed commit was removed"
grep -q "is not origin/sana/ask-t7790" "$WORK/out" || fail "no 'not origin' line: $(tail -3 "$WORK/out")"
ok "unpushed HEAD -> kept"

# 4. a process inside the tree: kept.
cleanup_tree
cat > "$WORK/bin/worker-stay" <<'EOF'
#!/usr/bin/env bash
"$REAL_WORKER"
( cd "$KIPI_STATE_DIR/worktrees/ask-t7790" && exec sleep 900 ) &
echo $! > "$STAYER_PID"
exit 0
EOF
chmod +x "$WORK/bin/worker-stay"
REAL_WORKER="$WORK/bin/worker" STAYER_PID="$WORK/stayer" KIPI_CONVERGE_WORKER="$WORK/bin/worker-stay" run
# It was `sleep 20` and a bare kill. On a loaded machine (2026-12-23, load 280) the sleep
# ended first, kill returned 1 and `set -e` ended this file with no line at all.
kill "$(cat "$WORK/stayer")" 2>/dev/null || fail "the process left the tree before the census: nothing was proved"
[ -d "$TREE" ] || fail "a tree a process was working in was removed"
grep -q "tree kept: a process is working in $TREE" "$WORK/out" || fail "no 'process is working' line: $(tail -3 "$WORK/out")"
ok "a process in the tree -> kept"

# 5. the lsof census cannot answer: kept (fail closed, review #1352).
cleanup_tree
# Fresh branch refs, as in case 3: the fake worker cuts from main, so a push
# onto case 4's branch is not a fast-forward and the remote check would decide first.
git -C "$WORK/primary" update-ref -d refs/heads/sana/ask-t7790 2>/dev/null
git -C "$WORK/origin.git" update-ref -d refs/heads/sana/ask-t7790 2>/dev/null
git -C "$WORK/primary" update-ref -d refs/remotes/origin/sana/ask-t7790 2>/dev/null
mkdir -p "$WORK/badlsof"
# Partial stdout, then a failure: the listing names some other cwd, not the tree.
printf '#!/bin/sh\necho p1\necho n/somewhere/else\nexit 1\n' > "$WORK/badlsof/lsof"; chmod +x "$WORK/badlsof/lsof"
PATH="$WORK/badlsof:$PATH" run
[ -d "$TREE" ] || fail "a tree was removed although the lsof census failed"
grep -q "tree kept: the lsof cwd census failed" "$WORK/out" || fail "no 'census failed' line: $(tail -3 "$WORK/out")"
ok "a failed lsof census, even with partial output -> kept"
cleanup_tree

# ASK-7814: a kept tree with no commit of its own starts from today's main; a tree with
# work in it, or with a file in the way, stays exactly where it was.
cat > "$WORK/bin/lookworker" <<'EOF'
#!/usr/bin/env bash
git -C "$KIPI_STATE_DIR/worktrees/ask-t7814" rev-parse HEAD > "$SEEN"
EOF
chmod +x "$WORK/bin/lookworker"
export SEEN="$WORK/seen"
old="$(git -C "$WORK/primary" rev-parse origin/main)"
git clone -q "$WORK/origin.git" "$WORK/mover"
echo fixed > "$WORK/mover/moved.txt"
git -C "$WORK/mover" add moved.txt
git -C "$WORK/mover" -c user.name=t -c user.email=t@t commit -qm "main moves"
git -C "$WORK/mover" push -q origin HEAD:main
new="$(git -C "$WORK/mover" rev-parse HEAD)"
T2="$WORK/state/worktrees/ask-t7814"
look() {  # look <case> <want sha>
  : > "$WORK/pr"
  set +e
  KIPI_CONVERGE_WORKER="$WORK/bin/lookworker" bash "$CONV" --issue ASK-T7814 --max-rounds 1 >"$WORK/out" 2>&1
  set -e
  [ "$(cat "$SEEN")" = "$2" ] || fail "$1: the worker saw $(cat "$SEEN"), want $2: $(cat "$WORK/out")"
  ok "$1"
  git -C "$WORK/primary" worktree remove --force "$T2"
}
cut_tree() { git -C "$WORK/primary" worktree add -q -B sana/ask-t7814 "$T2" "$old"; }
cut_tree
look "a kept tree behind main with no commit of its own is moved to main before the worker runs" "$new"
cut_tree
echo mine > "$T2/moved.txt"
look "an uncommitted file in the way keeps the tree where it was" "$old"
cut_tree
git -C "$T2" -c user.name=t -c user.email=t@t commit -q --allow-empty -m "real work"
look "a tree with a commit of its own is not touched" "$(git -C "$T2" rev-parse HEAD)"

# ASK-7973: the end of a run wakes the cap ladder once, with its own exit code, and only when the
# run's process is gone. A ladder that has no --wake yet is asked for its help and no more.
mkdir -p "$WORK/scripts"
ln -s "$(dirname "$CONV")"/* "$WORK/scripts/"
unlink "$WORK/scripts/cap-ladder.py"
cat > "$WORK/scripts/cap-ladder.py" <<'EOF'
import os, sys
if "--help" in sys.argv:
    print(os.environ["LADDER_HELP"])
else:
    with open(os.environ["LADDER_CALLS"], "a") as fh:
        fh.write(" ".join(sys.argv[1:]) + "\n")
EOF
# The starter leaves the ended run uncollected for 3 seconds, so its process still exists: a call
# that does not wait for the end lands before the "run gone" line.
cat > "$WORK/scripts/start.py" <<'EOF'
import os, subprocess, sys, time
run = subprocess.Popen(["bash", *sys.argv[1:]])
while not subprocess.run(["ps", "-o", "stat=", "-p", str(run.pid)], capture_output=True, text=True).stdout.startswith("Z"):
    time.sleep(0.1)
time.sleep(3)
with open(os.environ["LADDER_CALLS"], "a") as fh:
    fh.write("run gone\n")
sys.exit(run.wait())
EOF
export LADDER_CALLS="$WORK/ladder.calls"
wake_run() {  # wake_run <what --help prints>
  : > "$LADDER_CALLS"
  set +e
  LADDER_HELP="$1" python3 "$WORK/scripts/start.py" "$WORK/scripts/converge.sh" --issue ASK-T7814 --max-rounds 1 >"$WORK/out" 2>&1
  RC=$?
  set -e
  for _ in $(seq 1 50); do [ "$(grep -c . "$LADDER_CALLS")" = 2 ] && break; sleep 0.1; done
}
wake_run "usage: [--wake ISSUE] [--if-waiting]"
[ "$(cat "$LADDER_CALLS")" = "run gone
--wake ASK-T7814 --if-waiting --why converge ended rc $RC" ] \
  || fail "the end of a run did not wake the ladder once: '$(cat "$LADDER_CALLS")' rc $RC: $(tail -3 "$WORK/out")"
ok "the end of a run wakes the cap ladder once, with its exit code, after the run is gone"
wake_run "usage: [--dry]"
[ "$(cat "$LADDER_CALLS")" = "run gone" ] || fail "a ladder without --wake was called: $(cat "$LADDER_CALLS")"
ok "a ladder without --wake is left alone"

echo "PASS: $PASS/$PASS converge tree-removal checks"
