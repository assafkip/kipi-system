#!/usr/bin/env bash
# A branch refusal costs one tick, not every tick (ASK-3993, sp-c0c71ad1).
#
# WHY THIS EXISTS. branch_guard (ASK-358) refuses a dispatch whose issue has an
# open PR on a branch converge would not commit into. It used to be
# `branch_guard || exit 0`, and nothing in the loop changed its condition, so the
# next tick picked the same thing and refused again. On 2026-11-08 from 15:02:43Z
# a stopped lane PR (#647, on sana/ask-3985-self-cap) was offered as reviewer
# rework every tick and the whole queue waited until a person closed the PR.
#
# WHAT IS PINNED:
#   U. the refusing tick, cut from the shipped script by its own lines: a fresh
#      pick is set aside for a day; a reviewer redrive and a red-CI redrive also
#      spend their attempt at that head through mark-dispatched; the one writer
#      keeps live entries, drops expired ones and never duplicates an issue;
#   F. through the REAL dispatcher: the next tick hands the set-aside list to the
#      worker pick as KIPI_PICK_EXCLUDE, and an entry older than a day is not
#      handed on, so the guard re-tests that issue.
# The worker side (KIPI_PICK_EXCLUDE leaves an issue out of the fresh pick, never
# an explicit --issue) is pinned in test-worker-priority-order.sh.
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
WORK="$(mktemp -d)"
# THE LANE RULE READS NOTHING LIVE HERE (ASK-4095): an empty ticket table and
# lanes dir, so no run reaches Linear or the real ~/.config/kipi/lanes.
printf '{}' > "$WORK/lane-tickets.json"; mkdir -p "$WORK/lanes"
export KIPI_LANE_TICKETS="$WORK/lane-tickets.json" KIPI_LANES_DIR="$WORK/lanes"
trap 'rm -rf "$WORK"' EXIT
export KIPI_NOTIFY=/usr/bin/true

echo "== branch refusal exit (dispatcher under test: $DISPATCH)"

# --- U. the refusing tick, cut from the shipped script ----------------------
# Both pieces are cut by their own lines, never restated: the helper block by its
# markers, the refusal by `if ! branch_guard; then` to the first `fi` at column 0.
HELPERS="$WORK/helpers.sh"; REFUSAL="$WORK/refusal.sh"
sed -n '/^# --- BRANCH REFUSAL EXIT/,/^# --- END BRANCH REFUSAL EXIT ---$/p' "$DISPATCH" > "$HELPERS"
sed -n '/^if ! branch_guard; then$/,/^fi$/p' "$DISPATCH" > "$REFUSAL"
grep -q '^branch_refused_record()' "$HELPERS" && grep -q 'mark-dispatched' "$REFUSAL" || {
  bad "the shipped script carries the branch refusal exit" \
      "helpers: $(wc -l < "$HELPERS") lines, refusal: $(wc -l < "$REFUSAL") lines"
  echo; echo "-------- $PASS passed, $FAIL failed --------"; exit 1; }

# The two redrive ledgers, as recorders: argv is what the refusal DID.
printf '#!/usr/bin/env python3\nimport sys\nopen(sys.argv[0] + ".calls", "a").write(" ".join(sys.argv[1:]) + "\\n")\n' > "$WORK/ci-redrive.py"
cp "$WORK/ci-redrive.py" "$WORK/review-redrive.py"

refuse() {  # refuse <ci|review|fresh>: one refusing tick, in a subshell (it exits)
  ( HOME="$WORK/uhome"; LOG="$WORK/u.log"; export HOME
    say() { printf 'SAY %s\n' "$*" >> "$WORK/u.say"; }
    branch_guard() { return 1; }
    REDRIVE="$WORK/ci-redrive.py"; REVIEW_REDRIVE="$WORK/review-redrive.py"
    NEXT="ASK-7"
    REDRIVE_NEXT=""; REDRIVE_SIG=""; REDRIVE_SHA=""
    REVIEW_ACTION=""; REVIEW_NEXT=""; REVIEW_PR=""; REVIEW_SHA=""
    case "$1" in
      ci)     REDRIVE_NEXT="ASK-7"; REDRIVE_SIG="sig-1"; REDRIVE_SHA="cafe01" ;;
      review) REVIEW_ACTION="rework"; REVIEW_NEXT="ASK-7"; REVIEW_PR="647"; REVIEW_SHA="1fa746eb" ;;
    esac
    # shellcheck disable=SC1090
    . "$HELPERS"
    # shellcheck disable=SC1090
    . "$REFUSAL"
    echo "FELL THROUGH"
  ) > "$WORK/u.out" 2>&1
}
ledger() { cat "$WORK/uhome/.config/kipi/dispatch-branch-refused.tsv" 2>/dev/null; }
reset_u() { rm -rf "$WORK/uhome"; mkdir -p "$WORK/uhome/.config/kipi"; : > "$WORK/u.say"
            : > "$WORK/ci-redrive.py.calls"; : > "$WORK/review-redrive.py.calls"; }

reset_u; refuse fresh
if grep -q 'FELL THROUGH' "$WORK/u.out"; then
  bad "U1: a refusal ends the tick" "$(cat "$WORK/u.out")"
