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
for p in .github/workflows/ci.yml .claude/settings.json q-system/hooks/x.sh automation/com.kipi.x.plist lefthook.yml; do
  approval_carry_protected_path "$p" || fail "$p is not protected"
done
approval_carry_protected_path q-system/a.sh && fail "an ordinary path read as protected"
g checkout -q main; g checkout -qB pr2; mkdir -p "$R/.github"; echo w1 > "$R/.github/ci.yml"; g add -A; g commit -qm pr2
A2="$(git -C "$R" rev-parse HEAD)"; echo w2 >> "$R/.github/ci.yml"; g commit -qam w2
out="$(approval_carry_paths "$R" main "$A2" "$(git -C "$R" rev-parse HEAD)")"
case "$out" in "no: the push touches protected path .github/ci.yml") : ;; *) fail "a protected path carried, got: $out" ;; esac
echo "  ok: .github/.claude/hooks/plists never carry"

# A merge of the base branch inside the range is not carried.
g checkout -q main; echo m2 >> "$R/base.txt"; g commit -qam main2
branch_from_approved merged; printf 'a3\n' >> "$R/a.sh"; g commit -qam a3; g merge -q --no-edit main
out="$(approval_carry_paths "$R" main "$APPROVED" "$(git -C "$R" rev-parse HEAD)")"
case "$out" in "no: the range crosses a merge"*) : ;; *) fail "a range across a base merge carried, got: $out" ;; esac
# A non-ancestor (rebase) is not carried.
g checkout -q main; g checkout -qB rebased; printf 'a1\nzz\n' > "$R/a.sh"; printf 'b1\n' > "$R/b.sh"; g add -A; g commit -qm rebased
out="$(approval_carry_paths "$R" main "$APPROVED" "$(git -C "$R" rev-parse HEAD)")"
case "$out" in "no: "*"is not an ancestor"*) : ;; *) fail "a non-ancestor head carried, got: $out" ;; esac
echo "  ok: a base merge in the range and a rebase are not carried"

# The GitHub half, with a stub gh answering from files.
mkdir -p "$W/bin"
cat > "$W/bin/gh" <<'EOF'
#!/usr/bin/env bash
# gh api repos/<r>/commits/<sha>/<status|check-runs> --jq <expr>: answer from $GH_FIX/<sha>.<kind>
[ "$1" = "api" ] || exit 1
path="$2"; sha="$(printf '%s' "$path" | awk -F/ '{print $5}')"; kind="${path##*/}"
f="$GH_FIX/$sha.$kind"; [ -f "$f" ] || exit 1
cat "$f"
EOF
chmod +x "$W/bin/gh"
export GH_FIX="$W/fix"; mkdir -p "$GH_FIX"
OLDPATH="$PATH"; export PATH="$W/bin:$PATH"
C="kipi/reviewer-approved"
live() { approval_carry_live o/r "$C" AAA HHH; }
printf 'success\n' > "$GH_FIX/AAA.status"
printf 'validate\tpending\n' > "$GH_FIX/HHH.status"
printf 'verify\t\n' > "$GH_FIX/HHH.check-runs"
[ "$(live)" = "carry" ] || fail "a clean live state did not carry: $(live)"
printf 'failure\n' > "$GH_FIX/AAA.status"
case "$(live)" in "no: $C on AAA is 'failure'"*) : ;; *) fail "a non-success approved head carried: $(live)" ;; esac
printf 'success\n' > "$GH_FIX/AAA.status"
printf '%s\tsuccess\tAPPROVE\n' "$C" > "$GH_FIX/HHH.status"
case "$(live)" in "no: HHH already has"*) : ;; *) fail "an already-judged head was overwritten: $(live)" ;; esac
printf '%s\tfailure\tREQUEST CHANGES\n' "$C" > "$GH_FIX/HHH.status"
case "$(live)" in "no: HHH already has"*) : ;; *) fail "a reviewer's red on the head was overwritten: $(live)" ;; esac
# The floor's red is what CI's reviewer-floor.sh posts on EVERY new head seconds after a
# push (its literal description, copied from that script). It is not a verdict; a carry that
# refused it would never fire in production.
printf '%s\tfailure\tno reviewer verdict at this head (floor: absent is not approved)\nvalidate\tpending\t\n' "$C" > "$GH_FIX/HHH.status"
[ "$(live)" = "carry" ] || fail "the reviewer floor's red blocked the carry: $(live)"
grep -qF "$APPROVAL_CARRY_FLOOR_DESC" "$SCRIPT_DIR/../reviewer-floor.sh" || fail "the floor description drifted from reviewer-floor.sh"
printf 'validate\tfailure\n' > "$GH_FIX/HHH.status"
case "$(live)" in "no: a status on HHH is red") : ;; *) fail "a red status carried: $(live)" ;; esac
printf 'validate\tpending\n' > "$GH_FIX/HHH.status"
printf 'verify\tfailure\n' > "$GH_FIX/HHH.check-runs"
case "$(live)" in "no: a check run on HHH is red") : ;; *) fail "a red check run carried: $(live)" ;; esac
rm -f "$GH_FIX/HHH.check-runs"
case "$(live)" in "no: cannot read the check runs"*) : ;; *) fail "an unreadable check list carried: $(live)" ;; esac
export PATH="$OLDPATH"
echo "  ok: GitHub must show success on the approved head; a judged, red or unreadable head never carries"

# Wiring: the agent tries the carry BEFORE the cap check and posts through the one writer.
A="$SCRIPT_DIR/../pr-review-agent.sh"
if [ -z "$REF" ]; then
  lc="$(grep -n '_cr_why="\$(approval_carry_paths ' "$A" | head -1 | cut -d: -f1)"
  lk="$(grep -n '^if \[ "\$PRIOR_ROUNDS" -ge "\$MAX_ROUNDS" \]' "$A" | head -1 | cut -d: -f1)"
  [ -n "$lc" ] && [ -n "$lk" ] && [ "$lc" -lt "$lk" ] || fail "pr-review-agent.sh does not try the carry before the cap check"
  grep -q 'approval_carry_live "\$STATUS_REPO_PATH" "\$STATUS_CONTEXT"' "$A" || fail "pr-review-agent.sh skips the live check"
  grep -q 'post_reviewer_status "\$HEAD_SHA" "\$_cr_verdict"' "$A" || fail "the carry does not post through post_reviewer_status"
  echo "  ok: the agent carries before the cap and through the one writer"
fi
echo "PASS: test-review-approval-carry"
