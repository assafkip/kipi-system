#!/usr/bin/env bash
# ASK-7137: automerge_arm holds a DRAFT PR instead of letting GitHub refuse the arm.
#
# THE SCAR. converge reached APPROVE on ASK-7135 after 2 rounds, approved PR #544, then
# called `gh pr merge --auto --squash 544` on a PR still in draft. GitHub answered
#   GraphQL: Pull request Pull request is a draft (enablePullRequestAutoMerge)
# and converge paged "PR #544 approved but arming auto-merge was refused by gh: ...",
# which files a fleet alert and sends a reader to gh for a state gh reported correctly.
#
# THE DECISION, recorded here because the ticket asked for one of two branches: HOLD,
# never mark the PR ready. Draft is the author's own "not finished" signal, and arming
# IS merging a few minutes later (automerge_disarm's header), so flipping a draft ready
# would land work someone held back. rearm-degraded-approvals.sh:187 already skips a
# draft for exactly this reason. pr-owner.py re-asks hourly, so the PR arms on its own
# once a person marks it ready.
#
# Driven against the REAL pr-verdict-lib.sh, copied beside a stub spec-merge-gate.py
# (exit 0) so only the arm path runs, with a logging fake gh that answers isDraft and
# refuses `pr merge --auto` on a draft in GitHub's own words. Nothing calls GitHub.
# CONTROL FIRST: a non-draft PR still arms --auto --squash, so a hold cannot come from
# an arm that holds everything.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
LIB="$ROOT/q-system/.q-system/scripts/pr-verdict-lib.sh"
CONVERGE="$ROOT/q-system/.q-system/scripts/converge.sh"
WORKER="$ROOT/q-system/.q-system/scripts/linear-worker.sh"

PASS=0
fail() { echo "FAIL: $1" >&2; exit 1; }
ok()   { PASS=$((PASS + 1)); echo "  ok: $1"; }

[ -f "$LIB" ] || fail "pr-verdict-lib.sh does not exist at $LIB"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$WORK/bin" "$WORK/lib" "$WORK/repo"
cp "$LIB" "$WORK/lib/pr-verdict-lib.sh"
cp "$(dirname "$LIB")/repo-slug-lib.sh" "$WORK/lib/"
printf 'import sys\nsys.exit(0)\n' > "$WORK/lib/spec-merge-gate.py"

# FAKE_DRAFT: what `gh pr view --json isDraft` prints ("true" | "false" | anything).
# FAKE_DRAFT_RC: non-zero makes that read FAIL, which is "could not tell".
# FAKE_ARMED: empty = not armed; else the armed method. A draft refuses the arm the
# way GitHub does, so this test fails the same way production did.
cat > "$WORK/bin/gh" <<'EOF'
#!/usr/bin/env bash
echo "$*" >> "$FAKE_GHLOG"
case "$*" in
  "pr view "*"isDraft"*)
    [ "${FAKE_DRAFT_RC:-0}" = "0" ] || exit "$FAKE_DRAFT_RC"
    printf '%s\n' "${FAKE_DRAFT:-false}" ;;
  "pr view "*"mergeMethod"*) tr a-z A-Z < "$FAKE_ARMED" ;;
  "pr view "*"autoMergeRequest"*) [ -s "$FAKE_ARMED" ] && echo true || echo false ;;
  "pr view "*"baseRefName"*) echo main ;;
  "api repos/{owner}/{repo}/pulls/"*"/commits"*) : ;;
  "pr merge --disable-auto"*) : > "$FAKE_ARMED" ;;
  "pr merge --auto --"*)
    if [ "${FAKE_DRAFT:-false}" = "true" ]; then
      echo "GraphQL: Pull request Pull request is a draft (enablePullRequestAutoMerge)" >&2
      exit 1
    fi
    m="${4#--}"; printf '%s' "$m" > "$FAKE_ARMED" ;;
esac
exit 0
EOF
chmod +x "$WORK/bin/gh"
export FAKE_GHLOG="$WORK/gh.log" FAKE_ARMED="$WORK/armed" FAKE_DRAFT="false"
: > "$FAKE_ARMED"

arm() {  # arm -> "STATE|HELD|DRAFT|ERR"; every gh call lands in FAKE_GHLOG
  ( PATH="$WORK/bin:$PATH"; . "$WORK/lib/pr-verdict-lib.sh"
    automerge_arm 544 "$WORK/repo" /dev/null
    printf '%s|%s|%s|%s' "$AUTOMERGE_ARM_STATE" "${AUTOMERGE_ARM_HELD:-}" \
      "${AUTOMERGE_ARM_DRAFT:-}" "${AUTOMERGE_ARM_ERR:-}" )
}
# grep -c prints 0 AND exits 1 when it matches nothing, so `|| echo 0` would print it
# twice and every comparison against "0" would fail. Count the lines instead.
merge_writes() { grep '^pr merge --auto' "$FAKE_GHLOG" 2>/dev/null | wc -l | tr -d ' '; }