elif [ "$(ledger | cut -f1)" = "ASK-7" ] && [ ! -s "$WORK/ci-redrive.py.calls" ] && [ ! -s "$WORK/review-redrive.py.calls" ]; then
  ok "U1: a refused fresh pick is set aside for a day, ends the tick, and spends no redrive attempt"
else
  bad "U1: a refused fresh pick is set aside" "ledger: [$(ledger | tr '\n' '|')] ci: [$(cat "$WORK/ci-redrive.py.calls")] review: [$(cat "$WORK/review-redrive.py.calls")]"
fi
grep -q 'SAY branch refusal: ASK-7 is set aside for a day' "$WORK/u.say" \
  && ok "U1b: the log says the issue is set aside and why the queue moves" \
  || bad "U1b: the log names the set-aside" "$(cat "$WORK/u.say")"

reset_u; refuse review
[ "$(cat "$WORK/review-redrive.py.calls")" = "mark-dispatched --issue ASK-7 --action rework --pr 647 --head-sha 1fa746eb" ] \
  && [ "$(ledger | cut -f1)" = "ASK-7" ] \
  && ok "U2: a refused reviewer redrive spends that PR attempt at this head, and is set aside" \
  || bad "U2: a refused reviewer redrive spends its attempt" "calls: [$(cat "$WORK/review-redrive.py.calls")] ledger: [$(ledger | tr '\n' '|')]"

reset_u; refuse ci
[ "$(cat "$WORK/ci-redrive.py.calls")" = "mark-dispatched --issue ASK-7 --signature sig-1 --head-sha cafe01" ] \
  && [ "$(ledger | cut -f1)" = "ASK-7" ] \
  && ok "U3: a refused red-CI redrive spends its attempt at this head, and is set aside" \
  || bad "U3: a refused red-CI redrive spends its attempt" "calls: [$(cat "$WORK/ci-redrive.py.calls")] ledger: [$(ledger | tr '\n' '|')]"

# The one writer: keeps a live entry, drops an expired one, refreshes a repeat.
reset_u
NOW="$(date +%s)"
printf 'ASK-5\t%s\nASK-6\t%s\nASK-7\t%s\n' "$NOW" "$((NOW - 90000))" "$((NOW - 100))" \
  > "$WORK/uhome/.config/kipi/dispatch-branch-refused.tsv"
refuse fresh
L="$(ledger | cut -f1 | tr '\n' ' ')"
N7="$(ledger | grep -c '^ASK-7	')"
[ "$L" = "ASK-5 ASK-7 " ] && [ "$N7" = "1" ] \
  && ok "U4: the writer keeps a live entry, drops one older than a day, and never duplicates an issue" \
  || bad "U4: the writer keeps, drops and refreshes" "ledger ids: [$L], ASK-7 rows: $N7"

# --- U5. the hold ends when the refused PR is gone (ASK-7509) ---------------
GHBIN="$WORK/ghbin"; mkdir -p "$GHBIN"
gh_stub() {  # gh_stub <json-file> <rc>
  cat > "$GHBIN/gh" <<EOF
#!/usr/bin/env bash
printf 'call\n' >> "$WORK/gh.calls"
cat "$1"
exit "$2"
EOF
  chmod +x "$GHBIN/gh"
}
HOME_REPO="$WORK/home-repo"; mkdir -p "$HOME_REPO"
HOLD_REPO="$WORK/hold-repo"; mkdir -p "$HOLD_REPO"
active() {
  ( HOME="$WORK/uhome"; export HOME
    PATH="$GHBIN:$PATH"; export PATH
    REPO="${CAP_REPO_UNDER_TEST:-$ROOT}"; export REPO
    CAP_LADDER_STATE="$WORK/ladder-state.json"; export CAP_LADDER_STATE
    say() { :; }
    cd "$HOME_REPO" || exit 1
    before="$(cat "$REFUSED")"
    . "$HELPERS" >/dev/null 2>&1
    printf '%s' "$before" > "$REFUSED"
    : > "$WORK/gh.calls"
    branch_refused_active )
}
reset_active() { reset_u; rm -f "$WORK/ladder-state.json"; : > "$WORK/gh.calls"; }
REFUSED="$WORK/uhome/.config/kipi/dispatch-branch-refused.tsv"

reset_active
printf 'ASK-7\t%s\t%s\n' "$NOW" "$HOLD_REPO" > "$REFUSED"
printf '[]\n' > "$WORK/prs.json"; gh_stub "$WORK/prs.json" 0
OUT="$(active)"
[ -z "$OUT" ] && [ ! -s "$REFUSED" ] \
  && ok "U5a: a held issue whose PR is closed leaves BRANCH_EXCLUDE and the ledger" \
  || bad "U5a: the closed PR drops the hold" "out: [$OUT] ledger: [$(ledger | tr '\n' '|')]"

