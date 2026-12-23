#!/usr/bin/env bash
# The production lane has no daily issue cap (ASK-7528; founder lift D28, ASK-4003).
#
# WHY THIS EXISTS. The cap was lifted on 2026-11-08 by raising the number to 96,
# one per 15-minute tick, which could never bind. Parallel and capacity lanes
# (RULE-2026-12-15-PARALLEL) then dispatched more than one issue per tick, and on
# 2026-12-20 at 23:31Z the log said "DAILY CAP: 96/96 ... stopping until 7:00
# local" with tickets still queued. A number the founder lifted must not be a
# number at all.
#
# PINNED, through the real kipi-dispatch.sh:
#   1. production lane with 96 already counted for the budget day: no DAILY CAP
#      line, and the tick goes on to ask `kipi work` for an issue;
#   2. same with 5000 counted, and with KIPI_DISPATCH_DAILY_MAX=96 still in the
#      environment (an installed plist from before this change must not re-cap);
#   3. the test lane keeps its own cap: counted at its max, it stops with
#      DAILY CAP (the negative control: the check can still fire).
#
# REF HATCH: KIPI_DISPATCH_UNDER_TEST points at another copy, so origin/main's
# dispatcher can be watched to FAIL cases 1 and 2.
set -uo pipefail
# Its own name per run: the dispatcher asks pgrep -f, and pgrep hides itself but not the pgrep
# of another test running beside it. One shared name read as "1 converge run(s) live".
NO_LIVE_RUN="kipi-fixture-no-such-converge-$$"
export KIPI_ROUTE_SEAT=claude
export KIPI_FLEET_API_KEYS=0
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
SCRIPTS="$ROOT/q-system/.q-system/scripts"
DISPATCH="${KIPI_DISPATCH_UNDER_TEST:-$ROOT/kipi-dispatch.sh}"
PASS=0; FAIL=0
ok()  { PASS=$((PASS + 1)); echo "  ok   $1"; }
bad() { FAIL=$((FAIL + 1)); echo "  FAIL $1"; [ -n "${2:-}" ] && printf '       %s\n' "$2"; }
[ -f "$DISPATCH" ] || { echo "FATAL: kipi-dispatch.sh not found at $DISPATCH"; exit 1; }
command -v git >/dev/null || { echo "FATAL: git not on PATH"; exit 1; }
unset KIPI_LINEAR_CLAIMS KIPI_SESSION_ID CLAUDE_SESSION_ID KIPI_WORKTREE_REAPER_CONFIG KIPI_DISPATCH_DAILY_MAX KIPI_DISPATCH_LANE 2>/dev/null || true

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
G() { git -c user.email=t@t.t -c user.name=t "$@"; }

# Fixture shape copied from test-dispatch-disk-floor.sh (a real repo, a bare
# origin, a recorder `kipi`), so the tick runs the real preflight path.
HOMEREPO="$WORK/kipi-system"
mkdir -p "$HOMEREPO"
git init -q "$HOMEREPO"
echo x > "$HOMEREPO/f.txt"
git init -q --bare "$WORK/origin-kipi-system.git"
git -C "$WORK/origin-kipi-system.git" symbolic-ref HEAD refs/heads/main
mkdir -p "$HOMEREPO/q-system/.q-system/scripts" "$HOMEREPO/.claude"
cp "$SCRIPTS/repo-preflight.sh" "$SCRIPTS/linear-worker.sh" \
   "$SCRIPTS/worktree-disk-floor.py" "$SCRIPTS/worktree-reaper.py" \
   "$HOMEREPO/q-system/.q-system/scripts/"
printf '{"hooks":{}}\n' > "$HOMEREPO/.claude/settings.json"
printf '{"roots":[],"min_idle_hours":6,"alarm_below_gb":0,"refuse_worktree_below_gb":0}\n' \
  > "$HOMEREPO/q-system/.q-system/worktree-reaper.json"
cat > "$HOMEREPO/kipi" <<EOF2
#!/usr/bin/env bash
printf 'KIPI %s\n' "\$*" >> "$WORK/kipi-calls.txt"
echo "no ready issues"
exit 0
EOF2
chmod +x "$HOMEREPO/kipi"
G -C "$HOMEREPO" add -A; G -C "$HOMEREPO" commit -q -m c1
git -C "$HOMEREPO" branch -M main
git -C "$HOMEREPO" remote add origin "https://github.com/assafkip/kipi-system.git"
git -C "$HOMEREPO" config "url.$WORK/origin-.insteadOf" "https://github.com/assafkip/"
git -C "$HOMEREPO" push -q -u origin main

