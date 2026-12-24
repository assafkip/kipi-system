#!/usr/bin/env bash
# ASK-7394: a pacer usage pause stops Claude-billed work, not Bedrock builds.
#
# Through the REAL dispatcher:
#   1. a home checkout carrying the pacer's .kipi-no-dispatch marker still starts
#      a pick whose worker route is bedrock:;
#   2. the same marker still stops a Claude-routed pick (KIPI_ROUTE_SEAT=claude);
#   3. the founder's own kill switch stops the Bedrock route too;
#   4. a pacer-paused TARGET repo is still offered to the Bedrock route, and is
#      still withheld from the Claude route (the dispatcher's route gate, not a
#      preflight bypass: every other preflight check still runs).
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
DISPATCH="${KIPI_DISPATCH_UNDER_TEST:-$ROOT/kipi-dispatch.sh}"
SCRIPTS="$ROOT/q-system/.q-system/scripts"
PREFLIGHT_SRC="${KIPI_PREFLIGHT_UNDER_TEST:-$SCRIPTS/repo-preflight.sh}"

PASS=0; FAIL=0
ok()  { PASS=$((PASS + 1)); echo "  ok   $1"; }
bad() { FAIL=$((FAIL + 1)); echo "  FAIL $1"; [ -n "${2:-}" ] && printf '       %s\n' "$2"; }

[ -f "$DISPATCH" ] || { echo "FATAL: dispatcher not found at $DISPATCH"; exit 1; }
REAL_GIT="$(command -v git)" || { echo "FATAL: git not on PATH"; exit 1; }

WORK="$(mktemp -d)"
printf 'echo 9\n' > "$WORK/lanes.sh"   # room for 9 more runs: never the reason here
trap '[ -n "${KEEP:-}" ] && echo "kept: $WORK" || rm -rf "$WORK"' EXIT
G() { "$REAL_GIT" -c user.email=t@t.t -c user.name=t "$@"; }

HOMEREPO="$WORK/kipi-system"
PLAIN="$WORK/otherorg/projects/plainrepo"

mkrepo() {  # mkrepo <dir> <name> <rewrite:0|1>
  mkdir -p "$1"
  git init -q "$1"
  echo x > "$1/f.txt"
  G -C "$1" add -A; G -C "$1" commit -q -m c1
  git -C "$1" branch -M main
  git -C "$1" remote add origin "https://github.com/assafkip/$2.git"
  if [ "$3" = "1" ]; then
    git init -q --bare "$WORK/origin-$2.git"
    git -C "$WORK/origin-$2.git" symbolic-ref HEAD refs/heads/main
    git -C "$1" config "url.$WORK/origin-.insteadOf" "https://github.com/assafkip/"
    git -C "$1" push -q -u origin main
  fi
}
mkrepo "$HOMEREPO" kipi-system 1
mkrepo "$PLAIN"    plainrepo    0

# The dispatcher runs `bash ./kipi work` from $REPO and later `./kipi converge`.
# work names one pick; converge records the launch and stays alive long enough
# for the dispatcher's 10s liveness check.
cat > "$HOMEREPO/kipi" <<EOF
#!/usr/bin/env bash
printf '%s\n' "\$*" >> "$WORK/kipi-calls.txt"
case "\${1:-}" in
  work)
    echo "[dry] would work ASK-73940"
    echo "[dry] pick priority ASK-73940 0"
    exit 0 ;;
  converge)
    printf '%s\n' "\$*" >> "$WORK/starts.txt"
    sleep 15
    exit 0 ;;
  *) exit 0 ;;
esac
EOF
chmod +x "$HOMEREPO/kipi"
: > "$WORK/kipi-calls.txt"; : > "$WORK/starts.txt"

seed_control_code() {  # seed_control_code <repo> <push:0|1>
  mkdir -p "$1/q-system/.q-system/scripts" "$1/.claude"
  cp "$PREFLIGHT_SRC" "$1/q-system/.q-system/scripts/repo-preflight.sh"
  cp "$SCRIPTS/linear-worker.sh" "$SCRIPTS/model_route.py" \
     "$1/q-system/.q-system/scripts/"
  cp "$ROOT/q-system/.q-system/model-routing.json" "$1/q-system/.q-system/"
  printf '{"hooks":{}}\n' > "$1/.claude/settings.json"
  G -C "$1" add -A; G -C "$1" commit -q -m "control code"
  [ "$2" = "1" ] && git -C "$1" push -q origin main 2>/dev/null || true
}
seed_control_code "$HOMEREPO" 1
seed_control_code "$PLAIN" 0