reset_active
printf 'ASK-7\t%s\t%s\n' "$NOW" "$HOLD_REPO" > "$REFUSED"
printf '[{"number":1272,"headRefName":"sana/ask-7-stall-net-chief","title":"Stall net (ASK-7)","isCrossRepository":false}]\n' > "$WORK/prs.json"
gh_stub "$WORK/prs.json" 0
OUT="$(active)"
[ "$OUT" = "ASK-7" ] \
  && ok "U5b: a held issue whose mismatched PR is still open stays held" \
  || bad "U5b: the open mismatched PR keeps the hold" "out: [$OUT]"

reset_active
printf 'ASK-7\t%s\t%s\n' "$NOW" "$HOLD_REPO" > "$REFUSED"
gh_stub "$WORK/prs.json" 1
OUT="$(active)"
[ "$OUT" = "ASK-7" ] && [ "$(ledger | cut -f1)" = "ASK-7" ] \
  && ok "U5c: a gh failure keeps the existing hold (fail closed)" \
  || bad "U5c: a gh failure clears nothing" "out: [$OUT] ledger: [$(ledger | tr '\n' '|')]"

reset_active
printf 'ASK-7\t%s\t%s\nASK-8\t%s\t%s\n' "$NOW" "$HOLD_REPO" "$NOW" "$HOLD_REPO" > "$REFUSED"
printf '[{"number":1272,"headRefName":"sana/ask-7-stall-net-chief","title":"Stall net (ASK-7)","isCrossRepository":false}]\n' > "$WORK/prs.json"
gh_stub "$WORK/prs.json" 0
OUT="$(active)"
[ "$OUT" = "ASK-7" ] && [ "$(wc -l < "$WORK/gh.calls" | tr -d ' ')" = "1" ] \
  && ok "U5d: two held issues share one gh call, and only the one still mismatched stays held" \
  || bad "U5d: one shared gh call, one surviving hold" "out: [$OUT] gh calls: $(wc -l < "$WORK/gh.calls" | tr -d ' ')"

reset_active
printf 'ASK-7\t%s\t%s\n' "$NOW" "$HOLD_REPO" > "$REFUSED"
printf 'this is not json\n' > "$WORK/prs.json"; gh_stub "$WORK/prs.json" 0
OUT="$(active)"
[ "$OUT" = "ASK-7" ] && [ "$(ledger | cut -f1)" = "ASK-7" ] \
  && ok "U5e: an unreadable board from a successful gh keeps the hold" \
  || bad "U5e: malformed gh output clears nothing" "out: [$OUT] ledger: [$(ledger | tr '\n' '|')]"

reset_active
printf 'ASK-7\t%s\t%s\n' "$NOW" "$HOLD_REPO" > "$REFUSED"
printf '[{"number":666,"headRefName":"sana/evil","title":"Attacker title (ASK-7)","isCrossRepository":true}]\n' > "$WORK/prs.json"
gh_stub "$WORK/prs.json" 0
OUT="$(active)"
[ -z "$OUT" ] \
  && ok "U5f: a fork PR is not evidence that this issue's mismatched PR is still open" \
  || bad "U5f: the fork does not hold the issue" "out: [$OUT]"

reset_active
printf 'ASK-7\t%s\t%s\n' "$NOW" "$HOLD_REPO" > "$REFUSED"
printf '[{"number":92,"headRefName":"sana/ask-7","title":"Ordinary (ASK-7)","isCrossRepository":false}]\n' > "$WORK/prs.json"
gh_stub "$WORK/prs.json" 0
OUT="$(active)"
[ -z "$OUT" ] \
  && ok "U5g: an open PR already on the converge branch is not a mismatch" \
  || bad "U5g: the converge-branch PR clears the hold" "out: [$OUT]"

reset_active
printf 'ASK-7\t%s\t%s\n' "$NOW" "$HOLD_REPO" > "$REFUSED"
printf 'null\n' > "$WORK/prs.json"; gh_stub "$WORK/prs.json" 0
OUT="$(active)"
[ "$OUT" = "ASK-7" ] \
  && ok "U5h: valid JSON that is not a PR list keeps the hold" \
  || bad "U5h: a non-list board clears nothing" "out: [$OUT]"

reset_active
printf 'ASK-7\t%s\t%s\n' "$NOW" "$HOLD_REPO" > "$REFUSED"
printf '[{"number":91,"headRefName":"sana/ask-7-stall-net-chief","title":"Stall net (ASK-7)"}]\n' > "$WORK/prs.json"
gh_stub "$WORK/prs.json" 0
OUT="$(active)"
[ "$OUT" = "ASK-7" ] \
  && ok "U5i: an unstated head provenance keeps the hold (fail closed)" \
  || bad "U5i: an unstated provenance is not proof the mismatch is gone" "out: [$OUT]"

# A hold names the repo whose board can end it. The dispatcher's cwd is the home
# repo forever (kipi-dispatch.sh:205), so an unscoped `gh pr list` answers about
# the wrong repo for every client hold. These two cases make the home and client
# boards disagree in both directions.
CLIENT_REPO="$WORK/client-repo"; mkdir -p "$CLIENT_REPO"
gh_stub_by_cwd() {
  cat > "$GHBIN/gh" <<EOF
#!/usr/bin/env bash
printf 'call %s\n' "\$PWD" >> "$WORK/gh.calls"
case "\$PWD" in
  "$CLIENT_REPO") cat "$WORK/client-prs.json" ;;
  *) cat "$WORK/home-prs.json" ;;
