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
export PYTHONDONTWRITEBYTECODE=1  # change-size.py imports a module; its cache is not the push under test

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
   "$SRC_DIR/change-size.py" "$SRC_DIR/capability_manifest.py" "$SRC_DIR/review-tier.py" "$SRC_DIR/review-rounds.py" "$SRC_DIR/ci_red.py" "$SRC_DIR/approved_waits.py" "$SRC_DIR/ci-redrive.py" \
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
if [ "${KIPI_TEST_MUTANT:-}" = "lightcap" ]; then
  python3 - "$R/q-system/.q-system/scripts/pr-review-agent.sh" <<'PY' || fail "mutant anchor missing"
import sys
p = sys.argv[1]; s = open(p).read()
anchor = '  [ "$PRIOR_ROUNDS" -lt 3 ] || { echo "$PRIOR_ROUNDS model rounds already used; past the cap only a model read approves"; return; }\n'
assert anchor in s
open(p, "w").write(s.replace(anchor, "", 1))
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
  *"pr checks"*)             echo '[{"name":"ci","bucket":"pass"}]' ;;
  *"pr view"*"headRefOid"*) printf '%s\t%s\n' "\$(cat "$WORK/pr-head")" "a PR title" ;;
  *"pr view"*"headRefName,title"*) [ -f "$WORK/pr-branch" ] && printf '%s\t%s\n' "\$(cat "$WORK/pr-branch")" "Ergo build edits (ASK-7321)" ;;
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
       bash "$AGENT" "${RUN_PR:-1}" --engine claude "$@" ) >"$out" 2>&1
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

# ASK-3829: past the cap, the confirm path must spend a real model read. The light
# lane used to approve the shrunken PR with no model call, no review .md, and no
# round spent, so every later push got the same free green.
cp "$R/q-system/.q-system/scripts/pr-review-agent.sh" "$WORK/agent-under-test.sh"
git -C "$R" checkout -q base
mkdir -p "$R/q-system/.q-system/scripts"
cp "$SRC_DIR/pr-review-agent.sh" "$SRC_DIR/fleet-run.sh" "$SRC_DIR/pr-verdict-lib.sh" "$SRC_DIR/repo-slug-lib.sh" \
   "$SRC_DIR/env-failure-lib.sh" "$SRC_DIR/reviewer-token-lib.sh" "$SRC_DIR/review-lean-lib.sh" \
   "$SRC_DIR/change-size.py" "$SRC_DIR/capability_manifest.py" "$SRC_DIR/review-tier.py" "$SRC_DIR/review-rounds.py" "$SRC_DIR/ci_red.py" "$SRC_DIR/approved_waits.py" "$SRC_DIR/ci-redrive.py" \
   "$R/q-system/.q-system/scripts/"
cp "$WORK/agent-under-test.sh" "$R/q-system/.q-system/scripts/pr-review-agent.sh"
G -C "$R" add -A; G -C "$R" commit -q -m "base with the scripts under test"
git -C "$R" update-ref refs/remotes/origin/base HEAD
# THE REAL CASE, 2026-12-23: PR #1506. Its branch sana/ask-7321 had spent three rounds as #1305,
# the ladder raised #1506 for one more read, and its 2-line change went light and merged with none.
git -C "$R" checkout -q -b sana/ask-7321
mkdir -p "$R/tools"; echo 'x = 1' > "$R/tools/sweep.py"
G -C "$R" add -A; G -C "$R" commit -q -m "Ergo build edits, committed by the worker"
RC_SHA="$(git -C "$R" rev-parse HEAD)"; echo "$RC_SHA" > "$WORK/pr-head"
echo "sana/ask-7321" > "$WORK/pr-branch"
for n in 1 2 3; do
  python3 "$SRC_DIR/review-rounds.py" record --dir "$(dirname "$REC")" --slug example-owner/example-repo --pr 1305 \
    --issue ASK-7321 --branch sana/ask-7321 --head "$SHA" --review "pr-1305-round-$n.md" >/dev/null
done
python3 "$SRC_DIR/review-rounds.py" raise --dir "$(dirname "$REC")" --slug example-owner/example-repo --pr 1506 \
  --at 2026-12-23T05:09:17Z --ladder-log "$WORK/home/.local/state/kipi/cap-ladder/raises.jsonl" >/dev/null
: > "$GH_LOG"; before="$(calls)"; RUN_PR=1506 run_reviewer "$WORK/real-1506.out" --post
[ "$(calls)" = "$((before + 1))" ] || fail "PR #1506 replayed: a raised PR did not get exactly one model call ($before -> $(calls)):
$(grep -iE 'cap|light|refus|raise' "$WORK/real-1506.out")"
grep -q '3 model rounds already used' "$WORK/real-1506.out" || fail "PR #1506 replayed: the run did not count the branch's three rounds"
rm -f "$WORK/pr-branch"
ok "PR #1506 replayed: the raise buys one model read, no light approval"

