#!/usr/bin/env bash
# ASK-6785, narrowed by ASK-6902: an approval carries to a new head only when the PR's own
# diff is unchanged (a pure base merge, an empty commit). Pairs with approval_carry_paths /
# approval_carry_live in pr-verdict-lib.sh and the CARRY block in pr-review-agent.sh.
#
# WHY. Any push after an approval voided kipi/reviewer-approved (#1065, #1073, #1074 on
# 2026-12-09), so ASK-6785 carried any push inside the PR's files. That posted success on
# fix commits no model read (#1101, #1102, #1103 on 2026-12-11). Covered files are not
# reviewed lines.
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

carry_of() { approval_carry_paths "$R" "${2:-main}" "$APPROVED" "$1"; }
head_of() { git -C "$R" rev-parse HEAD; }

# ASK-6902 RED/GREEN. A post-APPROVE fix commit that edits a file the PR already had must NOT
# carry: no model read those lines. The ASK-6785 lib printed `carry` here (#1101, #1102, #1103).
branch_from_approved edit; printf 'a2\n' >> "$R/a.sh"; g commit -qam edit
out="$(carry_of "$(head_of)")"
case "$out" in "no: the push changes the PR's own diff"*) : ;; *) fail "a fix commit editing a PR file carried the approval, got: $out" ;; esac
echo "  ok: a push editing a PR file is not carried (delta review instead)"

# Negative control: a pure merge of the base that leaves the PR's diff byte-identical carries.
# A lib that refuses everything would pass every refusal in this file, so this must be green.
g checkout -q main; echo m2 >> "$R/base.txt"; g commit -qam main2
branch_from_approved merged; g merge -q --no-edit main
[ -n "$(git -C "$R" rev-list --merges "$APPROVED..HEAD")" ] || fail "fixture: no merge commit was made"
out="$(carry_of "$(head_of)")"
[ "$out" = "carry" ] || fail "a pure base merge with an unchanged PR diff was not carried, got: $out"
# An empty commit leaves the PR diff unchanged too.
branch_from_approved empty; g commit -q --allow-empty -m empty
out="$(carry_of "$(head_of)")"
[ "$out" = "carry" ] || fail "an empty commit was not carried, got: $out"
echo "  ok: a pure base merge and an empty commit carry"

# The same merge plus a PR-file edit is not carried.
g checkout -q merged; g checkout -qB merged_edit; printf 'a3\n' >> "$R/a.sh"; g commit -qam a3
case "$(carry_of "$(head_of)")" in "no: the push changes the PR's own diff"*) : ;; *) fail "a merge plus a PR-file edit carried" ;; esac
# PR #1082 review, major 1: the pure merge judged against a STALE base ref (before main2)
# leaves main's commit inside the head's diff, so it must refuse.
out="$(carry_of "$(git -C "$R" rev-parse merged)" "$(git -C "$R" rev-parse main~1)")"
case "$out" in "no: the push changes the PR's own diff"*) : ;; *) fail "a base merge judged on a stale base ref carried, got: $out" ;; esac
# A merge of a base commit that edits a PR file changes the PR diff's pre-image: refuse.
g checkout -q main; printf 'main-a\n' > "$R/a.sh"; g add -A; g commit -qm main-touches-a
branch_from_approved merged_conflict; g merge -q --no-edit -X ours main
out="$(carry_of "$(head_of)")"
case "$out" in "no: the push changes the PR's own diff"*) : ;; *) fail "a base merge that touched a PR file carried, got: $out" ;; esac
echo "  ok: a merge with a PR edit, a stale base ref, or main touching a PR file is not carried"

# Adding a file, or editing a file outside the PR, changes the PR diff.
branch_from_approved add; printf 'c\n' > "$R/c.sh"; g add -A; g commit -qm add
case "$(carry_of "$(head_of)")" in "no: the push changes the PR's own diff"*) : ;; *) fail "a push adding a file carried" ;; esac
branch_from_approved outside; echo more >> "$R/base.txt"; g commit -qam outside
case "$(carry_of "$(head_of)")" in "no: the push changes the PR's own diff"*) : ;; *) fail "a push outside the PR files carried" ;; esac
# PR #1082 review, minor: an object the repo lacks is said as missing, not as a rebase.
out="$(carry_of 1234567890123456789012345678901234567890)"
case "$out" in "no: 123456789012 is not in "*) : ;; *) fail "a missing head object read as something else, got: $out" ;; esac
# A non-ancestor (rebase) is not carried.
g checkout -q main; g checkout -qB rebased; printf 'a1\nzz\n' > "$R/a.sh"; printf 'b1\n' > "$R/b.sh"; g add -A; g commit -qm rebased
case "$(carry_of "$(head_of)")" in "no: "*"is not an ancestor"*) : ;; *) fail "a non-ancestor head carried" ;; esac
echo "  ok: an added file, an outside edit, a missing object and a rebase are not carried"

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
# PR 1676, 2026-12-24: the first approval was there and only waited for the second reader.
clean; combined AAA "$(st "$C" pending "risk hold (high autonomous_loop: no second seat): APPROVE")"
[ "$(live)" = "carry" ] || fail "an approval that waits for its second reader did not carry: $(live)"
for d in "risk hold: second seat gave no verdict at this head (refused or capped)" "review cap reached (3)" ""; do
  clean; combined AAA "$(st "$C" pending "$d")"
  case "$(live)" in "no: $C on AAA is 'pending'"*) : ;; *) fail "a pending that is no approval carried ($d): $(live)" ;; esac
done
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
  # The cap line carries a --replay gate in front since ASK-6627's rollout, so match the clause, not the line start.
  lk="$(grep -n '^if .*\[ "\$PRIOR_ROUNDS" -ge "\$MAX_ROUNDS" \]' "$A" | head -1 | cut -d: -f1)"
  [ -n "$lc" ] && [ -n "$lk" ] && [ "$lc" -lt "$lk" ] || fail "pr-review-agent.sh does not try the carry before the cap check"
  grep -q 'approval_carry_live "\$STATUS_REPO_PATH" "\$STATUS_CONTEXT"' "$A" || fail "pr-review-agent.sh skips the live check"
  grep -q 'post_reviewer_status "\$HEAD_SHA" "\$_cr_verdict"' "$A" || fail "the carry does not post through post_reviewer_status"
  echo "  ok: the agent carries before the cap and through the one writer"
fi
echo "PASS: test-review-approval-carry"
