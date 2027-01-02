#!/usr/bin/env bash
# Shared verdict semantics for the PR review loop (ASK-113, severity floor).
#
# WHY A LIB: the reviewer (pr-review-agent.sh) and the worker (linear-worker.sh)
# both need to know what a review concluded. Two scripts each grepping the review
# prose with their own regex is two readers of one input with different
# semantics -- the exact defect class review round 2 flagged on this PR line.
# One extractor, one gate, sourced by both.
#
# The DATA hand-off between them is the verdict record
# (~/.config/kipi/pr-reviews/pr-<N>.verdict.json), written once by the reviewer.
# The worker only falls back to re-extracting from the review .md for PRs
# reviewed before the record existed.

# review_round below counts review-prose files, and the name of those files is
# owned by repo-slug-lib.sh -- the same file the WRITER builds its path from.
# Importing it here rather than trusting the caller to have sourced it first is
# what makes the two sides one convention instead of two that happen to agree:
# a caller that sourced only this lib would otherwise fall back to a stale glob.
# Guarded so a caller that already sourced it is not re-sourced.
if ! declare -F artifact_key >/dev/null 2>&1; then
  # shellcheck source=repo-slug-lib.sh
  . "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/repo-slug-lib.sh"
fi
# Where spec-merge-gate.py sits, resolved once at source time (automerge_arm cds).
_PV_LIB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# extract_verdict <review-file>
# Prints APPROVE | APPROVE WITH NITS | REQUEST CHANGES | BLOCK, or nothing if
# the file states no verdict (empty file, killed run, freeform prose).
# Anchored on the VERDICT line first so prose like "this would BLOCK deploys"
# elsewhere in the review cannot win; whole-file grep is only the fallback.
# The sed strips BLOCKER/BLOCKERS before token matching: the REAL round-2
# review of PR #11 ends "Fix first: **BLOCKER 1**" after its verdict line, and
# a bare BLOCK token match reads that as verdict BLOCK. Found by using the
# captured payload as the fixture, which is the point of the fixture rule.
#
# TWO further real-payload corrections, both from PR #11 round 4 (2026-07-27):
#   - the verdict may sit on the line AFTER a bare `## VERDICT` heading, so the
#     anchor has to span a few lines (-A3), not just the matching line.
#   - the verdict line can QUALIFY itself: `**REQUEST CHANGES** (not BLOCK --
#     nothing here writes an unrecoverable object)`. Taking the last token on
#     that line records BLOCK for a review that said the opposite in the same
#     breath. The verdict is stated FIRST and qualified after, so take head -1.
# That misread actually reached the record: pr-11.verdict.json read BLOCK while
# the review said REQUEST CHANGES. Both route to rework so behavior survived,
# but "APPROVE (not BLOCK...)" would have reworked an approved PR forever.
# A VERDICT STATEMENT, NOT A LINE MENTIONING THE WORD (ASK-356). This used to
# anchor on the first line matching `VERDICT`, take the first verdict token within
# three lines, and fall back to grepping the WHOLE FILE for a token. All three
# steps read the reviewer's conclusion out of text the reviewer did not write.
#
# `codex exec` ECHOES THE ENTIRE PROMPT to stdout, and the reviewer prompt carries
# its own grading rule:
#
#     - **VERDICT:** decided by THIS RULE, not by feel:
#         - any blocker or major finding      => REQUEST CHANGES
#
# That line is the first `VERDICT` match in every codex review ever produced, so
# extract_verdict returned REQUEST CHANGES universally. Measured 2026-08-03: 47 of
# 54 records carried stated=REQUEST CHANGES. It was cosmetic while
# VERDICT="$DERIVED_VERDICT" won unconditionally, and became fleet-blocking the
# moment ASK-312 made resolve_verdict take the HARSHER of stated and derived --
# every codex-reviewed PR held at REQUEST CHANGES on a REQUIRED context. Codex
# called this exact consequence on PR #89 and we shipped anyway; the answer was
# always "keep resolve_verdict AND fix this", not one or the other.
#
# SHAPE FIRST, AND DELIBERATELY NOT "TAKE THE LAST MATCH" (review steer, ASK-356).
# Copying findings_block's LAST-NOT-FIRST wholesale would be a second position
# rule, and anchoring on position is what produced this bug. The grading rule is
# not distinguished by WHERE it sits. It is distinguished by not being a
# statement: a statement puts the verdict token DIRECTLY after the marker, while
# the rule puts prose there. So the token must lead what follows `VERDICT:`, or
# follow a marker that is bare (`## VERDICT` on its own line -- the real PR #11
# round 4 shape, which also self-qualifies as `**REQUEST CHANGES** (not BLOCK...)`
# and must still read REQUEST CHANGES).
#
# ORDER IS STILL NEEDED, FOR A DIFFERENT INPUT. The stream also replays the PR's
# DIFF, so a review of a change to this loop contains real verdict statements the
# reviewer is only quoting -- this file's own fixtures are exactly that. Those are
# statement-shaped because they ARE quoted statements; shape cannot separate them.
# The reviewer answers after the material it was given, so among candidates that
# PASS the shape test the last one wins. Shape rejects the prompt; order resolves
# the quotes. Neither alone is enough and the two are not the same rule.
#
# THE WHOLE-FILE FALLBACK IS GONE. With the echo present it scanned the prompt and
# the diff for loose tokens, which is how source code gets parsed as a verdict
# (`REWORK_VERDICTS = {"REQUEST CHANGES", ...}` is in the diff of this very
# change). Losing it means a review that never states a verdict now reads
# unstated, and unstated posts state=failure and HOLDS the PR. That is the safe
# direction and the same posture the rest of this file takes.
#
# BLOCKER/BLOCKERS is still stripped before token matching: "Fix first: **BLOCKER
# 1**" after a verdict line made a bare BLOCK match report verdict BLOCK on the
# real PR #11 round 2 payload.
extract_verdict() {
  local f="$1"
  [ -s "$f" ] || return 0
  awk '
    # REQUEST CHANGES is tested before APPROVE, so "REQUEST_CHANGES (not approve)"
    # can never read as an approval. Underscore and hyphen spellings are the same
    # token: an unrecognised REQUEST_CHANGES read as unstated before.
    function leading_token(s,   t) {
      sub(/^[[:space:]*_]+/, "", s)
      if (s ~ /^APPROVE[[:space:]_-]+WITH[[:space:]_-]+NITS/) return "APPROVE WITH NITS"
      if (s ~ /^REQUEST[[:space:]_-]+CHANGES/)               return "REQUEST CHANGES"
      if (s ~ /^APPROVE/)           return "APPROVE"
      if (s ~ /^BLOCK/)             return "BLOCK"
      return ""
    }
    # CASE-FOLDED (sp-49300a03, ASK-2551). Only an upper-case VERDICT and upper-case
    # tokens matched, so "**Verdict:** REQUEST CHANGES" and "verdict: approve with
    # nits" read as unstated, and unstated posts state=failure on a clean review.
    # The fold is not free: "verdict" is a common English word. So a marker that is
    # not upper case in the source counts only in statement shape -- a colon after
    # it, or a bare heading line. "This verdict approves nothing" stays unstated.
    {
      line = toupper($0)
      gsub(/BLOCKERS?/, "", line)
      marker = ($0 ~ /VERDICT/) || (line ~ /VERDICT[*_]*[[:space:]]*:/) \
               || (line ~ /^[[:space:]#*_]*VERDICT[[:space:]*_:]*$/)
    }
    # Under a bare heading the FIRST non-blank line decides, and it decides either
    # way: prose there is not a verdict, it is a heading with no statement under
    # it. Continuing to scan would walk into the next paragraph.
    # A line that is itself a marker is a statement, not the answer under a heading: it
    # falls through to the marker rule. Consuming it dropped "## Verdict" then
    # "**VERDICT: REQUEST CHANGES**", and an earlier quoted APPROVE won (PR #1197 r1).
    awaiting && marker { awaiting = 0 }
    awaiting {
      if (line ~ /^[[:space:]]*$/) next
      awaiting = 0
      t = leading_token(line)
      if (t != "") found = t
      next
    }
    # FIRST STATEMENT ON THE LINE, NOT THE LAST WORD. After the fold, prose
    # "verdict" later on the same line is a second VERDICT, and a greedy match
    # landed on it: "**VERDICT: REQUEST CHANGES** (... a wrong verdict ...)" read
    # unstated on the real ASK_AI_consultant PR #211 review. Walk the occurrences
    # left to right; the stated one comes first, as the r4 qualifier rule says.
    marker {
      rest = line; t = ""
      while (match(rest, /VERDICT[*_]*[[:space:]]*:?[[:space:]]*/)) {
        rest = substr(rest, RSTART + RLENGTH)
        t = leading_token(rest)
        if (t != "") { found = t; break }
      }
      if (t != "") next
      # Bare marker: nothing but punctuation/emphasis left on the line.
      if (rest ~ /^[[:space:]*_:#-]*$/) awaiting = 1
    }
    END { if (found != "") printf "%s", found }
  ' "$f" 2>/dev/null
}

# findings_block <review-file>
# THE ONE READER of the machine-readable findings block. Prints the LAST COMPLETE
# block, or nothing. Every consumer of findings -- the verdict derivation, the
# minor capture, the reviewer's Linear comment -- goes through here.
#
# WHY IT EXISTS (sp-c0a9dac3). Three call sites each ran their own
# `sed -n '/^FINDINGS:/,/^END FINDINGS/p'`, which is wrong in two ways at once,
# and the fix had landed in only one of the three languages involved:
#
#   MULTIPLE BLOCKS CONCATENATE. sed RESTARTS the range after every `END
#   FINDINGS`, so a review containing two blocks yields both, glued together, and
#   a severity from a block that is not the verdict block sets the gate. Not
#   hypothetical: codex stdout is known to carry harness noise and A REPEATED
#   FINAL LINE (recorded on ASK-221 -- `hook: Stop`, `tokens used`, the last line
#   again), the reviewer prompt itself contains a literal `FINDINGS:` /
#   `END FINDINGS` template the model can echo, and from round 2 the prompt hands
#   the model the PREVIOUS round's findings to re-prove.
#
#   AN UNCLOSED BLOCK RUNS TO EOF. A stream that died one line into the block
#   printed a range with no severity lines, and no severities derives APPROVE --
#   a green gate for a review nobody read. pr-review-agent.sh defends that with
#   its own REVIEW_UNUSABLE flag, but the LIB still handed APPROVE to anyone else
#   who asked, so the safety lived in one caller instead of in the reader.
#
# LAST, NOT FIRST. The prompt says "Last, a machine-readable findings block", and
# a duplicated final line makes the last one the complete one. Taking the first
# would pick the echoed template.
#
# A BLOCK STILL OPEN AT EOF VOIDS THE WHOLE REVIEW, earlier complete blocks
# included. This is the case the first cut of this function got wrong, caught by
# its own reproducer: "last COMPLETE block" quietly falls back to a QUOTED
# prior-round block when the real trailing block is cut off mid-write, so a
# truncated review would derive a verdict from findings it had already withdrawn --
# and the completeness predicate built on it would call that review usable. An open
# block at EOF is evidence of truncation, so nothing in the stream is trustworthy.
#
# The cost of that strictness is a review whose PROSE happens to end with a line
# starting `FINDINGS:` reads as unstated. That is the safe direction and the same
# posture the rest of this file takes: unstated HOLDS a PR, green RELEASES it.
#
# awk, not sed, because the rule is stateful in two ways a range expression cannot
# express: opening a new block discards an unclosed one, and the end-of-input state
# decides whether any of it counts.
# A BLOCK OF NOTHING BUT PLACEHOLDERS IS THE PROMPT, NOT THE REVIEW (sp-df1a458f).
# The reviewer prompt ends with a literal template -- `severity|one-sentence
# claim|file:line` between the two markers -- and `codex exec` echoes the whole
# prompt to stdout. When the model answers with a PLAN instead of a review, that
# echo is the ONLY complete block in the stream. Measured 2026-08-03 on client_d PR
# #1 round 2: the block was accepted, `severity|` matched no severity, no
# severities derived APPROVE, and kipi/reviewer-approved -- a REQUIRED context on
# main -- went green on code nobody had read, 12 seconds after dispatch.
#
# The rule is NOT "reject a block with no severity rows": an EMPTY block is
# legitimate and load-bearing (a round 2 that refutes everything closes with one;
# test-severity-floor.sh and test-findings-block-reader.sh case 2 both pin it).
# The discriminator is rows-that-are-not-findings:
#
#   zero rows                      -> legitimate empty block, kept
#   >=1 row, >=1 a real severity   -> a real block, kept
#   >=1 row, NONE a real severity  -> the template echo (or prose leaked into the
#                                     block); not a findings block, skipped
#
# Skipped, not fatal: an earlier COMPLETE real block still stands, because the
# echo arrives BEFORE the model's own answer. Truncation is unchanged -- a block
# still open at EOF voids everything, which is the stricter case and stays.
#
# THE SEVERITY TOKENS HERE ARE THE SAME FOUR verdict_from_findings GRADES, and
# they have to be: a row this function calls real but the derivation cannot grade
# contributes nothing, so the block would count as usable and derive APPROVE --
# the defect again, one layer down. Change the two together or not at all.
findings_block() {
  local f="$1"
  [ -s "$f" ] || return 0
  awk '
    /^FINDINGS:/            { buf = $0 "\n"; open = 1; rows = 0; sev = 0; next }
    open && /^END FINDINGS/ { if (rows == 0 || sev > 0) last = buf $0 "\n"
                              open = 0; next }
    open                    { buf = buf $0 "\n"
                              if ($0 ~ /^[ \t]*$/) next
                              rows++
                              if ($0 ~ /^(blocker|major|minor|nit)[|]/) sev++
                              next }
    END                     { if (open) exit 0; printf "%s", last }
  ' "$f" 2>/dev/null
}

# _text_after_last_findings_block <review-file>
# Everything the stream said AFTER its last `END FINDINGS`, or the whole file when
# there is no block at all. The prompt orders the block LAST ("Last, a
# machine-readable findings block"), so this is the region a finished review has
# nothing substantive in -- which is what makes it the right place to look for an
# answer that never started. Internal to review_declined_to_start.
_text_after_last_findings_block() {
  awk '/^END FINDINGS/ { tail = ""; next } { tail = tail $0 "\n" }
       END { printf "%s", tail }' "${1:-}" 2>/dev/null
}

# review_declined_to_start <review-file>
# True when the reviewer answered with a PLAN and waited for confirmation instead
# of reviewing. Exit 0 = it declined (the review is not a review).
#
# WHY THIS IS SEPARATE FROM THE BLOCK CHECK (sp-df1a458f, half b). Rejecting the
# placeholder block is not enough on its own. From round 2 the stream carries the
# PREVIOUS round's findings for the model to re-prove, so a decline can arrive
# wrapped around a structurally perfect block full of REAL severity rows. Grading
# those derives a verdict from findings the reviewer never examined: it wedges the
# PR on a blocker the author may already have fixed, which is the false-BLOCK half
# of this defect and costs as much as a false green.
#
# ANCHORED AFTER THE LAST BLOCK, NOT ANYWHERE IN THE FILE. A genuine review of
# THIS script quotes plan-and-await prose in its findings -- that is a real review
# and must land. Because the prompt puts the block last, decline language after it
# is the model's own closing answer rather than something it was reading about.
# Over-refusal here wedges PRs exactly as hard as under-refusal releases them,
# so the window matters as much as the phrases.
#
# The phrases are the two shapes actually recorded ("Reply `OK` and I'll execute
# exactly that plan." / "Waiting for `OK` to execute the review plan.") plus the
# nearest generalisations. A herestring, not a pipe: `printf ... | grep -q` returns
# 141 under `set -o pipefail` when grep exits on the first match before the write
# finishes, which reads as NO MATCH on exactly the long inputs this sees.
review_declined_to_start() {
  local f="${1:-}" tail
  [ -s "$f" ] || return 1
  tail="$(_text_after_last_findings_block "$f")"
  [ -n "$tail" ] || return 1
  grep -qiE "waiting[[:space:]]+for[[:space:]]+[\`'\"]?(an[[:space:]]+)?(ok|go[- ]ahead|confirmation|approval)|reply[[:space:]]+[\`'\"]?ok[\`'\"]?[[:space:]]+(and|so|then)|say[[:space:]]+[\`'\"]?(ok|go)[\`'\"]?[[:space:]]+and[[:space:]]+i|awaiting[[:space:]]+(your[[:space:]]+)?(confirmation|approval|go[- ]ahead)" <<<"$tail"
}

# review_is_usable <review-file>
# THE ONE QUESTION pr-review-agent.sh asks before it lets a stream fill the gate:
# did a review actually happen here? Both dispatch sites (codex, and the Opus
# fallback -- where this class last hid, ASK-221) gate on this single predicate,
# so the two paths cannot drift into different answers about the same file.
#
# Usable means BOTH: a complete findings block that is not the prompt's own
# template, AND an answer that did not stop to ask permission. Either one alone
# lets a review that never ran set a REQUIRED status.
review_is_usable() {
  local f="${1:-}"
  # A REVIEW STILL BEING WRITTEN IS NOT A VERDICT (ASK-7900). run_engine writes
  # "<review>.live" before the engine starts and removes it when the process
  # returns. A file that still has one is either being written now or its writer
  # died. Its partial text can carry a complete EARLIER-round findings block
  # (PR #1505's half file did), so the shape checks below cannot tell it apart.
  # The cap counts this predicate, and the review chain uses the same answer to
  # send an unusable engine to the next fallback.
  [ ! -e "${f}.live" ] || return 1
  has_complete_findings_block "$f" || return 1
  review_could_not_read "$f" && return 1
  ! review_declined_to_start "$f"
}

# review_could_not_read <review-file>
# True when the findings block is EMPTY and the reviewer never stated a verdict
# extract_verdict recognizes. Exit 0 = nobody can say this review happened.
#
# THE SCAR (two instance PRs, 2026-10-13). The codex sandbox had no network,
# `gh pr diff` failed, and the reviewer stopped honestly ("VERDICT: REVIEW
# BLOCKED" / "NOT ISSUED") over an EMPTY findings block. An empty block derives
# APPROVE by contract (a round 2 that refutes everything must land), the stated
# verdict parsed as nothing, and the PR got a green required check unread.
#
# WHY THIS SHAPE (after an independent review measured the earlier shapes over
# all 711 saved reviews). Hunting for refusal PHRASES never closes ("Final
# verdict: NOT ISSUED", a table row, no verdict line at all), and a label finder
# that disagreed with extract_verdict on case refused 41 real reviews. So the
# rule is stated as the contract itself: an empty block may only derive APPROVE
# when the reviewer SAID a verdict. Rows present -> a review happened, not this
# function's call. Empty and a stated verdict (any case) -> usable, and
# resolve_verdict keeps the harsher of stated and derived. Empty and nothing
# stated -> unusable, the status stays UNSTATED.
# The reviewer's OWN words. Codex transcripts interleave `exec` blocks that echo
# command output (the PR author's diff, fixtures, comments) between `codex`
# messages, and the final answer follows the LAST line that is exactly `codex`.
# Only that is read: an echoed "verdict: approve" in the author's text must not
# turn a refusal into a stated verdict (independent review, 2026-10-13). A
# transcript with no such marker (claude -p) is all final answer.
# A TOOL CALL AFTER THAT MARKER IS NOT THE FINAL ANSWER (ASK-7900). The `exec`
# line starts output from the PR, which can carry an earlier round's complete
# findings block. Stop there, so only the reviewer's own words decide usability.
#
# A `codex` LINE INSIDE THAT OUTPUT IS NOT A REVIEWER TURN EITHER (ASK-7900
# review). A reviewer that stops while reading an earlier rendered Codex review
# leaves a transcript whose last `codex` marker belongs to the earlier review,
# so the text after it is the earlier review's answer. The marker is only a real
# turn boundary when the answer after it is not already in the earlier-round
# record the transcript read.
_review_file_contains() {   # <file> <text>
  local file="$1" text="$2" content
  [ -n "$text" ] || return 1
  [ -f "$file" ] && [ -r "$file" ] || return 1
  content="$(cat "$file" 2>/dev/null)" || return 1
  case "$content" in
    *"$text"*) return 0 ;;
  esac
  return 1
}
_reviewer_answer_is_quoted() {   # <review-file> <answer> <marker-line>
  local f="$1" answer="$2" upto="$3" base path cwd cmd
  [ -n "$answer" ] || return 1
  base="$(dirname "$f")"
  # review_comment_body names the full review it rendered.
  while IFS= read -r path; do
    [ -n "$path" ] || continue
    _review_file_contains "$path" "$answer" && return 0
  done < <(sed -n "1,${upto}p" "$f" 2>/dev/null \
             | sed -n 's/.*Full review on disk: `\([^`]*\)`.*/\1/p')
  # The simple read commands the reviewer uses on the earlier-round record.
  # Resolve relative names against the command's `in <dir>` and the review's
  # own directory, because a half transcript can be read from another cwd.
  while IFS= read -r cmd; do
    [ -n "$cmd" ] || continue
    cwd=""
    case "$cmd" in
      *" in "*) cwd="${cmd##* in }"; cmd="${cmd% in *}" ;;
    esac
    cmd="${cmd#/bin/zsh -lc }"
    cmd="${cmd#\"}"; cmd="${cmd%\"}"
    cmd="${cmd#\'}"; cmd="${cmd%\'}"
    case "$cmd" in
      cat\ *|head\ *|tail\ *|sed\ -n\ *|sed\ *) path="${cmd##* }" ;;
      *) continue ;;
    esac
    path="${path#\"}"; path="${path%\"}"
    path="${path#\'}"; path="${path%\'}"
    [ -n "$path" ] || continue
    case "$path" in
      /*) _review_file_contains "$path" "$answer" && return 0 ;;
      *)
        [ -n "$cwd" ] && _review_file_contains "$cwd/$path" "$answer" && return 0
        _review_file_contains "$base/$path" "$answer" && return 0
        ;;
    esac
  done < <(awk -v upto="$upto" 'NR > upto { exit }
             { plain = $0; gsub(/\033\[[0-9;]*[A-Za-z]/, "", plain) }
             plain ~ /^exec[[:space:]]*$/ { if (getline > 0 && NR <= upto) print }' "$f" 2>/dev/null)
  return 1
}
_reviewer_strip_trailing_harness_lines() {
  awk '
    { lines[NR] = $0 }
    END {
      end = NR
      while (end > 0) {
        plain = lines[end]
        gsub(/\033\[[0-9;]*[A-Za-z]/, "", plain)
        sub(/\r$/, "", plain)
        if (plain ~ /^[[:space:]]*$/) { end--; continue }
        if (plain ~ /^hook: /) { end--; continue }
        break
      }
      for (i = 1; i <= end; i++) print lines[i]
    }'
}
_reviewer_final_answer() {
  local f="${1:-}" last answer
  [ -s "$f" ] || return 0
  last="$(awk '{ plain = $0
                 gsub(/\033\[[0-9;]*[A-Za-z]/, "", plain)
                 if (plain ~ /^codex[[:space:]]*$/) last = NR }
               END { print last + 0 }' "$f" 2>/dev/null)"
  answer="$(awk -v last="$last" '{ lines[NR] = $0 }
             END { for (i = last + 1; i <= NR; i++) {
                     plain = lines[i]
                     gsub(/\033\[[0-9;]*[A-Za-z]/, "", plain)
                     if (plain ~ /^exec[[:space:]]*$/) break
                     print lines[i]
                   } }' "$f" 2>/dev/null)"
  answer="$(printf '%s\n' "$answer" | _reviewer_strip_trailing_harness_lines)"
  [ -n "$answer" ] || return 0
  _reviewer_answer_is_quoted "$f" "$answer" "$last" && return 0
  printf '%s\n' "$answer"
}
review_could_not_read() {
  local f="${1:-}" final block upper verdict
  [ -s "$f" ] || return 1
  final="$(mktemp)"
  _reviewer_final_answer "$f" > "$final"
  block="$(findings_block "$final")"
  if [ -z "$block" ]; then
    rm -f "$final"
    return 0
  fi
  if grep -qE '^(blocker|major|minor|nit)\|' <<<"$block"; then
    rm -f "$final"
    return 1
  fi
  # extract_verdict matches upper-case labels and tokens; real reviews write
  # "Verdict:" and "**Verdict: APPROVE WITH NITS.**", so read an upper-cased copy
  upper="$(mktemp)"
  tr '[:lower:]' '[:upper:]' < "$final" > "$upper"
  verdict="$(extract_verdict "$upper")"
  rm -f "$final" "$upper"
  [ -z "$verdict" ]
}

# has_complete_findings_block <review-file>
# True when the review carries a usable block. DEFINED IN TERMS OF findings_block
# so the predicate and the extractor cannot answer differently -- it lives here,
# next to the reader, for exactly that reason.
#
# It used to be `grep -q '^FINDINGS:' && grep -q '^END FINDINGS'` inside
# pr-review-agent.sh: two markers, anywhere, in any order. That passes a review
# whose only COMPLETE block is a quoted prior round while its real trailing block
# is truncated -- so the unusable flag stays off, the gate goes green, and the
# verdict is derived from findings the review had already withdrawn. Two
# definitions of "complete" in one script is the drift this file exists to stop.
#
# DELIBERATELY STRUCTURAL, NOT ROW-COUNTING (ASK-312). Requiring at least one
# severity row here looks like the obvious hardening and is wrong: a round-2 review
# that refutes every round-1 finding closes with a legitimately EMPTY block, and
# `test-findings-block-reader.sh` case 2 pins that shape. Rejecting it would route
# a real review to the fallback engine and mark the status DEGRADED for finding
# nothing, which is the opposite of what finding nothing means.
#
# "Reviewed, found nothing" and "never started" are byte-identical inside the
# block. The discriminator is OUTSIDE it -- the reviewer's own STATED verdict --
# so the fix lives at that comparison, not in this predicate. See
# verdict_from_findings below and the decline-to-start guard in pr-review-agent.sh.
has_complete_findings_block() {
  [ -n "$(findings_block "${1:-}")" ]
}

# verdict_from_findings <review-file>
# Derive the verdict MECHANICALLY from the FINDINGS block severities. This is
# the enforcement half of the severity floor: a prompt telling the reviewer how
# to grade is not enforcement (no-prompt-only-enforcement), and PR #11 round 4
# proved the gap is real -- the model reasoned its way to the right call there,
# but nothing made it. Severity labels are structured data; the verdict is a
# function of them, so compute it instead of reading prose.
#   any blocker -> BLOCK            (anchor: unrecoverable if merged)
#   any major   -> REQUEST CHANGES  (recoverable, but a human must clean up)
#     ...unless its 4th field is `nonblocking` (ASK-2422, see _blocking_majors)
#   minors/nits -> APPROVE WITH NITS (captured as follow-ups, never wedges)
#   none        -> APPROVE
# Empty when there is no COMPLETE FINDINGS block, so the caller falls back to
# prose. An unclosed block is now "no block" rather than "an empty block": empty
# reads as unstated, which holds a PR, where APPROVE released it.
verdict_from_findings() {
  local f="$1" block
  [ -s "$f" ] || return 0
  block="$(findings_block "$f")"
  grep -q '^FINDINGS:' <<<"$block" || return 0
  if   grep -qE '^blocker\|' <<<"$block";    then printf 'BLOCK'
  elif [ -n "$(printf '%s' "$block" | _blocking_majors)" ]; then printf 'REQUEST CHANGES'
  elif grep -qE '^(major|minor|nit)\|' <<<"$block"; then printf 'APPROVE WITH NITS'
  # An empty block deriving APPROVE is a DELIBERATE contract, pinned by name in
  # test-severity-floor.sh: a round 2 that refutes everything must be able to land,
  # or approved PRs wedge forever. ASK-312 tried removing it and collided with that
  # contract plus test-findings-block-reader.sh case 2. The decline-to-start defect
  # is not fixed here -- see resolve_verdict below, where the discriminator lives.
  else printf 'APPROVE'
  fi
}

# resolve_verdict <stated> <derived>
# The ONE place a stated and a derived verdict become the verdict that gets posted.
#
# WHY THIS FAILS CLOSED (ASK-312). pr-review-agent.sh used to prefer the derived
# verdict whenever it existed, printing a NOTE about any disagreement and
# proceeding. On 2026-08-02 that silently converted a reviewer's own
# "REQUEST CHANGES" into APPROVE, twice, and posted kipi/reviewer-approved=success
# on the head SHA of a PR nobody had read. The reviewer had answered "Reply `OK`
# and I'll run the review exactly as planned" and echoed the prompt's TEMPLATE
# back: a structurally perfect block with zero rows, which the severity ladder
# reads as "nothing was wrong" when it meant "nothing was examined".
#
# The rule: a disagreement may never resolve TOWARD approval. Deriving a harsher
# verdict than the reviewer stated is fine and stays -- that is the severity floor
# doing its job against a reviewer that logged a blocker and then said APPROVE.
# Deriving a SOFTER one means the two signals contradict each other about whether
# the PR is safe, and the only safe reading of a contradiction is the harsher side.
#
# Ranked least to most permissive; a disagreement resolves to the lower rank.
verdict_rank() {   # verdict_rank <verdict>
  case "$1" in
    BLOCK)                printf '0' ;;
    "REQUEST CHANGES")    printf '1' ;;
    "APPROVE WITH NITS")  printf '2' ;;
    APPROVE)              printf '3' ;;
    *)                    printf '9' ;;   # unknown/empty: not a verdict
  esac
}

resolve_verdict() {   # resolve_verdict <stated> <derived>
  local stated="${1:-}" derived="${2:-}" sr dr
  [ -n "$derived" ] || { printf '%s' "$stated"; return 0; }
  [ -n "$stated" ]  || { printf '%s' "$derived"; return 0; }
  sr="$(verdict_rank "$stated")"
  dr="$(verdict_rank "$derived")"
  # An unrecognised stated verdict cannot vouch for anything, so the derived one
  # stands alone rather than being averaged with noise.
  [ "$sr" = "9" ] && { printf '%s' "$derived"; return 0; }
  if [ "$dr" -le "$sr" ]; then printf '%s' "$derived"; else printf '%s' "$stated"; fi
}

# pr_merge_state <pr-number>
# GitHub's mergeStateStatus for a PR: CLEAN | DIRTY | BEHIND | BLOCKED |
# UNSTABLE | DRAFT | HAS_HOOKS | UNKNOWN, or empty when gh cannot answer.
# ONE reader of this state, for the same reason this file exists at all: the
# worker and the driver both need it, and two callers each shelling their own
# `gh pr view` is two readers of one input with drifting semantics. Empty on any
# failure, which the gate treats as "still merges" -- see rework_gate.
pr_merge_state() {
  # shellcheck disable=SC2086  # scoped by the ONE derivation (ASK-738)
  gh pr view "$1" ${KIPI_GH_REPO_ARGS:-} --json mergeStateStatus -q .mergeStateStatus 2>/dev/null | tr -d '[:space:]'
}

# pr_head_sha <pr-number>
# The commit at the tip of the PR's head branch RIGHT NOW (GitHub's headRefOid),
# or empty when gh cannot answer. ONE reader, for the same reason pr_merge_state
# is one: both drivers have to agree on what "the current head" means before they
# can compare it to the sha a review pinned, and two callers each shelling their
# own `gh pr view` is two readers of one input with drifting semantics -- the
# defect class this file exists to close. Empty on any failure, which rework_gate
# reads as "unknown, fall back and say so", never as drift.
pr_head_sha() {
  # $KIPI_GH_REPO_ARGS is set ONCE by whichever script sourced this lib, from
  # repo-slug-lib.sh (ASK-738). Unquoted so an empty value expands to nothing;
  # it is never anything but "-R owner/repo" by construction.
  # shellcheck disable=SC2086
  gh pr view "$1" ${KIPI_GH_REPO_ARGS:-} --json headRefOid -q .headRefOid 2>/dev/null | tr -d '[:space:]'
}

# --- the arm-state record (ASK-222, PR #33 review round 3, finding 1) --------
# record_automerge <path> <armed|unarmed|unknown>   -- written by each ARMER
#   (linear-worker.sh's arm_automerge, and converge.sh after its own automerge_arm
#   since ASK-310), always with automerge_arm's answer, so one semantics
# automerge_from_record <path>                      -- read by everyone else
#
# WHY A RECORD AND NOT A SECOND PROBE. linear-worker.sh asks GitHub whether a PR
# has auto-merge on. converge.sh reports on the same PR minutes later and has to
# say who merges it. Giving converge its own `gh pr view --json autoMergeRequest`
# would be two readers of one input with drifting semantics -- the defect class
# this whole file exists to close, and converge's own call sites refuse it
# elsewhere. The alternative it reached for instead was an ASSERTION: a comment
# claiming "the worker arms every PR it touches", which was false for every PR
# the worker skipped as done, so the founder's phone got "no human merge needed"
# on PRs nothing had armed. A record is neither: it is the one reader's own
# answer, published, exactly like the verdict record two functions up.
#
# STALENESS, STATED. The record is rewritten every time the worker reaches the
# PR. A run that never got there (another session's claim, a worktree that could
# not be made) leaves the previous run's word standing. That is safe in the
# direction that matters: "armed" goes false only when a human turns auto-merge
# off. converge re-arms anything recorded "unarmed"/"unknown" or absent
# (ASK-310), which is a no-op on a PR that is in fact armed. Absent means absent -- the
# reader gets an empty string and must claim nothing.
record_automerge() {
  printf '%s\n' "$2" > "$1" 2>/dev/null || true
}

automerge_from_record() {
  [ -s "$1" ] || return 0
  tr -d '[:space:]' < "$1" 2>/dev/null
}

# automerge_arm <pr> <dir> [errlog]
# THE ONE ARM CALL (ASK-310), shared by linear-worker.sh's arm_automerge and by
# converge.sh's approved branch. converge used to know a PR was approved and
# unarmed and page "Needs a human: gh pr merge --auto --squash N" (live, ASK-143
# PR #2, 2026-08-15) instead of running that one command. It cannot source the
# worker, and a second inline copy of this logic is the drifting-semantics defect
# arm_automerge's own header refuses. So the gh-facing part lives here, once.
#
# Runs in the CALLER's shell, never inside $( ), so these three stay visible:
#   AUTOMERGE_ARM_STATE  armed | unarmed | unknown   ("" when <pr> is empty)
#   AUTOMERGE_ARM_NEW    1 when THIS call armed it, 0 otherwise
#   AUTOMERGE_ARM_ERR    gh's own refusal, one line, "" when it armed
#   AUTOMERGE_ARM_HELD   1 when a HOLD kept it unarmed rather than a gh refusal:
#                        spec-merge-gate.py refused (exit 2), or the PR is a draft
#   AUTOMERGE_ARM_DRAFT  1 when the hold is the draft one (ASK-7137), else ""
# Three states, never two: an empty probe answer is "could not tell", not
# "unarmed" (PR #33 review round 1, finding 3). gh's refusal is KEPT, because a
# page that says "refused" without gh's words sends a human to re-run it to read
# them (the worker's copy used to throw it away with >/dev/null 2>&1).
# _pv_outside_merge_parent <pr> <dir>: exit 0 and print "<merge> <parent>" for the first
# merge commit on the PR with a parent that is not already in the PR's base branch.
# Exit 1 when there is none OR when gh could not tell. why "could not tell" means squash:
# the harm is rare and history-only, and a gh blip must not stall every arm in the fleet.
# Read through the API, not the checkout: a local fetch would race FETCH_HEAD with the
# other runs in the same tree.
_pv_outside_merge_parent() {
  local pr="$1" dir="$2" base pairs m p st
  base="$( cd "$dir" && gh pr view "$pr" --json baseRefName -q .baseRefName 2>/dev/null )" || return 1
  [ -n "$base" ] || return 1
  pairs="$( cd "$dir" && gh api "repos/{owner}/{repo}/pulls/$pr/commits" --paginate \
      --jq '.[] | select((.parents | length) > 1) | .sha as $m | .parents[1:][] | "\($m) \(.sha)"' \
      2>/dev/null )" || return 1
  while read -r m p; do
    [ -n "$p" ] || continue
    # base...parent: "behind" or "identical" means the parent is already in the base.
    st="$( cd "$dir" && gh api "repos/{owner}/{repo}/compare/$base...$p" --jq .status 2>/dev/null )" \
      || return 1
    case "$st" in
      identical|behind) ;;
      ahead|diverged) printf '%s %s\n' "$m" "$p"; return 0 ;;
      *) return 1 ;;
    esac
  done <<< "$pairs"
  return 1
}

# _pv_plugin_bump_at_arm <pr> <dir> <errlog>
# The version owner stays plugin-bump-at-merge.py. This non-moving preflight uses
# ITS comparator so a PR already above main is not given an unreviewed merge
# commit merely because main moved elsewhere. A clean preflight exits 1 (skip);
# a low/equal version or a plugin-manifest conflict exits 0 (run the owner).
_pv_plugin_bump_at_arm() {
  local pr="$1" dir="$2" errlog="$3" plugin="$_PV_LIB_DIR/plugin-bump-at-merge.py"
  local meta branch reviewed url draft slug head
  [ -f "$plugin" ] || return 0
  meta="$( cd "$dir" && gh pr view "$pr" --json headRefName,headRefOid,url,isDraft \
      -q '[.headRefName,.headRefOid,.url,.isDraft] | @tsv' 2>>"$errlog" )" || return 0
  IFS=$'\t' read -r branch reviewed url draft <<< "$meta"
  [ -n "$branch" ] && [ -n "$reviewed" ] && [ -n "$url" ] || return 0
  # The draft gate below owns the hold; a draft's branch is never moved here.
  [ "$draft" != "true" ] || return 0
  head="$(git -C "$dir" rev-parse HEAD 2>/dev/null)" || return 0
  # Never push a stale or unrelated checkout to the PR's branch.
  [ "$head" = "$reviewed" ] || return 0
  git -C "$dir" fetch -q origin main >>"$errlog" 2>&1 || return 0
  if ! python3 - "$plugin" "$dir" "$reviewed" >>"$errlog" 2>&1 <<'PY'
import importlib.util, sys
path, tree, reviewed = sys.argv[1:]
spec = importlib.util.spec_from_file_location("plugin_bump_at_merge", path)
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
main = "origin/main"
mb = m.git(tree, "merge-base", main, reviewed, check=True).stdout.strip()
changed = m.git(tree, "diff", "--name-only", mb, reviewed, check=True).stdout.split()
plugins = sorted({f.rsplit("/.claude-plugin/", 1)[0] if "/.claude-plugin/" in f
                  else "/".join(f.split("/")[:2])
                  for f in changed if f.startswith("plugins/")})
for pdir in plugins:
    rel = pdir + "/.claude-plugin/plugin.json"
    mv, hv = m.read_version(tree, main, rel), m.read_version(tree, reviewed, rel)
    if mv is not None and hv is not None and m.version_above(hv, mv) != hv:
        sys.exit(0)
# A higher version can still be on a conflicting line. Other conflicts are not
# this tool's to settle; it will refuse them without moving the branch.
r = m.git(tree, "merge-tree", "--write-tree", "--name-only", "--no-messages", main, reviewed)
conflicts = r.stdout.splitlines()[1:]
if r.returncode == 1 and conflicts and all(f.endswith("/.claude-plugin/plugin.json") for f in conflicts):
    sys.exit(0)
sys.exit(1)
PY
  then
    return 0
  fi
  slug="${url#https://github.com/}"; slug="${slug%%/pull/*}"
  [ -n "$slug" ] && [ "$slug" != "$url" ] || return 0
  # A refusal retains the old arm behaviour: GitHub still owns mergeability and
  # the approval gate. The owner's own diagnostic is kept in the arm log.
  python3 "$plugin" --tree "$dir" --push "$branch" \
    --carry "$reviewed" "$slug" >>"$errlog" 2>&1 || true
}

automerge_arm() {
  local pr="${1:-}" dir="${2:-.}" errlog="${3:-/dev/null}" probe err
  AUTOMERGE_ARM_STATE="unknown"; AUTOMERGE_ARM_NEW=0; AUTOMERGE_ARM_ERR=""; AUTOMERGE_ARM_HELD=""
  AUTOMERGE_ARM_METHOD="squash"; AUTOMERGE_ARM_DRAFT=""
  # `gh pr merge --auto --squash ''` acts on whatever branch the cwd is on.
  [ -n "$pr" ] || { AUTOMERGE_ARM_STATE=""; return 0; }
  # Every gh call below runs after `cd "$dir"`. A missing dir failed them all on
  # the cd, and the page then said "gh printed no reason" when gh never ran
  # (PR #429 review nit). Name the dir and do not call gh at all.
  if [ ! -d "$dir" ]; then
    AUTOMERGE_ARM_ERR="arm dir '$dir' does not exist, so gh never ran"
    return 0
  fi
  # THE SPEC GATE COMES FIRST (ASK-4947). chief #395 merged while its dsse spec
  # read in-progress, and /issue-start refused every dependent issue until a
  # closeout PR landed. Arming IS the merge, so a refused spec (exit 2) also takes
  # an arm someone else set back off: an armed PR is a merged PR, a few minutes
  # late. pr-owner.py re-asks every hour, so a PR held here arms once its spec
  # closes; AUTOMERGE_ARM_HELD=1 tells callers this is a hold, not a gh refusal.
  #
  # EXIT 3 IS NOT A REFUSAL (PR #816 review, finding 1 -- major). It means a gh
  # read failed: a 502, a rate limit, a timeout. Disarming on it took a correct
  # arm off a PR whose spec was closed and paged it "unarmed". So on 3 nothing is
  # written to GitHub: no arm, no disarm. The arm state is read once and reported
  # as it stands, the same as before this gate existed.
  local sg sgrc
  sg="$( python3 "$_PV_LIB_DIR/spec-merge-gate.py" "$pr" --dir "$dir" 2>&1 )" && sgrc=0 || sgrc=$?
  # 2 IS A REFUSAL ONLY WITH THE GATE'S OWN LINE (PR #816 review round 2).
  # python3 also exits 2 for a script it cannot open or a usage error, and that
  # read as a quiet hold: disarmed, logged, nobody paged. Anything else non-zero
  # is "could not tell" below.
  if [ "$sgrc" = "2" ] && [ "${sg#spec-merge-gate: REFUSED}" != "$sg" ]; then
    AUTOMERGE_ARM_HELD=1
    AUTOMERGE_ARM_ERR="$(printf '%s' "${sg:-spec-merge-gate.py refused and printed no reason}" | tr '\n' ' ' | cut -c1-400)"
    automerge_disarm "$pr" "$dir" "$errlog"
    if [ "$AUTOMERGE_DISARM_STATE" = "disarmed" ]; then
      AUTOMERGE_ARM_STATE="unarmed"
    else
      AUTOMERGE_ARM_ERR="$AUTOMERGE_ARM_ERR; and the arm could not be confirmed off (${AUTOMERGE_DISARM_ERR:-gh printed no reason})"
    fi
    return 0
  fi
  if [ "$sgrc" != "0" ]; then
    AUTOMERGE_ARM_ERR="$(printf '%s' "${sg:-spec-merge-gate.py exited $sgrc and printed no reason}" | tr '\n' ' ' | cut -c1-400)"
    if probe="$( cd "$dir" && gh pr view "$pr" --json autoMergeRequest \
                   -q '.autoMergeRequest != null' 2>>"$errlog" )" && [ "$probe" = "true" ]; then
      AUTOMERGE_ARM_STATE="armed"; AUTOMERGE_ARM_ERR=""
    fi
    return 0
  fi
  # THE MERGE-TIME VERSION OWNER RUNS FIRST (ASK-5526). Its push carries the
  # reviewed approval to the replacement head through receipt-carry-approval.sh.
  _pv_plugin_bump_at_arm "$pr" "$dir" "$errlog"
  # It also runs before the already-armed return: a sibling can land after the
  # first arm and make this head's version equal to main's.
  if ! probe="$( cd "$dir" && gh pr view "$pr" --json autoMergeRequest \
                   -q '.autoMergeRequest != null' 2>>"$errlog" )"; then
    probe="unknown"
  fi
  # A MERGE PARENT OUTSIDE THE BASE IS KEPT (ASK-1846). PR #372 (the ASK-537 ours-merge)
  # was squash-armed: the squash dropped the second parent and the branch's 27 commits read
  # unmerged again. Such a PR arms --merge; every other PR arms --squash as before.
  local method="--squash"
  if _pv_outside_merge_parent "$pr" "$dir" >/dev/null; then
    method="--merge"; AUTOMERGE_ARM_METHOD="merge"
  fi
  # An arm that is already set stays, unless it would squash away a merge parent pushed
  # after it was set (PR #1123 round 1): that arm is taken off and set again as --merge.
  # gh's autoMergeRequest carries the method, so a --merge arm is left alone.
  if [ "$probe" = "true" ]; then
    local mm=""
    [ "$method" = "--merge" ] && { mm="$( cd "$dir" && gh pr view "$pr" --json autoMergeRequest \
         -q '.autoMergeRequest.mergeMethod // ""' 2>>"$errlog" )" || mm=""; }
    # Only a READ method other than MERGE is taken off. An unreadable one is "could not
    # tell" and the arm stays (PR #1123 round 2; the PR #816 lesson: a failed read must not
    # take a correct arm off).
    if [ "$method" = "--merge" ] && [ -n "$mm" ] && [ "$mm" != "MERGE" ]; then
      automerge_disarm "$pr" "$dir" "$errlog"
      if [ "$AUTOMERGE_DISARM_STATE" != "disarmed" ]; then
        # Not "armed": that state reads as fine and no caller prints the error beside it.
        AUTOMERGE_ARM_STATE="unknown"; AUTOMERGE_ARM_METHOD="squash"
        AUTOMERGE_ARM_ERR="armed as $mm over a merge parent outside the base, and the disarm did not take (${AUTOMERGE_DISARM_ERR:-gh printed no reason})"
        return 0
      fi
    else
      AUTOMERGE_ARM_STATE="armed"; return 0
    fi
  fi
  # A DRAFT IS HELD, AND THAT IS NOT A gh REFUSAL (ASK-7137). GitHub answers
  # `gh pr merge --auto` on a draft with
  #   GraphQL: Pull request Pull request is a draft (enablePullRequestAutoMerge)
  # and converge paged exactly that as "PR #544 approved but arming auto-merge was
  # refused by gh" (live, ASK-7135, 2026-12-16), which files a fleet alert and sends
  # a reader to gh for a state gh reported correctly.
  #
  # IT HOLDS, IT DOES NOT MARK THE PR READY. Draft is the author's own "not finished"
  # signal, and arming IS merging a few minutes later (automerge_disarm's header), so
  # flipping it ready would land work someone held back. rearm-degraded-approvals.sh
  # already skips a draft for this reason. pr-owner.py re-asks hourly, so the PR arms
  # on its own once a person marks it ready -- the same shape as the spec hold above,
  # which is why this reuses AUTOMERGE_ARM_HELD and adds AUTOMERGE_ARM_DRAFT so the
  # callers can name the right holder.
  #
  # ONLY AN EXPLICIT "true" HOLDS. An unreadable or empty answer is "could not tell"
  # and falls through to the arm attempt exactly as before -- the same three-state
  # discipline the probe above keeps, and for the same reason the PR #816 finding
  # gives: a failed read must never become a hold nobody clears.
  #
  # IT RUNS BELOW THE already-armed SHORT-CIRCUIT, so an armed PR never costs this
  # read and a correct arm can never be reported as held.
  local draft
  if ! draft="$( cd "$dir" && gh pr view "$pr" --json isDraft -q .isDraft 2>>"$errlog" )"; then
    draft=""
  fi
  if [ "$(printf '%s' "$draft" | tr -d '[:space:]')" = "true" ]; then
    AUTOMERGE_ARM_STATE="unarmed"; AUTOMERGE_ARM_HELD=1; AUTOMERGE_ARM_DRAFT=1
    AUTOMERGE_ARM_ERR="PR #$pr is a draft, and GitHub does not auto-merge a draft, so nothing was sent to gh."
    return 0
  fi
  if err="$( cd "$dir" && gh pr merge --auto "$method" "$pr" 2>&1 >/dev/null )"; then
    AUTOMERGE_ARM_STATE="armed"; AUTOMERGE_ARM_NEW=1; return 0
  fi
  AUTOMERGE_ARM_ERR="$(printf '%s' "$err" | tr '\n' ' ' | sed 's/  */ /g; s/ $//' | cut -c1-300)"
  # ASK THE STATE AGAIN before calling it unarmed: an already-armed PR is one of
  # the reasons `gh pr merge --auto` refuses.
  if ! probe="$( cd "$dir" && gh pr view "$pr" --json autoMergeRequest \
                   -q '.autoMergeRequest != null' 2>>"$errlog" )"; then
    probe="unknown"
  fi
  # EMPTY IS "could not tell", as the header promises (PR #429 review nit): gh
  # can exit 0 with no answer, and that is not a reading of "false".
  case "$probe" in
    true)       AUTOMERGE_ARM_STATE="armed"; AUTOMERGE_ARM_ERR="" ;;
    unknown|"") AUTOMERGE_ARM_STATE="unknown" ;;
    *)          AUTOMERGE_ARM_STATE="unarmed" ;;
  esac
  return 0
}

