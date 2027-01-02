#!/usr/bin/env bash
# The dispatcher's side of "fill every free repo" (ASK-4008, D29), through the
# REAL kipi-dispatch.sh:
#   1. asked for a verdict (KIPI_DISPATCH_PASS_FILE), a pass that took the turn
#      writes the repo it entered and the rotation size; the fill loop in
#      kipi-dispatch-pinned.sh reads it (pinned in test-dispatch-pinned.sh T10);
#   2. not asked, it writes nothing, so a run by hand changes nothing;
#   3. the memory stop holds a new run when linear-lanes.sh says the disk has no room
#      for one more with its memory, writes no verdict (the loop stops), and logs the hold
#      with its cause: no page, no ticket (RULE-2026-12-21-NOUNBUILDABLE, founder:
#      "I don't want any tickets. Created that can't work. Uh, that no builder can
#      fix."); with room, the pass reaches the worker pick.
# WHY A MEMORY STOP: on 2026-11-08 about 16 parallel claude processes pushed
# swap to about 10 GB and filled the disk. The count itself is tested in
# test-linear-lanes.sh; here a stub gives it (RULE-2026-12-23-MEMISDISK).
#
# REF HATCH: KIPI_DISPATCH_UNDER_TEST points at another copy of kipi-dispatch.sh,
# so the pre-fix dispatcher can be watched to FAIL.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
DISPATCH="${KIPI_DISPATCH_UNDER_TEST:-$ROOT/kipi-dispatch.sh}"
PASS=0; FAIL=0
ok()  { PASS=$((PASS + 1)); echo "  ok   $1"; }
bad() { FAIL=$((FAIL + 1)); echo "  FAIL $1"; [ -n "${2:-}" ] && printf '       %s\n' "$2"; }

[ -f "$DISPATCH" ] || { echo "FATAL: kipi-dispatch.sh not found at $DISPATCH"; exit 1; }
command -v git >/dev/null || { echo "FATAL: git not on PATH"; exit 1; }
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
G() { git -c user.email=t@t.t -c user.name=t "$@"; }

HOMEREPO="$WORK/kipi-system"
mkdir -p "$HOMEREPO"; git init -q "$HOMEREPO"
echo x > "$HOMEREPO/f.txt"; G -C "$HOMEREPO" add -A; G -C "$HOMEREPO" commit -q -m c1
git -C "$HOMEREPO" branch -M main
git -C "$HOMEREPO" remote add origin "https://github.com/assafkip/kipi-system.git"
git init -q --bare "$WORK/origin-kipi-system.git"
git -C "$WORK/origin-kipi-system.git" symbolic-ref HEAD refs/heads/main
git -C "$HOMEREPO" config "url.$WORK/origin-.insteadOf" "https://github.com/assafkip/"
git -C "$HOMEREPO" push -q -u origin main
cat > "$HOMEREPO/kipi" <<EOF
#!/usr/bin/env bash
[ "\${KIPI_PICK_PRIORITY:-0}" = "1" ] || echo MAIN >> "$WORK/kipi-calls.txt"
echo "no ready issues"
exit 0
EOF
chmod +x "$HOMEREPO/kipi"
mkdir -p "$HOMEREPO/q-system/.q-system/scripts" "$HOMEREPO/.claude"
cp "$ROOT/q-system/.q-system/scripts/repo-preflight.sh" "$ROOT/q-system/.q-system/scripts/linear-worker.sh" \
   "$HOMEREPO/q-system/.q-system/scripts/"
printf '{"hooks":{}}\n' > "$HOMEREPO/.claude/settings.json"
# A disk reading that is over the floor, so the pass reaches the lane count.
printf 'print("disk-floor: 50.0 GB free, floor 5 GB -> OK")\n' > "$HOMEREPO/q-system/.q-system/scripts/worktree-disk-floor.py"
G -C "$HOMEREPO" add -A; G -C "$HOMEREPO" commit -q -m "control code"; git -C "$HOMEREPO" push -q origin main
STUB="$WORK/bin"; mkdir -p "$STUB"
printf '#!/usr/bin/env bash\nexit 0\n' > "$STUB/gh"; chmod +x "$STUB/gh"
printf '#!/usr/bin/env bash\nprintf "PAGE %%s\\n" "$*" >> "%s/pages.log"\nexit 0\n' "$WORK" > "$WORK/notify.sh"
chmod +x "$WORK/notify.sh"
REG="$WORK/registry.json"; printf '{"instances":[]}\n' > "$REG"
VERDICT="$WORK/pass.verdict"