esac
exit 0
EOF
  chmod +x "$GHBIN/gh"
}

reset_active
printf 'ASK-7\t%s\t%s\n' "$NOW" "$CLIENT_REPO" > "$REFUSED"
printf '[]\n' > "$WORK/home-prs.json"
printf '[{"number":1272,"headRefName":"sana/ask-7-stall-net-chief","title":"Stall net (ASK-7)","isCrossRepository":false}]\n' > "$WORK/client-prs.json"
gh_stub_by_cwd
OUT="$(active)"
[ "$OUT" = "ASK-7" ] && [ "$(cat "$WORK/gh.calls")" = "call $CLIENT_REPO" ] \
  && ok "U5j: a client-repo hold is decided on the client board, not the home board" \
  || bad "U5j: the home board must not clear a client hold" "out: [$OUT] gh calls: [$(cat "$WORK/gh.calls" | tr '\n' '|')]"

reset_active
printf 'ASK-7\t%s\t%s\n' "$NOW" "$CLIENT_REPO" > "$REFUSED"
printf '[{"number":1272,"headRefName":"sana/ask-7-stall-net-chief","title":"Stall net (ASK-7)","isCrossRepository":false}]\n' > "$WORK/home-prs.json"
printf '[]\n' > "$WORK/client-prs.json"
gh_stub_by_cwd
OUT="$(active)"
[ -z "$OUT" ] && [ ! -s "$REFUSED" ] && [ "$(cat "$WORK/gh.calls")" = "call $CLIENT_REPO" ] \
  && ok "U5k: a closed client PR clears the hold even while the home board has a mismatch" \
  || bad "U5k: the client board clears its own hold" "out: [$OUT] ledger: [$(ledger | tr '\n' '|')] gh calls: [$(cat "$WORK/gh.calls" | tr '\n' '|')]"

reset_active
printf 'ASK-7\t%s\n' "$NOW" > "$REFUSED"
printf '[]\n' > "$WORK/prs.json"; gh_stub "$WORK/prs.json" 0
OUT="$(active)"
[ "$OUT" = "ASK-7" ] && [ "$(ledger | cut -f1)" = "ASK-7" ] \
  && ok "U5l: a legacy hold with no repo is kept, never decided on the home board" \
  || bad "U5l: a legacy hold fails closed" "out: [$OUT] ledger: [$(ledger | tr '\n' '|')]"

OTHER_REPO="$WORK/other-repo"; mkdir -p "$OTHER_REPO"
cat > "$GHBIN/gh" <<EOF
#!/usr/bin/env bash
printf 'call %s\n' "\$PWD" >> "$WORK/gh.calls"
case "\$PWD" in
  "$CLIENT_REPO") cat "$WORK/client-prs.json"; exit 1 ;;
  "$OTHER_REPO") cat "$WORK/other-prs.json"; exit 0 ;;
  *) cat "$WORK/home-prs.json"; exit 0 ;;
esac
EOF
chmod +x "$GHBIN/gh"
reset_active
printf 'ASK-7\t%s\t%s\nASK-8\t%s\t%s\n' "$NOW" "$CLIENT_REPO" "$NOW" "$OTHER_REPO" > "$REFUSED"
printf '[]\n' > "$WORK/client-prs.json"
printf '[]\n' > "$WORK/other-prs.json"
printf '[]\n' > "$WORK/home-prs.json"
OUT="$(active)"
[ "$OUT" = "ASK-7" ] && [ "$(ledger | cut -f1)" = "ASK-7" ] \
  && [ "$(wc -l < "$WORK/gh.calls" | tr -d ' ')" = "2" ] \
  && grep -qx "call $CLIENT_REPO" "$WORK/gh.calls" \
  && grep -qx "call $OTHER_REPO" "$WORK/gh.calls" \
  && ok "U5m: a gh failure keeps that repo's hold while another repo's closed PR clears" \
  || bad "U5m: failure is scoped to its repo" "out: [$OUT] ledger: [$(ledger | tr '\n' '|')] gh calls: [$(cat "$WORK/gh.calls" | tr '\n' '|')]"

reset_active
( HOME="$WORK/uhome"; export HOME
  PATH="$GHBIN:$PATH"; export PATH
  say() { :; }
  cd "$HOME_REPO" || exit 1
  . "$HELPERS" >/dev/null 2>&1
  branch_refused_record "ASK-7" "$HOLD_REPO" )
printf '[]\n' > "$WORK/prs.json"; gh_stub "$WORK/prs.json" 0
OUT="$(active)"
[ -z "$OUT" ] && [ ! -s "$REFUSED" ] \
  && ok "U5n: a hold written with its repo clears on that repo's board" \
  || bad "U5n: the writer records the repo the next tick queries" "out: [$OUT] ledger: [$(ledger | tr '\n' '|')]"

