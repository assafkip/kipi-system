#!/usr/bin/env bash
# The review chain (RULE-2026-12-19-ROUTE, ASK-7393) and its fork (ASK-7844): a change with
# code goes to Codex primary, Codex secondary, Kimi with a shell, Opus; text only goes to Kimi.
#
# Founder, 2026-12-22: "If we need a model with tools, it should be Opus, and there should be
# a fork saying, 'Does this need tools? Go to Opus. Does this not need tools? Go to Kimi or
# the other one.'"
#
# WHAT IS PINNED, through the real pr-review-agent.sh, fleet-run.sh, bedrock_review.py
# and model_route.py reading the real model-routing.json, with stub codex, aws and
# claude that each can fail:
#   A. primary Codex answers        -> reviewed_by codex:primary, no claude call, not degraded
#   B. primary out of credit        -> secondary reviews, reviewed_by codex:secondary
#   C. both Codex logins out        -> Opus reviews, not degraded, Bedrock never called
#   C2. text-only change            -> Kimi reviews through Converse, with the PR diff inlined
#   C3. mixed or unread file list   -> a seat with tools
#   C4. code renamed to text earlier -> a later round still goes to a seat with tools
#   C2b. text that Kimi built     -> Opus, never Kimi on its own work
#   C5. code, Codex out, Kimi's test receipt there -> Kimi reviews with a shell, Opus reads second
#   D. text-only, Kimi unreachable  -> the Claude seat reviews, record degraded=false
#   E. no Codex login on the machine -> both skipped (exit 76), Opus reviews
# No network, no real model, no live state: HOME and KIPI_STATE_DIR are temp dirs.
set -uo pipefail
export KIPI_FLEET_API_KEYS=0
export KIPI_REVIEW_EARLY=0   # the early read has a case of its own, K; every other case counts Kimi's calls without it
unset KIPI_ROUTE_SEAT KIPI_TARGET_REPO KIPI_REVIEW_ENGINE KIPI_REVIEW_PRIMARY_ENGINE KIPI_REVIEW_MAX_ROUNDS 2>/dev/null || true

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
SRC_DIR="$ROOT/q-system/.q-system/scripts"
PASS=0
fail() { echo "FAIL: $1" >&2; exit 1; }
ok()   { PASS=$((PASS + 1)); echo "  ok: $1"; }

REAL_GIT="$(command -v git)" || fail "git not on PATH"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

G() { git -c user.email=t@t.t -c user.name=t "$@"; }
STUB="$WORK/bin"; mkdir -p "$STUB"
SK="$WORK/skel/q-system/.q-system"
mkdir -p "$SK/scripts"
git init -q "$WORK/skel"
echo "base" > "$WORK/skel/FILE.txt"
cp "$SRC_DIR/pr-review-agent.sh" "$SRC_DIR/pr-verdict-lib.sh" "$SRC_DIR/repo-slug-lib.sh" \
   "$SRC_DIR/env-failure-lib.sh" "$SRC_DIR/reviewer-token-lib.sh" "$SRC_DIR/review-lean-lib.sh" \
   "$SRC_DIR/model_route.py" "$SRC_DIR/fleet-run.sh" "$SRC_DIR/bedrock_review.py" \
   "$SRC_DIR/review-tier.py" "$SRC_DIR/review-risk-lib.sh" "$SK/scripts/"
# The real table, so the chain under test is the one production reads.
cp "$ROOT/q-system/.q-system/model-routing.json" "$SK/"
# STUB_ROUNDS / STUB_ALLOW put one run past its review cap (G5); unset, no cap ever.
# Only the counts are made up: `tools` and `record` go to the real script.
printf '%s\n' '#!/usr/bin/env python3' 'import os, sys' \
  "if sys.argv[1] in ('tools', 'record'): os.execv(sys.executable, [sys.executable, '$SRC_DIR/review-rounds.py'] + sys.argv[1:])" \
  'print({"allow": os.environ.get("STUB_ALLOW", "99"), "count": os.environ.get("STUB_ROUNDS", "0")}.get(sys.argv[1], ""))' > "$SK/scripts/review-rounds.py"
G -C "$WORK/skel" add -A; G -C "$WORK/skel" commit -q -m "control code"
git -C "$WORK/skel" update-ref refs/remotes/origin/main HEAD   # every review tree has it; built_by reads from there
git -C "$WORK/skel" branch -M main
git -C "$WORK/skel" remote add origin "https://github.com/example-owner/example-repo.git"
git -C "$WORK/skel" checkout -q -b pr-branch
AGENT="$SK/scripts/pr-review-agent.sh"

cat > "$STUB/gh" <<EOF
#!/usr/bin/env bash
case "\$*" in
  *"pr view"*"headRefOid"*) printf '%s\t%s\n' "\$(cat "$WORK/head")" "a PR title" ;;
  *"pr view"*"baseRefName"*) echo main ;;
  *"pr view"*"headRefName,title"*) if [ -s "$WORK/built" ]; then printf 'pr-branch\ta PR title\n'; else echo x; fi ;;
  *"pr view"*)               echo "DESCRIPTION_UNIQUE_7393 \$(cat "$WORK/ticket" 2>/dev/null)" ;;
  *"pr diff"*"--name-only"*) cat "$WORK/names" ;;
  *"pr diff"*)              cat "$WORK/heads" 2>/dev/null; echo "+WORK_LINE_UNIQUE_7393" ;;
  *"pr comment"*)           echo "https://github.com/example-owner/example-repo/pull/1#issuecomment-1" ;;
  *"api"*)                  printf '%s\n' "\$*" >> "$WORK/api.calls"; echo '{}' ;;
esac
exit 0
EOF
APPROVE='VERDICT: APPROVE
FINDINGS:
END FINDINGS'
REJECT='VERDICT: REQUEST CHANGES
FINDINGS:
major|SECOND_SEAT_FINDING_7787 breaks the job|FILE.txt:1
END FINDINGS'
# codex: behaviour per login, read from a mode file named for its CODEX_HOME.
cat > "$STUB/codex" <<EOF
#!/usr/bin/env bash
acct="\$(basename "\${CODEX_HOME:-none}")"
echo "\$acct" >> "$WORK/codex.calls"; printf '%s\n' "\$*" > "$WORK/codex.prompt"
case "\$(cat "$WORK/mode.\$acct" 2>/dev/null)" in
  ok)     printf '%s\n' "$APPROVE" ;;
  reject) printf '%s\n' "$REJECT" ;;
  dead)   echo "ERROR: Your workspace is out of credits. Add credits to continue."; exit 1 ;;
  credit) echo "ERROR worker quit: another login failed"; echo "error: your workspace is out of credits"
          echo "    except ReceiptError as exc:" ;;
  plan)   printf 'I read it first.\nFINDINGS:\nEND FINDINGS\nWaiting for OK to execute the review plan.\n' ;;
  cut)    printf '2026-12-24T15:22:15.782141Z ERROR rmcp::transport::worker: worker quit\nFINDINGS:\n    except ReceiptError as exc:\n' ;;
  *)      echo "codex crashed"; exit 1 ;;
esac
EOF
# aws: the Converse call. Keeps the request so the inlined diff can be checked.
cat > "$STUB/aws" <<EOF
#!/usr/bin/env bash
for a in "\$@"; do case "\$a" in file://*) cp "\${a#file://}" "$WORK/converse.req" ;; esac; done
echo call >> "$WORK/aws.calls"
if [ -f "$WORK/kimi.hold" ]; then
  echo "\$\$" > "$WORK/kimi.pid"; sleep 900 & echo "\$!" > "$WORK/kimi.sleep.pid"; wait
