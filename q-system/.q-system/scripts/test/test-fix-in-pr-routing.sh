#!/usr/bin/env bash
# ASK-6627 / sp-5547e18c: a nonblocking major naming a file IN THE PR'S DIFF goes
# back as rework while a round remains. Pairs with fix_in_pr_rows() in
# pr-verdict-lib.sh and the FIX-IN-PR block in pr-review-agent.sh.
#
# Point at an older lib to watch it fail (red first):
#   KIPI_TEST_LIB_REF=origin/main~1 bash test-fix-in-pr-routing.sh
set -uo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/../../../.." && pwd)"
REF="${KIPI_TEST_LIB_REF:-}"
fail() { echo "FAIL: $1" >&2; exit 1; }
W="$(mktemp -d)"; trap 'rm -rf "$W"' EXIT
if [ -n "$REF" ]; then
  git -C "$ROOT" show "$REF:q-system/.q-system/scripts/pr-verdict-lib.sh" > "$W/lib.sh" || fail "no lib at $REF"
  cp "$SCRIPT_DIR/../repo-slug-lib.sh" "$W/repo-slug-lib.sh"
else
  cp "$SCRIPT_DIR/../pr-verdict-lib.sh" "$W/lib.sh"
  cp "$SCRIPT_DIR/../repo-slug-lib.sh" "$W/repo-slug-lib.sh"
fi
# shellcheck disable=SC1090
. "$W/lib.sh"
type fix_in_pr_rows >/dev/null 2>&1 || fail "fix_in_pr_rows is not defined in the lib under test"

cat > "$W/review.md" <<'EOF'
## VERDICT: APPROVE WITH NITS

FINDINGS:
major|the guard skips a symlink|q-system/a.sh:40|nonblocking
major|a different file is wrong|q-system/elsewhere.sh:7|nonblocking
major|a blocking one stays blocking|q-system/a.sh:50
minor|a minor stays out|q-system/a.sh:60
END FINDINGS
EOF
printf 'q-system/a.sh\nq-system/b.sh\n' > "$W/files"

# negative self-test: the ordinary case must route exactly the in-diff row
out="$(fix_in_pr_rows "$W/review.md" "$W/files" 1 3)"
[ "$out" = "major|the guard skips a symlink|q-system/a.sh:40|nonblocking" ] \
  || fail "round 1 of 3 should route only the in-diff nonblocking major, got: $out"
echo "  ok: in-diff nonblocking major routes; off-diff, blocking and minor rows do not"

# the cap: the last round routes nothing, so MAX_ROUNDS still ends the loop
[ -z "$(fix_in_pr_rows "$W/review.md" "$W/files" 3 3)" ] || fail "last round must route nothing (cap)"
[ -z "$(fix_in_pr_rows "$W/review.md" "$W/files" 4 3)" ] || fail "past the cap must route nothing"
echo "  ok: the last round and past it route nothing"

# location shapes: backticks, ./ prefix, a line range; a pipe in the claim
cat > "$W/r2.md" <<'EOF'
FINDINGS:
major|a|b claim has a pipe|`./q-system/b.sh:3-9`|nonblocking
major|no location|nonblocking
END FINDINGS
EOF
[ "$(fix_in_pr_rows "$W/r2.md" "$W/files" 2 3 | grep -c .)" = "1" ] || fail "backtick/./range/pipe location not matched"
echo "  ok: location shapes and a pipe in the claim"

# a substring of a diff path must not match
printf 'q-system/a.sh.bak\n' > "$W/files2"
[ -z "$(fix_in_pr_rows "$W/review.md" "$W/files2" 1 3)" ] || fail "a path prefix matched a different file"
# empty file list or non-numeric rounds: nothing
: > "$W/empty"
[ -z "$(fix_in_pr_rows "$W/review.md" "$W/empty" 1 3)" ] || fail "empty diff list must route nothing"
[ -z "$(fix_in_pr_rows "$W/review.md" "$W/files" x 3)" ] || fail "non-numeric round must route nothing"
echo "  ok: exact path match, empty list, bad round"