# automerge_disarm <pr> <dir> [errlog]
# THE INVERSE OF automerge_arm, and it exists because arming is UNCONDITIONAL
# (PR #446 review, finding 1 -- major). linear-worker.sh arms at step 5 forty-two
# lines BEFORE it runs the review, on purpose: `--auto` is not "merge now", so
# arming first and letting GitHub hold the PR until every required context is
# green is the whole design. That design has one hole. The required context
# `kipi/reviewer-approved` is posted by the reviewer ITSELF, including by the
# degraded Opus fallback during a codex outage -- so a gate that decides after
# the review "this approval is not independent" (rework_gate exit 50, ASK-2036)
# was deciding about a PR GitHub had already been told to land. Not arming at the
# gate is not enough when something armed it before the gate could see the
# verdict. The arm has to come back off.
#
# SINCE ASK-3832 rework_gate never returns 50, so the worker no longer calls
# this. The arm above does, when it armed what it should not have.
#
# THE SAFE DIRECTION IS TO WRITE, NOT TO SKIP. gh is only skipped when the probe
# says EXPLICITLY false: disabling auto-merge on a PR that does not have it is a
# harmless no-op, while trusting an unreadable probe as "nothing to do" leaves an
# unreviewed PR queued to land. Same three-state discipline as the arm, opposite
# bias, and for the same reason the arm's header gives: an empty probe answer is
# "could not tell", never a reading.
#
# Runs in the CALLER's shell, never inside $( ):
#   AUTOMERGE_DISARM_STATE  disarmed | armed | unknown   ("" when <pr> is empty)
#   AUTOMERGE_DISARM_WAS    1 when the probe found it ARMED before this call
#   AUTOMERGE_DISARM_ERR    gh's own refusal, one line, "" when it disarmed
# STATE="armed" after this call is the state a caller must PAGE on: gh refused and
# GitHub still owns the merge on code no independent reviewer read.
automerge_disarm() {
  local pr="${1:-}" dir="${2:-.}" errlog="${3:-/dev/null}" probe err
  AUTOMERGE_DISARM_STATE="unknown"; AUTOMERGE_DISARM_WAS=0; AUTOMERGE_DISARM_ERR=""
  # `gh pr merge --disable-auto ''` acts on whatever branch the cwd is on, so an
  # empty number is not "disarm nothing", it is "disarm something else".
  [ -n "$pr" ] || { AUTOMERGE_DISARM_STATE=""; return 0; }
  if [ ! -d "$dir" ]; then
    AUTOMERGE_DISARM_ERR="disarm dir '$dir' does not exist, so gh never ran"
    return 0
  fi
  if ! probe="$( cd "$dir" && gh pr view "$pr" --json autoMergeRequest \
                   -q '.autoMergeRequest != null' 2>>"$errlog" )"; then
    probe="unknown"
  fi
  # ONLY an explicit false short-circuits. "unknown" and "" fall through to the
  # write, per the bias stated in the header.
  if [ "$probe" = "false" ]; then
    AUTOMERGE_DISARM_STATE="disarmed"; return 0
  fi
  [ "$probe" = "true" ] && AUTOMERGE_DISARM_WAS=1
  if err="$( cd "$dir" && gh pr merge --disable-auto "$pr" 2>&1 >/dev/null )"; then
    AUTOMERGE_DISARM_STATE="disarmed"; return 0
  fi
  AUTOMERGE_DISARM_ERR="$(printf '%s' "$err" | tr '\n' ' ' | sed 's/  */ /g; s/ $//' | cut -c1-300)"
  # ASK AGAIN before reporting it still armed: "auto-merge is not enabled" is one
  # of the reasons `gh pr merge --disable-auto` refuses, and that refusal means
  # the job is already done.
  if ! probe="$( cd "$dir" && gh pr view "$pr" --json autoMergeRequest \
                   -q '.autoMergeRequest != null' 2>>"$errlog" )"; then
    probe="unknown"
  fi
  case "$probe" in
    false)      AUTOMERGE_DISARM_STATE="disarmed"; AUTOMERGE_DISARM_ERR="" ;;
    true)       AUTOMERGE_DISARM_STATE="armed" ;;
    *)          AUTOMERGE_DISARM_STATE="unknown" ;;
  esac
  return 0
}

