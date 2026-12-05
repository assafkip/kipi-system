#!/bin/bash
# ASK-5898: the dry-run model must not byte-copy an instance's bulk, and must
# refuse with a named reason before it would fill the disk.
#
# THE SCAR. 2026-11-28, `kipi-update.sh --dry-run --only <a client instance>`:
# the model rsynced a 20 GB instance (14.8 GB in files over 1 MB, case evidence
# captures) and a 2.4 GB .git, took the disk from 9 GB free to 0.6 GB, died with
# "No space left on device", and a review in another lane hit the 5 GB worktree
# floor while the disk was full.
#
# What is held here:
#   1. a large untracked file reaches the model by clone, not by rsync: the
#      bytes rsync really wrote stay under 1 MB, and the model copy is identical;
#   2. on APFS the space estimate does not count the large file;
#   3. a fake free value under estimate + 5 GB floor refuses with a named reason
#      and never builds the model;
# and one mutant per decision point proves each check can go red.
#
# Only --dry-run is invoked, against a throwaway skeleton and instance.
#
# Run: bash test-kipi-update-dry-model-size.sh
set -uo pipefail

REAL="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
T="$(mktemp -d)"
trap 'rm -r -- "$T" 2>/dev/null || true' EXIT
FAILURES=0
pass() { echo "  OK: $1"; }
fail() { echo "  FAIL: $1"; FAILURES=$((FAILURES + 1)); }
BIG_KB=8192

g() { git -c user.email=t@t -c user.name=t -c commit.gpgsign=false \
        -c init.defaultBranch=main "$@"; }

# The helpers, pulled out of the script under test so the unit checks and the
# mutants run the real code, not a copy of it.
extract_helpers() {
  sed -n '/^MODEL_CLONE_MIN_BYTES=/,/^model_space_preflight() {/p' "$1"
  sed -n '/^model_space_preflight() {/,/^}/p' "$1" | tail -n +2
}

make_src() {
  local src="$1"
  mkdir -p "$src/evidence/items" "$src/q-system"
  echo "tracked" > "$src/q-system/notes.md"
  head -c $((BIG_KB * 1024)) /dev/urandom > "$src/evidence/items/.capture.pdf"
}

# Runs the extracted helpers from script $1 on a fresh src/dst; prints the
# byte-copied KB, the planned estimate KB, and whether the model copy matches.
unit_run() {
  local script="$1" dir="$2"
  make_src "$dir/src"
  mkdir -p "$dir/scratch/instance"
  /bin/bash -c '
    set -uo pipefail
    eval "$(cat "$1")"
    MODEL_EXCLUDES=(--exclude=.git)
    model_plan_copy "$2/src" "$2/scratch" || { echo "PLAN_FAILED"; exit 0; }
    model_space_preflight "$2/src" "$2/scratch" 0 >/dev/null
    line="$(model_copy_tree "$2/src" "$2/scratch/instance" "$2/scratch/large-files")" ||
      { echo "COPY_FAILED"; exit 0; }
    copied="$(printf "%s" "$line" | sed -n "s/.*byte-copied \([0-9]*\) KB.*/\1/p")"
    need="$(model_space_preflight "$2/src" "$2/scratch" 0 | sed -n "s/.*needs ~\([0-9]*\) KB.*/\1/p")"
    same=no
    cmp -s "$2/src/evidence/items/.capture.pdf" "$2/scratch/instance/evidence/items/.capture.pdf" && same=yes
    echo "copied=$copied need=$need same=$same"
  ' _ <(extract_helpers "$script") "$dir"
}

field() { printf '%s' "$1" | tr ' ' '\n' | sed -n "s/^$2=//p"; }

echo "=== unit: large file goes by clone, not by rsync ==="
OUT="$(unit_run "$REAL/kipi-update.sh" "$T/u0")"
echo "  ($OUT)"
COPIED="$(field "$OUT" copied)"; NEED="$(field "$OUT" need)"
if [ -n "$COPIED" ] && [ "$COPIED" -lt 1024 ]; then
  pass "rsync byte-copied ${COPIED} KB with an ${BIG_KB} KB untracked file in the tree"
else
  fail "rsync byte-copied '${COPIED}' KB; the large file went through rsync"
fi
[ "$(field "$OUT" same)" = "yes" ] && pass "model copy of the large file is identical" ||
  fail "model copy of the large file is missing or differs"
