#!/usr/bin/env bash
# ONE reviewer resolver, and the verdict record names who answered (ASK-3831).
#
# WHY THIS EXISTS. The reviewer fallback was implemented four different ways and
# "which engine actually reviewed this PR" was preserved at four independent
# seams inside pr-review-agent.sh: the dispatch branch, $DEGRADED, $REVIEWED_BY,
# and the record's `engine` key. Three of those four have been wrong in
# production. sp-8379cd52 measured `engine: codex` on PR #66 and #67 during a
# codex out-of-credits outage while Opus wrote both reviews -- a false
# provenance aimed at the MACHINE-READABLE record converge.sh and
# linear-worker.sh gate on, which is the worse direction than a human-facing
# lie. A property maintained by N cooperating precautions is a property waiting
# for the round that finds the N+1th seam.
#
# WHAT IS DRIVEN HERE, AND WHAT IS NOT. Two layers, both shipped code:
#   1. resolve_reviewer in pr-verdict-lib.sh, sourced, with stub engines.
#   2. the verdict-record writer, EXTRACTED BY AWK RANGE out of the real
#      pr-review-agent.sh and executed -- the technique
#      test-review-degraded-provenance.sh:49 established, so the record
#      assertions run against production code and not a copy of it. Case 0 is
#      the negative self-test on that extraction: an awk range that silently
#      matches nothing yields an empty file, and every case under it would then
#      "pass" against no code at all.
#
# Isolation: a tempdir per run, stub `codex` and `claude` at the front of PATH,
# no live review directory, no commit status, no network.

set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPTS="$HERE/.."
LIB="$SCRIPTS/pr-verdict-lib.sh"
AGENT="$SCRIPTS/pr-review-agent.sh"

