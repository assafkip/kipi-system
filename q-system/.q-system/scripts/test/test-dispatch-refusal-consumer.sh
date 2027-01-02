#!/usr/bin/env bash
# ASK-3958: A PREFLIGHT REFUSAL THAT DOES NOT HEAL GETS ONE CONSUMER, AT 12H.
#
# Before this, pick_list() logged "preflight REFUSED" once per tick and did
# nothing else. Measured: 469 identical lines for one repo in one run, and no
# ticket. Through the REAL dispatcher, with the REAL repo-preflight.sh:
#
#   1. a repo whose pin does not match its origin (check `remote`) is refused,
#      and the first refused tick files nothing;
#   2. 11h later, still refused: nothing filed (the mutant that fires early);
#   3. 13h after the first refusal: ONE alert naming the repo and the check;
#   4. a further refused tick inside the re-ping window files nothing more;
#   5. the pin is fixed, the repo passes: its refusal row and page key are gone.
#
# THE ASSERTION IS ON WHAT THE NOTIFIER RECEIVED, not on a log line. KIPI_NOTIFY
# is a recorder, so "did the dispatcher file it" is answered by a file. The clock
# is KIPI_DISPATCH_NOW, read only by dispatch-refusals.py.
#
# The repo fixtures and the gh stub are the ones test-dispatch-client-refusal-
# after-hold.sh builds, for the reasons its comments give.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
DISPATCH="$ROOT/kipi-dispatch.sh"

PASS=0
fail() { echo "FAIL: $1" >&2; exit 1; }
ok()   { PASS=$((PASS + 1)); echo "  ok: $1"; }

[ -f "$DISPATCH" ] || fail "kipi-dispatch.sh not found at $DISPATCH"
REAL_GIT="$(command -v git)" || fail "git not on PATH"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
G() { git -c user.email=t@t.t -c user.name=t "$@"; }

# --- the three repos --------------------------------------------------------
# CLIENT path shape is what check 0 keys on: <root>/consulting/projects/<thing>.
# Derived from shape, never from a list of client names, so this fixture is the
# same fact the shipping check reads.
HOMEREPO="$WORK/kipi-system"
PLAIN="$WORK/otherorg/projects/plainrepo"

# EVERY ORIGIN IS A LOCAL BARE REPO reached through insteadOf. The first cut gave
# the fixture a real https://github.com/... origin; the dispatcher's stale-checkout
# refusal then compared it against the REAL kipi-system main and reported "origin
# /main holds 1030 commit(s) this checkout lacks", so the run refused before
# pick_list and the suite proved nothing. The URL still has to READ as github.com
# because repo-preflight.sh derives its slug from it.
# ONLY THE HOME REPO GETS insteadOf. It needs a reachable origin/main or the
# dispatcher's stale-checkout refusal fires before pick_list ever runs. The two
# TARGETS must NOT have it: repo-preflight.sh check 4 compares
# `git remote get-url origin` against the registry's pin, and get-url APPLIES
# insteadOf rewriting -- so the rewrite made check 4 report
# "origin is <local path> but the registry pins https://github.com/...".
# That is not a fixture quirk, it is a live defect in preflight on any box that
# rewrites github.com to a mirror (captured as sp-72ee0308). Here the targets
# simply keep an unrewritten github URL; nothing fetches them.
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

# The dispatcher runs `bash ./kipi work $WORK_ARGS` from $REPO. This recorder IS
# the assertion surface: argv is what it DID.
cat > "$HOMEREPO/kipi" <<EOF
#!/usr/bin/env bash
printf '%s\n' "\$*" >> "$WORK/kipi-calls.txt"
echo "no ready issues"
exit 0
EOF
chmod +x "$HOMEREPO/kipi"
: > "$WORK/kipi-calls.txt"