if [ "$(uname -s)" = "Darwin" ]; then
  if [ -n "$NEED" ] && [ "$NEED" -lt 1024 ]; then
    pass "APFS estimate (${NEED} KB) does not count the cloned file"
  else
    fail "APFS estimate '${NEED}' KB counts the cloned file"
  fi
fi

# A file that crosses 1 MB between the listing and the copy (PR #931 review,
# finding 2) must still reach the model. Prints "same" or "dropped".
grow_run() {
  local script="$1" dir="$2"
  mkdir -p "$dir/src" "$dir/scratch/instance"
  head -c 512000 /dev/urandom > "$dir/src/grows.bin"
  /bin/bash -c '
    eval "$(cat "$1")"
    MODEL_EXCLUDES=(--exclude=.git)
    model_plan_copy "$2/src" "$2/scratch" || exit 1
    head -c 2000000 /dev/urandom > "$2/src/grows.bin"
    model_copy_tree "$2/src" "$2/scratch/instance" "$2/scratch/large-files" >/dev/null 2>&1
    cmp -s "$2/src/grows.bin" "$2/scratch/instance/grows.bin" && echo same || echo dropped
  ' _ <(extract_helpers "$script") "$dir"
}
[ "$(grow_run "$REAL/kipi-update.sh" "$T/g0")" = "same" ] &&
  pass "a file that grew past 1 MB after the listing still reaches the model" ||
  fail "a file that grew past 1 MB after the listing was dropped from the model"

# A non-ASCII name under a UTF-8 locale (live scar 2026-11-29: openrsync
# half-escapes the bytes, awk died at record 111,617 and no model was built).
# Prints "<cloned-line> | same" or a failure word.
utf8_run() {
  local script="$1" dir="$2"
  mkdir -p "$dir/src/Aşi" "$dir/scratch/instance"
  echo small > "$dir/src/Aşi/s.txt"
  head -c 2000000 /dev/urandom > "$dir/src/Aşi/big.bin"
  LC_ALL=en_US.UTF-8 /bin/bash -c '
    eval "$(cat "$1")"
    MODEL_EXCLUDES=(--exclude=.git)
    model_plan_copy "$2/src" "$2/scratch" 2>/dev/null || { echo PLAN_FAILED; exit 0; }
    line="$(model_copy_tree "$2/src" "$2/scratch/instance" "$2/scratch/large-files" 2>/dev/null)" || { echo COPY_FAILED; exit 0; }
    cmp -s "$2/src/Aşi/big.bin" "$2/scratch/instance/Aşi/big.bin" && echo "$line | same" || echo "$line | dropped"
  ' _ <(extract_helpers "$script") "$dir"
}
U="$(utf8_run "$REAL/kipi-update.sh" "$T/n0")"
case "$U" in
  *"cloned 1 of 1 file"*"| same") pass "a non-ASCII path under a UTF-8 locale is planned and cloned" ;;
  *) fail "a non-ASCII path under a UTF-8 locale broke the model: $U" ;;
esac

