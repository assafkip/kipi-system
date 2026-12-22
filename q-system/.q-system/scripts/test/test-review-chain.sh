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
[ "\$(cat "$WORK/mode.claude" 2>/dev/null)" = limit ] && { echo "You've hit your weekly limit - resets 2pm"; exit 1; }
[ "\$(cat "$WORK/mode.claude" 2>/dev/null)" = limit0 ] && { echo "You've hit your weekly limit - resets 2pm"; exit 0; }
printf '%s\n' "$APPROVE"
EOF
printf '#!/usr/bin/env bash\nexit 0\n' > "$STUB/notify"
printf '#!/usr/bin/env bash\necho "$KIPI_ROUTE_SEAT $*" >> "%s/kick.calls"\n' "$WORK" > "$STUB/kick"
echo "docs/FILE.md" > "$WORK/names"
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
ok "G: plist change, one approval -> PENDING risk hold, second seat kicked on another seat"

# G3b. Another login of the SAME model is one opinion, not two (ASK-7787, PR 1337 merged
# on "codex:primary/gpt-5.6-sol" plus "gpt-5.6-sol"). The Codex secondary login runs the
# primary's model: its approval leaves kipi/reviewer-approved held, never success.
: > "$WORK/api.calls"
echo "credit" > "$WORK/mode..codex"; echo "ok" > "$WORK/mode..codex-alt"
( cd "$WORK/skel" && HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" KIPI_NOTIFY="$STUB/notify" \
    bash "$AGENT" 1 --engine codex --post ) > "$WORK/out.g3b" 2>&1
grep -q "context=kipi/codex-approved" "$WORK/api.calls" || fail "G3b: the advisory engine posted nothing:
$(tail -15 "$WORK/out.g3b")"
[ "$(status_of)" != "state=success" ] || fail "G3b: one model on a second login promoted the hold to success:
$(grep -i 'risk\|status' "$WORK/out.g3b")"
ok "G3b: the same model on another login approves -> still held, not promoted"

# G3. The consumer of the hold: the advisory engine reviews the SAME head with a
# different MODEL than the primary that approved, and its approval promotes
# kipi/reviewer-approved to success. Same home, so the gating record from G is read.
: > "$WORK/api.calls"
echo "credit" > "$WORK/mode..codex"; echo "ok" > "$WORK/mode..codex-alt"
( cd "$WORK/skel" && HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" KIPI_NOTIFY="$STUB/notify" \
    KIPI_REVIEW_CODEX_MODEL=gpt-6-astra bash "$AGENT" 1 --engine codex --post ) > "$WORK/out.g3" 2>&1
grep -q "context=kipi/codex-approved" "$WORK/api.calls" || fail "G3: the advisory engine posted nothing:
$(tail -15 "$WORK/out.g3")"
[ "$(status_of)" = "state=success" ] || fail "G3: second seat approved, reviewer-approved is $(status_of):
$(grep -i 'risk\|status' "$WORK/out.g3")"
ok "G3: a different seat approves the same head -> kipi/reviewer-approved promoted to success"

# G3c. The seat the lib starts for a Codex primary (KIPI_RISK_SEAT_ROUTE=claude, --engine codex)
# is the Claude model, not the codex single-login arm (PR 1439 round 1, the seat's own
# major): that arm wrote reviewed_by "gpt-5.6-sol" for a "codex:primary/gpt-5.6-sol"
# primary, one model, so the hold could never lift. Codex answers here, so only the route
# decides which model reads.
echo "automation/com.kipi.example-job.plist" > "$WORK/names"
run_case ok credit fail
: > "$WORK/api.calls"; : > "$WORK/claude.calls"
echo "ok" > "$WORK/mode..codex"; echo "ok" > "$WORK/mode..codex-alt"; echo "ok" > "$WORK/mode.none"
( cd "$WORK/skel" && HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" KIPI_NOTIFY="$STUB/notify" \
    KIPI_ROUTE_SEAT=claude KIPI_RISK_SEAT_ROUTE=claude bash "$AGENT" 1 --engine codex --post ) > "$WORK/out.g3c" 2>&1
[ -s "$WORK/claude.calls" ] || fail "G3c: the Claude seat was not run for a Codex primary:
$(tail -8 "$WORK/out.g3c")"
sec_by="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("reviewed_by",""))' "$REVIEWS/codex/example-owner_example-repo__pr-1.verdict.json" 2>/dev/null)"
case "$sec_by" in claude*|opus*) : ;; *) fail "G3c: the seat's record names $sec_by, not a Claude model" ;; esac
[ "$(status_of)" = "state=success" ] || fail "G3c: the Claude seat's approval did not promote the hold: $(status_of)
$(grep -i 'risk\|status' "$WORK/out.g3c")"
ok "G3c: Codex primary, KIPI_ROUTE_SEAT=claude seat -> the Claude model reads it and its approval promotes the hold"
echo "crash" > "$WORK/mode.none"   # the single-login arm crashes again for the cases below
# G3d. The Claude seat's runner is out (PR 1439 round 2, the seat's major): exit 9, no status,
# and the primary's held approval is not demoted on a machine outage.
for g3d_mode in limit limit0; do
echo "automation/com.kipi.example-job.plist" > "$WORK/names"
run_case ok credit fail
: > "$WORK/api.calls"; echo "$g3d_mode" > "$WORK/mode.claude"
( cd "$WORK/skel" && HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" KIPI_NOTIFY="$STUB/notify" \
    KIPI_ROUTE_SEAT=claude KIPI_RISK_SEAT_ROUTE=claude bash "$AGENT" 1 --engine codex --post ) > "$WORK/out.g3d" 2>&1
g3d_rc=$?
echo ok > "$WORK/mode.claude"
[ "$g3d_rc" = 9 ] || fail "G3d: a Claude seat outage exited $g3d_rc ($g3d_mode), want 9:
$(tail -6 "$WORK/out.g3d")"
grep -q "statuses" "$WORK/api.calls" && fail "G3d: a status was posted on a runner outage: $(cat "$WORK/api.calls")"
[ "$(field verdict)" = "APPROVE" ] || fail "G3d: the held approval was demoted on an outage: $(field verdict)"
done
ok "G3d: Claude seat runner outage -> exit 9, no status, the held approval stands"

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

echo "PASS: $PASS cases"