# 1. CONTROL: a non-draft PR still arms --auto --squash, exactly as before (ASK-7137
# acceptance criterion 3). Run first so a pass below cannot be a hold-everything bug.
: > "$FAKE_GHLOG"; : > "$FAKE_ARMED"; export FAKE_DRAFT="false"
GOT="$(arm)"
[ "${GOT%%|*}" = "armed" ] || fail "a non-draft PR read as '$GOT', want armed"
grep -q '^pr merge --auto --squash 544$' "$FAKE_GHLOG" \
  || fail "a non-draft PR did not get --auto --squash: $(cat "$FAKE_GHLOG")"
[ "$(cut -d'|' -f3 <<< "$GOT")" = "" ] || fail "a non-draft PR was marked DRAFT: $GOT"
ok "a non-draft PR still arms --auto --squash and is not marked draft"

# 2. THE REPRODUCER. A draft PR: nothing is sent to gh pr merge, the state is unarmed,
# and it is marked HELD + DRAFT so callers do not say "refused by gh".
: > "$FAKE_GHLOG"; : > "$FAKE_ARMED"; export FAKE_DRAFT="true"
GOT="$(arm)"
IFS='|' read -r D_STATE D_HELD D_DRAFT D_ERR <<< "$GOT"
[ "$(merge_writes)" = "0" ] \
  || fail "a draft PR was sent to gh pr merge --auto: $(cat "$FAKE_GHLOG")"
ok "a draft PR is never sent to gh pr merge --auto"
[ "$D_STATE" = "unarmed" ] || fail "a draft PR read state '$D_STATE', want unarmed"
[ "$D_HELD" = "1" ] || fail "a draft PR was not marked HELD: $GOT"
[ "$D_DRAFT" = "1" ] || fail "a draft PR was not marked DRAFT: $GOT"
ok "a draft PR is unarmed, HELD and DRAFT"
case "$D_ERR" in
  *draft*) ok "the reason names the draft: $D_ERR" ;;
  *) fail "the draft reason does not name the draft: '$D_ERR'" ;;
esac
case "$D_ERR" in
  *enablePullRequestAutoMerge*)
    fail "the reason carries gh's GraphQL refusal, so gh was still called: $D_ERR" ;;
  *) ok "the reason is this library's own words, not a gh refusal" ;;
esac

# 3. COULD NOT TELL IS NOT A HOLD. An unreadable isDraft falls through to the arm
# attempt exactly as before -- the same three-state discipline the autoMergeRequest
# probe uses. A failed read must never become a hold nobody clears.
: > "$FAKE_GHLOG"; : > "$FAKE_ARMED"; export FAKE_DRAFT="false" FAKE_DRAFT_RC=1
GOT="$(arm)"
unset FAKE_DRAFT_RC
[ "${GOT%%|*}" = "armed" ] || fail "an unreadable isDraft read as '$GOT', want armed"
[ "$(cut -d'|' -f3 <<< "$GOT")" = "" ] || fail "an unreadable isDraft was marked DRAFT: $GOT"
ok "an unreadable isDraft falls through and arms, never a hold"

# 4. An empty answer is also "could not tell", not a draft.
: > "$FAKE_GHLOG"; : > "$FAKE_ARMED"; export FAKE_DRAFT=""
GOT="$(arm)"
[ "${GOT%%|*}" = "armed" ] || fail "an empty isDraft read as '$GOT', want armed"
ok "an empty isDraft answer arms, never a hold"

# 5. AN ALREADY-ARMED PR IS LEFT ALONE and never gets a draft read: the probe
# short-circuits above the draft gate, so a correct arm cannot be reported as held.
: > "$FAKE_GHLOG"; printf squash > "$FAKE_ARMED"; export FAKE_DRAFT="true"
GOT="$(arm)"
[ "${GOT%%|*}" = "armed" ] || fail "an already-armed PR read as '$GOT', want armed"
[ "$(cut -d'|' -f3 <<< "$GOT")" = "" ] || fail "an already-armed PR was marked DRAFT: $GOT"
ok "an already-armed PR stays armed and is not re-read as a draft"

# ------------------------------------------------------- the callers' words
# The alert this ticket came from was converge's WORDING, not just the arm state:
# "approved but arming auto-merge was refused by gh". A draft hold must not say that.
[ -f "$CONVERGE" ] || fail "converge.sh does not exist at $CONVERGE"
grep -q 'AUTOMERGE_ARM_DRAFT' "$CONVERGE" \
  || fail "converge.sh does not read AUTOMERGE_ARM_DRAFT, so a draft hold still pages as a gh refusal"
ok "converge.sh reads AUTOMERGE_ARM_DRAFT"
grep -q 'AUTOMERGE_ARM_DRAFT' "$WORKER" \
  || fail "linear-worker.sh does not read AUTOMERGE_ARM_DRAFT, so it still says 'held by the spec gate' on a draft"
ok "linear-worker.sh reads AUTOMERGE_ARM_DRAFT"

echo "test-automerge-draft: $PASS passed"