# the verdict flip and the review rewrite (PR #1041 review: deleting the flip passed the suite)
cp "$W/review.md" "$W/rw.md"
[ "$(fix_in_pr_apply "$W/rw.md" "$W/files" 1 3 "APPROVE WITH NITS" 2>/dev/null)" = "REQUEST CHANGES" ] || fail "verdict not flipped on a reroute"
grep -q '^major|the guard skips a symlink|q-system/a.sh:40$' "$W/rw.md" || fail "rerouted row still carries the nonblocking mark"
grep -q '^major|a different file is wrong|q-system/elsewhere.sh:7|nonblocking$' "$W/rw.md" || fail "an off-diff row lost its mark"
grep -q '^FIX-IN-PR' "$W/rw.md" || fail "the review does not say why it is blocking"
cp "$W/review.md" "$W/rw2.md"
[ "$(fix_in_pr_apply "$W/rw2.md" "$W/files" 3 3 "APPROVE WITH NITS" 2>/dev/null)" = "APPROVE WITH NITS" ] || fail "the last round flipped the verdict"
cmp -s "$W/rw2.md" "$W/review.md" || fail "the last round rewrote the review"
for v in "REQUEST CHANGES" "APPROVE"; do
  cp "$W/review.md" "$W/rw3.md"
  [ "$(fix_in_pr_apply "$W/rw3.md" "$W/files" 1 3 "$v" 2>/dev/null)" = "$v" ] || fail "verdict $v changed"
  cmp -s "$W/rw3.md" "$W/review.md" || fail "verdict $v rewrote the review"
done
# the mark may carry a CR or a space (the lib's own nb() tolerates both): it is still stripped
printf 'FINDINGS:\nmajor|crlf mark|q-system/a.sh:5| nonblocking \r\nEND FINDINGS\n' > "$W/crlf.md"
[ "$(fix_in_pr_apply "$W/crlf.md" "$W/files" 1 3 "APPROVE WITH NITS" 2>/dev/null)" = "REQUEST CHANGES" ] || fail "a CR/space mark did not reroute"
grep -q '^major|crlf mark|q-system/a.sh:5$' "$W/crlf.md" || fail "a CR/space mark kept its mark in the review"
# a failed rewrite must not be silent: no writable dir beside the review means the old path, with a WARN
mkdir "$W/ro" && cp "$W/review.md" "$W/ro/r.md" && chmod 555 "$W/ro"
out="$(fix_in_pr_apply "$W/ro/r.md" "$W/files" 1 3 "APPROVE WITH NITS" 2>"$W/err")"
chmod 755 "$W/ro"
[ "$out" = "APPROVE WITH NITS" ] && grep -q "WARN: fix-in-PR" "$W/err" || fail "a failed rewrite was silent or flipped the verdict (out=$out)"
echo "  ok: verdict flips only from APPROVE WITH NITS, rows become blocking in the review, last round untouched"

# wiring: the agent calls it before the verdict is recorded, and keeps the cap args
AG="$SCRIPT_DIR/../pr-review-agent.sh"
grep -q 'fix_in_pr_apply "\$REVIEW" "\$PR_CONTEXT_DIR/pr.files" "\$((PRIOR_ROUNDS + 1))" "\$MAX_ROUNDS" "\$VERDICT"' "$AG" || fail "agent does not call it with the cap args"
[ "$(grep -n 'fix_in_pr_apply "\$REVIEW"' "$AG" | cut -d: -f1)" -lt "$(grep -n 'echo "  verdict: ' "$AG" | cut -d: -f1)" ] || fail "routing runs after the verdict is echoed/recorded"
echo "  ok: wired before the verdict is recorded"
# reviewed_sha_args (ASK-6627 sp-81a728c5, PR #1051 minor 2): the reviewer half of the sha capture
mkdir -p "$W/skel/plugins/prd-os/scripts"
echo 'sp_add.add_argument("--reviewed-sha")' > "$W/skel/plugins/prd-os/scripts/prd_runner.py"
[ "$(reviewed_sha_args "$W/skel" abc123 2>/dev/null | paste -sd' ' -)" = "--reviewed-sha abc123" ] || fail "a runner with the flag did not get it"
echo 'nothing' > "$W/skel/plugins/prd-os/scripts/prd_runner.py"
[ -z "$(reviewed_sha_args "$W/skel" abc123 2>/dev/null)" ] || fail "a runner without the flag was handed it"
reviewed_sha_args "$W/skel" abc123 2>&1 >/dev/null | grep -q "no --reviewed-sha yet" || fail "the omission was silent"
[ -z "$(reviewed_sha_args "$W/skel" "" 2>/dev/null)" ] || fail "an empty sha produced args"
grep -q 'reviewed_sha_args "\$SKEL" "\$HEAD_SHA"' "$AG" || fail "the agent does not call reviewed_sha_args"
echo "  ok: reviewed_sha_args hands the flag only to a runner that has it, and says when it does not"
echo "PASS"
