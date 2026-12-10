#!/usr/bin/env bash
# ASK-6785: an approval carries to a new head when the push stays inside the approved
# review's files. Pairs with approval_carry_paths / approval_carry_protected_path /
# approval_carry_live in pr-verdict-lib.sh and the CARRY block in pr-review-agent.sh.
#
# WHY. Any push after an approval voided kipi/reviewer-approved, so done PRs stayed
# unmergeable after one more commit (#1065, #1073, #1074 on 2026-12-09).
#
# Red first: point at the lib before the change.
#   KIPI_TEST_LIB_REF=origin/main bash test-review-approval-carry.sh
# Mutant: KIPI_TEST_MUTANT=anypush makes approval_carry_paths accept any push; it must go red.
#
# Isolation: a throwaway git repo and a stub `gh` in a mktemp dir. No PR, no network.
set -uo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/../../../.." && pwd)"
REF="${KIPI_TEST_LIB_REF:-}"
fail() { echo "FAIL: $1" >&2; exit 1; }
W="$(mktemp -d)"; trap 'rm -rf "$W"' EXIT
if [ -n "$REF" ]; then
  git -C "$ROOT" show "$REF:q-system/.q-system/scripts/pr-verdict-lib.sh" > "$W/lib.sh" || fail "no lib at $REF"
else
  cp "$SCRIPT_DIR/../pr-verdict-lib.sh" "$W/lib.sh"
fi
cp "$SCRIPT_DIR/../repo-slug-lib.sh" "$W/repo-slug-lib.sh"
# The derived gate-file list reads the agent beside the lib, so mirror the real layout.
cp "$SCRIPT_DIR/../pr-review-agent.sh" "$W/pr-review-agent.sh"
if [ "${KIPI_TEST_MUTANT:-}" = "anypush" ]; then
  python3 - "$W/lib.sh" <<'PY'
import sys
p = sys.argv[1]; s = open(p).read()
anchor = "approval_carry_paths() {\n"
assert anchor in s, "anchor missing"
s = s.replace(anchor, anchor + '  echo carry; return 0\n', 1)
open(p, "w").write(s)
PY
fi
# shellcheck disable=SC1090
. "$W/lib.sh"
type approval_carry_paths >/dev/null 2>&1 || fail "approval_carry_paths is not defined in the lib under test"
type approval_carry_live >/dev/null 2>&1 || fail "approval_carry_live is not defined in the lib under test"

# A repo: main has base.txt; the PR adds a.sh and b.sh and is approved at APPROVED.
R="$W/repo"; mkdir -p "$R"
g() { git -C "$R" -c user.email=t@t -c user.name=t "$@" >/dev/null 2>&1; }
g init -q -b main
echo base > "$R/base.txt"; g add -A; g commit -qm base
g checkout -qb pr
printf 'a1\n' > "$R/a.sh"; printf 'b1\n' > "$R/b.sh"; g add -A; g commit -qm pr
APPROVED="$(git -C "$R" rev-parse HEAD)"
branch_from_approved() { g checkout -q "$APPROVED"; g checkout -qB "$1"; }

# Negative self-test first: a push that only edits a.sh carries. A lib that refuses
# everything would pass every refusal below, so this must be green before they count.
branch_from_approved edit; printf 'a2\n' >> "$R/a.sh"; g commit -qam edit
[ "$(approval_carry_paths "$R" main "$APPROVED" "$(git -C "$R" rev-parse HEAD)")" = "carry" ] \
  || fail "a push editing only an approved file was not carried"
echo "  ok: a push editing only approved files carries"

# A push adding a new file is not carried.
branch_from_approved add; printf 'c\n' > "$R/c.sh"; g add -A; g commit -qm add
out="$(approval_carry_paths "$R" main "$APPROVED" "$(git -C "$R" rev-parse HEAD)")"
case "$out" in "no: the push adds c.sh") : ;; *) fail "a push adding a file was not refused, got: $out" ;; esac
echo "  ok: a push adding a file is not carried"

# A push editing a file outside the approved set (base.txt is main's, not the PR's).
branch_from_approved outside; echo more >> "$R/base.txt"; g commit -qam outside
out="$(approval_carry_paths "$R" main "$APPROVED" "$(git -C "$R" rev-parse HEAD)")"
case "$out" in "no: the push touches base.txt"*) : ;; *) fail "a push outside the approved files was carried, got: $out" ;; esac
echo "  ok: a push outside the approved files is not carried"

