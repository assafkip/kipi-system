#!/usr/bin/env bash
# Reproducer for ASK-6916: pr-review-agent.sh reviewed and approved the wrong
# repo's PR when run from another folder.
#
# THE SCAR: 2026-12-11, `pr-review-agent.sh 132 --issue ASK-6875 --post` run
# from a client engagement worktree. With no --repo the repo under review was the
# script's own checkout (kipi-system), so it reviewed kipi-system PR #132 (an
# ASK-533 PR merged months earlier), set kipi/reviewer-approved=success on it,
# and posted that review to ASK-6875. Two holes:
#   1. no --repo meant $SKEL, whatever the caller's cwd;
#   2. nothing compared --issue with the PR's own issue.
#
# Fixture shape copied from test-gh-repo-scope-reviewer.sh: a home repo holding
# a byte-identical copy of the script, a target repo, a cwd-bound fake gh that
# answers per resolved slug. PR #42 exists in BOTH repos, so a wrong-repo read
# is observable by slug, not by accident.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
SRC_DIR="$ROOT/q-system/.q-system/scripts"

PASS=0
fail() { echo "FAIL: $1" >&2; exit 1; }
ok()   { PASS=$((PASS + 1)); echo "  ok: $1"; }

[ -f "$SRC_DIR/pr-review-agent.sh" ] || fail "pr-review-agent.sh missing at $SRC_DIR"
REAL_GIT="$(command -v git)" || fail "git not on PATH"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
unset KIPI_TARGET_REPO KIPI_REVIEW_ENGINE 2>/dev/null || true

G() { git -c user.email=t@t.t -c user.name=t "$@"; }
STUB="$WORK/bin"; mkdir -p "$STUB" "$WORK/home" "$WORK/nogit"

HOME_SLUG="assafkip/homerepo"
TARGET_SLUG="assafkip/targetrepo"

mkrepo() {  # mkrepo <dir> <name>
  git init -q --bare "$WORK/origin-$2.git"
  git -C "$WORK/origin-$2.git" symbolic-ref HEAD refs/heads/main
  git init -q "$1"
  git -C "$1" config "url.$WORK/origin-.insteadOf" "https://github.com/assafkip/"
  echo "$2" > "$1/WHOSE_CODE.txt"
  G -C "$1" add -A; G -C "$1" commit -q -m "c1 in $2"
  git -C "$1" branch -M main
  git -C "$1" remote add origin "https://github.com/assafkip/$2.git"
  git -C "$1" push -q -u origin main
}
mkdir -p "$WORK/skel/q-system/.q-system/scripts"
mkrepo "$WORK/skel"   homerepo
mkrepo "$WORK/target" targetrepo
for f in pr-review-agent.sh fleet-run.sh pr-verdict-lib.sh repo-slug-lib.sh env-failure-lib.sh reviewer-token-lib.sh review-lean-lib.sh; do
  cp "$SRC_DIR/$f" "$WORK/skel/q-system/.q-system/scripts/"
done
G -C "$WORK/skel" add -A; G -C "$WORK/skel" commit -q -m "control code"
git -C "$WORK/skel" push -q origin main
AGENT="$WORK/skel/q-system/.q-system/scripts/pr-review-agent.sh"
SHA_HOME="$(git -C "$WORK/skel" rev-parse HEAD)"
SHA_TARGET="$(git -C "$WORK/target" rev-parse HEAD)"

# The PR's own issue is ASK-533 in title, body and branch, like the scar's #132.
# PR_BRANCH / PR_BODY / PR_TITLE env vars let one case move the id around.
GH_LOG="$WORK/gh.txt"
cat > "$STUB/gh" <<EOF
#!/usr/bin/env bash
R=""; prev=""
for a in "\$@"; do
  case "\$prev" in -R|--repo) R="\$a" ;; esac
  prev="\$a"
done
if [ -z "\$R" ]; then
  url="\$("$REAL_GIT" config --get remote.origin.url 2>/dev/null)"
  R="\${url#https://github.com/}"; R="\${R%.git}"
fi
printf '%s\t%s\n' "\$R" "\$*" >> "$GH_LOG"
case "\$R" in
  "$HOME_SLUG")   SHA="$SHA_HOME" ;;
  "$TARGET_SLUG") SHA="$SHA_TARGET" ;;
  *)              exit 1 ;;
esac
T="\${PR_TITLE-Fix the widget (ASK-533)}"
case "\$*" in
  *"pr view"*"headRefName,body"*) printf '%s\n%s\n' "\${PR_BRANCH-sana/ask-533-widget}" "\${PR_BODY-Closes ASK-533.}" ;;
  *"pr view"*"headRefOid"*)       printf '%s\t%s\n' "\$SHA" "\$T" ;;
  *"pr diff"*)                    echo "diff --git a/WHOSE_CODE.txt b/WHOSE_CODE.txt" ;;
  *"api"*)                        echo '{}' ;;
esac
exit 0
EOF
chmod +x "$STUB/gh"
for e in codex claude; do
  printf '#!/usr/bin/env bash\necho "STUB %s ran" >> "%s/engine.txt"\nexit 0\n' "$e" "$WORK" > "$STUB/$e"
  chmod +x "$STUB/$e"
done
# pr-review-agent.sh waits 3 s between its two reads of the PR head. The stubbed head cannot
# move, so only that wait returns at once here; both reads still run (ASK-7719).
printf '#!/bin/sh\n[ "$*" = 3 ] || exec /bin/sleep "$@"\n' > "$STUB/sleep"; chmod +x "$STUB/sleep"
export PATH="$STUB:$PATH"