# The dispatcher resolves the preflight off $REPO, so the fixture home repo has
# to carry the REAL one -- a stub here would test nothing. PLAIN and CLIENT must
# then clear every check, which means the same wired hook scripts as the home
# fixture. Copying the same tree into all three is the simplest way to get there.
# (The worker copy is still copied; since check 2 was retired it is not needed.)
seed_control_code() {  # seed_control_code <repo>
  mkdir -p "$1/q-system/.q-system/scripts" "$1/.claude"
  cp "$ROOT/q-system/.q-system/scripts/repo-preflight.sh" \
     "$ROOT/q-system/.q-system/scripts/linear-worker.sh" "$1/q-system/.q-system/scripts/"
  printf '{"hooks":{}}\n' > "$1/.claude/settings.json"
  G -C "$1" add -A; G -C "$1" commit -q -m "control code"
  # Only the home repo has a reachable origin; the targets are never fetched.
  git -C "$1" push -q origin main 2>/dev/null || true
}
seed_control_code "$HOMEREPO"
seed_control_code "$PLAIN"

# --- gh, stubbed so checks 6 and 7 can be answered offline -------------------
# NOT a blanket exit 0: check 7 is the one that matters most for a client repo,
# and a stub that made everything pass would let this suite go green against a
# dispatcher with no branch-protection check at all. It answers only the two
# questions preflight asks, and answers them truthfully for the fixture.
STUB="$WORK/bin"; mkdir -p "$STUB"
cat > "$STUB/gh" <<'GHEOF'
#!/usr/bin/env bash
# GITHUB_LIMIT names a file: "graphql" or "all" in it is which hourly limit is used up. The two
# answers are the ones gh printed on 2026-12-23.
case "$(cat "${GITHUB_LIMIT:-/dev/null}" 2>/dev/null)/$1" in
  graphql/repo|graphql/pr|all/repo|all/pr) echo "GraphQL: API rate limit already exceeded for user ID 1." >&2; exit 1 ;;
  all/api) [ "${GH_DEBUG:-}" != api ] || echo "< X-Ratelimit-Reset: 1798081115" >&2
           echo '{"message":"API rate limit exceeded for user ID 1.","status":"403"}'
           echo "gh: API rate limit exceeded for user ID 1. (HTTP 403)" >&2; exit 1 ;;
esac
case "$*" in
  "auth status"*)            exit 0 ;;
  "repo view"*)              echo "ok"; exit 0 ;;
  *"/branches/"*"/protection"*) echo '{"required_pull_request_reviews":{},"required_status_checks":{"contexts":["kipi/reviewer-approved"]}}'; exit 0 ;;
  "api repos/"*)             echo "main"; exit 0 ;;
esac
exit 0
GHEOF
chmod +x "$STUB/gh"
export PATH="$STUB:$PATH"

# One opted-in repo whose registry pin names a DIFFERENT repo than its origin, so
# preflight check `remote` refuses it on every tick, deterministically.
REG="$WORK/registry.json"
write_reg() {  # write_reg <pinned remote>
  cat > "$REG" <<JSON
{"instances":[
  {"name":"plainrepo","path":"$PLAIN","has_git":true,
   "dispatch":{"enabled":true,"expected_remote":"$1"}}
]}
JSON
}
write_reg "https://github.com/assafkip/not-plainrepo.git"

# The consumer under test lives beside the preflight in the fixture home repo,
# which is where the dispatcher resolves it ($REPO/q-system/.q-system/scripts).
cp "$ROOT/q-system/.q-system/scripts/dispatch-refusals.py" "$HOMEREPO/q-system/.q-system/scripts/"

NOTES="$WORK/notify-calls.txt"; : > "$NOTES"
cat > "$WORK/notify" <<EOF
#!/usr/bin/env bash
printf '%s\n' "\$1" >> "$NOTES"
exit 0
EOF
chmod +x "$WORK/notify"

