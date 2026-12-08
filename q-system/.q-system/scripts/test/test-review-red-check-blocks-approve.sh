#!/usr/bin/env bash
# An APPROVE never posts kipi/reviewer-approved=success on a head whose REQUIRED
# checks are red (ASK-2215, spillover sp-c6f3fb5d).
#
# THE SCAR. PR #446 (ASK-2036) stored an APPROVE while validate was already red,
# and PR #468 (ASK-2013) did it again at a388afd6 with the skeleton sweep failing
# on the PR's own fixture. The reviewer read the diff and never the head's checks,
# so the verdict came from the FINDINGS block alone and posted success.
#
# WHAT RED LOOKS LIKE. An approving review, --post, and a head whose required
# validate check-run concluded failure: before the fix the run posts
# state=success. After it, state=pending with "held: required check red (validate)".
# Pending, not failure: pr-owner.py read a failure as a reviewer refusal and
# close-requeued the PR (PR #1037 round 1, major).
#
# THE NEGATIVES keep the gate from wedging clean PRs:
#   - validate still PENDING (in_progress): success. validate often finishes
#     after the review, so blocking on pending would hold every PR.
#   - a red check that is NOT required, and our OWN context red from an earlier
#     round: success. Neither is a required check on this head.
#   - branch protection unreadable (403): any red check holds, pending passes.
#   - base not protected (404): success.
#   - all green: success.
#
# Isolation: HOME, KIPI_STATE_DIR, the repo, gh and claude are fixtures in a
# mktemp dir. No live PR is read and no model is spent.
set -uo pipefail
export KIPI_FLEET_API_KEYS=0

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
unset KIPI_TARGET_REPO KIPI_REVIEW_ENGINE KIPI_REVIEW_PRIMARY_ENGINE 2>/dev/null || true
# Each case is its own round on one fixture PR; the cap is not under test here.
export KIPI_REVIEW_MAX_ROUNDS=50

G() { git -c user.email=t@t.t -c user.name=t "$@"; }
STUB="$WORK/bin"; mkdir -p "$STUB"

mkdir -p "$WORK/skel/q-system/.q-system/scripts"
git init -q "$WORK/skel"
echo "code" > "$WORK/skel/FILE.txt"
cp "$SRC_DIR/pr-review-agent.sh" "$SRC_DIR/pr-verdict-lib.sh" "$SRC_DIR/repo-slug-lib.sh" \
   "$SRC_DIR/env-failure-lib.sh" "$SRC_DIR/reviewer-token-lib.sh" "$SRC_DIR/review-lean-lib.sh" \
   "$WORK/skel/q-system/.q-system/scripts/"
G -C "$WORK/skel" add -A; G -C "$WORK/skel" commit -q -m "control code"
git -C "$WORK/skel" branch -M main
git -C "$WORK/skel" remote add origin "https://github.com/example-owner/example-repo.git"
AGENT="$WORK/skel/q-system/.q-system/scripts/pr-review-agent.sh"
SHA="$(git -C "$WORK/skel" rev-parse HEAD)"

# The fixture world for the head's checks. Each case writes these three files.
#   required.json  -> branches/<base>/protection/required_status_checks
#   runs.json      -> commits/<sha>/check-runs
#   status.json    -> commits/<sha>/statuses (newest first)
GH_LOG="$WORK/gh-calls.txt"; : > "$GH_LOG"
cat > "$STUB/gh" <<EOF
#!/usr/bin/env bash
printf '%s\n' "\$*" >> "$GH_LOG"
# Apply the caller's --jq with real jq (PR #1037 round 2, minor): a fixture
# that hands back the page object let a misspelled filter pass.
JQ=""; prev=""; for a in "\$@"; do [ "\$prev" = "--jq" ] && JQ="\$a"; prev="\$a"; done
out() { if [ -n "\$JQ" ]; then jq -c "\$JQ" "\$1"; else cat "\$1"; fi; }
case "\$*" in
  *"pr view"*"headRefOid"*)   printf '%s\t%s\n' "$SHA" "a PR title" ;;
  *"pr view"*"baseRefName"*)  echo main ;;
  *"pr diff"*)                echo "diff --git a/FILE.txt b/FILE.txt" ;;
  *"pr comment"*)             echo "https://github.com/example-owner/example-repo/pull/1#issuecomment-1" ;;
  *"protection/required_status_checks"*)
    [ -s "$WORK/required.json" ] || { cat "$WORK/prot-error.json" 2>/dev/null; exit 1; }
    cat "$WORK/required.json" ;;
  *"commits/$SHA/check-runs"*) [ -s "$WORK/runs-fails" ] && { out "$WORK/runs.json"; exit 1; }; out "$WORK/runs.json" ;;
  *"commits/$SHA/statuses"*)   out "$WORK/status.json" ;;
  *"statuses/"*)               echo '{}' ;;
  *"api"*)                     echo '{}' ;;
esac
exit 0
EOF
chmod +x "$STUB/gh"

cat > "$STUB/claude" <<'EOF'
#!/usr/bin/env bash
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

