#!/usr/bin/env bash
# The review chain: Codex primary, Codex secondary, Kimi on Bedrock, then the Claude
# seat stamped DEGRADED (RULE-2026-12-19-ROUTE, ASK-7393).
#
# Founder, 2026-12-19: "if one is out of credit, you gotta switch to the other
# account, and then if ... both of them are out of credits, then you switch to Kimi."
#
# WHAT IS PINNED, through the real pr-review-agent.sh, fleet-run.sh, bedrock_review.py
# and model_route.py reading the real model-routing.json, with stub codex, aws and
# claude that each can fail:
#   A. primary Codex answers        -> reviewed_by codex:primary, no claude call, not degraded
#   B. primary out of credit        -> secondary reviews, reviewed_by codex:secondary
#   C. both Codex logins out        -> Kimi reviews through Converse, with the PR diff inlined
#   D. Kimi unreachable too         -> the Claude seat reviews, record degraded=true
#   E. no Codex login on the machine -> both skipped (exit 76), Kimi tried and down -> Claude seat, degraded
# No network, no real model, no live state: HOME and KIPI_STATE_DIR are temp dirs.
set -uo pipefail
export KIPI_FLEET_API_KEYS=0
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
printf '%s\n' '#!/usr/bin/env python3' 'import os, sys' \
  'print({"allow": os.environ.get("STUB_ALLOW", "99"), "count": os.environ.get("STUB_ROUNDS", "0")}.get(sys.argv[1], ""))' > "$SK/scripts/review-rounds.py"
G -C "$WORK/skel" add -A; G -C "$WORK/skel" commit -q -m "control code"
git -C "$WORK/skel" branch -M main
git -C "$WORK/skel" remote add origin "https://github.com/example-owner/example-repo.git"
git -C "$WORK/skel" checkout -q -b pr-branch
AGENT="$SK/scripts/pr-review-agent.sh"

cat > "$STUB/gh" <<EOF
#!/usr/bin/env bash
case "\$*" in
  *"pr view"*"headRefOid"*) printf '%s\t%s\n' "\$(cat "$WORK/head")" "a PR title" ;;
  *"pr view"*"baseRefName"*) echo main ;;
  *"pr view"*)               echo "DESCRIPTION_UNIQUE_7393" ;;
  *"pr diff"*"--name-only"*) cat "$WORK/names" ;;
  *"pr diff"*)              echo "+WORK_LINE_UNIQUE_7393" ;;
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
echo "\$acct" >> "$WORK/codex.calls"
case "\$(cat "$WORK/mode.\$acct" 2>/dev/null)" in
  ok)     printf '%s\n' "$APPROVE" ;;
  reject) printf '%s\n' "$REJECT" ;;
  credit) echo "error: your workspace is out of credits" ;;
  *)      echo "codex crashed"; exit 1 ;;
esac
EOF
# aws: the Converse call. Keeps the request so the inlined diff can be checked.
cat > "$STUB/aws" <<EOF
#!/usr/bin/env bash
for a in "\$@"; do case "\$a" in file://*) cp "\${a#file://}" "$WORK/converse.req" ;; esac; done
echo call >> "$WORK/aws.calls"
[ "\$(cat "$WORK/mode.kimi")" = "ok" ] || { echo "aws: [ERROR]: could not connect" >&2; exit 254; }
python3 -c 'import json,sys; print(json.dumps({"output":{"message":{"content":[{"reasoningContent":{"reasoningText":{"text":"x"}}},{"text":sys.argv[1]}]}}}))' "$APPROVE"
EOF
cat > "$STUB/claude" <<EOF
#!/usr/bin/env bash
echo call >> "$WORK/claude.calls"
printf '%s\n' "$APPROVE"
EOF
printf '#!/usr/bin/env bash\nexit 0\n' > "$STUB/notify"
# The second seat stub: records the kick and, unless mode.seat says dead, answers the
# sha the way a real seat leaves it: a usable advisory verdict at that head. mode.seat
# "empty" leaves the verdict-less record a dying seat can leave (PR #1394 round 1).
cat > "$STUB/kick" <<EOF
#!/usr/bin/env bash
echo "\$KIPI_ROUTE_SEAT \$* \$(date +%s)" >> "$WORK/kick.calls"
[ "\$(cat "$WORK/mode.seat" 2>/dev/null)" = dead ] && exit 0
mkdir -p "$WORK/home/.config/kipi/pr-reviews/codex"
if [ "\$(cat "$WORK/mode.seat" 2>/dev/null)" = empty ]; then V='"verdict": "", "usable": false'
# "STUB-ANSWER" is a verdict no gate reads (not an approval, not a refusal), so the
# cases below still decide the hold with their own advisory runs.
# "samemodel" answers as the primary's own reviewed_by (PR #1399): one opinion, not two.
elif [ "\$(cat "$WORK/mode.seat" 2>/dev/null)" = samemodel ]; then
  P="\$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("reviewed_by",""))' \
       "$WORK/home/.config/kipi/pr-reviews/example-owner_example-repo__pr-1.verdict.json" 2>/dev/null)"
  V="\"verdict\": \"STUB-ANSWER\", \"usable\": true, \"reviewed_by\": \"\$P\""