# _sha_norm <sha>
# Whitespace-stripped, lower-cased sha for comparison. Hex case and a stray
# newline are not drift. A PREFIX is deliberately NOT treated as a match: both
# sides of the comparison come from GitHub's full 40-char headRefOid, so a short
# sha means something unexpected wrote the record, and reading that as "same
# commit" would be a guess in the never-merge direction's favour.
_sha_norm() { printf '%s' "${1:-}" | tr -d '[:space:]' | tr '[:upper:]' '[:lower:]'; }

# required_red <pr>: the required checks that are red now, or nothing. ci_red.py ($SCRIPT_DIR is the caller's) owns
# what counts as CI. What cannot be read is not red: a build costs more than one more wait (ASK-3829).
required_red() {
  # shellcheck disable=SC2086  # KIPI_GH_REPO_ARGS is a word list by design
  gh pr checks "$1" $KIPI_GH_REPO_ARGS --required --json name,bucket 2>/dev/null |
    python3 -c 'import importlib.util, json, sys
try:
    spec = importlib.util.spec_from_file_location("ci_red", sys.argv[1])
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    rows = json.load(sys.stdin)
    names = [r["name"] for r in rows if mod.any_ci_red({r["name"]: r["bucket"]})]
    if names: print(",".join(names))
except Exception:
    pass' "$SCRIPT_DIR/ci_red.py" 2>/dev/null || true
}