# gh answers only what repo-preflight.sh asks, truthfully for these fixtures.
STUB="$WORK/bin"; mkdir -p "$STUB"
cat > "$STUB/gh" <<'GHEOF'
#!/usr/bin/env bash
case "$*" in
  "auth status"*)              exit 0 ;;
  "repo view"*)                echo "ok"; exit 0 ;;
  *"/branches/"*"/protection") echo '{"required_pull_request_reviews":{},"required_status_checks":{"contexts":["kipi/reviewer-approved"]}}'; exit 0 ;;
  "api repos/"*)               echo "main"; exit 0 ;;
esac
exit 0
GHEOF
chmod +x "$STUB/gh"
export PATH="$STUB:$PATH"

REG_EMPTY="$WORK/registry-empty.json"
printf '{"instances":[]}\n' > "$REG_EMPTY"
REG_PLAIN="$WORK/registry-plain.json"
cat > "$REG_PLAIN" <<JSON
{"instances":[{"name":"plainrepo","path":"$PLAIN","has_git":true,
  "dispatch":{"enabled":true,"expected_remote":"https://github.com/assafkip/plainrepo.git"}}]}
JSON
REG_PLAIN_BAD="$WORK/registry-plain-bad.json"
cat > "$REG_PLAIN_BAD" <<JSON
{"instances":[{"name":"plainrepo","path":"$PLAIN","has_git":true,
  "dispatch":{"enabled":true,"expected_remote":"https://github.com/assafkip/not-plainrepo.git"}}]}
JSON

run_dispatch() {  # run_dispatch <home> <registry> <seat> <tag>
  local home="$1" reg="$2" seat="$3" tag="$4"
  mkdir -p "$home/.config/kipi"
  local -a envs=(
    HOME="$home" KIPI_REPO="$HOMEREPO" KIPI_DISPATCH_REGISTRY="$reg"
    KIPI_DISPATCH_TARGETS="" KIPI_DISPATCH_CURSOR="$WORK/cursor-$tag"
    KIPI_DISPATCH_TURNLOCK="$WORK/turn-$tag.lock"
    KIPI_NOTIFY="$WORK/notify" KIPI_DISPATCH_NOW=1800000000
    KIPI_DISPATCH_LIVE_PATTERN="no-such-process-pacer-route-$$"
    KIPI_DISPATCH_LANES_SH="$WORK/lanes.sh"
    KIPI_DISPATCH_DAILY_MAX=96 KIPI_DISPATCH_MAX=1
  )
  if [ "$seat" = claude ]; then
    ( cd "$HOMEREPO" && env "${envs[@]}" KIPI_ROUTE_SEAT=claude bash "$DISPATCH" ) > "$WORK/run-$tag.out" 2>&1
  else
    ( cd "$HOMEREPO" && env -u KIPI_ROUTE_SEAT "${envs[@]}" bash "$DISPATCH" ) > "$WORK/run-$tag.out" 2>&1
  fi
}
dispatch_log() { cat "$1/.config/kipi/dispatch.log" 2>/dev/null; }

PACER_LINE='PACER usage pause (usage-pacer.py): account at 100%, at or past the weekly cap 70%'

# --- 1. home, pacer marker, Bedrock route: the pick still starts -----------
printf '%s\n' "$PACER_LINE" > "$HOMEREPO/.kipi-no-dispatch"
: > "$WORK/kipi-calls.txt"; : > "$WORK/starts.txt"
run_dispatch "$WORK/home-a" "$REG_EMPTY" route a
if grep -q "dispatching ASK-73940" <<<"$(dispatch_log "$WORK/home-a")" \
   && grep -q "converge --issue ASK-73940" "$WORK/starts.txt"; then
  ok "a pacer pause does not stop a bedrock-routed pick"
else
  bad "a pacer pause does not stop a bedrock-routed pick" \
      "starts=$(cat "$WORK/starts.txt") out=$(tail -c 600 "$WORK/run-a.out")"
fi

# --- 2. home, pacer marker, Claude route: the pick is still skipped --------
: > "$WORK/kipi-calls.txt"; : > "$WORK/starts.txt"
run_dispatch "$WORK/home-b" "$REG_EMPTY" claude b
if ! grep -q "dispatching ASK-73940" <<<"$(dispatch_log "$WORK/home-b")" \
   && [ ! -s "$WORK/starts.txt" ]; then
  ok "a pacer pause still stops a Claude-routed pick"
else
  bad "a pacer pause still stops a Claude-routed pick" \
      "starts=$(cat "$WORK/starts.txt") out=$(tail -c 600 "$WORK/run-b.out")"
fi

# --- 3. home, founder kill switch, Bedrock route: still stops --------------
printf 'founder hold: no dispatch until the route is proven\n' > "$HOMEREPO/.kipi-no-dispatch"
: > "$WORK/kipi-calls.txt"; : > "$WORK/starts.txt"
run_dispatch "$WORK/home-c" "$REG_EMPTY" route c
if ! grep -q "dispatching ASK-73940" <<<"$(dispatch_log "$WORK/home-c")" \
   && [ ! -s "$WORK/starts.txt" ]; then
  ok "the founder's own kill switch still stops the Bedrock route"
