#!/usr/bin/env bash
# The prompts the worker hands Sana and Codex reach them as written (ASK-1512).
#
# THE DEFECT
# ----------
# Every rework run logged `linear-worker.sh: line 1960: one: No such file or
# directory`. The rework branch assigns its text inside a double-quoted string,
# and the reply template in it carried UNESCAPED double quotes:
#
#     "<one line per finding: ...>" \\
#
# The first `"` closed the string. `<one` became an input redirect, the rest of
# the "assignment" became a command named `line`, the redirect failed, and the
# command never ran. So REWORK kept its initial empty value: on every rework
# round Sana got the FRESH-START prompt, with no review to answer and no
# instruction to push to the existing PR. The run proceeded, which is why
# nobody noticed. Observed 2026-09-12 17:07Z on ASK-135.
#
# Same class, same builder: the unescaped backticks in "Never `cd` to ..." are a
# command substitution. `cd` ran in a subshell and the word vanished, so every
# dispatch prompt read "Never  to <repo>".
#
# WHAT IT PROVES
# --------------
# 1. every branch of the builder (fresh, rework, rebase, re-review) and the Codex
#    prompt render with NOTHING on stderr
# 2. each branch carries its own header, so a branch that silently renders empty
#    is RED, not a pass
# 3. every <placeholder> and every backticked span in the builder source appears
#    verbatim in a rendered prompt. The list is DERIVED from the worker source,
#    never retyped here, so a new placeholder is covered the day it is written.
# 4. every prompt LINE of the builder source renders as written, escapes undone
#    and each interpolation a wildcard. This is the check that sees an unescaped
#    quote around one word, which leaves no stderr and no missing placeholder.
#    It does not see a stray quote on a shell control line or on the closing
#    line's final character, which it strips.
#
# The builder blocks are extracted from the worker and evaluated with stub
# values, the same seam test-worker-refusal.sh uses for run_bounded. A copy of
# the prompt text would prove the copy is quoted correctly, which nobody needs.
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_SCRIPTS="$(cd "$SCRIPT_DIR/.." && pwd)"
WORKER="${KIPI_WORKER_UNDER_TEST:-$REPO_SCRIPTS/linear-worker.sh}"

