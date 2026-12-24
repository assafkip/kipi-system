#!/usr/bin/env bash
# A capped PR that is closed and reopened must not get a fresh review count
# (ASK-5485, RULE-2026-11-19-A).
#
# THE DEFECT. On 2026-11-18 five capped PRs were closed and reopened from the same
# branch (#610, #619, #839, #847, #856) so pr-review-agent.sh counted 0 rounds again.
# The ruling: at the cap the route is cap-ladder.py (RCA), never a reopen.
#
# WHAT RED LOOKS LIKE. PR 1 is driven to the cap (3 model calls, then the marker).
# PR 2 on the same head branch, PR 1 CLOSED, must make 0 model calls and carry the
# reopen message. Remove the reopen block and PR 2 calls the stub: red. Controls: a
# PR for a different branch and issue still reaches the model; the successor the
# ladder itself opened (named in its state file) still reaches the model.
#
# Isolation: HOME, KIPI_STATE_DIR, CAP_LADDER_STATE, the repo, gh and claude are
# fixtures in a mktemp dir. No live PR is read and no model is spent.
set -uo pipefail
# This suite stubs `claude` as the runner, so it asks for the Claude seat out loud;
# without it the build and review route (RULE-2026-12-19-ROUTE, ASK-7393) would send
# the run to fleet-run.sh and Bedrock. model_route.py reads this.
export KIPI_ROUTE_SEAT=claude
# NOT A BILLING TEST (ASK-4311). This suite stubs `claude` on PATH and tests its
# own subject, so its runs take the plan path: KIPI_FLEET_API_KEYS=0 makes the
# worker, the reviewer and the dispatcher call `env -u ANTHROPIC_API_KEY claude`
# exactly as before the fleet door. The door has its own suites
# (test_fleet_api_credit.py, test-dispatch-api-key-gate.sh, test-worker-usage-brake.sh).
export KIPI_FLEET_API_KEYS=0

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
SRC_DIR="$ROOT/q-system/.q-system/scripts"

PASS=0
fail() { echo "FAIL: $1" >&2; exit 1; }
ok()   { PASS=$((PASS + 1)); echo "  ok: $1"; }

[ -f "$SRC_DIR/pr-review-agent.sh" ] || fail "pr-review-agent.sh missing at $SRC_DIR"
REAL_GIT="$(command -v git)" || fail "git not on PATH"

WORK="$(mktemp -d)"
# THE LANE RULE READS NOTHING LIVE HERE (ASK-4095): an empty ticket table and
# lanes dir, so no run reaches Linear or the real ~/.config/kipi/lanes.
printf '{}' > "$WORK/lane-tickets.json"; mkdir -p "$WORK/lanes"
export KIPI_LANE_TICKETS="$WORK/lane-tickets.json" KIPI_LANES_DIR="$WORK/lanes"
trap 'rm -rf "$WORK"' EXIT
unset KIPI_TARGET_REPO KIPI_REVIEW_ENGINE KIPI_REVIEW_PRIMARY_ENGINE KIPI_REVIEW_MAX_ROUNDS 2>/dev/null || true

G() { git -c user.email=t@t.t -c user.name=t "$@"; }
STUB="$WORK/bin"; mkdir -p "$STUB"

mkdir -p "$WORK/skel/q-system/.q-system/scripts"
git init -q "$WORK/skel"
echo "code" > "$WORK/skel/FILE.txt"
cp "$SRC_DIR/pr-review-agent.sh" "$SRC_DIR/fleet-run.sh" "$SRC_DIR/pr-verdict-lib.sh" "$SRC_DIR/repo-slug-lib.sh" \
   "$SRC_DIR/env-failure-lib.sh" "$SRC_DIR/reviewer-token-lib.sh" "$SRC_DIR/review-lean-lib.sh" \
   "$SRC_DIR/review-rounds.py" \
   "$WORK/skel/q-system/.q-system/scripts/"
G -C "$WORK/skel" add -A; G -C "$WORK/skel" commit -q -m "control code"
git -C "$WORK/skel" branch -M main
git -C "$WORK/skel" remote add origin "https://github.com/example-owner/example-repo.git"
AGENT="$WORK/skel/q-system/.q-system/scripts/pr-review-agent.sh"
# EVERY FETCH THE REVIEWER MAKES STAYS LOCAL (PR #1232 review, minor 2): the fixture origin is a
# github.com URL, so the base and pull-ref fetches would leave the machine. A local bare repo
# answers instead; the p14 case seeds refs/pull/1/head into it.
git init -q --bare "$WORK/origin.git"
export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0="url.$WORK/origin.git.insteadOf" \
  GIT_CONFIG_VALUE_0="https://github.com/example-owner/example-repo.git"