PASS=0; FAIL=0
ok()  { PASS=$((PASS+1)); echo "  PASS: $1"; }
bad() { FAIL=$((FAIL+1)); echo "  FAIL: $1"; }
check() { if [ "$2" = "0" ]; then ok "$1"; else bad "$1"; fi; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

for f in "$LIB" "$AGENT"; do
  [ -f "$f" ] || { echo "MISSING: $f"; exit 1; }
done

# shellcheck source=/dev/null
. "$LIB"

# REFUSE BY NAME IF THE FUNCTIONS ARE ABSENT. Without this the cases below would
# each fail with "command not found" and the suite would read as four unrelated
# defects instead of one missing chokepoint.
for fn in resolve_reviewer reviewer_stamp reviewer_dispatch_codex; do
  declare -F "$fn" >/dev/null 2>&1 || {
    echo "MISSING: pr-verdict-lib.sh defines no $fn -- the resolver this suite drives does not exist"
    exit 1
  }
done

# ---------------------------------------------------------------------------
# The stub engines. A dispatcher receives the destination file as $1 and its
# EXIT CODE is the only signal resolve_reviewer reads, which is the contract
# under test: a non-zero exit falls back, a zero exit does not.
# ---------------------------------------------------------------------------
STUB_BIN="$WORK/bin"
mkdir -p "$STUB_BIN"

make_stubs() {  # make_stubs <codex-exit> <claude-exit>
  cat > "$STUB_BIN/codex" <<EOF
#!/usr/bin/env bash
# \$1 is 'exec'; the review text goes to stdout, which the dispatcher redirects.
echo "VERDICT: APPROVE"
echo "FINDINGS:"
echo "severity|file|line|what"
echo "nit|stub.sh|1|a stub codex review"
echo "END FINDINGS"
exit $1
EOF
  cat > "$STUB_BIN/claude" <<EOF
#!/usr/bin/env bash
echo "VERDICT: REQUEST CHANGES"
echo "FINDINGS:"
echo "severity|file|line|what"
echo "major|stub.sh|2|a stub claude review"
echo "END FINDINGS"
exit $2
EOF
  chmod +x "$STUB_BIN/codex" "$STUB_BIN/claude"
}

# The pieces pr-review-agent.sh sets before it calls the resolver. run_bounded
# is the agent's own bounded runner; the real one wraps a timeout, and the stub
# here passes the command through so the suite never spends 2400 seconds.
# reviewer_dispatch_claude is the agent's dispatcher, stubbed to the same shape
# the shipped one has: scratch dir, then the model call redirected into $1.
setup_engines() {
  run_bounded() { shift; "$@"; }
  reviewer_dispatch_claude() {
    bash -c "claude -p --model '$CLAUDE_MODEL' \"\$1\" </dev/null > '$1' 2>&1" _ "$PROMPT"
  }
  TIMEOUT_SECONDS=5
  CODEX_SANDBOX="-s read-only"
  CODEX_MODEL="gpt-5.6-sol"
  CLAUDE_MODEL="claude-opus-5"
  REVIEW_ROOT="$WORK"
  PROMPT="review the fixture diff"
  PATH="$STUB_BIN:$PATH"
}

# ---------------------------------------------------------------------------
# The fixture diff. Small and real: the resolver passes a PROMPT and a cwd, so
# what the stubs read matters less than that a review was asked for over an
# actual tree. Built here, never a live repo.
# ---------------------------------------------------------------------------
printf 'diff --git a/stub.sh b/stub.sh\n--- a/stub.sh\n+++ b/stub.sh\n@@ -1 +1 @@\n-old\n+new\n' > "$WORK/fixture.diff"

# ---------------------------------------------------------------------------
# 0. the extraction actually captured the shipped record writer
# ---------------------------------------------------------------------------
echo "== 0. the record writer extracted from the shipped agent =="
WRITER="$WORK/writer.sh"
awk '/^REVIEWED_BY="\$CODEX_MODEL"$/,/^PY$/' "$AGENT" > "$WRITER"
if [ ! -s "$WRITER" ]; then
  bad "extraction produced an EMPTY block -- the anchors in $AGENT moved; every record case below would be vacuous"
  echo; echo "-------- $PASS passed, $FAIL failed --------"; exit 1
fi
if grep -q 'json.dump' "$WRITER" && grep -q 'RAN_ENGINE=' "$WRITER" && grep -q 'RAN_STAMP=' "$WRITER"; then
  ok "extracted $(wc -l < "$WRITER" | tr -d ' ') lines carrying the resolver read and the json writer"
else
  bad "extracted block is missing RAN_ENGINE/RAN_STAMP or the json writer -- the record does not read the resolver"
  echo; echo "-------- $PASS passed, $FAIL failed --------"; exit 1
fi

# Run the SHIPPED writer with the resolver's published globals in scope.
run_writer() {  # run_writer <verdict-dir> <reviewer-engine> <reviewer-stamp> <engine-flag> <degraded>
  local vdir="$1" ran="$2" stamp="$3" flag="$4" degraded="$5"
  mkdir -p "$vdir"
  (
    set +u
    TS() { echo "2026-12-05T12:00:00Z"; }
    CODEX_MODEL="gpt-5.6-sol"; CLAUDE_MODEL="claude-opus-5"
    ENGINE="$flag"; DEGRADED="$degraded"
    REVIEWER_ENGINE="$ran"; REVIEWER_STAMP="$stamp"
    PR=3831; ISSUE="ASK-3831"; VERDICT="REQUEST CHANGES"
    REVIEW="$vdir/pr-3831-review.md"; STATED_VERDICT="REQUEST CHANGES"
    DERIVED_VERDICT="REQUEST CHANGES"; ROUND=1; PRIOR_ROUNDS=0
    HEAD_SHA="deadbeefdeadbeefdeadbeefdeadbeefdeadbeef"
    VERDICT_DIR="$vdir"; INVOKER="test"; REVIEW_USABLE=1; REVIEW_SLUG=""
    . "$SCRIPTS/repo-slug-lib.sh"
    . "$WRITER"
  ) >/dev/null 2>&1
  echo "$vdir/pr-3831.verdict.json"
}

record_key() {  # record_key <record-file> <key>
  python3 -c '
import json,sys
try:
    print(json.load(open(sys.argv[1])).get(sys.argv[2], "<ABSENT>"))
except Exception as exc:
    print("<NO RECORD: %s>" % exc)
' "$1" "$2"
}

# ---------------------------------------------------------------------------
# 1. codex exits non-zero -> claude answers -> engine: claude, stamp: claude-review
#    This is the DoR's first case and the sp-8379cd52 shape.
# ---------------------------------------------------------------------------
echo "== 1. codex down: the fallback answers and the record says so =="
make_stubs 1 0
(
  setup_engines
  resolve_reviewer "$WORK/case1.md" codex claude
  rc=$?
  printf '%s\n%s\n%s\n%s\n%s\n' "$rc" "$REVIEWER_ENGINE" "$REVIEWER_STAMP" "$REVIEWER_FELL_BACK" "$REVIEWER_ASKED_RC" > "$WORK/case1.out"
)
C1_RC="$(sed -n 1p "$WORK/case1.out")"
C1_ENGINE="$(sed -n 2p "$WORK/case1.out")"
C1_STAMP="$(sed -n 3p "$WORK/case1.out")"
C1_FELL="$(sed -n 4p "$WORK/case1.out")"
C1_ASKED_RC="$(sed -n 5p "$WORK/case1.out")"

check "the chain succeeds overall (rc=$C1_RC)" "$([ "$C1_RC" = "0" ] && echo 0 || echo 1)"
check "the engine that answered is claude (got '$C1_ENGINE')" "$([ "$C1_ENGINE" = "claude" ] && echo 0 || echo 1)"
check "the stamp is claude-review (got '$C1_STAMP')" "$([ "$C1_STAMP" = "claude-review" ] && echo 0 || echo 1)"
check "the resolver reports it fell back (got '$C1_FELL')" "$([ "$C1_FELL" = "1" ] && echo 0 || echo 1)"
check "the asked engine's rc is kept for the operator (got '$C1_ASKED_RC')" "$([ "$C1_ASKED_RC" = "1" ] && echo 0 || echo 1)"
check "the failed codex stream is set aside, not overwritten by claude" \
      "$([ -s "$WORK/case1.md.codex-failed" ] && echo 0 || echo 1)"
check "the surviving review at the destination is the fallback's, not codex's" \
      "$(grep -q 'a stub claude review' "$WORK/case1.md" && echo 0 || echo 1)"

R1="$(run_writer "$WORK/rec1" claude claude-review codex 1)"
check "the verdict record says engine: claude (got '$(record_key "$R1" engine)')" \
      "$([ "$(record_key "$R1" engine)" = "claude" ] && echo 0 || echo 1)"
check "the verdict record says stamp: claude-review (got '$(record_key "$R1" stamp)')" \
      "$([ "$(record_key "$R1" stamp)" = "claude-review" ] && echo 0 || echo 1)"
# THE FLAG IS NOT LOST, and this is the half that keeps the fix from being a
# trade. "What was asked for" is still a real fact a reader may want; it just
# stops being the answer to "who reviewed this".
check "the flag the run was invoked with survives as engine_flag (got '$(record_key "$R1" engine_flag)')" \
      "$([ "$(record_key "$R1" engine_flag)" = "codex" ] && echo 0 || echo 1)"
check "reviewed_by names the model that wrote the prose (got '$(record_key "$R1" reviewed_by)')" \
      "$([ "$(record_key "$R1" reviewed_by)" = "claude-opus-5" ] && echo 0 || echo 1)"

# ---------------------------------------------------------------------------
# 2. codex exits 0 -> no fallback -> engine: codex, stamp: codex-review
#    The DoR's second case, and the NEGATIVE SELF-TEST on case 1: without it a
#    resolver hard-wired to answer "claude" would pass everything above.
# ---------------------------------------------------------------------------
echo "== 2. codex healthy: it answers and nothing falls back =="
make_stubs 0 0
(
  setup_engines
  resolve_reviewer "$WORK/case2.md" codex claude
  rc=$?
  printf '%s\n%s\n%s\n%s\n' "$rc" "$REVIEWER_ENGINE" "$REVIEWER_STAMP" "$REVIEWER_FELL_BACK" > "$WORK/case2.out"
)
C2_RC="$(sed -n 1p "$WORK/case2.out")"
C2_ENGINE="$(sed -n 2p "$WORK/case2.out")"
C2_STAMP="$(sed -n 3p "$WORK/case2.out")"
C2_FELL="$(sed -n 4p "$WORK/case2.out")"

check "the chain succeeds (rc=$C2_RC)" "$([ "$C2_RC" = "0" ] && echo 0 || echo 1)"
check "the engine that answered is codex (got '$C2_ENGINE')" "$([ "$C2_ENGINE" = "codex" ] && echo 0 || echo 1)"
check "the stamp is codex-review (got '$C2_STAMP')" "$([ "$C2_STAMP" = "codex-review" ] && echo 0 || echo 1)"
check "nothing fell back (got '$C2_FELL')" "$([ "$C2_FELL" = "0" ] && echo 0 || echo 1)"
# A HEALTHY CODEX RUN MUST NOT CALL CLAUDE AT ALL. Not a count of calls: the
# claude stub's text is its fingerprint, so its ABSENCE from the review is the
# property. A chain that ran both and kept the first answer would still be
# burning a second model's budget on every green review.
check "the claude engine was never run on a healthy codex round" \
      "$(grep -q 'a stub claude review' "$WORK/case2.md" && echo 1 || echo 0)"
check "no codex-failed stream is left behind on a healthy round" \
      "$([ -e "$WORK/case2.md.codex-failed" ] && echo 1 || echo 0)"

R2="$(run_writer "$WORK/rec2" codex codex-review codex 0)"
check "the verdict record says engine: codex (got '$(record_key "$R2" engine)')" \
      "$([ "$(record_key "$R2" engine)" = "codex" ] && echo 0 || echo 1)"
check "the verdict record says stamp: codex-review (got '$(record_key "$R2" stamp)')" \
      "$([ "$(record_key "$R2" stamp)" = "codex-review" ] && echo 0 || echo 1)"
check "reviewed_by names the codex model (got '$(record_key "$R2" reviewed_by)')" \
      "$([ "$(record_key "$R2" reviewed_by)" = "gpt-5.6-sol" ] && echo 0 || echo 1)"

# ---------------------------------------------------------------------------
# 3. every engine down: the chain fails rather than inventing a reviewer
# ---------------------------------------------------------------------------
echo "== 3. both engines down: no engine, no stamp, non-zero =="
make_stubs 1 1
(
  setup_engines
  resolve_reviewer "$WORK/case3.md" codex claude
  rc=$?
  printf '%s\n%s\n%s\n%s\n' "$rc" "${REVIEWER_ENGINE:-<empty>}" "${REVIEWER_STAMP:-<empty>}" "$REVIEWER_FAILED" > "$WORK/case3.out"
)
C3_RC="$(sed -n 1p "$WORK/case3.out")"
C3_ENGINE="$(sed -n 2p "$WORK/case3.out")"
C3_STAMP="$(sed -n 3p "$WORK/case3.out")"
C3_FAILED="$(sed -n 4p "$WORK/case3.out")"

check "the chain returns non-zero (rc=$C3_RC)" "$([ "$C3_RC" != "0" ] && echo 0 || echo 1)"
check "no engine is claimed (got '$C3_ENGINE')" "$([ "$C3_ENGINE" = "<empty>" ] && echo 0 || echo 1)"
check "no stamp is minted (got '$C3_STAMP')" "$([ "$C3_STAMP" = "<empty>" ] && echo 0 || echo 1)"
check "both engines are named as failed, in order (got '$C3_FAILED')" \
      "$([ "$C3_FAILED" = "codex claude" ] && echo 0 || echo 1)"
# THE LAST ENGINE'S OUTPUT STAYS AT THE DESTINATION. The caller's environmental
# classifier reads that file to tell "the runner refused" from "the review is
# unusable", and an empty file reads as the wrong one -- which is the PR #421
# round 16 defect: a limit refusal blamed on the review.
check "the last engine's partial output is still readable at the destination" \
      "$([ -s "$WORK/case3.md" ] && echo 0 || echo 1)"

# ---------------------------------------------------------------------------
# 4. a single-engine chain never falls back
# ---------------------------------------------------------------------------
echo "== 4. a one-engine chain has no tier below it =="
make_stubs 1 0
(
  setup_engines
  resolve_reviewer "$WORK/case4.md" claude
  rc=$?
  printf '%s\n%s\n' "$rc" "$REVIEWER_ENGINE" > "$WORK/case4.out"
)
check "claude alone answers (engine '$(sed -n 2p "$WORK/case4.out")')" \
      "$([ "$(sed -n 2p "$WORK/case4.out")" = "claude" ] && echo 0 || echo 1)"
check "a codex-down stub does not reach a claude-only chain" \
      "$([ -e "$WORK/case4.md.codex-failed" ] && echo 1 || echo 0)"

# ---------------------------------------------------------------------------
# 5. reviewer_stamp is an allowlist, both directions
# ---------------------------------------------------------------------------
echo "== 5. reviewer_stamp refuses what no consumer accepts =="
check "codex + review mints codex-review" \
      "$([ "$(reviewer_stamp codex review)" = "codex-review" ] && echo 0 || echo 1)"
check "claude + adversarial mints claude-adversarial" \
      "$([ "$(reviewer_stamp claude adversarial)" = "claude-adversarial" ] && echo 0 || echo 1)"
check "the role defaults to review" \
      "$([ "$(reviewer_stamp claude)" = "claude-review" ] && echo 0 || echo 1)"
# THE REFUSALS ARE THE POINT. Interpolating whatever it is handed would let a
# typo'd engine mint a stamp findings_writer.py then refuses downstream, where
# the cause is three scripts away from the mistake.
check "an unknown engine is refused" \
      "$(reviewer_stamp gemini review >/dev/null 2>&1 && echo 1 || echo 0)"
check "an unknown role is refused" \
      "$(reviewer_stamp codex rubberstamp >/dev/null 2>&1 && echo 1 || echo 0)"
check "an empty engine is refused" \
      "$(reviewer_stamp "" review >/dev/null 2>&1 && echo 1 || echo 0)"
# Every value it CAN mint is one the two findings consumers already accept. Read
# out of their source, not retyped here: a list typed into a test is a second
# definition that drifts.
STAMP_CONSUMERS=0
for src in "$SCRIPTS/../../../plugins/prd-os/scripts/findings_writer.py" \
           "$SCRIPTS/../../../plugins/kipi-dsse/scripts/issue_findings.py"; do
  [ -f "$src" ] || continue
  STAMP_CONSUMERS=$((STAMP_CONSUMERS + 1))
  for e in codex claude; do
    for r in review adversarial; do
      s="$(reviewer_stamp "$e" "$r")"
      check "$(basename "$src") accepts the stamp '$s'" \
            "$(grep -q -- "$s" "$src" && echo 0 || echo 1)"
    done
  done
done
check "at least one findings consumer was actually read (found $STAMP_CONSUMERS)" \
      "$([ "$STAMP_CONSUMERS" -ge 1 ] && echo 0 || echo 1)"

# ---------------------------------------------------------------------------
# 6. a missing dispatcher refuses by name instead of counting as an outage
# ---------------------------------------------------------------------------
echo "== 6. an engine nobody can run is a wiring defect, not an outage =="
(
  setup_engines
  resolve_reviewer "$WORK/case6.md" gemini 2>"$WORK/case6.err"
  printf '%s\n%s\n' "$?" "${REVIEWER_FAILED:-<empty>}" > "$WORK/case6.out"
)
check "the refusal exits 78, not an engine's rc (got '$(sed -n 1p "$WORK/case6.out")')" \
      "$([ "$(sed -n 1p "$WORK/case6.out")" = "78" ] && echo 0 || echo 1)"
check "the missing engine is NOT recorded as having failed a review" \
      "$([ "$(sed -n 2p "$WORK/case6.out")" = "<empty>" ] && echo 0 || echo 1)"
check "the refusal names the engine it could not run" \
      "$(grep -q 'gemini' "$WORK/case6.err" && echo 0 || echo 1)"

# ---------------------------------------------------------------------------
# 7. WIRING: the agent must actually USE the resolver
#    Everything above tests the lib. None of it proves pr-review-agent.sh calls
#    it, and a correct helper nobody invokes is precisely the defect this issue
#    exists to remove -- one layer up.
# ---------------------------------------------------------------------------
echo "== 7. the shipped agent is wired to the one resolver =="
check "pr-review-agent.sh calls resolve_reviewer" \
      "$(grep -q 'resolve_reviewer "\$REVIEW"' "$AGENT" && echo 0 || echo 1)"
check "the lib defines resolve_reviewer exactly once" \
      "$([ "$(grep -c '^resolve_reviewer()' "$LIB")" = "1" ] && echo 0 || echo 1)"
check "the lib defines reviewer_dispatch_codex exactly once" \
      "$([ "$(grep -c '^reviewer_dispatch_codex()' "$LIB")" = "1" ] && echo 0 || echo 1)"
check "the agent defines its claude dispatcher so the resolver can find it" \
      "$(grep -q '^reviewer_dispatch_claude()' "$AGENT" && echo 0 || echo 1)"
# THE DoR's OWN CHECK, PINNED. The agent constructing its own run of the codex
# binary is the four-implementations shape; one place knows those flags now.
check "pr-review-agent.sh constructs no codex run of its own" \
      "$(grep -q 'codex exec' "$AGENT" && echo 1 || echo 0)"
# The pre-fix spelling, named, so a revert cannot pass silently.
check "pr-review-agent.sh no longer dispatches through run_engine" \
      "$(grep -qE '\brun_engine (claude|codex)\b' "$AGENT" && echo 1 || echo 0)"
check "the record writer reads the resolver rather than the invocation flag" \
      "$(grep -q '"engine": ran_engine' "$AGENT" && echo 0 || echo 1)"

echo
if [ "$FAIL" = "0" ]; then
  echo "PASS: $PASS/$((PASS + FAIL)) reviewer-resolver checks"
  exit 0
fi
echo "FAIL: $FAIL of $((PASS + FAIL)) reviewer-resolver checks failed"
exit 1