echo ""
echo "=== integration: full --dry-run on a fixture fleet ==="
build_fleet() {
  local root="$1" skel="$1/skeleton" inst="$1/instance"
  mkdir -p "$skel"
  cp -R "$REAL/q-system" "$skel/q-system"
  cp "$REAL"/*.py "$REAL"/*.sh "$skel/" 2>/dev/null
  cp "$REAL"/*.json "$REAL"/*.yml "$skel/" 2>/dev/null
  cp -R "$REAL/plugins" "$skel/plugins" 2>/dev/null
  chmod +x "$skel/kipi-update.sh"
  cat > "$skel/instance-registry.json" <<JSON
{
  "skeleton": "$skel",
  "instances": [
    { "name": "fake", "path": "$inst", "subtree_prefix": "q-system",
      "instance_q_dir": "q-fake", "type": "subtree", "has_git": true }
  ],
  "standalone": [],
  "eliminated": []
}
JSON
  ( cd "$skel" && g init -q . && g add -A >/dev/null 2>&1 && g commit -qm skel ) >/dev/null 2>&1
  mkdir -p "$inst/q-system/.q-system/scripts"
  echo "instance note" > "$inst/q-system/notes.md"
  ( cd "$inst" && g init -q . && g add -A >/dev/null 2>&1 && g commit -qm inst ) >/dev/null 2>&1
  # UNTRACKED bulk, the shape of the 20 GB client instance.
  mkdir -p "$inst/evidence/items"
  head -c $((BIG_KB * 1024)) /dev/urandom > "$inst/evidence/items/.capture.pdf"
}
build_fleet "$T/a"
LOG="$T/a/run.log"
/bin/bash "$T/a/skeleton/kipi-update.sh" --dry-run --only fake > "$LOG" 2>&1
if ! grep -q -- "--- fake (subtree) ---" "$LOG"; then
  echo "FAIL: run never reached the instance; measuring nothing"
  tail -6 "$LOG" | sed 's/^/    /'
  exit 1
fi
LINE="$(grep "dry-run model: byte-copied" "$LOG" | head -1)"
RUN_COPIED="$(printf '%s' "$LINE" | sed -n 's/.*byte-copied \([0-9]*\) KB.*/\1/p')"
if [ -n "$RUN_COPIED" ] && [ "$RUN_COPIED" -lt 1024 ] && printf '%s' "$LINE" | grep -q "cloned 1 of 1 file"; then
  pass "real run: $LINE"
else
  fail "real run did not clone the large file: '${LINE}'"
fi
grep -q "MODELED_FINAL_TREE fake" "$LOG" && pass "real run reached MODELED_FINAL_TREE" ||
  fail "real run never reached MODELED_FINAL_TREE"
grep -q "dry-run model refused" "$LOG" && fail "real run refused with ample free space" ||
  pass "no refusal with ample free space (control)"

LOG2="$T/a/run-refuse.log"
# Exactly the floor: any estimate above 0 KB must refuse.
KIPI_DRY_MODEL_FREE_KB=$((5 * 1024 * 1024)) \
  /bin/bash "$T/a/skeleton/kipi-update.sh" --dry-run --only fake > "$LOG2" 2>&1
if grep -q "SKIP: dry-run model refused: model needs .*the 5 GB floor" "$LOG2"; then
  pass "fake free space refuses with a named reason"
else
  fail "fake free space did not refuse with the named reason"
  grep -E "dry-run model|ERROR" "$LOG2" | head -4 | sed 's/^/      /'
fi
grep -q "dry-run model: byte-copied" "$LOG2" && fail "refused run still copied the tree" ||
  pass "refused run copied nothing"
# A skip, not a failure: a failure row is what fleet-health files as
# "stopped receiving fleet updates" (PR #931 review, finding 1).
grep -qE "Failed:[[:space:]]+0" "$LOG2" && grep -qE "Skipped:[[:space:]]+1" "$LOG2" &&
  pass "refusal counts as skipped, not as a failed instance" ||
  fail "refusal was not counted as exactly one skip and zero failures"
# The fake can only lower free space: a huge value must not lift the refusal.
LOG3="$T/a/run-hugefake.log"
KIPI_DRY_MODEL_FREE_KB=999999999999 \
  /bin/bash -c '
    defs="$(sed -n "/^MODEL_CLONE_MIN_BYTES=/,/^model_space_preflight() {/p" "$1"; sed -n "/^model_space_preflight() {/,/^}/p" "$1" | tail -n +2)"
    eval "$defs"
    MODEL_SMALL_KB=999999999 MODEL_LARGE_KB=0
    model_space_preflight "$2" "$2" 0 >/dev/null && echo allowed || echo refused
  ' _ "$REAL/kipi-update.sh" "$T" > "$LOG3" 2>&1
[ "$(tail -1 "$LOG3")" = "refused" ] && pass "a huge fake free value cannot switch the refusal off" ||
  fail "a huge fake free value switched the refusal off ($(tail -1 "$LOG3"))"

echo ""
echo "=== negative self-tests: one mutant per decision point ==="
mutate() {   # $1 out, $2 old, $3 new
  python3 - "$REAL/kipi-update.sh" "$1" "$2" "$3" <<'PY'
import sys
src, out, old, new = sys.argv[1:5]
s = open(src).read()
if s.count(old) != 1:
    raise SystemExit(1)
open(out, "w").write(s.replace(old, new))
PY
}

# M1: the size split. Without --max-size, rsync carries the large file itself.
if mutate "$T/m1.sh" 'rsync -a --delete --max-size="$MODEL_CLONE_MIN_BYTES" ' 'rsync -a --delete '; then
  M="$(unit_run "$T/m1.sh" "$T/u1")"
  C="$(field "$M" copied)"
  if [ -n "$C" ] && [ "$C" -ge "$BIG_KB" ]; then pass "[mutant 1] dropping --max-size is caught (byte-copied ${C} KB)"
  else fail "[mutant 1] dropping --max-size was not caught ($M)"; fi
else fail "[mutant 1] mutation did not apply; this test is stale"; fi

# M2: the clone capability. Read as no-clone, the estimate must count the file.
if [ "$(uname -s)" = "Darwin" ]; then
  if mutate "$T/m2.sh" '[ "$(uname -s)" = "Darwin" ] || return 1' 'return 1'; then
    M="$(unit_run "$T/m2.sh" "$T/u2")"
    N="$(field "$M" need)"
    if [ -n "$N" ] && [ "$N" -ge "$BIG_KB" ]; then pass "[mutant 2] a no-clone verdict is caught (estimate ${N} KB)"
    else fail "[mutant 2] a no-clone verdict was not caught ($M)"; fi
  else fail "[mutant 2] mutation did not apply; this test is stale"; fi
fi

# M5: the byte locale. Without LC_ALL=C on the plan awk, the plan dies.
if mutate "$T/m5.sh" 'plan="$(LC_ALL=C awk' 'plan="$(awk'; then
  [ "$(utf8_run "$T/m5.sh" "$T/n5")" = "PLAN_FAILED" ] &&
    pass "[mutant 5] dropping the byte locale is caught" ||
    fail "[mutant 5] dropping the byte locale was not caught"
else fail "[mutant 5] mutation did not apply; this test is stale"; fi
# M6: the unescape. Without it the clone loop finds 0 of 1 (the catch-up pass
# still byte-copies the file, so only the count shows it).
if mutate "$T/m6.sh" 'lambda m: bytes([int(m.group(1), 8)])' 'lambda m: m.group(0)'; then
  case "$(utf8_run "$T/m6.sh" "$T/n6")" in
    *"cloned 0 of 1 file"*) pass "[mutant 6] dropping the unescape is caught" ;;
    *) fail "[mutant 6] dropping the unescape was not caught" ;;
  esac
