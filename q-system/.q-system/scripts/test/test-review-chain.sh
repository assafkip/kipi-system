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
printf '%s\n' '#!/usr/bin/env python3' 'import sys' \
  'print({"allow": 99, "count": 0}.get(sys.argv[1], ""))' > "$SK/scripts/review-rounds.py"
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
# codex: behaviour per login, read from a mode file named for its CODEX_HOME.
cat > "$STUB/codex" <<EOF
#!/usr/bin/env bash
acct="\$(basename "\${CODEX_HOME:-none}")"
echo "\$acct" >> "$WORK/codex.calls"
case "\$(cat "$WORK/mode.\$acct" 2>/dev/null)" in
  ok)     printf '%s\n' "$APPROVE" ;;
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

echo "PASS: $PASS cases"
