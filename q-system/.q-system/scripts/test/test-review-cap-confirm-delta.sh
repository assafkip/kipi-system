#!/usr/bin/env bash
# ASK-7788: at the round cap, a post-approval push that only modifies approved files gets
# ONE delta-only review of approved..head instead of the cap-ladder hand-off.
#
# THE SCAR. ASK-6902 (PR #1104) stopped carrying an approval over a fix commit because no
# model read it (#1101, #1102, #1103 on 2026-12-11), and rule 11 says every later round
# reads the delta. At the cap that left a real fix pushed after a round-3 APPROVE with no
# round to be read in, so cap-ladder.py closed PRs that were already approved
# (rca-ask6627-prs-never-converge-2026-12-09.md). The fix grants a READ, never a carry.
#
# WHAT RED LOOKS LIKE (origin/main): the in-files fix push is REFUSED at the cap, with 0
# model calls and a pending status. GREEN: 1 model call, its delta is approved..head, and
# success is posted on the new head.
#
# THE NEGATIVES carry the weight, because success is the one state that merges. Each must be
# refused at the cap with 0 model calls:
#   - a push that ADDS a file
#   - a push that edits an approved file under .claude/ (protected: always the full way)
#   - a second push after the confirm round (one extension per PR, never a loop)
#
# Mutant: KIPI_TEST_MUTANT=anyconfirm makes approval_confirm_paths say confirm to everything;
# the added-file negative must go red.
#
# Isolation: HOME, KIPI_STATE_DIR, the repo, gh and claude are fixtures in a mktemp dir. No
# live PR is read and no model is spent.
set -uo pipefail
export KIPI_ROUTE_SEAT=claude
export KIPI_FLEET_API_KEYS=0
export KIPI_REVIEW_LOCAL_DIFF_NO_FETCH=1

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
SRC_DIR="$ROOT/q-system/.q-system/scripts"
PASS=0
fail() { echo "FAIL: $1" >&2; exit 1; }
ok()   { PASS=$((PASS + 1)); echo "  ok: $1"; }
[ -f "$SRC_DIR/pr-review-agent.sh" ] || fail "pr-review-agent.sh missing at $SRC_DIR"
REAL_GIT="$(command -v git)" || fail "git not on PATH"

WORK="$(mktemp -d)"
printf '{}' > "$WORK/lane-tickets.json"; mkdir -p "$WORK/lanes"
export KIPI_LANE_TICKETS="$WORK/lane-tickets.json" KIPI_LANES_DIR="$WORK/lanes"
trap 'rm -rf "$WORK"' EXIT
unset KIPI_TARGET_REPO KIPI_REVIEW_ENGINE KIPI_REVIEW_PRIMARY_ENGINE KIPI_REVIEW_MAX_ROUNDS 2>/dev/null || true

G() { git -c user.email=t@t.t -c user.name=t "$@"; }
STUB="$WORK/bin"; mkdir -p "$STUB"
R="$WORK/skel"
mkdir -p "$R/q-system/.q-system/scripts" "$R/.claude"
git init -q "$R"
echo "readme" > "$R/README.md"
G -C "$R" add -A; G -C "$R" commit -q -m "base"
git -C "$R" branch -M base
git -C "$R" checkout -q -b pr
echo "code" > "$R/FILE.txt"
echo "rule" > "$R/.claude/rule.md"
cp "$SRC_DIR/pr-review-agent.sh" "$SRC_DIR/fleet-run.sh" "$SRC_DIR/pr-verdict-lib.sh" "$SRC_DIR/repo-slug-lib.sh" \
   "$SRC_DIR/env-failure-lib.sh" "$SRC_DIR/reviewer-token-lib.sh" "$SRC_DIR/review-lean-lib.sh" \
   "$R/q-system/.q-system/scripts/"
if [ "${KIPI_TEST_MUTANT:-}" = "anyconfirm" ]; then
  python3 - "$R/q-system/.q-system/scripts/pr-verdict-lib.sh" <<'PY' || fail "mutant anchor missing"