else fail "[mutant 6] mutation did not apply; this test is stale"; fi

# M4: the catch-up pass. Without it, the grown file is dropped.
if mutate "$T/m4.sh" '  rsync -a --delete --out-format='"'"'%l %n'"'"' "${MODEL_EXCLUDES[@]}" "$src/" "$dst/" \
    > "$dst.copied2" || return 1' '  : > "$dst.copied2"'; then
  [ "$(grow_run "$T/m4.sh" "$T/g4")" = "dropped" ] &&
    pass "[mutant 4] removing the catch-up pass is caught" ||
    fail "[mutant 4] removing the catch-up pass was not caught"
else fail "[mutant 4] mutation did not apply; this test is stale"; fi

# M3: the refusal comparison. Flipped, the fake free value must stop refusing.
if mutate "$T/m3.sh" 'if [ $((need + MODEL_FREE_FLOOR_KB)) -gt "$free" ]; then' 'if [ $((need + MODEL_FREE_FLOOR_KB)) -lt "$free" ]; then'; then
  R="$(/bin/bash -c '
    eval "$(cat "$1")"
    MODEL_SMALL_KB=100 MODEL_LARGE_KB=0
    KIPI_DRY_MODEL_FREE_KB=$((5 * 1024 * 1024 + 16)) model_space_preflight "$2" "$2" 0 >/dev/null && echo allowed || echo refused
  ' _ <(extract_helpers "$T/m3.sh") "$T")"
  B="$(/bin/bash -c '
    eval "$(cat "$1")"
    MODEL_SMALL_KB=100 MODEL_LARGE_KB=0
    KIPI_DRY_MODEL_FREE_KB=$((5 * 1024 * 1024 + 16)) model_space_preflight "$2" "$2" 0 >/dev/null && echo allowed || echo refused
  ' _ <(extract_helpers "$REAL/kipi-update.sh") "$T")"
  if [ "$B" = "refused" ] && [ "$R" = "allowed" ]; then pass "[mutant 3] a flipped comparison is caught (real: $B, mutant: $R)"
  else fail "[mutant 3] real=$B mutant=$R; the refusal check is not measuring the comparison"; fi
else fail "[mutant 3] mutation did not apply; this test is stale"; fi

echo ""
if [ "$FAILURES" = "0" ]; then echo "PASS"; exit 0; else echo "FAIL ($FAILURES)"; exit 1; fi