git -C "$R" checkout -q -b lightcap-30 base
mkdir -p "$R/tools"
python3 -c "import sys; open(sys.argv[1],'w').write(''.join('x%d = %d\n' % (i,i) for i in range(30)))" "$R/tools/widget.py"
G -C "$R" add -A; G -C "$R" commit -q -m "30 app lines (tier M)"
CAP_SHA="$(git -C "$R" rev-parse HEAD)"
echo "$CAP_SHA" > "$WORK/pr-head"
python3 -c "import shutil,sys; [shutil.rmtree(p, ignore_errors=True) for p in sys.argv[1:]]" "$WORK/home" "$WORK/state"
: > "$GH_LOG"; : > "$CLAUDE_LOG"
for n in 1 2 3; do run_reviewer "$WORK/light-r$n.out" --full; sleep 1; done
[ "$(calls)" = "3" ] || fail "the light-case control rounds did not each call the model ($(calls) calls): $(tail -20 "$WORK/light-r3.out")"
LC_REC="$(find "$WORK/home" -name '*.verdict.json' | head -1)"
[ -n "$LC_REC" ] || fail "no verdict record after the light-case control rounds"
python3 - "$LC_REC" "$CAP_SHA" <<'PY' || fail "the light-case round-3 record is not a usable approval on the 30-line head: $(cat "$LC_REC")"
import json,sys
d=json.load(open(sys.argv[1]))
assert d["usable"] is True and d["verdict"].startswith("APPROVE") and d["head_sha"]==sys.argv[2], d
PY
ok "light-case control: three real rounds left a usable approval on the 30-line head"

python3 -c "import sys; open(sys.argv[1],'w').write(''.join('x%d = %d\n' % (i,i) for i in range(12)))" "$R/tools/widget.py"
G -C "$R" add -A; G -C "$R" commit -q -m "fix: drop 18 lines"
H="$(git -C "$R" rev-parse HEAD)"; echo "$H" > "$WORK/pr-head"
: > "$GH_LOG"; before="$(calls)"; mds_before="$(find "$WORK/home" -name '*pr-1-*.md' | wc -l | tr -d ' ')"
run_reviewer "$WORK/light-push1.out" --post
[ "$(calls)" = "$((before + 1))" ] || fail "the cap-confirm run did not get exactly one model call ($before -> $(calls)):
$(grep -iE 'cap|light|refus|delta' "$WORK/light-push1.out")"
! grep -q 'light-lane verdict' "$WORK/light-push1.out" || fail "the cap-confirm run took the light lane:
$(grep -iE 'cap|light' "$WORK/light-push1.out")"
[ "$(find "$WORK/home" -name '*pr-1-*.md' | wc -l | tr -d ' ')" = "$((mds_before + 1))" ] || fail "the cap-confirm run wrote no review file"
[ "$(posts_on "$H" success)" -ge 1 ] || fail "the cap-confirm run did not post success on the new head:
$(cat "$GH_LOG")"
ok "a shrunken PR at the cap: one model call, a new review file, success only after it"

python3 -c "import sys; open(sys.argv[1],'w').write(''.join('y%d = %d\n' % (i,i) for i in range(12)))" "$R/tools/widget.py"
G -C "$R" add -A; G -C "$R" commit -q -m "another in-files fix"
H2="$(git -C "$R" rev-parse HEAD)"; echo "$H2" > "$WORK/pr-head"
: > "$GH_LOG"; before="$(calls)"; run_reviewer "$WORK/light-push2.out" --post
[ "$(calls)" = "$before" ] || fail "a second push after the cap-confirm round got a model call"
[ "$(posts_on "$H2" success)" = "0" ] || fail "a second push after the cap-confirm round got success"
grep -q 'REFUSING' "$WORK/light-push2.out" || fail "a second push after the cap-confirm round was not refused"
ok "the second push at the cap: refused, 0 model calls"

# The ladder's one-round raise lifts MAX_ROUNDS above the count, so a check against MAX_ROUNDS
# would still call this PR light. The raise buys a model read, never a free approval.
python3 "$SRC_DIR/review-rounds.py" raise --dir "$(dirname "$LC_REC")" --slug example-owner/example-repo --pr 1 \
  --at 2026-12-23T00:00:00Z --ladder-log "$WORK/home/.local/state/kipi/cap-ladder/raises.jsonl" >/dev/null
: > "$GH_LOG"; before="$(calls)"; run_reviewer "$WORK/light-raise.out" --post
[ "$(calls)" = "$((before + 1))" ] || fail "a raised round did not get exactly one model call ($before -> $(calls)):
$(grep -iE 'cap|light|refus|raise' "$WORK/light-raise.out")"
ok "a ladder raise on a size S PR at the cap: one model call, no light approval"

# Control: the same 12-line PR with no round yet still takes the light lane.
git -C "$R" checkout -q -b lightcap-control base
mkdir -p "$R/tools"
python3 -c "import sys; open(sys.argv[1],'w').write(''.join('x%d = %d\n' % (i,i) for i in range(12)))" "$R/tools/widget.py"
G -C "$R" add -A; G -C "$R" commit -q -m "12 app lines (tier S)"
C_SHA="$(git -C "$R" rev-parse HEAD)"; echo "$C_SHA" > "$WORK/pr-head"
python3 -c "import shutil,sys; [shutil.rmtree(p, ignore_errors=True) for p in sys.argv[1:]]" "$WORK/home" "$WORK/state"
: > "$GH_LOG"; : > "$CLAUDE_LOG"
run_reviewer "$WORK/light-control.out" --post
[ "$(calls)" = "0" ] || fail "a small PR with no round yet did not take the light lane: $(tail -20 "$WORK/light-control.out")"
grep -q 'light-lane verdict: APPROVE' "$WORK/light-control.out" || fail "the control small PR did not print the light-lane verdict: $(tail -20 "$WORK/light-control.out")"
[ "$(posts_on "$C_SHA" success)" -ge 1 ] || fail "the control small PR did not post success: $(cat "$GH_LOG")"
ok "control: a small PR with no round yet still takes the light lane, 0 model calls"

echo "PASS ($PASS checks) test-review-cap-confirm-delta.sh"