else V='"verdict": "STUB-ANSWER", "usable": true, "reviewed_by": "stub-second-seat"'; fi
printf '{"head_sha": "%s", %s}\n' "\$2" "\$V" \
  > "$WORK/home/.config/kipi/pr-reviews/codex/example-owner_example-repo__pr-1.verdict.json"
EOF
echo "docs/FILE.md" > "$WORK/names"
chmod +x "$STUB"/*
export PATH="$STUB:$PATH" KIPI_AWS_BIN="$STUB/aws" KIPI_RISK_SECOND_SEAT_KICK="$STUB/kick"
# The retry backoff, timed below in G12; every other case runs it at 0.
export KIPI_RISK_SEAT_RETRY_WAIT_S=0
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
  echo "WORK_LINE $n" >> "$WORK/skel/FILE.txt"; G -C "$WORK/skel" commit -q -am "work $n"
  git -C "$WORK/skel" rev-parse HEAD > "$WORK/head"
  ( cd "$WORK/skel" && HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" KIPI_NOTIFY="$STUB/notify" \
      bash "$AGENT" 1 --engine "${CASE_ENGINE:-claude}" --post ) > "$WORK/out.$n" 2>&1
  echo $? > "$WORK/out.$n.rc"
}
field() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get(sys.argv[2]))' "${REC_AT:-$REC}" "$1"; }
calls() { local n; n=$(grep -c . "$WORK/$1.calls" 2>/dev/null); echo "${n:-0}"; }

run_case ok credit fail
[ -s "$REC" ] || fail "A: no verdict record:
$(tail -20 "$WORK/out.$n")"
[ "$(field reviewed_by)" = "codex:primary/gpt-5.6-sol" ] || fail "A: reviewed_by=$(field reviewed_by):
$(grep -i 'chain\|review written' "$WORK/out.$n")"
[ "$(field degraded)" = "False" ] || fail "A: degraded=$(field degraded)"
[ "$(calls claude)" = 0 ] || fail "A: claude was called although Codex primary answered"
ok "A: Codex primary reviews; no Claude call"

run_case credit ok fail
[ "$(field reviewed_by)" = "codex:secondary/gpt-5.6-sol" ] || fail "B: reviewed_by=$(field reviewed_by):
$(grep -i 'chain' "$WORK/out.$n")"
[ "$(cat "$WORK/codex.calls" | tr '\n' ' ')" = ".codex .codex-alt " ] || fail "B: logins tried: $(cat "$WORK/codex.calls")"
[ "$(calls claude)" = 0 ] || fail "B: claude was called"
ok "B: primary out of credit -> Codex secondary reviews"

run_case credit credit ok
[ "$(field reviewed_by)" = "bedrock:us.moonshotai.kimi-k3.1" ] || fail "C: reviewed_by=$(field reviewed_by):
$(grep -i 'chain\|bedrock' "$WORK/out.$n")"
grep -q "WORK_LINE_UNIQUE_7393" "$WORK/converse.req" || fail "C: the PR diff was not inlined into the Converse request"
grep -q "DESCRIPTION_UNIQUE_7393" "$WORK/converse.req" || fail "C: the PR description was not inlined into the Converse request"
grep -q '"us.moonshotai.kimi-k3.1"' "$WORK/converse.req" || fail "C: Converse asked for another model"
[ "$(field degraded)" = "False" ] || fail "C: a Kimi review was stamped degraded"
[ "$(calls claude)" = 0 ] || fail "C: claude was called"
ok "C: both Codex logins out -> Kimi reviews through Converse with the diff inlined"

run_case credit fail fail
[ "$(field degraded)" = "True" ] || fail "D: degraded=$(field degraded):
$(tail -20 "$WORK/out.$n")"
[ "$(calls claude)" = 1 ] || fail "D: claude calls=$(calls claude)"
[ "$(calls aws)" -ge 1 ] || fail "D: Kimi was never tried before the Claude seat"
ok "D: every Codex and Bedrock link down -> the Claude seat reviews, stamped DEGRADED"

run_case ok ok fail nologin
[ ! -f "$WORK/codex.calls" ] || fail "E: codex ran with no login on the machine"
[ "$(calls claude)" = 1 ] || fail "E: claude calls=$(calls claude)"
[ "$(field degraded)" = "True" ] || fail "E: Kimi WAS tried and failed, so the Claude seat is degraded; got $(field degraded)"
ok "E: no Codex login -> skipped (exit 76), Kimi tried, Claude seat degraded"

# F. `--engine codex` walks the same chain (PR #1278 round 1, major: it used to fall
# from an unavailable primary straight to Opus). Its record sits in the codex subdir.
CASE_ENGINE=codex REC_AT="$REVIEWS/codex/example-owner_example-repo__pr-1.verdict.json" run_case credit ok fail
REC_AT="$REVIEWS/codex/example-owner_example-repo__pr-1.verdict.json"
[ -s "$REC_AT" ] || fail "F: no codex-engine verdict record:
$(tail -15 "$WORK/out.$n")"
[ "$(field reviewed_by)" = "codex:secondary/gpt-5.6-sol" ] || fail "F: reviewed_by=$(field reviewed_by):
$(grep -i 'chain\|fallback' "$WORK/out.$n")"
[ "$(calls claude)" = 0 ] || fail "F: the codex engine fell to claude with the second login available"
ok "F: --engine codex, primary out of credit -> Codex secondary reviews, no Opus"
unset REC_AT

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
[ "$(calls kick)" = 1 ] || fail "G: a seat that answered was started $(calls kick) times, want 1"
ok "G: plist change, one approval -> PENDING risk hold, second seat kicked on another seat"

# G3. The consumer of the hold: the advisory engine reviews the SAME head from another
# seat (Codex secondary, not the primary that approved) and its approval promotes
# kipi/reviewer-approved to success. Same home, so the gating record from G is read.
: > "$WORK/api.calls"
echo "credit" > "$WORK/mode..codex"; echo "ok" > "$WORK/mode..codex-alt"
( cd "$WORK/skel" && HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" KIPI_NOTIFY="$STUB/notify" \
    bash "$AGENT" 1 --engine codex --post ) > "$WORK/out.g3" 2>&1
grep -q "context=kipi/codex-approved" "$WORK/api.calls" || fail "G3: the advisory engine posted nothing:
$(tail -15 "$WORK/out.g3")"
[ "$(status_of)" = "state=success" ] || fail "G3: second seat approved, reviewer-approved is $(status_of):
$(grep -i 'risk\|status' "$WORK/out.g3")"
ok "G3: a different seat approves the same head -> kipi/reviewer-approved promoted to success"

echo "docs/FILE.md" > "$WORK/names"
run_case ok credit fail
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

# G6. A low-risk approval is never demoted: the second seat's REQUEST CHANGES posts its own
# slot only. (The demote is the hold's exit, not a new veto on every PR.)
echo "docs/FILE.md" > "$WORK/names"
run_case ok credit fail
: > "$WORK/api.calls"
echo "credit" > "$WORK/mode..codex"; echo "reject" > "$WORK/mode..codex-alt"
( cd "$WORK/skel" && HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" KIPI_NOTIFY="$STUB/notify" \
    bash "$AGENT" 1 --engine codex --post ) > "$WORK/out.g6" 2>&1
[ "$(field verdict)" = "APPROVE" ] || fail "G6: a docs approval was demoted to $(field verdict)"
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

# G8. The second seat dies (#1304, 2026-12-21: 0-byte review, no verdict ever). It is
# started once more, then the hold ends: the gating record loses its approval and
# kipi/reviewer-approved gets a failure that names the two starts.
echo "automation/com.kipi.example-job.plist" > "$WORK/names"
echo dead > "$WORK/mode.seat"
run_case ok credit fail
[ "$(calls kick)" = 2 ] || fail "G8: a dead seat was started $(calls kick) times, want 2"
[ "$(field verdict)" = "" ] || fail "G8: gating verdict=$(field verdict), want empty:
$(grep -i 'risk\|seat\|status' "$WORK/out.$n")"
grep "context=kipi/reviewer-approved" "$WORK/api.calls" | tail -1 | grep "state=failure" | grep -q "started twice" \
  || fail "G8: the last reviewer-approved post is not the dead-seat failure (a pending after it hides the exit):
$(cat "$WORK/api.calls")"
ok "G8: second seat dies -> started once more, then the held approval is withdrawn"

# G9. A later run on the same head finds the seat spent (2 starts, watcher gone, no
# verdict): no third start, and its own pending hold is followed by the failure.
: > "$WORK/kick.calls"; : > "$WORK/api.calls"
( cd "$WORK/skel" && HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" KIPI_NOTIFY="$STUB/notify" \
    bash "$AGENT" 1 --engine claude --post --full ) > "$WORK/out.g9" 2>&1
[ "$(calls kick)" = 0 ] || fail "G9: a spent seat was started again ($(calls kick))"
grep -q "second seat spent" "$WORK/out.g9" || fail "G9: no spent line:
$(grep -i 'risk\|seat\|status' "$WORK/out.g9")"
[ "$(status_of)" = "state=failure" ] || fail "G9: last reviewer-approved is $(status_of), want failure:
$(cat "$WORK/api.calls")"
ok "G9: same head, seat spent -> no third start, the hold ends in failure"

# G10. The watcher died after one start (a reboot): the stamp says "1 <dead pid>". The
# next run on that sha takes the retry itself, and a seat that is still dead ends the hold.
echo "automation/com.kipi.example-job.plist" > "$WORK/names"
echo answer > "$WORK/mode.seat"
run_case ok credit fail
G10_SHA="$(cat "$WORK/head")"
printf '1 999999\n' > "$WORK/state/risk-second-seat/example-owner/example-repo__pr-1.$G10_SHA" 2>/dev/null \
  || printf '1 999999\n' > "$(ls "$WORK"/state/risk-second-seat/*"$G10_SHA" | head -1)"
printf '{"head_sha": "old", "verdict": "", "usable": false}\n' > "$REVIEWS/codex/example-owner_example-repo__pr-1.verdict.json"
echo dead > "$WORK/mode.seat"; : > "$WORK/kick.calls"; : > "$WORK/api.calls"
( cd "$WORK/skel" && HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" KIPI_NOTIFY="$STUB/notify" \
    bash "$AGENT" 1 --engine claude --post --full ) > "$WORK/out.g10" 2>&1
[ "$(calls kick)" = 1 ] || fail "G10: the orphaned retry started $(calls kick) seats, want 1:
$(grep -i 'seat' "$WORK/out.g10")"
[ "$(field verdict)" = "" ] || fail "G10: gating verdict=$(field verdict), want empty"
grep "context=kipi/reviewer-approved" "$WORK/api.calls" | grep -q "state=failure.*started twice" \
  || fail "G10: no failure naming the dead seat:
$(cat "$WORK/api.calls")"
ok "G10: watcher gone after one start -> the next run starts the seat once more, then ends the hold"
echo answer > "$WORK/mode.seat"

# G11. A stamp with no watcher pid (the empty file the one-shot kick wrote before this
# change, e.g. #1356's), older than the stale bound: read as a dead watcher, the seat
# is started once more and a dead seat ends the hold. Last status is the failure.
run_case ok credit fail
G11_SHA="$(cat "$WORK/head")"
G11_STAMP="$WORK/state/risk-second-seat/example-owner/example-repo__pr-1.$G11_SHA"
: > "$G11_STAMP"; touch -t 202001010000 "$G11_STAMP"
printf '{"head_sha": "old", "verdict": "", "usable": false}\n' > "$REVIEWS/codex/example-owner_example-repo__pr-1.verdict.json"
echo dead > "$WORK/mode.seat"; : > "$WORK/kick.calls"; : > "$WORK/api.calls"
( cd "$WORK/skel" && HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" KIPI_NOTIFY="$STUB/notify" \
    bash "$AGENT" 1 --engine claude --post --full ) > "$WORK/out.g11" 2>&1
[ "$(calls kick)" = 1 ] || fail "G11: a stale pid-less stamp started $(calls kick) seats, want 1:
$(grep -i 'seat' "$WORK/out.g11")"
[ "$(field verdict)" = "" ] || fail "G11: gating verdict=$(field verdict), want empty"
[ "$(status_of)" = "state=failure" ] || fail "G11: last reviewer-approved is $(status_of), want failure:
$(cat "$WORK/api.calls")"
ok "G11: stale stamp with no watcher -> one more start, then the hold ends in failure"
echo answer > "$WORK/mode.seat"

# G12. The retry of a dead seat waits before it starts (KIPI_RISK_SEAT_RETRY_WAIT_S), so it
# does not walk into the same outage. Measured: the run takes at least the wait.
echo dead > "$WORK/mode.seat"
KIPI_RISK_SEAT_RETRY_WAIT_S=3 run_case ok credit fail
[ "$(calls kick)" = 2 ] || fail "G12: dead seat started $(calls kick) times, want 2"
G12_DT=$(( $(sed -n 2p "$WORK/kick.calls" | awk '{print $NF}') - $(sed -n 1p "$WORK/kick.calls" | awk '{print $NF}') ))
[ "$G12_DT" -ge 3 ] || fail "G12: the retry started ${G12_DT}s after the first start, want at least the 3s wait"
ok "G12: the dead seat's retry waits its backoff before the second start"
echo answer > "$WORK/mode.seat"

# G13. A seat that leaves only a verdict-less record naming the sha (PR #1394 round 1,
# major) has not answered: it is started once more, then the hold ends in failure.
echo empty > "$WORK/mode.seat"
run_case ok credit fail
[ "$(calls kick)" = 2 ] || fail "G13: a verdict-less seat was started $(calls kick) times, want 2"
[ "$(status_of)" = "state=failure" ] || fail "G13: last reviewer-approved is $(status_of), want failure:
$(cat "$WORK/api.calls")"
ok "G13: verdict-less advisory record -> not an answer: one more start, then the hold ends"
echo answer > "$WORK/mode.seat"

# G14. During the retry backoff the stamp says one start (PR #1398 round 1, major): a
# watcher killed in its sleep must leave "1 <pid>", which G10's path retries, never "2".
# A sleep stub on PATH copies the newest stamp at the moment the backoff starts.
printf '#!/usr/bin/env bash\ncat "$(ls -t "%s"/state/risk-second-seat/*/* 2>/dev/null | head -1)" > "%s/stamp.at-sleep" 2>/dev/null\nexec /bin/sleep "$@"\n' \
  "$WORK" "$WORK" > "$STUB/sleep"
