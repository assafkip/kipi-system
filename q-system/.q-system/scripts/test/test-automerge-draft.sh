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


# --------------------------------------------- ASK-5526: version before the arm
# Real git and the real bump owner, with only GitHub and the approval POST doubled.
# The no-op control is behind main but already above its version: even merging main
# would be an unreviewed head, so the bump tool must not run at all.
INTEG="$WORK/integration"
mkdir -p "$INTEG/bin" "$INTEG/lib"
cp "$LIB" "$INTEG/lib/pr-verdict-lib.sh"
cp "$(dirname "$LIB")/repo-slug-lib.sh" "$INTEG/lib/"
cp "$(dirname "$LIB")/plugin-bump-at-merge.py" "$INTEG/lib/"
printf 'import sys\nsys.exit(0)\n' > "$INTEG/lib/spec-merge-gate.py"
cat > "$INTEG/lib/receipt-carry-approval.sh" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$FAKE_CARRY_LOG"
printf 'carry\n' >> "$FAKE_ORDER"
EOF
cat > "$INTEG/bin/gh" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$FAKE_GHLOG"
case "$*" in
  "pr view "*"headRefName,headRefOid,url,isDraft"*)
    head="$(git --git-dir="$FAKE_ORIGIN" rev-parse refs/heads/pr)"
    printf 'pr\t%s\thttps://github.com/o/r/pull/7\t%s\n' "$head" "${FAKE_DRAFT:-false}" ;;
  "pr view "*"isDraft"*) echo "${FAKE_DRAFT:-false}" ;;
  "pr view "*"autoMergeRequest"*) [ -s "$FAKE_ARMED" ] && echo true || echo false ;;
  "pr view "*"baseRefName"*) echo main ;;
  "api repos/{owner}/{repo}/pulls/"*"/commits"*) : ;;
  "pr merge --auto --"*)
    git --git-dir="$FAKE_ORIGIN" rev-parse refs/heads/pr > "$FAKE_ARMED_AT"
    printf squash > "$FAKE_ARMED"
    printf 'arm\n' >> "$FAKE_ORDER" ;;
esac
exit 0
EOF
chmod +x "$INTEG/bin/gh"

manifest() {  # manifest <file> <version>
  mkdir -p "$(dirname "$1")"
  printf '{\n  "name": "p",\n  "version": "%s"\n}\n' "$2" > "$1"
}
make_plugin_pr() {  # make_plugin_pr <dir> <pr-version> <main-version|-> <main-path>
  local d="$1" pv="$2" mv="$3" mp="$4"
  mkdir -p "$d"
  git init -q --bare -b main "$d/origin.git"
  git clone -q "$d/origin.git" "$d/repo" 2>/dev/null
  git -C "$d/repo" config user.email t@t
  git -C "$d/repo" config user.name t
  manifest "$d/repo/plugins/p/.claude-plugin/plugin.json" 1.0.0
  mkdir -p "$d/repo/plugins/p"
  printf 'base\n' > "$d/repo/plugins/p/a.txt"
  printf 'base\n' > "$d/repo/plugins/p/b.txt"
  git -C "$d/repo" add -A; git -C "$d/repo" commit -q -m base
  git -C "$d/repo" push -q origin main
  git -C "$d/repo" checkout -q -b pr
  manifest "$d/repo/plugins/p/.claude-plugin/plugin.json" "$pv"
  printf 'pr\n' >> "$d/repo/plugins/p/b.txt"
  git -C "$d/repo" add -A; git -C "$d/repo" commit -q -m pr
  git -C "$d/repo" push -q origin pr
  git -C "$d/repo" checkout -q main
  [ "$mv" = - ] || manifest "$d/repo/plugins/p/.claude-plugin/plugin.json" "$mv"
  mkdir -p "$(dirname "$d/repo/$mp")"; printf 'main\n' >> "$d/repo/$mp"
  git -C "$d/repo" add -A; git -C "$d/repo" commit -q -m main
  git -C "$d/repo" push -q origin main
  git -C "$d/repo" checkout -q pr
  git -C "$d/repo" fetch -q origin main
  export FAKE_ORIGIN="$d/origin.git" FAKE_GHLOG="$d/gh.log" FAKE_ARMED="$d/armed" FAKE_DRAFT=false
  export FAKE_ARMED_AT="$d/armed-at" FAKE_CARRY_LOG="$d/carry.log" FAKE_ORDER="$d/order"
  : > "$FAKE_GHLOG"; : > "$FAKE_ARMED"; : > "$FAKE_CARRY_LOG"; : > "$FAKE_ORDER"
  INTEG_REPO="$d/repo"
}
integration_arm() {
  ( PATH="$INTEG/bin:$PATH"; . "$INTEG/lib/pr-verdict-lib.sh"
    automerge_arm 7 "$INTEG_REPO" "$INTEG/arm.log"
    printf '%s' "$AUTOMERGE_ARM_STATE" )
}
remote_head() { git --git-dir="$FAKE_ORIGIN" rev-parse refs/heads/pr; }
remote_version() {
  git --git-dir="$FAKE_ORIGIN" show "refs/heads/pr:plugins/p/.claude-plugin/plugin.json" \
    | python3 -c 'import json,sys; print(json.load(sys.stdin)["version"])'
}

