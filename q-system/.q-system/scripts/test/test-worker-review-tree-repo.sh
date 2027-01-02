#!/usr/bin/env bash
# ASK-7765: an issue tree can be on a different remote from the checkout that
# dispatched it. The worker used to look up and review the PR against the
# dispatched repo, so a tree on one remote had its PR number resolved against
# another repo's same-numbered PR.
#
# Properties, all through the real scripts with real git and a fake gh:
#   1. the worker's existing-PR lookup is scoped to the issue TREE's origin,
#      and the reviewer it launches gets --repo <tree>;
#   2. converge's pr_for_branch is scoped to the issue TREE's origin even when
#      KIPI_TARGET_REPO names the home checkout, WITHOUT exporting the worktree
#      as the worker's repo identity;
#   3. the worker arms auto-merge at gate 10 in the same repo it resolved the
#      PR number from.
#
# Isolation: HOME / KIPI_SKEL / KIPI_STATE_DIR inside a temp dir; python3, gh,
# claude and the reviewer are stubbed. git stays REAL -- real origins are the
# subject. No live repo names: this file ships to every instance.
set -uo pipefail
export KIPI_ROUTE_SEAT=claude
export KIPI_FLEET_API_KEYS=0

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
SCRIPTS="$ROOT/q-system/.q-system/scripts"
WORKER="$SCRIPTS/linear-worker.sh"
CONVERGE="$SCRIPTS/converge.sh"
PASS=0
fail() { echo "FAIL: $1" >&2; exit 1; }
ok()   { PASS=$((PASS + 1)); echo "  ok: $1"; }
[ -f "$WORKER" ] || fail "missing $WORKER"
[ -f "$CONVERGE" ] || fail "missing $CONVERGE"
REAL_PY="$(command -v python3)" || fail "python3 not on PATH"
REAL_GIT="$(command -v git)"    || fail "git not on PATH"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
unset KIPI_LINEAR_CLAIMS KIPI_SESSION_ID CLAUDE_SESSION_ID KIPI_TARGET_REPO \
      KIPI_SLUG_REGISTRY KIPI_DISPATCH_TARGETS 2>/dev/null || true

G() { git -c user.email=t@t.t -c user.name=t "$@"; }
STUB="$WORK/bin"; mkdir -p "$STUB" "$WORK/home" "$WORK/state"
HOME_SLUG="assafkip/homerepo"
CROSS_SLUG="assafkip/crossrepo"

mkrepo() {  # mkrepo <dir> <name> -- github-shaped origin, local transport
  git init -q --bare "$WORK/origin-$2.git"
  git -C "$WORK/origin-$2.git" symbolic-ref HEAD refs/heads/main
  git init -q "$1"
  git -C "$1" config "url.$WORK/origin-.insteadOf" "https://github.com/assafkip/"
  G -C "$1" commit -q --allow-empty -m c1
  git -C "$1" branch -M main
  git -C "$1" remote add origin "https://github.com/assafkip/$2.git"
  git -C "$1" push -q -u origin main
  git -C "$1" remote set-head origin main
}
mkrepo "$WORK/skel" homerepo
mkrepo "$WORK/cross-main" crossrepo

# The tree a previous, correctly-routed dispatch left behind. Its origin is the
# cross repo while this run's --repo is the home checkout.
git -C "$WORK/cross-main" branch sana/ask-aaa
git -C "$WORK/cross-main" worktree add -q "$WORK/state/worktrees/ask-aaa" sana/ask-aaa

GH_LOG="$WORK/gh-resolved.txt"; : > "$GH_LOG"
GH_STATE="$WORK/gh-state"; mkdir -p "$GH_STATE"
REVIEW_CALLS="$WORK/review-calls.txt"; : > "$REVIEW_CALLS"
export GH_LOG GH_STATE REVIEW_CALLS

cat > "$STUB/gh" <<'EOF'
#!/usr/bin/env bash
R=""; prev=""
for a in "$@"; do
  case "$prev" in -R|--repo) R="$a" ;; esac
  prev="$a"