chmod +x "$STUB/sleep"
echo dead > "$WORK/mode.seat"
run_case ok credit fail
mv "$STUB/sleep" "$WORK/sleep.stub.done"
[ "$(calls kick)" = 2 ] || fail "G14: dead seat started $(calls kick) times, want 2"
grep -q "^1 " "$WORK/stamp.at-sleep" 2>/dev/null || fail "G14: stamp during the backoff is '$(cat "$WORK/stamp.at-sleep" 2>/dev/null)', want '1 <pid>'"
ok "G14: the backoff stamp says one start, so a watcher lost in its sleep is retried, not spent"
echo answer > "$WORK/mode.seat"

# G15. A verdict from the primary's own model is not an answer (PR #1399 second seat):
# review-tier.py second_signal needs a different, non-empty reviewed_by, so the watcher
# must ask the same question, start the seat once more, then end the hold in failure.
echo samemodel > "$WORK/mode.seat"
run_case ok credit fail
[ "$(calls kick)" = 2 ] || fail "G15: a same-model seat was started $(calls kick) times, want 2"
[ "$(status_of)" = "state=failure" ] || fail "G15: last reviewer-approved is $(status_of), want failure:
$(cat "$WORK/api.calls")"
ok "G15: same-model advisory verdict -> not an answer: one more start, then the hold ends"
echo answer > "$WORK/mode.seat"