SHA="$(git -C "$WORK/skel" rev-parse HEAD)"
# The stand-in origin carries the base branch, as GitHub does: the reopen guard fetches it, and a
# failed base fetch now means "unknown" (ASK-7148), so an origin without main would mute the guard.
git -C "$WORK/origin.git" fetch -q "$WORK/skel" "main:main" || fail "could not seed main into the bare origin"

GH_LOG="$WORK/gh-calls.txt"; : > "$GH_LOG"
cat > "$STUB/gh" <<EOF
#!/usr/bin/env bash
printf '%s\n' "\$*" >> "$GH_LOG"
case "\$*" in
  *"pr view"*"--json body"*) [ -e "$WORK/body-fails-\$3" ] && exit 1; cat "$WORK/body-\$3" 2>/dev/null ;;
  *"pr view"*"-q .headRefOid") cat "$WORK/osha-\$3" 2>/dev/null ;;
  *"pr view"*"--json headRefName,title"*) [ -e "$WORK/workmeta-fails-\$3" ] && exit 1; cat "$WORK/meta-\$3" 2>/dev/null ;;
  *"pr view"*"baseRefName"*) echo main ;;
  *"pr view"*"headRefName"*) cat "$WORK/meta-\$3" 2>/dev/null ;;
  *"pr view"*"headRefOid"*) printf '%s\t%s\n' "\$( cat "$WORK/head-\$3" 2>/dev/null || echo "$SHA" )" "a PR title" ;;
  *"pr diff"*)              echo "diff --git a/FILE.txt b/FILE.txt" ;;
  *"pr comment"*)           [ -s "$WORK/comment-fails" ] && exit 1; echo "https://github.com/example-owner/example-repo/pull/1#issuecomment-1" ;;
  *"commits/"*"/statuses"*) [ -s "$WORK/read-fails" ] && exit 1; cat "$WORK/cur-state" 2>/dev/null ;;
  *"api graphql"*)          [ -e "$WORK/capped-refused" ] && { cat "$WORK/capped-refused"; echo "gh: API rate limit already exceeded for user ID 1." >&2; exit 1; }
                            python3 "$STUB/capped-reply" "$WORK" "\$*" ;;
  *"api"*)                  echo '{}' ;;
esac
exit 0
EOF
chmod +x "$STUB/gh"
# GitHub's answer to the one query for every capped PR (ASK-7444), built from the same meta-<n>
# files the single reads use. A number with no meta file is null, as GitHub answers it.
cat > "$STUB/capped-reply" <<'EOF'
import json, os, re, sys
work, query = sys.argv[1:3]
repo = {}
for n in re.findall(r"pullRequest\(number:(\d+)\)", query):
    path = os.path.join(work, "meta-" + n)
    repo["p" + n] = None
    if os.path.exists(path):
        head, state, title = open(path).read().rstrip("\n").split("\t", 2)
        repo["p" + n] = {"number": int(n), "headRefName": head, "state": state, "title": title}
print(json.dumps({"data": {"repository": repo}}))
EOF

# The engine under count. A REQUEST CHANGES review, so every round is the kind
# that would send the loop back for another one.
CLAUDE_LOG="$WORK/claude-calls.txt"; : > "$CLAUDE_LOG"
cat > "$STUB/claude" <<EOF
#!/usr/bin/env bash
echo call >> "$CLAUDE_LOG"
# An environmental failure: output with no findings block, as a provider blip leaves.
[ -s "$WORK/blip" ] && { echo "API Error: 529 overloaded"; exit 0; }
cat <<'REVIEW'
VERDICT: REQUEST CHANGES
FINDINGS:
severity|file|line|what
major|FILE.txt|1|still wrong
END FINDINGS
REVIEW
exit 0
EOF
chmod +x "$STUB/claude"
printf '#!/usr/bin/env bash\nexit 0\n' > "$STUB/codex"; chmod +x "$STUB/codex"
export PATH="$STUB:$PATH"
[ "$(command -v git)" = "$REAL_GIT" ] || fail "git was shadowed by a stub"