# rework_gate <verdict> [merge-state] [reviewed-head-sha] [current-head-sha] [ignored]
# The deterministic slice of the severity floor: whether another rework round
# is allowed to start. Exit codes, not prose:
#   0  = rework      (REQUEST CHANGES or BLOCK -- the review is the spec)
#   10 = approved    (APPROVE or APPROVE WITH NITS *and it still merges* --
#                     nothing to rework; the PR waits on the founder. Minors
#                     were captured, not wedged.)
#   20 = unreviewed  (no verdict -- with no review there is no spec; refuse and
#                     point at `kipi review <PR#> --post` instead of guessing)
#   30 = conflicted  (approved, but it no longer merges -- a REBASE round, not a
#                     review round. Distinct from 0 so the caller can cap it
#                     separately; see the caller-owned cap note below.)
#   40 = stale       (approving, but at a sha that is no longer the PR's head --
#                     re-review at the new sha. NEVER merge, never auto-approve.)
#   There is no 50 any more. It was "degraded" (ASK-2036) and ASK-3832 removed
#   it: a degraded (Opus fallback) approval is an approval. The 5th argument is
#   accepted and IGNORED. See the degraded section below.
#
# WHY MERGEABILITY IS PART OF THE GATE (ASK-212, sp-71b63e62)
# ----------------------------------------------------------
# A verdict is a statement about a diff at a moment. The merge state is a
# statement about that diff against main NOW, and main moves underneath it. PR
# #11 was approved at 06:08Z; #16 landed at 17:30Z and broke it. Reading the
# verdict alone, both converge and a direct worker run skipped #11 in under two
# seconds and reported "waiting on founder merge only" -- so the loop could not
# dispatch the one thing actually blocking the merge, and a human had to
# diagnose it by hand. An approved PR that does not merge is not done.
#
# ONLY A STATED DIRTY OR BEHIND COUNTS. BLOCKED is a branch-protection state a
# rebase cannot fix, UNSTABLE is a failing non-required check, UNKNOWN is GitHub
# still computing, and empty is gh failing. Treating any of those as a conflict
# would manufacture rebase rounds on healthy PRs every time the API was slow --
# the wrong-refusal failure that would stall every instance's worker at once.
# Fail toward "terminal": a missed conflict costs one human diagnosis, a
# manufactured one costs unbounded model budget on every PR at once.
#
# 30 IS NOT 0, AND THE CAP IS THE CALLER'S (PR #22 round-3 review, finding 4)
# --------------------------------------------------------------------------
# Making APPROVE non-terminal opens an unbounded rework path: an unresolvable
# conflict yields infinite rounds, and every round writes a permanent Linear
# comment on an object that cannot be deleted. So this returns a DISTINCT code
# rather than folding into 0. The caller caps conflict rounds on its own budget,
# separate from the review-round budget -- a PR that has converged on content
# must not lose its review rounds to rebase attempts. The gate answers "is this
# a conflict?"; it does not answer "have we tried enough times?", because the
# round ledger lives with the caller that owns the dispatch.
#
# The ONE-ARGUMENT form keeps its original semantics exactly (no merge state
# supplied reads as "still merges"), because converge.sh calls it that way and a
# silent behaviour change on the short form is a fleet-wide bug.
#
# WHY THE SHA IS PART OF THE GATE (ASK-216, sp-12f99480)
# ------------------------------------------------------
# A verdict record keyed on a PR NUMBER says "this PR was approved", never "this
# CODE was approved". The worker reuses one branch and one PR across rework
# rounds (linear-worker.sh:328), so every push landing after an approval
# inherited that approval silently. Today that is a stale skip; under an
# integrator it is an auto-merge of code no reviewer ever read, on a repo whose
# main fans out fleet-wide through `kipi update`. pr-receipt-gate.py already
# reasons this way with --head-sha; a verdict is the same class of claim.
#
# ABSENT IS NOT DRIFT. Every record written before this change lacks the field,
# so absent falls back to verdict-only and SAYS SO on stdout -- reading
# absent-as-drift would re-review every converged PR on the board at once. Same
# posture when the CURRENT head cannot be read: fail toward terminal, exactly as
# an empty merge state does above. A manufactured re-review round costs the
# whole fleet at once; a missed one costs a single human diagnosis.
#
# DRIFT OUTRANKS THE MERGE STATE. When both fire, the sha wins: a rebase round
# dispatched on a diff nobody reviewed is the same unreviewed-code path wearing
# a rebase coat. Re-review first; the fresh record then decides.
#
# 40 IS NOT 10 AND NOT 30. Callers passing 1 or 2 arguments (converge.sh,
# linear-worker.sh -- neither touched by this issue) can never see it, and a
# caller that does not know 40 falls out of its if-chain into the rework path,
# which is the safe direction: not terminal, never a merge.
#
# WHY DEGRADED IS NOT PART OF THE GATE (ASK-3832, RULE-2026-11-06-C)
# -------------------------------------------------------------------
# ASK-2036 made it part of the gate: a fallback APPROVE returned 50, and the
# worker took auto-merge OFF and skipped the issue until "codex answers". It
# named its own cost -- "during a long codex outage approved PRs accumulate
# unmerged" -- and then nothing ever re-ran the review on a degraded record.
# Codex ran out of credits on 2026-09-16, and gate 50 parked 39 degraded
# approvals through 2026-10-23 while the memory note said the fallback works.
#
# The founder ruled the other way, twice: 2026-09-23 "you dont need codex
# credits, you can use opus as a fallback", and RULE-2026-11-06-C "A degraded
# (Opus) approval is an approval: gate 50 is removed." The cost of that ruling,
# stated: a fallback approval is Claude reviewing Claude's code. That is the
# same posture as every scheduled review since #319 set both engine defaults to
# claude (486 of 547 records since 2026-09-16), and picking a different
# reviewer is the resolver's job (ASK-3831), not a merge gate's.
#
# THE 5TH ARGUMENT STAYS ACCEPTED AND UNREAD. converge.sh passes it and is not
# part of ASK-3832; a positional the function ignores costs nothing, while
# dropping the slot would make that call site look like it still means
# something. test-degraded-approval-gate.sh case 5 sweeps every input and
# proves no call returns 50, which is what makes converge's old branch dead.
rework_gate() {
  local verdict="${1:-}" merge_state="${2:-}" reviewed_sha="${3:-}" current_sha="${4:-}"
  case "$verdict" in
    "REQUEST CHANGES"|"BLOCK")            return 0 ;;
    "APPROVE"|"APPROVE WITH NITS")
      # Silent unless a caller actually asked for the sha check, so the short
      # forms stay byte-identical and no line is printed on every worker run.
      if [ -n "$reviewed_sha" ] || [ -n "$current_sha" ]; then
        if [ -z "$reviewed_sha" ]; then
          echo "  NOTE: no head_sha in this verdict record (written before ASK-216) -- cannot tell an approval from one inherited by a later push; falling back to verdict-only"
        elif [ -z "$current_sha" ]; then
          echo "  NOTE: could not read the PR's current head_sha; not manufacturing a re-review round on an unreadable head"
        elif [ "$(_sha_norm "$reviewed_sha")" != "$(_sha_norm "$current_sha")" ]; then
          return 40
        fi
      fi
      case "$merge_state" in
        "DIRTY"|"BEHIND")                 return 30 ;;
        *)                                return 10 ;;
      esac ;;
    *)                                    return 20 ;;
  esac
}