REAPER="$WORK/reaper-stub"; printf '#!/usr/bin/env bash\nexit 0\n' > "$REAPER"; chmod +x "$REAPER"
STUB="$WORK/bin"; mkdir -p "$STUB"
cat > "$STUB/gh" <<'GHEOF'
#!/usr/bin/env bash
case "$*" in
  "auth status"*)            exit 0 ;;
  "repo view"*)              echo "ok"; exit 0 ;;
  *"/branches/"*"/protection") echo '{"required_pull_request_reviews":{},"required_status_checks":{"contexts":["kipi/reviewer-approved"]}}'; exit 0 ;;
  "api repos/"*)             echo "main"; exit 0 ;;
esac
exit 0
GHEOF
chmod +x "$STUB/gh"
# The notifier records each page: page() files a Linear ticket for Sana.
printf '#!/usr/bin/env bash\nprintf "%%s\\n" "$*" >> "%s"\nexit 0\n' "$WORK/pages.txt" > "$WORK/notify"; chmod +x "$WORK/notify"
REG="$WORK/registry.json"; printf '{"instances":[]}\n' > "$REG"
DLOG="$WORK/home/.config/kipi/dispatch.log"
BUDGET_DAY="$(date -v-7H +%Y-%m-%d 2>/dev/null || date -d '-7 hours' +%Y-%m-%d)"

tick() {  # tick <count-file-suffix> <count> [extra env assignments...]
  local suffix="$1" count="$2"; shift 2
  rm -rf "$WORK/home"; mkdir -p "$WORK/home/.config/kipi"
  : > "$WORK/kipi-calls.txt"
  printf '%s' "$count" > "$WORK/home/.config/kipi/dispatch-count$suffix-$BUDGET_DAY"
  ( cd "$HOMEREPO" \
    && env FIXTURE=1 "$@" PATH="$STUB:$PATH" HOME="$WORK/home" KIPI_REPO="$HOMEREPO" \
       KIPI_DISPATCH_REGISTRY="$REG" KIPI_DISPATCH_CURSOR="$WORK/cursor" \
       KIPI_DISPATCH_TURNLOCK="$WORK/turn.lock" KIPI_WORKTREE_REAPER="$REAPER" \
       KIPI_NOTIFY="$WORK/notify" KIPI_DISPATCH_LIVE_PATTERN="$NO_LIVE_RUN" \
       KIPI_DISPATCH_MEM_READING="free=90 procs=0" \
       bash "$DISPATCH" ) >"$WORK/stdout.txt" 2>&1
}
capped() { grep -q "DAILY CAP" "$DLOG" 2>/dev/null; }
ctx() { printf 'log: %s' "$(tail -4 "$DLOG" 2>/dev/null | cut -c22- | tr '\n' '|' | cut -c1-500)"; }

echo "== no daily cap on the production lane (under test: $DISPATCH)"

tick "" 96 A=1
if capped; then bad "case 1: production at 96 counted must not stop" "$(ctx)"
else ok "case 1: production at 96 counted, no DAILY CAP"; fi
if grep -q KIPI "$WORK/kipi-calls.txt"; then ok "case 1b: the tick went on to ask kipi work for an issue"
else bad "case 1b: the tick never reached dispatch" "$(ctx)"; fi

tick "" 5000 KIPI_DISPATCH_DAILY_MAX=96
if capped; then bad "case 2: an old plist env KIPI_DISPATCH_DAILY_MAX=96 must not re-cap at 5000" "$(ctx)"
else ok "case 2: 5000 counted with the old plist env, no DAILY CAP"; fi

: > "$WORK/pages.txt"
tick "-test" 2 KIPI_DISPATCH_LANE=test
if capped; then ok "case 3: the test lane keeps its own cap (negative control)"
else bad "case 3: the test lane no longer stops at its cap" "$(ctx)"; fi
# ASK-7444: the cap page said "Do: nothing", a ticket no builder can act on.
if grep -qi "daily cap" "$WORK/pages.txt" 2>/dev/null; then
  bad "case 4: the test-lane cap files no ticket" "pages: $(tr '\n' '|' < "$WORK/pages.txt" | cut -c1-300)"
else ok "case 4: the test-lane cap files no ticket"; fi

echo "pass=$PASS fail=$FAIL"
[ "$FAIL" -eq 0 ]