run_dispatch() {  # run_dispatch <lanes the count allows> [ask for a verdict: 1|0] [keep home and pages: 1]
  # Keeping HOME keeps the page markers, so the pages of a run of ticks are kept
  # too (ASK-4042 item 5: truncating pages.log per tick made test 5 read one tick).
  printf 'echo %s\n' "$1" > "$WORK/lanes.sh"
  if [ "${3:-0}" != "1" ]; then rm -rf "$WORK/home"; : > "$WORK/pages.log"; fi
  mkdir -p "$WORK/home/.config/kipi"
  : > "$WORK/kipi-calls.txt"; rm -f "$VERDICT"
  local vf=""; [ "${2:-1}" = "1" ] && vf="$VERDICT"
  ( cd "$HOMEREPO" \
    && PATH="$STUB:$PATH" HOME="$WORK/home" KIPI_REPO="$HOMEREPO" \
       KIPI_DISPATCH_LANES_SH="$WORK/lanes.sh" KIPI_DISPATCH_PASS_FILE="$vf" \
       KIPI_DISPATCH_REGISTRY="$REG" KIPI_DISPATCH_CURSOR="$WORK/cursor" \
       KIPI_DISPATCH_TURNLOCK="$WORK/turn.lock" KIPI_DISPATCH_LIVE_PATTERN="kipi-fixture-no-such-converge" KIPI_DISPATCH_LIVE_LEDGER="$WORK/live.tsv" KIPI_NOTIFY="$WORK/notify.sh" \
       bash "$DISPATCH" ) > "$WORK/stdout.txt" 2>&1
}
DLOG="$WORK/home/.config/kipi/dispatch.log"
ctx() { printf 'verdict: [%s] calls: [%s] pages: [%s] log: %s' "$(cat "$VERDICT" 2>/dev/null)" \
          "$(tr '\n' ' ' < "$WORK/kipi-calls.txt")" "$(tr '\n' '|' < "$WORK/pages.log" | cut -c1-160)" \
          "$(tail -3 "$DLOG" 2>/dev/null | tr '\n' '|' | cut -c1-300)"; }

echo "== fill verdict and memory gate (under test: $DISPATCH)"

run_dispatch 1
if grep -q '^MAIN$' "$WORK/kipi-calls.txt" && grep -q '^entered=kipi-system repos=1 dispatched= pid=$' "$VERDICT" 2>/dev/null; then
  ok "1: a pass that took the turn writes the repo it entered and the rotation size"
else
  bad "1: the pass verdict names the entered repo" "$(ctx)"
fi

run_dispatch 1 0
[ ! -e "$VERDICT" ] && grep -q '^MAIN$' "$WORK/kipi-calls.txt" \
  && ok "2: not asked for a verdict, the pass writes none and still works" \
  || bad "2: no verdict unless asked" "$(ctx)"

run_dispatch 0
if [ ! -s "$WORK/kipi-calls.txt" ] && [ ! -e "$VERDICT" ] && ! grep -q 'memory' "$WORK/pages.log" \
   && grep -q 'memory gate: not filling a slot this tick (.*= 0: .*); .*swap' "$DLOG" 2>/dev/null; then
  ok "3a: no lane holds the pass: no pick, no verdict (the loop stops), no page, the cause logged"
else
  bad "3a: short memory holds the pass" "$(ctx)"
fi

# 5. Three holding ticks with HOME and pages kept across ticks, as in production
# (ASK-4042 item 5): every tick logs its hold, none pages (NOUNBUILDABLE).
run_dispatch 0 0
run_dispatch 0 0 1
run_dispatch 0 0 1
! grep -q 'memory' "$WORK/pages.log" && [ "$(grep -c 'memory gate: not filling a slot' "$DLOG")" = "3" ] \
  && ok "5: three holding ticks log three holds and page nothing" \
  || bad "5: the memory hold is a log line, never a page" "memory pages: $(grep -c memory "$WORK/pages.log") holds: $(grep -c 'memory gate: not filling' "$DLOG")"

# MUTANT: the check above must be able to go red.
REAL_DISPATCH="$DISPATCH"
# The reproducer (RULE-2026-12-21-NOUNBUILDABLE): put the pre-ruling page back and
# 3a must go red. This is the line origin/main carried before the change.
DISPATCH="$WORK/dispatch-pages.sh"
sed 's/^    say "memory gate: not filling a slot .*/    page_once memory-gate "kipi dispatch: holding new runs, the Mac is short of memory."/' "$REAL_DISPATCH" > "$DISPATCH"
if cmp -s "$REAL_DISPATCH" "$DISPATCH"; then
  bad "mutant 3a: anchor" "the memory hold line moved"
else
  run_dispatch 0
  [ "$(grep -c 'short of memory' "$WORK/pages.log")" = "1" ] \
    && ok "mutant killed: with page_once back the hold pages, so 3a can go red" \
    || bad "mutant 3a survived" "$(ctx)"
fi
DISPATCH="$REAL_DISPATCH"

echo
echo "-------- $PASS passed, $FAIL failed --------"
[ "$FAIL" = "0" ]