mkdir -p "$WORK/home/.config/kipi"
DLOG="$WORK/home/.config/kipi/dispatch.log"
STATE="$WORK/home/.config/kipi/dispatch-refusals.tsv"
MARK="$WORK/home/.config/kipi/paged-preflight-plainrepo-remote"
T0=1800000000
# LIVE_PATTERN is pinned to a name no process has. The default counts every live
# converge on the machine running the suite, and a busy fleet made the first cut
# exit at "skip: 2 converge run(s) live" before pick_list ever ran.
run_dispatch() {  # run_dispatch <epoch>
  ( cd "$HOMEREPO" \
    && HOME="$WORK/home" KIPI_REPO="$HOMEREPO" \
       KIPI_DISPATCH_REGISTRY="$REG" \
       KIPI_DISPATCH_TARGETS="" \
       KIPI_DISPATCH_CURSOR="$WORK/cursor" \
       KIPI_DISPATCH_TURNLOCK="$WORK/turn.lock" \
       KIPI_NOTIFY="$WORK/notify" \
       KIPI_DISPATCH_NOW="$1" \
       KIPI_DISPATCH_LIVE_PATTERN="no-such-process-refusal-consumer-$$" \
       bash "$DISPATCH" ) >>"$WORK/stdout.txt" 2>&1
}
filed() { grep -c "refused plainrepo .* on check 'remote'" "$NOTES" 2>/dev/null || true; }
ctx() { echo "      notify calls:"; cut -c1-200 "$NOTES" | tail -5 | sed 's/^/        /'
        echo "      log:"; tail -8 "$DLOG" 2>/dev/null | cut -c1-200 | sed 's/^/        /'; }

# --- 1. refused, first tick: nothing filed ---------------------------------
run_dispatch "$T0"
grep -q "preflight REFUSED plainrepo" "$DLOG" \
  || { ctx; fail "the fixture repo was not refused, so nothing below tests a refusal"; }
grep -q "FAIL remote" "$DLOG" || { ctx; fail "the refusal is not the remote check the fixture sets up"; }
[ "$(filed)" = 0 ] || { ctx; fail "a FIRST refusal filed an alert; the consumer must wait 12h"; }
ok "a first refusal is logged and files nothing"

# --- 2. 11h later, still refused: nothing filed ------------------------------
run_dispatch "$((T0 + 11 * 3600))"
[ "$(filed)" = 0 ] || { ctx; fail "an 11h refusal filed an alert; that would file every measured transient"; }
ok "an 11h refusal files nothing"

# --- 3. 13h: ONE alert, naming the repo and the check ------------------------
run_dispatch "$((T0 + 13 * 3600))"
[ "$(filed)" = 1 ] || { ctx; fail "a 13h refusal filed $(filed) alert(s), want exactly 1"; }
[ -f "$MARK" ] || { ctx; fail "no page key at $MARK, so a pass has nothing to clear"; }
ok "a 13h refusal files one alert naming plainrepo and check 'remote'"

# --- 4. still refused, inside the re-ping window: no second alert ------------
run_dispatch "$((T0 + 14 * 3600))"
[ "$(filed)" = 1 ] || { ctx; fail "a repeat tick filed again ($(filed) alerts); one per state, not one per tick"; }
ok "a repeat refused tick files nothing more"

# --- 5. fixed: the pass clears the row and the key ---------------------------
write_reg "https://github.com/assafkip/plainrepo.git"
BEFORE="$(wc -l < "$DLOG")"
run_dispatch "$((T0 + 15 * 3600))"
# Only this run's lines: the earlier refused ticks are still in the log.
tail -n +"$((BEFORE + 1))" "$DLOG" | grep -q "entering plainrepo" \
  || { ctx; fail "the fixed repo was not entered, so the clear path was never reached"; }
grep -qF "plainrepo	" "$STATE" 2>/dev/null && { ctx; fail "the pass left plainrepo's refusal row in $STATE"; }
[ -f "$MARK" ] && { ctx; fail "the pass left the page key, so a recurrence inside 24h would be swallowed"; }
ok "a pass clears the refusal row and the page key"

# --- 6. nothing leaked into the rotation -------------------------------------
# pick_list's stdout IS the rotation; a stray DUE/CLEARED line would be a repo.
grep -qE "entering (DUE|CLEARED)" "$DLOG" && { ctx; fail "a refusal_note line leaked into pick_list's stdout"; }
ok "no refusal_note output reached the rotation"