PASS=0; FAIL=0
ok()  { PASS=$((PASS+1)); printf '  ok   %s\n' "$1"; }
bad() { FAIL=$((FAIL+1)); printf '  FAIL %s\n     %s\n' "$1" "${2:-}"; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
# An empty cwd, as in production: a redirect from a stray file named like a
# placeholder word must fail here exactly as it fails in the worker's cwd.
mkdir -p "$WORK/cwd"

# The Sana builder: from the `if` that opens the REWORK chain through the last
# line of the PROMPT assignment. The comment block after it is not prompt text.
#
# The terminator is STRUCTURAL: the assignment ends where its double-quoted
# string closes, i.e. the first line inside it whose final `"` is not escaped.
# It used to be a line of prompt PROSE copied out of the worker, which made this
# extraction a second copy of a value the worker owns. ASK-1552 rewrote that
# line (`--source $ISSUE --desc` became `--source $ISSUE --severity <...>
# --desc`), the copy stopped matching, awk ran to EOF and swallowed 769 lines of
# worker code that is not prompt text at all; 15 of 20 cases then failed on an
# unbound variable from that code. Observed 2026-09-22 when origin/main was
# merged into this branch (ASK-1512 re-review round).
extract_sana_builder() {
  awk '
    prev ~ /^  if \[ -n "\$CONFLICT_ROUND" \]; then$/ && $0 ~ /^    REWORK="$/ { p = 1; print prev }
    p { print }
    p && /^  PROMPT="You are Sana/ { inprompt = 1; next }
    inprompt && /[^\\]"$/ { exit }
    { prev = $0 }
  ' "$1"
}
# The Codex prompt: its assignment up to the run_bounded call that consumes it.
# ENDS WHERE THE SHELL STRING ENDS, not at the run_bounded call below it. The
# old end marker was the `_ "$CODEX_PROMPT"; then` line, so it swept in whatever
# main put between the prompt and its runner. ASK-873 round 3 added
# `: > "$RUN_OUT_FILE"` there; under `set -u` the render died on an unbound
# variable and three checks went red on a prompt that was fine (2026-10-21).
extract_codex_builder() {
  awk '
    /^      CODEX_PROMPT="You are the SECOND runner/ { p = 1; s = NR }
    p { print }
    p && NR > s && /[^\\]"$/ { exit }
  ' "$1"
}

SANA_SRC="$(extract_sana_builder "$WORKER")"
CODEX_SRC="$(extract_codex_builder "$WORKER")"
# The text both prompts share (ASK-3829). The worker sets it once per ticket, before
# either prompt, so the Codex render gets it from there and never from a copy here.
WHOLE_SRC="$(awk '/^  WHOLE_FIRST="/ { p = 1 } p { print } p && /[^\\]"$/ { exit }' "$WORKER")"

# 1. SELF-TEST FOR THE EXTRACTION. An awk that matched nothing evals to nothing,
# stderr is empty, and every stderr assertion below passes on a test that ran no
# worker code at all. An awk that OVER-runs is the other half: it evals worker
# code that is not prompt text, so the last line is asserted to close a
# double-quoted assignment rather than to be wherever the file happened to end.
# Read that narrowly -- it catches a run to EOF (the 769-line case below), not
# every over-run: an assignment whose closing quote is deleted stops at the NEXT
# line ending in one and still satisfies this check. That case is caught, but by
# the render assertions going red rather than here.
#
# grep reads a here-string, never a pipe: `printf | grep -q` returns grep's
# early exit as printf's SIGPIPE under `pipefail`, so a large-but-correct
# extraction reported FAIL with `printf: write error: Broken pipe` instead of
# its real verdict.
sana_lines="$(printf '%s\n' "$SANA_SRC" | wc -l | tr -d ' ')"
codex_lines="$(printf '%s\n' "$CODEX_SRC" | wc -l | tr -d ' ')"
sana_last="$(printf '%s\n' "$SANA_SRC" | tail -1)"
if grep -q '^  PROMPT="You are Sana' <<< "$SANA_SRC" \
   && [ "$sana_lines" -gt 100 ] \
   && grep -qE '[^\]"$' <<< "$sana_last"; then
  ok "self-test: the Sana builder (REWORK chain + PROMPT) was extracted from the worker"
else
  bad "self-test: the Sana builder was extracted from the worker" \
      "got $sana_lines line(s) ending '$sana_last' -- every case below is vacuous"
fi
if grep -q 'CODEX_PROMPT="You are the SECOND runner' <<< "$CODEX_SRC" \
   && [ "$codex_lines" -gt 20 ]; then
  ok "self-test: the Codex prompt builder was extracted from the worker"
else
  bad "self-test: the Codex prompt builder was extracted from the worker" \
      "got $codex_lines line(s)"
fi

# render <name> <source> <var=value>... : evaluates the builder in a subshell
# under set -u with the stub values, writes the prompt to $WORK/<name>.prompt and
# everything the evaluation printed to stderr to $WORK/<name>.err.
render() {
  local name="$1" src="$2"; shift 2
  (
    set -u
    cd "$WORK/cwd" || exit 97
    ISSUE=ASK-TEST BRANCH=sana/ask-test TREE=/tmp/tree TARGET_REPO=/tmp/repo DEFAULT_BRANCH=main
    SYNC=/tmp/sync.py SKEL=/tmp/skel PR_VERDICT=REQUEST_CHANGES MERGE_STATE=DIRTY
    EXISTING_PR= CONFLICT_ROUND= DRIFT_ROUND= MAX_CONFLICT_ROUNDS=3 MAX_DRIFT_ROUNDS=3
    REVIEWED_SHA=aaaaaaa CURRENT_SHA=bbbbbbb SCOPE_WHY="stub reason" REWORK=""
    TIMEOUT_SECONDS=1800
    local kv
    for kv in "$@"; do eval "$kv"; done
    eval "$src"
    printf '%s' "${PROMPT:-}${CODEX_PROMPT:-}" > "$WORK/$name.prompt"
  ) 2> "$WORK/$name.err"
}

render fresh    "$SANA_SRC"
render rework   "$SANA_SRC" EXISTING_PR=77
render rebase   "$SANA_SRC" EXISTING_PR=77 CONFLICT_ROUND=1
render rereview "$SANA_SRC" EXISTING_PR=77 DRIFT_ROUND=1
render codex    "$WHOLE_SRC
$CODEX_SRC"

# 2. NOTHING ON STDERR, per branch. This is the `one: No such file` line.
for name in fresh rework rebase rereview codex; do
  if [ ! -s "$WORK/$name.err" ]; then
    ok "$name prompt renders with an empty stderr"
  else
    bad "$name prompt renders with an empty stderr" "$(head -3 "$WORK/$name.err")"
  fi
done

# 3. EACH BRANCH CARRIES ITS OWN HEADER. The defect left REWORK empty, so the
# rework round's prompt was indistinguishable from a fresh start.
has() {  # has <name> <literal> <label>
  if grep -qF -- "$2" "$WORK/$1.prompt"; then ok "$3"; else bad "$3" "not in the rendered $1 prompt: $2"; fi
}
has rework   "## THIS IS A REWORK, NOT A FRESH START" "rework prompt carries the rework section"
has rework   "Push to the SAME branch sana/ask-test. Do not open a second PR." "rework section reaches its last line"
has rebase   "## THIS IS A REBASE ROUND. THE CONFLICT IS THE ONLY TASK." "rebase prompt carries the rebase section"
has rereview "## THIS IS A RE-REVIEW ROUND." "re-review prompt carries the re-review section"
if grep -qF "## THIS IS A RE" "$WORK/fresh.prompt"; then
  bad "fresh prompt carries no round section" "a fresh start rendered a rework/rebase/re-review header"
else
  ok "fresh prompt carries no round section"
fi

# 3b. EVERY RUNNER LOOKS AT THE WHOLE BEFORE IT BUILDS (RULE-2026-12-29-WHOLE-FIRST).
# PR #1921 built a 45 minute wait beside three scripts that owned the step: the lessons
# were in the sana agent file, which no fleet run reads. Kimi, Ergo and the Claude seat
# get the first prompt, Codex gets either one. Once each: a second copy drifts.
for name in fresh rework rebase rereview codex; do
  flat="$(tr -s ' \n' ' ' < "$WORK/$name.prompt")"; lost=""
  for said in "RULE-2026-12-29-WHOLE-FIRST" "already owns this step" "Search origin/main twice" \
              "extend that owner" "One step, one owner" "hardest real case first" \
              "Second break of the same kind" "Write both searches"; do
    [ "$(grep -oF -- "$said" <<< "$flat" | wc -l | tr -d ' ')" = 1 ] || lost="$lost [$said]"
  done
  if [ -z "$lost" ]; then ok "$name prompt carries each whole-first lesson once"
  else bad "$name prompt carries each whole-first lesson once" "missing or doubled:$lost"; fi
done
# The shared text orders no refusal: the second runner has a file for a missing capability only, so
# a scope refusal from it was parked as "the spec is sound" (PR #1925 round 1). Step 7 (a) has the file.
if [ -n "$WHOLE_SRC" ] && ! grep -qiw "refuse" <<< "$WHOLE_SRC"; then ok "the shared text orders no refusal"
else bad "the shared text orders no refusal" "empty, or it says refuse"; fi
has fresh "or the step's owner is outside its Files" "step 7 (a) takes an owner outside the DoR's Files"

# 4. THE REPLY TEMPLATE REACHES SANA VERBATIM, quotes included.
has rework '"<one line per finding: fixed + the test that now covers it, or answered + the file:line>"' \
    "rework reply template: the 'one line per finding' placeholder is present verbatim"
has rework '--agent sana --evidence "<the command you ran and its real output>"' \
    "rework reply template: the evidence placeholder is present verbatim"
has rework '"I ran X and got Y" is an answer;' "rework prompt keeps its own quoted example"
has fresh 'Never `cd` to /tmp/repo' "fresh prompt keeps the backticked \`cd\` (no command substitution)"

# 5. THE CLASS, NOT THE LINE. Every <placeholder> and every backticked span in the
# builder source must appear verbatim in some rendered prompt. Derived from the
# source, with shell comment lines (4+ spaces then #) excluded because they are
# not prompt text; prompt lines that start with # sit at column 0 or 2.
# Spans containing $ are skipped: they are interpolated on purpose.
ALL="$WORK/all.prompt"
# One newline after each: a prompt carries no trailing newline, so a bare cat
# would glue its last line to the next prompt's first and check 6 would see
# neither as a whole line.
for name in fresh rework rebase rereview codex; do
  cat "$WORK/$name.prompt"; printf '\n'
done > "$ALL"
SRC_TEXT="$(printf '%s\n%s\n' "$SANA_SRC" "$CODEX_SRC" | grep -vE '^[[:space:]]{4,}#')"

PLACEHOLDERS="$(printf '%s\n' "$SRC_TEXT" | grep -oE '<[a-z][^<>$]*>' | sort -u)"
BACKTICKED="$(printf '%s\n' "$SRC_TEXT" | sed 's/\\`/`/g' | grep -oE '`[^`$]+`' | sort -u)"

# The derivation needs its own floor: a pattern that stops matching after a
# refactor would otherwise turn both loops below into silent no-ops.
n_ph="$(printf '%s\n' "$PLACEHOLDERS" | grep -c .)"
n_bt="$(printf '%s\n' "$BACKTICKED" | grep -c .)"
if [ "$n_ph" -ge 5 ] && [ "$n_bt" -ge 3 ]; then
  ok "self-test: derived $n_ph placeholder(s) and $n_bt backticked span(s) from the source"
else
  bad "self-test: derivation found placeholders and backticked spans" \
      "placeholders=$n_ph backticked=$n_bt -- the class checks below would be vacuous"
fi

missing=""
while IFS= read -r ph; do
  [ -n "$ph" ] || continue
  grep -qF -- "$ph" "$ALL" || missing="$missing
       $ph"
done <<< "$PLACEHOLDERS
$BACKTICKED"
if [ -z "$missing" ]; then
  ok "every placeholder and backticked span in the builders reaches a rendered prompt verbatim"
else
  bad "every placeholder and backticked span reaches a rendered prompt verbatim" \
      "missing:$missing"
fi

# 6. EVERY PROMPT LINE, NOT ONLY ITS MARKED SPANS. An unescaped quote around one
# space-free word closes and reopens the string with nothing on stderr, and the
# quotes silently vanish: `pass, "never" one` renders `pass, never one`. Check 5
# cannot see that (no placeholder, no backtick), so this one reads each source
# line of the builders as the text it is meant to be -- escapes undone, each
# interpolation a wildcard -- and requires it as a whole line of some rendered
# prompt. Skipped: shell control lines and comments (not prompt text), and the
# assignment opener / closing quote, which are stripped rather than skipped.
line_report="$(printf '%s\n%s\n' "$SANA_SRC" "$CODEX_SRC" | python3 -c '
import re, sys
rendered = set(open(sys.argv[1], encoding="utf-8").read().split("\n"))
control = re.compile(r"^\s*(if|elif|else|fi)(\s|$)|^\s{4,}#")
interp = re.compile(r"\\\$|\$\([^)]*\)|\$\{[^}]*\}|\$[A-Za-z_][A-Za-z_0-9]*")
checked, missing = 0, []
for src in sys.stdin.read().split("\n"):
    if not src.strip() or control.search(src):
        continue
    text = re.sub(r"^\s*[A-Z_]+=\"", "", src)
    text = re.sub(r"(?<!\\)\"$", "", text)
    parts, pattern = interp.split(text), []
    tokens = interp.findall(text)
    for i, part in enumerate(parts):
        part = re.sub(r"\\([\"`\\])", r"\1", part)
        pattern.append(re.escape(part))
        if i < len(tokens):
            pattern.append(r"\$" if tokens[i] == "\\$" else ".*")
    rx = re.compile("^" + "".join(pattern) + "$")
    checked += 1
    if not any(rx.match(line) for line in rendered):
        missing.append(src.strip())
print(checked)
for m in missing:
    print(m)
' "$ALL")"
n_lines="$(printf '%s\n' "$line_report" | head -1)"
line_missing="$(printf '%s\n' "$line_report" | tail -n +2)"
if [ "${n_lines:-0}" -ge 150 ] && [ -z "$line_missing" ]; then
  ok "every one of $n_lines prompt line(s) in the builders renders as written"
else
  bad "every prompt line in the builders renders as written" \
      "checked=${n_lines:-0} (floor 150); not rendered as written:
$(printf '%s\n' "$line_missing" | head -5 | sed 's/^/       /')"
fi

# 7. The rework text about ASK-113's two review rounds names that PR, not the one
# Sana is reworking. It was dead text while REWORK was empty; once the quotes
# were fixed it reached every rework round stated as fact about THIS PR.
if grep -qF "review rounds of this PR" "$WORK/rework.prompt"; then
  bad "rework prompt does not attribute ASK-113's review rounds to the current PR" \
      "found: review rounds of this PR"
else
  ok "rework prompt does not attribute ASK-113's review rounds to the current PR"
fi

# 8. THE WORKER SEES ITS WALL CLOCK (ASK-6416). 29 of 52 runs to 2026-12-04 were
# killed at 1800s and 20 of those 29 were still producing at the kill, never told
# the limit existed. The limit is set from KIPI_WORKER_TIMEOUT by the worker's
# own block, lifted here, so a prompt that hard-codes 1800 fails at 900.
TIMEOUT_SRC="$(awk '/^TIMEOUT_SECONDS=1800$/{on=1} on{print} on && /^esac$/{exit}' "$WORKER")"
TIMEOUT_GOT="$(KIPI_WORKER_TIMEOUT=900; eval "$TIMEOUT_SRC" 2>/dev/null; printf '%s' "${TIMEOUT_SECONDS:-}")"
if [ "$TIMEOUT_GOT" = "900" ]; then
  render limit900 "$SANA_SRC" TIMEOUT_SECONDS=900
  if grep -qF "after 900 seconds" "$WORK/limit900.prompt" \
     && ! grep -qF "1800" "$WORK/limit900.prompt"; then
    ok "the prompt states the wall clock KIPI_WORKER_TIMEOUT set (900)"
  else
    bad "the prompt does not state the wall clock KIPI_WORKER_TIMEOUT set" \
        "no 'after 900 seconds' in the rendered prompt, or a hard-coded 1800"
  fi
  # Each factual sentence is pinned, one per kill outcome in the code (PR #994
  # review round 2: inverting the unpinned ones kept this file green). Prompt
  # lines wrap, so the rendered text is joined to one line before matching.
  JOINED="$(tr '\n' ' ' < "$WORK/limit900.prompt")"
  for fact in "makes a WIP commit only when there are uncommitted edits" \
              "With no PR open it opens none for that WIP" \
              "With a PR already open, the WIP lands on it and is reviewed as it stands" \
              "If a commit hook refuses the WIP commit, the edits stay uncommitted" \
              "With nothing uncommitted, nothing is saved"; do
    if grep -qF "$fact" <<< "$JOINED"; then
      ok "the time-limit text states: $fact"
    else
      bad "the time-limit text lost a fact the code holds" "missing: $fact"
    fi
  done
else
  bad "could not lift the TIMEOUT_SECONDS block from the worker" "got '$TIMEOUT_GOT'"
fi

echo
echo "test-worker-rework-prompt: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
