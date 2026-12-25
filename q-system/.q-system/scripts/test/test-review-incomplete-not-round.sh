#!/usr/bin/env bash
# ASK-7900: a review still being written is not a completed verdict.
#
# The cap counts review files through review_is_usable. A killed reviewer can
# leave a .md holding earlier rounds' findings and a .live marker beside it.
# That half file must not spend a round. The same predicate is what the review
# chain asks before it moves an unusable engine to the next fallback.
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LIB="$HERE/../pr-verdict-lib.sh"
# shellcheck source=/dev/null
. "$LIB"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
PASS=0
FAIL=0
ok() { PASS=$((PASS + 1)); echo "  ok: $1"; }
bad() { FAIL=$((FAIL + 1)); echo "  FAIL: $1"; }

mk() { printf '%b' "$2" > "$WORK/$1"; }

mk o_r__pr-7-20261224-010000.md 'codex\nRead the diff.\n\nVERDICT: APPROVE\n\nFINDINGS:\nEND FINDINGS\n'
mk o_r__pr-7-20261224-020000.md 'codex\nRead the diff.\n\nVERDICT: REQUEST CHANGES\n\nFINDINGS:\nmajor|the cap counts a stopped reviewer|pr-verdict-lib.sh:295\nEND FINDINGS\n'

# The shape left by a reviewer killed while reading the earlier-round record:
# its own final answer never arrived, but tool output carries a complete block.
HALF='codex\nI have finished the code read. I will now read the earlier-round record.\nexec\n/bin/zsh -lc "cat comments.txt"\nYou have reached your Codex usage limits for code reviews.\n--- Earlier rounds ---\nFINDINGS:\nmajor|quoted from an earlier round|worktree-reaper.py:1\nEND FINDINGS\n'
mk o_r__pr-7-20261224-030000.md "$HALF"
printf '999999\n' > "$WORK/o_r__pr-7-20261224-030000.md.live"
# The same dead-end after a run that exited on its own: no marker is left to
# say so, but the transcript still stops in tool output with no answer.
mk o_r__pr-7-20261224-060000.md "$HALF"
# A finished-looking answer whose writer has not returned yet: the .live
# marker is what keeps a concurrent cap reader from spending it early.
mk o_r__pr-7-20261224-070000.md 'codex\nRead the diff.\n\nVERDICT: APPROVE\n\nFINDINGS:\nEND FINDINGS\n'
printf '999999\n' > "$WORK/o_r__pr-7-20261224-070000.md.live"

# A quota refusal and an explicit incomplete verdict are not reviews either.
mk o_r__pr-7-20261224-040000.md 'OpenAI Codex v0.147.0\nERROR: You have reached your Codex usage limits for code reviews.\n'
mk o_r__pr-7-20261224-050000.md 'codex\nReview blocked before code inspection.\n\n**VERDICT: REVIEW INCOMPLETE**\n\nFINDINGS:\nEND FINDINGS\n'

rounds=0
for f in "$WORK"/o_r__pr-7-*.md; do
  [ -f "$f" ] || continue
  if review_is_usable "$f"; then rounds=$((rounds + 1)); fi
done

if [ "$rounds" = 2 ]; then
  ok "the cap counter spends two rounds on two completed reviews, not the half file"
else
  bad "the cap counter spent $rounds rounds, want 2"
fi

if review_is_usable "$WORK/o_r__pr-7-20261224-030000.md"; then
  bad "the half file with a .live marker is usable"
else
  ok "the half file with a .live marker is not usable"
fi

if review_is_usable "$WORK/o_r__pr-7-20261224-060000.md"; then
  bad "a transcript that ends in tool output is usable"
else
  ok "a transcript that ends in tool output is not usable"
fi

if review_is_usable "$WORK/o_r__pr-7-20261224-070000.md"; then
  bad "a complete review still owned by its writer is usable"
else
  ok "a complete review still owned by its writer is not usable"
fi

if review_is_usable "$WORK/o_r__pr-7-20261224-040000.md"; then
  bad "the Codex quota refusal is usable"
else
  ok "the Codex quota refusal is not usable"
fi

if review_is_usable "$WORK/o_r__pr-7-20261224-050000.md"; then
  bad "the explicit REVIEW INCOMPLETE answer is usable"
else
  ok "the explicit REVIEW INCOMPLETE answer is not usable"