run() {  # run <cwd> <out> <args...>
  local cwd="$1" out="$2"; shift 2
  : > "$GH_LOG"; rm -f "$WORK/engine.txt"
  ( cd "$cwd" && HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" KIPI_NOTIFY=/usr/bin/true \
      KIPI_SLUG_REGISTRY="$WORK/no-registry.json" bash "$AGENT" "$@" ) >"$out" 2>&1
}
view_slugs() { awk -F'\t' '$2 ~ /pr view/ {print $1}' "$GH_LOG" | sort -u; }

# --- negative self-test: the fake binds to cwd ------------------------------
P1="$(cd "$WORK/skel" && gh pr view 42 --json headRefOid,title -q x | cut -f1)"
P2="$(cd "$WORK/target" && gh pr view 42 --json headRefOid,title -q x | cut -f1)"
[ "$P1" = "$SHA_HOME" ] && [ "$P2" = "$SHA_TARGET" ] || fail "self-test: fake gh does not resolve per cwd ($P1 / $P2)"
ok "self-test: PR #42 resolves to two different heads by cwd"

# --- 1. THE SCAR: --issue names another ticket -> refuse before model or post
run "$WORK/target" "$WORK/r1.out" 42 --issue ASK-6875 --post --engine codex
RC=$?
[ "$RC" -ne 0 ] || fail "--issue ASK-6875 on an ASK-533 PR was accepted (rc=0). Output:
$(tail -15 "$WORK/r1.out")"
grep -q 'ASK-6875' "$WORK/r1.out" && grep -q 'ASK-533' "$WORK/r1.out" \
  || fail "the refusal must name both ids. Output:
$(tail -15 "$WORK/r1.out")"
[ ! -f "$WORK/engine.txt" ] || fail "a model engine ran before the refusal"
! awk -F'\t' '$2 ~ /^api/' "$GH_LOG" | grep -q . || fail "a gh api call (status post) ran before the refusal:
$(cat "$GH_LOG")"
! grep -q 'pr comment' "$GH_LOG" || fail "a PR comment was posted before the refusal"
ok "mismatched --issue refuses (rc=$RC), names both ids, no model, no post"

# ASK-65 must not match inside ASK-653 or ASK-533's digits.
PR_TITLE="Fix (ASK-653)" PR_BODY="none" PR_BRANCH="sana/ask-653" run "$WORK/target" "$WORK/r1b.out" 42 --issue ASK-65 --engine codex
[ $? -ne 0 ] && grep -q 'REFUSING: --issue ASK-65 ' "$WORK/r1b.out" || fail "--issue ASK-65 matched a PR naming only ASK-653:
$(tail -10 "$WORK/r1b.out")"
ok "a prefix id (ASK-65 vs ASK-653) does not count as a match"

# --- 2. control: the matching --issue gets past the guard -------------------
run "$WORK/target" "$WORK/r2.out" 42 --issue ASK-533 --engine codex
! grep -q 'REFUSING: --issue' "$WORK/r2.out" || fail "a matching --issue was refused:
$(tail -10 "$WORK/r2.out")"
grep -q 'head sha under review' "$WORK/r2.out" || fail "the matching run never reached the review:
$(tail -15 "$WORK/r2.out")"
ok "control: matching --issue proceeds to the review"

# Named only in the head branch (title and body silent) still proceeds.
PR_TITLE="Fix the widget" PR_BODY="no id here" run "$WORK/target" "$WORK/r2b.out" 42 --issue ask-533 --engine codex
! grep -q 'REFUSING: --issue' "$WORK/r2b.out" || fail "an id named only in the head branch was refused:
$(tail -10 "$WORK/r2b.out")"
ok "an id named only in the head branch proceeds (case-insensitive)"

# --- 3. no --repo: the cwd's repo is the one under review -------------------
run "$WORK/target" "$WORK/r3.out" 42 --issue ASK-533 --engine codex
S="$(view_slugs)"
[ "$S" = "$TARGET_SLUG" ] || fail "no --repo, cwd in $TARGET_SLUG, but gh pr view resolved to '$S' (the script's own repo is $HOME_SLUG). Output:
$(tail -10 "$WORK/r3.out")"
grep -q "head sha under review: $SHA_TARGET" "$WORK/r3.out" || fail "the run did not pin the target's head $SHA_TARGET"
ok "no --repo: review scoped to the cwd's repo ($TARGET_SLUG)"

# Same-slug cwd (the script's own repo) keeps the old default, no note.
run "$WORK/skel" "$WORK/r3b.out" 42 --issue ASK-533 --engine codex
[ "$(view_slugs)" = "$HOME_SLUG" ] || fail "cwd in the script's own repo resolved to '$(view_slugs)'"
! grep -q 'note: no --repo' "$WORK/r3b.out" || fail "the same-repo default printed a cwd note"
ok "cwd in the script's own repo keeps today's default"

# Not in a git repo: today's default, said on stderr.
run "$WORK/nogit" "$WORK/r3c.out" 42 --issue ASK-533 --engine codex
[ "$(view_slugs)" = "$HOME_SLUG" ] || fail "cwd outside git resolved to '$(view_slugs)'"
grep -q 'not in a git repo' "$WORK/r3c.out" || fail "cwd outside git: no stderr note about the default"
ok "cwd outside git: script's own repo, with a note on stderr"

# --repo still wins over the cwd.
run "$WORK/target" "$WORK/r3d.out" 42 --issue ASK-533 --engine codex --repo "$WORK/skel"
[ "$(view_slugs)" = "$HOME_SLUG" ] || fail "--repo did not override the cwd: '$(view_slugs)'"
ok "--repo overrides the cwd"

echo "PASS ($PASS checks) test-pr-review-issue-repo-guard.sh"