# --- U5o-q. a finish taken after a refusal ends that set-aside (ASK-7973) ----
write_finish() {  # write_finish <issue> <epoch>
  python3 - "$WORK/ladder-state.json" "$1" "$2" <<'PY'
import json, sys
from datetime import datetime, timezone
path, issue, epoch = sys.argv[1], sys.argv[2], int(sys.argv[3])
with open(path, "w", encoding="utf-8") as fh:
    json.dump({
        issue: {"finish": {
            "branch": "sana/" + issue.lower() + "-finish",
            "at": datetime.fromtimestamp(epoch, timezone.utc).isoformat(),
        }},
        "ASK-OTHER": {"finish": {
            "branch": "sana/other",
            "at": datetime.fromtimestamp(epoch + 1, timezone.utc).isoformat(),
        }},
    }, fh)
PY
}
MISMATCH_BOTH='[{"number":1272,"headRefName":"sana/ask-7-stall","title":"Stall (ASK-7)","isCrossRepository":false},{"number":1273,"headRefName":"sana/ask-8-stall","title":"Stall (ASK-8)","isCrossRepository":false}]'

reset_active
T="$NOW"
write_finish ASK-7 "$((T + 100))"
printf 'ASK-7\t%s\t%s\nASK-8\t%s\t%s\n' "$T" "$HOLD_REPO" "$T" "$HOLD_REPO" > "$REFUSED"
printf '%s\n' "$MISMATCH_BOTH" > "$WORK/prs.json"; gh_stub "$WORK/prs.json" 0
OUT="$(active)"
[ "$OUT" = "ASK-8" ] && [ "$(ledger | cut -f1)" = "ASK-8" ] \
  && ok "U5o: a finish later than its refusal drops that hold from the output and the ledger" \
  || bad "U5o: the later finish drops the hold" "out: [$OUT] ledger: [$(ledger | tr '\n' '|')]"

reset_active
T="$NOW"
write_finish ASK-7 "$((T - 100))"
printf 'ASK-7\t%s\t%s\nASK-8\t%s\t%s\n' "$T" "$HOLD_REPO" "$T" "$OTHER_REPO" > "$REFUSED"
printf '%s\n' "$MISMATCH_BOTH" > "$WORK/prs.json"; gh_stub "$WORK/prs.json" 0
OUT="$(active)"
[ "$OUT" = "ASK-7 ASK-8" ] && [ "$(ledger | cut -f1 | tr '\n' ' ')" = "ASK-7 ASK-8 " ] \
  && ok "U5p: a refusal newer than the finish keeps the issue set aside" \
  || bad "U5p: the newer refusal keeps the hold" "out: [$OUT] ledger: [$(ledger | tr '\n' '|')]"

reset_active
printf 'this is not json\n' > "$WORK/ladder-state.json"
printf 'ASK-7\t%s\t%s\nASK-8\t%s\t%s\n' "$NOW" "$HOLD_REPO" "$NOW" "$OTHER_REPO" > "$REFUSED"
printf '%s\n' "$MISMATCH_BOTH" > "$WORK/prs.json"; gh_stub "$WORK/prs.json" 0
OUT="$(active)"
[ "$OUT" = "ASK-7 ASK-8" ] && [ "$(ledger | cut -f1 | tr '\n' ' ')" = "ASK-7 ASK-8 " ] \
  && ok "U5q: a broken ladder state drops no hold" \
  || bad "U5q: a broken state keeps both holds" "out: [$OUT] ledger: [$(ledger | tr '\n' '|')]"

reset_active
T="$NOW"
write_finish ASK-7 "$((T + 100))"
printf 'ASK-7\t%s\t%s\n' "$T" "$HOLD_REPO" > "$REFUSED"
printf '[]\n' > "$WORK/prs.json"; gh_stub "$WORK/prs.json" 0
OUT="$(active)"
[ -z "$OUT" ] && [ ! -s "$REFUSED" ] && [ ! -s "$WORK/gh.calls" ] \
  && ok "U5r: dropping the last hold empties the ledger, and asks GitHub nothing" \
  || bad "U5r: the last dropped hold leaves the ledger" "out: [$OUT] ledger: [$(ledger | tr '\n' '|')] gh: [$(cat "$WORK/gh.calls")]"

reset_active
printf 'ASK-7\t%s\t%s\nASK-8\t%s\t%s\nASK-9\t%s\t%s\n' "$NOW" "$HOLD_REPO" "$NOW" "$HOLD_REPO" "$NOW" "$HOLD_REPO" > "$REFUSED"
printf '%s\n' "$MISMATCH_BOTH" > "$WORK/prs.json"; gh_stub "$WORK/prs.json" 0
OUT="$(active)"
[ "$OUT" = "ASK-7 ASK-8" ] && [ "$(ledger | cut -f1 | tr '\n' ' ')" = "ASK-7 ASK-8 " ] \
  && ok "U5w: of three holds in one repo the cleared one leaves the ledger, the other two stay" \
  || bad "U5w: the prune keeps exactly the standing holds" "out: [$OUT] ledger: [$(ledger | tr '\n' '|')]"