# extract_minor_findings <review-file>
# Prints the `minor|claim|file:line` lines from the review's FINDINGS block
# (the machine-readable block the reviewer prompt requires after the verdict).
# Soft by design: an LLM that ignores the format yields zero lines, and the
# caller logs the zero -- capture can miss, it must never invent.
extract_minor_findings() {
  local f="$1"
  [ -s "$f" ] || return 0
  findings_block "$f" | grep -E '^minor\|' || true
}

# THE ROW SHAPE, and the one rule every reader below shares (ASK-2422).
#
# A findings row is `severity|claim|file:line` with an OPTIONAL trailing mark.
# The claim is the only free-text field, so it is the only field that can hold a
# literal `|` -- and when it does, every positional field shifts right.
#
# SCAR, round 1 of this very issue: the first version read the mark off field 4.
# A reviewer writing `major|the fallback swallows rc=2 | rc=3|a.sh:40|nonblocking`
# put the mark on $5, field 4 held the location, the row read as blocking, and the
# PR the reviewer had explicitly released wedged anyway -- silently, because the
# row still looked well-formed. The fix is to anchor on the END of the row, which
# does not move: the mark is the LAST field, and only when the row has at least 4
# of them, so a row whose LOCATION is the word `nonblocking` releases nothing.
#
# This awk fragment is the single owner of that rule. Every reader interpolates it
# rather than restating the comparison, so the three call sites cannot drift.
_NB_MARK_AWK='function nb(  m) { m = $NF; gsub(/[ \t\r]/, "", m); return (NF >= 4 && m == "nonblocking") }'

# _blocking_majors (stdin: a findings block)
# The major rows that gate: every `major|claim|loc` row EXCEPT one carrying the mark.
#
# WHY THE MARK EXISTS (ASK-2422). A report-only gate PR took 4 review rounds, and
# round 4's only major was one the reviewer itself called "not a blocker"; the next
# PR's round 3 said the same words about its major. The ladder read `^major|` and
# nothing else, so a reviewer had no way to put that judgment in the block, and its
# own prose could not move the verdict. The mark is for a major the reviewer judges
# safe to merge and fix after, including one that only bites in code the PR states
# is report-only or dry-run. A blocker never reads the mark: real blockers block.
#
# EXACT FIELD, NOT A SUBSTRING. A location like `nonblocking.py:3` or a claim that
# mentions the word must not release a gate; only the trailing field does.
_blocking_majors() {
  awk -F'|' "$_NB_MARK_AWK"' /^major[|]/ { if (!nb()) print }'
}

# extract_followup_findings <review-file>
# What a terminal APPROVE WITH NITS leaves behind to fix: the minors, plus every
# major the reviewer marked `nonblocking`. A released major is still a real defect;
# it is listed with the minors so it reaches the run log, never dropped (ASK-2422).
extract_followup_findings() {
  local f="$1" block
  [ -s "$f" ] || return 0
  block="$(findings_block "$f")"
  [ -n "$block" ] || return 0
  printf '%s\n' "$block" | awk -F'|' "$_NB_MARK_AWK"'
    /^minor[|]/ { print; next }
    /^major[|]/ { if (nb()) print }'
}

# fix_in_pr_rows <review-file> <pr-files-list> <this-round> <max-rounds>
# The nonblocking majors that go back as REWORK instead of out to the ledger.
#
# WHY (ASK-6627, sp-5547e18c). A nonblocking major was released to a spillover
# row + Linear ticket even when the file it names is IN THE PR'S OWN DIFF and
# rounds remained. Measured 2026-12-08: four PRs filed such rows in one day,
# each a ticket the founder then had to close ("not have more spillovers because
# then we're wasting our time just creating more tickets"). The fix belongs in
# the PR that owns the line, while the author still has the context.
#
# THE LAST ROUND REROUTES TOO (ASK-6892, founder 2026-12-11: "no new PR for
# something that can be fixed now"). It used to file on the final round, and that
# row was the follow-up ticket the rule forbids. Now an in-diff major on the last
# round blocks; the round cap then ends the loop with an RCA, never a ticket.
#
# A row whose location names a file outside the diff, or has no readable path,
# is NOT rerouted: the author cannot fix code the PR does not touch.
fix_in_pr_rows() {
  local f="$1" files="$2" round="$3" max="$4" row loc
  case "$round" in ''|*[!0-9]*) return 0 ;; esac
  case "$max" in ''|*[!0-9]*) return 0 ;; esac
  [ -s "$f" ] && [ -s "$files" ] || return 0
  while IFS= read -r row; do
    [ -n "$row" ] || continue
    case "$row" in major\|*) ;; *) continue ;; esac
    loc="$(findings_row_parts "$row" | sed -n 3p)"
    loc="${loc//\`/}"; loc="${loc# }"; loc="${loc%%:*}"; loc="${loc#./}"
    [ -n "$loc" ] || continue
    if grep -Fxq -- "$loc" "$files"; then printf '%s\n' "$row"; fi
  done <<EOF
$(extract_followup_findings "$f")
EOF
}

# fix_in_pr_apply <review-file> <pr-files-list> <this-round> <max-rounds> <verdict>
# Prints the verdict to use. On a reroute it ALSO rewrites the review file, so every reader
# of it (the PR comment, the Linear findings block, the rework agent's spec) sees the same
# thing the gate does (PR #1041 review, major 1): each rerouted row loses its trailing
# `nonblocking` mark and the review gains a line saying why. Without that the rework agent
# was told by the review prose that the finding does not block, while the gate said it does.
# The verdict is only ever moved from APPROVE WITH NITS to REQUEST CHANGES, never the other way.
fix_in_pr_apply() {
  local f="$1" files="$2" round="$3" max="$4" verdict="$5" rows tmp
  if [ "$verdict" != "APPROVE WITH NITS" ]; then printf '%s\n' "$verdict"; return 0; fi
  rows="$(fix_in_pr_rows "$f" "$files" "$round" "$max")"
  if [ -z "$rows" ]; then printf '%s\n' "$verdict"; return 0; fi
  # A failed rewrite falls back to the OLD behaviour (the row files), so it says so (PR #1041 round 2).
  tmp="$(mktemp "${f}.fip.XXXXXX")" || { echo "  WARN: fix-in-PR could not write beside $f; the reroute is skipped and the row will file" >&2; printf '%s\n' "$verdict"; return 0; }
  printf '%s\n' "$rows" | awk -F'\n' '
    NR == FNR { want[$0] = 1; next }
    ($0 in want) { sub(/[|][^|]*$/, "") }   # a wanted row ends in the mark by construction (extract_followup_findings)
    { print }' - "$f" > "$tmp" && mv "$tmp" "$f" || { rm -f "$tmp"; echo "  WARN: fix-in-PR could not rewrite $f; the reroute is skipped and the row will file" >&2; printf '%s\n' "$verdict"; return 0; }
  {
    printf '\nFIX-IN-PR (ASK-6627): %s finding(s) above name a file this PR changes (round %s of %s),\n' \
      "$(printf '%s\n' "$rows" | grep -c .)" "$round" "$max"
    printf 'so they are BLOCKING for this round: fix them in this PR. The verdict is REQUEST CHANGES and nothing is filed.\n'
  } >> "$f"
  printf '%s\n' "$rows" | sed 's/^/    rework: /' >&2
  printf 'REQUEST CHANGES\n'
}

# later_round_drop_rows <review-file> <delta-diff-or-empty> [<earlier-review-file>...]
# The later-round rows the CODE drops, one per line as `row<TAB>reason`. Empty on round 1.
#
# WHY IN CODE (ASK-6756). The ASK-6627 replay (rca-ask6627-prs-never-converge-2026-12-09.md,
# addendum 2026-12-10) failed its 3-pass cap: each prompt edit that restored a missed major
# widened the scope again, and 43 of 197 later-round findings (22%) sat on lines outside the
# delta although the delta prompt said not to. Scope and closure have a fixed answer, so the
# parser applies them and the prompt keeps only the judgment.
#
# Two rules, applied to the current FINDINGS block (findings_block, the one reader):
#   1. CLOSED. An earlier round's row that the LAST earlier round did not raise again was
#      closed by that round's reviewer: it is told to mark each earlier finding FIXED or
#      STILL LIVE and to treat an answered citation as settled, and a STILL LIVE finding is
#      re-raised in its block. A current row that matches a closed row reopens it: dropped.
#      Hole, said here so nobody leans on it: an author's written rejection is not read; it
#      counts only once a reviewer stopped raising the finding.
#   2. NO DELTA LINE (delta rounds only, i.e. a diff is given). A row none of whose
#      file:line locations falls inside a hunk of the delta diff is dropped, UNLESS it matches
#      a row of the last earlier round: that is the STILL LIVE re-raise the delta prompt asks
#      for, and its line is in code the delta did not touch by definition.
# A match is the same file and the claims' word sets overlapping by at least half (Jaccard,
# words of 3+ letters, a few fillers removed). Measured on PR #1067: one nit reworded across
# 4 rounds scored 0.83; two different minors on the same file scored under 0.3.
later_round_drop_rows() {
  local f="$1" diff="${2:-}"; shift 2 2>/dev/null || shift $#
  [ -s "$f" ] || return 0
  [ "$#" -gt 0 ] || return 0
  local cur prior="" p
  cur="$(findings_block "$f")"
  [ -n "$cur" ] || return 0
  for p in "$@"; do
    [ "$p" = "$f" ] && continue
    prior="$prior$(findings_block "$p")"$'\n\x1e\n'
  done
  # ONE IMPLEMENTATION (ASK-6627). The scope and closure logic is plugins/prd-os/scripts/
  # review_discipline.py, the same code /prd-review and /issue-review call, so the three
  # reviewers cannot drift. It was a heredoc here. A missing module drops NOTHING and says
  # so: the rows stay and gate as before, never a silent approval.
  local mod="$_PV_LIB_DIR/../../../plugins/prd-os/scripts/review_discipline.py"
  if [ ! -f "$mod" ]; then
    echo "  WARN: later-round scope: $mod is missing, so no row is dropped" >&2
    return 0
  fi
  if [ "${KIPI_REVIEW_END_LINE:-1}" = "0" ]; then
    KIPI_LRD_CUR="$cur" KIPI_LRD_PRIOR="$prior" python3 -I "$mod" "$diff"; return
  fi
  # ASK-3829 S3: the end line admits a new repair finding only with changed-line evidence.
  # A blocker is not exempt here. Missing lines and unreadable input still fail toward keeping.
  if KIPI_LRD_CUR="$cur" KIPI_LRD_PRIOR="$prior" python3 -I - "$mod" "$diff" "$f" "$@" <<'PY'
import importlib.util, os, re, sys
spec = importlib.util.spec_from_file_location("review_discipline", sys.argv[1])
mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
diff, review = sys.argv[2:4]; text = None
raw_blocks = os.environ.get("KIPI_LRD_PRIOR", "").split("\n\x1e\n")
blocks = [mod.parse_block_rows(b) for b in raw_blocks if b.strip()]
if not blocks: sys.exit(0)
if diff:
    try: text = open(diff, encoding="utf-8", errors="replace").read()
    except OSError:
        print("  WARN: later-round scope: the delta diff is unreadable, so no row is dropped for scope", file=sys.stderr)
if text is not None and not mod.read_delta(text)[1]: text = None  # an empty diff names no changed line
cur = mod.parse_block_rows(os.environ.get("KIPI_LRD_CUR", ""))
tagged = [(("major" if r[0].startswith("blocker|") else r[0].split("|", 1)[0]) + "|" + str(i), r[1], r[2]) for i, r in enumerate(cur)]
def why_of(prior): return {int(r[0].split("|")[1]): why for r, why in mod.drop_rows(tagged, prior, text)}
last = blocks[-1]; reasons = why_of(blocks)
# A closed fault that the repair brings back on a changed line blocks, so closure alone does not
# move a blocker or major. Without changed lines it cannot be told: a blocker stays, as before.
placed = why_of([last]) if text is not None else reasons
open_files = {p for o in last for p, _, _ in mod.locs(o[2])}
prose = re.sub(r"(?ms)^FINDINGS:.*?^END FINDINGS[ \t]*$", "", open(review, encoding="utf-8", errors="replace").read())
names = "python3|python|bash|sh|zsh|git|grep|rg|node|npm|npx|pytest|sed|awk|jq|gh|cd|printf|echo|cat|ls|find|make"
start = re.compile(r"^(?:[A-Za-z_][A-Za-z0-9_]*=\S+[ \t]+)*(?:" + names + r") ")
def command(line):
    s = line.lstrip(); return s.startswith(("```", "~~~", "$ ")) or start.match(s) or any(start.match(x) for x in re.findall(r"`([^`\n]*)`", line))
shown = any(command(line) for line in prose.splitlines()); out = []
for i, r in enumerate(cur):
    sev = r[0].split("|", 1)[0]; high = sev in ("blocker", "major")
    lined = any(a is not None for _, a, _ in mod.locs(r[2]))
    if high and (not lined or (sev == "blocker" and text is None)): continue
    why = (placed if high else reasons).get(i)
    if why: out.append(r[0] + "\t" + why); continue
    if not (high and lined and text is not None and not shown): continue
    if mod._files(r[2], "") & open_files or any(mod._same(r, o, "") for o in last): continue
    out.append(r[0] + "\tnames a changed line but the review shows no command")
# A follow-up of an earlier round, said in other words, is not a second ticket (PR #1810 round 1).
old = [m for p in sys.argv[4:] if p != review and os.path.isfile(p)
       for m in re.findall(r"(?m)^    follow-up \([^)]*\): (.*)$", open(p, encoding="utf-8", errors="replace").read())]
old = mod.parse_block_rows("\n".join(old))
for line in out:
    row, why = line.rsplit("\t", 1)
    known = any(mod._same(mod.parse_block_rows(row)[0], o, "") for o in old)
    print(row + "\t" + ("already filed, " if known else "") + why)
PY
  then
    return 0
  fi
  echo "  WARN: repair-read end line failed, so no row is dropped" >&2
}