# Protected paths never carry, even when the approved review covered them.
for p in .github/workflows/ci.yml .claude/settings.json q-system/hooks/x.sh automation/com.kipi.x.plist lefthook.yml \
         q-system/.q-system/scripts/pr-review-agent.sh q-system/.q-system/scripts/pr-verdict-lib.sh q-system/.q-system/scripts/reviewer-floor.sh \
         q-system/.q-system/scripts/review-lean-lib.sh q-system/.q-system/scripts/env-failure-lib.sh q-system/.q-system/scripts/model_route.py; do
  approval_carry_protected_path "$p" || fail "$p is not protected"
done
approval_carry_protected_path q-system/a.sh && fail "an ordinary path read as protected"
g checkout -q main; g checkout -qB pr2; mkdir -p "$R/.github"; echo w1 > "$R/.github/ci.yml"; g add -A; g commit -qm pr2
A2="$(git -C "$R" rev-parse HEAD)"; echo w2 >> "$R/.github/ci.yml"; g commit -qam w2
out="$(approval_carry_paths "$R" main "$A2" "$(git -C "$R" rev-parse HEAD)")"
case "$out" in "no: the push touches protected path .github/ci.yml") : ;; *) fail "a protected path carried, got: $out" ;; esac
echo "  ok: .github/.claude/hooks/plists never carry"

# A merge of the base branch inside the range is not carried.
STALE_BASE="$(git -C "$R" rev-parse main)"
g checkout -q main; echo m2 >> "$R/base.txt"; g commit -qam main2
branch_from_approved merged; printf 'a3\n' >> "$R/a.sh"; g commit -qam a3; g merge -q --no-edit main
out="$(approval_carry_paths "$R" main "$APPROVED" "$(git -C "$R" rev-parse HEAD)")"
case "$out" in "no: the range crosses a merge"*|"no: the range contains a merge commit") : ;; *) fail "a range across a base merge carried, got: $out" ;; esac
# PR #1082 review, major 1: the same merge judged against a STALE base ref (before main2)
# keeps both merge bases equal; the merge commit in the range must still refuse.
out="$(approval_carry_paths "$R" "$STALE_BASE" "$APPROVED" "$(git -C "$R" rev-parse HEAD)")"
case "$out" in "no: the range contains a merge commit") : ;; *) fail "a base merge judged on a stale base ref carried, got: $out" ;; esac
# PR #1082 review, minor: an object the repo lacks is said as missing, not as a rebase.
out="$(approval_carry_paths "$R" main "$APPROVED" 1234567890123456789012345678901234567890)"
case "$out" in "no: 123456789012 is not in "*) : ;; *) fail "a missing head object read as something else, got: $out" ;; esac
# A non-ancestor (rebase) is not carried.
g checkout -q main; g checkout -qB rebased; printf 'a1\nzz\n' > "$R/a.sh"; printf 'b1\n' > "$R/b.sh"; g add -A; g commit -qm rebased
out="$(approval_carry_paths "$R" main "$APPROVED" "$(git -C "$R" rev-parse HEAD)")"
case "$out" in "no: "*"is not an ancestor"*) : ;; *) fail "a non-ancestor head carried, got: $out" ;; esac
echo "  ok: a base merge in the range and a rebase are not carried"