# Two repos make a keep list of two lines, the value macOS awk refuses in -v.
reset_active
printf 'ASK-7\t%s\t%s\nASK-8\t%s\t%s\nASK-9\t%s\t%s\n' "$NOW" "$HOLD_REPO" "$NOW" "$OTHER_REPO" "$NOW" "$HOLD_REPO" > "$REFUSED"
OUT="$(active)"
[ "$OUT" = "ASK-7 ASK-8" ] && [ "$(ledger | cut -f1 | tr '\n' ' ')" = "ASK-7 ASK-8 " ] \
  && ok "U5x: holds of two repos are pruned as well" \
  || bad "U5x: the prune with two repos" "out: [$OUT] ledger: [$(ledger | tr '\n' '|')]"

# The verb's own contract: the exit code is what makes a broken state fail closed.
printf '%s\n' '{"ASK-1":{"finish":{"branch":"sana/a","at":"2025-12-31T16:00:00-08:00"}},"ASK-2":{"finish":{"branch":"","at":"2026-01-01T00:00:00Z"}},"ASK-3":{"finish":{"branch":"b","at":"not-a-time"}},"ASK-4":{"finish":{"branch":"b","at":"2026-01-01T00:00:00"}}}' > "$WORK/ladder-state.json"
RC=0
OUT="$(TZ=America/Los_Angeles CAP_LADDER_STATE="$WORK/ladder-state.json" python3 "$ROOT/q-system/.q-system/scripts/cap_states.py" finish-times)" || RC=$?
[ "$RC" = 0 ] && [ "$OUT" = "$(printf 'ASK-1\t1767225600\nASK-4\t1767225600')" ] \
  && ok "U5s: finish-times reads offsets, treats a missing offset as UTC, and skips bad rows" \
  || bad "U5s: finish-times row selection" "rc=$RC out: [$OUT]"
printf 'not json\n' > "$WORK/ladder-state.json"
RC=0
OUT="$(CAP_LADDER_STATE="$WORK/ladder-state.json" python3 "$ROOT/q-system/.q-system/scripts/cap_states.py" finish-times 2>/dev/null)" || RC=$?
[ "$RC" = 3 ] && [ -z "$OUT" ] \
  && ok "U5t: a broken state exits 3 with no stdout" \
  || bad "U5t: a broken state is not a no-finish answer" "rc=$RC out: [$OUT]"
rm -- "$WORK/ladder-state.json"
RC=0
OUT="$(CAP_LADDER_STATE="$WORK/ladder-state.json" python3 "$ROOT/q-system/.q-system/scripts/cap_states.py" finish-times 2>/dev/null)" || RC=$?
[ "$RC" = 0 ] && [ -z "$OUT" ] \
  && ok "U5u: a missing state exits 0 with no stdout" \
  || bad "U5u: a missing state is no finish" "rc=$RC out: [$OUT]"

FAKE_CAP_REPO="$WORK/fake-cap-repo"; mkdir -p "$FAKE_CAP_REPO/q-system/.q-system/scripts"
cat > "$FAKE_CAP_REPO/q-system/.q-system/scripts/cap_states.py" <<'PY'
import os, sys
with open(os.environ["CAP_CALLS"], "a") as fh:
    fh.write("call\n")
print("ASK-7\t9999999999")
print("ASK-8\t9999999999")
sys.exit(3)
PY
: > "$WORK/cap.calls"
reset_active
printf 'ASK-7\t%s\t%s\nASK-8\t%s\t%s\n' "$NOW" "$HOLD_REPO" "$NOW" "$HOLD_REPO" > "$REFUSED"
printf '[]\n' > "$WORK/prs.json"; gh_stub "$WORK/prs.json" 1
CAP_REPO_UNDER_TEST="$FAKE_CAP_REPO"; CAP_CALLS="$WORK/cap.calls"
export CAP_REPO_UNDER_TEST CAP_CALLS
OUT="$(active)"
unset CAP_REPO_UNDER_TEST CAP_CALLS
[ "$OUT" = "ASK-7 ASK-8" ] && [ "$(ledger | cut -f1 | tr '\n' ' ')" = "ASK-7 ASK-8 " ] \
  && [ "$(wc -l < "$WORK/cap.calls" | tr -d ' ')" = 2 ] \
  && ok "U5v: a failed finish-times read drops nothing, and is asked once per call" \
  || bad "U5v: a failed read must keep both holds" "out: [$OUT] ledger: [$(ledger | tr '\n' '|')] calls: $(cat "$WORK/cap.calls")"