run_reviewer() {  # run_reviewer <out-file>
  local out="$1"
  : > "$GH_LOG"
  ( cd "$WORK/skel" \
    && HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" KIPI_NOTIFY="$STUB/notify" \
       bash "$AGENT" 1 --engine claude --full --post ) >"$out" 2>&1
  echo $? > "$out.rc"
}
# A POST to repos/.../statuses/<sha> for our context, not a read under commits/.
own_posts() { grep "statuses/$SHA" "$GH_LOG" | grep -v 'commits/' | grep 'context=kipi/reviewer-approved' || true; }

runs() {  # runs <validate status> <validate conclusion|null> [extra run json]
  printf '{"total_count":%s,"check_runs":[{"id":1,"name":"validate","head_sha":"%s","status":"%s","conclusion":%s,"app":{"id":15368}},{"id":2,"name":"verify","head_sha":"%s","status":"completed","conclusion":"success","app":{"id":15368}}%s]}' \
    "$([ -n "${3:-}" ] && echo 3 || echo 2)" "$SHA" "$1" "$2" "$SHA" "${3:+,$3}" > "$WORK/runs.json"
}
REQ='{"contexts":["validate","verify","kipi/reviewer-approved"],"checks":[{"context":"validate","app_id":15368},{"context":"verify","app_id":15368},{"context":"kipi/reviewer-approved","app_id":null}]}'
STATUS_OWN_RED='[{"context":"kipi/reviewer-approved","state":"failure"}]'

# RED CASE: the #446 shape. Required validate concluded failure.
echo "$REQ" > "$WORK/required.json"; runs completed '"failure"'; echo "[]" > "$WORK/status.json"
run_reviewer "$WORK/red.out"
[ "$(cat "$WORK/red.out.rc")" = "0" ] || fail "the red-check run exited $(cat "$WORK/red.out.rc"): $(tail -20 "$WORK/red.out")"
grep -q 'verdict: APPROVE' "$WORK/red.out" || fail "control broken: the stub review did not approve: $(tail -20 "$WORK/red.out")"
own_posts | grep -q 'state=success' && fail "APPROVE posted kipi/reviewer-approved=success on a head whose required validate is red:
$(own_posts)"
own_posts | grep 'state=pending' | grep -q 'held: required check red (validate); reviewer said APPROVE WITH NITS' \
  || fail "the held approval was not posted as pending with the held marker:
$(own_posts)
$(tail -20 "$WORK/red.out")"
own_posts | grep -q 'state=failure' && fail "a held approval posted failure (pr-owner reads that as rejected)"
grep -q -- '--paginate' "$GH_LOG" || fail "the check reads are not paginated"
ok "required validate red: no success, no failure, posted pending 'held: required check red (validate)'"

# NEGATIVE: validate still running. Pending is not red.
runs in_progress null
run_reviewer "$WORK/pending.out"
own_posts | grep -q 'state=success' || fail "a PENDING validate blocked the approval (would wedge every PR):
$(own_posts)
$(tail -20 "$WORK/pending.out")"
ok "required validate pending: success"

# NEGATIVE: a red check that is not required, plus our own context red from an
# earlier round. Neither may block.
runs completed '"success"' "{\"id\":3,\"name\":\"advisory-lint\",\"head_sha\":\"$SHA\",\"status\":\"completed\",\"conclusion\":\"failure\",\"app\":{\"id\":15368}}"
echo "$STATUS_OWN_RED" > "$WORK/status.json"
run_reviewer "$WORK/notreq.out"
own_posts | grep -q 'state=success' || fail "a non-required red check or our own context blocked the approval:
$(own_posts)
$(tail -20 "$WORK/notreq.out")"
ok "non-required red check and own context red: success"

# NEGATIVE: a required commit STATUS (not a check-run) red does block.
echo "$REQ" | python3 -c 'import json,sys; d=json.load(sys.stdin); d["contexts"].append("ci/legacy"); print(json.dumps(d))' > "$WORK/required.json"
echo '[{"context":"ci/legacy","state":"error"}]' > "$WORK/status.json"
run_reviewer "$WORK/status-red.out"
own_posts | grep -q 'state=success' && fail "a required commit status in error did not block:
$(own_posts)"
own_posts | grep -q 'held: required check red (ci/legacy)' || fail "a required red commit status was not named:
$(own_posts)
$(tail -20 "$WORK/status-red.out")"
ok "required commit status red: blocked and named"

# PROTECTION UNREADABLE (403, the hosted reviewer's token): hold on ANY red
# check (PR #1037 round 1, major 2), but still not on pending.
rm -f "$WORK/required.json"; echo '{"message":"Resource not accessible by integration","status":"403"}' > "$WORK/prot-error.json"
runs completed '"failure"'; echo "[]" > "$WORK/status.json"
run_reviewer "$WORK/noprot.out"
own_posts | grep -q 'state=success' && fail "an unreadable protection posted success on a red head:
$(own_posts)"
grep -q 'holding on ANY red check' "$WORK/noprot.out" || fail "the unreadable-protection hold was not reported:
$(grep required-check "$WORK/noprot.out")"
runs in_progress null
run_reviewer "$WORK/noprot-pending.out"
own_posts | grep -q 'state=success' || fail "an unreadable protection held on a PENDING check:
$(own_posts)"
ok "protection unreadable (403): red holds, pending passes"

# NOT PROTECTED (404): nothing is required, nothing holds.
echo '{"message":"Branch not protected","status":"404"}' > "$WORK/prot-error.json"
runs completed '"failure"'
run_reviewer "$WORK/unprot.out"
own_posts | grep -q 'state=success' || fail "an unprotected base held the approval:
$(own_posts)"
grep -q 'not protected' "$WORK/unprot.out" || fail "the unprotected base was not named"
ok "base not protected: success, named"

# NEGATIVE: an old error on a required status, replaced by a newer success, is not red.
echo "$REQ" | python3 -c 'import json,sys; d=json.load(sys.stdin); d["contexts"].append("ci/legacy"); print(json.dumps(d))' > "$WORK/required.json"
runs completed '"success"'
echo '[{"context":"ci/legacy","state":"success"},{"context":"ci/legacy","state":"error"}]' > "$WORK/status.json"
run_reviewer "$WORK/status-fixed.out"
own_posts | grep -q 'state=success' || fail "an old error replaced by a newer success still held the approval:
$(own_posts)
$(tail -20 "$WORK/status-fixed.out")"
ok "required status re-run green (newest first): success"

# NEGATIVE: protection read fine but requires only the reviewer slot: says so.
echo '{"contexts":["kipi/reviewer-approved"],"checks":[]}' > "$WORK/required.json"; runs completed '"failure"'; echo "[]" > "$WORK/status.json"
run_reviewer "$WORK/onlyslot.out"
own_posts | grep -q 'state=success' || fail "a base requiring only the reviewer slot held the approval"
grep -q 'requires no check besides the reviewer slot' "$WORK/onlyslot.out" || fail "the only-reviewer-slot case was mislabelled:
$(grep required-check "$WORK/onlyslot.out")"
ok "base requires only the reviewer slot: success, named as such"

# RED via a later page: the run is on page 2 (one object per line, as --paginate --jq prints).
echo "$REQ" > "$WORK/required.json"; echo "[]" > "$WORK/status.json"
{ printf '{"total_count":101,"check_runs":['
  for i in $(seq 1 100); do printf '{"id":%s,"name":"other-%s","head_sha":"%s","status":"completed","conclusion":"success"},' "$((i+10))" "$i" "$SHA"; done
  printf '{"id":5,"name":"validate","head_sha":"%s","status":"completed","conclusion":"failure"}]}' "$SHA"; } > "$WORK/runs.json"
run_reviewer "$WORK/page2.out"
own_posts | grep -q 'state=success' && fail "a red required run on page 2 did not hold the approval:
$(own_posts)"
ok "red required run past the first 100: held"

# A CHECK READ THAT FAILS AFTER A GREEN PAGE holds (PR #1037 round 2, minor).
echo "$REQ" > "$WORK/required.json"; runs completed '"success"'; echo "[]" > "$WORK/status.json"
echo 1 > "$WORK/runs-fails"
run_reviewer "$WORK/readfail.out"
own_posts | grep -q 'state=success' && fail "a failed check-runs read posted success:
$(own_posts)"
own_posts | grep -q 'unreadable:check-runs' || fail "the failed read was not named in the hold:
$(own_posts)"
grep -q 'check-runs read failed' "$WORK/readfail.out" || fail "the failed read printed no log line"
: > "$WORK/runs-fails"
ok "check-runs read fails after a green page: held, named, logged"

# A NEWER GREEN SAME-NAME RUN FROM ANOTHER APP does not hide a red one (round 2, minor).
printf '{"total_count":3,"check_runs":[{"id":10,"name":"validate","head_sha":"%s","status":"completed","conclusion":"failure","app":{"id":15368}},{"id":11,"name":"validate","head_sha":"%s","status":"completed","conclusion":"success","app":{"id":99999}},{"id":2,"name":"verify","head_sha":"%s","status":"completed","conclusion":"success","app":{"id":15368}}]}' "$SHA" "$SHA" "$SHA" > "$WORK/runs.json"
run_reviewer "$WORK/twoapp.out"
own_posts | grep -q 'state=success' && fail "a newer green run from another app hid a red required run:
$(own_posts)"
ok "red required run beside a newer green same-name run from another app: held"

# POSITIVE: all green.
echo "$REQ" > "$WORK/required.json"; runs completed '"success"'; echo "[]" > "$WORK/status.json"
run_reviewer "$WORK/green.out"
own_posts | grep -q 'state=success' || fail "an all-green head did not get success:
$(own_posts)
$(tail -20 "$WORK/green.out")"
ok "all required green: success"

echo "PASS ($PASS checks) test-review-red-check-blocks-approve.sh"