# The GitHub half. The stub gh runs the CALLER'S --jq expression with real jq over a JSON
# payload shaped like the API's (PR #1082 review, minor: a stub serving pre-rendered rows
# covered no jq expression, so a misspelt field stayed green).
mkdir -p "$W/bin"
cat > "$W/bin/gh" <<'EOF'
#!/usr/bin/env bash
# gh api repos/<r>/commits/<sha>/<status|statuses?..|check-runs> --jq <expr>
[ "$1" = "api" ] || exit 1
path="${2%%\?*}"; sha="$(printf '%s' "$path" | awk -F/ '{print $5}')"; kind="${path##*/}"
f="$GH_FIX/$sha.$kind.json"; [ -f "$f" ] || exit 1
[ "$3" = "--jq" ] || exit 1
jq -r "$4" "$f"
EOF
chmod +x "$W/bin/gh"
export GH_FIX="$W/fix"; mkdir -p "$GH_FIX"
OLDPATH="$PATH"; export PATH="$W/bin:$PATH"
C="kipi/reviewer-approved"
FLOOR="no reviewer verdict at this head (floor: absent is not approved)"
live() { approval_carry_live o/r "$C" AAA HHH; }
st() { printf '{"context":"%s","state":"%s","description":"%s"}' "$1" "$2" "$3"; }
combined() { local sha="$1"; shift; printf '{"statuses":[%s]}' "$(IFS=,; echo "$*")" > "$GH_FIX/$sha.status.json"; }
history() { printf '[%s]' "$(IFS=,; echo "$*")" > "$GH_FIX/HHH.statuses.json"; }
runs() { printf '{"check_runs":[%s]}' "$(IFS=,; echo "$*")" > "$GH_FIX/HHH.check-runs.json"; }
clean() {
  combined AAA "$(st "$C" success "APPROVE WITH NITS")"
  combined HHH "$(st "$C" failure "$FLOOR")" "$(st validate pending "")"
  history "$(st "$C" failure "$FLOOR")" "$(st validate pending "")"
  runs '{"name":"verify","conclusion":null}' '{"name":"py39-load","conclusion":"success"}'
}
# Negative self-test first: the production shape after a push (floor red, CI pending) carries.
# The floor's red is what CI's reviewer-floor.sh posts on EVERY new head seconds after a push;
# a carry that refused it would never fire.
clean; [ "$(live)" = "carry" ] || fail "a clean live state (floor red, CI pending) did not carry: $(live)"
grep -qF "$APPROVAL_CARRY_FLOOR_DESC" "$SCRIPT_DIR/../reviewer-floor.sh" || fail "the floor description drifted from reviewer-floor.sh"
clean; combined AAA "$(st "$C" failure "REQUEST CHANGES")"
case "$(live)" in "no: $C on AAA is 'failure'"*) : ;; *) fail "a non-success approved head carried: $(live)" ;; esac
clean; history "$(st "$C" success "APPROVE")"
case "$(live)" in "no: HHH already has"*) : ;; *) fail "an already-judged head was overwritten: $(live)" ;; esac
# PR #1082 review, major 2: a reviewer verdict buried under a later floor post.
clean; history "$(st "$C" failure "$FLOOR")" "$(st "$C" failure "REQUEST CHANGES")"
case "$(live)" in "no: HHH already has"*) : ;; *) fail "a reviewer verdict buried under the floor was overwritten: $(live)" ;; esac
# PR #1082 round 2, minor: a status with an EMPTY description is still a verdict.
clean; history "$(st "$C" failure "$FLOOR")" "$(st "$C" success "")"
case "$(live)" in "no: HHH already has"*) : ;; *) fail "an empty-description verdict was overwritten: $(live)" ;; esac
clean; combined HHH "$(st "$C" failure "$FLOOR")" "$(st validate failure "")"
case "$(live)" in "no: a status on HHH is red") : ;; *) fail "a red status carried: $(live)" ;; esac
clean; runs '{"name":"verify","conclusion":"failure"}'
case "$(live)" in "no: a check run on HHH is red") : ;; *) fail "a red check run carried: $(live)" ;; esac
clean; mv "$GH_FIX/HHH.check-runs.json" "$GH_FIX/gone.json"
case "$(live)" in "no: cannot read the check runs"*) : ;; *) fail "an unreadable check list carried: $(live)" ;; esac
export PATH="$OLDPATH"
echo "  ok: GitHub must show success on the approved head; a judged (even buried), red or unreadable head never carries"

# Wiring: the agent tries the carry BEFORE the cap check and posts through the one writer.
A="$SCRIPT_DIR/../pr-review-agent.sh"
if [ -z "$REF" ]; then
  lc="$(grep -n '_cr_why="\$(approval_carry_paths ' "$A" | head -1 | cut -d: -f1)"
  # The replay path (ASK-6627) prefixes the cap check with a REPLAY guard; the order still holds.
  lk="$(grep -nE '^if (\[ "\$REPLAY" != "1" \] && \{ )?\[ "\$PRIOR_ROUNDS" -ge "\$MAX_ROUNDS" \]' "$A" | head -1 | cut -d: -f1)"
  [ -n "$lc" ] && [ -n "$lk" ] && [ "$lc" -lt "$lk" ] || fail "pr-review-agent.sh does not try the carry before the cap check"
  grep -q 'approval_carry_live "\$STATUS_REPO_PATH" "\$STATUS_CONTEXT"' "$A" || fail "pr-review-agent.sh skips the live check"
  grep -q 'post_reviewer_status "\$HEAD_SHA" "\$_cr_verdict"' "$A" || fail "the carry does not post through post_reviewer_status"
  echo "  ok: the agent carries before the cap and through the one writer"
fi
echo "PASS: test-review-approval-carry"