fi
[ "\$(cat "$WORK/mode.kimi")" = "ok" ] || { echo "aws: [ERROR]: could not connect" >&2; exit 254; }
if grep -q toolConfig "$WORK/converse.req" && ! grep -q toolResult "$WORK/converse.req"; then
  echo '{"stopReason":"tool_use","output":{"message":{"role":"assistant","content":[{"toolUse":{"toolUseId":"t1","name":"bash","input":{"command":"cat FILE.txt"}}}]}}}'; exit 0
fi
python3 -c 'import json,sys; print(json.dumps({"output":{"message":{"content":[{"reasoningContent":{"reasoningText":{"text":"x"}}},{"text":sys.argv[1]}]}}}))' "\$(cat "$WORK/kimi.says" 2>/dev/null || printf '%s\n' "$APPROVE")"
EOF
cat > "$STUB/claude" <<EOF
#!/usr/bin/env bash
echo call >> "$WORK/claude.calls"
printf '%s\n' "$APPROVE"
EOF
printf '#!/usr/bin/env bash\nexit 0\n' > "$STUB/notify"
printf '#!/usr/bin/env bash\necho "$KIPI_ROUTE_SEAT $*" >> "%s/kick.calls"\n' "$WORK" > "$STUB/kick"
# kick.refuse: the seat already answered with a refusal, so the kick demotes the record (G9c).
cat >> "$STUB/kick" <<KICK
[ -f "$WORK/kick.refuse" ] && python3 - "$WORK/home/.config/kipi/pr-reviews/example-owner_example-repo__pr-1.verdict.json" <<'PY'
import json, sys
p = sys.argv[1]; d = json.load(open(p))
d["primary_verdict"] = d.get("verdict"); d["verdict"] = "REQUEST CHANGES"
json.dump(d, open(p, "w"))
PY
exit 0
KICK
echo "src/app.py" > "$WORK/names"
# pr-review-agent.sh waits 3 s between its two reads of the PR head. The stubbed head moves only
# between runs, so only that wait returns at once here; both reads still run (ASK-8014).
printf '#!/bin/sh\n[ "$*" = 3 ] || exec /bin/sleep "$@"\n' > "$STUB/sleep"
chmod +x "$STUB"/*
export PATH="$STUB:$PATH" KIPI_AWS_BIN="$STUB/aws" KIPI_RISK_SECOND_SEAT_KICK="$STUB/kick"
[ "$(command -v git)" = "$REAL_GIT" ] || fail "git was shadowed by a stub"

REVIEWS="$WORK/home/.config/kipi/pr-reviews"
REC="$REVIEWS/example-owner_example-repo__pr-1.verdict.json"
n=0
run_case() {  # run_case <primary> <secondary> <kimi> [nologin]
  n=$((n+1))
  rm -rf "$WORK/home" "$WORK/state" "$WORK"/*.calls "$WORK/converse.req" "$WORK/api.calls"
  mkdir -p "$WORK/home/.codex" "$WORK/home/.codex-alt"
  if [ "${4:-}" != "nologin" ]; then
    : > "$WORK/home/.codex/auth.json"; : > "$WORK/home/.codex-alt/auth.json"
  fi
  echo "$1" > "$WORK/mode..codex"; echo "$2" > "$WORK/mode..codex-alt"; echo "$3" > "$WORK/mode.kimi"
  # What the build door wrote about this branch, for the cases that name a builder.
  [ ! -s "$WORK/built" ] || { mkdir -p "$WORK/state"; printf '2026-12-26T22:31:19Z build model=%s seconds=1 rc=0 edited=1 ticket=none repo=example-repo branch=pr-branch\n' "$(cat "$WORK/built")" > "$WORK/state/fleet-run.log"; }
  echo "WORK_LINE $n" >> "$WORK/skel/FILE.txt"; G -C "$WORK/skel" commit -q -am "work $n"
  git -C "$WORK/skel" rev-parse HEAD > "$WORK/head"
  ( cd "$WORK/skel" && HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" KIPI_NOTIFY="$STUB/notify" \
      exec bash "$AGENT" 1 --engine "${CASE_ENGINE:-claude}" --post ) > "$WORK/out.$n" 2>&1 &
  _review_pid=$!; [ -z "${CASE_PID_FILE:-}" ] || echo "$_review_pid" > "$CASE_PID_FILE"
  wait "$_review_pid"
  echo $? > "$WORK/out.$n.rc"
}
field() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get(sys.argv[2]))' "${REC_AT:-$REC}" "$1"; }
calls() { local n; n=$(grep -c . "$WORK/$1.calls" 2>/dev/null); echo "${n:-0}"; }

# One case alone, for an order's own check: a whole pass took 519 s on a busy Mac (ASK-7973).
if [ "${1:-}" = H ]; then
  eval "$(sed -n '/^# H\. /,/^# H ends/p' "$SRC_DIR/test/test-review-chain.sh")"
  [ "$PASS" = 1 ] || fail "H: its block was not found in this file"
  echo "PASS: $PASS case"; exit 0
fi
if [ "${1:-}" = K ]; then
  eval "$(sed -n '/^# K\. /,/^# K ends/p' "$SRC_DIR/test/test-review-chain.sh")"
  [ "$PASS" = 1 ] || fail "K: its block was not found in this file"
  echo "PASS: $PASS case"; exit 0
fi
if [ "${1:-}" = G4b ]; then
  echo "automation/com.kipi.example-job.plist" > "$WORK/names"
  eval "$(sed -n '/^# G4b\. /,/^# G5\. /p' "$SRC_DIR/test/test-review-chain.sh")"
  [ "$PASS" = 1 ] || fail "G4b: its block was not found in this file"
  echo "PASS: $PASS case"; exit 0
fi

run_case ok credit fail
[ -s "$REC" ] || fail "A: no verdict record:
$(tail -20 "$WORK/out.$n")"
[ "$(field reviewed_by)" = "codex:primary/gpt-6-astra" ] || fail "A: reviewed_by=$(field reviewed_by):
$(grep -i 'chain\|review written' "$WORK/out.$n")"
[ "$(field degraded)" = "False" ] || fail "A: degraded=$(field degraded)"
[ "$(calls claude)" = 0 ] || fail "A: claude was called although Codex primary answered"
[ "$(field seats_failed)" = None ] && [ ! -e "$WORK/state/review-seats-health.log" ] || fail "A: a failed seat is named although none failed"
[ "$(field tools)" = True ] && grep -q '"tools": true' "$REVIEWS/.work-rounds.jsonl" || fail "A: the record or the round's row does not say that Codex had tools: $(field tools)"
ok "A: Codex primary reviews; no Claude call"

run_case credit ok fail
[ "$(field reviewed_by)" = "codex:secondary/gpt-6-astra" ] || fail "B: reviewed_by=$(field reviewed_by):
$(grep -i 'chain' "$WORK/out.$n")"
[ "$(cat "$WORK/codex.calls" | tr '\n' ' ')" = ".codex .codex-alt " ] || fail "B: logins tried: $(cat "$WORK/codex.calls")"
[ "$(calls claude)" = 0 ] || fail "B: claude was called"
case "$(field seats_failed)" in *"codex:primary rc="*"out of credits"*) ;; *) fail "B: the record does not name the failed seat and its error: $(field seats_failed)" ;; esac
[ "$(grep -c "codex:primary rc=.*out of credits" "$WORK/state/review-seats-health.log")" = 1 ] || fail "B: no health line for the failed seat"
ok "B: primary out of credit -> Codex secondary reviews; record and health log name the seat and the error"

run_case credit credit ok
[ "$(field reviewed_by)" = "claude-opus-5-6" ] || fail "C: reviewed_by=$(field reviewed_by):
$(grep -i 'chain\|bedrock' "$WORK/out.$n")"
[ "$(calls aws)" = 0 ] || fail "C: a seat with no tools was called on a code change ($(calls aws) Bedrock calls)"
[ "$(calls claude)" = 1 ] || fail "C: claude calls=$(calls claude)"
[ "$(field degraded)" = "False" ] || fail "C: Opus on a code change was stamped degraded"
grep -q "claude:seat (claude-opus-5-6) takes the review" "$WORK/out.$n" || fail "C: the log does not say who took it"
ok "C: code change, both Codex logins out, Kimi up -> Opus reviews, not degraded, 0 Bedrock calls"

# C2. The text side of the fork: nothing to run, so the seat with no tools gives the verdict.
echo "docs/FILE.md" > "$WORK/names"
run_case ok ok ok
[ "$(field tools)" = False ] || fail "C2: Kimi read text with no tools, the record says $(field tools)"
[ "$(field reviewed_by)" = "bedrock:us.moonshotai.kimi-k3.1" ] || fail "C2: reviewed_by=$(field reviewed_by):
$(grep -i 'chain\|bedrock' "$WORK/out.$n")"
grep -q "WORK_LINE_UNIQUE_7393" "$WORK/converse.req" || fail "C2: the PR diff was not inlined into the Converse request"
grep -q "DESCRIPTION_UNIQUE_7393" "$WORK/converse.req" || fail "C2: the PR description was not inlined into the Converse request"
grep -q '"us.moonshotai.kimi-k3.1"' "$WORK/converse.req" || fail "C2: Converse asked for another model"
[ "$(field degraded)" = "False" ] || fail "C2: a Kimi review was stamped degraded"
[ "$(calls claude)$(calls codex)" = 00 ] || fail "C2: claude=$(calls claude) codex=$(calls codex) calls on a text-only change"
ok "C2: text-only change -> Kimi reviews through Converse with the diff inlined"

# C2b. The same text, built by Kimi: it has no other reader in that chain, so Opus steps in.
G -C "$WORK/skel" commit -q --allow-empty -m "Kimi build edits, committed by the worker (ASK-1)"
run_case ok ok ok
[ ! -e "$WORK/converse.req" ] && [ "$(field reviewed_by)$(field degraded)" = "claude-opus-5-6False" ] || fail "C2b: Kimi's own text was read by $(field reviewed_by)"
case "$(field seats_failed)" in *"built this change"*) ;; *) fail "C2b: the record does not say why Kimi was passed over: $(field seats_failed)" ;; esac
git -C "$WORK/skel" update-ref refs/remotes/origin/main HEAD
ok "C2b: text that Kimi built -> Opus reviews, and the record says why"

# C3. One code file among the text files, and a list that could not be read: both need tools.
printf 'docs/FILE.md\nautomation/new.conf\n' > "$WORK/names"
run_case credit credit ok
[ "$(calls aws)$(calls claude)" = 01 ] || fail "C3: mixed change: aws=$(calls aws) claude=$(calls claude)"
: > "$WORK/names"
run_case ok credit ok
[ "$(field reviewed_by)" = "codex:primary/gpt-6-astra" ] || fail "C3: empty file list: reviewed_by=$(field reviewed_by)"
ok "C3: one code file among text, or no file list -> a seat with tools"

# C4. Code renamed to text in round 1, one more text file in round 2: --name-only and the
# delta both show text only, and the whole PR's diff still names the code file.
echo "docs/guard.txt" > "$WORK/names"
{ echo "diff --git a/guard.py b/docs/guard.txt"; echo "similarity index 100%"; } > "$WORK/heads"
run_case ok ok ok
( cd "$WORK/skel" && echo note > note.md && G add -A && G commit -q -m "a note" && git rev-parse HEAD > "$WORK/head" )
sleep 1; : > "$WORK/aws.calls"
( cd "$WORK/skel" && HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" KIPI_NOTIFY="$STUB/notify" \
    bash "$AGENT" 1 --engine claude --post ) > "$WORK/out.c4" 2>&1
rm -f "$WORK/heads"
grep -q "delta: reviewing only" "$WORK/out.c4" || fail "C4: round 2 was not a delta round, so this proves nothing:
$(tail -8 "$WORK/out.c4")"
[ "$(calls aws)" = 0 ] && [ "$(field reviewed_by)" = "codex:primary/gpt-6-astra" ] || fail "C4: round 2 read by $(field reviewed_by), Bedrock calls=$(calls aws)"
ok "C4: code renamed to text in an earlier round -> the later round still goes to a seat with tools"

# C5. The same Kimi with its test receipt, the one switch (ASK-7844). The box is macOS only, so
# elsewhere this pins the other half: no closed box, no review by Kimi, and Opus takes it.
# Then a HIGH change Kimi read first: the second read is never Kimi again.
echo "automation/com.kipi.example-job.plist" > "$WORK/names"
cp "$ROOT/q-system/.q-system/kimi-tools-test.json" "$SK/"
# First the two it may not read: its own code under the lane's own subject (PR 1111, 2026-12-26:
# Kimi built it and approved it alone), and code nobody recorded a builder for.
for _built in bedrock:us.moonshotai.kimi-k3.1 ""; do
  printf '%s' "$_built" > "$WORK/built"
  run_case credit credit ok
  [ "$(calls aws)$(field reviewed_by)" = 0claude-opus-5-6 ] || fail "C5a: built by '${_built:-nobody named}', read by $(field reviewed_by), Bedrock calls=$(calls aws)"
  case "$_built$(field seats_failed)" in bedrock*"built this change"*|*"no record of who built"*) ;; *) fail "C5a: the record does not say why Kimi was passed over: $(field seats_failed)" ;; esac
done
ok "C5a: code Kimi built, or with no record of its builder -> Kimi is not asked, Opus reviews"
echo bedrock:us.amazon.ergo-1.0 > "$WORK/built"
run_case credit credit ok
if [ "$(uname)" = Darwin ]; then
  [ "$(field tools)" = True ] || fail "C5: Kimi read in a shell, the record says tools=$(field tools)"
  [ "$(field reviewed_by)" = "bedrock:us.moonshotai.kimi-k3.1" ] || fail "C5: reviewed_by=$(field reviewed_by):
$(tail -20 "$WORK/out.$n"; cat "$WORK/state/fleet-run.log" 2>/dev/null)"
  grep -q "WORK_LINE $n" "$WORK/converse.req" || fail "C5: the command's output did not go back to Kimi"
  [ "$(calls claude)" = 0 ] || fail "C5: Opus was called although Kimi answered"
  : > "$WORK/aws.calls"
  ( cd "$WORK/skel" && HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" KIPI_NOTIFY="$STUB/notify" \
      bash "$AGENT" 1 --engine codex --post ) > "$WORK/out.c5" 2>&1
  _r2="$(REC_AT="$REVIEWS/codex/example-owner_example-repo__pr-1.verdict.json" field reviewed_by)"
  [ "$_r2" = "claude-opus-5-6" ] && [ "$(calls aws)" = 0 ] || fail "C5: second read by $_r2, Bedrock calls=$(calls aws)"
  ok "C5: code, Codex out, receipt there -> Kimi reviews with a shell, and Opus gives the second read"
else
  [ "$(field reviewed_by)" = "claude-opus-5-6" ] && [ "$(calls aws)" = 0 ] || fail "C5: no box here, reviewed_by=$(field reviewed_by), Bedrock calls=$(calls aws)"
  ok "C5: code, Codex out, receipt there, no closed box -> Kimi is not asked, Opus reviews"
fi
: > "$WORK/built"
command rm -f "$SK/kimi-tools-test.json"

echo "docs/FILE.md" > "$WORK/names"
run_case ok ok fail
[ "$(field degraded)$(field reviewed_by)" = "Falseclaude-opus-5-6" ] || fail "D: degraded=$(field degraded) reviewed_by=$(field reviewed_by):
$(tail -20 "$WORK/out.$n")"
[ "$(calls claude)" = 1 ] || fail "D: claude calls=$(calls claude)"
[ "$(calls aws)" -ge 1 ] || fail "D: Kimi was never tried before the Claude seat"
case "$(field seats_failed)" in *"bedrock:us.moonshotai.kimi-k3.1 rc=75: "*"could not connect"*) ;; *) fail "D: the record does not say what stopped Kimi: $(field seats_failed)" ;; esac
ok "D: text-only change, Kimi down -> the Claude seat reviews as a seat of its own, not DEGRADED"

echo "src/app.py" > "$WORK/names"
run_case ok ok ok nologin
[ ! -f "$WORK/codex.calls" ] || fail "E: codex ran with no login on the machine"
[ "$(calls aws)$(calls claude)" = 01 ] || fail "E: aws=$(calls aws) claude=$(calls claude)"
[ "$(field degraded)" = "False" ] || fail "E: Opus on a code change was stamped degraded"
ok "E: no Codex login -> skipped (exit 76), Opus reviews the code change"

# F. `--engine codex` walks the same chain (PR #1278 round 1, major: it used to fall
# from an unavailable primary straight to Opus). Its record sits in the codex subdir.
CASE_ENGINE=codex REC_AT="$REVIEWS/codex/example-owner_example-repo__pr-1.verdict.json" run_case credit ok fail
REC_AT="$REVIEWS/codex/example-owner_example-repo__pr-1.verdict.json"
[ -s "$REC_AT" ] || fail "F: no codex-engine verdict record:
$(tail -15 "$WORK/out.$n")"
[ "$(field reviewed_by)" = "codex:secondary/gpt-6-astra" ] || fail "F: reviewed_by=$(field reviewed_by):
$(grep -i 'chain\|fallback' "$WORK/out.$n")"
[ "$(calls claude)" = 0 ] || fail "F: the codex engine fell to claude with the second login available"
ok "F: --engine codex, primary out of credit -> Codex secondary reviews, no Opus"
unset REC_AT

# H. A dead seat is remembered (ASK-3829 S2): the second review does not call it again, its
# record says why, and the health log keeps one reason.
echo "src/app.py" > "$WORK/names"
run_case dead dead fail
echo "more" >> "$WORK/skel/FILE.txt"; G -C "$WORK/skel" commit -q -am "more"; git -C "$WORK/skel" rev-parse HEAD > "$WORK/head"
( cd "$WORK/skel" && HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" KIPI_NOTIFY="$STUB/notify" \
    bash "$AGENT" 1 --engine claude --post ) > "$WORK/out.h" 2>&1
[ "$(calls codex)$(calls claude)" = 22 ] || fail "H: two reviews made $(calls codex) Codex and $(calls claude) Claude calls, not 2 and 2:
$(tail -8 "$WORK/out.h")"
[ "$(field reviewed_by)$(field degraded)" = "claude-opus-5-6False" ] || fail "H: read by $(field reviewed_by), degraded=$(field degraded)"
case "$(field seats_failed)" in *"codex:primary rc=77: "*"out of credits"*) ;; *) fail "H: the record does not say why the seat was skipped: $(field seats_failed)" ;; esac
[ "$(grep -c "codex:primary" "$WORK/state/review-seats-health.log")" = 1 ] || fail "H: not one reason in the health log"
[ "$(ls "$REVIEWS" | grep -c 'codex-primary-failed$')" = 1 ] || fail "H: the skipped seat left a failed answer of its own"
ok "H: two reviews with both Codex logins dead -> one call for each login"
# H ends.

# F1. A seat that stops half way: the health line says that, never a line of the code it read.
run_case cut ok fail
case "$(field seats_failed)" in *"codex:primary rc=0: it ended without a complete FINDINGS block"*) ;; *) fail "F1: $(field seats_failed)" ;; esac
run_case plan ok fail
case "$(field seats_failed)" in *"codex:primary rc=0: it answered, but with no review"*) ;; *) fail "F1: $(field seats_failed)" ;; esac
ok "F1: a review cut off half way is named as that, and one that waits for an OK as that"

# F2. A HIGH change with both Codex logins out still gets its two reads: Opus holds it, and
# the second seat is the table's other Claude model, not the same one again (which was
# withdrawn as "same model" and sent every such PR to cap-ladder) and not Kimi.
echo "automation/com.kipi.example-job.plist" > "$WORK/names"
run_case credit credit ok
[ "$(field reviewed_by)" = "claude-opus-5-6" ] || fail "F2: first read by $(field reviewed_by)"
: > "$WORK/api.calls"
( cd "$WORK/skel" && HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" KIPI_NOTIFY="$STUB/notify" \
    bash "$AGENT" 1 --engine codex --post ) > "$WORK/out.f2" 2>&1
SEAT_REC="$REVIEWS/codex/example-owner_example-repo__pr-1.verdict.json"
[ "$(REC_AT="$SEAT_REC" field reviewed_by)" = "claude-opus-5-5" ] || fail "F2: second read by $(REC_AT="$SEAT_REC" field reviewed_by):
$(tail -8 "$WORK/out.f2")"
[ "$(calls aws)" = 0 ] || fail "F2: Bedrock was called on a code change"
[ "$(grep -c "codex:primary rc=" "$WORK/state/review-seats-health.log")$(grep -c "codex:secondary rc=" "$WORK/state/review-seats-health.log")" = 11 ] || fail "F2: not one health line a day for each seat: $(cat "$WORK/state/review-seats-health.log")"
grep "context=kipi/reviewer-approved" "$WORK/api.calls" | tail -1 | grep -q "state=success" || fail "F2: two reads did not release the hold:
$(grep -i 'risk\|status' "$WORK/out.f2")"
ok "F2: HIGH change, both Codex out -> claude-opus-5-6 then claude-opus-5-5, hold released"

# F3. Codex gave the first read, so the second one is Opus, also with Codex up. The seat the
# hold starts carries KIPI_ROUTE_SEAT=claude; Codex primary used to read its own approval there.
for _second in ok credit; do
  run_case "$_second" ok ok
  case "$(field reviewed_by)" in codex:*) ;; *) fail "F3: first read by $(field reviewed_by)" ;; esac
  : > "$WORK/api.calls"; : > "$WORK/codex.calls"
  ( cd "$WORK/skel" && HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" KIPI_NOTIFY="$STUB/notify" KIPI_ROUTE_SEAT=claude \
      bash "$AGENT" 1 --engine codex --post ) > "$WORK/out.f3" 2>&1
  [ "$(REC_AT="$SEAT_REC" field reviewed_by)" = "claude-opus-5-6" ] && [ "$(calls codex)" = 0 ] \
    || fail "F3: second read by $(REC_AT="$SEAT_REC" field reviewed_by), codex calls=$(calls codex):
$(tail -8 "$WORK/out.f3")"
  [ "$(REC_AT="$SEAT_REC" field degraded)" = "False" ] || fail "F3: Opus as the second seat was stamped degraded"
  grep "context=kipi/reviewer-approved" "$WORK/api.calls" | tail -1 | grep -q "state=success" || fail "F3: the hold was not released"
done
ok "F3: HIGH change, Codex read first -> Opus is the second read, not Codex again"

# F4, F5. A push landed during the first read, so the seat finds no first read at the head it
# reviews. KIPI_RISK_SEAT_SHA is what the hold's launcher sets. After Codex the second read is
# Opus, never Codex primary; after Opus, with Codex out, it is the other Opus, never the same.
moved_head() {  # moved_head <case> <codex> <seat> <the second reader>
run_case "$2" "$2" ok
python3 - "$REC" <<'PY'
import json, sys
d = json.load(open(sys.argv[1])); d["head_sha"] = "0" * 40
json.dump(d, open(sys.argv[1], "w"))
PY
: > "$WORK/codex.calls"
( cd "$WORK/skel" && HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" KIPI_NOTIFY="$STUB/notify" KIPI_ROUTE_SEAT="$3" \
    KIPI_RISK_SEAT_SHA="$(printf '0%.0s' $(seq 40))" bash "$AGENT" 1 --engine codex --post ) > "$WORK/out.f4" 2>&1
[ "$(REC_AT="$SEAT_REC" field reviewed_by)" = "$4" ] && { [ "$2" = credit ] || [ "$(calls codex)" = 0 ]; } \
  || fail "$1: second read by $(REC_AT="$SEAT_REC" field reviewed_by), codex calls=$(calls codex):
$(tail -8 "$WORK/out.f4")"
}
moved_head F4 ok claude claude-opus-5-6
ok "F4: the head moved while Codex read -> the second seat is still Opus"
moved_head F5 credit "" claude-opus-5-5
ok "F5: the head moved while Opus read, Codex out -> the second seat is the other Opus"

# G. Approval by risk (ASK-7787). A change touching a launchd plist gets the reviewer's
# APPROVE, but kipi/reviewer-approved is posted PENDING with "risk hold" and the second
# seat is kicked on a different seat (the approver was Codex, so the Claude seat).
# The same run on a docs-only change posts success. Through the real agent and lib.
status_of() { grep "context=kipi/reviewer-approved" "$WORK/api.calls" 2>/dev/null | grep -oE "state=[a-z]+" | tail -1; }
echo "automation/com.kipi.example-job.plist" > "$WORK/names"
run_case ok credit fail
[ "$(field verdict)" = "APPROVE" ] || fail "G: verdict=$(field verdict)"
[ "$(status_of)" = "state=pending" ] || fail "G: plist change got $(status_of), want pending:
$(grep -i 'risk\|status' "$WORK/out.$n")"
grep "context=kipi/reviewer-approved" "$WORK/api.calls" | grep -q "risk hold (high launchd" || fail "G: no risk-hold description:
$(cat "$WORK/api.calls")"
grep -q "^claude 1 " "$WORK/kick.calls" 2>/dev/null || fail "G: second seat not kicked on the claude seat: $(cat "$WORK/kick.calls" 2>/dev/null)"
ok "G: plist change, one approval -> PENDING risk hold, second seat kicked on another seat"

# G3. The consumer of the hold: the advisory engine reviews the SAME head from another
# MODEL (the Claude seat on the codex engine, not the Codex primary that approved) and its
# approval promotes kipi/reviewer-approved to success. Same home, so the gating record
# from G is read. Codex secondary would be the same model and is no second signal.
: > "$WORK/api.calls"
echo "credit" > "$WORK/mode..codex"; echo "ok" > "$WORK/mode..codex-alt"
( cd "$WORK/skel" && HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" KIPI_NOTIFY="$STUB/notify" \
    KIPI_ROUTE_SEAT=claude KIPI_REVIEW_SEAT=claude bash "$AGENT" 1 --engine codex --post ) > "$WORK/out.g3" 2>&1
grep -q "context=kipi/codex-approved" "$WORK/api.calls" || fail "G3: the advisory engine posted nothing:
$(tail -15 "$WORK/out.g3")"
[ "$(status_of)" = "state=success" ] || fail "G3: second seat approved, reviewer-approved is $(status_of):
$(grep -i 'risk\|status' "$WORK/out.g3")"
ok "G3: a different seat approves the same head -> kipi/reviewer-approved promoted to success"

echo "docs/FILE.md" > "$WORK/names"
run_case ok credit ok
[ "$(status_of)" = "state=success" ] || fail "G2: docs change got $(status_of), want success:
$(grep -i 'risk\|status' "$WORK/out.$n")"
[ ! -s "$WORK/kick.calls" ] || fail "G2: a docs change kicked a second seat"
ok "G2: docs-only change, one approval -> success, no second seat"

# G4. The hold's other exit (ASK-7787, live on #1356 2026-12-21). The second seat says
# REQUEST CHANGES on the held head: the gating record stops saying APPROVE (it takes
# the second seat's verdict and review, so a rework reads those findings) and
# kipi/reviewer-approved goes to failure. Before this, the record kept APPROVE and every
# closer read the PR as "approved, waits on GitHub", which nothing ever ends.
echo "automation/com.kipi.example-job.plist" > "$WORK/names"
run_case ok credit fail
[ "$(status_of)" = "state=pending" ] || fail "G4: setup did not hold: $(status_of)"
: > "$WORK/api.calls"
echo "credit" > "$WORK/mode..codex"; echo "reject" > "$WORK/mode..codex-alt"
( cd "$WORK/skel" && HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" KIPI_NOTIFY="$STUB/notify" \
    bash "$AGENT" 1 --engine codex --post ) > "$WORK/out.g4" 2>&1
[ "$(field verdict)" = "REQUEST CHANGES" ] || fail "G4: gating verdict=$(field verdict), want REQUEST CHANGES:
$(grep -i 'risk\|status' "$WORK/out.g4")"
[ "$(field primary_verdict)" = "APPROVE" ] || fail "G4: primary_verdict=$(field primary_verdict)"
grep -q SECOND_SEAT_FINDING_7787 "$(field review)" || fail "G4: the gating record's review is not the second seat's: $(field review)"
[ "$(status_of)" = "state=failure" ] || fail "G4: reviewer-approved is $(status_of), want failure:
$(cat "$WORK/api.calls")"
ok "G4: second seat REQUEST CHANGES on a held head -> gating record REQUEST CHANGES with its review, status failure"

# G4b. That refusal starts the repair (ASK-7973): no run is alive when the second reader ends,
# and 7 of 8 repairs waited for the dispatcher's 15-minute clock. The stub notes the gating
# verdict it was started at, so a start before the refusal is on record fails too. A ticket a
# session's lane holds, and an approval, start nothing. linear-sync.py here is only the real
# lane_marker: a Linear call from this harness must fail, never reach the live board.
cat > "$SK/scripts/linear-sync.py" <<EOF
import importlib.util as u, sys
if __name__ == "__main__": sys.exit(1)
s = u.spec_from_file_location("real_ls", "$SRC_DIR/linear-sync.py"); m = u.module_from_spec(s); s.loader.exec_module(m)
lane_marker = m.lane_marker
EOF
cat > "$STUB/dispatch" <<EOF
#!/usr/bin/env bash
python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["verdict"])' "$REC" >> "$WORK/dispatch.calls"
EOF
chmod +x "$STUB/dispatch"; echo ASK-1 > "$WORK/ticket"
second_read() {  # second_read <reject|ok> [lane]: prints one line per start of the dispatcher
  run_case ok credit fail
  echo "credit" > "$WORK/mode..codex"; echo "$1" > "$WORK/mode..codex-alt"
  mkdir -p "$WORK/home/.config/kipi/lanes"
  [ -z "${2:-}" ] || echo '{"agent":"a session","until":"2999-01-01T00:00:00Z"}' > "$WORK/home/.config/kipi/lanes/ASK-1.json"
  ( cd "$WORK/skel" && HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" KIPI_NOTIFY="$STUB/notify" KIPI_DISPATCH_KICK="$STUB/dispatch" \
      bash "$AGENT" 1 --engine codex --issue ASK-1 --post ) > "$WORK/out.g4b" 2>&1
  cat "$WORK/dispatch.calls" 2>/dev/null
}
unset KIPI_LANES_DIR
[ "$(second_read reject)" = "REQUEST CHANGES" ] || fail "G4b: a refusal did not start the dispatcher once, after the record:
$(tail -8 "$WORK/out.g4b")"
[ -z "$(second_read reject lane)" ] || fail "G4b: the dispatcher was started for a ticket a session's lane holds"
grep -q "no dispatcher start for PR #1: lane marker: a session" "$WORK/out.g4b" || fail "G4b: no line says why nothing was started"
[ -z "$(second_read ok)" ] || fail "G4b: an approval started the dispatcher"
unlink "$SK/scripts/linear-sync.py"; unlink "$WORK/ticket"
ok "G4b: the second reader's refusal starts the dispatcher once; a lane's ticket and an approval start nothing"

# G5. The second seat refused at its review cap (live on #1345 2026-12-21): no verdict
# at this head can ever come. The gating record loses its approval (empty verdict) and
# kipi/reviewer-approved stays pending with "cap", the string pr-owner.py hands to cap-ladder.
run_case ok credit fail
: > "$WORK/api.calls"
( cd "$WORK/skel" && STUB_ROUNDS=5 STUB_ALLOW=3 HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" \
    KIPI_NOTIFY="$STUB/notify" bash "$AGENT" 1 --engine codex --post ) > "$WORK/out.g5" 2>&1
grep -q "REFUSING" "$WORK/out.g5" || fail "G5: the codex run was not refused at its cap:
$(tail -8 "$WORK/out.g5")"
[ "$(field verdict)" = "" ] || fail "G5: gating verdict=$(field verdict), want empty"
[ "$(field primary_verdict)" = "APPROVE" ] || fail "G5: primary_verdict=$(field primary_verdict)"
grep "context=kipi/reviewer-approved" "$WORK/api.calls" | tail -1 | grep -q "state=pending.*cap-ladder" \
  || fail "G5: no pending cap-ladder status on reviewer-approved:
$(cat "$WORK/api.calls")"
ok "G5: second seat refused at its cap -> approval withdrawn, reviewer-approved pending for cap-ladder"

# G5b. The SAME capped seat, when it is the process risk_kick_second_seat started for this
# head (ASK-7787, PR 1427 at 1b494733 was refused here): it gets its one read past the cap,
# and a different model's approval promotes the hold. The stamp names this pid, as the
# launcher writes it; KIPI_RISK_SEAT_SHA is what the launcher sets.
run_case ok credit fail
: > "$WORK/api.calls"
_h="$(cat "$WORK/head")"; _st="$WORK/state/risk-second-seat/example-owner/example-repo__pr-1.$_h"
mkdir -p "$(dirname "$_st")"
( cd "$WORK/skel" && printf '{"pid": %s, "starts": 1}' "$BASHPID" > "$_st" \
  && STUB_ROUNDS=5 STUB_ALLOW=3 HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" KIPI_NOTIFY="$STUB/notify" \
     KIPI_RISK_SEAT_SHA="$_h" KIPI_REVIEW_CODEX_MODEL=gpt-5.6-luna exec bash "$AGENT" 1 --engine codex --post ) > "$WORK/out.g5b" 2>&1
grep -q "second seat past the cap" "$WORK/out.g5b" || fail "G5b: the started seat was not let past its cap:
$(tail -8 "$WORK/out.g5b")"
grep -q "REFUSING" "$WORK/out.g5b" && fail "G5b: the started seat was still refused at its cap"
[ "$(status_of)" = "state=success" ] || fail "G5b: the seat's approval did not promote the hold: $(status_of)
$(grep -i 'risk\|status' "$WORK/out.g5b")"
ok "G5b: the started seat reads its head once past the cap -> its approval promotes the hold"

# G5c. The started seat at the cap approves as the primary's OWN model (PR 1442 round 1): no
# second signal, and the hold still has an exit: the approval is withdrawn and the status names
# cap-ladder.py, as the cap refusal did before G5b existed.
run_case ok credit fail
: > "$WORK/api.calls"
_h="$(cat "$WORK/head")"; _st="$WORK/state/risk-second-seat/example-owner/example-repo__pr-1.$_h"
mkdir -p "$(dirname "$_st")"
( cd "$WORK/skel" && printf '{"pid": %s, "starts": 1}' "$BASHPID" > "$_st" \
  && STUB_ROUNDS=5 STUB_ALLOW=3 HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" KIPI_NOTIFY="$STUB/notify" \
     KIPI_RISK_SEAT_SHA="$_h" exec bash "$AGENT" 1 --engine codex --post ) > "$WORK/out.g5c" 2>&1
grep -q "second seat past the cap" "$WORK/out.g5c" || fail "G5c: the started seat was not let past its cap"
[ "$(status_of)" != "state=success" ] || fail "G5c: one model's two approvals promoted the hold"
[ "$(field verdict)" = "" ] || fail "G5c: the same-model approval left the gating record at $(field verdict)"
grep "context=kipi/reviewer-approved" "$WORK/api.calls" | tail -1 | grep -q "state=pending.*primary.s own model.*cap-ladder" \
  || fail "G5c: no pending cap-ladder status after a same-model seat approval:
$(grep -i 'risk\|status' "$WORK/out.g5c")"
ok "G5c: the seat approves as the primary's model -> approval withdrawn, pending for cap-ladder"

# G5d. A hold that fails for another reason is left alone (PR 1442 round 2): the seat's
# record names the primary's model but is not usable, so it is not a same-model approval,
# and nothing is withdrawn.
run_case ok credit fail
python3 - "$REVIEWS/codex/example-owner_example-repo__pr-1.verdict.json" "$(cat "$WORK/head")" <<'PY'
import json, sys
json.dump({"pr": 1, "head_sha": sys.argv[2], "verdict": "APPROVE", "usable": False,
           "reviewed_by": "codex:primary/gpt-6-astra"}, open(sys.argv[1], "w"))
PY
: > "$WORK/api.calls"
( cd "$WORK/skel" && HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" bash -c '
    SCRIPT_DIR="$(dirname "$1")"; . "$SCRIPT_DIR/pr-verdict-lib.sh"; . "$SCRIPT_DIR/review-risk-lib.sh"
    reviewer_status_run() { "$@"; }
    OUT_DIR="$HOME/.config/kipi/pr-reviews"; REVIEW_SLUG=example-owner/example-repo; PR=1
    STATUS_REPO_PATH=example-owner/example-repo; REPLAY=0; ISSUE=""
    risk_promote "$2"' _ "$AGENT" "$(cat "$WORK/head")" ) > "$WORK/out.g5d" 2>&1
[ "$(field verdict)" = "APPROVE" ] || fail "G5d: a hold failing for another reason withdrew the approval: $(field verdict)
$(cat "$WORK/out.g5d")"
grep -q "statuses" "$WORK/api.calls" && fail "G5d: a status was posted: $(cat "$WORK/api.calls")"
ok "G5d: an unusable seat record leaves the held approval as it was"

# G6. A low-risk approval is never demoted: the second seat's REQUEST CHANGES posts its own
# slot only. (The demote is the hold's exit, not a new veto on every PR.)
echo "src/app.py" > "$WORK/names"
run_case ok credit fail
: > "$WORK/api.calls"
echo "credit" > "$WORK/mode..codex"; echo "reject" > "$WORK/mode..codex-alt"
( cd "$WORK/skel" && HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" KIPI_NOTIFY="$STUB/notify" \
    bash "$AGENT" 1 --engine codex --post ) > "$WORK/out.g6" 2>&1
[ "$(field verdict)" = "APPROVE" ] || fail "G6: a normal-risk approval was demoted to $(field verdict)"
! grep -q "context=kipi/reviewer-approved" "$WORK/api.calls" || fail "G6: reviewer-approved was written by the second seat:
$(cat "$WORK/api.calls")"
ok "G6: normal-risk approval, second seat REQUEST CHANGES -> gating record and status untouched"

# G7. A second seat on a NEWER head never demotes the record of an older one: the
# primary approved head 1, the PR moved to head 2, the second seat rejects head 2.
echo "automation/com.kipi.example-job.plist" > "$WORK/names"
run_case ok credit fail
echo "WORK_LINE g7" >> "$WORK/skel/FILE.txt"; G -C "$WORK/skel" commit -q -am "g7"
git -C "$WORK/skel" rev-parse HEAD > "$WORK/head"
: > "$WORK/api.calls"
echo "credit" > "$WORK/mode..codex"; echo "reject" > "$WORK/mode..codex-alt"
( cd "$WORK/skel" && HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" KIPI_NOTIFY="$STUB/notify" \
    bash "$AGENT" 1 --engine codex --post ) > "$WORK/out.g7" 2>&1
[ "$(field verdict)" = "APPROVE" ] || fail "G7: the old head's record was demoted to $(field verdict)"
! grep -q "context=kipi/reviewer-approved" "$WORK/api.calls" || fail "G7: reviewer-approved written for a head the primary never approved"
ok "G7: second seat rejects a newer head -> the older head's record is untouched"

# G9. --gate-only (ASK-7787): cap-ladder.py's risk_sweep re-runs the gate on a held head with
# no model call. The recorded approval of the head goes through the one status writer, and the
# risk hold holds it again (pending, never success on one signal).
echo "automation/com.kipi.example-job.plist" > "$WORK/names"
run_case ok credit fail
: > "$WORK/api.calls"; : > "$WORK/codex.calls"; : > "$WORK/claude.calls"; : > "$WORK/aws.calls"
( cd "$WORK/skel" && HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" KIPI_NOTIFY="$STUB/notify" \
    bash "$AGENT" 1 --gate-only --post ) > "$WORK/out.g9" 2>&1
grep -q "gate only: the recorded verdict" "$WORK/out.g9" || fail "G9: --gate-only did not read the head's record:
$(tail -8 "$WORK/out.g9")"
[ ! -s "$WORK/codex.calls" ] && [ ! -s "$WORK/claude.calls" ] && [ ! -s "$WORK/aws.calls" ] \
  || fail "G9: --gate-only called a model: $(cat "$WORK"/codex.calls "$WORK"/claude.calls "$WORK"/aws.calls)"
[ "$(status_of)" = "state=pending" ] || fail "G9: a held head got $(status_of) from --gate-only, want pending"
grep -q "risk hold" "$WORK/out.g9" || fail "G9: the risk hold did not evaluate the head:
$(tail -8 "$WORK/out.g9")"
ok "G9: --gate-only posts the head's recorded approval through the risk hold, no model call"
# G9b. The head moved past the record: nothing is posted.
echo "MOVED" >> "$WORK/skel/FILE.txt"; G -C "$WORK/skel" commit -q -am moved
git -C "$WORK/skel" rev-parse HEAD > "$WORK/head"
: > "$WORK/api.calls"
( cd "$WORK/skel" && HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" KIPI_NOTIFY="$STUB/notify" \
    bash "$AGENT" 1 --gate-only --post ) > "$WORK/out.g9b" 2>&1
grep -q "nothing posted, no model call" "$WORK/out.g9b" || fail "G9b: no refusal line: $(tail -5 "$WORK/out.g9b")"
grep -q "statuses" "$WORK/api.calls" && fail "G9b: --gate-only posted a status for a head no record approves"
ok "G9b: --gate-only on a head the record does not approve posts nothing"
# G9c. The kick finds the seat already refused and demotes the record (PR 1453 round 1): no
# pending status is posted over the demotion.
git -C "$WORK/skel" rev-parse HEAD > "$WORK/head"
run_case ok credit fail
: > "$WORK/api.calls"; : > "$WORK/kick.refuse"
_g9c="$WORK/state/risk-second-seat/example-owner/example-repo__pr-1.$(cat "$WORK/head")"
[ -f "$_g9c" ] && unlink "$_g9c"   # the run above started the seat; this run is its re-evaluation
( cd "$WORK/skel" && HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" KIPI_NOTIFY="$STUB/notify" \
    bash "$AGENT" 1 --gate-only --post ) > "$WORK/out.g9c" 2>&1
unlink "$WORK/kick.refuse"
grep "context=kipi/reviewer-approved" "$WORK/api.calls" | grep -q "state=pending" \
  && fail "G9c: a pending status was posted over the seat's refusal:
$(grep reviewer-approved "$WORK/api.calls")"
grep -q "refusal stands" "$WORK/out.g9c" || fail "G9c: no refusal line: $(tail -5 "$WORK/out.g9c")"
ok "G9c: the seat's refusal found by the kick is not overwritten by a pending status"

# G8. The gate's own files are HIGH risk (ASK-7787): #1413 and #1422 changed
# cap-ladder.py and merged on one model's approval. A neighbour script stays normal.
for gp in review-tier.py review-risk-lib.sh approved_waits.py arm-automerge.sh cap-ladder.py pr-owner.py \
          repo-slug-lib.sh review-rounds.py review-redrive.py pr-verdict-lib.sh reviewer-floor.sh \
          review-cap-decide.py receipt-carry-approval.sh; do
  printf 'q-system/.q-system/scripts/%s\n' "$gp" > "$WORK/gate-paths"
  out="$(python3 "$SK/scripts/review-tier.py" --risk --paths-file "$WORK/gate-paths" --sha abc 2>&1)"; rc=$?
  [ "$rc" = 11 ] && case "$out" in *review_gate*) : ;; *) false ;; esac \
    || fail "G8: $gp is not HIGH review_gate (rc $rc): $out"
done
printf 'q-system/.q-system/scripts/review-lean-lib.sh\n' > "$WORK/gate-paths"
python3 "$SK/scripts/review-tier.py" --risk --paths-file "$WORK/gate-paths" --sha abc >/dev/null 2>&1 \
  || fail "G8: a neighbour script became HIGH"
ok "G8: the gate files and the files it reads its inputs through are HIGH review_gate; a neighbour stays normal"

# K. The early read (ASK-3829): before the first full read Kimi reads code it did not build, and
# what it found goes to the reader. In five saved changes it named 8 of the 9 faults the paid
# reads found, in 3 to 11 minutes. It judges nothing: no status, no round, no verdict of its own.
cp "$ROOT/q-system/.q-system/kimi-tools-test.json" "$SK/"
early() { echo "src/app.py" > "$WORK/names"; KIPI_REVIEW_EARLY=1 run_case "$@"; }
: > "$WORK/built"
KEARLY="major|EARLY_FAULT_3829 loses the row|FILE.txt:1"
printf 'VERDICT: REQUEST CHANGES\nFINDINGS:\n%s\nEND FINDINGS\n' "$KEARLY" > "$WORK/kimi.says"
if [ "$(uname)" = Darwin ]; then   # Kimi's closed box is macOS only
  early ok credit ok
  grep -qF "$KEARLY" "$WORK/codex.prompt" || fail "K1: the reader did not get what Kimi found: $(grep -i early "$WORK/out.$n")"
  [ "$(field reviewed_by)$(field verdict)" = "codex:primary/gpt-6-astraAPPROVE" ] || fail "K1: Kimi's words became the verdict: $(field reviewed_by) $(field verdict)"
  [ "$(grep -c . "$REVIEWS/.work-rounds.jsonl")" = 1 ] || fail "K1: the early read cost a round"
  [ "$(grep -c "context=kipi/reviewer-approved" "$WORK/api.calls")" = 1 ] || fail "K1: the early read posted a status"
  : > "$WORK/aws.calls"; echo "WORK_LINE again" >> "$WORK/skel/FILE.txt"; G -C "$WORK/skel" commit -q -am "a second push"
  git -C "$WORK/skel" rev-parse HEAD > "$WORK/head"
  ( cd "$WORK/skel" && KIPI_REVIEW_EARLY=1 HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" KIPI_NOTIFY="$STUB/notify" \
      bash "$AGENT" 1 --engine claude --post ) > "$WORK/out.k1" 2>&1
  [ "$(calls codex)$(calls aws)" = 20 ] || fail "K1: a later round had an early read too: codex=$(calls codex) aws=$(calls aws)"
fi
# A change that touches case data is not read early: the note to stay out of it is no lock.
cat > "$WORK/heads" <<'EOF'
diff --git a/FILE.txt b/FILE.txt
--- a/FILE.txt
+++ b/FILE.txt
@@ -1 +1 @@
-base
+WORK_LINE_3829
diff --git a/q-investigate/investigations/case/secret.txt b/q-investigate/investigations/case/secret.txt
--- a/q-investigate/investigations/case/secret.txt
+++ b/q-investigate/investigations/case/secret.txt
@@ -1 +1 @@
-old
+CASE_SECRET_3829
EOF
early ok credit ok
[ "$(calls aws)$(field verdict)" = 0APPROVE ] || fail "K5: Kimi got a shell over case data: aws=$(calls aws) $(field verdict)"
grep -q "early read: none (the change touches case data)" "$WORK/out.$n" || fail "K5: the log does not say why there was no early read"
unlink "$WORK/heads"
# Drive the real early_read with a 900s model call: its time comes off the paid read, even at the floor.
cat > "$WORK/k-budget.sh" <<'EOF'
#!/usr/bin/env bash
set -u
SECONDS=0; TIMEOUT_SECONDS="$K_START"; EARLY_RULE=""; PR_DIFF_LABEL="test diff"
REVIEW_CHAIN="codex:primary"; ROUND=1; REPLAY=0; STATUS_CONTEXT="kipi/reviewer-approved"; GATE_ONLY=0
KIPI_REVIEW_EARLY=1; SCRIPT_DIR="$(dirname "$1")"; PR_CONTEXT_DIR="$2"; REVIEW_SCRATCH="$2"
REVIEW_ROOT="$2"; WORK_BRANCH="pr-branch"
python3() { echo bedrock:kimi; }
run_bounded() { SECONDS=$((SECONDS + 900)); printf 'VERDICT: APPROVE\nFINDINGS:\nEND FINDINGS\n'; }
eval "$(sed -n '/^EARLY_RULE=""; READ_SECONDS=/p;/^early_read() {/,/^}/p' "$1")"
early_read >/dev/null
echo "$READ_SECONDS"
EOF
[ "$(K_START=2400 bash "$WORK/k-budget.sh" "$AGENT" "$WORK")" = 1500 ] || fail "K6: 900s early did not leave 1500s for the paid read"
[ "$(K_START=300 bash "$WORK/k-budget.sh" "$AGENT" "$WORK")" = 300 ] || fail "K6: charging the early read broke the paid read's 300s floor"
unlink "$WORK/kimi.says"   # Kimi approves
early reject credit ok
[ "$(field verdict)" = "REQUEST CHANGES" ] || fail "K2: Kimi's approval counted: $(field verdict)"
grep -qi "early read" "$WORK/codex.prompt" && fail "K2: the reader was told of an approval"
early ok credit fail
[ "$(field verdict)" = APPROVE ] || fail "K3: no early read, and the review did not go on: $(tail -5 "$WORK/out.$n")"
echo bedrock:us.moonshotai.kimi-k3.1 > "$WORK/built"
early ok credit ok
[ "$(calls aws)$(field verdict)" = 0APPROVE ] || fail "K4: Kimi read its own work: aws=$(calls aws) $(field verdict)"
unlink "$WORK/built"
if [ "$(uname)" = Darwin ]; then
  rm -f "$WORK/review.pid" "$WORK/kimi.pid" "$WORK/kimi.sleep.pid"; : > "$WORK/kimi.hold"
  CASE_PID_FILE="$WORK/review.pid" early ok credit ok & stopped=$!
  for _ in {1..100}; do [ -s "$WORK/kimi.pid" ] && [ -s "$WORK/kimi.sleep.pid" ] && break; sleep .1; done
  if [ ! -s "$WORK/kimi.pid" ]; then
    kill "$stopped" 2>/dev/null || true; wait "$stopped" 2>/dev/null || true
    fail "K7: the early read did not start: $(tail -5 "$WORK/out.5" 2>/dev/null)"
  fi
  kill -TERM "$(cat "$WORK/review.pid")"; wait "$stopped" 2>/dev/null || true
  kp="$(cat "$WORK/kimi.pid")"; sp="$(cat "$WORK/kimi.sleep.pid")"
  for _ in {1..50}; do
    if ! kill -0 "$kp" 2>/dev/null && ! kill -0 "$sp" 2>/dev/null; then break; fi
    sleep .1
  done
  if kill -0 "$kp" 2>/dev/null || kill -0 "$sp" 2>/dev/null; then
    kill "$kp" "$sp" 2>/dev/null || true; fail "K7: stopping the review left Kimi or its sleep running"
  fi
  rm -f "$WORK/kimi.hold"
fi
ok "K: Kimi reads first what it did not build, the reader gets its findings, and nothing else changes"
# K ends

echo "PASS: $PASS cases"