done
if [ -z "$R" ]; then
  url="$(git config --get remote.origin.url 2>/dev/null)"
  R="${url#https://github.com/}"; R="${R%.git}"
  [ "$R" = "$url" ] && R="UNRESOLVED"
fi
printf '%s\t%s\n' "$R" "$*" >> "$GH_LOG"
if [ "${GH_STUB_MODE:-worker}" = "converge" ]; then
  case "$*" in
    *"pr list"*) echo 42 ;;
    *"pr view"*) echo deadbeefdeadbeefdeadbeefdeadbeefdeadbeef ;;
  esac
  exit 0
fi
if [ "${GH_STUB_MODE:-worker}" = "multi" ]; then
  case "$*" in
    *"pr create"*) echo "https://github.com/x/y/pull/1036" ;;
  esac
  exit 0
fi
if [ "${GH_STUB_MODE:-worker}" = "gate10" ]; then
  case "$*" in
    *"pr list"*)          echo 42 ;;
    *"pr merge --auto"*)  touch "$GH_STATE/armed"; echo "armed" ;;
    *"autoMergeRequest"*) [ -f "$GH_STATE/armed" ] && echo true || echo false ;;
    *"mergeStateStatus"*) echo CLEAN ;;
    *"headRefOid"*)       echo deadbeefdeadbeefdeadbeefdeadbeefdeadbeef ;;
    *"baseRefName"*)      echo main ;;
    *"isDraft"*)          echo false ;;
    *"pulls/42/commits"*) : ;;
    *"compare/"*)         echo identical ;;
  esac
  exit 0
fi
case "$*" in
  *"pr create"*) touch "$GH_STATE/created"; echo "https://github.com/x/y/pull/1036" ;;
  *"pr list"*)   [ -f "$GH_STATE/created" ] && echo 1036 ;;
esac
exit 0
EOF
chmod +x "$STUB/gh"

cat > "$STUB/reviewer.sh" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$REVIEW_CALLS"
exit 0
EOF
chmod +x "$STUB/reviewer.sh"

cat > "$STUB/claude" <<'EOF'
#!/usr/bin/env bash
git -c user.email=t@t.t -c user.name=t commit -q --allow-empty -m "agent work"
exit 0
EOF
chmod +x "$STUB/claude"
printf '#!/usr/bin/env bash\nexit 0\n' > "$STUB/notify"; chmod +x "$STUB/notify"

cat > "$STUB/python3" <<EOF
#!/usr/bin/env bash
case "\${1:-}" in
  -) cat >/dev/null
     printf '%s\n' '{"ready":[{"id":"ASK-AAA","title":"t","project":"crossproj"}],"total_open":1}'
     exit 0 ;;
  *linear-sync.py) exit 0 ;;
esac
exec "$REAL_PY" "\$@"
EOF
chmod +x "$STUB/python3"
export PATH="$STUB:$PATH"
[ "$(command -v git)" = "$REAL_GIT" ] || fail "git was shadowed by a stub"

# ===========================================================================
# 1. worker: review call for an issue whose tree origin differs from --repo
# ===========================================================================
( cd "$WORK/skel" \
  && HOME="$WORK/home" KIPI_SKEL="$WORK/skel" KIPI_STATE_DIR="$WORK/state" \
     KIPI_NOTIFY="$STUB/notify" KIPI_PR_REVIEWER="bash $STUB/reviewer.sh" \
     KIPI_LINEAR_PROJECT="crossproj" \
     bash "$WORKER" --apply --repo "$WORK/skel" --issue ASK-AAA --limit 1 \
) >"$WORK/worker.out" 2>&1
W_RC=$?
echo "  [ctx] worker rc: $W_RC"