# --- 7. a kill-switched repo is off by decision: no alert, ever ---------------
# PR #681 r1 major. ~/.config/kipi/usage-pacer.py and the 2026-11-08 usage pause
# (both outside this repo) write .kipi-no-dispatch on purpose, and
# a repo's own permanent one is a decision too. The pin is correct here, so the
# ONLY refusal is the kill switch. Before the fix this filed at 13h and re-filed
# every 24h, telling Sana to undo the gate that protects client work.
KMARK="$WORK/home/.config/kipi/paged-preflight-plainrepo-kill-switch"
touch "$PLAIN/.kipi-no-dispatch"
BEFORE="$(wc -l < "$DLOG")"
for h in 16 29 41 54; do run_dispatch "$((T0 + h * 3600))"; done
tail -n +"$((BEFORE + 1))" "$DLOG" | grep -q "FAIL kill-switch" \
  || { ctx; fail "the kill-switched repo was not refused on kill-switch, so nothing here tests it"; }
tail -n +"$((BEFORE + 1))" "$DLOG" | grep -q "entering plainrepo" \
  && { ctx; fail "the kill-switched repo was entered"; }
grep -q "on check 'kill-switch'" "$NOTES" && { ctx; fail "a kill-switch refusal filed an alert"; }
[ -f "$KMARK" ] && { ctx; fail "a kill-switch refusal left a page key at $KMARK"; }
grep -q "kill-switch" "$STATE" 2>/dev/null && { ctx; fail "a kill-switch refusal started a clock in $STATE"; }
ok "a kill-switched repo refused for 38h files nothing and starts no clock"
rm -f "$PLAIN/.kipi-no-dispatch"

# --- 7. GITHUB'S LIMIT IS NOT BAD CREDENTIALS (ASK-7444) ----------------------
# 2026-12-23, 6:46 PM PT: the GraphQL limit was used up and three repos were refused on
# "credentials", so 35 to 53 tickets waited on a login that was fine.
cp "$ROOT/q-system/.q-system/scripts/gh_read.py" "$HOMEREPO/q-system/.q-system/scripts/"
export GITHUB_LIMIT="$WORK/github-limit" KIPI_GH_READS_DIR="$WORK/github-reads"
BEFORE="$(wc -l < "$DLOG")"
echo graphql > "$GITHUB_LIMIT"
for h in 60 61; do run_dispatch "$((T0 + h * 3600))"; done
tail -n +"$((BEFORE + 1))" "$DLOG" | grep -q "entering plainrepo" \
  || { ctx; fail "with only the GraphQL limit used up the repo was not entered"; }
ok "GraphQL limit used up: the repo is still entered"

BEFORE="$(wc -l < "$DLOG")"
echo all > "$GITHUB_LIMIT"
for h in 62 63 75 76; do run_dispatch "$((T0 + h * 3600))"; done
NEW="$(tail -n +"$((BEFORE + 1))" "$DLOG")"
grep -q "FAIL could-not-read: .*could not read GitHub.*limit resets at 6:58:35 PM PT" <<<"$NEW" \
  || { ctx; fail "a pass with every read refused did not say could not read, with the reset time"; }
grep -qE "FAIL (credentials|branch-protection)" <<<"$NEW" && { ctx; fail "a refused read was reported as a fault of the repo"; }
grep -q "could-not-read" "$NOTES" "$STATE" 2>/dev/null && { ctx; fail "GitHub's limit filed an alert or started a clock"; }
rm -f -- "$GITHUB_LIMIT"
ok "every read refused: the pass says could not read and files nothing"

# The worker could not list the open PRs: that is not an empty queue.
cp "$HOMEREPO/kipi" "$WORK/kipi.keep"
printf '#!/usr/bin/env bash\necho "worker: 90 ready issue(s)"\necho "open PRs: could not list the open own PRs in o/r (gh). GitHub does not answer, so nothing starts this run."\n' > "$HOMEREPO/kipi"
BEFORE="$(wc -l < "$DLOG")"
run_dispatch "$((T0 + 80 * 3600))"
NEW="$(tail -n +"$((BEFORE + 1))" "$DLOG")"
grep -q "could not read GitHub, so nothing started here (90 ready issue)" <<<"$NEW" \
  || { ctx; fail "a worker that could not read GitHub was not reported as could not read"; }
grep -q "nothing ready" <<<"$NEW" && { ctx; fail "a pass that could not read GitHub still said nothing ready"; }
cp "$WORK/kipi.keep" "$HOMEREPO/kipi"
ok "the worker could not read GitHub: the pass says so, not nothing ready"