fi

# A reviewer that stops while reading an earlier rendered Codex review must not
# inherit that review's verdict. The rendered body carries the earlier
# transcript's own `codex` marker, which used to become the final-answer
# boundary; the half file then derived APPROVE from an answer this reviewer
# never wrote.
EARLIER="$WORK/earlier-approve.md"
printf 'codex\nRead the diff.\n\nVERDICT: APPROVE\n\nFINDINGS:\nEND FINDINGS\n' > "$EARLIER"
review_comment_body "$EARLIER" APPROVE codex 0 > "$WORK/comments.txt"
{
  printf 'codex\nI will read the earlier-round record before answering.\nexec\nrg -n "Read the diff" comments.txt\n'
  cat "$WORK/comments.txt"
} > "$WORK/o_r__pr-7-20261224-080000.md"
rm -f "$WORK/o_r__pr-7-20261224-080000.md.live"

if review_is_usable "$WORK/o_r__pr-7-20261224-080000.md"; then
  bad "a half transcript that read an earlier rendered APPROVE is usable"
else
  ok "a half transcript that read an earlier rendered APPROVE is not usable"
fi

if [ -n "$(_reviewer_final_answer "$WORK/o_r__pr-7-20261224-080000.md")" ]; then
  bad "the earlier review's quoted answer is read as this reviewer's final answer"
else
  ok "the earlier review's quoted answer is not the reviewer's final answer"
fi

# The same half transcript after the rendered review's source file has moved.
# comments.txt is now the only copy, so the read-command path must catch it.
EARLIER_GONE="$WORK/earlier-gone.md"
printf 'codex\nRead the diff.\n\nVERDICT: APPROVE\n\nFINDINGS:\nEND FINDINGS\n' > "$EARLIER_GONE"
review_comment_body "$EARLIER_GONE" APPROVE codex 0 > "$WORK/comments-gone.txt"
{
  printf 'codex\nI will read the earlier-round record before answering.\nexec\ncat comments-gone.txt\n'
  cat "$WORK/comments-gone.txt"
} > "$WORK/o_r__pr-7-20261224-090000.md"
mv "$EARLIER_GONE" "$WORK/earlier-gone-moved.md"

if review_is_usable "$WORK/o_r__pr-7-20261224-090000.md"; then
  bad "a half transcript is usable after the earlier review file moved away"
else
  ok "a half transcript is not usable after the earlier review file moved away"
fi

# Real Codex transcripts close tool output with PostToolUse trailer lines.
# That harness noise must not break the quoted-answer comparison.
EARLIER_TRAILER="$WORK/earlier-trailer.md"
printf 'codex\nRead the diff.\n\nVERDICT: APPROVE\n\nFINDINGS:\nEND FINDINGS\n' > "$EARLIER_TRAILER"
review_comment_body "$EARLIER_TRAILER" APPROVE codex 0 > "$WORK/comments-trailer.txt"
{
  printf 'codex\nI will read the earlier-round record before answering.\nexec\n/bin/zsh -lc "cat comments-trailer.txt" in %s\n succeeded in 0ms:\n' "$WORK"
  cat "$WORK/comments-trailer.txt"
  printf 'hook: PostToolUse\nhook: PostToolUse\nhook: PostToolUse Completed\nhook: PostToolUse Completed\n'
} > "$WORK/o_r__pr-7-20261224-100000.md"

if review_is_usable "$WORK/o_r__pr-7-20261224-100000.md"; then
  bad "a half transcript with a PostToolUse trailer inherits the earlier APPROVE"
else
  ok "a half transcript with a PostToolUse trailer does not inherit the earlier APPROVE"
fi

if [ -n "$(_reviewer_final_answer "$WORK/o_r__pr-7-20261224-100000.md")" ]; then
  bad "a PostToolUse trailer makes the earlier answer this reviewer's final answer"
else
  ok "a PostToolUse trailer does not make the earlier answer this reviewer's final answer"
fi

mv "$EARLIER_TRAILER" "$WORK/earlier-trailer-moved.md"

if review_is_usable "$WORK/o_r__pr-7-20261224-100000.md"; then
  bad "a half transcript with a PostToolUse trailer is usable after the earlier review moved"
else
  ok "a half transcript with a PostToolUse trailer is not usable after the earlier review moved"
fi

echo "$PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]