LOOKUP_SLUG="$(awk -F'\t' '$2 ~ /pr list/ && $2 ~ /--head sana\/ask-aaa/ {print $1; exit}' "$GH_LOG")"
[ "$LOOKUP_SLUG" = "$CROSS_SLUG" ] \
  || fail "worker existing-PR lookup resolved to '${LOOKUP_SLUG:-<nothing>}', expected $CROSS_SLUG (the tree's origin). gh calls:
$(sed 's/^/        /' "$GH_LOG")"
ok "worker PR lookup uses the issue tree's repo ($CROSS_SLUG)"

grep -q -- "--repo $WORK/state/worktrees/ask-aaa" "$REVIEW_CALLS" \
  || fail "reviewer did not get --repo <tree>. Reviewer calls:
$(sed 's/^/        /' "$REVIEW_CALLS")"
ok "worker review call passes the issue tree to pr-review-agent.sh"

# ===========================================================================
# 2. converge: pr_for_branch follows the tree, not the home carrier
# ===========================================================================
git -C "$WORK/cross-main" branch sana/ask-bbb
git -C "$WORK/cross-main" worktree add -q "$WORK/conv-state/worktrees/ask-bbb" sana/ask-bbb
: > "$GH_LOG"
( cd "$WORK/skel" \
  && HOME="$WORK/home" KIPI_SKEL="$WORK/skel" KIPI_STATE_DIR="$WORK/conv-state" \
     KIPI_TARGET_REPO="$WORK/skel" KIPI_NOTIFY="$STUB/notify" GH_STUB_MODE=converge \
     bash "$CONVERGE" --issue ASK-BBB --dry \
) >"$WORK/converge.out" 2>&1
C_RC=$?
echo "  [ctx] converge rc: $C_RC"

CONV_SLUGS="$(awk -F'\t' '$2 ~ /pr list/ {print $1}' "$GH_LOG" | sort -u)"
[ "$CONV_SLUGS" = "$CROSS_SLUG" ] \
  || fail "converge pr_for_branch resolved to '${CONV_SLUGS:-<nothing>}', expected $CROSS_SLUG. gh calls:
$(sed 's/^/        /' "$GH_LOG")"
ok "converge PR lookup uses the issue tree's repo ($CROSS_SLUG)"

# ===========================================================================
# 3. converge: a tree directory without this issue's branch is NOT adopted.
#    The directory name alone is not a repository of record; the branch must
#    actually live there.
# ===========================================================================
mkrepo "$WORK/other-main" otherrepo
git -C "$WORK/other-main" worktree add -q -b otherbranch \
  "$WORK/conv-state-neg/worktrees/ask-ccc"
: > "$GH_LOG"
( cd "$WORK/skel" \
  && HOME="$WORK/home" KIPI_SKEL="$WORK/skel" KIPI_STATE_DIR="$WORK/conv-state-neg" \
     KIPI_TARGET_REPO="$WORK/skel" KIPI_NOTIFY="$STUB/notify" GH_STUB_MODE=converge \
     bash "$CONVERGE" --issue ASK-CCC --dry \
) >"$WORK/converge-neg.out" 2>&1
NEG_SLUGS="$(awk -F'\t' '$2 ~ /pr list/ {print $1}' "$GH_LOG" | sort -u)"
[ "$NEG_SLUGS" = "$HOME_SLUG" ] \
  || fail "a tree without sana/ask-ccc was adopted: pr_for_branch resolved to '${NEG_SLUGS:-<nothing>}', expected $HOME_SLUG. gh calls:
$(sed 's/^/        /' "$GH_LOG")"
ok "converge keeps the carrier when the tree lacks this issue's branch"

# ===========================================================================
# 4. a cross-repo issue must not leak its slug into the NEXT issue in the same
#    worker run. The run-level home slug is restored per iteration; a tree that
#    does not exist yet falls back to it.
# ===========================================================================
mkrepo "$WORK/cross-multi" crossmulti
git -C "$WORK/cross-multi" branch sana/ask-aaa
git -C "$WORK/cross-multi" worktree add -q "$WORK/multi-state/worktrees/ask-aaa" sana/ask-aaa
cat > "$STUB/python3" <<EOF
#!/usr/bin/env bash
case "\${1:-}" in
  -) cat >/dev/null
     printf '%s\n' '{"ready":[{"id":"ASK-AAA","title":"t","project":"crossproj"},{"id":"ASK-BBB","title":"t","project":"crossproj"}],"total_open":2}'
     exit 0 ;;
  *linear-sync.py) exit 0 ;;