import sys
p = sys.argv[1]; s = open(p).read()
anchor = "approval_confirm_paths() {\n"
assert anchor in s
open(p, "w").write(s.replace(anchor, anchor + "  echo confirm; return 0\n", 1))
PY
fi
G -C "$R" add -A; G -C "$R" commit -q -m "the PR"
git -C "$R" remote add origin "https://github.com/example-owner/example-repo.git"
# The agent reads origin/<base>; KIPI_REVIEW_LOCAL_DIFF_NO_FETCH keeps it off the network.
git -C "$R" update-ref refs/remotes/origin/base "$(git -C "$R" rev-parse base)"
AGENT="$R/q-system/.q-system/scripts/pr-review-agent.sh"
SHA="$(git -C "$R" rev-parse HEAD)"
echo "$SHA" > "$WORK/pr-head"

GH_LOG="$WORK/gh-calls.txt"; : > "$GH_LOG"
cat > "$STUB/gh" <<EOF
#!/usr/bin/env bash
printf '%s\n' "\$*" >> "$GH_LOG"
case "\$*" in
  *"pr view"*"headRefOid"*) printf '%s\t%s\n' "\$(cat "$WORK/pr-head")" "a PR title" ;;
  *"pr view"*"baseRefName"*) echo base ;;
  *"pr diff"*)              echo "diff --git a/FILE.txt b/FILE.txt" ;;
  *"pr comment"*)           echo "https://github.com/example-owner/example-repo/pull/1#issuecomment-1" ;;
  *"statuses/"*)            echo '{}' ;;
  *"api"*)                  echo '{}' ;;
esac
exit 0
EOF
chmod +x "$STUB/gh"
CLAUDE_LOG="$WORK/claude-calls.txt"; : > "$CLAUDE_LOG"
cat > "$STUB/claude" <<EOF
#!/usr/bin/env bash
echo call >> "$CLAUDE_LOG"
cat <<'REVIEW'
VERDICT: APPROVE WITH NITS
FINDINGS:
severity|file|line|what
minor|FILE.txt|1|a nit
END FINDINGS
REVIEW
exit 0
EOF
chmod +x "$STUB/claude"
printf '#!/usr/bin/env bash\nexit 0\n' > "$STUB/codex"; chmod +x "$STUB/codex"
printf '#!/usr/bin/env bash\nexit 0\n' > "$STUB/notify"; chmod +x "$STUB/notify"
export PATH="$STUB:$PATH"
[ "$(command -v git)" = "$REAL_GIT" ] || fail "git was shadowed by a stub"

calls() { wc -l <"$CLAUDE_LOG" | tr -d ' '; }
run_reviewer() {  # run_reviewer <out-file> [extra args...]
  local out="$1"; shift
  ( cd "$R" && HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" KIPI_NOTIFY="$STUB/notify" \
       bash "$AGENT" 1 --engine claude "$@" ) >"$out" 2>&1
  echo $? > "$out.rc"
}
posts_on() { grep "statuses/$1" "$GH_LOG" | grep -v 'commits/' | grep "state=$2" | grep -c 'context=kipi/reviewer-approved' || true; }
push() {  # push <branch-from-sha> <kind>: commit a push on the PR head, point the stub at it
  git -C "$R" checkout -q "$1"
  case "$2" in
    edit)   echo "fix" >> "$R/FILE.txt" ;;
    add)    echo "new" > "$R/NEW.txt" ;;
    claude) echo "more" >> "$R/.claude/rule.md" ;;
  esac
  G -C "$R" add -A; G -C "$R" commit -q -m "push $2"
  git -C "$R" rev-parse HEAD > "$WORK/pr-head"
}
clear_cap() { for _m in $(find "$WORK/home" -name '.round-cap-*' 2>/dev/null); do rm -f "$_m"; done; }

# Control: three approving rounds on SHA (--full, so each one is a real read).
for n in 1 2 3; do run_reviewer "$WORK/r$n.out" --full; sleep 1; done
[ "$(calls)" = "3" ] || fail "the three control rounds did not each call the model ($(calls) calls): $(tail -20 "$WORK/r3.out")"
REC="$(find "$WORK" -name '*.verdict.json' | head -1)"
[ -n "$REC" ] || fail "no verdict record after three rounds"
python3 - "$REC" "$SHA" <<'PY' || fail "the round-3 record is not a usable approval on SHA (control broken): $(cat "$REC")"
import json,sys
d=json.load(open(sys.argv[1]))
assert d["usable"] is True and d["verdict"].startswith("APPROVE") and d["head_sha"]==sys.argv[2], d
PY
cp "$REC" "$WORK/rec.good"
ok "control: three rounds left a usable approval on the approved head"