else
  bad "the founder's own kill switch still stops the Bedrock route" \
      "starts=$(cat "$WORK/starts.txt") out=$(tail -c 600 "$WORK/run-c.out")"
fi

# --- 4. target repo, pacer marker: route decides; preflight still runs -----
# The home repo sits out on the founder's switch, so PLAIN is the only candidate.
printf 'founder hold\n' > "$HOMEREPO/.kipi-no-dispatch"
printf '%s\n' "$PACER_LINE" > "$PLAIN/.kipi-no-dispatch"
picks() {  # picks <seat> <tag> [registry]
  local home="$WORK/home-$2" reg="${3:-$REG_PLAIN}"
  mkdir -p "$home/.config/kipi"
  local -a envs=(
    HOME="$home" KIPI_REPO="$HOMEREPO" KIPI_DISPATCH_REGISTRY="$reg"
    KIPI_DISPATCH_TARGETS="" KIPI_DISPATCH_CURSOR="$WORK/cursor-$2"
    KIPI_DISPATCH_TURNLOCK="$WORK/turn-$2.lock" KIPI_NOTIFY="$WORK/notify"
    KIPI_DISPATCH_NOW=1800000000 KIPI_DISPATCH_PICK_DRY=1
    KIPI_DISPATCH_LIVE_PATTERN="no-such-process-pacer-picks-$$"
    KIPI_DISPATCH_LANES_SH="$WORK/lanes.sh" KIPI_DISPATCH_MAX=1
  )
  if [ "$1" = claude ]; then
    ( cd "$HOMEREPO" && env "${envs[@]}" KIPI_ROUTE_SEAT=claude bash "$DISPATCH" 2>/dev/null )
  else
    ( cd "$HOMEREPO" && env -u KIPI_ROUTE_SEAT "${envs[@]}" bash "$DISPATCH" 2>/dev/null )
  fi
}
BEDROCK_PICKS="$(picks route d)"
if printf '%s\n' "$BEDROCK_PICKS" | cut -f2 | grep -qxF "$PLAIN"; then
  ok "a pacer-paused target repo is offered to the Bedrock route"
else
  bad "a pacer-paused target repo is offered to the Bedrock route" "picks: $BEDROCK_PICKS"
fi
CLAUDE_PICKS="$(picks claude e)"
if ! printf '%s\n' "$CLAUDE_PICKS" | cut -f2 | grep -qxF "$PLAIN"; then
  ok "a pacer-paused target repo is withheld from the Claude route"
else
  bad "a pacer-paused target repo is withheld from the Claude route" "picks: $CLAUDE_PICKS"
fi

# --- 5. the pacer marker does not skip the other preflight checks ---------
BAD_PICKS="$(picks route f "$REG_PLAIN_BAD")"
if ! printf '%s\n' "$BAD_PICKS" | cut -f2 | grep -qxF "$PLAIN"; then
  ok "a pacer-paused target still has to pass every other preflight check"
else
  bad "a pacer-paused target still has to pass every other preflight check" "picks: $BAD_PICKS"
fi

# --- 6. a test-lane dispatch draws its own counter, never the live one -----
# ASK-7732, lesson a-dry-run-draws-its-own-counter-not-the-live-one: a proof run
# that shared a 400-call daily cap with the live engine used almost all of it
# and hid the real cause of a refusal. This fixture is the one that reaches
# "dispatching", so it is the one that can watch the counter move. Case 1's
# conditions (pacer marker at home, Bedrock route), plus the test lane.
printf '%s\n' "$PACER_LINE" > "$HOMEREPO/.kipi-no-dispatch"
: > "$WORK/kipi-calls.txt"; : > "$WORK/starts.txt"
KIPI_DISPATCH_LANE=test run_dispatch "$WORK/home-g" "$REG_EMPTY" route g
CNT="$WORK/home-g/.config/kipi"
TESTC="$(cat "$CNT"/dispatch-count-test-* 2>/dev/null)"
if grep -q "dispatching ASK-73940" <<<"$(dispatch_log "$WORK/home-g")" && [ "$TESTC" = "1" ] \
   && [ -z "$(ls "$CNT" | grep -E '^dispatch-count-[0-9]' || true)" ]; then
  ok "a test-lane dispatch counts 1 on the test counter and writes no production counter"
else
  bad "a test-lane dispatch draws its own counter" \
      "test count: [$TESTC] counters: $(ls "$CNT" | grep '^dispatch-count' | tr '\n' ' ') out=$(tail -c 300 "$WORK/run-g.out")"
fi

echo "PASS=$PASS FAIL=$FAIL"
[ "$FAIL" -eq 0 ]