make_plugin_pr "$INTEG/equal" 1.0.1 1.0.1 plugins/p/a.txt
OLD="$(remote_head)"
GOT="$(integration_arm)"
NEW="$(remote_head)"
[ "$GOT" = armed ] || fail "equal-version plugin PR did not arm: $GOT"
[ "$NEW" != "$OLD" ] || fail "equal-version plugin PR kept its old head: $(cat "$INTEG/arm.log")"
[ "$(remote_version)" = 1.0.2 ] || fail "arm did not raise the equal version: $(remote_version)"
[ "$(cat "$FAKE_ARMED_AT")" = "$NEW" ] || fail "GitHub armed before the version push"
grep -q -- "$OLD $NEW o/r origin/main" "$FAKE_CARRY_LOG" \
  || fail "approval was not carried from $OLD to $NEW: $(cat "$FAKE_CARRY_LOG")"
[ "$(cat "$FAKE_ORDER")" = $'carry\narm' ] || fail "carry/arm order was: $(cat "$FAKE_ORDER")"
ok "an equal plugin version is raised and its approval carried before the arm"

make_plugin_pr "$INTEG/conflict" 1.0.2 1.0.1 plugins/p/a.txt
# Already armed is the live collision: a sibling can land after the first arm.
printf squash > "$FAKE_ARMED"
OLD="$(remote_head)"; GOT="$(integration_arm)"; NEW="$(remote_head)"
[ "$GOT" = armed ] && [ "$NEW" != "$OLD" ] || fail "armed version-conflict PR kept its old head: $GOT"
[ "$(remote_version)" = 1.0.2 ] || fail "version-conflict PR has $(remote_version), want 1.0.2"
grep -q -- "$OLD $NEW o/r origin/main" "$FAKE_CARRY_LOG"   || fail "the armed PR's approval did not follow its replacement head"
[ ! -e "$FAKE_ARMED_AT" ] || fail "an already-armed PR was armed a second time"
ok "an already-armed version conflict is resolved and its approval carried"

make_plugin_pr "$INTEG/noop" 1.0.2 - c.txt
OLD="$(remote_head)"; GOT="$(integration_arm)"; NEW="$(remote_head)"
[ "$GOT" = armed ] || fail "already-above plugin PR did not arm: $GOT"
[ "$NEW" = "$OLD" ] || fail "already-above plugin PR was given an unreviewed merge head"
[ ! -s "$FAKE_CARRY_LOG" ] || fail "a no-op PR unexpectedly carried an approval"
[ "$(cat "$FAKE_ARMED_AT")" = "$OLD" ] || fail "no-op PR armed a different head"
ok "a plugin PR already above main is untouched even when main has moved"

make_plugin_pr "$INTEG/draft" 1.0.1 1.0.1 plugins/p/a.txt
export FAKE_DRAFT=true
OLD="$(remote_head)"; GOT="$(integration_arm)"; NEW="$(remote_head)"
unset FAKE_DRAFT
[ "$GOT" = unarmed ] && [ "$NEW" = "$OLD" ] || fail "a draft's plugin branch moved: $GOT"
[ ! -s "$FAKE_CARRY_LOG" ] && [ ! -e "$FAKE_ARMED_AT" ] || fail "a draft was carried or armed"
ok "the bump-before-arm path leaves a draft untouched"

echo "test-automerge-draft: $PASS passed"
