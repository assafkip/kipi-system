#!/usr/bin/env bash
# Reproducer for ASK-6627 job 1: pr-review-agent.sh --replay.
#
# A replay re-runs the reviewer on a FROZEN past commit to compare two prompts.
# It must not move any gate: no commit status, no PR comment, no verdict record,
# no review file in the round-counted directory (that would spend a round), and
# it must review the frozen sha, not the PR's current head.
#
# Driven end to end: the REAL pr-review-agent.sh, a stub `claude` returning a
# real captured review, a stub `gh` that logs every call. Never the live API.
set -uo pipefail
export KIPI_FLEET_API_KEYS=0

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
SRC_DIR="$ROOT/q-system/.q-system/scripts"
FIXTURE="$SRC_DIR/test/fixtures/pr-verdict/real-review-request-changes.md"

PASS=0
fail() { echo "FAIL: $1" >&2; exit 1; }
ok()   { PASS=$((PASS + 1)); echo "  ok: $1"; }
unset KIPI_TARGET_REPO KIPI_REVIEW_ENGINE KIPI_REVIEWER_TOKEN_ENV GH_TOKEN GITHUB_TOKEN 2>/dev/null || true

[ -f "$SRC_DIR/pr-review-agent.sh" ] || fail "pr-review-agent.sh missing at $SRC_DIR"
[ -s "$FIXTURE" ] || fail "the captured review fixture is missing: $FIXTURE"
REAL_GIT="$(command -v git)" || fail "git not on PATH"

WORK="$(mktemp -d)"
trap 'command rm -rf -- "$WORK"' EXIT
G() { git -c user.email=t@t.t -c user.name=t "$@"; }
STUB="$WORK/bin"; mkdir -p "$STUB" "$WORK/home"

git init -q --bare "$WORK/origin-homerepo.git"
git -C "$WORK/origin-homerepo.git" symbolic-ref HEAD refs/heads/main
mkdir -p "$WORK/skel/q-system/.q-system/scripts"
git init -q "$WORK/skel"
git -C "$WORK/skel" config "url.$WORK/origin-.insteadOf" "https://github.com/owner/"
cp "$SRC_DIR/pr-review-agent.sh" "$SRC_DIR/pr-verdict-lib.sh" "$SRC_DIR/repo-slug-lib.sh" \
   "$SRC_DIR/env-failure-lib.sh" "$SRC_DIR/reviewer-token-lib.sh" "$SRC_DIR/review-lean-lib.sh" \
   "$WORK/skel/q-system/.q-system/scripts/"
G -C "$WORK/skel" add -A; G -C "$WORK/skel" commit -q -m "c1"
git -C "$WORK/skel" branch -M main
git -C "$WORK/skel" remote add origin "https://github.com/owner/homerepo.git"
git -C "$WORK/skel" push -q -u origin main
# The PR branch: FROZEN is the commit a past round reviewed, CURRENT is the head now.
G -C "$WORK/skel" checkout -q -b feature
echo frozen > "$WORK/skel/frozen.txt"; G -C "$WORK/skel" add -A; G -C "$WORK/skel" commit -q -m "frozen"
FROZEN="$(git -C "$WORK/skel" rev-parse HEAD)"
echo later > "$WORK/skel/later.txt"; G -C "$WORK/skel" add -A; G -C "$WORK/skel" commit -q -m "later"
CURRENT="$(git -C "$WORK/skel" rev-parse HEAD)"
G -C "$WORK/skel" checkout -q main
AGENT="$WORK/skel/q-system/.q-system/scripts/pr-review-agent.sh"

GH_LOG="$WORK/gh.txt"
cat > "$STUB/gh" <<EOF
#!/usr/bin/env bash
printf '%s\n' "\$*" >> "$GH_LOG"
case "\$*" in
  *"pr view"*"headRefOid"*) printf '%s\t%s\n' "$CURRENT" "PR 42 (ASK-AAA)" ;;
  *"pr view"*"baseRefName"*) echo main ;;
  *"pr diff"*)              echo "diff --git a/later.txt b/later.txt" ;;
  *"api"*)                  echo '{}' ;;
esac
exit 0
EOF
CLAUDE_LOG="$WORK/claude.txt"
cat > "$STUB/claude" <<EOF
#!/usr/bin/env bash
echo ran >> "$CLAUDE_LOG"
cat "$FIXTURE"
exit 0
EOF
printf '#!/usr/bin/env bash\necho "STUB codex ran"\nexit 0\n' > "$STUB/codex"
chmod +x "$STUB/gh" "$STUB/claude" "$STUB/codex"
export PATH="$STUB:$PATH"
[ "$(command -v git)" = "$REAL_GIT" ] || fail "git was shadowed by a stub"