# --- M. the skip message must not advise a rename (ASK-2794) -----------------
# Renaming a PR's head branch closes the PR on GitHub (it happened to PR #507), so
# advice to "rename the branch" is advice to destroy the PR. branch_guard is cut
# from the shipped script and run down each of its three message paths.
BG="$WORK/branch_guard.sh"
awk '/^branch_guard\(\) \{$/ { on = 1 } on { print } on && $0 == "}" { exit }' "$DISPATCH" > "$BG"
grep -q 'converge would commit onto' "$BG" || { bad "M0: branch_guard cut from the shipped script"; }
printf '#!/usr/bin/env python3\nprint("sana/some-other-branch")\n' > "$WORK/branch-for.py"
guard_msg() {  # guard_msg <redrive|review|branchfor>
  : > "$WORK/m.say"
  ( LOG="$WORK/m.log"; NEXT="ASK-7"; REDRIVE_NEXT=""; REDRIVE_BRANCH=""; REDRIVE_PR=""
    REVIEW_ACTION=""; REVIEW_NEXT=""; REVIEW_BRANCH=""; REVIEW_PR=""; REVIEW_REDRIVE="/nonexistent"
    REPO="$ROOT"; HOME="$WORK/home"; CAP_LADDER_STATE="$WORK/ladder-state.json"
    printf '{}\n' > "$CAP_LADDER_STATE"
    TARGET_PATH="$WORK"
    say() { printf '%s' "$*" > "$WORK/m.say"; }; page_once() { :; }; page_clear() { :; }
    case "$1" in
      redrive) REDRIVE_NEXT="ASK-7"; REDRIVE_BRANCH="sana/other"; REDRIVE_PR=9 ;;
      review)  REVIEW_ACTION="rework"; REVIEW_NEXT="ASK-7"; REVIEW_BRANCH="sana/other"; REVIEW_PR=9 ;;
      branchfor) REVIEW_REDRIVE="$WORK/branch-for.py" ;;
    esac
    # shellcheck disable=SC1090
    . "$BG"; branch_guard ) >/dev/null 2>&1
  cat "$WORK/m.say" 2>/dev/null
}
for p in redrive review branchfor; do
  MSG="$(guard_msg "$p")"
  case "$MSG" in
    *"Rename the branch"*|*"reopen the PR"*) bad "M-$p: the skip message advises a rename" "$MSG" ;;
    *"open a new PR from a branch named sana/ask-7"*) ok "M-$p: the skip message advises a new PR on the expected branch, not a rename" ;;
    *) bad "M-$p: no usable skip message" "$MSG" ;;
  esac
done

# --- M2. the finish lane is the branch the guard expects (ASK-3829) ----------
FIN_REPO="$WORK/fin-repo"; mkdir -p "$FIN_REPO"
git init -q "$FIN_REPO"
git -C "$FIN_REPO" remote remove origin 2>/dev/null || true
git -C "$FIN_REPO" remote add origin "https://github.com/o/r.git"
FIN_BIN="$WORK/fin-bin"; mkdir -p "$FIN_BIN"
cat > "$FIN_BIN/gh" <<'GH'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$WORK/fin-gh.calls"
case "${GH_MODE:-open}" in
  fail) exit 1 ;;
  *) printf '9\n' ;;
esac
GH
chmod +x "$FIN_BIN/gh"
finish_guard() {  # finish_guard <state-json> <gh-mode>: the real guard and refusal
  printf '%s\n' "$1" > "$WORK/fin-state.json"
  reset_u
  : > "$WORK/u.say"; : > "$WORK/fin-gh.calls"
  ( HOME="$WORK/uhome"; LOG="$WORK/u.log"; PATH="$FIN_BIN:$PATH"
    REPO="$ROOT"; NEXT="ASK-7"; CAP_LADDER_STATE="$WORK/fin-state.json"
    TARGET_PATH="$FIN_REPO"; KIPI_GH_REPO_ARGS="-R o/r"
    REDRIVE="$WORK/ci-redrive.py"; REVIEW_REDRIVE="$WORK/review-redrive.py"
    export HOME WORK CAP_LADDER_STATE KIPI_GH_REPO_ARGS
    REDRIVE_NEXT="ASK-7"; REDRIVE_BRANCH="sana/ask-7-waits"; REDRIVE_PR=9; REDRIVE_SIG="sig-1"; REDRIVE_SHA="cafe01"
    REVIEW_ACTION=""; REVIEW_NEXT=""; REVIEW_BRANCH=""; REVIEW_PR=""; REVIEW_SHA=""
    GH_MODE="$2"; export GH_MODE
    say() { printf 'SAY %s\n' "$*" >> "$WORK/u.say"; }
    page_once() { :; }; page_clear() { :; }
    . "$HELPERS"; . "$BG"; . "$REFUSAL" )
}
FINISH='{"ASK-7":{"finish":{"branch":"sana/ask-7-waits","pr":9}}}'
finish_guard "$FINISH" open
[ ! -s "$WORK/u.say" ] && [ ! -s "$WORK/uhome/.config/kipi/dispatch-branch-refused.tsv" ] \
  && ok "M2a: an open PR on the finish row's branch is entered, not refused" \
  || bad "M2a: the finish branch is entered" "say: $(cat "$WORK/u.say") ledger: $(ledger | tr '\n' '|')"
grep -q -- '--head sana/ask-7-waits' "$WORK/fin-gh.calls" \
  && ok "M2b: the guard asks GitHub about the finish branch" \
  || bad "M2b: the open-PR read is for the finish branch" "$(cat "$WORK/fin-gh.calls")"

finish_guard '{}' open
grep -q 'converge would commit onto sana/ask-7 ' "$WORK/u.say" \
  && [ "$(ledger | cut -f1)" = "ASK-7" ] \
  && ok "M2c: without a finish row the guard still refuses the suffix PR on the lane" \
  || bad "M2c: no finish row keeps today's refusal" "say: $(cat "$WORK/u.say") ledger: $(ledger | tr '\n' '|')"