printf '{"instances":[]}\n' > "$WORK/registry-empty.json"
cat > "$HOMEREPO/q-system/.q-system/scripts/review-redrive.py" <<'PY'
import os, sys
with open(os.environ["REDRIVE_PROBE"], "a") as f:
    f.write(" ".join(sys.argv[1:]) + "\n")
PY
redrive_probe() {
  ( cd "$HOMEREPO" \
    && HOME="$WORK/home" KIPI_REPO="$HOMEREPO" \
       KIPI_DISPATCH_REGISTRY="$WORK/registry-empty.json" \
       KIPI_DISPATCH_TARGETS="" \
       KIPI_DISPATCH_CURSOR="$WORK/cursor9" KIPI_DISPATCH_TURNLOCK="$WORK/turn9.lock" \
       KIPI_NOTIFY="$WORK/notify" KIPI_DISPATCH_NOW="$1" \
       KIPI_DISPATCH_LIVE_PATTERN="no-such-process-redrive-probe-$$" \
       REDRIVE_PROBE="$WORK/redrive.calls" \
       bash "$DISPATCH" ) >>"$WORK/stdout.txt" 2>&1
}
rm -f "$WORK/redrive.calls"
redrive_probe "$((T0 + 71 * 3600))"
[ -s "$WORK/redrive.calls" ] \
  || fail "control: an unpaused home repo never reached review-redrive, so this tests nothing"
printf 'usage-pacer: weekly cap\n' > "$HOMEREPO/.kipi-no-dispatch"
rm -f "$WORK/redrive.calls"
redrive_probe "$((T0 + 72 * 3600))"
[ ! -e "$WORK/redrive.calls" ] \
  || fail "review-redrive ran with the home repo paused: $(tr '\n' '|' < "$WORK/redrive.calls")"
unlink "$HOMEREPO/.kipi-no-dispatch"
ok "a paused home repo exits before review-redrive runs"

# --- 8. the pacer pause stops the repo the dispatcher runs from (ASK-5803) ---
# usage-pacer.py writes .kipi-no-dispatch into the pinned dispatch checkout, which
# IS $REPO. pick_list used to hand $REPO back before any switch check, so the pause
# stopped every repo but this one. KIPI_DISPATCH_PICK_DRY prints pick_list's result
# and exits, so this reads the rotation itself, not a log line.
picks() {
  ( cd "$HOMEREPO" \
    && HOME="$WORK/home" KIPI_REPO="$HOMEREPO" KIPI_DISPATCH_PICK_DRY=1 \
       KIPI_DISPATCH_REGISTRY="$REG" KIPI_DISPATCH_TARGETS="" \
       KIPI_DISPATCH_CURSOR="$WORK/cursor8" KIPI_DISPATCH_TURNLOCK="$WORK/turn8.lock" \
       KIPI_NOTIFY="$WORK/notify" KIPI_DISPATCH_NOW="$((T0 + 70 * 3600))" \
       KIPI_DISPATCH_LIVE_PATTERN="no-such-process-refusal-consumer-$$" \
       bash "$DISPATCH" 2>/dev/null )
}
printf '%s\n' "$(picks)" | cut -f2 | grep -qxF "$HOMEREPO" \
  || fail "control: the home repo is not in the rotation without the switch, so nothing below tests the pause"
printf 'usage-pacer: weekly cap\n' > "$HOMEREPO/.kipi-no-dispatch"
BEFORE="$(wc -l < "$DLOG" 2>/dev/null || echo 0)"
printf '%s\n' "$(picks)" | cut -f2 | grep -qxF "$HOMEREPO" \
  && fail "the home repo stayed in the rotation with .kipi-no-dispatch present"
tail -n +"$((BEFORE + 1))" "$DLOG" | grep -q "paused by .kipi-no-dispatch.*usage-pacer: weekly cap" \
  || fail "the pause log line does not carry the reason written in the switch file"
unlink "$HOMEREPO/.kipi-no-dispatch"
printf '%s\n' "$(picks)" | cut -f2 | grep -qxF "$HOMEREPO" \
  || fail "removing the switch did not put the home repo back in the rotation"
ok "a .kipi-no-dispatch in the home repo takes it out of the rotation, and removing it puts it back"

echo "PASS ($PASS checks) test-dispatch-refusal-consumer.sh"