RC=0
run_agent() {  # run_agent <out> <args...>
  local out="$1"; shift
  : > "$GH_LOG"; : > "$CLAUDE_LOG"
  ( cd "$WORK/skel" \
    && env HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" KIPI_NOTIFY="/usr/bin/true" \
       KIPI_REVIEW_LOCAL_DIFF_NO_FETCH=1 bash "$AGENT" 42 --issue ASK-AAA "$@" ) >"$out" 2>&1
  RC=$?
}
REVIEWS="$WORK/home/.config/kipi/pr-reviews"

# --- 1. a replay reviews the frozen sha and moves no gate ---------------------
REPLAY_OUT="$WORK/replay/pr42-r1.md"
mkdir -p "$WORK/replay"
run_agent "$WORK/run1.out" --replay "$FROZEN" --replay-round 1 --replay-out "$REPLAY_OUT"
[ "$RC" = 0 ] || fail "the replay run exited $RC. Output:
$(tail -25 "$WORK/run1.out" | sed 's/^/        /')"
[ -s "$CLAUDE_LOG" ] || fail "the replay never called the model"
[ -s "$REPLAY_OUT" ] || fail "no review written to --replay-out $REPLAY_OUT"
[ -s "$REPLAY_OUT.json" ] || fail "no result record written to $REPLAY_OUT.json"
python3 - "$REPLAY_OUT.json" "$FROZEN" <<'PY' || fail "the result record is wrong: $(cat "$REPLAY_OUT.json")"
import json, sys
d = json.load(open(sys.argv[1]))
assert d["head_sha"] == sys.argv[2], d
assert d["verdict"] == "REQUEST CHANGES", d
assert d["round"] == 1, d
assert sum(d["counts"].values()) > 0, d
PY
ok "the replay reviewed the frozen sha and wrote its verdict to the replay file only"

grep -q "statuses/" "$GH_LOG" && fail "a replay posted a commit status:
$(cat "$GH_LOG")"
grep -q "pr comment" "$GH_LOG" && fail "a replay commented on the PR"
grep -q "pr diff" "$GH_LOG" && fail "a replay read the CURRENT diff from gh instead of the frozen commit's"
ok "no status, no comment, no current-head diff"

LEFT="$(find "$REVIEWS" -name '*pr-42*' 2>/dev/null)"
[ -z "$LEFT" ] || fail "a replay left round-counted files behind (spends a round or moves the gate):
$LEFT"
ok "no review file and no verdict record in the round-counted directory"

# --- 2. --replay with --post is refused before any model call ----------------
run_agent "$WORK/run2.out" --replay "$FROZEN" --replay-round 1 --replay-out "$REPLAY_OUT.2" --post
[ "$RC" != 0 ] || fail "--replay with --post was accepted"
[ -s "$CLAUDE_LOG" ] && fail "--replay with --post still called the model"
ok "--replay with --post is refused before the model runs"

# --- 3. every earlier-round reader in a replay stops at --replay-before ------
# The ASK-6756 scope drop read every review file of the PR, so a replay of R2 saw the
# historical R3 as "the last earlier round" (ASK-6627 fresh replay). Line 643's loop is
# the round count, which a replay overrides from --replay-round, so it is exempt.
A="$SRC_DIR/pr-review-agent.sh"
FN="$(sed -n '/^replay_sees_review() {/,/^}/p' "$A")"
[ -n "$FN" ] || fail "replay_sees_review() is missing from pr-review-agent.sh"
(
  eval "$FN"; PR=1067; REPLAY=1; REPLAY_BEFORE=20261208-162658
  replay_sees_review /x/owner-repo-pr-1067-20261208-161714.md || fail "an earlier round was hidden from the replay"
  replay_sees_review /x/owner-repo-pr-1067-20261208-162658.md && fail "the replayed round's own file was shown to the replay"
  replay_sees_review /x/owner-repo-pr-1067-20261208-170000.md && fail "a LATER round was shown to the replay"
  REPLAY_BEFORE=""; replay_sees_review /x/owner-repo-pr-1067-20261208-161714.md && fail "a replay with no --replay-before saw a review file"
  REPLAY=0; replay_sees_review /x/owner-repo-pr-1067-20261208-170000.md || fail "a normal run lost a review file"
  exit 0
) || exit 1
for ln in $(grep -n 'for _f in $(review_md_glob' "$A" | cut -d: -f1 | tail -n +2); do
  sed -n "$ln,$((ln + 3))p" "$A" | grep -q 'replay_sees_review' \
    || fail "the review-file loop at pr-review-agent.sh:$ln reads earlier rounds without replay_sees_review"
done
ok "a replay reads only rounds stamped before --replay-before, in the context and in the scope drop"

echo "PASS ($PASS checks)"