esac
exec "$REAL_PY" "\$@"
EOF
chmod +x "$STUB/python3"
: > "$GH_LOG"
( cd "$WORK/skel" \
  && HOME="$WORK/home" KIPI_SKEL="$WORK/skel" KIPI_STATE_DIR="$WORK/multi-state" \
     KIPI_NOTIFY="$STUB/notify" KIPI_PR_REVIEWER="bash $STUB/reviewer.sh" \
     KIPI_LINEAR_PROJECT="crossproj" GH_STUB_MODE=multi \
     bash "$WORKER" --apply --repo "$WORK/skel" --limit 2 \
) >"$WORK/worker-multi.out" 2>&1
MULTI_SLUG="$(awk -F'\t' '$2 ~ /pr list/ && $2 ~ /--head sana\/ask-bbb/ {print $1; exit}' "$GH_LOG")"
[ "$MULTI_SLUG" = "$HOME_SLUG" ] \
  || fail "the cross-repo issue leaked its repo into ASK-BBB: lookup resolved to '${MULTI_SLUG:-<nothing>}', expected $HOME_SLUG. gh calls:
$(sed 's/^/        /' "$GH_LOG")"
ok "the next issue in the same run resolves from the run repo, not the previous tree"

# ===========================================================================
# 5. the gate-20 start (review_unreviewed_pr) passes the tree too. It is the
#    other worker call into pr-review-agent.sh, so fixing only the main review
#    call would leave the same wrong-repo refusal on the next tick.
# ===========================================================================
FN="$(awk '/^review_unreviewed_pr\(\) \{/ {on=1} on {print} on && /^}/ {exit}' "$WORKER")"
[ -n "$FN" ] || fail "review_unreviewed_pr() is not in $WORKER"
. "$SCRIPTS/repo-slug-lib.sh"
. "$SCRIPTS/pr-verdict-lib.sh"
eval "$FN"
REVIEWS_DIR="$WORK/g20-reviews"; mkdir -p "$REVIEWS_DIR"
TARGET_SLUG="$CROSS_SLUG"
LOG="$WORK/g20.log"; : > "$LOG"
say() { echo "$*" >> "$LOG"; }
LEDGER="$SCRIPTS/attempts-ledger.py"
ATTEMPTS="$WORK/g20-attempts.json"; echo '{}' > "$ATTEMPTS"
REVIEWER_CMD="bash $STUB/reviewer.sh"
pr_head_sha() { echo eeeeeeeeeeee5555; }
mkdir -p "$WORK/g20-tree"
: > "$REVIEW_CALLS"
TREE="$WORK/g20-tree" review_unreviewed_pr 88 ASK-88 >/dev/null
grep -qx "88 --issue ASK-88 --post --engine claude --repo $WORK/g20-tree" "$REVIEW_CALLS" \
  || fail "the gate-20 reviewer call did not get --repo <tree>. Calls:
$(sed 's/^/        /' "$REVIEW_CALLS")"
ok "the gate-20 review start passes the issue tree to pr-review-agent.sh"