# NEGATIVE 1: a push that adds a file. Refused at the cap, no model call.
push "$SHA" add; H="$(cat "$WORK/pr-head")"
: > "$GH_LOG"; before="$(calls)"; run_reviewer "$WORK/neg-add.out" --post
grep -q 'head sha under review: '"$H" "$WORK/neg-add.out" || fail "the stub did not move the head (vacuous negative): $(tail -20 "$WORK/neg-add.out")"
[ "$(calls)" = "$before" ] || fail "a push adding a file got a model call past the cap: $(grep -i 'cap' "$WORK/neg-add.out")"
[ "$(posts_on "$H" success)" = "0" ] || fail "a push adding a file got success"
grep -q 'REFUSING' "$WORK/neg-add.out" || fail "a push adding a file was not refused at the cap"
clear_cap; cp "$WORK/rec.good" "$REC"
ok "a push adding a file: refused at the cap, 0 model calls"

# NEGATIVE 2: an edit to an approved .claude/ file. Protected: refused at the cap.
push "$SHA" claude; H="$(cat "$WORK/pr-head")"
: > "$GH_LOG"; before="$(calls)"; run_reviewer "$WORK/neg-claude.out" --post
[ "$(calls)" = "$before" ] || fail "a .claude/ edit got a model call past the cap"
[ "$(posts_on "$H" success)" = "0" ] || fail "a .claude/ edit got success"
grep -q 'REFUSING' "$WORK/neg-claude.out" || fail "a .claude/ edit was not refused at the cap"
# Where the confirm check ran (the branch; origin/main has none), it must say why it refused.
if grep -q 'no cap confirm' "$WORK/neg-claude.out"; then
  grep -q 'protected path' "$WORK/neg-claude.out" || fail "the .claude/ refusal did not name the protected path: $(grep 'no cap confirm' "$WORK/neg-claude.out")"
fi
clear_cap; cp "$WORK/rec.good" "$REC"
ok "an edit to an approved .claude/ file: refused at the cap, 0 model calls"

# POSITIVE: the fix push inside the approved files. One delta read, success on the new head.
push "$SHA" edit; H="$(cat "$WORK/pr-head")"
: > "$GH_LOG"; before="$(calls)"; run_reviewer "$WORK/pos.out" --post
[ "$(calls)" = "$((before + 1))" ] || fail "the in-files fix push did not get exactly one model call past the cap ($before -> $(calls)):
$(grep -iE 'cap|refus|delta' "$WORK/pos.out")"
grep -q "cap confirm: round 3 approved ${SHA:0:12}" "$WORK/pos.out" || fail "the run did not say it took the cap confirm path"
grep -q "delta: reviewing only ${SHA:0:12}..${H:0:12}" "$WORK/pos.out" || fail "the confirm round did not read the delta approved..head:
$(grep -i 'delta' "$WORK/pos.out")"
[ "$(posts_on "$H" success)" -ge 1 ] || fail "the approving confirm round did not post success on the new head:
$(cat "$GH_LOG")"
[ "$(posts_on "$H" pending)" = "0" ] || fail "the confirm round also posted the cap's pending"
ok "an in-files fix push at the cap: one delta read of approved..head, success posted"

# NEGATIVE 3: a second push after the confirm round. One extension only: refused.
push "$H" edit; H2="$(cat "$WORK/pr-head")"
: > "$GH_LOG"; before="$(calls)"; run_reviewer "$WORK/neg-again.out" --post
[ "$(calls)" = "$before" ] || fail "a second post-approval push got another model call past the cap"
[ "$(posts_on "$H2" success)" = "0" ] || fail "a second post-approval push got success"
grep -q 'REFUSING' "$WORK/neg-again.out" || fail "a second post-approval push was not refused"
ok "a second push after the confirm round: refused, 0 model calls"

echo "PASS ($PASS checks) test-review-cap-confirm-delta.sh"