NOTIFY_LOG="$WORK/notify.txt"; : > "$NOTIFY_LOG"
cat > "$STUB/notify" <<EOF
#!/usr/bin/env bash
printf '%s\n' "\$*" >> "$NOTIFY_LOG"
[ -s "$WORK/notify-fails" ] && exit 1
exit 0
EOF
chmod +x "$STUB/notify"
calls() { wc -l <"$CLAUDE_LOG" | tr -d ' '; }
PRNUM=1
run_reviewer() {  # run_reviewer <out-file> [extra args...]
  local out="$1"; shift
  # --full: every run here re-reviews one fixture head, which the default
  # now answers from the record with no model call (ASK-6052).
  ( cd "$WORK/skel" \
    && HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" KIPI_NOTIFY="$STUB/notify" \
       bash "$AGENT" "$PRNUM" --engine claude --full "$@" ) >"$out" 2>&1
  echo $? > "$out.rc"
}

for n in 1 2 3; do
  before="$(calls)"; PRNUM=1 run_reviewer "$WORK/r$n.out" --post; sleep 1
  [ "$(calls)" = "$((before + 1))" ] || fail "round $n did not reach the model once (control broken)"
done
PRNUM=1 run_reviewer "$WORK/r4.out" --post
[ -n "$(find "$WORK/home" -name '.round-cap-*')" ] || fail "PR 1 left no cap marker (control broken)"
ok "positive control: PR 1 reached the cap and left its marker"

export CAP_LADDER_STATE="$WORK/ladder-state.json"; printf '{}' > "$CAP_LADDER_STATE"
printf 'sana/ask-9\tCLOSED\tFix thing (ASK-9)\n' > "$WORK/meta-1"

# Reopen: PR 2, same branch, PR 1 closed while capped.
printf 'sana/ask-9\tOPEN\tFix thing (ASK-9)\n' > "$WORK/meta-2"
before="$(calls)"; : > "$GH_LOG"
PRNUM=2 run_reviewer "$WORK/p2.out" --post
[ "$(calls)" = "$before" ] || fail "a reopened capped branch reached the model:
$(tail -20 "$WORK/p2.out")"
grep -q 'reopens capped PR #1' "$WORK/p2.out" || fail "refusal does not name the reopen"
grep -q 'cap-ladder.py' "$WORK/p2.out" || fail "refusal does not name cap-ladder.py"
[ "$(cat "$WORK/p2.out.rc")" = "14" ] || fail "refusal must exit 14, got $(cat "$WORK/p2.out.rc")"
REFUSED="$WORK/home/.config/kipi/pr-reviews/example-owner_example-repo__pr-2.refused.json"
[ -s "$REFUSED" ] || fail "the reopen refusal wrote no record"
python3 - "$REFUSED" "$SHA" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
assert d["reason"] == "reopen of #1", d
assert d["next_actor"] == "cap-ladder.py", d
assert d["head_sha"] == sys.argv[2], d
PY
[ "$?" = 0 ] || fail "the reopen refusal record is wrong: $(cat "$REFUSED" 2>/dev/null)"
ok "same branch, earlier PR closed while capped: 0 model calls, exit 14, record names cap-ladder.py"

# ONE QUERY, HOWEVER MANY PRS ARE CAPPED (ASK-7444). Every review asked GitHub about each capped
# PR by itself: 117 calls a review on 2026-12-23, which used up the fleet's hourly allowance.
_marker="$(find "$WORK/home" -name '.round-cap-*-pr-1')"
for n in 21 22 23; do
  cp "$_marker" "${_marker%-pr-1}-pr-$n"
  printf 'sana/other-%s\tMERGED\tOther work (ASK-%s)\n' "$n" "$n" > "$WORK/meta-$n"
done
printf 'sana/other-23\tCLOSED\tOther work (ASK-23)\n' > "$WORK/meta-23"
before="$(calls)"; : > "$GH_LOG"
PRNUM=2 run_reviewer "$WORK/p2b.out" --post
[ "$(calls)" = "$before" ] || fail "with 4 capped PRs the reopen of #1 was not refused:
$(tail -20 "$WORK/p2b.out")"
[ "$(grep -c 'api graphql' "$GH_LOG")" = "1" ] || fail "4 capped PRs took $(grep -c 'api graphql' "$GH_LOG") list queries, not 1"
grep -E 'pr view 2[123] ' "$GH_LOG" && fail "a capped PR of other work was read by itself"
ok "4 capped PRs: one query, and only the matching one is read further"

# GITHUB REFUSED THE LIST: unknown, said out loud, never "no capped PR". The body is what GitHub
# sent on 2026-12-23 at 6:57 PM PT, with the user id replaced.
printf '%s' '{"errors":[{"type":"RATE_LIMIT","code":"graphql_rate_limit","message":"API rate limit already exceeded for user ID 1."}]}' > "$WORK/capped-refused"
# 5: PR 2 left its own marker when it was refused above.
PRNUM=24 run_reviewer "$WORK/p24.out" --post
grep -q 'could not read the 5 capped PR(s).*rate limit already exceeded' "$WORK/p24.out" \
  || fail "a refused list of capped PRs was not reported:
$(tail -20 "$WORK/p24.out")"
rm -f -- "$WORK/capped-refused"
ok "refused list: says could not read, with GitHub's words"

# Same issue on a different branch name is still a reopen WHEN it carries the capped commits and
# they are not on main. CAPPED_X is the capped head (off main), HEAD_Y a child of it: the new PR's head.
_tree="$(git -C "$WORK/skel" rev-parse "$SHA^{tree}")"
CAPPED_X="$(git -C "$WORK/skel" -c user.email=t@t.t -c user.name=t commit-tree "$_tree" -p "$SHA" -m capped)"
HEAD_Y="$(git -C "$WORK/skel" -c user.email=t@t.t -c user.name=t commit-tree "$_tree" -p "$CAPPED_X" -m successor)"
printf '%s\n' "$CAPPED_X" > "$WORK/osha-1"
printf '%s\n' "$HEAD_Y" > "$WORK/head-3"
printf 'other-branch\tOPEN\tFix thing again (ASK-9)\n' > "$WORK/meta-3"
before="$(calls)"
PRNUM=3 run_reviewer "$WORK/p3.out" --post
[ "$(calls)" = "$before" ] || fail "same issue on a new branch reached the model"
ok "same issue, new branch: refused"

# NEW WORK ON THE SAME TICKET (ASK-6627; PR #1223 after #1201 capped): same issue, other branch,
# and the capped PR's head commit is NOT in this PR's history -> reviewed, no override.
_orphan="$(git -C "$WORK/skel" -c user.email=t@t.t -c user.name=t commit-tree "$(git -C "$WORK/skel" hash-object -t tree -w /dev/null)" -m other)"
printf '%s\n' "$_orphan" > "$WORK/osha-1"
printf 'sana/ask-9-recovered\tOPEN\tNew work on the ticket (ASK-9)\n' > "$WORK/meta-12"
before="$(calls)"
PRNUM=12 run_reviewer "$WORK/p12.out" --post
[ "$(calls)" = "$((before + 1))" ] || fail "new work on the same ticket was refused as a reopen:
$(tail -20 "$WORK/p12.out")"
ok "same issue, new branch, capped head not in history: reviewed"

# PRODUCTION SHAPE for the two ASK-7106 cases (PR #1232 review, major 1): review-rounds.py sits beside
# the reviewer and the capped PR left 3 ledger rows keyed by issue and branch. The round count runs
# BEFORE the reopen guard, and at 3 it refuses without ever reaching the guard, so a guard fix alone
# proves nothing. Rows are written by the ledger's own `record`, never by hand.
RR_DIR="$WORK/home/.config/kipi/pr-reviews"
seed_capped_rows() {  # seed_capped_rows <capped head sha>
  local n
  mkdir -p "$RR_DIR"
  cp "$SRC_DIR/review-rounds.py" "$WORK/skel/q-system/.q-system/scripts/"
  for n in 1 2 3; do
    python3 "$SRC_DIR/review-rounds.py" record --dir "$RR_DIR" --slug example-owner/example-repo --pr 1 \
      --issue ASK-9 --branch sana/ask-9 --review "seed-$1-$n.md" --head "$1" || fail "could not seed a capped round"
  done
}
drop_review_rounds() { mv "$WORK/skel/q-system/.q-system/scripts/review-rounds.py" "$WORK/review-rounds.parked"; }

# CAPPED WORK ALREADY ON MAIN (ASK-7106; #1231 after #1201 capped and #1204 merged its work). The
# capped head is an ancestor of main, so it is in EVERY fresh PR's history. That is not a reopen.
# Control: the same PR with the capped head moved off main (p3 above) is refused.
printf '%s\n' "$SHA" > "$WORK/osha-1"
seed_capped_rows "$SHA"
printf '%s\n' "$HEAD_Y" > "$WORK/head-13"
printf 'sana/ask-9-recovered\tOPEN\tNew work on the ticket (ASK-9)\n' > "$WORK/meta-13"
before="$(calls)"
PRNUM=13 run_reviewer "$WORK/p13.out" --post
[ "$(calls)" = "$((before + 1))" ] || fail "new work after the capped work merged was refused as a reopen:
$(tail -20 "$WORK/p13.out")"
ok "same issue, new branch, capped work already on main: reviewed"

# THE CAPPED HEAD IS NOT FETCHED HERE (ASK-7106). Unknown used to mean refuse. The reviewer now
# fetches refs/pull/<n>/head from origin first; a local bare repo stands in for GitHub.
_unf="$(G -C "$WORK/skel" commit-tree "$(git -C "$WORK/skel" hash-object -t tree -w /dev/null)" -m unfetched)"
git -C "$WORK/origin.git" fetch -q "$WORK/skel" "$_unf:refs/pull/1/head" || fail "could not seed the bare origin"
git -C "$WORK/skel" prune --expire=now 2>/dev/null
git -C "$WORK/skel" cat-file -e "$_unf^{commit}" 2>/dev/null && fail "control broken: the capped head is already in the repo"
printf '%s\n' "$_unf" > "$WORK/osha-1"
seed_capped_rows "$_unf"
printf 'sana/ask-9-recovered\tOPEN\tNew work on the ticket (ASK-9)\n' > "$WORK/meta-14"
before="$(calls)"
PRNUM=14 run_reviewer "$WORK/p14.out" --post
[ "$(calls)" = "$((before + 1))" ] || fail "an unfetched capped head was refused instead of fetched:
$(tail -20 "$WORK/p14.out")"
ok "capped head not in the repo: fetched, new work reviewed"
drop_review_rounds

# The reopen guard's OWN fetch, with no work-keyed count in front of it (a PR whose capped rounds
# predate the ledger). Both fetches stay: the count's fetch does not cover this path.
_unf2="$(G -C "$WORK/skel" commit-tree "$(git -C "$WORK/skel" hash-object -t tree -w /dev/null)" -m unfetched-two)"
git -C "$WORK/origin.git" fetch -q "$WORK/skel" "+$_unf2:refs/pull/1/head" || fail "could not seed the bare origin again"
git -C "$WORK/skel" prune --expire=now 2>/dev/null
printf '%s\n' "$_unf2" > "$WORK/osha-1"
printf 'sana/ask-9-recovered\tOPEN\tNew work on the ticket (ASK-9)\n' > "$WORK/meta-15"
before="$(calls)"
PRNUM=15 run_reviewer "$WORK/p15.out" --post
[ "$(calls)" = "$((before + 1))" ] || fail "the guard did not fetch the capped head itself:
$(tail -20 "$WORK/p15.out")"
ok "no ledger: the reopen guard fetches the capped head itself"

# ONE FAILED gh READ MUST NOT SWITCH THE BASE TEST OFF (PR #1232 round 2, minor). The count block's
# own read of the PR fails here, so it never resolves the base tip; the guard asks again. Capped work
# is on main (osha-1 = SHA), so a guard with no base tip would call the carried history a reopen.
printf '%s\n' "$SHA" > "$WORK/osha-1"
printf 'sana/ask-9-recovered\tOPEN\tNew work on the ticket (ASK-9)\n' > "$WORK/meta-16"
printf '%s\n' "$HEAD_Y" > "$WORK/head-16"
: > "$WORK/workmeta-fails-16"
before="$(calls)"
PRNUM=16 run_reviewer "$WORK/p16.out" --post
[ "$(calls)" = "$((before + 1))" ] || fail "a failed count-side gh read re-refused merged capped work:
$(tail -20 "$WORK/p16.out")"
ok "failed count-side gh read: the guard still finds the base tip, new work reviewed"
printf '%s\n' "$CAPPED_X" > "$WORK/osha-1"

# A FAILED gh READ PLUS A STALE BASE TIP (ASK-7148). The count block's read fails, so nothing fetched
# the base; the local origin/main still points at SHA, but on the origin the capped work Z merged
# (main = M, a child of Z). The new PR is cut from the real main, so it carries Z. Without a fetch in
# the guard's fallback the stale tip hides the merge and the PR is refused as a reopen.
CAPPED_Z="$(G -C "$WORK/skel" commit-tree "$_tree" -p "$SHA" -m capped-z)"
MERGED_M="$(G -C "$WORK/skel" commit-tree "$_tree" -p "$CAPPED_Z" -m merged-z)"
HEAD_W="$(G -C "$WORK/skel" commit-tree "$_tree" -p "$MERGED_M" -m new-work)"
git -C "$WORK/origin.git" fetch -q "$WORK/skel" "+$MERGED_M:refs/heads/main" || fail "could not move the bare origin's main"
git -C "$WORK/skel" update-ref refs/remotes/origin/main "$SHA"
printf '%s\n' "$CAPPED_Z" > "$WORK/osha-1"
printf 'sana/ask-9-later\tOPEN\tLater work on the ticket (ASK-9)\n' > "$WORK/meta-17"
printf '%s\n' "$HEAD_W" > "$WORK/head-17"
: > "$WORK/workmeta-fails-17"
before="$(calls)"
PRNUM=17 run_reviewer "$WORK/p17.out" --post
[ "$(calls)" = "$((before + 1))" ] || fail "a stale base tip after a failed gh read re-refused merged capped work:
$(tail -20 "$WORK/p17.out")"
# Decided, not skipped: a guard that never fetched would also review it, through the unknown path.
grep -q 'could not fetch the base branch' "$WORK/p17.out" && fail "the guard skipped as unknown instead of fetching the base"
ok "failed gh read and stale base: the guard fetches the base, new work reviewed"

# THE BASE CANNOT BE FETCHED AT ALL (ASK-7148). Same shape, origin unreachable: whether Z merged is
# unknown, so the guard warns and does not refuse (the failed-body-read standard).
git -C "$WORK/skel" update-ref refs/remotes/origin/main "$SHA"
printf 'sana/ask-9-later\tOPEN\tLater work on the ticket (ASK-9)\n' > "$WORK/meta-18"
printf '%s\n' "$HEAD_W" > "$WORK/head-18"
: > "$WORK/workmeta-fails-18"
before="$(calls)"
GIT_CONFIG_KEY_0="url.$WORK/no-such-origin.git.insteadOf" PRNUM=18 run_reviewer "$WORK/p18.out" --post
[ "$(calls)" = "$((before + 1))" ] || fail "an unfetchable base refused new work instead of warning:
$(tail -20 "$WORK/p18.out")"
grep -q 'could not fetch the base branch' "$WORK/p18.out" || fail "an unfetchable base was skipped without the warning"
ok "base cannot be fetched: unknown, warned, new work reviewed"

# THE COUNT RUNS FIRST (PR #1239 review, major). Production shape: the gh reads work and the ledger
# holds the capped PR's rows by issue, so the work-keyed count runs before the guard. With the base
# unfetchable and the tip stale, the merged capped rounds used to count as this PR's work and cap it
# at 3 before the guard was reached. Unknown base, unknown count: warn, do not count.
# A clean ledger holding only Z's capped rounds: earlier cases left rows for heads that were pruned,
# and an unknown head counts as the same work (the cap's safe side), which would cap p20 on its own.
cp "$RR_DIR/.work-rounds.jsonl" "$WORK/work-rounds.saved"
: > "$RR_DIR/.work-rounds.jsonl"
seed_capped_rows "$CAPPED_Z"
git -C "$WORK/skel" update-ref refs/remotes/origin/main "$SHA"
printf 'sana/ask-9-count\tOPEN\tLater work on the ticket (ASK-9)\n' > "$WORK/meta-19"
printf '%s\n' "$HEAD_W" > "$WORK/head-19"
before="$(calls)"
GIT_CONFIG_KEY_0="url.$WORK/no-such-origin.git.insteadOf" PRNUM=19 run_reviewer "$WORK/p19.out" --post
[ "$(calls)" = "$((before + 1))" ] || fail "an unfetchable base let the work-keyed count cap merged work:
$(tail -20 "$WORK/p19.out")"
grep -q 'other-branch rounds not counted' "$WORK/p19.out" || fail "the count was skipped without the warning"
ok "count live, base cannot be fetched: count unknown, warned, new work reviewed"

# Control, the base reachable: the fresh tip shows Z merged, so its rounds are not counted. Its own
# head (a fresh child of M on its own branch): p17-p19 spent real rounds on HEAD_W, which do count.
HEAD_V="$(G -C "$WORK/skel" commit-tree "$_tree" -p "$MERGED_M" -m newer-work)"
git -C "$WORK/skel" update-ref refs/remotes/origin/main "$SHA"
printf 'sana/ask-9-control\tOPEN\tOther later work on the ticket (ASK-9)\n' > "$WORK/meta-20"
printf '%s\n' "$HEAD_V" > "$WORK/head-20"
before="$(calls)"
PRNUM=20 run_reviewer "$WORK/p20.out" --post
[ "$(calls)" = "$((before + 1))" ] || fail "count live, base reachable: merged work was capped:
$(tail -20 "$WORK/p20.out")"
grep -q 'could not fetch the base branch' "$WORK/p20.out" && fail "a reachable base was reported as unfetchable"
ok "count live, base reachable: merged capped work not counted, reviewed"
cp "$WORK/work-rounds.saved" "$RR_DIR/.work-rounds.jsonl"
# seed_capped_rows put review-rounds.py back beside the reviewer; the cases below ran with it parked.
[ -e "$WORK/review-rounds.parked" ] && drop_review_rounds
git -C "$WORK/origin.git" update-ref refs/heads/main "$SHA"
git -C "$WORK/skel" update-ref refs/remotes/origin/main "$SHA"
printf '%s\n' "$CAPPED_X" > "$WORK/osha-1"

# Fresh branch, different issue: reviewed.
printf 'sana/ask-77\tOPEN\tOther work (ASK-77)\n' > "$WORK/meta-4"
before="$(calls)"
PRNUM=4 run_reviewer "$WORK/p4.out" --post
[ "$(calls)" = "$((before + 1))" ] || fail "a different branch and issue was refused:
$(tail -20 "$WORK/p4.out")"
ok "different branch and issue: reviewed"

# The ladder's own successor is allowed.
printf '{"ASK-9":{"history":[{"rung":1,"new_pr":"https://github.com/example-owner/example-repo/pull/5"}]}}' > "$CAP_LADDER_STATE"
printf 'sana/ask-9\tOPEN\tFix thing (ASK-9)\n' > "$WORK/meta-5"
before="$(calls)"
PRNUM=5 run_reviewer "$WORK/p5.out" --post
[ "$(calls)" = "$((before + 1))" ] || fail "the successor cap-ladder.py opened was refused:
$(tail -20 "$WORK/p5.out")"
ok "successor named in the ladder state: reviewed"

# A successor that carries "Resumes #1." in its body is the ladder's, even when the
# ladder state names nothing (release() path, or a run killed before write_state).
printf '{}' > "$CAP_LADDER_STATE"
printf 'sana/ask-9\tOPEN\tFix thing (ASK-9)\n' > "$WORK/meta-6"
printf 'Ladder-successor: opened by cap-ladder.py\n\nbody\n' > "$WORK/body-6"
before="$(calls)"
PRNUM=6 run_reviewer "$WORK/p6.out" --post
[ "$(calls)" = "$((before + 1))" ] || fail "a successor with a Resumes #1 body was refused:
$(tail -20 "$WORK/p6.out")"
ok "Ladder-successor line one: reviewed with an empty ladder state"

# A hand-made body with no tag is refused, and the refusal names the override.
printf 'sana/ask-9\tOPEN\tFix thing (ASK-9)\n' > "$WORK/meta-7"
printf 'Just reopening this.\n' > "$WORK/body-7"
before="$(calls)"; : > "$GH_LOG"
PRNUM=7 run_reviewer "$WORK/p7.out" --post
[ "$(calls)" = "$before" ] || fail "an untagged hand-made reopen reached the model"
cp "$GH_LOG" "$WORK/gh-p7.txt"
grep -q 'cap-ladder.py' "$WORK/p7.out" || fail "refusal does not name cap-ladder.py"
grep -qi 'delete' "$WORK/p7.out" && fail "refusal still tells the caller to delete a marker (the ledger guard blocks that)"
ok "untagged reopen refused; names cap-ladder.py, no marker-delete advice"

# Line one only: the tag on line 3 is a hand-made reopen.
printf 'sana/ask-9\tOPEN\tFix thing (ASK-9)\n' > "$WORK/meta-8"
printf 'Reopening by hand.\n\nLadder-successor: opened by cap-ladder.py\n' > "$WORK/body-8"
before="$(calls)"
PRNUM=8 run_reviewer "$WORK/p8.out" --post
[ "$(calls)" = "$before" ] || fail "a tag on line 3 bypassed the reopen refusal"
ok "tag below line one: refused"

# Legacy Resumes #N on line one (successors already open) is still accepted.
printf 'sana/ask-9\tOPEN\tFix thing (ASK-9)\n' > "$WORK/meta-9"
printf 'Resumes #1. rest of body\n' > "$WORK/body-9"
before="$(calls)"
PRNUM=9 run_reviewer "$WORK/p9.out" --post
[ "$(calls)" = "$((before + 1))" ] || fail "a legacy Resumes #1 successor was refused"
ok "legacy Resumes #N on line one: reviewed"

# The legacy glob must match the capped PR's number: "Resumes #11." does not excuse PR 1.
printf 'sana/ask-9\tOPEN\tFix thing (ASK-9)\n' > "$WORK/meta-11"
printf 'Resumes #11. rest of body\n' > "$WORK/body-11"
before="$(calls)"
PRNUM=11 run_reviewer "$WORK/p11.out" --post
[ "$(calls)" = "$before" ] || fail "Resumes #11 excused a reopen of capped PR #1"
ok "legacy Resumes #N must name the capped PR: #11 does not excuse #1"

# The 140-char commit status keeps the cap-ladder.py route (p7 was a --post refusal).
desc="$(grep 'description=' "$WORK/gh-p7.txt" | head -1 | sed 's/.*description=//')"
[ -n "$desc" ] || fail "no pending status was posted on the refusal"
[ "${#desc}" -le 140 ] || fail "status description is ${#desc} chars, over 140"
case "$desc" in *"cap-ladder.py"*) ;; *) fail "truncation dropped the cap-ladder.py route: $desc" ;; esac
case "$desc" in *delete*) fail "status still advises deleting a marker: $desc" ;; esac
ok "status description is at most 140 chars, names cap-ladder.py, no delete advice"