# review_followup_file <severity> <claim> <location>
# Files one repair-read spillover (ASK-3829 S3). A run without --post files nothing but does write
# a verdict record, and a later --post reuses it: so there the row stays and blocks (PR #1810
# round 1, a blocker went green with no ticket). A replay writes no record and shows the result.
review_followup_file() {
  local sev="$1" claim="$2" loc="$3" pr="${PR:-}" arg
  if [ "${POST:-0}" != "1" ] && [ "${REPLAY:-0}" != "1" ]; then echo "    not filed without --post, so it blocks" >&2; return 1; fi
  [ "${POST:-0}" = "1" ] || { printf '    WOULD FILE (dry run): spillover add --severity %s -- %s (%s)\n' "$sev" "$claim" "$loc" >&2; return 0; }
  local -a sha_args=(); while IFS= read -r arg; do sha_args+=("$arg"); done < <(reviewed_sha_args "${SKEL:-}" "${HEAD_SHA:-}")
  # Bash 3.2 can read an empty array as unset under set -u; the + guard keeps it empty.
  ( cd "${SKEL:-}" && python3 "${SKEL:-}/plugins/prd-os/scripts/prd_runner.py" spillover add --source "${ISSUE:-PR-$pr}" --severity "$sev" ${sha_args[@]+"${sha_args[@]}"} --desc "PR #$pr review, follow-up of a repair read: $claim ($loc)" ) </dev/null >&2
}

# later_round_drop_apply <review-file> <delta-diff-or-empty> [<earlier-review-file>...]
# Removes the rows later_round_drop_rows names from the review and appends a section that
# names each one and why, so the drop is printed IN the review a human reads (ASK-6756).
# Prints the number dropped (0 when nothing is). A failed rewrite drops nothing and says so:
# the rows stay and gate as before, which is the old behaviour, never a silent approval.
# With the end line on, a blocking drop is filed first. A failed filing stays in the block.
later_round_drop_apply() {
  local f="$1" drops tmp n row reason sev claim loc nb special arg ordinary="" follow=""
  local -a parts=()
  drops="$(later_round_drop_rows "$@")"
  if [ -z "$drops" ]; then printf '0\n'; return 0; fi
  if [ "${KIPI_REVIEW_END_LINE:-1}" != "0" ]; then
    while IFS=$'\t' read -r row reason; do
      parts=(); while IFS= read -r arg; do parts+=("$arg"); done < <(findings_row_parts "$row")
      sev="${parts[0]}"; claim="${parts[1]}"; loc="${parts[2]}"; special=0
      case "$(printf '%s' "$claim" | tr -d ' ' | tr '[:upper:]' '[:lower:]')" in '[security]'*|'[data-loss]'*) special=1 ;; esac
      nb="$(printf '%s\n' "$row" | awk -F'|' "$_NB_MARK_AWK"'{ print nb() ? 1 : 0 }')"
      if { [ "$sev" = "blocker" ] || [ "$sev" = "major" ]; } && { [ "$nb" = "0" ] || [ "$special" = "1" ]; }; then
        # "already filed" is written by later_round_drop_rows from the earlier review files.
        if [ "${reason#already filed, }" != "$reason" ] || review_followup_file "$sev" "$claim" "$loc"; then
          follow="$follow$row"$'\t'"$reason"$'\n'; continue
        fi
        echo "  WARN: follow-up filing failed; keeping $row in the findings block" >&2; continue
      fi
      ordinary="$ordinary$row"$'\t'"$reason"$'\n'
    done <<< "$drops"
    drops="${ordinary}${follow}"; drops="${drops%$'\n'}"
    if [ -z "$drops" ]; then printf '0\n'; return 0; fi
  else ordinary="$drops"$'\n'
  fi
  tmp="$(mktemp "${f}.lrd.XXXXXX")" || { echo "  WARN: later-round scope could not write beside $f; nothing dropped" >&2; printf '0\n'; return 0; }
  printf '%s\n' "$drops" | awk -F'\t' '
    NR == FNR { drop[$1] = 1; next }
    ($0 in drop) { next }
    { print }' - "$f" > "$tmp" && cat "$tmp" > "$f" && rm -f "$tmp" || { rm -f "$tmp"; echo "  WARN: later-round scope could not rewrite $f; nothing dropped" >&2; printf '0\n'; return 0; }
  n="$(printf '%s\n' "$drops" | grep -c .)"
  if [ -n "$ordinary" ]; then
    local on="$(printf '%s' "$ordinary" | grep -c .)"
    {
      printf '\nDROPPED BY THE PARSER (ASK-6756): %s finding(s) removed before the verdict.\n' "$on"
      printf 'A later round reviews only the delta and never reopens a finding an earlier round closed.\n'
      printf '%s' "$ordinary" | awk -F'\t' '{ print "    dropped (" $2 "): " $1 }'
    } >> "$f"
  fi
  if [ -n "$follow" ]; then
    local fn="$(printf '%s' "$follow" | grep -c .)" verb="filed"
    [ "${POST:-0}" = "1" ] || verb="would be filed"
    {
      printf '\nFOLLOW-UPS OF A REPAIR READ (ASK-3829): %s finding(s) %s in the PRD OS list, once each, not blocking.\n' "$fn" "$verb"
      printf 'A repair read is held by an earlier finding still live, or by a changed line with a command that shows the fault.\n'
      printf '%s' "$follow" | awk -F'\t' '{ print "    follow-up (" $2 "): " $1 }'
    } >> "$f"
  fi
  printf '%s\n' "$drops" | awk -F'\t' '{ print "    scope drop (" $2 "): " $1 }' >&2
  printf '%s\n' "$n"
}

# review_before <review-file> <pr> <stamp>: the file is a round written before <stamp>.
# The name is <owner>_<repo>__pr-<n>-<stamp>.md. A cut at "-pr-<n>-" never matched it, so a
# replay saw no earlier round at all (found in the live proof of ASK-3829 S3).
review_before() {
  local s; s="$(basename "$1" .md)"; s="${s##*pr-$2-}"
  [ -n "$3" ] && [[ "$s" < "$3" ]]
}

# end_line_counts <review-file>
# Counts the live gate and the follow-ups from only the latest repair-read section.
end_line_counts() {
  local f="$1" block n m
  block="$(findings_block "$f")"
  n="$(printf '%s\n' "$block" | awk -F'|' "$_NB_MARK_AWK"'/^blocker[|]/{n++} /^major[|]/{if (!nb()) n++} END{print n+0}')"
  m="$(awk '/^FOLLOW-UPS OF A REPAIR READ/{m=0;seen=1;next} seen && /^    follow-up \(/{m++} END{print m+0}' "$f")"
  printf 'blocked=%s follow-up=%s\n' "$n" "$m"
}

# approval_carry_paths <repo> <base-ref> <approved-sha> <head-sha>
# Prints `carry` when the PR's own diff at <head-sha> is the same as its diff at
# <approved-sha>, else `no: <reason>`. Pure git, no network.
#
# WHY THIS SHAPE (ASK-6902). ASK-6785 carried an approval over any push that only edited
# files the approved PR already had. Covered files are not reviewed lines: on #1101, #1102
# and #1103 (2026-12-11) a post-APPROVE fix commit got kipi/reviewer-approved=success with
# no model call, against iteration-speed rule 11 (every later round reads the delta). So the
# only push that carries now is one that leaves the PR's own change untouched: an
# update-branch merge of the base, or an empty commit. Anything that edits, adds or removes
# a line of the PR falls through to the delta review (--base <last reviewed sha>), and at
# the cap to cap-ladder.py.
#
# "The PR's own diff" = git diff --full-index of merge-base(<base-ref>, sha) to sha. A merge
# of main that touched a PR file carries when the merge commit is exactly what git makes of its
# parents and the PR's own change is the same without index hashes and hunk line numbers
# (ASK-3829 S4). PR 1819, 2026-12-28: main added a line higher up in a shared file, only an
# index line and one hunk number moved, and the approval was dropped with no round left. The
# merge is made again because a line moved to another place with the same context gives the same
# diff text. A stale <base-ref> after an update-branch merge leaves main's commits inside the
# head's diff, so it refuses too: the safe side.
# Refused, each with its reason:
#   - <approved-sha> is not an ancestor of <head-sha> (rebase, force-push)
#   - a merge base is unknown, or a diff cannot be read
#   - the approved head's PR diff is empty (nothing was approved to carry)
#   - the PR's own diff changed between the two heads
# ONE CHANGE OF THE PR'S DIFF CARRIES (ASK-4947): the commit in which `issue_runner.py close`
# closes the work order. The close needs the approval, so it always lands after it, and it cost
# PR 1503 and PR 1573 a round with nothing to read. order-close-delta.py proves from the diff that
# the push holds that and no other line; without the script, or on any other answer, no carry.
# A PUSH WITH MERGES IN IT IS JUDGED MERGE BY MERGE. Read, main taken in, closed: over the whole
# range main's own files looked like part of the close, and PR 1667 paid a round (2026-12-24).
# Every merge and every stretch between two merges must carry by itself, by the rules above, so
# a conflict resolved by hand or one more line in a merge commit is still read.
# TWO ORDERS CLOSE ONE AFTER THE OTHER: PR 1702 held two, each close carried from the commit before
# it, and both together were "not part of a close" (2026-12-24). So, last, commit by commit.
approval_carry_paths() {
  local repo="$1" base="$2" at="$3" head="$4" why step first
  why="$(_approval_carry_step "$@")"
  if [ "$why" != "carry" ]; then
    # Each merge as two steps: up to its first parent, then the merge itself.
    for step in $(git -C "$repo" rev-list --first-parent --merges --reverse --parents "$at..$head" 2>/dev/null | awk '{print $2; print $1}') "$head"; do
      why="$(_approval_carry_step "$repo" "$base" "$at" "$step")"
      [ "$why" = "carry" ] || break
      at="$step"
    done
  fi
  if [ "$why" != "carry" ]; then
    first="$why"; at="$3"
    for step in $(git -C "$repo" rev-list --first-parent --reverse "$at..$head" 2>/dev/null); do
      why="$(_approval_carry_step "$repo" "$base" "$at" "$step")"
      [ "$why" = "carry" ] || { why="$first"; break; }
      at="$step"
    done
  fi
  echo "$why"
}

# _own_change: the diff on stdin without blob hashes and hunk line numbers. A file mode on the index
# line stays, so a mode change still differs. ^ keeps both patterns off added, removed and context lines.
_own_change() {
  LC_ALL=C sed -E -e 's/^index [0-9a-f]{40,}\.\.[0-9a-f]{40,}/index/' \
    -e 's/^@@ -[0-9]+(,[0-9]+)? [+][0-9]+(,[0-9]+)? @@/@@ -\1 +\2 @@/'
}

# _same_own_change <repo> <base> <approved> <head> <approved-diff> <head-diff>
# True only for one clean merge of the base on top of the approved commit that leaves the PR's own
# change the same. Every git or sed failure is a no.
_same_own_change() {
  local repo="$1" base="$2" approved="$3" head="$4" d_a="$5" d_h="$6" parents made tree
  approved="$(git -C "$repo" rev-parse --verify "${approved}^{commit}" 2>/dev/null)" || return 1
  parents="$(git -C "$repo" rev-list --parents -n 1 "$head" 2>/dev/null)" || return 1
  # shellcheck disable=SC2086
  set -- $parents
  [ "$#" -eq 3 ] && [ "$2" = "$approved" ] || return 1
  git -C "$repo" merge-base --is-ancestor "$3" "$base" 2>/dev/null || return 1
  made="$(git -C "$repo" merge-tree --write-tree "$2" "$3" 2>/dev/null)" || return 1
  tree="$(git -C "$repo" rev-parse --verify "$1^{tree}" 2>/dev/null)" || return 1
  [ -n "$made" ] && [ "$made" = "$tree" ] || return 1
  # A binary patch has no context lines, so its hashes are the only sign of what it was made on.
  case $'\n'"$d_a"$'\n'"$d_h" in *$'\nGIT binary patch'*) return 1 ;; esac
  d_a="$(_own_change <<<"$d_a")" && d_h="$(_own_change <<<"$d_h")" || return 1
  [ -n "$d_a" ] && [ "$d_a" = "$d_h" ]
}

_approval_carry_step() {
  local repo="$1" base="$2" approved="$3" head="$4" mb_a mb_h d_a d_h close
  [ -n "$repo" ] && [ -n "$base" ] && [ -n "$approved" ] && [ -n "$head" ] || { echo "no: missing input"; return 0; }
  # A missing object is said as missing, not as a rebase (PR #1082 review, minor).
  git -C "$repo" cat-file -e "${head}^{commit}" 2>/dev/null || { echo "no: ${head:0:12} is not in $repo"; return 0; }
  git -C "$repo" cat-file -e "${approved}^{commit}" 2>/dev/null || { echo "no: ${approved:0:12} is not in $repo"; return 0; }
  git -C "$repo" merge-base --is-ancestor "$approved" "$head" 2>/dev/null || { echo "no: ${approved:0:12} is not an ancestor of ${head:0:12}"; return 0; }
  mb_a="$(git -C "$repo" merge-base "$base" "$approved" 2>/dev/null)" || mb_a=""
  mb_h="$(git -C "$repo" merge-base "$base" "$head" 2>/dev/null)" || mb_h=""
  [ -n "$mb_a" ] && [ -n "$mb_h" ] || { echo "no: a merge base with $base is unknown"; return 0; }
  d_a="$(git -C "$repo" diff --full-index --binary --no-renames "$mb_a" "$approved" 2>/dev/null)" || { echo "no: cannot read the approved PR diff"; return 0; }
  d_h="$(git -C "$repo" diff --full-index --binary --no-renames "$mb_h" "$head" 2>/dev/null)" || { echo "no: cannot read the PR diff at ${head:0:12}"; return 0; }
  [ -n "$d_a" ] || { echo "no: the approved head has an empty PR diff"; return 0; }
  if [ "$d_a" != "$d_h" ]; then
    if _same_own_change "$repo" "$base" "$approved" "$head" "$d_a" "$d_h"; then echo "carry"; return 0; fi
    close="$(python3 "$_PV_LIB_DIR/order-close-delta.py" "$repo" "$approved" "$head" 2>/dev/null)" || close=""
    case "$close" in
      "order-close "*) ;;
      *) echo "no: the push changes the PR's own diff, so a delta review reads it (${close:-order-close-delta.py gave no answer})"; return 0 ;;
    esac
  fi
  echo "carry"
}