# ===========================================================================
# 6. converge must NOT export the issue worktree as KIPI_TARGET_REPO. The tree
#    says where the PR lives; the worker's repo identity comes from the
#    dispatched/resolved checkout. A worktree basename matches no Linear
#    project, so exporting it pages MISCONFIG and exits 9 on every round.
#    The fake worker records what it inherits and brakes the round.
# ===========================================================================
cat > "$STUB/worker-env.sh" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "${KIPI_TARGET_REPO-<unset>}" > "$WORKER_ENV_OUT"
exit 3
EOF
chmod +x "$STUB/worker-env.sh"
git -C "$WORK/cross-main" branch -f sana/ask-ddd >/dev/null 2>&1 || true
git -C "$WORK/cross-main" worktree add -q -f "$WORK/env-state/worktrees/ask-ddd" sana/ask-ddd
WORKER_ENV_OUT="$WORK/worker-env-out.txt"
(
  cd "$WORK/skel" \
  && HOME="$WORK/home" KIPI_SKEL="$WORK/skel" KIPI_STATE_DIR="$WORK/env-state" \
     KIPI_TARGET_REPO="$WORK/skel" KIPI_NOTIFY="$STUB/notify" \
     KIPI_CONVERGE_WORKER="bash $STUB/worker-env.sh" WORKER_ENV_OUT="$WORKER_ENV_OUT" \
     bash "$CONVERGE" --issue ASK-DDD --max-rounds 1
) >"$WORK/converge-env.out" 2>&1
ENV_SAW="$(cat "$WORKER_ENV_OUT" 2>/dev/null || echo '<missing>')"
[ "$ENV_SAW" = "$WORK/skel" ] \
  || fail "the worker inherited KIPI_TARGET_REPO='$ENV_SAW', expected '$WORK/skel' (the dispatched checkout, not the issue worktree)"
ok "converge leaves KIPI_TARGET_REPO on the checkout, not the issue worktree"

# ===========================================================================
# 7. the worker resolves EXISTING_PR against the issue tree's repo, so the
#    auto-merge arm at gate 10 must run against that same repo. Arming through
#    the dispatched checkout can merge another repo's same-numbered PR.
# ===========================================================================
git -C "$WORK/cross-main" branch -f sana/ask-fff >/dev/null 2>&1 || true
git -C "$WORK/cross-main" worktree add -q -f "$WORK/g10-state/worktrees/ask-fff" sana/ask-fff
mkdir -p "$WORK/g10-state/pr-reviews" "$WORK/g10-gh-state"
printf '%s\n' '{"verdict":"APPROVE","head_sha":"deadbeefdeadbeefdeadbeefdeadbeefdeadbeef"}' \
  > "$WORK/g10-state/pr-reviews/assafkip_crossrepo__pr-42.verdict.json"
cat > "$STUB/python3" <<EOF
#!/usr/bin/env bash
case "\${1:-}" in
  -) cat >/dev/null
     printf '%s\n' '{"ready":[{"id":"ASK-FFF","title":"t","project":"crossproj"}],"total_open":1}'
     exit 0 ;;
  *linear-sync.py) exit 0 ;;
esac
exec "$REAL_PY" "\$@"
EOF
chmod +x "$STUB/python3"
: > "$GH_LOG"
(
  cd "$WORK/skel" \
  && HOME="$WORK/home" KIPI_SKEL="$WORK/skel" KIPI_STATE_DIR="$WORK/g10-state" \
     KIPI_NOTIFY="$STUB/notify" KIPI_PR_REVIEWER="bash $STUB/reviewer.sh" \
     KIPI_LINEAR_PROJECT="crossproj" GH_STUB_MODE=gate10 GH_STATE="$WORK/g10-gh-state" \
     bash "$WORKER" --apply --repo "$WORK/skel" --issue ASK-FFF --limit 1
) >"$WORK/worker-gate10.out" 2>&1
ARM_REPO="$(awk -F'\t' '$2 ~ /pr merge --auto/ {print $1; exit}' "$GH_LOG")"
[ "$ARM_REPO" = "$CROSS_SLUG" ] \
  || fail "gate 10 armed auto-merge against '${ARM_REPO:-<nothing>}', expected $CROSS_SLUG (the tree's repo, which resolved PR #42). gh calls:
$(sed 's/^/        /' "$GH_LOG")"
ok "gate 10 arms auto-merge in the tree's repo, not the dispatched checkout"

echo "PASS ($PASS checks) test-worker-review-tree-repo.sh"
exit 0