finish_guard "$FINISH" fail
[ ! -s "$WORK/uhome/.config/kipi/dispatch-branch-refused.tsv" ] \
  && grep -q 'could not read the finish' "$WORK/u.say" \
  && ok "M2d: a failed finish-branch read refuses the tick and records no day refusal" \
  || bad "M2d: a failed read is not set aside" "say: $(cat "$WORK/u.say") ledger: $(ledger | tr '\n' '|')"

# A crash of the reader exits 1, as every Python crash does. It is not "no finish".
export CAP_LADDER_GH='"'
finish_guard "$FINISH" open
unset CAP_LADDER_GH
grep -q 'could not read the finish' "$WORK/u.say" \
  && ok "M2e: a crash of the finish-branch reader is a failed read" \
  || bad "M2e: a crash was read as no finish" "say: $(cat "$WORK/u.say")"

# --- F. through the real dispatcher -----------------------------------------
# The client-refusal fixture, reduced to the home repo: the fixture `kipi` records
# the set-aside list it was handed and answers "no ready issues", so no tick
# launches anything.
command -v git >/dev/null || { echo "FATAL: git not on PATH"; exit 1; }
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
if [ "\${KIPI_PICK_PRIORITY:-0}" != "1" ]; then
  printf 'MAIN excl=[%s]\n' "\${KIPI_PICK_EXCLUDE:-}" >> "$WORK/kipi-calls.txt"
fi
echo "no ready issues"
exit 0
EOF
chmod +x "$HOMEREPO/kipi"
mkdir -p "$HOMEREPO/q-system/.q-system/scripts" "$HOMEREPO/.claude"
cp "$ROOT/q-system/.q-system/scripts/repo-preflight.sh" "$ROOT/q-system/.q-system/scripts/linear-worker.sh" \
   "$HOMEREPO/q-system/.q-system/scripts/"
printf '{"hooks":{}}\n' > "$HOMEREPO/.claude/settings.json"
G -C "$HOMEREPO" add -A; G -C "$HOMEREPO" commit -q -m "control code"; git -C "$HOMEREPO" push -q origin main
STUB="$WORK/bin"; mkdir -p "$STUB"
printf '#!/usr/bin/env bash\nexit 0\n' > "$STUB/gh"; chmod +x "$STUB/gh"
REG="$WORK/registry.json"; printf '{"instances":[]}\n' > "$REG"

run_dispatch() {
  ( cd "$HOMEREPO" \
    && PATH="$STUB:$PATH" HOME="$WORK/home" KIPI_REPO="$HOMEREPO" \
       KIPI_DISPATCH_REGISTRY="$REG" KIPI_DISPATCH_CURSOR="$WORK/cursor" \
       KIPI_DISPATCH_TURNLOCK="$WORK/turn.lock" KIPI_DISPATCH_LIVE_PATTERN="kipi-fixture-no-such-converge" KIPI_DISPATCH_LIVE_LEDGER="$WORK/live.tsv" KIPI_NOTIFY="/usr/bin/true" \
       bash "$DISPATCH" ) >> "$WORK/stdout.txt" 2>&1
}
new_tick() {  # new_tick <ledger rows...>: fresh home state carrying this ledger
  rm -rf "$WORK/home"; mkdir -p "$WORK/home/.config/kipi"
  : > "$WORK/kipi-calls.txt"; : > "$WORK/stdout.txt"
  printf '%s\n' "$@" | sed '/^$/d' > "$WORK/home/.config/kipi/dispatch-branch-refused.tsv"
}
DLOG="$WORK/home/.config/kipi/dispatch.log"
NOW="$(date +%s)"

new_tick "$(printf 'ASK-7\t%s' "$((NOW - 60))")"
run_dispatch
if grep -q '^MAIN excl=\[ASK-7\]$' "$WORK/kipi-calls.txt"; then
  ok "F1: the next tick hands the set-aside issue to the worker pick as KIPI_PICK_EXCLUDE"
else
  bad "F1: the next tick passes the set-aside list" "calls: [$(tr '\n' '|' < "$WORK/kipi-calls.txt")] log: $(tail -5 "$DLOG" 2>/dev/null | tr '\n' '|' | cut -c1-400)"
fi
grep -q 'set aside for a day after a branch refusal, left out of the fresh pick and the WIP rework pick: ASK-7' "$DLOG" 2>/dev/null \
  && ok "F1b: the tick says which issues it left out" \
  || bad "F1b: the tick names what it left out" "$(tail -5 "$DLOG" 2>/dev/null | tr '\n' '|' | cut -c1-400)"

new_tick "$(printf 'ASK-7\t%s' "$((NOW - 90000))")"
run_dispatch
if grep -q '^MAIN excl=\[\]$' "$WORK/kipi-calls.txt"; then
  ok "F2: an entry older than a day is not handed on, so the guard re-tests the issue"
else
  bad "F2: an expired entry is dropped" "calls: [$(tr '\n' '|' < "$WORK/kipi-calls.txt")]"
fi

echo
echo "-------- $PASS passed, $FAIL failed --------"
[ "$FAIL" = "0" ]