# approval_confirm_paths <repo> <base-ref> <approved-sha> <head-sha>
# Prints `confirm` or `no: <reason>`. Decides whether a PR AT THE ROUND CAP whose last
# usable verdict approved an earlier head gets ONE delta-only review of approved..head
# instead of the cap-ladder hand-off (ASK-7788).
#
# WHY THIS SHAPE. ASK-6902 stopped carrying an approval over a fix commit because no model
# read it, and rule 11 says every later round reads the delta. But at the cap that left a
# real post-approval fix with no end state: no round left to read it, so cap-ladder closed a
# PR that was already approved. This does not carry anything. It grants one more READ, of
# the delta only, and only for a push that stays inside what the approved review saw:
#   - <approved-sha> is an ancestor of <head-sha>, and the merge base with <base-ref> did not
#     move (a base merge in the range makes the delta another PR's code: the cap stands)
#   - the delta is non-empty and only MODIFIES files the approved PR diff already had: no
#     add, delete, rename or copy
#   - no delta path is under .claude/, .github/ (workflows), a hooks/ dir, or names a
#     destructive-op script: those always go the full way, never a cap extension
approval_confirm_paths() {
  local repo="$1" base="$2" approved="$3" head="$4" mb_a mb_h ns pr_files st p
  [ -n "$repo" ] && [ -n "$base" ] && [ -n "$approved" ] && [ -n "$head" ] || { echo "no: missing input"; return 0; }
  git -C "$repo" cat-file -e "${head}^{commit}" 2>/dev/null || { echo "no: ${head:0:12} is not in $repo"; return 0; }
  git -C "$repo" cat-file -e "${approved}^{commit}" 2>/dev/null || { echo "no: ${approved:0:12} is not in $repo"; return 0; }
  git -C "$repo" merge-base --is-ancestor "$approved" "$head" 2>/dev/null || { echo "no: ${approved:0:12} is not an ancestor of ${head:0:12}"; return 0; }
  mb_a="$(git -C "$repo" merge-base "$base" "$approved" 2>/dev/null)" || mb_a=""
  mb_h="$(git -C "$repo" merge-base "$base" "$head" 2>/dev/null)" || mb_h=""
  [ -n "$mb_a" ] && [ -n "$mb_h" ] || { echo "no: a merge base with $base is unknown"; return 0; }
  [ "$mb_a" = "$mb_h" ] || { echo "no: the range crosses a merge of the base branch"; return 0; }
  pr_files="$(git -C "$repo" diff --name-only --no-renames "$mb_a" "$approved" 2>/dev/null)" || { echo "no: cannot read the approved PR files"; return 0; }
  ns="$(git -C "$repo" diff --name-status --no-renames "$approved" "$head" 2>/dev/null)" || { echo "no: cannot read the delta"; return 0; }
  [ -n "$ns" ] || { echo "no: the delta is empty"; return 0; }
  while IFS=$'\t' read -r st p; do
    [ "$st" = "M" ] || { echo "no: the delta does not only modify files ($st $p)"; return 0; }
    grep -qxF -- "$p" <<<"$pr_files" || { echo "no: $p is outside the approved PR files"; return 0; }
    case "/$p" in
      */.claude/*|/.github/*|*/hooks/*|*destructive*) echo "no: $p is a protected path, which always re-reviews in full"; return 0 ;;
    esac
  done <<<"$ns"
  echo "confirm"
}

# approval_carry_live <status-repo> <context> <approved-sha> <head-sha>
# The GitHub half of the carry (ASK-6785): prints `carry` or `no: <reason>`. Any read that
# fails is a `no`: an unknown state never carries an approval.
#   - <context> on <approved-sha> is `success` LIVE on GitHub, not only in the local record
#   - <head-sha> has no REVIEWER verdict in <context> yet: a head a reviewer already judged
#     is never overwritten, in either direction. The floor's red is not a verdict: CI's
#     reviewer-floor.sh posts it on every new head within seconds of the push, so treating
#     it as one would refuse every carry (the same exception receipt-carry-approval.sh makes).
#   - no other status or any check run on <head-sha> is red (failure, error, cancelled, timed
#     out). Every check counts, not only required ones: stricter is the safe side here.
APPROVAL_CARRY_FLOOR_DESC="no reviewer verdict at this head (floor: absent is not approved)"
approval_carry_live() {
  local repo="$1" ctx="$2" approved="$3" head="$4" a_state h_all h_states h_runs
  a_state="$(gh api "repos/$repo/commits/$approved/status" --jq ".statuses[] | select(.context==\"$ctx\") | .state" 2>/dev/null)" \
    || { echo "no: cannot read the status of ${approved:0:12}"; return 0; }
  [ "$(printf '%s\n' "$a_state" | head -1)" = "success" ] || { echo "no: $ctx on ${approved:0:12} is '${a_state:-absent}', not success"; return 0; }
  # EVERY status ever posted in the context, not the combined newest-per-context view
  # (PR #1082 review, major 2): a reviewer verdict that a racing floor post buried is still
  # a verdict, and the combined view would hide it under the floor's red.
  h_all="$(gh api "repos/$repo/commits/$head/statuses?per_page=100" --jq ".[] | select(.context==\"$ctx\") | \"d:\" + (.description // \"\")" 2>/dev/null)" \
    || { echo "no: cannot read the status history of ${head:0:12}"; return 0; }
  # One `d:<description>` line per status, so an EMPTY description is still a status and still
  # a verdict, as in reviewer-floor.sh and receipt-carry-approval.sh (PR #1082 round 2, minor).
  if printf '%s\n' "$h_all" | awk -v fd="d:$APPROVAL_CARRY_FLOOR_DESC" '/^d:/ && $0 != fd { f = 1 } END { exit !f }'; then
    echo "no: ${head:0:12} already has a $ctx verdict"; return 0
  fi
  h_states="$(gh api "repos/$repo/commits/$head/status" --jq '.statuses[] | .context + "\t" + .state' 2>/dev/null)" \
    || { echo "no: cannot read the statuses of ${head:0:12}"; return 0; }
  if printf '%s\n' "$h_states" | awk -F'\t' -v c="$ctx" '$1 != c && ($2 == "failure" || $2 == "error") { f = 1 } END { exit !f }'; then
    echo "no: a status on ${head:0:12} is red"; return 0
  fi
  h_runs="$(gh api "repos/$repo/commits/$head/check-runs" --jq '.check_runs[] | .name + "\t" + (.conclusion // "")' 2>/dev/null)" \
    || { echo "no: cannot read the check runs of ${head:0:12}"; return 0; }
  if printf '%s\n' "$h_runs" | awk -F'\t' '$2 ~ /^(failure|cancelled|timed_out|action_required|startup_failure)$/ { f = 1 } END { exit !f }'; then
    echo "no: a check run on ${head:0:12} is red"; return 0
  fi
  echo "carry"
}

# verdict_after_drops <stated> <derived-after> <dropped-count> <derived-before>
# With no drop this is resolve_verdict, the harsher of the two (ASK-312). After a drop the
# stated verdict may rest on rows the parser removed; taking the harsher would hand those rows
# their veto back and the drop would change nothing (ASK-6756). So the stated verdict yields
# to the block ONLY when the pre-drop rows explain it: stated no harsher than <derived-before>.
# A stated verdict harsher than its own rows had a reason outside them, and it still wins
# (PR #1079 review: an out-of-delta nit drop turned a stated REQUEST CHANGES into an approval).
verdict_after_drops() {
  local stated="${1:-}" derived="${2:-}" dropped="${3:-0}" before="${4:-}"
  case "$dropped" in ''|*[!0-9]*) dropped=0 ;; esac
  if [ "$dropped" -gt 0 ] && [ -n "$derived" ] && [ -n "$before" ] \
     && [ "$(resolve_verdict "$stated" "$before")" = "$before" ]; then
    printf '%s\n' "$derived"; return 0
  fi
  resolve_verdict "$stated" "$derived"
}

# reviewed_sha_args <skeleton-root> <head-sha>
# The `spillover add` arguments that record the head a review read (ASK-6627, sp-81a728c5).
# Printed one per line. Empty when there is no sha or when the runner that will take the call
# does not know the flag yet ($SKEL is updated apart from this script, and an unknown flag would
# fail the capture); that omission is SAID on stderr, so a row without a sha is never mistaken
# for a full capture (PR #1051 review, minor 1).
reviewed_sha_args() {
  local skel="$1" sha="$2"
  [ -n "$sha" ] || { echo "  NOTE: no head sha for this review; the spillover row carries none" >&2; return 0; }
  if grep -q -- '--reviewed-sha' "$skel/plugins/prd-os/scripts/prd_runner.py" 2>/dev/null; then
    printf '%s\n%s\n' "--reviewed-sha" "$sha"
  else
    echo "  NOTE: $skel/plugins/prd-os/scripts/prd_runner.py has no --reviewed-sha yet; the spillover row carries none" >&2
  fi
}

# findings_row_parts <row>
# Splits ONE findings row into severity, claim and location, on three lines in
# that order, with the optional trailing mark removed.
#
# WHY A FUNCTION AND NOT `IFS='|' read -r sev claim loc`. That read is the same
# positional parse the scar above describes: a claim containing a pipe lands its
# tail in `loc`, so the run log names a location the reviewer never wrote. Here
# the location is the last field before the mark and the claim is everything
# between, so an internal pipe is preserved rather than mistaken for a delimiter.
findings_row_parts() {
  printf '%s' "$1" | awk -F'|' "$_NB_MARK_AWK"'
    {
      last = nb() ? NF - 1 : NF
      if (last < 3) { print $1; print $2; print ""; next }
      claim = $2
      for (i = 3; i < last; i++) claim = claim "|" $i
      print $1; print claim; print $last
    }'
}

# review_comment_body <review-file> <verdict> <engine> <degraded>
# Renders the review as something a GitHub comment can actually hold.
#
# WHY IT EXISTS (sp-b418be32). `--post` piped the raw review file straight into
# `gh pr comment --body-file`. A codex review is not a review-shaped document: it
# is the agent's whole stdout. Measured on PR #34: 435,280 and 519,377 bytes,
# against GitHub's 65,536-byte comment limit. So EVERY post failed, the caller
# logged `WARN: could not comment on PR` and carried on, and the commit status it
# then wrote had no target_url. A human opening the PR saw a bare green check with
# nothing behind it -- the reviewer ran, cost real spend, and left no readable trace.
#
# NOT A NOISE PROBLEM, so trimming is not the fix. The harness header is 14 lines
# of 10,130. The bulk is the codex agent's own transcript, INCLUDING the diff it
# read -- which is why that file carries 11 `FINDINGS:` markers instead of one.
# The reviewer's actual message is the last ~250 lines. A 500KB transcript is a
# debugging artifact; GitHub is not an artifact store, and splitting it across
# eight comments would put eight comments of transcript on the PR.
#
# THE VERDICT AND FINDINGS DO NOT COME FROM THE TRUNCATED TEXT. They are taken
# from the caller's already-derived verdict and from `findings_block` (THE ONE
# READER), then printed ABOVE the tail. That ordering is the whole safety
# property: truncation can drop narrative, never the two facts a human needs to
# act. Deriving them from a tail we just cut would be a second reader with its
# own semantics, the defect class this file exists to stop.
#
# The engine is named in the body, not just the status description, for the same
# reason post_reviewer_status names it: a review whose reader is unknown is worth
# little, and the point of this loop is that the checker is not Claude.
review_comment_body() {
  local f="$1" verdict="${2:-}" engine="${3:-}" degraded="${4:-0}"
  local limit="${KIPI_REVIEW_COMMENT_LIMIT:-60000}"
  local bytes head_bytes block block_bytes
  bytes="$(wc -c <"$f" 2>/dev/null | tr -d ' ')"; bytes="${bytes:-0}"
  block="$(findings_block "$f")"
  [ -n "$block" ] || block="(no complete findings block parsed from this review)"

  printf '## Verdict: %s\n\n' "${verdict:-unstated}"
  [ "$degraded" = "1" ] \
    && printf '**DEGRADED**: codex was down, this is the Opus fallback. Not an independent second opinion.\n\n'
  printf 'Reviewer engine: `%s`. Full review on disk: `%s` (%s bytes).\n\n' \
    "${engine:-unknown}" "$f" "$bytes"
  # `$(...)` strips the trailing newline off the block, so the closing fence needs
  # its own \n. Without it the fence glues onto `END FINDINGS`, which both breaks
  # the code block on GitHub and makes the rendered block differ from
  # findings_block's output -- caught by case 4, which is exactly what that
  # byte-identity assertion is for.
  printf '```\n%s\n```\n\n' "$block"

  # Byte-bounded, then snapped FORWARD to a line boundary. `tail -c` alone can
  # open mid-line and, worse, mid-UTF-8-sequence: these reviews contain typographic
  # quotes, so a blind byte cut can emit an invalid sequence. Dropping the first
  # partial line costs nothing and keeps the body valid text.
  # MEASURE THE HEADER, DO NOT ASSUME IT (codex round 5 on PR #47, minor). The
  # reservation used to be a flat 5,000 bytes, but the findings block inside the
  # header is UNBOUNDED -- a review with many findings, or one long claim string,
  # blows past it and the rendered body exceeds the very limit this function
  # exists to guarantee. A cap that a large input can overrun is not a cap.
  #
  # The block is already in hand ($block), so its size is a fact, not an estimate.
  # The fixed number stays only as the allowance for the surrounding prose.
  # BYTES, NOT CHARACTERS (codex round 7, minor). `${#block}` counts CHARACTERS,
  # and these reviews are full of typographic quotes and dashes that are 2-3 bytes
  # each in UTF-8. So the budget under-counted the block by exactly the amount that
  # matters, and a findings block of multi-byte text could push the body past both
  # the configured cap and GitHub's. The whole point of measuring the block instead
  # of reserving a flat 5,000 was to stop guessing; measuring it in the wrong unit
  # is still guessing.
  block_bytes="$(printf '%s' "$block" | wc -c | tr -d ' ')"
  head_bytes=$(( $(review_comment_body_header_size) + ${block_bytes:-0} ))
  local room=$(( limit - head_bytes ))
  # A findings block alone can now exceed the limit. Truncating findings would
  # drop the one thing a human must act on, so the narrative goes to zero first
  # and the block is still printed whole -- deliberately overrunning rather than
  # silently losing a finding. The caller's failure branch then reports it, which
  # is a loud failure instead of a quiet omission.
  [ "$room" -gt 512 ] || room=0
  if [ "${bytes:-0}" -gt "$room" ]; then
    printf -- '--- reviewer output, last %s bytes of %s (full review at the path above) ---\n\n' \
      "$room" "$bytes"
    tail -c "$room" "$f" 2>/dev/null | tail -n +2
  else
    printf -- '--- reviewer output ---\n\n'
    cat "$f"
  fi
}

# review_comment_body_header_size
# Byte budget reserved for everything review_comment_body prints ABOVE the tail.
# A fixed reservation, not a measurement: measuring would mean rendering the
# header twice and the two copies could disagree. Generous on purpose -- a
# findings block runs to a few KB at most, and over-reserving only shortens the
# narrative, while under-reserving overruns the limit and loses the whole comment.
review_comment_body_header_size() { printf '%s' 5000; }

# repo_visibility <slug>
# Prints PRIVATE or PUBLIC. Only an exact PRIVATE answer from GitHub is private.
#
# WHY IT FAILS CLOSED (ASK-2893). review_comment_body above posts the review's
# narrative, and on a codex or claude transcript that narrative REPLAYS THE DIFF.
# On the public kipi-system repo that put 188 term-carrying comments on public
# PRs (scan of 2026-10-22), each one up to 55 KB, and a scrub PR leaked the very
# terms it was removing, because the removed lines are in its diff. So the
# question "may the full review go on this PR" has one safe default: no. A failed
# lookup, an empty answer, an unknown slug and INTERNAL (visible to a whole
# enterprise) all read PUBLIC. A private repo that reads PUBLIC by mistake loses
# a comment's narrative; a public repo that reads PRIVATE leaks.
#
# The visibility comes from the repo itself, never from a list of repo names:
# the reviewer is skeleton code that runs on every fleet repo, and a hardcoded
# list is stale the day a repo flips.
repo_visibility() {
  local slug="${1:-}" v=""
  v="$(gh repo view ${slug:+"$slug"} --json visibility -q .visibility 2>/dev/null)" || v=""
  case "$v" in
    PRIVATE) printf 'PRIVATE' ;;
    *)       printf 'PUBLIC' ;;
  esac
}

# private_terms_check <guard.py>   (stdin: the text that would be posted)
# Exit 0: the guard loaded a term list and found no term. 1: a term hit.
# 2: could not check (no guard file, import failure, or no term source on this
# machine). The caller treats anything but 0 as a hit. It never prints a term:
# this runs inside a review log, and a hit printed there is a second leak.
#
# Loads the guard by path, the same module the commit hook runs, so the reviewer
# and the commit gate can never disagree about what a private term is. Both guard
# APIs are accepted: load_tokens() on main as of 2026-10-23, and load_terms() from
# the ASK-2058 guard rewrite (PR #554). hits() returns a list in one and a dict in
# the other; both are empty when clean.
private_terms_check() {
  local guard="${1:-}"
  [ -n "$guard" ] && [ -f "$guard" ] || return 2
  python3 -I -c '
import importlib.util, sys
try:
    spec = importlib.util.spec_from_file_location("kipi_client_name_guard", sys.argv[1])
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if hasattr(mod, "load_terms"):
        terms = mod.load_terms(warn=lambda _msg: None)
    else:
        terms = mod.load_tokens()
    if terms is None:
        sys.exit(2)
    found = mod.hits(sys.stdin.read(), terms)
except SystemExit:
    raise
except Exception:
    sys.exit(2)
sys.exit(1 if found else 0)
' "$guard" 2>/dev/null
}

# _public_verdict <verdict> / _public_engine <engine>
# Only a value from a closed set may reach a public PR. The verdict is already
# one of the four tokens extract_verdict knows or empty, but this function is the
# public gate, so it does not lean on a property of a reader 900 lines away.
_public_verdict() {
  case "${1:-}" in
    "APPROVE"|"APPROVE WITH NITS"|"REQUEST CHANGES"|"BLOCK") printf '%s' "$1" ;;
    *) printf 'unstated' ;;
  esac
}
_public_engine() {
  case "${1:-}" in claude|codex) printf '%s' "$1" ;; *) printf 'unknown' ;; esac
}

# _public_finding_counts <review-file>
# Prints "total blocker major minor nit nonblocking-majors", or nothing when no
# complete findings block was parsed. Through findings_block, the one reader, so
# the counts on the PR are the counts the verdict was derived from. The last
# field uses _NB_MARK_AWK, the one owner of the nonblocking rule (PR #557 round
# 2, minor): "major 1" beside an approving verdict reads as a contradiction
# unless the summary says the reviewer released it.
_public_finding_counts() {
  local block
  block="$(findings_block "$1")"
  [ -n "$block" ] || return 0
  printf '%s\n' "$block" | awk -F'|' "$_NB_MARK_AWK"'
    /^(blocker|major|minor|nit)[|]/ { n[$1]++; t++ }
    /^major[|]/ { if (nb()) nbm++ }
    END { printf "%d %d %d %d %d %d", t, n["blocker"], n["major"], n["minor"], n["nit"], nbm }'
}

# review_public_counts_line <review-file> <verdict> [degraded]
# The floor: a closed-set verdict, one integer and fixed words. Nothing from the
# review text and no path, so there is nothing in it for the guard to find.
# The DEGRADED words stay even here (PR #557 round 1, minor): an Opus-fallback
# verdict that reads as an independent second opinion is a false claim, and the
# floor is no place to start making one.
review_public_counts_line() {
  local counts total deg=""
  counts="$(_public_finding_counts "$1")"
  total="${counts%% *}"
  [ "${3:-0}" = "1" ] && deg="DEGRADED (Opus fallback, not an independent second opinion). "
  printf '%sVerdict: %s. Findings: %s. Review withheld: this repository is public.\n' \
    "$deg" "$(_public_verdict "${2:-}")" "${total:-not parsed}"
}

# review_public_body <review-file> <verdict> <engine> <degraded> <guard.py>
# What the reviewer may post on a PUBLIC repo (ASK-2893): the verdict, the finding
# counts by severity, the engine, and where the full review sits on the
# reviewer's machine. No review text, no finding text, no diff. The findings
# still reach the linked Linear issue, which is private.
#
# THEN THE GUARD, on exactly these bytes. The path carries the repo slug, and a
# slug can collide with a private term (the 2026-10-22 scrub hit one: a token in
# client-tokens was the founder's own public repo name). On a hit, or when the
# guard cannot vouch, the body drops to review_public_counts_line.
review_public_body() {
  local f="$1" verdict="${2:-}" engine="${3:-}" degraded="${4:-0}" guard="${5:-}"
  local counts total b m mi n nbm mdesc shown body rc=0
  counts="$(_public_finding_counts "$f")"
  shown="$f"
  case "$f" in "$HOME"/*) shown="~${f#"$HOME"}" ;; esac
  body="$(
    printf '## Verdict: %s\n\n' "$(_public_verdict "$verdict")"
    [ "$degraded" = "1" ] \
      && printf '**DEGRADED**: codex was down, this is the Opus fallback. Not an independent second opinion.\n\n'
    if [ -n "$counts" ]; then
      read -r total b m mi n nbm <<<"$counts"
      mdesc="$m"
      [ "${nbm:-0}" -gt 0 ] && mdesc="$m, $nbm of them marked nonblocking by the reviewer"
      printf 'Findings: %s (blocker %s, major %s, minor %s, nit %s). Reviewer engine: `%s`.\n\n' \
        "$total" "$b" "$mdesc" "$mi" "$n" "$(_public_engine "$engine")"
    else
      printf 'Findings: not parsed (no complete findings block in the review). Reviewer engine: `%s`.\n\n' \
        "$(_public_engine "$engine")"
    fi
    printf 'This repository is public, so the review text, the finding details and the diff are not posted here. Full review on the reviewer machine: `%s`.\n' "$shown"
  )"
  printf '%s' "$body" | private_terms_check "$guard" || rc=$?
  if [ "$rc" = 0 ]; then
    printf '%s\n' "$body"
  else
    echo "  public repo: the summary did not clear the private-terms guard (rc=$rc; 1 = term hit, 2 = could not check). Posting the counts-only line." >&2
    review_public_counts_line "$f" "$verdict" "$degraded"
  fi
}

# review_round <reviews-dir> <pr-number> [repo-slug]
# Which round the NEXT review of this PR will be: existing review files + 1.
# Derived from disk, not from the worker's attempts json, because the reviewer
# also runs standalone (`kipi review 11`) where that counter is never bumped --
# it would report round 1 forever and the anti-re-litigation rule would never arm.
#
# IT COUNTS WHAT THE WRITER WRITES, AND IT NO LONGER SPELLS THE NAME (ASK-1957).
# This used to glob a literal `pr-<N>-*.md`. ASK-738 re-keyed every review
# artifact by repo and the writer followed; this counter did not, so for any repo
# that resolves a slug -- which is every repo, since slug_for_repo falls back to
# the target's own origin url -- the glob matched nothing. It returned 1 on every
# run and ROUND_RULE never armed once, exactly the failure the round rule exists
# to prevent. The pattern now comes from repo-slug-lib.sh's single convention, so
# the next move of that shape takes both sides with it.
#
# THE SLUG IS OPTIONAL, AND AN ABSENT ONE IS THE LEGACY SHAPE BY CONSTRUCTION:
# artifact_key with an empty slug is `pr-<N>`, so the two-argument form every
# pre-ASK-738 caller and fixture uses keeps its exact previous behaviour.
#
# IT DOES NOT ALSO COUNT THE LEGACY SHAPE for a slugged repo. A union looks like
# the kind thing to do for the ~88 pre-ASK-738 files at the root of the live
# store, and it would reopen the collision ASK-738 closed: those files are the
# HOME repo's, and counting them toward a client repo's PR #42 inflates that PR's
# rounds with reviews of another repository's code. Their own PRs are long merged;
# the counter has been answering 1 for them since ASK-738 either way.
#
# `find -name`, not a glob against the directory: the pattern arrives as one
# quoted argument, so a reviews directory containing a space or a trailing slash
# cannot split it or silently stop matching.
review_round() {
  local dir="$1" pr="$2" slug="${3:-}" n
  n="$(find "$dir" -maxdepth 1 -type f -name "$(review_md_name_glob "$slug" "$pr")" 2>/dev/null | wc -l | tr -d ' ')"
  printf '%s' $(( ${n:-0} + 1 ))
}

# verdict_from_record <verdict-json>
# Reads the `verdict` field of a pr-<N>.verdict.json record. Empty on any
# parse failure -- a corrupt record reads as unreviewed, which fails closed.
verdict_from_record() {
  local f="$1"
  [ -s "$f" ] || return 0
  python3 -c 'import json,sys
try: print(json.load(open(sys.argv[1])).get("verdict",""))
except Exception: pass' "$f" 2>/dev/null || true
}

# waits_on_second_reader <record> <head>: true when the approval of this head was taken back with no verdict. The
# ladder restores it and starts the second reader; a new first read would cost a round and lose that record.
waits_on_second_reader() {
  [ -z "$(verdict_from_record "$1")" ] && grep -q '"demoted_at"' "$1" 2>/dev/null && [ -n "$2" ] && [ "$(head_sha_from_record "$1")" = "$2" ]
}

# verdict_or_old_text <record> <pr>: the record's verdict, or for a PR reviewed before the record existed the one in
# its newest review text (same extractor as the reviewer). Not after risk_demote: there the second reader took the
# approval back with no verdict, and the first reader's APPROVE on the disk is not one (ASK-3829).
verdict_or_old_text() {
  local verdict text; verdict="$(verdict_from_record "$1")"
  if [ -z "$verdict" ] && ! grep -q '"demoted_at"' "$1" 2>/dev/null; then
    text="$(review_mds_newest_first "$REVIEWS_DIR" "$TARGET_SLUG" "$2" | head -1)"
    [ -z "$text" ] || verdict="$(extract_verdict "$text")"
  fi
  printf '%s' "$verdict"
}

# record_carried_head <record> <new head> <old head>: the one writer of the carry fields (ASK-3829).
# head_sha stays the commit a model read. Two callers move an approval, pr-review-agent.sh and
# converge.sh, each after GitHub showed it on the new head. An old head the approval does not stand on
# writes nothing; a second carry keeps the read commit as its start.
record_carried_head() {
  python3 - "$@" <<'PY' || echo "  WARN: could not record the carried approval on $2" >&2
import json, os, sys
rec, new, old = sys.argv[1:4]
d = json.load(open(rec))
read = d.get("head_sha")
stands = d.get("carried_head") if read and d.get("carried_head_of") == read else read
if old and old in (read, stands):
    d.update(carried_head=new, carried_head_of=read)
    with open(rec + ".carry.tmp", "w") as fh:
        json.dump(d, fh, indent=2)
    os.replace(rec + ".carry.tmp", rec)
PY
}

# head_sha_from_record <verdict-json>
# Reads the `head_sha` field: the commit the review actually examined. EMPTY for
# every record written before ASK-216, for a corrupt record, and for a run where
# `gh` could not answer -- all three are the same thing to rework_gate, which
# reads empty as "unknown, fall back and say so", never as drift.
head_sha_from_record() {
  local f="$1"
  [ -s "$f" ] || return 0
  python3 -c 'import json,sys
try: print(json.load(open(sys.argv[1])).get("head_sha","") or "")
except Exception: pass' "$f" 2>/dev/null || true
}

# approved_head_from_record <verdict-json>
# The head an approval stands on, a carried one included (approved_waits.py approval_head, ASK-3829).
# This feeds rework_gate; head_sha_from_record stays the start of a delta. Without the module beside
# this file it answers head_sha: an empty answer would read as approved.
approved_head_from_record() {
  local f="$1"
  [ -s "$f" ] || return 0
  python3 "$_PV_LIB_DIR/approved_waits.py" approval-head "$f" 2>/dev/null || head_sha_from_record "$f"
}

# read_sum_from_record <verdict-json>: a checksum of what the reviewer read and said, without the
# carry fields, so a carried approval is not counted as one more review round (ASK-3829).
read_sum_from_record() {
  python3 -c 'import json,sys
d = json.load(open(sys.argv[1]))
print(json.dumps({k: v for k, v in d.items() if k not in ("carried_head", "carried_head_of")}, sort_keys=True))' "$1" 2>/dev/null | cksum
}

# degraded_from_record <verdict-json>
# THREE-VALUED, and the third value is the whole point:
#   1   the record says degraded -- codex was down and the Opus fallback wrote
#       this review, so it is not a second lab's opinion
#   0   the record says NOT degraded -- the primary slot was NOT filled by the
#       codex-outage Opus fallback. THAT IS ALL IT SAYS. See the scope note.
#   ""  the record has no `degraded` key, is corrupt, or does not exist
#
# WHAT `0` DOES NOT MEAN (PR #446 round 3, finding 1). This line used to read
# "a real independent review", which is wider than anything the writer records.
# `DEGRADED=1` is assigned at exactly ONE place in pr-review-agent.sh, inside
# the codex-outage branch, and both engine defaults there have read `claude`
# since the founder directive of 2026-09-06. pr-review-agent.sh:38-70 records
# that posture in full, including the cost it accepts out loud: "Sana (the PR
# author) is Claude, so a Claude reviewer shares her lab and model family and
# re-derives her blind spots". So on the path the worker actually runs, every
# record carries `degraded: false` -- and under the old wording that sentence
# certified Claude reviewing Claude as the independent second opinion.
#
# WHO READS IT NOW (ASK-3832). Not rework_gate: a degraded approval is an
# approval (RULE-2026-11-06-C). linear-worker.sh reads it to say in its run log that an
# approval it is arming came from the fallback. Both engine defaults have read
# `claude` since #319, so `1` appears only on an `--engine codex` run that hit
# an outage. case 9 of test-degraded-approval-gate.sh pins this contract so the
# overclaim on `0` cannot come back quietly.
#
# WHY IT EXISTS (ASK-2036, sp-e9284708). `degraded` shipped in ASK-445 and for
# three weeks NOTHING in production read it. The only consumer was a python
# heredoc defined inside test-review-degraded-provenance.sh, so the fail-safe
# that suite proves lived entirely inside that suite. Meanwhile the fallback's
# APPROVE reached the same waiting-on-merge branch a real codex APPROVE reaches,
# and the worker armed auto-merge on it -- the independence the codex engine
# exists to buy was gone and no gate could tell. A field with a schema, a writer
# and no reader is documentation, not a control.
#
# EMPTY IS NOT FALSE, and forcing it to be would be the expensive mistake. Every
# record written before ASK-445 lacks the key. Reading absent as `true` would
# re-review every historical record on every open PR at once; reading it as
# `false` would let a legacy record claim an independence nobody verified. Both
# are guesses, and "I cannot tell" is the honest answer -- rework_gate treats it
# exactly as it treats an absent head_sha: fall back to today's behaviour and
# change nothing.
degraded_from_record() {
  local f="$1"
  [ -s "$f" ] || return 0
  python3 -c 'import json,sys
try:
    r = json.load(open(sys.argv[1]))
    if "degraded" in r: print("1" if r["degraded"] else "0")
except Exception: pass' "$f" 2>/dev/null || true
}

# Asked by linear-worker.sh, which seals the order, and by converge.sh, which writes a receipt of
# its own only where no order is sealed (ASK-3829).
# On unless it is set by hand: kipi/road is a required check, and in report mode the worker keeps its order out of
# the PR, so no PR of the fleet could merge. Consulting, chief and brag too: the same required check.
# It starts no work: a parked repository stays parked by its .kipi-no-dispatch.
road_mode() {  # road_mode <slug>
  case "${1:-}" in
    kipi-system|*/kipi-system|ASK_AI_consultant|*/ASK_AI_consultant|chief|*/chief|brag|*/brag)
      case "${KIPI_ROAD:-}" in off|on|report) printf '%s\n' "$KIPI_ROAD" ;; *) printf 'on\n' ;; esac ;;
    *) printf 'off\n' ;; esac
}