# G16. The claim is atomic (PR #1399, major): with G10's orphaned stamp, a run that
# finds another run's live claim lock starts no seat; a lock older than 5 minutes is a
# run that died holding it, so it is taken and the retry runs once.
for g16 in held stale; do
  echo answer > "$WORK/mode.seat"
  run_case ok credit fail
  G16_SHA="$(cat "$WORK/head")"
  G16_STAMP="$(ls "$WORK"/state/risk-second-seat/*/*"$G16_SHA" 2>/dev/null | grep -v '\.lock$' | head -1)"
  printf '1 999999\n' > "$G16_STAMP"
  mkdir "$G16_STAMP.lock"
  [ "$g16" = stale ] && touch -t 202001010000 "$G16_STAMP.lock"
  printf '{"head_sha": "old", "verdict": "", "usable": false}\n' > "$REVIEWS/codex/example-owner_example-repo__pr-1.verdict.json"
  echo dead > "$WORK/mode.seat"; : > "$WORK/kick.calls"; : > "$WORK/api.calls"
  ( cd "$WORK/skel" && HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" KIPI_NOTIFY="$STUB/notify" \
      bash "$AGENT" 1 --engine claude --post --full ) > "$WORK/out.g16$g16" 2>&1
  want=0; [ "$g16" = stale ] && want=1
  [ "$(calls kick)" = "$want" ] || fail "G16 ($g16 lock): started $(calls kick) seats, want $want:
$(grep -i 'seat' "$WORK/out.g16$g16")"
done
ok "G16: a held claim lock starts no seat; a stale one is taken and the retry runs once"
echo answer > "$WORK/mode.seat"

echo "PASS: $PASS cases"