# UNKNOWN IS NOT NO PROOF (PR #866 round 3). A failed body read must not refuse the
# ladder's own successor or write the cap marker; it warns and the PR is reviewed.
printf 'sana/ask-9\tOPEN\tFix thing (ASK-9)\n' > "$WORK/meta-10"
: > "$WORK/body-fails-10"
before="$(calls)"
PRNUM=10 run_reviewer "$WORK/p10.out" --post
[ "$(calls)" = "$((before + 1))" ] || fail "a failed body read refused the PR:
$(tail -20 "$WORK/p10.out")"
[ -z "$(find "$WORK/home" -name '.round-cap-*-pr-10')" ] || fail "a failed body read wrote a cap marker"
grep -q 'WARN: could not read the body of PR #10' "$WORK/p10.out" || fail "failed body read did not warn"
ok "failed body read is unknown: reviewed, no marker, warned"

# Producer pin: the tag the reviewer reads is the one cap-ladder.py writes, whatever
# the caller (climb or release) passes as body.
# KIPI_NOTIFY stubbed: cap-ladder.py reaches slack-notify.sh, and this only imports it.
KIPI_NOTIFY=/usr/bin/true python3 -I - "$SRC_DIR/cap-ladder.py" <<'PYEOF' || fail "cap-ladder.py open_from_branch does not put the tag on line one"
import importlib.util, sys
spec = importlib.util.spec_from_file_location("cap_ladder_under_test", sys.argv[1])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
calls = []
def fake_run(cmd, *a, **k):
    calls.append(cmd)
    j = " ".join(cmd)
    if "compare" in j:
        return (0, "1")
    if "/commits/" in j:        # the branch head (ASK-7787 no-same-head guard)
        return (0, "a" * 40)
    if "pr list" in j:          # no closed PR at that head
        return (0, "[]")
    return (0, "https://x/pull/9")
m.run = fake_run
ok, url = m.open_from_branch("o/r", "b", "t", "ASK-1 re-enters after its hold")
body = calls[-1][calls[-1].index("--body") + 1]
assert body.splitlines()[0] == m.LADDER_SUCCESSOR_TAG, body
assert m.LADDER_SUCCESSOR_TAG == "Ladder-successor: opened by cap-ladder.py"
PYEOF
ok "cap-ladder.py writes the tag on line one"

echo "PASS ($PASS checks) test-review-reopen-refused.sh"
